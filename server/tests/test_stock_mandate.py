"""주식 노바 2단계 — 전략 위임장(집주인 지시 LEADER-1141, 명세 UX-334 2단계, 화면 UP-344 안 A · 방식 UP-352 안 1).

지시 6항의 시험:
- 서명 없는 위임장·서명이 글과 안 맞는 위임장으로는 주문이 안 나간다.
- 한도(종목·방향·누적 수량·가격 하한/상한·하루 건수·하루 금액)·만료·철회를 넘는 주문은 검사기가 거절한다.
- 노바 대화 도구로는 위임장을 서명·수정·확대할 수 없다.
- 주식 도구·위임장 도구는 target `stock`일 때만 실린다(test_stock_nova의 팩·엔진 시험이 draft_mandate까지 본다).
- 장 밖·휴장일엔 실행기가 노바를 깨우지 않는다.
가짜 토스(ScreenBroker)와 시험용 EC 열쇠(진짜 서명)로만 돈다. 노바 답은 가짜 ask다.
"""

import asyncio
import base64
import itertools
import json
from datetime import UTC, datetime

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import delete, select, update
from stock_fixtures import NOW, PHONE, add_phone
from test_ccengine import _bare_engine
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_messaging import auth, client, push  # noqa: F401
from test_stock import me  # noqa: F401
from test_stock_nova import _local
from test_stock_screens import _fresh, clock, desk, page, shown, svc, tap, toss  # noqa: F401
from test_ui import walk

from moonlet_server.ccengine import stockdesk
from moonlet_server.stock import ApprovalError, Origin, StockError
from moonlet_server.stock import mandates as mandates_mod
from moonlet_server.stock.approval import signed_message
from moonlet_server.stock.mandate_runner import MandateRunner, slot_of
from moonlet_server.stock.mandates import mandate_message
from moonlet_server.stock.models import StockApprover, StockMandate, StockMandateCurrency, StockMandateOrder, StockOrder
from moonlet_server.ui.screens import stock_nova

DAY = 86_400_000
SAID = "12월까지 모두 적절한 시점에 매도해"


class Phone:
    """등록된 휴대폰 — 진짜 P-256 열쇠로 서명한다(칩 증명은 test_stock_phone이 본다)."""

    def __init__(self, app, user_id, device=PHONE):
        self.key = ec.generate_private_key(ec.SECP256R1())
        pub = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        with app.state.db.open() as s:
            row = StockApprover(user_id=user_id, device_id=device, label="시험폰", public_key=pub, mac=b"", created_ms=NOW - DAY)
            s.add(row)
            s.flush()
            row.mac = app.state.stock.phones.approver.mac(row)
            s.commit()
            self.id = row.id

    def sign(self, message: bytes) -> str:
        return base64.b64encode(self.key.sign(message, ec.ECDSA(hashes.SHA256()))).decode()

    def answer(self, cmd: dict, user_id: int) -> dict:
        """앱 ApprovalRequest.message와 같은 글에 서명한 답."""
        msg = signed_message(cmd["purpose"], user_id, cmd["key_id"], cmd["ref"], cmd["digest"], cmd["expires_ms"], cmd["text"])
        return {"key_id": cmd["key_id"], "sig": self.sign(msg)}


@pytest.fixture
def phone(client, svc, me):  # noqa: F811
    return Phone(client.app, me)


@pytest.fixture
def broker(toss):  # noqa: F811
    """POST 주문마다 새 토스 주문 번호를 주고, 그 주문을 조회·취소할 수 있게 한다."""
    n = itertools.count(1)

    def answer(r):
        if r.url.path.endswith("/cancel"):
            oid = r.url.path.split("/")[-2]
            toss.orders[oid]["status"] = "CANCELED"
            return httpx.Response(200, json={"result": {"orderId": f"{oid}-C"}})
        body = json.loads(r.content)
        oid = f"TOSS-M{next(n)}"
        toss.add(oid, symbol=body["symbol"], side=body["side"], price=body.get("price"), quantity=body["quantity"], status="PENDING",
                 execution={"filledQuantity": "0"})
        return httpx.Response(200, json={"result": {"orderId": oid, "clientOrderId": body["clientOrderId"]}})

    toss.answer = answer
    return toss


def _draft(svc, me, **kw):  # noqa: F811
    a = {"symbol": "000001", "sides": "sell", "max_quantity": "10", "price_min": "70000", "price_max": None, "day_count": "3",
         "day_amount": "800000", "until": "2026-12-31", "said": SAID} | kw
    return svc.mandates.draft(me, a["symbol"], a["sides"], a["max_quantity"], a["price_min"], a["price_max"], a["day_count"], a["day_amount"],
                              a["until"], a["said"])


