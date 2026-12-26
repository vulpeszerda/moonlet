"""그리핀 2단계(DV-922, DV-928): 앱 저장소가 드는 열린 세션 요약(GET /api/cc/state)과 바뀐 세션만 싣는 웹소켓 cc 이벤트.
홈·세션 목록 줄 글은 앱(Kotlin GriffinRows)이 요약으로 만든다 — 같은 글인지는 이 파일이 쓰는 고정본(list-parity.json)으로 앱 시험이 본다."""

import copy
import json
import time
from pathlib import Path
from types import SimpleNamespace

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server import cc, cc_view
from moonlet_server.cc import TOPIC, CcWatcher, session_summary
from moonlet_server.config import Settings
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_cc import FAMILY


class Engine(FakeEngine):
    """진짜 엔진(ccengine/store.py)과 같은 순서로 주는 가짜: 세션은 updated_at·id 큰 것부터, 레포는 이름·id 순. rows는 고칠 수 있다."""

    def __init__(self, rows=None, **kw):
        super().__init__(**kw)
        self.rows = copy.deepcopy(rows if rows is not None else [*fx.SESSIONS, fx.CHAT_SESSION])
        self.repos_ = sorted(self.repos_, key=lambda r: (r["name"], r["id"]))

    def repos(self):
        self._go("repos")
        return self.repos_

    def sessions(self, status=None, limit=50, repo_id=None, backend=None):
        self._go("sessions", status)
        rows = [s for s in self.rows if status is None or (s["status"] == "closed") == (status == "closed")]
        rows = [s for s in rows if (repo_id is None or s["repo_id"] == repo_id) and (backend is None or (s.get("backend") or "claude") == backend)]
        return sorted(rows, key=lambda s: (-(s.get("updated_at") or 0), -s["id"]))[:limit]


class Hub:
    def __init__(self):
        self.sent: list[dict] = []

    async def broadcast(self, payload, user_ids=None):
        self.sent.append(payload)


def test_state_carries_open_session_summaries(client):
    """열린 세션 요약(엔진 순서) · 레포별 보관 수 · 예약 API가 있나 · cc 이벤트 번호. 엔진이 꺼지면 빈 sessions."""
    owner = login(client, OWNER)
    eng = client.app.state.cc = Engine()
    st = client.get("/api/cc/state", headers=owner).json()
    assert [s["id"] for s in st["sessions"]] == [s["id"] for s in eng.sessions("open", 200)]
    s3 = next(s for s in st["sessions"] if s["id"] == 3)
    assert s3 == {k: v for k, v in session_summary(fx.SESSIONS[0]).items()}
    assert set(s3) <= set(cc.SUMMARY_KEYS) and "last_line" not in s3 and s3["worktree_path"]
    assert {r["name"]: r["closed"] for r in st["repos"]} == {"moonlet": 1, "image-gen": 0}
    assert st["schedules"] is True and st["seq"] == 0
    client.app.state.cc_watcher = SimpleNamespace(seq=1790000000123)
    assert client.get("/api/cc/state", headers=owner).json()["seq"] == 1790000000123
    client.app.state.cc = Engine(schedules=None)
    assert client.get("/api/cc/state", headers=owner).json()["schedules"] is False
    client.app.state.cc = Engine(off=True)
    assert client.get("/api/cc/state", headers=owner).json()["sessions"] == []
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    assert client.get("/api/cc/state", headers=login(client, FAMILY)).status_code == 403


