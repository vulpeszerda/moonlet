"""주식 AI 리포트 화면(집주인 지시 LEADER-1356, 설계 UX-431, 결정 UP-405 A · UP-406 A · UP-407 나). 전부 SDUI — 앱 배포 없음.

  stock/report      AI 리포트 — 날짜 칩 · 아침 정리 · 국장 찬반 토론 · 미장 찬반 토론 · 관심 종목 n/10 줄  (주식 ⋮ › AI 리포트)
                    미장 토론이 있는 날은 미장 찬반 토론이 날짜 칩 바로 아래(#1224)
  stock/report/one  토론 상세(symbol, day) — 어제와 달라진 점 · 결론 · 사자 쪽 근거 · 팔자 쪽 근거(출처 링크) · 이 종목의 지난 30일 칩
  stock/watch       관심 종목 n/10 — ＋ 종목 찾아 넣기(종목 찾기 화면 pick=watch) · 줄마다 ✕ 빼기(확인 없이)
  stock/item        토론 대상 종목이면 '내 보유' 카드 아래에 "찬반 토론 · 12/15" 카드(item_card)

- 리포트는 stock/ai_agent.py가 만든다(stock_reports). 이 화면은 DB만 읽고, 오늘 시장이 언제 여는지만 토스 장 운영 정보를 본다.
- 결론 칩: 사자 우세 danger(빨강) · 팔자 우세 info(파랑) · 지켜보기 중립(회색) — 오름·내림 색 UP-314를 따른다. 회색 둥근 바탕에 색 글자.
- 글은 모두 text·list_item 글이라 휴대폰 폭에서 줄바꿈된다(시안의 SVG 글자처럼 잘리지 않게, DV-13964).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ...stock import ai_agent as ai
from ...stock import checks
from ..nodes import (
    Command, Node, back, call, card, chips, column, empty_state, icon_button, list_item, navigate, open_url, reload, row, screen, section, text, toast,
)
from ..registry import UiContext, ui_action, ui_screen
from . import stock as s
from . import stock_text as t

TITLE = "AI 리포트"


def _short(day: str, today: str) -> str:
    if day == today:
        return "오늘"
    d = date.fromisoformat(day)
    return f"{d.month}/{d.day}"


def chip(verdict: str | None) -> Node:
    """결론 칩 — 회색 둥근 바탕에 결론 색 글자."""
    v = verdict if verdict in ai.VERDICTS else "hold"
    return row(text(ai.VERDICTS[v], style="label_medium", font_weight="bold", color=ai.VERDICT_COLOR[v]),
               bg="surface_container_high", radius="full", padding="xs")


def _muted(value: str, style: str = "body_medium") -> Node:
    return text(value, style=style, color="text_muted")


def _day(ctx: UiContext, choices: list[str]) -> str:
    """보일 날 — 오늘 고른 날 또는 링크의 날(params day), 없으면 맨 앞(오늘·가장 최근 토론)."""
    s.read_pick(ctx, "day")
    want = ctx.params.get("day")
    return want if want in choices else choices[0]


def _watch_row(count: int) -> Node:
    return card(list_item(f"관심 종목 {count}/{ai.WATCH_MAX}", supporting="매일 찬반 토론에 들어가요", trailing=s._chevron(),
                          action=navigate(ai.WATCH)), padding="none", spacing="none")


# ---- AI 리포트 -----------------------------------------------------------------


def _brief_block(body: dict[str, Any] | None, day: str, today: str, now: datetime) -> list[Node | None]:
    out: list[Node | None] = [section("아침 정리")]
    if body is None or body.get("state") == "making":
        out.append(_muted("09:00에 보내요" if day == today and now.time() < ai.BRIEF_AT else "이날은 아침 정리가 없어요"))
        return out
    if body.get("state") == "skipped":
        out.append(_muted("새 장이 없어 보내지 않은 날이에요"))
        return out
    lines: list[Node | None] = [text(body.get("title") or "보유 종목 아침 정리", style="title_small"),
                                _muted(body["value_line"]) if body.get("value_line") else None]
    for it in body.get("items") or []:
        rate = it.get("rate")
        lines.append(column(row(text(it.get("name") or "", style="body_large", font_weight="semibold", weight=1),
                                text(it.get("move") or "", style="body_medium", color=t.tint(rate)), align="top", spacing="sm", width="fill"),
                            *[text(f"· {p}", style="body_medium") for p in it.get("points") or []], spacing="xs", width="fill"))
    if body.get("kr"):
        lines.append(column(text("국장 토론", style="label_medium", color="text_muted"), *[text(x, style="body_medium") for x in body["kr"]],
                            spacing="xs"))
    if not body.get("ai"):
        lines.append(_muted(ai.MSG_NO_AI))
    out.append(card(*lines, spacing="md"))
    return out


def _not_yet(ctx: UiContext, market: str, day: str, today: str, now: datetime) -> str:
    if day != today:
        return "이날은 토론이 없어요"
    rm = checks.regular_market(s._stock(ctx), ctx.user.id, market, now.date())
    if rm is None:
        return "장 정보를 못 받았어요"
    if rm is False:
        return "오늘은 장이 없어요"
    start = rm[0] - ai.LEAD[market]
    return f"{start.astimezone(checks.KST):%H:%M}에 시작해요" if now < start else "오늘은 토론하지 못했어요"


def _debate_block(ctx: UiContext, market: str, day: str, today: str, now: datetime) -> list[Node | None]:
    db, me = s._stock(ctx)._db, ctx.user.id
    out: list[Node | None] = [section(f"{ai.MARKET_NAME[market]} 찬반 토론")]
    head = ai.report(db, me, "debate", market, "", day)
    if head is None:
        out.append(_muted(_not_yet(ctx, market, day, today, now)))
        return out
    rows = []
    symbols = head.get("symbols") or []
    for symbol, name in symbols:
        body = ai.report(db, me, "debate", market, symbol, day)
        if body is None:
            if head.get("state") == "done":
                rows.append(list_item(name, supporting="오늘 토론 못 함(서버가 꺼져 있었어요)"))
            continue
        if body.get("error"):
            rows.append(list_item(name, supporting=f"오늘 토론 못 함({body['error']})"))
            continue
        rows.append(list_item(name, supporting=body.get("line") or None, trailing=row(chip(body.get("verdict")), s._chevron(), spacing="xs", align="center"),
                              action=navigate(ai.REPORT_ONE, symbol=symbol, day=day)))
    if head.get("state") == "running":
        out.append(_muted(f"토론 중이에요 · {len(rows)}/{len(symbols)}종목"))
    if rows:
        out.append(card(*rows, padding="none", spacing="none"))
    return out


def report_view(ctx: UiContext) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    db, now = stock._db, s._now(ctx)
    today = now.date().isoformat()
    count = len(ai.watchlist(db, me))
    have = ai.days_with(db, me)
    if not have:
        return screen(TITLE, empty_state("auto_awesome", "첫 찬반 토론은 다음 장 시작 전에 와요"), _watch_row(count), bg=s.BG)
    days = list(dict.fromkeys([today, *have]))[:ai.KEEP_DAYS + 1]
    day = _day(ctx, days)
    body: list[Node | None] = [chips("day", [(d, _short(d, today)) for d in days], day, action=call("day"), style="scroll")]
    morning = _brief_block(ai.report(db, me, "brief", "", "", day), day, today, now) + _debate_block(ctx, "KR", day, today, now)
    us = _debate_block(ctx, "US", day, today, now)
    # 미장 토론이 나온 날은 그것이 맨 위 — 밤에 미장 알림을 누르면 방금 나온 결론이 바로 보이게(#1224)
    body += us + morning if ai.report(db, me, "debate", "US", "", day) is not None else morning + us
    body.append(_watch_row(count))
    return screen(TITLE, *body, bg=s.BG, topics=[ai.REPORT])


@ui_screen(ai.REPORT)
@s._with_key(TITLE)
def report_screen(ctx: UiContext) -> dict:
    return report_view(ctx)


@ui_action(ai.REPORT, "day")
@s._plain
def pick_day(ctx: UiContext) -> dict:
    s.keep_pick(ctx, day=ctx.text("day") or None)
    return report_view(ctx)


# ---- 토론 상세 ----------------------------------------------------------------


def _evidence(points: list[dict[str, Any]]) -> Node:
    if not points:
        return card(_muted("근거가 없어요"))
    rows = []
    for p in points:
        when = p.get("date") or "날짜 모름"
        url = p.get("source_url")
        rows.append(column(text(p.get("text") or "", style="body_medium"),
                           text(f"{when} · 출처 열기 ›" if url else f"{when} · 링크 없는 자료", style="body_small",
                                color="accent" if url else "text_muted"),
                           spacing="xs", width="fill", click=open_url(url) if url else None))
    return card(*rows, spacing="lg")


def one_view(ctx: UiContext) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    db, now = stock._db, s._now(ctx)
    symbol, today = ctx.params.get("symbol", ""), now.date().isoformat()
    rows = [r for r in ai.reports(db, me, symbol=symbol) if r.kind == "debate"] if symbol else []
    if not rows:
        return screen("찬반 토론", empty_state("auto_awesome", "이 종목의 찬반 토론이 아직 없어요"), bg=s.BG)
    days = [r.day for r in rows]
    day = _day(ctx, days)
    b = ai._load(next(r for r in rows if r.day == day)) or {}
    name = b.get("name") or symbol
    body: list[Node | None] = []
    if b.get("error"):
        body.append(card(text("오늘 토론 못 함", style="title_small"), _muted(b["error"])))
    else:
        body += [card(text("어제와 달라진 점", style="title_small"), *[text(f"· {x}", style="body_medium") for x in b.get("changed") or []],
                      spacing="xs"),
                 card(row(chip(b.get("verdict")), spacing="sm"), text(b.get("line") or "", style="body_large"), spacing="sm"),
                 section("사자 쪽 근거"), _evidence(b.get("buy") or []),
                 section("팔자 쪽 근거"), _evidence(b.get("sell") or [])]
    body.append(section("이 종목의 지난 토론"))
    body.append(chips("day", [(d, _short(d, today)) for d in days], day, action=call("day"), style="scroll"))
    body.append(_muted("투자 판단은 집주인 몫이에요. 노바는 주문을 만들지 않아요.", style="body_small"))
    return screen(f"{name} 찬반 토론", *body, bg=s.BG, topics=[ai.REPORT_ONE])


@ui_screen(ai.REPORT_ONE)
@s._with_key("찬반 토론")
def one_screen(ctx: UiContext) -> dict:
    return one_view(ctx)


@ui_action(ai.REPORT_ONE, "day")
@s._plain
def one_day(ctx: UiContext) -> dict:
    s.keep_pick(ctx, day=ctx.text("day") or None)
    return one_view(ctx)


# ---- 관심 종목 ----------------------------------------------------------------


@ui_screen(ai.WATCH)
@s._with_key("관심 종목")
def watch_screen(ctx: UiContext) -> dict:
    have = ai.watchlist(s._stock(ctx)._db, ctx.user.id)
    full = len(have) >= ai.WATCH_MAX
    top = list_item("＋ 종목 찾아 넣기", action=None if full else navigate(s.FIND, pick="watch"),
                    color="text_faint" if full else None, trailing=None if full else s._chevron())
    body: list[Node | None] = [card(top, padding="none", spacing="none"),
                               _muted("가득 찼어요. 하나를 빼야 넣을 수 있어요") if full else None]
    if have:
        body.append(card(*[list_item(w.name, supporting=f"{w.symbol} · {ai.MARKET_NAME.get(w.market, '')}",
                                     trailing=icon_button("close", call("unwatch", symbol=w.symbol), description=f"{w.name} 빼기"),
                                     action=navigate(s.ITEM, symbol=w.symbol))
                           for w in have], padding="none", spacing="none"))
    else:
        body.append(empty_state("star", "관심 종목을 넣으면 매일 찬반 토론에 들어가요. 노바에게 말해도 돼요"))
    body.append(_muted("보유 종목은 따로 세고 늘 토론해요.", style="body_small"))
    return screen(f"관심 종목 {len(have)}/{ai.WATCH_MAX}", *body, bg=s.BG, topics=[ai.WATCH])


@ui_action(ai.WATCH, "unwatch")
@s._plain
def unwatch(ctx: UiContext) -> list[Command]:
    ai.watch_remove(s._stock(ctx)._db, ctx.user.id, str(ctx.args.get("symbol") or ""))
    ctx.after.append(s._teller(ctx, ai.REPORT))
    return [reload()]


@ui_action(s.FIND, "watch_add")
@s._plain
def watch_add(ctx: UiContext) -> list[Command]:
    """종목 찾기 화면(pick=watch)의 줄 — 고르면 넣고 관심 종목 화면으로 돌아간다. 못 넣으면 까닭만."""
    added = ai.watch_add(s._stock(ctx), ctx.user.id, str(ctx.args.get("symbol") or ""), "screen")
    if not added.ok:
        return [toast(added.message)]
    ctx.after.append(s._teller(ctx, ai.WATCH))
    ctx.after.append(s._teller(ctx, ai.REPORT))
    return [toast(added.message), back()]


# ---- 종목 화면 카드 ----------------------------------------------------------------


def item_card(ctx: UiContext, symbol: str, held: bool) -> Node | None:
    """토론 대상(보유 또는 관심) 종목이고 리포트가 있으면 "찬반 토론 · 12/15" 카드. 아니면 None."""
    db, me = s._stock(ctx)._db, ctx.user.id
    if not held and not any(w.symbol == symbol for w in ai.watchlist(db, me)):
        return None
    row_ = next((r for r in ai.reports(db, me, symbol=symbol) if r.kind == "debate"), None)
    b = ai._load(row_)
    if b is None or b.get("error"):
        return None
    d = date.fromisoformat(row_.day)
    return card(row(text(f"찬반 토론 · {d.month}/{d.day}", style="title_small", weight=1), chip(b.get("verdict")), align="center", width="fill"),
                text(b.get("line") or "", style="body_medium"),
                text("자세히 ›", style="body_small", color="accent"),
                spacing="xs", click=navigate(ai.REPORT_ONE, symbol=symbol, day=row_.day))
