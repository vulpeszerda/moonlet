"""생일·기념일 화면(집주인 지시 LEADER-1344, 결정 UP-397, 화면 UX-424 안 A1~A3, 명세 DV-13627 2·3절).

- people: 앱 바 [노바][⋮] · '다가오는 날 (60일 안)' · '사람 N명'. 넣기·고치기·지우기는 노바에게 말로(폼·떠 있는 버튼 없음).
- people/item?id=<날 번호>: 사람 카드(알림을 누르면 바로 여기) — 날짜 카드 · 메시지 초안 [복사][다시 쓰기] · 선물 후보 · 아는 것.
  날이 없는 사람은 people/item?p=<사람 번호>(아는 것만).
모든 읽기는 지금 사용자 목록만(people/store.py, UP-397 ②). 바탕은 bg_grouped(앱 전체 회색 바탕 + 흰 카드).
360dp에서 부제·설명 글은 줄 제한 없이 카드 안에서 줄바꿈된다(고정 폭·한 줄 강제를 쓰지 않는다).
"""

from datetime import timedelta
from urllib.parse import quote

from ...nova_packs import NOVA, PEOPLE_LABEL, people_target
from ...people import dates as dt
from ...people import gifts as people_gifts
from ...people import store
from ..compat import GLYPH_RENDERER, NEW_MARK_RENDERER
from ..nodes import (back, badge, button, call, card, copy, count, empty_state, icon, icon_button, icon_item, list_item,
                     navigate, open_url, row, screen, section, sheet, text, toast)
from ..registry import UiContext, UiError, ui_action, ui_screen

MENU = "people"
ITEM = "people/item"
SHOP = "https://search.shopping.naver.com/search/all?query="
TOPICS = [MENU]


def _today():
    return dt.today_kst()


def _nova(target: str) -> dict:
    return navigate("chat/new", scope=NOVA, target=target)


def _nova_button(ctx: UiContext, target: str) -> list[dict]:
    """앱 바 [노바](DS 노바 버튼 — 브리핑 news._nova_button과 같은 꼴). 메뉴가 켜진 사람 누구나(가족은 자기 목록 대화), 노바 문양을 그리는 앱만."""
    if ctx.client_version < GLYPH_RENDERER:
        return []
    return [icon_button("chat", _nova(target), description="노바에게 묻기", glyph="nova")]


def _d_chip(ctx: UiContext, days: int) -> dict:
    """D-칩: 14일 안 = 채운 accent 칩(count 글자, 렌더러 36), 그 밖 = 옅은 칩(badge accent_soft). DS에 있는 변형만."""
    label = dt.d_label(days)
    if days <= store.SOON and ctx.client_version >= NEW_MARK_RENDERER:
        return count(days, tone="accent", label=label)
    return badge(label, color="accent_soft")


def _occ_sub(o: store.Occ) -> str:
    parts = [dt.md(o.when)]
    if o.row.calendar == dt.LUNAR:
        parts.append(dt.lunar_short(o.row.month, o.row.day, o.row.leap))
    if o.made:
        parts.append(f"선물 후보 {len(o.rem.gifts)}")
    elif o.person.relation:
        parts.append(o.person.relation)
    return " · ".join(parts)


def _occ_title(o: store.Occ) -> str:
    n = dt.nth(o.row.kind, o.row.label, o.row.year, o.year) if o.row.kind == dt.ANNIVERSARY else None
    return f"{o.title} ({n})" if n else o.title


def _person_title(p) -> str:
    """이름과 관계가 같으면('아버지' · '아버지') 이름만, 다르면 '이름 · 관계'(#1039)."""
    return f"{p.name} · {p.relation}" if p.relation and p.relation != p.name else p.name


def _person_sub(p, rows) -> str:
    parts = [store.date_text(r) for r in rows]
    parts += [x for x in (p.likes, store.budget_text(p.budget_won)) if x]
    return " · ".join(parts) or "날이 아직 없어요"


