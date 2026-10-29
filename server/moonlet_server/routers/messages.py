from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import CurrentUser, MessengerDep, SessionDep, require_permission
from ..messaging import message_payload
from ..models import Device, Message, User, UserStatus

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


# ---- 메시지 ----


class MessageOut(BaseModel):
    id: str
    kind: str
    title: str
    body: str
    created_at: str
    # 사람이 보낸 메시지만 있다(시스템 메시지는 None). 앱은 아바타 색에 id를, 행 머리에 이름을 쓴다.
    sender_id: int | None = None
    sender_name: str | None = None


class SendRequest(BaseModel):
    to_user_id: int
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class AckRequest(BaseModel):
    device_id: str
    message_ids: list[str] = Field(max_length=500)


class Recipient(BaseModel):
    id: int
    label: str


@router.get("/messages")
def list_messages(user: MessagesUser, session: SessionDep, limit: int = 50) -> list[MessageOut]:
    messages = session.scalars(
        select(Message).where(Message.user_id == user.id).order_by(Message.created_at.desc()).limit(min(limit, 200))
    )
    return [MessageOut(**message_payload(m)) for m in messages]


@router.get("/messages/recipients")
def list_recipients(_: MessagesUser, session: SessionDep) -> list[Recipient]:
    users = session.scalars(select(User).where(User.status != UserStatus.DISABLED).order_by(User.created_at))
    return [Recipient(id=u.id, label=u.display_name or u.email) for u in users]


@router.post("/messages", status_code=status.HTTP_202_ACCEPTED)
async def send_message(body: SendRequest, user: MessagesUser, session: SessionDep, messenger: MessengerDep) -> MessageOut:
    target = session.get(User, body.to_user_id)
    if target is None or target.status == UserStatus.DISABLED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "받는 사람을 찾을 수 없습니다")
    title = f"{user.display_name or user.email}: {body.title}"
    message = messenger.send(target.id, title=title, body=body.body, sender_id=user.id)
    return MessageOut(**message_payload(message, sender=user))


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
