"""주식 지문-1(LEADER-1081, AR-57 15절 중 서명·DB 바꿔치기·등록·겹침·정리·옛 앱). 가짜 토스 서버·가짜 Google·시험용 증명 루트로만 돈다."""

import base64
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import insert, select, update
from stock_fixtures import clear_memory, set_order
from test_messaging import DEVICE, OWNER, auth, client, open_ws, push, register, wait_until  # noqa: F401
from test_stock import B, ID, ID2, KEK, OTHER_KEK, SECRET, SECRET2, code, make, me  # noqa: F401
from test_stock_attest import Maker, description
from test_stock_orders import NOW, FakeBroker, clock, desk, poke, row, toss  # noqa: F401
from test_user_id_reuse import invite, remove
from test_ws_lifetime import login

from moonlet_server.models import Message, User
from moonlet_server.routers import ui as ui_router
from moonlet_server.security import GoogleIdentity
from moonlet_server.stock import ApprovalError, Origin, StockError, attest, errors
from moonlet_server.stock.approval import approval_text, order_digest, signed_message
from moonlet_server.stock.approvers import APP_ERRORS, ONCE_MS, Phones
from moonlet_server.stock.models import StockApprover
from moonlet_server.ui.nodes import COMMAND_TYPES
from moonlet_server.ui.screens import stock as stock_ui

PHONE = "phone-0001"
EXAMPLES = Path(__file__).parents[2] / "client/shared/core/src/jvmTest/resources/stock-approval-v1.json"


class FakeGoogle:
    """토큰 글자가 곧 값(JSON). 깨진 글이면 예외."""

    def verify(self, token):
        return GoogleIdentity(email=token.removeprefix("valid:"), name="Owner", picture=None)

    def claims(self, token):
        return json.loads(token)


MAKER = Maker()


def app_message(user_id, command):
    """앱(ApprovalRequest.message)이 만드는 글을 명령에서 따로 만든다 — 서버 함수를 쓰지 않는다."""
    enroll = command["op"] == "enroll"
    purpose = "enroll" if enroll else command["purpose"]
    return "\n".join([
        "moonlet-stock/v1", purpose, str(user_id), "-" if enroll else str(command["key_id"]), command["nonce"] if enroll else command["ref"],
        command["digest"] if purpose in ("order", "cancel") else "-", str(command["expires_ms"]), hashlib.sha256(command["text"].encode()).hexdigest(),
    ]).encode()


