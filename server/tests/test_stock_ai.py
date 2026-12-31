"""주식 AI 에이전트(집주인 지시 LEADER-1356, 설계 UX-431, 결정 UP-405 A · UP-406 A · UP-407 나 · UP-408 원래대로).

명세 7절의 시험:
- 장 시간 계산: 서머타임 전후(미장 토론 21:00 ↔ 22:00), 국내 10시 개장일(국장 토론 09:00), 미국 휴장일, 건너뛰는 일·월요일 아침.
- 관심 종목 10개 한도 · 보유 종목 중복.
- 같은 날 같은 시장은 두 번 돌지 않는다 · 재시작 따라잡기(장 시작 전이면 남은 종목만, 지났으면 건너뜀).
- 알림은 집주인 Android에만, 누르면 stock/report?day=그날. 주문·초안은 어디에도 생기지 않는다.
가짜 토스(ScreenBroker)의 장 운영 정보는 날짜마다 답하는 가짜(_calendar)이고, AI 답은 가짜 ask다.
"""

import asyncio
import json
from datetime import date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from stock_fixtures import NOW, overview
from test_ccengine import _bare_engine
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_messaging import auth, client, push  # noqa: F401
from test_stock import me  # noqa: F401
from test_stock_nova import _local
from test_stock_screens import _fresh, clock, desk, page, rendered, shown, svc, tap, toss  # noqa: F401
from test_ui import walk

from moonlet_server import nova_packs
from moonlet_server.ccengine import stockdesk
from moonlet_server.models import Message, MessageLink
from moonlet_server.stock import ai_agent as ai
from moonlet_server.stock import checks
from moonlet_server.stock.models import StockOrder, StockReport

KST = checks.KST
MON, TUE, WED, THU = date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26)
SUN = date(2026, 11, 22)
CSAT = date(2026, 11, 19)  # 수능 — 국내 10시 개장
DST = date(2026, 10, 30)  # 미국 서머타임 마지막 금요일(11-01에 끝남)
THANKSGIVING = THU  # 미국 휴장


def at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=KST)


def _result(v):
    return httpx.Response(200, json={"result": v})


def _calendar(toss, kr_closed=(), us_closed=(THANKSGIVING,)):
    """날짜(date 인자)마다 답하는 토스 장 운영 정보. 주말·kr_closed·us_closed는 휴장(세션 없음). 수능은 10:00~16:30, 미국은 3/8~11/1 서머타임."""
    def kr(r):
        d = date.fromisoformat(r.url.params.get("date") or WED.isoformat())
        if d.weekday() >= 5 or d in kr_closed:
            return _result({"today": {"date": d.isoformat(), "integrated": {}}})
        a, b = ("10:00", "16:30") if d == CSAT else ("09:00", "15:30")
        return _result({"today": {"date": d.isoformat(), "integrated": {
            "regularMarket": {"startTime": f"{d}T{a}:00+09:00", "endTime": f"{d}T{b}:00+09:00"}}}})

    def us(r):
        d = date.fromisoformat(r.url.params["date"])
        if d.weekday() >= 5 or d in us_closed:
            return _result({"today": {"date": d.isoformat()}})
        summer = date(d.year, 3, 8) <= d < date(d.year, 11, 1)
        a, b = ("22:30", "05:00") if summer else ("23:30", "06:00")
        return _result({"today": {"date": d.isoformat(), "regularMarket": {"startTime": f"{d}T{a}:00+09:00",
                                                                           "endTime": f"{d + timedelta(days=1)}T{b}:00+09:00"}}})

    toss.override["/api/v1/market-calendar/KR"] = kr
    toss.override["/api/v1/market-calendar/US"] = us


