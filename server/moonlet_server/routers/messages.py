from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import CurrentUser, MessengerDep, SessionDep, require_permission
from ..messaging import IS_NOTICE, message_payload
from ..models import Device, Message, User

router = APIRouter(prefix="/api", tags=["messages"])

MessagesUser = Annotated[User, Depends(require_permission("messages"))]


# ---- 기기 등록 ----


class DeviceRegisterRequest(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    platform: Literal["android", "ios", "desktop", "web"]
    push_token: str | None = Field(default=None, max_length=512)


@router.put("/devices", status_code=status.HTTP_204_NO_CONTENT)
def register_device(body: DeviceRegisterRequest, user: CurrentUser, session: SessionDep) -> Response:
    """로그인 직후와 푸시 토큰이 바뀔 때마다 호출한다(멱등)."""
    if body.push_token:
        # 같은 토큰이 다른 기기 레코드에 남아 있으면(재설치 등) 떼어 낸다.
        for other in session.scalars(
            select(Device).where(Device.push_token == body.push_token, Device.id != body.device_id)
        ):
            other.push_token = None
    device = session.get(Device, body.device_id)
    if device is None:
        device = Device(id=body.device_id, user_id=user.id, platform=body.platform)
        session.add(device)
    device.user_id = user.id  # 같은 설치에서 다른 계정으로 로그인한 경우
    device.platform = body.platform
    device.push_token = body.push_token
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def unregister_device(device_id: str, user: CurrentUser, session: SessionDep) -> Response:
    """로그아웃 시 호출. 이후 이 기기로는 푸시가 가지 않는다."""
    device = session.get(Device, device_id)
    if device is not None and device.user_id == user.id:
        session.delete(device)
        session.commit()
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


@router.post("/messages/ack", status_code=status.HTTP_204_NO_CONTENT)
async def ack_messages(body: AckRequest, user: CurrentUser, session: SessionDep, messenger: MessengerDep) -> Response:
    """FCM으로 받은 메시지의 수신 확인. 웹소켓으로 받은 메시지는 웹소켓으로 ack한다.

    ack 대기 중인 Future를 건드리므로 이벤트 루프에서 실행되도록 async로 둔다.
    """
    device = session.get(Device, body.device_id)
    if device is None or device.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    messenger.ack(body.device_id, body.message_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
