"""Sentry 연동(LEADER-900, DV-1157): DSN이 없으면 켜지 않고, 켜도 개인정보·성능 추적은 보내지 않는다."""

import json
import subprocess
import sys

import httpx
import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport
from sqlalchemy import text
from test_api import OWNER, FakeGoogle, login

from moonlet_server import crash_report, secret_store
from moonlet_server.config import Settings
from moonlet_server.main import create_app

DSN = "https://public@o0.ingest.us.sentry.io/0"
FAKE = "fake-value-do-not-leak-9z8y"  # 시험용 가짜 비밀 — Sentry로 가는 것 어디에도 나오면 안 된다


@pytest.fixture
def sent(monkeypatch):
    """진짜 init_sentry로 켜되 전송만 메모리로 바꾼다. 보낸 이벤트(dict) 목록."""
    events = []

    class Memory(Transport):
        def capture_envelope(self, envelope):
            events.extend(e for item in envelope.items if (e := item.get_event()))

    real = sentry_sdk.init
    monkeypatch.setattr(crash_report.sentry_sdk, "init", lambda **kw: real(**kw, transport=Memory))
    yield events
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)
    sentry_sdk.get_isolation_scope().clear()


def _settings(**kw):
    return Settings(_env_file=None, sentry_dsn=DSN, sentry_environment="dev", **kw)


def _only(events) -> tuple[dict, str]:
    [event] = events
    return event, json.dumps(event, ensure_ascii=False, default=str)


def test_secret_save_failure_sends_no_body_or_locals(sent, monkeypatch, tmp_path):
    # 비밀 토큰 저장(admin.secrets/save)이 실패해도 요청 본문(form)·지역 변수·하위 호출 인자가 나가지 않는다(LEADER-1081, DV-1788).
    def broken(name, value, description, actor):
        raise RuntimeError("boom")

    monkeypatch.setattr(secret_store, "put", broken)
    app = create_app(_settings(owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                               database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"),
                               tf_watch=False), FakeGoogle())
    with TestClient(app, raise_server_exceptions=False) as client:
        headers = login(client, OWNER) | {"X-Moonlet-UI": "13"}
        r = client.post("/api/ui/action?note=" + FAKE, headers=headers, json={
            "route": "admin.secrets", "params": {}, "action": "save", "args": {"k": "+"},
            "form": {"name:+": "OPENAI_API_KEY", "value:+": FAKE}})
    assert r.status_code == 500
    event, dumped = _only(sent)
    # 조사에 쓸 것(길·오류·스택)은 남는다
    assert event["transaction"] == "/api/ui/action" and event["exception"]["values"][-1]["value"] == "boom"
    frames = [f for x in event["exception"]["values"] for f in x["stacktrace"]["frames"]]
    assert "broken" in {f["function"] for f in frames}
    leaks = {
        "body": FAKE in json.dumps(event["request"].get("data"), default=str),
        "query": FAKE in json.dumps(event["request"].get("query_string")),
        "locals": any(f.get("vars") for f in frames),
        "anywhere": FAKE in dumped,
    }
    assert leaks == {"body": False, "query": False, "locals": False, "anywhere": False}


def test_local_variables_stay_out(sent):
    crash_report.init_sentry(_settings())

    def post(data):
        raise RuntimeError("boom")

    try:
        post({"client_id": "x", "body": FAKE})
    except RuntimeError:
        sentry_sdk.capture_exception()
    assert FAKE not in _only(sent)[1]


def test_breadcrumbs_drop_toss_queries_and_command_arguments(sent):
    crash_report.init_sentry(_settings())
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as http:
        http.get("https://openapi.tossinvest.com/api/v1/prices", params={"symbols": "005930"})
        http.get("https://example.com/search", params={"q": FAKE})
    subprocess.run([sys.executable, "-c", "pass", FAKE], check=True)
    sentry_sdk.capture_message("x")
    event, dumped = _only(sent)
    assert "tossinvest" not in dumped and FAKE not in dumped
    crumbs = event["breadcrumbs"]["values"]
    assert [c["data"]["url"] for c in crumbs if c.get("category") == "httplib"] == ["https://example.com/search"]
    assert [c["message"] for c in crumbs if c.get("category") == "subprocess"] == [sys.executable]


def test_outgoing_requests_carry_no_trace_headers(sent):
    """공공데이터포털은 sentry-trace·baggage가 붙은 요청을 400으로 거절한다(DV-13622) — 켜도 바깥 요청에 붙이지 않는다."""
    import threading
    import urllib.request
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append({k.lower() for k in self.headers})
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    crash_report.init_sentry(_settings())
    urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/x?serviceKey=k", timeout=5).read()
    server.server_close()
    assert seen and not seen[0] & {"sentry-trace", "baggage", "traceparent"}


def test_database_errors_leave_out_parameters(sent, tmp_path):
    from moonlet_server.db import Database

    crash_report.init_sentry(_settings())
    with Database(f"sqlite:///{tmp_path / 'x.db'}").open() as session:
        try:
            session.execute(text("insert into no_such_table values (:v)"), {"v": FAKE})
        except Exception:
            sentry_sdk.capture_exception()
    event, dumped = _only(sent)
    assert "no_such_table" in dumped and FAKE not in dumped


def _capture(monkeypatch):
    calls = []
    monkeypatch.setattr(crash_report.sentry_sdk, "init", lambda **kw: calls.append(kw))
    return calls


def test_off_without_dsn(monkeypatch):
    calls = _capture(monkeypatch)
    assert crash_report.init_sentry(Settings(_env_file=None, sentry_dsn="")) is False
    assert calls == []


def test_on_with_dsn_without_pii_or_traces(monkeypatch):
    calls = _capture(monkeypatch)
    dsn = "https://public@o0.ingest.us.sentry.io/0"
    assert crash_report.init_sentry(Settings(_env_file=None, sentry_dsn=dsn, sentry_environment="dev")) is True
    assert len(calls) == 1
    want = {"dsn": dsn, "environment": "dev", "send_default_pii": False, "traces_sample_rate": None,
            "include_local_variables": False, "max_request_body_size": "never"}
    assert {k: calls[0].get(k) for k in want} == want


def test_environment_defaults_to_production():
    assert Settings(_env_file=None).sentry_environment == "production"


def test_tests_never_read_real_dsn(tmp_path, monkeypatch):
    # #717: server/.env에 진짜 DSN이 있어도 시험 중에는 conftest가 비워 Sentry가 켜지지 않는다.
    calls = _capture(monkeypatch)
    env = tmp_path / ".env"
    env.write_text("MOONLET_SENTRY_DSN=https://public@o0.ingest.us.sentry.io/0\n")
    assert Settings(_env_file=env).sentry_dsn == ""
    assert crash_report.init_sentry(Settings(_env_file=env)) is False
    assert crash_report.init_sentry(Settings()) is False
    assert calls == []


def test_importing_app_leaves_sentry_off():
    # #717: main.py는 import될 때 create_app()으로 Sentry를 켠다 — 시험을 모을 때 켜지면 모든 시험 예외가 운영으로 간다.
    import sentry_sdk

    import moonlet_server.main  # noqa: F401

    assert not sentry_sdk.get_client().is_active()