def _row(client, mid):  # noqa: F811
    with client.app.state.db.open() as s:
        row = s.get(StockMandate, mid)
        s.expunge(row)
        return row


def _sign(client, svc, me, phone, m):  # noqa: F811
    proof = {"key_id": phone.id, "sig": phone.sign(mandate_message(_row(client, m.id), phone.id, m.currency))}
    return svc.mandates.sign_finish(me, m.id, m.digest, proof, Origin(me, "android", PHONE, client.app.state.hub))


def _signed(client, svc, me, phone, **kw):  # noqa: F811
    return _sign(client, svc, me, phone, _draft(svc, me, **kw))


def _runner(client, svc, answers):  # noqa: F811
    asked = []

    def ask(system, prompt):
        asked.append(json.loads(prompt))
        return answers.pop(0) if answers else {"action": "skip", "reason": "기다림"}

    r = MandateRunner(svc, client.app.state.hub, None, ask)
    r.asked = asked
    return r


def _place(client, svc, me, m, side="sell", qty=2, price="78500"):  # noqa: F811
    return _runner(client, svc, []).place(me, svc.mandates.get(me, m.id), side, qty, price, "시험")


def _posts(toss):  # noqa: F811
    return [json.loads(r.content) for r in toss.sent() if not r.url.path.endswith("/cancel")]


# ---- 서명할 글 ------------------------------------------------------------------


def test_signed_text_has_every_limit(svc, me):  # noqa: F811
    m = _draft(svc, me)
    assert m.status == "draft" and m.text == "\n".join((
        "moonlet-stock-mandate/v1",
        f"위임장 {m.id}번 · 가나전자(000001)",
        "방향: 매도만",
        "수량: 합계 최대 10주",
        "가격: 주당 70,000원 이상 (상한 없음)",
        "하루 최대: 3건 · 800,000원",
        "기간: 2026-11-25 ~ 2026-12-31 15:30 (KST)",
        "노바는 이 안에서만 주문해요. 위임장을 고치거나 넓힐 수 없어요.",
    ))
    both = _draft(svc, me, sides="both", price_max="90000")
    assert "방향: 매수·매도" in both.text and "수량: 매수·매도 합계 최대 10주" in both.text and "가격: 주당 70,000원 이상 90,000원 이하" in both.text
    assert m.sign_by_ms == NOW + mandates_mod.SIGN_MS


@pytest.mark.parametrize("kw", [{"sides": "buy"}, {"max_quantity": "0"}, {"price_min": None}, {"sides": "both", "price_max": None},
                                {"price_min": "80000", "price_max": "70000"}, {"day_count": "0"}, {"day_amount": "1.5"}, {"until": "2026-11-24"},
                                {"until": "2028-01-01"}, {"until": "12월"}, {"said": " "}, {"symbol": "NOPE"},
                                # 미국 종목(LEADER-1354): 달러는 소수 둘째 자리까지, 0은 안 됨
                                {"symbol": "ALFA", "price_min": "185.505"}, {"symbol": "ALFA", "day_amount": "0"}, {"symbol": "ALFA", "price_min": "-1"}])
def test_bad_drafts_are_refused(svc, me, kw):  # noqa: F811
    with pytest.raises(StockError):
        _draft(svc, me, **kw)


def test_digest_covers_every_frozen_column(client, svc, me):  # noqa: F811
    row = _row(client, _draft(svc, me).id)
    base = mandates_mod.mandate_digest(row)
    for name, value in {"symbol": "000002", "name": "x", "sides": "both", "max_quantity": 11, "price_min": "60000", "price_max": "1",
                        "day_count": 4, "day_amount": "1", "starts_ms": 1, "ends_ms": 2, "said": "다른 말", "sign_by_ms": 3, "user_id": 99, "id": 99}.items():
        old = getattr(row, name)
        setattr(row, name, value)
        assert mandates_mod.mandate_digest(row) != base, name
        setattr(row, name, old)


# ---- 서명 ------------------------------------------------------------------------


