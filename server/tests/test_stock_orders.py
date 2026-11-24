"""주식 PR-2 주문 엔진(LEADER-1081, AR-56 13절 중 한 번만·불명·금액·사람만·격리). 가짜 토스 서버로만 돈다 — 실주문 없음."""

import json
import logging
import sqlite3
import threading
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_messaging import auth, client, push  # noqa: F401
from test_stock import ACCOUNT_NO, B, ID, ID2, KEK, SECRET, SECRET2, FakeToss, code, make, me, svc  # noqa: F401
from test_user_id_reuse import invite, remove
from test_ws_lifetime import login

from moonlet_server.main import create_app
from moonlet_server.stock import ApprovalError, Origin, StockError, errors
from moonlet_server.stock.approval import DENY_ALL, approval_text, order_digest
from moonlet_server.stock.models import StockCredential, StockOrder

OK = {"result": {"orderId": "TOSS-ORDER-1"}}
NOW = int(datetime(2026, 11, 25, 1, 0, tzinfo=UTC).timestamp() * 1000)  # 한국 10:00


def result(v):
    return httpx.Response(200, json={"result": v})


def error(status, c, data=None):
    return httpx.Response(status, json={"error": {"code": c, "message": "x", "data": data}})


def session(a, b):
    return {"startTime": f"2026-11-{a}+09:00", "endTime": f"2026-11-{b}+09:00"}


def boom(exc):
    def raise_(request):
        raise exc("x", request=request)
    return raise_


class FakeBroker(FakeToss):
    def __init__(self):
        super().__init__()
        self.last = {"005930": "70000", "AAPL": "185.5"}
        self.currency = {"005930": "KRW", "AAPL": "USD"}
        self.market = {"005930": "KOSPI", "AAPL": "NASDAQ"}
        self.limits = {"upperLimitPrice": "91000", "lowerLimitPrice": "1", "currency": "KRW"}
        self.power = {"KRW": "99999999999", "USD": "9999999"}
        self.sellable = "100"
        self.rate = "1400"
        self.orders = {}
        day = {"date": "2026-11-25", "integrated": {"regularMarket": session("25T09:00:00", "25T15:30:00")}}
        self.kr = {"today": day}
        self.us = {"today": {"date": "2026-11-25", "dayMarket": session("25T09:00:00", "25T16:50:00")}}
        self.answer = lambda r: httpx.Response(200, json={"result": {"orderId": "TOSS-ORDER-1", "clientOrderId": json.loads(r.content).get("clientOrderId")}})
        p = "/api/v1/"
        self.override = {
            p + "stocks": lambda r: result([self.info(s) for s in r.url.params["symbols"].split(",") if s in self.currency]),
            p + "prices": lambda r: result([{"symbol": s, "lastPrice": self.last[s], "currency": self.currency[s], "timestamp": "2026-11-25T09:59:00+09:00"}
                                            for s in r.url.params["symbols"].split(",")]),
            p + "price-limits": lambda r: result(self.limits),
            p + "buying-power": lambda r: result({"currency": r.url.params["currency"], "cashBuyingPower": self.power[r.url.params["currency"]]}),
            p + "sellable-quantity": lambda r: result({"sellableQuantity": self.sellable}),
            p + "exchange-rate": lambda r: result({"baseCurrency": "USD", "quoteCurrency": "KRW", "rate": self.rate}),
            p + "market-calendar/KR": lambda r: result(self.kr),
            p + "market-calendar/US": lambda r: result(self.us),
            p + "orders": lambda r: self.answer(r) if r.method == "POST" else result({"orders": [o for o in self.orders.values() if (
                o["status"] in ("FILLED", "CANCELED")) == (r.url.params["status"] == "CLOSED")], "hasNext": False}),
        }

    def info(self, s):
        return {"symbol": s, "name": {"005930": "삼성전자"}.get(s, "애플"), "market": self.market[s], "currency": self.currency[s], "status": "ACTIVE"}

    def add(self, oid="ORIG-1", status="PENDING", **kw):
        self.orders[oid] = {"orderId": oid, "symbol": "005930", "side": "BUY", "orderType": "LIMIT", "status": status, "price": "70000",
                            "quantity": "10", "currency": "KRW", "orderedAt": "2026-11-25T10:00:05+09:00", "execution": {"filledQuantity": "3"}} | kw
        self.override[f"/api/v1/orders/{oid}"] = lambda r: result(self.orders[oid])
        self.override[f"/api/v1/orders/{oid}/cancel"] = lambda r: self.answer(r)

    def sent(self):
        return [r for r in self.seen if r.method == "POST" and r.url.path.startswith("/api/v1/orders")]


class Yes:
    """시험에만 있는 가짜 검사기."""

    def __init__(self, *steps, key=5):
        self.steps, self.key, self.calls = list(steps), key, []

    def check(self, session, order, proof, origin):
        self.calls.append((order.status, order.id, proof))
        if len(self.calls) <= len(self.steps) and (step := self.steps[len(self.calls) - 1]):
            return step(session, order)
        return self.key


def no(session, order):
    raise ApprovalError("signature")


@pytest.fixture
def toss():
    return FakeBroker()


@pytest.fixture
def clock():
    return [NOW]


@pytest.fixture
def desk(client, make, me, clock):  # noqa: F811
    s = make(now_ms=lambda: clock[0])
    s.register(me, ID, SECRET)
    return s.orders_desk


