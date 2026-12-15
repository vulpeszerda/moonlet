"""이 휴대폰·이 PC(`local`) 파일을 파일 노바가 읽는 길(집주인 지시 LEADER-1360, 설계 UX-433 3절).

`local` 파일은 앱 안에 있어 서버가 직접 못 읽는다. 그래서 **그 노바 대화를 열어 둔 기기의 앱**이 읽어 넘긴다.
그리핀 화면 보기(screen.py, screen_req → screen_result)와 같은 꼴의 웹소켓 프레임(routers/ws.py):
  기기 → 서버
    {"type":"files_open","sessions":[엔진 세션 번호, …]}
        지금 화면에 열려 있는 대화(앱이 대화 화면을 열고 닫을 때마다, 연결마다 한 번). 빈 목록 = 열린 대화 없음.
    {"type":"files_result","id":"…","ok":true,"data":{…}} · {"type":"files_result","id":"…","ok":false,"error":{"code","message"}}
  서버 → 기기
    {"type":"files_req","id":"…","op":"roots|stat|list|read|thumb|mkdir|rename|move","args":{path, offset, length, side, name, to_dir}}
        read 답 data = {"data_b64"} · thumb 답 data = {"jpeg_b64"} · stat 답 data = 항목 · list 답 data = 목록(파일 화면과 같은 꼴).
집주인 계정 연결만 받는다. 대화가 열린 기기가 없으면 기다리지 않고 바로 LOCAL_CLOSED로 답한다 — 실패를 지어내지 않는다.
쓰기는 mkdir·rename·move뿐이고, 집주인이 확인한 주간 정리안의 휴대폰 줄 그대로일 때만 보낸다(files_tidy.local_planned, DV-14463).
그 밖의 이 휴대폰 파일 바꾸기는 여전히 안 된다(files_nova.LOCAL_ERROR). 휴지통(trash)은 휴대폰에 없어 보내지 않는다.
"""

from __future__ import annotations

import asyncio
import base64
import time
import uuid
from typing import Any

from .files import FilesError
from .models import User

OPS = ("roots", "stat", "list", "read", "thumb", "mkdir", "rename", "move")
SESSIONS_MAX = 50
RESULT_MAX_BYTES = 4 * 1024 * 1024  # rc 결과와 같은 한도
TIMEOUT = 20.0
LOCAL_CLOSED = "그 휴대폰에서 Moonlet을 열어 둔 동안만 읽을 수 있어요 — 이 대화를 연 기기에서 이 대화 화면을 열어 두고 다시 물어봐 주세요"


class LocalBridge:
    def __init__(self, db, hub):
        self.db = db
        self.hub = hub
        self.timeout = TIMEOUT
        self._open: dict[str, tuple[Any, frozenset[int], float]] = {}  # device_id → (연결, 열린 대화, 받은 때)
        self._pending: dict[str, tuple[Any, asyncio.Future]] = {}

    def _owner(self, connection) -> bool:
        with self.db.open() as session:
            user = session.get(User, connection.user_id)
            return bool(user and user.is_owner)

    # ---- 웹소켓 쪽 ----

    def on_frame(self, connection, frame: dict[str, Any], size: int) -> None:
        kind = frame.get("type")
        if kind == "files_result":
            entry = self._pending.get(str(frame.get("id")))
            if entry is None or entry[0] is not connection or entry[1].done():
                return  # 늦게 온 답·다른 기기 답은 버린다
            if size > RESULT_MAX_BYTES:
                frame = {"ok": False, "error": {"code": "too_large", "message": "기기가 보낸 답이 너무 커요"}}
            entry[1].set_result(frame)
            return
        if kind == "files_open" and size <= 64 * 1024 and self._owner(connection):
            raw = frame.get("sessions")
            sessions = frozenset(s for s in raw[:SESSIONS_MAX] if isinstance(s, int) and not isinstance(s, bool)) if isinstance(raw, list) else frozenset()
            self._open[connection.device_id] = (connection, sessions, time.monotonic())

    def on_disconnect(self, connection) -> None:
        held = self._open.get(connection.device_id)
        if held and held[0] is connection:
            del self._open[connection.device_id]
        for conn, future in list(self._pending.values()):
            if conn is connection and not future.done():
                future.set_exception(FilesError("disconnected"))

    # ---- 노바 쪽 ----

    def device_for(self, session: int | None) -> Any | None:
        """그 대화를 지금 열어 둔 집주인 기기 연결(여럿이면 가장 최근에 알린 것)."""
        if not session:
            return None
        live = [(at, conn) for conn, sessions, at in self._open.values()
                if session in sessions and self.hub.get(conn.device_id) is conn]
        return max(live, key=lambda x: x[0])[1] if live else None

    async def call(self, session: int | None, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op not in OPS:
            raise FilesError("bad_args", f"op는 {'·'.join(OPS)}다")
        connection = self.device_for(session)
        if connection is None:
            raise FilesError("not_open", LOCAL_CLOSED)
        request_id = str(uuid.uuid4())
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (connection, future)
        try:
            try:
                await connection.send({"type": "files_req", "id": request_id, "op": op, "args": args})
            except Exception:
                raise FilesError("disconnected") from None
            try:
                result = await asyncio.wait_for(future, self.timeout)
            except TimeoutError:
                raise FilesError("timeout", "그 휴대폰이 답하지 않아요 — Moonlet을 앞에 열어 두고 다시 물어봐 주세요") from None
        finally:
            self._pending.pop(request_id, None)
        if result.get("ok") is not True:
            error = result.get("error") or {}
            code = str(error.get("code") or "failed")
            raise FilesError(code, str(error.get("message") or "") or None)
        data = result.get("data")
        return data if isinstance(data, dict) else {}

    async def read(self, session: int | None, path: str, offset: int, length: int) -> bytes:
        data = await self.call(session, "read", {"path": path, "offset": offset, "length": length})
        try:
            return base64.b64decode(data.get("data_b64") or "")
        except ValueError:
            raise FilesError("failed", "기기가 보낸 내용이 올바르지 않아요") from None

    async def thumb(self, session: int | None, path: str, side: int) -> bytes:
        data = await self.call(session, "thumb", {"path": path, "side": side})
        try:
            return base64.b64decode(data.get("jpeg_b64") or "")
        except ValueError:
            raise FilesError("not_image") from None
