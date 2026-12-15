"""주식 화면(LEADER-1081, UX-314, DV-1818). 가짜 토스 서버로만 돈다."""

import asyncio
import json
import sqlite3
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from stock_fixtures import (
    BIG, EMPTY, HOLDINGS, LONG, MILLIONS, NOW, PHONE, SIX, ScreenBroker, add_listings, add_phone, clear_memory, holding, make_stock, overview, set_order,
)
from test_messaging import auth, client, push  # noqa: F401
from test_stock import B, ID, ID2, SECRET, SECRET2, me  # noqa: F401
from test_stock_orders import Yes, boom, error, session
from test_stock_phone import act, menu  # noqa: F401
from test_ui import walk
from test_user_id_reuse import invite
from test_ws_lifetime import login

from moonlet_server.stock import errors
from moonlet_server.ui.chat_ui import CHAT_UI_ACTIONS
from moonlet_server.ui.registry import ACTIONS, SCREENS
from moonlet_server.ui.screens import stock as stock_ui
from moonlet_server.ui.screens import stock_text as t
from moonlet_server.ui.screens.stock_nova import market_status

ROUTES = {r for r in SCREENS if r == "stock" or r.startswith("stock/")}


@pytest.fixture(autouse=True)
def _fresh():
    clear_memory()


@pytest.fixture
def toss():
    return ScreenBroker()


@pytest.fixture
def clock():
    return [NOW]


@pytest.fixture
def svc(client, toss, clock, me):  # noqa: F811
    s = make_stock(client.app, toss, clock)
    s.register(me, ID, SECRET)
    yield s
    s.close()


@pytest.fixture
def desk(svc):
    return svc.orders_desk


@pytest.fixture
def phone(client, svc, me):  # noqa: F811
    return add_phone(client.app, me)


@pytest.fixture
def page(client, auth):  # noqa: F811
    def go(route, who=auth, platform="android", version=38, device=PHONE, code=200, **params):
        headers = who["headers"] | {"X-Moonlet-UI": str(version), "X-Moonlet-Client": f"{platform}/117/{device}"}
        r = client.post("/api/ui/screen", json={"route": route, "params": {k: str(v) for k, v in params.items()}}, headers=headers)
        assert r.status_code == code, r.text
        return r.json()

    return go


@pytest.fixture
def tap(client, auth):  # noqa: F811
    def go(route, name, params=None, form=None, code=200, who=auth, platform="android", version=38, **args):
        headers = who["headers"] | {"X-Moonlet-UI": str(version), "X-Moonlet-Client": f"{platform}/117/{PHONE}"}
        body = {"route": route, "params": params or {}, "action": name, "args": args, "form": form or {}}
        r = client.post("/api/ui/action", json=body, headers=headers)
        assert r.status_code == code, r.text
        return r.json().get("effects", r.json())

    return go


def shown(p):
    """화면에 보이는 글 모두."""
    out = []
    for n in walk([p["body"], p.get("actions") or []]):
        out += [n[k] for k in ("text", "headline", "supporting", "label", "title") if isinstance(n.get(k), str)]
    return "\n".join(out)


def find_button(p, label):
    return next((n for n in walk(p["body"]) if n.get("type") == "button" and n["label"] == label), None)


def colors(p, value):
    return {n.get("color") for n in walk(p["body"]) if n.get("type") == "text" and n.get("text") == value}


def rendered(effects):
    [e] = [e for e in effects if e["type"] == "render"]
    return e["screen"]


# ---- 글자 ----


@pytest.mark.parametrize("value,cur,want", [("75100", "KRW", "▲ +75,100"), ("-38000", "KRW", "▼ −38,000"), ("0", "KRW", "0"), (None, "KRW", "못 받음"),
                                            ("20.31", "USD", "▲ +20.31"), ("-1.42", "USD", "▼ −1.42"), ("0.4", "KRW", "0")])
def test_profit_text(value, cur, want):
    assert t.signed(value, cur) == want


def test_number_text():
    assert (t.money("2759500", "KRW"), t.money("712.1", "USD"), t.money("0.1234", "USD"), t.money(None, "KRW")) == ("2,759,500원", "$712.10", "$0.1234", "못 받음")
    assert (t.count("12"), t.count("0.3527"), t.count("1200"), t.count("100.0")) == ("12주", "0.3527주", "1,200주", "100주")
    assert (t.percent("0.028"), t.percent("-0.0629"), t.percent("0"), t.percent(None)) == ("+2.8%", "−6.3%", "0.0%", "")
    assert (t.tint("1"), t.tint("-1"), t.tint("0"), t.tint(None)) == ("danger", "info", "text_muted", "text_muted")


@pytest.mark.parametrize("status,filled,want", [
    ("PENDING", "0", "안 채워짐"), ("PENDING", "1", "일부 채워짐(3주 중 1주)"), ("PARTIAL_FILLED", "1", "일부 채워짐(3주 중 1주)"), ("FILLED", "3", "채워짐"),
    ("CANCELED", "0", "취소됨"), ("CANCELED", "2", "2주 채워진 뒤 취소"), ("REJECTED", "0", "거부됨"), ("REJECTED", "1", "거부됨(1주 채워짐)"),
    ("REPLACED", "0", "고쳐서 다시 낸 주문"), ("CANCEL_REJECTED", "0", "취소가 안 됐어요"), ("REPLACE_REJECTED", "0", "고치기가 안 됐어요"),
    ("SOMETHING_NEW", "0", "상태를 모르겠어요(토스 앱에서 확인)"), (None, None, "상태를 모르겠어요(토스 앱에서 확인)")])
def test_order_state_text(status, filled, want):
    assert t.order_state({"status": status, "quantity": "3", "execution": {"filledQuantity": filled}}) == want


# ---- 홈 ----


def test_home_without_key_is_only_the_empty_state(client, page, me):  # noqa: F811
    s = make_stock(client.app, ScreenBroker(), [NOW])
    p = page("stock")
    assert [n["type"] for n in p["body"]] == ["empty_state"] and p["actions"] == []  # ⋮도 없다
    assert p["body"][0]["button"]["action"]["route"] == "stock/key/edit"
    for route in ("stock/find", "stock/orders", "stock/key"):
        assert page(route)["body"][0]["type"] == "empty_state"
    s.close()


def test_home_order_values_and_colors(svc, toss, page):
    toss.add_mock()
    p = page("stock")
    text_ = shown(p)
    # UX-335 1절: 요약 → 지수 칸 → 보유 먼저 → 비중 도넛 → 진행 중 주문(아래로 내림) → 기준 시각
    order = ["총자산 · 원화로 환산", "3,756,468원", "원화 2,759,500원 · 살 수 있는 돈 1,240,000", "달러 $712.12 · 살 수 있는 돈 $356.20", "코스피", "원/달러",
             "국내 정규장 · 오후 3:30까지 · 미국 데이마켓 · 오후 4:50까지", "시장 ›", "국내 3종목", "미국 2종목", "보유 비중", "진행 중 주문", "가나전자 매수 2주",
             "오후 2:31 기준"]
    assert [text_.index(x) for x in order] == sorted(text_.index(x) for x in order)
    # 총자산 = 원화 + 달러 × 1,400 · 오늘 % = 오늘 ÷ 어제 총자산 · 총 손익 % = 손익 ÷ 원금(모두 원화 환산)
    for x in ("▲ +10,312 오늘 (+0.28%)", "총 손익 ▲ +103,534 (+2.8%)", "2,612.34", "▲ 0.45%", "743.21", "▼ 0.49%", "1,400.00", "12주 · 평균 71,200 · 비중 25%",
              "0.3527주 · 평균 $410.00 · 비중 5%", "41,000 · 비중 34%", "▲ +87,600 (+10.3%)", "▼ −2.79 (−1.9%)", "77,000원 · 오후 1:12 · 안 채워짐"):
        assert x in text_, x
    assert "종목 찾기" not in [n.get("label") for n in walk(p["body"])]  # 본문 단추는 앱 바 돋보기로(UX-335 1절)
    assert colors(p, "▲ +10,312 오늘 (+0.28%)") == colors(p, "▲ 0.45%") == {"danger"}
    assert colors(p, "▼ 0.49%") == colors(p, "▼ −38,000 (−6.3%)") == {"info"}
    index = next(n for n in p["body"] if n.get("click", {}).get("route") == "stock/market")  # 지수 칸을 누르면 시장
    assert "코스닥" in shown({"body": [index]})
    donut = next(n for n in walk(p["body"]) if n.get("type") == "chart")
    assert donut["kind"] == "donut" and donut["labels"] == ["마바금융", "가나전자", "알파", "다라바이오", "베타"]  # 큰 순
    # 만원·소수 한 자리(#941) — 값 글이 짧아 이름 칸이 넓다
    assert donut["series"][0]["values"] == [125.6, 94.2, 79.8, 56.2, 19.9] and donut["unit"] == "만원"
    search, *_, more = p["actions"]  # [돋보기][노바][⋮] — ⋮은 맨 오른쪽(LEADER-1141)
    assert (search["description"], search["action"]["name"]) == ("종목 찾기", "open_find")
    # AI 리포트는 맨 아래 — 다른 PR이 더한 줄('올해 손익') 뒤(LEADER-1356, UP-405 A). 주식 홈 본문에는 아무것도 더하지 않는다
    # 가격 알림·일정은 주문 내역 아래(UX-430 확인 방법의 순서, LEADER-1354 8·10번)
    assert [n["headline"] for n in walk(more["action"]["body"]) if n.get("type") == "list_item"] == ["시장", "거래내역", "올해 손익", "주문 내역", "가격 알림", "일정",
                                                                                                    "주문용 휴대폰", "증권 키", "AI 리포트"]
    [pnl_row] = [n for n in walk(more["action"]["body"]) if n.get("headline") == "올해 손익"]  # UP-400 안 A
    assert pnl_row["action"]["route"] == "stock/pnl"
    assert p["bg"] == "bg_grouped" and "refresh" not in p  # 스스로 새로 받지 않는다(계좌 조회 초당 1번)
    assert "휴대폰을 등록" not in text_  # 홈에는 등록 줄이 없다(UP-319 A)


def test_home_held_row_today_line(svc, page):
    """보유 줄 오른쪽 셋째 줄 '오늘 ▲ +1.6%'(#963): 오름 빨강 · 내림 파랑 · 0 회색 · 값 없으면 줄 없음."""
    p = page("stock")
    rows = {n["headline"]: n for n in walk(p["body"]) if n.get("type") == "list_item" and n.get("action", {}).get("route") == "stock/item"}
    lines = {name: [(c["text"], c["style"], c["color"], c["align"]) for c in row["trailing"]["children"]] for name, row in rows.items()}
    assert lines["가나전자"][2] == ("오늘 ▲ +1.6%", "body_small", "danger", "end")
    assert lines["다라바이오"][2] == ("오늘 ▼ −1.3%", "body_small", "info", "end")
    assert lines["알파"][2] == ("오늘 0.0%", "body_small", "text_muted", "end")
    assert len(lines["마바금융"]) == 2  # dailyProfitLoss가 없으면 지금 모양 그대로
    assert [x[0] for x in lines["가나전자"][:2]] == ["942,000원", "▲ +87,600 (+10.3%)"]  # 위 두 줄은 그대로


def test_home_held_row_today_line_unreadable_rate():
    """rate를 못 읽으면(빈 글자·None) 셋째 줄을 넣지 않는다."""
    for daily in ({"amount": "100", "rate": None}, {"amount": "100", "rate": "x"}, None):
        x = holding("000001", "가나전자", "KR", "1", "1", "1", "1", "0", "0") | {"dailyProfitLoss": daily}
        assert len(stock_ui._held_row(x)["trailing"]["children"]) == 2, daily