def hub(device="phone", user_id=0, on=False):
    c = SimpleNamespace(user_id=user_id, rc_state={"enabled": on})
    return SimpleNamespace(get=lambda d: c if d == device else None)


def origin(user_id, **kw):
    return Origin(user_id, "android", "phone", hub(user_id=user_id, **kw))


@pytest.fixture
def press(client, desk, me):  # noqa: F811
    def go(o, approver=None, digest=None, user_id=None, at=None, deny=False):
        user_id = user_id or me
        with client.app.state.db.open() as s:
            kw = {} if deny else {"approver": approver or Yes()}
            return desk.confirm(s, user_id, o.id, digest or o.digest, {"sig": "FAKE-PROOF"}, at or origin(user_id), **kw)
    return go


@pytest.fixture
def buy(desk, me):  # noqa: F811
    return lambda **kw: desk.draft(me, kw.pop("kind", "buy"), kw.pop("symbol", "005930"), kw.pop("quantity", 10), **({"price": "70000"} | kw))


def row(client, order_id):  # noqa: F811
    with client.app.state.db.open() as s:
        return s.get(StockOrder, order_id)


def poke(client, order_id, **kw):  # noqa: F811
    with client.app.state.db.open() as s:
        s.execute(update(StockOrder).where(StockOrder.id == order_id).values(**kw))
        s.commit()


# ---- 본인 확인 ----


def test_without_approver_nothing_is_ever_sent(client, desk, toss, buy, press, me):  # noqa: F811
    o = buy()
    with pytest.raises(ApprovalError) as e:
        press(o, deny=True)
    assert e.value.code == "not_configured"
    with client.app.state.db.open() as s:
        assert code(desk.confirm, s, me, o.id, o.digest, {"sig": "x"}, origin(me), None) == "not_configured"
        assert code(desk.confirm, s, me, o.id, o.digest, {"sig": "x"}, origin(me), DENY_ALL) == "not_configured"
    toss.add()
    c = desk.draft_cancel(me, "ORIG-1")
    assert code(press, c, deny=True) == "not_configured"
    assert toss.sent() == [] and desk.get(me, o.id).status == desk.get(me, c.id).status == "waiting"


@pytest.mark.parametrize("bad", [0, -1, True, None, "5", 1.0])
def test_odd_approver_answers_are_refused(toss, desk, buy, press, me, bad):
    o = buy()
    assert code(press, o, Yes(key=bad)) == "failed" and code(press, o, Yes(None, lambda s, r: bad)) == "failed"
    assert toss.sent() == [] and desk.get(me, o.id).status == "waiting"


def test_approver_is_asked_twice_and_key_is_kept(client, toss, buy, press):  # noqa: F811
    o, yes = buy(), Yes()
    assert press(o, yes).status == "accepted"
    assert [c[0] for c in yes.calls] == ["waiting", "sending"] and all(c[1:] == (o.id, {"sig": "FAKE-PROOF"}) for c in yes.calls)
    assert row(client, o.id).approver_id == 5


@pytest.mark.parametrize("steps", [(no,), (None, no)])
def test_failed_check_leaves_waiting(client, toss, buy, press, steps):  # noqa: F811
    o = buy()
    calls = len(toss.seen)
    assert code(press, o, Yes(*steps)) == "signature"
    r = row(client, o.id)
    assert (r.status, r.sent_ms, r.approver_id) == ("waiting", None, None) and toss.sent() == []
    assert (len(toss.seen) == calls) == (len(steps) == 1)  # 첫 검사에서 막히면 토스를 부르지 않는다
    assert press(o).status == "accepted" and len(toss.sent()) == 1


def test_approver_errors_are_hidden_and_refused(toss, buy, press, caplog):
    def crash(s, r):
        raise RuntimeError("FAKE-PROOF leaked")
    o = buy()
    assert code(press, o, Yes(None, crash)) == "failed" and toss.sent() == []
    assert "FAKE-PROOF" not in caplog.text


def test_approver_that_rolls_back_cannot_send(client, toss, buy, press):  # noqa: F811
    o = buy()
    assert code(press, o, Yes(None, lambda s, r: s.rollback() or 5)) == "failed"
    assert toss.sent() == [] and row(client, o.id).status == "waiting"


def test_remote_controlled_device_is_refused(toss, buy, press, me):
    o = buy()
    assert code(press, o, at=origin(me, on=True)) == "remote_control"
    state = {"enabled": False}
    c = SimpleNamespace(user_id=me, rc_state=state)
    live = Origin(me, "desktop", "phone", SimpleNamespace(get=lambda d: c))
    assert code(press, o, Yes(lambda s, r: state.update(enabled=True) or 5), at=live) == "remote_control"  # 확인하는 사이 켜짐
    assert toss.sent() == []


def test_origin_must_be_the_person_and_a_device(toss, buy, press, me):
    o = buy()
    for at in (Origin(me + 1, "android", "phone", hub()), Origin(me, "android", "", hub()), "android"):
        assert code(press, o, at=at) == "origin"
    assert toss.sent() == []


# ---- 한 번만 ----


