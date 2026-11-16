"""FCM(HTTP v1) 푸시 발송.

오류는 응답의 구조화된 details(FcmError·google.rpc.BadRequest)로 나눈다(issue #586). 같은 INVALID_ARGUMENT라도
토큰 필드 오류만 토큰을 지우고, 데이터·크기·TTL 같은 요청 오류는 토큰을 둔다.
재시도할 수 있는 오류(429·5xx·네트워크)는 첫 시도만 기다리고 나머지는 뒤에서 돌려 부르는 쪽(화면 갱신 등)을 막지 않는다.
FCM이 받았다(SENT)는 것은 기기가 받았다는 뜻이 아니다 — 수신 확인(ack)은 기기가 따로 보낸다.
"""

import asyncio
import json
import logging
import random
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account

log = logging.getLogger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"

# FCM data 메시지 크기 상한(키·값 UTF-8 바이트 합)
MAX_DATA_BYTES = 4096
# FCM이 data 키로 받지 않는 이름
RESERVED_KEYS = {"from", "notification", "message_type"}
RESERVED_PREFIXES = ("google", "gcm")

# 재시도: 지수 백오프(전체 지터), 한 번 기다림 상한, 처음 시도부터 이 시간이 지나면 그만둔다
RETRY_BASE_SECONDS = 1.0
RETRY_MAX_DELAY_SECONDS = 60.0
RETRY_MAX_ATTEMPTS = 5
RETRY_WINDOW_SECONDS = 600.0

FCM_ERROR = "type.googleapis.com/google.firebase.fcm.v1.FcmError"
BAD_REQUEST = "type.googleapis.com/google.rpc.BadRequest"


class PushResult(StrEnum):
    SENT = "sent"  # FCM이 받음(기기 수신은 아님)
    INVALID_TOKEN = "invalid_token"  # 앱 삭제·토큰 등록 해제 → 기기에서 토큰을 지운다
    REQUEST_ERROR = "request_error"  # 데이터·크기·TTL 등 요청 오류 — 토큰은 정상
    AUTH_ERROR = "auth_error"  # 서버 인증·설정 오류(401·403·APNs 인증서 등) — 토큰은 정상
    RETRYING = "retrying"  # 일시 오류 — 뒤에서 다시 보낸다(최종 결과는 on_result로)
    FAILED = "failed"  # 재시도를 다 했거나 알 수 없는 오류
    DISABLED = "disabled"  # FCM 미설정


OnResult = Callable[[PushResult], Awaitable[None] | None]


class PushSender(Protocol):
    async def send(self, token: str, data: dict[str, str], on_result: OnResult | None = None) -> PushResult: ...


class NullPushSender:
    async def send(self, token: str, data: dict[str, str], on_result: OnResult | None = None) -> PushResult:
        return PushResult.DISABLED


def check_data(data: dict) -> str | None:
    """FCM data로 보낼 수 없으면 그 이유, 보낼 수 있으면 None."""
    size = 0
    for key, value in data.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return f"문자열이 아닌 키·값: {key!r}"
        if not key or key in RESERVED_KEYS or key.lower().startswith(RESERVED_PREFIXES):
            return f"쓸 수 없는 키: {key!r}"
        size += len(key.encode()) + len(value.encode())
    if size > MAX_DATA_BYTES:
        return f"크기 {size}바이트 > {MAX_DATA_BYTES}"
    return None


def fit_data(data: dict[str, str], field: str = "body") -> dict[str, str]:
    """크기를 넘으면 field(본문)를 줄여 맞춘다. 원본은 서버에 있고 앱이 목록을 다시 받을 때 온전히 보인다."""
    if check_data(data) is None or field not in data:
        return data
    rest = sum(len(k.encode()) + len(v.encode()) for k, v in data.items() if k != field) + len(field.encode())
    budget = MAX_DATA_BYTES - rest - len("…".encode())
    if budget < 0:
        return data
    cut = data[field].encode()[:budget].decode(errors="ignore")
    return {**data, field: cut + "…"}


def classify(status: int, text: str) -> PushResult:
    """FCM 오류 응답을 나눈다. 토큰을 지우는 것은 등록 해제(UNREGISTERED)와 토큰 필드를 가리킨 BadRequest뿐이다."""
    try:
        error = json.loads(text).get("error") or {}
    except (ValueError, AttributeError):
        error = {}
    details = error.get("details") or []
    codes = {d.get("errorCode") for d in details if isinstance(d, dict) and d.get("@type") == FCM_ERROR}
    fields = {
        v.get("field")
        for d in details
        if isinstance(d, dict) and d.get("@type") == BAD_REQUEST
        for v in d.get("fieldViolations") or []
        if isinstance(v, dict)
    }
    if "UNREGISTERED" in codes:
        return PushResult.INVALID_TOKEN
    if "INVALID_ARGUMENT" in codes or status == 400:
        if fields:
            return PushResult.INVALID_TOKEN if fields <= {"message.token"} else PushResult.REQUEST_ERROR
        # 형식이 틀린 토큰은 BadRequest 없이 이 문구로만 온다(Firebase Admin SDK도 이 문구로 가른다)
        message = str(error.get("message") or "").lower()
        return PushResult.INVALID_TOKEN if "registration token" in message else PushResult.REQUEST_ERROR
    if codes & {"THIRD_PARTY_AUTH_ERROR", "SENDER_ID_MISMATCH"} or status in (401, 403):
        return PushResult.AUTH_ERROR
    if codes & {"QUOTA_EXCEEDED", "UNAVAILABLE", "INTERNAL"} or status == 429 or status >= 500:
        return PushResult.RETRYING
    return PushResult.FAILED  # 일반 404 등 — 토큰을 단정하지 않는다


def retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def backoff(attempt: int, hint: float | None) -> float:
    """attempt번째(1부터) 실패 뒤 기다릴 시간. Retry-After가 있으면 그보다 일찍 보내지 않는다."""
    delay = random.uniform(0, min(RETRY_MAX_DELAY_SECONDS, RETRY_BASE_SECONDS * 2 ** (attempt - 1)))
    return max(delay, hint) if hint is not None else delay


class FcmPushSender:
    """data-only 메시지로 보낸다. 표시는 앱이 중복 제거 후 직접 한다."""

    def __init__(self, credentials_file: str | Path, client: httpx.AsyncClient | None = None):
        info = json.loads(Path(credentials_file).read_text())
        self._project_id = info["project_id"]
        self._credentials = service_account.Credentials.from_service_account_info(info, scopes=[FCM_SCOPE])
        self._lock = asyncio.Lock()
        self._client = client or httpx.AsyncClient(timeout=10)
        self._tasks: set[asyncio.Task] = set()
        self._sleep = asyncio.sleep
        # 최종 결과별 횟수와 재시도 횟수(관측용). 토큰은 남기지 않는다.
        self.stats: Counter[str] = Counter()

    async def _access_token(self) -> str:
        async with self._lock:
            if not self._credentials.valid:
                await asyncio.to_thread(self._credentials.refresh, GoogleAuthRequest())
            return self._credentials.token

    async def _attempt(self, body: dict) -> tuple[PushResult, float | None]:
        try:
            response = await self._client.post(
                f"https://fcm.googleapis.com/v1/projects/{self._project_id}/messages:send",
                headers={"Authorization": f"Bearer {await self._access_token()}"},
                json=body,
            )
        except httpx.HTTPError as e:
            log.warning("FCM 요청 실패(네트워크): %s", type(e).__name__)
            return PushResult.RETRYING, None
        if response.is_success:
            return PushResult.SENT, None
        result = classify(response.status_code, response.text)
        if result != PushResult.INVALID_TOKEN:
            log.warning("FCM 오류 %s → %s: %s", response.status_code, result, response.text[:300])
        return result, retry_after(response)

    async def send(self, token: str, data: dict[str, str], on_result: OnResult | None = None) -> PushResult:
        data = fit_data(data)
        problem = check_data(data)
        if problem:
            log.warning("FCM 보내기 전 검사 실패(%s): %s", data.get("type") or data.get("kind"), problem)
            return self._finish(PushResult.REQUEST_ERROR, 0)
        body = {
            "message": {
                "token": token,
                "data": data,
                "android": {"priority": "high"},
                "apns": {"headers": {"apns-priority": "10"}, "payload": {"aps": {"content-available": 1}}},
            }
        }
        result, hint = await self._attempt(body)
        if result != PushResult.RETRYING:
            return self._finish(result, 0)
        task = asyncio.create_task(self._retry(body, hint, time.monotonic(), on_result))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return PushResult.RETRYING

    async def _retry(self, body: dict, hint: float | None, started: float, on_result: OnResult | None) -> None:
        result, attempt = PushResult.RETRYING, 1
        while result == PushResult.RETRYING:
            delay = backoff(attempt, hint)
            if attempt >= RETRY_MAX_ATTEMPTS or time.monotonic() - started + delay > RETRY_WINDOW_SECONDS:
                log.warning("FCM 재시도 그만둠(%d번 시도)", attempt)
                result = PushResult.FAILED
                break
            await self._sleep(delay)
            self.stats["retry"] += 1
            result, hint = await self._attempt(body)
            attempt += 1
        self._finish(result, attempt - 1)
        if on_result is not None:
            try:
                done = on_result(result)
                if asyncio.iscoroutine(done):
                    await done
            except Exception:
                log.exception("FCM 재시도 결과 처리 실패")

    def _finish(self, result: PushResult, retries: int) -> PushResult:
        self.stats[str(result)] += 1
        if retries:
            log.info("FCM 재시도 %d번 → %s", retries, result)
        return result

    async def drain(self) -> None:
        """뒤에서 도는 재시도가 끝날 때까지 기다린다(테스트용)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)
        await self._client.aclose()
