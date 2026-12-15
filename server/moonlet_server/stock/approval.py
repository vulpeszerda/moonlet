"""주문의 본인 확인 자리(AR-57 14절)와 휴대폰이 서명하는 글. 지문 서명을 보는 검사기(KeyApprover)는 approvers.py에 있다.

통과시키는 설정·스위치는 없다. 검사기를 넘기지 않은 확인은 늘 거절된다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy.orm import Session

from ..rc import state_enabled
from .calc import dec
from .errors import APPROVAL_MESSAGES, MSG_APPROVAL, StockError
from .models import StockOrder

if TYPE_CHECKING:
    from ..realtime import ConnectionHub


class ApprovalError(StockError):
    def __init__(self, code: str):
        super().__init__(code, APPROVAL_MESSAGES.get(code, MSG_APPROVAL))


@dataclass(frozen=True)
class Origin:
    """확인을 누른 자리. user_id는 로그인한 사람, device_id·platform은 앱이 보낸 값(꾸밀 수 있어 서명을 대신하지 못한다)."""

    user_id: int
    platform: str
    device_id: str
    hub: ConnectionHub = field(repr=False)

    @property
    def rc_on(self) -> bool:
        """지금 이 기기의 원격 조종이 켜져 있나 — 볼 때마다 다시 본다."""
        c = self.hub.get(self.device_id)
        return c is not None and c.user_id == self.user_id and state_enabled(c.rc_state)


class Approver(Protocol):
    """본인 확인 검사기. 한 번의 확인에 두 번 불린다: 토스를 부르기 전(쓴 것은 버려진다), 그리고 sending으로 바꾼 뒤 커밋 앞(같은 거래).

    돌려주는 것은 확인에 쓴 열쇠 번호(양의 정수), 실패면 ApprovalError. 네트워크를 쓰지 않고 session을 커밋·되돌리기 하지 않는다.
    """

    def check(self, session: Session, order: StockOrder, proof: dict[str, Any], origin: Origin) -> int: ...


class DenyAll:
    def check(self, session: Session, order: StockOrder, proof: dict[str, Any], origin: Origin) -> int:
        raise ApprovalError("not_configured")


DENY_ALL = DenyAll()


def order_digest(order: StockOrder) -> str:
    """얼린 칸만으로 다시 계산한다(저장된 digest 칸은 보지 않는다)."""
    frozen = {
        "v": "moonlet-stock-order/v1", "kind": order.kind, "user": order.user_id, "account": order.account_seq,
        "cred_ver": order.cred_ver, "client_order_id": order.client_order_id, "orig_order_id": order.orig_order_id,
        "body": order.body, "view": order.view, "nonce": order.nonce, "expires_ms": order.expires_ms,
    }
    text = json.dumps(frozen, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def signed_message(purpose: str, user_id: int, key_id: int | None, ref: str, digest: str | None, expires_ms: int, text: str) -> bytes:
    """휴대폰이 서명하는 글(AR-57 2절, 앱 ApprovalRequest.message와 같다 — 고정 예시 stock-approval-v1.json).

    purpose: order | cancel | test | enroll. 등록은 열쇠 번호가 아직 없고, 시험·등록은 digest가 없다.
    """
    lines = ("moonlet-stock/v1", purpose, str(user_id), "-" if key_id is None else str(key_id), ref, digest or "-", str(expires_ms),
             hashlib.sha256(text.encode()).hexdigest())
    return "\n".join(lines).encode()


def order_purpose(order: StockOrder) -> str:
    return "cancel" if order.kind == "cancel" else "order"


def plain(d: Decimal) -> str:
    """지수 표기 없는 글자. 소수점 뒤 남는 0은 뗀다."""
    s = format(d, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def _money(value: Any, currency: str) -> str:
    d = dec(value)
    if d is None:
        return "?"
    if currency == "USD":
        return f"${d:,.2f}" if d == d.quantize(Decimal("0.01")) else f"${d:,f}"
    return f"{d:,f}원" if currency == "KRW" else f"{d:,f} {currency}"


_SIDE = {"BUY": "매수", "SELL": "매도"}
_CURRENCY = {"KRW": "원화", "USD": "달러"}


def approval_title(order: StockOrder) -> str:
    """지문 창의 제목. 서명에는 들어가지 않는다."""
    return {"buy": "매수 주문 확인", "sell": "매도 주문 확인", "modify": "가격 정정 확인"}.get(order.kind, "주문 취소 확인")


def approval_text(order: StockOrder) -> str:
    """지문 창에 보일 두 줄(LEADER-1084). 얼린 행만으로 만든다 — 같은 행이면 늘 같은 글(시각·환율을 조회하지 않는다).

    방향·수량·가격은 보일 값(view)이 아니라 실제로 보낼 본문에서 꺼낸다. 취소는 본문이 비어 원주문의 얼린 값을 쓴다.
    """
    view = json.loads(order.view)
    if order.kind == "modify":  # 가격 정정(LEADER-1354): 새 가격은 보낼 본문에서, 방향·수량은 원주문의 얼린 값에서
        body = json.loads(order.body)
        currency = view["currency"]
        count = f"{dec(view['unfilled']) or 0:,f}주"
        return (f"{view['name']} {_SIDE.get(view['side'], view['side'])} 가격 정정\n"
                f"{_money(view.get('price'), currency)} → {_money(body.get('price'), currency)} · {count}")
    cancel = order.kind == "cancel"
    what = view if cancel else json.loads(order.body)
    currency, side = view["currency"], _SIDE.get(what["side"], what["side"])
    price = {"LIMIT": f"지정가 {_money(what.get('price'), currency)}", "MARKET": "시장가"}.get(what["orderType"], what["orderType"])
    count = f"{dec(view['unfilled'] if cancel else what['quantity']) or 0:,f}주"
    if cancel:
        return f"{view['name']} {side} {count} 취소\n{price}"
    amount = f"{_money(view['amount'], currency)}({_CURRENCY.get(currency, currency)})"
    last = f"주문 금액 {amount}" if what["orderType"] == "LIMIT" else f"예상 금액 약 {amount}"
    return f"{side} {view['name']} {count} · {price}\n{last}"
