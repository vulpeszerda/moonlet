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
        self.later = None  # result가 RETRYING이면 뒤의 재시도가 낸 최종 결과
        self._lock = threading.Lock()

    async def send(self, token, data, on_result=None):
        with self._lock:
            self.sent.append((token, data))
        if self.result == PushResult.RETRYING and self.later is not None:
            on_result(self.later)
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


def send(client, auth, body="hello", kind="app_update"):
    """서버 쪽 알림 보내기(앱 배포 알림 등과 같은 길). 사람이 보내는 API는 없다(UP-90)."""

    async def go():
        return client.app.state.messenger.send(auth["user_id"], title="t", body=body, kind=kind).id

    return client.portal.call(go)


def open_ws(client, auth, device_id=DEVICE):
    ws = client.websocket_connect("/ws")
    conn = ws.__enter__()
    try:
        conn.send_json({"type": "auth", "token": auth["token"], "device_id": device_id, "platform": "android"})
        assert conn.receive_json() == {"type": "ready"}
    except BaseException:
        # 붙기에 실패해도 연결을 닫는다 — 열린 채 두면 TestClient가 끝날 때 기다리다 pytest 전체가 멈춘다(issue #848)
        ws.__exit__(None, None, None)
        raise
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


def test_people_cannot_send_and_old_person_messages_are_hidden(client, auth):
    # 사람끼리 보내기와 받는 사람 목록은 없앴다(UP-90).
    body = {"to_user_id": auth["user_id"], "title": "t", "body": "b"}
    assert client.post("/api/messages", json=body, headers=auth["headers"]).status_code in (404, 405)
    assert client.get("/api/messages/recipients", headers=auth["headers"]).status_code == 404
    # 예전에 사람이 보낸 메시지는 지우지 않고 알림 목록·홈 '알림' 줄의 수에서만 뺀다.
    old = send(client, auth, body="옛 대화", kind="message")
    notice = send(client, auth, body="새 버전", kind="app_update")
    tf_notice = send(client, auth, body="의견", kind="tf")
    listed = client.get("/api/messages", headers=auth["headers"]).json()
    assert [m["id"] for m in listed] == [tf_notice, notice]
    # 열 화면이 없는 알림(이 변경 전 tf 알림·앱 소식)은 menu·route·params를 응답에서 뺀다(issue #158).
    assert all(k not in m for m in listed for k in ("menu", "route", "params"))
    with client.app.state.db.open() as session:
        from moonlet_server.models import Message

        assert session.get(Message, old) is not None
    r = client.post("/api/ui/screen", json={"route": "home/all", "params": {}}, headers=auth["headers"])
    assert "최근 하루 2개" in r.text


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


def delivery_of(client, message_id):
    from moonlet_server.models import Delivery

    with client.app.state.db.open() as session:
        d = session.get(Delivery, (message_id, DEVICE))
        return d.channel, d.status


@pytest.mark.parametrize("result", [PushResult.REQUEST_ERROR, PushResult.AUTH_ERROR, PushResult.FAILED])
def test_request_or_server_error_keeps_token(client, auth, push, result):
    """issue #586: 요청·설정 오류는 토큰 탓이 아니다 — 다음 메시지도 같은 토큰으로 간다."""
    push.result = result
    register(client, auth, push_token="good-token")
    send(client, auth)
    assert wait_until(lambda: len(push.sent) == 1)
    send(client, auth)
    assert wait_until(lambda: len(push.sent) == 2)
    assert [t for t, _ in push.sent] == ["good-token", "good-token"]


def test_retry_result_settles_delivery(client, auth, push):
    """재시도 뒤 최종 결과로 토큰 지우기·채널 기록을 한다."""
    push.result, push.later = PushResult.RETRYING, PushResult.INVALID_TOKEN
    register(client, auth, push_token="dead-token")
    message_id = send(client, auth)
    assert wait_until(lambda: delivery_of(client, message_id)[0] == "none")
    send(client, auth)
    time.sleep(0.5)
    assert len(push.sent) == 1


def test_fcm_accept_is_not_ack(client, auth, push):
    """issue #586: FCM이 받았다(SENT)고 기기가 받은 것으로 치지 않는다 — 기기 ack 전까지 pending."""
    register(client, auth, push_token="tok-1")
    message_id = send(client, auth)
    assert wait_until(lambda: delivery_of(client, message_id)[0] == "fcm")
    assert delivery_of(client, message_id) == ("fcm", "pending")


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