def test_sign_needs_this_phone_key_over_this_text(client, svc, me, phone):  # noqa: F811
    m = _draft(svc, me)
    hub = client.app.state.hub
    good = {"key_id": phone.id, "sig": phone.sign(mandate_message(_row(client, m.id), phone.id))}
    other = _draft(svc, me, max_quantity="11")
    for proof, origin in (
        ({"key_id": phone.id, "sig": phone.sign(mandate_message(_row(client, other.id), phone.id))}, Origin(me, "android", PHONE, hub)),  # 다른 위임장 글
        ({"key_id": phone.id, "sig": base64.b64encode(b"x" * 64).decode()}, Origin(me, "android", PHONE, hub)),
        (good, Origin(me, "desktop", PHONE, hub)),  # PC에서는 서명하지 않는다
        (good, Origin(me, "android", "phone-other", hub)),  # 등록 안 된 기기
    ):
        with pytest.raises(StockError):
            svc.mandates.sign_finish(me, m.id, m.digest, proof, origin)
    assert svc.mandates.get(me, m.id).status == "draft"
    with pytest.raises(StockError):  # 글이 바뀌었다(digest)
        svc.mandates.sign_finish(me, m.id, "0" * 64, good, Origin(me, "android", PHONE, hub))
    done = svc.mandates.sign_finish(me, m.id, m.digest, good, Origin(me, "android", PHONE, hub))
    assert (done.status, done.signed_ms) == ("active", NOW)
    with pytest.raises(StockError):  # 두 번 서명하지 않는다
        svc.mandates.sign_finish(me, m.id, m.digest, good, Origin(me, "android", PHONE, hub))


def test_draft_lapses_after_24_hours(client, svc, clock, me, phone):  # noqa: F811
    m = _draft(svc, me)
    clock[0] = NOW + mandates_mod.SIGN_MS
    assert (svc.mandates.get(me, m.id).status, svc.mandates.get(me, m.id).end_reason) == ("ended", "lapsed")
    with pytest.raises(StockError):
        _sign(client, svc, me, phone, m)
    assert svc.mandates.sweep() == [(me, m.id, "lapsed")]


# ---- 검사기 ----------------------------------------------------------------------


def test_unsigned_or_tampered_mandate_sends_nothing(client, svc, broker, me, phone):  # noqa: F811
    draft = _draft(svc, me)
    assert "거절" in _place(client, svc, me, draft) and broker.sent() == []  # 서명 없음
    m = _signed(client, svc, me, phone)
    with client.app.state.db.open() as s:  # 서명한 뒤 DB의 한도 칸을 넓힘 → 서명이 글과 안 맞는다
        s.execute(update(StockMandate).where(StockMandate.id == m.id).values(price_min="1"))
        s.commit()
    assert APPROVAL("mandate_signature") in _place(client, svc, me, m) and broker.sent() == []
    m2 = _signed(client, svc, me, phone)
    with client.app.state.db.open() as s:  # 서명 값을 다른 위임장 것으로 바꿔 끼움
        s.execute(update(StockMandate).where(StockMandate.id == m2.id).values(sig=s.get(StockMandate, m.id).sig))
        s.commit()
    assert APPROVAL("mandate_signature") in _place(client, svc, me, m2) and broker.sent() == []
    m3 = _signed(client, svc, me, phone)
    svc.phones.release(me, phone.id)  # 서명한 휴대폰을 해제하면 그 위임장은 더 못 쓴다
    assert APPROVAL("mandate_key") in _place(client, svc, me, m3) and broker.sent() == []
    # 버린 초안은 남지 않는다
    with client.app.state.db.open() as s:
        assert {o.status for o in s.scalars(select(StockOrder))} == {"canceled"}


def APPROVAL(code):
    return ApprovalError(code).message


def test_limits_are_enforced_by_the_checker(client, svc, broker, clock, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone, max_quantity="5", day_count="2", day_amount="320000", price_max="90000")
    refused = {
        "mandate_side": ("buy", 1, "78500"),  # 매도만
        "mandate_price": ("sell", 1, "69900"),  # 하한 아래
    }
    for code, (side, qty, price) in refused.items():
        assert APPROVAL(code) in _place(client, svc, me, m, side, qty, price), code
    assert APPROVAL("mandate_price") in _place(client, svc, me, m, "sell", 1, "90100")  # 상한 위
    assert APPROVAL("mandate_day_amount") in _place(client, svc, me, m, "sell", 5, "78500")  # 392,500 > 320,000
    assert broker.sent() == []
    assert "접수됨" in _place(client, svc, me, m, "sell", 3, "78500")  # 235,500원
    assert APPROVAL("mandate_quantity") in _place(client, svc, me, m, "sell", 3, "78500")  # 3 + 3 > 5
    assert APPROVAL("mandate_day_amount") in _place(client, svc, me, m, "sell", 2, "78500")  # 235,500 + 157,000 > 320,000
    assert "접수됨" in _place(client, svc, me, m, "sell", 1, "78500")
    assert APPROVAL("mandate_day_count") in _place(client, svc, me, m, "sell", 1, "78500")  # 하루 2건
    assert [(b["side"], b["quantity"], b["price"]) for b in _posts(broker)] == [("SELL", "3", "78500"), ("SELL", "1", "78500")]
    # 다음 날엔 하루 건수·금액이 새로 — 누적 수량(4/5)은 그대로
    clock[0] = NOW + DAY
    assert APPROVAL("mandate_quantity") in _place(client, svc, me, m, "sell", 2, "78500")
    assert "접수됨" in _place(client, svc, me, m, "sell", 1, "78500")
    # 다른 종목 주문을 이 위임장에 이어도 거절
    runner = _runner(client, svc, [])
    other = svc.mandates.get(me, m.id)
    fake = type(other)(**{**other.__dict__, "symbol": "000002"})
    assert APPROVAL("mandate_symbol") in runner.place(me, fake, "sell", 1, "80000", "다른 종목")
    assert len(_posts(broker)) == 3