def test_body_is_sent_exactly_as_frozen(client, toss, buy, press):  # noqa: F811
    o = buy()
    body = row(client, o.id).body
    done = press(o)
    [r] = toss.sent()
    assert r.content.decode() == body and r.headers["x-tossinvest-account"] == "7" and r.url.path == "/api/v1/orders"
    sent = json.loads(body)
    assert len(sent.pop("clientOrderId")) == 32
    assert sent == {"symbol": "005930", "side": "BUY", "orderType": "LIMIT", "timeInForce": "DAY", "quantity": "10", "price": "70000"}
    assert (done.status, done.toss_order_id, done.message) == ("accepted", "TOSS-ORDER-1", "")


def test_second_press_only_shows_state(toss, buy, press):
    o = buy()
    press(o)
    assert press(o).status == "accepted" and len(toss.sent()) == 1


def test_twelve_threads_send_one(toss, buy, press):
    o, out, barrier = buy(), [], threading.Barrier(12)

    def go():
        barrier.wait()
        try:
            out.append(press(o).status)
        except StockError as e:
            out.append(e.code)

    threads = [threading.Thread(target=go) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(out) == 12 and len(toss.sent()) == 1 and "accepted" in out


@pytest.mark.parametrize("status", ["sending", "unknown"])
def test_same_side_waits_for_the_first_result(client, toss, buy, press, status):  # noqa: F811
    """같은 종목·방향의 두 초안: 앞의 결과를 모르는 동안 둘째는 나가지 않는다."""
    a, b = buy(), buy()
    poke(client, a.id, status=status)
    assert code(press, b) == "pending" and toss.sent() == []
    poke(client, a.id, status="accepted")
    assert press(b).status == "accepted" and len(toss.sent()) == 1


def test_expired_changed_and_rekeyed_are_not_sent(client, desk, toss, buy, press, clock, svc, me):  # noqa: F811
    o = buy()
    assert code(press, o, digest="0" * 64) == "changed" and code(press, o, digest="한글") == "changed"
    clock[0] += 119_999
    assert desk.get(me, o.id).status == "waiting"
    clock[0] += 1
    assert press(o).status == "expired" and desk.get(me, o.id).status == "expired"
    o2 = buy()
    desk._stock.register(me, ID2, SECRET2)
    assert press(o2).status == "canceled"
    o3 = buy()
    poke(client, o3.id, status="waiting", cred_ver=1)
    assert code(press, o3) == "changed"
    assert toss.sent() == []


@pytest.mark.parametrize("change", [{"body": '{"quantity":"999"}'}, {"view": "{}"}, {"nonce": "x"}, {"account_seq": 8}, {"kind": "sell"},
                                    {"expires_ms": NOW * 2}, {"orig_order_id": "X"}, {"client_order_id": "x"}])
def test_tampered_row_is_not_sent(client, toss, buy, press, change):  # noqa: F811
    o = buy()
    poke(client, o.id, **change)
    assert code(press, o) == "changed" and toss.sent() == []


def test_row_tampered_between_checks_is_not_sent(client, toss, buy, press):  # noqa: F811
    o = buy()
    body = row(client, o.id).body.replace('"quantity":"10"', '"quantity":"99"')

    def swap(s, r):
        s.rollback()
        poke(client, o.id, body=body)
        return 5

    assert code(press, o, Yes(swap)) == "changed" and toss.sent() == [] and row(client, o.id).status == "waiting"


def test_key_replaced_while_checking(client, desk, toss, buy, press, me):  # noqa: F811
    o = buy()
    old = toss.override["/api/v1/market-calendar/KR"]

    def rekey(r):  # 검산 도중 다른 기기에서 키가 바뀜
        with client.app.state.db.open() as s:
            s.execute(update(StockCredential).values(ver=StockCredential.ver + 1))
            s.commit()
        return old(r)

    toss.override["/api/v1/market-calendar/KR"] = rekey
    with pytest.raises(StockError):
        press(o)
    assert toss.sent() == []


def test_digest_covers_every_frozen_column(client, buy):  # noqa: F811
    r = row(client, buy().id)
    base = order_digest(r)
    assert base == r.digest
    for name, value in {"kind": "sell", "user_id": 99, "account_seq": 99, "cred_ver": 1, "client_order_id": "z", "orig_order_id": "z", "body": "{}",
                        "view": "{}", "nonce": "z", "expires_ms": 1}.items():
        old = getattr(r, name)
        setattr(r, name, value)
        assert order_digest(r) != base, name
        setattr(r, name, old)
    r.digest, r.status, r.approver_id = "x", "sending", 3  # 저장된 digest·상태는 보지 않는다
    assert order_digest(r) == base


# ---- 결과 나누기 ----


@pytest.mark.parametrize("answer", [
    boom(httpx.ReadTimeout), boom(httpx.WriteTimeout), boom(httpx.ReadError), boom(httpx.RemoteProtocolError), boom(httpx.PoolTimeout),
    boom(lambda m, request: RuntimeError(m)),
    lambda r: httpx.Response(500, text="oops"), lambda r: error(500, "maintenance"), lambda r: httpx.Response(408), lambda r: httpx.Response(302),
    lambda r: error(409, "request-in-progress"), lambda r: error(409, "already-processing"), lambda r: httpx.Response(409, text="<html>"),
    lambda r: httpx.Response(200, text="{broken"), lambda r: httpx.Response(200, json={"result": {}}), lambda r: httpx.Response(200, json=[]),
    lambda r: httpx.Response(200, json={"result": {"orderId": ""}}), lambda r: httpx.Response(200, json={"result": {"orderId": 5}}),
    lambda r: httpx.Response(200, json={"result": {"orderId": "X", "clientOrderId": "someone-else"}}),
])
def test_unsure_answers_become_unknown_and_are_never_resent(toss, desk, buy, press, me, answer):
    o = buy()
    toss.answer = answer
    done = press(o)
    assert (done.status, done.message, done.toss_order_id) == ("unknown", errors.MSG_UNKNOWN, None)
    toss.answer = lambda r: httpx.Response(200, json=OK)
    assert press(o).status == "unknown" and desk.recover() == 0 and len(toss.sent()) == 1


@pytest.mark.parametrize("status,c,text", [
    (400, "invalid-request", errors.MSG_ORDER_REFUSED), (401, "token-revoked", errors.MSG_BAD_KEY), (403, "access_denied", errors.MSG_IP),
    (404, "order-not-found", errors.MSG_ORDER_REFUSED), (429, "rate-limit-exceeded", errors.MSG_RATE),
    (422, "order-hours-closed", errors.ORDER_MESSAGES["order-hours-closed"]), (422, "max-order-amount-exceeded", errors.ORDER_MESSAGES["max-order-amount-exceeded"]),
    (409, "opposite-pending-order-exists", errors.ORDER_MESSAGES["opposite-pending-order-exists"]), (422, "A-Z-unreadable", errors.MSG_ORDER_REFUSED),
])
def test_refused_once(toss, buy, press, status, c, text):
    o = buy()
    toss.answer = lambda r: error(status, c)
    done = press(o)
    assert (done.status, done.message) == ("rejected", text)
    assert press(o).status == "rejected" and len(toss.sent()) == 1


@pytest.mark.parametrize("exc", [httpx.ConnectError, httpx.ConnectTimeout])
def test_no_connection_is_not_sent(toss, buy, press, exc):
    o = buy()
    toss.answer = boom(exc)
    done = press(o)
    assert (done.status, done.message) == ("not_sent", errors.MSG_NOT_SENT) and press(o).status == "not_sent" and len(toss.sent()) == 1


def test_token_failure_is_not_sent(toss, desk, buy, press, me):
    o = buy()

    def lose(s, r):
        desk._stock._tokens.forget(me)
        toss.override["/oauth2/token"] = httpx.Response(503)
        return 5

    assert press(o, Yes(None, lose)).status == "not_sent" and toss.sent() == []


def test_order_401_is_not_repeated_but_next_query_renews(toss, desk, buy, press, me):
    o = buy()
    toss.answer = lambda r: error(401, "token-revoked")
    issued = len(toss.issued)
    assert press(o).status == "rejected" and len(toss.sent()) == 1 and len(toss.issued) == issued
    desk._stock.accounts(me)
    assert len(toss.issued) == issued + 1


def test_refusal_details_are_filtered(toss, buy, press):
    toss.answer = lambda r: error(422, "order-hours-closed", {"retryAfterAt": "2026-01-02T09:00:00+09:00", "x": SECRET})
    assert press(buy()).detail == {"retryAfterAt": "2026-01-02T09:00:00+09:00"}
    toss.answer = lambda r: error(400, "invalid-request", {"tickSize": "100", "nearestPrices": ["50100", SECRET, "50200"], "retryAfterAt": SECRET})
    assert press(buy()).detail == {"tickSize": "100", "nearestPrices": ["50100", "50200"]}


def test_result_that_cannot_be_stored_stays_sending(client, desk, toss, buy, press, me, monkeypatch, caplog):  # noqa: F811
    o = buy()
    with client.app.state.db.open() as held:
        def lock(r):
            poke(client, 0, code=None)
            monkeypatch.setattr(desk, "_db", SimpleNamespace(open=lambda: (_ for _ in ()).throw(RuntimeError("db"))))
            return httpx.Response(200, json=OK)
        toss.answer = lock
        with pytest.raises(RuntimeError):
            desk.confirm(held, me, o.id, o.digest, {}, origin(me), Yes())
    monkeypatch.undo()
    assert row(client, o.id).status == "sending" and "결과를 적지 못함" in caplog.text
    assert desk.recover() == 1 and desk.get(me, o.id).status == "unknown" and len(toss.sent()) == 1


def test_restart_turns_sending_into_unknown(client, desk, toss, buy, me):  # noqa: F811
    o, w = buy(), buy(symbol="AAPL", price="185.5")
    poke(client, o.id, status="sending", sent_ms=NOW)
    with TestClient(create_app(client.app.state.settings)):
        pass
    r = row(client, o.id)
    assert (r.status, r.code) == ("unknown", "restart") and row(client, w.id).status == "waiting" and toss.sent() == []


# ---- 확인 필요 풀기 ----


@pytest.fixture
def lost(toss, buy, press):
    o = buy()
    toss.answer = boom(httpx.ReadTimeout)
    assert press(o).status == "unknown"
    toss.answer = lambda r: httpx.Response(200, json={"result": {"orderId": f"TOSS-{len(toss.sent())}"}})
    return o


def test_unknown_blocks_same_side_only(toss, desk, lost, buy, press, me):
    again = buy()
    assert code(press, again) == "pending"
    assert press(buy(kind="sell")).status == "accepted" and press(buy(symbol="AAPL", price="185.5")).status == "accepted"
    assert desk.resolve(me, lost.id).status == "closed"
    assert press(again).status == "accepted" and code(desk.resolve, me, lost.id) == "not_unknown"


def test_candidates_and_pick(client, toss, desk, lost, me, auth, svc):  # noqa: F811
    toss.add("HIT")
    toss.add("DONE", status="FILLED")
    toss.add("SIDE", side="SELL")
    toss.add("QTY", quantity="11")
    toss.add("PRICE", price="70001")
    toss.add("OLD", orderedAt="2026-11-25T09:57:59+09:00")
    toss.add("LATE", orderedAt="2026-11-25T10:10:01+09:00")
    toss.add("OTHER", symbol="000660")
    assert {o["orderId"] for o in desk.candidates(me, lost.id)} == {"HIT", "DONE"}
    assert desk.get(me, lost.id).status == "unknown"  # 자동으로 잇지 않는다
    assert code(desk.resolve, me, lost.id, "SIDE") == "not_candidate"
    done = desk.resolve(me, lost.id, "HIT")
    assert (done.status, done.toss_order_id) == ("accepted", "HIT") and len(toss.sent()) == 1
    assert code(desk.candidates, me, lost.id) == "not_unknown"


def test_one_toss_order_is_linked_once(client, toss, desk, lost, press, buy, me):  # noqa: F811
    toss.add("HIT")
    desk.resolve(me, lost.id, "HIT")
    toss.answer = boom(httpx.ReadTimeout)
    o = buy()
    assert press(o).status == "unknown"
    assert desk.candidates(me, o.id) == [] and code(desk.resolve, me, o.id, "HIT") == "not_candidate"


def test_unknown_after_key_change(client, desk, lost, toss, me):  # noqa: F811
    stock = desk._stock
    assert code(stock.register, me, ID2, SECRET2) == "order_unknown" and code(stock.remove, me) == "order_unknown"
    assert stock.register(me, ID2, SECRET2, accept_unknown=True).saved
    assert code(desk.candidates, me, lost.id) == "key_changed" and desk.resolve(me, lost.id).status == "closed"


# ---- 취소 ----


def test_cancel_is_sent_once(client, desk, toss, press, me):  # noqa: F811
    toss.add()
    o = desk.draft_cancel(me, "ORIG-1")
    done = press(o)
    [r] = toss.sent()
    assert (r.url.path, r.content, r.headers["x-tossinvest-account"]) == ("/api/v1/orders/ORIG-1/cancel", b"{}", "7")
    assert done.status == "accepted" and press(o).status == "accepted" and len(toss.sent()) == 1


def test_cancel_drafts_differ_and_replace(client, desk, toss, press, me):  # noqa: F811
    toss.add()
    a, b = desk.draft_cancel(me, "ORIG-1"), desk.draft_cancel(me, "ORIG-1")
    ra, rb = row(client, a.id), row(client, b.id)
    assert ra.nonce != rb.nonce and a.digest != b.digest and (ra.status, rb.status) == ("canceled", "waiting")
    assert code(press, b, digest=a.digest) == "changed"  # 앞 취소의 서명을 다시 쓰지 못한다
    assert press(a).status == "canceled" and toss.sent() == []


def test_unfinished_cancel_blocks_another(desk, toss, press, me):
    toss.add()
    o = desk.draft_cancel(me, "ORIG-1")
    toss.answer = boom(httpx.ReadTimeout)
    assert press(o).status == "unknown" and code(desk.draft_cancel, me, "ORIG-1") == "cancel_pending"
    assert [x["orderId"] for x in desk.candidates(me, o.id)] == ["ORIG-1"]
    assert code(desk.resolve, me, o.id, "ORIG-1") == "not_candidate"
    assert desk.resolve(me, o.id).status == "closed" and desk.draft_cancel(me, "ORIG-1").status == "waiting"


@pytest.mark.parametrize("c", ["already-filled", "already-canceled", "already-modified", "already-rejected", "cancel-restricted"])
def test_cancel_refusals(desk, toss, press, me, c):
    toss.add()
    toss.answer = lambda r: error(422 if c == "cancel-restricted" else 409, c)
    done = press(desk.draft_cancel(me, "ORIG-1"))
    assert (done.status, done.message) == ("rejected", errors.ORDER_MESSAGES[c])


@pytest.mark.parametrize("status", ["FILLED", "CANCELED", "REJECTED", "REPLACED", "CANCEL_REJECTED", "REPLACE_REJECTED", "PENDING_CANCEL"])
def test_ended_order_cannot_be_canceled(desk, toss, press, me, status):
    toss.add()
    o = desk.draft_cancel(me, "ORIG-1")
    toss.orders["ORIG-1"]["status"] = status
    assert code(press, o) == "not_open" and code(desk.draft_cancel, me, "ORIG-1") == "not_open" and toss.sent() == []


@pytest.mark.parametrize("status", ["PENDING", "PARTIAL_FILLED", "SOMETHING_NEW"])
def test_open_and_new_states_can_be_canceled(desk, toss, me, status):
    toss.add(status=status)
    assert desk.draft_cancel(me, "ORIG-1").status == "waiting"


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "a b", "a?x=1", "한글", None, 5, "x" * 201, "."])
def test_bad_cancel_number_never_leaves(desk, toss, me, bad):
    toss.seen.clear()
    assert code(desk.draft_cancel, me, bad) == "no_order" and toss.seen == []


