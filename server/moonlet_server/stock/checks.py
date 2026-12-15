"""주문 검산(AR-56 8절) — 초안을 만들 때와 보내기 직전에 같은 것을 돌린다. 막을 것은 StockError, 알릴 것은 warnings.

통화가 다른 금액은 더하거나 견주지 않는다. 원화 환산은 1억원 검사에만 쓴다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from . import errors
from .calc import dec
from .errors import StockError
from .toss import as_dict

if TYPE_CHECKING:
    from .service import StockService

HIGH_VALUE_KRW = Decimal(100_000_000)
KST = timezone(timedelta(hours=9))
_CURRENCY = {"KOSPI": "KRW", "KOSDAQ": "KRW", "KR_ETC": "KRW", "NASDAQ": "USD", "NYSE": "USD", "AMEX": "USD", "US_ETC": "USD"}
_QUANTITY = re.compile(r"[1-9][0-9]{0,8}")
_PRICE = re.compile(r"[0-9]{1,12}(\.[0-9]{1,4})?")


@dataclass(frozen=True)
class Asked:
    """사람이 적은 주문."""

    kind: str  # buy | sell
    symbol: str
    order_type: str  # LIMIT | MARKET
    quantity: int
    price: Decimal | None  # 지정가만


@dataclass(frozen=True)
class Checked:
    name: str
    currency: str
    amount: Decimal  # 그 통화의 금액(시장가는 예상)
    krw: Decimal  # 1억원 검사에 쓴 원화 금액
    last: Decimal | None  # 시장가가 기준으로 삼은 현재가
    as_of: str
    warnings: tuple[str, ...]
    room: Decimal  # 매수는 살 수 있는 돈, 매도는 팔 수 있는 수량
    session: list[str] | bool | None  # session_now의 값(확인 화면에 보일 것)


def parse(kind: str, symbol: str, quantity: Any, order_type: str, price: Any) -> Asked:
    if kind not in ("buy", "sell") or order_type not in ("LIMIT", "MARKET"):
        raise StockError("bad_input", errors.MSG_INPUT)
    if isinstance(quantity, bool) or not _QUANTITY.fullmatch(str(quantity)):
        raise StockError("bad_quantity", errors.MSG_QUANTITY)
    if order_type == "MARKET":
        if price is not None:
            raise StockError("bad_price", errors.MSG_PRICE)
        return Asked(kind, symbol, order_type, int(quantity), None)
    if isinstance(price, bool) or not _PRICE.fullmatch(str(price)) or not (d := Decimal(str(price))):
        raise StockError("bad_price", errors.MSG_PRICE)
    return Asked(kind, symbol, order_type, int(quantity), d)


def _positive(v: Any) -> Decimal | None:
    d = dec(v)
    return d if d is not None and d > 0 else None


def _price_fits(price: Decimal, currency: str) -> bool:
    """토스는 자릿수가 넘치면 잘라서 받는다 — 본 값과 나간 값이 달라지므로 넘치면 막는다."""
    places = 0 if currency == "KRW" else 2 if price >= 1 else 4
    return price == price.quantize(Decimal(1).scaleb(-places))


def _last(stock: StockService, user_id: int, symbol: str, currency: str, now: datetime) -> tuple[Decimal, str]:
    row = next((p for p in stock.prices(user_id, [symbol]) if p.get("symbol") == symbol), {})
    last = _positive(row.get("lastPrice"))
    if last is None or row.get("currency") != currency:
        raise StockError("no_amount", errors.MSG_NO_AMOUNT)
    try:
        at = datetime.fromisoformat(str(row.get("timestamp"))).astimezone(KST)
    except ValueError:
        at = now
    return last, at.strftime("%m-%d %H:%M")


def _limits(stock: StockService, user_id: int, symbol: str) -> tuple[Decimal | None, Decimal | None] | None:
    """(상한가, 하한가). 제한이 없으면 둘 다 None, 조회하지 못했으면 None."""
    try:
        out = stock.price_limits(user_id, symbol)
    except StockError:
        return None
    if out.get("currency") != "KRW":
        return None
    return dec(out.get("upperLimitPrice")), dec(out.get("lowerLimitPrice"))


def session_now(stock: StockService, user_id: int, currency: str, now: datetime, fresh: bool = False) -> list[str] | bool | None:
    """지금 열린 구간 [이름, 끝나는 때]. 닫혔으면 False, 모르면 None. 미국은 한국 날짜를 넣는다 — 앞 거래일의 새벽 구간은 previousBusinessDay에 있다.
    fresh면 든 달력 없이 토스에 새로 묻는다(주문 검사)."""
    try:
        out = (stock.market_calendar(user_id, "KR", fresh=fresh) if currency == "KRW"
               else stock.market_calendar(user_id, "US", _kst_date(now), fresh=fresh))
    except StockError:
        return None
    seen = False
    for key in ("today", "previousBusinessDay", "nextBusinessDay"):
        day = as_dict(out.get(key))
        seen = seen or bool(day.get("date"))
        sessions = as_dict(day.get("integrated")) if currency == "KRW" else day
        for name in ("dayMarket", "preMarket", "regularMarket", "afterMarket"):
            s = as_dict(sessions.get(name))
            try:
                end = datetime.fromisoformat(s["endTime"])
                if datetime.fromisoformat(s["startTime"]) <= now < end:
                    return [name, end.isoformat()]
            except (KeyError, TypeError, ValueError):
                continue
    return False if seen else None


def _kst_date(now: datetime) -> date:
    return now.astimezone(KST).date()


def usd_rate(stock: StockService, user_id: int) -> Decimal:
    """1억원 검사에 쓸 지금 환율(새로 묻는다). 못 받으면 막는다."""
    out = stock.exchange_rate(user_id, fresh=True)
    rate = _positive(out.get("rate"))
    if rate is None or (out.get("baseCurrency"), out.get("quoteCurrency")) != ("USD", "KRW"):
        raise StockError("no_amount", errors.MSG_NO_AMOUNT)
    return rate


# 가격 정정 초안(orders.draft_modify, LEADER-1354)이 같은 검산을 쓴다
PRICE = _PRICE
price_fits = _price_fits
price_limits = _limits


def _power(stock: StockService, user_id: int, currency: str) -> Decimal:
    out = stock.buying_power(user_id, currency)
    power = dec(out.get("cashBuyingPower"))
    if power is None or out.get("currency") != currency:
        raise StockError("bad_response", errors.MSG_UNAVAILABLE)
    return power


def check(stock: StockService, user_id: int, asked: Asked, now_ms: int) -> Checked:
    now = datetime.fromtimestamp(now_ms / 1000, UTC)
    info = next((x for x in stock.stocks(user_id, [asked.symbol]) if x.get("symbol") == asked.symbol), None)
    if info is None:
        raise StockError("no_stock", errors.MSG_NO_STOCK)
    currency = info.get("currency")
    if not isinstance(currency, str) or _CURRENCY.get(str(info.get("market"))) != currency:
        raise StockError("currency", errors.MSG_CURRENCY)
    if asked.price is not None and not _price_fits(asked.price, currency):
        raise StockError("bad_price", errors.MSG_PRICE)

    warnings = []
    limits = None
    if currency == "KRW":
        limits = _limits(stock, user_id, asked.symbol)
        if limits is None:
            warnings.append("limits_unknown")
        elif asked.price is not None:
            upper, lower = limits
            if (upper is not None and asked.price > upper) or (lower is not None and asked.price < lower):
                raise StockError("limit", errors.MSG_LIMIT)

    last, as_of = (None, "")
    unit = asked.price
    if unit is None:
        last, as_of = _last(stock, user_id, asked.symbol, currency, now)
        unit = last
    amount = unit * asked.quantity

    # 1억원 검사 — 국내 시장가 매수는 상한가로 센다. 계산하지 못하면 막는다
    krw = amount
    if currency == "KRW" and asked.price is None and asked.kind == "buy":
        upper = limits[0] if limits else None
        if upper is None or upper <= 0:
            raise StockError("no_amount", errors.MSG_NO_AMOUNT)
        krw = upper * asked.quantity
    elif currency == "USD":
        krw = amount * usd_rate(stock, user_id)

    if asked.kind == "buy":
        room = _power(stock, user_id, currency)
        if amount > room:
            # 달러는 자동 환전이 되는지 문서에 없고, 시장가는 금액이 예상일 뿐이라 알리기만 한다
            if currency == "KRW" and asked.price is not None:
                raise StockError("power", errors.MSG_POWER)
            warnings.append("power_short")
    else:
        room = dec(stock.sellable_quantity(user_id, asked.symbol).get("sellableQuantity"))
        if room is None:
            raise StockError("bad_response", errors.MSG_UNAVAILABLE)
        if room < asked.quantity:
            raise StockError("sellable", errors.MSG_SELLABLE)

    session = session_now(stock, user_id, currency, now, fresh=True)
    if not session:
        warnings.append("calendar_unknown" if session is None else "market_closed")
    name = str(info.get("name") or asked.symbol)[:100]
    return Checked(name, currency, amount, krw, last, as_of, tuple(warnings), room, session)


def regular_market(stock: StockService, user_id: int, market: str, day: date) -> tuple[datetime, datetime] | bool | None:
    """그날 정규장 (시작, 끝) — 시각은 토스 값 그대로 KST. 휴장이면 False, 장 정보를 못 받으면 None.
    day는 국내 = 한국 날짜, 미국 = 미국 현지 날짜(한국 저녁 D에 여는 미국 장이 미국 D다).
    session_now와 같은 토스 장 운영 정보(market_calendar)를 읽는다 — 서머타임·국내 늦은 개장일(수능·새해 첫날)은 토스 값이 알려 준다.
    찬반 토론 예약과 아침 정리(stock/ai_agent.py, LEADER-1356)가 쓴다."""
    try:
        out = stock.market_calendar(user_id, market, day)
    except StockError:
        return None
    for key in ("today", "previousBusinessDay", "nextBusinessDay"):
        d = as_dict(out.get(key))
        if d.get("date") != day.isoformat():
            continue
        s = as_dict((as_dict(d.get("integrated")) if market == "KR" else d).get("regularMarket"))
        try:
            return datetime.fromisoformat(s["startTime"]), datetime.fromisoformat(s["endTime"])
        except (KeyError, TypeError, ValueError):
            return False  # 그날은 있는데 정규장이 없다 — 휴장
    return False if as_dict(out.get("today")).get("date") else None
