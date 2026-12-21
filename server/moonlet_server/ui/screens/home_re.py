"""우리 집 부동산(집주인 지시 LEADER-1434·1435, 화면 UX-462 시안 2절, 메뉴 결정 LEADER-1436 B안) — 1단계. 전부 SDUI.

  home_re          첫 화면 — 앱 바 [노바] · '우리 집 세금' 카드(합계 · 양도세가 있으면 '해마다 / 팔 때' 나눔 줄(#1120) · 세금 줄 · 기준 날짜 줄) · 출처 · '내 부동산' · 계산기 41종 줄.
                   부동산이 없으면 빈 상태 + [＋ 부동산 더하기]가 맨 위.
  home_re/asset    부동산 하나 적기·고치기(id 없으면 새로) + 우리 집 조건. [저장하고 세금 다시 계산] → 바로 다시 계산해 들고 돌아간다.
  home_re/policies '바뀐 정책' 모두 보기(3단계 DV-16925 — 첫 화면에는 최근 3건만, 세금 카드와 내 부동산 사이).
  home_re/result   세금 줄을 누르면 — 계산기 결과 화면(calc.result_screen)을 그대로 부른다(계산 근거·표가 손 계산과 같다).
                   이 메뉴 경로라 '부동산 계산기' 권한이 없는 가족도 연다.
세금은 화면을 열 때 계산하지 않는다 — 대장을 고칠 때 home_re/store.recompute가 계산해 든 것을 그린다(API 한도를 계산기와 함께 쓴다).
2~4단계가 '바뀐 정책'(세금 카드와 내 부동산 사이)·'관심 단지'(내 부동산 아래)를 더한다. 바탕은 bg_grouped, 목록은 card(padding="none")(#1039).
"""

from __future__ import annotations

from datetime import timedelta

