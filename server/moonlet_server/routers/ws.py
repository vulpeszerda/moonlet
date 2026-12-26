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
  그리핀 화면 보기: screen_hello·screen_state·screen_snap·screen_result(기기 → 서버), screen_req(서버 → 기기) — 형식은 screen.py.
  파일 노바가 이 휴대폰 파일 읽기: files_open·files_result(기기 → 서버), files_req(서버 → 기기) — 형식은 files_bridge.py.
  범용 작업(데스크톱): job_hello·job_claim·job_reject·job_progress·job_result(기기 → 서버), job_offer·job_cancel(서버 → 기기) — 형식은 compute.py.
토큰을 URL에 싣지 않으려고 인증은 첫 프레임으로 한다(브라우저 WebSocket은 헤더를 못 붙인다).

연결 수명(issue #588): 연결은 첫 프레임의 사용자·기기·토큰에 묶인다.
- 토큰이 만료되면, 또는 ping 때 다시 보니 계정이 비활성·삭제됐거나 기기가 다른 계정으로 넘어갔으면 서버가 끊는다(코드는 realtime.py).
  관리자가 비활성·삭제하거나 기기에 다른 계정이 로그인하면 그 자리에서 바로 끊는다(ConnectionHub.revoke).
- 앱은 ready 뒤 끊기면 다시 붙는다. 그때 인증이 거절(4401)되면 로그인 화면으로 간다 — 새 프레임 없이 지금 앱 그대로 동작한다.
- 메시지 보내기·다시 보내기·ack는 지금 붙은 계정 앞으로 온 메시지만 다룬다(messaging.py).
"""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..device_owner import change_owner
from ..models import Device, User, UserStatus, utcnow
from ..realtime import ACCOUNT_CHANGED, EXPIRED, LOGGED_OUT, REVOKED
from ..security import InvalidToken, SessionClaims, read_session_claims, token_fits_user
from ..sessions import session_alive

log = logging.getLogger(__name__)
router = APIRouter()

AUTH_TIMEOUT_SECONDS = 10
PLATFORMS = {"android", "ios", "desktop", "web"}


def _authenticate(app, frame: dict) -> tuple[SessionClaims, str, str] | None:
    """(토큰 claim, 기기, 기기 platform). platform은 DB 값이다 — 원격 조종 자격을 프레임 값으로 정하지 않는다(issue #821)."""
    if frame.get("type") != "auth":
        return None
    device_id = str(frame.get("device_id") or "")
    platform = str(frame.get("platform") or "")
    if not 8 <= len(device_id) <= 64 or platform not in PLATFORMS:
        return None
    try:
        claims = read_session_claims(str(frame.get("token") or ""), app.state.settings.jwt_secret)
    except InvalidToken:
        return None
    user_id = claims.user_id
    with app.state.db.open() as session:
        user = session.get(User, user_id)
        if user is None or user.status == UserStatus.DISABLED or not token_fits_user(claims, user.created_at):
            return None
        if not session_alive(session, claims):  # 로그아웃·모든 기기 로그아웃으로 끊긴 토큰(issue #822)
            return None
        device = session.get(Device, device_id)
        changed = False
        if device is None:
            device = Device(id=device_id, user_id=user_id, platform=platform)
            session.add(device)
        else:
            # 다른 계정의 기기로 붙음(같은 설치에서 계정 바꾸기) — 앞 계정의 미전달·VPN peer는 넘기지 않는다(issue #821)
            changed = change_owner(session, device, user_id, via="ws") is not None
        device.last_seen_at = utcnow()
        platform = device.platform
        session.commit()
    if changed:
        app.state.rc.forget(device_id)
    return claims, device_id, platform


def _revoked(app, claims: SessionClaims, device_id: str) -> tuple[int, str] | None:
    """연결 중에 계정·기기 주인이 바뀌었거나 토큰이 끊겼으면 끊을 이유."""
    user_id = claims.user_id
    with app.state.db.open() as session:
        user = session.get(User, user_id)
        if user is None or user.status == UserStatus.DISABLED or not session_alive(session, claims):
            return REVOKED
        device = session.get(Device, device_id)
        if device is None:
            return LOGGED_OUT
        if device.user_id != user_id:
            return ACCOUNT_CHANGED
    return None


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
    claims, device_id, platform = auth
    user_id, expires_at = claims.user_id, claims.expires_at

    hub = app.state.hub
    messenger = app.state.messenger
    connection = hub.connect(websocket, device_id, user_id, platform)
    await hub.register(connection)
    log.info("웹소켓 연결 user=%s device=%s", user_id, device_id)
    why = (1000, "bye")
    try:
        await connection.send({"type": "ready"})
        messenger.replay_pending(device_id, user_id)
        idle = app.state.settings.ws_idle_timeout_seconds
        while True:
            left = expires_at - time.time()
            if left <= 0:
                why = EXPIRED
                break
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), min(idle, left))
            except asyncio.TimeoutError:
                if time.time() >= expires_at:
                    why = EXPIRED
                break
            frame = json.loads(raw)
            match frame.get("type"):
                case "ping":
                    # 앱은 20초마다 ping한다 — 그때 계정·기기 주인을 다시 본다(관리 화면을 거치지 않은 변경도 잡는다)
                    if (revoked := _revoked(app, claims, device_id)) is not None:
                        why = revoked
                        break
                    await connection.send({"type": "pong"})
                case "ack":
                    messenger.ack(device_id, [str(frame.get("id"))], user_id, channel="ws")
                case "rc_state":
                    app.state.rc.on_state(connection, frame)
                case "rc_result":
                    app.state.rc.on_result(connection, frame, len(raw))
                case "screen_hello" | "screen_state" | "screen_snap" | "screen_result":
                    app.state.screen.on_frame(connection, frame, len(raw))
                case "files_open" | "files_result":
                    app.state.files_bridge.on_frame(connection, frame, len(raw))
                case "job_hello" | "job_claim" | "job_reject" | "job_progress" | "job_result":
                    app.state.compute.on_frame(connection, frame)
    except (WebSocketDisconnect, ValueError, RuntimeError, ConnectionError):
        pass
    finally:
        hub.unregister(connection)
        app.state.rc.on_disconnect(connection)
        app.state.screen.on_disconnect(connection)
        app.state.files_bridge.on_disconnect(connection)
        app.state.compute.on_disconnect(connection)
        log.info("웹소켓 종료(%s) user=%s device=%s", why[1], user_id, device_id)
        await _close(websocket, *why)


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except Exception:
        pass
