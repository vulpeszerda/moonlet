"""메시지 전달: 웹소켓 우선, 연결이 없거나 ack가 늦으면 FCM으로 폴백.

전달 규칙(기기마다):
1. 웹소켓이 연결돼 있으면 웹소켓으로 보내고 ack를 기다린다.
2. 연결이 없거나 ws_ack_timeout_seconds 안에 ack가 없으면 FCM으로 보낸다.
3. FCM 토큰도 없으면 대기(pending)로 두었다가 다음 웹소켓 연결 때 다시 보낸다.
ack 전까지는 pending이라 같은 메시지가 여러 채널로 갈 수 있으며, 중복 제거는 앱의 링버퍼가 맡는다.
"""

import asyncio
import logging
import uuid
from datetime import timedelta

from sqlalchemy import select

from .db import Database
from .models import Delivery, DeliveryStatus, Device, Message, MessageLink, User, utcnow
from .push import PushResult, PushSender
from .realtime import ConnectionHub

log = logging.getLogger(__name__)

PENDING_REPLAY_WINDOW = timedelta(days=7)
# 다시 연결했을 때 ack를 함께 기다리는 메시지 수(연결 큐 QUEUE_LIMIT보다 훨씬 작게)
REPLAY_BATCH = 16

# 사람끼리 보낸 메시지의 kind. 보내기는 없앴고(UP-90), 남은 기록은 지우지 않고 알림 목록·수에서만 거른다.
PERSON_KIND = "message"
IS_NOTICE = Message.kind != PERSON_KIND


def record_notice(session, user_ids, kind: str, title: str, body: str, link: dict[str, str] | None = None) -> None:
    """기기로 보내지 않고 알림 목록에만 남긴다(푸시는 부르는 쪽이 따로 보낼 때). commit은 부르는 쪽이 한다.
    link(menu·route·params)를 주면 목록에서 누를 때 그 화면을 연다(issue #158)."""
    for user_id in user_ids:
        message = Message(id=str(uuid.uuid4()), user_id=user_id, kind=kind, title=title[:200], body=body[:4000])
        if link is not None:
            message.link = MessageLink(menu=link["menu"], route=link["route"], params=link["params"])
        session.add(message)


def message_payload(message: Message, sender: User | None = None) -> dict[str, str]:
    """웹소켓·FCM 공통 페이로드. FCM data는 문자열만 허용하므로 값은 모두 문자열이다.
    보낸 사람(sender_id·sender_name)은 사람이 보낸 메시지에만 있다. 세션 밖에서 부를 땐 sender를 넘긴다."""
    payload = {
        "id": message.id,
        "kind": message.kind,
        "title": message.title,
        "body": message.body,
        # SQLite에서 읽으면 tzinfo가 빠지므로 항상 UTC로 간주해 Z를 붙인다.
        "created_at": message.created_at.replace(tzinfo=None).isoformat(timespec="seconds") + "Z",
    }
    if message.link is not None:
        payload.update(menu=message.link.menu, route=message.link.route, params=message.link.params)
    if message.sender_id is not None:
        sender = sender or message.sender
        payload["sender_id"] = str(message.sender_id)
        if sender is not None:
            payload["sender_name"] = sender.display_name or sender.email
    return payload


