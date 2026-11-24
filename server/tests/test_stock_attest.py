"""Android 칩 증명 검사(AR-57 5절·15절 "증명"). 시험용 루트로 만든 사슬과 공개된 실제 휴대폰 사슬.

공개 사슬(attestation/*.pem)과 루트 목록(google-roots.json)은 Google의 공개 예시다:
github.com/android/keyattestation testdata(Apache-2.0) · https://android.googleapis.com/attestation/root
"""

import base64
import json
import re
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding

from moonlet_server.stock import attest
from moonlet_server.stock.attest import APP_CERT, PACKAGE, AttestError

DATA = Path(__file__).parent / "attestation"
CHALLENGE = b"c" * 32
OID = x509.ObjectIdentifier("1.3.6.1.4.1.11129.2.1.17")


# ---- 시험용 사슬 만들기 ----


def tlv(tag: bytes, content: bytes) -> bytes:
    n = len(content)
    size = bytes([n]) if n < 128 else (bytes([0x81, n]) if n < 256 else b"\x82" + n.to_bytes(2, "big"))
    return tag + size + content


def seq(*parts):
    return tlv(b"\x30", b"".join(parts))


def set_(*parts):
    return tlv(b"\x31", b"".join(parts))


def num(n, tag=b"\x02"):
    return tlv(tag, n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big"))


def enum(n):
    return num(n, b"\x0a")


def octets(b):
    return tlv(b"\x04", b)


def tagged(number, inner):
    if number < 31:
        return tlv(bytes([0xA0 | number]), inner)
    return tlv(bytes([0xBF, 0x80 | number >> 7, number & 0x7F] if number > 127 else [0xBF, number]), inner)


NULL = b"\x05\x00"
BOOT = {"locked": True, "state": 0}


def boot(locked=True, state=0):
    return seq(octets(b"k" * 32), tlv(b"\x01", b"\xff" if locked else b"\0"), enum(state), octets(b"h" * 32))


def app_id(packages=(PACKAGE,), certs=(APP_CERT,)):
    return octets(seq(set_(*(seq(octets(p.encode()), num(117)) for p in packages)), set_(*(octets(c) for c in certs))))


HARD = {1: set_(num(2)), 2: num(3), 3: num(256), 5: set_(num(4)), 10: num(1), 504: num(2), 702: num(0), 704: boot(), 705: num(160000)}
SOFT = {701: num(1_790_000_000_000), 709: app_id()}


def auth(items):
    return seq(*(tagged(k, v) for k, v in sorted(items.items()) if v is not None))


def description(levels=(1, 1), challenge=CHALLENGE, hard=None, soft=None):
    return seq(num(300), enum(levels[0]), num(300), enum(levels[1]), octets(challenge), octets(b""), auth(SOFT | (soft or {})), auth(HARD | (hard or {})))


class Maker:
    """시험용 루트 하나와 그 아래 중간 인증서."""

    def __init__(self):
        self.root_key = ec.generate_private_key(ec.SECP384R1())
        self.mid_key = ec.generate_private_key(ec.SECP256R1())
        self.root = self.cert("root", self.root_key.public_key(), "root", self.root_key)
        self.mid = self.cert("mid", self.mid_key.public_key(), "root", self.root_key)
        self.roots = frozenset({attest._spki(self.root_key.public_key())})

    @staticmethod
    def cert(name, public, issuer, signer, der=None, days=(-1, 3650), extra=()):
        now = datetime.now(UTC)
        b = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]))
             .issuer_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, issuer)])).public_key(public)
             .serial_number(x509.random_serial_number()).not_valid_before(now + timedelta(days=days[0])).not_valid_after(now + timedelta(days=days[1])))
        if der is not None:
            b = b.add_extension(x509.UnrecognizedExtension(OID, der), critical=False)
        return b.sign(signer, hashes.SHA256())

    def chain(self, public, der=None, days=(-1, 3650)):
        der = description() if der is None else der
        return b64([self.cert("leaf", public, "mid", self.mid_key, der, days), self.mid, self.root])

    @property
    def verify(self):
        return partial(attest.verify, roots=self.roots)


def b64(certs):
    return [base64.b64encode(c.public_bytes(Encoding.DER)).decode() for c in certs]


@pytest.fixture(scope="module")
def maker():
    return Maker()


@pytest.fixture(scope="module")
def key():
    return ec.generate_private_key(ec.SECP256R1())


def refused(maker, chain, challenge=CHALLENGE, roots=None):
    with pytest.raises(AttestError) as e:
        attest.verify(chain, challenge, roots=roots or maker.roots)
    return e.value.field


# ---- 통과 ----


@pytest.mark.parametrize(("levels", "name"), [((1, 1), "TEE"), ((2, 2), "StrongBox"), ((1, 2), "TEE")])
def test_good_chain_passes(maker, key, levels, name):
    out = maker.verify(maker.chain(key.public_key(), description(levels)), CHALLENGE)
    assert out.level == name and out.public_key == attest._spki(key.public_key())
    assert "public_key" not in repr(out)


