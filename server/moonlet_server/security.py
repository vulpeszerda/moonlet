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
    try:
        payload = jwt.decode(token, secret, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise InvalidToken(str(e)) from e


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
