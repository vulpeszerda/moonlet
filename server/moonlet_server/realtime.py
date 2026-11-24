"""기기별 웹소켓 연결과 ack 대기를 관리한다.

연결 상태는 프로세스 메모리에만 있으므로 서버는 단일 워커(uvicorn 기본값)로 실행해야 한다.

보내기(issue #587): 연결마다 크기가 정해진 큐와 쓰는 태스크 하나를 둔다. 부르는 쪽은 큐에 넣고 바로 돌아오므로
느린 기기 하나가 다른 기기 전송을 막지 않는다. 같은 연결 안의 순서·프레임 직렬화는 큐가 지킨다.
- 화면 갱신 알림(ui)은 큐 끝에 아직 안 나간 ui가 있으면 topics를 합친다(대체 가능한 이벤트).
- 프레임 하나를 SEND_TIMEOUT 안에 못 쓰거나 큐가 QUEUE_LIMIT를 넘으면 느린 연결로 보고 끊는다(4008).
  앱은 다시 붙어 열린 화면을 새로 받고, ack 안 된 메시지(msg)는 DB의 pending에서 다시 보낸다 — 버려지는 것이 없다.
"""

import asyncio
import functools
import logging
import time
from collections import Counter, deque
from typing import Any

import anyio.from_thread
from fastapi import Request, WebSocket

log = logging.getLogger(__name__)

SEND_TIMEOUT = 10.0
QUEUE_LIMIT = 256
SLOW_CLOSE_CODE = 4008

# 연결 중 권한이 바뀌어 끊을 때(issue #588). 앱은 ready 뒤 끊기면 늘 다시 붙고, 그때 인증이 거절(4401)되면 로그인 화면으로 간다.
# - 4401: 계정 비활성·삭제·토큰 만료·로그아웃 — 같은 토큰으로는 다시 못 붙는다.
# - 4003: 그 기기에 다른 계정이 로그인함 — 새 계정 토큰으로 바로 다시 붙는다.
REVOKED = (4401, "revoked")
EXPIRED = (4401, "token expired")
LOGGED_OUT = (4401, "logged out")
ACCOUNT_CHANGED = (4003, "account changed")


class _Frame:
    __slots__ = ("payload", "done")

    def __init__(self, payload: dict[str, Any], done: asyncio.Future[None] | None):
        self.payload = payload
        self.done = done


def _fail(frame: _Frame, reason: str) -> None:
    if frame.done is not None and not frame.done.done():
        frame.done.set_exception(ConnectionError(reason))
        frame.done.exception()  # 기다리던 쪽이 기한으로 이미 떠났어도 경고가 남지 않게