def test_expired_chain_passes(maker, key):
    """공장에서 넣은 옛 사슬은 만료된 것이 있다 — 만료일로 거르지 않는다."""
    old = Maker()
    old.mid = old.cert("mid", old.mid_key.public_key(), "root", old.root_key, days=(-4000, -10))
    assert old.verify(old.chain(key.public_key(), days=(-3000, -5)), CHALLENGE).level == "TEE"


# ---- 거절 ----


@pytest.mark.parametrize(("change", "field"), [
    ({"levels": (0, 0)}, "level"), ({"levels": (0, 1)}, "level"), ({"levels": (1, 0)}, "level"), ({"levels": (3, 1)}, "level"),
    ({"challenge": b"d" * 32}, "challenge"), ({"challenge": b""}, "challenge"),
    ({"hard": {1: set_(num(2), num(3))}}, "purpose"), ({"hard": {1: set_(num(3))}}, "purpose"), ({"hard": {1: None}}, "purpose"),
    ({"hard": {2: num(1)}}, "algorithm"), ({"hard": {5: set_(num(4), num(6))}}, "digest"), ({"hard": {5: None}}, "digest"),
    ({"hard": {10: num(2)}}, "ec_curve"), ({"hard": {10: None}}, "ec_curve"),
    ({"hard": {503: NULL}}, "no_auth_required"), ({"soft": {503: NULL}}, "no_auth_required"),
    ({"hard": {504: num(3)}}, "user_auth_type"), ({"hard": {504: num(1)}}, "user_auth_type"), ({"hard": {504: num(0xFFFFFFFF)}}, "user_auth_type"),
    ({"hard": {504: None}}, "user_auth_type"), ({"hard": {504: None}, "soft": {504: num(2)}}, "user_auth_type"),
    ({"hard": {505: num(30)}}, "auth_timeout"), ({"soft": {505: num(30)}}, "auth_timeout"),
    ({"hard": {702: num(2)}}, "origin"), ({"hard": {702: None}}, "origin"),
    ({"hard": {704: boot(locked=False)}}, "device_locked"), ({"hard": {704: boot(state=2)}}, "verified_boot"), ({"hard": {704: boot(state=1)}}, "verified_boot"),
    ({"hard": {704: None}}, "root_of_trust"), ({"hard": {704: None}, "soft": {704: boot()}}, "root_of_trust"),
    ({"soft": {709: app_id(packages=(PACKAGE + ".alpha",))}}, "package"), ({"soft": {709: app_id(packages=(PACKAGE, "x.y"))}}, "package"),
    ({"soft": {709: app_id(packages=())}}, "package"), ({"soft": {709: None}}, "application"),
    ({"soft": {709: app_id(certs=(b"x" * 32,))}}, "app_certificate"), ({"soft": {709: app_id(certs=(APP_CERT, b"x" * 32))}}, "app_certificate"),
])
def test_wrong_value_is_refused(maker, key, change, field):
    assert refused(maker, maker.chain(key.public_key(), description(**change))) == field


def test_extension_must_be_in_the_first_certificate_only(maker, key):
    """증명된 열쇠로 가짜 인증서를 하나 더 붙이는 길."""
    real = maker.cert("leaf", key.public_key(), "mid", maker.mid_key, description())
    fake_key = ec.generate_private_key(ec.SECP256R1())
    forged = maker.cert("fake", fake_key.public_key(), "leaf", key, description())
    plain = maker.cert("fake", fake_key.public_key(), "leaf", key)
    none = maker.cert("leaf", key.public_key(), "mid", maker.mid_key)
    assert refused(maker, b64([forged, real, maker.mid, maker.root])) == "extension"
    assert refused(maker, b64([plain, real, maker.mid, maker.root])) == "extension"
    assert refused(maker, b64([none, maker.mid, maker.root])) == "extension"


def test_chain_must_reach_our_root(maker, key):
    other = Maker()
    good = maker.chain(key.public_key())
    assert refused(maker, other.chain(key.public_key())) == "root"
    assert refused(maker, good, roots=attest.ROOTS) == "root"  # 시험용 루트는 운영 목록에 없다
    assert refused(maker, good[:2]) == "root"  # 루트가 빠짐
    assert refused(maker, [good[0], good[2]]) == "chain"  # 중간이 빠짐
    assert refused(maker, [other.chain(key.public_key())[0], good[1], good[2]]) == "chain"  # 서명이 다른 열쇠
    assert refused(maker, [good[1], good[0], good[2]]) == "chain"


def test_public_key_must_be_p256(maker):
    assert refused(maker, maker.chain(ec.generate_private_key(ec.SECP384R1()).public_key())) == "public_key"


