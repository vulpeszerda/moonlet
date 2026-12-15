"""주문 엔진(AR-56 6절, LEADER-1081) — 확인 한 번에 한 건만 보낸다. 어떤 경우에도 다시 보내지 않는다.

보내는 길은 confirm() 하나다: 본인 확인 → 검산 다시 → waiting을 sending으로 바꾼 행이 정확히 1 → 본인 확인 한 번 더 → 커밋 → 발송.
본인 확인 검사기를 넘기지 않으면 늘 거절한다(approval.py). 동기 함수라 부르는 쪽은 스레드에서 부른다.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, aliased

from ..db import Database
from ..models import User, UserStatus
from . import checks, errors
from .approval import DENY_ALL, ApprovalError, Approver, Origin, approval_text, approval_title, order_digest, plain
from .calc import dec, unfilled
from .errors import StockError
from .models import StockCredential, StockListing, StockOrder
from .toss import Sent, as_dict

if TYPE_CHECKING:
    from .service import StockService

log = logging.getLogger(__name__)

DRAFT_MS = 120_000
ON_ORDER = ("cancel", "modify")  # 이미 낸 토스 주문(orig_order_id)에 대한 초안 — 취소, 가격 정정(LEADER-1354)
# 적은 곳(앱이 보낸 기기 종류, 또는 노바 대화 "nova" — LEADER-1141). 알려 주는 글일 뿐 보안 검사가 아니다
MADE_ON = ("android", "desktop", "web", "ios", "nova")
PRICE_MOVE = Decimal("0.02")  # 시장가는 누를 때 현재가가 이보다 더 다르면 새 확인을 만든다
_ORDER_ID = re.compile(r"[A-Za-z0-9_=\-]{1,200}")
# 끝난 주문. PARTIAL_FILLED는 진행 중에도 나와 여기 넣지 않는다. 모르는 값은 토스가 판단하게 둔다
_ENDED = {"FILLED", "CANCELED", "REJECTED", "REPLACED", "CANCEL_REJECTED", "REPLACE_REJECTED", "PENDING_CANCEL"}
_PENDING = ("sending", "unknown")
# 후보의 시각 범위(보낸 때 기준)
_BEFORE, _AFTER = timedelta(minutes=2), timedelta(minutes=10)


@dataclass(frozen=True)
class Order:
    """화면에 줄 주문 하나. 계좌·열쇠는 없다. title·text는 지문 창에 보일 글과 같다."""

    id: int
    kind: str
    status: str
    digest: str
    expires_ms: int
    created_ms: int
    sent_ms: int | None
    symbol: str
    view: dict[str, Any]
    title: str
    text: str
    warnings: tuple[str, ...]
    toss_order_id: str | None
    code: str | None
    message: str
    detail: dict[str, Any]
    # 보낼 본문(취소는 원주문의 얼린 값)에서 꺼낸 것
    side: str  # BUY | SELL
    order_type: str
    quantity: str
    price: str | None
    orig_order_id: str | None


class Orders:
    def __init__(self, stock: StockService, db: Database, now_ms):
        self._stock = stock
        self._db = db
        self._now = now_ms

    # ---- 초안 ----

    def draft(self, user_id: int, kind: str, symbol: str, quantity: Any, order_type: str = "LIMIT", price: Any = None,
              high_value_ok: bool = False, made_on: str | None = None, moved_from: int | None = None) -> Order:
        """매수·매도 초안. 검산을 지나면 보낼 본문과 보일 값을 얼려 2분 동안 기다린다(waiting). 값을 바꾸면 새 초안이다.

        원화 환산 1억원 이상이면 high_value_ok(따로 표시함)여야 얼린다 — 아니면 StockError("high_value").
        made_on은 적은 기기 종류, moved_from은 시장가가 움직여 이것이 대신하는 앞 초안의 번호(_recheck만 준다).
        """
        ver, seq = self._stock.order_key(user_id)
        asked = checks.parse(kind, symbol, quantity, order_type, price)
        checked = checks.check(self._stock, user_id, asked, self._now())
        high = checked.krw >= checks.HIGH_VALUE_KRW
        if high and high_value_ok is not True:
            raise StockError("high_value", errors.MSG_HIGH_VALUE)
        client_order_id = secrets.token_hex(16)
        body: dict[str, Any] = {"clientOrderId": client_order_id, "symbol": asked.symbol, "side": kind.upper(),
                                "orderType": order_type, "timeInForce": "DAY", "quantity": str(asked.quantity)}
        if asked.price is not None:
            body["price"] = plain(asked.price)
        if high:
            body["confirmHighValueOrder"] = True
        view = {"name": checked.name, "currency": checked.currency, "amount": plain(checked.amount), "krw": plain(checked.krw),
                "last": plain(checked.last) if checked.last is not None else None, "as_of": checked.as_of,
                "high": high, "warnings": list(checked.warnings),
                # 확인 화면이 토스에 다시 묻지 않고 보일 값. digest에 들어가므로 만들 때 넣는다
                "session": checked.session, "room": plain(checked.room), "account": self._stock.account_kind(user_id)}
        view |= _made(made_on) | ({"moved_from": moved_from} if moved_from is not None else {})
        return self._insert(user_id, kind, seq, ver, body, view, asked.symbol, client_order_id=client_order_id)

    def draft_cancel(self, user_id: int, toss_order_id: str, made_on: str | None = None) -> Order:
        """취소 초안. 원주문을 조회해 얼린다. 같은 주문의 기다리던 취소 초안은 이것으로 바뀐다."""
        if not isinstance(toss_order_id, str) or not _ORDER_ID.fullmatch(toss_order_id):
            raise StockError("no_order", errors.MSG_NO_ORDER)
        ver, seq = self._stock.order_key(user_id)
        o = self._open_order(user_id, toss_order_id)
        left = unfilled(o)
        if left is None or (o.get("orderType") == "LIMIT" and dec(o.get("price")) is None):  # 지문 창에 보일 값이 없다
            raise StockError("bad_response", errors.MSG_UNAVAILABLE)
        currency = str(o.get("currency") or "")[:8]
        session = checks.session_now(self._stock, user_id, currency, datetime.fromtimestamp(self._now() / 1000, UTC), fresh=True) if currency in ("KRW", "USD") else None
        view = {"name": self._name(user_id, o["symbol"]), "currency": currency, "symbol": o["symbol"],
                "session": session, "account": self._stock.account_kind(user_id), "ordered_at": str(o.get("orderedAt") or "")[:40],
                "side": str(o.get("side") or "")[:16], "orderType": str(o.get("orderType") or "")[:16],
                "quantity": str(o.get("quantity") or "")[:30], "price": str(o["price"])[:30] if o.get("price") else None,
                "unfilled": plain(left), "warnings": []} | _made(made_on)
        return self._insert(user_id, "cancel", seq, ver, {}, view, o["symbol"], orig_order_id=toss_order_id)

    def draft_modify(self, user_id: int, toss_order_id: str, price: Any, made_on: str | None = None, high_value_ok: bool = False) -> Order:
        """가격 정정 초안(집주인 지시 LEADER-1354 6번 — 가격만). 원주문을 조회해 얼린다. 흐름(확인 화면 → 지문 → confirm 한 번)은 취소와 같다.

        정정은 안 채워진 수량 그대로 새 지정가가 된다 — 국내는 토스가 수량을 꼭 받아 안 채워진 수량을 넣고, 미국은 수량을 넣지 않는다(토스 문서).
        같은 주문의 기다리던 정정 초안은 이것으로 바뀐다. 원화 환산 1억원 이상이면 high_value_ok여야 얼린다(노바는 못 만든다).
        """
        if not isinstance(toss_order_id, str) or not _ORDER_ID.fullmatch(toss_order_id):
            raise StockError("no_order", errors.MSG_NO_ORDER)
        ver, seq = self._stock.order_key(user_id)
        try:
            o = self._open_order(user_id, toss_order_id)
        except StockError as e:
            if e.code == "not_open":
                raise StockError("not_open", errors.MSG_MODIFY_NOT_OPEN) from None
            raise
        currency, was, left = str(o.get("currency") or ""), dec(o.get("price")), unfilled(o)
        if o.get("orderType") != "LIMIT" or was is None:
            raise StockError("not_limit", errors.MSG_MODIFY_LIMIT_ONLY)
        if left is None or left <= 0 or currency not in ("KRW", "USD"):
            raise StockError("bad_response", errors.MSG_UNAVAILABLE)
        if isinstance(price, bool) or not checks.PRICE.fullmatch(str(price)) or not (new := Decimal(str(price))) or not checks.price_fits(new, currency):
            raise StockError("bad_price", errors.MSG_PRICE)
        if new == was:
            raise StockError("bad_price", errors.MSG_MODIFY_SAME)
        warnings: list[str] = []
        if currency == "KRW":
            limits = checks.price_limits(self._stock, user_id, o["symbol"])
            if limits is None:
                warnings.append("limits_unknown")
            elif (limits[0] is not None and new > limits[0]) or (limits[1] is not None and new < limits[1]):
                raise StockError("limit", errors.MSG_LIMIT)
        amount = new * left
        krw = amount if currency == "KRW" else amount * checks.usd_rate(self._stock, user_id)
        high = krw >= checks.HIGH_VALUE_KRW
        if high and high_value_ok is not True:
            raise StockError("high_value", errors.MSG_MODIFY_HIGH)
        body: dict[str, Any] = {"orderType": "LIMIT", "price": plain(new)}
        if currency == "KRW":
            body["quantity"] = plain(left)
        if high:
            body["confirmHighValueOrder"] = True
        now = datetime.fromtimestamp(self._now() / 1000, UTC)
        view = {"name": self._name(user_id, o["symbol"]), "currency": currency, "symbol": o["symbol"],
                "session": checks.session_now(self._stock, user_id, currency, now, fresh=True), "account": self._stock.account_kind(user_id),
                "ordered_at": str(o.get("orderedAt") or "")[:40], "side": str(o.get("side") or "")[:16], "orderType": "LIMIT",
                "quantity": str(o.get("quantity") or "")[:30], "price": plain(was), "unfilled": plain(left), "new_price": plain(new),
                "amount": plain(amount), "krw": plain(krw), "high": high, "warnings": warnings} | _made(made_on)
        return self._insert(user_id, "modify", seq, ver, body, view, o["symbol"], orig_order_id=toss_order_id)

    def look(self, user_id: int, toss_order_id: Any) -> dict[str, Any]:
        """토스 주문 하나를 본다(끝난 것도)."""
        if not isinstance(toss_order_id, str) or not _ORDER_ID.fullmatch(toss_order_id):
            raise StockError("no_order", errors.MSG_NO_ORDER)
        o = self._stock.order(user_id, toss_order_id)
        if o.get("orderId") != toss_order_id:
            raise StockError("bad_response", errors.MSG_UNAVAILABLE)
        return o

    def _open_order(self, user_id: int, toss_order_id: str) -> dict[str, Any]:
        o = self._stock.order(user_id, toss_order_id)
        if o.get("orderId") != toss_order_id or not isinstance(o.get("symbol"), str) or not 1 <= len(o["symbol"]) <= 32:
            raise StockError("bad_response", errors.MSG_UNAVAILABLE)
        if o.get("status") in _ENDED:
            raise StockError("not_open", errors.MSG_NOT_OPEN)
        return o

    def _name(self, user_id: int, symbol: str) -> str:
        """토스 주문에는 종목 이름이 없다 — 받아 둔 목록, 없으면 종목 정보, 그래도 없으면 코드."""
        with self._db.open() as s:
            name = s.scalar(select(StockListing.name).where(StockListing.symbol == symbol).limit(1))
        if not name:
            try:
                name = next((x.get("name") for x in self._stock.stocks(user_id, [symbol]) if x.get("symbol") == symbol), None)
            except StockError:
                pass  # 이름을 몰라도 취소는 할 수 있어야 한다
        return str(name or symbol)[:100]

    def _insert(self, user_id: int, kind: str, seq: int, ver: int, body: dict, view: dict, symbol: str,
                client_order_id: str | None = None, orig_order_id: str | None = None) -> Order:
        now = self._now()
        row = StockOrder(user_id=user_id, kind=kind, account_seq=seq, cred_ver=ver, client_order_id=client_order_id,
                         orig_order_id=orig_order_id, body=json.dumps(body, separators=(",", ":")),
                         view=json.dumps(view, ensure_ascii=False, separators=(",", ":")), nonce=secrets.token_hex(16),
                         expires_ms=now + DRAFT_MS, symbol=symbol, status="waiting", created_ms=now)
        row.digest = order_digest(row)
        with self._db.open() as s:
            s.execute(update(StockOrder).where(StockOrder.user_id == user_id, StockOrder.status == "waiting", StockOrder.expires_ms <= now)
                      .values(status="expired", done_ms=now))
            if kind in ON_ORDER:
                s.execute(update(StockOrder).where(StockOrder.user_id == user_id, StockOrder.kind == kind,
                                                   StockOrder.orig_order_id == orig_order_id, StockOrder.status == "waiting")
                          .values(status="canceled", code="replaced", done_ms=now))
            s.add(row)
            try:
                s.commit()
            except IntegrityError:  # 같은 주문의 취소가 보내는 중이거나 확인 필요로 남음(또는 구성원이 지워짐)
                if kind == "cancel":
                    raise StockError("cancel_pending", errors.MSG_CANCEL_PENDING) from None
                raise StockError("key_changed", errors.MSG_CHANGED) from None
            return self._order(row)

    def discard(self, user_id: int, order_id: int) -> Order:
        """기다리던 초안을 버린다. 이미 보냈거나 끝났으면 지금 상태만 돌린다."""
        with self._db.open() as s:
            self._own(s, user_id, order_id)
            s.execute(update(StockOrder).where(StockOrder.id == order_id, StockOrder.user_id == user_id, StockOrder.status == "waiting")
                      .values(status="canceled", code="discarded", done_ms=self._now()))
            s.commit()
            return self._order(self._own(s, user_id, order_id))

    # ---- 보기(DB를 바꾸지 않는다) ----

    def get(self, user_id: int, order_id: int) -> Order:
        with self._db.open() as s:
            return self._order(self._own(s, user_id, order_id))

    def recent(self, user_id: int, limit: int = 20, status: str | None = None) -> list[Order]:
        q = select(StockOrder).where(StockOrder.user_id == user_id)
        if status is not None:
            q = q.where(StockOrder.status == status)
        with self._db.open() as s:
            out = [self._order(r) for r in s.scalars(q.order_by(StockOrder.id.desc()).limit(max(1, min(limit, 100))))]
        return [o for o in out if status in (None, o.status)]

    def waiting(self, user_id: int) -> list[Order]:
        """확인을 기다리는 내 주문(휴대폰 주식 화면의 줄, 집주인 결정 UP-318 B). 초안은 사람에 묶여 PC에서 적은 것도 나온다."""
        with self._db.open() as s:
            return [self._order(r) for r in s.scalars(select(StockOrder).where(
                StockOrder.user_id == user_id, StockOrder.status == "waiting", StockOrder.expires_ms > self._now()).order_by(StockOrder.id.desc()))]

    def moved_to(self, user_id: int, order_id: int) -> Order | None:
        """시장가가 움직여 order_id를 대신한 새 초안. 없으면 None."""
        with self._db.open() as s:
            old = self._own(s, user_id, order_id)
            rows = s.scalars(select(StockOrder).where(StockOrder.user_id == user_id, StockOrder.id > order_id, StockOrder.symbol == old.symbol,
                                                      StockOrder.kind == old.kind).order_by(StockOrder.id))
            return next((self._order(r) for r in rows if as_dict(json.loads(r.view)).get("moved_from") == order_id), None)

    def _order(self, r: StockOrder) -> Order:
        view = as_dict(json.loads(r.view))
        what = view if r.kind == "cancel" else as_dict(json.loads(r.body))
        if r.kind == "modify":  # 방향·수량은 원주문(안 채워진 수량), 가격은 보낼 새 가격
            what = view | {"quantity": view.get("unfilled"), "price": what.get("price")}
        status = "expired" if r.status == "waiting" and r.expires_ms <= self._now() else r.status
        return Order(r.id, r.kind, status, r.digest, r.expires_ms, r.created_ms, r.sent_ms, r.symbol, view, approval_title(r), approval_text(r),
                     tuple(errors.ORDER_WARNINGS.get(w, w) for w in view.get("warnings") or ()), r.toss_order_id, r.code,
                     errors.order_message(status, r.code, r.http_status), as_dict(json.loads(r.detail)) if r.detail else {},
                     str(what.get("side") or ""), str(what.get("orderType") or ""), str(what.get("quantity") or ""), what.get("price"), r.orig_order_id)

    @staticmethod
    def _own(s: Session, user_id: int, order_id: int) -> StockOrder:
        row = s.scalar(select(StockOrder).where(StockOrder.id == order_id, StockOrder.user_id == user_id)
                       .execution_options(populate_existing=True))
        if row is None:
            raise StockError("no_order", errors.MSG_NO_ORDER)
        return row

    # ---- 확인과 발송 ----

    def confirm(self, session: Session, user_id: int, order_id: int, digest: str, proof: dict[str, Any], origin: Origin,
                approver: Approver | None = DENY_ALL, on_sending: Callable[[], None] | None = None) -> Order:
        """본인이 확인한 초안 하나를 토스에 한 번 보낸다. 둘째 확인부터는 아무것도 하지 않고 지금 상태만 돌린다.

        session은 이 안에서 되돌리고 커밋한다 — 부르는 쪽은 저장하지 않은 변경을 두지 않는다.
        시장가의 현재가가 2% 넘게 움직였으면 이 초안을 버리고 새 초안(다른 id, waiting)을 돌린다.
        on_sending은 sending으로 커밋한 뒤 보내기 직전에 한 번 부른다(화면 알림). 실패해도 보내기에 영향이 없고, 기다리지 않아야 한다.
        """
        row = self._own(session, user_id, order_id)
        if not _same(digest, order_digest(row)):
            raise StockError("changed", errors.MSG_ORDER_CHANGED)
        if row.status != "waiting" or row.expires_ms <= self._now():
            return self.get(user_id, order_id)
        kind, body, view, orig = row.kind, json.loads(row.body), json.loads(row.view), row.orig_order_id
        ver, seq = row.cred_ver, row.account_seq
        try:
            self._approve(session, row, proof, origin, approver)
        finally:
            session.rollback()  # 첫 검사가 남긴 것을 버리고, 토스를 부르는 동안 거래를 열어 두지 않는다

        if self._stock.order_key(user_id) != (ver, seq):
            raise StockError("key_changed", errors.MSG_CHANGED)
        if kind in ON_ORDER:
            self._open_order(user_id, orig)
        elif (again := self._recheck(user_id, order_id, kind, body, view)) is not None:
            return again

        try:
            sendable = self._take(session, user_id, order_id, digest, ver)
            if sendable:
                row = self._own(session, user_id, order_id)
                if not _same(digest, order_digest(row)):  # 확인하는 사이 얼린 칸이 바뀜
                    raise StockError("changed", errors.MSG_ORDER_CHANGED)
                content, client_order_id = row.body, row.client_order_id  # 방금 digest를 맞댄 글자 그대로 보낸다
                approver_id = self._approve(session, row, proof, origin, approver)
                marked = session.execute(update(StockOrder).where(StockOrder.id == order_id, StockOrder.status == "sending")
                                         .values(approver_id=approver_id).execution_options(synchronize_session=False)).rowcount
                if marked != 1:
                    raise ApprovalError("failed")
                session.commit()
        except OperationalError:  # DB가 잠김 — 되돌리면 waiting으로 남는다
            session.rollback()
            raise StockError("busy", errors.MSG_BUSY) from None
        except BaseException:
            session.rollback()
            raise
        if not sendable:
            session.rollback()
            return self._why_not(user_id, order_id)

        if on_sending is not None:
            try:
                on_sending()
            except Exception as e:
                log.warning("stock order: 보내기 시작을 알리지 못함 %s", type(e).__name__)
        # 여기서부터 한 번 보내고 끝이다. 어떤 결과든 다시 보내지 않는다
        try:
            sent = self._stock.send_once(user_id, ver, seq, content, client_order_id, orig, modify=kind == "modify")
        except Exception as e:
            log.error("stock order: 보내다 멈춤 %s", type(e).__name__)
            sent = Sent("unknown", "no_answer")
        self._record(order_id, sent)
        session.expire_all()
        return self.get(user_id, order_id)

    def _approve(self, session: Session, row: StockOrder, proof: dict[str, Any], origin: Origin, approver: Approver | None) -> int:
        if not isinstance(origin, Origin) or origin.user_id != row.user_id or not origin.device_id:
            raise ApprovalError("origin")
        if origin.rc_on:
            raise ApprovalError("remote_control")
        try:
            key_id = (DENY_ALL if approver is None else approver).check(session, row, proof, origin)
        except StockError:
            raise
        except Exception as e:  # 예외 글에 서명이 섞일 수 있어 종류만 남긴다
            log.error("stock order: 본인 확인 검사기 오류 %s", type(e).__name__)
            raise ApprovalError("failed") from None
        if isinstance(key_id, bool) or not isinstance(key_id, int) or key_id <= 0:
            raise ApprovalError("failed")
        return key_id

    def _recheck(self, user_id: int, order_id: int, kind: str, body: dict, view: dict) -> Order | None:
        """보내기 직전 검산. 문제가 있으면 StockError(초안은 waiting으로 남음). 시장가가 움직였으면 새 초안을 돌린다."""
        asked = checks.parse(kind, body["symbol"], body["quantity"], body["orderType"], body.get("price"))
        now = checks.check(self._stock, user_id, asked, self._now())
        if now.currency != view["currency"]:
            raise StockError("currency", errors.MSG_CURRENCY)
        if now.last is not None:
            was = dec(view.get("last"))
            if was is None or abs(now.last - was) > was * PRICE_MOVE:
                with self._db.open() as s:
                    mine = s.execute(update(StockOrder).where(StockOrder.id == order_id, StockOrder.user_id == user_id, StockOrder.status == "waiting")
                                     .values(status="canceled", code="price_moved", done_ms=self._now())).rowcount
                    s.commit()
                if mine != 1:  # 다른 확인이 먼저 처리했다
                    return self.get(user_id, order_id)
                # 적은 곳은 물려받는다(지문을 댄 휴대폰이 아니다). 앞 번호만 아는 화면(PC)이 moved_from으로 이것을 찾는다
                return self.draft(user_id, kind, body["symbol"], body["quantity"], body["orderType"], made_on=view.get("made_on"), moved_from=order_id)
        if now.krw >= checks.HIGH_VALUE_KRW and body.get("confirmHighValueOrder") is not True:
            raise StockError("high_value", errors.MSG_HIGH_VALUE)
        return None

    def _take(self, session: Session, user_id: int, order_id: int, digest: str, ver: int) -> bool:
        """waiting → sending을 한 문장으로. 바뀐 행이 정확히 1일 때만 보낼 수 있다."""
        other, now = aliased(StockOrder), self._now()
        # 같은 종목·같은 방향의 결과를 모르는 동안은 새로 보내지 않는다(취소는 부분 유일 인덱스가 하나로 지킨다)
        blocked = exists().where(StockOrder.kind != "cancel", other.user_id == StockOrder.user_id, other.kind == StockOrder.kind,
                                 other.symbol == StockOrder.symbol, other.status.in_(_PENDING))
        result = session.execute(
            update(StockOrder)
            .where(StockOrder.id == order_id, StockOrder.user_id == user_id, StockOrder.status == "waiting", StockOrder.digest == digest,
                   StockOrder.expires_ms > now, StockOrder.cred_ver == ver,
                   exists().where(StockCredential.user_id == user_id, StockCredential.ver == StockOrder.cred_ver,
                                  StockCredential.account_seq == StockOrder.account_seq),
                   exists().where(User.id == user_id, User.status != UserStatus.DISABLED), ~blocked)
            .values(status="sending", sent_ms=now).execution_options(synchronize_session=False))
        return result.rowcount == 1

    def _why_not(self, user_id: int, order_id: int) -> Order:
        order = self.get(user_id, order_id)
        if order.status != "waiting":
            return order  # 다른 확인이 먼저 보냈거나 만료·취소됨 — 지금 상태만 보여 준다
        self._stock.order_key(user_id)
        with self._db.open() as s:
            row = self._own(s, user_id, order_id)
            ver = s.scalar(select(StockCredential.ver).where(StockCredential.user_id == user_id))
            if ver != row.cred_ver:
                raise StockError("key_changed", errors.MSG_CHANGED)
        raise StockError("pending", errors.MSG_PENDING)

    def _record(self, order_id: int, sent: Sent) -> None:
        values = {"status": sent.outcome, "code": sent.code[:60] if sent.code else None, "http_status": sent.status,
                  "toss_order_id": sent.order_id, "done_ms": self._now(), "detail": json.dumps(sent.detail) if sent.detail else None}
        for left in (2, 1, 0):  # 결과 적기만 되풀이한다(보내기는 아님). 끝내 못 적으면 sending으로 남고 다음 시작 때 unknown이 된다
            try:
                with self._db.open() as s:
                    s.execute(update(StockOrder).where(StockOrder.id == order_id, StockOrder.status == "sending").values(**values))
                    s.commit()
                return
            except Exception as e:
                if not left:
                    log.error("stock order: 결과를 적지 못함 %s", type(e).__name__)

    # ---- 확인 필요(unknown) 풀기 — 자동 대조는 없다 ----

    def candidates(self, user_id: int, order_id: int) -> list[dict[str, Any]]:
        """확인 필요 주문과 같은 종목·방향·방식·수량·가격이고 보낸 때 앞뒤에 들어온 토스 주문들. 취소는 원주문의 지금 모습 하나."""
        with self._db.open() as s:
            row = self._own(s, user_id, order_id)
            if row.status != "unknown":
                raise StockError("not_unknown", errors.MSG_NOT_UNKNOWN)
            used = set(s.scalars(select(StockOrder.toss_order_id).where(StockOrder.user_id == user_id, StockOrder.toss_order_id.is_not(None))))
        if self._stock.order_key(user_id) != (row.cred_ver, row.account_seq):
            raise StockError("key_changed", errors.MSG_CHANGED)
        if row.kind in ON_ORDER:
            return [self._stock.order(user_id, row.orig_order_id)]
        body, at = json.loads(row.body), datetime.fromtimestamp((row.sent_ms or row.created_ms) / 1000, UTC)
        since, until = ((at + d).astimezone(checks.KST).date() for d in (-_BEFORE, _AFTER))
        found: dict[str, dict[str, Any]] = {}
        for status in ("OPEN", "CLOSED"):
            page = self._stock.orders(user_id, status, body["symbol"], since, until, limit=100)
            for o in page["orders"]:
                if isinstance(o.get("orderId"), str) and o["orderId"] not in used and _alike(o, body, at):
                    found[o["orderId"]] = o
        return list(found.values())

    def resolve(self, user_id: int, order_id: int, toss_order_id: str | None = None) -> Order:
        """본인이 푼다. 후보 하나를 고르면 accepted, 고르지 않으면("토스 앱에서 확인했어요") closed. 취소는 고르지 않고 푼다."""
        if toss_order_id is None:
            values: dict[str, Any] = {"status": "closed", "done_ms": self._now()}
        else:
            found = self.candidates(user_id, order_id)
            if self.get(user_id, order_id).kind in ON_ORDER or toss_order_id not in {o.get("orderId") for o in found}:
                raise StockError("not_candidate", errors.MSG_NOT_CANDIDATE)
            values = {"status": "accepted", "toss_order_id": toss_order_id, "done_ms": self._now()}
        other = aliased(StockOrder)
        with self._db.open() as s:
            self._own(s, user_id, order_id)
            where = [StockOrder.id == order_id, StockOrder.user_id == user_id, StockOrder.status == "unknown"]
            if toss_order_id is not None:  # 같은 토스 주문을 두 줄에 잇지 않는다
                where.append(~exists().where(other.user_id == user_id, other.toss_order_id == toss_order_id))
            changed = s.execute(update(StockOrder).where(*where).values(**values).execution_options(synchronize_session=False)).rowcount
            s.commit()
            if changed != 1:
                raise StockError("not_unknown", errors.MSG_NOT_UNKNOWN)
            return self._order(self._own(s, user_id, order_id))

    # ---- 키 교체·삭제·구성원 ----

    def hold(self, session: Session, user_id: int, accept_unknown: bool) -> None:
        """키 교체·삭제·구성원 삭제 앞에 같은 거래에서 부른다. 기다리던 초안을 취소하고, 보내는 중이면 막는다.

        먼저 UPDATE로 쓰기 잠금을 잡으므로 확인과 겹쳐도 한쪽만 된다. 커밋은 부르는 쪽이 한다.
        """
        self._cancel_waiting(session, user_id)
        left = set(session.scalars(select(StockOrder.status).where(StockOrder.user_id == user_id, StockOrder.status.in_(_PENDING))))
        if "sending" in left:
            raise StockError("order_sending", errors.MSG_SENDING)
        if "unknown" in left and not accept_unknown:
            raise StockError("order_unknown", errors.MSG_UNKNOWN_LEFT)

    def drop_waiting(self, user_id: int) -> None:
        with self._db.open() as s:
            self._cancel_waiting(s, user_id)
            s.commit()

    def _cancel_waiting(self, s: Session, user_id: int) -> None:
        s.execute(update(StockOrder).where(StockOrder.user_id == user_id, StockOrder.status == "waiting")
                  .values(status="canceled", code="withdrawn", done_ms=self._now()).execution_options(synchronize_session=False))

    def recover(self) -> int:
        """서버가 켜질 때 한 번: 보내다 꺼진 주문은 나갔는지 모른다 → unknown. 다시 보내지 않는다."""
        with self._db.open() as s:
            n = s.execute(update(StockOrder).where(StockOrder.status == "sending").values(status="unknown", code="restart", done_ms=self._now())).rowcount
            s.commit()
        if n:
            log.warning("stock order: 보내다 꺼진 주문 %s건을 확인 필요로 바꿈", n)
        return n


def _made(made_on: Any) -> dict[str, str]:
    return {"made_on": made_on} if made_on in MADE_ON else {}


def _same(a: Any, b: str) -> bool:
    return isinstance(a, str) and hmac.compare_digest(a.encode(), b.encode())


def _alike(o: dict[str, Any], body: dict[str, Any], at: datetime) -> bool:
    if (o.get("symbol"), o.get("side"), o.get("orderType")) != (body["symbol"], body["side"], body["orderType"]):
        return False
    if dec(o.get("quantity")) != dec(body["quantity"]) or ("price" in body and dec(o.get("price")) != dec(body["price"])):
        return False
    try:
        ordered = datetime.fromisoformat(str(o.get("orderedAt")))
        return at - _BEFORE <= ordered <= at + _AFTER
    except (ValueError, TypeError):
        return True  # 시각을 못 읽으면 보여 주고 본인이 고른다
