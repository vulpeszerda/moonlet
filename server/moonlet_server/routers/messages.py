from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..device_owner import change_owner
from ..deps import CurrentClaims, CurrentUser, MessengerDep, SessionDep, require_permission
from ..messaging import IS_NOTICE, message_payload
from ..models import Device, Message, User
from ..realtime import ACCOUNT_CHANGED, LOGGED_OUT, revoke_ws
from ..sessions import end_session
from ..stock.approvers import forget_device

router = APIRouter(prefix="/api", tags=["messages"])

MessagesUser = Annotated[User, Depends(require_permission("messages"))]


# ---- 기기 등록 ----


class DeviceRegisterRequest(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    platform: Literal["android", "ios", "desktop", "web"]
    push_token: str | None = Field(default=None, max_length=512)


@router.put("/devices", status_code=status.HTTP_204_NO_CONTENT)
def register_device(body: DeviceRegisterRequest, user: CurrentUser, session: SessionDep, request: Request) -> Response:
    """로그인 직후와 푸시 토큰이 바뀔 때마다 호출한다(멱등)."""
    if body.push_token:
        # 같은 토큰이 다른 기기 레코드에 남아 있으면(재설치 등) 떼어 낸다.
        for other in session.scalars(
            select(Device).where(Device.push_token == body.push_token, Device.id != body.device_id)
        ):
            other.push_token = None
    device = session.get(Device, body.device_id)
    changed = False
    if device is None:
        device = Device(id=body.device_id, user_id=user.id, platform=body.platform)
        session.add(device)
    else:
        # 같은 설치에서 다른 계정으로 로그인한 경우 — 앞 계정의 미전달·VPN peer는 넘기지 않는다(issue #821)
        changed = change_owner(session, device, user.id, via="devices") is not None
    device.platform = body.platform
    device.push_token = body.push_token
    session.commit()
    if changed:
        request.app.state.rc.forget(body.device_id)
    # 이 기기에 아직 앞 계정으로 붙은 웹소켓이 있으면 끊는다(issue #588)
    revoke_ws(request, ACCOUNT_CHANGED, device_id=body.device_id, keep_user=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def unregister_device(
    device_id: str, user: CurrentUser, claims: CurrentClaims, session: SessionDep, request: Request
) -> Response:
    """로그아웃 시 호출. 이후 이 기기로는 푸시가 가지 않고, 이 요청을 보낸 토큰도 더 통하지 않는다(issue #822).

    앱(SessionManager.signOut)은 로그아웃할 때만 이것을 부르고, 그 뒤 저장한 토큰을 지운다. 같은 사람의 다른 기기 토큰은 그대로다.
    """
    end_session(session, claims)
    device = session.get(Device, device_id)
    owned = device is not None and device.user_id == user.id
    if owned:
        session.delete(device)
    forget_device(session, user.id, device_id)  # 주문용 휴대폰 등록도 — 내 것만(AR-57 11절)
    session.commit()
    if owned:
        revoke_ws(request, LOGGED_OUT, device_id=device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 알림(앱 안 알림센터, UP-90 — 사람끼리 보내기는 없앴다) ----


class MessageOut(BaseModel):
    id: str
    kind: str
    title: str
    body: str
    created_at: str
    # 사람이 보낸 옛 메시지에만 있었다. 목록에서 거르므로 지금은 늘 None(옛 앱이 읽는 형식이라 둔다).
    sender_id: int | None = None
    sender_name: str | None = None
    # 누르면 열 화면(tf 알림, issue #158). params는 푸시와 같은 JSON 문자열. 없으면 응답에서 뺀다.
    menu: str | None = None
    route: str | None = None
    params: str | None = None


class AckRequest(BaseModel):
    device_id: str
    message_ids: list[str] = Field(max_length=500)


@router.get("/messages", response_model_exclude_none=True)
def list_messages(user: MessagesUser, session: SessionDep, limit: int = 50) -> list[MessageOut]:
    """알림 목록(앱 소식·tf 알림). 사람끼리 보낸 옛 메시지는 지우지 않고 여기서만 거른다(UP-90)."""
    messages = session.scalars(
        select(Message)
        .where(Message.user_id == user.id, IS_NOTICE)
        .order_by(Message.created_at.desc())
        .limit(min(limit, 200))
    )
    return [MessageOut(**message_payload(m)) for m in messages]


class NoticeStateOut(BaseModel):
    kind: str  # notice | tf_ask
    tag: str  # notice는 푸시 tag, tf_ask는 티켓 번호
    state: str  # active | read | resolved
    rev: int  # 푸시의 rev와 같다 — 클수록 새 소식
    expires: int  # 밀리초. 이 뒤에 온 만들기 푸시는 띄우지 않는다


@router.get("/notices")
def list_notices(user: CurrentUser, request: Request) -> list[NoticeStateOut]:
    """기기에 뜨는 작업 알림의 상태(지운 표지 포함, issue #589). 앱이 시작·복귀 때 불러 놓친 지우기 푸시를 맞춘다."""
    board = getattr(request.app.state, "notices", None)
    return [] if board is None else [NoticeStateOut(**s) for s in board.states(user.id)]


@router.post("/messages/ack", status_code=status.HTTP_204_NO_CONTENT)
async def ack_messages(body: AckRequest, user: CurrentUser, session: SessionDep, messenger: MessengerDep) -> Response:
    """FCM으로 받은 메시지의 수신 확인. 웹소켓으로 받은 메시지는 웹소켓으로 ack한다.

    ack 대기 중인 Future를 건드리므로 이벤트 루프에서 실행되도록 async로 둔다.
    """
    device = session.get(Device, body.device_id)
    if device is None or device.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    messenger.ack(body.device_id, body.message_ids, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
