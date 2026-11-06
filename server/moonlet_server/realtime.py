"""기기별 웹소켓 연결과 ack 대기를 관리한다.

연결 상태는 프로세스 메모리에만 있으므로 서버는 단일 워커(uvicorn 기본값)로 실행해야 한다.
"""

import asyncio
import logging
from typing import Any

from fastapi import WebSocket

log = logging.getLogger(__name__)


class Connection:
    def __init__(self, websocket: WebSocket, device_id: str, user_id: int, platform: str = ""):
        self.websocket = websocket
        self.device_id = device_id
        self.user_id = user_id
        self.platform = platform
        # 원격 조종(rc.py): 기기가 마지막으로 보낸 rc_state. 연결이 끊기면 함께 사라진다.
        self.rc_state: dict[str, Any] | None = None
        self._send_lock = asyncio.Lock()

    async def send(self, payload: dict[str, Any]) -> None:
        # 여러 전달 태스크가 동시에 보내도 프레임이 섞이지 않게 직렬화한다.
        async with self._send_lock:
            await self.websocket.send_json(payload)


class ConnectionHub:
    def __init__(self) -> None:
        self._connections: dict[str, Connection] = {}
        self._pending_acks: dict[tuple[str, str], asyncio.Future[None]] = {}

    def is_connected(self, device_id: str) -> bool:
        return device_id in self._connections

    def get(self, device_id: str) -> Connection | None:
        return self._connections.get(device_id)

    def connections(self) -> list[Connection]:
        return list(self._connections.values())

    async def register(self, connection: Connection) -> None:
        previous = self._connections.get(connection.device_id)
        self._connections[connection.device_id] = connection
        if previous is not None:
            # 같은 기기가 다시 붙으면 이전 연결은 버린다. 같은 기기 ID로 앱 둘이 번갈아 붙으면 이 줄이 되풀이된다(DV-480).
            log.info("같은 기기의 이전 웹소켓을 끊음(replaced) device=%s", connection.device_id)
            try:
                await previous.websocket.close(code=4000, reason="replaced")
            except Exception:
                pass

    def unregister(self, connection: Connection) -> None:
        if self._connections.get(connection.device_id) is connection:
            del self._connections[connection.device_id]

    async def send_and_wait_ack(self, device_id: str, message_id: str, payload: dict[str, Any], timeout: float) -> bool:
        """웹소켓으로 보내고 timeout 안에 ack가 오면 True."""
        connection = self._connections.get(device_id)
        if connection is None:
            return False
        key = (device_id, message_id)
        future = self._pending_acks.get(key)
        if future is None or future.done():
            future = asyncio.get_running_loop().create_future()
            self._pending_acks[key] = future
        try:
            await connection.send(payload)
            await asyncio.wait_for(asyncio.shield(future), timeout)
            return True
        except (asyncio.TimeoutError, RuntimeError, ConnectionError) as e:
            log.info("웹소켓 전달 실패(%s): device=%s message=%s", type(e).__name__, device_id, message_id)
            return False
        except Exception as e:  # 전송 중 연결이 끊기는 경우 등
            log.info("웹소켓 전달 오류: %s", e)
            return False
        finally:
            if self._pending_acks.get(key) is future:
                del self._pending_acks[key]

    async def broadcast(self, payload: dict[str, Any], user_ids: set[int] | None = None) -> None:
        """연결된 기기 전체(또는 user_ids의 기기)에 ack 없이 보낸다. 실패한 연결은 무시한다."""
        for connection in list(self._connections.values()):
            if user_ids is not None and connection.user_id not in user_ids:
                continue
            try:
                await connection.send(payload)
            except Exception as e:
                log.info("브로드캐스트 실패 device=%s: %s", connection.device_id, e)

    def resolve_ack(self, device_id: str, message_id: str) -> None:
        future = self._pending_acks.get((device_id, message_id))
        if future is not None and not future.done():
            future.set_result(None)