def test_canceled_orders_free_the_quantity_but_rejected_keep_the_day_count(client, svc, broker, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone, max_quantity="2", day_count="3", day_amount="10000000")
    assert "접수됨" in _place(client, svc, me, m, "sell", 2, "78500")
    assert APPROVAL("mandate_quantity") in _place(client, svc, me, m, "sell", 1, "78500")
    # 토스에서 1주만 채워지고 끝남 → 한도엔 채워진 1주만 남는다
    broker.orders["TOSS-M1"] |= {"status": "CANCELED", "execution": {"filledQuantity": "1", "averageFilledPrice": "78500"}}
    _runner(client, svc, []).tick()
    assert svc.mandates.get(me, m.id).used == 1
    assert "접수됨" in _place(client, svc, me, m, "sell", 1, "78500")
    # 토스가 거절한 주문은 수량엔 안 들고 하루 건수엔 든다
    broker.answer = lambda r: httpx.Response(400, json={"error": {"code": "order-hours-closed"}})
    m2 = _signed(client, svc, me, phone, max_quantity="2", day_count="1", day_amount="10000000")
    assert "토스가 거절" in _place(client, svc, me, m2, "sell", 1, "78500")
    got = svc.mandates.get(me, m2.id)
    assert (got.used, got.today_count) == (0, 1)
    assert APPROVAL("mandate_day_count") in _place(client, svc, me, m2, "sell", 1, "78500")


def test_expired_and_revoked_mandates_send_nothing(client, svc, broker, clock, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone)
    svc.mandates.end(me, m.id)
    assert svc.mandates.get(me, m.id).end_reason == "revoked"
    assert APPROVAL("mandate_ended") in _place(client, svc, me, m)
    m2 = _signed(client, svc, me, phone, until="2026-11-26")
    clock[0] = NOW + 2 * DAY  # 만료일 15:30이 지남
    assert APPROVAL("mandate_ended") in _place(client, svc, me, m2)
    assert broker.sent() == []
    assert (me, m2.id, "expired") in svc.mandates.sweep()


def test_checker_rejects_origin_other_than_the_runner(client, svc, broker, me, phone):  # noqa: F811
    """사람 확인 화면(platform android)으로 위임장 증명을 내밀어도, 다른 위임장 번호로도 안 나간다."""
    m = _signed(client, svc, me, phone)
    other = _signed(client, svc, me, phone)
    o = svc.orders_desk.draft(me, "sell", "000001", 1, "LIMIT", "78500", made_on="nova")
    svc.mandates.link(o.id, m.id, "sell", 1, "78500", "")
    hub = client.app.state.hub
    for proof, origin in (({"mandate": m.id}, Origin(me, "android", PHONE, hub)), ({"mandate": other.id}, Origin(me, "mandate", f"mandate:{other.id}", hub)),
                          ({"mandate": True}, Origin(me, "mandate", "mandate:1", hub)), ({}, Origin(me, "mandate", f"mandate:{m.id}", hub))):
        with client.app.state.db.open() as s, pytest.raises(StockError):
            svc.orders_desk.confirm(s, me, o.id, o.digest, proof, origin, svc.mandates.approver)
    assert broker.sent() == []


# ---- 실행기 ----------------------------------------------------------------------


