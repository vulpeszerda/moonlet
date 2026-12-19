"""보유 종목 일정 화면(집주인 지시 LEADER-1354 10번, 설계 UX-430 #4 · 결정 UP-403 모양 B + 알림 P — 주식 ⋮ 메뉴 '일정'). 전부 SDUI.

  stock/schedule   타임라인(집주인 지시 LEADER-1432, 설계 UX-460): 시작일부터 날짜 순으로 "12월 18일 (금)" 제목 + 그날 일정 줄 → 안내 한 줄.
                   시작 = params day(하루 전 알림이 연 날 — 지난 날이어도 그날부터) 또는 오늘 · 끝 = 시작 달 + 2달의 말일.
                   앱 바 ⋮ → "달력으로 보기"(view=calendar, 결정 LEADER-1433 안 나) · "하루 전 알림 끄기/켜기"
                   (사람별 설정 하나, stock/alert_watch.py가 20:00 KST에 본다).
  stock/schedule   view=calendar — 예전 한 달 달력 화면(month_calendar, 렌더러 44) → 고른 날 → 그날 일정 줄 → 안내 한 줄.
                   params month("2026-12")·day("2026-12-18"). 앱 바 제목 "일정 달력".

- 일정 자료는 stock/schedule.py의 month_events(노바 schedule(month)·하루 전 알림과 같은 함수). 타임라인은 세 달을 부르고 보유 종목은 한 번만 받는다.
- 렌더러 44 미만 앱(달력 노드를 모름)의 달력 화면에는 달력 없이 그달 일정을 날짜별 목록으로 보낸다(달 이동 단추는 그대로). 타임라인은 모든 버전이 같다.
- 요일은 달력 계산(calendar.monthrange · date.weekday)이다 — 시안의 숫자를 옮겨 적지 않는다(DV-13960에서 하루씩 어긋난 것을 찾음).
"""

from __future__ import annotations

import calendar
from datetime import date

from ...stock import StockError
from ...stock import schedule as sch
from ...stock.alert_watch import remind_on, set_remind
from ..compat import CALENDAR_RENDERER
from ..nodes import Command, Node, button, call, card, icon_button, icon_item, list_item, month_calendar, navigate, row, screen, section, sheet
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import stock as s

TITLE = "일정"
CAL_TITLE = "일정 달력"
CALENDAR = "calendar"  # params view — ⋮ "달력으로 보기"가 여는 달력 화면
EMPTY = "앞으로 석 달 동안 일정이 없어요"
HINT = "날을 누르면 그날 일정이 아래에 나와요."
_VIEW = s._Memo()  # (사람,) → (해, 달, 고른 날)


def _today(ctx: UiContext) -> date:
    return s._now(ctx).date()


def _origin(ctx: UiContext) -> tuple:
    return str(ctx.params.get("day") or ""), str(ctx.params.get("month") or "")


def _keep(ctx: UiContext, y: int, m: int, d: date) -> None:
    """고른 달·날을 든다 — 이 화면을 연 params와 함께(앱은 화면 params를 그대로 두고 다시 부른다. 다른 params로 열면 그 params가 이긴다)."""
    _VIEW.put((ctx.user.id,), (y, m, d, _origin(ctx)))


def _first(today: date, y: int, m: int) -> date:
    return today if (y, m) == (today.year, today.month) else date(y, m, 1)


def _pick(ctx: UiContext) -> tuple[int, int, date]:
    """보일 달과 고른 날 — 같은 params로 연 화면에서 고른 것 → params(알림에서 열면 day) → 이번 달·오늘."""
    today = _today(ctx)
    kept = _VIEW.get((ctx.user.id,))
    if kept and kept[3] == _origin(ctx):
        return kept[0], kept[1], kept[2]
    y, m, d = today.year, today.month, today
    try:
        if day := ctx.params.get("day"):
            d = date.fromisoformat(str(day))
            y, m = sch.month_of(f"{d.year}-{d.month}", today)
        elif month := ctx.params.get("month"):
            y, m = sch.month_of(month, today)
            d = _first(today, y, m)
    except ValueError:
        y, m, d = today.year, today.month, today
    _keep(ctx, y, m, d)
    return y, m, d


