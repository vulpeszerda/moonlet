"""가격 알림 화면(집주인 지시 LEADER-1354 8번, 설계 UX-430 #3 · 결정 UP-402 안 C — 주식 ⋮ 메뉴 '가격 알림'). 전부 SDUI.

  stock/alerts        걸어 둔 알림 목록(줄마다 켜기/끄기 스위치). 앱 바 [＋] → 종목 찾기(pick=alert) → 알림 만들기
  stock/alerts/edit   알림 만들기(symbol) · 고치기(id) — 종류 칩 3개 · 값 칸 하나 · [알림 저장] · (고치기) [알림 지우기]

- 알림만이다 — 주문·자동 매도는 없다(UP-352). 저장은 지문 없이(돈이 오가지 않는다).
- 데이터·확인은 stock/alerts.py(노바 draft_alert·list_alerts와 같은 함수), 울리면 만든 사람 기기에만 푸시(stock/alert_watch.py).
- 바로 울릴 값(목표가 ≤ 지금 · 손절가 ≥ 지금)은 안내 한 줄로 알리고 막지 않는다.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from ...stock import StockError
from ...stock.alerts import KINDS, Alert, parse_value
from ...stock.calc import dec, previous_close
from ..nodes import Node, back, button, call, card, chips, empty_state, icon_button, list_item, navigate, screen, switch, text, text_field, toast
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import stock as s
from . import stock_text as t

TITLE = "가격 알림"
EDIT = "stock/alerts/edit"
PICK = "alert"  # 종목 찾기 params pick — 고르면 종목 화면 대신 알림 만들기로
_FORMS = s._Memo()  # (사람, 종목 또는 "#id") → {"kind", "value"}


def _title(a: Alert) -> str:
    if a.kind == "day_move":
        return f"{a.name} 하루 ±{format(a.value.normalize(), 'f')}%"
    return f"{a.name} {t.money(a.value, a.currency)} {'이상' if a.kind == 'above' else '이하'}"


def _today_rate(last: Decimal | None, was: Decimal | None) -> Decimal | None:
    return (last - was) / was if last is not None and was else None


def _supporting(a: Alert, last: Decimal | None, was: Decimal | None, at: datetime | None, now: datetime) -> str:
    """목록 둘째 줄. at은 시세 시각(못 받았으면 None) — 쉬는 날에는 지난 거래일이라 그 날짜를 적는다(issue #1235)."""
    fired = " · 울려서 꺼졌어요" if not a.enabled and a.fired_ms else ""
    if a.kind == "day_move":
        rate = t.percent(_today_rate(last, was))
        if not rate:
            return f"오늘 {t.NOT_GOT}{fired}"
        return f"{t.date_word(at, now)} {rate}{fired}" if at else f"{rate}{fired}"
    below = a.kind == "below"
    line = f"{'손절가 · ' if below else ''}지금 {t.number(last, a.currency)}"
    if last is None or (below and fired):  # 값을 모르면 넘었는지도 모른다 · 꺼진 손절가 줄은 두 줄을 넘지 않게 더 붙이지 않는다(#1205)
        return line + fired
    if last > a.value if below else last < a.value:
        return f"{line} · {t.percent(abs(a.value - last) / last).lstrip('+')} 남음{fired}"
    return f"{line} · {'아래예요' if below else '넘었어요'}{fired}"


@ui_screen(s.ALERTS)
@s._with_key(TITLE)
def alerts_screen(ctx: UiContext) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    alerts = stock.alerts.list(me)
    actions = [icon_button("add", navigate(s.FIND, pick=PICK), description="알림 추가")]
    if not alerts:
        return screen(TITLE, empty_state("notifications", "걸어 둔 알림이 없어요. ＋로 만들거나 노바에게 말해 보세요."),
                      bg=s.BG, actions=actions, topics=[s.ALERTS])
    symbols = sorted({a.symbol for a in alerts})
    moves = sorted({a.symbol for a in alerts if a.kind == "day_move"})
    got = s._grab(price=lambda: stock.prices(me, symbols), **{f"c_{x}": (lambda x=x: stock.daily_candles(me, x, 5)) for x in moves})
    prices = {p.get("symbol"): p for p in s._ok(got["price"], [])}
    now = s._now(ctx)
    rows = []
    for a in alerts:
        p = prices.get(a.symbol) or {}
        last = dec(p.get("lastPrice"))
        at = t.at_text(p.get("timestamp"))
        was = previous_close(s._ok(got.get(f"c_{a.symbol}"), []), s._trade_date(at or now, a.currency)) if a.kind == "day_move" else None
        rows.append(list_item(_title(a), supporting=_supporting(a, last, was, at, now), action=navigate(EDIT, id=a.id),
                              trailing=switch(f"on_{a.id}", a.enabled, action=call("toggle", id=a.id))))
    body: list[Node | None] = [card(*rows, padding="none", spacing="none"),
                               s._muted("알림만 와요. 손절가 알림도 자동으로 팔지 않아요.", "body_small")]
    return screen(TITLE, *body, bg=s.BG, actions=actions, topics=[s.ALERTS])


@ui_action(s.ALERTS, "toggle")
@s._plain
def toggle(ctx: UiContext):
    alert_id = ctx.int_arg("id")
    s._stock(ctx).alerts.switch(ctx.user.id, alert_id, ctx.form.get(f"on_{alert_id}") is True)
    return None


# ---- 만들기·고치기 ------------------------------------------------------------------


def _target(ctx: UiContext) -> tuple[Alert | None, str]:
    """고칠 알림(id)과 종목. 새 알림이면 (None, symbol)."""
    if ctx.params.get("id") not in (None, ""):
        try:
            a = s._stock(ctx).alerts.get(ctx.user.id, int(ctx.params["id"]))
        except (TypeError, ValueError):
            raise UiError("잘못된 요청입니다") from None
        return a, a.symbol
    symbol = str(ctx.params.get("symbol") or "")
    if not symbol:
        raise UiError("잘못된 요청입니다")
    return None, symbol


def _form(ctx: UiContext, a: Alert | None, symbol: str) -> dict[str, str]:
    """받은 폼 또는 든 마지막 입력. 고치기는 적던 화면(s.DRAFT)에서만 든 값을 쓴다 — 새로 열면 저장된 값(LEADER-1562)."""
    key = (ctx.user.id, f"#{a.id}" if a else symbol)
    kept = _FORMS.get(key) if a is None or ctx.params.get(s.DRAFT) else None
    kept = kept or ({"kind": a.kind, "value": format(a.value.normalize(), "f")} if a else {"kind": "above", "value": ""})
    if ctx.form:
        if a:
            ctx.params[s.DRAFT] = "1"
        kind = ctx.form.get("kind")
        kept = {"kind": kind if kind in KINDS else kept["kind"], "value": s._clean_number(ctx.form.get("value", kept["value"]))}
        _FORMS.put(key, kept)
    return kept


def _soon(kind: str, value: str, last: Decimal | None, currency: str) -> str | None:
    """바로 울릴 값이면 안내 한 줄."""
    try:
        v = parse_value(kind, value, currency)
    except StockError:
        return None
    if last is None or kind == "day_move":
        return None
    if kind == "above" and v <= last:
        return "목표가가 지금 가격보다 낮아요 — 저장하면 다음 확인 때 바로 울려요."
    if kind == "below" and v >= last:
        return "손절가가 지금 가격보다 높아요 — 저장하면 다음 확인 때 바로 울려요."
    return None


def _edit(ctx: UiContext, error: str | None = None) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    a, symbol = _target(ctx)
    st = _form(ctx, a, symbol)
    got = s._grab(info=lambda: stock.stocks(me, [symbol]), price=lambda: stock.prices(me, [symbol]))
    info = next((x for x in s._ok(got["info"], []) if x.get("symbol") == symbol), {})
    cur = a.currency if a else str(info.get("currency") or "")
    name = a.name if a else str(info.get("name") or symbol)
    last = dec(next((p for p in s._ok(got["price"], []) if p.get("symbol") == symbol), {}).get("lastPrice"))
    unit = "%" if st["kind"] == "day_move" else "달러" if cur == "USD" else "원"
    label = {"above": "목표가", "below": "손절가", "day_move": "하루 등락률(±)"}[st["kind"]]
    body: list[Node | None] = [
        card(text(name, style="title_medium", font_weight="bold"), s._muted(f"{symbol} · 지금 {t.money(last, cur)}")),
        chips("kind", list(KINDS.items()), st["kind"], action=call("preview"), style="segmented"),
        text_field("value", label=f"{label} ({unit})", value=st["value"], keyboard="number"),
        s._muted(f"지금 {t.money(last, cur)}" if st["kind"] != "day_move" else "오늘 이만큼 오르거나 내리면 하루 한 번 알려요", "body_small"),
        s._warn(_soon(st["kind"], st["value"], last, cur)),
        s._stop(error),
        button("알림 저장", call("save"), width="fill"),
        s._muted("손절가 알림은 알림만 와요. 자동으로 팔지 않아요." if st["kind"] == "below" else None, "body_small") if st["kind"] == "below" else None,
    ]
    if a:
        body.append(button("알림 지우기", call("delete", confirm="이 알림을 지울까요?", confirm_label="지우기"), variant="danger", width="fill"))
    return screen("알림 고치기" if a else "알림 만들기", *body, bg=s.BG, max_width=s.FORM_WIDTH)


@ui_screen(EDIT)
@s._with_key("알림 만들기")
def edit_screen(ctx: UiContext) -> dict:
    return _edit(ctx)


@ui_action(EDIT, "preview")
@s._plain
def preview(ctx: UiContext) -> dict:
    return _edit(ctx)


@ui_action(EDIT, "save")
@s._plain
def save(ctx: UiContext):
    stock, me = s._stock(ctx), ctx.user.id
    a, symbol = _target(ctx)
    st = _form(ctx, a, symbol)
    try:
        saved = stock.alerts.change(me, a.id, st["kind"], st["value"]) if a else stock.alerts.make(me, symbol, st["kind"], st["value"])
    except StockError as e:
        ctx.form = {}
        return _edit(ctx, e.message)
    _FORMS.drop((me, f"#{a.id}" if a else symbol))
    ctx.after.append(s._teller(ctx, s.ALERTS))  # 본인 기기만(ctx.invalidate는 메뉴 권한이 있는 모두에게 간다)
    done = "알림을 고쳤어요" if a else f"{saved.name} 알림을 걸었어요"
    # 새 알림은 종목 찾기 → 만들기로 왔다 — 두 화면을 닫고 목록으로
    return [toast(done), back()] if a else [toast(done), back(), back()]


@ui_action(EDIT, "delete")
@s._plain
def delete(ctx: UiContext):
    a, _ = _target(ctx)
    if a is None:
        raise UiError("잘못된 요청입니다")
    s._stock(ctx).alerts.delete(ctx.user.id, a.id)
    ctx.after.append(s._teller(ctx, s.ALERTS))
    return [toast("알림을 지웠어요"), back()]
