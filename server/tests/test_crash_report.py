"""Sentry 연동(LEADER-900, DV-1157): DSN이 없으면 켜지 않고, 켜도 개인정보·성능 추적은 보내지 않는다."""

from moonlet_server import crash_report
from moonlet_server.config import Settings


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
    assert calls == [{"dsn": dsn, "environment": "dev", "send_default_pii": False, "traces_sample_rate": None}]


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
