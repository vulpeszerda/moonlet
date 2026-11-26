"""주식 화면 시험·스냅샷용 가짜 토스 — 종목·숫자·시각은 모두 시안(UX-314)의 가짜 값이다. 진짜 토스에 닿지 않는다."""

import json
from datetime import UTC, datetime

import httpx
from sqlalchemy import insert, update

from moonlet_server.stock import StockService
from moonlet_server.stock.errors import APPROVAL_MESSAGES
from moonlet_server.stock.models import StockApprover, StockListing, StockOrder
from moonlet_server.ui.screens import stock as stock_ui

from test_stock import ID, KEK, SECRET
from test_stock_orders import FakeBroker, result, session

NOW = int(datetime(2026, 11, 25, 5, 31, tzinfo=UTC).timestamp() * 1000)  # 한국 오후 2:31
PHONE = "phone-0001"


def holding(symbol, name, country, qty, avg, last, amount, pnl, rate):
    cur = "KRW" if country == "KR" else "USD"
    return {"symbol": symbol, "name": name, "marketCountry": country, "currency": cur, "quantity": qty, "averagePurchasePrice": avg, "lastPrice": last,
            "marketValue": {"purchaseAmount": "0", "amount": amount, "amountAfterCost": amount},
            "profitLoss": {"amount": pnl, "amountAfterCost": pnl, "rate": rate, "rateAfterCost": rate}, "dailyProfitLoss": {"amount": "0", "rate": "0"}}


def overview(items, krw=("0", "0", "0", "0"), usd=(None, None, None, None)):
    """krw·usd = (원금, 평가, 손익, 오늘)."""
    p = lambda i: {"krw": krw[i], "usd": usd[i]}  # noqa: E731
    return {"totalPurchaseAmount": p(0), "marketValue": {"amount": p(1), "amountAfterCost": p(1)},
            "profitLoss": {"amount": p(2), "amountAfterCost": p(2), "rate": "0.5", "rateAfterCost": "0.5"},
            "dailyProfitLoss": {"amount": p(3), "rate": "0.5"}, "items": items}


HOLDINGS = overview([
    holding("000001", "가나전자", "KR", "12", "71200", "78500", "942000", "87600", "0.1025"),
    holding("000002", "다라바이오", "KR", "5", "120000", "112400", "562000", "-38000", "-0.0633"),
    holding("000004", "마바금융", "KR", "30", "41000", "41850", "1255500", "25500", "0.0207"),
    holding("ALFA", "알파", "US", "3", "182.4", "190.1", "570.3", "23.1", "0.0422"),
    holding("BETA", "베타", "US", "0.3527", "410", "402.1", "141.82", "-2.79", "-0.0193"),
], ("2684400", "2759500", "75100", "12300"), ("691.81", "712.12", "20.31", "-1.42"))
BIG = overview([holding("000009", "사아중공업", "KR", "6000", "193500", "214125", "1284750000", "123456700", "0.1063")],
               ("1161293300", "1284750000", "123456700", "-2140000"))
EMPTY = overview([])
MILLIONS = overview([holding("000001", "가나전자", "KR", "1200", "68211.935", "78500", "94200000", "12345678", "0.1508")],
                    ("81854322", "94200000", "12345678", "1440000"))  # 손익 8자리(#890)
SIX = overview([holding("000001", "가나전자", "KR", "12", "68212", "78500", "942000", "123456", "0.1508")],
               ("818544", "942000", "123456", "14400"))  # 손익 6자리 — 홈 세 칸이 버티는지 잰다(#890)


