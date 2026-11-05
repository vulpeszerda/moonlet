"""Claude Code 세션 화면(admin.cc, 설계 AR-30 P0-b): 집주인 전용 · 엔진이 꺼져도 안 깨짐 · 진짜 엔진(가짜 claude)과 끝에서 끝까지."""

import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from moonlet_server.cc import TOPIC, CcWatcher, session_topic
from moonlet_server.config import Settings
from moonlet_server.main import create_app

from cc_fixtures import FakeEngine
from test_api import OWNER, FakeGoogle, client, login  # noqa: F401  (client fixture 재사용)
from test_ccengine import TOKEN, EngineRunner, cfg, git_repo  # noqa: F401  (cfg fixture 재사용)
from test_ui import walk
from test_ui_snapshot import UI  # 지금 앱 렌더러 버전


def action(client, headers, route, name, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=headers | UI)

FAMILY = "kid@example.com"


def _screen(client, headers, route, params=None):
    return client.post("/api/ui/screen", json={"route": route, "params": params or {}}, headers=headers | UI)


def _texts(page) -> list[str]:
    return [n["text"] for n in walk(page) if n.get("type") in ("text", "empty_state") and n.get("text")]


def test_owner_only(client):
    owner = login(client, OWNER)
    menus = {m["key"]: m for m in client.get("/api/me", headers=owner).json()["menus"]}
    assert menus["admin.cc"]["title"] == "Claude Code" and menus["admin.cc"]["icon"] == "terminal"
    assert menus["admin.cc"].get("pin") is None  # 폰 하단 막대는 집주인 결정 UP-101 그대로
    # 역할 권한이 아니라 Roles에서도, captain으로 올려도 못 준다
    assert "admin.cc" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    assert client.patch("/api/admin/roles/crew", json={"permissions": ["home", "admin.cc"]}, headers=owner).status_code == 400
    for email, role in ((FAMILY, "crew"), ("mate@example.com", "captain")):
        client.post("/api/admin/members", json={"email": email, "role_key": role}, headers=owner)
        other = login(client, email)
        assert "admin.cc" not in {m["key"] for m in client.get("/api/me", headers=other).json()["menus"]}
        for route in ("admin.cc", "admin.cc/session", "admin.cc/repos"):
            assert _screen(client, other, route, {"s": "1"}).status_code == 403
        assert action(client, other, "admin.cc/session", "send", params={"s": "1"}, form={"msg": "x"}).status_code == 403
        all_page = _screen(client, other, "home/all").json()
        assert "admin.cc" not in str(all_page)


def test_engine_off_screens_do_not_break(client):
    # conftest가 없는 토큰 파일·닫힌 포트를 가리킨다 = 엔진을 설치하기 전 운영 상태
    owner = login(client, OWNER)
    for route, params in (("admin.cc", {}), ("admin.cc/repos", {}), ("admin.cc/new", {}), ("admin.cc/session", {"s": "1"})):
        r = _screen(client, owner, route, params)
        assert r.status_code == 200, (route, r.text)
        assert "세션 엔진이 꺼져 있어요" in _texts(r.json())
    r = action(client, owner, "admin.cc/session", "send", params={"s": "1"}, form={"msg": "안녕"})
    assert r.status_code == 400 and r.json()["detail"] == "세션 엔진이 꺼져 있어요"
    # 토큰 파일은 있는데 엔진이 안 떠 있을 때(launchd가 다시 띄우는 사이)도 같다
    token = client.app.state.cc.token_file
    with open(token, "w") as f:
        f.write("x" * 32)
    assert "세션 엔진이 꺼져 있어요" in _texts(_screen(client, owner, "admin.cc").json())


