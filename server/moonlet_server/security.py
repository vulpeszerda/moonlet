import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import jwt
from google.auth import exceptions as google_exceptions
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

JWT_ALGORITHM = "HS256"


class InvalidToken(Exception):
    """토큰을 믿을 수 없음. reason은 Google 로그인 화면 문구를 고르는 갈래다(DV-2915).

    clock(시각 안 맞음) · config(서버 설정) · unreachable(Google 인증서 못 받음) · unverified_email · other
    """

    def __init__(self, message: str = "", reason: str = "other"):
        super().__init__(message)
        self.reason = reason


def _google_error_reason(message: str) -> str:
    """google-auth 예외 문구로 갈래를 고른다. 문구가 바뀌면 'other'로 떨어질 뿐이다."""
    if message.startswith(("Token used too early", "Token expired")):
        return "clock"
    if message.startswith("Token has wrong audience"):
        return "config"
    return "other"


def issue_session_token(user_id: int, secret: str, ttl_days: int) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(days=ttl_days)}
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def read_session_token(token: str, secret: str) -> int:
    return read_session_claims(token, secret).user_id


@dataclass(frozen=True)
class SessionClaims:
    user_id: int
    issued_at: float  # epoch 초 — 이 계정 행이 생기기 전에 나온 토큰은 받지 않는다(issue #817)
    expires_at: float  # epoch 초 — 웹소켓은 이 시각에 연결을 끊는다(issue #588)


def read_session_claims(token: str, secret: str) -> SessionClaims:
    try:
        payload = jwt.decode(token, secret, algorithms=[JWT_ALGORITHM])
        return SessionClaims(int(payload["sub"]), float(payload["iat"]), float(payload["exp"]))
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as e:
        raise InvalidToken(str(e)) from e


def token_fits_user(claims: SessionClaims, created_at: datetime) -> bool:
    """토큰이 지금 그 id를 가진 계정 것인가(issue #817).

    지운 구성원의 id가 새 구성원에게 다시 쓰였어도, 옛 사람의 토큰은 새 계정 행이 생기기 전에 나왔다.
    모든 세션 토큰에는 처음부터 iat가 있어 새 claim이 필요 없다 — 지금 로그인한 기기는 그대로 통한다.
    created_at은 SQLite에서 시간대 없이 UTC로 읽힌다. iat는 초 단위로 잘리므로 created_at도 초로 자른다.
    """
    at = created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
    return claims.issued_at >= int(at.timestamp())


class LoginRateLimiter:
    """IP별 로그인 시도 횟수 제한(issue #830) — 창(window_s) 안에 limit번까지. 가족 몇 명의 정상 로그인에는 걸리지 않을 만큼 느슨하게."""

    def __init__(self, limit: int = 30, window_s: float = 60.0, clock=time.monotonic):
        self._limit = limit
        self._window = window_s
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            # 오래된 IP를 지워 표가 끝없이 커지지 않게
            if len(self._hits) > 10_000:
                self._hits = {k: q for k, q in self._hits.items() if q and q[-1] > now - self._window}
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - self._window:
                q.popleft()
            if len(q) >= self._limit:
                return False
            q.append(now)
            return True


@dataclass(frozen=True)
class GoogleIdentity:
    email: str
    name: str | None
    picture: str | None


class GoogleVerifier(Protocol):
    def verify(self, token: str) -> GoogleIdentity: ...

    def claims(self, token: str) -> dict[str, Any]: ...


CERTS_DEFAULT_TTL = 3600.0  # Cache-Control max-age가 없을 때 Google 인증서를 다시 받는 간격(초)
_MAX_AGE = re.compile(r"max-age=(\d+)")
# JWT 모양: base64url 세 조각. Google ID 토큰은 1~2KB라 8KB면 넉넉하다(issue #830).
_JWT_SHAPE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
MAX_ID_TOKEN_LEN = 8192
# 서버 시계가 이만큼 어긋나도 막 발급된 토큰을 받는다(LEADER-1166 — 맥미니 시계 4초 늦어 "Token used too early" 401).
# 토큰 수명(1시간)에 비해 만료 뒤 더 받아 주는 시간이 10초뿐이라 위험이 작다.
CLOCK_SKEW_SECONDS = 10


class CachingCertsRequest:
    """google-auth의 Request를 감싸 GET 응답(Google 공개 인증서)을 캐시한다(issue #830).

    검증할 때마다 인증서를 HTTPS로 받으면, 로그인 안 한 요청만으로 워커가 바깥 요청에 묶인다.
    캐시 기간은 응답의 Cache-Control max-age를 따르고, 없으면 1시간. 200이 아닌 응답은 캐시하지 않는다.
    """

    def __init__(self, inner=None, clock=time.monotonic):
        self._inner = inner or google_requests.Request()
        self._clock = clock
        self._cache: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        if method != "GET" or body is not None:
            return self._inner(url, method=method, body=body, headers=headers, timeout=timeout, **kwargs)
        now = self._clock()
        with self._lock:
            hit = self._cache.get(url)
            if hit and hit[0] > now:
                return hit[1]
        response = self._inner(url, method=method, body=body, headers=headers, timeout=timeout, **kwargs)
        if getattr(response, "status", None) == 200:
            ttl = CERTS_DEFAULT_TTL
            headers = getattr(response, "headers", None) or {}
            cache_control = next((str(v) for k, v in headers.items() if k.lower() == "cache-control"), "")
            m = _MAX_AGE.search(cache_control.lower())
            if m:
                ttl = float(m.group(1))
            if ttl > 0:
                with self._lock:
                    self._cache[url] = (now + ttl, response)
        return response


class GoogleIdTokenVerifier:
    """Google ID 토큰의 서명·만료·발급자·aud를 검증한다."""

    def __init__(self, client_ids: list[str], request=None):
        self._client_ids = client_ids
        self._request = request or CachingCertsRequest()

    def claims(self, token: str) -> dict[str, Any]:
        """서명·만료·발급자·aud가 맞는 토큰의 값 전체. 틀리면 InvalidToken."""
        if not self._client_ids:
            raise InvalidToken("MOONLET_GOOGLE_CLIENT_IDS가 설정되지 않았습니다", reason="config")
        # JWT 모양이 아니면 인증서를 받으러 가기 전에 거절한다(issue #830).
        if len(token) > MAX_ID_TOKEN_LEN or not _JWT_SHAPE.fullmatch(token):
            raise InvalidToken("JWT 모양이 아닙니다")
        try:
            return dict(
                google_id_token.verify_oauth2_token(
                    token, self._request, audience=self._client_ids, clock_skew_in_seconds=CLOCK_SKEW_SECONDS
                )
            )
        except google_exceptions.TransportError as e:
            # 인증서를 받지 못함 — 토큰 탓이 아니다(DV-2915, 전에는 500).
            raise InvalidToken(str(e), reason="unreachable") from e
        except (ValueError, google_exceptions.GoogleAuthError) as e:
            # 발급자 오류는 ValueError가 아닌 GoogleAuthError다(전에는 500).
            raise InvalidToken(str(e), reason=_google_error_reason(str(e))) from e

    def verify(self, token: str) -> GoogleIdentity:
        claims = self.claims(token)
        if not claims.get("email_verified"):
            raise InvalidToken("이메일이 인증되지 않은 Google 계정입니다", reason="unverified_email")
        return GoogleIdentity(
            email=claims["email"].lower(),
            name=claims.get("name"),
            picture=claims.get("picture"),
        )