def _menu_sheet(ctx: UiContext, n_tones: int) -> dict:
    target = people_target(ctx.user.id)
    return sheet(PEOPLE_LABEL, card(
        icon_item("노바로 넣기·고치기", "chat", "사람·날짜·취향·예산을 말로 알려 주세요", _nova(target), more=True),
        icon_item(f"말투 예시 {n_tones}개 · 노바로 바꾸기", "edit", "보낸 메시지를 노바에 붙여 넣으면 초안 말투를 맞춰요", _nova(target), more=True),
        padding="none",
    ))


@ui_screen(MENU)
def people_list(ctx: UiContext) -> dict:
    s, uid, today = ctx.session, ctx.user.id, _today()
    plist = store.people(s, uid)
    actions = [*_nova_button(ctx, people_target(uid)), icon_button("more_vert", _menu_sheet(ctx, len(store.tones(s, uid))), description="메뉴")]
    if not plist:
        return screen(PEOPLE_LABEL, empty_state(
            "cake", "아직 챙길 사람이 없어요\n노바에게 말로 알려 주면 정리해 넣어요\n예) \"아버지 생신은 음력 11월 20일이야\"",
            button=button("노바에게 말하기", _nova(people_target(uid)))), actions=actions, topics=TOPICS, bg="bg_grouped")
    occs = store.occurrences(s, uid, today)
    soon = [o for o in occs if o.days <= store.WITHIN]
    by = store.rows_by_person(s, uid)
    nearest = {}
    for o in occs:
        nearest.setdefault(o.person.id, o)
    # bg_grouped 화면의 목록은 card(padding="none")(DS — list_group은 흰 바탕 화면용, #1039).
    upcoming = [section(f"다가오는 날 ({store.WITHIN}일 안)"), card(*[list_item(
        _occ_title(o), supporting=_occ_sub(o),
        leading=icon("cake" if o.row.kind == dt.BIRTHDAY else "favorite", color="accent"),
        trailing=_d_chip(ctx, o.days), action=navigate(ITEM, id=o.row.id)) for o in soon], padding="none")] if soon else [
        text(f"{store.WITHIN}일 안에 다가오는 날이 없어요", style="body_medium", color="text_muted")]
    rows = [list_item(_person_title(p), supporting=_person_sub(p, by.get(p.id, [])),
                      action=navigate(ITEM, id=nearest[p.id].row.id) if p.id in nearest else navigate(ITEM, p=p.id)) for p in plist]
    return screen(PEOPLE_LABEL, *upcoming, section(f"사람 {len(plist)}명"), card(*rows, padding="none"),
                  actions=actions, topics=TOPICS, bg="bg_grouped")


def _int_param(ctx: UiContext, key: str) -> int | None:
    raw = ctx.params.get(key) or ctx.args.get(key)
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None


def _target(ctx: UiContext):
    """화면 params의 날(id) 또는 사람(p) → (사람, 그날 Occ 또는 None). 남의 것이면 '없어요'."""
    s, uid = ctx.session, ctx.user.id
    if (date_id := _int_param(ctx, "id")) is not None:
        o = store.occ_of_date(s, uid, date_id, _today())
        if o is None:
            raise UiError("없는 날이에요")
        return o.person, o
    if (pid := _int_param(ctx, "p")) is not None and (p := store.person(s, uid, pid)) is not None:
        return p, None
    raise UiError("없는 사람이에요")


def _date_card(o: store.Occ) -> dict:
    r = o.row
    second = [store.date_long(r)] if r.calendar == dt.LUNAR else []
    if n := dt.nth(r.kind, r.label, r.year, o.year):
        second.append(n)
    nxt = o.following() if r.calendar == dt.LUNAR else None
    return card(
        text(f"{dt.md(o.when)} · {dt.d_label(o.days)}", style="title_large"),
        second and text(" · ".join(second), style="body_medium"),
        nxt and text(f"내년엔 {dt.ymd(nxt)}", style="body_small", color="text_muted"),
        variant="tinted", spacing="xs",
    )


