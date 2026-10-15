"""FCM(HTTP v1) 푸시 발송."""

import asyncio
import json
import logging
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account

log = logging.getLogger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


class PushResult(StrEnum):
    SENT = "sent"
    INVALID_TOKEN = "invalid_token"  # 앱 삭제·토큰 만료 → 기기에서 토큰을 지운다
    FAILED = "failed"
    DISABLED = "disabled"  # FCM 미설정


class PushSender(Protocol):
    async def send(self, token: str, data: dict[str, str]) -> PushResult: ...


class NullPushSender:
    async def send(self, token: str, data: dict[str, str]) -> PushResult:
        return PushResult.DISABLED


class FcmPushSender:
    """data-only 메시지로 보낸다. 표시는 앱이 중복 제거 후 직접 한다."""

    def __init__(self, credentials_file: str | Path):
        info = json.loads(Path(credentials_file).read_text())
        self._project_id = info["project_id"]
        self._credentials = service_account.Credentials.from_service_account_info(info, scopes=[FCM_SCOPE])
        self._lock = asyncio.Lock()
        self._client = httpx.AsyncClient(timeout=10)

    async def _access_token(self) -> str:
        async with self._lock:
            if not self._credentials.valid:
                await asyncio.to_thread(self._credentials.refresh, GoogleAuthRequest())
            return self._credentials.token

    async def send(self, token: str, data: dict[str, str]) -> PushResult:
        body = {
            "message": {
                "token": token,
                "data": data,
                "android": {"priority": "high"},
                "apns": {"headers": {"apns-priority": "10"}, "payload": {"aps": {"content-available": 1}}},
            }
        }
        try:
            response = await self._client.post(
                f"https://fcm.googleapis.com/v1/projects/{self._project_id}/messages:send",
                headers={"Authorization": f"Bearer {await self._access_token()}"},
                json=body,
            )
        except httpx.HTTPError as e:
            log.warning("FCM 요청 실패: %s", e)
            return PushResult.FAILED
        if response.is_success:
            return PushResult.SENT
        if response.status_code == 404 or "UNREGISTERED" in response.text or "INVALID_ARGUMENT" in response.text:
            return PushResult.INVALID_TOKEN
        log.warning("FCM 오류 %s: %s", response.status_code, response.text[:300])
        return PushResult.FAILED

    async def aclose(self) -> None:
        await self._client.aclose()
