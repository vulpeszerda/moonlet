"""주식 화면의 글자 — 금액·손익·시각·장·주문 상태. 토스가 준 값을 못 읽으면 "못 받음"이다. 통화가 다른 금액은 더하지 않는다."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ...stock.calc import dec, unfilled
from ...stock.checks import KST
from ...stock.toss import as_dict

NOT_GOT = "못 받음"
MINUS = "−"  # U+2212
SIDES = {"BUY": "매수", "SELL": "매도"}
SESSIONS = {"dayMarket": "데이마켓", "preMarket": "프리마켓", "regularMarket": "정규장", "afterMarket": "애프터마켓"}
ACCOUNTS = {"BROKERAGE": "종합매매", "OVERSEAS_DERIVATIVES": "해외파생", "PENSION_SAVINGS": "연금저축", "RESHORING_INVESTMENT": "RIA"}
MADE_ON = {"desktop": "PC에서 적음", "web": "웹에서 적음", "android": "휴대폰에서 적음", "ios": "아이폰에서 적음", "nova": "노바가 적음"}
ENDED = {"FILLED", "CANCELED", "REJECTED", "REPLACED", "CANCEL_REJECTED", "REPLACE_REJECTED"}


def _round(d: Decimal, places: int) -> Decimal:
    return d.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def _places(d: Decimal, currency: str) -> int:
    return 0 if currency == "KRW" else 2 if d == 0 or abs(d) >= 1 or d == _round(d, 2) else 4


def number(value: Any, currency: str) -> str:
    """단위 없는 원화("1,240,000"), $가 붙은 달러("$356.20")."""
    d = dec(value)
    if d is None:
        return NOT_GOT
    s = f"{abs(_round(d, _places(d, currency))):,f}"
    return (MINUS if d < 0 else "") + (f"${s}" if currency == "USD" else s)


def money(value: Any, currency: str) -> str:
    """단위가 붙은 금액: "2,759,500원" · "$712.12"."""
    s = number(value, currency)
    return s if s == NOT_GOT or currency == "USD" else f"{s}원" if currency == "KRW" else f"{s} {currency}"


def count(value: Any) -> str:
    """수량: "12주" · "0.3527주"."""
    d = dec(value)
    return NOT_GOT if d is None else f"{format(d.normalize(), ',f')}주"


def signed(value: Any, currency: str) -> str:
    """손익·등락: "▲ +75,100" · "▼ −38,000" · "0"."""
    d = dec(value)
    if d is None:
        return NOT_GOT
    d = _round(d, _places(d, currency))
    return "0" if d == 0 else f"▲ +{d:,f}" if d > 0 else f"▼ {MINUS}{-d:,f}"


def percent(rate: Any, places: int = 1) -> str:
    """0.028 → "+2.8%"(places=2면 "+2.80%"). 못 읽으면 빈 글자."""
    d = dec(rate)
    if d is None:
        return ""
    d = _round(d * 100, places)
    return f"{'+' if d > 0 else MINUS if d < 0 else ''}{abs(d):,f}%"


def arrow_percent(rate: Any) -> str:
    """등락률: "▲ 0.45%" · "▼ 1.20%" · "0.00%". 못 읽으면 못 받음."""
    d = dec(rate)
    if d is None:
        return NOT_GOT
    s = f"{abs(_round(d * 100, 2)):,f}%"
    return f"▲ {s}" if d > 0 else f"▼ {s}" if d < 0 else s


def with_percent(value: Any, rate: Any, currency: str, places: int = 1) -> str:
    pct = percent(rate, places)
    return f"{signed(value, currency)} ({pct})" if pct and dec(value) else signed(value, currency)


def plain(value: Any, places: int = 2) -> str:
    """지수·환율 값: "2,612.34"."""
    d = dec(value)
    return NOT_GOT if d is None else f"{_round(d, places):,f}"


def big(value: Any, currency: str, sign: bool = False) -> str:
    """큰 금액을 억·조로: "1,240억" · "79.1조" · "949억 달러". sign이면 +·− 를 붙인다."""
    d = dec(value)
    if d is None:
        return NOT_GOT
    a = abs(d)
    s = f"{_round(a / Decimal(10) ** 12, 1):,f}조" if a >= Decimal(10) ** 12 else f"{_round(a / Decimal(10) ** 8, 0):,f}억"
    if currency == "USD":
        s += " 달러"
    mark = "+" if sign and d > 0 else MINUS if d < 0 else ""
    return mark + s


def ago(at: datetime | None, now: datetime) -> str:
    """"12분 전" · "3시간 전" · "2일 전". 모르면 빈 글자."""
    if at is None:
        return ""
    s = (now - at).total_seconds()
    return "방금" if s < 60 else f"{int(s // 60)}분 전" if s < 3600 else f"{int(s // 3600)}시간 전" if s < 86400 else f"{int(s // 86400)}일 전"


def seconds(at: datetime) -> str:
    """체결 시각 "2:31:05"(12시간, 오전·오후 없이)."""
    return f"{at.hour % 12 or 12}:{at.minute:02d}:{at.second:02d}"


WARNINGS = {"LIQUIDATION_TRADING": "정리매매 종목이에요(상장폐지 절차 중)", "OVERHEATED": "단기과열 종목이에요",
            "INVESTMENT_WARNING": "투자경고 종목이에요", "INVESTMENT_RISK": "투자위험 종목이에요",
            "VI_STATIC_AND_DYNAMIC": "변동성 완화장치(VI)가 걸려 있어요", "VI_STATIC": "변동성 완화장치(VI)가 걸려 있어요",
            "VI_DYNAMIC": "변동성 완화장치(VI)가 걸려 있어요", "STOCK_WARRANTS": "신주인수권 종목이에요"}


def warning(kind: Any) -> str:
    return WARNINGS.get(str(kind), "매수 유의 종목이에요")


def tint(value: Any) -> str:
    """오름 빨강, 내림 파랑(집주인 결정 UP-314). 못 받음·0은 회색."""
    d = dec(value)
    return "text_muted" if not d else "danger" if d > 0 else "info"


# ---- 시각(한국) ----


def at_ms(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC).astimezone(KST)


def at_text(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)).astimezone(KST)
    except ValueError:
        return None


def clock(at: datetime) -> str:
    return f"{'오전' if at.hour < 12 else '오후'} {at.hour % 12 or 12}:{at.minute:02d}"


def day(at: datetime) -> str:
    return f"{at.year}. {at.month}. {at.day}"


def date_word(at: datetime, now: datetime) -> str:
    """"오늘" · "12월 30일" · 해가 다르면 "2026. 12. 30"."""
    if at.date() == now.date():
        return "오늘"
    return f"{at.month}월 {at.day}일" if at.year == now.year else day(at)


def when(at: datetime | None, now: datetime) -> str:
    return "시각 모름" if at is None else f"{date_word(at, now)} {clock(at)}"


# ---- 장 ----


def market(session: Any, currency: str, short: bool = False) -> str:
    """checks.session_now의 값 → "국내 정규장 · 오후 3:30까지"."""
    country = {"KRW": "국내", "USD": "미국"}.get(currency, "장")
    if isinstance(session, (list, tuple)) and len(session) == 2:
        end = at_text(session[1])
        return f"{country} {SESSIONS.get(session[0], '장')}" + (f" · {clock(end)}까지" if end else "")
    return f"{country} · {NOT_GOT}" if session is None else f"{country} · {'닫혀 있음' if short else '지금은 장이 열리지 않은 시간이에요'}"


# ---- 토스 주문 ----


def filled(o: dict[str, Any]) -> Decimal | None:
    return dec(as_dict(o.get("execution")).get("filledQuantity"))


def order_state(o: dict[str, Any]) -> str:
    status, got = o.get("status"), filled(o)
    some = bool(got) and got > 0
    if status in ("PENDING", "PARTIAL_FILLED"):
        return f"일부 채워짐({count(o.get('quantity'))} 중 {count(got)})" if some else "안 채워짐" if status == "PENDING" else "일부 채워짐"
    if status == "CANCELED" and some:
        return f"{count(got)} 채워진 뒤 취소"
    if status == "REJECTED" and some:
        return f"거부됨({count(got)} 채워짐)"
    return {"PENDING_CANCEL": "취소하는 중", "PENDING_REPLACE": "고치는 중", "FILLED": "채워짐", "CANCELED": "취소됨", "REJECTED": "거부됨",
            "REPLACED": "고쳐서 다시 낸 주문", "CANCEL_REJECTED": "취소가 안 됐어요",
            "REPLACE_REJECTED": "고치기가 안 됐어요"}.get(str(status), "상태를 모르겠어요(토스 앱에서 확인)")


def order_price(o: dict[str, Any]) -> str:
    """"지정가 77,000원" · "시장가"."""
    if o.get("orderType") == "MARKET":
        return "시장가"
    return f"지정가 {money(o.get('price'), str(o.get('currency') or ''))}"


def order_left(o: dict[str, Any]) -> str:
    return count(unfilled(o))


def made_on(value: Any) -> str:
    """적은 곳. 없거나 모르는 값이면 빈 글자."""
    return MADE_ON.get(str(value or ""), "")


def side(value: Any) -> str:
    return SIDES.get(str(value), str(value or ""))


def account(kind: Any) -> str:
    return ACCOUNTS.get(str(kind or ""), str(kind)) if kind else NOT_GOT
