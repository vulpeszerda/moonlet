"""그리핀 대화의 사용 한도 오류(issue #1135): 엔진 영어 원문 → 한국어 문구 + 풀리는 시각, 풀리기 전엔 [다시 받기] 없음.
네이티브 데이터(cc_view.chat)와 SDUI 노드(ui/screens/cc.chat) 두 길을 같이 본다. 시각은 서버 시간대(KST) 기준."""

from datetime import datetime

import pytest

from moonlet_server import cc_view
from moonlet_server.ui.screens import cc as ui

# 실제 엔진 원문(운영 2026-12-15)
CODEX = ("You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), visit "
         "https://chatgpt.com/codex/settings/usage to purchase more credits or try again at 3:48 PM.")
CLAUDE = "You've hit your limit · resets 4:50pm (Asia/Seoul)"


def ts(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute).timestamp()


def turn(error, at):
    return [{"kind": "user", "seq": 1, "at": at - 5, "data": {"text": "해 줘"}},
            {"kind": "turn_end", "seq": 2, "at": at, "data": {"status": "error", "error": error}}]


def native(events, now):
    items = cc_view.chat(events, now=now, regen=True)
    error = next(i["text"] for i in items if i["type"] == "error")
    return error, any(i.get("regen") for i in items)


def sdui(events, now):
    nodes = ui.chat(events, now=now, regen={"op": "regen"})
    return any(n.get("key") == "copy:2" for n in nodes)


@pytest.mark.parametrize("error, text", [
    (CODEX, "Codex 사용 한도에 걸렸어요 · 오후 3:48에 풀려요"),
    (CLAUDE, "Claude 사용 한도에 걸렸어요 · 오후 4:50에 풀려요"),
    ("You've hit your limit · resets 11am (Asia/Seoul)", "Claude 사용 한도에 걸렸어요 · 내일 오전 11:00에 풀려요"),
])
def test_limit_error_in_korean_and_no_regen_before_reset(error, text):
    events, now = turn(error, ts(15, 12, 50)), ts(15, 13)
    assert native(events, now) == (text, False)
    assert sdui(events, now) is False


@pytest.mark.parametrize("error", [CODEX, CLAUDE])
def test_regen_back_after_reset(error):
    events, now = turn(error, ts(15, 12, 50)), ts(15, 17)
    assert native(events, now)[1] is True
    assert sdui(events, now) is True


def test_unreadable_reset_keeps_regen():
    events, now = turn("You've hit your usage limit.", ts(15, 12)), ts(15, 12, 1)
    assert native(events, now) == ("AI 사용 한도에 걸렸어요", True)  # 원문 꼴로 어느 AI인지 못 가르면 'AI'
    assert sdui(events, now) is True
    assert native(turn("Codex 사용 한도에 걸렸어요(usage limit reached)", ts(15, 12)), now) == ("Codex 사용 한도에 걸렸어요", True)


def test_reset_past_midnight_is_next_day():
    events = turn("You've hit your limit · resets 2:50am (Asia/Seoul)", ts(15, 23))
    assert native(events, ts(15, 23, 1)) == ("Claude 사용 한도에 걸렸어요 · 내일 오전 2:50에 풀려요", False)
    assert native(events, ts(16, 1)) == ("Claude 사용 한도에 걸렸어요 · 오전 2:50에 풀려요", False)  # 자정 지나 다시 그리면 '오늘'
    assert native(events, ts(16, 3))[1] is True


def test_weekly_reset_with_date():
    events = turn("You've hit your weekly limit · resets Dec 20 at 7pm (Asia/Seoul)", ts(15, 10))
    assert native(events, ts(15, 11)) == ("Claude 사용 한도에 걸렸어요 · 12월 20일 오후 7:00에 풀려요", False)


def test_non_limit_error_unchanged():
    msg = "grok이 비밀 폴더를 건드리려 해서 이 턴을 끊었어요"
    events = turn(msg, ts(15, 12))
    assert native(events, ts(15, 12, 1)) == (msg, True)
    assert sdui(events, ts(15, 12, 1)) is True


def test_limit_after_partial_answer_hides_regen():
    """일하다 한도에 걸린 턴(답이 조금 있고 오류) — 풀리기 전엔 답 복사 줄에도 [다시 받기]가 없다."""
    at = ts(15, 12, 50)
    events = [{"kind": "user", "seq": 1, "at": at - 9, "data": {"text": "해 줘"}},
              {"kind": "text", "seq": 2, "at": at - 5, "data": {"text": "하는 중"}},
              {"kind": "turn_end", "seq": 3, "at": at, "data": {"status": "error", "error": CODEX}}]
    assert not any(i.get("regen") for i in cc_view.chat(events, now=ts(15, 13), regen=True))
    assert any(i.get("regen") for i in cc_view.chat(events, now=ts(15, 16), regen=True))
