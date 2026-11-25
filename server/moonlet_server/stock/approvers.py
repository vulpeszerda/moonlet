"""주문용 휴대폰의 등록·시험·해제와 지문 서명 검사기(AR-57 4·6·7절, 집주인 결정 UP-311 C · UP-317 A).

Google 토큰·서명·인증서·공개 열쇠는 로그·예외 글에 남기지 않는다. 로그에는 단계 이름과 참·거짓만 있다.
검사를 끄는 설정은 없다 — 시험은 생성자에 attest를 넣어서만 한다.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import load_der_public_key
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import Database
from ..models import User, UserStatus
from . import attest, errors
from .approval import ApprovalError, Origin, approval_text, order_digest, order_purpose, signed_message
from .crypto import load_kek
from .errors import APPROVAL_MESSAGES, StockError
from .models import StockApprover, StockOrder

log = logging.getLogger(__name__)

ONCE_MS = 300_000  # 1회용 값(등록·시험)을 들고 있는 시간
GOOGLE_AGE_S = 600
LABEL_MAX = 40
# 앱이 보낼 수 있는 이유(stock_key의 error, 앱 AndroidApprovalKey)
APP_ERRORS = frozenset({"none_enrolled", "no_hardware", "os_old", "locked", "changed", "missing", "google", "unavailable"})
KEY_LOST = frozenset({"changed", "missing"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")


@dataclass(frozen=True)
class Phone:
    """등록된 휴대폰 하나. 열쇠 값은 없다. here는 지금 누른 기기인가."""

    id: int
    label: str
    created_ms: int
    used_ms: int | None
    here: bool


@dataclass(frozen=True)
class Once:
    """한 번만 쓰는 값. 서버 메모리에만 있다(서버는 단일 워커) — 재시작되면 다시 누르면 된다."""

    nonce: str = field(repr=False)
    device_id: str
    expires_ms: int
    key_id: int | None = None  # 시험이면 서명할 열쇠


def forget_device(session: Session, user_id: int, device_id: str) -> None:
    """이 사람의 이 기기 등록을 지운다(로그아웃·열쇠 무효). 같은 기기의 다른 사람 등록은 그대로다. 커밋은 부르는 쪽."""
    session.execute(delete(StockApprover).where(StockApprover.user_id == user_id, StockApprover.device_id == device_id))


def forget_user(session: Session, user_id: int) -> None:
    """이 사람의 등록을 모두 지운다(모든 기기 로그아웃). 커밋은 부르는 쪽."""
    session.execute(delete(StockApprover).where(StockApprover.user_id == user_id))


class KeyApprover:
    """서명 검사기(approval.Approver). 이 사람·이 기기의 등록 행이고 mac이 맞을 때만 그 공개 열쇠로 서명을 본다. 네트워크 없음."""

    def __init__(self, settings: Settings, now_ms: Callable[[], int]):
        self._settings = settings
        self._now = now_ms

    def check(self, session: Session, order: StockOrder, proof: dict[str, Any], origin: Origin) -> int:
        if origin.platform != "android":
            raise ApprovalError("platform")
        if not origin.device_id or origin.user_id != order.user_id:
            raise ApprovalError("origin")
        if origin.rc_on:
            raise ApprovalError("remote_control")
        row = self.row(session, order.user_id, origin.device_id)
        message = signed_message(order_purpose(order), order.user_id, row.id, str(order.id), order_digest(order), order.expires_ms,
                                 approval_text(order))
        self.verify(row, proof, message)
        row.used_ms = self._now()
        return row.id

    def row(self, session: Session, user_id: int, device_id: str) -> StockApprover:
        row = session.scalar(select(StockApprover).where(StockApprover.user_id == user_id, StockApprover.device_id == device_id)
                             .execution_options(populate_existing=True))
        if row is None or not self.genuine(row):
            raise ApprovalError("not_enrolled")
        return row

    def genuine(self, row: StockApprover) -> bool:
        return hmac.compare_digest(row.mac, self.mac(row))

    def mac(self, row: StockApprover) -> bytes:
        """DB 밖의 열쇠로 묶은 값 — 열쇠가 바뀌거나 행을 고치면 안 맞는다. 마지막 사용(used_ms)만 빼고 모두 들어간다."""
        kek = load_kek(self._settings.stock_key)
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"stock-approver/v1").derive(kek.key)
        text = json.dumps([row.id, row.user_id, row.device_id, row.label, row.public_key.hex(), row.created_ms])
        return hmac.new(key, text.encode(), hashlib.sha256).digest()

    @staticmethod
    def verify(row: StockApprover, proof: Any, message: bytes) -> None:
        key_id = proof.get("key_id") if isinstance(proof, dict) else None
        if isinstance(key_id, bool) or key_id != row.id:
            raise ApprovalError("signature")
        verify_signature(row.public_key, proof.get("sig"), message)


def verify_signature(public_key: bytes, sig: Any, message: bytes) -> None:
    if not isinstance(sig, str) or len(sig) > 200:
        raise ApprovalError("signature")
    try:
        key = load_der_public_key(public_key)
        if not isinstance(key, ec.EllipticCurvePublicKey):
            raise ApprovalError("signature")
        key.verify(base64.b64decode(sig, validate=True), message, ec.ECDSA(hashes.SHA256()))
    except (ValueError, binascii.Error, InvalidSignature):
        raise ApprovalError("signature") from None


class Phones:
    """등록·시험·해제. 동기 함수라 부르는 쪽은 스레드에서 부른다."""

    def __init__(self, settings: Settings, db: Database, now_ms: Callable[[], int],
                 verify: Callable[[list[str], bytes], attest.Attested] = attest.verify):
        self._settings, self._db, self._now, self._attest = settings, db, now_ms, verify
        self.approver = KeyApprover(settings, now_ms)
        self._once: dict[tuple[int, str], Once] = {}  # (사람, 목적)마다 하나 — 새로 누르면 앞 값은 못 쓴다
        self._lock = threading.Lock()

    # ---- 1회용 값 ----

    def _issue(self, user_id: int, purpose: str, device_id: str, key_id: int | None = None) -> Once:
        once = Once(secrets.token_urlsafe(32), device_id, self._now() + ONCE_MS, key_id)
        with self._lock:
            self._once[(user_id, purpose)] = once
        return once

    def _take(self, user_id: int, purpose: str, device_id: str) -> Once:
        """꺼내면 지운다. 다른 기기에서 받은 값·지난 값이면 거절."""
        with self._lock:
            once = self._once.pop((user_id, purpose), None)
        if once is None or once.device_id != device_id or once.expires_ms <= self._now():
            raise ApprovalError("expired")
        return once

    def forget_once(self, user_id: int) -> None:
        with self._lock:
            for key in [k for k in self._once if k[0] == user_id]:
                del self._once[key]

    # ---- 등록 ----

    def enroll_begin(self, user_id: int, device_id: str) -> Once:
        if self._settings.dev_auth:  # 이메일만으로 로그인되는 서버에서는 Google 다시 로그인이 뜻이 없다
            raise ApprovalError("dev")
        load_kek(self._settings.stock_key)
        return self._issue(user_id, "enroll", device_id)

    def enroll_finish(self, user_id: int, device_id: str, ok: dict[str, Any], text: str,
                      google_claims: Callable[[str], dict[str, Any]]) -> Phone:
        """1회용 값 → Google → 칩 증명 → 시험 서명 → 저장. 하나라도 틀리면 저장하지 않는다."""
        if self._settings.dev_auth:
            raise ApprovalError("dev")
        once = self._take(user_id, "enroll", device_id)
        self._check_google(self._email(user_id), once.nonce, ok.get("google"), google_claims)
        try:
            attested = self._attest(ok.get("chain"), hashlib.sha256(once.nonce.encode()).digest())
        except attest.AttestError as e:
            log.warning("stock enroll refused step=attest field=%s", e.field)
            raise ApprovalError("device") from None
        try:
            verify_signature(attested.public_key, ok.get("sig"), signed_message("enroll", user_id, None, once.nonce, None, once.expires_ms, text))
        except ApprovalError:
            log.warning("stock enroll refused step=signature")
            raise
        label = _CONTROL.sub(" ", ok["label"]).strip()[:LABEL_MAX] if isinstance(ok.get("label"), str) else ""
        phone = self._store(user_id, device_id, label or "Android", attested.public_key)
        log.info("stock approver registered level=%s", attested.level)
        return phone

    def _check_google(self, email: str, nonce: str, token: Any, google_claims: Callable[[str], dict[str, Any]]) -> None:
        try:
            claims = google_claims(token) if isinstance(token, str) else {}
        except Exception as e:  # 예외 글에 토큰 조각이 섞일 수 있어 종류만
            log.warning("stock enroll refused step=google error=%s", type(e).__name__)
            raise ApprovalError("google") from None
        iat, azp, aud, now = claims.get("iat"), claims.get("azp"), claims.get("aud"), self._now() / 1000
        checks = {
            "email": claims.get("email_verified") is True and str(claims.get("email") or "").lower() == email.lower(),
            "nonce": isinstance(claims.get("nonce"), str) and hmac.compare_digest(claims["nonce"].encode(), nonce.encode()),
            "iat": isinstance(iat, (int, float)) and not isinstance(iat, bool) and now - GOOGLE_AGE_S <= iat <= now + 60,
            # Android만 받은 앱(azp)과 검증 대상(aud = 웹 클라이언트)이 다르다 — PC·웹에서 받은 토큰을 거른다
            "azp": isinstance(azp, str) and bool(azp) and isinstance(aud, str) and azp != aud,
        }
        log.info("stock enroll google %s", " ".join(f"{k}={v}" for k, v in checks.items()))
        if not all(checks.values()):  # 계정만 다르면 어느 계정을 골라야 하는지 알려 준다
            raise ApprovalError("google_account" if [k for k, v in checks.items() if not v] == ["email"] else "google")

    def _email(self, user_id: int) -> str:
        with self._db.open() as s:
            user = s.get(User, user_id)
        if user is None or user.status == UserStatus.DISABLED:
            raise StockError("user", errors.MSG_USER)
        return user.email

    def _store(self, user_id: int, device_id: str, label: str, public_key: bytes) -> Phone:
        with self._db.open() as s:
            forget_device(s, user_id, device_id)  # 같은 휴대폰을 다시 등록하면 새 번호로
            row = StockApprover(user_id=user_id, device_id=device_id, label=label, public_key=public_key, mac=b"", created_ms=self._now())
            s.add(row)
            try:
                s.flush()
                row.mac = self.approver.mac(row)  # 번호가 정해진 뒤
                s.commit()
            except IntegrityError:  # 그 사이 구성원이 지워졌거나 같은 휴대폰이 먼저 등록됨
                raise ApprovalError("unavailable") from None
            return Phone(row.id, row.label, row.created_ms, row.used_ms, True)

    # ---- 시험(주문 없이 서명만) ----

    def key_id(self, user_id: int, device_id: str) -> int:
        """이 기기에 등록된 내 열쇠 번호. 없으면 not_enrolled."""
        with self._db.open() as s:
            return self.approver.row(s, user_id, device_id).id

    def test_begin(self, user_id: int, device_id: str) -> Once:
        return self._issue(user_id, "test", device_id, self.key_id(user_id, device_id))

    def test_finish(self, user_id: int, device_id: str, proof: dict[str, Any], text: str) -> Phone:
        once = self._take(user_id, "test", device_id)
        with self._db.open() as s:
            row = self.approver.row(s, user_id, device_id)
            if row.id != once.key_id:  # 그 사이 다시 등록됨
                raise ApprovalError("expired")
            self.approver.verify(row, proof, signed_message("test", user_id, row.id, once.nonce, None, once.expires_ms, text))
            row.used_ms = self._now()
            s.commit()
            return Phone(row.id, row.label, row.created_ms, row.used_ms, True)

    # ---- 보기·해제 ----

    def phones(self, user_id: int, device_id: str | None = None) -> list[Phone]:
        """내 등록 휴대폰. mac이 안 맞는 행(쓸 수 없음)은 빼고 보인다."""
        with self._db.open() as s:
            rows = list(s.scalars(select(StockApprover).where(StockApprover.user_id == user_id).order_by(StockApprover.id)))
        return [Phone(r.id, r.label, r.created_ms, r.used_ms, r.device_id == device_id) for r in rows if self.approver.genuine(r)]

    def release(self, user_id: int, phone_id: int) -> bool:
        """해제에는 지문이 필요 없다 — 권한이 줄기만 한다. 돌려주는 것: 지운 것이 있었나."""
        with self._db.open() as s:
            gone = s.execute(delete(StockApprover).where(StockApprover.id == phone_id, StockApprover.user_id == user_id)).rowcount > 0
            s.commit()
        return gone

    def key_lost(self, user_id: int, device_id: str) -> None:
        """앱이 열쇠가 무효라고 알렸다 → 이 기기의 내 등록만 지운다. 거짓 알림이어도 주문을 열지 못한다."""
        with self._db.open() as s:
            forget_device(s, user_id, device_id)
            s.commit()


def app_error(code: Any) -> str:
    """앱이 준 이유 → 아는 코드. 모르는 글은 unavailable."""
    return code if isinstance(code, str) and code in APP_ERRORS and code in APPROVAL_MESSAGES else "unavailable"