class FakePhone:
    """휴대폰 한 대: 칩 열쇠와 앱의 응답."""

    def __init__(self, user_id, email=OWNER, device=PHONE):
        self.user_id, self.email, self.device = user_id, email, device
        self.key = ec.generate_private_key(ec.SECP256R1())

    def raw(self, message):
        return base64.b64encode(self.key.sign(message, ec.ECDSA(hashes.SHA256()))).decode()

    def google(self, nonce, /, **kw):
        claims = {"email": self.email, "email_verified": True, "nonce": nonce, "iat": NOW // 1000, "azp": "android-client", "aud": "web-client"} | kw
        return json.dumps({k: v for k, v in claims.items() if v is not None})

    def enroll(self, command, chain=None, sig=None, label="Pixel 9", **google):
        nonce = command["nonce"]
        der = description(challenge=hashlib.sha256(nonce.encode()).digest())
        return {"google": self.google(nonce, **google), "chain": chain or MAKER.chain(self.key.public_key(), der),
                "sig": sig or self.raw(app_message(self.user_id, command)), "label": label}

    def sign(self, command):
        return {"key_id": command["key_id"], "sig": self.raw(app_message(self.user_id, command))}


@pytest.fixture
def svc(client, make, me, clock):  # noqa: F811
    client.app.state.google_verifier = FakeGoogle()
    s = make(now_ms=lambda: clock[0], verify=MAKER.verify)
    s.register(me, ID, SECRET)
    return s


@pytest.fixture
def desk(svc):  # noqa: F811
    return svc.orders_desk


@pytest.fixture
def menu(monkeypatch):
    """allowed에 있는 사람만 주식 권한이 있다(역할을 바꾸지 않고)."""
    allowed: set[int] = set()
    real = ui_router.granted_keys
    monkeypatch.setattr(ui_router, "granted_keys", lambda user: real(user) - {"stock"} | ({"stock"} if user.id in allowed else set()))
    return allowed


@pytest.fixture
def act(client, auth, menu, me):  # noqa: F811
    menu.add(me)

    def go(route, name, args=None, who=auth, device=PHONE, platform="android", version=38):
        headers = who["headers"] | {"X-Moonlet-UI": str(version), "X-Moonlet-Client": f"{platform}/117/{device}" if device else f"{platform}/117"}
        return client.post("/api/ui/action", json={"route": route, "params": {}, "action": name, "args": args or {}, "form": {}}, headers=headers)

    return go


def command(r):
    """토스트를 뺀 명령 하나."""
    assert r.status_code == 200, r.text
    [c] = [e for e in r.json()["effects"] if e["type"] != "toast"]
    return c


def why(r):
    """거절 이유의 코드. 화면이 카드로 보일 것은 들어 둔 이유 + reload, 나머지는 400."""
    if r.status_code == 200:
        assert r.json()["effects"] == [{"type": "reload"}]
        return list(stock_ui._NOTICES._d.values())[-1][0]
    assert r.status_code == 400, r.text
    return next((k for k, v in errors.APPROVAL_MESSAGES.items() if v == r.json()["detail"]), r.json()["detail"])


@pytest.fixture(autouse=True)
def _fresh():
    clear_memory()


@pytest.fixture
def enrolled(act, svc, me):  # noqa: F811
    """등록을 마친 휴대폰."""
    def go(phone=None, who=None):
        phone = phone or FakePhone(me)
        kw = {"device": phone.device} | ({"who": who} if who else {})
        c = command(act("stock/device", "enroll_begin", **kw))
        assert command(act("stock/device", "enroll_finish", c["carry"] | {"ok": phone.enroll(c)}, **kw)) == {"type": "reload"}
        phone.id = next(p.id for p in svc.phones.phones(phone.user_id, phone.device) if p.here)
        return phone

    return go


@pytest.fixture
def buy(desk, me):  # noqa: F811
    return lambda **kw: desk.draft(me, "buy", "005930", kw.pop("quantity", 10), price="70000", **kw)


def sign_command(order, phone, **kw):
    return {"op": "sign", "purpose": "cancel" if order.kind == "cancel" else "order", "ref": str(order.id), "digest": order.digest,
            "expires_ms": order.expires_ms, "key_id": phone.id, "text": order.text} | kw


@pytest.fixture
def confirm(client, svc, me):  # noqa: F811
    def go(order, proof, device=PHONE, user_id=None, platform="android", digest=None):
        with client.app.state.db.open() as s:
            at = Origin(user_id or me, platform, device, client.app.state.hub)
            return svc.orders_desk.confirm(s, user_id or me, order.id, digest or order.digest, proof, at, svc.phones.approver)
    return go


def approvers(client):  # noqa: F811
    with client.app.state.db.open() as s:
        return s.scalars(select(StockApprover).order_by(StockApprover.id)).all()


# ---- 서명할 글 ----


@pytest.mark.parametrize("case", json.loads(EXAMPLES.read_text())["cases"], ids=lambda c: c["name"])
def test_message_matches_the_example_shared_with_the_app(case):
    c, enroll = case["command"], case["command"]["op"] == "enroll"
    got = signed_message("enroll" if enroll else c["purpose"], case["user_id"], None if enroll else c["key_id"], c["nonce"] if enroll else c["ref"],
                         None if enroll else c["digest"], c["expires_ms"], c["text"])
    assert got.decode() == case["message"] and app_message(case["user_id"], c).decode() == case["message"]


def test_enroll_command_has_the_shape_the_app_reads(act, svc):
    example = next(c["command"] for c in json.loads(EXAMPLES.read_text())["cases"] if c["name"] == "enroll")
    c = command(act("stock/device", "enroll_begin"))
    assert set(c) == set(example) and {k: c[k] for k in ("type", "op", "title", "text", "next", "carry")} == {
        k: example[k] for k in ("type", "op", "title", "text", "next", "carry")}
    assert c["expires_ms"] == NOW + ONCE_MS and len(c["nonce"]) >= 40 and "stock_key" in COMMAND_TYPES


def test_sign_commands_have_the_shape_the_app_reads(act, svc, enrolled, buy):
    example = next(c["command"] for c in json.loads(EXAMPLES.read_text())["cases"] if c["name"] == "order")
    phone, o = enrolled(), buy()
    c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    assert set(c) == set(example)
    assert c == sign_command(o, phone) | {"type": "stock_key", "title": "매수 주문 확인", "next": "approve_send", "carry": {"id": o.id, "digest": o.digest}}
    t = command(act("stock/device", "test_begin"))
    assert set(t) == set(example) and (t["purpose"], t["digest"], t["next"], t["key_id"]) == ("test", "-", "test_finish", phone.id)


# ---- 서명 ----


def test_right_signature_sends_one(client, act, svc, toss, enrolled, buy, desk, me):  # noqa: F811
    phone, o = enrolled(), buy()
    calls = len(toss.seen)
    c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    assert len(toss.seen) == calls  # 서명할 값을 줄 때는 토스를 부르지 않는다
    assert command(act("stock/confirm", "approve_send", c["carry"] | {"ok": phone.sign(c)})) == {"type": "reload"}
    assert len(toss.sent()) == 1 and desk.get(me, o.id).status == "accepted"
    r = row(client, o.id)
    assert r.approver_id == phone.id and approvers(client)[0].used_ms == NOW


def test_cancel_is_signed_too(client, svc, toss, enrolled, desk, confirm, me):  # noqa: F811
    phone = enrolled()
    toss.add()
    o = desk.draft_cancel(me, "ORIG-1")
    c = sign_command(o, phone)
    assert c["purpose"] == "cancel" and code(confirm, o, phone.sign(c | {"purpose": "order"})) == "signature"
    assert toss.sent() == [] and confirm(o, phone.sign(c)).status == "accepted" and len(toss.sent()) == 1


@pytest.mark.parametrize("change", [{"key_id": 99}, {"ref": "999"}, {"digest": "0" * 64}, {"expires_ms": NOW}, {"text": "다른 글"},
                                    {"purpose": "cancel"}, {"purpose": "test"}, {"op": "enroll", "nonce": "x"}])
def test_one_different_field_is_refused(toss, enrolled, buy, confirm, desk, me, change):  # noqa: F811
    phone, o = enrolled(), buy()
    proof = {"key_id": phone.id, "sig": phone.raw(app_message(me, sign_command(o, phone) | change))}
    assert code(confirm, o, proof) == "signature" and toss.sent() == [] and desk.get(me, o.id).status == "waiting"


def test_other_person_first_line_and_key_are_refused(toss, enrolled, buy, confirm, me):  # noqa: F811
    phone, o = enrolled(), buy()
    good = app_message(me, sign_command(o, phone))
    for message in (app_message(me + 1, sign_command(o, phone)), good.replace(b"/v1", b"/v2"), good + b"\n", good[:-1], b""):
        assert code(confirm, o, {"key_id": phone.id, "sig": phone.raw(message)}) == "signature"
    assert code(confirm, o, {"key_id": phone.id, "sig": FakePhone(me).raw(good)}) == "signature"
    for proof in (None, "x", {}, {"key_id": phone.id}, {"key_id": phone.id, "sig": None}, {"key_id": phone.id, "sig": "###"}, {"key_id": True, "sig": phone.raw(good)},
                  {"key_id": phone.id, "sig": "AAAA"}, {"key_id": str(phone.id), "sig": phone.raw(good)}, {"key_id": phone.id, "sig": "A" * 4000},
                  {"key_id": phone.id + 1, "sig": phone.raw(good)}):
        assert code(confirm, o, proof) == "signature", proof
    assert toss.sent() == []


def test_test_and_enroll_signatures_do_not_open_orders(act, toss, enrolled, buy, confirm, me):  # noqa: F811
    phone, o = enrolled(), buy()
    t, e = command(act("stock/device", "test_begin")), command(act("stock/device", "enroll_begin"))
    for proof in (phone.sign(t), {"key_id": phone.id, "sig": phone.raw(app_message(me, e))}):
        assert code(confirm, o, proof) == "signature"
    assert toss.sent() == []


def test_same_signature_twice_sends_one(toss, enrolled, buy, confirm):  # noqa: F811
    phone, o = enrolled(), buy()
    proof = phone.sign(sign_command(o, phone))
    assert confirm(o, proof).status == confirm(o, proof).status == "accepted" and len(toss.sent()) == 1
    assert code(confirm, buy(), proof) == "signature" and len(toss.sent()) == 1  # 다음 초안에 다시 쓰지 못한다


def test_twelve_threads_with_one_signature_send_one(toss, enrolled, buy, confirm):  # noqa: F811
    phone, o = enrolled(), buy()
    proof, out, barrier = phone.sign(sign_command(o, phone)), [], threading.Barrier(12)

    def go():
        barrier.wait()
        try:
            out.append(confirm(o, proof).status)
        except StockError as e:
            out.append(e.code)

    threads = [threading.Thread(target=go) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(out) == 12 and len(toss.sent()) == 1 and "accepted" in out


def test_expired_draft_is_not_sent(act, toss, enrolled, buy, confirm, clock):  # noqa: F811
    phone, o = enrolled(), buy()
    proof = phone.sign(sign_command(o, phone))
    clock[0] += 120_000
    assert confirm(o, proof).status == "expired" and toss.sent() == []
    assert why(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest})) == "expired"