def _calendar(ctx: UiContext) -> bool:
    return str(ctx.params.get("view") or "") == CALENDAR


def _menu(ctx: UiContext) -> list[Node]:
    on = remind_on(s._stock(ctx)._db, ctx.user.id)
    line = icon_item("하루 전 알림 끄기" if on else "하루 전 알림 켜기", "notifications", supporting="일정 전날 저녁 8시에 알려요",
                     action=call("remind", on=not on))
    lines = [line] if _calendar(ctx) else [icon_item("달력으로 보기", "calendar_month", action=navigate(s.SCHEDULE, view=CALENDAR)), line]
    return [icon_button("more_vert", sheet(TITLE, card(*lines, padding="none", spacing="none")), description="일정 메뉴")]


def _rows(events: list[sch.Event]) -> Node:
    if not events:
        return card(list_item("이날 일정이 없어요"), padding="none", spacing="none")
    return card(*[list_item(e.text, action=navigate(s.ITEM, symbol=e.symbol) if e.symbol else None, trailing=s._chevron() if e.symbol else None)
                  for e in events], padding="none", spacing="none")


def _nav(y: int, m: int, by: int, today: date) -> Command | None:
    ny, nm = sch.shift(y, m, by)
    try:
        sch.month_of(f"{ny}-{nm:02d}", today)
    except ValueError:
        return None
    return call("month", to=f"{ny}-{nm:02d}")


def _notes(month: sch.Month) -> list[Node | None]:
    out: list[Node | None] = []
    if month.failed:
        out.append(s._muted(f"{', '.join(month.failed[:3])}{' 등' if len(month.failed) > 3 else ''}의 실적·배당 일정을 지금 못 받았어요.", "body_small"))
    out += [s._muted(x, "body_small") for x in month.notes]
    if month.held_kr and not month.kr_dart:  # DART 키가 없을 때만(UP-351) — 받으면 국내 일정이 달력에 실린다(DV-14189)
        out.append(s._muted(sch.KR_NO_EARNINGS, "body_small"))
    return out


def _start(ctx: UiContext, today: date) -> date:
    """타임라인 시작일 — params day(알림이 연 날, 지난 날이어도 그날)가 앞뒤 1년 안이면 그날, 아니면 오늘."""
    try:
        if day := ctx.params.get("day"):
            d = date.fromisoformat(str(day))
            sch.month_of(f"{d.year}-{d.month}", today)
            return d
    except ValueError:
        pass
    return today


def _merged(months: list[sch.Month]) -> sch.Month:
    """세 달의 실패·안내를 한 번씩만(같은 종목 이름·같은 문구는 한 번)."""
    out = sch.Month(months[0].year, months[0].month)
    for x in months:
        out.failed += [n for n in x.failed if n not in out.failed]
        out.notes += [n for n in x.notes if n not in out.notes]
        out.held_kr = out.held_kr or x.held_kr
        out.kr_dart = out.kr_dart or x.kr_dart
    return out


def _timeline(ctx: UiContext) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    start = _start(ctx, _today(ctx))
    ey, em = sch.shift(start.year, start.month, 2)
    end = date(ey, em, calendar.monthrange(ey, em)[1])
    try:
        held = stock.holdings(me)["items"]
        months = [stock.schedule.month_events(me, *sch.shift(start.year, start.month, i), held=held) for i in range(3)]
    except StockError as e:
        return screen(TITLE, s._failed(ctx, e), bg=s.BG, actions=_menu(ctx))
    events = [e for x in months for e in x.events if start <= e.day <= end]
    body: list[Node | None] = []
    for d in sorted({e.day for e in events}):
        body += [section(sch.day_label(d)), _rows([e for e in events if e.day == d])]
    if not body:
        body.append(card(list_item(EMPTY), padding="none", spacing="none"))
    body.append(s._muted(f"오늘부터 {end.month}월 말까지(이번 달 + 두 달)의 일정이에요.", "body_small"))
    return screen(TITLE, *body, *_notes(_merged(months)), bg=s.BG, actions=_menu(ctx), topics=[s.SCHEDULE])


