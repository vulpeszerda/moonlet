"""서버 시작 검사(issue #818): 공개된 서명 키·운영 설정의 개발용 로그인으로는 뜨지 않는다(fail-closed)."""

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import DEV_JWT_SECRET, Settings, UnsafeSettings, startup_problems
from moonlet_server.main import create_app

from test_api import OWNER, FakeGoogle

GOOD = "prod-like-signing-key-0123456789abcdef"
GOOGLE_IDS = "a.apps.googleusercontent.com"


def settings(tmp_path, **kw) -> Settings:
    base = dict(_env_file=None, owner_email=OWNER, database_url=f"sqlite:///{tmp_path / 'm.db'}",
                releases_dir=str(tmp_path / "releases"), tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False)
    return Settings(**{**base, **kw})


@pytest.mark.parametrize("secret", [DEV_JWT_SECRET, "", "short-key", "x" * 31])
def test_production_refuses_default_or_short_secret(tmp_path, monkeypatch, secret):
    monkeypatch.setenv("MOONLET_JWT_SECRET", secret)
    with pytest.raises(UnsafeSettings, match="MOONLET_JWT_SECRET"):
        create_app(settings(tmp_path, dev_auth=False))


def test_production_refuses_missing_secret(tmp_path, monkeypatch):
    """키 없이 create_app(Settings(dev_auth=False)) → 예외(완료 조건 1)."""
    monkeypatch.delenv("MOONLET_JWT_SECRET", raising=False)
    s = settings(tmp_path, dev_auth=False)
    assert s.jwt_secret == DEV_JWT_SECRET
    with pytest.raises(UnsafeSettings):
        create_app(s)


def test_refusal_reason_is_logged_without_value(tmp_path, caplog):
    with pytest.raises(UnsafeSettings):
        create_app(settings(tmp_path, dev_auth=False, jwt_secret="short-secret-value"))
    assert "서버 시작 거부" in caplog.text and "short-secret-value" not in caplog.text


def test_dev_auth_refuses_production_google_ids(tmp_path):
    with pytest.raises(UnsafeSettings, match="MOONLET_DEV_AUTH"):
        create_app(settings(tmp_path, dev_auth=True, jwt_secret=GOOD, google_client_ids=GOOGLE_IDS))


def test_production_settings_start_and_health_ok(tmp_path):
    """운영 모양(dev_auth 꺼짐·긴 키·Google ID) → 뜨고 /health ok(완료 조건 2), 32바이트 딱 맞는 키도 된다."""
    assert startup_problems(settings(tmp_path, jwt_secret="k" * 32)) == []
    s = settings(tmp_path, dev_auth=False, jwt_secret=GOOD, google_client_ids=GOOGLE_IDS)
    with TestClient(create_app(s, FakeGoogle())) as c:
        assert c.get("/health").json() == {"status": "ok"}
        assert c.post("/api/auth/dev", json={"email": OWNER}).status_code == 404


def test_local_dev_flow_still_works_with_default_secret(tmp_path, monkeypatch):
    """로컬 개발: dev_auth만 켜고 Google ID·서명 키를 안 줘도 뜨고 이메일로 로그인된다(완료 조건 3)."""
    monkeypatch.delenv("MOONLET_JWT_SECRET", raising=False)
    s = settings(tmp_path, dev_auth=True)
    assert s.jwt_secret == DEV_JWT_SECRET and startup_problems(s) == []
    with TestClient(create_app(s, FakeGoogle())) as c:
        r = c.post("/api/auth/dev", json={"email": OWNER})
        assert r.status_code == 200, r.text
        me = c.get("/api/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
        assert me.status_code == 200