class Connection:
    def __init__(self, websocket: WebSocket, device_id: str, user_id: int, platform: str = "",
                 send_timeout: float = SEND_TIMEOUT, queue_limit: int = QUEUE_LIMIT, stats: Counter | None = None):
        self.websocket = websocket
        self.device_id = device_id
        self.user_id = user_id
        self.platform = platform
        # 원격 조종(rc.py): 기기가 마지막으로 보낸 rc_state. 연결이 끊기면 함께 사라진다.
        self.rc_state: dict[str, Any] | None = None
        self.closed = False
        self.on_close = lambda connection: None  # 허브가 정한다(느린 연결로 끊을 때 목록에서 빼기)
        self.stats = stats if stats is not None else Counter()
        self._send_timeout = send_timeout
        self._queue_limit = queue_limit
        self._queue: deque[_Frame] = deque()
        self._writer: asyncio.Task | None = None
        self._closer: asyncio.Task | None = None

    def enqueue(self, payload: dict[str, Any], wait: bool = False) -> asyncio.Future[None] | None:
        """큐에 넣고 바로 돌아온다. 넣지 못하면(끊김·큐 넘침) ConnectionError.
        wait면 그 프레임이 쓰였을 때 끝나는 future를 돌려준다(쓰기 실패면 ConnectionError)."""
        if self.closed:
            raise ConnectionError("connection closed")
        if payload.get("type") == "ui" and self._queue and not wait:
            # 큐 끝에 있는 ui만 합친다(쓰는 태스크가 꺼내 간 프레임은 큐에 없다). 앞쪽 ui에 합치면 사이 프레임과 순서가 바뀐다.
            tail = self._queue[-1]
            if tail.payload.get("type") == "ui" and tail.done is None:
                tail.payload = {"type": "ui", "topics": sorted(set(tail.payload["topics"]) | set(payload["topics"]))}
                self.stats["ws_merged"] += 1
                return None
        if len(self._queue) >= self._queue_limit:
            self.stats["ws_overflow"] += 1
            self.abort(f"큐 넘침({len(self._queue)}개)")
            raise ConnectionError("send queue full")
        done = asyncio.get_running_loop().create_future() if wait else None
        self._queue.append(_Frame(dict(payload), done))
        self.stats["ws_enqueued"] += 1
        self.stats["ws_queue_max"] = max(self.stats["ws_queue_max"], len(self._queue))
        if self._writer is None or self._writer.done():
            self._writer = asyncio.create_task(self._write())
        return done

    async def send(self, payload: dict[str, Any]) -> None:
        """큐에 넣고 쓰일 때까지 기다린다(ready·pong·원격 조종). 끊겼거나 못 쓰면 ConnectionError."""
        done = self.enqueue(payload, wait=True)
        assert done is not None
        await done

    async def _write(self) -> None:
        while self._queue and not self.closed:
            frame = self._queue.popleft()
            started = time.monotonic()
            try:
                await asyncio.wait_for(self.websocket.send_json(frame.payload), self._send_timeout)
            except asyncio.CancelledError:  # 연결이 끝나 멈춤(stop) — 쓰던 프레임을 기다리는 쪽도 깨운다
                _fail(frame, "connection closed")
                raise
            except Exception as e:
                _fail(frame, str(e) or type(e).__name__)
                if isinstance(e, asyncio.TimeoutError):
                    self.stats["ws_send_timeout"] += 1
                    self.abort(f"프레임을 {self._send_timeout:g}초 안에 못 씀")
                else:
                    self.stats["ws_send_error"] += 1
                    self.abort(f"쓰기 실패 {type(e).__name__}")
                return
            ms = int((time.monotonic() - started) * 1000)
            self.stats["ws_sent"] += 1
            self.stats["ws_send_ms_max"] = max(self.stats["ws_send_ms_max"], ms)
            if frame.done is not None and not frame.done.done():
                frame.done.set_result(None)

    def abort(self, reason: str) -> None:
        """보내기를 멈추고 연결을 끊는다. 큐에 남은 프레임은 버린다(ui는 다시 붙을 때 새로 받고, msg는 DB에서 다시 보낸다)."""
        if self.closed:
            return
        dropped = len(self._queue)
        self.stats["ws_slow_closed"] += 1
        log.warning("느린 웹소켓을 끊음 device=%s: %s, 버린 프레임 %d개", self.device_id, reason, dropped)
        self.on_close(self)  # 허브: 목록에서 빼고 stop(), 이 연결의 ack 대기를 실패로
        self.stop(reason)
        self._closer = asyncio.get_running_loop().create_task(self._close(SLOW_CLOSE_CODE, "slow"))

    def stop(self, reason: str = "connection closed") -> None:
        """연결이 끝났다(끊김·교체·느림). 남은 프레임을 버리고 기다리는 쪽을 깨운다."""
        if self.closed:
            return
        self.closed = True
        for frame in self._queue:
            _fail(frame, reason)
        self._queue.clear()
        if self._writer is not None and not self._writer.done() and self._writer is not asyncio.current_task():
            self._writer.cancel()

    async def _close(self, code: int, reason: str) -> None:
        if self._writer is not None and not self._writer.done() and self._writer is not asyncio.current_task():
            self._writer.cancel()
        try:
            await asyncio.wait_for(self.websocket.close(code=code, reason=reason), 1.0)
        except Exception:
            pass


def revoke_ws(request: Request, why: tuple[int, str], **targets: Any) -> None:
    """동기 라우트(스레드)에서 ConnectionHub.revoke를 이벤트 루프로 불러 끝날 때까지 기다린다."""
    anyio.from_thread.run(functools.partial(request.app.state.hub.revoke, why, **targets))