def test_home_share_donut_long_names_and_small_value(svc, toss, page):
    """긴 이름(8자)도 그대로 보내고, 5천 원 아래 보유도 0이 아닌 조각으로 남는다(#941)."""
    toss.held = LONG
    donut = next(n for n in walk(page("stock")["body"]) if n.get("type") == "chart")
    assert donut["labels"] == ["삼성바이오로직스", "가나전자", "에스케이하이닉스", "사아중공업"]
    assert donut["series"][0]["values"] == [162.4, 94.2, 53.0, 0.4] and donut["unit"] == "만원"


def chart_percents(values):
    """앱 ChartMath.chartPercents를 그대로 옮긴 것 — 도넛에 앱이 적는 % 글."""
    import math
    total = sum(v for v in values if v > 0)
    exact = [v / total * 100 if v > 0 else 0.0 for v in values]
    whole = [math.floor(e + 1e-9) for e in exact]
    for i in sorted((i for i in range(len(exact)) if exact[i] > 0), key=lambda i: -(exact[i] - whole[i]))[:100 - sum(whole)]:
        whole[i] += 1
    return ["1% 미만" if exact[i] > 0 and whole[i] == 0 else f"{whole[i]}%" for i in range(len(values))]


def row_weights(p):
    """보유 종목 줄 이름 → '비중' 뒤 글."""
    return {n["headline"]: n["supporting"].split("비중 ")[1] for n in walk(p["body"]) if n.get("type") == "list_item" and "비중" in (n.get("supporting") or "")}


@pytest.mark.parametrize("held,want", [
    (LONG, {"삼성바이오로직스": "53%", "가나전자": "30%", "에스케이하이닉스": "17%", "사아중공업": "1% 미만"}),
    (HOLDINGS, {"마바금융": "34%", "가나전자": "25%", "알파": "21%", "다라바이오": "15%", "베타": "5%"}),
])
def test_row_weight_matches_donut(svc, toss, page, held, want):
    """보유 줄 비중 = 도넛 %(최대 나머지 방식, 합 100) · 작은 종목은 '1% 미만' · '비중'과 숫자는 안 갈리는 띄어쓰기(#953)."""
    toss.held = held
    p = page("stock")
    donut = next(n for n in walk(p["body"]) if n.get("type") == "chart")
    rows = row_weights(p)
    assert dict(zip(donut["labels"], chart_percents(donut["series"][0]["values"]))) == want == {k: v.replace(" ", " ") for k, v in rows.items()}
    assert not any(" " in v for v in rows.values())  # '1% 미만' 안도 안 갈리는 띄어쓰기
    assert sum(int(v.rstrip("%")) for v in want.values() if v != "1% 미만") == 100
    assert "비중 " not in shown(p)  # 보통 띄어쓰기로 갈리지 않는다


def test_row_weight_with_rest_slice():
    """일곱 종목이면 도넛은 큰 다섯 + '기타' — 큰 다섯은 조각 %와 같고, 나머지 둘은 '기타' %를 나눠 가진다(#953)."""
    items = [holding(f"{i:06d}", f"종목{i}", "KR", "1", "1", "1", str(v), "0", "0") for i, v in enumerate([400000, 250000, 150000, 90000, 60000, 35000, 15000])]
    got = stock_ui._shares(items, None)
    slices = chart_percents([40.0, 25.0, 15.0, 9.0, 6.0, 5.0])  # 큰 다섯 + 기타(3.5 + 1.5)
    assert [got[f"{i:06d}"] for i in range(5)] == slices[:5]
    assert [got["000005"], got["000006"]] == ["4%", "1%"] and slices[5] == "5%"

def test_home_big_amounts_stay_one_line_each(svc, toss, page):
    """요약 카드는 줄마다 한 값이라 큰 금액도 칸이 넘치지 않는다(#890의 세 칸 대신, UX-335 1-4). 달러가 없으면 '총자산'."""
    toss.held = BIG
    p = page("stock")
    summary = p["body"][0]["children"]
    assert [n.get("text") for n in summary[:4]] == ["총자산", "1,284,750,000원", "▼ −2,140,000 오늘 (−0.17%)", "총 손익 ▲ +123,456,700 (+10.6%)"]
    assert [n.get("style") for n in summary[:4]] == ["label_medium", "headline_small", "body_medium", "body_small"]
    assert not any(n.get("type") == "chart" for n in walk(p["body"]))  # 1종목이면 비중 도넛 없음


def test_ten_letter_values_wrap_by_cell(svc, toss, page):
    """10~11자 값이 있으면 칸이 글 폭만큼 쓰고 칸째 다음 줄로(#920) — 종목 '내 보유'. 9자 이하는 같은 폭 세 칸."""
    def check(f, wrap):
        assert f["type"] == "row" and len(f["children"]) == 3 and f["width"] == "fill"
        assert (f.get("wrap"), f["spacing"], f.get("align")) == ((True, "md", None) if wrap else (None, "sm", "top"))
        assert [c.get("weight") for c in f["children"]] == ([None] * 3 if wrap else [1] * 3)

    for held, wrap in ((HOLDINGS, False), (SIX, True)):
        toss.held = held
        check(mine_card(page("stock/item", symbol="000001"))[1], wrap)


def test_home_without_holdings_shows_money(svc, toss, page):
    toss.held = EMPTY
    toss.power["USD"] = "0"
    p = page("stock")
    text_ = shown(p)
    assert "가진 주식이 없어요." in text_ and "1,240,000" in text_ and "달러 $" not in text_ and "못 받음" not in text_
    assert not any(n.get("type") == "chart" for n in walk(p["body"]))  # 도넛 없음


def test_home_shows_only_what_failed(svc, toss, page):
    toss.override["/api/v1/buying-power"] = lambda r: httpx.Response(500)
    toss.override["/api/v1/market-calendar/US"] = lambda r: httpx.Response(500)
    text_ = shown(page("stock"))
    assert "2,759,500원" in text_ and "미국 · 못 받음" in text_ and text_.count("못 받음") == 3
    toss.override["/api/v1/holdings"] = lambda r: httpx.Response(500)
    p = page("stock")
    assert p["body"][0]["type"] == "empty_state" and p["body"][0]["text"] == errors.MSG_UNAVAILABLE and p["actions"]


def test_home_calls_calendar_and_fx_one_at_a_time_and_keeps_them(svc, toss, page, me):  # noqa: F811
    """issue #949: 장 운영 구간·환율은 나란히 부르면 429가 잦았다 — 홈 한 번에 차례로, 다시 열면 든 값(노바 market_status도)."""
    paths = ("market-calendar/KR", "market-calendar/US", "exchange-rate")
    lock, busy, most = threading.Lock(), [0], [0]

    def watch(old):
        def go(r):
            with lock:
                busy[0] += 1
                most[0] = max(most[0], busy[0])
            time.sleep(0.05)
            try:
                return old(r)
            finally:
                with lock:
                    busy[0] -= 1
        return go

    for path in paths:
        toss.override["/api/v1/" + path] = watch(toss.override["/api/v1/" + path])
    calls = lambda: [r.url.path.removeprefix("/api/v1/") for r in toss.seen if r.url.path.removeprefix("/api/v1/") in paths]  # noqa: E731
    text_ = shown(page("stock"))
    assert "못 받음" not in text_ and most[0] == 1
    assert sorted(calls()) == ["exchange-rate", "exchange-rate", "market-calendar/KR", "market-calendar/US"]  # 지금·하루 전 환율
    page("stock")
    market_status(svc, me)
    assert len(calls()) == 4


@pytest.mark.parametrize("answer,message,label", [
    (lambda r: error(403, "access_denied"), errors.MSG_IP, "다시 보기"), (lambda r: error(401, "invalid_client"), errors.MSG_BAD_KEY, "새 키로 바꾸기"),
    (lambda r: error(503, "maintenance"), errors.MSG_MAINTENANCE, None), (lambda r: error(429, "x-limit"), errors.MSG_RATE, None)])
def test_home_when_toss_refuses(svc, toss, page, answer, message, label):
    for path in ("holdings", "buying-power"):
        toss.override["/api/v1/" + path] = answer
    p = page("stock")
    state = next(n for n in walk(p["body"]) if n.get("type") == "empty_state")
    assert state["text"] == message and (state.get("button") or {}).get("label") == label
    assert ("서버 주소" in shown(p)) == (message == errors.MSG_IP)


def test_home_unknown_orders_come_first(client, svc, toss, desk, page, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, status="unknown", sent_ms=NOW)
    p = page("stock")
    assert p["body"][0]["color"] == "status_human_bg" and p["body"][0]["click"]["params"] == {"id": str(o.id)}
    assert "확인 필요 1건 ›" in shown(p) and "풀 때까지 이 종목 매수를 새로 낼 수 없어요(매도는 될 수 있어요)" in shown(p)


# ---- 부작용 없음 · 권한 ----