class FakeAsk:
    """사자·팔자·정리·아침 정리 역할마다 정해진 답. fail = 이 말이 프롬프트에 있으면 실패(한도 등)."""

    def __init__(self, fail: tuple[str, ...] = ()):
        self.calls: list[tuple[str, str]] = []
        self.fail = fail

    def __call__(self, system: str, prompt: str):
        self.calls.append((system, prompt))
        if any(f in prompt or f in system for f in self.fail):
            raise RuntimeError("limit")
        tok = {"calls": 1, "input": 1000, "output": 100}
        if "정리 역할" in system:
            ask = json.loads(prompt)
            return {"verdict": "buy" if ask["종목"]["symbol"] == "000001" else "sell", "line": "수주가 늘어 사자 쪽이 앞서요",
                    "changed": ["첫 토론이에요"] if ask["어제 리포트"] == "없음(첫 토론)" else ["어제 팔자 → 오늘 사자"],
                    "buy": [{"text": "4분기 수주 늘어", "source_url": "https://news.example.com/0", "date": "2026-11-25"},
                            {"text": "지어낸 목표가", "source_url": "https://made.up/x", "date": "2026-11-25"}],
                    "sell": [{"text": "외국인 매도", "source_url": None, "date": None}]}, tok
        if "아침 정리" in system:
            got = json.loads(prompt)["종목"]
            return {"items": [{"symbol": s, "points": [f"{v['name']} 요점 하나", "요점 둘", "요점 셋"]} for s, v in got.items()]}, tok
        return {"points": [{"text": "근거", "source_url": "https://news.example.com/0", "date": "2026-11-25"}]}, tok

    def asked(self, role: str) -> list[str]:
        return [json.loads(p)["종목"]["symbol"] for s, p in self.calls if role in s]


@pytest.fixture
def agent(client, svc, toss, me, monkeypatch):  # noqa: F811
    _calendar(toss)
    monkeypatch.setattr(ai.StockAi, "bundle", lambda self, uid, symbol: {"news": {"articles": [{"url": "https://news.example.com/0"}]}})
    return ai.StockAi(svc, None, client.app.state.messenger, FakeAsk())


def rows(app, **where):
    with app.state.db.open() as s:
        q = select(StockReport)
        for k, v in where.items():
            q = q.where(getattr(StockReport, k) == v)
        return [(r.kind, r.market, r.symbol, r.day, json.loads(r.body)) for r in s.scalars(q.order_by(StockReport.id))]


def run_starts(a: ai.StockAi, tick: ai.Tick) -> list:
    """tick이 시작하라고 한 토론을 그 자리에서 돌린다(루프가 스레드로 하는 일). 돌려주는 것: 보낼 알림."""
    out = []
    for uid, market, day, opens in tick.starts:
        if tell := a.debate(uid, market, day, datetime.fromisoformat(opens)):
            out.append(tell)
        a._jobs.discard((uid, market, day))
    return out


# ---- 장 시간 ----------------------------------------------------------------------


def test_regular_market_reads_toss_hours(svc, toss, me):  # noqa: F811
    """시각은 고정이 아니라 그날 토스 값 — 서머타임·국내 늦은 개장일·미국 휴장일."""
    _calendar(toss)
    assert checks.regular_market(svc, me, "KR", WED) == (at(WED, 9), at(WED, 15, 30))
    assert checks.regular_market(svc, me, "KR", CSAT)[0] == at(CSAT, 10)
    assert checks.regular_market(svc, me, "KR", SUN) is False
    assert checks.regular_market(svc, me, "US", WED)[0] == at(WED, 23, 30)  # 겨울
    assert checks.regular_market(svc, me, "US", DST)[0] == at(DST, 22, 30)  # 서머타임
    assert checks.regular_market(svc, me, "US", THANKSGIVING) is False
    toss.override["/api/v1/market-calendar/US"] = lambda r: httpx.Response(500, json={})
    assert checks.regular_market(svc, me, "US", date(2026, 12, 1)) is None  # 못 받음 ≠ 휴장


@pytest.mark.parametrize("day, market, first, before", [
    (WED, "KR", at(WED, 8), at(WED, 7, 58)),  # 국장 = 09:00 − 60분
    (CSAT, "KR", at(CSAT, 9), at(CSAT, 8, 58)),  # 수능 10시 개장 → 09:00
    (WED, "US", at(WED, 22), at(WED, 21, 58)),  # 미장 겨울 23:30 − 90분
    (DST, "US", at(DST, 21), at(DST, 20, 58)),  # 서머타임 22:30 − 90분
])
def test_debate_starts_at_market_open_minus_lead(agent, me, day, market, first, before):  # noqa: F811
    assert [s[1] for s in agent.tick(before).starts if s[1] == market] == []
    starts = [s for s in agent.tick(first).starts if s[1] == market]
    assert starts == [(me, market, day.isoformat(), (first + ai.LEAD[market]).isoformat())]


def test_no_debate_on_holidays(agent):
    assert [s for s in agent.tick(at(THANKSGIVING, 22, 30)).starts if s[1] == "US"] == []  # 미국 휴장
    assert agent.tick(at(SUN, 8, 30)).starts == [] and agent.tick(at(SUN, 22, 30)).starts == []


