"""실시간 채널.

프로토콜(JSON 텍스트 프레임):
  클라이언트 → 서버: {"type":"auth","token":..., "device_id":..., "platform":...}  (연결 후 첫 프레임)
                     {"type":"ack","id":...}
                     {"type":"ping"}
  서버 → 클라이언트: {"type":"ready"}
                     {"type":"msg","id":...,"kind":...,"title":...,"body":...,"created_at":...}
                     {"type":"pong"}
                     {"type":"ui","topics":[...]}   (서버 정의 화면 갱신 알림, ack 없음)
  원격 조종(데스크톱): rc_state·rc_result(기기 → 서버), rc·rc_off(서버 → 기기) — 형식은 rc.py.
토큰을 URL에 싣지 않으려고 인증은 첫 프레임으로 한다(브라우저 WebSocket은 헤더를 못 붙인다).
"""

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..models import Device, User, UserStatus, utcnow
from ..realtime import Connection
from ..security import InvalidToken, read_session_token

log = logging.getLogger(__name__)
router = APIRouter()

AUTH_TIMEOUT_SECONDS = 10
PLATFORMS = {"android", "ios", "desktop", "web"}


def _authenticate(app, frame: dict) -> tuple[int, str] | None:
    if frame.get("type") != "auth":
        return None
    device_id = str(frame.get("device_id") or "")
    platform = str(frame.get("platform") or "")
    if not 8 <= len(device_id) <= 64 or platform not in PLATFORMS:
        return None
    try:
        user_id = read_session_token(str(frame.get("token") or ""), app.state.settings.jwt_secret)
    except InvalidToken:
        return None
    with app.state.db.open() as session:
        user = session.get(User, user_id)
        if user is None or user.status == UserStatus.DISABLED:
            return None
        device = session.get(Device, device_id)
        if device is None:
            device = Device(id=device_id, user_id=user_id, platform=platform)
            session.add(device)
        elif device.user_id != user_id:
            device.user_id = user_id
            device.push_token = None
        device.last_seen_at = utcnow()
        session.commit()
    return user_id, device_id


@router.websocket("/ws")
async def realtime(websocket: WebSocket) -> None:
    app = websocket.app
    await websocket.accept()
    try:
        frame = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT_SECONDS)
    except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
        await _close(websocket, 4401, "auth required")
        return
    auth = _authenticate(app, frame)
    if auth is None:
        await _close(websocket, 4401, "unauthorized")
        return
    user_id, device_id = auth

    hub = app.state.hub
    messenger = app.state.messenger
    connection = Connection(websocket, device_id, user_id, str(frame.get("platform")))
    await hub.register(connection)
    log.info("웹소켓 연결 user=%s device=%s", user_id, device_id)
    try:
        await connection.send({"type": "ready"})
        messenger.replay_pending(device_id)
        idle = app.state.settings.ws_idle_timeout_seconds
        while True:
            raw = await asyncio.wait_for(websocket.receive_text(), idle)
            frame = json.loads(raw)
            match frame.get("type"):
                case "ping":
                    await connection.send({"type": "pong"})
                case "ack":
                    messenger.ack(device_id, [str(frame.get("id"))], channel="ws")
                case "rc_state":
                    app.state.rc.on_state(connection, frame)
                case "rc_result":
                    app.state.rc.on_result(connection, frame, len(raw))
    except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, RuntimeError):
        pass
    finally:
        hub.unregister(connection)
        app.state.rc.on_disconnect(connection)
        log.info("웹소켓 종료 user=%s device=%s", user_id, device_id)
        await _close(websocket, 1000, "bye")


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except Exception:
        pass