def test_price_move_opens_the_new_draft(act, toss, enrolled, desk, me):  # noqa: F811
    phone, o = enrolled(), desk.draft(me, "buy", "005930", 10, "MARKET")
    c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    toss.last["005930"] = "80000"
    assert command(act("stock/confirm", "approve_send", c["carry"] | {"ok": phone.sign(c)})) == {"type": "reload"} and toss.sent() == []
    [new] = desk.waiting(me)
    assert new.id != o.id and stock_ui._NEXT.get((me, o.id)) == (new.id, "moved")  # 같은 화면이 새 확인으로 바뀐다


def test_price_move_keeps_where_it_was_written(act, toss, enrolled, desk, me):  # noqa: F811
    """새 확인은 앞 초안의 적은 곳을 물려받고 앞 번호를 얼린다. 여러 번 움직여도 이어진다(DV-1824)."""
    phone, a = enrolled(), desk.draft(me, "buy", "005930", 10, "MARKET", made_on="desktop")
    for o, price in ((a, "80000"), (None, "90000")):
        o = o or desk.waiting(me)[0]
        c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
        toss.last["005930"] = price
        command(act("stock/confirm", "approve_send", c["carry"] | {"ok": phone.sign(c)}))
    [last] = desk.waiting(me)
    mid = desk.moved_to(me, a.id)
    assert (mid.view["moved_from"], mid.view["made_on"]) == (a.id, "desktop") and desk.moved_to(me, mid.id).id == last.id and desk.moved_to(me, last.id) is None
    assert last.view["made_on"] == "desktop" and toss.sent() == []


def test_sending_is_told_to_my_confirm_screens_before_the_answer(client, act, toss, enrolled, buy, desk, monkeypatch, me):  # noqa: F811
    phone, o, told = enrolled(), buy(), []

    async def broadcast(payload, user_ids=None):
        told.append((payload["topics"], user_ids, desk.get(me, o.id).status))

    monkeypatch.setattr(client.app.state.hub, "broadcast", broadcast)
    real = toss.answer

    def slow(r):
        end = time.monotonic() + 5
        while not told and time.monotonic() < end:
            time.sleep(0.01)
        return real(r)

    toss.answer = slow
    c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    command(act("stock/confirm", "approve_send", c["carry"] | {"ok": phone.sign(c)}))
    assert told == [(["stock/confirm"], {me}, "sending"), (["stock"], {me}, "accepted")] and len(toss.sent()) == 1


def test_failing_to_tell_does_not_change_the_sending(client, svc, toss, enrolled, buy, me):  # noqa: F811
    phone, o = enrolled(), buy()

    def broken():
        raise RuntimeError("x")

    with client.app.state.db.open() as s:
        at = Origin(me, "android", PHONE, client.app.state.hub)
        done = svc.orders_desk.confirm(s, me, o.id, o.digest, phone.sign(sign_command(o, phone)), at, svc.phones.approver, on_sending=broken)
    assert done.status == "accepted" and len(toss.sent()) == 1


@pytest.mark.parametrize("made", ["desktop", "web", "ios", "android", None])
def test_where_it_was_written_is_signed(client, toss, enrolled, confirm, desk, me, made):  # noqa: F811
    """적은 곳을 바꾼 행은 거절, 그대로면 나간다(적은 곳이 없는 앞 초안도)."""
    phone = enrolled()
    for tamper in (True, False):
        o = desk.draft(me, "buy", "005930", 10, price="70000", made_on=made)
        if tamper:
            set_order(client.app, o.id, view=json.dumps(o.view | {"made_on": "web" if made != "web" else "desktop"}, ensure_ascii=False, separators=(",", ":")))
            assert code(confirm, o, phone.sign(sign_command(o, phone))) == "changed" and toss.sent() == []
            desk.discard(me, o.id)
        else:
            assert confirm(o, phone.sign(sign_command(o, phone))).status == "accepted" and len(toss.sent()) == 1


# ---- 어느 자리에서 눌렀나 ----


def test_only_this_android_phone_can_confirm(client, toss, enrolled, buy, confirm, monkeypatch, me):  # noqa: F811
    phone, o = enrolled(), buy()
    proof = phone.sign(sign_command(o, phone))
    for platform in ("desktop", "web", "ios", ""):
        assert code(confirm, o, proof, platform=platform) == "platform"
    assert code(confirm, o, proof, device="phone-0002") == "not_enrolled"
    assert code(confirm, o, proof, device="") == "origin"
    on = SimpleNamespace(user_id=me, rc_state={"enabled": True})
    monkeypatch.setitem(client.app.state.hub._connections, PHONE, on)
    assert code(confirm, o, proof) == "remote_control" and toss.sent() == []
    on.user_id = me + 1  # 다른 사람이 그 번호로 붙은 연결은 내 상태가 아니다
    assert confirm(o, proof).status == "accepted"