class Messenger:
    def __init__(self, db: Database, hub: ConnectionHub, push: PushSender, ack_timeout: float):
        self._db = db
        self._hub = hub
        self._push = push
        self._ack_timeout = ack_timeout
        self._tasks: set[asyncio.Task] = set()
        self._replaying: dict[str, asyncio.Task] = {}

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """진행 중인 전달 태스크가 끝날 때까지 기다린다(테스트·종료용)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def send(
        self,
        user_id: int,
        title: str,
        body: str,
        kind: str = "message",
        sender_id: int | None = None,
        platforms: set[str] | None = None,
        exclude_device: str | None = None,
        link: dict[str, str] | None = None,
    ) -> Message:
        """메시지를 저장하고 사용자의 기기로 전달을 시작한다. platforms를 주면 그 플랫폼 기기에만, exclude_device를 주면 그 기기는 빼고 보낸다.
        link(menu·route·params)를 주면 누를 때 그 화면을 연다(record_notice와 같다)."""
        with self._db.open() as session:
            message = Message(
                id=str(uuid.uuid4()), user_id=user_id, sender_id=sender_id, kind=kind, title=title, body=body
            )
            if link is not None:
                message.link = MessageLink(menu=link["menu"], route=link["route"], params=link["params"])
            session.add(message)
            query = select(Device.id).where(Device.user_id == user_id)
            if platforms is not None:
                query = query.where(Device.platform.in_(platforms))
            if exclude_device is not None:
                query = query.where(Device.id != exclude_device)
            device_ids = list(session.scalars(query))
            for device_id in device_ids:
                session.add(Delivery(message_id=message.id, device_id=device_id))
            session.commit()
            payload = message_payload(message)
        for device_id in device_ids:
            self._spawn(self._deliver(device_id, user_id, payload))
        return message

    async def _deliver(self, device_id: str, user_id: int, payload: dict[str, str]) -> None:
        message_id = payload["id"]
        ws_payload = {"type": "msg", **payload}
        if await self._hub.send_and_wait_ack(device_id, message_id, ws_payload, self._ack_timeout, user_id):
            self._mark(device_id, message_id, "ws", acked=True)
            return

        with self._db.open() as session:
            # 그 사이 기기가 다른 계정으로 넘어갔으면 그 계정의 토큰으로 보내지 않는다(issue #588)
            token = session.scalar(select(Device.push_token).where(Device.id == device_id, Device.user_id == user_id))
        if not token:
            self._mark(device_id, message_id, "none", acked=False)
            return

        def settle(result: PushResult) -> None:
            # FCM 접수(SENT)는 기기 수신이 아니다 — 채널만 적고 ack는 기기가 보낼 때까지 pending으로 둔다.
            log.info("FCM 폴백 device=%s message=%s → %s", device_id, message_id, result)
            if result == PushResult.INVALID_TOKEN:
                self._clear_token(token)
            self._mark(device_id, message_id, "fcm" if result == PushResult.SENT else "none", acked=False)

        result = await self._push.send(token, payload, on_result=settle)
        if result != PushResult.RETRYING:
            settle(result)

    def _mark(self, device_id: str, message_id: str, channel: str, acked: bool) -> None:
        with self._db.open() as session:
            delivery = session.get(Delivery, (message_id, device_id))
            if delivery is None or delivery.status == DeliveryStatus.ACKED:
                return
            delivery.channel = channel
            if acked:
                delivery.status = DeliveryStatus.ACKED
            delivery.updated_at = utcnow()
            session.commit()

    def _clear_token(self, token: str) -> None:
        with self._db.open() as session:
            for device in session.scalars(select(Device).where(Device.push_token == token)):
                device.push_token = None
            session.commit()

    def ack(self, device_id: str, message_ids: list[str], user_id: int, channel: str | None = None) -> None:
        """기기가 메시지를 받았다고 확인(웹소켓 ack 또는 FCM 수신 후 HTTP ack).

        channel을 주면(웹소켓 ack) 실제로 받은 채널을 기록한다. HTTP ack는 직전에 시도한 채널(fcm)을 그대로 둔다.
        user_id(지금 그 기기의 계정) 앞으로 온 메시지만 확인한다 — 앞 계정의 미전달 메시지를 지우지 않는다(issue #588).
        """
        for message_id in message_ids:
            self._hub.resolve_ack(device_id, message_id, user_id)
        with self._db.open() as session:
            deliveries = session.scalars(
                select(Delivery).join(Message).where(
                    Delivery.device_id == device_id, Delivery.message_id.in_(message_ids), Message.user_id == user_id
                )
            )
            for delivery in deliveries:
                if channel is not None:
                    delivery.channel = channel
                delivery.status = DeliveryStatus.ACKED
                delivery.updated_at = utcnow()
            session.commit()

    def replay_pending(self, device_id: str, user_id: int) -> None:
        """웹소켓이 (재)연결되면 아직 ack되지 않은 최근 메시지를 다시 보낸다.
        지금 붙은 계정(user_id) 앞으로 온 것만 — 같은 기기에서 앞 계정이 못 받은 것은 보내지 않는다(issue #588)."""
        since = utcnow() - PENDING_REPLAY_WINDOW
        with self._db.open() as session:
            deliveries = session.scalars(
                select(Delivery)
                .join(Message)
                .where(
                    Delivery.device_id == device_id,
                    Delivery.status == DeliveryStatus.PENDING,
                    Message.user_id == user_id,
                    Message.created_at >= since,
                )
                .order_by(Message.created_at)
            )
            payloads = [message_payload(d.message) for d in deliveries]
        if not payloads:
            return
        # 기기마다 다시 보내기 하나만, REPLAY_BATCH개씩 묶어 보낸다 — 쌓인 pending이 많아도 태스크·큐가 늘지 않는다(#587).
        previous = self._replaying.pop(device_id, None)
        if previous is not None:
            previous.cancel()
        task = asyncio.create_task(self._replay_all(device_id, user_id, payloads))
        self._replaying[device_id] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

        def forget(t: asyncio.Task) -> None:
            if self._replaying.get(device_id) is t:
                del self._replaying[device_id]

        task.add_done_callback(forget)

    async def _replay_all(self, device_id: str, user_id: int, payloads: list[dict[str, str]]) -> None:
        for start in range(0, len(payloads), REPLAY_BATCH):
            if not self._hub.is_connected(device_id):
                return  # 다음 연결 때 남은 것부터 다시
            await asyncio.gather(*(self._replay(device_id, user_id, p) for p in payloads[start:start + REPLAY_BATCH]))

    async def _replay(self, device_id: str, user_id: int, payload: dict[str, str]) -> None:
        if await self._hub.send_and_wait_ack(
            device_id, payload["id"], {"type": "msg", **payload}, self._ack_timeout, user_id
        ):
            self._mark(device_id, payload["id"], "ws", acked=True)