@pytest.mark.parametrize("chain", [None, "x", [], ["x"], [1, 2], [""] * 11, ["A" * 20_000] * 3, [None, None]])
def test_odd_chain_shapes(maker, chain):
    assert refused(maker, chain) == "chain_size"


def test_broken_certificate_and_der(maker, key):
    good = maker.chain(key.public_key())
    assert refused(maker, ["AAAA", *good[1:]]) == "certificate" and refused(maker, ["###", *good[1:]]) == "certificate"
    der = description()
    for broken in (b"", b"\x30", der[:-1], der + b"\0", b"\x30\x80" + der[2:], b"\x30\x84\xff\xff\xff\xff", b"\x1f" * 40, b"\x31" + der[1:],
                   seq(num(300), enum(1)), description(hard={504: num(2) + num(2)}), description(hard={504: octets(b"\x02")}),
                   description(hard={1: num(2)}), description(hard={702: tlv(b"\x02", b"")}), description(soft={709: octets(b"\x30\x05")})):
        assert refused(maker, maker.chain(key.public_key(), broken)) in ("der", "application", "user_auth_type"), broken[:8]
    # 같은 꼬리표가 두 번
    twice = seq(num(300), enum(1), num(300), enum(1), octets(CHALLENGE), octets(b""), auth(SOFT), seq(*(tagged(k, v) for k, v in HARD.items()), tagged(504, num(2))))
    assert refused(maker, maker.chain(key.public_key(), twice)) == "der"


def test_every_truncation_is_refused(maker, key):
    """어디서 잘려도 예외가 아니라 거절이다."""
    der = description()
    for n in range(len(der)):
        with pytest.raises(AttestError):
            attest._check_description(der[:n], CHALLENGE)


# ---- 공개된 실제 값 ----


def real(name):
    return b64(x509.load_pem_x509_certificates(re.sub(rb"(?m)^#.*$", b"", (DATA / f"{name}.pem").read_bytes())))


def test_roots_are_the_published_list():
    published = [x509.load_pem_x509_certificate(p.encode()) for p in json.loads((DATA / "google-roots.json").read_text())]
    assert attest.ROOTS == {attest._spki(c.public_key()) for c in published} and len(attest.ROOTS) == 2


# 값은 그 저장소의 .json과 같다: 수준 · 하드웨어 목록 · 처음 걸리는 칸
@pytest.mark.parametrize(("name", "levels", "challenge", "hard", "locked", "field"), [
    ("sony-tee-ec", (1, 1), "Pq/k1d0AkN5aQrQytCSBr1zimWNlayWExZpJLeFtAMk=", {1: [2], 2: 3, 5: [6], 10: 1, 702: 0}, True, "digest"),
    ("blueline-tee-ec", (1, 1), "Y2hhbGxlbmdl", {1: [2], 2: 3, 10: 1, 702: 0}, False, "digest"),
    ("blueline-sb-rsa-userauth", (2, 2), "Y2hhbGxlbmdl", {1: [2], 2: 1, 504: 3, 505: 2147483647, 702: 0}, False, "algorithm"),
    ("caiman-tee-ec-rkp", (1, 1), "ZDY4OGQ3NjMtNjExOC00Y2E2LTk0YjItZTZjZDllZDdlNGU0", {1: [2, 3], 2: 3, 5: [4], 10: 1, 702: 0}, True, "purpose"),
    ("tegu-tee-ec-2026root", (1, 1), "NjQxN2Y5MmMtZGFlZi00Y2MxLTg4MjgtNWJiMzkzMzhmZmQ1", {1: [2, 3], 2: 3, 5: [4], 10: 1, 702: 0}, True, "purpose"),
])
def test_real_phone_chains_are_read(name, levels, challenge, hard, locked, field):
    """사슬·루트·확장 읽기는 맞고, 우리 조건과 다른 첫 칸에서 거절된다."""
    chain, want = real(name), base64.b64decode(challenge)
    parts = attest._items(attest._one(attest._extension(attest._load(chain)), attest._SEQ))
    assert (attest._num(parts[1][2]), attest._num(parts[3][2]), parts[4][2]) == (*levels, want)
    a = attest._Auth(parts[7][2])
    for tag, value in hard.items():
        assert (a.numbers(tag, "x") if isinstance(value, list) else a.number(tag, "x")) == value, tag
    assert (503 in a) == ("userauth" not in name)
    flag = attest._items(a.raw(704, "x", attest._SEQ))[1][2]
    assert (flag != b"\0") == locked
    with pytest.raises(AttestError) as e:
        attest.verify(chain, want)  # 운영과 같은 루트
    assert e.value.field == field
    with pytest.raises(AttestError) as e:
        attest.verify(chain, b"other")
    assert e.value.field == "challenge"


def test_app_certificate_matches_the_documented_release_key():
    assert APP_CERT.hex().upper().startswith("1B340A") and APP_CERT.hex().upper().endswith("DD7E") and len(APP_CERT) == 32
    assert PACKAGE == "com.stellaforge.moonlet"
