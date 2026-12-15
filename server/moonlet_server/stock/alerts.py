"""가격 알림(집주인 지시 LEADER-1354 8번, 화면 UP-402 안 C). 알림만이다 — 주문·자동 매도는 없다(UP-352에서 조건주문을 고르지 않음).

- 사람마다 자기 알림만 만들고 본다. 울리면 만든 사람의 기기에만 푸시한다(stock/alert_watch.py).
- 확인은 그 종목 시장의 정규장 동안 CHECK_SECONDS마다(장 밖엔 보지 않는다). 시세는 주식 화면과 같은 stock.prices.
- above(목표가 이상)·below(손절가 이하)는 한 번 울리면 꺼진다. day_move(하루 등락률 ±value%)는 그 시장 거래일에 한 번만 울리고 켜진 채 남는다.
- 화면(stock_alerts.py)과 노바(draft_alert·list_alerts)가 같은 함수를 쓴다. 알림은 돈이 오가지 않으니 지문 없이 저장한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from . import checks
from .calc import dec, previous_close
from .errors import StockError
from .models import StockPriceAlert

KINDS = {"above": "목표가 이상", "below": "손절가 이하", "day_move": "하루 등락률"}
MOST = 50  # 사람마다 알림 수 상한
MOVE_MAX = Decimal(30)  # 하루 등락률 칸의 상한(%) — 국내 상하한가가 ±30%
CHECK_SECONDS = 300  # 정규장 동안 확인 간격(5분)
NY = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Alert:
    id: int
    symbol: str
    name: str
    market: str
    currency: str
    kind: str
    value: Decimal
    enabled: bool
    fired_ms: int | None

    def view(self) -> dict[str, Any]:
        """노바 도구가 보일 칸."""
        return {"id": self.id, "symbol": self.symbol, "name": self.name, "currency": self.currency, "kind": self.kind,
                "kind_name": KINDS[self.kind], "value": format(self.value.normalize(), "f"), "enabled": self.enabled}


def _alert(r: StockPriceAlert) -> Alert:
    return Alert(r.id, r.symbol, r.name, r.market, r.currency, r.kind, Decimal(r.value), r.enabled, r.fired_ms)


def trade_day(at_ms: int, currency: str) -> date:
    """그 시장의 거래일(국내 한국 날짜, 미국 뉴욕 날짜)."""
    return datetime.fromtimestamp(at_ms / 1000, UTC).astimezone(NY if currency == "USD" else checks.KST).date()


def parse_value(kind: str, value: Any, currency: str) -> Decimal:
    """값 칸 검사. 가격은 주문 가격과 같은 꼴(국내 정수 원, 미국 소수 넷째 자리까지), 등락률은 0 초과 30 이하(%)."""
    if kind not in KINDS:
        raise StockError("bad_input", "알림 종류는 목표가 이상·손절가 이하·하루 등락률 중 하나예요")
    s = str(value if value is not None else "").replace(",", "").replace("%", "").strip().lstrip("+")
    if not checks.PRICE.fullmatch(s) or not (v := Decimal(s)):
        raise StockError("bad_input", "값을 숫자로 적어 주세요")
    if kind == "day_move":
        if v > MOVE_MAX:
            raise StockError("bad_input", "하루 등락률은 30% 아래로 적어 주세요")
        return v
    if currency == "KRW" and v != v.to_integral_value():
        raise StockError("bad_input", "국내 종목 가격은 원 단위(정수)로 적어 주세요")
    return v


class Alerts:
    def __init__(self, stock, db, now_ms):
        self._stock, self._db, self._now = stock, db, now_ms

    def list(self, user_id: int) -> list[Alert]:
        with self._db.open() as s:
            rows = s.scalars(select(StockPriceAlert).where(StockPriceAlert.user_id == user_id).order_by(StockPriceAlert.id.desc()))
            return [_alert(r) for r in rows]

    def get(self, user_id: int, alert_id: int) -> Alert:
        with self._db.open() as s:
            return _alert(self._row(s, user_id, alert_id))

    @staticmethod
    def _row(s, user_id: int, alert_id: int) -> StockPriceAlert:
        r = s.get(StockPriceAlert, alert_id)
        if r is None or r.user_id != user_id:
            raise StockError("no_alert", "없는 알림이에요")
        return r

    def _stock_of(self, user_id: int, symbol: str) -> dict[str, Any]:
        info = next((x for x in self._stock.stocks(user_id, [symbol]) if x.get("symbol") == symbol), None)
        if info is None:
            raise StockError("bad_symbol", "그 종목을 찾지 못했어요")
        return info

    def make(self, user_id: int, symbol: str, kind: str, value: Any) -> Alert:
        """새 알림(켜짐). 종목은 토스 종목 정보로 확인해 이름·시장·통화를 얼린다."""
        symbol = str(symbol or "").strip().upper()
        if not symbol:
            raise StockError("bad_symbol", "종목 코드를 적어 주세요")
        info = self._stock_of(user_id, symbol)
        currency = str(info.get("currency") or "")
        if currency not in ("KRW", "USD"):
            raise StockError("bad_symbol", "국내·미국 종목만 알림을 걸 수 있어요")
        v = parse_value(kind, value, currency)
        with self._db.open() as s:
            if len(s.scalars(select(StockPriceAlert.id).where(StockPriceAlert.user_id == user_id)).all()) >= MOST:
                raise StockError("too_many", f"알림은 {MOST}개까지 걸 수 있어요. 안 쓰는 알림을 지워 주세요")
            r = StockPriceAlert(user_id=user_id, symbol=symbol, name=str(info.get("name") or symbol)[:100], market=str(info.get("market") or "")[:16],
                                currency=currency, kind=kind, value=format(v.normalize(), "f"), enabled=True, created_ms=self._now())
            s.add(r)
            s.commit()
            return _alert(r)

    def change(self, user_id: int, alert_id: int, kind: str, value: Any) -> Alert:
        """종류·값을 고친다. 고치면 다시 켜진다(다음 확인부터)."""
        with self._db.open() as s:
            r = self._row(s, user_id, alert_id)
            v = parse_value(kind, value, r.currency)
            r.kind, r.value, r.enabled, r.fired_ms = kind, format(v.normalize(), "f"), True, None
            s.commit()
            return _alert(r)

    def switch(self, user_id: int, alert_id: int, on: bool) -> Alert:
        with self._db.open() as s:
            r = self._row(s, user_id, alert_id)
            r.enabled = bool(on)
            s.commit()
            return _alert(r)

    def delete(self, user_id: int, alert_id: int) -> None:
        with self._db.open() as s:
            self._row(s, user_id, alert_id)  # 남의 알림·없는 알림은 거절
            s.execute(delete(StockPriceAlert).where(StockPriceAlert.id == alert_id, StockPriceAlert.user_id == user_id))
            s.commit()

    # ---- 확인(stock/alert_watch.py가 스레드에서 부른다) ----

    def watching(self) -> dict[tuple[int, str], list[Alert]]:
        """켜진 알림을 (사람, 통화)로 묶는다."""
        out: dict[tuple[int, str], list[Alert]] = {}
        with self._db.open() as s:
            for r in s.scalars(select(StockPriceAlert).where(StockPriceAlert.enabled.is_(True)).order_by(StockPriceAlert.id)):
                out.setdefault((r.user_id, r.currency), []).append(_alert(r))
        return out

    def check(self, user_id: int, alerts: list[Alert], closes: dict[tuple[str, date], Decimal | None]) -> list[tuple[Alert, str]]:
        """지금 시세로 울릴 알림과 알림 글. 울린 것은 여기서 적는다(above·below는 끄고, day_move는 그 거래일에 다시 안 울린다).
        closes: (종목, 거래일) → 어제 종가 — 하루 등락률용으로 부르는 쪽이 든다(5분마다 일봉을 다시 받지 않게)."""
        prices = {p.get("symbol"): p for p in self._stock.prices(user_id, sorted({a.symbol for a in alerts}))}
        now = self._now()
        fired: list[tuple[Alert, str]] = []
        for a in alerts:
            last = dec((prices.get(a.symbol) or {}).get("lastPrice"))
            if last is None:
                continue
            day = trade_day(now, a.currency)
            text = None
            if a.kind == "above" and last >= a.value:
                text = f"{a.name} {_money(a.value, a.currency)} 넘었어요 (지금 {_money(last, a.currency)})"
            elif a.kind == "below" and last <= a.value:
                text = f"{a.name} {_money(a.value, a.currency)} 아래예요 — 손절가 알림 (지금 {_money(last, a.currency)})"
            elif a.kind == "day_move" and not (a.fired_ms and trade_day(a.fired_ms, a.currency) == day):
                key = (a.symbol, day)
                if key not in closes:
                    closes[key] = previous_close(self._stock.daily_candles(user_id, a.symbol, 5), day)
                was = closes[key]
                if was:
                    rate = (last - was) / was * 100
                    if abs(rate) >= a.value:
                        text = f"{a.name} 오늘 {'+' if rate > 0 else '−'}{abs(rate).quantize(Decimal('0.1'))}%"
            if text and self._fire(user_id, a, now):
                fired.append((a, text))
        return fired

    def _fire(self, user_id: int, a: Alert, now: int) -> bool:
        """울렸다고 적는다. 그 사이 꺼졌거나 지워졌거나 값이 바뀌었으면 울리지 않는다."""
        with self._db.open() as s:
            r = s.get(StockPriceAlert, a.id)
            if r is None or r.user_id != user_id or not r.enabled or r.kind != a.kind or Decimal(r.value) != a.value:
                return False
            r.fired_ms = now
            if a.kind in ("above", "below"):
                r.enabled = False
            s.commit()
            return True


def _money(v: Decimal, currency: str) -> str:
    if currency == "USD":
        return f"${v.quantize(Decimal('0.01')):,f}"
    return f"{v.quantize(Decimal(1)):,f}원"
