"""조회 응답에 없는 값 계산(LEADER-1081 문서 대조). 통화가 다른 금액은 더하지 않는다. 값을 못 읽으면 None."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any


def dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _amount(holdings: dict[str, Any], *path: str) -> Decimal | None:
    v: Any = holdings
    for key in path:
        v = v.get(key) if isinstance(v, dict) else None
    return dec(v)


def profit_rate(holdings: dict[str, Any], currency: str) -> Decimal | None:
    """통화별 손익률(0.1 = 10%). 응답의 rate는 전체를 원화로 환산한 하나뿐이라 쓰지 않는다."""
    cost = _amount(holdings, "totalPurchaseAmount", currency.lower())
    profit = _amount(holdings, "profitLoss", "amount", currency.lower())
    return profit / cost if profit is not None and cost else None


def previous_close(candles: list[dict[str, Any]], trade_date: date) -> Decimal | None:
    """거래일(trade_date)보다 앞선 봉 중 가장 최근 종가. 봉 날짜는 timestamp 앞 10자다."""
    best: tuple[str, Any] | None = None
    for c in candles:
        day = str(c.get("timestamp") or "")[:10]
        if len(day) == 10 and day < trade_date.isoformat() and (best is None or day > best[0]):
            best = (day, c.get("closePrice"))
    return dec(best[1]) if best else None


def unfilled(order: dict[str, Any]) -> Decimal | None:
    """안 채워진 수량 = quantity − execution.filledQuantity."""
    total = dec(order.get("quantity"))
    execution = order.get("execution")
    filled = dec(execution.get("filledQuantity")) if isinstance(execution, dict) else None
    return total - filled if total is not None and filled is not None else None
