"""그리핀 화면 데이터가 플러그인 capability(칸)를 읽는다(#571 2단계, docs/chat-core.md "capability 계약").

- griffin 플러그인 + backend가 지금과 같은 칸을 낸다(보이는 변화 없음 — 화면 고정본은 test_ui_snapshot·test_cc_store·test_cc_view가 본다).
- 선언에서 칸을 빼면 그 자리가 빈다(null·빈 목록·false). 3단계 tf 모듈 대화가 쓰는 길이다.
- 소속을 받는 길은 등록한 플러그인(griffin·tf_module)만 연다.
"""

import cc_fixtures as fx
import pytest
from cc_fixtures import FakeEngine
from moonlet_server import cc_view
from moonlet_server import chat_plugins as cp
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)

ALL = frozenset(cp.SLOTS)


def test_griffin_slots_follow_the_backend():
    """backend마다 값이 없는 칸만 빠진다 — 전에 cc_view 곳곳에서 backend 이름으로 나누던 것과 같다."""
    assert cc_view.slots(fx.SESSIONS[0]) == ALL  # Claude Code
    assert cc_view.slots(fx.CHAT_SESSION) == ALL - {"input.branch", "session.band"}  # OpenRouter: git·tf 없음
    assert cc_view.slots(fx.BASH_SESSION) == ALL - {"input.attach", "input.bang", "session.band", "input.plus"}
    assert cc_view.slots(fx.OPENCODE_SESSION) == ALL
    for s in (fx.GROK_SESSION, fx.CODEX_SESSION):  # 자동 승인 에이전트: [+] 아래 줄만 없다
        assert cc_view.slots(s) == ALL - {"input.plus"}
    assert cc_view.slots({**fx.SESSIONS[0], "scope": "griffin"}) == ALL
    assert cc_view.slots({**fx.SESSIONS[0], "scope": "nope"}) == frozenset()  # 모르는 소속은 칸이 없다


@pytest.fixture
def declare(monkeypatch):
    """griffin 플러그인의 선언을 바꾼다(시험 안에서만)."""
    def set_caps(caps):
        monkeypatch.setitem(cp.PLUGINS, cp.GRIFFIN, cp.ChatPlugin(cp.GRIFFIN, "그리핀", frozenset(caps)))
    return set_caps


def _view(client, owner, sid):
    return client.get(f"/api/cc/sessions/{sid}", headers=owner).json()


def test_empty_declaration_empties_every_slot(client, declare):
    """칸을 하나도 선언하지 않으면 대화 화면의 칸이 모두 빈다. 대화 줄·지금 턴·질문은 엔진 것이라 그대로다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    full = _view(client, owner, fx.SCHED_SESSION["id"])  # 예약이 연 세션 — 칩 줄이 있다
    assert full["chips"] and full["composer"]["attach"] and full["composer"]["plus"] and full["composer"]["bang"]
    assert any(i["icon"] == "link" for i in full["menu"]) and full["subtitle"] != full["status"]["label"]
    declare(())
    v = _view(client, owner, fx.SCHED_SESSION["id"])
    assert v["items"] == full["items"]
    assert v["subtitle"] == v["status"]["label"]  # 맥락 글(backend·레포·작업 위치) 없이 상태만
    assert (v["chips"], v["menu"], v["band"]) == ([], [], None)
    c = v["composer"]
    assert (c["attach"], c["tools"], c["plus"], c["stop"], c["queues"], c["bang"]) == (None, None, [], False, False, False)
    rows = client.get("/api/cc/list", params={"r": 1, "v": cc_view.HOME_REPO_SHEET_VERSION}, headers=owner).json()["sessions"]
    assert rows and all(r["menu"] == [] and r["swipe"] is None for r in rows)


def test_list_context_slots(client, declare):
    """목록 줄 아래 줄의 예약·backend·worktree(session.place)와 앱 바 '예약 작업'(list.schedules)을 비울 수 있다. 보관함 입구(list.actions)는 남는다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    params = {"r": 1, "v": cc_view.HOME_REPO_SHEET_VERSION}
    full = client.get("/api/cc/list", params=params, headers=owner).json()
    assert "예약 작업" in [a["label"] for a in full["actions"]]
    assert any("예약 실행" in r["detail"] or "worktree" in r["detail"] for r in full["sessions"])
    declare(ALL - {"session.place", "list.schedules"})
    v = client.get("/api/cc/list", params=params, headers=owner).json()
    assert [a["label"] for a in v["actions"]] == ["보관함"]
    assert all("예약 실행" not in r["detail"] and "worktree" not in r["detail"] for r in v["sessions"])
    assert [r["id"] for r in v["sessions"]] == [r["id"] for r in full["sessions"]]


