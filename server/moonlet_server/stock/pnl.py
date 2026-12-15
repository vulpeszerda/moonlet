"""올해 실현손익·해외주식 양도세 추정(집주인 지시 LEADER-1354 5번)과 남은 달러 주식의 환차손익(4번) — 설계 UX-430.

거래내역(토스 `/api/v1/transactions`의 매수·매도·입고·출고)을 오래된 것부터 다시 짚어 종목마다 남은 '덩어리'(산 수량·원가·환율)를 만든다.
화면(주식 홈 요약 카드)과 노바 도구(holdings·realized_pnl)가 이 파일의 같은 함수를 쓴다.

계산 기준(결과의 `basis`에도 싣는다):
- 취득가 = 선입선출(먼저 산 것을 먼저 판 것으로 본다, 소득세법 시행령 제162조 제5항). 화면 평균가(이동평균)와 다를 수 있다.
- 양도 시기 = 대금 청산일 = 거래내역의 결제일(settlementDate, 소득세법 시행령 제162조 제1항). 그래서 연말 매도는 결제일이 넘어가면 다음 해다.
- 원화 환산 = 대금을 주고받은 날의 환율(소득세법 시행령 제178조의5). 거래내역의 그 거래 환율(exchangeRate), 없으면(결제 전) 결제일의
  참고 환율, 그것도 못 받으면 지금 환율.
- 금액 = 거래내역의 정산 금액(netAmount — 수수료·세금 반영). 매수는 낸 돈 전부가 취득가, 매도는 받은 돈이 양도가(필요경비를 뺀 값).
- 해외주식 = 1년치 손익을 합산하고 기본공제 250만원(소득세법 제103조)을 뺀 뒤 22%(양도소득세 20% — 소득세법 제104조 제1항 제11호,
  지방소득세 2%). 국내 상장주식(소액주주)은 양도세 대상이 아니라 실현손익만 센다.
- 거래내역에 매수 기록이 없는 주식(이전 계좌에서 입고 등)은 '원가 모름'으로 따로 세고 합계에서 뺀다 — 숫자를 지어내지 않는다.
- 국내 미결제 거래는 결제 뒤 여러 줄로 나뉠 수 있다(토스 문서). 합계 금액은 같아 손익은 같다.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from decimal import ROUND_DOWN, Decimal
from typing import TYPE_CHECKING, Any

from .calc import dec
from .checks import KST
from .errors import StockError
from .toss import as_dict

if TYPE_CHECKING:
    from .service import StockService

TYPES = ("BUY", "SELL", "SECURITIES_TRANSFER_IN", "SECURITIES_TRANSFER_OUT")
DEDUCTION = Decimal(2_500_000)  # 해외주식 양도소득 기본공제(1년, 소득세법 제103조)
TAX_RATE = Decimal("0.22")  # 양도소득세 20% + 지방소득세 2%
BASIS = {
    "method": "선입선출(먼저 산 주식을 먼저 판 것으로 봄) — 소득세법 시행령 제162조 제5항",
    "year": "결제일(대금 청산일) 기준 — 소득세법 시행령 제162조 제1항. 연말 매도는 결제일이 다음 해면 다음 해 손익",
    "fx": "매수·매도 각각 결제일 환율(거래내역의 거래 환율, 없으면 결제일 참고 환율) — 소득세법 시행령 제178조의5",
    "tax": "해외주식 1년 손익 합산 − 기본공제 250만원(소득세법 제103조) → × 22%(양도소득세 20% 소득세법 제104조 + 지방소득세 2%)",
    "domestic": "국내 상장주식(소액주주)은 양도세 대상이 아님 — 실현손익만",
}
NOTE = "추정이에요. 신고 기준은 다음 해 5월 국세청 신고이고, 토스 양도세 계산과 다를 수 있어요."
_ORDER = {"BUY": 0, "SECURITIES_TRANSFER_IN": 0, "SELL": 1, "SECURITIES_TRANSFER_OUT": 1}


@dataclass
class Lot:
    """산 덩어리 하나. cost = 그 통화로 낸 돈(수수료 포함), None이면 원가 모름(입고 등). rate = 1달러의 원화(원화 주식은 1)."""

    qty: Decimal
    cost: Decimal | None
    rate: Decimal | None


@dataclass
class Sale:
    symbol: str
    currency: str
    day: str  # 결제일(양도 시기)
    settled: bool
    qty: Decimal
    proceeds: Decimal  # 그 통화로 받은 돈(수수료·세금을 뺀 값)
    proceeds_krw: Decimal | None
    cost_krw: Decimal | None  # None = 원가 모름


@dataclass
class Book:
    lots: dict[str, deque[Lot]] = field(default_factory=dict)
    currency: dict[str, str] = field(default_factory=dict)
    sales: list[Sale] = field(default_factory=list)


def _key(x: dict[str, Any]) -> tuple:
    return (str(x.get("settlementDate") or ""), str(x.get("transactionTime") or "~"), _ORDER.get(str(x.get("transactionType")), 2))


def _amount(x: dict[str, Any]) -> Decimal | None:
    net = dec(x.get("netAmount"))
    return net if net is not None else dec(x.get("amount"))


class _Rates:
    """USD 거래의 원화 환율: 거래내역 값 → 결제일 참고 환율 → 지금 환율. 결제일마다 한 번만 묻는다."""

    def __init__(self, stock: StockService, user_id: int):
        self.stock, self.user_id, self.memo = stock, user_id, {}

    def of(self, x: dict[str, Any]) -> Decimal | None:
        r = dec(x.get("exchangeRate"))
        if r is not None and r > 0:
            return r
        day = str(x.get("settlementDate") or "")[:10]
        if day not in self.memo:
            self.memo[day] = self._ask(day)
        return self.memo[day]

    def _ask(self, day: str) -> Decimal | None:
        now = datetime.fromtimestamp(self.stock.now_ms() / 1000, UTC)
        try:
            at = datetime.combine(datetime.fromisoformat(day).date(), time(12), KST)
        except ValueError:
            at = now
        try:
            got = self.stock.exchange_rate(self.user_id, None if at >= now else at)
        except StockError:
            return None
        r = as_dict(got)
        return dec(r.get("midRate")) or dec(r.get("rate")) or None


def replay(rows: list[dict[str, Any]], rate_of) -> Book:
    """거래내역 → 종목마다 남은 덩어리 + 매도마다 실현손익 재료. rate_of(행)은 USD 행의 원화 환율."""
    book = Book()
    for x in sorted(rows, key=_key):
        kind, symbol = str(x.get("transactionType") or ""), x.get("symbol")
        if kind not in TYPES or not isinstance(symbol, str) or x.get("isCancellation") is True:
            continue
        if x.get("assetClass") not in (None, "STOCK"):  # 옵션·채권은 세지 않는다
            continue
        qty, currency = dec(x.get("quantity")), str(x.get("currency") or "")
        if qty is None or qty <= 0 or currency not in ("KRW", "USD"):
            continue
        book.currency[symbol] = currency
        lots = book.lots.setdefault(symbol, deque())
        if kind in ("BUY", "SECURITIES_TRANSFER_IN"):
            cost = _amount(x) if kind == "BUY" else None
            rate = Decimal(1) if currency == "KRW" else rate_of(x) if cost is not None else None
            lots.append(Lot(qty, cost if rate is not None else None, rate))
            continue
        taken = _take(lots, qty)
        if kind == "SELL":
            got = _amount(x)
            if got is None:
                continue
            rate = Decimal(1) if currency == "KRW" else rate_of(x)
            known = taken is not None and all(c is not None for c in taken)
            book.sales.append(Sale(symbol, currency, str(x.get("settlementDate") or "")[:10], x.get("settled") is not False, qty, got,
                                   got * rate if rate is not None else None, sum(taken, Decimal(0)) if known else None))
    return book


def _take(lots: deque[Lot], qty: Decimal) -> list[Decimal | None] | None:
    """먼저 산 덩어리부터 qty만큼 떼어 낸다. 돌려주는 것: 떼어 낸 조각마다 원화 원가(모르면 None). 모자라면 None(있는 것은 떼어 낸다)."""
    out: list[Decimal | None] = []
    left = qty
    while left > 0 and lots:
        lot = lots[0]
        part = min(lot.qty, left)
        out.append(lot.cost * part / lot.qty * lot.rate if lot.cost is not None and lot.rate is not None else None)
        if lot.cost is not None:
            lot.cost -= lot.cost * part / lot.qty
        lot.qty -= part
        left -= part
        if lot.qty <= 0:
            lots.popleft()
    return out if left <= 0 else None


def book(stock: StockService, user_id: int) -> tuple[Book, bool]:
    """(장부, 거래내역을 끝까지 받았나)."""
    rows, complete = stock.trade_history(user_id)
    return replay(rows, _Rates(stock, user_id).of), complete


def sale_years(stock: StockService, user_id: int) -> set[int]:
    """매도가 있는 해(결제일 기준, 취소 뺌) — '올해 손익' 화면의 연도 칩."""
    rows, _ = stock.trade_history(user_id)
    out = set()
    for x in rows:
        day = str(x.get("settlementDate") or "")
        if x.get("transactionType") == "SELL" and x.get("isCancellation") is not True and day[:4].isdigit():
            out.add(int(day[:4]))
    return out


def _won(d: Decimal) -> str:
    return str(d.quantize(Decimal(1), ROUND_DOWN))


def realized(stock: StockService, user_id: int, year: int) -> dict[str, Any]:
    """그 해(결제일 기준) 매도마다의 실현손익(원화) · 해외 합계 · 남은 공제 · 추정 세금 · 원가 모름. 금액은 원 단위 글자(소수 버림)."""
    b, complete = book(stock, user_id)
    sales = [s for s in b.sales if s.day[:4] == str(year)]
    names = stock.names(user_id, {s.symbol for s in sales}) if sales else {}
    groups: dict[str, dict[str, dict[str, Any]]] = {"domestic": {}, "overseas": {}}
    unknown: dict[str, dict[str, Any]] = {}
    for s in sales:
        if s.cost_krw is None or s.proceeds_krw is None:
            u = unknown.setdefault(s.symbol, {"symbol": s.symbol, "name": names.get(s.symbol, s.symbol), "currency": s.currency,
                                              "quantity": Decimal(0), "proceeds": Decimal(0)})
            u["quantity"] += s.qty
            u["proceeds"] += s.proceeds
            continue
        g = groups["domestic" if s.currency == "KRW" else "overseas"].setdefault(s.symbol, {
            "symbol": s.symbol, "name": names.get(s.symbol, s.symbol), "currency": s.currency, "quantity": Decimal(0), "proceeds": Decimal(0),
            "proceeds_krw": Decimal(0), "cost_krw": Decimal(0), "unsettled": False})
        g["quantity"] += s.qty
        g["proceeds"] += s.proceeds
        g["proceeds_krw"] += s.proceeds_krw
        g["cost_krw"] += s.cost_krw
        g["unsettled"] = g["unsettled"] or not s.settled

    def rows(group: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], Decimal]:
        out, total = [], Decimal(0)
        for g in sorted(group.values(), key=lambda g: g["proceeds_krw"] - g["cost_krw"]):
            pnl = g["proceeds_krw"] - g["cost_krw"]
            total += pnl
            out.append({"symbol": g["symbol"], "name": g["name"], "currency": g["currency"], "sold_quantity": format(g["quantity"].normalize(), "f"),
                        "sell_amount": str(g["proceeds"]), "sell_amount_krw": _won(g["proceeds_krw"]), "cost_krw": _won(g["cost_krw"]),
                        "realized_krw": _won(pnl), **({"unsettled": True} if g["unsettled"] else {})})
        return out, total

    domestic, dom_total = rows(groups["domestic"])
    overseas, ovs_total = rows(groups["overseas"])
    used = min(max(ovs_total, Decimal(0)), DEDUCTION)
    taxable = max(ovs_total - DEDUCTION, Decimal(0))
    today = datetime.fromtimestamp(stock.now_ms() / 1000, UTC).astimezone(KST).date().isoformat()
    out: dict[str, Any] = {
        "year": year, "estimate": True, "as_of": today, "note": NOTE, "basis": BASIS,
        "domestic": {"items": domestic, "realized_krw": _won(dom_total), "taxable": False},
        "overseas": {"items": overseas, "realized_krw": _won(ovs_total), "deduction_krw": _won(DEDUCTION), "deduction_used_krw": _won(used),
                     "deduction_left_krw": _won(DEDUCTION - used), "taxable_krw": _won(taxable), "estimated_tax_krw": _won(taxable * TAX_RATE)},
        "unknown_cost": [{"symbol": u["symbol"], "name": u["name"], "currency": u["currency"], "sold_quantity": format(u["quantity"].normalize(), "f"),
                          "sell_amount": str(u["proceeds"]), "why": "거래내역에 이만큼 산 기록이 없음(입고 등) — 합계에서 뺌"}
                         for u in unknown.values()],
    }
    if not complete:
        out["warning"] = "거래내역이 너무 길어 앞부분을 다 받지 못했다 — 원가가 틀릴 수 있다"
    return out


@dataclass(frozen=True)
class FxGain:
    """남은 달러 주식의 환차손익. amount·avg_rate가 None이면 못 셈(why)."""

    amount: Decimal | None
    avg_rate: Decimal | None
    why: str | None = None


def fx_gain(stock: StockService, user_id: int, items: list[dict[str, Any]], rate: Decimal | None) -> FxGain:
    """환차손익 = 달러 매입원가 합 × (오늘 환율 − 매입 환율 가중평균). 남은 덩어리(선입선출)가 보유 수량과 딱 맞고
    모두 원가·환율을 알 때만 센다 — 아니면 못 셈(틀린 값을 보이지 않는다)."""
    held = {str(x.get("symbol")): dec(x.get("quantity")) for x in items if x.get("currency") == "USD" and x.get("symbol")}
    if not held:
        return FxGain(None, None, "달러 주식이 없음")
    if not rate:
        return FxGain(None, None, "오늘 환율을 못 받음")
    try:
        b, complete = book(stock, user_id)
    except StockError as e:
        return FxGain(None, None, f"거래내역을 못 받음: {e.message}")
    if not complete:
        return FxGain(None, None, "거래내역을 끝까지 받지 못함")
    cost = weighted = Decimal(0)
    for symbol, qty in held.items():
        lots = b.lots.get(symbol) or deque()
        if qty is None or sum((lot.qty for lot in lots), Decimal(0)) != qty:
            return FxGain(None, None, f"{symbol}: 거래내역의 남은 수량이 보유 수량과 다름(입고·거래내역 범위 밖)")
        for lot in lots:
            if lot.cost is None or lot.rate is None:
                return FxGain(None, None, f"{symbol}: 원가나 환율을 모르는 매수가 있음(입고 등)")
            cost += lot.cost
            weighted += lot.cost * lot.rate
    if cost <= 0:
        return FxGain(None, None, "달러 매입원가가 0")
    avg = weighted / cost
    return FxGain(cost * (rate - avg), avg)
