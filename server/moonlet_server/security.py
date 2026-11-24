from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import jwt
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

JWT_ALGORITHM = "HS256"


class InvalidToken(Exception):
    pass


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


@dataclass(frozen=True)
class GoogleIdentity:
    email: str
    name: str | None
    picture: str | None


class GoogleVerifier(Protocol):
    def verify(self, token: str) -> GoogleIdentity: ...


class GoogleIdTokenVerifier:
    """Google ID 토큰의 서명·만료·발급자·aud를 검증한다."""

    def __init__(self, client_ids: list[str]):
        self._client_ids = client_ids
        self._request = google_requests.Request()

    def verify(self, token: str) -> GoogleIdentity:
        if not self._client_ids:
            raise InvalidToken("MOONLET_GOOGLE_CLIENT_IDS가 설정되지 않았습니다")
        try:
            claims = google_id_token.verify_oauth2_token(token, self._request, audience=self._client_ids)
        except ValueError as e:
            raise InvalidToken(str(e)) from e
        if not claims.get("email_verified"):
            raise InvalidToken("이메일이 인증되지 않은 Google 계정입니다")
        return GoogleIdentity(
            email=claims["email"].lower(),
            name=claims.get("name"),
            picture=claims.get("picture"),
        )