def test_runner_wakes_only_in_krx_regular_session_once_per_slot(client, svc, broker, clock, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone)
    r = _runner(client, svc, [{"action": "order", "side": "sell", "quantity": 2, "price": "78500", "reason": "장 중반 강세에 일부"}])
    assert slot_of(datetime.fromtimestamp(NOW / 1000, UTC)) == "2026-11-25T14:30"
    r.tick()
    assert len(r.asked) == 1 and [(b["side"], b["quantity"], b["price"], b["orderType"]) for b in _posts(broker)] == [("SELL", "2", "78500", "LIMIT")]
    ctx = r.asked[0]
    assert ctx["집주인이 한 말"] == SAID and ctx["남은 한도"]["남은 합계 수량(주)"] == 10 and ctx["시세"]["last"] == "78500"
    assert ctx["위임장(집주인이 서명한 글)"] == m.text and len(ctx["호가"]["asks"]) == 5
    got = svc.mandates.get(me, m.id)
    assert got.last_note.startswith("오후 2:31 매도 2주 · 78,500원 — 접수됨") and got.orders[0].reason == "장 중반 강세에 일부"
    r.tick()  # 같은 30분 칸 — 다시 깨우지 않는다
    assert len(r.asked) == 1
    clock[0] = NOW + 29 * 60_000  # 15:00 칸
    r.tick()
    assert len(r.asked) == 2 and svc.mandates.get(me, m.id).last_note.endswith("쉼 — 기다림")
    for at in (NOW + 60 * 60_000, NOW - 6 * 3600_000):  # 15:31 장 끝 뒤 · 08:31 장 전
        clock[0] = at
        r.tick()
    assert len(r.asked) == 2


def test_runner_does_not_wake_on_a_holiday_or_without_calendar(client, svc, broker, clock, me, phone):  # noqa: F811
    _signed(client, svc, me, phone)
    r = _runner(client, svc, [])
    broker.kr = {"today": {"date": "2026-11-25", "integrated": {}}, "nextBusinessDay": {"date": "2026-11-26"}}  # 휴장
    r.tick()
    broker.kr = {}  # 장 정보를 못 받음
    r.tick()
    broker.override["/api/v1/market-calendar/KR"] = lambda req: httpx.Response(500, json={})
    r.tick()
    assert r.asked == [] and broker.sent() == []


def test_runner_bad_answers_and_ai_failure_are_skips(client, svc, broker, clock, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone)

    def again():  # 같은 30분 칸을 다시 쓰게(가짜 장 달력은 하루뿐)
        with client.app.state.db.open() as s:
            s.execute(update(StockMandate).values(last_slot=None))
            s.commit()

    for answer in ({"action": "order", "side": "sell", "quantity": "두 주", "price": "78500"}, {"action": "order", "side": "sell", "quantity": 2,
                   "price": "78500.5"}, {"action": "order", "side": "hold", "quantity": 2, "price": "78500"}, {"action": "sell"}, "말"):
        again()
        r = _runner(client, svc, [answer])
        r.tick()
        assert len(r.asked) == 1, answer
    assert svc.mandates.get(me, m.id).last_note == "오후 2:31 쉼"

    def boom(system, prompt):
        raise RuntimeError("limit")
    again()
    MandateRunner(svc, client.app.state.hub, None, boom).tick()
    assert broker.sent() == [] and svc.mandates.get(me, m.id).last_note.endswith("노바를 깨우지 못해 이번엔 쉼")


def test_fills_are_announced_and_done_ends_the_mandate(client, svc, broker, clock, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone, max_quantity="3")
    r = _runner(client, svc, [{"action": "order", "side": "sell", "quantity": 3, "price": "78500", "reason": "한 번에"}])
    r.tick()
    broker.orders["TOSS-M1"]["execution"] = {"filledQuantity": "2", "averageFilledPrice": "78500"}
    clock[0] += 60_000
    done = r.tick()
    assert [(t[1], t[2]) for t in done.tells] == [("노바 위임 체결", "가나전자 매도 2주 체결 · 평균 78,500원 · 2/3주 팖")]
    assert r.tick().tells == []  # 같은 체결은 한 번만
    broker.orders["TOSS-M1"] |= {"status": "FILLED", "execution": {"filledQuantity": "3", "averageFilledPrice": "78600"}}
    done = r.tick()
    assert [t[1] for t in done.tells] == ["노바 위임 체결", "노바 위임이 끝났어요"]
    got = svc.mandates.get(me, m.id)
    assert (got.status, got.end_reason, got.sold, got.avg_sell) == ("ended", "done", 3, 78600)


def test_revoke_cancels_open_orders_through_the_checker(client, svc, broker, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone)
    other = _signed(client, svc, me, phone)
    _place(client, svc, me, m, "sell", 2, "78500")
    _place(client, svc, me, other, "sell", 1, "78600")
    ended, open_ = svc.mandates.end(me, m.id)
    assert ended.end_reason == "revoked" and open_ == ["TOSS-M1"]
    r = _runner(client, svc, [])
    assert r.cancel_open(me, m.id, open_) == []
    assert [x.url.path for x in broker.sent() if x.url.path.endswith("/cancel")] == ["/api/v1/orders/TOSS-M1/cancel"]
    # 다른 위임장의 주문은 이 위임장 증명으로 취소하지 못한다
    assert r.cancel_open(me, m.id, ["TOSS-M2"]) and broker.orders["TOSS-M2"]["status"] == "PENDING"
    # 철회한 위임장은 실행기가 다시 깨우지 않는다
    r.tick()
    assert [a["위임장(집주인이 서명한 글)"] for a in r.asked] == [svc.mandates.get(me, other.id).text]


