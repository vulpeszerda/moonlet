"""주식 개선 1차(집주인 지시 LEADER-1354, 설계 UX-430): 실현손익·양도세 추정(5번) · 환차손익(4번) · 취소·가격 정정 초안(6번).
가짜 토스로만 돈다 — 실주문 없음. 숫자·환율은 모두 지어낸 값이다."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from stock_fixtures import BIG, NOW, PNL_TRADES
from test_messaging import auth, client, push  # noqa: F401
from test_stock import me  # noqa: F401
from test_stock_orders import Yes, origin
from test_stock_screens import _fresh, clock, desk, page, rendered, shown, svc, tap, toss  # noqa: F401
from test_ui import walk

from moonlet_server.stock import StockError, pnl
from moonlet_server.ui.screens import stock_nova


def tx(kind, symbol, qty, net, day, rate=None, currency="USD", settled=True, **kw):
    return {"transactionType": kind, "symbol": symbol, "assetClass": "STOCK", "quantity": qty, "currency": currency, "netAmount": net,
            "exchangeRate": rate, "settled": settled, "settlementDate": day, "transactionTime": f"{day}T06:30:00+09:00" if settled else None} | kw


class Desk:
    """pnl이 쓰는 StockService 자리만."""

    def __init__(self, rows, complete=True, fx="1450"):
        self.rows, self.complete, self.fx, self.asked = rows, complete, fx, []

    def trade_history(self, user_id):
        return self.rows, self.complete

    def now_ms(self):
        return NOW

    def names(self, user_id, symbols):
        return {s: {"ALFA": "알파", "BETA": "베타", "GAMA": "감마", "000001": "가나전자", "000002": "다라바이오"}.get(s, s) for s in symbols}

    def exchange_rate(self, user_id, at=None):
        self.asked.append(at)
        return {"midRate": self.fx}


ROWS = [
    # 알파: 두 번(다른 환율) 사고 한 번 팖 — 선입선출이면 첫 10주 + 둘째 5주
    tx("BUY", "ALFA", "10", "1000", "2026-02-02", "1300"),
    tx("BUY", "ALFA", "10", "1200", "2026-03-02", "1400"),
    tx("SELL", "ALFA", "15", "2400", "2026-06-02", "1450"),
    # 베타: 손실
    tx("BUY", "BETA", "2", "900", "2026-01-10", "1350"),
    tx("SELL", "BETA", "2", "700", "2026-07-01", "1450"),
    # 감마: 결제 전 매도(거래 환율 없음 → 결제일 참고 환율)
    tx("BUY", "GAMA", "1", "3000", "2026-04-01", "1300"),
    tx("SELL", "GAMA", "1", "5000", "2026-12-17", None, settled=False),
    # 국내: 양도세 대상 아님
    tx("BUY", "000001", "10", "700000", "2026-05-06", currency="KRW"),
    tx("SELL", "000001", "5", "400000", "2026-08-06", currency="KRW"),
    # 산 기록 없는 입고 뒤 매도 → 원가 모름
    tx("SECURITIES_TRANSFER_IN", "000002", "5", None, "2026-01-05", currency="KRW"),
    tx("SELL", "000002", "5", "600000", "2026-09-01", currency="KRW"),
    # 작년 매도(결제일 2025-12-31)는 올해가 아니다 · 취소된 거래는 세지 않는다
    tx("BUY", "DELT", "1", "100", "2025-03-03", "1200"),
    tx("SELL", "DELT", "1", "300", "2025-12-31", "1450"),
    tx("SELL", "ALFA", "5", "999999", "2026-06-03", "1450", isCancellation=True),
]


def test_realized_fifo_fx_loss_deduction_and_unknown():
    d = Desk(ROWS)
    r = pnl.realized(d, 1, 2026)
    ovs = {x["symbol"]: x for x in r["overseas"]["items"]}
    # 알파: 2400×1450 − (1000×1300 + 600×1400) = 3,480,000 − 2,140,000
    assert ovs["ALFA"] | {} == {"symbol": "ALFA", "name": "알파", "currency": "USD", "sold_quantity": "15", "sell_amount": "2400",
                                "sell_amount_krw": "3480000", "cost_krw": "2140000", "realized_krw": "1340000"}
    assert ovs["BETA"]["realized_krw"] == "-200000"  # 700×1450 − 900×1350
    assert ovs["GAMA"]["realized_krw"] == "3350000" and ovs["GAMA"]["unsettled"] is True  # 5000×1450(결제일 참고 환율) − 3000×1300
    assert "DELT" not in ovs
    o = r["overseas"]
    assert (o["realized_krw"], o["deduction_used_krw"], o["deduction_left_krw"], o["taxable_krw"], o["estimated_tax_krw"]) == \
        ("4490000", "2500000", "0", "1990000", "437800")  # (4,490,000 − 2,500,000) × 22%
    assert r["domestic"] == {"items": [{"symbol": "000001", "name": "가나전자", "currency": "KRW", "sold_quantity": "5", "sell_amount": "400000",
                                        "sell_amount_krw": "400000", "cost_krw": "350000", "realized_krw": "50000"}],
                             "realized_krw": "50000", "taxable": False}
    assert [(u["symbol"], u["sold_quantity"], u["sell_amount"]) for u in r["unknown_cost"]] == [("000002", "5", "600000")]
    assert r["estimate"] is True and "추정" in r["note"] and r["year"] == 2026 and r["as_of"] == "2026-11-25"
    assert "선입선출" in r["basis"]["method"] and "250만원" in r["basis"]["tax"] and "warning" not in r
    assert len(d.asked) == 1  # 결제 전 매도 한 건만 참고 환율을 물었다
    assert pnl.realized(d, 1, 2025)["overseas"]["realized_krw"] == "315000"  # 300×1450 − 100×1200


def test_losses_only_leave_the_whole_deduction_and_no_tax():
    r = pnl.realized(Desk(ROWS[3:5]), 1, 2026)["overseas"]
    assert (r["realized_krw"], r["deduction_used_krw"], r["deduction_left_krw"], r["taxable_krw"], r["estimated_tax_krw"]) == \
        ("-200000", "0", "2500000", "0", "0")
    small = pnl.realized(Desk(ROWS[:3]), 1, 2026)["overseas"]  # 1,340,000 — 공제 안
    assert (small["deduction_left_krw"], small["estimated_tax_krw"]) == ("1160000", "0")


def test_partly_unknown_sale_is_not_counted_and_history_cut_warns():
    rows = [tx("BUY", "ALFA", "2", "200", "2026-02-02", "1300"), tx("SELL", "ALFA", "3", "330", "2026-06-02", "1450")]
    r = pnl.realized(Desk(rows, complete=False), 1, 2026)
    assert r["overseas"]["items"] == [] and r["unknown_cost"][0]["sold_quantity"] == "3" and "warning" in r


def test_fx_gain_uses_remaining_lots_and_refuses_when_lots_dont_match():
    d = Desk(ROWS)
    left = [{"symbol": "ALFA", "currency": "USD", "quantity": "5"}, {"symbol": "000001", "currency": "KRW", "quantity": "5"}]
    g = pnl.fx_gain(d, 1, left, Decimal("1500"))
    assert (g.amount, g.avg_rate) == (Decimal("60000"), Decimal("1400"))  # 남은 5주(둘째 매수, 600달러 · 1400원) × (1500 − 1400)
    for items, why in (([{"symbol": "ALFA", "currency": "USD", "quantity": "6"}], "보유 수량과 다름"),
                       ([{"symbol": "ZZZ", "currency": "USD", "quantity": "1"}], "보유 수량과 다름")):
        g = pnl.fx_gain(d, 1, items, Decimal("1500"))
        assert g.amount is None and why in g.why
    assert pnl.fx_gain(d, 1, left, None).amount is None
    moved = Desk([tx("SECURITIES_TRANSFER_IN", "ALFA", "1", None, "2026-01-05")])
    assert "원가나 환율을 모르는" in pnl.fx_gain(moved, 1, [{"symbol": "ALFA", "currency": "USD", "quantity": "1"}], Decimal("1500")).why
    assert pnl.fx_gain(Desk(ROWS, complete=False), 1, left, Decimal("1500")).amount is None


# ---- 홈 요약 카드 환차손익 한 줄 · 노바 holdings·realized_pnl --------------------------


def test_summary_card_fx_line(svc, page, toss):  # noqa: F811
    p = page("stock")
    text_ = shown(p)
    # 알파 547.20달러 × (1400 − 1372.50) + 베타 144.61달러 × (1400 − 1395) = 15,771.05 · 평균 (547.20×1372.50 + 144.61×1395) ÷ 691.81 = 1,377.20
    line = "환차손익 ▲ +15,771 · 매입 환율 평균 1,377원"
    assert line in text_ and text_.index("총 손익") < text_.index(line) < text_.index("원화 ")
    assert {n.get("color") for n in walk(p["body"]) if n.get("text") == line} == {"danger"}
    assert {n.get("style") for n in walk(p["body"]) if n.get("text") == line} == {"body_small"}
    toss.held = BIG  # 달러 주식이 없으면 줄이 없다
    assert "환차손익" not in shown(page("stock"))


def test_summary_card_hides_fx_line_it_cannot_count(client, svc, page, toss):  # noqa: F811
    toss.trades = toss.trades[:1]  # 베타를 산 기록이 없다 — 틀린 값을 보이지 않는다
    text_ = shown(page("stock"))
    assert "환차손익" not in text_ and "총 손익" in text_


def test_fx_line_drops_avg_when_too_wide():
    from moonlet_server.ui.screens import stock as ui
    assert ui._fx_line(pnl.FxGain(Decimal("412000"), Decimal("1382")))["text"] == "환차손익 ▲ +412,000 · 매입 환율 평균 1,382원"  # 명세 예시는 한 줄에 든다
    assert ui._fx_line(pnl.FxGain(Decimal("-123456789012"), Decimal("1382.4")))["text"] == "환차손익 ▼ −123,456,789,012"
    assert ui._fx_line(pnl.FxGain(None, None, "x")) is None


def test_nova_holdings_has_krw_values_same_as_home(svc, me):  # noqa: F811
    h = stock_nova.run(svc, me, "holdings", {})
    assert h["exchange_rate"] == "1400"
    assert {x["symbol"]: x["market_value_krw"] for x in h["items"]} == {"000001": "942000", "000002": "562000", "000004": "1255500",
                                                                        "ALFA": "798420", "BETA": "198548"}
    assert h["total_krw"] == "3756468"  # 2,759,500 + 712.12 × 1400 = 홈 총자산
    assert (h["fx_gain_krw"], h["fx_buy_rate_avg"]) == ("15771", "1377.20")


def test_nova_realized_pnl_tool(svc, me, toss):  # noqa: F811
    toss.trades = toss.trades + [tx("SELL", "ALFA", "1", "190.00", "2026-11-20", "1410")]
    r = stock_nova.run(svc, me, "realized_pnl", {"year": "2026"})
    [alfa] = r["overseas"]["items"]
    assert alfa["realized_krw"] == str(int(Decimal("190") * 1410 - Decimal("547.20") / 3 * Decimal("1372.50")))
    assert r["estimate"] is True and r["overseas"]["deduction_left_krw"] == str(2_500_000 - int(alfa["realized_krw"]))
    assert stock_nova.run(svc, me, "realized_pnl", {})["year"] == 2026
    assert stock_nova.run(svc, me, "realized_pnl", {"year": "2030"})["ok"] is False


# ---- '올해 손익' 화면(5번, 2차 — 입구 UP-400 안 A) ----------------------------------------


def _texts(p, kind=None):
    return [n for n in walk(p["body"]) if kind is None or n.get("type") == kind]


def test_pnl_screen_shows_the_same_numbers_as_nova(svc, me, page, toss):  # noqa: F811
    toss.trades = toss.trades + PNL_TRADES
    p = page("stock/pnl")
    nova = stock_nova.run(svc, me, "realized_pnl", {"year": "2026"})
    o = nova["overseas"]
    assert (o["realized_krw"], o["deduction_left_krw"], o["taxable_krw"], o["estimated_tax_krw"]) == ("3480000", "0", "980000", "215600")
    assert p["title"] == "올해 손익" and p["bg"] == "bg_grouped"
    [years] = _texts(p, "chips")
    assert [(x["value"], x["label"]) for x in years["options"]] == [("2026", "올해"), ("2025", "작년")] and years["value"] == "2026"
    text_ = shown(p)
    for line in ("해외주식 실현손익 · 원화", "+3,480,000원", "기본공제 2,500,000원 중 남은 공제 0원", "추정 세금 215,600원", "(공제 뒤 980,000 × 22%)",
                 "국내주식 실현손익 ▲ +50,000원 (과세 아님)", "추정이에요 · 신고는 내년 5월 · 11월 25일 기준"):
        assert line in text_, line
    [big] = [n for n in _texts(p, "text") if n.get("text") == "+3,480,000원"]
    assert (big["style"], big["color"]) == ("title_large", "danger")
    rows = {n["headline"]: n for n in _texts(p, "list_item")}
    assert rows["알파"]["trailing"]["text"] == "+4,500,000원" and rows["알파"]["supporting"] == "10주 팖"
    assert rows["베타"]["trailing"]["text"] == "−1,020,000원" and rows["베타"]["trailing"]["color"] == "info"
    assert rows["베타"]["supporting"] == "5주 팖 · 손실은 다른 해외 이익과 합쳐 세요"
    assert rows["가나전자"]["trailing"]["text"] == "+50,000원"
    assert rows["다라바이오"]["supporting"] == "1주 팖 · 매수 기록이 없어 합계에서 뺐어요"
    sections = [n["title"] for n in _texts(p, "section")]
    assert sections == ["해외 종목별", "국내 종목별", "원가를 몰라 뺀 종목"]
    # 노바 종목별 값과 화면 줄이 같다
    assert {x["name"]: x["realized_krw"] for x in o["items"]} == {"알파": "4500000", "베타": "-1020000"}


def test_pnl_screen_year_chip_and_empty(svc, me, page, tap, toss):  # noqa: F811
    toss.trades = toss.trades + PNL_TRADES
    q = rendered(tap("stock/pnl", "pick", form={"year": "2025"}))
    assert [n["value"] for n in _texts(q, "chips")] == ["2025"]
    text_ = shown(q)
    assert "국내주식 실현손익 ▲ +10,000원 (과세 아님)" in text_ and "추정 세금 0원" in text_ and "신고는 2026년 5월" in text_
    assert "해외 종목별" not in text_ and "마바금융" in text_
    assert stock_nova.run(svc, me, "realized_pnl", {"year": "2025"})["domestic"]["realized_krw"] == "10000"
    assert q["title"] == "작년 손익"  # 제목은 고른 해를 따른다(#1139)
    assert page("stock/pnl", **q["params"])["title"] == "작년 손익"  # 다시 그려도 고른 해 그대로(앱은 받은 params로 다시 부른다)
    assert page("stock/pnl")["title"] == "올해 손익"  # 새로 열면 기본값
    assert page("stock/pnl", year="2026")["title"] == "올해 손익"


def test_pnl_screen_moves_to_the_new_year_after_its_first_sale(svc, page, tap, toss, clock):  # noqa: F811
    # 작년이 기본이던 화면이 새해 첫 매도 뒤에도 작년으로 열리지 않는다. 앞선 날 고른 해도 버린다(LEADER-1588)
    toss.trades = toss.trades + PNL_TRADES
    clock[0] = int(datetime(2027, 1, 4, 3, tzinfo=UTC).timestamp() * 1000)
    opened, picked = page("stock/pnl"), rendered(tap("stock/pnl", "pick", form={"year": "2026"}))
    assert opened["title"] == picked["title"] == "작년 손익"
    toss.trades = toss.trades + [tx("SELL", "000001", "1", "90000", "2027-01-05", currency="KRW")]
    svc._memo.clear()  # 거래내역은 10분 동안 든다
    clock[0] += 2 * 86_400_000
    for params in ({}, opened["params"], picked["params"]):
        assert page("stock/pnl", **params)["title"] == "올해 손익"


def test_pnl_screen_opens_on_the_latest_year_with_sales(svc, page, toss):  # noqa: F811
    # 새해(신고 철): 올해 매도가 없고 작년 매도가 있으면 처음 열 때 작년이 골라진다(#1139)
    toss.trades = toss.trades + [x for x in PNL_TRADES if x["settlementDate"].startswith("2025")]
    p = page("stock/pnl")
    [years] = _texts(p, "chips")
    assert [(x["value"], x["label"]) for x in years["options"]] == [("2026", "올해"), ("2025", "작년")] and years["value"] == "2025"
    assert p["title"] == "작년 손익" and "국내주식 실현손익 ▲ +10,000원 (과세 아님)" in shown(p)
    q = page("stock/pnl", year="2026")  # 사람이 고른 올해는 그대로 — 빈 카드
    assert q["title"] == "올해 손익" and [n["text"] for n in _texts(q, "text")] == ["올해 판 주식이 없어요"]


def test_pnl_screen_without_sales_is_one_empty_card(svc, page, toss):  # noqa: F811
    p = page("stock/pnl")  # 기본 시험 거래내역은 산 기록뿐
    [years] = _texts(p, "chips")
    assert [x["label"] for x in years["options"]] == ["올해"]
    assert [n["text"] for n in _texts(p, "text")] == ["올해 판 주식이 없어요"]


def test_pnl_screen_shows_the_stock_error(svc, page, toss):  # noqa: F811
    toss.override["/api/v1/transactions"] = lambda r: httpx.Response(500, json={"error": {"code": "x", "message": "x"}})
    p = page("stock/pnl")
    assert [n["variant"] for n in _texts(p, "empty_state")] == ["error"]


# ---- 취소·가격 정정 초안(6번) ---------------------------------------------------------


def _open(toss, oid="TOSS-OPEN", **kw):
    toss.add_mock(oid, **kw)
    toss.override[f"/api/v1/orders/{oid}/modify"] = lambda r: toss.answer(r)


def test_modify_draft_confirm_sends_once_to_modify(client, svc, desk, toss, me):  # noqa: F811
    _open(toss)  # 가나전자 매수 2주 77,000원 · 안 채워짐
    toss.answer = lambda r: httpx.Response(200, json={"result": {"orderId": "TOSS-NEW"}})
    o = desk.draft_modify(me, "TOSS-OPEN", "76500")
    assert (o.kind, o.status, o.title, o.text) == ("modify", "waiting", "가격 정정 확인", "가나전자 매수 가격 정정\n77,000원 → 76,500원 · 2주")
    assert (o.side, o.quantity, o.price, o.orig_order_id) == ("BUY", "2", "76500", "TOSS-OPEN")
    with client.app.state.db.open() as s:
        done = desk.confirm(s, me, o.id, o.digest, {"sig": "x"}, origin(me), Yes())
    assert (done.status, done.toss_order_id) == ("accepted", "TOSS-NEW")
    [sent] = toss.sent()
    assert sent.url.path == "/api/v1/orders/TOSS-OPEN/modify" and json.loads(sent.content) == {"orderType": "LIMIT", "price": "76500", "quantity": "2"}
    with client.app.state.db.open() as s:  # 둘째 확인은 아무것도 하지 않는다
        desk.confirm(s, me, o.id, o.digest, {"sig": "x"}, origin(me), Yes())
    assert len(toss.sent()) == 1


def test_modify_without_approval_sends_nothing(client, svc, desk, toss, me):  # noqa: F811
    _open(toss)
    o = desk.draft_modify(me, "TOSS-OPEN", "76500")
    with client.app.state.db.open() as s, pytest.raises(StockError):
        desk.confirm(s, me, o.id, o.digest, {"sig": "x"}, origin(me))
    assert toss.sent() == [] and desk.get(me, o.id).status == "waiting"


@pytest.mark.parametrize("kw,price,code", [({}, "77000", "bad_price"), ({}, "76500.5", "bad_price"), ({}, "120000", "limit"), ({}, "abc", "bad_price"),
                                           ({"orderType": "MARKET", "price": None}, "76500", "not_limit"), ({"status": "FILLED"}, "76500", "not_open"),
                                           ({"quantity": "2000"}, "76500", "high_value")])
def test_bad_modify_drafts_are_refused(svc, desk, toss, me, kw, price, code):  # noqa: F811
    _open(toss, **kw)
    with pytest.raises(StockError) as e:
        desk.draft_modify(me, "TOSS-OPEN", price)
    assert e.value.code == code


def test_us_modify_sends_price_only(client, svc, desk, toss, me):  # noqa: F811
    _open(toss, "TOSS-US", symbol="ALFA", currency="USD", price="190.1", quantity="3")
    o = desk.draft_modify(me, "TOSS-US", "189.55")
    assert o.text == "알파 매수 가격 정정\n$190.10 → $189.55 · 3주"
    with client.app.state.db.open() as s:
        desk.confirm(s, me, o.id, o.digest, {"sig": "x"}, origin(me), Yes())
    assert json.loads(toss.sent()[0].content) == {"orderType": "LIMIT", "price": "189.55"}  # 미국은 수량을 넣지 않는다(토스 문서)


def test_nova_cancel_and_modify_are_drafts_on_the_confirm_screen(svc, desk, toss, me, page):  # noqa: F811
    _open(toss)
    m = stock_nova.run(svc, me, "draft_modify", {"order_id": "TOSS-OPEN", "price": "76500"})
    c = stock_nova.run(svc, me, "draft_cancel", {"order_id": "TOSS-OPEN"})
    assert m["open"] == {"route": "stock/confirm", "params": {"id": m["id"]}} and m["made_on"] == "nova" and m["status"] == "waiting"
    assert c["open"] == {"route": "stock/confirm", "params": {"id": c["id"]}} and c["made_on"] == "nova"
    assert toss.sent() == []
    home = shown(page("stock"))
    assert "가나전자 매수 가격 정정" in home and "77,000원 → 76,500원 · 2주" in home and "가나전자 매수 2주 취소" in home
    p = page("stock/confirm", id=m["id"])
    text_ = shown(p)
    for x in ("가나전자 매수 가격 정정", "77,000원 → 76,500원 · 2주", "정정하면 토스에 새 주문 번호로 남아요.", "노바가 적은 초안이에요. 맞지 않으면 버려 주세요.",
              "지문으로 정정 1건 보내기", "버리기"):
        assert x in text_, x
    assert stock_nova.run(svc, me, "draft_modify", {"order_id": "NOPE!", "price": "1"})["ok"] is False
