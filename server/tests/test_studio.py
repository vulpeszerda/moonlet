"""미디어 스튜디오 화면·동작(ui/screens/studio.py) — 설계 AR-19 6절 PR-2 시험."""

import json

from sqlalchemy import select

from moonlet_server import tools
from moonlet_server.models import StudioSet, User

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app

from studio_fixtures import SHORTS_CAPS, FakeTool, make_set
from test_api import OWNER, FakeGoogle, login
from test_ui import action, screen, walk

# 앱 폼은 칩 값을 늘 함께 보낸다(레시피 '없음' = "")
FORM = {"recipe": "", "model": "image-gen:photo", "scenes": "비 오는 밤 웰시코기", "n": "4", "size": "portrait"}


@pytest.fixture
def studio(tmp_path):
    tool = FakeTool(tmp_path)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=str(tool.cli), studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c, tool
TRANSLATED = {"items": [{"source": "비 오는 밤 웰시코기", "english": "a corgi on a rainy night", "translated": True,
                         "guard": {"ok": True}}]}


def _people(client):
    owner = login(client, OWNER)
    for email in ("kid@example.com", "mom@example.com"):
        client.post("/api/admin/members", json={"email": email, "role_key": "crew"}, headers=owner)
    heads = {"owner": owner, "kid": login(client, "kid@example.com"), "mom": login(client, "mom@example.com")}
    with client.app.state.db.open() as session:
        ids = {u.email.split("@")[0]: u.id for u in session.scalars(select(User))}
    return heads, ids


def _sets(client, tool, ids):
    kid_set = make_set("20261030-kid", images=3, track="sfw", requested_by=f"moonlet:{ids['kid']}")
    kid_set["images"][1]["hidden"] = {"label": "exposed"}
    kid_set["images"][2]["state"] = "missing"
    shared = make_set("20261030-shared", track="sfw", requested_by=f"moonlet:{ids['kid']}")
    outside = make_set("20261020-outside")
    tool.state["sets"] = [kid_set, shared, outside]
    tool.state["translate"] = TRANSLATED
    tool.save()
    with client.app.state.db.open() as session:
        tools.reconcile(session, "image-gen", tool.state["sets"])
        rows = {r.set_key: r for r in session.scalars(select(StudioSet))}
        rows["20261030-shared"].shared = True
        session.commit()
        return {k: str(r.id) for k, r in rows.items()}  # 화면 params는 문자열


def _json(r):
    assert r.status_code == 200, r.text
    return json.dumps(r.json(), ensure_ascii=False)


def test_track_comes_from_menu(studio):
    client, tool = studio
    heads, _ = _people(client)
    tool.state["translate"] = TRANSLATED
    tool.save()
    for menu, track in (("studio.private", "nsfw"), ("studio", "sfw")):
        # 폼·args에 트랙을 넣어 보내도 메뉴가 정한다
        r = action(client, heads["owner"], f"{menu}/image", "preview", form={**FORM, "track": "sfw" if track == "nsfw" else "nsfw"},
                   args={"track": "sfw"})
        assert r.status_code == 200, r.text
        r = action(client, heads["owner"], f"{menu}/image/confirm", "submit", form={"en:0": "a corgi on a rainy night, photo",
                                                                                     "track": "sfw"})
        assert r.status_code == 200, r.text
        assert tool.stdin("translate")[-1]["track"] == track
        dry, real = tool.stdin("submit")[-2:]
        assert (dry["track"], real["track"]) == (track, track)
        assert real["scenes"] == [{"prompt": "a corgi on a rainy night, photo", "n": 4}]  # 확인 화면에서 고친 영어
        assert real["requested_by"].startswith("moonlet:")
        nav = next(e for e in r.json()["effects"] if e["type"] == "navigate")
        assert nav["route"] == f"{menu}/set"
    with client.app.state.db.open() as session:
        row = session.scalars(select(StudioSet).where(StudioSet.set_key == "20261030-210405-new")).one()
    assert (row.track, row.source, row.status) == ("nsfw", "app", "queued")  # 같은 세트 번호면 처음 넣은 줄 그대로
    # 프롬프트는 명령줄 인자로 가지 않는다(stdin JSON으로만)
    assert all("corgi" not in " ".join(c["args"]) for c in tool.calls())


