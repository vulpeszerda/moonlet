"""인증 전 자원 소모 줄이기(issue #830): Google 인증서 캐시 · JWT 모양 먼저 거르기 · 로그인 횟수 제한 · 고정 오류 문구."""

import datetime as dt
import json
import time

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.security import (
    CachingCertsRequest,
    GoogleIdTokenVerifier,
    InvalidToken,
    LoginRateLimiter,
)

AUD = "test-client.apps.googleusercontent.com"
KID = "k1"


def _key_and_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem_key, cert.public_bytes(serialization.Encoding.PEM).decode()


PEM_KEY, PEM_CERT = _key_and_cert()


class FakeResponse:
    def __init__(self, data: bytes, status: int = 200, headers: dict | None = None):
        self.data = data
        self.status = status
        self.headers = headers or {}


class FakeRequest:
    """google-auth Request 자리 — 인증서 요청 횟수를 센다."""

    def __init__(self, headers: dict | None = None, status: int = 200):
        self.calls = 0
        self._headers = headers if headers is not None else {"cache-control": "public, max-age=19000"}
        self._status = status

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        self.calls += 1
        return FakeResponse(json.dumps({KID: PEM_CERT}).encode(), self._status, self._headers)


def _id_token(email="owner@example.com", **extra) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": AUD,
        "sub": "123",
        "email": email,
        "email_verified": True,
        "name": "Owner",
        "iat": now,
        "exp": now + 600,
    } | extra
    return jwt.encode(claims, PEM_KEY, algorithm="RS256", headers={"kid": KID})


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_verify_twice_fetches_certs_once():
    inner = FakeRequest()
    verifier = GoogleIdTokenVerifier([AUD], CachingCertsRequest(inner))
    token = _id_token()
    assert verifier.verify(token).email == "owner@example.com"
    assert verifier.verify(token).email == "owner@example.com"
    assert inner.calls == 1


def test_claims_are_checked_the_same_way():
    """주문용 휴대폰 등록이 보는 값 전체(AR-57 4절) — 서명·aud가 틀린 토큰의 값은 돌려주지 않는다."""
    verifier = GoogleIdTokenVerifier([AUD], CachingCertsRequest(FakeRequest()))
    claims = verifier.claims(_id_token(nonce="n-1", azp="android-client"))
    assert (claims["nonce"], claims["azp"], claims["aud"], claims["email_verified"]) == ("n-1", "android-client", AUD, True)
    with pytest.raises(InvalidToken):
        verifier.claims(_id_token(aud="someone-else"))
    with pytest.raises(InvalidToken):
        verifier.claims("not-a-jwt")


def test_cache_follows_max_age_then_default_ttl():
    clock = Clock()
    inner = FakeRequest(headers={"Cache-Control": "public, max-age=10"})
    req = CachingCertsRequest(inner, clock=clock)
    req("https://certs")
    clock.now += 9
    req("https://certs")
    assert inner.calls == 1
    clock.now += 2
    req("https://certs")
    assert inner.calls == 2

    clock2 = Clock()
    inner2 = FakeRequest(headers={})
    req2 = CachingCertsRequest(inner2, clock=clock2)
    req2("https://certs")
    clock2.now += 3599
    req2("https://certs")
    assert inner2.calls == 1
    clock2.now += 2
    req2("https://certs")
    assert inner2.calls == 2


def test_failed_cert_response_is_not_cached():
    inner = FakeRequest(status=500)
    req = CachingCertsRequest(inner)
    req("https://certs")
    req("https://certs")
    assert inner.calls == 2


@pytest.mark.parametrize("token", ["forged", "a.b", "a.b.c.d", "a.b.c d", "x" * 9000 + ".a.b", ""])
def test_non_jwt_is_rejected_without_network(token):
    inner = FakeRequest()
    verifier = GoogleIdTokenVerifier([AUD], CachingCertsRequest(inner))
    with pytest.raises(InvalidToken):
        verifier.verify(token)
    assert inner.calls == 0


