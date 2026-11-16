"""웹소켓 전송 격리·FCM 분리(issue #587). 가짜 웹소켓·푸시로 느린 연결과 멈춘 FCM을 흉내 낸다."""

import asyncio
import time

from sqlalchemy import select

from moonlet_server import cc as cc_mod
from moonlet_server.messaging import REPLAY_BATCH, Messenger
from moonlet_server.models import User
from moonlet_server.notices import NoticeBoard
from moonlet_server.push import PushLane, PushResult
from moonlet_server.realtime import SLOW_CLOSE_CODE, ConnectionHub

from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


class FakeSocket:
    """send_json이 hold가 풀릴 때까지 멈추는 웹소켓(stuck이면 영영)."""

    def __init__(self, stuck=False):
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None
        self.hold = asyncio.Event()
        if not stuck:
            self.hold.set()

    async def send_json(self, payload):
        await self.hold.wait()
        self.sent.append(payload)

    async def close(self, code=1000, reason=""):
        self.closed = (code, reason)


async def connect(hub, device_id, user_id=1, stuck=False):
    socket = FakeSocket(stuck)
    connection = hub.connect(socket, device_id, user_id)
    await hub.register(connection)
    return socket, connection


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_slow_socket_does_not_block_others_and_is_closed():
    """재현 2: 첫 소켓이 멈춰도 뒤 정상 소켓은 바로 받는다. 멈춘 소켓은 쓰기 기한 뒤 4008로 끊기고 목록에서 빠진다."""

    async def main():
        hub = ConnectionHub(send_timeout=0.2)
        slow, _ = await connect(hub, "slow-0001", stuck=True)
        ok, _ = await connect(hub, "okay-0001")
        started = time.monotonic()
        await hub.broadcast({"type": "ui", "topics": ["a"]})
        assert time.monotonic() - started < 0.05  # 쓰기를 기다리지 않는다
        await settle()
        assert ok.sent == [{"type": "ui", "topics": ["a"]}] and slow.sent == []
        await asyncio.sleep(0.35)
        assert slow.closed == (SLOW_CLOSE_CODE, "slow")
        assert not hub.is_connected("slow-0001") and hub.is_connected("okay-0001")
        assert hub.stats["ws_send_timeout"] == 1 and hub.stats["ws_slow_closed"] == 1
        await hub.broadcast({"type": "ui", "topics": ["b"]})  # 끊긴 연결에는 더 넣지 않는다
        await settle()
        assert ok.sent[-1] == {"type": "ui", "topics": ["b"]}

    run(main())


def test_ack_wait_is_bounded_when_send_itself_hangs():
    """재현 3: send가 멈춰도 send_timeout + ack timeout 안에 False(→ FCM 폴백)로 돌아온다."""

    async def main():
        hub = ConnectionHub(send_timeout=0.2)
        await connect(hub, "slow-0001", stuck=True)
        started = time.monotonic()
        assert await hub.send_and_wait_ack("slow-0001", "m1", {"type": "msg", "id": "m1"}, timeout=0.2, user_id=1) is False
        assert time.monotonic() - started < 0.6
        assert hub._pending_acks == {}

    run(main())


def test_ack_wait_fails_fast_when_connection_goes_away():
    """보낸 연결이 끊기거나 같은 기기의 새 연결로 바뀌면 ack 기한을 다 기다리지 않는다. 새 연결의 ack는 그대로 받는다."""

    async def main():
        hub = ConnectionHub()
        _, first = await connect(hub, "phone-0001")
        waiting = asyncio.create_task(hub.send_and_wait_ack("phone-0001", "m1", {"type": "msg", "id": "m1"}, timeout=5, user_id=1))
        await settle()
        started = time.monotonic()
        second_socket, second = await connect(hub, "phone-0001")  # 교체
        assert await waiting is False and time.monotonic() - started < 0.5
        assert first.closed and not second.closed
        # 새 연결로 다시 보내면(재연결 replay) 그 ack는 받는다 — 옛 연결이 남긴 대기와 섞이지 않는다
        again = asyncio.create_task(hub.send_and_wait_ack("phone-0001", "m1", {"type": "msg", "id": "m1"}, timeout=5, user_id=1))
        await settle()
        assert second_socket.sent == [{"type": "msg", "id": "m1"}]
        hub.resolve_ack("phone-0001", "m1")
        assert await again is True
        # 받는 쪽에서 끊김(ws 라우터 finally) → 기다리던 쪽이 바로 깨어난다
        waiting = asyncio.create_task(hub.send_and_wait_ack("phone-0001", "m2", {"type": "msg", "id": "m2"}, timeout=5, user_id=1))
        await settle()
        hub.unregister(second)
        assert await waiting is False

    run(main())


def test_queue_keeps_order_merges_tail_ui_and_is_bounded():
    """같은 연결 안 순서는 지킨다. 끝에 쌓인 ui는 topics를 합친다. 큐가 넘치면 버리지 않고 연결을 끊는다(앱이 다시 받음)."""

    async def main():
        hub = ConnectionHub(queue_limit=4)
        socket, connection = await connect(hub, "phone-0001", stuck=True)
        await hub.broadcast({"type": "cc", "seq": 1})  # 쓰는 중(멈춤)
        await settle()
        await hub.broadcast({"type": "ui", "topics": ["a"]})
        await hub.broadcast({"type": "ui", "topics": ["b", "a"]})  # 끝 ui에 합침
        await hub.broadcast({"type": "cc", "seq": 2})
        await hub.broadcast({"type": "ui", "topics": ["c"]})  # 사이에 cc가 있어 앞 ui에 합치지 않음
        await hub.broadcast({"type": "ui", "topics": ["d"]})
        assert hub.stats["ws_merged"] == 2 and len(connection._queue) == 3
        socket.hold.set()
        await settle()
        assert socket.sent == [{"type": "cc", "seq": 1}, {"type": "ui", "topics": ["a", "b"]}, {"type": "cc", "seq": 2},
                               {"type": "ui", "topics": ["c", "d"]}]
        # 폭주: 합칠 수 없는 프레임이 큐 한도를 넘으면 끊는다
        socket.hold.clear()
        for seq in range(10):
            await hub.broadcast({"type": "cc", "seq": 10 + seq})
        assert len(connection._queue) == 0 and connection.closed and hub.stats["ws_overflow"] == 1
        assert not hub.is_connected("phone-0001")

    run(main())


