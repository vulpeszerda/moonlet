"""증권 키 잠그기(AR-56 1절, UP-310 A) — AES-256-GCM. 푸는 열쇠는 DB 밖(비밀 저장소 MOONLET_STOCK_KEY)에 있다.

인증 자료(AAD)에 사람 번호와 ver를 넣어, 암호문을 남의 행이나 옛 ver로 옮기면 풀리지 않는다.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import secrets
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import MSG_NO_KEK, MSG_REREGISTER, StockError


@dataclass(frozen=True)
class Kek:
    key: bytes = field(repr=False)

    @property
    def id(self) -> str:
        return hashlib.sha256(b"moonlet-stock-kek:" + self.key).hexdigest()[:12]


def load_kek(value: str) -> Kek:
    """설정 값(urlsafe base64 32바이트) → 열쇠. 없거나 꼴이 틀리면 거절한다 — 다른 값으로 대신하지 않는다."""
    try:
        key = base64.b64decode(value.encode("ascii"), altchars=b"-_", validate=True)
    except (UnicodeEncodeError, binascii.Error):
        key = b""
    if len(key) != 32:
        raise StockError("no_kek", MSG_NO_KEK)
    return Kek(key)


def _aad(user_id: int, ver: int) -> bytes:
    return f"stock:{user_id}:{ver}".encode()


def seal(kek: Kek, user_id: int, ver: int, client_id: str, client_secret: str) -> tuple[bytes, bytes]:
    nonce = secrets.token_bytes(12)
    plain = json.dumps({"id": client_id, "secret": client_secret}).encode()
    return nonce, AESGCM(kek.key).encrypt(nonce, plain, _aad(user_id, ver))


def unseal(kek: Kek, user_id: int, ver: int, kek_id: str, nonce: bytes, ct: bytes) -> tuple[str, str]:
    if kek_id != kek.id:
        raise StockError("kek_changed", MSG_REREGISTER)
    try:
        body = json.loads(AESGCM(kek.key).decrypt(nonce, ct, _aad(user_id, ver)))
        return body["id"], body["secret"]
    except (InvalidTag, ValueError, KeyError, TypeError):
        raise StockError("unseal", MSG_REREGISTER) from None
