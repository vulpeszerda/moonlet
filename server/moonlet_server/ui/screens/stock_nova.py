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
from datetime import UTC, datetime
from typing import Any

from ...stock import StockError
from ...stock import checks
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
    out = _held(stock, user_id)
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


def news(stock, user_id: int, symbol: str, count: Any = None) -> dict[str, Any]:
    """종목 화면 뉴스 칸과 같은 함수(stock/info.news — 종목 이름으로 구글 뉴스 RSS 최근 7일, 30분 캐시, LEADER-1175)."""
    name = str(_info_of(stock, user_id, symbol).get("name") or "")
    try:
        n = max(1, min(NEWS_MAX, int(count)))
    except (TypeError, ValueError):
        n = 5
    got = stock.info.news(name, n)
    out: dict[str, Any] = {"symbol": symbol, "name": name, "articles": [
        {"title": a.title, "press": a.press, "url": a.url, "published": a.published.isoformat(timespec="minutes") + "Z" if a.published else None}
        for a in got]}
    if not got:
        out["note"] = "찾은 뉴스가 없다(최근 7일)"
    return out


def filings(stock, user_id: int, symbol: str) -> dict[str, Any]:
    """종목 화면 공시 칸과 같은 함수(stock/info.filings — DART 최근 90일, 국내 종목만)."""
    info = _info_of(stock, user_id, symbol)
    if str(info.get("currency") or "") != "KRW":
        return {"symbol": symbol, "name": info.get("name"), "filings": [], "note": "공시는 국내 종목만 볼 수 있다"}
    got = stock.info.filings(symbol)
    out: dict[str, Any] = {"symbol": symbol, "name": info.get("name"),
                           "filings": [{"title": f.title, "day": f.day.isoformat(), "url": f.url} for f in got]}
    if not got:
        out["note"] = "찾은 공시가 없다(최근 90일)"
    return out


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


def mandate_view(m) -> dict[str, Any]:
    return {"id": m.id, "status": m.status, "text": m.text, "sign_by": t.at_ms(m.sign_by_ms).isoformat(timespec="minutes"),
            "used": m.used, "sold": m.sold, "today_count": m.today_count, "last_note": m.last_note}


def draft_mandate(stock, user_id: int, a: dict[str, Any]) -> dict[str, Any]:
    """위임장 초안만(서명 대기). 서명·고치기·넓히기는 이 파일에 없다 — 서명은 앱 stock/mandate 화면 + 지문에서만."""
    m = stock.mandates.draft(user_id, str(a.get("symbol") or ""), a.get("sides"), a.get("max_quantity"), a.get("price_min"), a.get("price_max"),
                             a.get("day_count"), a.get("day_amount"), a.get("until"), a.get("owner_said"))
    return {**mandate_view(m), "open": {"route": "stock/mandate", "params": {"id": m.id}},
            "note": "초안만 만들었다. 집주인이 위임장 화면에서 지문으로 서명해야 시작한다. 24시간 안에 서명하지 않으면 버려진다."}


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
        symbol = str(a.get("symbol") or "")
        if op == "quote":
            return quote(stock, user_id, symbol)
        if op == "orderbook":
            return orderbook(stock, user_id, symbol)
        if op == "news":
            return news(stock, user_id, symbol, a.get("count"))
        if op == "filings":
            return filings(stock, user_id, symbol)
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


async def tell_home(app, user_id: int) -> None:
    """새 위임장 초안을 집주인 기기의 주식 홈에 알린다(서명 대기 줄)."""
    from . import stock as ui
    try:
        await app.state.hub.broadcast({"type": "ui", "topics": [ui.HOME]}, user_ids={user_id})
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