# ---- 금액·검산 ----


@pytest.mark.parametrize("q", [0, -1, "0.5", "1.0", "1e3", "01", " 1", "١", "", None, True, 1.5, "9999999999"])
def test_only_whole_shares(toss, buy, q):
    toss.seen.clear()
    assert code(buy, quantity=q) == "bad_quantity" and toss.seen == []


@pytest.mark.parametrize("symbol,price", [("005930", "0"), ("005930", "-1"), ("005930", "1e5"), ("005930", "70000.5"), ("005930", "NaN"),
                                          ("005930", "70,000"), ("005930", None), ("AAPL", "185.555"), ("AAPL", "0.12345"), ("AAPL", "Infinity")])
def test_bad_prices(toss, buy, symbol, price):
    assert code(buy, symbol=symbol, price=price) == "bad_price"


def test_market_order_takes_no_price_and_kinds_are_fixed(buy):
    assert code(buy, order_type="MARKET") == "bad_price"
    assert code(buy, kind="cancel") == code(buy, kind="modify") == code(buy, order_type="STOP") == "bad_input"


@pytest.mark.parametrize("price,sent", [("185.50", "185.5"), ("0.0100", "0.01"), ("100", "100"), ("0.0001", "0.0001")])
def test_numbers_are_plain_text(client, buy, price, sent):  # noqa: F811
    body = json.loads(row(client, buy(symbol="AAPL", price=price, quantity=100000, high_value_ok=True).id).body)
    assert (body["price"], body["quantity"]) == (sent, "100000")