class ConnectionHub:
    def __init__(self, send_timeout: float = SEND_TIMEOUT, queue_limit: int = QUEUE_LIMIT) -> None:
        self._connections: dict[str, Connection] = {}
        # (기기, 메시지) → (ack future, 보낸 연결). 그 연결이 끊기면 기다리지 않고 바로 실패로 돌린다.
        self._pending_acks: dict[tuple[str, str], tuple[asyncio.Future[None], Connection]] = {}
        self.send_timeout = send_timeout
        self.queue_limit = queue_limit
        # 전송 관측(#587): 넣음·합침·넘침·느린 연결 끊음·쓰기 시간 최대·ack 지연 최대 등
        self.stats: Counter[str] = Counter()

    def connect(self, websocket: WebSocket, device_id: str, user_id: int, platform: str = "") -> Connection:
        """이 허브의 기한·큐 크기·관측을 쓰는 연결을 만든다."""
        return Connection(websocket, device_id, user_id, platform, self.send_timeout, self.queue_limit, self.stats)

    def is_connected(self, device_id: str) -> bool:
        return device_id in self._connections

    def get(self, device_id: str) -> Connection | None:
        return self._connections.get(device_id)

    def connections(self) -> list[Connection]:
        return list(self._connections.values())

    async def register(self, connection: Connection) -> None:
        connection.on_close = self.unregister
        previous = self._connections.get(connection.device_id)
        self._connections[connection.device_id] = connection
        if previous is not None:
            # 같은 기기가 다시 붙으면 이전 연결은 버린다. 같은 기기 ID로 앱 둘이 번갈아 붙으면 이 줄이 되풀이된다(DV-480).
            if previous.user_id != connection.user_id:
                # 다른 계정이 같은 device_id로 붙어 앞 계정 연결을 밀어냄 — 계정 바꾸기거나 device_id 도용(issue #821)
                # ERROR라야 Sentry 이벤트가 된다 — 일어나면 집주인에게 다시 묻는다(UP-306, issue #850)
                log.error("다른 계정이 기기의 웹소켓을 밀어냄 device=%s user %s → %s",
                          connection.device_id, previous.user_id, connection.user_id)
            else:
                log.info("같은 기기의 이전 웹소켓을 끊음(replaced) device=%s", connection.device_id)
            self._release(previous)
            await previous._close(4000, "replaced")

    def unregister(self, connection: Connection) -> None:
        if self._connections.get(connection.device_id) is connection:
            del self._connections[connection.device_id]
        self._release(connection)

    async def revoke(self, why: tuple[int, str], user_id: int | None = None, device_id: str | None = None,
                     keep_user: int | None = None) -> int:
        """권한이 바뀐 연결을 바로 끊는다(issue #588) — user_id의 연결 전부, 또는 device_id의 연결(keep_user 계정이면 둠).
        목록에서 먼저 빼므로 끊긴 연결로는 그 뒤 아무것도 가지 않는다. 끊은 수를 돌려준다."""
        targets = [c for c in list(self._connections.values())
                   if (user_id is not None and c.user_id == user_id)
                   or (device_id is not None and c.device_id == device_id and c.user_id != keep_user)]
        for connection in targets:
            log.info("권한이 바뀐 웹소켓을 끊음(%s) user=%s device=%s", why[1], connection.user_id, connection.device_id)
            self.unregister(connection)
            await connection._close(*why)
        return len(targets)

    def _release(self, connection: Connection) -> None:
        connection.stop()
        for key, (future, owner) in list(self._pending_acks.items()):
            if owner is connection and not future.done():
                future.set_exception(ConnectionError("connection closed"))
                future.exception()  # 기다리던 쪽이 이미 기한으로 떠났어도 경고가 남지 않게

    async def send_and_wait_ack(self, device_id: str, message_id: str, payload: dict[str, Any], timeout: float,
                                user_id: int) -> bool:
        """웹소켓으로 보내고 ack가 오면 True.

        큐 대기·쓰기는 send_timeout, 쓴 뒤 ack는 timeout까지 기다린다 — 쓰기가 멈춰도 그 안에 False로 돌아와 FCM으로 넘어간다.
        보낸 연결이 그 사이 끊기면 기다리지 않고 바로 False.
        그 기기에 지금 붙은 계정이 메시지 주인(user_id)이 아니면 보내지 않는다(같은 기기의 계정 바꾸기, issue #588).
        """
        connection = self._connections.get(device_id)
        if connection is None or connection.user_id != user_id:
            return False
        key = (device_id, message_id)
        entry = self._pending_acks.get(key)
        if entry is None or entry[0].done() or entry[1] is not connection:
            entry = (asyncio.get_running_loop().create_future(), connection)
            self._pending_acks[key] = entry
        future = entry[0]
        try:
            written = connection.enqueue(payload, wait=True)
            await asyncio.wait_for(asyncio.shield(written), self.send_timeout)
            started = time.monotonic()
            await asyncio.wait_for(asyncio.shield(future), timeout)
            ms = int((time.monotonic() - started) * 1000)
            self.stats["ws_acked"] += 1
            self.stats["ws_ack_ms_max"] = max(self.stats["ws_ack_ms_max"], ms)
            return True
        except (asyncio.TimeoutError, RuntimeError, ConnectionError) as e:
            self.stats["ws_ack_missed"] += 1
            log.info("웹소켓 전달 실패(%s): device=%s message=%s", type(e).__name__, device_id, message_id)
            return False
        except Exception as e:
            log.info("웹소켓 전달 오류: %s", e)
            return False
        finally:
            if self._pending_acks.get(key) is entry:
                del self._pending_acks[key]

    async def broadcast(self, payload: dict[str, Any], user_ids: set[int] | None = None) -> None:
        """연결된 기기 전체(또는 user_ids의 기기)의 큐에 ack 없이 넣는다. 쓰기를 기다리지 않는다."""
        for connection in list(self._connections.values()):
            if user_ids is not None and connection.user_id not in user_ids:
                continue
            try:
                connection.enqueue(payload)
            except ConnectionError as e:
                log.info("브로드캐스트 실패 device=%s: %s", connection.device_id, e)

    def resolve_ack(self, device_id: str, message_id: str, user_id: int | None = None) -> None:
        entry = self._pending_acks.get((device_id, message_id))
        if entry is not None and user_id is not None and entry[1].user_id != user_id:
            return  # 다른 계정의 연결로 보낸 메시지의 ack가 아니다
        if entry is not None and not entry[0].done():
            entry[0].set_result(None)