# ---- 같은 날 한 번 · 재시작 --------------------------------------------------------


def test_same_day_runs_once_even_after_restart(client, agent, svc, me):  # noqa: F811
    t = agent.tick(at(WED, 8, 1))
    run_starts(agent, t)
    head = ai.report(svc._db, me, "debate", "KR", "", WED.isoformat())
    # 보유 국내 종목(가나전자·다라바이오·마바금융) — 종목당 3번(사자·팔자·정리)
    assert head["state"] == "done" and [s for s, _ in head["symbols"]] == ["000001", "000002", "000004"]
    assert len(agent.ask.calls) == 9 and head["tokens"] == {"calls": 9, "input": 9000, "output": 900}
    assert agent.tick(at(WED, 8, 3)).starts == []
    again = ai.StockAi(svc, None, None, FakeAsk())  # 서버를 다시 켬
    assert again.tick(at(WED, 8, 5)).starts == [] and again.ask.calls == []
    assert not ai.put(svc._db, me, "debate", "KR", "", WED.isoformat(), {})  # 유일 제약


def test_restart_before_open_resumes_only_the_rest(client, agent, svc, me):  # noqa: F811
    day = WED.isoformat()
    ai.put(svc._db, me, "debate", "KR", "", day, {"state": "running", "symbols": [["000001", "가나전자"], ["000002", "다라바이오"]],
                                                   "open": at(WED, 9).isoformat(), "pushed": False})
    ai.put(svc._db, me, "debate", "KR", "000001", day, {"name": "가나전자", "verdict": "hold", "line": "앞서 끝남"})
    t = agent.tick(at(WED, 8, 40))
    assert [s[1] for s in t.starts] == ["KR"]
    run_starts(agent, t)
    assert agent.ask.asked("정리 역할") == ["000002"]  # 끝난 종목은 다시 묻지 않는다
    assert ai.report(svc._db, me, "debate", "KR", "000001", day)["line"] == "앞서 끝남"


def test_restart_after_open_skips_the_day(client, agent, svc, me, caplog):  # noqa: F811
    day = WED.isoformat()
    ai.put(svc._db, me, "debate", "KR", "", day, {"state": "running", "symbols": [["000001", "가나전자"]], "open": at(WED, 9).isoformat(),
                                                   "pushed": False})
    caplog.set_level("INFO")
    assert agent.tick(at(WED, 9, 5)).starts == []
    head = ai.report(svc._db, me, "debate", "KR", "", day)
    assert head["state"] == "done" and head["stopped"] and head["pushed"]
    assert agent.verdict_lines(me, "KR", day) == ["가나전자 오늘 토론 못 함(서버가 꺼져 있었어요)"]
    # 묶음도 없이 장 시작이 지났으면(그날 내내 꺼져 있었음) 건너뜀 — 로그 한 줄
    assert [s for s in agent.tick(at(WED, 23, 40)).starts if s[1] == "US"] == []
    assert ai.report(svc._db, me, "debate", "US", "", day) is None
    assert sum("미장 장 시작" in r.message and "건너뜀" in r.message for r in caplog.records) == 1
    agent.tick(at(WED, 23, 42))
    assert sum("미장 장 시작" in r.message and "건너뜀" in r.message for r in caplog.records) == 1  # 한 번만


# ---- 아침 정리 · 푸시 --------------------------------------------------------------


@pytest.mark.parametrize("day", [SUN, MON])
def test_brief_skipped_on_sunday_and_monday(client, agent, svc, me, day):  # noqa: F811
    t = agent.tick(at(day, 9, 1))
    assert t.tells == [] and ai.report(svc._db, me, "brief", "", "", day.isoformat()) == {"state": "skipped"}


def test_brief_skipped_after_holiday_but_kr_debate_still_pushed(client, svc, toss, me, monkeypatch):  # noqa: F811
    """둘 다 쉰 다음 날(#3 나) — 아침 정리는 건너뛰고 그날 국장 결론만 따로."""
    _calendar(toss, kr_closed=(TUE,), us_closed=(TUE,))
    monkeypatch.setattr(ai.StockAi, "bundle", lambda self, uid, symbol: {})
    a = ai.StockAi(svc, None, None, FakeAsk())
    run_starts(a, a.tick(at(WED, 8, 1)))
    t = a.tick(at(WED, 9, 1))
    assert ai.report(svc._db, me, "brief", "", "", WED.isoformat()) == {"state": "skipped"}
    assert [x.title for x in t.tells] == ["국장 찬반 토론 · 3종목 · 09:00 장 시작"]
    assert t.tells[0].body.splitlines()[0] == "가나전자 사자 우세 — 수주가 늘어 사자 쪽이 앞서요"
    assert a.tick(at(WED, 9, 3)).tells == []  # 한 번만