class ScreenBroker(FakeBroker):
    def __init__(self):
        super().__init__()
        self.held = HOLDINGS
        self.last |= {"000001": "78500", "000002": "112400", "000004": "41850", "000009": "214000", "ALFA": "190.1", "BETA": "402.1"}
        for s in ("000001", "000002", "000004", "000009"):
            self.currency[s], self.market[s] = "KRW", "KOSPI"
        for s in ("ALFA", "BETA"):
            self.currency[s], self.market[s] = "USD", "NASDAQ"
        self.names = {"000001": "가나전자", "000002": "다라바이오", "000004": "마바금융", "000009": "사아중공업", "ALFA": "알파", "BETA": "베타"}
        self.limits = {"upperLimitPrice": "101400", "lowerLimitPrice": "54600", "currency": "KRW"}
        self.power = {"KRW": "1240000", "USD": "356.2"}
        self.sellable = "12"
        self.us = {"today": {"date": "2026-11-25", "dayMarket": session("25T09:00:00", "25T16:50:00")}}
        p = "/api/v1/"
        self.override[p + "holdings"] = lambda r: result(self.held)
        self.override[p + "candles"] = lambda r: result({"candles": [{"timestamp": "2026-11-25T00:00:00+09:00", "closePrice": self.last.get(r.url.params["symbol"])},
                                                                     {"timestamp": "2026-11-24T00:00:00+09:00", "closePrice": {"BETA": "405.2", "ALFA": "188.3"}.get(r.url.params["symbol"], "77300")}]})
        self.override[p + "prices"] = lambda r: result([{"symbol": s, "lastPrice": self.last[s], "currency": self.currency[s],
                                                         "timestamp": "2026-11-25T14:31:00+09:00"} for s in r.url.params["symbols"].split(",") if s in self.last])
        self.override[p + "orders"] = self.order_list

    def order_list(self, r):
        if r.method == "POST":
            return self.answer(r)
        done = r.url.params["status"] == "CLOSED"
        want = r.url.params.get("symbol")
        return result({"orders": [o for o in self.orders.values() if (o["status"] not in ("PENDING", "PENDING_CANCEL", "PARTIAL")) == done
                                  and want in (None, o["symbol"])], "hasNext": False})

    def info(self, s):
        return super().info(s) | ({"name": self.names[s]} if s in self.names else {})

    def add_mock(self, oid="TOSS-OPEN", **kw):
        self.add(oid, **({"symbol": "000001", "price": "77000", "quantity": "2", "orderedAt": "2026-11-25T13:12:00+09:00",
                          "execution": {"filledQuantity": "0"}} | kw))


def clear_memory():
    for memo in (stock_ui._FORMS, stock_ui._FINDS, stock_ui._HELD, stock_ui._PICKS, stock_ui._NOTICES, stock_ui._NEXT):
        memo.clear()


def make_stock(app, broker, clock, **kw):
    """도는 앱에 가짜 토스를 끼운다."""
    settings = app.state.settings.model_copy(update={"stock_key": KEK, "dev_auth": False})
    app.state.stock = StockService(settings, app.state.db, broker.transport, now_ms=lambda: clock[0], sleep=lambda s: None, **kw)
    return app.state.stock


def add_phone(app, user_id, device=PHONE, label="가짜폰 A1", used_ms=NOW + 120_000):
    """등록된 휴대폰 한 줄(화면만 본다 — 서명은 test_stock_phone.py)."""
    phones = app.state.stock.phones
    with app.state.db.open() as s:
        row = StockApprover(user_id=user_id, device_id=device, label=label, public_key=b"x", mac=b"", created_ms=NOW - 86_400_000, used_ms=used_ms)
        s.add(row)
        s.flush()
        row.mac = phones.approver.mac(row)
        s.commit()
        return row.id


def add_listings(app, rows=(("000001", "가나전자"), ("000003", "가나전자우"))):
    with app.state.db.open() as s:
        s.execute(insert(StockListing), [{"market": "KOSPI", "symbol": a, "name": b, "security_type": "STOCK", "fetched_at": datetime(2026, 11, 25)} for a, b in rows])
        s.commit()


def set_order(app, order_id, **kw):
    with app.state.db.open() as s:
        s.execute(update(StockOrder).where(StockOrder.id == order_id).values(**kw))
        s.commit()


# 스냅샷 장면: 이름 → (누르기 전에 바꿀 것, route, params). 주문 확인은 status 표의 줄마다 하나
PHONE_HEADERS = {"X-Moonlet-Client": f"android/117/{PHONE}"}
CONFIRM_SCENES = ("waiting", "warned", "stopped", "market", "cancel", "expired", "sending", "accepted", "rejected", "notsent", "unknown", "closed", "moved",
                  "discarded")