def test_old_app_and_other_devices_are_refused(act, toss, enrolled, buy, svc, me):  # noqa: F811
    phone, o = enrolled(), buy()
    c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    send = c["carry"] | {"ok": phone.sign(c)}
    steps = [("stock/device", "enroll_begin", {}), ("stock/device", "enroll_finish", {"ok": {}}), ("stock/device", "test_begin", {}),
             ("stock/device", "test_finish", {"ok": {}}), ("stock/confirm", "approve_begin", c["carry"]), ("stock/confirm", "approve_send", send)]
    for route, name, args in steps:
        assert why(act(route, name, args, version=37)) == "update", name
        for platform in ("desktop", "web", "ios"):
            assert why(act(route, name, args, platform=platform)) == "platform", name
        assert why(act(route, name, args, device=None)) == "platform", name
    assert toss.sent() == [] and [p.id for p in svc.phones.phones(me)] == [phone.id]


def test_remote_controlled_device_cannot_enroll(client, act, monkeypatch, svc, me):  # noqa: F811
    monkeypatch.setitem(client.app.state.hub._connections, PHONE, SimpleNamespace(user_id=me, rc_state={"enabled": True}))
    assert why(act("stock/device", "enroll_begin")) == "remote_control"


def test_device_state_for_the_screen(client, svc, enrolled, me, monkeypatch):  # noqa: F811
    def state(platform="android", version=38, device=PHONE):
        return stock_ui.device_state(SimpleNamespace(user=SimpleNamespace(id=me), device_platform=platform, device_id=device, client_version=version,
                                                     app=client.app))
    assert (state(), state("desktop"), state("web"), state(version=37), state(device=None)) == ("not_enrolled", "platform", "platform", "update", "platform")
    enrolled()
    assert (state(), state(device="phone-0002")) == ("ready", "not_enrolled")
    monkeypatch.setitem(client.app.state.hub._connections, PHONE, SimpleNamespace(user_id=me, rc_state={"enabled": True}))
    assert state() == "remote_control"


# ---- DB 바꿔치기 ----


def test_rewritten_order_row_is_refused(client, toss, enrolled, buy, confirm):  # noqa: F811
    phone, o = enrolled(), buy()
    proof = phone.sign(sign_command(o, phone))
    poke(client, o.id, body=row(client, o.id).body.replace('"quantity":"10"', '"quantity":"99"'))
    assert code(confirm, o, proof) == "changed"
    fresh = order_digest(row(client, o.id))  # digest 칸까지 맞춰도 서명이 안 맞는다
    poke(client, o.id, digest=fresh)
    assert code(confirm, o, proof, digest=fresh) == "signature" and toss.sent() == []


def test_key_rows_put_in_by_hand_are_refused(client, auth, act, menu, toss, enrolled, buy, confirm, svc, me):  # noqa: F811
    thief, o = FakePhone(me, device="thief-0001"), buy()
    values = {"user_id": me, "device_id": thief.device, "label": "x", "public_key": attest._spki(thief.key.public_key()), "mac": b"", "created_ms": NOW}
    with client.app.state.db.open() as s:
        thief.id = s.execute(insert(StockApprover).values(**values)).inserted_primary_key[0]
        s.commit()
    proof = thief.sign(sign_command(o, thief))
    assert code(confirm, o, proof, device=thief.device) == "not_enrolled"
    assert svc.phones.phones(me) == []  # 쓸 수 없는 행은 등록된 것으로 보이지 않는다
    # 내 진짜 행의 mac을 붙여도, 내 행의 공개 열쇠만 바꿔도 안 된다
    phone = enrolled()
    with client.app.state.db.open() as s:
        s.execute(update(StockApprover).where(StockApprover.id == thief.id).values(mac=approvers(client)[1].mac))
        s.commit()
    assert code(confirm, o, proof, device=thief.device) == "not_enrolled"
    with client.app.state.db.open() as s:
        s.execute(update(StockApprover).where(StockApprover.id == phone.id).values(public_key=values["public_key"]))
        s.commit()
    assert code(confirm, o, {"key_id": phone.id, "sig": thief.raw(app_message(me, sign_command(o, phone)))}) == "not_enrolled"
    assert toss.sent() == []


def test_copied_row_of_another_person_is_refused(client, auth, menu, toss, enrolled, buy, confirm, me):  # noqa: F811
    b = invite(client, auth, B)
    menu.add(b)
    theirs, o = enrolled(FakePhone(b, B, "phone-000b"), login(client, B)), buy()
    [src] = approvers(client)
    with client.app.state.db.open() as s:
        s.execute(insert(StockApprover).values(user_id=me, device_id=theirs.device, label=src.label, public_key=src.public_key, mac=src.mac, created_ms=src.created_ms))
        s.commit()
    theirs.id, theirs.user_id = approvers(client)[1].id, me
    assert code(confirm, o, theirs.sign(sign_command(o, theirs)), device=theirs.device) == "not_enrolled" and toss.sent() == []


def test_changed_server_key_makes_every_phone_enroll_again(client, make, clock, toss, enrolled, buy, confirm, me):  # noqa: F811
    phone, o = enrolled(), buy()
    other = Phones(client.app.state.settings.model_copy(update={"stock_key": OTHER_KEK}), client.app.state.db, lambda: clock[0])
    with client.app.state.db.open() as s, pytest.raises(ApprovalError) as e:
        other.approver.check(s, row(client, o.id), phone.sign(sign_command(o, phone)), Origin(me, "android", PHONE, client.app.state.hub))
    assert e.value.code == "not_enrolled" and other.phones(me) == []
    none = Phones(client.app.state.settings.model_copy(update={"stock_key": ""}), client.app.state.db, lambda: clock[0])
    assert code(none.enroll_begin, me, PHONE) == "no_kek"


# ---- 등록 ----


