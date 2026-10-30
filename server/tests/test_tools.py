"""미디어 도구 어댑터(tools.py)·기록 들이기·서명 파일 링크 — 설계 AR-19 6절 PR-1 시험."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from moonlet_server import tools
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.models import RolePermission, StudioSet, User

from studio_fixtures import VIDEO_CAPS, FakeTool, make_video_set
from test_api import OWNER, FakeGoogle, login
from test_ui import screen

def make_set(key, images=2, **kw):
    return {
        "set": key, "track": None, "kind": "image", "title": key, "created_at": "2026-10-20T16:25:06+09:00",
        "recipe": None, "variant": None, "model": "moss-fast", "requested_by": None, "legacy": False, "jobs": [],
        "scenes": [{"index": 1, "prompt": "a corgi"}],
        "images": [{"image": f"p1_s{n}", "scene": 1, "seed": n, "state": "ok", "hidden": None} for n in range(1, images + 1)],
        **kw,
    }


# 지금 ~/Pictures/image-gen의 14건과 같은 모양: meta.json 있는 13개 + meta.json 없는 옛 폴더 하나(legacy)
OLD_SETS = [make_set(f"202610{d:02d}-162506-lingerie-editorial-{d}") for d in range(1, 14)] + [
    make_set("moss-harness-check", legacy=True, model=None, scenes=[])
]


class Tool(FakeTool):
    def calls(self, cmd=None):  # 이 파일의 시험은 받은 인자 목록만 본다
        return [c["args"] for c in super().calls(cmd)]


@pytest.fixture
def studio(tmp_path):
    tool = Tool(tmp_path)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=str(tool.cli), studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c, tool


def db(client):
    return client.app.state.db.open()


def watcher(client):
    return tools.StudioWatcher(client.app.state.settings, client.app.state.db, client.app.state.hub)


def run_watch(client, w, tool):
    asyncio.run(w._watch(client.app.state.studio.tool(tool.state["capabilities"]["tool"])))


# ---- 도구 부르기 ----


def test_error_line_and_exit_code(studio):
    client, tool = studio
    cli = client.app.state.studio
    found = cli.tool("image-gen")
    tool.state["fail"] = {"cmd": "set", "error": "Pod이 켜져 있지 않아요", "code": "pod_off", "exit": 5}
    tool.save()
    with pytest.raises(tools.ToolError) as e:
        cli.set(found, "20261030-a")
    # stderr 마지막 JSON 줄의 문장·code와 종료 코드를 그대로 받는다(앞의 사람용 글은 무시)
    assert (e.value.message, e.value.code, e.value.exit_code) == ("Pod이 켜져 있지 않아요", "pod_off", 5)
    # 위치 인자는 계약 ID 형식만 넘긴다 — '-'로 시작하는 값은 옵션으로 읽히지 않게 부르기 전에 거절
    with pytest.raises(tools.ToolError):
        cli.set(found, "--help")
    assert all("--help" not in c for c in tool.calls())


def test_contract_mismatch_disables_tool(studio, tmp_path):
    client, tool = studio
    cli = tools.ToolCli(client.app.state.settings)
    assert [t.name for t in cli.tools()] == ["image-gen"]
    tool.state["capabilities"]["contract"] = "moonlet-media/0"
    tool.save()
    assert cli.probe(str(tool.cli), now=time.monotonic() + 61) is None  # 1분 캐시가 지나면 다시 본다
    # 계약을 아직 내놓지 않은 도구(capabilities가 없는 옛 CLI)도 쓰지 않는다
    tool.state["capabilities"]["contract"] = "moonlet-media/1"
    tool.state["fail"] = {"cmd": "capabilities", "error": "invalid choice: 'capabilities'", "exit": 2}
    tool.save()
    assert cli.probe(str(tool.cli), now=time.monotonic() + 200) is None
    missing = tools.ToolCli(client.app.state.settings.model_copy(update={"studio_tools": str(tmp_path / "none")}))
    assert missing.tools() == []


# ---- 기록 들이기(설계 4절) ----


def test_reconcile_adopts_outside_sets_as_owner_private(studio):
    client, tool = studio
    login(client, OWNER)
    tool.state["sets"] = OLD_SETS
    tool.save()
    w = watcher(client)
    for _ in range(2):  # 두 번 돌려도 그대로
        asyncio.run(w.reconcile(client.app.state.studio.tool("image-gen")))
    with db(client) as session:
        owner = session.scalars(select(User).where(User.email == OWNER)).one()
        rows = list(session.scalars(select(StudioSet)))
    assert len(rows) == 14
    assert {(r.owner_id, r.track, r.shared, r.source) for r in rows} == {(owner.id, "nsfw", False, "outside")}
    legacy = next(r for r in rows if r.set_key == "moss-harness-check")
    assert (legacy.count, legacy.cover) == (2, "p1_s1")


def test_reconcile_keeps_app_sets_with_their_requester(studio):
    client, tool = studio
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    login(client, "kid@example.com")
    with db(client) as session:
        kid = session.scalars(select(User).where(User.email == "kid@example.com")).one()
    hidden = make_set("20261030-b", images=2, track="sfw", requested_by=f"moonlet:{kid.id}")
    hidden["images"][0]["hidden"] = {"label": "exposed"}
    tool.state["sets"] = [
        hidden,
        # 집주인이 아닌 사람 이름으로 nsfw가 왔다면 믿지 않고 집주인 비공개로
        make_set("20261030-c", track="nsfw", requested_by=f"moonlet:{kid.id}"),
        make_set("20261030-d", track="sfw", requested_by="moonlet:999"),
    ]
    tool.save()
    asyncio.run(watcher(client).reconcile(client.app.state.studio.tool("image-gen")))
    with db(client) as session:
        rows = {r.set_key: r for r in session.scalars(select(StudioSet))}
    assert (rows["20261030-b"].owner_id, rows["20261030-b"].track, rows["20261030-b"].source) == (kid.id, "sfw", "app")
    assert (rows["20261030-b"].count, rows["20261030-b"].cover) == (2, "p1_s2")  # 숨긴 장은 표지가 되지 않는다
    assert (rows["20261030-c"].track, rows["20261030-c"].source) == ("nsfw", "outside")
    assert rows["20261030-c"].owner_id != kid.id
    assert (rows["20261030-d"].track, rows["20261030-d"].source) == ("nsfw", "outside")


# ---- 실시간(watch) ----


def test_watch_resumes_from_saved_seq(studio):
    client, tool = studio
    login(client, OWNER)
    tool.state["sets"] = [make_set("20261030-a")]
    tool.state["events"] = [{"seq": 10, "type": "pod.state", "pod": {"state": "ready"}}]
    tool.save()
    w = watcher(client)
    run_watch(client, w, tool)
    # 처음: 맞추기 → --since 없이 지금부터 받고, hello의 latest를 남긴다
    watch_calls = [c for c in tool.calls() if c[0] == "watch"]
    assert watch_calls == [["watch", "--json"]]
    assert ["sets", "--limit=10000", "--json"] in tool.calls()
    with db(client) as session:
        assert tools.saved_seq(session, "image-gen") == 10

    # 서버를 다시 띄움(새 watcher): DB의 seq부터 이어 받는다. 그동안 Claude 세션이 세트를 만들고 끝냈다.
    tool.state["events"] += [
        {"seq": 11, "type": "set.created", "set": "20261030-outside", "track": None, "requested_by": None},
        {"seq": 12, "type": "job.done", "job": "j_abcdef", "set": "20261030-outside", "track": "nsfw"},
    ]
    tool.state["sets"].append(make_set("20261030-outside", images=3))
    tool.save()
    w2 = watcher(client)
    run_watch(client, w2, tool)
    assert [c for c in tool.calls() if c[0] == "watch"][-1] == ["watch", "--json", "--since=10"]
    with db(client) as session:
        assert tools.saved_seq(session, "image-gen") == 12
        row = session.scalars(select(StudioSet).where(StudioSet.set_key == "20261030-outside")).one()
    assert (row.track, row.source, row.status) == ("nsfw", "outside", "done")
    # 주제 이름에는 세트 폴더 이름이 아니라 Moonlet 세트 번호를 쓰고, 비공개 갱신은 집주인에게만 간다
    assert w2.pending["nsfw"] >= {"studio.private", f"studio:set:{row.id}"}
    assert all("20261030" not in t for t in w2.pending["nsfw"])
    asyncio.run(w2.flush())
    with db(client) as session:
        assert session.get(StudioSet, row.id).count == 3  # 바뀐 세트는 flush 때 `set`으로 다시 읽는다

    # 남긴 seq가 도구 보관 기간(7일)보다 오래되면 reset → 다시 맞추고 도구의 지금 seq부터
    with db(client) as session:
        tools.save_seq(session, "image-gen", 2)
    tool.state["oldest"] = 11
    tool.save()
    before = len([c for c in tool.calls() if c[0] == "sets"])
    run_watch(client, w2, tool)
    assert len([c for c in tool.calls() if c[0] == "sets"]) == before + 1
    with db(client) as session:
        assert tools.saved_seq(session, "image-gen") == 12


def test_app_set_is_not_adopted_as_outside_from_event(studio):
    # 앱에서 낸 세트(requested_by: moonlet:…)의 set.created가 제출 응답보다 먼저 와도 '앱 밖'으로 들이지 않는다
    client, tool = studio
    owner = login(client, OWNER)
    tool.state["events"] = [{"seq": 1, "type": "set.created", "set": "20261030-app", "track": "sfw", "requested_by": "moonlet:1"}]
    tool.save()
    with db(client) as session:
        tools.save_seq(session, "image-gen", 0)
    run_watch(client, watcher(client), tool)
    with db(client) as session:
        assert session.scalars(select(StudioSet)).all() == []
    assert owner


# ---- 서명 파일 링크(설계 3.4) ----


def _rows(client, tool):
    owner_h = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner_h)
    client.post("/api/admin/members", json={"email": "mom@example.com", "role_key": "crew"}, headers=owner_h)
    login(client, "kid@example.com")
    login(client, "mom@example.com")
    with db(client) as session:
        assert session.get(RolePermission, ("crew", "studio")) is not None  # crew 기본값(UP-85)
        users = {u.email: u for u in session.scalars(select(User))}
        kid, mom, owner = users["kid@example.com"], users["mom@example.com"], users[OWNER]
        mine = make_set("20261030-kid", track="sfw", requested_by=f"moonlet:{kid.id}")
        mine["images"][1]["hidden"] = {"label": "exposed"}
        mine["images"].append({"image": "p1_s9", "scene": 1, "seed": 9, "state": "missing", "hidden": None})
        private = make_set("20261030-owner")
        tool.state["sets"] = [mine, private]
        tool.save()
        tools.reconcile(session, "image-gen", [mine, private])
        rows = {r.set_key: r for r in session.scalars(select(StudioSet))}
    return {"kid": kid, "mom": mom, "owner": owner}, rows["20261030-kid"], rows["20261030-owner"]


def link(client, user, row, image="p1_s1", variant="thumb", now=None):
    return tools.file_link(client.app.state.settings.jwt_secret, user.id, row, image, variant, now=now)


def test_file_link_rules(studio, tmp_path):
    client, tool = studio
    users, kid_set, private = _rows(client, tool)
    kid, mom, owner = users["kid"], users["mom"], users["owner"]

    url = link(client, kid, kid_set)
    assert "20261030" not in url and str(tool.data_root) not in url  # 경로·폴더 이름이 URL에 없다
    r = client.get(url)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, max-age=3600"
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["content-disposition"].startswith("inline")

    # 서명을 바꾸거나, 남의 이름으로 쓰거나, 만료되면 거절
    assert client.get(url.replace("sig=", "sig=0")).status_code == 403
    assert client.get(url.replace(f"u={kid.id}", f"u={mom.id}")).status_code == 403
    assert client.get(link(client, kid, kid_set, now=time.time() - 3 * 3600)).status_code == 403

    # 남의 공유 안 한 sfw 세트는 못 받고, 공유하면 받는다. 집주인은 sfw 전체를 본다.
    assert client.get(link(client, mom, kid_set)).status_code == 404
    assert client.get(link(client, owner, kid_set)).status_code == 200
    with db(client) as session:
        session.get(StudioSet, kid_set.id).shared = True
        session.commit()
    assert client.get(link(client, mom, kid_set)).status_code == 200

    # 숨긴 장(노출 판별)은 공유돼도 집주인에게만, 시트도 숨긴 장이 섞이면 집주인만. 지운 장은 아무도.
    assert client.get(link(client, mom, kid_set, "p1_s2")).status_code == 404
    assert client.get(link(client, kid, kid_set, "p1_s2")).status_code == 404
    assert client.get(link(client, owner, kid_set, "p1_s2")).status_code == 200
    assert client.get(link(client, mom, kid_set, "sheet")).status_code == 404
    assert client.get(link(client, owner, kid_set, "p1_s9")).status_code == 404

    # 비공개(nsfw)는 집주인만, 디스크에 남기지 않게 no-store, 링크는 10분 안
    assert client.get(link(client, kid, private)).status_code == 404
    r = client.get(link(client, owner, private))
    assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
    exp = int(link(client, owner, private).split("exp=")[1].split("&")[0])
    assert time.time() < exp <= time.time() + 600
    assert client.get(link(client, owner, private, now=time.time() - 601)).status_code == 403

    # 메뉴 권한을 잃으면(역할에서 studio를 끔) 받던 링크도 거절
    with db(client) as session:
        session.delete(session.get(RolePermission, ("crew", "studio")))
        session.commit()
    assert client.get(link(client, kid, kid_set)).status_code == 404

    # 도구가 data_root 밖 경로를 주면 거절
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"x")
    tool.state["file_path"] = str(outside)
    tool.save()
    assert client.get(link(client, owner, kid_set)).status_code == 404
    tool.state.pop("file_path")
    tool.save()

    # 원본은 Range로 나눠 받을 수 있다(2단계 영상도 같은 길)
    r = client.get(link(client, owner, kid_set, variant="original"), headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and len(r.content) == 10


# ---- 완료 푸시(설계 3.5, PR-3) ----


class FakePush:
    def __init__(self):
        self.sent = []

    async def send(self, token, data):
        self.sent.append((token, data))
        return "sent"


def _finish(client, tool, push, events, show):
    """사건을 watch로 흘리고 flush까지(서버가 1.5초마다 하는 일)."""
    with db(client) as session:
        start = tools.saved_seq(session, "image-gen") or 0
        tools.save_seq(session, "image-gen", start)
    tool.state["events"] = [dict(e, seq=start + n + 1) for n, e in enumerate(events)]
    tool.state["show"] = show
    tool.save()
    w = tools.StudioWatcher(client.app.state.settings, client.app.state.db, client.app.state.hub, push)
    w.reconciled.add("image-gen")
    run_watch(client, w, tool)
    asyncio.run(w.flush())


def test_done_push_goes_to_requester_android_once(studio):
    client, tool = studio
    users, kid_set, private = _rows(client, tool)
    kid, owner = users["kid"], users["owner"]
    kid_h = login(client, "kid@example.com")
    for device_id, platform in [("android-0001", "android"), ("ios-00000001", "ios")]:
        body = {"device_id": device_id, "platform": platform, "push_token": f"kid-{platform}"}
        assert client.put("/api/devices", json=body, headers=kid_h).status_code == 204
    owner_h = login(client, OWNER)
    assert client.put("/api/devices", json={"device_id": "android-0002", "platform": "android", "push_token": "own"},
                      headers=owner_h).status_code == 204
    push = FakePush()
    done = {"type": "job.done", "job": "j_kid001", "set": "20261030-kid", "track": "sfw", "progress": {"done": 16, "total": 16}}
    _finish(client, tool, push, [done], {"job": "j_kid001", "requested_by": f"moonlet:{kid.id}", "status": "done"})
    assert [t for t, _ in push.sent] == ["kid-android"]  # 낸 사람의 안드로이드에만
    payload = push.sent[0][1]
    assert "id" not in payload and payload["type"] == "notice"  # 옛 앱은 id 없는 푸시를 버린다
    assert (payload["title"], payload["body"]) == ("이미지가 준비됐어요", "16장")
    assert (payload["menu"], payload["route"], json.loads(payload["params"])) == ("studio", "studio/set", {"s": kid_set.id})
    assert all(isinstance(v, str) for v in payload.values())

    # 같은 사건을 다시 받아도(재연결·재시작 뒤 이어 받기) 두 번 보내지 않는다
    with db(client) as session:
        tools.save_seq(session, "image-gen", 0)
    _finish(client, tool, push, [done], {"job": "j_kid001", "requested_by": f"moonlet:{kid.id}", "status": "done"})
    assert len(push.sent) == 1

    # 실패는 오류 문장과 함께
    failed = {"type": "job.failed", "job": "j_kid002", "set": "20261030-kid", "track": "sfw",
              "error": {"error": "Pod 연결이 끊겼어요", "code": "pod_lost"}}
    _finish(client, tool, push, [failed], {"job": "j_kid002", "requested_by": f"moonlet:{kid.id}", "status": "failed"})
    assert (push.sent[-1][1]["title"], push.sent[-1][1]["body"]) == ("이미지를 만들지 못했어요", "Pod 연결이 끊겼어요")

    # Claude 세션 작업(requested_by 없음)은 알리지 않는다
    outside = {"type": "job.done", "job": "j_claude1", "set": "20261030-owner", "track": "nsfw", "progress": {"done": 4}}
    _finish(client, tool, push, [outside], {"job": "j_claude1", "requested_by": None, "status": "done"})
    assert len(push.sent) == 2
    assert owner


def test_private_push_has_no_content(studio):
    client, tool = studio
    users, _, private = _rows(client, tool)
    owner_h = login(client, OWNER)
    assert client.put("/api/devices", json={"device_id": "android-0002", "platform": "android", "push_token": "own"},
                      headers=owner_h).status_code == 204
    push = FakePush()
    me = f"moonlet:{users['owner'].id}"
    done = {"type": "job.done", "job": "j_own001", "set": "20261030-owner", "track": "nsfw", "progress": {"done": 4, "total": 4}}
    _finish(client, tool, push, [done], {"job": "j_own001", "requested_by": me, "status": "done"})
    assert len(push.sent) == 1
    payload = push.sent[0][1]
    assert (payload["title"], payload["body"]) == ("비공개 작업 완료", "")
    assert (payload["menu"], payload["route"]) == ("studio.private", "studio.private/set")
    text = json.dumps(payload, ensure_ascii=False)
    assert "20261030" not in text and "lingerie" not in text and "4장" not in text and "corgi" not in text
    # 비공개 작업의 실패는 푸시하지 않는다(앱 화면에만)
    failed = {"type": "job.failed", "job": "j_own002", "set": "20261030-owner", "track": "nsfw",
              "error": {"error": "guard에 걸렸어요", "code": "guard_blocked"}}
    _finish(client, tool, push, [failed], {"job": "j_own002", "requested_by": me, "status": "failed"})
    assert len(push.sent) == 1


# ---- 2단계 영상(설계 AR-20 PR-A): 계약 추가분을 읽고 mp4를 내준다 ----


@pytest.fixture
def video_studio(tmp_path):
    """1단계 image-gen + 2단계 shorts-factory(video_models·data_roots)."""
    image_gen, shorts = Tool(tmp_path), Tool(tmp_path, "shorts-factory", VIDEO_CAPS)
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        studio_tools=f"{image_gen.cli},{shorts.cli}", studio_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c, image_gen, shorts


def _video_rows(client, shorts):
    owner_h = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner_h)
    login(client, "kid@example.com")
    with db(client) as session:
        users = {"owner" if u.is_owner else "kid": u for u in session.scalars(select(User))}
    kid = users["kid"]
    sfw = make_video_set("20261030-213010-kid-video", track="sfw", requested_by=f"moonlet:{kid.id}")
    private = make_video_set("20261030-220000-owner-video", track="nsfw", requested_by=f"moonlet:{users['owner'].id}")
    shorts.state["sets"] = [sfw, private]
    shorts.save()
    with db(client) as session:
        tools.reconcile(session, "shorts-factory", [sfw, private])
        rows = {r.set_key: r for r in session.scalars(select(StudioSet).where(StudioSet.tool == "shorts-factory"))}
    return users, rows["20261030-213010-kid-video"], rows["20261030-220000-owner-video"]


def test_video_file_is_mp4_and_ranged(video_studio):
    client, _, shorts = video_studio
    users, sfw, private = _video_rows(client, shorts)
    assert (sfw.kind, sfw.track, sfw.count, sfw.cover) == ("video", "sfw", 2, "v1_s1")
    r = client.get(link(client, users["kid"], sfw, "v1_s1", "original"))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "video/mp4" and r.content[4:8] == b"ftyp"
    assert r.headers["accept-ranges"] == "bytes" and r.headers["cache-control"] == "private, max-age=3600"
    # 앱·브라우저 재생기는 앞부분·건너뛴 부분만 Range로 받는다
    r = client.get(link(client, users["kid"], sfw, "v1_s1", "original"), headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and len(r.content) == 10 and r.headers["content-type"] == "video/mp4"
    # 포스터(thumb·preview)는 지금처럼 JPEG
    assert client.get(link(client, users["kid"], sfw, "v1_s1", "preview")).headers["content-type"] == "image/jpeg"
    # 비공개 영상은 집주인만, 디스크에 남기지 않는다
    assert client.get(link(client, users["kid"], private, "v1_s1", "original")).status_code == 404
    r = client.get(link(client, users["owner"], private, "v1_s1", "original"), headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.headers["cache-control"] == "private, no-store"


def test_file_path_must_be_in_data_roots(video_studio, tmp_path):
    client, _, shorts = video_studio
    users, sfw, _ = _video_rows(client, shorts)
    url = link(client, users["owner"], sfw, "v1_s1", "original")
    assert client.get(url).status_code == 200  # 영상 폴더(data_root 밖, data_roots 안)
    video_file = next(shorts.video_root.rglob("v1_s1.mp4"))
    # data_roots 어디에도 들지 않는 경로는 거절
    outside = tmp_path / "elsewhere.mp4"
    outside.write_bytes(b"x")
    shorts.state["file_path"] = str(outside)
    shorts.save()
    assert client.get(url).status_code == 404
    # 도구가 data_roots를 안 밝히면(1단계 CLI) data_root만 본다 — 영상 폴더 파일도 거절(안전한 쪽으로 실패)
    shorts.state["file_path"] = str(video_file)
    shorts.state["capabilities"].pop("data_roots")
    shorts.save()
    client.app.state.studio._caps.clear()
    assert client.get(url).status_code == 404


def test_video_models_not_in_image_models(video_studio):
    client, _, shorts = video_studio
    owner = login(client, OWNER)
    cli = client.app.state.studio
    found = cli.tool("shorts-factory")
    assert [m["name"] for m in found.video_models("sfw")] == ["wan22-i2v"]
    assert [m["name"] for m in found.video_models("nsfw")] == ["wan22-i2v"]
    assert cli.tool("image-gen").video_models("sfw") == []  # 영상 모델을 안 내놓은 도구
    # 이미지 폼은 `models[]`만 본다: 가족 이미지 폼에 영상 모델·shorts-factory가 끼지 않는다
    family = json.dumps(screen(client, owner, "studio/image").json(), ensure_ascii=False)
    assert "Wan" not in family and "shorts-factory" not in family
    private = json.dumps(screen(client, owner, "studio.private/image").json(), ensure_ascii=False)
    assert "Wan" not in private and "Lustify 실사" in private
    # kinds에 video가 없으면 video_models가 있어도 쓰지 않는다
    shorts.state["capabilities"]["kinds"] = ["image"]
    shorts.save()
    cli._caps.clear()
    assert cli.tool("shorts-factory").video_models("sfw") == []


def test_video_push_wording(video_studio):
    client, _, shorts = video_studio
    users, sfw, private = _video_rows(client, shorts)
    kid, owner = users["kid"], users["owner"]
    kid_h, owner_h = login(client, "kid@example.com"), login(client, OWNER)
    client.put("/api/devices", json={"device_id": "android-0001", "platform": "android", "push_token": "kid"}, headers=kid_h)
    client.put("/api/devices", json={"device_id": "android-0002", "platform": "android", "push_token": "own"}, headers=owner_h)
    push = FakePush()

    def finish(events, show):
        with db(client) as session:
            start = tools.saved_seq(session, "shorts-factory") or 0
            tools.save_seq(session, "shorts-factory", start)
        shorts.state["events"] = [dict(e, seq=start + n + 1) for n, e in enumerate(events)]
        shorts.state["show"] = show
        shorts.save()
        w = tools.StudioWatcher(client.app.state.settings, client.app.state.db, client.app.state.hub, push)
        w.reconciled.add("shorts-factory")
        asyncio.run(w._watch(client.app.state.studio.tool("shorts-factory")))
        asyncio.run(w.flush())

    done = {"type": "job.done", "job": "j_vid001", "set": sfw.set_key, "track": "sfw", "kind": "video",
            "progress": {"done": 2, "total": 2}}
    finish([done], {"job": "j_vid001", "requested_by": f"moonlet:{kid.id}", "status": "done"})
    assert [(t, d["title"], d["body"]) for t, d in push.sent] == [("kid", "영상이 준비됐어요", "2개")]
    failed = {"type": "job.failed", "job": "j_vid002", "set": sfw.set_key, "track": "sfw", "kind": "video",
              "error": {"error": "Pod 연결이 끊겼어요", "code": "pod_lost"}}
    finish([failed], {"job": "j_vid002", "requested_by": f"moonlet:{kid.id}", "status": "failed"})
    assert (push.sent[-1][1]["title"], push.sent[-1][1]["body"]) == ("영상을 만들지 못했어요", "Pod 연결이 끊겼어요")
    # 비공개 영상: "비공개 작업 완료"만(본문·세트 이름·개수 없음), 실패는 푸시 없음
    pdone = {"type": "job.done", "job": "j_vid003", "set": private.set_key, "track": "nsfw", "kind": "video",
             "progress": {"done": 2, "total": 2}}
    finish([pdone], {"job": "j_vid003", "requested_by": f"moonlet:{owner.id}", "status": "done"})
    payload = push.sent[-1][1]
    assert (push.sent[-1][0], payload["title"], payload["body"]) == ("own", "비공개 작업 완료", "")
    assert "영상" not in json.dumps(payload, ensure_ascii=False) and "owner-video" not in json.dumps(payload)
    pfail = dict(pdone, type="job.failed", job="j_vid004", error={"error": "guard", "code": "guard_blocked"})
    finish([pfail], {"job": "j_vid004", "requested_by": f"moonlet:{owner.id}", "status": "failed"})
    assert len(push.sent) == 3


def test_reconcile_adopts_outside_video_as_owner_private(video_studio):
    client, _, shorts = video_studio
    login(client, OWNER)
    shorts.state["sets"] = [make_video_set("20261030-claude-video", clips=3)]  # requested_by 없음(Claude 세션)
    shorts.save()
    asyncio.run(watcher(client).reconcile(client.app.state.studio.tool("shorts-factory")))
    # 사건으로 먼저 들인 앱 밖 영상 세트도 kind를 받는다
    shorts.state["events"] = [{"seq": 1, "type": "set.created", "set": "20261030-event-video", "track": None,
                               "kind": "video", "requested_by": None}]
    shorts.save()
    with db(client) as session:
        tools.save_seq(session, "shorts-factory", 0)
    run_watch(client, watcher(client), shorts)
    with db(client) as session:
        owner = session.scalars(select(User).where(User.email == OWNER)).one()
        rows = {r.set_key: r for r in session.scalars(select(StudioSet))}
    row = rows["20261030-claude-video"]
    assert (row.owner_id, row.track, row.source, row.kind, row.count) == (owner.id, "nsfw", "outside", "video", 3)
    assert (rows["20261030-event-video"].kind, rows["20261030-event-video"].track) == ("video", "nsfw")


def test_track_comes_from_menu_key():
    assert tools.track_of("studio") == "sfw"
    assert tools.track_of("studio.private") == "nsfw"
    with pytest.raises(KeyError):
        tools.track_of("home")