def test_wrong_signature_still_rejected():
    inner = FakeRequest()
    verifier = GoogleIdTokenVerifier([AUD], CachingCertsRequest(inner))
    other_key, _ = _key_and_cert()
    token = jwt.encode({"aud": AUD, "iss": "https://accounts.google.com"}, other_key, algorithm="RS256", headers={"kid": KID})
    with pytest.raises(InvalidToken):
        verifier.verify(token)


@pytest.mark.parametrize("ahead", [4, 9])
def test_server_clock_slightly_behind_is_accepted(ahead):
    """서버 시계가 몇 초 늦어 발급 시각(iat)이 미래로 보여도 받는다(LEADER-1166 — 4초 늦어 401)."""
    verifier = GoogleIdTokenVerifier([AUD], CachingCertsRequest(FakeRequest()))
    now = int(time.time())
    assert verifier.verify(_id_token(iat=now + ahead, exp=now + ahead + 3600)).email == "owner@example.com"


def test_clock_skew_beyond_allowance_is_rejected():
    verifier = GoogleIdTokenVerifier([AUD], CachingCertsRequest(FakeRequest()))
    now = int(time.time())
    with pytest.raises(InvalidToken, match="too early"):
        verifier.verify(_id_token(iat=now + 60, exp=now + 3660))
    with pytest.raises(InvalidToken, match="expired"):
        verifier.verify(_id_token(iat=now - 3660, exp=now - 60))


def test_too_early_token_logs_clock_warning(client, caplog):
    """FakeGoogle은 "Token used too early"를 낸다 — 로그는 warning으로 "서버 시계 확인", 응답 문구는 그대로."""
    from moonlet_server.routers import auth as auth_router

    with caplog.at_level("INFO", logger=auth_router.log.name):
        r = client.post("/api/auth/google", json={"id_token": "forged"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Google 토큰 검증 실패"
    assert any(rec.levelname == "WARNING" and "서버 시계 확인" in rec.getMessage() for rec in caplog.records)


def test_rate_limiter_window():
    clock = Clock()
    lim = LoginRateLimiter(limit=3, window_s=60, clock=clock)
    assert [lim.allow("a") for _ in range(4)] == [True, True, True, False]
    assert lim.allow("b")  # IP마다 따로
    clock.now += 61
    assert lim.allow("a")


# --- API ---

OWNER = "owner@example.com"


class FakeGoogle:
    def verify(self, token: str):
        raise InvalidToken("Token used too early, 1700000000 < 1700000005. secret-ish detail")


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        tf_nodes_file=str(tmp_path / "no-nodes.toml"),
        tf_watch=False,
        dev_auth=True,
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c


def test_error_detail_is_fixed(client):
    r = client.post("/api/auth/google", json={"id_token": "forged"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Google 토큰 검증 실패"


def test_login_rate_limited_per_ip(client):
    for _ in range(30):
        assert client.post("/api/auth/google", json={"id_token": "x"}, headers={"Cf-Connecting-Ip": "1.1.1.1"}).status_code == 401
    r = client.post("/api/auth/google", json={"id_token": "x"}, headers={"Cf-Connecting-Ip": "1.1.1.1"})
    assert r.status_code == 429
    # 같은 IP는 dev 로그인도 막히고, 다른 IP는 그대로
    assert client.post("/api/auth/dev", json={"email": OWNER}, headers={"Cf-Connecting-Ip": "1.1.1.1"}).status_code == 429
    assert client.post("/api/auth/dev", json={"email": OWNER}, headers={"Cf-Connecting-Ip": "2.2.2.2"}).status_code == 200
    # LAN 경로(Caddy가 단 X-Forwarded-For)도 기기마다 따로 센다
    assert client.post("/api/auth/dev", json={"email": OWNER}, headers={"X-Forwarded-For": "192.168.0.10"}).status_code == 200