def test_monday_kr_conclusion_alone_waits_for_nine(client, agent, svc, me):  # noqa: F811
    run_starts(agent, agent.tick(at(MON, 8, 1)))
    assert agent.tick(at(MON, 8, 50)).tells == []  # 9시 전에는 보내지 않는다
    assert [x.title for x in agent.tick(at(MON, 9, 1)).tells] == ["국장 찬반 토론 · 3종목 · 09:00 장 시작"]


def test_brief_on_a_trading_morning_carries_kr_verdicts(client, agent, svc, me):  # noqa: F811
    run_starts(agent, agent.tick(at(WED, 8, 1)))
    t = agent.tick(at(WED, 9, 1))
    (tell,) = t.tells
    assert tell.title.startswith("보유 종목 아침 정리 · 평가금 ▲ +") and tell.day == WED.isoformat()
    lines = tell.body.splitlines()
    assert lines[0] == "가나전자 ▲ +1.6% · 가나전자 요점 하나" and lines[1].startswith("다라바이오 ▼ −1.3%")
    assert "평가금 원화 2,759,500원(▲ +12,300) · 달러 $712.12(▼ −1.42) · 환율 1,400.00 → 1,400.00" in lines
    assert "국장 토론: 가나전자 사자 우세 — 수주가 늘어 사자 쪽이 앞서요" in lines and ai.MSG_NO_AI not in lines
    brief = ai.report(svc._db, me, "brief", "", "", WED.isoformat())
    assert brief["state"] == "sent" and brief["items"][0]["points"] == ["가나전자 요점 하나", "요점 둘", "요점 셋"]
    assert agent.tick(at(WED, 9, 3)).tells == []  # 국장 결론을 따로 또 보내지 않는다


def test_kr_debate_late_is_pushed_separately(client, agent, svc, me):  # noqa: F811
    """국장 토론이 9시까지 안 끝나면 아침 정리는 결론 없이, 끝나면 결론만 따로."""
    t = agent.tick(at(WED, 8, 55))
    tells = agent.tick(at(WED, 9, 1)).tells  # 아직 돌기 전
    assert len(tells) == 1 and not any(x.startswith("국장 토론") for x in tells[0].body.splitlines())
    run_starts(agent, t)
    assert [x.title for x in agent.tick(at(WED, 9, 20)).tells] == ["국장 찬반 토론 · 3종목 · 09:00 장 시작"]


def test_brief_numbers_only_when_ai_fails(client, svc, toss, me, monkeypatch):  # noqa: F811
    _calendar(toss)
    monkeypatch.setattr(ai.StockAi, "bundle", lambda self, uid, symbol: {})
    a = ai.StockAi(svc, None, None, FakeAsk(fail=("아침 정리",)))
    (tell,) = a.tick(at(WED, 9, 1)).tells
    lines = tell.body.splitlines()
    assert lines[0] == "가나전자 ▲ +1.6%" and lines[-1] == ai.MSG_NO_AI


def test_us_debate_pushes_when_done_and_link_opens_report(client, agent, svc, me):  # noqa: F811
    tells = run_starts(agent, agent.tick(at(WED, 22, 1)))
    assert [(x.title, x.day) for x in tells] == [("미장 찬반 토론 · 2종목 · 23:30 장 시작", WED.isoformat())]
    assert tells[0].body.splitlines() == ["알파 팔자 우세 — 수주가 늘어 사자 쪽이 앞서요", "베타 팔자 우세 — 수주가 늘어 사자 쪽이 앞서요"]
    asyncio.run(agent.deliver(ai.Tick(tells=tells)))
    with client.app.state.db.open() as s:
        m = s.scalars(select(Message).where(Message.kind == "stock_ai")).one()
        link = s.get(MessageLink, m.id)
        assert m.title == "미장 찬반 토론 · 2종목 · 23:30 장 시작"
        assert (link.menu, link.route, json.loads(link.params)) == ("stock", "stock/report", {"day": WED.isoformat()})


