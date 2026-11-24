"""남의 device_id로 붙을 때 기기 주인 바뀜 정리(issue #821).

같은 설치에서 다른 계정으로 로그인하는 기능은 그대로 둔다. 다만 주인이 바뀌어도
앞 주인의 미전달 메시지·VPN peer·원격 조종 상태는 새 주인에게 넘어가지 않고,
원격 조종 자격(platform)은 접속 프레임이 아니라 DB의 기기 값으로 정한다.
"""

import logging

from moonlet_server.models import Device, VpnPeer

from test_messaging import DEVICE, auth, client, open_ws, push, register, send, wait_until  # noqa: F401
from test_ws_lifetime import close_code, delivery, kid  # noqa: F401

PUBLIC_KEY = "a" * 43 + "="


def add_peer(client, device_id=DEVICE):
    with client.app.state.db.open() as session:
        session.add(VpnPeer(device_id=device_id, public_key=PUBLIC_KEY, address_index=7))
        session.commit()


def peer_exists(client, device_id=DEVICE):
    with client.app.state.db.open() as session:
        return session.get(VpnPeer, device_id) is not None


def owner_of(client, device_id=DEVICE):
    with client.app.state.db.open() as session:
        return session.get(Device, device_id).user_id


def test_ws_with_other_users_device_id_gets_no_pending_and_drops_peer(client, auth, kid, caplog):
    """완료 조건 1: A 기기로 A에게 pending을 만들고, B 토큰과 A의 device_id로 /ws에 붙으면 msg가 오지 않는다."""
    register(client, auth, push_token=None)
    add_peer(client)
    pending = send(client, auth, body="A만 볼 것")
    assert wait_until(lambda: delivery(client, pending) == ("none", "pending"))

    caplog.set_level(logging.WARNING)
    ws_b, conn_b = open_ws(client, kid)  # /api/devices를 거치지 않고 바로 /ws
    try:
        conn_b.send_json({"type": "ping"})
        assert conn_b.receive_json() == {"type": "pong"}  # A의 msg가 먼저 오지 않는다
    finally:
        ws_b.__exit__(None, None, None)

    assert owner_of(client) == kid["user_id"]  # 계정 바꾸기 기능은 그대로
    assert not peer_exists(client)  # A의 VPN peer는 B에게 넘어가지 않는다
    assert delivery(client, pending)[1] == "pending"  # A의 미전달은 분리돼 남는다
    # ERROR라야 Sentry로 간다(issue #850)
    assert any("기기 주인이 바뀜(ws)" in r.getMessage() and r.levelno == logging.ERROR for r in caplog.records)

    # A가 그 기기로 돌아오면 A의 pending은 그대로 받는다
    register(client, auth, push_token=None)
    ws_a, conn_a = open_ws(client, auth)
    try:
        frame = conn_a.receive_json()
        assert frame["type"] == "msg" and frame["id"] == pending
    finally:
        ws_a.__exit__(None, None, None)


def test_account_switch_via_devices_keeps_working_and_drops_peer(client, auth, kid):
    """완료 조건 2: 같은 기기에서 다른 계정으로 로그인하는 흐름은 정상이다(앞 계정 peer만 정리)."""
    register(client, auth, push_token="owner-token")
    add_peer(client)
    register(client, kid, push_token="kid-token")
    with client.app.state.db.open() as session:
        device = session.get(Device, DEVICE)
        assert (device.user_id, device.push_token) == (kid["user_id"], "kid-token")
    assert not peer_exists(client)
    ws, conn = open_ws(client, kid)
    try:
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
    finally:
        ws.__exit__(None, None, None)


def test_same_owner_reconnect_keeps_peer(client, auth):
    register(client, auth)
    add_peer(client)
    register(client, auth)
    ws, conn = open_ws(client, auth)
    ws.__exit__(None, None, None)
    assert peer_exists(client)


def test_connection_platform_comes_from_db_not_frame(client, auth):
    """완료 조건 3: 원격 조종 자격의 platform은 DB 값 — android 기기가 프레임에 desktop이라 써도 desktop이 아니다."""
    register(client, auth)  # DB platform = android
    ws = client.websocket_connect("/ws")
    conn = ws.__enter__()
    try:
        conn.send_json({"type": "auth", "token": auth["token"], "device_id": DEVICE, "platform": "desktop"})
        assert conn.receive_json() == {"type": "ready"}
        live = [c for c in client.app.state.hub.connections() if c.device_id == DEVICE]
        assert [c.platform for c in live] == ["android"]
    finally:
        ws.__exit__(None, None, None)


def test_other_user_replacing_live_connection_is_logged(client, auth, kid, caplog):
    """다른 계정이 같은 device_id로 붙어 앞 연결을 밀어내면 ERROR로 남긴다(Sentry로 가게, issue #850)."""
    register(client, auth)
    ws_a, conn_a = open_ws(client, auth)
    caplog.set_level(logging.WARNING)
    try:
        ws_b, conn_b = open_ws(client, kid)
        try:
            assert close_code(conn_a) in (4000, 4003)
        finally:
            ws_b.__exit__(None, None, None)
    finally:
        ws_a.__exit__(None, None, None)
    assert any("다른 계정이 기기의 웹소켓을 밀어냄" in r.getMessage() and r.levelno == logging.ERROR
               for r in caplog.records)