def test_without_regen_slot(client, declare, monkeypatch):
    """다시 답하기(session.regen)를 빼면 대화 줄에 다시 답하기를 싣지 않는다(엔진이 된다고 해도)."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    asked = []
    chat = cc_view.chat
    monkeypatch.setattr(cc_view, "chat", lambda *a, regen=False, **k: asked.append(regen) or chat(*a, regen=regen, **k))
    sid = next(s["id"] for s in fx.SESSIONS if s["status"] == "idle" and s.get("backend") != "bash")
    _view(client, owner, sid)
    declare(ALL - {"session.regen"})
    _view(client, owner, sid)
    assert asked == [True, False]


def test_without_link_slot(client, declare):
    """대화 링크 복사만 뺀다(3단계: tf 모듈 대화의 링크는 그리핀 대화로 가서) — 대화 ⋮과 목록 줄 ⋮ 둘 다에서 빠지고 나머지 줄은 그대로."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    before = _view(client, owner, 3)["menu"]
    declare(ALL - {"session.link"})
    after = _view(client, owner, 3)["menu"]
    assert [i["icon"] for i in after] == [i["icon"] for i in before if i["icon"] != "link"] == ["edit", "archive"]
    rows = client.get("/api/cc/list", params={"r": 1, "v": cc_view.HOME_REPO_SHEET_VERSION}, headers=owner).json()["sessions"]
    assert rows and all("link" not in [i["icon"] for i in r["menu"]] for r in rows)
    archived = client.get("/api/cc/list", params={"archive": 1}, headers=owner).json()["sessions"]
    assert archived and all([i["icon"] for i in r["menu"]] == ["edit", "unarchive"] for r in archived)


def test_scoped_routes_open_known_plugins_only(client):
    """소속을 받는 길(목록·세션 열기): griffin은 그리핀 길, tf_module은 tf 모듈 대화(test_tf_chat), 모르는 소속은 거절."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    assert client.get("/api/cc/list", params={"r": 1, "scope": "griffin"}, headers=owner).status_code == 200
    for scope in ("nope", "image_gen"):
        r = client.get("/api/cc/list", params={"scope": scope, "target": "x"}, headers=owner)
        assert r.status_code == 400 and r.json()["detail"] == "아직 열 수 없는 대화 묶음이에요"
        r = client.post("/api/cc/sessions", json={"repo_id": 1, "text": "안녕", "scope": scope}, headers=owner)
        assert r.status_code == 400 and r.json()["detail"] == "아직 열 수 없는 대화 묶음이에요"
    # tf_module은 그 대상 모듈을 볼 수 있어야 한다(tf 노드가 없는 이 시험 서버에서는 볼 수 없는 tf)
    r = client.get("/api/cc/list", params={"scope": "tf_module", "target": "moonlet:/:/DV"}, headers=owner)
    assert r.status_code == 400 and r.json()["detail"] == "볼 수 없는 tf예요"
    assert client.post("/api/cc/sessions", json={"repo_id": 1, "text": "안녕", "scope": "griffin"}, headers=owner).status_code == 200


def test_tf_module_session_slots():
    """tf 모듈 대화 세션(claude backend)도 플러그인 선언 그대로 — backend가 빼는 칸이 없다."""
    s = {**fx.SESSIONS[0], "repo_id": 0, "scope": "tf_module", "target": "moonlet:/:/DV"}
    assert cc_view.slots(s) == cp.TF_MODULE_SLOTS