# ---- 노바 대화 도구 ------------------------------------------------------------------


def test_nova_tool_only_drafts_and_cannot_sign_change_or_widen(client, svc, broker, me, phone):  # noqa: F811
    a = {"symbol": "000001", "sides": "sell", "max_quantity": "10", "price_min": "70000", "day_count": "3", "day_amount": "800000", "until": "2026-12-31",
         "owner_said": SAID}
    d = stock_nova.run(svc, me, "draft_mandate", a)
    assert d["status"] == "draft" and d["open"] == {"route": "stock/mandate", "params": {"id": d["id"]}} and "위임장 1번" in d["text"]
    signed = _sign(client, svc, me, phone, svc.mandates.get(me, d["id"]))
    for op in ("sign_mandate", "update_mandate", "activate", "revoke_mandate", "confirm", "sign_finish"):
        assert stock_nova.run(svc, me, op, {"id": d["id"], "max_quantity": "100"}) == {"ok": False, "error": "모르는 주식 도구다"}, op
    # 같은 종목으로 다시 부르면 새 초안(새 번호)이 생길 뿐 — 서명된 것은 그대로
    again = stock_nova.run(svc, me, "draft_mandate", a | {"max_quantity": "100", "price_min": "1"})
    assert again["id"] != d["id"] and again["status"] == "draft"
    now = svc.mandates.get(me, d["id"])
    assert (now.status, now.max_quantity, now.price_min, now.digest) == ("active", 10, "70000", signed.digest)
    # 위임장 쪽 공개 함수에 고치기·넓히기가 없다
    public = {n for n in dir(svc.mandates) if not n.startswith("_")}
    assert public == {"approver", "draft", "sign_begin", "sign_finish", "end", "get", "mine", "sweep", "active", "watching", "claim", "note",
                      "finish_done", "link", "to_watch", "filled", "currency"}  # currency = 읽기만(LEADER-1354)
    assert broker.sent() == []


def test_tool_path_engine_hook_and_local_window(cfg, client, svc, me, monkeypatch):  # noqa: F811
    """엔진 훅이 위임장 칸을 그대로 넘기고(다른 칸은 버림), 서버 로컬 창구가 초안을 만든다."""
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: None
    calls = []
    monkeypatch.setattr(stockdesk.link, "request", lambda url, tf, method, path, body=None: calls.append((path, body)) or {"ok": True, "data": {"id": 1}})
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="stock")["id"]
    args = {"symbol": "000001", "sides": "sell", "max_quantity": 10, "price_min": "70000", "day_count": 3, "day_amount": "800000",
            "until": "2026-12-31", "owner_said": SAID, "status_override": "active", "sig": "x"}
    assert asyncio.run(stockdesk.call(e, sid, 1, "draft_mandate", args)) == {"ok": True, "id": 1}
    assert calls == [("/stock/draft_mandate", {"symbol": "000001", "sides": "sell", "max_quantity": "10", "price_min": "70000", "day_count": "3",
                                               "day_amount": "800000", "until": "2026-12-31", "owner_said": SAID})]
    other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope="nova", target="calc")["id"]
    assert asyncio.run(stockdesk.call(e, other, 1, "draft_mandate", args))["ok"] is False and len(calls) == 1
    got = _local(client, "draft_mandate", **calls[0][1])
    assert got["status"] == "draft" and svc.mandates.get(me, got["id"]).said == SAID


def test_nova_context_lists_my_mandates(client, svc, me, phone):  # noqa: F811
    _draft(svc, me)
    ctx = stock_nova.context(svc, me)
    assert "## 내 위임장(서명 대기·진행 중)" in ctx and "합계 최대 10주" in ctx


# ---- 화면 ------------------------------------------------------------------------


V = 42