def test_owner_recipe_hidden_in_family_menu(studio):
    client, tool = studio
    heads, _ = _people(client)
    family = _json(screen(client, heads["kid"], "studio/image"))
    private = _json(screen(client, heads["owner"], "studio.private/image"))
    for owner_only in ("글래머 화보", "필라테스"):  # audience=owner, 그리고 audience가 빠진 레시피
        assert owner_only not in family and owner_only in private
    assert "인물 사진" in family
    # 화면에 없는 레시피를 골라 보내도 서버가 다시 거절한다(미리 보기·제출 모두)
    r = action(client, heads["kid"], "studio/image", "preview", form={**FORM, "recipe": "image-gen:glamour"})
    assert r.status_code == 400
    tool.state["translate"] = TRANSLATED
    tool.save()
    assert action(client, heads["kid"], "studio/image", "preview", form=FORM).status_code == 200
    r = action(client, heads["kid"], "studio/image", "change", form={**FORM, "recipe": "image-gen:pilates"})
    assert r.status_code == 200
    assert action(client, heads["kid"], "studio/image/confirm", "submit").status_code == 400
    assert not tool.calls("submit")[1:]  # 거절된 요청은 도구로 가지 않았다(첫 줄은 미리 보기의 --dry-run)


def test_visibility_matrix(studio):
    client, tool = studio
    heads, ids = _people(client)
    rows = _sets(client, tool, ids)
    kid_set, shared, outside = rows["20261030-kid"], rows["20261030-shared"], rows["20261020-outside"]

    def history(who, scope):
        r = action(client, heads[who], "studio/history", "filter", form={"scope": scope})
        assert r.status_code == 200, r.text
        [screen_] = [e["screen"] for e in r.json()["effects"] if e["type"] == "render"]
        return {n["action"]["params"]["s"] for n in walk(screen_["body"]) if n.get("type") == "list_item"}

    # 만든 사람: 자기 것 둘 / 다른 가족: 공유한 것만 / 집주인: sfw 전체. 비공개(앱 밖) 세트는 가족 메뉴 어디에도 없다.
    assert history("kid", "mine") == {str(kid_set), str(shared)}
    assert history("mom", "mine") == set()
    assert history("mom", "shared") == {str(shared)}
    assert history("mom", "all") == set()  # '전체'는 집주인에게만 — 다른 사람이 보내면 내 기록으로
    assert history("owner", "all") == {str(kid_set), str(shared)}
    assert screen(client, heads["mom"], "studio/set", s=kid_set).status_code == 400
    assert screen(client, heads["mom"], "studio/set", s=shared).status_code == 200
    assert screen(client, heads["owner"], "studio/set", s=outside).status_code == 400  # 비공개 기록은 가족 메뉴로 안 열린다
    assert screen(client, heads["owner"], "studio.private/set", s=outside).status_code == 200
    private = _json(screen(client, heads["owner"], "studio.private/history"))
    assert "앱 밖" in private and "20261030-kid" not in private

    # 숨긴 장: 만든 사람도 회색 칸(링크 없음), 집주인은 회색 칸을 눌러 본다
    kid_view = screen(client, heads["kid"], "studio/set", s=kid_set).json()
    owner_view = screen(client, heads["owner"], "studio/set", s=kid_set).json()
    assert "i=p1_s102" not in json.dumps(kid_view)
    assert "자동으로 숨김" in json.dumps(kid_view, ensure_ascii=False)
    assert any(n.get("click", {}).get("params", {}).get("i") == "p1_s102" for n in walk(owner_view["body"]))
    hidden = _json(screen(client, heads["kid"], "studio/item", s=kid_set, i="p1_s102"))
    assert "자동으로 숨긴 장이에요" in hidden and "/api/studio/file" not in hidden
    # 공유를 바꿀 수 있는 사람: 만든 사람과 집주인
    assert action(client, heads["mom"], "studio/set", "share", params={"s": str(shared)}, form={"shared": False}).status_code == 400
    assert action(client, heads["kid"], "studio/set", "share", params={"s": str(kid_set)}, form={"shared": True}).status_code == 200
    assert history("mom", "shared") == {str(kid_set), str(shared)}
    # 화면에 실린 그림 링크는 그 사람 앞으로 서명돼 있고 경로가 없다
    links = [n["url"] for n in walk(kid_view["body"]) if n.get("type") == "image"]
    assert links and all(u.startswith("/api/studio/file?") and f"u={ids['kid']}" in u and "20261030" not in u for u in links)