def test_enrolling_stores_only_public_values_and_logs_no_secret(client, act, svc, me, caplog, tmp_path):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    ok = phone.enroll(c, label="Pixel\n9" + "x" * 60)
    command(act("stock/device", "enroll_finish", {"ok": ok}))
    [r] = approvers(client)
    assert (r.user_id, r.device_id, r.public_key, r.used_ms, len(r.mac)) == (me, PHONE, attest._spki(phone.key.public_key()), None, 32)
    assert r.label.startswith("Pixel 9x") and len(r.label) == 40
    assert "stock approver registered level=TEE" in caplog.text
    assert "stock enroll google email=True nonce=True iat=True azp=True" in caplog.text
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("test.db*"))
    for secret in (ok["google"], ok["sig"], *ok["chain"], c["nonce"]):
        assert secret not in caplog.text and secret.encode() not in raw
    assert base64.b64encode(r.public_key).decode() not in caplog.text and r.public_key.hex() not in caplog.text


def test_enroll_again_replaces_the_row_with_a_new_number(client, enrolled, buy, toss, confirm, me):  # noqa: F811
    old, o = enrolled(), buy()
    new = enrolled()
    assert new.id != old.id and [r.id for r in approvers(client)] == [new.id]
    assert code(confirm, o, old.sign(sign_command(o, old))) == "signature"
    assert confirm(o, new.sign(sign_command(o, new))).status == "accepted"
    second = enrolled(FakePhone(me, device="phone-0002"))  # 두 번째 휴대폰
    assert [r.id for r in approvers(client)] == [new.id, second.id]


def refused(act, phone, name, client, args=None, **kw):  # noqa: F811
    before = [r.id for r in approvers(client)]
    out = why(act("stock/device", name, args, device=phone.device, **kw))
    assert [r.id for r in approvers(client)] == before
    return out


def test_login_token_alone_cannot_enroll(client, act, svc, me):  # noqa: F811
    phone = FakePhone(me)
    assert refused(act, phone, "enroll_finish", client, {"ok": {}}) == "expired"
    for missing in ("google", "chain", "sig"):
        c = command(act("stock/device", "enroll_begin"))
        ok = {k: v for k, v in phone.enroll(c).items() if k != missing}
        assert refused(act, phone, "enroll_finish", client, {"ok": ok}) == {"google": "google", "chain": "device", "sig": "signature"}[missing]


