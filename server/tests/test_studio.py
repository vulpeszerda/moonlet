"""미디어 스튜디오 화면·동작(ui/screens/studio.py) — 설계 AR-19 6절 PR-2 시험."""

import json

from sqlalchemy import select

from moonlet_server import tools
from moonlet_server.models import StudioSet, User

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app

from studio_fixtures import (
    SHORTS_CAPS, STAGE3_CAPS, VIDEO_CAPS, FakeTool, make_character_set, make_set, make_shorts_set, make_video_set,
)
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


def test_home_puts_make_menu_before_gpu_cards(studio):
    # 만들기 메뉴가 첫 화면에 오고 GPU 끄기·켜기 버튼은 그 아래에 둔다(#176)
    client, _ = studio
    heads, _ = _people(client)
    for head, menu in ((heads["kid"], "studio"), (heads["owner"], "studio.private")):
        text = _json(screen(client, head, menu))
        order = [text.index(s) for s in ('"이미지 생성"', '"기록"', '"GPU"', "시간당 $0.69")]
        assert order == sorted(order), menu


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


# ---- 2단계 영상(설계 AR-20 PR-B) ----


@pytest.fixture
def video_env(tmp_path):
    """1단계 image-gen + 2단계 shorts-factory(두 트랙 video_models). 원본 장은 image-gen 기록."""
    image_gen, shorts = FakeTool(tmp_path), FakeTool(tmp_path, "shorts-factory", VIDEO_CAPS)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=f"{image_gen.cli},{shorts.cli}", studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as client:
        heads, ids = _people(client)
        rows = _sets(client, image_gen, ids)  # kid 세트: p1_s101 ok · p1_s102 숨김 · p1_s103 지움
        clips = make_video_set("20261030-213010-kid-video", track="sfw", requested_by=f"moonlet:{ids['kid']}",
                               source={"tool": "image-gen", "set": "20261030-kid", "image": "p1_s101"})
        clips["scenes"] = [{"index": 1, "prompt": "the corgi shakes off the rain"}]
        shorts.state["sets"] = [clips]
        shorts.state["translate"] = {"items": [{"source": "코기가 몸을 털어요", "english": "the corgi shakes off the rain",
                                                "translated": True, "guard": {"ok": True}}]}
        shorts.save()
        with client.app.state.db.open() as session:
            tools.reconcile(session, "shorts-factory", [clips])
            rows["video"] = str(session.scalars(select(StudioSet).where(StudioSet.set_key == clips["set"])).one().id)
        yield client, image_gen, shorts, heads, ids, rows


VFORM = {"prompt": "코기가 몸을 털어요", "seconds": "3", "n": "2"}


def _nodes(r):
    assert r.status_code == 200, r.text
    return list(walk(r.json()["body"]))


def test_video_entry_only_when_tool_ready(video_env):
    client, image_gen, shorts, heads, ids, rows = video_env
    kid_set = rows["20261030-kid"]
    # 영상 도구 있음: 홈 "영상 생성"이 열리고, 장 상세에 [영상으로 만들기]
    home = _nodes(screen(client, heads["kid"], "studio"))
    entry = next(n for n in home if n.get("type") == "list_item" and n["headline"] == "영상 생성")
    assert entry["action"]["route"] == "studio/video"
    # 가족 홈 Pod 카드는 둘(이미지 image-gen, 영상 shorts-factory)
    assert {"GPU · image-gen", "GPU · shorts-factory"} <= {n.get("text") for n in home}
    item = _nodes(screen(client, heads["kid"], "studio/item", s=kid_set, i="p1_s101"))
    to_video = next(n for n in item if n.get("label") == "영상으로 만들기")
    assert to_video["action"] == {"type": "navigate", "route": "studio/video", "params": {"s": kid_set, "i": "p1_s101"}}
    # 숨긴 장은 집주인이 봐도 단추 없음
    hidden = _nodes(screen(client, heads["owner"], "studio/item", s=kid_set, i="p1_s102"))
    assert not any(n.get("label") == "영상으로 만들기" for n in hidden)
    # 영상 도구 없음(1단계 CLI: video_models 없음): "준비 중"·단추 없음·폼은 도구 준비 중
    shorts.state["capabilities"].pop("video_models")
    shorts.save()
    client.app.state.studio._caps.clear()
    home = _nodes(screen(client, heads["kid"], "studio"))
    entry = next(n for n in home if n.get("type") == "list_item" and n["headline"] == "영상 생성")
    assert entry["supporting"] == "준비 중" and "action" not in entry
    item = _nodes(screen(client, heads["kid"], "studio/item", s=kid_set, i="p1_s101"))
    assert not any(n.get("label") == "영상으로 만들기" for n in item)
    assert "도구 준비 중" in _json(screen(client, heads["kid"], "studio/video", s=kid_set, i="p1_s101"))