def fill_stock(app, user_id):
    """모든 주식 장면의 상태를 만들고 {자리표: 값}을 돌린다."""
    clear_memory()
    clock, broker = [NOW], ScreenBroker()
    stock = make_stock(app, broker, clock)
    stock.register(user_id, ID, SECRET)
    add_listings(app)
    add_phone(app, user_id)
    add_phone(app, user_id, "phone-0002", "가짜폰 B2", NOW - 26 * 86_400_000)
    broker.add_mock()
    broker.add_mock("TOSS-DONE", status="FILLED", quantity="3", price="78000", orderedAt="2026-11-25T14:33:00+09:00", execution={"filledQuantity": "3"})
    broker.add_mock("TOSS-CUT", symbol="000004", status="CANCELED", quantity="5", price="41000", orderedAt="2026-11-24T10:05:00+09:00",
                    execution={"filledQuantity": "2"})
    desk = stock.orders_desk
    buy = lambda **kw: desk.draft(user_id, kw.pop("kind", "buy"), kw.pop("symbol", "000001"), kw.pop("quantity", 3),  # noqa: E731
                                  **({"price": "78000"} | kw))
    ids = {"waiting": buy(made_on="android").id, "stopped": buy(quantity=15, made_on="android").id,
           "market": buy(kind="sell", order_type="MARKET", price=None, made_on="android").id,
           "cancel": desk.draft_cancel(user_id, "TOSS-OPEN", made_on="android").id,
           # PC에서 적은 것(DV-1824)
           "pc": buy(made_on="desktop").id, "nova": buy(quantity=2, price="78100", made_on="nova").id,  # 노바가 적은 초안(LEADER-1141)
           "alfa": buy(kind="sell", symbol="ALFA", quantity=1, order_type="MARKET", price=None, made_on="android").id}
    broker.add_mock("TOSS-BANK", symbol="000004", price="41000")
    ids["pccancel"] = desk.draft_cancel(user_id, "TOSS-BANK", made_on="desktop").id
    del broker.orders["TOSS-BANK"]
    stock_ui._NOTICES.put((user_id, "confirm", str(ids["stopped"])), ("power", "주문 가능 금액이 부족해요", float("inf")))
    broker.power["KRW"] = "900000000"
    broker.us = {"today": {"date": "2026-11-25"}}
    ids["warned"] = buy(symbol="ALFA", quantity=1, price="190", made_on="android").id
    ids["pchigh"] = buy(symbol="000001", quantity=1100, price="100000", high_value_ok=True, made_on="desktop").id
    sent = {"sent_ms": NOW + 120_000}
    for name, kw in {
        "expired": {"status": "expired"}, "sending": {"status": "sending", **sent}, "accepted": {"status": "accepted", **sent},
        "rejected": {"status": "rejected", "code": "order-hours-closed", "http_status": 422, **sent,
                     "detail": json.dumps({"retryAfterAt": "2026-11-26T09:00:00+09:00", "nearestPrices": ["78000", "78100"]})},
        "notsent": {"status": "not_sent", "code": "network", **sent}, "closed": {"status": "closed", **sent},
        "moved": {"status": "canceled", "code": "price_moved"}, "discarded": {"status": "canceled", "code": "discarded"},
    }.items():
        ids[name] = buy(kind="sell" if name == "moved" else "buy", symbol="000002" if name == "moved" else "000004", quantity=4 if name == "moved" else 2, price="78000").id
        set_order(app, ids[name], **kw)
    buy(kind="sell", symbol="000002", quantity=4, made_on="desktop", moved_from=ids["moved"])
    ids["lostkey"] = buy(made_on="android").id  # 기다리는 새 등록이 풀림(#890)
    set_order(app, ids["lostkey"], status="expired")
    stock_ui._NOTICES.put((user_id, "confirm", str(ids["lostkey"])), ("changed", APPROVAL_MESSAGES["changed"], float("inf")))
    ids["unknown"] = buy().id
    set_order(app, ids["unknown"], status="unknown", code="no_answer", **sent)
    broker.add_mock("TOSS-LIKE", quantity="3", price="78000", status="PENDING", orderedAt="2026-11-25T14:33:08+09:00")
    broker.power["KRW"] = "1240000"
    broker.us = {"today": {"date": "2026-11-25", "dayMarket": session("25T09:00:00", "25T16:50:00")}}
    broker.override["/cdn-cgi/trace"] = lambda r: httpx.Response(200, text="ip=203.0.113.10\n")
    stock_ui._FINDS.put((user_id,), "가나")
    stock_ui._FORMS.put((user_id, "000001", "buy"), {"type": "LIMIT", "qty": "3", "price": "78000", "high_for": None})
    stock_ui._FORMS.put((user_id, "000004", "buy"), {"type": "LIMIT", "qty": "3", "price": "41000", "high_for": None})
    return {f"{{stock-{k}}}": str(v) for k, v in ids.items()}, broker