from ...calc_forms import FORMS
from ...home_re import policy, store
from ...people.dates import today_kst
from ..nodes import (
    back, button, call, card, chips, disclosure, empty_state, icon, icon_button, icon_item, list_item, navigate, open_url, screen, section,
    sheet, switch, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import calc as calc_ui
from . import home_re_watch

MENU = "home_re"
TITLE = "우리 집 부동산"
ASSET = "home_re/asset"
RESULT = "home_re/result"
POLICIES = "home_re/policies"
NOVA = "home_re"  # 노바 대상(nova_packs.HOME_RE) — 계산 도구 + 대장 도구
TOPICS = [MENU]
KST = timedelta(hours=9)


def _chev() -> dict:
    return icon("chevron_right", color="text_muted")


def _calc_line() -> dict:
    """맨 아래 '부동산 계산기 41종 ›'(LEADER-1436) — 계산기 메뉴로."""
    return card(list_item(f"부동산 계산기 {len(calc_ui.catalog())}종", trailing=_chev(), action=navigate("calc")), padding="none")


def _base_line(h, unreflected: bool = False) -> str:
    """기준 날짜 줄: '2026년 세법 · 개편안 반영 · 12/19 계산'. 계산 API 결과에는 세법 날짜 칸이 없어(UX-462 확인) 보유세 입력의
    기준연도(올해)·2026 개편안 선반영(켬)과 계산한 날(KST)을 이어 쓴다.
    세법 개정을 감지했는데 금액이 아직 그대로면 끝에 '· 세법 개정 감지 · 계산 반영 전'(3단계 DV-16925)."""
    at = h.computed_at + KST
    year = (h.taxes.get("calcs", {}).get("holding", {}).get("values") or {}).get("baseYear") or at.year
    return f"{year}년 세법 · 개편안 반영 · {at.month}/{at.day} 계산" + (" · 세법 개정 감지 · 계산 반영 전" if unreflected else "")


POLICY_SHOWN = 3  # '바뀐 정책'에 보이는 줄 수(더 있으면 '모두 보기 ›')


def _policy_row(p, c) -> dict:
    """기사 제목(한 줄) / 날짜 · '우리 집 −86만원'. 누르면 기사를 연다(원문은 두지 않는다)."""
    at = p.seen_at + KST
    sub = f"{at.month}/{at.day} · 우리 집 {policy.delta_text(c.before_won, c.after_won)}"
    return list_item(p.title, supporting=sub, action=open_url(p.url) if p.url else None, max_lines=1)


def _policies(s, uid: int) -> list:
    """'바뀐 정책' 칸(우리 집 세금과 내 부동산 사이). 우리 집 세금을 바꾼 개정이 없으면 그리지 않는다."""
    rows = policy.changed_rows(s, uid)
    if not rows:
        return []
    shown = [_policy_row(p, c) for p, c in rows[:POLICY_SHOWN]]
    if len(rows) > POLICY_SHOWN:
        shown.append(list_item("모두 보기", trailing=_chev(), action=navigate(POLICIES)))
    return [section("바뀐 정책"), card(*shown, padding="none")]


def _tax_won(won: int | None) -> str:
    """세금 카드의 금액 글(issue #1128): 1억 이상도 만원까지 '1억 2,500만원'(만원 자리가 0이면 '1억원').
    '1.2억'으로 줄이면 합계와 줄의 합이 어긋나 보여서다. 1억 아래·0원·만원 아래·None은 won_text와 같다."""
    if won is None:
        return store.won_text(won)
    man = round(won / 10_000)
    if man < 10_000:
        return store.won_text(won)
    eok, rest = divmod(man, 10_000)
    return f"{eok:,}억 {rest:,}만원" if rest else f"{eok:,}억원"


def _tax_row(ln: dict) -> dict:
    if ln["won"] is None:
        return list_item(ln["title"], supporting=ln.get("error") or "계산하지 못했어요",
                         trailing=text("다시 계산", style="body_large", color="accent"), action=call("recalc"))
    return list_item(ln["title"], supporting=ln["when"], trailing=text(_tax_won(ln["won"]), style="body_large", font_weight="semibold"),
                     action=navigate(RESULT, key=ln["calc"]))


def _shown_sum(lines: list[dict]) -> str:
    """세금 줄에 보이는 금액을 더한 글(issue #1124) — 원 합을 한 번에 반올림하면 줄 합과 1만원씩 어긋난다.
    줄마다 won_text처럼 만원으로 반올림해 더한다(만원 아래 줄은 그 줄 글처럼 원 그대로)."""
    total = 0
    for ln in lines:
        if ln["won"] is None:
            continue
        man = round(ln["won"] / 10_000)
        total += man * 10_000 if man else ln["won"]
    return _tax_won(total)


def _split_line(lines: list[dict]) -> str | None:
    """합계 아래 '해마다 1,200만원 + 팔 때 6,480만원(예상)'(issue #1120) — 양도세 줄이 있을 때만.
    계산 못 한 줄은 합에서 빼고, 그 쪽 금액 뒤에 '+'(합계의 '+ 계산 못 한 줄'과 같은 뜻)."""
    sell = [ln for ln in lines if ln["calc"].startswith("transfer")]
    if not sell:
        return None
    rest = [ln for ln in lines if not ln["calc"].startswith("transfer")]

    def part(ls: list[dict]) -> str:
        return _shown_sum(ls) + ("+" if any(ln["won"] is None for ln in ls) else "")

    return f"해마다 {part(rest)} + 팔 때 {part(sell)}(예상)"


def _taxes(h, unreflected: bool = False) -> list:
    t = h.taxes
    if not t:
        return [section("우리 집 세금"), card(text("아직 계산하지 않았어요", style="body_medium", color="text_muted"),
                                            button("지금 계산", call("recalc"), variant="text"), spacing="xs")]
    if t.get("complete", True):
        head = _shown_sum(t["lines"])
    elif all(ln["won"] is None for ln in t["lines"]):  # 한 줄도 못 했으면 '0원 + …'이 아니라 못 했다고만
        head = "계산하지 못했어요"
    else:
        head = f"{_shown_sum(t['lines'])} + 계산 못 한 줄"
    split = _split_line(t["lines"]) if head != "계산하지 못했어요" else None
    return [section("우리 집 세금"),
            card(text(head, style="title_large", font_weight="bold"),
                 *([text(split, style="body_small", color="text_muted")] if split else []),
                 *[_tax_row(ln) for ln in t["lines"]],
                 text(_base_line(h, unreflected), style="body_small", color="text_muted"), spacing="xs"),
            calc_ui.source()]


def _article_button(ctx: UiContext) -> list:
    """'우리 집 세금' 카드 아래 [노바에게 기사 붙이기](2단계 기사 해설, UX-462 → DV-16924) — 처음 보는 사람이 찾게, 보조 모양(tonal).
    앱 바 노바와 같은 대화(대상 home_re, people.py [노바에게 말하기]처럼 navigate chat/new). 앱 바 노바가 보이는 사람에게만(집주인 · 렌더러 34+).
    이 메뉴는 앱에 노바 앱 화면이 없어 SDUI 새 대화(cc.nova_new)로 열린다 — hint=article이면 입력창 안내가 '기사 링크를 붙여 주세요'."""
    if not calc_ui._nova_button(ctx, NOVA):
        return []
    return [button("노바에게 기사 붙이기", navigate("chat/new", scope=calc_ui.NOVA, target=NOVA, hint="article"), variant="tonal",
                   width="fill")]


def _asset_sub(a) -> str:
    return f"공시 {store.man_text(a.price)} · {store.USE_LABEL.get(a.use, a.use)}"


@ui_screen(MENU)
def home_re(ctx: UiContext) -> dict:
    s, uid = ctx.session, ctx.user.id
    rows = store.assets(s, uid)
    actions = calc_ui._nova_button(ctx, NOVA)
    watch = home_re_watch.nodes(ctx)  # 4단계 '관심 단지'(DV-16926) — 단지가 없어도 칸과 더하기 줄을 그린다
    if not rows:
        return screen(TITLE, empty_state("home", "내 부동산을 먼저 적어 주세요", button=button("＋ 부동산 더하기", navigate(ASSET))),
                      text("노바에게 말로 적어도 돼요", style="body_small", color="text_muted", align="center"),
                      *watch, _calc_line(), actions=actions, topics=TOPICS, bg="bg_grouped")
    h = store.household(s, uid)
    mine = [list_item(a.name, supporting=_asset_sub(a), trailing=_chev(), action=navigate(ASSET, id=a.id)) for a in rows]
    mine.append(list_item("＋ 부동산 더하기", action=navigate(ASSET)))
    return screen(TITLE, *_taxes(h, policy.unreflected(s, uid)), *_article_button(ctx), *_policies(s, uid), section("내 부동산"),
                  card(*mine, padding="none"), *watch, _calc_line(), actions=actions, topics=TOPICS, bg="bg_grouped")


@ui_screen(POLICIES)
def policies_screen(ctx: UiContext) -> dict:
    """'바뀐 정책' 모두 보기 — 우리 집 세금을 바꾼 개정 전부(최근 것부터)."""
    rows = policy.changed_rows(ctx.session, ctx.user.id)
    if not rows:
        return screen("바뀐 정책", empty_state("info", "우리 집 세금을 바꾼 정책이 아직 없어요"), topics=TOPICS, bg="bg_grouped")
    return screen("바뀐 정책", card(*[_policy_row(p, c) for p, c in rows], padding="none"), topics=TOPICS, bg="bg_grouped")


@ui_action(MENU, "recalc")
def recalc(ctx: UiContext):
    """[지금 계산]·[다시 계산] — 계산 한도·연결 실패로 못 한 줄을 다시."""
    store.recompute(ctx.session, ctx.user.id, today_kst())
    ctx.invalidate(MENU)


# ---- 부동산 하나 ----


def _asset_param(ctx: UiContext):
    raw = ctx.params.get("id") or ctx.args.get("id")
    if raw in (None, ""):
        return None
    try:
        a = store.asset(ctx.session, ctx.user.id, int(raw))
    except (TypeError, ValueError):
        a = None
    if a is None:
        raise UiError("없는 부동산이에요")
    return a


def _s(v) -> str:
    return "" if v is None else str(int(v) if isinstance(v, float) and v.is_integer() else v)


@ui_screen(ASSET)
def asset_screen(ctx: UiContext) -> dict:
    a = _asset_param(ctx)
    h = store.household(ctx.session, ctx.user.id)
    num = "number"
    fold = disclosure(
        "팔 계획 · 임대 · 지분율 · 대출",
        text_field("sell_date", label="팔 날짜", value=_s(a and a.sell_date), placeholder="예: 20270315", keyboard=num),
        text_field("sell_price", label="예상 매도가 (만원)", value=_s(a and a.sell_price), keyboard=num),
        text_field("buy_price", label="취득가 (만원)", value=_s(a and a.buy_price), keyboard=num,
                   placeholder="양도세 계산에 필요해요"),
        text_field("deposit", label="임대 보증금 (만원)", value=_s(a and a.deposit), keyboard=num),
        text_field("rent", label="임대 월세 (만원)", value=_s(a and a.rent), keyboard=num),
        text_field("share", label="지분율 (%)", value=_s(a.share if a else 100), keyboard=num),
        text_field("loan", label="대출 잔액 (만원)", value=_s(a and a.loan), keyboard=num),
    )
    body = [
        card(
            text_field("name", label="이름", value=a.name if a else "", placeholder="예: 잠실 ○○ 84㎡"),
            text_field("price", label="공시가격 (만원)", value=_s(a and a.price), placeholder="예: 120000", keyboard=num),
            text_field("acquired", label="취득일", value=_s(a and a.acquired), placeholder="예: 20180512", keyboard=num),
            section("쓰임"),
            chips("use", list(store.USES), a.use if a else "live", style="segmented"),
            switch("city_area", a.city_area if a else True, label="도시지역"),
            switch("con_area", a.con_area if a else False, label="조정대상지역"),
            fold,
            text("팔 계획을 적으면 양도세도, 보증금·월세를 적으면 임대소득세도 계산해요", style="body_small", color="text_muted"),
            button("저장하고 세금 다시 계산", call("save", id=a.id if a else ""), width="fill"),
            spacing="sm",
        ),
        section("우리 집 조건(모든 부동산 공통)"),
        card(
            switch("one_house", h.one_house, label="1세대 1주택"),
            text_field("age", label="나이 (세)", value=_s(h.age), keyboard=num, placeholder="만 60세 이상이면 종부세 공제"),
            switch("joint", h.joint, label="부부 공동명의"),
            spacing="sm",
        ),
    ]
    actions = None
    if a is not None:
        actions = [icon_button("more_vert", sheet(a.name, card(
            icon_item("이 부동산 지우기", "delete", "세금을 다시 계산해요",
                      call("delete", id=a.id, confirm=f"‘{a.name}’를 지울까요?"), color="danger"),
            padding="none")), description="메뉴")]
    return screen("내 부동산", *body, actions=actions, topics=TOPICS, bg="bg_grouped")


ASSET_KEYS = ("name", "price", "acquired", "use", "city_area", "con_area", "share", "loan", "sell_date", "sell_price", "buy_price",
              "deposit", "rent")


@ui_action(ASSET, "save")
def save(ctx: UiContext):
    """[저장하고 세금 다시 계산] — 부동산 한 줄 + 우리 집 조건을 저장하고 바로 다시 계산해 든 뒤 첫 화면으로."""
    s, uid, f = ctx.session, ctx.user.id, ctx.form or {}
    args = {k: f[k] for k in ASSET_KEYS if k in f}
    raw = ctx.args.get("id")
    if raw not in (None, ""):
        args["id"] = raw
    try:
        store.save_asset(s, uid, args)
        store.save_household(s, uid, {k: f[k] for k in ("one_house", "age", "joint") if k in f})
    except store.HomeError as e:
        s.rollback()
        raise UiError(str(e)) from None
    s.commit()
    taxes = store.recompute(s, uid, today_kst())
    ctx.invalidate(MENU)
    done = "저장하고 세금을 다시 계산했어요" if taxes and taxes.get("complete", True) else "저장했어요. 계산 못 한 세금은 첫 화면에서 다시 눌러 주세요"
    return [back(), toast(done)]


@ui_action(ASSET, "delete")
def delete(ctx: UiContext):
    s, uid = ctx.session, ctx.user.id
    try:
        name = store.delete_asset(s, uid, ctx.args.get("id"))
    except store.HomeError as e:
        s.rollback()
        raise UiError(str(e)) from None
    s.commit()
    store.recompute(s, uid, today_kst())
    ctx.invalidate(MENU)
    return [back(), toast(f"‘{name}’를 지웠어요")]


# ---- 결과(계산기 결과 화면 그대로) ----


@ui_screen(RESULT)
def result(ctx: UiContext) -> dict:
    """세금 줄의 계산 결과: 든 결과를 계산기 결과 칸(_RESULTS)에 올리고 calc.result_screen을 그대로 그린다 — 표·계산 근거·출처가
    손 계산과 같다. 서버를 다시 켜도 대장 결과가 DB에 있어 열린다."""
    h = store.household(ctx.session, ctx.user.id)
    kept = ((h.taxes or {}).get("calcs") or {}).get(str(ctx.params.get("key") or ""))
    if not kept or not kept.get("ok"):  # 대장이 바뀌어 그 줄이 없어졌거나 계산을 못 한 줄 — 계산기 결과 화면의 빈 꼴과 같게
        return screen("세금 결과", empty_state("info", "계산 결과가 없어요. 첫 화면에서 다시 계산해 주세요"), calc_ui.source(),
                      max_width=calc_ui.FORM_WIDTH)
    c = FORMS[kept["slug"]]
    res = calc_ui.realcalc.Result(ok=True, tables=kept["tables"], basis=kept.get("basis"))
    calc_ui._keep(ctx.user.id, c, dict(kept["values"]), res)
    return calc_ui.result_screen(ctx, c)
