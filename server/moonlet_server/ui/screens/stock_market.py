"""주식 시장·섹터·거래내역 화면(집주인 지시 LEADER-1142, 화면 UX-335 3절, 결정 UP-345 A·UP-348 (가)). 전부 SDUI.

  stock/market    시장 — 지수(코스피·코스닥 칩, 마지막 거래일 1분봉과 그 시각, 투자자별 매매대금) · 순위 · 강한 섹터 · 외국인·기관이 많이 산 종목
                  들어오는 길: 홈 지수 칸 · 홈 ⋮ "시장"(홈에 칩 줄은 두지 않는다)
  stock/sector    섹터(id, country, name) — 시가총액 상위 종목을 등락률 큰 순으로
  stock/history   거래내역 — 날짜마다 카드, 매매·입출금·배당 등. "더 보기"로 다음 쪽
- 조회는 모두 stock/service.py 함수(노바와 같은 함수). 칸 하나가 실패해도 그 칸만 "못 받음"이다.
- 칩을 누르면 고른 것을 사람마다 메모리에 들고 같은 화면을 다시 그린다(본문과 함께 스크롤).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from ...stock import StockError
from ...stock.calc import dec
from ...stock.service import INDICATORS, INDICATOR_NAMES
from ...stock.toss import as_dict
from ..nodes import Node, button, call, card, chips, column, empty_state, list_item, navigate, row, screen, section, text
from ..registry import UiContext, ui_action, ui_screen
from . import stock as s
from . import stock_text as t

RANK_KINDS = (("MARKET_TRADING_AMOUNT", "거래대금"), ("TOP_GAINERS", "급상승"), ("TOP_LOSERS", "급하락"))
COUNTRIES = (("KR", "국내"), ("US", "미국"))
RANK_ROWS, SECTOR_ROWS, BUYERS = 10, 5, 3
HISTORY_PAGE = 30
_PICKS = s._Memo()  # (사람,) → {"index", "country", "rank"}
_PAGES = s._Memo()  # (사람,) → {"rows": [...], "next": 커서} — "더 보기"로 받은 쪽들
WHO = (("individual", "개인"), ("foreigner", "외국인"), ("institution", "기관"))


def _pick(ctx: UiContext) -> dict[str, str]:
    kept = dict(_PICKS.get((ctx.user.id,)) or {"index": "KOSPI", "country": "KR", "rank": "MARKET_TRADING_AMOUNT"})
    for key, allowed in (("index", INDICATORS), ("country", dict(COUNTRIES)), ("rank", dict(RANK_KINDS))):
        if (v := ctx.form.get(key)) in allowed:
            kept[key] = v
    _PICKS.put((ctx.user.id,), kept)
    return kept


def _stock_row(rank: int | None, symbol: str, name: str, last: Any, rate: Any, currency: str) -> Node:
    """순위·섹터 목록의 한 줄: 순위 · 이름 / 가격 · 등락률(빨강·파랑). 누르면 종목."""
    return list_item(name, leading=text(str(rank), style="label_large", color="text_muted", width=24, align="center") if rank else None,
                     trailing=column(text(t.number(last, currency), style="body_large", font_weight="semibold", color="text", align="end"),
                                     text(t.arrow_percent(rate) if dec(rate) is not None else "", style="body_medium", color=t.tint(rate), align="end"),
                                     spacing="none", align="end"),
                     action=navigate(s.ITEM, symbol=symbol))


def _net(record: dict[str, Any], who: str) -> Decimal | None:
    x = as_dict(record.get(who))
    buy, sell = dec(x.get("buyAmount")), dec(x.get("sellAmount"))
    return buy - sell if buy is not None and sell is not None else None


def _index_chart(stock, me: int, symbol: str) -> tuple[list[tuple[str, float]], datetime | None]:
    """(마지막 거래일 1분봉 차트 점, 그 마지막 봉의 한국 시각). 쉬는 날에는 지난 거래일 것이다(issue #1233)."""
    points = s._chart_points(stock, me, symbol, "1d", "KRW", indicator=True)
    rows = stock.day_minutes(me, symbol, indicator=True)  # 최신이 먼저. 봉은 짧게 들고 있어 다시 묻지 않는다
    return points, next((at for c in rows if dec(c.get("closePrice")) is not None and (at := t.at_text(c.get("timestamp")))), None)


def _index_card(ctx: UiContext, got: dict[str, Any], symbol: str) -> Node:
    """지수 카드(UX-335 3절 2): 값 · 등락과 그 날짜·시각(issue #1233) · 1분봉 · 개인·외국인·기관 순매수 대금."""
    one = next((x for x in s._ok(got["idx"], []) if x.get("symbol") == symbol), {})
    last, before = one.get("last"), one.get("previous")
    diff = last - before if last is not None and before else None
    points, at = (got["chart"], None) if isinstance(got["chart"], StockError) else got["chart"]
    change = text(f"{_signed_point(diff)} ({t.percent(diff / before, 2) or '0%'})" if diff is not None else t.NOT_GOT, style="body_medium", color=t.tint(diff))
    if diff is not None and at:
        change = row(change, s._muted(f"{t.when(at, s._now(ctx))} 기준", "body_small"), spacing="sm", wrap=True)
    lines: list[Node | None] = [text(t.plain(last), style="headline_small", font_weight="bold"), change]
    if isinstance(points, StockError) or not points:
        lines.append(s._muted(t.NOT_GOT if isinstance(points, StockError) else "차트에 보일 값이 아직 없어요"))
    else:
        lines.append(s._line(ctx, points, INDICATOR_NAMES[symbol]))
    rec = next(iter(s._ok(got["money"], [])), None)
    if rec:
        parts = [text(f"{word} {t.big(v, 'KRW', sign=True)}", style="body_small", color=t.tint(v)) for who, word in WHO if (v := _net(rec, who)) is not None]
        lines.append(row(*parts, spacing="sm", wrap=True, width="fill"))
    return card(*lines, spacing="xs")


def _signed_point(d: Decimal) -> str:
    """지수 등락 포인트: "▲ +11.76" · "▼ −3.20"."""
    s_ = t.plain(abs(d))
    return f"▲ +{s_}" if d > 0 else f"▼ {t.MINUS}{s_}" if d < 0 else "0"


@ui_screen(s.MARKET)
@s._with_key("시장")
def market_screen(ctx: UiContext) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    pick = _pick(ctx)
    idx, country, kind = pick["index"], pick["country"], pick["rank"]
    got = s._grab(idx=lambda: stock.indices(me), chart=lambda: _index_chart(stock, me, idx),
                  money=lambda: stock.indicator_investors(me, idx, "1d", 1), ranks=lambda: stock.rankings(me, kind, country, "1d", RANK_ROWS),
                  sectors=lambda: stock.sector_rankings(me, "TOP_GAINERS", country, "1d"),
                  buyers=lambda: stock.investor_rankings(me, BUYERS) if country == "KR" else None)
    if all(isinstance(got[k], StockError) for k in ("idx", "ranks", "sectors")):
        return screen("시장", s._failed(ctx, got["idx"]), bg=s.BG)
    ranks = s._ok(got["ranks"], [])
    buyers = s._ok(got["buyers"]) or {}
    wanted = {x.get("symbol") for x in ranks} | {x.get("symbol") for side in buyers.values() for x in side["buy"][:BUYERS]}
    names = stock.names(me, {w for w in wanted if isinstance(w, str)}) if wanted else {}
    body: list[Node | None] = [
        chips("index", [(k, INDICATOR_NAMES[k]) for k in INDICATORS], idx, action=call("pick"), style="segmented"),
        _index_card(ctx, got, idx),
        section("순위"),
        chips("country", list(COUNTRIES), country, action=call("pick"), style="segmented"),
        chips("rank", list(RANK_KINDS), kind, action=call("pick"), style="segmented")]
    if ranks:
        body.append(card(*[_stock_row(x.get("rank"), x["symbol"], names.get(x["symbol"], x["symbol"]), as_dict(x.get("price")).get("lastPrice"),
                                      as_dict(x.get("price")).get("changeRate"), str(x.get("currency") or ""))
                           for x in ranks[:RANK_ROWS] if isinstance(x.get("symbol"), str)], padding="none", spacing="none"))
    else:
        body.append(s._muted(t.NOT_GOT if isinstance(got["ranks"], StockError) else "순위가 아직 없어요"))
    body.append(section("강한 섹터"))
    if sectors := [x for x in s._ok(got["sectors"], []) if isinstance(x.get("sectorId"), str)][:SECTOR_ROWS]:
        body.append(card(*[list_item(str(x.get("name") or ""), trailing=text(t.arrow_percent(x.get("changeRate")), style="body_large", font_weight="semibold",
                                                                             color=t.tint(x.get("changeRate")), align="end"),
                                     action=navigate(s.SECTOR, id=x["sectorId"], country=country, name=str(x.get("name") or "")))
                           for x in sectors], padding="none", spacing="none"))
    else:
        body.append(s._muted(t.NOT_GOT if isinstance(got["sectors"], StockError) else "섹터 순위가 아직 없어요"))
    if country == "KR":
        body.append(section("외국인·기관이 많이 산 종목"))
        rows = [list_item(names.get(x["symbol"], x["symbol"]), supporting=f"{word} 순매수 {t.big(x.get('netBuyAmount'), 'KRW', sign=True)}",
                          trailing=s._chevron(), action=navigate(s.ITEM, symbol=x["symbol"]))
                for who, word in WHO[1:] for x in buyers.get(who, {}).get("buy", [])[:BUYERS] if isinstance(x.get("symbol"), str)]
        body.append(card(*rows, padding="none", spacing="none") if rows else s._muted(t.NOT_GOT if isinstance(got["buyers"], StockError) else "아직 기록이 없어요"))
    body.append(s._muted("미국 지수는 토스가 주지 않아요.", "body_small"))
    return screen("시장", *body, bg=s.BG)


@ui_action(s.MARKET, "pick")
@s._plain
def market_pick(ctx: UiContext) -> dict:
    return market_screen(ctx)


@ui_screen(s.SECTOR)
@s._with_key("섹터")
def sector_screen(ctx: UiContext) -> dict:
    """섹터(UX-335 3절): 시가총액 상위 종목을 등락률 큰 순으로. 토스 섹터 목록에 등락이 없어 종목마다 일봉으로 센다(20종목까지)."""
    stock, me = s._stock(ctx), ctx.user.id
    sector_id, country = ctx.params.get("id", ""), ctx.params.get("country", "KR")
    if country not in dict(COUNTRIES):
        country = "KR"
    title = ctx.params.get("name") or "섹터"
    got = s._grab(rows=lambda: stock.sector_stocks(me, sector_id, country))
    if isinstance(got["rows"], StockError):
        if got["rows"].code in ("bad_input", "sector-not-found"):
            raise got["rows"]
        return screen(title, s._failed(ctx, got["rows"]), bg=s.BG)
    rows = [x for x in got["rows"] if isinstance(x.get("symbol"), str)]
    if not rows:
        return screen(title, s._muted("이 시장에는 이 섹터 종목이 없어요."), bg=s.BG)
    top = rows[:20]
    moves = s._ok(s._grab(m=lambda: stock.day_changes(me, [x["symbol"] for x in top]))["m"], {})
    cur = "USD" if country == "US" else "KRW"

    def rate(x: dict) -> Decimal | None:
        last, before = moves.get(x["symbol"], (None, None))
        return (last - before) / before if last is not None and before else None

    ordered = sorted(top, key=lambda x: (rate(x) is None, -(rate(x) or 0)))
    body = [card(*[_stock_row(i + 1, x["symbol"], str(x.get("name") or x["symbol"]), moves.get(x["symbol"], (None, None))[0], rate(x), cur)
                   for i, x in enumerate(ordered)], padding="none", spacing="none"),
            s._muted(f"시가총액 상위 {len(top)}종목 · 등락률 큰 순", "body_small")]
    return screen(title, *body, bg=s.BG)


# ---- 거래내역 ----

TITLES = {"BUY": "{name} 매수 체결 {qty}", "SELL": "{name} 매도 체결 {qty}", "DIVIDEND": "배당 입금 · {name}", "DEPOSIT": "입금", "WITHDRAWAL": "출금",
          "EXCHANGE_IN": "환전 · 받은 돈", "EXCHANGE_OUT": "환전 · 보낸 돈", "INTEREST": "이자 입금", "FEE": "수수료",
          "SECURITIES_TRANSFER_IN": "{name} 입고 {qty}", "SECURITIES_TRANSFER_OUT": "{name} 출고 {qty}"}
INFLOW = {"SELL", "DEPOSIT", "EXCHANGE_IN", "DIVIDEND", "INTEREST"}
UNSETTLED = "결제 전"


def _history_row(x: dict[str, Any], names: dict[str, str]) -> Node:
    kind, cur = str(x.get("transactionType") or ""), str(x.get("currency") or "")
    symbol = x.get("symbol")
    name = names.get(symbol, symbol) if isinstance(symbol, str) else "종목"
    title = TITLES.get(kind, "거래").format(name=name, qty=t.count(x.get("quantity")) if x.get("quantity") is not None else "").strip()
    if x.get("isCancellation") is True:
        title += " 취소"
    at = t.at_text(x.get("transactionTime"))
    fee = dec(x.get("commission"))
    second = [t.clock(at) if at else None, f"수수료 {t.money(fee, cur)}" if fee else None]
    amount = dec(x.get("netAmount"))
    if amount is None:
        amount = dec(x.get("amount"))
    trailing = None
    if amount is not None:
        inflow = (kind in INFLOW) != (x.get("isCancellation") is True)
        trailing = text(("+" if inflow else t.MINUS) + t.money(abs(amount), cur), style="body_large", font_weight="semibold",
                        color="danger" if inflow else "text", align="end")
    return list_item(title, supporting=" · ".join(p for p in second if p) or None, trailing=trailing)


def _day_of(x: dict[str, Any]) -> str:
    """묶을 날짜. 결제 전 매매는 결제일이 앞날(예상)이라 "결제 전" 한 묶음으로(토스도 맨 앞에 준다)."""
    if x.get("settled") is False:
        return UNSETTLED
    at = t.at_text(x.get("transactionTime"))
    return at.date().isoformat() if at else str(x.get("settlementDate") or "")[:10]


def _history_screen(ctx: UiContext, rows: list[dict[str, Any]], nxt: str | None, failed: StockError | None = None) -> dict:
    stock, me = s._stock(ctx), ctx.user.id
    if failed and not rows:
        return screen("거래내역", s._failed(ctx, failed), bg=s.BG)
    if not rows:
        return screen("거래내역", empty_state("history", "거래내역이 아직 없어요."), bg=s.BG)
    names = stock.names(me, {x.get("symbol") for x in rows if isinstance(x.get("symbol"), str)})
    body: list[Node | None] = []
    days: dict[str, list] = {}
    for x in rows:
        days.setdefault(_day_of(x), []).append(x)
    for day, group in days.items():
        label = day if day == UNSETTLED else f"{int(day[5:7])}월 {int(day[8:10])}일" if len(day) == 10 else "날짜 모름"
        body += [section(label), card(*[_history_row(x, names) for x in group], padding="none", spacing="none")]
    if nxt:
        body.append(button("더 보기", call("more"), variant="outlined", width="fill"))
    body.append(s._muted("결제 전 매매가 먼저 나와요. 주문 하나하나는 ⋮ › 주문 내역에서 봐요.", "body_small"))
    return screen("거래내역", *body, bg=s.BG)


@ui_screen(s.HISTORY)
@s._with_key("거래내역")
def history_screen(ctx: UiContext) -> dict:
    """첫 쪽부터(열 때마다). 받은 쪽은 "더 보기"가 이어 붙인다."""
    got = s._grab(p=lambda: s._stock(ctx).transactions(ctx.user.id, limit=HISTORY_PAGE))["p"]
    if isinstance(got, StockError):
        _PAGES.drop((ctx.user.id,))
        return _history_screen(ctx, [], None, got)
    _PAGES.put((ctx.user.id,), {"rows": got["transactions"], "next": got["nextCursor"] if got["hasNext"] else None})
    return _history_screen(ctx, got["transactions"], got["nextCursor"] if got["hasNext"] else None)


@ui_action(s.HISTORY, "more")
@s._plain
def history_more(ctx: UiContext) -> dict:
    kept = _PAGES.get((ctx.user.id,)) or {"rows": [], "next": None}
    if not kept["next"]:
        return history_screen(ctx)
    page = s._stock(ctx).transactions(ctx.user.id, cursor=kept["next"], limit=HISTORY_PAGE)
    kept = {"rows": kept["rows"] + page["transactions"], "next": page["nextCursor"] if page["hasNext"] else None}
    _PAGES.put((ctx.user.id,), kept)
    return _history_screen(ctx, kept["rows"], kept["next"])