def _page(ctx: UiContext) -> dict:
    if not _calendar(ctx):
        return _timeline(ctx)
    stock, me = s._stock(ctx), ctx.user.id
    today = _today(ctx)
    y, m, picked = _pick(ctx)
    try:
        month = stock.schedule.month_events(me, y, m)
    except StockError as e:
        return screen(CAL_TITLE, s._failed(ctx, e), bg=s.BG, actions=_menu(ctx))
    prev, nxt = _nav(y, m, -1, today), _nav(y, m, 1, today)
    if ctx.client_version < CALENDAR_RENDERER:  # 달력 노드를 모르는 앱 — 날짜별 목록
        body: list[Node | None] = [row(button(f"‹ {sch.shift(y, m, -1)[1]}월", prev, variant="outlined", weight=1) if prev else None,
                                       button(f"{sch.shift(y, m, 1)[1]}월 ›", nxt, variant="outlined", weight=1) if nxt else None,
                                       spacing="sm", width="fill"),
                                   s._muted(f"{y}년 {m}월", "title_medium")]
        days = sorted({e.day for e in month.events})
        for d in days:
            body += [section(sch.day_label(d)), _rows(month.on(d))]
        if not days:
            body.append(card(list_item("이달 일정이 없어요"), padding="none", spacing="none"))
        return screen(CAL_TITLE, *body, *_notes(month), bg=s.BG, actions=_menu(ctx), topics=[s.SCHEDULE])
    marks: dict[str, list[str]] = {}
    for e in month.events:
        color = sch.KIND_COLOR[e.kind]
        if color not in (got := marks.setdefault(e.day.isoformat(), [])) and len(got) < 3:
            got.append(color)
    for v in marks.values():  # 점 순서는 범례 순서(실적 · 휴장 · 배당)
        v.sort(key=[sch.KIND_COLOR[k] for k, _ in sch.LEGEND].index)
    first_weekday, days = calendar.monthrange(y, m)  # 월요일 = 0
    cal = month_calendar("day", f"{y}-{m:02d}", (first_weekday + 1) % 7, days, selected=picked.isoformat() if picked.month == m else None,
                         today=today.isoformat(), marks=marks, red_days=[e.day.isoformat() for e in month.events if e.kind == "holiday"],
                         legend=[(sch.KIND_COLOR[k], label) for k, label in sch.LEGEND], on_select=call("day"), on_prev=prev, on_next=nxt)
    body = [card(cal), section(sch.day_label(picked)), _rows(month.on(picked)), s._muted(HINT, "body_small")]
    return screen(CAL_TITLE, *body, *_notes(month), bg=s.BG, actions=_menu(ctx), topics=[s.SCHEDULE])


@ui_screen(s.SCHEDULE)
@s._with_key(TITLE)
def schedule_screen(ctx: UiContext) -> dict:
    return _page(ctx)


@ui_action(s.SCHEDULE, "day")
@s._plain
def pick_day(ctx: UiContext) -> dict:
    try:
        d = date.fromisoformat(str(ctx.form.get("day") or ""))
        sch.month_of(f"{d.year}-{d.month}", _today(ctx))
    except ValueError:
        raise UiError("잘못된 날짜예요") from None
    _keep(ctx, d.year, d.month, d)
    return _page(ctx)


@ui_action(s.SCHEDULE, "month")
@s._plain
def pick_month(ctx: UiContext) -> dict:
    today = _today(ctx)
    try:
        y, m = sch.month_of(ctx.arg("to"), today)
    except ValueError as e:
        raise UiError(str(e)) from None
    _keep(ctx, y, m, _first(today, y, m))
    return _page(ctx)


@ui_action(s.SCHEDULE, "remind")
@s._plain
def remind(ctx: UiContext):
    set_remind(s._stock(ctx)._db, ctx.user.id, ctx.arg("on") is True)
    return None