def test_home_rows_for_draft_and_active(svc, client, page, me, phone):  # noqa: F811
    _draft(svc, me)
    home = page("stock", version=V)
    text_ = shown(home)
    assert "가나전자 매도 최대 10주" in text_ and "노바 위임장 · 12월 31일까지" in text_ and "서명 대기" in text_
    assert "노바 위임" not in text_.replace("노바 위임장", "")  # 진행 중이 없으면 칸이 없다
    _signed(client, svc, me, phone)
    text_ = shown(page("stock", version=V))
    order = ["확인을 기다리는 주문", "가나전자 매도 최대 10주", "노바 위임장 · 12월 31일까지", "노바 위임\n", "가나전자 매도 · 0/10주 팖", "오늘 0/3건 · 12월 31일까지",
             "총자산"]
    assert [text_.index(x) for x in order] == sorted(text_.index(x) for x in order)


def test_mandate_screen_sign_flow_on_phone(client, svc, page, tap, me, phone):  # noqa: F811
    m = _draft(svc, me)
    p = page("stock/mandate", version=V, id=m.id)
    text_ = shown(p)
    for x in ("서명 대기", "가나전자 매도 최대 10주", "노바가 할 수 있는 것", "합계 최대 10주", "매도만", "주당 70,000원 이상", "3건 · 800,000원",
              "12월 31일 오후 3:30까지", f"“{SAID}”", "노바는 이 안에서만 주문하고, 위임장을 고치거나 넓히지 못해요.", "지문으로 위임장 서명", "버리기"):
        assert x in text_, x
    [sign] = [n for n in walk(p["body"]) if n.get("label") == "지문으로 위임장 서명"]
    [cmd] = tap("stock/mandate", "sign_begin", version=V, **sign["action"]["args"])
    assert (cmd["type"], cmd["purpose"], cmd["ref"], cmd["text"]) == ("stock_key", "mandate", str(m.id), m.text)
    effects = tap("stock/mandate", cmd["next"], version=V, **cmd["carry"], ok=phone.answer(cmd, me))
    assert effects[0] == {"type": "toast", "message": "서명했어요. 노바가 장중 30분마다 판단해요"}
    p = page("stock/mandate", version=V, id=m.id)
    text_ = shown(p)
    for x in ("진행 중", "가나전자 0/10주 팖", "오늘 0/3건 · 0/800,000원", "11월 25일 서명", "노바가 낸 주문", "아직 낸 주문이 없어요.", "한도", "서명한 글 보기",
              "위임 철회"):
        assert x in text_, x
    [revoke] = [n for n in walk(p["body"]) if n.get("label") == "위임 철회"]
    assert revoke["variant"] == "danger" and revoke["action"]["confirm"]
    tap("stock/mandate", "end", version=V, **revoke["action"]["args"])
    text_ = shown(page("stock/mandate", version=V, id=m.id))
    assert "끝남" in text_ and "11월 25일 철회함" in text_ and "끝난 위임장은 홈에서 빠지고 ⋮ › 주문 내역에 남아요." in text_


def test_mandate_screen_on_pc_old_app_and_unenrolled_phone(client, svc, page, tap, me):  # noqa: F811
    m = _draft(svc, me)
    add_phone(client.app, me, device="phone-other")
    pc = shown(page("stock/mandate", platform="desktop", device="desktop-0001", version=V, id=m.id))
    assert "휴대폰에서 지문을 대 주세요" in pc and "지문으로 위임장 서명" not in pc and "버리기" in pc
    old = shown(page("stock/mandate", version=41, id=m.id))
    assert "앱을 업데이트해 주세요" in old and "지문으로 위임장 서명" not in old
    here = shown(page("stock/mandate", version=V, id=m.id))  # 이 휴대폰은 등록 안 됨
    assert "주문하려면 이 휴대폰을 등록해 주세요" in here and "지문으로 위임장 서명" not in here
    # 옛 앱이 sign_begin을 불러도 명령이 내려가지 않는다
    assert "업데이트" in tap("stock/mandate", "sign_begin", version=41, code=400, id=m.id, digest=m.digest)["detail"]
    # PC에서도 버리기는 된다
    tap("stock/mandate", "end", platform="desktop", version=V, id=m.id)
    assert svc.mandates.get(me, m.id).end_reason == "discarded"


# ---- 미국 종목 위임장(집주인 지시 LEADER-1354 7번, 설계 UX-430 4절) ------------------------------


