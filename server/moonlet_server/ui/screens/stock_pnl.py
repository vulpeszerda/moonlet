"""올해 손익 화면(집주인 지시 LEADER-1354 5번, 설계 UX-430 #1, 입구 UP-400 안 A — 주식 ⋮ 메뉴). 전부 SDUI.

  stock/pnl   그 해 실현손익 · 해외주식 양도세 추정 · 종목별 손익 · 원가를 몰라 뺀 종목. 연도 칩(올해 · 매도가 있는 지난 두 해)

- 값은 모두 stock/pnl.realized 결과 그대로다(노바 realized_pnl과 같은 함수) — 화면에서 다시 셈하지 않는다.
- 세율·공제 글자도 pnl.TAX_RATE·pnl.DEDUCTION에서 만든다(근거는 pnl.py 머리말).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ...stock import StockError
from ...stock import pnl as gains
from ...stock.calc import dec
from ..nodes import Node, call, card, chips, divider, list_item, row, screen, section, text
from ..registry import UiContext, ui_action, ui_screen
from . import stock as s
from . import stock_text as t

TITLE = "올해 손익"
YEAR_WORDS = ("올해", "작년", "재작년")  # 칩은 올해 + 매도가 있는 지난 두 해까지
_PICKS = s._Memo()  # (사람,) → 고른 해


def _signed_won(value: Any) -> str:
    """"+3,120,000원" · "−200,000원" · "0원"."""
    d = dec(value) or Decimal(0)
    return "0원" if d == 0 else f"{'+' if d > 0 else t.MINUS}{t.number(abs(d), 'KRW')}원"


def _years(this_year: int, sold: set[int]) -> list[int]:
    return [this_year] + [y for y in (this_year - 1, this_year - 2) if y in sold]


def _pick(ctx: UiContext, years: list[int], sold: set[int]) -> int:
    # 고른 해가 없으면 매도가 있는 가장 최근 해 — 새해(1~5월 신고 철)엔 빈 올해 대신 작년이 먼저 보인다(#1139)
    first = next((y for y in years if y in sold), years[0])
    want = ctx.form.get("year") or ctx.params.get("year") or _PICKS.get((ctx.user.id,))
    try:
        y = int(want)
    except (TypeError, ValueError):
        y = first
    y = y if y in years else first
    _PICKS.put((ctx.user.id,), y)
    return y


def _summary(r: dict[str, Any], this_year: int) -> Node:
    o, dom = r["overseas"], r["domestic"]
    rate = format((gains.TAX_RATE * 100).normalize(), "f")
    tax = (row(text(f"추정 세금 {t.money(o['estimated_tax_krw'], 'KRW')}", style="body_medium"),
               s._muted(f"(공제 뒤 {t.number(o['taxable_krw'], 'KRW')} × {rate}%)"), spacing="xs", wrap=True)
           if dec(o["taxable_krw"]) else text("추정 세금 0원", style="body_medium"))
    y = r["year"]
    when = "내년 5월" if y == this_year else f"{y + 1}년 5월"
    day = r["as_of"]
    lines: list[Node | None] = [
        s._muted("해외주식 실현손익 · 원화", "body_small"),
        text(_signed_won(o["realized_krw"]), style="title_large", font_weight="bold", color=t.tint(o["realized_krw"])),
        text(f"기본공제 {t.money(o['deduction_krw'], 'KRW')} 중 남은 공제 {t.money(o['deduction_left_krw'], 'KRW')}", style="body_medium"),
        tax]
    if dom["items"]:
        lines += [divider(), text(f"국내주식 실현손익 {t.signed(dom['realized_krw'], 'KRW')}원 (과세 아님)", style="body_medium")]
    lines.append(s._muted(f"추정이에요 · 신고는 {when} · {int(day[5:7])}월 {int(day[8:10])}일 기준", "body_small"))
    return card(*lines, spacing="xs")


def _item(x: dict[str, Any], overseas: bool) -> Node:
    pnl = dec(x["realized_krw"]) or Decimal(0)
    small = [f"{t.count(x['sold_quantity'])} 팖", "결제 전" if x.get("unsettled") else None,
             "손실은 다른 해외 이익과 합쳐 세요" if overseas and pnl < 0 else None]
    return list_item(x["name"], supporting=" · ".join(p for p in small if p),
                     trailing=text(_signed_won(pnl), style="body_large", font_weight="semibold", color=t.tint(pnl), align="end"))


def _items(title: str, items: list[dict[str, Any]], overseas: bool) -> list[Node]:
    return [section(title), card(*[_item(x, overseas) for x in items], padding="none", spacing="none")] if items else []


def _page(ctx: UiContext) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    this_year = s._now(ctx).astimezone(gains.KST).year
    actions = s._nova_button(ctx) or None
    try:
        sold = gains.sale_years(stock, me)
        years = _years(this_year, sold)
        year = _pick(ctx, years, sold)
        r = gains.realized(stock, me, year)
    except StockError as e:
        return screen(TITLE, s._failed(ctx, e), bg=s.BG, actions=actions)
    title = f"{YEAR_WORDS[this_year - year]} 손익"  # 제목은 고른 해를 따른다(#1139). 키(_with_key)는 TITLE 그대로
    body: list[Node | None] = [
        chips("year", [(str(y), YEAR_WORDS[this_year - y]) for y in years], str(year), action=call("pick"), style="segmented")]
    if not (r["overseas"]["items"] or r["domestic"]["items"] or r["unknown_cost"]):
        body.append(card(text(f"{YEAR_WORDS[this_year - year]} 판 주식이 없어요", style="body_medium")))
        return screen(title, *body, bg=s.BG, actions=actions)
    body.append(_summary(r, this_year))
    if r.get("warning"):
        body.append(s._warn("거래내역이 길어 앞부분을 다 받지 못했어요 — 원가가 틀릴 수 있어요"))
    body += _items("해외 종목별", r["overseas"]["items"], True)
    body += _items("국내 종목별", r["domestic"]["items"], False)
    if r["unknown_cost"]:
        body += [section("원가를 몰라 뺀 종목"),
                 card(*[list_item(u["name"], supporting=f"{t.count(u['sold_quantity'])} 팖 · 매수 기록이 없어 합계에서 뺐어요")
                        for u in r["unknown_cost"]], padding="none", spacing="none")]
    return screen(title, *body, bg=s.BG, actions=actions)


@ui_screen(s.PNL)
@s._with_key(TITLE)
def pnl_screen(ctx: UiContext) -> dict:
    return _page(ctx)


@ui_action(s.PNL, "pick")
@s._plain
def pnl_pick(ctx: UiContext) -> dict:
    return pnl_screen(ctx)