@pytest.mark.parametrize("google", [{"nonce": "other"}, {"nonce": None}, {"iat": NOW // 1000 - 660}, {"iat": NOW // 1000 + 600}, {"iat": None}, {"iat": "x"},
                                    {"email": "else@example.com"}, {"email": None}, {"email_verified": False}, {"email_verified": None},
                                    {"azp": "web-client"}, {"azp": None}, {"azp": ""}, {"aud": None}, {"aud": ["a"]}])
def test_google_sign_in_must_be_fresh_mine_and_from_android(client, act, svc, me, google, caplog):  # noqa: F811
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    want = "google_account" if set(google) <= {"email", "email_verified"} else "google"  # 계정만 다르면 어느 계정인지 알려 준다
    assert refused(act, phone, "enroll_finish", client, {"ok": phone.enroll(c, **google)}) == want


def test_broken_google_token_is_refused_quietly(client, act, svc, me, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    assert refused(act, phone, "enroll_finish", client, {"ok": phone.enroll(c) | {"google": "FAKE-broken-token"}}) == "google"
    assert "FAKE-broken-token" not in caplog.text and "step=google" in caplog.text


def test_once_value_is_used_once_mine_and_five_minutes(client, auth, menu, act, svc, clock, me):  # noqa: F811
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    ok = phone.enroll(c)
    command(act("stock/device", "enroll_finish", {"ok": ok}))
    assert refused(act, phone, "enroll_finish", client, {"ok": ok}) == "expired"  # 두 번
    c = command(act("stock/device", "enroll_begin"))
    clock[0] += ONCE_MS
    assert refused(act, phone, "enroll_finish", client, {"ok": phone.enroll(c)}) == "expired"
    clock[0] = NOW
    # 남의 값: 다른 사람이 내 값으로 만든 것, 다른 기기에서 받은 값
    b = invite(client, auth, B)
    menu.add(b)
    who, theirs = login(client, B), FakePhone(b, B, "phone-000b")
    mine = command(act("stock/device", "enroll_begin"))
    assert refused(act, theirs, "enroll_finish", client, {"ok": theirs.enroll(mine)}, who=who) == "expired"
    command(act("stock/device", "enroll_begin", who=who, device=theirs.device))
    assert refused(act, theirs, "enroll_finish", client, {"ok": theirs.enroll(mine)}, who=who) == "google"
    other = FakePhone(me, device="phone-0002")
    assert refused(act, other, "enroll_finish", client, {"ok": other.enroll(mine)}) == "expired"
    # 새로 누르면 앞 값은 못 쓴다
    first = command(act("stock/device", "enroll_begin"))
    command(act("stock/device", "enroll_begin"))
    assert refused(act, phone, "enroll_finish", client, {"ok": phone.enroll(first)}) == "google"


def test_attestation_and_signature_must_match_this_enrollment(client, act, svc, me, caplog):  # noqa: F811
    phone = FakePhone(me)

    def go(**kw):
        c = command(act("stock/device", "enroll_begin"))
        kw = {k: v(c) if callable(v) else v for k, v in kw.items()}
        return refused(act, phone, "enroll_finish", client, {"ok": phone.enroll(c, **kw)})

    stale = MAKER.chain(phone.key.public_key(), description(challenge=b"x" * 32))
    assert go(chain=stale) == "device" and "step=attest field=challenge" in caplog.text
    # 남의 증명된 열쇠에 내 서명
    other = FakePhone(me)
    assert go(chain=lambda c: MAKER.chain(other.key.public_key(), description(challenge=hashlib.sha256(c["nonce"].encode()).digest()))) == "signature"
    assert go(sig=lambda c: phone.raw(app_message(me + 1, c))) == "signature"
    assert go(sig=lambda c: phone.raw(app_message(me, c | {"text": "다른 글"}))) == "signature"
    assert approvers(client) == []


def test_production_roots_refuse_the_test_chain(client, act, make, clock, me):  # noqa: F811
    """운영과 같은 검사(주입 없음)에서는 에뮬레이터·시험용 사슬이 등록되지 않는다."""
    client.app.state.google_verifier = FakeGoogle()
    make(now_ms=lambda: clock[0])
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    assert refused(act, phone, "enroll_finish", client, {"ok": phone.enroll(c)}) == "device"


def test_dev_login_server_takes_no_phone(client, svc, clock, me):  # noqa: F811
    dev = Phones(client.app.state.settings.model_copy(update={"dev_auth": True, "stock_key": KEK}), client.app.state.db, lambda: clock[0], MAKER.verify)
    assert code(dev.enroll_begin, me, PHONE) == "dev"
    assert code(dev.enroll_finish, me, PHONE, {}, "x", FakeGoogle().claims) == "dev"


def test_without_permission_or_login_nothing_opens(client, auth, act, menu, svc, me):  # noqa: F811
    invite(client, auth, B)
    who = login(client, B)
    for route, name in [("stock/device", n) for n in ("enroll_begin", "enroll_finish", "test_begin", "test_finish", "release")] + [
            ("stock/confirm", n) for n in ("approve_begin", "approve_send")]:
        assert act(route, name, who=who).status_code == 403
    assert act("stock/device", "enroll_begin", who={"headers": {}}).status_code == 401


# ---- 알림 ----


def test_notice_goes_only_to_my_other_devices(client, auth, menu, act, svc, push, me):  # noqa: F811
    b = invite(client, auth, B)
    who = login(client, B)
    for token, device, person in (("tok-here", PHONE, auth), ("tok-other", "tablet-0001", auth), ("tok-b", "phone-000b", who)):
        register(client, person, token, device)
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    ws, conn = open_ws(client, auth, "desktop-0001")
    try:
        command(act("stock/device", "enroll_finish", {"ok": phone.enroll(c)}))
        got = next(m for m in iter(conn.receive_json, None) if m["type"] == "msg")  # 그 앞에 화면 갱신(ui)이 올 수 있다
    finally:
        ws.__exit__(None, None, None)
    assert (got["type"], got["kind"], got["title"], got["menu"], got["route"]) == ("msg", "stock", "주문용 휴대폰이 등록됐어요", "stock", "stock/device")
    assert wait_until(lambda: [t for t, _ in push.sent] == ["tok-other"])
    with client.app.state.db.open() as s:
        assert [m.user_id for m in s.scalars(select(Message).where(Message.kind == "stock"))] == [me]
    assert b != me


def test_refused_enrollment_sends_no_notice(client, act, svc, push, auth, me):  # noqa: F811
    register(client, auth, "tok-other", "tablet-0001")
    phone = FakePhone(me)
    c = command(act("stock/device", "enroll_begin"))
    assert why(act("stock/device", "enroll_finish", {"ok": phone.enroll(c, azp="web-client")})) == "google"
    with client.app.state.db.open() as s:
        assert s.scalars(select(Message).where(Message.kind == "stock")).all() == []
    assert push.sent == []


# ---- 지문 시험 ----


def test_finger_test_marks_use_and_sends_nothing(client, act, toss, enrolled, svc, clock, me):  # noqa: F811
    phone = enrolled()
    calls = len(toss.seen)
    c = command(act("stock/device", "test_begin"))
    clock[0] += 1000
    assert command(act("stock/device", "test_finish", c["carry"] | {"ok": phone.sign(c)})) == {"type": "reload"}
    assert svc.phones.phones(me)[0].used_ms == NOW + 1000 and len(toss.seen) == calls
    assert why(act("stock/device", "test_finish", {"ok": phone.sign(c)})) == "expired"  # 두 번
    c = command(act("stock/device", "test_begin"))
    assert why(act("stock/device", "test_finish", {"ok": FakePhone(me).sign(c)})) == "signature"
    c = command(act("stock/device", "test_begin"))
    again = enrolled()  # 그 사이 다시 등록
    assert why(act("stock/device", "test_finish", {"ok": again.sign(c | {"key_id": again.id})})) == "expired"
    assert why(act("stock/device", "test_begin", device="phone-0002")) == "not_enrolled"


# ---- 앱이 알려 준 이유 ----


@pytest.mark.parametrize("error", sorted(APP_ERRORS) + ["weird", None, 3, "signature"])
def test_app_reasons_become_words_and_lost_keys_are_removed(client, act, toss, enrolled, buy, desk, me, error):  # noqa: F811
    enrolled(FakePhone(me, device="phone-0002"))
    phone, o = enrolled(), buy()
    got = why(act("stock/confirm", "approve_send", {"id": o.id, "digest": o.digest, "error": error}))
    assert got == (error if isinstance(error, str) and error in APP_ERRORS else "unavailable")
    left = [r.id for r in approvers(client)]
    assert (phone.id in left) == (error not in ("changed", "missing")) and len(left) >= 1  # 다른 휴대폰의 등록은 남는다
    assert toss.sent() == [] and desk.get(me, o.id).status == "waiting"


def test_cancelled_prompt_leaves_the_draft(act, enrolled, buy, desk, me):  # noqa: F811
    """사람이 취소하면 앱이 아무것도 보내지 않는다 — 초안은 남은 시간 동안 다시 누를 수 있다."""
    phone, o = enrolled(), buy()
    a = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    assert command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest})) == a and desk.get(me, o.id).status == "waiting"
    assert act("stock/confirm", "approve_begin", {"id": o.id, "digest": "0" * 64}).json()["detail"] == errors.MSG_ORDER_CHANGED
    assert act("stock/confirm", "approve_begin", {"id": 999, "digest": o.digest}).json()["detail"] == errors.MSG_NO_ORDER
    assert command(act("stock/confirm", "approve_send", a["carry"] | {"ok": phone.sign(a)})) == {"type": "reload"}
    assert command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest})) == {"type": "reload"}  # 이미 보냄


def test_another_persons_draft_is_not_found(client, auth, act, menu, enrolled, buy, svc, me):  # noqa: F811
    b = invite(client, auth, B)
    menu.add(b)
    who, o = login(client, B), buy()
    enrolled(FakePhone(b, B, "phone-000b"), who)
    r = act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}, who=who, device="phone-000b")
    assert r.status_code == 400 and r.json()["detail"] == errors.MSG_NO_ORDER


