"""웹소켓 연결 수명 동안의 계정·기기 권한(issue #588).

연결 중에 계정을 비활성·삭제하거나, 같은 기기에서 다른 계정으로 로그인하거나, 토큰이 만료되면
그 연결로 더 보내지 않고 끊는다. 앞 계정의 미전달 메시지는 새 계정의 연결·푸시·ack로 이어지지 않는다.
"""

import time
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from starlette.websockets import WebSocketDisconnect

from moonlet_server.models import Delivery, Device
from moonlet_server.security import JWT_ALGORITHM

from test_messaging import DEVICE, OWNER, auth, client, open_ws, push, register, send, wait_until  # noqa: F401

KID = "kid@example.com"


def login(client, email):
    r = client.post("/api/auth/google", json={"id_token": f"valid:{email}"})
    assert r.status_code == 200, r.text
    body = r.json()
    return {"headers": {"Authorization": f"Bearer {body['access_token']}"}, "token": body["access_token"],
            "user_id": body["me"]["user"]["id"]}


@pytest.fixture
def kid(client, auth):
    r = client.post("/api/admin/members", json={"email": KID, "role_key": "crew"}, headers=auth["headers"])
    assert r.status_code == 201, r.text
    return login(client, KID)


def close_code(conn):
    """서버가 닫을 때까지 받고 닫힘 코드를 돌려준다."""
    with pytest.raises(WebSocketDisconnect) as e:
        for _ in range(20):
            conn.receive_json()
    return e.value.code


def connect_rejected(client, who, device_id=DEVICE):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": who["token"], "device_id": device_id, "platform": "android"})
        return close_code(ws)


def delivery(client, message_id, device_id=DEVICE):
    with client.app.state.db.open() as session:
        d = session.get(Delivery, (message_id, device_id))
        return d.channel, d.status


def test_disabling_member_closes_live_connection_and_blocks_reconnect(client, auth, kid):
    register(client, kid)
    ws, conn = open_ws(client, kid)
    try:
        r = client.patch(f"/api/admin/members/{kid['user_id']}", json={"status": "disabled"}, headers=auth["headers"])
        assert r.status_code == 200
        assert close_code(conn) == 4401
        assert not client.app.state.hub.is_connected(DEVICE)
    finally:
        ws.__exit__(None, None, None)
    assert connect_rejected(client, kid) == 4401  # 앱이 다시 붙으면 거절 → 로그인 화면


def test_removing_member_closes_live_connection(client, auth, kid):
    register(client, kid)
    ws, conn = open_ws(client, kid)
    try:
        assert client.delete(f"/api/admin/members/{kid['user_id']}", headers=auth["headers"]).status_code == 204
        assert close_code(conn) == 4401
    finally:
        ws.__exit__(None, None, None)


def test_role_change_keeps_connection(client, auth, kid):
    """역할 바꾸기는 연결을 끊지 않는다 — 웹소켓으로 가는 것은 역할로 고르지 않는다(받는 사람은 보낼 때 DB에서 고름)."""
    register(client, kid)
    ws, conn = open_ws(client, kid)
    try:
        r = client.patch(f"/api/admin/members/{kid['user_id']}", json={"role_key": "visitor"}, headers=auth["headers"])
        assert r.status_code == 200
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
    finally:
        ws.__exit__(None, None, None)