def test_video_submit_request_shape(video_env):
    client, image_gen, shorts, heads, ids, rows = video_env
    kid_set = rows["20261030-kid"]
    params = {"s": kid_set, "i": "p1_s101"}
    # 폼에 경로·트랙·원본을 넣어 보내도 무시한다 — 원본은 화면 params, 경로는 서버가 원본 도구에서 받는다
    form = {**VFORM, "track": "nsfw", "path": "/etc/passwd", "source": {"path": "/etc/passwd"}}
    r = action(client, heads["kid"], "studio/video", "preview", params=params, form=form)
    assert r.status_code == 200, r.text
    assert next(e for e in r.json()["effects"] if e["type"] == "navigate")["route"] == "studio/video/confirm"
    assert "the corgi shakes off the rain" in _json(screen(client, heads["kid"], "studio/video/confirm"))
    r = action(client, heads["kid"], "studio/video/confirm", "submit", form={"en:0": "the corgi shakes, slow push in", "path": "/x"})
    assert r.status_code == 200, r.text
    dry, real = shorts.stdin("submit")[-2:]
    assert dry["kind"] == real["kind"] == "video"
    assert (real["mode"], real["track"], real["set"], real["seconds"], real["model"]) == ("i2v", "sfw", None, 3, "wan22-i2v")
    assert real["scenes"] == [{"prompt": "the corgi shakes, slow push in", "n": 2}]
    assert real["requested_by"] == f"moonlet:{ids['kid']}"
    src = real["source"]
    assert (src["tool"], src["set"], src["image"]) == ("image-gen", "20261030-kid", "p1_s101")
    assert src["path"].startswith(str(image_gen.data_root)) and src["path"].endswith("p1_s101.png")  # 원본 도구 data_roots 안
    assert not image_gen.calls("submit")  # 영상은 영상 모델을 낸 도구로만
    # 원본 경로·프롬프트는 명령줄에 실리지 않는다(stdin으로만)
    assert all("p1_s101.png" not in " ".join(c["args"]) and "corgi" not in " ".join(c["args"]) for c in shorts.calls())
    # 새 세트는 영상(kind video)·낸 사람·메뉴 트랙으로
    nav = next(e for e in r.json()["effects"] if e["type"] == "navigate")
    with client.app.state.db.open() as session:
        made = session.get(StudioSet, int(nav["params"]["s"]))
    assert (made.kind, made.track, made.owner_id, made.tool) == ("video", "sfw", ids["kid"], "shorts-factory")
    # 비공개 메뉴에서는 nsfw 트랙으로
    with client.app.state.db.open() as session:
        private = session.scalars(select(StudioSet).where(StudioSet.set_key == "20261020-outside")).one().id
    r = action(client, heads["owner"], "studio.private/video", "preview", params={"s": str(private), "i": "p1_s101"}, form=VFORM)
    assert r.status_code == 200, r.text
    assert shorts.stdin("submit")[-1]["track"] == "nsfw"
    # 길이·후보 수는 모델·한도 안에서만
    assert action(client, heads["kid"], "studio/video", "preview", params=params, form={**VFORM, "seconds": "7"}).status_code == 400
    assert action(client, heads["kid"], "studio/video", "preview", params=params, form={**VFORM, "n": "8"}).status_code == 400


def test_video_source_rules(video_env):
    client, image_gen, shorts, heads, ids, rows = video_env
    kid_set, shared, outside = rows["20261030-kid"], rows["20261030-shared"], rows["20261020-outside"]

    def preview(who, menu, s, i):
        return action(client, heads[who], f"{menu}/video", "preview", params={"s": s, "i": i}, form=VFORM).status_code

    before = len(shorts.calls("submit"))
    assert preview("kid", "studio", kid_set, "p1_s102") == 400  # 숨긴 장
    assert preview("owner", "studio", kid_set, "p1_s102") == 400  # 집주인도 숨긴 장은 안 됨
    assert preview("kid", "studio", kid_set, "p1_s103") == 400  # 지운 장
    assert preview("mom", "studio", kid_set, "p1_s101") == 400  # 남의 공유 안 한 세트
    assert preview("owner", "studio", outside, "p1_s101") == 400  # 다른 트랙(비공개) 세트를 가족 메뉴로
    assert preview("owner", "studio.private", kid_set, "p1_s101") == 400  # 가족 세트를 비공개 메뉴로
    assert preview("kid", "studio", rows["video"], "v1_s1") == 400  # 영상은 원본이 될 수 없다
    assert len(shorts.calls("submit")) == before  # 거절된 요청은 도구로 가지 않았다
    assert preview("mom", "studio", shared, "p1_s101") == 200  # 공유된 세트는 다른 가족도
    # 폼 화면도 같은 규칙(숨긴 장으로 열면 오류)
    assert screen(client, heads["kid"], "studio/video", s=kid_set, i="p1_s102").status_code == 400
    # 원본 도구가 data_roots 밖 경로를 주면 거절
    image_gen.state["file_path"] = "/etc/hosts"
    image_gen.save()
    assert preview("kid", "studio", kid_set, "p1_s101") == 400
    # 원본 없이 열면 안내 + [기록 열기]
    other = _nodes(screen(client, heads["owner"], "studio.private/video"))
    assert any(n.get("label") == "기록 열기" for n in other)