def test_debate_keeps_only_bundle_links_and_records_failures(client, svc, toss, me, monkeypatch):  # noqa: F811
    _calendar(toss)
    monkeypatch.setattr(ai.StockAi, "bundle", lambda self, uid, symbol: {"news": {"articles": [{"url": "https://news.example.com/0"}]}})
    a = ai.StockAi(svc, None, None, FakeAsk(fail=("다라바이오",)))
    run_starts(a, a.tick(at(WED, 8, 1)))
    one = ai.report(svc._db, me, "debate", "KR", "000001", WED.isoformat())
    assert one["verdict"] == "buy" and [p["source_url"] for p in one["buy"]] == ["https://news.example.com/0", None]  # 지어낸 링크는 지움
    assert ai.report(svc._db, me, "debate", "KR", "000002", WED.isoformat())["error"] == "AI가 답하지 못함"
    assert "다라바이오 오늘 토론 못 함(AI가 답하지 못함)" in a.verdict_lines(me, "KR", WED.isoformat())
    # 어제 리포트를 정리 역할에 넣는다
    run_starts(a, a.tick(at(THU, 8, 1)))
    assert ai.report(svc._db, me, "debate", "KR", "000001", THU.isoformat())["changed"] == ["어제 팔자 → 오늘 사자"]


def test_prompts_share_nova_number_rules():
    """숫자 인용 규칙은 노바와 토론이 같은 글(nova_packs.NUMBER_RULES — 197~209줄을 상수로 뺐다)."""
    assert nova_packs.NUMBER_RULES in nova_packs.STOCK_PROMPT
    assert "#999" in nova_packs.NUMBER_RULES and "billion 값 × 10 = 억 달러" in nova_packs.NUMBER_RULES
    for p in ai._prompts():
        assert nova_packs.NUMBER_RULES in p
    assert "찬반 토론은 매일 보유 + 관심 종목으로 돈다" in nova_packs.STOCK_PROMPT and "관심은 10개까지" in nova_packs.STOCK_PROMPT


def test_real_bundle_uses_nova_tool_functions(client, svc, toss, me):  # noqa: F811
    _calendar(toss)
    got = ai.StockAi(svc).bundle(me, "000001")
    assert set(got) == {"quote", "news", "filings", "earnings", "price_history"}
    assert got["quote"]["name"] == "가나전자" and "summary" in got["price_history"]


def test_old_reports_are_pruned_after_30_days(client, agent, svc, me):  # noqa: F811
    ai.put(svc._db, me, "brief", "", "", (WED - timedelta(days=31)).isoformat(), {"state": "skipped"})
    ai.put(svc._db, me, "brief", "", "", (WED - timedelta(days=30)).isoformat(), {"state": "skipped"})
    agent.tick(at(WED, 7))
    assert [r[3] for r in rows(client.app)] == [(WED - timedelta(days=30)).isoformat()]


def test_no_order_or_draft_anywhere(client, agent, svc, me):  # noqa: F811
    run_starts(agent, agent.tick(at(WED, 8, 1)))
    agent.tick(at(WED, 9, 1))
    run_starts(agent, agent.tick(at(WED, 22, 1)))
    with client.app.state.db.open() as s:
        assert s.scalars(select(StockOrder)).all() == []
    with open(ai.__file__) as f:
        text = f.read()
    for word in ("orders_desk", "draft(", "mandates.", "confirm("):  # 주문·초안·위임장을 부르는 길이 없다
        assert word not in text, word


# ---- 관심 종목 --------------------------------------------------------------------


def test_watchlist_limit_and_held(client, svc, me):  # noqa: F811
    for s in ("000009", "000005", "000006", "000007", "000008", "000010", "000011", "000012", "005930"):
        assert ai.watch_add(svc, me, s, "screen").ok, s
    added = ai.watch_add(svc, me, "aapl", "nova")
    assert added.ok and added.count == 10 and added.message.endswith("(10/10)")
    got = {w.symbol: (w.market, w.added_by) for w in ai.watchlist(svc._db, me)}
    assert got["005930"] == ("KR", "screen") and got["AAPL"] == ("US", "nova")  # 국내 6자리 = KR, 미국 티커 = US
    full = ai.watch_add(svc, me, "ZZZZ", "screen")
    assert (full.ok, full.message) == (False, "관심 종목이 가득 찼어요(10/10). 하나를 빼 주세요")
    assert len(ai.watchlist(svc._db, me)) == 10  # 자동으로 빼지 않는다
    assert ai.watch_remove(svc._db, me, "000005")
    held = ai.watch_add(svc, me, "000001", "screen")  # 보유 종목
    assert (held.ok, held.message) == (False, "보유 종목은 늘 토론해요")
    assert ai.watch_add(svc, me, "000009", "screen").message == "이미 관심 종목이에요"