def test_nsfw_only_tool_stays_out_of_family_menu(tmp_path):
    # 실제 두 도구의 모양(UP-88 확인 때): shorts-factory는 nsfw만 내놓고 명세에 없는 필드가 더 있다
    image_gen, shorts = FakeTool(tmp_path), FakeTool(tmp_path, "shorts-factory", SHORTS_CAPS)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=f"{image_gen.cli},{shorts.cli}", studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as client:
        heads, _ = _people(client)
        for page in ("studio", "studio/image"):
            family = _json(screen(client, heads["kid"], page))
            private = _json(screen(client, heads["owner"], f"{page}.private" if page == "studio" else "studio.private/image"))
            assert "shorts-factory" not in family and "Lustify" not in family
            assert ("shorts-factory" in private) if page == "studio" else ("Lustify 실사" in private)
        # 앱을 고쳐 보내도 가족 메뉴에서는 shorts-factory를 쓸 수 없다
        assert action(client, heads["kid"], "studio", "pod_up", args={"tool": "shorts-factory"}).status_code == 400
        r = action(client, heads["kid"], "studio/image", "preview", form={**FORM, "model": "shorts-factory:lustify"})
        assert r.status_code == 400 and not shorts.calls("submit")
        # 도구가 트랙을 거절하면(종료 코드 2, track_not_allowed) 그 문장을 보여 준다
        image_gen.state["fail"] = {"cmd": "submit", "error": "이 레시피는 비공개 트랙에서만 써요", "code": "track_not_allowed",
                                   "exit": 2}
        image_gen.state["translate"] = TRANSLATED
        image_gen.save()
        r = action(client, heads["kid"], "studio/image", "preview", form=FORM)
        assert r.status_code == 400 and "비공개 트랙에서만" in r.text


def test_crew_cannot_open_private_menu(studio):
    client, _ = studio
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "cap@example.com", "role_key": "captain"}, headers=owner)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    client.post("/api/admin/members", json={"email": "guest@example.com", "role_key": "visitor"}, headers=owner)
    for email in ("cap@example.com", "kid@example.com"):
        headers = login(client, email)
        assert screen(client, headers, "studio.private").status_code == 403
        assert screen(client, headers, "studio.private/history").status_code == 403
        assert screen(client, headers, "studio").status_code == 200
        keys = {m["key"] for m in client.get("/api/me", headers=headers).json()["menus"]}
        assert "studio" in keys and "studio.private" not in keys
    guest = login(client, "guest@example.com")
    assert screen(client, guest, "studio").status_code == 403
    assert {m["key"] for m in client.get("/api/me", headers=owner).json()["menus"]} >= {"studio", "studio.private"}


def test_deleted_image_shows_as_deleted(studio):
    client, tool = studio
    heads, ids = _people(client)
    rows = _sets(client, tool, ids)
    data = screen(client, heads["kid"], "studio/set", s=rows["20261030-kid"]).json()
    text = json.dumps(data, ensure_ascii=False)
    assert "삭제됨" in text and "i=p1_s103" not in text  # 지운 장은 링크를 만들지 않는다
    gone = _json(screen(client, heads["kid"], "studio/item", s=rows["20261030-kid"], i="p1_s103"))
    assert "삭제된 장이에요" in gone and "/api/studio/file" not in gone