def test_video_item_has_node_with_fallback(video_env):
    client, image_gen, shorts, heads, ids, rows = video_env
    nodes = _nodes(screen(client, heads["kid"], "studio/item", s=rows["video"], i="v1_s1"))
    [node] = [n for n in nodes if n.get("type") == "video"]
    assert "v=original" in node["url"] and "v=preview" in node["poster"] and f"u={ids['kid']}" in node["url"]
    assert (node["loop"], node["muted"], node["aspect"]) == (True, True, round(480 / 832, 4))
    fb = node["fallback"]
    assert fb["click"] == {"type": "open_url", "url": node["url"]}  # 같은 원본 링크를 브라우저로
    assert [c["type"] for c in fb["children"]] == ["image", "icon"] and fb["children"][0]["url"] == node["poster"]
    # 영상 상세에는 이미지용 동작이 없다
    labels = {n.get("label") for n in nodes}
    assert {"이 seed로 변형", "크기 바꿔 다시", "영상으로 만들기"}.isdisjoint(labels) and "원본 열기" in labels
    assert action(client, heads["kid"], "studio/item", "variant", params={"s": rows["video"], "i": "v1_s1"}).status_code == 400
    # 링크를 따라가면 mp4
    r = client.get(node["url"], headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4"


def test_video_set_actions(video_env):
    client, image_gen, shorts, heads, ids, rows = video_env
    v = rows["video"]
    nodes = _nodes(screen(client, heads["kid"], "studio/set", s=v))
    labels = {n.get("label") for n in nodes}
    assert {"이어서 더 뽑기", "전부 다시"} <= labels
    assert {"이 장면만 더", "설정 복사해 새로 만들기"}.isdisjoint(labels)
    # 원본 장 줄 → 원본 장 상세
    src = next(n for n in nodes if n.get("type") == "list_item" and n.get("supporting") == "이 장에서 시작했어요")
    assert src["action"]["params"] == {"s": rows["20261030-kid"], "i": "p1_s101"}
    r = action(client, heads["kid"], "studio/set", "more", params={"s": v})
    assert r.status_code == 200, r.text
    req = shorts.stdin("submit")[-1]
    assert (req["kind"], req["mode"], req["set"], req["source"], req["seconds"]) == ("video", "more", "20261030-213010-kid-video", None, 5)
    assert req["scenes"] == [{"prompt": "the corgi shakes off the rain", "n": 2}]
    r = action(client, heads["kid"], "studio/set", "redo", params={"s": v})
    assert r.status_code == 200 and shorts.stdin("submit")[-1]["mode"] == "redo"
    assert action(client, heads["kid"], "studio/set", "scene_more", params={"s": v}, args={"scene": 1}).status_code == 400
    assert action(client, heads["kid"], "studio/set", "copy", params={"s": v}).status_code == 400
    assert not image_gen.calls("submit")


# ---- 3단계(설계 AR-23 PR-A): 화면이 모르는 종류는 이미지로 섞지 않는다 ----


def test_unknown_kinds_stay_out_of_history(tmp_path):
    shorts = FakeTool(tmp_path, "shorts-factory", STAGE3_CAPS)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=str(shorts.cli), studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as client:
        heads, ids = _people(client)
        image_set = make_set("20261030-owner-image")  # 앱 밖 → 비공개
        outside_shorts = make_shorts_set("ai-consciousness", final=True)  # 앱 밖 쇼츠 → 비공개
        family_shorts = make_shorts_set("20261031-101500-kid", track="sfw", requested_by=f"moonlet:{ids['kid']}")
        char = make_character_set("mina")
        shorts.state["sets"] = [image_set, outside_shorts, family_shorts, char]
        shorts.save()
        with client.app.state.db.open() as session:
            tools.reconcile(session, "shorts-factory", shorts.state["sets"])
            rows = {r.set_key: str(r.id) for r in session.scalars(select(StudioSet))}

        def listed(who, route):
            return {n["action"]["params"]["s"] for n in _nodes(screen(client, heads[who], route))
                    if n.get("type") == "list_item" and n.get("action", {}).get("route", "").endswith("/set")}

        assert listed("owner", "studio.private/history") == {rows["20261030-owner-image"]}
        assert listed("kid", "studio/history") == set()
        private_home = _json(screen(client, heads["owner"], "studio.private"))
        assert "char.mina" not in private_home
        assert "이미지 3장" not in _json(screen(client, heads["owner"], "studio.private/history"))
        # 쇼츠(PR-B부터)는 기록에 "쇼츠"로 나오고 쇼츠 프로젝트 화면으로 연다. 캐릭터는 기록에 없다.
        shown = {n["action"]["params"]["s"]: n for n in _nodes(screen(client, heads["owner"], "studio.private/history"))
                 if n.get("type") == "list_item"}
        assert set(shown) == {rows["20261030-owner-image"], rows["ai-consciousness"]}
        assert shown[rows["ai-consciousness"]]["action"]["route"] == "studio.private/shorts/project"
        assert shown[rows["ai-consciousness"]]["supporting"].startswith("쇼츠 · 씬 3개")
        # 세트·장 화면으로 열면 "볼 수 없는 기록"(엉뚱한 [이 seed로 변형] 단추가 뜨지 않게)
        for who, menu, key, image_ in (("owner", "studio.private", "ai-consciousness", "k1"),
                                       ("owner", "studio.private", "char.mina", "r1"),
                                       ("kid", "studio", "20261031-101500-kid", "draft")):
            for route, params in (("set", {"s": rows[key]}), ("item", {"s": rows[key], "i": image_})):
                r = screen(client, heads[who], f"{menu}/{route}", **params)
                assert r.status_code == 400 and "볼 수 없는 기록" in r.text
        # 영상 원본으로도 못 쓴다
        r = action(client, heads["owner"], "studio.private/video", "preview",
                   params={"s": rows["char.mina"], "i": "r1"}, form=VFORM)
        assert r.status_code == 400


# ---- 3단계 쇼츠 화면(설계 AR-23 PR-B) ----


@pytest.fixture
def shorts_env(tmp_path):
    """1단계 image-gen + 3단계 shorts-factory. 가족 kid의 쇼츠(키프레임 차례), 집주인 비공개 쇼츠, 앱 밖 옛 쇼츠."""
    image_gen, shorts = FakeTool(tmp_path), FakeTool(tmp_path, "shorts-factory", STAGE3_CAPS)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=f"{image_gen.cli},{shorts.cli}", studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as client:
        heads, ids = _people(client)
        kid = make_shorts_set("20261031-101500-kid", track="sfw", requested_by=f"moonlet:{ids['kid']}", title="비 오는 밤 코기")
        own = make_shorts_set("20261031-120000-own", track="nsfw", requested_by=f"moonlet:{ids['owner']}", style="lustify")
        old = make_shorts_set("ai-consciousness", final=True, legacy=True)
        shorts.state["sets"] = [kid, own, old]
        shorts.state["submit"] = {"job": "j_short01", "set": kid["set"], "position": 0,
                                  "estimate": {"images": 1, "seconds": 40, "pod_boot_seconds": 300, "pod_state": "off"}}
        shorts.save()
        with client.app.state.db.open() as session:
            tools.reconcile(session, "shorts-factory", shorts.state["sets"])
            rows = {r.set_key: str(r.id) for r in session.scalars(select(StudioSet))}
        yield client, shorts, heads, ids, rows


SCRIPT = {"title": "비 오는 밤 골목 카페", "script": "비 오는 밤, 골목 끝 작은 카페에 코기가 들어온다.", "seconds": "30",
          "style": "illust"}


def test_shorts_entry_only_when_tool_ready(shorts_env):
    client, shorts, heads, ids, rows = shorts_env
    home = _nodes(screen(client, heads["kid"], "studio"))
    entry = next(n for n in home if n.get("type") == "list_item" and n["headline"] == "쇼츠 제작")
    assert entry["action"]["route"] == "studio/shorts"
    listed = _nodes(screen(client, heads["kid"], "studio/shorts"))
    assert [n["action"]["params"]["s"] for n in listed if n.get("type") == "list_item"] == [rows["20261031-101500-kid"]]
    assert any(n.get("label") == "새 쇼츠" for n in listed)
    private = _json(screen(client, heads["owner"], "studio.private"))
    assert private.count("준비 중") == 0  # 영상·쇼츠·캐릭터 모두 열림
    # 도구가 kinds에 shorts를 안 내면 "준비 중" 그대로, 목록·대본 화면은 도구 준비 중
    shorts.state["capabilities"]["kinds"] = ["image", "video"]
    shorts.save()
    client.app.state.studio._caps.clear()
    entry = next(n for n in _nodes(screen(client, heads["kid"], "studio"))
                 if n.get("type") == "list_item" and n["headline"] == "쇼츠 제작")
    assert entry["supporting"] == "준비 중" and "action" not in entry
    assert "도구 준비 중" in _json(screen(client, heads["kid"], "studio/shorts"))
    assert "도구 준비 중" in _json(screen(client, heads["kid"], "studio/shorts/script"))


def test_shorts_new_request_shape(shorts_env):
    client, shorts, heads, ids, rows = shorts_env
    form = _nodes(screen(client, heads["kid"], "studio/shorts/script"))
    style_chips = next(n for n in form if n.get("type") == "chips" and n["id"] == "style")
    assert [o["value"] for o in style_chips["options"]] == ["illust", "photo"]  # 가족 메뉴: audience=family 화풍만
    assert not any(n.get("type") == "chips" and n["id"] == "cast" for n in form)  # 가족 폼에는 캐릭터 칩이 없다
    shorts.state["submit"] = {"job": "j_short02", "set": "20261031-130000-new", "position": 0, "estimate": None}
    shorts.save()
    # 폼에 트랙·캐릭터·owner 화풍을 넣어 보내도: 트랙은 메뉴, 캐릭터는 버린다
    r = action(client, heads["kid"], "studio/shorts/script", "submit", form={**SCRIPT, "track": "nsfw", "cast": ["mina"]})
    assert r.status_code == 200, r.text
    req = shorts.stdin("submit")[-1]
    assert (req["kind"], req["mode"], req["track"], req["set"], req["seconds"], req["style"], req["cast"]) == (
        "shorts", "new", "sfw", None, 30, "illust", [])
    assert req["requested_by"] == f"moonlet:{ids['kid']}" and req["script"] == SCRIPT["script"]
    nav = next(e for e in r.json()["effects"] if e["type"] == "navigate")
    assert nav["route"] == "studio/shorts/project"
    with client.app.state.db.open() as session:
        made = session.get(StudioSet, int(nav["params"]["s"]))
        assert (made.kind, made.track, made.owner_id, made.title) == ("shorts", "sfw", ids["kid"], SCRIPT["title"])
    # owner 화풍은 가족 메뉴에서 거절(도구로 안 감)
    before = len(shorts.calls("submit"))
    r = action(client, heads["kid"], "studio/shorts/script", "submit", form={**SCRIPT, "style": "lustify"})
    assert r.status_code == 400 and len(shorts.calls("submit")) == before
    assert "lustify" not in _json(screen(client, heads["kid"], "studio/shorts/script"))
    # 비공개 메뉴: owner 화풍과 nsfw 캐릭터(tracks 없는 bella도 nsfw로 본다), 모르는 이름은 버린다
    private = _nodes(screen(client, heads["owner"], "studio.private/shorts/script"))
    cast = next(n for n in private if n.get("type") == "chips" and n["id"] == "cast")
    assert [o["value"] for o in cast["options"]] == ["mina", "bella"]
    r = action(client, heads["owner"], "studio.private/shorts/script", "submit",
               form={**SCRIPT, "style": "lustify", "cast": ["mina", "zed"]})
    assert r.status_code == 200, r.text
    req = shorts.stdin("submit")[-1]
    assert (req["track"], req["style"], req["cast"]) == ("nsfw", "lustify", ["mina"])
    # 대본은 명령줄에 실리지 않는다
    assert all("골목" not in " ".join(c["args"]) for c in shorts.calls())


def test_shorts_next_step_card(shorts_env):
    client, shorts, heads, ids, rows = shorts_env
    s = rows["20261031-101500-kid"]
    project = shorts.state["sets"][0]

    def card_buttons():
        return [n for n in _nodes(screen(client, heads["kid"], "studio/shorts/project", s=s))
                if n.get("type") == "button" and n.get("label") in ("내레이션 입히기", "키프레임 만들기", "클립 만들기", "완성하기")]

    cases = [
        ({"scenes": "done", "narration": "todo", "keyframes": "blocked", "clips": "blocked", "edit": "blocked"}, "내레이션 입히기"),
        ({"scenes": "done", "narration": "done", "keyframes": "todo", "clips": "blocked", "edit": "blocked"}, "키프레임 만들기"),
        ({"scenes": "done", "narration": "done", "keyframes": "done", "clips": "todo", "edit": "todo"}, "클립 만들기"),
        ({"scenes": "done", "narration": "stale", "keyframes": "done", "clips": "done", "edit": "todo"}, "내레이션 입히기"),
        ({"scenes": "done", "narration": "done", "keyframes": "done", "clips": "done", "edit": "stale"}, "완성하기"),
    ]
    for states, label in cases:
        project["steps"] = {k: {"state": v} for k, v in states.items()}
        shorts.save()
        [b] = card_buttons()
        assert b["label"] == label and b.get("enabled") is not False, (states, b)
    # Pod을 쓰는 단계는 예상 시간·GPU 켜기를 확인창으로
    project["steps"]["clips"] = {"state": "todo", "scenes": [1, 2, 3]}
    project["steps"]["edit"] = {"state": "blocked"}
    shorts.state["pod"]["state"] = "off"
    shorts.save()
    [b] = card_buttons()
    assert b["label"] == "클립 만들기" and "클립 3개 · 약 4분 + GPU 켜기 약 4분" in b["action"]["confirm"]
    r = action(client, heads["kid"], "studio/shorts/project", "step", params={"s": s}, args={"step": "clips"})
    assert r.status_code == 200, r.text
    req = shorts.stdin("submit")[-1]
    assert (req["kind"], req["mode"], req["set"], req["only"], req["track"]) == ("shorts", "clips", project["set"], None, "sfw")
    # 작업이 돌고 있으면 단추가 꺼진다
    shorts.state["jobs"] = {"jobs": [{"job": "j_short01", "set": project["set"], "kind": "shorts", "step": "clips",
                                      "status": "running", "progress": {"done": 1, "total": 3}}]}
    shorts.save()
    [b] = card_buttons()
    assert b["enabled"] is False
    nodes = _nodes(screen(client, heads["kid"], "studio/shorts/project", s=s))
    assert any(n.get("text") == "클립 만들기 중 · 3개 중 1개" for n in nodes)
    assert next(n for n in nodes if n.get("label") == "씬 더하기")["enabled"] is False
    # 다 끝났으면 단추 없이 "완성됐어요"
    shorts.state["jobs"] = {"jobs": []}
    project["steps"] = {k: {"state": "done"} for k in states}
    shorts.save()
    assert card_buttons() == [] and "완성됐어요" in _json(screen(client, heads["kid"], "studio/shorts/project", s=s))
    # 알 수 없는 단계는 거절
    assert action(client, heads["kid"], "studio/shorts/project", "step", params={"s": s}, args={"step": "new"}).status_code == 400


def test_shorts_scene_save_and_guard(shorts_env):
    client, shorts, heads, ids, rows = shorts_env
    s = rows["20261031-101500-kid"]
    project = shorts.state["sets"][0]
    params = {"s": s, "scene": "2"}
    page = _nodes(screen(client, heads["kid"], "studio/shorts/scene", **params))
    assert {n["id"] for n in page if n.get("type") == "text_field"} == {"narration", "caption", "picture", "motion"}
    assert any("영어로 옮긴 것: scene 2 keyframe" == n.get("text") for n in page)
    # 바꾼 칸만 보낸다(내레이션은 그대로)
    form = {"narration": "2번째 장면 내레이션", "caption": "창가 자리", "picture": "창가에 앉은 코기", "motion": ""}
    r = action(client, heads["kid"], "studio/shorts/scene", "save", params=params, form=form)
    assert r.status_code == 200, r.text
    req = shorts.stdin("shorts-update")[-1]
    assert (req["track"], req["set"], req["requested_by"]) == ("sfw", project["set"], f"moonlet:{ids['kid']}")
    assert req["scenes"] == [{"id": 2, "caption": "창가 자리", "picture": "창가에 앉은 코기"}]
    assert all("코기" not in " ".join(c["args"]) for c in shorts.calls())
    # guard에 걸리면(종료 코드 3) 오류 문장과 그 씬 — 저장 안 됨(도구가 전부 아니면 전무)
    shorts.state["fail"] = {"cmd": "shorts-update", "error": "가족 메뉴에서 쓸 수 없는 말이 있어요", "code": "guard_blocked",
                            "exit": 3}
    shorts.save()
    r = action(client, heads["kid"], "studio/shorts/scene", "save", params=params, form={**form, "caption": "다른 자막"})
    assert r.status_code == 400 and "쓸 수 없는 말" in r.text and "씬 2" in r.text
    shorts.state.pop("fail")
    shorts.save()
    # 바뀐 것이 없으면 도구를 부르지 않는다
    n = len(shorts.calls("shorts-update"))
    r = action(client, heads["kid"], "studio/shorts/scene", "save", params=params,
               form={k: project["scenes"][1][k] for k in ("narration", "caption", "picture", "motion")})
    assert r.status_code == 200 and len(shorts.calls("shorts-update")) == n
    # 이 씬만 키프레임 다시 · 씬 지우기 · 씬 더하기
    r = action(client, heads["kid"], "studio/shorts/scene", "again", params=params, args={"step": "keyframes"})
    assert r.status_code == 200 and (shorts.stdin("submit")[-1]["mode"], shorts.stdin("submit")[-1]["only"]) == ("keyframes", [2])
    r = action(client, heads["kid"], "studio/shorts/scene", "remove", params=params)
    assert r.status_code == 200 and shorts.stdin("shorts-update")[-1]["scenes"] == [{"id": 2, "delete": True}]
    shorts.state["shorts-update"] = dict(project, scenes=project["scenes"] + [dict(project["scenes"][0], id=9, index=4)])
    shorts.save()
    r = action(client, heads["kid"], "studio/shorts/project", "add_scene", params={"s": s})
    assert r.status_code == 200, r.text
    assert shorts.stdin("shorts-update")[-1]["scenes"] == [{"id": None, "after": 3}]
    nav = next(e for e in r.json()["effects"] if e["type"] == "navigate")
    assert (nav["route"], nav["params"]["scene"]) == ("studio/shorts/scene", "9")  # 화면 params는 문자열


def test_shorts_visibility_and_edit_rights(shorts_env):
    client, shorts, heads, ids, rows = shorts_env
    s, own = rows["20261031-101500-kid"], rows["20261031-120000-own"]
    # 가족 A(kid)의 쇼츠를 B(mom)는 못 본다 → 공유하면 보기만
    assert screen(client, heads["mom"], "studio/shorts/project", s=s).status_code == 400
    assert action(client, heads["kid"], "studio/shorts/project", "share", params={"s": s}, form={"shared": True}).status_code == 200
    page = _nodes(screen(client, heads["mom"], "studio/shorts/project", s=s))
    labels = {n.get("label") for n in page}
    assert {"키프레임 만들기", "씬 더하기", "대본 고치기", "쇼츠 지우기"}.isdisjoint(labels)
    assert "만든 사람이 다음 단계를 진행해요" in _json(screen(client, heads["mom"], "studio/shorts/project", s=s))
    scene = _nodes(screen(client, heads["mom"], "studio/shorts/scene", s=s, scene="1"))
    assert not any(n.get("type") == "text_field" for n in scene) and "저장" not in {n.get("label") for n in scene}
    for route, name, args in (("studio/shorts/project", "step", {"step": "keyframes"}), ("studio/shorts/project", "delete", {}),
                              ("studio/shorts/project", "add_scene", {})):
        assert action(client, heads["mom"], route, name, params={"s": s}, args=args).status_code == 400
    assert action(client, heads["mom"], "studio/shorts/scene", "save", params={"s": s, "scene": "1"},
                  form={"caption": "x"}).status_code == 400
    assert screen(client, heads["mom"], "studio/shorts/script", s=s).status_code == 400
    # 가족 공유 목록에 나온다
    r = action(client, heads["mom"], "studio/shorts", "filter", form={"scope": "shared"})
    [screen_] = [e["screen"] for e in r.json()["effects"] if e["type"] == "render"]
    assert {n["action"]["params"]["s"] for n in walk(screen_["body"]) if n.get("type") == "list_item"} == {s}
    # 집주인은 가족 쇼츠를 다 보고 고칠 수 있다
    assert "키프레임 만들기" in {n.get("label") for n in _nodes(screen(client, heads["owner"], "studio/shorts/project", s=s))}
    # 비공개 쇼츠는 가족 메뉴로 안 열리고, 가족 쇼츠는 비공개 메뉴로 안 열린다
    for route in ("studio/shorts/project", "studio/shorts/scene"):
        r = screen(client, heads["owner"], route, s=own, scene="1")
        assert r.status_code == 400 and "볼 수 없는 기록" in r.text
    assert screen(client, heads["owner"], "studio.private/shorts/project", s=s).status_code == 400
    assert screen(client, heads["owner"], "studio.private/shorts/project", s=own).status_code == 200
    # 쇼츠는 이미지 세트 화면으로도 안 열린다
    assert screen(client, heads["kid"], "studio/set", s=s).status_code == 400


def test_shorts_legacy_is_view_only(shorts_env):
    client, shorts, heads, ids, rows = shorts_env
    old = rows["ai-consciousness"]
    assert screen(client, heads["kid"], "studio/shorts/project", s=old).status_code == 400  # 앱 밖은 비공개
    page = _nodes(screen(client, heads["owner"], "studio.private/shorts/project", s=old))
    [movie] = [n for n in page if n.get("type") == "video"]
    assert "i=final" in movie["url"] and movie["muted"] is False  # 완성 영상(내레이션 소리 있음)
    labels = {n.get("label") for n in page if n.get("type") == "button"}
    assert labels == set()  # 단계·고치기·지우기 단추 없음
    assert not any(n.get("type") == "status" for n in page)  # 단계 막대도 없다
    items = [n for n in page if n.get("type") == "list_item"]
    assert len(items) == 3 and all("action" not in n for n in items)
    assert action(client, heads["owner"], "studio.private/shorts/project", "step", params={"s": old},
                  args={"step": "edit"}).status_code == 400
    assert screen(client, heads["owner"], "studio.private/shorts/script", s=old).status_code == 400


# ---- 3단계 캐릭터 화면(설계 AR-23 PR-C): 비공개 메뉴에만 ----


@pytest.fixture
def char_env(tmp_path):
    """image-gen(집주인 비공개 이미지 세트 장 12개 + 가족 세트) + 3단계 shorts-factory(캐릭터 7장·8장짜리)."""
    image_gen, shorts = FakeTool(tmp_path), FakeTool(tmp_path, "shorts-factory", STAGE3_CAPS)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=f"{image_gen.cli},{shorts.cli}", studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as client:
        heads, ids = _people(client)
        rows = _sets(client, image_gen, ids)  # kid 세트(sfw) · 20261020-outside(집주인 비공개)
        faces = make_set("20261031-090000-face", images=12)
        faces["images"][1]["hidden"] = {"label": "exposed"}  # 숨긴 장도 담을 수 있다
        image_gen.state["sets"].append(faces)
        image_gen.save()
        shorts.state["sets"] = [make_character_set("seven", refs=7), make_character_set("eight", refs=8)]
        shorts.state["submit"] = {"job": None, "set": "char.mina", "position": None, "estimate": None}
        shorts.save()
        with client.app.state.db.open() as session:
            tools.reconcile(session, "image-gen", [faces])
            tools.reconcile(session, "shorts-factory", shorts.state["sets"])
            rows = {r.set_key: str(r.id) for r in session.scalars(select(StudioSet))}
        yield client, image_gen, shorts, heads, ids, rows


def test_character_routes_only_in_private_menu(char_env):
    client, image_gen, shorts, heads, ids, rows = char_env
    from moonlet_server.ui.registry import SCREENS
    for route in ("characters", "character", "character/new"):
        assert f"studio/{route}" not in SCREENS and f"studio.private/{route}" in SCREENS
        assert screen(client, heads["owner"], f"studio/{route}").status_code == 404
    # 가족 메뉴: 홈에 캐릭터 줄 없음 · 이미지 폼에 캐릭터 칩 없음 · 장 상세에 [캐릭터 재료에 담기] 없음
    assert "캐릭터" not in _json(screen(client, heads["kid"], "studio"))
    assert not any(n.get("id") == "character" for n in _nodes(screen(client, heads["owner"], "studio/image")))
    family_item = _nodes(screen(client, heads["owner"], "studio/item", s=rows["20261030-kid"], i="p1_s101"))
    assert "캐릭터 재료에 담기" not in {n.get("label") for n in family_item}
    assert action(client, heads["owner"], "studio/item", "basket",
                  params={"s": rows["20261030-kid"], "i": "p1_s101"}).status_code == 404
    # 비공개 메뉴에는 있다
    home = _nodes(screen(client, heads["owner"], "studio.private"))
    assert next(n for n in home if n.get("headline") == "캐릭터")["action"]["route"] == "studio.private/characters"
    private_item = _nodes(screen(client, heads["owner"], "studio.private/item", s=rows["20261031-090000-face"], i="p1_s101"))
    assert "캐릭터 재료에 담기" in {n.get("label") for n in private_item}
    listed = _nodes(screen(client, heads["owner"], "studio.private/characters"))
    assert {n["headline"] for n in listed if n.get("type") == "list_item"} == {"seven", "eight"}
    # 가족은 비공개 메뉴 자체를 못 연다
    assert screen(client, heads["kid"], "studio.private/characters").status_code == 403
    # 캐릭터 도구가 없으면 "준비 중"
    shorts.state["capabilities"]["kinds"] = ["image", "video", "shorts"]
    shorts.save()
    client.app.state.studio._caps.clear()
    home = _nodes(screen(client, heads["owner"], "studio.private"))
    assert next(n for n in home if n.get("headline") == "캐릭터")["supporting"] == "준비 중"
    assert "캐릭터 재료에 담기" not in {n.get("label") for n in _nodes(screen(
        client, heads["owner"], "studio.private/item", s=rows["20261031-090000-face"], i="p1_s101"))}


def test_character_new_from_basket(char_env):
    client, image_gen, shorts, heads, ids, rows = char_env
    face = rows["20261031-090000-face"]
    assert "기록 열기" in _json(screen(client, heads["owner"], "studio.private/character/new"))  # 빈 바구니
    for i in ("p1_s101", "p1_s102", "p1_s103", "p1_s103"):  # 숨긴 p1_s102도, 같은 장은 한 번만
        r = action(client, heads["owner"], "studio.private/item", "basket", params={"s": face, "i": i})
        assert r.status_code == 200, r.text
    assert "이미 담았어요 (3장)" in r.text
    page = _nodes(screen(client, heads["owner"], "studio.private/character/new"))
    assert sum(1 for n in page if n.get("label") == "빼기") == 3
    # 이름이 형식에 안 맞으면 거절(도구로 안 감)
    form = {"name": "Mina!", "title": "미나", "description": "긴 생머리"}
    assert action(client, heads["owner"], "studio.private/character/new", "submit", form=form).status_code == 400
    assert not shorts.calls("submit")
    r = action(client, heads["owner"], "studio.private/character/new", "submit", form={**form, "name": "mina", "path": "/etc/x"})
    assert r.status_code == 200, r.text
    [req] = shorts.stdin("submit")
    assert (req["kind"], req["mode"], req["track"], req["name"], req["title"]) == ("character", "new", "nsfw", "mina", "미나")
    assert req["requested_by"] == f"moonlet:{ids['owner']}"
    assert [(x["tool"], x["set"], x["image"]) for x in req["refs"]] == [
        ("image-gen", "20261031-090000-face", i) for i in ("p1_s101", "p1_s102", "p1_s103")]
    assert all(x["path"].startswith(str(image_gen.data_root)) and x["path"].endswith(".png") for x in req["refs"])
    assert all("data-image-gen" not in " ".join(c["args"]) for c in shorts.calls())  # 경로는 stdin으로만
    nav = next(e for e in r.json()["effects"] if e["type"] == "navigate")
    assert nav["route"] == "studio.private/character"
    with client.app.state.db.open() as session:
        made = session.get(StudioSet, int(nav["params"]["s"]))
        assert (made.kind, made.track, made.status, made.set_key) == ("character", "nsfw", "ready", "char.mina")
    assert "기록 열기" in _json(screen(client, heads["owner"], "studio.private/character/new"))  # 바구니를 비웠다
    # 20장까지만: 20장을 담고 21장째는 거절
    for n in range(1, 13):
        action(client, heads["owner"], "studio.private/item", "basket", params={"s": face, "i": f"p1_s{100 + n}"})
    with client.app.state.db.open() as session:
        more = make_set("20261031-091000-face2", images=10)
        image_gen.state["sets"].append(more)
        image_gen.save()
        tools.reconcile(session, "image-gen", [more])
        face2 = str(session.scalars(select(StudioSet).where(StudioSet.set_key == more["set"])).one().id)
    for n in range(1, 9):
        assert action(client, heads["owner"], "studio.private/item", "basket",
                      params={"s": face2, "i": f"p1_s{100 + n}"}).status_code == 200
    r = action(client, heads["owner"], "studio.private/item", "basket", params={"s": face2, "i": "p1_s109"})
    assert r.status_code == 400 and "20장까지" in r.text
    # [빼기]
    r = action(client, heads["owner"], "studio.private/character/new", "drop", args={"s": int(face), "i": "p1_s101"})
    assert r.status_code == 200
    assert sum(1 for n in _nodes(screen(client, heads["owner"], "studio.private/character/new")) if n.get("label") == "빼기") == 19


def test_character_train_needs_enough_refs(char_env):
    client, image_gen, shorts, heads, ids, rows = char_env
    seven, eight = rows["char.seven"], rows["char.eight"]

    def train_button(s):
        return next(n for n in _nodes(screen(client, heads["owner"], "studio.private/character", s=s))
                    if n.get("label") in ("LoRA 학습", "LoRA 다시 학습"))

    assert train_button(seven)["enabled"] is False
    assert action(client, heads["owner"], "studio.private/character", "train", params={"s": seven}).status_code == 400
    assert not shorts.calls("submit")
    button_ = train_button(eight)
    assert button_["enabled"] is True and "LoRA 학습" in button_["action"]["confirm"]
    shorts.state["submit"] = {"job": "j_train01", "set": "char.eight", "position": 0, "estimate": None}
    shorts.save()
    r = action(client, heads["owner"], "studio.private/character", "train", params={"s": eight})
    assert r.status_code == 200, r.text
    [req] = shorts.stdin("submit")
    assert (req["kind"], req["mode"], req["track"], req["set"]) == ("character", "train", "nsfw", "char.eight")
    # 학습 중이면 단추가 꺼진다
    shorts.state["jobs"] = {"jobs": [{"job": "j_train01", "set": "char.eight", "kind": "character", "step": "train",
                                      "status": "running", "progress": {"done": 0, "total": 1}}]}
    shorts.save()
    assert train_button(eight)["enabled"] is False
    # 캐릭터는 이미지 세트·장 화면으로 열리지 않는다
    assert screen(client, heads["owner"], "studio.private/set", s=eight).status_code == 400


def test_character_use_button_above_refs(char_env):
    # moonlet #973: [이 캐릭터로 이미지 만들기]는 트리거 다음, 참고 이미지 격자 위 — LoRA 절·지우기는 그 아래 그대로
    client, image_gen, shorts, heads, ids, rows = char_env
    body = _nodes(screen(client, heads["owner"], "studio.private/character", s=rows["char.eight"]))
    use = next(i for i, n in enumerate(body) if n.get("label") == "이 캐릭터로 이미지 만들기")
    trigger = next(i for i, n in enumerate(body) if str(n.get("text", "")).startswith("트리거:"))
    grid = next(i for i, n in enumerate(body) if n.get("type") == "row" and n.get("wrap"))
    lora = next(i for i, n in enumerate(body) if str(n.get("text", "")).startswith("LoRA를 학습하면"))
    train = next(i for i, n in enumerate(body) if n.get("label") in ("LoRA 학습", "LoRA 다시 학습"))
    delete = next(i for i, n in enumerate(body) if n.get("label") == "캐릭터 지우기")
    assert trigger < use < grid < lora < train < delete


def test_image_form_character_chip_private_only(char_env):
    client, image_gen, shorts, heads, ids, rows = char_env
    image_gen.state["translate"] = shorts.state["translate"] = TRANSLATED
    image_gen.save()
    shorts.save()
    # [이 캐릭터로 이미지 만들기] → 비공개 이미지 폼이 캐릭터를 낸 도구의 모델과 그 캐릭터로 채워진다
    r = action(client, heads["owner"], "studio.private/character", "use", params={"s": rows["char.eight"]})
    assert next(e for e in r.json()["effects"] if e["type"] == "navigate")["route"] == "studio.private/image"
    form = _nodes(screen(client, heads["owner"], "studio.private/image"))
    chip = next(n for n in form if n.get("type") == "chips" and n["id"] == "character")
    assert [o["value"] for o in chip["options"]] == ["", "mina", "bella"] and chip["value"] == ""  # eight는 도구 목록에 없다
    private = {"model": "shorts-factory:lustify", "scenes": "a woman in a cafe", "n": "1", "size": "portrait", "character": "mina"}
    assert action(client, heads["owner"], "studio.private/image", "preview", form=private).status_code == 200
    assert action(client, heads["owner"], "studio.private/image/confirm", "submit").status_code == 200
    assert shorts.stdin("submit")[-1]["character"] == "mina"
    # 모르는 캐릭터 이름은 싣지 않는다
    assert action(client, heads["owner"], "studio.private/image", "preview", form={**private, "character": "zed"}).status_code == 200
    assert "character" not in shorts.stdin("submit")[-1]
    # 가족 폼: 칩도 값도 없다(보내도 버린다)
    assert not any(n.get("id") == "character" for n in _nodes(screen(client, heads["kid"], "studio/image")))
    r = action(client, heads["kid"], "studio/image", "preview", form={**FORM, "character": "mina"})
    assert r.status_code == 200, r.text
    assert "character" not in image_gen.stdin("submit")[-1]


def test_history_kind_chips(video_env):
    client, image_gen, shorts, heads, ids, rows = video_env

    def shown(kind):
        r = action(client, heads["kid"], "studio/history", "filter", form={"scope": "mine", "kind": kind})
        assert r.status_code == 200, r.text
        [screen_] = [e["screen"] for e in r.json()["effects"] if e["type"] == "render"]
        return {n["action"]["params"]["s"]: n["supporting"] for n in walk(screen_["body"]) if n.get("type") == "list_item"}

    assert set(shown("")) == {rows["20261030-kid"], rows["20261030-shared"], rows["video"]}
    assert set(shown("image")) == {rows["20261030-kid"], rows["20261030-shared"]}
    videos = shown("video")
    assert set(videos) == {rows["video"]} and videos[rows["video"]].startswith("영상 2개")