def test_watchlist_joins_debate_targets(client, svc, me):  # noqa: F811
    ai.watch_add(svc, me, "000009", "screen")
    ai.watch_add(svc, me, "AAPL", "screen")
    assert ai.targets(svc, me, "KR") == [("000001", "가나전자"), ("000002", "다라바이오"), ("000004", "마바금융"), ("000009", "사아중공업")]
    assert [s for s, _ in ai.targets(svc, me, "US")] == ["ALFA", "BETA", "AAPL"]


def test_nova_watchlist_tools_and_engine_said_check(cfg, client, svc, me, monkeypatch):  # noqa: F811
    got = _local(client, "watchlist_add", symbol="000009", owner_said="사아중공업 관심 종목에 넣어줘")
    assert got["ok"] and got["count"] == "1/10" and got["watchlist"] == [{"symbol": "000009", "name": "사아중공업", "market": "KR"}]
    listed = _local(client, "watchlist_list")
    assert [h["symbol"] for h in listed["held"]] == ["000001", "000002", "000004", "ALFA", "BETA"] and "10개까지" in listed["note"]
    refused = _local(client, "watchlist_add", symbol="000001", owner_said="x")
    assert (refused["ok"], refused["error"]) == (False, "보유 종목은 늘 토론해요")
    assert _local(client, "watchlist_remove", symbol="000009", owner_said="빼줘")["ok"]
    # 엔진: 쓰기는 owner_said가 이 대화 사람 말에 있어야 넘긴다
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: None
    calls = []
    monkeypatch.setattr(stockdesk.link, "request", lambda url, tf, method, path, body=None: calls.append((path, body)) or {"ok": True, "data": {"ok": True}})
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="stock")["id"]
    for said in ("", "넣어줘"):
        got = asyncio.run(stockdesk.call(e, sid, 1, "watchlist_add", {"symbol": "000009", "owner_said": said}))
        assert got["ok"] is False and "owner_said" in got["error"]
    assert calls == []
    e.store.add_event(sid, None, "user", {"text": "사아중공업 넣어줘"})
    assert asyncio.run(stockdesk.call(e, sid, 1, "watchlist_add", {"symbol": "000009", "owner_said": "사아중공업 넣어줘"}))["ok"]
    assert calls == [("/stock/watchlist_add", {"symbol": "000009", "owner_said": "사아중공업 넣어줘"})]
    assert asyncio.run(stockdesk.call(e, sid, 1, "watchlist_list", {}))["ok"] and len(calls) == 2  # 읽기는 확인 없이


# ---- 화면 --------------------------------------------------------------------------


def test_menu_has_ai_report_last_and_home_unchanged(svc, page):  # noqa: F811
    p = page("stock")
    more = p["actions"][-1]
    items = [n for n in walk(more["action"]["body"]) if n.get("type") == "list_item"]
    assert items[-1]["headline"] == "AI 리포트" and items[-1]["action"] == {"type": "navigate", "route": "stock/report", "params": {}}
    assert "AI 리포트" not in shown({"body": p["body"]}) and "찬반 토론" not in shown({"body": p["body"]})


def test_report_empty_then_full(client, agent, svc, page, me, clock):  # noqa: F811
    p = page("stock/report")
    assert "첫 찬반 토론은 다음 장 시작 전에 와요" in shown(p) and "관심 종목 0/10" in shown(p)
    run_starts(agent, agent.tick(at(WED, 8, 1)))
    agent.tick(at(WED, 9, 1))
    clock[0] = int(at(WED, 14, 31).timestamp() * 1000)
    p = page("stock/report")
    assert p["title"] == "AI 리포트" and p["body"][0]["type"] == "chips" and p["body"][0]["value"] == WED.isoformat()
    text_ = shown(p)
    for need in ("아침 정리", "국장 찬반 토론", "미장 찬반 토론", "가나전자 요점 하나", "22:00에 시작해요", "관심 종목 0/10"):
        assert need in text_, need
    kr = [n for n in walk(p["body"]) if n.get("type") == "list_item" and n.get("headline") == "가나전자"][0]
    assert kr["action"] == {"type": "navigate", "route": "stock/report/one", "params": {"symbol": "000001", "day": WED.isoformat()}}
    assert [n["color"] for n in walk(kr["trailing"]) if n.get("type") == "text"] == ["danger"]  # 사자 우세 = 빨강
    # 건너뛴 날
    ai.put(svc._db, me, "brief", "", "", MON.isoformat(), {"state": "skipped"})
    clock[0] = int(at(MON, 12).timestamp() * 1000)
    assert "새 장이 없어 보내지 않은 날이에요" in shown(page("stock/report", day=MON.isoformat()))