def test_not_ready_tool_shows_placeholder(studio):
    # 도구가 계약을 안 내놓았으면 메뉴는 보이되 "도구 준비 중"(설계 3.1)
    client, tool = studio
    tool.state["capabilities"]["contract"] = "moonlet-media/0"
    tool.save()
    owner = login(client, OWNER)
    client.app.state.studio._caps.clear()
    assert "도구 준비 중" in _json(screen(client, owner, "studio"))
    assert "도구 준비 중" in _json(screen(client, owner, "studio/image"))


def test_home_shows_soon_rows_and_pod(studio):
    client, tool = studio
    heads, _ = _people(client)
    family = _json(screen(client, heads["kid"], "studio"))
    private = _json(screen(client, heads["owner"], "studio.private"))
    assert family.count("준비 중") == 2 and private.count("준비 중") == 3  # 영상·쇼츠(+ 비공개는 캐릭터)
    assert "캐릭터" not in family and "시간당 $0.69" in family and "26분 뒤 자동 꺼짐" in family
    r = action(client, heads["kid"], "studio", "pod_down", args={"tool": "image-gen"})
    assert r.status_code == 200 and tool.calls("pod")[-1]["args"][:2] == ["pod", "down"]
    tool.state["fail"] = {"cmd": "pod", "error": "만드는 중인 작업이 있어 끌 수 없어요", "code": "pod_busy", "exit": 5}
    tool.save()
    r = action(client, heads["kid"], "studio", "pod_down", args={"tool": "image-gen"})
    assert r.status_code == 400 and "끌 수 없어요" in r.text


def test_set_actions_more_redo_and_owner_only_edit(studio):
    client, tool = studio
    heads, ids = _people(client)
    rows = _sets(client, tool, ids)
    shared = str(rows["20261030-shared"])
    # 다른 가족은 남의 세트에 더 뽑을 수 없지만, 설정을 가져가 새 세트로 다시 만들 수는 있다
    assert action(client, heads["mom"], "studio/set", "more", params={"s": shared}).status_code == 400
    r = action(client, heads["mom"], "studio/set", "redo", params={"s": shared})
    assert r.status_code == 200, r.text
    req = tool.stdin("submit")[-1]
    assert (req["mode"], req["set"], req["track"], req["requested_by"]) == ("redo", None, "sfw", f"moonlet:{ids['mom']}")
    r = action(client, heads["kid"], "studio/set", "scene_more", params={"s": shared}, args={"scene": 1})
    assert r.status_code == 200, r.text
    req = tool.stdin("submit")[-1]
    assert (req["mode"], req["set"], len(req["scenes"])) == ("scene_more", "20261030-shared", 1)
    assert action(client, heads["mom"], "studio/set", "delete", params={"s": shared}).status_code == 400
    assert action(client, heads["kid"], "studio/set", "delete", params={"s": shared}).status_code == 200
    assert screen(client, heads["kid"], "studio/set", s=shared).status_code == 400  # 지운 세트


def test_item_variant_fills_form_with_fixed_seed(studio):
    client, tool = studio
    heads, ids = _people(client)
    rows = _sets(client, tool, ids)
    s = str(rows["20261030-kid"])
    r = action(client, heads["kid"], "studio/item", "variant", params={"s": s, "i": "p1_s101"})
    assert r.status_code == 200, r.text
    assert "이 seed로 변형" in _json(screen(client, heads["kid"], "studio/image"))
    assert action(client, heads["kid"], "studio/image", "preview", form={"scenes": "a corgi at night", "n": "1"}).status_code == 200
    assert action(client, heads["kid"], "studio/image/confirm", "submit").status_code == 200
    req = tool.stdin("submit")[-1]
    assert (req["mode"], req["source"], req["seed"]) == ("variant", {"set": "20261030-kid", "image": "p1_s101"}, 101)
    # 즐겨찾기 → 기록의 '즐겨찾기한 것만'
    assert action(client, heads["kid"], "studio/item", "favorite", params={"s": s, "i": "p1_s101"}).status_code == 200
    r = action(client, heads["kid"], "studio/history", "filter", form={"fav": True})
    [screen_] = [e["screen"] for e in r.json()["effects"] if e["type"] == "render"]
    assert {n["action"]["params"]["s"] for n in walk(screen_["body"]) if n.get("type") == "list_item"} == {s}