def test_dollars_are_never_counted_as_won(client, toss, buy):  # noqa: F811
    toss.power["KRW"] = "0"
    toss.seen.clear()
    o = buy(symbol="AAPL", price="185.5", quantity=10)
    assert (o.view["currency"], o.view["amount"], o.view["krw"], o.view["high"]) == ("USD", "1855", "2597000", False)
    assert [r.url.params["currency"] for r in toss.gets("/api/v1/buying-power")] == ["USD"]
    assert "주문 금액 $1,855.00(달러)" in o.text


@pytest.mark.parametrize("kw,high", [
    ({"price": "99990000", "quantity": 1}, False), ({"price": "99999999", "quantity": 1}, False), ({"price": "100000000", "quantity": 1}, True),
    ({"symbol": "AAPL", "price": "1000", "quantity": 71}, False), ({"symbol": "AAPL", "price": "1000", "quantity": 72}, True),
    ({"symbol": "AAPL", "price": "71428.57", "quantity": 1}, False), ({"symbol": "AAPL", "price": "71428.58", "quantity": 1}, True),
    ({"kind": "sell", "price": "100000000", "quantity": 1}, True),
])
def test_high_value_boundary(client, toss, buy, kw, high):  # noqa: F811
    toss.limits["upperLimitPrice"] = "900000000"
    if high:
        assert code(buy, **kw) == "high_value" and code(buy, **kw, high_value_ok="yes") == "high_value"
    body = json.loads(row(client, buy(**kw, high_value_ok=True).id).body)
    assert body.get("confirmHighValueOrder") is (True if high else None)  # 1억원 미만이면 표시해도 넣지 않는다


