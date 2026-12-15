"""주식 노바(집주인 지시 LEADER-1141, 화면 UX-334) — 노바 주식 대화의 도구 본체와 대화 맥락.

길: 노바 도구(엔진 MCP `moonlet_stock`) → 엔진 훅 `/v1/hook/stock`(stockdesk.py) → 서버 로컬 창구 `/stock/<op>`(rc_local.py) → 여기.
- 조회는 주식 화면과 같은 stock/service.py 함수만 부른다(LEADER-1142 6항 — 도구용으로 토스를 따로 부르지 않는다).
- 돌려주는 값은 칸을 골라 담는다(_pick) — 키·토큰·계좌 번호·계좌 순번은 어디에도 넣지 않는다.
- 주문은 초안만: orders_desk.draft(made_on="nova") — '확인을 기다리는 주문' 줄에 2분 동안 뜬다. 보내기(확인·지문)는 앱 확인 화면에서만이고,
  이 파일에는 확인·발송을 부르는 길이 없다(test_stock_nova가 글자로 맞댄다).
- 노바 주식 대화는 집주인만 연다(nova.resolve) — 그래서 로컬 창구는 집주인 몫으로 부른다(계산기와 같다).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from ...stock import StockError
from ...stock import checks
from ...stock import pnl as gains
from ...stock.calc import dec, previous_close
from ...stock.toss import as_dict
from . import stock_text as t

ORIGIN = "nova"  # 초안의 '적은 곳'(stock_text.MADE_ON "노바가 적음")
_HELD = ("symbol", "name", "quantity", "averagePurchasePrice", "currency", "marketCountry", "marketValue", "profitLoss", "dailyProfitLoss")
_TOTALS = ("marketValue", "profitLoss", "dailyProfitLoss")
_ORDER = ("orderId", "symbol", "side", "orderType", "status", "price", "quantity", "currency", "orderedAt", "canceledAt", "execution")
BOOK_LEVELS = 5
TRADES = 10


def _pick(x: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    d = as_dict(x)
    return {k: d[k] for k in keys if d.get(k) is not None}


def _now(stock) -> datetime:
    return datetime.fromtimestamp(stock.now_ms() / 1000, UTC)


def _session(session: Any) -> dict[str, Any]:
    if session is None:
        return {"open": None, "note": "장 정보를 못 받음"}
    if session is False:
        return {"open": False}
    return {"open": True, "session": t.SESSIONS.get(session[0], session[0]), "until": session[1]}


def _hours(day: Any, korea: bool) -> dict[str, Any]:
    d = as_dict(day)
    sessions = as_dict(d.get("integrated")) if korea else d
    out = {}
    for name in ("dayMarket", "preMarket", "regularMarket", "afterMarket"):
        s = as_dict(sessions.get(name))
        if s.get("startTime") and s.get("endTime"):
            out[t.SESSIONS[name]] = f"{s['startTime']} ~ {s['endTime']}"
    return {"date": d.get("date"), "sessions": out or "휴장"} if d.get("date") else {}


def market_status(stock, user_id: int) -> dict[str, Any]:
    """국내·미국: 지금 열렸나(checks.session_now — 홈과 같은 판정) · 오늘·다음 거래일 운영 구간(한국 시각 아님, 토스 값 그대로)."""
    now = _now(stock)
    out: dict[str, Any] = {"now": now.astimezone(checks.KST).isoformat(timespec="minutes")}
    for country, currency in (("KR", "KRW"), ("US", "USD")):
        one = _session(checks.session_now(stock, user_id, currency, now))
        try:
            cal = stock.market_calendar(user_id, country, None if country == "KR" else now.astimezone(checks.KST).date())
            one |= {k: v for k, v in (("today", _hours(cal.get("today"), country == "KR")),
                                      ("next_business_day", _hours(cal.get("nextBusinessDay"), country == "KR"))) if v}
        except StockError as e:
            one["calendar"] = e.message
        out[{"KR": "korea", "US": "us"}[country]] = one
    return out


def find_stock(stock, user_id: int, text: str) -> dict[str, Any]:
    return {"found": stock.search(user_id, text[:50], 10)}


def _held(stock, user_id: int) -> dict[str, Any]:
    h = stock.holdings(user_id)
    return {"items": [_pick(x, _HELD) for x in h["items"] if as_dict(x).get("symbol")], **_pick(h, _TOTALS)}


def holdings(stock, user_id: int) -> dict[str, Any]:
    """보유 + 원화 환산(LEADER-1354 4번): 환율·종목마다 원화 평가액·원화 합계·환차손익 — 주식 홈 요약 카드와 같은 함수로 센다."""
    from . import stock as ui
    h = stock.holdings(user_id)
    out = {"items": [_pick(x, _HELD) for x in h["items"] if as_dict(x).get("symbol")], **_pick(h, _TOTALS)}
    try:
        rate = ui._fx(stock.exchange_rate(user_id))
    except StockError:
        rate = None
    out["exchange_rate"] = str(rate) if rate is not None else None
    for item, x in zip(out["items"], [x for x in h["items"] if as_dict(x).get("symbol")]):
        krw = ui._krw_value(x, rate)
        item["market_value_krw"] = str(krw.quantize(Decimal(1))) if krw is not None else None
    out["total_krw"] = str(ui.krw_total(h, "marketValue.amount", rate).quantize(Decimal(1)))
    if rate is None and ui._amount(h, "marketValue.amount", "USD"):
        out["total_krw_note"] = "환율을 못 받아 원화만 더했다"
    fx = gains.fx_gain(stock, user_id, h["items"], rate)
    out["fx_gain_krw"] = str(fx.amount.quantize(Decimal(1))) if fx.amount is not None else None
    if fx.amount is not None:
        out["fx_buy_rate_avg"] = str(fx.avg_rate.quantize(Decimal("0.01")))
    else:
        out["fx_gain_why"] = fx.why
    for currency in ("KRW", "USD"):
        try:
            out[f"buying_power_{currency.lower()}"] = as_dict(stock.buying_power(user_id, currency)).get("cashBuyingPower")
        except StockError as e:
            out[f"buying_power_{currency.lower()}"] = e.message
    return out


def quote(stock, user_id: int, symbol: str) -> dict[str, Any]:
    """종목 화면(stock/item)과 같은 조회: 종목 정보 · 현재가 · 어제 종가(일봉) · 상하한가 · 최근 체결 · 내 보유."""
    info = next((x for x in stock.stocks(user_id, [symbol]) if x.get("symbol") == symbol), None)
    if info is None:
        raise StockError("no_stock", "없는 종목이다. find_stock으로 코드를 찾아라")
    cur = str(info.get("currency") or "")
    out: dict[str, Any] = {"symbol": symbol, "name": info.get("name"), "market": info.get("market"), "currency": cur}
    price = next((p for p in stock.prices(user_id, [symbol]) if p.get("symbol") == symbol), {})
    last = dec(price.get("lastPrice"))
    out |= {"last": price.get("lastPrice"), "as_of": price.get("timestamp")}
    try:
        at = datetime.fromisoformat(str(price.get("timestamp")))
    except ValueError:
        at = _now(stock)
    try:
        was = previous_close(stock.daily_candles(user_id, symbol, 5), at.astimezone(checks.KST).date())
        if was and last is not None:
            out |= {"previous_close": str(was), "change": str(last - was), "change_rate": f"{(last - was) / was:.4f}"}
    except StockError:
        pass
    if cur == "KRW":
        try:
            lim = stock.price_limits(user_id, symbol)
            out |= {"upper_limit": lim.get("upperLimitPrice"), "lower_limit": lim.get("lowerLimitPrice")}
        except StockError:
            pass
    try:
        out["recent_trades"] = [_pick(x, ("price", "volume", "timestamp")) for x in stock.trades(user_id, symbol, TRADES)]
    except StockError:
        out["recent_trades"] = t.NOT_GOT
    try:
        out["mine"] = next((_pick(x, _HELD) for x in stock.holdings(user_id)["items"] if as_dict(x).get("symbol") == symbol), None)
    except StockError as e:
        out["mine"] = e.message
    return out


def orderbook(stock, user_id: int, symbol: str) -> dict[str, Any]:
    b = stock.orderbook(user_id, symbol)
    return {"symbol": symbol, "currency": b.get("currency"), "as_of": b.get("timestamp"),
            "asks": [_pick(x, ("price", "volume")) for x in (b.get("asks") or [])[:BOOK_LEVELS]],
            "bids": [_pick(x, ("price", "volume")) for x in (b.get("bids") or [])[:BOOK_LEVELS]]}


NEWS_MAX = 10  # 뉴스 도구 한 번에 돌려주는 기사 수 상한(기본 5)


def _info_of(stock, user_id: int, symbol: str) -> dict[str, Any]:
    info = next((x for x in stock.stocks(user_id, [symbol]) if x.get("symbol") == symbol), None)
    if info is None:
        raise StockError("no_stock", "없는 종목이다. find_stock으로 코드를 찾아라")
    return info


# 빈 결과의 까닭(stock/info.Got.why) → 노바에게 주는 안내(LEADER-1354 1·3번 — "0건"과 "못 불렀다"를 가른다)
_WHY = {
    "no_key": "DART 인증키가 아직 없어 DART를 부르지 못했다 — 0건이라는 뜻이 아니다. 집주인이 DART 키를 넣으면 나온다(UP-351).",
    "bad_key": "DART가 인증키를 받아 주지 않았다(키 오류·만료) — 0건이라는 뜻이 아니다. 집주인에게 DART 키 확인이 필요하다고 알려라(UP-351).",
    "unknown": "DART 회사 목록에 없는 종목이다(ETF·리츠 등) — DART로는 찾을 수 없다. 필요하면 웹에서 찾아라.",
    "failed": "{src} 호출이 실패했다(연결 오류·요청 제한) — 0건이라는 뜻이 아니다. 잠시 뒤 다시 부르거나 웹에서 찾아라.",
}


def _why_note(why: str, src: str, none: str) -> tuple[str, str]:
    """(why, note) — why: no_key·bad_key·unknown·failed·none(불렀고 정말 0건)."""
    why = why if why in _WHY else "none"
    return why, none if why == "none" else _WHY[why].format(src=src)


def news(stock, user_id: int, symbol: str, count: Any = None) -> dict[str, Any]:
    """종목 화면 뉴스 칸과 같은 함수(stock/info.news_got — 구글 뉴스 RSS 최근 7일, 30분 캐시, LEADER-1175).
    해외 종목은 한글 이름에 더해 영문 이름(SEC 회사 이름)·티커로도 찾아 겹친 기사를 빼고 합친다(LEADER-1354 3번)."""
    info = _info_of(stock, user_id, symbol)
    name = str(info.get("name") or "")
    n = _count(count, 5, NEWS_MAX)
    english = "" if str(info.get("currency") or "") == "KRW" else stock.info.english_name(symbol)
    got = stock.info.news_got(name, n, english, "" if str(info.get("currency") or "") == "KRW" else symbol)
    out: dict[str, Any] = {"symbol": symbol, "name": name, "articles": [
        {"title": a.title, "press": a.press, "url": a.url, "published": a.published.isoformat(timespec="minutes") + "Z" if a.published else None}
        for a in got.rows]}
    if english:
        out["english_name"] = english
    if not got:
        out["why"], out["note"] = _why_note(got.why, "구글 뉴스", "찾은 뉴스가 없다(최근 7일, 검색은 성공)")
    return out


FILINGS_MAX = 20  # 공시 도구 한 번에 돌려주는 수 상한(기본 5)


def _count(value: Any, default: int, most: int) -> int:
    try:
        return max(1, min(most, int(value)))
    except (TypeError, ValueError):
        return default


def filings(stock, user_id: int, symbol: str, count: Any = None) -> dict[str, Any]:
    """국내 = 종목 화면 공시 칸과 같은 함수(stock/info.filings — DART 최근 90일).
    미국 = SEC EDGAR 공시 목록(stock/info.sec_filings — 최근 1년 10-K·10-Q·8-K 등, LEADER-1284)."""
    info = _info_of(stock, user_id, symbol)
    n = _count(count, 5, FILINGS_MAX)
    if str(info.get("currency") or "") == "KRW":
        got = stock.info.filings_got(symbol, n)
        rows = [{"title": f.title, "day": f.day.isoformat(), "url": f.url} for f in got.rows]
        out: dict[str, Any] = {"symbol": symbol, "name": info.get("name"), "source": "DART", "filings": rows}
        if not rows:  # 키 없음·호출 실패·정말 0건을 가른다(LEADER-1354 1번)
            out["why"], out["note"] = _why_note(got.why, "DART", "찾은 공시가 없다(DART 최근 90일, 호출은 성공)")
        return out
    sec = stock.info.sec_filings(symbol, n)
    rows = [{"form": f.title, "day": f.day.isoformat(), "url": f.url} for f in sec]
    out = {"symbol": symbol, "name": info.get("name"), "source": "SEC EDGAR", "filings": rows}
    if not rows:
        out["note"] = "찾은 공시가 없다(SEC 최근 1년)"
    return out


def _money(v: Any) -> str | None:
    return None if v is None else str(v)


def earnings(stock, user_id: int, symbol: str) -> dict[str, Any]:
    """분기 실적 최근 8분기 — 국내 DART kr_quarters_got(LEADER-1354 9번), 미국 SEC XBRL us_quarters(LEADER-1284). 종목 화면 실적 칸과 같은 자료원."""
    info = _info_of(stock, user_id, symbol)
    if str(info.get("currency") or "") == "KRW":
        got = stock.info.kr_quarters_got(symbol, 8)
        rows = [{"label": e.label, "revenue": _money(e.revenue[0]), "revenue_year_ago": _money(e.revenue[1]),
                 "operating": _money(e.operating[0]), "operating_year_ago": _money(e.operating[1]),
                 "net": _money(e.net[0]), "net_year_ago": _money(e.net[1])} for e in got.rows]
        out: dict[str, Any] = {"symbol": symbol, "name": info.get("name"), "currency": "KRW", "source": "DART(4분기 = 사업보고서 1년 − 1~3분기)",
                               "quarters": rows}
        if not rows:  # 키 없음·호출 실패·정말 0건을 가른다(LEADER-1354 1번)
            out["why"], out["note"] = _why_note(got.why, "DART", "DART에 정기보고서 실적이 없다(호출은 성공) — 웹에서 찾아라")
        return out
    us = stock.info.us_quarters(symbol, 8)
    rows = [{"label": e.label, "revenue": _money(e.revenue[0]), "operating": _money(e.operating[0]), "net": _money(e.net[0])} for e in us]
    out = {"symbol": symbol, "name": info.get("name"), "currency": "USD", "source": "SEC XBRL(달력 분기)", "quarters": rows}
    if not rows:
        out["note"] = "실적 자료를 못 찾았다 — 웹에서 찾아라"
    return out


HISTORY_DAYS = (7, 1825)  # price_history 달력 일수 범위(기본 365)
HISTORY_DAILY = 120  # 이 거래일 수까지는 일봉 그대로, 넘으면 주봉(2년 넘으면 월봉)
_CANDLE = ("openPrice", "highPrice", "lowPrice", "closePrice", "volume")


def price_history(stock, user_id: int, symbol: str, days: Any = None) -> dict[str, Any]:
    """과거 주가 — 종목 화면 차트와 같은 토스 일봉(stock/service.candles, 200개씩 nextBefore로 거슬러, LEADER-1284).
    길면 주·월 마지막 종가로 줄인다(노바 맥락을 아끼려고). 요약(처음·끝·등락률·최고·최저)은 일봉 전체로 센다."""
    info = _info_of(stock, user_id, symbol)
    n = max(HISTORY_DAYS[0], min(HISTORY_DAYS[1], _count(days, 365, HISTORY_DAYS[1])))
    since = (_now(stock).astimezone(checks.KST) - timedelta(days=n)).date().isoformat()
    rows: list[dict[str, Any]] = []
    before = None
    for _ in range(n // 200 + 2):  # 거래일은 달력일보다 적다 — 쪽 수는 넉넉히
        page = stock.candles(user_id, symbol, "1d", 200, before)
        rows += [c for c in page["candles"] if str(c.get("timestamp") or "")[:10] >= since]
        if not page["nextBefore"] or any(str(c.get("timestamp") or "")[:10] < since for c in page["candles"]):
            break
        before = page["nextBefore"]
    days_ = sorted(({"day": str(c.get("timestamp"))[:10], **_pick(c, _CANDLE)} for c in rows if dec(c.get("closePrice")) is not None),
                   key=lambda c: c["day"])
    out: dict[str, Any] = {"symbol": symbol, "name": info.get("name"), "currency": info.get("currency"), "days": n}
    if not days_:
        return out | {"rows": [], "note": "봉을 못 받았다"}
    closes = [(c["day"], dec(c["closePrice"])) for c in days_]
    hi, lo = max(closes, key=lambda x: x[1]), min(closes, key=lambda x: x[1])
    first, last = closes[0], closes[-1]
    out["summary"] = {"from": first[0], "to": last[0], "first_close": str(first[1]), "last_close": str(last[1]),
                      "change_rate": f"{(last[1] - first[1]) / first[1]:.4f}" if first[1] else None,
                      "high_close": str(hi[1]), "high_day": hi[0], "low_close": str(lo[1]), "low_day": lo[0], "trading_days": len(closes)}
    if len(days_) <= HISTORY_DAILY:
        return out | {"step": "일봉", "rows": days_}
    monthly = n > 730
    keyed: dict[str, dict[str, Any]] = {}
    for d, close in closes:  # 오래된 것부터 — 같은 구간의 마지막 날이 남는다
        k = d[:7] if monthly else date.fromisoformat(d).strftime("%G-W%V")
        keyed[k] = {"period": k, "day": d, "close": str(close)}
    return out | {"step": "월봉(그달 마지막 종가)" if monthly else "주봉(그 주 마지막 종가)", "rows": list(keyed.values())}


def _draft_view(o) -> dict[str, Any]:
    return {"id": o.id, "status": o.status, "title": o.title, "text": o.text, "expires_at": t.at_ms(o.expires_ms).isoformat(timespec="seconds"),
            "made_on": o.view.get("made_on"), "warnings": list(o.warnings)}


def orders(stock, user_id: int, status: str, symbol: str | None) -> dict[str, Any]:
    page = stock.orders(user_id, status, symbol or None, limit=20)
    return {"orders": [_pick(o, _ORDER) for o in page["orders"]],
            "waiting_drafts": [_draft_view(o) for o in stock.orders_desk.waiting(user_id)]}


def draft_order(stock, user_id: int, symbol: str, side: str, quantity: Any, order_type: str, price: Any) -> dict[str, Any]:
    """초안만(보내지 않는다). 손으로 [확인으로] 누른 것과 같은 검산을 지난다(orders_desk.draft). 1억원 이상은 노바가 못 만든다 —
    손 입력의 '금액 확인함' 칸을 노바가 대신 누르지 않는다."""
    o = stock.orders_desk.draft(user_id, side, symbol, quantity, order_type, price if order_type == "LIMIT" else None, made_on=ORIGIN)
    return {**_draft_view(o), "open": {"route": "stock/confirm", "params": {"id": o.id}},
            "note": "초안만 만들었다. 집주인이 확인 화면에서 지문을 대야 나간다. 2분이 지나면 없어진다."}


def draft_cancel(stock, user_id: int, order_id: str) -> dict[str, Any]:
    """미체결 주문 취소 초안(LEADER-1354 6번) — 주문 상세 [주문 취소]와 같은 orders_desk.draft_cancel. 확인 화면·지문 흐름 그대로."""
    o = stock.orders_desk.draft_cancel(user_id, order_id, made_on=ORIGIN)
    return {**_draft_view(o), "open": {"route": "stock/confirm", "params": {"id": o.id}},
            "note": "취소 초안만 만들었다. 집주인이 확인 화면에서 지문을 대야 나간다. 2분이 지나면 없어진다."}


def draft_modify(stock, user_id: int, order_id: str, price: Any) -> dict[str, Any]:
    """미체결 지정가 주문 가격 정정 초안(LEADER-1354 6번) — 가격만. 수량·시장가로 바꾸기는 없다. 확인 화면·지문 흐름은 취소와 같다."""
    o = stock.orders_desk.draft_modify(user_id, order_id, price, made_on=ORIGIN)
    return {**_draft_view(o), "open": {"route": "stock/confirm", "params": {"id": o.id}},
            "note": "정정 초안만 만들었다. 집주인이 확인 화면에서 지문을 대야 나간다. 2분이 지나면 없어진다."}


def realized_pnl(stock, user_id: int, year: Any) -> dict[str, Any]:
    """그 해 실현손익·해외주식 양도세 추정(LEADER-1354 5번, stock/pnl.realized — 2차 '올해 손익' 화면도 같은 함수)."""
    this_year = _now(stock).astimezone(checks.KST).year
    try:
        y = int(year) if year not in (None, "") else this_year
    except (TypeError, ValueError):
        y = this_year
    if not 2000 <= y <= this_year:
        raise StockError("bad_input", f"연도는 2000~{this_year}년이다")
    return gains.realized(stock, user_id, y)


def draft_alert(stock, user_id: int, symbol: str, kind: str, value: Any) -> dict[str, Any]:
    """가격 알림을 건다(LEADER-1354 8번 — 화면 stock/alerts와 같은 alerts.make). 알림만이다 — 주문·자동 매도는 없다(UP-352).
    돈이 오가지 않아 초안·지문 없이 바로 저장한다(UX-430 2-1)."""
    a = stock.alerts.make(user_id, symbol, kind, value)
    return {"alert": a.view(), "open": {"route": "stock/alerts", "params": {}},
            "note": "알림을 걸었다(켜짐). 그 종목 시장의 정규장 동안 5분마다 보고, 조건이 맞으면 집주인 기기에 푸시한다. 알림만이고 자동으로 사고팔지 않는다."}


def list_alerts(stock, user_id: int) -> dict[str, Any]:
    return {"alerts": [a.view() for a in stock.alerts.list(user_id)]}


def schedule(stock, user_id: int, month: Any) -> dict[str, Any]:
    """그달 보유 종목 일정(LEADER-1354 10번 — 화면 stock/schedule과 같은 schedule.month_events)."""
    from ...stock import schedule as sch
    try:
        y, m = sch.month_of(month, _now(stock).astimezone(checks.KST).date())
    except ValueError as e:
        raise StockError("bad_input", str(e)) from None
    got = stock.schedule.month_events(user_id, y, m)
    out: dict[str, Any] = {"month": f"{y}-{m:02d}", "events": [{**e.view(), "weekday": sch.weekday(e.day)} for e in got.events],
                           "note": "미국 실적·배당 날짜는 뉴욕 날짜다. 휴장은 평일만 적었다."}
    if got.failed:
        out["failed"] = got.failed
        out["why"] = "이 종목들의 실적·배당 일정을 Nasdaq(미국)·DART(국내)에서 못 받았다 — 일정이 없다는 뜻이 아니다."
    if got.held_kr and got.kr_dart:
        out["kr_note"] = ("국내 실적·배당은 회사가 미리 낸 DART 공시(기업설명회 개최 안내·배당 결정)에서 읽었다 — "
                          "공시를 안 낸 회사는 비어 있다(일정이 없다는 뜻이 아니다).")
    elif got.held_kr:
        out["kr_note"] = sch.KR_NO_EARNINGS + " — DART 키가 없거나(UP-351) DART에 없는 종목(ETF 등)이라 국내 실적·배당 일정을 못 읽었다(0건이라는 뜻이 아니다)."
    if got.notes:
        out["notes"] = got.notes
    return out


def mandate_view(m) -> dict[str, Any]:
    return {"id": m.id, "status": m.status, "text": m.text, "sign_by": t.at_ms(m.sign_by_ms).isoformat(timespec="minutes"),
            "used": m.used, "sold": m.sold, "today_count": m.today_count, "last_note": m.last_note}


def draft_mandate(stock, user_id: int, a: dict[str, Any]) -> dict[str, Any]:
    """위임장 초안만(서명 대기). 서명·고치기·넓히기는 이 파일에 없다 — 서명은 앱 stock/mandate 화면 + 지문에서만."""
    m = stock.mandates.draft(user_id, str(a.get("symbol") or ""), a.get("sides"), a.get("max_quantity"), a.get("price_min"), a.get("price_max"),
                             a.get("day_count"), a.get("day_amount"), a.get("until"), a.get("owner_said"))
    return {**mandate_view(m), "open": {"route": "stock/mandate", "params": {"id": m.id}},
            "note": "초안만 만들었다. 집주인이 위임장 화면에서 지문으로 서명해야 시작한다. 24시간 안에 서명하지 않으면 버려진다."}


def watch(stock, user_id: int, op: str, symbol: str) -> dict[str, Any]:
    """관심 종목 보기·넣기·빼기(LEADER-1356). 넣기는 10개·보유 종목이면 넣지 않고 까닭(ok False — 노바가 그대로 전한다)."""
    from ...stock import ai_agent as ai
    out: dict[str, Any] = {}
    if op == "watchlist_add":
        added = ai.watch_add(stock, user_id, symbol, "nova")
        out = {"ok": added.ok, "message": added.message} if added.ok else {"ok": False, "error": added.message}
    elif op == "watchlist_remove":
        gone = ai.watch_remove(stock._db, user_id, symbol)
        out = {"ok": gone, "message": "관심 종목에서 뺐어요"} if gone else {"ok": False, "error": "관심 종목에 없는 종목이에요"}
    have = ai.watchlist(stock._db, user_id)
    out["watchlist"] = [{"symbol": w.symbol, "name": w.name, "market": w.market} for w in have]
    out["count"] = f"{len(have)}/{ai.WATCH_MAX}"
    if op == "watchlist_list":
        try:
            out["held"] = [{"symbol": s, "name": n, "market": m} for s, n, m in ai.held(stock, user_id)]
        except StockError as e:
            out["held"] = e.message
        out["note"] = "찬반 토론은 매일 보유 + 관심 종목으로 돈다(국장 장 시작 60분 전 · 미장 90분 전). 관심은 10개까지"
    return out


def run(stock, user_id: int, op: str, a: dict[str, Any]) -> dict[str, Any]:
    """로컬 창구 /stock/<op>의 본체. 주식 오류는 {ok: False, error}(노바가 그 글을 전한다)."""
    try:
        if op == "find_stock":
            return find_stock(stock, user_id, str(a.get("text") or ""))
        if op == "market_status":
            return market_status(stock, user_id)
        if op == "holdings":
            return holdings(stock, user_id)
        if op == "draft_mandate":
            return draft_mandate(stock, user_id, a)
        if op == "orders":
            return orders(stock, user_id, str(a.get("status") or ""), a.get("symbol"))
        if op == "realized_pnl":
            return realized_pnl(stock, user_id, a.get("year"))
        if op == "draft_cancel":
            return draft_cancel(stock, user_id, str(a.get("order_id") or ""))
        if op == "draft_modify":
            return draft_modify(stock, user_id, str(a.get("order_id") or ""), a.get("price"))
        if op in ("watchlist_list", "watchlist_add", "watchlist_remove"):
            return watch(stock, user_id, op, str(a.get("symbol") or ""))
        if op == "draft_alert":
            return draft_alert(stock, user_id, str(a.get("symbol") or ""), str(a.get("kind") or ""), a.get("value"))
        if op == "list_alerts":
            return list_alerts(stock, user_id)
        if op == "schedule":
            return schedule(stock, user_id, a.get("month"))
        symbol = str(a.get("symbol") or "")
        if op == "quote":
            return quote(stock, user_id, symbol)
        if op == "orderbook":
            return orderbook(stock, user_id, symbol)
        if op == "news":
            return news(stock, user_id, symbol, a.get("count"))
        if op == "filings":
            return filings(stock, user_id, symbol, a.get("count"))
        if op == "earnings":
            return earnings(stock, user_id, symbol)
        if op == "price_history":
            return price_history(stock, user_id, symbol, a.get("days"))
        if op == "draft_order":
            return draft_order(stock, user_id, symbol, str(a.get("side") or ""), a.get("quantity"), str(a.get("order_type") or ""), a.get("price"))
    except StockError as e:
        return {"ok": False, "error": e.message}
    return {"ok": False, "error": "모르는 주식 도구다"}


async def announce(app, user_id: int, order_id: int) -> None:
    """노바가 만든 초안을 집주인 기기의 주식 화면에 알린다 — 손 초안(stock._tell)과 같이 지금 한 번, 2분이 끝나는 때 한 번(본인 기기에만)."""
    import asyncio

    from . import stock as ui
    hub, desk = app.state.hub, app.state.stock

    async def tell() -> None:
        try:
            await hub.broadcast({"type": "ui", "topics": [ui.HOME]}, user_ids={user_id})
        except Exception as e:
            ui.log.warning("stock nova: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    await tell()
    try:
        draft = await asyncio.to_thread(desk.orders_desk.get, user_id, order_id)
    except StockError:
        return
    task = asyncio.create_task(ui._end_teller(desk, user_id, draft, tell)())
    ui._TASKS.add(task)
    task.add_done_callback(ui._TASKS.discard)


async def tell_home(app, user_id: int, topics: list[str] | None = None) -> None:
    """새 위임장 초안을 집주인 기기의 주식 홈에 알린다(서명 대기 줄). topics를 주면 그 화면들에(관심 종목 — LEADER-1356, 가격 알림 — LEADER-1354)."""
    from . import stock as ui
    try:
        await app.state.hub.broadcast({"type": "ui", "topics": topics or [ui.HOME]}, user_ids={user_id})
    except Exception as e:
        ui.log.warning("stock nova: 갱신 알림을 보내지 못함 %s", type(e).__name__)


def _dump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def context(stock, user_id: int, symbol: str | None = None) -> str:
    """노바 주식 대화 맥락(메시지마다 다시 — 장 상황은 바뀐다): 지금 장 · 보유 요약 · 확인을 기다리는 초안 · (종목에서 열었으면) 그 종목 시세."""
    out = ["## 지금 장(market_status와 같다)", _dump(market_status(stock, user_id))]
    try:
        h = _held(stock, user_id)
        out += ["", "## 내 보유 요약", _dump(h) if h["items"] else "가진 주식이 없다"]
    except StockError as e:
        out += ["", "## 내 보유 요약", f"못 받음: {e.message}"]
    if waiting := stock.orders_desk.waiting(user_id):
        out += ["", "## 확인을 기다리는 초안", _dump([_draft_view(o) for o in waiting])]
    if mandates := stock.mandates.mine(user_id):
        out += ["", "## 내 위임장(서명 대기·진행 중)", _dump([mandate_view(m) for m in mandates])]
    if symbol:
        try:
            q = quote(stock, user_id, symbol)
        except StockError as e:
            q = {"symbol": symbol, "error": e.message}
        out += ["", "## 지금 연 종목(집주인이 이 종목 화면에서 노바를 열었다)", _dump(q)]
    return "\n".join(out)
