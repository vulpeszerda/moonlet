"""답 끝 화면(AR-35 PR-3, T10): 답은 나왔고 백그라운드 작업만 남은 턴 — 상태 줄·작업 줄 [멈추기]·목록 상태·푸시.
엔진 응답에 `answered`·`jobs` 칸이 없으면(옛 엔진) 지금 화면 그대로 그린다."""

from moonlet_server.cc import notice_payload
from moonlet_server.ui.screens import cc as screen

from cc_fixtures import BG_LIVE, BG_SESSION, LIVE, FakeEngine
from test_api import OWNER, FakeGoogle, client, login  # noqa: F401
from test_cc import _screen, _screen11, action
from test_ui import walk


def _buttons(node, name):
    return [n for n in walk({"body": node} if isinstance(node, list) else node)
            if n.get("type") == "button" and n["action"].get("name") == name]


def test_live_answered_nodes():
    now = screen.live_now(BG_LIVE)
    st = [n for n in walk({"body": now}) if n.get("type") == "status"]
    assert [(n["label"], n["tone"], n["style"]) for n in st] == [("답 끝 · 백그라운드 작업 1개 실행 중", "idle", "dot_text")]
    texts = [n["text"] for n in walk({"body": now}) if n.get("type") == "text"]
    assert "⚙ find / -name codex 2>/dev/null · 명령 · 4분 10초" in texts
    assert [b["action"] for b in _buttons(now, "stop_job")] == [{"type": "call", "name": "stop_job", "args": {"job": "b7x2"}}]
    card = screen.live_card(BG_LIVE, stoppable=True)
    assert [n["label"] for n in walk(card) if n.get("type") == "status"] == ["답 끝"]
    assert len(_buttons(card, "stop_job")) == 1 and len(_buttons(card, "stop")) == 1


def test_live_without_answered_fields_is_unchanged():
    """옛 엔진(answered·jobs 없음)·생각 중이면 움직이는 점 그대로, 작업 줄 없음."""
    for live in (LIVE, {**LIVE, "answered": False, "jobs": BG_LIVE["jobs"]}):
        now = screen.live_now(live)
        assert [n["style"] for n in walk({"body": now}) if n.get("type") == "status"] == ["working"]
        assert not _buttons(now, "stop_job")
        assert [n["label"] for n in walk(screen.live_card(live)) if n.get("type") == "status"] == ["실행 중"]


def test_state_and_push():
    assert screen.state_of(BG_SESSION) == ("답 끝 · 작업 1개", "human")
    assert screen.state_of({**BG_SESSION, "answered": False}) == ("실행 중", "live")
    assert screen.state_of({k: v for k, v in BG_SESSION.items() if k not in ("answered", "jobs")}) == ("실행 중", "live")
    push = notice_payload({"kind": "answered", "session": 17, "data": {"result": "찾는 중이에요\n둘째 줄", "jobs": [{"id": "b"}]}})
    assert push["title"] == "그리핀: 답이 끝났어요 · 백그라운드 작업 1개" and push["body"] == "찾는 중이에요"
    assert push["tag"] == "cc:17"  # 나중의 턴 끝 푸시가 같은 tag로 덮는다


def test_session_screen_and_stop_job_action(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    page = _screen(client, owner, "admin.cc/session", {"s": "18"}).json()
    assert page["subtitle"].startswith("답 끝 · 작업 1개")
    assert [b["action"]["args"] for b in _buttons(page, "stop_job")] == [{"job": "b7x2"}]
    # 답 끝에 쓴 글은 줄 서지 않고 바로 간다(AR-35 4.4) — "대기열" 안내를 쓰지 않는다. 중지는 그대로
    box = page["composer"]
    assert box["placeholder"] == "메시지를 적어요" and box.get("stop")
    old = _screen11(client, owner, "admin.cc/session", {"s": "18"}).json()  # 렌더러 11: 지금 턴 카드에도
    assert len(_buttons(old, "stop_job")) == 1
    r = action(client, owner, "admin.cc/session", "stop_job", params={"s": "18"}, args={"job": "b7x2"})
    assert r.status_code == 200, r.text
    assert ("stop_job", 18, "b7x2") in fake.calls
    assert action(client, owner, "admin.cc/session", "stop_job", params={"s": "18"}, args={}).status_code == 400
