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
