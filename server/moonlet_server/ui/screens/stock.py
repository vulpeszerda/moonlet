"""주식 화면의 동작 — 지금은 주문용 휴대폰 등록·시험·해제와 주문의 지문 확인뿐이다(AR-57 7절, 집주인 지시 LEADER-1081).

메뉴(catalog)에 stock이 없어 어떤 주소로도 닿지 않는다(404). 화면과 메뉴는 다음 PR이 켠다.
명령 stock_key는 여기서만 만들고 액션 결과로만 내려간다. 앱은 지문을 받은 뒤 그 명령의 next 액션을 args = carry + {"ok"} 또는 {"error"}로 부른다.
"""

from __future__ import annotations

import functools
import logging
from typing import Any

from ...stock import ApprovalError, Origin, StockError
from ...stock import errors as stock_errors
from ...stock.approvers import KEY_LOST, Once, app_error
from ..compat import STOCK_KEY_RENDERER
from ..nodes import Command, navigate, reload
from ..registry import UiContext, UiError, ui_action

log = logging.getLogger(__name__)

DEVICE = "stock/device"
CONFIRM = "stock/confirm"

# 지문 창의 제목과 글. 글은 해시로 서명에 들어간다 — 등록 글은 앱과 함께 쓰는 고정 예시(stock-approval-v1.json)와 같다
ENROLL_TITLE, ENROLL_TEXT = "이 휴대폰 등록", "주문용 휴대폰으로 등록해요"
TEST_TITLE, TEST_TEXT = "지문 시험", "주문은 보내지 않아요"


def _origin(ctx: UiContext) -> Origin:
    return Origin(ctx.user.id, ctx.device_platform or "", ctx.device_id or "", ctx.app.state.hub)


def blocked(ctx: UiContext) -> str | None:
    """이 기기에서 등록·주문 확인을 할 수 없는 까닭(errors.APPROVAL_MESSAGES의 코드). 할 수 있으면 None."""
    if ctx.device_platform != "android" or not ctx.device_id:
        return "platform"
    if ctx.client_version < STOCK_KEY_RENDERER:
        return "update"
    return "remote_control" if _origin(ctx).rc_on else None


def device_state(ctx: UiContext) -> str:
    """화면이 주문 자리에 무엇을 그릴지: blocked()의 코드 · not_enrolled(이 휴대폰 미등록) · ready."""
    if code := blocked(ctx):
        return code
    return "ready" if any(p.here for p in ctx.app.state.stock.phones.phones(ctx.user.id, ctx.device_id)) else "not_enrolled"


def _guarded(fn):
    """막힌 기기를 거절하고, 주식 오류를 사람에게 보일 한 줄로 바꾼다."""

    @functools.wraps(fn)
    def run(ctx: UiContext):
        try:
            if code := blocked(ctx):
                raise ApprovalError(code)
            return fn(ctx)
        except StockError as e:
            if isinstance(e, ApprovalError):
                log.info("stock approval refused action=%s code=%s", fn.__name__, e.code)
            raise UiError(e.message) from None

    return run


def _answer(ctx: UiContext) -> dict[str, Any]:
    """앱이 보낸 {"ok"}. {"error"}면 그 이유로 거절하고, 열쇠가 무효라는 이유면 이 기기의 등록을 지운다."""
    ok = ctx.arg("ok")
    if isinstance(ok, dict):
        return ok
    code = app_error(ctx.arg("error"))
    if code in KEY_LOST:
        ctx.app.state.stock.phones.key_lost(ctx.user.id, ctx.device_id)
    raise ApprovalError(code)


def _sign(purpose: str, ref: str, digest: str, expires_ms: int, key_id: int, title: str, text: str, next_: str, carry: dict[str, Any]) -> Command:
    return {"type": "stock_key", "op": "sign", "purpose": purpose, "ref": ref, "digest": digest, "expires_ms": expires_ms, "key_id": key_id,
            "title": title, "text": text, "next": next_, "carry": carry}


# ---- 주문용 휴대폰 ----