def test_replay_sends_pending_in_bounded_batches():
    """재연결 때 쌓인 pending은 기기마다 태스크 하나가 REPLAY_BATCH개씩만 함께 보낸다. 연결이 끊기면 남은 것은 다음 연결로."""

    class Hub:
        def __init__(self):
            self.live = self.peak = 0
            self.sent: list[str] = []
            self.connected = True

        def is_connected(self, device_id):
            return self.connected

        async def send_and_wait_ack(self, device_id, message_id, payload, timeout, user_id):
            self.live += 1
            self.peak = max(self.peak, self.live)
            self.sent.append(message_id)
            await asyncio.sleep(0.01)
            self.live -= 1
            if len(self.sent) >= REPLAY_BATCH * 2:
                self.connected = False
            return False

    async def main():
        hub = Hub()
        messenger = Messenger(None, hub, None, ack_timeout=1)
        payloads = [{"id": f"m{i}"} for i in range(REPLAY_BATCH * 5)]
        await messenger._replay_all("phone-0001", 1, payloads)
        assert hub.peak == REPLAY_BATCH
        assert hub.sent == [p["id"] for p in payloads[:REPLAY_BATCH * 2]]  # 순서대로, 끊긴 뒤는 보내지 않음

    run(main())


class SlowPush:
    """hold가 풀릴 때까지 FCM 첫 시도가 멈춘다."""

    def __init__(self):
        self.sent: list[tuple[str, dict]] = []
        self.hold = asyncio.Event()

    async def send(self, token, data, on_result=None):
        await self.hold.wait()
        self.sent.append((token, data))
        return PushResult.SENT


def test_push_lane_is_fifo_bounded_and_survives_errors():
    async def main():
        class Push:
            sent = []

            async def send(self, token, data, on_result=None):
                if data.get("boom"):
                    raise RuntimeError("boom")
                self.sent.append(data["n"])
                return PushResult.SENT

        lane = PushLane(Push(), limit=3)
        futures = [lane.submit("t", {"n": "1"}), lane.submit("t", {"boom": "1"}), lane.submit("t", {"n": "2"})]
        dropped = lane.submit("t", {"n": "3"})  # 줄이 가득 참
        assert dropped.result() == PushResult.FAILED and lane.stats["dropped"] == 1
        assert [await f for f in futures] == [PushResult.SENT, PushResult.FAILED, PushResult.SENT]
        assert Push.sent == ["1", "2"]
        assert PushLane.wrap(lane) is lane and PushLane.wrap(None) is None

    run(main())


def test_cc_flush_ui_is_not_held_by_stuck_fcm_and_clear_follows_create(client, monkeypatch):
    """재현 1: FCM이 멈춰도 그리핀 화면 갱신은 PUSH_ORDER_GRACE 뒤 나간다. 그 사이 집주인이 화면을 열어 지우기가 나와도
    같은 푸시 줄 뒤에 서서, FCM이 풀리면 만들기 → 지우기 순서로 간다(알림이 남지 않음, LEADER-512)."""
    owner = login(client, OWNER)
    body = {"device_id": "android-0001", "platform": "android", "push_token": "tok-a"}
    assert client.put("/api/devices", json=body, headers=owner).status_code == 204
    owner_id = client.app.state.db.open().scalar(select(User.id).where(User.email == OWNER))
    monkeypatch.setattr(cc_mod, "PUSH_ORDER_GRACE", 0.2)
    push = SlowPush()
    lane = PushLane(push)
    board = NoticeBoard(client.app.state.db, lane)

    class Hub:
        sent = []

        async def broadcast(self, payload, user_ids=None):
            if payload["type"] == "ui":
                self.sent.append((time.monotonic(), payload["topics"]))

    hub = Hub()
    w = cc_mod.CcWatcher(client.app.state.settings, client.app.state.db, hub, lane, notices=board)
    w.handle({"type": "event", "seq": 1, "session": 7, "kind": "turn_end", "data": {"status": "ok", "result": "끝"}})
    started = time.monotonic()
    client.portal.call(w.flush)
    assert hub.sent and hub.sent[0][0] - started < 1.0 and push.sent == []
    assert board.matches(owner_id, "admin.cc/session", {"s": "7"}) == ["cc:7"]
    client.portal.call(board.seen, owner_id, "admin.cc/session", {"s": "7"})  # 화면을 엶 → 지우기(줄 뒤에 섬, 기다리지 않음)
    client.portal.call(push.hold.set)
    client.portal.call(lane.drain)
    assert [d["type"] for _, d in push.sent] == ["notice", "notice_clear"]
    # 줄이 순서를 지키지 못해도 앱이 거르게 지우기의 rev가 만들기보다 크다(#589)
    assert int(push.sent[1][1]["rev"]) > int(push.sent[0][1]["rev"])