@pytest.mark.parametrize("state", [None, "running", "done"])
def test_report_puts_us_debate_first_once_it_exists(client, agent, svc, page, me, clock, state):  # noqa: F811
    """미장 토론이 있는 날(도는 중·끝남)은 미장이 맨 위, 없으면 아침 정리부터. 지난 날을 골라도 같고 관심 종목 줄은 늘 맨 아래(#1224)."""
    run_starts(agent, agent.tick(at(WED, 8, 1)))
    agent.tick(at(WED, 9, 1))
    if state == "done":
        run_starts(agent, agent.tick(at(WED, 22, 1)))
    elif state == "running":
        ai.put(svc._db, me, "debate", "US", "", WED.isoformat(), {"state": "running", "symbols": [["ALFA", "알파"], ["BETA", "베타"]]})
    us, rest = ["미장 찬반 토론"], ["아침 정리", "국장 찬반 토론"]
    want = us + rest if state else rest + us
    for now in (at(WED, 22, 5), at(THU, 12)):
        clock[0] = int(now.timestamp() * 1000)
        p = page("stock/report", day=WED.isoformat())
        assert p["body"][0]["type"] == "chips" and p["body"][0]["value"] == WED.isoformat()
        text_ = shown(p)
        assert sorted(us + rest, key=text_.index) == want
        assert "관심 종목 0/10" in shown({"body": p["body"][-1:]})
        assert ("토론 중이에요 · 0/2종목" in text_) == (state == "running")


def test_report_one_shows_changes_verdict_and_sources(client, agent, svc, page, me):  # noqa: F811
    run_starts(agent, agent.tick(at(WED, 8, 1)))
    p = page("stock/report/one", symbol="000001", day=WED.isoformat())
    text_ = shown(p)
    assert p["title"] == "가나전자 찬반 토론"
    assert text_.index("어제와 달라진 점") < text_.index("사자 우세") < text_.index("사자 쪽 근거") < text_.index("팔자 쪽 근거")
    links = [n["click"]["url"] for n in walk(p["body"]) if isinstance(n.get("click"), dict) and n["click"].get("type") == "open_url"]
    assert links == ["https://news.example.com/0"]
    assert "날짜 모름 · 링크 없는 자료" in text_


def _picked(p) -> str:
    return [n for n in walk(p["body"]) if n.get("type") == "chips"][0]["value"]


@pytest.mark.parametrize("route, params", [("stock/report", {}), ("stock/report/one", {"symbol": "000001"})])
def test_picked_day_stays_on_redraw_but_not_the_next_day(svc, page, tap, me, clock, route, params):  # noqa: F811
    """사람이 고른 날만 그날 안에서 남는다. 새로 열거나 날이 바뀌면 오늘·가장 최근 토론(LEADER-1588)."""
    def put(d):
        ai.put(svc._db, me, "debate", "KR", "", d.isoformat(), {"state": "done", "symbols": [["000001", "가나전자"]]})
        ai.put(svc._db, me, "debate", "KR", "000001", d.isoformat(), {"name": "가나전자", "verdict": "buy", "line": "근거"})

    def go(**kw):
        return _picked(page(route, **kw))

    mon, tue, wed, thu = (d.isoformat() for d in (MON, TUE, WED, THU))
    put(MON)
    put(TUE)
    clock[0] = int(at(WED, 7).timestamp() * 1000)
    first = page(route, **params)
    assert _picked(first) == (wed if route == ai.REPORT else tue)
    put(WED)  # 같은 날 새 토론이 오면 기본값으로 연 화면도, 새로 연 화면도 그것
    assert go(**first["params"]) == go(**params) == wed
    # 알림으로 들어와 다른 날을 고른 뒤 저절로 다시 그려져도 고른 날(알림의 날로 돌아가지 않는다)
    alert = params | {"day": wed}
    pick = rendered(tap(route, "day", params=alert, form={"day": mon}))
    assert _picked(pick) == mon and go(**pick["params"]) == mon
    assert go(**alert) == wed and go(**params) == wed  # 알림·메뉴로 새로 열면 고른 날이 남지 않는다
    today = rendered(tap(route, "day", params=pick["params"], form={"day": wed}))
    put(THU)
    clock[0] = int(at(THU, 9).timestamp() * 1000)
    for p in (first, pick, today):  # 어제 화면이 남아 있다 다시 그려져도
        assert go(**p["params"]) == thu
    assert go(**params) == thu and go(**alert) == wed  # 링크가 준 날은 날이 바뀌어도 그날