def test_domestic_market_buy_uses_upper_limit(toss, buy):
    toss.limits["upperLimitPrice"] = "91000"
    o = buy(order_type="MARKET", price=None, quantity=1000)
    assert (o.view["amount"], o.view["krw"]) == ("70000000", "91000000")
    toss.limits["upperLimitPrice"] = "100000"
    assert code(buy, order_type="MARKET", price=None, quantity=1000) == "high_value"
    for broken in ({"upperLimitPrice": None, "currency": "KRW"}, {"currency": "USD", "upperLimitPrice": "1"}):
        toss.limits = broken
        assert code(buy, order_type="MARKET", price=None) == "no_amount"


def test_dollar_rate_is_required(toss, buy):
    for rate in (None, "0", "x"):
        toss.rate = rate
        assert code(buy, symbol="AAPL", price="185.5") == "no_amount"
    toss.override["/api/v1/exchange-rate"] = httpx.Response(500)
    with pytest.raises(StockError):
        buy(symbol="AAPL", price="185.5")


@pytest.mark.parametrize("currency,market", [(None, "KOSPI"), ("USD", "KOSPI"), ("KRW", "NASDAQ"), ("EUR", "XETRA"), ("KRW", None)])
def test_unknown_currency_is_blocked(toss, buy, currency, market):
    toss.currency["005930"], toss.market["005930"] = currency, market
    assert code(buy) == "currency"


def test_unknown_stock_is_blocked(buy):
    assert code(buy, symbol="NOPE") == "no_stock" and code(buy, symbol="A,B") == "bad_symbol"


def test_limits(toss, buy):
    toss.limits = {"upperLimitPrice": "80000", "lowerLimitPrice": "60000", "currency": "KRW"}
    assert code(buy, price="80100") == code(buy, price="59900") == "limit"
    assert buy(price="80000").warnings == () and buy(price="60000").warnings == ()
    toss.override["/api/v1/price-limits"] = httpx.Response(500)
    assert buy().warnings == (errors.ORDER_WARNINGS["limits_unknown"],)


def test_buying_power(toss, buy):
    toss.power = {"KRW": "699999", "USD": "1854"}
    assert code(buy) == "power"
    short = (errors.ORDER_WARNINGS["power_short"],)
    assert buy(symbol="AAPL", price="185.5").warnings == short and buy(order_type="MARKET", price=None).warnings == short
    toss.power = {"KRW": "700000", "USD": "1855"}
    assert buy().warnings == buy(symbol="AAPL", price="185.5").warnings == ()
    toss.power = {"KRW": None, "USD": None}
    for kw in ({}, {"symbol": "AAPL", "price": "185.5"}, {"order_type": "MARKET", "price": None}):
        assert code(buy, **kw) == "bad_response"