def test_account_switch_on_same_device_does_not_carry_pending_ack_or_push(client, auth, kid, push):
    """같은 기기에서 A(집주인) → B(kid): A의 연결은 끊기고, A의 미전달 메시지는 B에게 다시 보내지도,
    B의 푸시 토큰으로 가지도, B의 ack로 지워지지도 않는다."""
    register(client, auth, push_token=None)
    ws_a, conn_a = open_ws(client, auth)
    try:
        register(client, kid, push_token="kid-token")  # 같은 설치에서 B로 로그인
        assert close_code(conn_a) == 4003
    finally:
        ws_a.__exit__(None, None, None)

    missed = send(client, auth, body="A만 볼 것")  # 기기는 이제 B의 것 — A 앞 전달은 만들지 않는다
    time.sleep(0.2)
    assert push.sent == []
    with client.app.state.db.open() as session:
        assert session.get(Delivery, (missed, DEVICE)) is None

    # 기기가 아직 A의 것일 때 쌓인 미전달 메시지(전달 줄이 있는 것)도 B에게 가지 않는다
    with client.app.state.db.open() as session:
        device = session.get(Device, DEVICE)
        device.user_id, device.push_token = auth["user_id"], None  # A가 토큰 없이 쓰던 때로 되돌림
        session.commit()
    pending = send(client, auth, body="A 미전달")
    assert wait_until(lambda: delivery(client, pending) == ("none", "pending"))
    register(client, kid, push_token="kid-token")
    assert push.sent == []

    ws_b, conn_b = open_ws(client, kid)
    try:
        conn_b.send_json({"type": "ack", "id": pending})  # 남의 메시지 ID로 ack해도
        conn_b.send_json({"type": "ping"})
        assert conn_b.receive_json() == {"type": "pong"}  # msg(A의 pending)가 먼저 오지 않는다
    finally:
        ws_b.__exit__(None, None, None)
    assert delivery(client, pending)[1] == "pending"  # 지워지지 않는다
    r = client.post("/api/messages/ack", json={"device_id": DEVICE, "message_ids": [pending]}, headers=kid["headers"])
    assert r.status_code == 204 and delivery(client, pending)[1] == "pending"

    # A가 그 기기로 돌아오면 A의 pending은 그대로 받는다
    register(client, auth, push_token=None)
    ws_a, conn_a = open_ws(client, auth)
    try:
        frame = conn_a.receive_json()
        assert frame["type"] == "msg" and frame["id"] == pending
    finally:
        ws_a.__exit__(None, None, None)


def test_in_flight_delivery_does_not_fall_back_to_new_owner_token(client, auth, kid, push):
    """A 앞 전달이 도는 사이 기기가 B로 넘어가도(B 토큰이 붙음) 그 메시지를 B 토큰으로 푸시하지 않는다."""
    register(client, kid, push_token="kid-token")
    payload = {"id": "m-a", "kind": "app_update", "title": "t", "body": "A 것", "created_at": ""}
    client.portal.call(client.app.state.messenger._deliver, DEVICE, auth["user_id"], payload)
    assert push.sent == []


def test_ping_rechecks_device_owner(client, auth, kid):
    """관리 화면을 거치지 않고 기기 주인이 바뀌어도 다음 ping에서 끊는다."""
    register(client, auth)
    ws, conn = open_ws(client, auth)
    try:
        with client.app.state.db.open() as session:
            session.get(Device, DEVICE).user_id = kid["user_id"]
            session.commit()
        conn.send_json({"type": "ping"})
        assert close_code(conn) == 4003
    finally:
        ws.__exit__(None, None, None)


def token_expiring_in(client, auth, seconds):
    now = datetime.now(UTC)
    token = jwt.encode({"sub": str(auth["user_id"]), "iat": now,"exp": now + timedelta(seconds=seconds)},
                       client.app.state.settings.jwt_secret, algorithm=JWT_ALGORITHM)
    return {**auth, "token": token}


def test_expired_token_closes_connection(client, auth, monkeypatch):
    """연결 중 토큰이 만료되면 서버가 4401로 끊는다.

    시계를 흉내 낸다(issue #848): 토큰은 60초 남았지만(인증은 진짜 시계로 통과) 연결 고리의 시계를 59.7초 앞당겨
    고리 입장에서는 곧 만료된다. 부하로 연결이 늦어져도 인증에서 거절되지 않고, 끊김은 idle(60초)이 아니라 만료로 온다.
    """
    import moonlet_server.routers.ws as ws_router

    real_time = time.time
    monkeypatch.setattr(ws_router, "time", type("Clock", (), {"time": staticmethod(lambda: real_time() + 59.7)}))
    long = token_expiring_in(client, auth, 60)
    register(client, auth)
    ws, conn = open_ws(client, long)
    try:
        started = time.monotonic()
        assert close_code(conn) == 4401
        assert time.monotonic() - started < 30  # idle(60초)·진짜 만료(60초)보다 훨씬 빠르다
    finally:
        ws.__exit__(None, None, None)
    assert connect_rejected(client, token_expiring_in(client, auth, -1)) == 4401  # 만료된 토큰으로는 다시 못 붙는다


def test_failed_open_ws_closes_connection(client, auth):
    """open_ws가 실패해도 연결을 닫는다 — 안 닫으면 이 시험 끝(TestClient 정리)에서 pytest가 멈춘다(issue #848)."""
    register(client, auth)
    with pytest.raises(WebSocketDisconnect):
        open_ws(client, token_expiring_in(client, auth, -1))
