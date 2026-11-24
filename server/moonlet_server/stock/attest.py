"""Android 칩 증명 검사(AR-57 5절, 집주인 결정 UP-317 A) — "이 열쇠는 진짜 휴대폰 칩 안에 있고 서명마다 강한 생체 인증을 요구한다".

휴대폰이 준 인증서 사슬만 본다(네트워크 없음). 만료일로 거르지 않는다: 공장에서 넣은 사슬은 만료된 것이 있고 바꿀 수 없다.
사슬·인증서 글은 예외·로그에 담지 않는다 — AttestError에는 어느 칸이 안 맞았는지 이름만 있다.
"""

from __future__ import annotations

import base64
import binascii
import hmac
from dataclasses import dataclass, field

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

PACKAGE = "com.stellaforge.moonlet"
# 배포 앱 서명 인증서의 SHA-256(공개 값, `apksigner verify --print-certs` 0.1.115). 알파·디버그 앱은 다르다
APP_CERT = bytes.fromhex("1b340a68322386bac4e9435e5116d6e9522e169b4e551e1fdfa80e5bf9a5dd7e")

_OID = "1.3.6.1.4.1.11129.2.1.17"
MAX_CERTS, MAX_CERT_BYTES = 10, 8192
_LEVELS = {1: "TEE", 2: "StrongBox"}  # 0은 소프트웨어

# Google 하드웨어 증명 루트(https://android.googleapis.com/attestation/root, 2026-11-25에 developer.android.com의
# security-key-attestation 문서 목록과 맞댐). 옛 RSA 루트 네 장은 공개 열쇠가 같아 하나면 된다 — 견주는 것은 공개 열쇠다.
_ROOT_PEMS = (
    """-----BEGIN PUBLIC KEY-----
MIICIjANBgkqhkiG9w0BAQEFAAOCAg8AMIICCgKCAgEAr7bHgiuxpwHsK7Qui8xU
FmOr75gvMsd/dTEDDJdSSxtf6An7xyqpRR90PL2abxM1dEqlXnf2tqw1Ne4Xwl5j
lRfdnJLmN0pTy/4lj4/7tv0Sk3iiKkypnEUtR6WfMgH0QZfKHM1+di+y9TFRtv6y
//0rb+T+W8a9nsNL/ggjnar86461qO0rOs2cXjp3kOG1FEJ5MVmFmBGtnrKpa73X
pXyTqRxB/M0n1n/W9nGqC4FSYa04T6N5RIZGBN2z2MT5IKGbFlbC8UrW0DxW7AYI
mQQcHtGl/m00QLVWutHQoVJYnFPlXTcHYvASLu+RhhsbDmxMgJJ0mcDpvsC4PjvB
+TxywElgS70vE0XmLD+OJtvsBslHZvPBKCOdT0MS+tgSOIfga+z1Z1g7+DVagf7q
uvmag8jfPioyKvxnK/EgsTUVi2ghzq8wm27ud/mIM7AY2qEORR8Go3TVB4HzWQgp
Zrt3i5MIlCaY504LzSRiigHCzAPlHws+W0rB5N+er5/2pJKnfBSDiCiFAVtCLOZ7
gLiMm0jhO2B6tUXHI/+MRPjy02i59lINMRRev56GKtcd9qO/0kUJWdZTdA2XoS82
ixPvZtXQpUpuL12ab+9EaDK8Z4RHJYYfCT3Q5vNAXaiWQ+8PTWm2QgBR/bkwSWc+
NpUFgNPN9PvQi8WEg5UmAGMCAwEAAQ==
-----END PUBLIC KEY-----""",
    """-----BEGIN PUBLIC KEY-----
MHYwEAYHKoZIzj0CAQYFK4EEACIDYgAEI9ojcU7fPlsFCjxy6IRqzgeOoK0b+YsV
9FPQywiyw8EQRTkJ9u3qwfnI4DGoSLlBqClTXJfgfCcZvs60FikNMHnu4fkRzObf
gDkU2KNXezT9/RQ+XvNslxPHrHCowhGr
-----END PUBLIC KEY-----""",
)