def test_sellable(toss, buy):
    toss.sellable, toss.power = "10.9", {"KRW": None, "USD": None}
    assert buy(kind="sell").status == "waiting" and code(buy, kind="sell", quantity=11) == "sellable"
    toss.sellable = None
    assert code(buy, kind="sell") == "bad_response"


def test_market_hours_are_a_warning(toss, buy, clock):
    closed = (errors.ORDER_WARNINGS["market_closed"],)
    clock[0] += 10 * 3600_000  # 한국 20:00
    assert buy().warnings == closed and buy(symbol="AAPL", price="185.5").warnings == closed
    toss.us = {"today": {"date": "2026-11-25"}, "previousBusinessDay": {"date": "2026-11-24", "afterMarket": session("25T05:00:00", "25T21:00:00")}}
    assert buy(symbol="AAPL", price="185.5").warnings == ()
    assert toss.gets("/api/v1/market-calendar/US")[-1].url.params["date"] == "2026-11-25"
    toss.kr = {}
    assert buy().warnings == (errors.ORDER_WARNINGS["calendar_unknown"],)


def test_market_price_moved(client, desk, toss, buy, press, me):  # noqa: F811
    o = buy(order_type="MARKET", price=None)
    assert "예상 금액 약 700,000원(원화)" in o.text and o.view["as_of"] == "11-25 09:59"
    toss.last["005930"] = "71401"  # 2% 넘게
    again = press(o)
    assert again.id != o.id and (again.status, again.view["last"]) == ("waiting", "71401") and toss.sent() == []
    assert desk.get(me, o.id).code == "price_moved" and press(o).status == "canceled"
    toss.last["005930"] = "72829.02"  # 딱 2%
    assert press(again).status == "accepted"
    assert "price" not in json.loads(row(client, again.id).body) and len(toss.sent()) == 1


def test_moved_into_high_value_asks_again(toss, buy, press):
    o = buy(kind="sell", order_type="MARKET", price=None, quantity=100)
    toss.last["005930"] = "1000000"
    assert code(press, o) == "high_value" and toss.sent() == []
    limit = buy(symbol="AAPL", price="1000", quantity=71)
    toss.rate = "1500"  # 환율만 올라 1억원을 넘음
    assert code(press, limit) == "high_value" and toss.sent() == []


def test_checks_run_again_before_sending(toss, desk, buy, press, me):
    o = buy()
    toss.power["KRW"] = "1"
    assert code(press, o) == "power" and toss.sent() == [] and desk.get(me, o.id).status == "waiting"
    toss.power["KRW"] = "700000"
    assert press(o).status == "accepted"


# ---- 격리 ----


