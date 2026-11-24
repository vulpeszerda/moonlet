"""issue #832: API 문서 비공개·전역 보안 헤더·접근 로그 쿼리 지우기·데이터 파일 권한."""

import logging
import os
import stat

from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.harden import private_log_fds, private_paths, sqlite_dir
from moonlet_server.main import _HideQuery, create_app

from test_api import OWNER, FakeGoogle, client, login  # noqa: F401  (client fixture 재사용)


def _settings(tmp_path, **kw):
    return Settings(_env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                    database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no.toml"),
                    tf_watch=False, **kw)


def test_api_docs_closed_in_production(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path
    assert client.get("/health").status_code == 200


def test_api_docs_open_with_dev_settings(tmp_path):
    with TestClient(create_app(_settings(tmp_path, dev_auth=True), FakeGoogle())) as c:
        assert c.get("/openapi.json").status_code == 200
        assert c.get("/docs").status_code == 200


def test_security_headers_everywhere(client):
    h = client.get("/health").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "strict-transport-security" not in h  # http(집 안·개발)에는 HSTS를 붙이지 않는다
    # 404·인증 실패 응답에도
    assert client.get("/api/me").headers["x-frame-options"] == "DENY"
    # 공개 주소(https, cloudflared가 X-Forwarded-Proto를 붙인다)에는 HSTS
    https = client.get("/health", headers={"X-Forwarded-Proto": "https"}).headers
    assert https["strict-transport-security"].startswith("max-age=")


def test_security_headers_do_not_override_route_headers(client):
    from fastapi import Response

    client.app.get("/own")(lambda: Response("x", headers={"X-Frame-Options": "SAMEORIGIN", "Referrer-Policy": "origin"}))
    h = client.get("/own").headers
    assert h["x-frame-options"] == "SAMEORIGIN" and h["referrer-policy"] == "origin"
    assert h.get_list("x-frame-options") == ["SAMEORIGIN"]
    assert h["x-content-type-options"] == "nosniff"


def test_websocket_still_works_with_headers_middleware(client):
    headers = login(client, OWNER)
    token = headers["Authorization"].split(" ", 1)[1]
    r = client.put("/api/devices", json={"device_id": "device-832", "platform": "android", "push_token": None}, headers=headers)
    assert r.status_code == 204, r.text
    # 웹소켓은 HTTP 미들웨어가 건드리지 않는다 — 인증하고 ready를 받는다
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": token, "device_id": "device-832", "platform": "android"})
        assert ws.receive_json() == {"type": "ready"}


def _access(path):
    return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                             ("127.0.0.1:1", "GET", path, "1.1", 200), None)


def test_access_log_drops_query_strings():
    f = _HideQuery()
    for path in ("/api/tf/attachment?u=abc&sig=deadbeef", "/api/files/local/list?path=/Users/x"):
        r = _access(path)
        f.filter(r)
        line = r.getMessage()
        assert "sig=" not in line and "?" not in line and path.split("?")[0] in line
    r = _access("/health")
    f.filter(r)
    assert "/health" in r.getMessage()


def test_private_paths(tmp_path):
    data = tmp_path / "data"
    cc = data / "cc"
    deep = cc / "worker"
    deep.mkdir(parents=True)
    for d in (data, cc, deep):
        d.chmod(0o755)
    db = data / "moonlet.db"
    trace = cc / "live-trace.jsonl"
    inner = deep / "tool.sh"
    for f in (db, trace, inner):
        f.write_text("x")
        f.chmod(0o644)
    inner.chmod(0o755)
    (data / "link").symlink_to(inner)

    private_paths(data, cc, tmp_path / "없음")

    mode = lambda p: stat.S_IMODE(p.stat().st_mode)  # noqa: E731
    assert mode(data) == mode(cc) == 0o700
    assert mode(db) == mode(trace) == 0o600
    assert mode(deep) == 0o755 and mode(inner) == 0o755  # 하위 폴더 안은 그대로(폴더 0700으로 이미 막힘)


def test_private_log_fds(tmp_path):
    f = tmp_path / "server.log"
    f.write_text("")
    f.chmod(0o644)
    with open(f, "a") as fh:
        private_log_fds((fh.fileno(),))
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    r, w = os.pipe()  # 파일이 아니면(터미널·파이프) 건드리지 않는다
    try:
        private_log_fds((w,))
    finally:
        os.close(r)
        os.close(w)


def test_startup_tightens_data_dir(tmp_path):
    data = tmp_path / "data"
    data.mkdir(mode=0o755)
    data.chmod(0o755)
    s = _settings(tmp_path)
    s.database_url = f"sqlite:///{data / 'moonlet.db'}"
    with TestClient(create_app(s, FakeGoogle())) as c:
        assert c.get("/health").status_code == 200
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert stat.S_IMODE((data / "moonlet.db").stat().st_mode) & 0o077 == 0


def test_sqlite_dir():
    assert str(sqlite_dir("sqlite:////a/b/moonlet.db")) == "/a/b"
    assert sqlite_dir("sqlite:///:memory:") is None
    assert sqlite_dir("postgresql://x/y") is None
