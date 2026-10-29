import threading
import time

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.push import PushResult
from moonlet_server.security import GoogleIdentity

OWNER = "owner@example.com"
DEVICE = "device-0001"


class FakeGoogle:
    def verify(self, token: str) -> GoogleIdentity:
        return GoogleIdentity(email=token.removeprefix("valid:"), name="Owner", picture=None)


class FakePush:
    def __init__(self):
        self.sent: list[tuple[str, dict]] = []
        self.result = PushResult.SENT
        self._lock = threading.Lock()

    async def send(self, token, data):
        with self._lock:
            self.sent.append((token, data))
        return self.result


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def push():
    return FakePush()


@pytest.fixture
def client(tmp_path, push):
    settings = Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        ws_ack_timeout_seconds=0.3,
    )
    with TestClient(create_app(settings, FakeGoogle(), push)) as c:
        yield c


@pytest.fixture
def auth(client):
    r = client.post("/api/auth/google", json={"id_token": f"valid:{OWNER}"})
    token = r.json()["access_token"]
    owner_id = r.json()["me"]["user"]["id"]
    return {"headers": {"Authorization": f"Bearer {token}"}, "token": token, "user_id": owner_id}


def register(client, auth, push_token=None, device_id=DEVICE):
    r = client.put(
        "/api/devices",
        json={"device_id": device_id, "platform": "android", "push_token": push_token},
        headers=auth["headers"],
    )
    assert r.status_code == 204, r.text


def send(client, auth, body="hello"):
    r = client.post("/api/messages", json={"to_user_id": auth["user_id"], "title": "t", "body": body}, headers=auth["headers"])
    assert r.status_code == 202, r.text
    return r.json()["id"]


def open_ws(client, auth, device_id=DEVICE):
    ws = client.websocket_connect("/ws")
    conn = ws.__enter__()
    conn.send_json({"type": "auth", "token": auth["token"], "device_id": device_id, "platform": "android"})
    assert conn.receive_json() == {"type": "ready"}
    return ws, conn


def test_ws_rejects_bad_token(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": "nope", "device_id": DEVICE, "platform": "android"})
        with pytest.raises(Exception):
            ws.receive_json()


def test_connected_and_acked_uses_websocket_only(client, auth, push):
    register(client, auth, push_token="tok-1")
    ws, conn = open_ws(client, auth)
    try:
        message_id = send(client, auth)
        frame = conn.receive_json()
        assert frame["type"] == "msg" and frame["id"] == message_id and frame["body"] == "hello"
        conn.send_json({"type": "ack", "id": message_id})
        time.sleep(0.6)  # ack 타임아웃보다 길게 기다려도 FCM은 가지 않아야 한다
        assert push.sent == []
    finally:
        ws.__exit__(None, None, None)


def test_missing_ack_falls_back_to_fcm(client, auth, push):
    register(client, auth, push_token="tok-1")
    ws, conn = open_ws(client, auth)
    try:
        message_id = send(client, auth)
        assert conn.receive_json()["id"] == message_id  # 받기만 하고 ack하지 않음
        assert wait_until(lambda: len(push.sent) == 1)
        token, data = push.sent[0]
        assert token == "tok-1" and data["id"] == message_id and data["body"] == "hello"
    finally:
        ws.__exit__(None, None, None)


def test_message_carries_sender_in_api_and_push(client, auth, push):
    register(client, auth, push_token="tok-1")
    message_id = send(client, auth)
    [listed] = [m for m in client.get("/api/messages", headers=auth["headers"]).json() if m["id"] == message_id]
    me = client.get("/api/me", headers=auth["headers"]).json()["user"]
    name = me["display_name"] or me["email"]
    assert listed["sender_id"] == auth["user_id"] and listed["sender_name"] == name
    assert wait_until(lambda: len(push.sent) == 1)
    data = push.sent[0][1]
    # FCM data는 문자열만 된다
    assert data["sender_id"] == str(auth["user_id"]) and data["sender_name"] == name


def test_offline_device_gets_fcm_immediately(client, auth, push):
    register(client, auth, push_token="tok-1")
    message_id = send(client, auth)
    assert wait_until(lambda: len(push.sent) == 1)
    assert push.sent[0][1]["id"] == message_id


def test_pending_message_is_replayed_on_reconnect(client, auth, push):
    register(client, auth, push_token=None)  # 토큰 없음 → 대기
    message_id = send(client, auth, body="later")
    time.sleep(0.2)
    ws, conn = open_ws(client, auth)
    try:
        frame = conn.receive_json()
        assert frame["id"] == message_id and frame["body"] == "later"
        conn.send_json({"type": "ack", "id": message_id})
    finally:
        ws.__exit__(None, None, None)
    # ack된 메시지는 다음 연결에서 다시 오지 않는다.
    ws, conn = open_ws(client, auth)
    try:
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
    finally:
        ws.__exit__(None, None, None)


def test_fcm_received_message_acked_over_http_is_not_replayed(client, auth, push):
    register(client, auth, push_token="tok-1")
    message_id = send(client, auth)
    assert wait_until(lambda: len(push.sent) == 1)
    r = client.post("/api/messages/ack", json={"device_id": DEVICE, "message_ids": [message_id]}, headers=auth["headers"])
    assert r.status_code == 204
    ws, conn = open_ws(client, auth)
    try:
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}  # msg 프레임이 먼저 오지 않음
    finally:
        ws.__exit__(None, None, None)


def test_invalid_token_is_cleared(client, auth, push):
    push.result = PushResult.INVALID_TOKEN
    register(client, auth, push_token="dead-token")
    send(client, auth)
    assert wait_until(lambda: len(push.sent) == 1)
    time.sleep(0.1)
    send(client, auth)
    time.sleep(0.4)
    assert len(push.sent) == 1  # 지워진 토큰으로는 다시 보내지 않는다


def test_inbox_lists_messages(client, auth):
    register(client, auth)
    send(client, auth, body="one")
    send(client, auth, body="two")
    bodies = [m["body"] for m in client.get("/api/messages", headers=auth["headers"]).json()]
    assert bodies[:2] == ["two", "one"]


def test_delivery_records_channel(client, auth, push):
    register(client, auth, push_token="tok-1")
    ws, conn = open_ws(client, auth)
    try:
        message_id = send(client, auth)
        conn.receive_json()
        conn.send_json({"type": "ack", "id": message_id})
        time.sleep(0.2)
    finally:
        ws.__exit__(None, None, None)
    app = client.app
    with app.state.db.open() as session:
        from moonlet_server.models import Delivery

        delivery = session.get(Delivery, (message_id, DEVICE))
        assert (delivery.channel, delivery.status) == ("ws", "acked")
