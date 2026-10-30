"""미디어 도구 어댑터(tools.py)·기록 들이기·서명 파일 링크 — 설계 AR-19 6절 PR-1 시험."""

import asyncio
import json
import shutil
import stat
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from moonlet_server import tools
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.models import RolePermission, StudioSet, User

from test_api import OWNER, FakeGoogle, login

CAPS = {
    "contract": "moonlet-media/1", "tool": "image-gen", "version": "0.4.0", "tracks": ["sfw", "nsfw"], "kinds": ["image"],
    "data_root": "", "models": [{"name": "photo", "title": "실사", "tracks": ["sfw", "nsfw"]}],
    "sizes": [{"name": "portrait", "width": 832, "height": 1216}], "recipes": [], "translate": True, "hide_check": True,
}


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


class Tool:
    """tmp에 깐 가짜 도구 하나."""

    def __init__(self, root: Path, name="image-gen"):
        self.dir = root / f"bin-{name}"
        self.dir.mkdir()
        self.cli = self.dir / name
        shutil.copy(Path(__file__).with_name("fake_media_tool.py"), self.cli)
        self.cli.write_text(f"#!{sys.executable}\n" + self.cli.read_text())
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IEXEC)
        self.data_root = root / f"data-{name}"
        self.data_root.mkdir()
        self.state = {"capabilities": dict(CAPS, tool=name, data_root=str(self.data_root)), "sets": [], "events": []}
        self.save()

    def save(self):
        (self.dir / "state.json").write_text(json.dumps(self.state, ensure_ascii=False))

    def calls(self):
        path = self.dir / "calls.jsonl"
        return [json.loads(l)["args"] for l in path.read_text().splitlines()] if path.exists() else []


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
        # PR-2 전이라 crew 기본값에 studio가 없다 — 시험에서만 crew 역할에 붙인다
        session.add(RolePermission(role_key="crew", permission_key="studio"))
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


def test_track_comes_from_menu_key():
    assert tools.track_of("studio") == "sfw"
    assert tools.track_of("studio.private") == "nsfw"
    with pytest.raises(KeyError):
        tools.track_of("home")