def test_watcher_sends_only_changed_sessions():
    """처음은 기준만. 그 뒤 바뀐 세션 요약만(sessions) · 빠진 세션(gone) · 레포·보관 수가 바뀌면 repos. 바뀐 것이 없으면 보내지 않는다."""
    eng = Engine()
    w = CcWatcher(Settings(_env_file=None), db=None, hub=None, engine=eng)
    assert w.changes(False) is None and w.seen and w.repos_seen
    assert w.changes(False) is None  # 그대로
    s2 = next(s for s in eng.rows if s["id"] == 2)
    s2["unread"], s2["asks"] = False, 0
    ev = w.changes(False)
    assert ev["type"] == "cc" and [s["id"] for s in ev["sessions"]] == [2] and ev["gone"] == [] and ev["repos"] is False
    assert ev["sessions"][0]["unread"] is False and ev["seq"] >= int(time.time() * 1000) - 5000
    first = ev["seq"]
    # 보관: 열린 목록에서 빠지고 보관 수가 는다 — 엔진 이벤트만이면 레포는 보지 않고, 서버 동작(full)이면 repos도
    next(s for s in eng.rows if s["id"] == 3)["status"] = "closed"
    calls = len(eng.calls)
    ev = w.changes(False)
    assert ev["gone"] == [3] and ev["sessions"] == [] and ev["repos"] is False and ev["seq"] > first
    assert [c[0] for c in eng.calls[calls:]] == ["sessions"]  # 턴 이벤트마다는 열린 세션 한 번만 묻는다
    assert w.changes(True)["repos"] is True  # moonlet 보관 1 → 2
    eng.repos_.append({"id": 3, "name": "notes", "path": "/Users/stella/notes"})
    assert w.changes(True) == {"type": "cc", "seq": w.seq, "sessions": [], "gone": [], "repos": True}
    assert w.changes(True) is None
    eng.off = True
    assert w.changes(True) is None  # 엔진 꺼짐 — 보내지 않는다


def test_preview_notice_makes_the_app_refetch_state():
    """미리보기 열림·닫힘 알림 → 다음 묶음이 full로 보고, 열린 수가 바뀌었으면 repos — 앱이 /api/cc/state(preview 수)를 다시 받아
    그리핀 [⋮] 관리 카드 '미리보기' 줄 부제(열린 개발 서버 N개)가 맞는다(UX 명세 DV-22131 6절)."""
    eng = Engine()
    w = CcWatcher(Settings(_env_file=None), db=None, hub=None, engine=eng)
    w.changes(True)
    eng.previews_ = fx.previews_fixture()[:1]
    w.handle({"type": "event", "seq": 5, "session": 1, "kind": "notice",
              "data": {"preview": "k3f9a1b2", "preview_state": "open", "text": "미리보기 열림"}})
    assert w.dirty is True and cc.PREVIEW_TOPIC in w.pending
    assert w.changes(True)["repos"] is True
    assert w.changes(True) is None  # 그대로면 보내지 않는다


def test_flush_sends_cc_event_before_the_ui_topics(client):
    """엔진 이벤트 묶음: cc 이벤트(바뀐 줄) → ui 알림(옛 앱·대화 화면). 서버 동작만 있었으면(touch) cc 이벤트만."""
    eng, hub = Engine(), Hub()
    w = CcWatcher(client.app.state.settings, client.app.state.db, hub, engine=eng)
    w.changes(False)
    next(s for s in eng.rows if s["id"] == 3)["status"] = "idle"
    w.handle({"type": "event", "seq": 9, "session": 3, "kind": "state", "data": {"status": "idle"}})
    client.portal.call(w.flush)
    assert [m["type"] for m in hub.sent] == ["cc", "ui"]
    assert [s["id"] for s in hub.sent[0]["sessions"]] == [3] and hub.sent[1]["topics"] == sorted({TOPIC, cc.session_topic(3)})
    hub.sent.clear()
    next(s for s in eng.rows if s["id"] == 2)["title"] = "새 제목"
    w.touch()
    client.portal.call(w.flush)
    assert [m["type"] for m in hub.sent] == ["cc"] and hub.sent[0]["sessions"][0]["title"] == "새 제목"
    hub.sent.clear()
    client.portal.call(w.flush)  # 바뀐 것 없음 — 아무것도 보내지 않는다
    assert hub.sent == []