def _spki(key) -> bytes:
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


ROOTS = frozenset(_spki(serialization.load_pem_public_key(p.encode())) for p in _ROOT_PEMS)


class AttestError(Exception):
    """field: 안 맞은 칸 이름(고정된 글자). 값은 담지 않는다."""

    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


@dataclass(frozen=True)
class Attested:
    level: str  # TEE | StrongBox
    public_key: bytes = field(repr=False)  # DER


# ---- 작은 DER 읽기(쓰는 꼬리표만) ----

_UNIVERSAL, _CONTEXT = 0x00, 0x80
_BOOL, _INT, _OCTETS, _ENUM, _SEQ, _SET = 1, 2, 4, 10, 16, 17


def _items(buf: bytes) -> list[tuple[int, int, bytes]]:
    """이어 붙은 DER 값들 → [(종류, 꼬리표 번호, 내용)]. 길이가 넘치거나 남으면 AttestError."""
    out, pos, end = [], 0, len(buf)
    try:
        while pos < end:
            first = buf[pos]
            pos += 1
            number = first & 0x1F
            if number == 0x1F:  # 긴 꼬리표(704 등)
                number = 0
                for _ in range(4):
                    b = buf[pos]
                    pos += 1
                    number = number << 7 | b & 0x7F
                    if not b & 0x80:
                        break
                else:
                    raise AttestError("der")
            size = buf[pos]
            pos += 1
            if size & 0x80:
                count = size & 0x7F
                if not 1 <= count <= 3 or pos + count > end:
                    raise AttestError("der")
                size = int.from_bytes(buf[pos:pos + count], "big")
                pos += count
            if pos + size > end:
                raise AttestError("der")
            out.append((first & 0xC0, number, buf[pos:pos + size]))
            pos += size
    except IndexError:
        raise AttestError("der") from None
    return out


def _one(buf: bytes, tag: int) -> bytes:
    """값이 정확히 하나이고 그 꼬리표일 때의 내용."""
    items = _items(buf)
    if len(items) != 1 or items[0][:2] != (_UNIVERSAL, tag):
        raise AttestError("der")
    return items[0][2]


def _want(item: tuple[int, int, bytes], tag: int) -> bytes:
    if item[:2] != (_UNIVERSAL, tag):
        raise AttestError("der")
    return item[2]


def _num(content: bytes) -> int:
    if not 1 <= len(content) <= 9:
        raise AttestError("der")
    return int.from_bytes(content, "big", signed=True)


class _Auth:
    """AuthorizationList: 꼬리표 번호 → 안의 값(DER)."""

    def __init__(self, content: bytes):
        self._by: dict[int, bytes] = {}
        for cls, number, value in _items(content):
            if cls != _CONTEXT or number in self._by:
                raise AttestError("der")
            self._by[number] = value

    def __contains__(self, number: int) -> bool:
        return number in self._by

    def raw(self, number: int, name: str, tag: int) -> bytes:
        if number not in self._by:
            raise AttestError(name)
        return _one(self._by[number], tag)

    def number(self, number: int, name: str) -> int:
        return _num(self.raw(number, name, _INT))

    def numbers(self, number: int, name: str) -> list[int]:
        return [_num(_want(i, _INT)) for i in _items(self.raw(number, name, _SET))]


# ---- 검사 ----


def verify(chain: list[str], challenge: bytes, roots: frozenset[bytes] = ROOTS) -> Attested:
    """사슬(DER base64, 첫 칸이 이 열쇠)을 검사하고 공개 열쇠를 돌려준다. 하나라도 안 맞으면 AttestError."""
    certs = _load(chain)
    for cert, issuer in zip(certs, certs[1:]):
        try:
            cert.verify_directly_issued_by(issuer)
        except Exception:
            raise AttestError("chain") from None
    if _spki_of(certs[-1]) not in roots:
        raise AttestError("root")
    level = _check_description(_extension(certs), challenge)
    key = certs[0].public_key()
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise AttestError("public_key")
    return Attested(level, _spki(key))