def test_screens_with_engine_data(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    page = _screen(client, owner, "admin.cc").json()
    heads = [n["headline"] for n in walk(page) if n.get("type") == "list_item"]
    assert heads[:3] == ["체크리스트 정렬이 이상해, 고쳐 줘", "README 첫 줄 읽어 줘", "이미지 생성 로그 정리"]
    assert page["fab"]["label"] == "새 세션" and page["topics"] == [TOPIC]

    s3 = _screen(client, owner, "admin.cc/session", {"s": "3"}).json()
    assert s3["topics"] == [session_topic(3)]
    assert [a["description"] for a in s3["actions"]] == ["중지", "세션 끝내기"]
    texts = _texts(s3)
    # 렌더러 8: 지난 대화(옛것 위) → 지금 턴(본문·작업 목록·상태 줄) → 맨 아래 고정 입력창(composer, 본문 밖)
    order = [texts.index(t) for t in ("체크리스트 정렬이 이상해, 고쳐 줘", "  ✕ Exit code 1: 시험 2개 실패",
                                     "시험을 다시 돌리는 중이에요. 실패한 둘은 정렬 기준", "▸ 고치기", "도구 Bash · 1분 12초 · 하위 작업 1")]
    assert order == sorted(order)
    assert s3["composer"] == {"id": "msg", "send": {"type": "call", "name": "send", "args": {}}, "placeholder": "메시지를 적어요",
                              "hint": "지금 턴이 끝나면 이어서 보내요"}
    assert s3["stick_bottom"] is True and "fab" not in s3  # composer와 fab은 같은 아래 자리
    assert not any(n.get("type") == "text_field" for n in walk(s3))

    # 렌더러 7 이하(설계 11.3): composer는 본문 맨 위 카드로 낮추고, 순서는 질문·지금 턴 → 지난 대화(새것이 위)
    old = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "3"}},
                      headers=owner | {"X-Moonlet-UI": "7"}).json()
    assert "composer" not in old and "stick_bottom" not in old
    top = old["body"][0]
    assert top["type"] == "card" and next(n for n in walk(top) if n.get("type") == "text_field")["id"] == "msg"
    assert next(n for n in walk(top) if n.get("type") == "button")["action"] == s3["composer"]["send"]
    texts = _texts(old)
    order = [texts.index(t) for t in ("지금 턴이 끝나면 이어서 보내요", "시험을 다시 돌리는 중이에요. 실패한 둘은 정렬 기준",
                                     "  ✕ Exit code 1: 시험 2개 실패", "체크리스트 정렬이 이상해, 고쳐 줘")]
    assert order == sorted(order)

    s1 = _screen(client, owner, "admin.cc/session", {"s": "1"}).json()  # 끝난 세션: 입력창은 막히고, 옛 앱에는 입력 카드 없이 안내만
    assert s1["composer"]["disabled"] is True and s1["composer"]["hint"] == "끝난 세션이에요"
    old1 = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "1"}},
                       headers=owner | {"X-Moonlet-UI": "7"}).json()
    assert old1["body"][0]["text"] == "끝난 세션이에요" and not any(n.get("type") == "text_field" for n in walk(old1))

    s2 = _screen(client, owner, "admin.cc/session", {"s": "2"}).json()
    assert s2["body"][-1].get("variant") == "tinted"  # 답을 기다리는 질문은 맨 아래(입력창 바로 위)
    answers = [n["action"]["args"] for n in walk(s2) if n.get("type") == "button" and n["action"].get("name") == "answer"]
    assert answers == [{"ask": 2, "choice": "worktree"}, {"ask": 2, "choice": "main"}]
    assert "main에서는 커밋이 막힐 수 있어요" in " ".join(_texts(s2))
    assert action(client, owner, "admin.cc/session", "answer", params={"s": "2"}, args={"ask": 2, "choice": "main"}).status_code == 200
    assert ("answer", 2, "main") in fake.calls

    r = action(client, owner, "admin.cc/repos", "add", form={"path": "/Users/stella/srv/moonlet/app"})
    assert r.status_code == 400 and "배포 클론" in r.json()["detail"]
    r = action(client, owner, "admin.cc/new", "start", form={"repo": "1", "text": "README 읽어 줘"})
    assert r.json()["effects"] == [{"type": "navigate", "route": "admin.cc/session", "params": {"s": "9"}}]