def test_server_actions_touch_the_watcher(client):
    """그리핀 목록 주제를 바꾼 동작(대화 동작 길·SDUI 액션 길 모두) 뒤 다음 묶음이 cc 이벤트를 보게 한다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    w = client.app.state.cc_watcher = CcWatcher(client.app.state.settings, client.app.state.db, Hub(), engine=client.app.state.cc)
    assert client.post("/api/cc/sessions/2/op/archive", json={"args": {}}, headers=owner).status_code == 200
    assert w.dirty is True
    w.dirty = False
    r = client.post("/api/ui/action", headers=owner | {"X-Moonlet-UI": "30"},
                    json={"route": "admin.cc/rename", "params": {"s": "2"}, "action": "rename", "form": {"title": "새 제목"}})
    assert r.status_code == 200 and w.dirty is True


PARITY = Path(__file__).parents[2] / "client/shared/ui/src/jvmTest/resources/griffin/list-parity.json"
# 고정본의 '지금'(앱 시험이 같은 시각으로 줄 글을 만든다). 세션 시각은 이 앞으로 옮긴다 — 돌릴 때마다 같은 고정본이 나오게
BASE = 1790000000


def _parity_rows() -> list[dict]:
    """목록 줄 글의 갈래가 모두 나오는 세션들: 기본(SESSIONS·채팅) + worktree·grok·codex·opencode·bash·예약 실행 · 실패 · 제목 없음 · 8일 전(최근 대화 밖)."""
    rows = [*fx.SESSIONS, fx.CHAT_SESSION, fx.WT_SESSION, fx.GROK_SESSION, fx.CODEX_SESSION, fx.OPENCODE_SESSION, fx.BASH_SESSION,
            fx.SCHED_SESSION, {**fx._s(30, "시험 다시 돌려 줘", "idle", "", 4000, repo=2), "failed": True},
            {**fx._s(31, None, "idle", "", 200000)}, {**fx._s(32, "지난주 대화", "idle", "", 86400 * 8, repo=2)}]
    out = []
    for s in copy.deepcopy(rows):
        ago = round(fx.NOW - s["updated_at"])
        out.append({**s, "updated_at": BASE - ago, "created_at": BASE - ago - 600})
    return out


def test_list_parity_fixture_for_the_app(client, monkeypatch):
    """새 앱은 홈·세션 목록 줄 글을 저장소 요약으로 제가 만든다(DV-928, Kotlin GriffinRows). 그 시험의 기대값은 같은 순간의
    서버 목록 응답(GET /api/cc/list v=5 — 최근 대화 [더 보기] recent_more 포함, pages 없이 = 첫 쪽)이다 — 서버 줄 글 규칙
    (session_detail·list_state·repo_counts·메뉴·밀기)이 바뀌면 여기서 걸린다: 고정본을 지우고 이 시험을 다시 돌려 새로 쓰고, 앱 쪽(GriffinRows.kt)도 맞춘다."""
    owner = login(client, OWNER)
    clock = SimpleNamespace(time=lambda: float(BASE), monotonic=time.monotonic)
    monkeypatch.setattr(cc, "time", clock)
    monkeypatch.setattr(cc_view, "time", clock)
    client.app.state.cc = Engine(_parity_rows())
    client.app.state.cc.previews_ = fx.previews_fixture()  # 관리 카드 '미리보기' 줄 부제 "열린 개발 서버 2개"(빈 경우는 아래 empty)
    v = cc_view.HOME_MORE_VERSION

    def lists():
        out = []
        for params in ({}, {"r": 1}, {"r": 2}, {"b": "openrouter"}, {"b": "bash"}, {"r": 99}, {"b": "nope"}):
            out.append({"params": {k: str(x) for k, x in params.items()},
                        "list": client.get("/api/cc/list", params=params | {"v": v}, headers=owner).json()})
        return out

    data = {"now": BASE, "state": client.get("/api/cc/state", headers=owner).json(), "lists": lists()}
    client.app.state.cc = Engine([])
    client.app.state.cc.repos_ = []
    data["empty"] = {"state": client.get("/api/cc/state", headers=owner).json(), "lists": lists()[:2]}
    client.app.state.cc = Engine(off=True)
    data["off"] = {"state": client.get("/api/cc/state", headers=owner).json(), "lists": lists()[:2]}
    home = data["lists"][0]["list"]
    assert {s["id"] for s in home["sessions"]} >= {3, 10, 16, 19, 30, 31} and 32 not in {s["id"] for s in home["sessions"]}
    if not PARITY.exists():
        PARITY.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    assert json.loads(PARITY.read_text()) == data


def test_archive_rows_carry_the_summary(client):
    """보관함 줄에는 요약(summary)도 — [다시 시작]을 누르면 앱이 응답 전에 그 세션을 저장소 열린 목록에 얹는다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    rows = client.get("/api/cc/list", params={"archive": 1}, headers=owner).json()["sessions"]
    assert [r["summary"] for r in rows] == [session_summary(fx.SESSIONS[-1])]