# ---- 겹침 ----


def test_release_while_confirming_sends_nothing(client, toss, enrolled, buy, confirm, svc, me):  # noqa: F811
    """첫 검사는 통과하고, 토스를 조회하는 사이 다른 기기에서 해제했다 → UPDATE 뒤의 둘째 검사가 되돌린다."""
    phone, o = enrolled(), buy()
    old = toss.override["/api/v1/market-calendar/KR"]
    toss.override["/api/v1/market-calendar/KR"] = lambda r: (svc.phones.release(me, phone.id), old(r))[1]
    assert code(confirm, o, phone.sign(sign_command(o, phone))) == "not_enrolled"
    r = row(client, o.id)
    assert (r.status, r.sent_ms, r.approver_id) == ("waiting", None, None) and toss.sent() == []


def test_remote_control_turned_on_while_confirming(client, toss, enrolled, buy, confirm, me, monkeypatch):  # noqa: F811
    phone, o = enrolled(), buy()
    old = toss.override["/api/v1/market-calendar/KR"]

    def on(r):
        monkeypatch.setitem(client.app.state.hub._connections, PHONE, SimpleNamespace(user_id=me, rc_state={"enabled": True}))
        return old(r)

    toss.override["/api/v1/market-calendar/KR"] = on
    assert code(confirm, o, phone.sign(sign_command(o, phone))) == "remote_control" and toss.sent() == []