def test_server_does_not_import_engine():
    # 엔진 코드가 바뀌었나를 ccengine/ 폴더 하나로 판단하려면 서버가 ccengine을 불러오지 않아야 한다(설계 4.1)
    code = "import sys, moonlet_server.main; print(sorted(m for m in sys.modules if 'ccengine' in m))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_watcher_handles_hello_reset_and_events():
    w = CcWatcher(Settings(_env_file=None), db=None, hub=None)
    w.handle({"type": "hello", "seq": 40})
    w.handle({"type": "reset"})
    assert w.last == 40 and {TOPIC, f"{TOPIC}:*"} <= w.pending
    w.pending.clear()
    w.handle({"type": "event", "seq": 41, "session": 7})
    w.handle({"type": "live", "session": 8, "rev": 3})
    w.handle({"type": "ping"})
    assert w.last == 41 and w.pending == {TOPIC, session_topic(7), session_topic(8)}
    w.handle({"type": "hello", "seq": 5})  # 엔진 DB가 바뀌어 seq가 작아짐 → 거기서부터
    assert w.last == 5


class _Hub:
    def __init__(self):
        self.sent: list[tuple[list[str], set | None]] = []

    async def broadcast(self, payload, user_ids=None):
        self.sent.append((payload["topics"], user_ids))


def test_end_to_end_with_real_engine(cfg, tmp_path):
    """진짜 엔진(가짜 claude) ↔ 서버 화면·액션 ↔ 이벤트 이어 받기."""
    eng = EngineRunner(cfg)
    token_file = tmp_path / "cc.token"
    token_file.write_text(TOKEN + "\n")
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        cc_engine_url=f"http://127.0.0.1:{eng.cfg.port}", cc_token_file=str(token_file), cc_watch=False,
    )
    try:
        with TestClient(create_app(settings, FakeGoogle())) as c:
            owner = login(c, OWNER)
            hub = _Hub()
            watcher = CcWatcher(settings, c.app.state.db, hub, retry_seconds=0.2, flush_seconds=0.2)

            async def start():
                watcher.start()

            c.portal.call(start)
            repo = git_repo(tmp_path / "work/demo")
            assert action(c, owner, "admin.cc/repos", "add", form={"path": str(repo), "name": "demo"}).status_code == 200
            new = _screen(c, owner, "admin.cc/new").json()
            chip = next(n for n in walk(new) if n.get("type") == "chips")
            assert chip["options"] == [{"value": "1", "label": "demo"}]
            r = action(c, owner, "admin.cc/new", "start", form={"repo": "1", "text": "#tool 읽어 줘"})
            sid = int(r.json()["effects"][0]["params"]["s"])
            eng.wait_idle(sid)
            page = _screen(c, owner, "admin.cc/session", {"s": str(sid)}).json()
            assert "README를 읽었어요" in _texts(page)
            assert action(c, owner, "admin.cc/session", "send", params={"s": str(sid)}, form={"msg": "이어서"}).status_code == 200
            eng.wait_idle(sid)
            assert "받은 글: 이어서" in _texts(_screen(c, owner, "admin.cc/session", {"s": str(sid)}).json())

            owner_ids = {1}
            eng.wait(lambda: any(session_topic(sid) in t for t, _ in hub.sent), what="세션 주제 갱신")
            assert TOPIC in hub.sent[0][0]  # 처음 붙을 때 목록 전체 갱신
            assert all(ids == owner_ids for _, ids in hub.sent)  # 집주인 기기에만
            assert watcher.last and watcher.last > 0
            c.portal.call(watcher.close)

            listing = _screen(c, owner, "admin.cc").json()
            assert [n["headline"] for n in walk(listing) if n.get("type") == "list_item"] == ["#tool 읽어 줘"]
            r = action(c, owner, "admin.cc/session", "close", params={"s": str(sid)})
            assert r.json()["effects"][-1] == {"type": "back"}
            assert "끝남" in str(_screen(c, owner, "admin.cc").json())
    finally:
        eng.stop()
