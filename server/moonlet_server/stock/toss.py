"""토스증권 공식 Open API에 보내는 자리 — 토큰 발급과 GET 조회만 있다(주문·취소를 보내는 함수는 없다).

`toss-invest`의 toss.py에서 조회만 옮겼다. 바꾼 것: 토큰을 밖(tokens.py)에서 받는다, 실행 환경의 프록시·netrc를 읽지 않는다,
리다이렉트를 따라가지 않는다, 자동으로 다시 보내지 않는다, 오류는 코드만 담은 StockError로 바꾼다.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from .errors import MSG_UNAVAILABLE, StockError, toss_code, toss_error

log = logging.getLogger(__name__)

BASE_URL = "https://openapi.tossinvest.com"
TIMEOUT_SECONDS = 15.0
_TOKEN_PATH = "/oauth2/token"
_TOKEN_TTL_SECONDS = 3600.0  # 응답에 유효 시간이 없을 때만
_HEADER_VALUE = re.compile(r"[\x21-\x7e]+")


class TossApi:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS, trust_env=False,
                                    follow_redirects=False, transport=transport)

    def close(self) -> None:
        self._client.close()

    def issue_token(self, client_id: str, client_secret: str) -> tuple[str, float]:
        """(토큰, 유효 초). 새로 받으면 그 키의 앞 토큰이 바로 끊긴다."""
        body = self._send("POST", _TOKEN_PATH, data={
            "grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret})
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not _HEADER_VALUE.fullmatch(token):
            raise StockError("bad_response", MSG_UNAVAILABLE)
        ttl = body.get("expires_in")
        ok = isinstance(ttl, (int, float)) and not isinstance(ttl, bool) and ttl > 0
        return token, float(ttl) if ok else _TOKEN_TTL_SECONDS

    def get(self, path: str, token: str, params: dict[str, Any] | None = None, account_seq: int | None = None) -> Any:
        """조회 하나. 응답의 result를 돌린다(봉투가 없으면 본문 그대로)."""
        headers = {"Authorization": f"Bearer {token}"}
        if account_seq is not None:
            headers["X-Tossinvest-Account"] = str(account_seq)
        body = self._send("GET", path, params={k: v for k, v in (params or {}).items() if v is not None}, headers=headers)
        return body["result"] if isinstance(body, dict) and "result" in body else body

    def _send(self, method: str, path: str, **kw: Any) -> Any:
        # httpx의 예외 글에는 주소(종목)·헤더 값이 들어갈 수 있어 코드만 남기고 끊는다(from None)
        try:
            r = self._client.request(method, path, **kw)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            log.warning("stock %s: 연결 실패 %s", path, type(e).__name__)
            raise StockError("network", MSG_UNAVAILABLE) from None
        try:
            body = r.json()
        except ValueError:
            body = None
        if not r.is_success:
            code = toss_code(body)
            log.warning("stock %s: HTTP %s code=%s", path, r.status_code, code)
            raise toss_error(r.status_code, code)
        if body is None:
            log.warning("stock %s: HTTP %s JSON 아님", path, r.status_code)
            raise StockError("bad_response", MSG_UNAVAILABLE, r.status_code)
        return body


def as_dict(v: Any) -> dict[str, Any]:
    return dict(v) if isinstance(v, dict) else {}


def as_list(v: Any) -> list[dict[str, Any]]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