def test_two_phones_confirm_one_draft(toss, enrolled, buy, confirm, me):  # noqa: F811
    a, b, o = enrolled(), enrolled(FakePhone(me, device="phone-0002")), buy()
    out, barrier = [], threading.Barrier(2)

    def go(phone):
        barrier.wait()
        try:
            out.append(confirm(o, phone.sign(sign_command(o, phone)), device=phone.device).status)
        except StockError as e:
            out.append(e.code)

    threads = [threading.Thread(target=go, args=(p,)) for p in (a, b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(out) == 2 and "accepted" in out and len(toss.sent()) == 1


def test_first_check_leaves_no_trace(client, toss, enrolled, buy, confirm):  # noqa: F811
    """첫 검사가 적은 마지막 사용 시각은 버려진다 — 검산에서 막히면 쓰지 않은 것이다."""
    phone, o = enrolled(), buy()
    toss.override["/api/v1/buying-power"] = lambda r: httpx.Response(500, json={})
    toss.override["/api/v1/price-limits"] = lambda r: httpx.Response(200, json={"result": {"upperLimitPrice": "100", "lowerLimitPrice": "1", "currency": "KRW"}})
    with pytest.raises(StockError):
        confirm(o, phone.sign(sign_command(o, phone)))
    assert approvers(client)[0].used_ms is None and toss.sent() == []


# ---- 확인을 기다리는 주문(UP-318 B) ----


def test_waiting_orders_are_mine_fresh_and_waiting(client, auth, desk, buy, clock, svc, me):  # noqa: F811
    b = invite(client, auth, B)
    svc.register(b, ID2, SECRET2)
    theirs = desk.draft(b, "buy", "005930", 1, price="70000")
    old = buy()
    clock[0] += 60_000
    new, gone = buy(), buy()
    desk.discard(me, gone.id)
    assert [o.id for o in desk.waiting(me)] == [new.id, old.id] and [o.id for o in desk.waiting(b)] == [theirs.id]
    clock[0] += 60_000
    assert [o.id for o in desk.waiting(me)] == [new.id]
    assert desk.waiting(me)[0].text == approval_text(row(client, new.id))
    clock[0] += 60_000
    assert desk.waiting(me) == []


def test_waiting_has_buy_sell_and_cancel_and_reading_changes_nothing(client, desk, buy, toss, svc, me, tmp_path):  # noqa: F811
    toss.add()
    made = [buy(), desk.draft(me, "sell", "005930", 1, price="70000"), desk.draft_cancel(me, "ORIG-1")]
    dump = lambda: list(sqlite3.connect(tmp_path / "test.db").iterdump())  # noqa: E731
    before, calls = dump(), len(toss.seen)
    assert [(o.id, o.kind) for o in desk.waiting(me)] == [(o.id, o.kind) for o in reversed(made)] and [o.kind for o in made] == ["buy", "sell", "cancel"]
    assert dump() == before and len(toss.seen) == calls


@pytest.mark.parametrize("kind", ["buy", "sell", "cancel"])
def test_draft_made_on_a_pc_is_confirmed_by_the_phone_only(client, act, toss, enrolled, desk, me, monkeypatch, kind):  # noqa: F811
    """초안은 사람에 묶인다. 원격 조종은 초안을 만든 기기가 아니라 확인하는 기기로 본다."""
    phone = enrolled()
    toss.add()
    monkeypatch.setitem(client.app.state.hub._connections, "desktop-0001", SimpleNamespace(user_id=me, rc_state={"enabled": True}))
    o = desk.draft_cancel(me, "ORIG-1") if kind == "cancel" else desk.draft(me, kind, "005930", 1, price="70000")
    [w] = desk.waiting(me)
    args = {"id": w.id, "digest": w.digest}
    pc = {"platform": "desktop", "device": "desktop-0001"}
    assert why(act("stock/confirm", "approve_begin", args, **pc)) == "platform"
    c = command(act("stock/confirm", "approve_begin", args))
    ok = c["carry"] | {"ok": phone.sign(c)}
    assert why(act("stock/confirm", "approve_send", ok, **pc)) == "platform"
    assert why(act("stock/confirm", "approve_send", ok, device="desktop-0001")) == "remote_control"  # 플랫폼을 꾸며도
    assert toss.sent() == [] and desk.get(me, o.id).status == "waiting"
    assert command(act("stock/confirm", "approve_send", ok)) == {"type": "reload"}
    assert len(toss.sent()) == 1 and desk.get(me, o.id).status == "accepted" and desk.waiting(me) == []  # 보낸 것은 목록에 없다


def test_after_a_price_move_only_the_new_draft_waits(act, toss, enrolled, desk, me):  # noqa: F811
    phone, o = enrolled(), desk.draft(me, "buy", "005930", 10, "MARKET")
    c = command(act("stock/confirm", "approve_begin", {"id": o.id, "digest": o.digest}))
    toss.last["005930"] = "80000"
    command(act("stock/confirm", "approve_send", c["carry"] | {"ok": phone.sign(c)}))
    [w] = desk.waiting(me)
    assert w.id == stock_ui._NEXT.get((me, o.id))[0] != o.id and toss.sent() == []


# ---- 지울 때(11절 표) ----


@pytest.fixture
def two(client, auth, menu, enrolled, me):  # noqa: F811
    """내 휴대폰 둘과, 같은 기기 번호에 등록한 다른 가족."""
    b = invite(client, auth, B)
    menu.add(b)
    who = login(client, B)
    mine, second, theirs = enrolled(), enrolled(FakePhone(me, device="phone-0002")), enrolled(FakePhone(b, B, PHONE), who)
    return SimpleNamespace(b=b, who=who, mine=mine.id, second=second.id, theirs=theirs.id)


def ids(client):  # noqa: F811
    return [r.id for r in approvers(client)]


def test_release_is_mine_only_and_works_from_a_pc(client, act, two, svc, me):  # noqa: F811
    assert act("stock/device", "release", {"id": two.theirs}, platform="desktop", device="desktop-0001").status_code == 200
    assert ids(client) == [two.mine, two.second, two.theirs]
    assert command(act("stock/device", "release", {"id": two.second}, platform="desktop", device="desktop-0001", version=3)) == {"type": "reload"}
    assert ids(client) == [two.mine, two.theirs] and act("stock/device", "release", {"id": "x"}).status_code == 400
    assert [(p.id, p.here) for p in svc.phones.phones(me, PHONE)] == [(two.mine, True)]


def test_member_removal_takes_the_rows(client, auth, two):  # noqa: F811
    remove(client, auth, two.b)
    assert ids(client) == [two.mine, two.second]


def test_disabling_and_role_change_keep_the_rows(client, auth, act, menu, two):  # noqa: F811
    url = f"/api/admin/members/{two.b}"
    assert client.patch(url, json={"status": "disabled"}, headers=auth["headers"]).status_code == 200
    assert ids(client) == [two.mine, two.second, two.theirs]
    assert act("stock/device", "test_begin", who=two.who).status_code == 401  # 로그인 검사가 막는다
    client.patch(url, json={"status": "active"}, headers=auth["headers"])
    menu.discard(two.b)
    assert act("stock/device", "test_begin", who=two.who).status_code == 403 and ids(client) == [two.mine, two.second, two.theirs]


def test_disabled_person_cannot_finish_enrolling(client, auth, act, svc, two):  # noqa: F811
    with client.app.state.db.open() as s:
        s.execute(update(User).where(User.id == two.b).values(status="disabled"))
        s.commit()
    svc.phones._issue(two.b, "enroll", PHONE)
    assert code(svc.phones.enroll_finish, two.b, PHONE, {}, "x", FakeGoogle().claims) == "user"


def test_changing_or_removing_the_broker_key_keeps_the_phone(client, svc, enrolled, buy, desk, me):  # noqa: F811
    phone, o = enrolled(), buy()
    svc.register(me, ID2, SECRET2)
    assert desk.get(me, o.id).status == "canceled" and ids(client) == [phone.id]
    svc.remove(me)
    assert ids(client) == [phone.id]


def test_logout_removes_only_my_row_of_that_device(client, auth, two):  # noqa: F811
    assert client.delete(f"/api/devices/{PHONE}", headers=two.who["headers"]).status_code == 204  # 다른 가족이 내 기기 번호로 로그아웃
    assert ids(client) == [two.mine, two.second]
    assert client.delete(f"/api/devices/{PHONE}", headers=auth["headers"]).status_code == 204
    assert ids(client) == [two.second]


def test_device_registered_by_family_keeps_my_row(client, auth, two, me):  # noqa: F811
    register(client, auth, "tok", PHONE)
    register(client, two.who, "tok-b", PHONE)  # 기기 주인이 바뀐다
    assert ids(client) == [two.mine, two.second, two.theirs]
    assert client.delete(f"/api/devices/{PHONE}", headers=two.who["headers"]).status_code == 204
    assert ids(client) == [two.mine, two.second]


def test_session_expiry_keeps_the_row_and_logout_all_removes_mine(client, auth, act, two, svc, me):  # noqa: F811
    assert client.get("/api/me").status_code == 401  # 만료는 요청이 401일 뿐 서버가 지우는 것이 없다
    assert ids(client) == [two.mine, two.second, two.theirs]
    c = command(act("stock/device", "enroll_begin"))
    assert client.post(f"/api/admin/members/{me}/logout-all", headers=auth["headers"]).status_code == 204
    assert ids(client) == [two.theirs]
    phone = FakePhone(me)
    assert code(svc.phones.enroll_finish, me, PHONE, phone.enroll(c), c["text"], FakeGoogle().claims) == "expired"  # 받아 둔 1회용 값도


# ---- 새 빈 표 ----


def test_only_a_new_table_is_added(client, tmp_path):  # noqa: F811
    db = sqlite3.connect(tmp_path / "test.db")
    cols = [r[1] for r in db.execute("pragma table_info(stock_approvers)")]
    assert cols == ["id", "user_id", "device_id", "label", "public_key", "mac", "created_ms", "used_ms"]
    assert db.execute("select count(*) from stock_approvers").fetchone() == (0,)
    assert [r[2] for r in db.execute("pragma foreign_key_list(stock_approvers)")] == ["users"]
    assert "AUTOINCREMENT" in db.execute("select sql from sqlite_master where name='stock_approvers'").fetchone()[0]


def test_no_setting_turns_the_check_off():
    pkg = Path(attest.__file__).parent
    for name in ("attest.py", "approvers.py", "approval.py"):
        text = (pkg / name).read_text()
        assert "environ" not in text and "getenv" not in text
        assert set(re.findall(r"_settings\.(\w+)", text)) <= {"stock_key", "dev_auth"}, name