@ui_action(DEVICE, "enroll_begin")
@_guarded
def enroll_begin(ctx: UiContext) -> list[Command]:
    once: Once = ctx.app.state.stock.phones.enroll_begin(ctx.user.id, ctx.device_id)
    return [{"type": "stock_key", "op": "enroll", "nonce": once.nonce, "expires_ms": once.expires_ms,
             "title": ENROLL_TITLE, "text": ENROLL_TEXT, "next": "enroll_finish", "carry": {}}]


@ui_action(DEVICE, "enroll_finish")
@_guarded
def enroll_finish(ctx: UiContext) -> list[Command]:
    user_id, device_id, messenger = ctx.user.id, ctx.device_id, ctx.app.state.messenger
    phone = ctx.app.state.stock.phones.enroll_finish(user_id, device_id, _answer(ctx), ENROLL_TEXT, ctx.app.state.google_verifier.claims)

    async def tell_my_other_devices() -> None:
        try:
            messenger.send(user_id, "주문용 휴대폰이 등록됐어요", f"{phone.label} · 내가 한 것이 아니면 바로 해제해 주세요", kind="stock",
                           exclude_device=device_id, link={"menu": "stock", "route": DEVICE, "params": "{}"})
        except Exception:
            log.exception("stock approver: 등록 알림을 보내지 못함")

    ctx.after.append(tell_my_other_devices)
    return [reload()]


@ui_action(DEVICE, "test_begin")
@_guarded
def test_begin(ctx: UiContext) -> list[Command]:
    once: Once = ctx.app.state.stock.phones.test_begin(ctx.user.id, ctx.device_id)
    return [_sign("test", once.nonce, "-", once.expires_ms, once.key_id, TEST_TITLE, TEST_TEXT, "test_finish", {})]


@ui_action(DEVICE, "test_finish")
@_guarded
def test_finish(ctx: UiContext) -> list[Command]:
    ctx.app.state.stock.phones.test_finish(ctx.user.id, ctx.device_id, _answer(ctx), TEST_TEXT)
    return [reload()]


@ui_action(DEVICE, "release")
def release(ctx: UiContext) -> list[Command]:
    """해제는 어느 기기에서나 지문 없이 된다 — 휴대폰을 잃어버렸을 때 PC에서 푼다."""
    ctx.app.state.stock.phones.release(ctx.user.id, ctx.int_arg("id"))
    return [reload()]


# ---- 주문 확인 ----


@ui_action(CONFIRM, "approve_begin")
@_guarded
def approve_begin(ctx: UiContext) -> list[Command]:
    """서명할 값을 준다. 토스는 부르지 않는다."""
    stock, order_id = ctx.app.state.stock, ctx.int_arg("id")
    order = stock.orders_desk.get(ctx.user.id, order_id)
    if order.digest != ctx.arg("digest"):
        raise StockError("changed", stock_errors.MSG_ORDER_CHANGED)
    if order.status == "expired":
        raise ApprovalError("expired")
    if order.status != "waiting":
        return [reload()]  # 이미 보냈거나 끝났다 — 지금 상태를 보인다
    key_id = stock.phones.key_id(ctx.user.id, ctx.device_id)
    return [_sign("cancel" if order.kind == "cancel" else "order", str(order.id), order.digest, order.expires_ms, key_id,
                  order.title, order.text, "approve_send", {"id": order.id, "digest": order.digest})]


@ui_action(CONFIRM, "approve_send")
@_guarded
def approve_send(ctx: UiContext) -> list[Command]:
    """지문 서명과 함께 확인 → 한 번 발송. 시장가가 움직여 새 초안이 생겼으면 그 확인 화면으로."""
    stock, order_id = ctx.app.state.stock, ctx.int_arg("id")
    order = stock.orders_desk.confirm(ctx.session, ctx.user.id, order_id, ctx.arg("digest"), _answer(ctx), _origin(ctx),
                                      stock.phones.approver)
    return [reload()] if order.id == order_id else [navigate(CONFIRM, id=order.id)]
