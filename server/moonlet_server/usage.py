"""이용 기록(설계 AR-17): 어느 화면·기능을 언제 썼는지, 어디서 오류가 났는지를 우리 서버의 `usage_events` 표에만 남긴다.

- 서버가 남기는 것: 모든 HTTP 요청(`request`), SDUI 화면 열기(`screen`)·동작(`action`). 미들웨어가 요청이 끝난 뒤 한 줄씩.
- 앱이 보내는 것: `app_start`·`screen_time`·`client_error`(`routers/usage.py`가 받는다).
- 요청마다 DB에 쓰지 않는다. 버퍼에 넣고 10초마다 스레드에서 한 번에 INSERT한다(uvicorn 단일 워커 전제).
- 개인정보: 경로는 **틀**(`/api/admin/members/{member_id}`)만, 쿼리·본문·메시지·IP는 남기지 않는다. 글자 칸은 정해 둔 글자만 받는다.
"""

import logging
import re
import threading
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert
from sqlalchemy.exc import OperationalError

from .models import UsageEvent
from .security import InvalidToken, read_session_token

log = logging.getLogger(__name__)

FLUSH_SECONDS = 10.0
BUFFER_LIMIT = 5000
CLIENT_HEADER = "x-moonlet-client"
UNKNOWN_ROUTE = "(없는 주소)"
# 남기지 않는 요청: 상태 확인, VPN 노드 폴링(5초마다), 설치 파일 받기, 기록 보내기 자신. 웹소켓은 HTTP가 아니라 빠진다.
_SKIP_PATHS = {"/health", "/api/usage/events"}
_SKIP_PARTS = ("/agent/", "/download/")
# 앱이 보내는 글자 칸(target·detail)과 기기 ID에 허용하는 글자. 자유 글(입력·오류 메시지)이 들어올 자리를 형식으로 막는다.
SAFE_TEXT = re.compile(r"^[A-Za-z0-9._/:{}-]{1,64}$")
PLATFORMS = {"android", "ios", "desktop", "web"}


def naive_utc(at: datetime | None = None) -> datetime:
    """SQLite에는 시간대 없이 UTC로 저장한다(읽을 때 비교가 쉽게)."""
    at = at or datetime.now(UTC)
    return at.astimezone(UTC).replace(tzinfo=None) if at.tzinfo else at


def parse_client_header(value: str | None) -> tuple[str | None, int | None, str | None]:
    """`X-Moonlet-Client: <platform>/<versionCode>/<deviceId>` → (platform, version, device_id). 형식이 틀린 칸은 None."""
    if not value:
        return None, None, None
    parts = value.split("/", 2)
    platform = parts[0] if parts[0] in PLATFORMS else None
    version = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() and len(parts[1]) < 10 else None
    device = parts[2] if len(parts) > 2 and SAFE_TEXT.match(parts[2]) else None
    return platform, version, device


class UsageRecorder:
    """기록을 메모리에 모았다가 한 번에 쓴다. add()는 어디서 불러도 바로 돌아오고 예외를 던지지 않는다."""

    def __init__(self, db, flush_seconds: float = FLUSH_SECONDS):
        self.db = db
        self.flush_seconds = flush_seconds
        self._buffer: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._dropped = 0
        self._rate: dict[str, tuple[int, int]] = {}  # 기기 → (분, 그 분에 받은 수)

    def add(self, **row: Any) -> None:
        row.setdefault("at", naive_utc())
        with self._lock:
            if len(self._buffer) >= BUFFER_LIMIT:
                self._dropped += 1
                return
            self._buffer.append(row)

    def allow(self, key: str, count: int, per_minute: int = 1000) -> bool:
        """같은 기기가 1분에 per_minute개 넘게 보내면 거절한다(잘못된 앱이 표를 채우지 않게)."""
        minute = int(time.time() // 60)
        with self._lock:
            start, used = self._rate.get(key, (minute, 0))
            if start != minute:
                used = 0
                self._rate = {k: v for k, v in self._rate.items() if v[0] == minute}
            if used + count > per_minute:
                return False
            self._rate[key] = (minute, used + count)
            return True

    def flush(self) -> int:
        with self._lock:
            rows, self._buffer = self._buffer, []
            dropped, self._dropped = self._dropped, 0
        if dropped:
            log.warning("이용 기록 버퍼가 가득 차 %d줄을 버렸습니다", dropped)
        if not rows:
            return 0
        try:
            with self.db.open() as session:
                session.execute(insert(UsageEvent), rows)
                session.commit()
        except OperationalError as exc:
            if "database is locked" not in str(exc):
                log.exception("이용 기록 %d줄을 쓰지 못했습니다", len(rows))
                return 0
            # 다른 쓰기가 DB를 잠깐 잡고 있었다(issue #764). 버리지 않고 다음 flush에 다시 쓴다.
            with self._lock:
                keep = rows[: max(0, BUFFER_LIMIT - len(self._buffer))]
                self._dropped += len(rows) - len(keep)
                self._buffer = keep + self._buffer
            log.warning("DB가 잠겨 이용 기록 %d줄을 다음에 다시 씁니다", len(keep))
            return 0
        except Exception:
            log.exception("이용 기록 %d줄을 쓰지 못했습니다", len(rows))
            return 0
        return len(rows)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="usage-recorder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self.flush()

    def _loop(self) -> None:
        while not self._stop.wait(self.flush_seconds):
            self.flush()


class UsageMiddleware:
    """요청이 끝난 뒤 한 줄을 남긴다. SDUI 핸들러가 `request.state.usage`를 정하면 `request` 대신 `screen`·`action`으로."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in _SKIP_PATHS:
            return await self.app(scope, receive, send)
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            ms = int((time.perf_counter() - started) * 1000)
            try:
                self._record(scope, status, ms)
            except Exception:
                log.exception("이용 기록을 남기지 못했습니다")

    def _record(self, scope, status: int, ms: int) -> None:
        app = scope["app"]
        recorder: UsageRecorder | None = getattr(app.state, "usage", None)
        if recorder is None:
            return
        route = scope.get("route")
        target = getattr(route, "path", None) or UNKNOWN_ROUTE
        if any(part in target for part in _SKIP_PARTS):
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        platform, version, device = parse_client_header(headers.get(CLIENT_HEADER))
        name, detail = "request", scope["method"]
        marked = scope.get("state", {}).get("usage")
        if marked:
            name, target, detail = marked
            detail = detail if detail and SAFE_TEXT.match(detail) else None
        recorder.add(
            source="server",
            name=name,
            user_id=_user_id(headers.get("authorization"), app.state.settings.jwt_secret),
            device_id=device,
            platform=platform,
            app_version=version,
            target=target[:128],
            detail=(detail or None) and detail[:64],
            status=status,
            ms=ms,
        )


def _user_id(authorization: str | None, secret: str) -> int | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        return read_session_token(authorization[7:], secret)
    except InvalidToken:
        return None