@pytest.mark.parametrize("n", [0, 4, 10])
def test_watch_screen(client, svc, page, me, n):  # noqa: F811
    for s in ("000009", "000005", "000006", "000007", "000008", "000010", "000011", "000012", "005930", "AAPL")[:n]:
        ai.watch_add(svc, me, s, "screen")
    p = page("stock/watch")
    assert p["title"] == f"관심 종목 {n}/10"
    top = [x for x in walk(p["body"]) if x.get("type") == "list_item"][0]
    assert top["headline"] == "＋ 종목 찾아 넣기"
    if n == 10:
        assert "action" not in top and "가득 찼어요. 하나를 빼야 넣을 수 있어요" in shown(p)
    else:
        assert top["action"] == {"type": "navigate", "route": "stock/find", "params": {"pick": "watch"}}
    if n == 0:
        assert "관심 종목을 넣으면 매일 찬반 토론에 들어가요. 노바에게 말해도 돼요" in shown(p)
    closes = [x for x in walk(p["body"]) if x.get("type") == "icon_button"]
    assert len(closes) == n and all(c["action"]["name"] == "unwatch" for c in closes)


def test_find_pick_adds_and_close_removes(client, svc, page, tap, me):  # noqa: F811
    from stock_fixtures import add_listings
    add_listings(client.app, (("000009", "사아중공업"),))
    p = tap("stock/find", "find", {"pick": "watch"}, {"q": "사아"})
    row = [x for x in walk(p) if x.get("type") == "list_item" and x.get("headline") == "사아중공업"][0]
    assert row["action"] == {"type": "call", "name": "watch_add", "args": {"symbol": "000009"}}
    effects = tap("stock/find", "watch_add", {"pick": "watch"}, symbol="000009")
    assert effects[0]["message"] == "사아중공업을(를) 관심 종목에 넣었어요(1/10)" and effects[1] == {"type": "back"}
    plain = tap("stock/find", "find", {}, {"q": "사아"})  # 그냥 종목 찾기는 그대로 종목 화면
    assert [x for x in walk(plain) if x.get("headline") == "사아중공업"][0]["action"]["route"] == "stock/item"
    tap("stock/watch", "unwatch", symbol="000009")
    assert ai.watchlist(svc._db, me) == []


def test_item_card_only_for_debated_symbols(client, agent, svc, page, me):  # noqa: F811
    assert "찬반 토론 ·" not in shown(page("stock/item", symbol="000001"))  # 리포트가 아직 없다
    run_starts(agent, agent.tick(at(WED, 8, 1)))
    p = page("stock/item", symbol="000001")
    text_ = shown(p)
    assert "찬반 토론 · 11/25" in text_ and text_.index("내 보유") < text_.index("찬반 토론 · 11/25")
    card_ = [n for n in walk(p["body"]) if isinstance(n.get("click"), dict) and n["click"].get("route") == "stock/report/one"][0]
    assert card_["click"]["params"] == {"symbol": "000001", "day": WED.isoformat()}
    assert "찬반 토론 ·" not in shown(page("stock/item", symbol="000009"))  # 토론 대상 아님


def test_owner_only_and_android_only(client, agent, svc, me, monkeypatch):  # noqa: F811
    sent = []
    agent.messenger = type("M", (), {"send": lambda self, *a, **kw: sent.append((a, kw))})()
    asyncio.run(agent.step(at(WED, 9, 1)))
    assert sent and all(kw["platforms"] == {"android"} and kw["kind"] == "stock_ai" for _, kw in sent)
    assert agent.owners() == [me]