def _made_sections(ctx: UiContext, o: store.Occ, n_tones: int) -> list:
    tone = (f"말투: 보낸 메시지 {n_tones}개 기준" if n_tones
            else "말투 예시 없음 — 노바에 보낸 메시지를 붙여 넣으면 맞춰 써요")
    budget = store.budget_text(o.person.budget_won)
    gifts = [list_item(g["kind"], supporting=f"{g['price_range']} · {g['why']}", trailing=icon("open_in_new", color="text_muted"),
                       action=open_url(SHOP + quote(g["kind"]))) for g in o.rem.gifts]
    return [
        section("메시지 초안"),
        card(text(o.rem.draft, style="body_large"), text(tone, style="body_small", color="text_muted"),
             row(button("복사", copy(o.rem.draft, "초안을 복사했어요"), variant="tonal", icon="content_copy"),
                 button("다시 쓰기", call("redraft"), variant="text"), spacing="sm", wrap=True), spacing="sm"),
        section(f"선물 후보 · 예산 {budget}" if budget else "선물 후보"),
        card(*gifts, padding="none"),
    ]


def _not_made(o: store.Occ) -> list:
    if o.days > store.SOON:
        when = o.when - timedelta(days=store.SOON)
        line = f"2주 전({when.month}월 {when.day}일)에 선물 후보와 초안을 만들어요"
    else:
        line = "아직 선물 후보와 초안이 없어요"
    return [card(text(line, style="body_medium", color="text_muted"), button("지금 만들기", call("make"), variant="text"), spacing="xs")]


def _about(p, rows) -> list:
    lines = [text(f"{store.date_text(r).split(' ', 1)[0]} {store.date_long(r)}" + (f" ({r.year}년)" if r.year else ""), style="body_medium")
             for r in rows]
    for label, v in (("좋아하는 것", p.likes), ("예산", store.budget_text(p.budget_won)), ("메모", p.memo)):
        if v:
            lines.append(text(f"{label}: {v}", style="body_medium"))
    return [section(f"{p.name}에 대해 아는 것"),
            card(*lines, text("고치려면 노바에게 말해 주세요", style="body_small", color="text_muted"), spacing="xs")]


@ui_screen(ITEM)
def people_item(ctx: UiContext) -> dict:
    p, o = _target(ctx)
    rows = store.rows_by_person(ctx.session, ctx.user.id).get(p.id, [])
    nova = people_target(ctx.user.id, p.id)
    more = sheet(p.name, card(
        icon_item("노바로 고치기", "chat", "날짜·취향·예산·메모를 말로 바꿔요", _nova(nova), more=True),
        icon_item("이 사람 지우기", "delete", "날짜·메모·선물 후보도 함께 지워져요",
                  call("delete", confirm=f"‘{p.name}’를 지울까요? 날짜·메모·선물 후보가 함께 지워져요."), color="danger"),
        padding="none"))
    body = []
    if o is not None:
        body.append(_date_card(o))
        body += _made_sections(ctx, o, len(store.tones(ctx.session, ctx.user.id))) if o.made else _not_made(o)
    body += _about(p, rows)
    return screen(o.title if o else p.name, *body, actions=[*_nova_button(ctx, nova), icon_button("more_vert", more, description="메뉴")],
                  topics=TOPICS, bg="bg_grouped")


def _make(ctx: UiContext, draft_only: bool) -> None:
    p, o = _target(ctx)
    if o is None:
        raise UiError("날이 없는 사람이에요 — 노바에게 날을 알려 주세요")
    try:
        people_gifts.make(ctx.session, ctx.user.id, o, getattr(ctx.app.state, "people_ask", None), draft_only=draft_only)
    except people_gifts.GiftError:
        ctx.session.rollback()
        raise UiError("지금은 AI가 답하지 않아요. 잠시 뒤 다시 눌러 주세요") from None
    ctx.invalidate(MENU, "home")


@ui_action(ITEM, "make")
def make_now(ctx: UiContext):
    """[지금 만들기] — 선물 후보 3개 + 초안, AI 한 번."""
    _make(ctx, draft_only=False)


@ui_action(ITEM, "redraft")
def redraft(ctx: UiContext):
    """[다시 쓰기] — 초안만 새로, AI 한 번(선물 후보는 그대로)."""
    _make(ctx, draft_only=True)


@ui_action(ITEM, "delete")
def delete(ctx: UiContext):
    p, _ = _target(ctx)
    store.delete_person(ctx.session, ctx.user.id, p.id)
    ctx.invalidate(MENU, "home")
    return [back(), toast(f"‘{p.name}’를 지웠어요")]