def test_other_people_see_nothing(client, desk, toss, buy, press, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    desk._stock.register(b, ID2, SECRET2)
    o = buy()
    for fn, a in ((desk.get, (b, o.id)), (desk.discard, (b, o.id)), (desk.candidates, (b, o.id)), (desk.resolve, (b, o.id)), (desk.get, (b, 999))):
        with pytest.raises(StockError) as e:
            fn(*a)
        assert (e.value.code, e.value.message) == ("no_order", errors.MSG_NO_ORDER)
    assert code(press, o, user_id=b) == "no_order"
    assert desk.recent(b) == [] and [x.id for x in desk.recent(me)] == [o.id] and toss.sent() == []


def test_people_order_with_their_own_key(client, desk, toss, press, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    desk._stock.register(b, ID2, SECRET2)
    press(desk.draft(b, "buy", "005930", 1, price="70000"), user_id=b)
    press(desk.draft(me, "buy", "005930", 1, price="70000"))
    tokens = [r.headers["authorization"] for r in toss.sent()]
    assert [r.headers["x-tossinvest-account"] for r in toss.sent()] == ["9", "7"] and len(set(tokens)) == 2


def test_without_key_no_draft(client, desk, toss, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    toss.seen.clear()
    assert code(desk.draft, b, "buy", "005930", 1, price="70000") == code(desk.draft_cancel, b, "X") == "not_registered" and toss.seen == []


def test_discard_and_reading_change_nothing_else(client, desk, toss, buy, press, me, clock, tmp_path):  # noqa: F811
    o, o2 = buy(), buy()
    assert desk.discard(me, o.id).status == "canceled" and press(o).status == "canceled"
    clock[0] += 120_000
    calls, before = len(toss.seen), dump(tmp_path)
    assert desk.get(me, o2.id).status == "expired" and len(desk.recent(me)) == 2 and desk.recent(me, status="waiting") == []
    assert dump(tmp_path) == before and len(toss.seen) == calls
    press(o2)
    assert desk.discard(me, o2.id).status in ("canceled", "expired") and toss.sent() == []


def dump(tmp_path):
    with sqlite3.connect(tmp_path / "test.db") as db:
        return db.execute("select * from stock_orders").fetchall()


# ---- 키·구성원 ----


def test_while_sending_key_and_member_stay(client, desk, toss, press, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    stock = desk._stock
    stock.register(b, ID2, SECRET2)
    o = desk.draft(b, "buy", "005930", 1, price="70000")
    seen = []

    def during(r):
        seen.append(code(stock.remove, b, True))
        seen.append(code(stock.register, b, ID, SECRET, None, True))
        seen.append(client.delete(f"/api/admin/members/{b}", headers=auth["headers"]).status_code)
        return httpx.Response(200, json=OK)

    toss.answer = during
    assert press(o, user_id=b).status == "accepted" and seen == ["order_sending", "order_sending", 409]
    toss.answer = None
    remove(client, auth, b)
    with client.app.state.db.open() as s:
        assert s.scalars(select(StockOrder)).all() == []


def test_unknown_does_not_block_member_delete(client, desk, toss, press, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    desk._stock.register(b, ID2, SECRET2)
    toss.answer = boom(httpx.ReadTimeout)
    assert press(desk.draft(b, "buy", "005930", 1, price="70000"), user_id=b).status == "unknown"
    remove(client, auth, b)
    assert code(desk.get, b, 1) == "no_order"


def test_disabled_member(client, desk, toss, press, me, auth):  # noqa: F811
    b = invite(client, auth, B)
    login(client, B)
    desk._stock.register(b, ID2, SECRET2)
    o, o2 = (desk.draft(b, "buy", "005930", 1, price="70000") for _ in range(2))

    def disable(s, r):  # 확인하는 사이 정지
        s.rollback()
        client.patch(f"/api/admin/members/{b}", json={"status": "disabled"}, headers=auth["headers"])
        return 5

    assert code(press, o, Yes(disable), user_id=b) == "user" and desk.get(b, o2.id).status == "canceled"
    assert press(o2, user_id=b).status == "canceled" and toss.sent() == []


def test_failed_key_change_keeps_drafts(desk, buy, me):
    o = buy()
    assert code(desk._stock.register, me, ID, "s_wrong") == "invalid_client" and desk.get(me, o.id).status == "waiting"


def test_order_numbers_are_never_reused(client, desk, buy, me):  # noqa: F811
    first = buy().id
    with client.app.state.db.open() as s:
        s.delete(s.get(StockOrder, first))
        s.commit()
    assert buy().id > first


# ---- 새 나가는 길 ----


def test_logs_and_order_hold_no_secret(client, toss, desk, buy, press, me, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG, logger="moonlet_server")
    out = []
    for n, answer in enumerate((boom(httpx.ReadTimeout), lambda r: error(422, SECRET), lambda r: httpx.Response(200, text=SECRET))):
        toss.answer = answer
        o = buy(symbol=("005930", "AAPL")[n % 2], price="100", kind=("buy", "sell", "sell")[n])
        out.append(repr(press(o)))
    toss.add("ORIG-SECRET-NUMBER")
    toss.override["/api/v1/orders/ORIG-SECRET-NUMBER"] = httpx.Response(500)
    with pytest.raises(StockError):
        desk.draft_cancel(me, "ORIG-SECRET-NUMBER")
    shown = caplog.text + "".join(out)
    for secret in (ID, SECRET, ACCOUNT_NO, KEK, "FAKE-token-", "FAKE-PROOF"):
        assert secret not in shown, secret
    for word in ("ORIG-SECRET-NUMBER", "005930", "AAPL"):
        assert word not in caplog.text, word


def test_approval_text_is_pure(client, toss, desk, buy, me):  # noqa: F811
    r = row(client, buy().id)
    calls = len(toss.seen)
    assert approval_text(r) == approval_text(r) == "매수 삼성전자 10주 · 지정가 70,000원\n주문 금액 700,000원(원화)"
    r.symbol, r.status, r.digest = "OTHER", "sending", "x"
    assert approval_text(r).startswith("매수 삼성전자 10주") and len(toss.seen) == calls
    r.body = r.body.replace('"quantity":"10"', '"quantity":"99"')
    assert "99주" in approval_text(r)  # 보일 값이 아니라 보낼 본문에서 꺼낸다
    usd = row(client, buy(symbol="AAPL", price="185.5", kind="sell").id)
    assert approval_text(usd) == "매도 애플 10주 · 지정가 $185.50\n주문 금액 $1,855.00(달러)"
    assert approval_text(row(client, buy(symbol="AAPL", price="0.1234").id)).startswith("매수 애플 10주 · 지정가 $0.1234\n주문 금액 $1.234")
    market = buy(order_type="MARKET", price=None, quantity=3)
    assert market.text == "매수 삼성전자 3주 · 시장가\n예상 금액 약 210,000원(원화)"
    toss.add()
    toss.add("ORIG-2", side="SELL", orderType="MARKET", price=None)
    a, b = desk.draft_cancel(me, "ORIG-1"), desk.draft_cancel(me, "ORIG-2")
    assert (a.text, b.text) == ("삼성전자 매수 7주 취소\n지정가 70,000원", "삼성전자 매도 7주 취소\n시장가")
    info = toss.override["/api/v1/stocks"]
    toss.override["/api/v1/stocks"] = httpx.Response(500)  # 이름을 몰라도 취소는 된다
    assert desk.draft_cancel(me, "ORIG-1").text.startswith("005930 매수")
    toss.override["/api/v1/stocks"] = info
    assert [x.title for x in (market, buy(kind="sell"), a)] == ["매수 주문 확인", "매도 주문 확인", "주문 취소 확인"]
    assert Decimal(json.loads(usd.view)["krw"]) == Decimal("2597000")