def _load(chain: list[str]) -> list[x509.Certificate]:
    if not isinstance(chain, list) or not 2 <= len(chain) <= MAX_CERTS:
        raise AttestError("chain_size")
    out = []
    for text in chain:
        if not isinstance(text, str) or len(text) > MAX_CERT_BYTES * 4 // 3 + 4:
            raise AttestError("chain_size")
        try:
            out.append(x509.load_der_x509_certificate(base64.b64decode(text, validate=True)))
        except (ValueError, binascii.Error):
            raise AttestError("certificate") from None
    return out


def _spki_of(cert: x509.Certificate) -> bytes:
    try:
        return _spki(cert.public_key())
    except Exception:  # 모르는 알고리즘
        raise AttestError("root") from None


def _extension(certs: list[x509.Certificate]) -> bytes:
    """증명 확장은 첫 인증서에만 있어야 한다 — 증명된 열쇠로 가짜 인증서를 덧붙이는 길을 막는다."""
    found = []
    for cert in certs:
        try:
            found.append([e.value.value for e in cert.extensions if e.oid.dotted_string == _OID])
        except Exception:  # 같은 확장이 두 번이거나 깨진 확장
            raise AttestError("extension") from None
    if len(found[0]) != 1 or any(found[1:]):
        raise AttestError("extension")
    return found[0][0]


def _check_description(der: bytes, challenge: bytes) -> str:
    parts = _items(_one(der, _SEQ))
    if len(parts) != 8:
        raise AttestError("der")
    levels = {_num(_want(parts[1], _ENUM)), _num(_want(parts[3], _ENUM))}
    if not levels <= set(_LEVELS):
        raise AttestError("level")
    if not hmac.compare_digest(_want(parts[4], _OCTETS), challenge):
        raise AttestError("challenge")
    soft, hard = _Auth(_want(parts[6], _SEQ)), _Auth(_want(parts[7], _SEQ))
    for name, ok in (("purpose", lambda: hard.numbers(1, "purpose") == [2]),  # SIGN만
                     ("algorithm", lambda: hard.number(2, "algorithm") == 3),  # EC
                     ("digest", lambda: hard.numbers(5, "digest") == [4]),  # SHA-256
                     ("ec_curve", lambda: hard.number(10, "ec_curve") == 1),  # P-256
                     ("no_auth_required", lambda: 503 not in hard and 503 not in soft),
                     ("user_auth_type", lambda: hard.number(504, "user_auth_type") == 2),  # 생체만. 1(잠금 번호)이 섞이면 3
                     ("auth_timeout", lambda: 505 not in hard and 505 not in soft),  # 없음 = 서명마다
                     ("origin", lambda: hard.number(702, "origin") == 0)):  # 기기 안에서 만듦
        if not ok():
            raise AttestError(name)
    _check_boot(hard.raw(704, "root_of_trust", _SEQ))
    _check_app(soft.raw(709, "application", _OCTETS))
    return _LEVELS[min(levels)]


def _check_boot(content: bytes) -> None:
    parts = _items(content)
    if len(parts) not in (3, 4):
        raise AttestError("root_of_trust")
    locked = _want(parts[1], _BOOL)
    if len(locked) != 1 or locked == b"\0":
        raise AttestError("device_locked")
    if _num(_want(parts[2], _ENUM)) != 0:  # 0 = 정품 부팅
        raise AttestError("verified_boot")


def _check_app(der: bytes) -> None:
    parts = _items(_one(der, _SEQ))
    if len(parts) != 2:
        raise AttestError("application")
    packages = [_items(_want(p, _SEQ)) for p in _items(_want(parts[0], _SET))]
    names = [_want(p[0], _OCTETS) if len(p) == 2 else b"" for p in packages]
    if names != [PACKAGE.encode()]:
        raise AttestError("package")
    if [_want(d, _OCTETS) for d in _items(_want(parts[1], _SET))] != [APP_CERT]:
        raise AttestError("app_certificate")
