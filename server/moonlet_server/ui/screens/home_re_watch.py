"""우리 집 부동산 4단계 — 관심 단지와 주간 브리핑 화면(DV-16926, 화면 UX-462 시안 2절 '관심 단지'·'주간 브리핑'). 전부 SDUI.

  home_re의 '관심 단지' 칸   '내 부동산' 아래. 단지마다 줄(이름 / "12/15 브리핑 · 총비용 21.4억") + [＋ 관심 단지 더하기].
                            단지가 없어도 칸과 더하기 줄은 그린다(기능을 찾게).
  home_re/watch             단지 넣기·고치기 — [저장하고 브리핑 만들기]면 이번 주 브리핑을 뒤에서 바로 만든다.
  home_re/brief             단지 하나의 브리핑(id, 고른 주 week — 없으면 최근 주): 매수 총비용 카드 · (실거래) · 뉴스 · 지난 브리핑.
                            앱 바 ⋮에 단지 고치기·지우기(지우기는 본문에 두지 않는다 — 위험 동작).
실거래 칸은 브리핑에 실거래 줄(deals)이 있을 때만 그린다 — 실거래가 API를 붙이기 전에는 그리지 않는다.
"""

from __future__ import annotations

from ...home_re import store
from ...home_re import watch as wl
from ..nodes import (
    back, button, call, card, empty_state, icon, icon_button, icon_item, list_item, navigate, open_url, screen, section, sheet, switch,
    text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import calc as calc_ui

MENU = "home_re"
WATCH = "home_re/watch"
BRIEF = "home_re/brief"
TOPICS = [MENU]


def _chev() -> dict:
    return icon("chevron_right", color="text_muted")


def nodes(ctx: UiContext) -> list:
    """첫 화면 '관심 단지' 칸(home_re.py가 '내 부동산' 아래에 넣는다)."""
    s, uid = ctx.session, ctx.user.id
    rows = [list_item(w.name, supporting=wl.line_sub(wl.latest(s, w)), trailing=_chev(), action=navigate(BRIEF, id=w.id))
            for w in wl.watches(s, uid)]
    rows.append(list_item("＋ 관심 단지 더하기", action=navigate(WATCH)))
    return [section("관심 단지"), card(*rows, padding="none")]


def _watch_param(ctx: UiContext):
    raw = ctx.params.get("id") or ctx.args.get("id")
    if raw in (None, ""):
        return None
    w = wl.watch(ctx.session, ctx.user.id, raw)
    if w is None:
        raise UiError("없는 관심 단지예요")
    return w


def _s(v) -> str:
    return "" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


# ---- 넣기·고치기 ----


@ui_screen(WATCH)
def watch_screen(ctx: UiContext) -> dict:
    w = _watch_param(ctx)
    return screen("관심 단지", card(
        text_field("name", label="단지 이름", value=w.name if w else "", placeholder="예: 잠실 ○○"),
        text_field("region", label="지역 (시·군·구)", value=w.region if w else "", placeholder="예: 서울 송파구"),
        text_field("area", label="전용면적 (㎡)", value=_s(w and w.area), placeholder="예: 84", keyboard="number"),
        text_field("price", label="생각하는 매수가 (만원)", value=_s(w and w.price), placeholder="예: 205000", keyboard="number"),
        switch("con_area", w.con_area if w else False, label="조정대상지역"),
        text("매주 월요일 아침 이 단지의 뉴스 요약과 매수 총비용(취득세·중개보수)을 브리핑으로 만들어요", style="body_small",
             color="text_muted"),
        button("저장하고 브리핑 만들기", call("save", id=w.id if w else ""), width="fill"),
        spacing="sm",
    ), topics=TOPICS, bg="bg_grouped")


@ui_action(WATCH, "save")
def save(ctx: UiContext):
    s, uid, f = ctx.session, ctx.user.id, ctx.form or {}
    args = {k: f.get(k) for k in ("name", "region", "area", "price", "con_area")}
    if (raw := ctx.args.get("id")) not in (None, ""):
        args["id"] = raw
    try:
        w = wl.save_watch(s, uid, args)
    except store.HomeError as e:
        s.rollback()
        raise UiError(str(e)) from None
    s.commit()
    ctx.invalidate(MENU)
    weekly = getattr(getattr(ctx.app, "state", None), "home_weekly", None)
    if weekly is None:
        return [back(), toast("저장했어요. 브리핑은 월요일 아침에 만들어요")]
    wid = w.id
    ctx.after.append(lambda: weekly.kick(uid, wid))
    return [back(), toast("저장했어요. 이번 주 브리핑을 만들고 있어요")]


@ui_action(BRIEF, "delete")
def delete(ctx: UiContext):
    s, uid = ctx.session, ctx.user.id
    try:
        name = wl.delete_watch(s, uid, ctx.args.get("id"))
    except store.HomeError as e:
        s.rollback()
        raise UiError(str(e)) from None
    s.commit()
    ctx.invalidate(MENU)
    return [back(), toast(f"‘{name}’를 지웠어요")]


# ---- 브리핑 ----


def _cost_card(b) -> list:
    c = b.cost or {}
    body = [text(wl.week_label(b.week), style="body_small", color="text_muted"),
            text(wl.total_text(c), style="title_large", font_weight="bold"),
            text(wl.breakdown(c) if c else "-", style="body_medium")]  # 360dp에서 넘치면 글이 두 줄로 내려간다
    if c.get("error"):
        body.append(text(c["error"], style="body_small", color="text_muted"))
    body.append(text("등기·법무사 비용 등 기타 비용은 빠져 있어요", style="body_small", color="text_muted"))
    return [card(*body, spacing="xs"), calc_ui.source()]


def _deals(b) -> list:
    if b.deals is None:
        return []
    if not b.deals:
        return [section("실거래"), card(text("이번 주 실거래가 없어요", style="body_medium", color="text_muted"))]
    rows = [list_item(f"{d['date']} · {d['floor']}층", trailing=text(store.won_text(d["price"]), style="body_large")) for d in b.deals]
    return [section("실거래"), card(*rows, padding="none")]


def _news(b) -> list:
    n = b.news or {}
    body: list = [text(line, style="body_medium") for line in n.get("lines") or []]
    if not body:
        body = [text(n.get("error") or wl.NO_NEWS, style="body_medium", color="text_muted")]
    body += [list_item(x["title"], trailing=icon("open_in_new", color="text_muted"), action=open_url(x["url"])) for x in n.get("links") or []]
    return [section("뉴스"), card(*body, spacing="xs")]


def _past(w, all_briefs, shown) -> list:
    rest = [x for x in all_briefs if x.id != shown.id]
    if not rest:
        return []
    rows = [list_item(wl.week_label(x.week), supporting=f"총비용 {wl.total_text(x.cost)}", trailing=_chev(),
                      action=navigate(BRIEF, id=w.id, week=x.week)) for x in rest]
    return [section("지난 브리핑"), card(*rows, padding="none")]


@ui_screen(BRIEF)
def brief_screen(ctx: UiContext) -> dict:
    w = _watch_param(ctx)
    if w is None:
        raise UiError("없는 관심 단지예요")
    actions = [icon_button("more_vert", sheet(w.name, card(
        icon_item("단지 고치기", "edit", "이름·매수가 등", navigate(WATCH, id=w.id)),
        icon_item("이 단지 지우기", "delete", "지난 브리핑도 함께 지워요",
                  call("delete", id=w.id, confirm=f"‘{w.name}’를 지울까요?"), color="danger"),
        padding="none")), description="메뉴")]
    all_briefs = wl.briefs(ctx.session, w)
    week = str(ctx.params.get("week") or "")
    b = next((x for x in all_briefs if x.week == week), None) or (all_briefs[0] if all_briefs else None)
    if b is None:
        return screen(w.name, empty_state("info", "아직 브리핑이 없어요. 매주 월요일 아침에 만들어요"),
                      actions=actions, topics=TOPICS, bg="bg_grouped")
    return screen(w.name, *_cost_card(b), *_deals(b), *_news(b), *_past(w, all_briefs, b),
                  actions=actions, topics=TOPICS, bg="bg_grouped")