def test_us_mandate_text_signature_and_screen(client, svc, broker, page, me, phone):  # noqa: F811
    m = _draft(svc, me, symbol="ALFA", sides="both", price_min="185.5", price_max="200", day_amount="2000")
    assert m.currency == "USD" and m.text.splitlines()[1:] == [
        f"위임장 {m.id}번 · 알파(ALFA) · 미국 주식(달러)", "방향: 매수·매도", "수량: 매수·매도 합계 최대 10주", "가격: 주당 $185.50 이상 $200.00 이하",
        "하루 최대: 3건 · $2,000.00", "기간: 2026-11-25 ~ 2027-01-01 07:00 (KST)",  # 만료일 밤 미국 장이 끝난 뒤까지
        "노바는 이 안에서만 주문해요. 위임장을 고치거나 넓힐 수 없어요."]
    assert m.digest != mandates_mod.mandate_digest(_row(client, m.id))  # 통화가 digest에 든다(국내 값과 다르다)
    # 국내 글로 한 서명은 미국 위임장에 맞지 않는다
    bad = {"key_id": phone.id, "sig": phone.sign(mandate_message(_row(client, m.id), phone.id))}
    with pytest.raises(StockError):
        svc.mandates.sign_finish(me, m.id, m.digest, bad, Origin(me, "android", PHONE, client.app.state.hub))
    text_ = shown(page("stock/mandate", version=V, id=m.id))
    for x in ("주당 $185.50 이상 $200.00 이하", "3건 · $2,000.00", "미국 장(한국 시각 밤 11:30~새벽 6시, 서머타임이면 한 시간 빨라요)에 30분마다 판단해요."):
        assert x in text_, x
    assert "미국 장(" not in shown(page("stock/mandate", version=V, id=_draft(svc, me).id))  # 국내 위임장엔 없다
    signed = _sign(client, svc, me, phone, m)
    assert signed.status == "active"
    assert "오늘 0/3건 · $0.00/$2,000.00" in shown(page("stock/mandate", version=V, id=m.id))
    # 통화 줄을 지우면(국내로 바꾸면) 서명이 맞지 않아 검사기가 거절한다
    with client.app.state.db.open() as s:
        s.execute(delete(StockMandateCurrency).where(StockMandateCurrency.mandate_id == m.id))
        s.commit()
    note = _place(client, svc, me, svc.mandates.get(me, m.id), "sell", 1, "190")
    assert "위임장 서명이 글과 맞지 않아" in note and broker.sent() == []


def test_us_mandate_runs_only_in_us_regular_session_with_dollar_prices(client, svc, broker, clock, me, phone):  # noqa: F811
    from test_stock_orders import session
    broker.us = {"today": {"date": "2026-11-25", "regularMarket": session("25T23:30:00", "26T06:00:00")}}
    kr = _signed(client, svc, me, phone)
    us = _signed(client, svc, me, phone, symbol="ALFA", price_min="185.50", day_amount="2000")
    r = _runner(client, svc, [{"action": "skip", "reason": "기다림"}, {"action": "order", "side": "sell", "quantity": 1, "price": "190.10", "reason": "밤 강세"}])
    r.tick()  # 한국 오후 2:31 — 국내 정규장만
    assert [a["위임장(집주인이 서명한 글)"] for a in r.asked] == [kr.text]
    clock[0] = NOW + 9 * 3600_000  # 한국 밤 11:31 — 미국 정규장, 국내는 닫힘
    r.tick()
    assert [a["위임장(집주인이 서명한 글)"] for a in r.asked] == [kr.text, us.text]
    assert r.asked[1]["남은 한도"]["오늘 남은 금액(달러)"] == "2000" and r.asked[1]["남은 한도"]["통화"] == "USD"
    assert [(b["symbol"], b["side"], b["quantity"], b["price"]) for b in _posts(broker)] == [("ALFA", "SELL", "1", "190.1")]
    assert svc.mandates.get(me, us.id).last_note.startswith("오후 11:31 매도 1주 · $190.10 — 접수됨")
    # 센트 아래·범위 밖은 보내지 않는다
    assert _runner(client, svc, []).act(me, svc.mandates.get(me, us.id), {"action": "order", "side": "sell", "quantity": 1, "price": "190.123"}) \
        == "노바 답의 꼴이 틀려 쉼"
    assert "가격 범위 밖" in _place(client, svc, me, svc.mandates.get(me, us.id), "sell", 1, "180")
    assert len(_posts(broker)) == 1


def test_ended_mandates_listed_in_order_history(client, svc, broker, page, me, phone):  # noqa: F811
    m = _signed(client, svc, me, phone)
    _place(client, svc, me, m, "sell", 2, "78500")
    svc.mandates.end(me, m.id)
    _draft(svc, me)  # 버려지지 않은 서명 대기는 주문 내역에 없다
    text_ = shown(page("stock/orders", version=V))
    assert "끝난 노바 위임장" in text_ and "0/10주 팖 · 11월 25일 철회함" in text_
    home = shown(page("stock", version=V))
    assert "가나전자 매도 · 0/10주 팖" not in home  # 끝난 위임장은 홈에서 빠진다
    with client.app.state.db.open() as s:
        assert s.scalar(select(StockMandateOrder.reason)) == "시험"
