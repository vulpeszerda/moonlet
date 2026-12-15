"""노바 전략 위임장(집주인 지시 LEADER-1141, 명세 UX-334 2단계, 방식 결정 UP-352 안 1).

집주인이 지문 한 번으로 서명한 위임장 안에서 노바가 장중 30분마다 판단해 여러 건을 사고판다.
- 위임장 = 종목·합계 수량·방향(매도만 / 매수·매도)·가격 하한·상한·하루 최대 건수·금액·만료일·사람 말 원문.
- 노바 대화 도구는 **초안만** 만든다(draft). 서명된 위임장을 고치거나 넓히는 함수는 없다 — 바꾸려면 새 초안 + 새 서명.
- 서명은 등록한 Android 휴대폰 지문으로만(purpose "mandate", approvers.KeyApprover와 같은 열쇠 행·mac 검사). 서명할 글(mandate_text)에
  한도가 모두 들어가고, 글 전체 해시가 서명에 들어간다.
- 주문은 늘 실행기(mandate_runner.py) → 검사기(MandateApprover) → 토스 순서다. 검사기는 orders.confirm()의 본인 확인 자리에 꽂혀
  주문마다 두 번 불린다(둘째는 sending으로 바꾼 같은 거래 안). 서명·만료·철회·방향·종목·누적 수량·가격 범위·하루 건수·하루 금액 중
  하나라도 넘으면 거절한다. 검사기를 끄거나 건너뛰는 설정·스위치는 없다.
- 철회하면 새 주문을 내지 않고, 그 위임장으로 낸 미체결 주문도 취소한다(취소도 같은 검사기 — 그 위임장의 주문만).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import errors
from .approval import ApprovalError, Origin, signed_message
from .approvers import KeyApprover, verify_signature
from .calc import dec
from .checks import KST
from .errors import StockError
from .models import StockApprover, StockMandate, StockMandateCurrency, StockMandateOrder, StockOrder
from .toss import as_dict

if TYPE_CHECKING:
    from .service import StockService

log = logging.getLogger(__name__)

V = "moonlet-stock-mandate/v1"
PURPOSE = "mandate"
SIGN_MS = 24 * 3600_000  # 서명 대기 위임장은 만들고 24시간이 지나면 저절로 버려진다
MAX_DAYS = 366
CLOSE = time(15, 30)  # 만료일의 끝 = KRX 정규장 끝
US_CLOSE = time(7, 0)  # 미국 위임장: 만료일 다음 날 이 시각(KST)까지 — 만료일 밤 미국 정규장(서머타임 05:00, 아니면 06:00 끝)을 덮는다
SIDES = {"sell": "매도만", "both": "매수·매도"}
ENDS = {"expired": "기간이 끝남", "revoked": "철회함", "done": "다 팖", "discarded": "버림", "lapsed": "24시간 안에 서명하지 않음"}
PLATFORM = "mandate"  # 실행기가 confirm()에 넘기는 Origin.platform — 사람 기기 종류(android 등)와 겹치지 않는다
_SAID_MAX = 500
_INT = re.compile(r"[1-9][0-9]{0,8}")
_WON = re.compile(r"[1-9][0-9]{0,11}")
_DOLLAR = re.compile(r"(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# 한도에 드는 주문 상태(토스에 나갔거나 나갔을 수 있다). rejected는 수량엔 안 들고 하루 건수·금액엔 든다
_SENT = ("sending", "accepted", "unknown", "closed")
_TRIED = (*_SENT, "rejected")
# 끝난 토스 주문(채워진 수량이 더 늘지 않는다)
TOSS_ENDED = frozenset({"FILLED", "CANCELED", "REJECTED", "REPLACED", "CANCEL_REJECTED", "REPLACE_REJECTED", "EXPIRED"})


def _won(d: Decimal | int | str) -> str:
    return f"{Decimal(str(d)):,f}원"


def _amount(d: Decimal | int | str, currency: str) -> str:
    """서명할 글의 금액: 원화 "78,000원"(전과 같은 글자) · 달러 "$182.50"."""
    return _won(d) if currency == "KRW" else f"${Decimal(str(d)):,.2f}"


def _kst_day(ms: int) -> date:
    return datetime.fromtimestamp(ms / 1000, KST).date()


def mandate_text(m: StockMandate, currency: str = "KRW") -> str:
    """서명할 글(지문 창에 그대로 보인다, 명세 "서명할 글"). 얼린 칸만으로 만든다 — 같은 행이면 늘 같은 글.
    국내(KRW) 위임장의 글은 미국 위임장이 생기기 전과 한 글자도 같다 — 이미 서명한 위임장의 서명이 그대로 맞는다."""
    lo, hi = m.price_min, m.price_max
    if lo and hi:
        price = f"주당 {_amount(lo, currency)} 이상 {_amount(hi, currency)} 이하"
    elif lo:
        price = f"주당 {_amount(lo, currency)} 이상 (상한 없음)"
    else:
        price = f"주당 {_amount(hi, currency)} 이하 (하한 없음)"
    end = datetime.fromtimestamp(m.ends_ms / 1000, KST)
    count = f"합계 최대 {m.max_quantity:,}주" if m.sides == "sell" else f"매수·매도 합계 최대 {m.max_quantity:,}주"
    return "\n".join((
        V,
        f"위임장 {m.id}번 · {m.name}({m.symbol})" + ("" if currency == "KRW" else " · 미국 주식(달러)"),
        f"방향: {SIDES[m.sides]}",
        f"수량: {count}",
        f"가격: {price}",
        f"하루 최대: {m.day_count:,}건 · {_amount(m.day_amount, currency)}",
        f"기간: {_kst_day(m.starts_ms).isoformat()} ~ {end.date().isoformat()} {end:%H:%M} (KST)",
        "노바는 이 안에서만 주문해요. 위임장을 고치거나 넓힐 수 없어요.",
    ))


def mandate_digest(m: StockMandate, currency: str = "KRW") -> str:
    """얼린 칸 전체(사람 말 포함)의 SHA-256. 저장하지 않고 쓸 때마다 다시 계산한다.
    통화는 KRW가 아닐 때만 넣는다 — 국내 위임장의 값은 전과 같고, 통화 줄을 지우거나 바꾸면 미국 위임장의 서명이 맞지 않는다."""
    frozen = {"v": V, "id": m.id, "user": m.user_id, "symbol": m.symbol, "name": m.name, "sides": m.sides, "max": m.max_quantity,
              "min_price": m.price_min, "max_price": m.price_max, "day_count": m.day_count, "day_amount": m.day_amount,
              "starts_ms": m.starts_ms, "ends_ms": m.ends_ms, "said": m.said, "sign_by_ms": m.sign_by_ms}
    if currency != "KRW":
        frozen["currency"] = currency
    return hashlib.sha256(json.dumps(frozen, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def mandate_message(m: StockMandate, key_id: int, currency: str = "KRW") -> bytes:
    """휴대폰이 서명하는 글(approval.signed_message — 앱 ApprovalRequest.message와 같다)."""
    return signed_message(PURPOSE, m.user_id, key_id, str(m.id), mandate_digest(m, currency), m.sign_by_ms, mandate_text(m, currency))


def currency_of(s: Session, mandate_id: int) -> str:
    """위임장의 통화. 줄이 없으면 KRW(stock_mandate_currencies, LEADER-1354)."""
    return s.scalar(select(StockMandateCurrency.currency).where(StockMandateCurrency.mandate_id == mandate_id)) or "KRW"


@dataclass(frozen=True)
class MandateOrder:
    order_id: int
    side: str
    quantity: int
    price: str
    reason: str
    created_ms: int
    status: str  # stock_orders.status
    filled: str
    avg_price: str | None
    closed: bool
    toss_order_id: str | None


@dataclass(frozen=True)
class Mandate:
    """화면·도구에 줄 위임장 하나. 서명 값은 없다."""

    id: int
    status: str  # draft | active | ended (기한이 지난 것은 읽을 때 ended로 보인다)
    end_reason: str | None
    symbol: str
    name: str
    sides: str
    max_quantity: int
    price_min: str | None
    price_max: str | None
    day_count: int
    day_amount: str
    starts_ms: int
    ends_ms: int
    said: str
    sign_by_ms: int
    created_ms: int
    signed_ms: int | None
    ended_ms: int | None
    last_note: str | None
    digest: str
    text: str
    orders: tuple[MandateOrder, ...]
    used: int  # 한도에 든 수량(체결 + 미체결)
    sold: int  # 체결된 수량(매도) — "4/10주 팖"
    bought: int
    today_count: int
    today_amount: Decimal
    avg_sell: Decimal | None
    currency: str = "KRW"  # 한도 금액의 통화(미국 종목이면 USD, LEADER-1354)


def _used(rows: list[tuple[StockMandateOrder, str]]) -> int:
    """한도에 든 수량: 나갔거나 나갔을 수 있는 주문의 수량. 접수된 주문이 끝났으면 채워진 수량만."""
    total = 0
    for link, status in rows:
        if link.side == "cancel" or status not in _SENT:
            continue
        total += int(dec(link.filled) or 0) if status == "accepted" and link.closed else link.quantity
    return total


def _today(rows: list[tuple[StockMandateOrder, str]], now_ms: int) -> tuple[int, Decimal]:
    day = _kst_day(now_ms)
    hit = [link for link, status in rows if link.side != "cancel" and status in _TRIED and _kst_day(link.created_ms) == day]
    return len(hit), sum((Decimal(link.price) * link.quantity for link in hit), Decimal(0))


def _links(s: Session, mandate_id: int, skip_order: int | None = None) -> list[tuple[StockMandateOrder, str]]:
    q = (select(StockMandateOrder, StockOrder.status).join(StockOrder, StockOrder.id == StockMandateOrder.order_id)
         .where(StockMandateOrder.mandate_id == mandate_id).execution_options(populate_existing=True))
    return [(a, b) for a, b in s.execute(q).all() if a.order_id != skip_order]


class MandateApprover:
    """위임장 검사기(approval.Approver). proof = {"mandate": 위임장 번호}, origin = 실행기(platform "mandate").

    돌려주는 것은 위임장에 서명한 열쇠 번호. 네트워크를 쓰지 않고 session을 커밋하지 않는다. 끄는 길은 없다.
    """

    def __init__(self, keys: KeyApprover, now_ms: Callable[[], int]):
        self._keys = keys
        self._now = now_ms

    def check(self, session: Session, order: StockOrder, proof: dict[str, Any], origin: Origin) -> int:
        mid = proof.get("mandate") if isinstance(proof, dict) else None
        if isinstance(mid, bool) or not isinstance(mid, int):
            raise ApprovalError("mandate")
        if origin.platform != PLATFORM or origin.device_id != f"{PLATFORM}:{mid}" or origin.user_id != order.user_id:
            raise ApprovalError("origin")
        m = session.scalar(select(StockMandate).where(StockMandate.id == mid, StockMandate.user_id == order.user_id)
                           .execution_options(populate_existing=True))
        if m is None or m.approver_id is None or not m.sig or m.signed_ms is None:
            raise ApprovalError("mandate")
        self._signed(session, m)
        link = session.get(StockMandateOrder, order.id, populate_existing=True)
        if link is None or link.mandate_id != m.id:
            raise ApprovalError("mandate")
        links = _links(session, m.id, skip_order=order.id)
        if order.kind == "cancel":
            # 취소는 이 위임장으로 낸 주문만 — 철회·만료 뒤에도 된다(돈이 나가지 않는 쪽)
            mine = {o.toss_order_id for o in session.scalars(select(StockOrder).where(
                StockOrder.id.in_([lk.order_id for lk, _ in links if lk.side != "cancel"])))}
            if link.side != "cancel" or not order.orig_order_id or order.orig_order_id not in mine:
                raise ApprovalError("mandate_order")
            return m.approver_id
        now = self._now()
        if m.status != "active":
            raise ApprovalError("mandate_ended")
        if not m.starts_ms <= now < m.ends_ms:
            raise ApprovalError("mandate_ended")
        body = as_dict(json.loads(order.body))
        side = {"BUY": "buy", "SELL": "sell"}.get(str(body.get("side")))
        if side is None or order.kind != side or (side == "buy" and m.sides != "both"):
            raise ApprovalError("mandate_side")
        if order.symbol != m.symbol or body.get("symbol") != m.symbol:
            raise ApprovalError("mandate_symbol")
        price, qty = dec(body.get("price")), body.get("quantity")
        if body.get("orderType") != "LIMIT" or price is None or not isinstance(qty, str) or not _INT.fullmatch(qty):
            raise ApprovalError("mandate_price")
        if link.side != side or link.quantity != int(qty) or dec(link.price) != price:
            raise ApprovalError("mandate")
        if (m.price_min and price < Decimal(m.price_min)) or (m.price_max and price > Decimal(m.price_max)):
            raise ApprovalError("mandate_price")
        if _used(links) + int(qty) > m.max_quantity:
            raise ApprovalError("mandate_quantity")
        count, amount = _today(links, now)
        if count + 1 > m.day_count:
            raise ApprovalError("mandate_day_count")
        if amount + price * int(qty) > Decimal(m.day_amount):
            raise ApprovalError("mandate_day_amount")
        return m.approver_id

    def _signed(self, s: Session, m: StockMandate) -> None:
        """서명이 지금 칸으로 다시 만든 글과 맞나. 서명한 휴대폰이 해제됐거나 행을 고쳤으면 거절."""
        row = s.scalar(select(StockApprover).where(StockApprover.id == m.approver_id, StockApprover.user_id == m.user_id)
                       .execution_options(populate_existing=True))
        if row is None or not self._keys.genuine(row):
            raise ApprovalError("mandate_key")
        try:
            verify_signature(row.public_key, m.sig, mandate_message(m, row.id, currency_of(s, m.id)))
        except ApprovalError:
            raise ApprovalError("mandate_signature") from None


class Mandates:
    """위임장 만들기(초안)·서명·철회·읽기. 동기 함수라 부르는 쪽은 스레드에서 부른다."""

    def __init__(self, stock: StockService, db, now_ms: Callable[[], int]):
        self._stock, self._db, self._now = stock, db, now_ms
        self.approver = MandateApprover(stock.phones.approver, now_ms)

    # ---- 초안(노바 대화 도구) ----

    def draft(self, user_id: int, symbol: Any, sides: Any, max_quantity: Any, price_min: Any, price_max: Any,
              day_count: Any, day_amount: Any, until: Any, said: Any) -> Mandate:
        """사람 말 → 서명 대기 위임장. 서명된 위임장은 건드리지 않는다(언제나 새 행)."""
        if sides not in SIDES:
            raise StockError("bad_input", errors.MSG_MANDATE_SIDES)
        qty, count = _int(max_quantity, errors.MSG_QUANTITY), _int(day_count, errors.MSG_MANDATE_DAY)
        if not isinstance(said, str) or not said.strip():
            raise StockError("bad_input", errors.MSG_MANDATE_SAID)
        now = self._now()
        if not isinstance(until, str) or not _DAY.fullmatch(until):
            raise StockError("bad_input", errors.MSG_MANDATE_UNTIL)
        try:
            last_day = date.fromisoformat(until)
        except ValueError:
            raise StockError("bad_input", errors.MSG_MANDATE_UNTIL) from None
        info = next((x for x in self._stock.stocks(user_id, [str(symbol)]) if x.get("symbol") == symbol), None)
        if info is None:
            raise StockError("no_stock", errors.MSG_NO_STOCK)
        currency = info.get("currency")
        if currency not in ("KRW", "USD"):
            raise StockError("currency", errors.MSG_MANDATE_CURRENCY)
        amount = _price(day_amount, errors.MSG_MANDATE_DAY, currency=currency)
        lo, hi = _price(price_min, errors.MSG_PRICE, True, currency), _price(price_max, errors.MSG_PRICE, True, currency)
        # 매도엔 하한, 매수엔 상한이 있어야 한다 — 없는 쪽은 아무 값에나 팔고 살 수 있다
        if lo is None and sides in ("sell", "both") or hi is None and sides == "both":
            raise StockError("bad_price", errors.MSG_MANDATE_PRICE)
        if lo is not None and hi is not None and Decimal(lo) > Decimal(hi):
            raise StockError("bad_price", errors.MSG_MANDATE_PRICE)
        # 끝 = 국내는 만료일 KRX 장 끝(15:30 KST), 미국은 만료일 밤에 열리는 미국 정규장이 끝난 뒤(다음 날 07:00 KST — 서머타임 05:00·아니면 06:00 끝)
        end = datetime.combine(last_day, CLOSE, KST) if currency == "KRW" else datetime.combine(last_day + timedelta(days=1), US_CLOSE, KST)
        ends_ms = int(end.timestamp() * 1000)
        if ends_ms <= now or last_day > _kst_day(now) + timedelta(days=MAX_DAYS):
            raise StockError("bad_input", errors.MSG_MANDATE_UNTIL)
        self._stock.order_key(user_id)  # 키가 없으면 여기서 막힌다
        row = StockMandate(user_id=user_id, symbol=str(symbol), name=str(info.get("name") or symbol)[:100], sides=sides, max_quantity=qty,
                           price_min=lo, price_max=hi, day_count=count, day_amount=amount, starts_ms=now, ends_ms=ends_ms,
                           said=said.strip()[:_SAID_MAX], sign_by_ms=now + SIGN_MS, status="draft", created_ms=now)
        with self._db.open() as s:
            self._sweep(s, user_id)
            s.add(row)
            s.flush()
            if currency != "KRW":
                s.add(StockMandateCurrency(mandate_id=row.id, currency=currency))
            s.commit()
            return self._view(s, row)

    # ---- 서명(앱 stock/mandate, 지문) ----

    def sign_begin(self, user_id: int, mandate_id: int, device_id: str) -> tuple[Mandate, int]:
        m = self.get(user_id, mandate_id)
        if m.status != "draft":
            raise StockError("mandate_not_draft", errors.MSG_MANDATE_NOT_DRAFT)
        return m, self._stock.phones.key_id(user_id, device_id)

    def sign_finish(self, user_id: int, mandate_id: int, digest: Any, proof: dict[str, Any], origin: Origin) -> Mandate:
        """지문 서명을 보고 진행 중으로. 서명은 이 휴대폰 등록 열쇠로 지금 칸의 글에 한 것이어야 한다."""
        if origin.platform != "android" or origin.user_id != user_id or not origin.device_id:
            raise ApprovalError("platform")
        if origin.rc_on:
            raise ApprovalError("remote_control")
        keys = self._stock.phones.approver
        with self._db.open() as s:
            row = self._own(s, user_id, mandate_id)
            currency = currency_of(s, mandate_id)
            if not isinstance(digest, str) or digest != mandate_digest(row, currency):
                raise StockError("changed", errors.MSG_ORDER_CHANGED)
            if row.status != "draft" or row.sign_by_ms <= self._now():
                raise StockError("mandate_not_draft", errors.MSG_MANDATE_NOT_DRAFT)
            key = keys.row(s, user_id, origin.device_id)
            keys.verify(key, proof, mandate_message(row, key.id, currency))
            now = self._now()
            done = s.execute(update(StockMandate).where(StockMandate.id == mandate_id, StockMandate.status == "draft", StockMandate.sign_by_ms > now)
                             .values(status="active", approver_id=key.id, sig=proof["sig"], signed_ms=now)
                             .execution_options(synchronize_session=False)).rowcount
            key.used_ms = now
            s.commit()
            if done != 1:
                raise StockError("mandate_not_draft", errors.MSG_MANDATE_NOT_DRAFT)
            return self._view(s, self._own(s, user_id, mandate_id))

    # ---- 철회·버리기 ----

    def end(self, user_id: int, mandate_id: int) -> tuple[Mandate, list[str]]:
        """서명 대기면 버리고, 진행 중이면 철회한다(지문 없이 — 권한이 줄기만 한다). 돌려주는 것: 취소할 미체결 토스 주문 번호."""
        now = self._now()
        with self._db.open() as s:
            row = self._own(s, user_id, mandate_id)
            reason = {"draft": "discarded", "active": "revoked"}.get(row.status)
            if reason:
                s.execute(update(StockMandate).where(StockMandate.id == mandate_id, StockMandate.status == row.status)
                          .values(status="ended", end_reason=reason, ended_ms=now).execution_options(synchronize_session=False))
                s.commit()
            row = self._own(s, user_id, mandate_id)
            return self._view(s, row), self._open_orders(s, mandate_id) if row.end_reason == "revoked" else []

    def _open_orders(self, s: Session, mandate_id: int) -> list[str]:
        q = (select(StockOrder.toss_order_id).join(StockMandateOrder, StockMandateOrder.order_id == StockOrder.id)
             .where(StockMandateOrder.mandate_id == mandate_id, StockMandateOrder.side != "cancel", StockMandateOrder.closed.is_(False),
                    StockOrder.status == "accepted", StockOrder.toss_order_id.is_not(None)))
        return [x for x in s.scalars(q) if x]

    # ---- 읽기 ----

    def get(self, user_id: int, mandate_id: int) -> Mandate:
        with self._db.open() as s:
            return self._view(s, self._own(s, user_id, mandate_id))

    def mine(self, user_id: int, status: tuple[str, ...] = ("draft", "active"), limit: int = 20) -> list[Mandate]:
        """내 위임장(최근 것부터). 기한이 지난 것은 ended로 보인다 — 상태로 고를 때도 보이는 상태로."""
        with self._db.open() as s:
            rows = list(s.scalars(select(StockMandate).where(StockMandate.user_id == user_id).order_by(StockMandate.id.desc()).limit(200)))
            out = [self._view(s, r) for r in rows]
        return [m for m in out if m.status in status][:limit]

    def _own(self, s: Session, user_id: int, mandate_id: int) -> StockMandate:
        row = s.scalar(select(StockMandate).where(StockMandate.id == mandate_id, StockMandate.user_id == user_id)
                       .execution_options(populate_existing=True))
        if row is None:
            raise StockError("no_mandate", errors.MSG_NO_MANDATE)
        return row

    def _view(self, s: Session, r: StockMandate) -> Mandate:
        now = self._now()
        status, reason = r.status, r.end_reason
        if status == "draft" and r.sign_by_ms <= now:
            status, reason = "ended", "lapsed"
        elif status == "active" and r.ends_ms <= now:
            status, reason = "ended", "expired"
        rows = _links(s, r.id)
        tosses = dict(s.execute(select(StockOrder.id, StockOrder.toss_order_id).where(StockOrder.id.in_([lk.order_id for lk, _ in rows]))).all())
        orders = tuple(MandateOrder(lk.order_id, lk.side, lk.quantity, lk.price, lk.reason, lk.created_ms, st, lk.filled, lk.avg_price, lk.closed,
                                    tosses.get(lk.order_id)) for lk, st in sorted(rows, key=lambda x: x[0].order_id) if lk.side != "cancel")
        count, amount = _today(rows, now)
        sells = [o for o in orders if o.side == "sell" and dec(o.filled)]
        sold = sum(int(dec(o.filled) or 0) for o in sells)
        worth = sum((dec(o.avg_price or o.price) * int(dec(o.filled) or 0) for o in sells), Decimal(0))
        currency = currency_of(s, r.id)
        avg = (worth / sold).quantize(Decimal(1) if currency == "KRW" else Decimal("0.01")) if sold else None
        return Mandate(r.id, status, reason, r.symbol, r.name, r.sides, r.max_quantity, r.price_min, r.price_max, r.day_count, r.day_amount,
                       r.starts_ms, r.ends_ms, r.said, r.sign_by_ms, r.created_ms, r.signed_ms, r.ended_ms, r.last_note, mandate_digest(r, currency),
                       mandate_text(r, currency), orders, _used(rows), sold, sum(int(dec(o.filled) or 0) for o in orders if o.side == "buy"),
                       count, amount, avg, currency)

    # ---- 실행기가 쓰는 것 ----

    def sweep(self) -> list[tuple[int, int, str]]:
        """기한이 지난 것을 끝낸다(서명 대기 24시간 · 만료일). 돌려주는 것: 이번에 끝난 (사람, 위임장, 까닭)."""
        with self._db.open() as s:
            out = self._sweep(s)
            s.commit()
        return out

    def _sweep(self, s: Session, user_id: int | None = None) -> list[tuple[int, int, str]]:
        now, out = self._now(), []
        for status, col, reason in (("draft", StockMandate.sign_by_ms, "lapsed"), ("active", StockMandate.ends_ms, "expired")):
            q = select(StockMandate.id, StockMandate.user_id).where(StockMandate.status == status, col <= now)
            if user_id is not None:
                q = q.where(StockMandate.user_id == user_id)
            for mid, uid in s.execute(q).all():
                if s.execute(update(StockMandate).where(StockMandate.id == mid, StockMandate.status == status)
                             .values(status="ended", end_reason=reason, ended_ms=now).execution_options(synchronize_session=False)).rowcount:
                    out.append((uid, mid, reason))
        return out

    def active(self) -> list[tuple[int, int]]:
        """진행 중인 (사람, 위임장)."""
        with self._db.open() as s:
            return [(u, i) for i, u in s.execute(select(StockMandate.id, StockMandate.user_id).where(
                StockMandate.status == "active", StockMandate.ends_ms > self._now())).all()]

    def currency(self, mandate_id: int) -> str:
        with self._db.open() as s:
            return currency_of(s, mandate_id)

    def watching(self) -> list[tuple[int, int]]:
        """체결을 더 볼 주문이 남은 (사람, 위임장) — 끝난 위임장도(철회 직전에 낸 주문이 채워질 수 있다)."""
        with self._db.open() as s:
            q = (select(StockMandate.user_id, StockMandate.id).join(StockMandateOrder, StockMandateOrder.mandate_id == StockMandate.id)
                 .where(StockMandateOrder.closed.is_(False), StockMandateOrder.side != "cancel").distinct())
            return [(u, i) for u, i in s.execute(q).all()]

    def claim(self, user_id: int, mandate_id: int, slot: str) -> bool:
        """이 30분 칸을 이 위임장에 한 번만 — 바뀐 행이 1일 때만 노바를 깨운다."""
        with self._db.open() as s:
            n = s.execute(update(StockMandate).where(StockMandate.id == mandate_id, StockMandate.user_id == user_id, StockMandate.status == "active",
                                                     (StockMandate.last_slot.is_(None)) | (StockMandate.last_slot != slot))
                          .values(last_slot=slot).execution_options(synchronize_session=False)).rowcount
            s.commit()
        return n == 1

    def note(self, mandate_id: int, text: str) -> None:
        with self._db.open() as s:
            s.execute(update(StockMandate).where(StockMandate.id == mandate_id).values(last_note=text[:300]))
            s.commit()

    def finish_done(self, user_id: int, mandate_id: int) -> bool:
        """한도 수량을 다 채웠고 남은 주문이 없으면 끝낸다(다 팖). 돌려주는 것: 이번에 끝냈나."""
        with self._db.open() as s:
            row = self._own(s, user_id, mandate_id)
            rows = _links(s, mandate_id)
            pending = any(lk.side != "cancel" and (st in ("sending", "unknown", "waiting") or st == "accepted" and not lk.closed) for lk, st in rows)
            filled = sum(int(dec(lk.filled) or 0) for lk, st in rows if lk.side != "cancel")
            if row.status != "active" or pending or filled < row.max_quantity:
                return False
            n = s.execute(update(StockMandate).where(StockMandate.id == mandate_id, StockMandate.status == "active")
                          .values(status="ended", end_reason="done", ended_ms=self._now()).execution_options(synchronize_session=False)).rowcount
            s.commit()
            return n == 1

    def link(self, order_id: int, mandate_id: int, side: str, quantity: int, price: str, reason: str) -> None:
        with self._db.open() as s:
            s.add(StockMandateOrder(order_id=order_id, mandate_id=mandate_id, side=side, quantity=quantity, price=price, reason=reason[:300],
                                    created_ms=self._now(), filled="0", closed=False))
            s.commit()

    def to_watch(self, mandate_id: int) -> list[tuple[int, str, str]]:
        """체결을 볼 주문 (주문 번호, 토스 주문 번호, 지금 채워진 수량). 나가지 않은 주문은 여기서 끝낸다(채워진 0)."""
        with self._db.open() as s:
            out = []
            for link, status in _links(s, mandate_id):
                if link.side == "cancel" or link.closed:
                    continue
                if status in ("rejected", "not_sent", "canceled", "expired"):
                    link.closed = True
                    continue
                toss = s.scalar(select(StockOrder.toss_order_id).where(StockOrder.id == link.order_id))
                if status == "accepted" and toss:
                    out.append((link.order_id, toss, link.filled))
            s.commit()
            return out

    def filled(self, order_id: int, filled: Decimal, avg: Decimal | None, closed: bool) -> None:
        with self._db.open() as s:
            link = s.get(StockMandateOrder, order_id)
            if link is not None:
                link.filled, link.closed = format(filled.normalize(), "f"), closed
                if avg is not None:
                    link.avg_price = format(avg.normalize(), "f")
                s.commit()


def _int(v: Any, message: str) -> int:
    if isinstance(v, bool) or not _INT.fullmatch(str(v)):
        raise StockError("bad_input", message)
    return int(str(v))


def _price(v: Any, message: str, optional: bool = False, currency: str = "KRW") -> str | None:
    """국내는 원 정수, 미국은 달러(소수 둘째 자리까지, 0보다 크게)."""
    if optional and v in (None, ""):
        return None
    if isinstance(v, bool) or not (_WON if currency == "KRW" else _DOLLAR).fullmatch(str(v)) or not Decimal(str(v)):
        raise StockError("bad_price", message)
    return str(v)