def every_screen(client, toss, desk, me):  # noqa: F811
    """주식 화면마다 그릴 params."""
    toss.add_mock()
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    u = desk.draft(me, "sell", "000001", 3, price="78000")
    set_order(client.app, u.id, status="unknown", sent_ms=NOW)
    m = client.app.state.stock.mandates.draft(me, "000001", "sell", "10", "70000", None, "3", "800000", "2026-12-31", "12월까지 팔아")  # 노바 위임장(DV-2436)
    alert = client.app.state.stock.alerts.make(me, "000001", "above", "80000")
    out = [("stock", {}), ("stock/mandate", {"id": m.id}), ("stock/find", {}), ("stock/item", {"symbol": "000001"}), ("stock/order", {"symbol": "000001", "side": "buy"}),
           ("stock/order", {"symbol": "000001", "side": "sell"}), ("stock/confirm", {"id": o.id}), ("stock/orders", {}), ("stock/orders/one", {"id": "TOSS-OPEN"}),
           ("stock/unknown", {"id": u.id}), ("stock/key", {}), ("stock/key/edit", {}), ("stock/device", {}),
           ("stock/market", {}), ("stock/sector", {"id": "10", "name": "전기·전자"}), ("stock/history", {}),
           ("stock/pnl", {}),  # 올해 손익(LEADER-1354 5번)
           ("stock/report", {}), ("stock/report/one", {"symbol": "000001"}), ("stock/watch", {}),  # AI 리포트(LEADER-1356)
           # 2차(LEADER-1354 6·8·10번): 정정 모드 · 가격 알림 목록·만들기·고치기 · 일정(달력·날짜별 목록, 알림이 연 날)
           ("stock/order", {"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}), ("stock/alerts", {}),
           ("stock/alerts/edit", {"symbol": "000001"}), ("stock/alerts/edit", {"id": alert.id}), ("stock/schedule", {}),
           ("stock/schedule", {"day": "2026-12-17"})]
    assert {r for r, _ in out} == ROUTES
    return out


def test_drawing_every_screen_changes_nothing(client, svc, toss, desk, phone, page, tmp_path, me):  # noqa: F811
    stock_ui._FINDS.put((me,), "가나")
    screens = every_screen(client, toss, desk, me)
    dump = lambda: [x for x in sqlite3.connect(tmp_path / "test.db").iterdump() if "stock_" in x]  # noqa: E731
    before, posts = dump(), [r for r in toss.seen if r.method != "GET"]
    for route, params in screens:
        for kw in ({}, {"platform": "desktop"}, {"version": 37}):
            page(route, **kw, **params)
    assert dump() == before and [r for r in toss.seen if r.method != "GET"] == posts
    assert not toss.gets("/api/v1/stocks/all")  # 종목 목록 받기도 그리는 길에 없다


def test_confirm_screen_never_asks_toss(svc, toss, desk, phone, page, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    toss.seen.clear()
    page("stock/confirm", id=o.id)
    page("stock/find")
    assert toss.seen == []


def test_without_the_role_every_screen_and_action_is_403(client, svc, toss, desk, auth, page, tap, me):  # noqa: F811
    invite(client, auth, B)
    who = login(client, B)
    for route, params in every_screen(client, toss, desk, me):
        page(route, who=who, code=403, **params)
    for route, name in ACTIONS:
        if route in ROUTES:
            tap(route, name, who=who, code=403)
    menus = [m["key"] for m in client.get("/api/me", headers=who["headers"]).json()["menus"]]
    assert "stock" not in menus and "stock" in [m["key"] for m in client.get("/api/me", headers=auth["headers"]).json()["menus"]]


def test_other_persons_orders_are_not_shown(client, svc, toss, desk, auth, menu, page, tap, me):  # noqa: F811
    b = invite(client, auth, B)
    menu.update({me, b})
    who = login(client, B)
    svc.register(b, ID2, SECRET2)
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    for route in ("stock/confirm", "stock/unknown"):
        assert page(route, who=who, code=400, id=o.id)["detail"] == errors.MSG_NO_ORDER
    tap("stock/confirm", "discard", who=who, code=400, id=o.id)
    tap("stock/unknown", "close", who=who, code=400, id=o.id)
    assert desk.get(me, o.id).status == "waiting"
    # 노바 위임장도 남의 것은 안 보이고 철회·서명도 못 한다(DV-2436)
    m = svc.mandates.draft(me, "000001", "sell", "10", "70000", None, "3", "800000", "2026-12-31", "12월까지 팔아")
    assert page("stock/mandate", who=who, code=400, id=m.id)["detail"] == errors.MSG_NO_MANDATE
    tap("stock/mandate", "end", who=who, code=400, id=m.id)
    assert tap("stock/mandate", "sign_begin", who=who, version=42, id=m.id, digest=m.digest) == [{"type": "reload"}]  # 서명 명령이 안 내려간다
    assert svc.mandates.get(me, m.id).status == "draft"


def test_stock_key_command_is_never_in_a_screen(client, svc, toss, desk, phone, page, me):  # noqa: F811
    for route, params in every_screen(client, toss, desk, me):
        assert not [n for n in walk(page(route, **params)) if n.get("type") == "stock_key"], route
    assert not [a for a in CHAT_UI_ACTIONS if "stock" in str(a)]


# ---- 찾기 · 종목 ----


def test_find_uses_the_saved_list_only(client, svc, toss, page, tap, me):  # noqa: F811
    toss.seen.clear()
    assert "종목 목록을 받는 중이에요" in shown(rendered(tap("stock/find", "find", form={"q": "가나"})))
    add_listings(client.app)
    p = rendered(tap("stock/find", "find", form={"q": "가나"}))
    assert "찾은 종목 2개" in shown(p) and "000001 · 국내" in shown(p)
    assert "한글·영문 이름이나 코드" in shown(rendered(tap("stock/find", "find", form={"q": "Gamma"})))
    # 영문 회사 이름으로도 찾는다(SEC 회사 목록, LEADER-1354 2번) — 화면 모양은 그대로, 한글 이름 줄로 보인다
    add_listings(client.app, (("ALFA", "알파"), ("ALFB", "알파비")))
    toss.override["/files/company_tickers.json"] = lambda r: httpx.Response(200, json={
        "0": {"cik_str": 1111, "ticker": "ALFA", "title": "Alfa Robotics Inc."}, "1": {"cik_str": 2222, "ticker": "ALFB", "title": "Big Robotics Holdings Corp"}})
    client.app.state.stock.info._memo.clear()  # 위 "Gamma"가 받아 둔 SEC 목록을 버린다
    p = rendered(tap("stock/find", "find", form={"q": "robotics"}))
    assert "찾은 종목 2개" in shown(p) and shown(p).index("ALFA · ") < shown(p).index("ALFB · ")  # 짧은 영문 이름 먼저
    page("stock")  # 홈이 본 보유가 '가진 종목'이 된다
    assert "가진 종목" in shown(page("stock/find")) and "다라바이오" in shown(page("stock/find"))


def test_opening_find_gets_the_list_in_the_background(svc, tap, monkeypatch, me):
    import threading
    done = threading.Event()
    monkeypatch.setattr(svc, "refresh_listings", lambda user_id: user_id == me and done.set())
    assert tap("stock", "open_find") == [{"type": "navigate", "route": "stock/find", "params": {}}]
    assert done.wait(5)


def test_item(svc, toss, page):
    p = page("stock/item", symbol="000001")
    text_ = shown(p)
    for x in ("000001 · 국내 · 원화", "78,500원", "▲ +1,200 (+1.6%)", "하한가 · 상한가\n54,600 · 101,400", "토스 앱과 조금 다를 수 있어요", "12주", "71,200",
              "+10.3%"):
        assert x in text_, x
    sell, buy = find_button(p, "매도"), find_button(p, "매수")
    assert sell["weight"] == buy["weight"] == 1 and sell["variant"] == "outlined" and "enabled" not in sell
    assert buy["action"] == {"type": "navigate", "route": "stock/order", "params": {"symbol": "000001", "side": "buy"}}


def mine_card(p):
    """종목 화면의 '내 보유' 카드 안."""
    return next(n for n in p["body"] if n["type"] == "card" and n["children"][0].get("text") == "내 보유")["children"]


def test_item_big_amounts_become_three_lines(svc, toss, page):
    """홈 요약과 같은 규칙(#890) — 11자를 넘으면 이름 왼쪽·값 오른쪽 세 줄, %는 손익 아래 줄."""
    mine = lambda symbol: mine_card(page("stock/item", symbol=symbol))  # noqa: E731
    toss.held = MILLIONS
    title, facts = mine("000001")
    assert title["text"] == "내 보유" and facts["type"] == "column"
    assert [[r["children"][0]["text"], *(v["text"] for v in r["children"][1]["children"])] for r in facts["children"]] == [
        ["수량", "1,200주"], ["평균", "68,212"], ["손익", "▲ +12,345,678", "+15.1%"]]
    assert {(v["align"], v["color"]) for v in facts["children"][2]["children"][1]["children"]} == {("end", "danger")}
    toss.held = BIG
    assert mine("000009")[1]["type"] == "column"
    for held, pnl in ((HOLDINGS, "▲ +87,600"), (SIX, "▲ +123,456")):
        toss.held = held
        facts = mine("000001")[1]
        assert facts["type"] == "row" and [v["text"] for v in facts["children"][2]["children"]][:2] == ["손익", pnl]


def test_item_below_one_share_cannot_be_sold(svc, toss, page):
    p = page("stock/item", symbol="BETA")
    assert find_button(p, "매도")["enabled"] is False and "enabled" not in find_button(p, "매수")
    assert "앱에서는 1주 단위만 사고팔 수 있어요. 소수점 주식은 토스증권 앱에서 팔아 주세요." in shown(p)
    toss.held = overview([holding("BETA", "베타", "US", "2.3527", "410", "402.1", "946.02", "-18.6", "-0.0193")])
    toss.sellable = "2.3527"
    assert "enabled" not in find_button(page("stock/item", symbol="BETA"), "매도")
    assert "앱에서 팔 수 있는 수량 2주(소수점 0.3527주는 토스 앱에서)" in shown(page("stock/order", symbol="BETA", side="sell"))


def test_item_unknown_or_bad_symbol(svc, page):
    assert page("stock/item", symbol="NOPE")["body"][0]["text"] == errors.MSG_NO_STOCK
    page("stock/item", symbol="A,B", code=400)


# ---- 주문 입력 ----

BUY = {"symbol": "000001", "side": "buy"}


def test_order_input_keeps_values_and_hides_price_for_market(svc, phone, page, tap):
    p = rendered(tap("stock/order", "preview", BUY, {"type": "MARKET", "qty": "3", "price": "78,000"}))
    assert [n["id"] for n in walk(p["body"]) if n.get("type") == "text_field"] == ["qty"]
    p = page("stock/order", **BUY)
    assert next(n for n in walk(p["body"]) if n.get("id") == "qty")["value"] == "3"
    p = rendered(tap("stock/order", "preview", BUY, {"type": "LIMIT", "qty": "3", "price": "78,000"}))
    assert next(n for n in walk(p["body"]) if n.get("id") == "price")["value"] == "78000"
    assert "1주 단위로만 적을 수 있어요." in shown(p) and "여기서는 주문이 나가지 않아요." in shown(p) and "살 수 있는 돈 1,240,000원" in shown(p)
    assert page("stock/order", symbol="000002", side="buy") and "78000" not in json.dumps(page("stock/order", symbol="000002", side="buy"))


@pytest.mark.parametrize("form,message", [({"qty": "0.5"}, errors.MSG_QUANTITY), ({"qty": ""}, errors.MSG_QUANTITY), ({"qty": "3", "price": "x"}, errors.MSG_PRICE),
                                          ({"qty": "3", "price": "999999"}, errors.MSG_LIMIT), ({"qty": "30"}, errors.MSG_POWER)])
def test_blocked_draft_stays_on_the_input(svc, toss, phone, desk, tap, me, form, message):
    form = {"type": "LIMIT", "qty": "3", "price": "78000"} | form
    p = rendered(tap("stock/order", "draft", BUY, form))
    card = next(n for n in walk(p["body"]) if n.get("color") == "status_blocked_bg")
    assert card["children"][0]["text"] == f"■ {message}" and card["children"][0]["color"] == "danger"
    assert next(n for n in walk(p["body"]) if n.get("id") == "qty")["value"] == form["qty"] and desk.recent(me) == [] and toss.sent() == []


def test_draft_opens_the_confirm_screen(svc, toss, phone, desk, tap, me):
    [c] = tap("stock/order", "draft", BUY, {"type": "LIMIT", "qty": "3", "price": "78,000"})
    [o] = desk.recent(me)
    assert c == {"type": "navigate", "route": "stock/confirm", "params": {"id": str(o.id), "via": "input"}} and toss.sent() == []
    assert o.view["made_on"] == "android"


def test_high_value_needs_a_check_for_these_values(svc, toss, phone, desk, tap, page, me):
    toss.power["KRW"] = "900000000"
    form = {"type": "LIMIT", "qty": "1100", "price": "100000"}
    p = rendered(tap("stock/order", "draft", BUY, form))
    assert "110,000,000원 주문이 맞아요" in shown(p) and errors.MSG_HIGH_VALUE in shown(p) and desk.recent(me) == []
    p = rendered(tap("stock/order", "draft", BUY, form | {"qty": "1200", "high": True}))  # 값을 바꾸면 그 값으로 다시 묻는다
    assert "120,000,000원 주문이 맞아요" in shown(p) and desk.recent(me) == []
    rendered(tap("stock/order", "draft", BUY, form | {"qty": "1200", "high": "yes"}))
    tap("stock/order", "draft", BUY, form | {"qty": "1200", "high": True})
    [o] = desk.recent(me)
    assert o.view["high"] and "▲ 1억원 이상 주문이에요 · 금액 확인함" in shown(page("stock/confirm", id=o.id))


def test_unknown_order_blocks_the_same_side_on_the_input(client, svc, phone, desk, page, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, status="unknown", sent_ms=NOW)
    p = page("stock/order", **BUY)
    assert errors.MSG_PENDING in shown(p) and find_button(p, "확인 화면 보기")["enabled"] is False
    i = next(i for i, n in enumerate(p["body"]) if n.get("color") == "status_blocked_bg")  # 카드 · 단추 · 확인 화면 보기
    assert [n["label"] for n in p["body"][i + 1:i + 3]] == ["확인하러 가기", "확인 화면 보기"]
    assert p["body"][i + 1] | {"variant": "outlined", "width": "fill"} == p["body"][i + 1] and p["body"][i + 1]["action"]["params"] == {"id": str(o.id)}
    assert "enabled" not in find_button(page("stock/order", symbol="000001", side="sell"), "확인 화면 보기")


# ---- 기기 갈래 ----


def test_not_enrolled_phone_meets_enrolling_on_the_input(svc, page, tap):
    p = page("stock/order", **BUY)
    assert p["body"][0]["variant"] == "tinted" and "주문하려면 이 휴대폰을 등록해 주세요" in shown(p)
    assert find_button(p, "확인 화면 보기")["enabled"] is False and "여기서는 주문이 나가지 않아요." in shown(p)
    assert tap("stock/order", "to_device", BUY, {"type": "LIMIT", "qty": "7", "price": "78000"})[0]["route"] == "stock/device"
    assert next(n for n in walk(page("stock/order", **BUY)["body"]) if n.get("id") == "qty")["value"] == "7"  # 돌아오면 남아 있다
    tap("stock/order", "draft", BUY, {"type": "LIMIT", "qty": "7", "price": "78000"}, code=400)


def test_old_app_sees_update_instead_of_the_button(svc, toss, page, tap):
    toss.add_mock()
    p = page("stock/order", version=37, **BUY)
    assert find_button(p, "확인 화면 보기") is None and "주문하려면 앱을 업데이트해 주세요." in shown(p)
    p = page("stock/orders/one", version=37, id="TOSS-OPEN")
    assert find_button(p, "주문 취소")["enabled"] is False and "업데이트" in shown(p)
    tap("stock/order", "draft", BUY, {"qty": "1", "price": "78000"}, version=37, code=400)


@pytest.mark.parametrize("platform", ["desktop", "web", "ios"])
def test_other_platforms_look_but_do_not_order(svc, toss, phone, desk, page, tap, me, platform):
    toss.add_mock()
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    assert "지문으로" not in shown(page("stock/confirm", platform=platform, id=o.id))
    p = page("stock/device", platform=platform)
    assert "등록된 휴대폰" in shown(p) and find_button(p, "해제") and find_button(p, "이 휴대폰 등록하기") is None
    for route in ("stock", "stock/key", "stock/key/edit", "stock/orders"):
        page(route, platform=platform)


def test_remote_controlled_phone(client, svc, phone, page, monkeypatch, me):  # noqa: F811
    monkeypatch.setitem(client.app.state.hub._connections, PHONE, SimpleNamespace(user_id=me, rc_state={"enabled": True}))
    for route, params in (("stock/order", BUY), ("stock/device", {})):
        assert errors.APPROVAL_MESSAGES["remote_control"] in shown(page(route, **params))
    assert find_button(page("stock/order", **BUY), "확인 화면 보기")["enabled"] is False


# ---- 주문 확인: 상태마다 ----


def test_waiting_shows_everything(svc, toss, phone, desk, page, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="android")
    toss.seen.clear()
    p = page("stock/confirm", id=o.id)
    for x in ("매수", "가나전자 3주", "지정가 78,000원", "주문 금액", "234,000원", "종합매매", "국내 정규장 · 오후 3:30까지", "살 수 있는 돈", "1,240,000원",
              "오후 2:33까지 보낼 수 있어요. 지문을 대면 1건만 나가요."):
        assert x in shown(p), x
    assert p["title"] == "주문 확인" and p["refresh"] == 10 and toss.seen == []
    send = find_button(p, "지문으로 매수 1건 보내기")
    assert send["action"] == {"type": "call", "name": "approve_begin", "args": {"id": o.id, "digest": o.digest}} and "enabled" not in send
    assert find_button(p, "고치기")["variant"] == "text"


def test_waiting_sell_market_and_cancel(svc, toss, phone, desk, page, me):
    p = page("stock/confirm", id=desk.draft(me, "sell", "000001", 3, "MARKET").id)
    for x in ("매도", "시장가 — 체결 가격이 정해지지 않아요", "예상 금액", "약 235,500원", "기준 78,500원 · 오후 2:31", "팔 수 있는 수량", "12주"):
        assert x in shown(p), x
    toss.add_mock()
    p = page("stock/confirm", id=desk.draft_cancel(me, "TOSS-OPEN").id)
    for x in ("취소", "가나전자 매수 2주", "지정가 77,000원", "안 채워진 수량", "낸 시각", "오늘 오후 1:12", "종합매매", "국내 정규장 · 오후 3:30까지", "새 주문으로 남아요"):
        assert x in shown(p), x
    assert find_button(p, "지문으로 취소 1건 보내기")["variant"] == "danger" and find_button(p, "고치기") is None


def test_account_kind_is_asked_once_and_never_blocks(svc, toss, desk, me):
    assert desk.draft(me, "buy", "000001", 1, price="78000").view["account"] == "BROKERAGE" and len(toss.gets("/api/v1/accounts")) == 1  # 등록 때 한 번
    svc._kinds.clear()
    toss.override["/api/v1/accounts"] = lambda r: httpx.Response(500)
    assert desk.draft(me, "buy", "000001", 1, price="78000").view["account"] == ""


def test_frozen_values_are_in_the_digest(client, svc, desk, me):  # noqa: F811
    from moonlet_server.stock.approval import order_digest
    from test_stock_orders import row
    r = row(client, desk.draft(me, "buy", "000001", 3, price="78000").id)
    view = json.loads(r.view)
    assert view["room"] == "1240000" and view["session"] == ["regularMarket", "2026-11-25T15:30:00+09:00"]
    r.view = json.dumps(view | {"room": "9"})
    assert order_digest(r) != r.digest


def test_warnings_and_repeat(client, svc, toss, phone, desk, page, me):  # noqa: F811
    toss.kr = {"today": {"date": "2026-11-25"}}
    prev = desk.draft(me, "buy", "000001", 1, price="78000")
    set_order(client.app, prev.id, status="accepted", sent_ms=NOW - 9 * 60_000)
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    p = page("stock/confirm", id=o.id)
    card = next(n for n in walk(p["body"]) if n.get("color") == "warning_bg")
    assert [c["text"] for c in card["children"]] == ["▲ 지금은 장이 열리지 않은 시간이에요", "▲ 10분 안에 같은 종목 매수를 한 번 보냈어요(오후 2:22, 1주)."]
    assert {c["color"] for c in card["children"]} == {"warning"} and "enabled" not in find_button(p, "지문으로 매수 1건 보내기")
    set_order(client.app, prev.id, sent_ms=NOW - 11 * 60_000)
    assert "10분 안에" not in shown(page("stock/confirm", id=o.id))
    set_order(client.app, prev.id, sent_ms=NOW, kind="sell")
    assert "10분 안에" not in shown(page("stock/confirm", id=o.id))


def test_recheck_block_dims_the_button(svc, phone, desk, page, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="android")
    stock_ui._NOTICES.put((me, "confirm", str(o.id)), ("power", errors.MSG_POWER, float("inf")))
    p = page("stock/confirm", id=o.id)
    assert f"■ {errors.MSG_POWER}" in shown(p) and find_button(p, "지문으로 매수 1건 보내기")["enabled"] is False and find_button(p, "고치기")
    stock_ui._NOTICES.put((me, "confirm", str(o.id)), ("network", errors.MSG_UNAVAILABLE, float("inf")))
    assert "enabled" not in find_button(page("stock/confirm", id=o.id), "지문으로 매수 1건 보내기")


RESULTS = [
    ({"status": "sending"}, "보내는 중", "live", ["이 화면을 떠나도 주문은 한 번만 나가요"], []),
    ({"status": "accepted"}, "접수됨", "live", ["체결은 주문 내역에서 봐요"], ["주문 내역 보기"]),
    ({"status": "rejected", "code": "order-hours-closed", "detail": '{"retryAfterAt":"2026-11-26T09:00:00+09:00"}'}, "접수 안 됨", "blocked",
     [errors.ORDER_MESSAGES["order-hours-closed"], "11월 26일 오전 9:00부터 낼 수 있어요.", "주문은 들어가지 않았어요"], ["다시 입력하기"]),
    ({"status": "rejected", "code": "tick", "detail": '{"nearestPrices":["78000","78100"]}'}, "접수 안 됨", "blocked",
     [errors.MSG_ORDER_REFUSED, "가까운 가격: 78,000원 · 78,100원", "주문은 들어가지 않았어요"], ["다시 입력하기"]),
    ({"status": "not_sent", "code": "network"}, "접수 안 됨", "blocked", [errors.MSG_NOT_SENT], ["다시 입력하기"]),
    ({"status": "unknown", "code": "no_answer"}, "확인 필요", "human", ["다시 보내면 두 번 나갈 수 있어 막아 뒀어요"], ["확인하러 가기"]),
    ({"status": "closed"}, "확인함", "idle", ["본인이 확인한 주문이에요"], ["주문 내역 보기"]),
    ({"status": "canceled", "code": "discarded"}, "매수", "idle", ["이 확인은 버렸어요. 주문은 나가지 않았어요"], ["다시 입력하기"]),
    ({"status": "canceled", "code": "replaced"}, "매수", "idle", ["이 확인은 버렸어요. 주문은 나가지 않았어요"], ["다시 입력하기"]),
    ({"status": "canceled", "code": "withdrawn"}, "매수", "idle", ["증권 키가 바뀌어"], ["다시 입력하기"]),
    ({"status": "canceled", "code": "price_moved"}, "매수", "idle", ["가격이 2% 넘게 움직였어요"], ["다시 입력하기"]),
]


@pytest.mark.parametrize("state,badge,tone,texts,buttons", RESULTS, ids=lambda v: v.get("code") or v.get("status") if isinstance(v, dict) else None)
def test_every_status_row(client, svc, phone, desk, page, me, state, badge, tone, texts, buttons):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, **({"sent_ms": NOW} if state["status"] not in ("canceled",) else {}), **state)
    p = page("stock/confirm", id=o.id)
    pill = next(n for n in walk(p["body"]) if n.get("type") == "status")
    assert (pill["label"], pill["tone"], p["title"]) == (badge, tone, "주문 확인")
    for x in texts:
        assert x in shown(p), x
    assert [n["label"] for n in walk(p["body"]) if n.get("type") == "button"] == buttons  # 다시 보내는 단추는 어디에도 없다
    assert p.get("refresh") == (10 if state["status"] == "sending" else None)


def test_expired_can_be_made_again_in_place(svc, toss, phone, desk, clock, page, tap, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    clock[0] += 120_000
    p = page("stock/confirm", id=o.id)
    assert "2분이 지났어요." in shown(p) and find_button(p, "지문으로 매수 1건 보내기")["enabled"] is False and "refresh" not in p
    assert tap("stock/confirm", "again", {"id": str(o.id)}, id=o.id) == [{"type": "reload"}]
    [new] = desk.waiting(me)
    assert (new.quantity, new.price, new.order_type) == ("3", "78000", "LIMIT") and toss.sent() == []
    p = page("stock/confirm", id=o.id)
    assert find_button(p, "지문으로 매수 1건 보내기")["action"]["args"]["id"] == new.id and "움직여" not in shown(p)
    tap("stock/confirm", "again", {"id": str(o.id)}, id=o.id)
    assert len(desk.waiting(me)) == 1  # 두 번 눌러도 하나


def test_price_moved_shows_the_new_draft_in_place(client, svc, phone, desk, page, me):  # noqa: F811
    old = desk.draft(me, "sell", "000001", 3, "MARKET")
    set_order(client.app, old.id, status="canceled", code="price_moved")
    desk.draft(me, "sell", "000001", 3, "MARKET")  # 같은 값으로 따로 적은 것은 새 확인이 아니다
    assert "다시 입력하기" in shown(page("stock/confirm", id=old.id))
    new = desk.draft(me, "sell", "000001", 3, "MARKET", moved_from=old.id)
    p = page("stock/confirm", id=old.id)  # 앱이 앞 번호만 알아도(서버를 다시 켠 뒤에도)
    assert p["body"][0]["children"][0]["text"] == f"▲ {MOVED}" and find_button(p, "지문으로 매도 1건 보내기")["action"]["args"]["id"] == new.id


# ---- PC에서 적고 휴대폰에서 확인(UP-318 B, DV-1824) ----

MOVED = "가격이 2% 넘게 움직여 새 확인을 만들었어요. 앞 확인은 나가지 않았어요"
NO_PHONE = errors.APPROVAL_MESSAGES["no_phone"]
AWAY = ["desktop", "web", "ios"]
MADE = [("desktop", "PC에서 적음"), ("web", "웹에서 적음"), ("android", "휴대폰에서 적음"), ("ios", "아이폰에서 적음"), (None, ""), ("toaster", "")]


def labels(p):
    return [n["label"] for n in walk(p["body"]) if n.get("type") == "button"]


def pills(p):
    return [n["label"] for n in walk(p["body"]) if n.get("type") == "status"]


def waiting_rows(p):
    """홈의 기다리는 묶음: (제목, 줄들). 없으면 (None, [])."""
    for i, n in enumerate(p["body"]):
        if n["type"] == "section" and n["title"].startswith("확인을 기다리는"):
            return n["title"], p["body"][i + 1]["children"]
    return None, []


@pytest.fixture
def three(svc, toss, desk, clock, me):
    """기다리는 세 건: 지정가 매수(PC) · 시장가 매도(휴대폰) · 취소(PC, 60초 뒤)."""
    toss.add_mock("OPEN-3", symbol="000004", price="41000")
    out = [desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop"), desk.draft(me, "sell", "ALFA", 1, "MARKET", made_on="android")]
    clock[0] += 60_000
    return [*out, desk.draft_cancel(me, "OPEN-3", made_on="desktop")]


def test_home_has_no_waiting_block_when_nothing_waits(svc, desk, page, clock, me):
    assert waiting_rows(page("stock")) == (None, []) and "refresh" not in page("stock")
    desk.draft(me, "buy", "000001", 3, price="78000")
    clock[0] += 120_000  # 2분이 지난 것은 빠진다
    assert waiting_rows(page("stock")) == (None, []) and "refresh" not in page("stock")


@pytest.mark.parametrize("platform", ["android", *AWAY])
def test_home_one_waiting_order(svc, desk, page, clock, me, platform):
    """휴대폰이 등록 전이어도, 어느 기기에서나 같은 줄이다."""
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    clock[0] += 30_500
    p = page("stock", platform=platform)
    title, [r] = waiting_rows(p)
    assert title == "확인을 기다리는 주문" and p["body"][0]["title"] == title and p["refresh"] == 91
    assert (r["headline"], r["supporting"]) == ("가나전자 매수 3주", "234,000원 · PC에서 적음\n오후 2:33까지")
    assert r["action"] == {"type": "navigate", "route": "stock/confirm", "params": {"id": str(o.id)}} and r["trailing"]
    assert p["body"][1]["padding"] == "none"


def test_home_three_waiting_orders_soonest_first_under_the_unknown_card(client, desk, three, page, me):  # noqa: F811
    u = desk.draft(me, "buy", "000002", 1, price="100000")
    set_order(client.app, u.id, status="unknown", sent_ms=NOW)
    p = page("stock")
    assert p["body"][0]["color"] == "status_human_bg" and p["body"][1]["title"] == "확인을 기다리는 주문 3건" and p["refresh"] == 61
    assert p["body"][3]["children"][0]["text"] == "총자산 · 원화로 환산"  # 요약 카드는 그 아래(UX-335 1절)
    assert [(r["headline"], r["supporting"]) for r in waiting_rows(p)[1]] == [
        ("가나전자 매수 3주", "234,000원 · PC에서 적음\n오후 2:33까지"), ("알파 매도 1주", "예상 약 $190.10 · 휴대폰에서 적음\n오후 2:33까지"),
        ("마바금융 매수 2주 취소", "PC에서 적음\n오후 2:34까지")]
    assert [r["action"]["params"]["id"] for r in waiting_rows(p)[1]] == [str(o.id) for o in three]


@pytest.mark.parametrize("answer", [lambda r: error(503, "maintenance"), lambda r: error(429, "x-limit")])
def test_home_waiting_rows_need_only_the_db(svc, toss, three, page, answer):
    for path in ("holdings", "buying-power"):
        toss.override["/api/v1/" + path] = answer
    p = page("stock")
    assert len(waiting_rows(p)[1]) == 3 and p["refresh"] == 61 and any(n["type"] == "empty_state" for n in p["body"])


def test_home_waiting_rows_are_mine(client, svc, desk, three, auth, menu, page, me):  # noqa: F811
    b = invite(client, auth, B)
    menu.update({me, b})
    svc.register(b, ID2, SECRET2)
    who = login(client, B)
    assert waiting_rows(page("stock", who=who)) == (None, [])
    for o in three:
        assert page("stock/confirm", who=who, code=400, id=o.id, platform="desktop")["detail"] == errors.MSG_NO_ORDER


@pytest.mark.parametrize("made,label", MADE)
def test_where_it_was_written_is_frozen_and_shown(client, svc, toss, phone, desk, page, me, made, label):  # noqa: F811
    from moonlet_server.stock.approval import order_digest
    from test_stock_orders import row
    toss.add_mock()
    for o in (desk.draft(me, "buy", "000001", 3, price="78000", made_on=made), desk.draft_cancel(me, "TOSS-OPEN", made_on=made)):
        assert o.view.get("made_on") == (made if label else None)
        assert pills(page("stock/confirm", id=o.id)) == [x for x in ("취소" if o.kind == "cancel" else "매수", label) if x]
        first = "" if o.kind == "cancel" else "234,000원"
        want = "\n".join(x for x in (" · ".join(x for x in (first, label) if x), "오후 2:33까지") if x)
        assert next(r for r in waiting_rows(page("stock"))[1] if r["action"]["params"]["id"] == str(o.id))["supporting"] == want
        assert "적음" not in o.text and "적음" not in o.title  # 지문 창에는 없다
        r = row(client, o.id)
        assert order_digest(r) == r.digest
        r.view = json.dumps(json.loads(r.view) | {"made_on": "web" if made != "web" else "desktop"}, ensure_ascii=False, separators=(",", ":"))
        assert order_digest(r) != r.digest  # 얼린 뒤 바꾸면 안 맞는다


@pytest.mark.parametrize("platform", AWAY)
@pytest.mark.parametrize("side,room", [("buy", "살 수 있는 돈 1,240,000원"), ("sell", "앱에서 팔 수 있는 수량 12주")])
def test_pc_writes_when_a_phone_is_enrolled(svc, toss, phone, desk, page, tap, me, platform, side, room):
    where = {"symbol": "000001", "side": side}
    p = page("stock/order", platform=platform, **where)
    kinds = [n["type"] for n in p["body"]]
    assert kinds == ["text", "chips", "text_field", "text_field", "text", "button", "text"]
    assert p["body"][0]["text"] == f"지금 78,500원 · {room}" and p["body"][4]["text"] == "1주 단위로만 적을 수 있어요."
    assert labels(p) == ["휴대폰에서 확인하기"] and "enabled" not in find_button(p, "휴대폰에서 확인하기")
    assert p["body"][-1]["text"] == "휴대폰에서 지문을 대야 주문이 나가요." and "여기서는" not in shown(p)
    [c] = tap("stock/order", "draft", where, {"type": "LIMIT", "qty": "3", "price": "78,000"}, platform=platform)
    [o] = desk.waiting(me)
    assert c["params"] == {"id": str(o.id), "via": "input"} and o.view["made_on"] == platform and toss.sent() == []


def test_pc_high_value_is_checked_on_the_pc(svc, toss, phone, desk, page, tap, me):
    toss.power["KRW"] = "900000000"
    form = {"type": "LIMIT", "qty": "1100", "price": "100000"}
    p = rendered(tap("stock/order", "draft", BUY, form, platform="desktop"))
    assert "▲ 1억원 이상 주문이에요." in shown(p) and "110,000,000원 주문이 맞아요" in shown(p) and labels(p) == ["휴대폰에서 확인하기"] and desk.recent(me) == []
    tap("stock/order", "draft", BUY, form | {"high": True}, platform="desktop")
    [o] = desk.waiting(me)
    for platform in ("android", *AWAY):
        assert "▲ 1억원 이상 주문이에요 · 금액 확인함" in shown(page("stock/confirm", platform=platform, id=o.id))


@pytest.mark.parametrize("platform", AWAY)
def test_pc_without_an_enrolled_phone(svc, toss, desk, page, tap, me, platform):
    toss.add_mock()
    p = page("stock/order", platform=platform, **BUY)
    assert p["body"][0]["variant"] == "tinted" and [c["text"] for c in p["body"][0]["children"]] == [NO_PHONE, "Android 휴대폰의 Moonlet › 주식 › ⋮ › 주문용 휴대폰"]
    assert find_button(p, "휴대폰에서 확인하기")["enabled"] is False and "휴대폰에서 지문을 대야 주문이 나가요." in shown(p)
    assert tap("stock/order", "draft", BUY, {"qty": "1", "price": "78000"}, platform=platform, code=400)["detail"] == NO_PHONE
    p = page("stock/orders/one", platform=platform, id="TOSS-OPEN")
    assert find_button(p, "주문 취소")["enabled"] is False and f"{NO_PHONE} · Android 휴대폰의" in shown(p)
    assert tap("stock/orders/one", "cancel", {"id": "TOSS-OPEN"}, platform=platform, code=400)["detail"] == NO_PHONE
    assert desk.recent(me) == []


@pytest.mark.parametrize("platform", AWAY)
def test_pc_cancel_goes_to_the_waiting_screen(svc, toss, phone, desk, page, tap, me, platform):
    toss.add_mock()
    p = page("stock/orders/one", platform=platform, id="TOSS-OPEN")
    assert "enabled" not in find_button(p, "주문 취소") and "휴대폰에서 지문을 대야 취소돼요." in shown(p)
    [c] = tap("stock/orders/one", "cancel", {"id": "TOSS-OPEN"}, platform=platform)
    [o] = desk.waiting(me)
    assert (c["route"], c["params"]["id"], o.kind, o.view["made_on"]) == ("stock/confirm", str(o.id), "cancel", platform) and toss.sent() == []
    p = page("stock/confirm", platform=platform, id=o.id)
    assert labels(p) == ["버리기"] and "안 채워진 수량" in shown(p) and "휴대폰에서 지문을 대 주세요" in shown(p)


def test_remote_controlled_pc_can_write(client, svc, phone, desk, page, tap, monkeypatch, me):  # noqa: F811
    monkeypatch.setitem(client.app.state.hub._connections, PHONE, SimpleNamespace(user_id=me, rc_state={"enabled": True}, enqueue=lambda p: None))
    tap("stock/order", "draft", BUY, {"type": "LIMIT", "qty": "3", "price": "78000"}, platform="desktop")
    assert len(desk.waiting(me)) == 1


def drafts(desk, toss, me, made):
    """확인 화면의 갈래: 매수 지정가 · 매도 시장가 · 취소 · 1억원 이상."""
    toss.add_mock()
    out = [desk.draft(me, "buy", "000001", 3, price="78000", made_on=made), desk.draft(me, "sell", "000001", 3, "MARKET", made_on=made),
           desk.draft_cancel(me, "TOSS-OPEN", made_on=made)]
    toss.power["KRW"] = "900000000"
    return [*out, desk.draft(me, "buy", "000001", 1100, price="100000", high_value_ok=True, made_on=made)]


FACTS = [["가나전자 3주", "지정가 78,000원", "주문 금액", "234,000원", "종합매매", "국내 정규장 · 오후 3:30까지", "살 수 있는 돈"],
         ["가나전자 3주", "시장가 — 체결 가격이 정해지지 않아요", "예상 금액", "약 235,500원", "기준 78,500원 · 오후 2:31", "종합매매", "팔 수 있는 수량"],
         ["가나전자 매수 2주", "지정가 77,000원", "종합매매", "안 채워진 수량", "낸 시각"],
         ["가나전자 1,100주", "110,000,000원", "▲ 1억원 이상 주문이에요 · 금액 확인함", "살 수 있는 돈"]]


@pytest.mark.parametrize("made", ["desktop", "android", None])
@pytest.mark.parametrize("enrolled,version", [(True, 38), (False, 38), (True, 37)])
def test_phone_waiting_rows_of_the_table(client, svc, toss, desk, page, me, made, enrolled, version):  # noqa: F811
    if enrolled:
        add_phone(client.app, me)
    for o, facts in zip(drafts(desk, toss, me, made), FACTS):
        p = page("stock/confirm", id=o.id, version=version)
        for x in (*facts, "오후 2:33까지 보낼 수 있어요. 지문을 대면 1건만 나가요."):
            assert x in shown(p), x
        word = {"buy": "매수", "sell": "매도"}.get(o.kind, "취소")
        ok = enrolled and version == 38
        assert ("enabled" not in find_button(p, f"지문으로 {word} 1건 보내기")) == ok
        assert ("내가 적은 주문이 아니면 버려 주세요." in shown(p)) == (made != "android")
        fix = "고치기" if made == "android" and o.kind != "cancel" else "버리기"
        assert labels(p) == [*([] if enrolled else ["등록하기"]), f"지문으로 {word} 1건 보내기", fix] and find_button(p, fix)["variant"] == "text"
        if not ok:
            want = "주문하려면 이 휴대폰을 등록해 주세요" if not enrolled else errors.APPROVAL_MESSAGES["update"]
            assert p["body"][0]["variant"] == "tinted" and p["body"][0]["children"][0]["text"] == want
        else:
            assert p["body"][0]["type"] == "card" and "variant" not in p["body"][0]


def test_phone_waiting_with_remote_control_on(client, svc, phone, desk, page, monkeypatch, me):  # noqa: F811
    monkeypatch.setitem(client.app.state.hub._connections, PHONE, SimpleNamespace(user_id=me, rc_state={"enabled": True}))
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    p = page("stock/confirm", id=o.id)
    assert p["body"][0]["children"][0]["text"] == errors.APPROVAL_MESSAGES["remote_control"] and find_button(p, "지문으로 매수 1건 보내기")["enabled"] is False


@pytest.mark.parametrize("platform", AWAY)
@pytest.mark.parametrize("made", ["here", "android", None])
def test_pc_waiting_rows_of_the_table(client, svc, toss, phone, desk, page, me, platform, made):  # noqa: F811
    orders = drafts(desk, toss, me, platform if made == "here" else made)
    toss.seen.clear()
    for o, facts in zip(orders, FACTS):
        p = page("stock/confirm", platform=platform, id=o.id)
        for x in facts:
            assert x in shown(p), x
        tint = next(n for n in p["body"] if n.get("variant") == "tinted")
        assert [c["text"] for c in tint["children"]] == ["휴대폰에서 지문을 대 주세요", "Moonlet › 주식 › 확인을 기다리는 주문",
                                                         "오후 2:33까지 보낼 수 있어요. 그 뒤에는 나가지 않아요."]
        assert labels(p) == ["고치기" if made == "here" and o.kind != "cancel" else "버리기"]  # 보내는 단추는 없다
        assert p["title"] == "주문 확인" and p["refresh"] == 10
    svc.phones.release(me, phone)  # 기다리는 사이 등록이 풀림
    for o in orders:
        p = page("stock/confirm", platform=platform, id=o.id)
        assert next(n for n in p["body"] if n.get("variant") == "tinted")["children"][0]["text"] == NO_PHONE and "지문을 대 주세요" not in shown(p)
    assert toss.seen == []


def test_notice_about_the_phone_is_not_shown_on_the_pc(svc, phone, desk, page, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    stock_ui._NOTICES.put((me, "confirm", str(o.id)), ("locked", errors.APPROVAL_MESSAGES["locked"], float("inf")))
    assert "잠겼어요" in shown(page("stock/confirm", id=o.id)) and "잠겼어요" not in shown(page("stock/confirm", platform="desktop", id=o.id))
    stock_ui._NOTICES.put((me, "confirm", str(o.id)), ("power", errors.MSG_POWER, float("inf")))
    assert errors.MSG_POWER in shown(page("stock/confirm", platform="desktop", id=o.id))


@pytest.mark.parametrize("state,badge,tone,texts,buttons", RESULTS, ids=lambda v: v.get("code") or v.get("status") if isinstance(v, dict) else None)
def test_pc_shows_every_result(client, svc, phone, desk, clock, page, me, state, badge, tone, texts, buttons):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    set_order(client.app, o.id, **({"sent_ms": NOW} if state["status"] not in ("canceled",) else {}), **state)
    if state["status"] == "sending":
        texts = ["휴대폰에서 지문을 댔어요. 토스증권의 답을 기다리고 있어요. 주문은 한 번만 나가요"]
    if state.get("code") == "price_moved":
        clock[0] += 120_000
        texts = ["가격이 2% 넘게 움직여 앞 확인은 나가지 않았어요. 다시 적어 주세요."]
    p = page("stock/confirm", platform="desktop", id=o.id)
    assert pills(p) == [badge] and labels(p) == buttons and p.get("refresh") == (10 if state["status"] == "sending" else None)
    for x in texts:
        assert x in shown(p), x


def test_pc_expired_is_made_again_only_with_a_phone(svc, toss, phone, desk, clock, page, tap, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    clock[0] += 120_000
    p = page("stock/confirm", platform="desktop", id=o.id)
    assert "2분이 지났어요." in shown(p) and labels(p) == ["다시 확인 만들기"] and "enabled" not in find_button(p, "다시 확인 만들기")
    assert tap("stock/confirm", "again", {"id": str(o.id)}, platform="web", id=o.id) == [{"type": "reload"}]
    [new] = desk.waiting(me)
    assert new.view["made_on"] == "web" and "휴대폰에서 지문을 대 주세요" in shown(page("stock/confirm", platform="web", id=o.id))
    clock[0] += 120_000
    svc.phones.release(me, phone)
    p = page("stock/confirm", platform="web", id=o.id)
    assert find_button(p, "다시 확인 만들기")["enabled"] is False and NO_PHONE in shown(p)
    assert tap("stock/confirm", "again", {"id": str(new.id)}, platform="web", code=400, id=new.id)["detail"] == NO_PHONE
    assert desk.waiting(me) == [] and toss.sent() == []


def test_pc_follows_the_price_move(client, svc, toss, phone, desk, clock, page, me):  # noqa: F811
    a = desk.draft(me, "sell", "000001", 3, "MARKET", made_on="desktop")
    set_order(client.app, a.id, status="canceled", code="price_moved")
    p = page("stock/confirm", platform="desktop", id=a.id)  # 아직 없다
    assert "가격이 2% 넘게 움직여 앞 확인은 나가지 않았어요. 새 확인을 만들고 있어요." in shown(p) and p["refresh"] == 10 and labels(p) == []
    clock[0] += 60_000
    b = desk.draft(me, "sell", "000001", 3, "MARKET", made_on="desktop", moved_from=a.id)
    for start in (a.id, b.id):
        p = page("stock/confirm", platform="desktop", id=start)
        tint = next(n for n in p["body"] if n.get("variant") == "tinted")
        moved = start == a.id
        assert (p["body"][0]["color"] == "warning_bg" and f"▲ {MOVED}" in shown(p)) if moved else MOVED not in shown(p)
        want = ["휴대폰에서 지문을 다시 대 주세요", "오후 2:34까지"] if moved else ["휴대폰에서 지문을 대 주세요"]
        assert [c["text"] for c in tint["children"]][:len(want)] == want and labels(p) == ["고치기"]
        assert find_button(p, "고치기")["action"]["args"] == {"id": b.id}
    set_order(client.app, b.id, status="canceled", code="price_moved")  # 또 움직임
    c = desk.draft(me, "sell", "000001", 3, "MARKET", made_on="desktop", moved_from=b.id)
    assert find_button(page("stock/confirm", platform="desktop", id=a.id), "고치기")["action"]["args"] == {"id": c.id}
    set_order(client.app, c.id, status="accepted", sent_ms=clock[0])
    assert pills(page("stock/confirm", platform="desktop", id=a.id)) == ["접수됨"]


def test_pc_price_move_without_a_new_draft(client, svc, phone, desk, clock, page, me):  # noqa: F811
    a = desk.draft(me, "sell", "000001", 3, "MARKET", made_on="desktop")
    set_order(client.app, a.id, status="canceled", code="price_moved")
    clock[0] += 120_000
    p = page("stock/confirm", platform="desktop", id=a.id)
    assert "가격이 2% 넘게 움직여 앞 확인은 나가지 않았어요. 다시 적어 주세요." in shown(p) and labels(p) == ["다시 입력하기"] and "refresh" not in p


def test_fix_goes_back_to_the_input_with_the_values(svc, phone, desk, page, tap, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    assert tap("stock/confirm", "discard", {"id": str(o.id), "via": "input"}, platform="desktop", id=o.id) == [{"type": "back"}]
    assert desk.get(me, o.id).code == "discarded"
    assert [n["value"] for n in walk(page("stock/order", platform="desktop", **BUY)["body"]) if n.get("type") == "text_field"] == ["3", "78000"]
    o = desk.draft(me, "buy", "000001", 5, price="77000", made_on="desktop")  # 홈의 줄로 열었으면 입력 화면을 연다
    assert tap("stock/confirm", "discard", {"id": str(o.id)}, platform="desktop", id=o.id) == [
        {"type": "back"}, {"type": "navigate", "route": "stock/order", "params": BUY}]
    assert [n["value"] for n in walk(page("stock/order", platform="desktop", **BUY)["body"]) if n.get("type") == "text_field"] == ["5", "77000"]


@pytest.mark.parametrize("made,kind", [("desktop", "buy"), (None, "buy"), ("android", "cancel")])
def test_throw_away_goes_home(svc, toss, phone, desk, tap, me, made, kind):
    toss.add_mock()
    make = lambda: desk.draft_cancel(me, "TOSS-OPEN", made_on=made) if kind == "cancel" else desk.draft(me, "buy", "000001", 3, price="78000", made_on=made)  # noqa: E731
    said = {"type": "toast", "message": "버렸어요. 주문은 나가지 않았어요"}
    o = make()
    assert tap("stock/confirm", "discard", {"id": str(o.id)}, id=o.id) == [said, {"type": "back"}] and desk.get(me, o.id).code == "discarded"
    o = make()
    assert tap("stock/confirm", "discard", {"id": str(o.id), "via": "input"}, id=o.id) == [said, {"type": "back"}, {"type": "navigate", "route": "stock", "params": {}}]


# ---- 끝난 주문의 값은 다음 주문에 나오지 않는다(LEADER-1109, DV-1869) ----

SIDES = ["buy", "sell"]
LIMIT, MARKET = {"type": "LIMIT", "qty": "3", "price": "78,000"}, {"type": "MARKET", "qty": "3"}


@pytest.fixture
def write(svc, phone, desk, tap, me):
    """입력 화면에서 적어 초안을 만든다. (params, 초안)."""
    def go(side="buy", form=LIMIT, platform="desktop", symbol="000001"):
        at = {"symbol": symbol, "side": side}
        tap("stock/order", "draft", at, form, platform=platform)
        return at, desk.waiting(me)[0]

    return go


@pytest.fixture
def fields(page):
    """새로 연 입력 화면의 칸(휴대폰·PC가 같다). 종류·수량(·가격)."""
    def go(at):
        got = []
        for platform in ("android", "desktop"):
            nodes = [n for n in walk(page("stock/order", platform=platform, **at)["body"]) if n.get("id") in ("type", "qty", "price")]
            got.append([n.get("value", n.get("selected")) for n in nodes])
        assert got[0] == got[1]
        return got[0]

    return go


@pytest.fixture
def send(svc, phone, tap, desk, me, monkeypatch):
    monkeypatch.setattr(svc.phones.approver, "check", Yes(key=phone).check)

    def go(o):
        assert tap("stock/confirm", "approve_send", {"id": str(o.id)}, id=o.id, digest=o.digest, ok={"key_id": phone, "sig": "AAAA"}) == [{"type": "reload"}]
        return desk.get(me, o.id)

    return go


@pytest.mark.parametrize("platform", ["desktop", "android"])
@pytest.mark.parametrize("form", [LIMIT, MARKET], ids=["limit", "market"])
@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize("answer,status", [(None, "accepted"), (boom(httpx.ReadTimeout), "unknown")], ids=["accepted", "unknown"])
def test_sent_values_are_gone(toss, write, send, fields, side, form, platform, answer, status):
    toss.answer = answer or toss.answer
    other, _ = write("sell" if side == "buy" else "buy", LIMIT | {"qty": "2"})
    at, o = write(side, form, platform)
    assert send(o).status == status and fields(at) == ["LIMIT", "", ""]
    assert fields(other) == ["LIMIT", "2", "78000"] and fields(at | {"symbol": "000002"}) == ["LIMIT", "", ""]  # 다른 방향은 그대로


@pytest.mark.parametrize("form", [LIMIT, MARKET], ids=["limit", "market"])
@pytest.mark.parametrize("side", SIDES)
def test_thrown_away_values_are_gone(write, fields, tap, side, form):
    at, o = write(side, form)
    tap("stock/confirm", "discard", {"id": str(o.id)}, id=o.id)  # PC에서 적고 휴대폰에서 버린다
    assert fields(at) == ["LIMIT", "", ""]


@pytest.mark.parametrize("side", SIDES)
def test_values_to_write_again_stay(toss, clock, write, send, fields, tap, side):
    toss.sellable = "100"
    at, o = write(side)
    tap("stock/confirm", "discard", {"id": str(o.id), "via": "input"}, platform="desktop", id=o.id)  # [고치기]
    assert fields(at) == ["LIMIT", "3", "78000"]
    at, o = write(side)
    clock[0] += 120_000
    assert send(o).status == "expired" and fields(at) == ["LIMIT", "3", "78000"]  # 2분 지남
    at, o = write(side)
    toss.answer = lambda r: error(422, "tick")
    assert send(o).status == "rejected" and fields(at) == ["LIMIT", "3", "78000"]  # 접수 안 됨
    at, o = write(side)
    toss.power["KRW"], toss.sellable, n = "0", "0", len(toss.sent())
    assert send(o).status == "waiting" and len(toss.sent()) == n and fields(at) == ["LIMIT", "3", "78000"]  # 검산에서 막힘
    toss.power["KRW"], toss.sellable = "1240000", "100"
    at, o = write(side, MARKET)
    toss.last["000001"] = "81000"
    assert send(o).code == "price_moved" and fields(at)[:2] == ["MARKET", "3"] and len(toss.sent()) == n  # 시장가 2% 움직임


@pytest.mark.parametrize("how", ["send", "discard"])
@pytest.mark.parametrize("new", [{"qty": "5"}, {"price": "77000"}, {"type": "MARKET"}], ids=["qty", "price", "type"])
def test_the_next_order_being_written_stays(write, send, fields, tap, how, new):
    """휴대폰으로 보내거나 버리는 사이 PC에서 같은 종목·방향의 다음 주문을 적기 시작했다."""
    at, o = write()
    tap("stock/order", "preview", at, LIMIT | new, platform="desktop")
    before = fields(at)
    send(o) if how == "send" else tap("stock/confirm", "discard", {"id": str(o.id)}, id=o.id)
    assert fields(at) == before != ["LIMIT", "", ""]


def test_discard_after_it_was_sent_tells_the_truth(client, svc, phone, desk, tap, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    set_order(client.app, o.id, status="sending", sent_ms=NOW)
    assert tap("stock/confirm", "discard", {"id": str(o.id)}, id=o.id) == [{"type": "reload"}] and desk.get(me, o.id).status == "sending"


def test_retry_opens_the_input_when_opened_from_the_home_row(client, svc, toss, phone, desk, page, me):  # noqa: F811
    toss.add_mock()
    o, c = desk.draft(me, "buy", "000001", 3, price="78000"), desk.draft_cancel(me, "TOSS-OPEN")
    for x, to in ((o, {"type": "navigate", "route": "stock/order", "params": BUY}), (c, {"type": "navigate", "route": "stock/orders/one", "params": {"id": "TOSS-OPEN"}})):
        desk.discard(me, x.id)
        assert find_button(page("stock/confirm", id=x.id), "다시 입력하기")["action"] == to
        assert find_button(page("stock/confirm", id=x.id, via="input"), "다시 입력하기")["action"] == {"type": "back"}


@pytest.mark.parametrize("platform", AWAY)
def test_pc_cannot_approve(client, svc, toss, phone, desk, tap, me, platform):  # noqa: F811
    for o in drafts(desk, toss, me, platform):
        for name in ("approve_begin", "approve_send"):
            got = tap("stock/confirm", name, {"id": str(o.id)}, platform=platform, code=400, id=o.id, digest=o.digest, ok={"key_id": phone, "sig": "AAAA"})
            assert got["detail"] == errors.APPROVAL_MESSAGES["platform"]
        assert desk.get(me, o.id).status == "waiting"
    assert toss.sent() == []


def test_every_stock_screen_with_waiting_orders_changes_nothing(client, svc, toss, desk, three, phone, page, tmp_path, me):  # noqa: F811
    dump = lambda: [x for x in sqlite3.connect(tmp_path / "test.db").iterdump() if "stock_" in x]  # noqa: E731
    before = dump()
    for platform in ("android", *AWAY):
        page("stock", platform=platform)
        page("stock/order", platform=platform, **BUY)
        for o in three:
            page("stock/confirm", platform=platform, id=o.id)
    assert dump() == before and toss.sent() == [] and not [r for r in toss.seen if r.method != "GET" and "token" not in r.url.path]


def test_privacy_says_where_it_was_written(client):  # noqa: F811
    assert "주문을 적은 기기의 종류(PC·웹·휴대폰)" in client.get("/privacy").text


@pytest.fixture
def told(client, monkeypatch):  # noqa: F811
    out = []

    async def broadcast(payload, user_ids=None):
        out.append((payload["type"], tuple(payload["topics"]), user_ids))

    monkeypatch.setattr(client.app.state.hub, "broadcast", broadcast)
    return out


def test_new_drafts_are_told(svc, toss, phone, desk, clock, tap, told, me):
    toss.add_mock()
    mine = ("ui", ("stock",), {me})
    tap("stock/order", "draft", BUY, {"type": "LIMIT", "qty": "3", "price": "78000"}, platform="desktop")
    tap("stock/orders/one", "cancel", {"id": "TOSS-OPEN"}, platform="desktop")
    [c, o] = desk.waiting(me)
    tap("stock/confirm", "discard", id=c.id)
    clock[0] += 120_000
    tap("stock/confirm", "again", {"id": str(o.id)}, platform="desktop", id=o.id)
    tap("stock/device", "release", id=phone)
    tap("stock/key", "remove")
    assert told == [mine] * 6


@pytest.mark.parametrize("state,again", [({}, 1), ({"status": "accepted", "sent_ms": NOW}, 0), ({"status": "canceled", "code": "discarded"}, 0)])
def test_end_of_two_minutes_is_told_once_if_still_waiting(client, svc, desk, clock, told, me, monkeypatch, state, again):  # noqa: F811
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
        clock[0] += int(seconds * 1000)

    o = desk.draft(me, "buy", "000001", 3, price="78000", made_on="desktop")
    ctx = SimpleNamespace(app=client.app, user=SimpleNamespace(id=me), after=[])
    stock_ui._tell(ctx, o)
    assert len(ctx.after) == 2  # 지금 한 번 + 기한에 한 번
    if state:
        set_order(client.app, o.id, **state)
        stock_ui._tell(ctx, desk.get(me, o.id))
        assert len(ctx.after) == 3  # 기다리는 것이 아니면 기한을 세지 않는다
    monkeypatch.setattr(stock_ui, "asyncio", SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread))
    asyncio.run(stock_ui._end_teller(svc, me, o, stock_ui._teller(ctx, "stock"))())
    assert waits == [120.3] and told == [("ui", ("stock",), {me})] * again


def test_every_new_draft_waits_for_its_end(svc, toss, phone, desk, clock, tap, told, me, monkeypatch):
    toss.add_mock()
    ends, real = [], stock_ui._end_teller
    monkeypatch.setattr(stock_ui, "_end_teller", lambda s, user_id, o, tell: ends.append((user_id, o.id)) or real(s, user_id, o, tell))
    tap("stock/order", "draft", BUY, {"type": "LIMIT", "qty": "3", "price": "78000"}, platform="desktop")
    tap("stock/orders/one", "cancel", {"id": "TOSS-OPEN"}, platform="desktop")
    [c, o] = desk.waiting(me)
    tap("stock/confirm", "discard", id=c.id)
    clock[0] += 120_000
    tap("stock/confirm", "again", {"id": str(o.id)}, platform="desktop", id=o.id)
    assert ends == [(me, o.id), (me, c.id), (me, desk.waiting(me)[0].id)]


def test_confirm_screen_listens_to_sending(svc, desk, page, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    assert page("stock/confirm", id=o.id)["topics"] == ["stock", "stock/confirm"]
    assert page("stock")["topics"] == ["stock"] == page("stock/order", **BUY)["topics"]


def test_changes_are_told_to_my_devices_only(client, svc, desk, tap, monkeypatch, me):  # noqa: F811
    told = []

    async def broadcast(payload, user_ids=None):
        told.append((payload["type"], user_ids))

    monkeypatch.setattr(client.app.state.hub, "broadcast", broadcast)
    tap("stock/confirm", "discard", id=desk.draft(me, "buy", "000001", 3, price="78000").id)
    assert told == [("ui", {me})]


# ---- 내역 · 취소 · 확인 필요 ----


def test_orders_and_one(svc, toss, phone, desk, page, tap, me):
    toss.add_mock()
    toss.add_mock("DONE", status="FILLED", execution={"filledQuantity": "2"})
    toss.add_mock("CUT", status="CANCELED", quantity="5", orderedAt="2026-11-24T10:05:00+09:00", execution={"filledQuantity": "2"})
    p = page("stock/orders")
    for x in ("진행 중", "끝난 주문", "채워짐", "2주 채워진 뒤 취소", "11월 24일 오전 10:05", "토스 앱에서 낸 주문 중 일부는"):
        assert x in shown(p), x
    p = page("stock/orders/one", id="TOSS-OPEN")
    for x in ("안 채워짐", "지정가 77,000원 · 2주", "0 / 2주", "오늘 오후 1:12"):
        assert x in json.dumps(p, ensure_ascii=False), x
    assert find_button(p, "주문 취소")["variant"] == "danger" and "TOSS-OPEN" not in shown(p)
    p = page("stock/orders/one", id="DONE")
    assert find_button(p, "주문 취소")["enabled"] is False and "이미 끝난 주문" in shown(p)
    [c] = tap("stock/orders/one", "cancel", {"id": "TOSS-OPEN"})
    assert c["route"] == "stock/confirm" and desk.recent(me)[0].kind == "cancel" and toss.sent() == []
    page("stock/orders/one", id="bad id!", code=400)


def test_unknown_is_resolved_by_choosing(client, svc, toss, phone, desk, page, tap, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, status="unknown", sent_ms=NOW)
    for n, sec in (("LIKE-1", "08"), ("LIKE-2", "41")):
        toss.add_mock(n, quantity="3", price="78000", orderedAt=f"2026-11-25T14:31:{sec}+09:00")
    where = {"id": str(o.id)}
    p = page("stock/unknown", id=o.id)
    assert find_button(p, "고른 주문이 맞아요")["enabled"] is False and "지정가 · 오후 2:31:08 · 안 채워짐" in shown(p) and "LIKE-1" not in shown(p)
    p = rendered(tap("stock/unknown", "pick", where, pick="LIKE-2"))
    assert [n["name"] for n in walk(p["body"]) if n.get("type") == "icon"] == ["circle", "dot"]
    yes = find_button(p, "고른 주문이 맞아요")
    assert "enabled" not in yes and yes["action"]["confirm"] and find_button(p, "없어요 · 토스 앱에서 확인했어요")["action"]["confirm"]
    assert [e["type"] for e in tap("stock/unknown", "match", where, **yes["action"]["args"])] == ["toast", "back"]
    got = desk.get(me, o.id)
    assert (got.status, got.toss_order_id) == ("accepted", "LIKE-2") and toss.sent() == []


def test_unknown_can_be_closed_and_cancel_has_no_choice(client, svc, toss, phone, desk, page, tap, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, status="unknown", sent_ms=NOW)
    assert "토스에 비슷한 주문이 없어요." in shown(page("stock/unknown", id=o.id))
    tap("stock/unknown", "match", {"id": str(o.id)}, code=400, id=o.id, pick="")
    tap("stock/unknown", "close", {"id": str(o.id)}, id=o.id)
    assert desk.get(me, o.id).status == "closed" and "본인이 확인한" in shown(page("stock/unknown", id=o.id))
    toss.add_mock()
    c = desk.draft_cancel(me, "TOSS-OPEN")
    set_order(client.app, c.id, status="unknown", sent_ms=NOW)
    p = page("stock/unknown", id=c.id)
    assert [n["label"] for n in walk(p["body"]) if n.get("type") == "button"] == ["토스 앱에서 확인했어요"]
    assert not [n for n in walk(p["body"]) if n.get("type") == "icon"] and "안 채워짐" in shown(p)
    toss.override["/api/v1/orders/TOSS-OPEN"] = lambda r: httpx.Response(500)
    assert errors.MSG_UNAVAILABLE in shown(page("stock/unknown", id=c.id))


# ---- 증권 키 ----


def test_key_form_never_fills_values_back(client, page, tap, me):  # noqa: F811
    broker = ScreenBroker()
    s = make_stock(client.app, broker, [NOW])
    p = page("stock/key/edit")
    fields = [n for n in walk(p["body"]) if n.get("type") == "text_field"]
    assert [(f["keyboard"], f["value"]) for f in fields] == [("password", "")] * 2 and [n["label"] for n in walk(p["body"]) if n.get("type") == "button"] == ["확인하고 등록"]
    assert "집주인에게 서버 주소를 물어봐 주세요." in shown(p) and "관리자는 기술적으로 키를 풀 수 있어요." in shown(p)
    effects = tap("stock/key/edit", "save", form={"client_id": ID, "client_secret": "s_wrong-value-123"})
    p = rendered(effects)
    assert f"■ {errors.MSG_BAD_KEY}" in shown(p) and not [f for f in walk(p["body"]) if f.get("type") == "text_field" and f["value"]]
    assert "s_wrong-value-123" not in json.dumps(effects) and ID not in json.dumps(effects) and s.registered_at(me) is None
    effects = tap("stock/key/edit", "save", form={"client_id": ID, "client_secret": SECRET})
    assert [e["type"] for e in effects] == ["toast", "back"] and SECRET not in json.dumps(effects)
    p = page("stock/key")
    assert "등록됨" in shown(p) and "종합매매 계좌 1개" in shown(p) and "쓰는 중" in shown(p)
    assert find_button(p, "키 지우기")["variant"] == "danger" and find_button(p, "키 지우기")["action"]["confirm"]
    assert [e["type"] for e in tap("stock/key", "remove")] == ["toast", "reload"] and s.registered_at(me) is None
    s.close()


def test_public_address_is_shown_to_copy(svc, toss, page):
    toss.override["/cdn-cgi/trace"] = lambda r: httpx.Response(200, text="fl=1\nip=203.0.113.10\nts=1\n")
    p = page("stock/key/edit")
    item = next(n for n in walk(p["body"]) if n.get("headline") == "203.0.113.10")
    assert item["trailing"]["action"]["text"] == "203.0.113.10"
    toss.override["/cdn-cgi/trace"] = boom(httpx.ConnectError)
    assert svc.public_ip() == "203.0.113.10"  # 10분 기억
    svc._ip = None
    assert svc.public_ip() is None


def test_several_accounts_are_chosen(client, toss, clock, tap, page, me):  # noqa: F811
    s = make_stock(client.app, toss, clock)
    toss.accounts[ID].append({"accountNo": "55556666777", "accountSeq": 8, "accountType": "PENSION_SAVINGS"})
    form = {"client_id": ID, "client_secret": SECRET}
    p = rendered(tap("stock/key/edit", "save", form=form))
    chip = next(n for n in walk(p["body"]) if n.get("type") == "chips")
    assert [(o["value"], o["label"]) for o in chip["options"]] == [("7", "종합매매 · 끝 2109"), ("8", "연금저축 · 끝 6777")]
    assert "계좌를 고르고 키를 다시 적어 주세요" in shown(p) and s.registered_at(me) is None
    tap("stock/key/edit", "save", form=form | {"account": "8"})
    assert s.order_key(me)[1] == 8 and "연금저축 계좌 1개" in shown(page("stock/key"))
    s.close()


def test_unknown_order_is_asked_before_changing_the_key(client, svc, desk, tap, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, status="unknown", sent_ms=NOW)
    form = {"client_id": ID2, "client_secret": SECRET2}
    [c] = tap("stock/key/edit", "save", form=form)
    assert c["type"] == "call" and c["name"] == "save" and c["confirm"].startswith(errors.MSG_UNKNOWN_LEFT) and SECRET2 not in json.dumps(c)
    tap("stock/key/edit", "save", form=form, **c["args"])
    assert svc.order_key(me)[1] == 9
    [c] = tap("stock/key", "remove")
    tap("stock/key", "remove", **c["args"])
    assert svc.registered_at(me) is None


# ---- 주문용 휴대폰 ----


def test_device_screen_before_and_after(client, svc, page, me):  # noqa: F811
    p = page("stock/device")
    assert "등록 안 됨" in shown(p) and "구글 계정을 한 번 고르고 지문을 한 번 대요." in shown(p) and find_button(p, "이 휴대폰 등록하기")["action"]["name"] == "enroll_begin"
    add_phone(client.app, me)
    add_phone(client.app, me, "phone-0002", "가짜폰 B2", None)
    p = page("stock/device")
    for x in ("등록됨", "이 휴대폰 · 가짜폰 A1", "등록 2026. 11. 24 · 마지막 사용 오늘 오후 2:33", "내 다른 휴대폰", "가짜폰 B2", "지문 없이 돼요"):
        assert x in shown(p), x
    assert find_button(p, "해제")["variant"] == "danger" and find_button(p, "해제")["action"]["confirm"] and find_button(p, "지문 시험")["variant"] == "outlined"


@pytest.mark.parametrize("code,label", [("none_enrolled", "다시 해 보기"), ("google", "다시 해 보기"), ("unavailable", "다시 해 보기"), ("locked", "이 휴대폰 등록하기"),
                                        ("changed", "이 휴대폰 등록하기"), ("missing", "이 휴대폰 등록하기"), ("os_old", None), ("no_hardware", None)])
def test_device_reasons_share_one_card(svc, page, tap, code, label):
    assert tap("stock/device", "enroll_finish", error=code) == [{"type": "reload"}]
    p = page("stock/device")
    cards = [n for n in walk(p["body"]) if n.get("color") == "status_blocked_bg"]
    assert len(cards) == 1 and cards[0]["children"][0]["text"] == f"■ {errors.APPROVAL_MESSAGES[code]}"
    assert [n["label"] for n in walk(p["body"]) if n.get("type") == "button"] == ([label] if label else [])
    assert "등록 안 됨" in shown(p) and "구글 계정을 한 번 고르고" in shown(p)


def test_lost_key_on_confirm_leads_to_enrolling(svc, phone, desk, page, tap, me):
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    tap("stock/confirm", "approve_send", {"id": str(o.id)}, id=o.id, digest=o.digest, error="changed")
    p = page("stock/confirm", id=o.id)
    assert "휴대폰에 지문이 더해져 등록이 풀렸어요. 다시 등록해 주세요." in shown(p) and find_button(p, "지문으로 매수 1건 보내기")["enabled"] is False
    assert p["body"][0]["variant"] == "tinted" and find_button(p, "등록하기")["action"]["route"] == "stock/device" and find_button(p, "이 휴대폰 등록하기") is None
    assert desk.get(me, o.id).status == "waiting"


@pytest.mark.parametrize("state", [{"status": "expired"}, {"status": "canceled", "code": "price_moved"}])
def test_enroll_button_is_below_the_blocked_card(client, svc, phone, desk, page, me, state):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    set_order(client.app, o.id, **state)
    stock_ui._NOTICES.put((me, "confirm", str(o.id)), ("changed", errors.APPROVAL_MESSAGES["changed"], float("inf")))
    body = page("stock/confirm", id=o.id, device="phone-0009")["body"]
    i = next(i for i, n in enumerate(body) if n.get("color") == "status_blocked_bg" and errors.APPROVAL_MESSAGES["changed"] in n["children"][0]["text"])
    more = body[i + 1]
    assert (more["label"], more["variant"], more["width"], more["action"]["route"]) == ("이 휴대폰 등록하기", "outlined", "fill", "stock/device")


def test_calendar_uses_the_answer(svc, toss, page):
    toss.kr = {"today": {"date": "2026-11-25", "integrated": {"afterMarket": session("25T14:00:00", "25T20:00:00")}}}
    toss.us = {"today": {"date": "2026-11-25"}}
    assert "국내 애프터마켓 · 오후 8:00까지 · 미국 · 닫혀 있음" in shown(page("stock"))  # 지수 칸 아래 한 줄(UX-335 1-5)
