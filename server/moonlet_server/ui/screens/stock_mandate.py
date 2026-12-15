"""노바 전략 위임장 화면(집주인 지시 LEADER-1141, 명세 UX-334 2단계 — 화면 자리 UP-344 안 A). 전부 SDUI.

  (미국 종목 위임장 LEADER-1354 7번, UX-430 4절: 금액은 위임장 통화로 — 달러면 "$182.50", 서명 대기 본문에 미국 장 안내 한 줄)
  stock/mandate   위임장 하나(id) — 상태에 따라 같은 화면이 바뀐다: 서명 대기 · 진행 중 · 끝남(만료·철회·다 팖·버림)
  홈 stock        "확인을 기다리는 주문" 줄에 서명 대기 위임장(draft_rows) · 그 아래 "노바 위임" 칸(진행 중이 있을 때만, active_block)
  주문 내역       끝난 위임장 줄(ended_block — "끝난 위임장은 ⋮ › 주문 내역에 남아요")

- 화면 함수는 DB만 읽는다(토스를 부르지 않는다).
- 서명은 등록한 Android 휴대폰 지문으로만(명령 stock_key purpose "mandate" — 렌더러 42 이상 앱). PC·웹은 "휴대폰에서 지문을 대 주세요" 카드.
- 철회는 지문 없이 확인 창 한 번(돈이 나가지 않는 쪽). PC에서도 된다. 철회하면 그 위임장으로 낸 미체결 주문을 뒤에서 취소한다.
- 칩 색: 서명 대기 done(정보) · 진행 중 live(성공) · 끝남 idle(중립) — 상태 칩 tone에 info·success가 따로 없어 가장 가까운 것.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

from ...stock import StockError
from ...stock import errors as stock_errors
from ...stock.calc import dec
from ...stock.mandates import ENDS, SIDES, Mandate, MandateOrder
from ..compat import MANDATE_RENDERER
from ..nodes import FORM_WIDTH, Command, Node, back, button, call, card, list_item, navigate, reload, row, screen, section, sheet, status, text, toast
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import stock as s
from . import stock_text as t

ROUTE = "stock/mandate"
SIGN_TITLE = "노바 위임장 서명"
_TONE = {"draft": ("서명 대기", "done"), "active": ("진행 중", "live"), "ended": ("끝남", "idle")}
US_HOURS = "미국 장(한국 시각 밤 11:30~새벽 6시, 서머타임이면 한 시간 빨라요)에 30분마다 판단해요."  # 미국 위임장 서명 대기 안내(UX-430 4절)


# ---- 글 ----


def _side(m: Mandate) -> str:
    return "매도" if m.sides == "sell" else "매수·매도"


def headline(m: Mandate) -> str:
    """"가나전자 매도 최대 10주"."""
    return f"{m.name} {_side(m)} 최대 {m.max_quantity:,}주"


def _progress(m: Mandate) -> str:
    """"4/10주 팖"(매도만) · "6/10주"(매수·매도 — 한도에 든 수량)."""
    return f"{m.sold:,}/{m.max_quantity:,}주 팖" if m.sides == "sell" else f"매도 {m.sold:,}·매수 {m.bought:,}/{m.max_quantity:,}주"


def _date(ms: int) -> str:
    at = t.at_ms(ms)
    return f"{at.month}월 {at.day}일"


def _until(m: Mandate) -> str:
    return f"{_date(m.ends_ms)} {t.clock(t.at_ms(m.ends_ms))}까지"


def _price(m: Mandate) -> str:
    lo, hi, cur = m.price_min, m.price_max, m.currency
    if lo and hi:
        return f"주당 {t.money(lo, cur)} 이상 {t.money(hi, cur)} 이하"
    return f"주당 {t.money(lo, cur)} 이상" if lo else f"주당 {t.money(hi, cur)} 이하"


def _day(m: Mandate) -> str:
    return f"{m.day_count:,}건 · {t.money(m.day_amount, m.currency)}"


def _today(m: Mandate) -> str:
    return f"오늘 {m.today_count}/{m.day_count}건"


def _order_state(o: MandateOrder) -> str:
    got = int(dec(o.filled) or 0)
    if o.status == "accepted":
        if o.closed:
            return "체결" if got >= o.quantity else f"{got}주 체결 뒤 끝남" if got else "체결 안 됨"
        return f"일부 체결 {got}/{o.quantity}주" if got else "미체결"
    return {"sending": "보내는 중", "unknown": "확인 필요", "rejected": "거절됨", "closed": "확인함"}.get(o.status, "나가지 않음")


def _order_row(o: MandateOrder, now: datetime, currency: str = "KRW") -> Node:
    price = t.money(o.avg_price if o.avg_price and o.closed else o.price, currency)
    head = f"{'매도' if o.side == 'sell' else '매수'} {o.quantity:,}주 · {price} · {_order_state(o)}"
    when = t.when(t.at_ms(o.created_ms), now)
    return list_item(head, supporting=f"{when} · {o.reason}" if o.reason else when)


def _end_line(m: Mandate) -> str:
    at = _date(m.ended_ms or m.ends_ms)
    return {"done": f"{at} 다 팔아 끝남", "expired": f"{at} 기간이 끝남", "revoked": f"{at} 철회함",
            "discarded": f"{at} 버림", "lapsed": "24시간 안에 서명하지 않아 버려짐"}.get(m.end_reason or "", ENDS.get(m.end_reason or "", "끝남"))


def _avg(m: Mandate) -> str | None:
    return f"평균 {t.money(m.avg_sell, m.currency)}" if m.avg_sell is not None else None


# ---- 홈·주문 내역의 줄 ----


def draft_rows(ctx: UiContext) -> list[Node]:
    """홈 "확인을 기다리는 주문" 줄에 함께 넣을 서명 대기 위임장(한 줄씩). "노바 위임장"은 둘째 줄로 — 칩과 함께 첫 줄이 360dp에서 한 줄에 들게."""
    return [list_item(headline(m), supporting=f"노바 위임장 · {_date(m.ends_ms)}까지", trailing=row(status("서명 대기", "done"), s._chevron(),
                      spacing="xs", align="center"), action=navigate(ROUTE, id=m.id)) for m in s._stock(ctx).mandates.mine(ctx.user.id, ("draft",))]


def active_block(ctx: UiContext) -> list[Node]:
    """홈 "노바 위임" 칸(UX-335 자리 3번) — 진행 중 위임장이 있을 때만."""
    rows = [list_item(f"{m.name} {_side(m)} · {_progress(m)}", supporting=f"{_today(m)} · {_date(m.ends_ms)}까지", trailing=s._chevron(),
                      action=navigate(ROUTE, id=m.id)) for m in s._stock(ctx).mandates.mine(ctx.user.id, ("active",))]
    return [section("노바 위임"), card(*rows, padding="none", spacing="none")] if rows else []


def ended_block(ctx: UiContext) -> list[Node]:
    rows = [list_item(f"{headline(m)}", supporting=f"{_progress(m)} · {_end_line(m)}", trailing=s._chevron(), action=navigate(ROUTE, id=m.id))
            for m in s._stock(ctx).mandates.mine(ctx.user.id, ("ended",), limit=10) if m.end_reason not in ("discarded", "lapsed") or m.orders]
    return [section("끝난 노바 위임장"), card(*rows, padding="none", spacing="none")] if rows else []


# ---- 위임장 화면 ----


def _blocked(ctx: UiContext) -> str | None:
    if code := s.blocked(ctx):
        return code
    return "update" if ctx.client_version < MANDATE_RENDERER else None


def _head(m: Mandate, *lines: str | None) -> Node:
    label, tone = _TONE[m.status]
    title = headline(m) if m.status == "draft" else f"{m.name} {_progress(m)}"
    return card(status(label, tone), text(title, style="title_medium", font_weight="bold"), *[s._muted(x, "body_small") for x in lines if x], spacing="xs")


def _orders(m: Mandate, now: datetime, title: str) -> list[Node | None]:
    if not m.orders:
        return [section(title), s._muted("아직 낸 주문이 없어요.")]
    return [section(title), card(*[_order_row(o, now, m.currency) for o in reversed(m.orders)], padding="none", spacing="none")]


def _limits(m: Mandate) -> Node:
    """"노바가 할 수 있는 것" 카드: 왼쪽 이름·오른쪽 값. 사람 말은 길어서 이름 아래 줄에(이름이 두 줄로 꺾이지 않게)."""
    pairs = (("종목·수량", f"{m.name} · 합계 최대 {m.max_quantity:,}주"), ("방향", SIDES[m.sides]), ("가격", _price(m)), ("하루 최대", _day(m)),
             ("기간", _until(m)))
    rows = [list_item(name, trailing=text(v, style="body_large", font_weight="semibold", color="text", align="end")) for name, v in pairs]
    return card(*rows, list_item("사람 말", supporting=f"“{m.said}”"), padding="none", spacing="none")


def _draft_body(ctx: UiContext, m: Mandate) -> list[Node | None]:
    away, state = s._away(ctx), _blocked(ctx) if not s._away(ctx) else None
    if state is None and not away:
        state = "ready" if any(p.here for p in s._stock(ctx).phones.phones(ctx.user.id, ctx.device_id)) else "not_enrolled"
    note = s._notice(s._place(ctx))
    body: list[Node | None] = [
        _head(m, f"{t.made_on('nova')} · {t.clock(t.at_ms(m.created_ms))}"),
        section("노바가 할 수 있는 것"),
        _limits(m),
        s._muted("노바는 이 안에서만 주문하고, 위임장을 고치거나 넓히지 못해요.", "body_small"),
        s._muted("체결마다 알림이 오고, 언제든 이 화면에서 철회할 수 있어요.", "body_small"),
        s._muted(US_HOURS, "body_small") if m.currency == "USD" else None,
        *s._notice_card(note if note and note[0] != state else None, enroll=state != "not_enrolled"),
    ]
    sign_by = f"{_date(m.sign_by_ms)} {t.clock(t.at_ms(m.sign_by_ms))}"
    if away:
        body.append(s._tint("휴대폰에서 지문을 대 주세요", "Moonlet › 주식 › 확인을 기다리는 주문", f"{sign_by}까지 서명할 수 있어요. 그 뒤에는 버려져요.")
                    if s._has_phone(ctx) else s._no_phone_card())
    elif state == "not_enrolled":
        body.append(s._enroll_card(navigate(s.DEVICE)))
    elif state != "ready":
        body.append(s._tint(stock_errors.APPROVAL_MESSAGES[state]))
    else:
        body.append(button("지문으로 위임장 서명", call("sign_begin", id=m.id, digest=m.digest), width="fill"))
    body.append(button("버리기", call("end", id=m.id), variant="text", width="fill"))
    return body


def _active_body(ctx: UiContext, m: Mandate) -> list[Node | None]:
    now = s._now(ctx)
    money = f"{t.number(m.today_amount, m.currency)}/{t.money(m.day_amount, m.currency)}"
    signed = f"{_date(m.signed_ms)} 서명" if m.signed_ms else None
    return [
        _head(m, " · ".join(x for x in (_avg(m), _today(m), money) if x), " · ".join(x for x in (_until(m), signed) if x)),
        *_orders(m, now, "노바가 낸 주문"),
        s._muted(f"마지막 판단: {m.last_note}", "body_small") if m.last_note else None,
        section("한도"),
        card(s._muted(f"{SIDES[m.sides]} · {_price(m)}"), s._muted(f"하루 {_day(m)} · 합계 최대 {m.max_quantity:,}주"),
             list_item("서명한 글 보기", trailing=s._chevron(), action=sheet("서명한 글", card(text(m.text, style="body_medium")))), spacing="xs"),
        button("위임 철회", call("end", id=m.id, confirm="위임을 철회할까요? 노바가 새 주문을 내지 않고, 이미 낸 미체결 주문도 취소해요."),
               variant="danger", width="fill"),
        s._muted("철회하면 노바가 새 주문을 내지 않아요. 이미 낸 미체결 주문도 취소해요.", "body_small"),
    ]


def _ended_body(ctx: UiContext, m: Mandate) -> list[Node | None]:
    now = s._now(ctx)
    return [_head(m, " · ".join(x for x in (_avg(m), _end_line(m)) if x)), *_orders(m, now, f"노바가 낸 주문 {len(m.orders)}건"),
            card(list_item("서명한 글 보기", trailing=s._chevron(), action=sheet("서명한 글", card(text(m.text, style="body_medium")))),
                 padding="none", spacing="none") if m.signed_ms else None,
            s._muted("끝난 위임장은 홈에서 빠지고 ⋮ › 주문 내역에 남아요.", "body_small")]


@ui_screen(ROUTE)
def mandate_screen(ctx: UiContext) -> dict:
    """DB만 읽는다."""
    try:
        m = s._stock(ctx).mandates.get(ctx.user.id, s._int_param(ctx, "id"))
    except StockError as e:
        raise UiError(e.message) from None
    body = {"draft": _draft_body, "active": _active_body}.get(m.status, _ended_body)(ctx, m)
    refresh = {"refresh": 60} if m.status == "active" else {}
    return screen("노바 위임장", *body, topics=[s.HOME, ROUTE], bg=s.BG, max_width=FORM_WIDTH, **refresh)


@ui_action(ROUTE, "sign_begin")
@s._guarded(refuse=_blocked)
def sign_begin(ctx: UiContext) -> list[Command]:
    """서명할 값을 준다. 토스는 부르지 않는다."""
    m, key_id = s._stock(ctx).mandates.sign_begin(ctx.user.id, ctx.int_arg("id"), ctx.device_id)
    if m.digest != ctx.arg("digest"):
        raise StockError("changed", stock_errors.MSG_ORDER_CHANGED)
    return [s._sign("mandate", str(m.id), m.digest, m.sign_by_ms, key_id, SIGN_TITLE, m.text, "sign_finish", {"id": m.id, "digest": m.digest})]


@ui_action(ROUTE, "sign_finish")
@s._guarded(refuse=_blocked)
def sign_finish(ctx: UiContext) -> list[Command]:
    user_id, device_id, messenger = ctx.user.id, ctx.device_id, ctx.app.state.messenger
    m = s._stock(ctx).mandates.sign_finish(user_id, ctx.int_arg("id"), ctx.arg("digest"), s._answer(ctx), s._origin(ctx))

    async def tell_my_other_devices() -> None:
        try:  # 내가 한 게 아니면 다른 기기에서 바로 철회할 수 있게
            messenger.send(user_id, "노바 위임장에 서명했어요", f"{headline(m)} · {_until(m)}. 내가 한 게 아니면 눌러서 철회해 주세요.", kind="stock",
                           exclude_device=device_id, link={"menu": "stock", "route": ROUTE, "params": json.dumps({"id": m.id})})
        except Exception:
            s.log.exception("stock mandate: 서명 알림을 보내지 못함")

    ctx.after.append(tell_my_other_devices)
    s._tell(ctx)
    return [toast("서명했어요. 노바가 장중 30분마다 판단해요"), reload()]


@ui_action(ROUTE, "end")
@s._plain
def end(ctx: UiContext) -> list[Command]:
    """서명 대기면 버리고, 진행 중이면 철회한다(지문 없이 — 어느 기기에서나). 철회면 미체결 주문을 뒤에서 취소한다."""
    user_id = ctx.user.id
    m, open_orders = s._stock(ctx).mandates.end(user_id, ctx.int_arg("id"))
    runner = getattr(ctx.app.state, "mandate_runner", None)
    if open_orders and runner is not None:
        async def cancel() -> None:
            failed = await asyncio.to_thread(runner.cancel_open, user_id, m.id, open_orders)
            if failed and ctx.app.state.messenger:
                ctx.app.state.messenger.send(user_id, "노바 위임 미체결 취소를 못 했어요", f"{m.name} · {failed[0]} · 토스 앱에서 확인해 주세요", kind="stock",
                                             link={"menu": "stock", "route": ROUTE, "params": json.dumps({"id": m.id})})
            await s._teller(ctx, s.HOME)()

        ctx.after.append(cancel)
    s._tell(ctx)
    if m.end_reason == "discarded":
        return [toast("위임장을 버렸어요. 주문은 나가지 않았어요"), back()]
    if m.end_reason == "revoked":
        return [toast("철회했어요" + (f". 미체결 주문 {len(open_orders)}건을 취소해요" if open_orders else "")), reload()]
    return [reload()]
