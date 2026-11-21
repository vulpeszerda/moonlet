from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from moonlet_server.models import UsageEvent
from moonlet_server.usage import BUFFER_LIMIT, UsageRecorder, parse_client_header

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)

UI = {"X-Moonlet-UI": "1"}
CLIENT = {"X-Moonlet-Client": "android/11/dev-1"}


def rows(client, **where) -> list[UsageEvent]:
    client.app.state.usage.flush()
    with client.app.state.db.open() as s:
        q = select(UsageEvent).order_by(UsageEvent.id)
        for k, v in where.items():
            q = q.where(getattr(UsageEvent, k) == v)
        return list(s.scalars(q))


def test_middleware_records_route_template_not_real_path(client):
    owner = login(client, OWNER)
    rows(client)  # 로그인 요청 줄을 먼저 비운다
    with client.app.state.db.open() as s:
        s.execute(UsageEvent.__table__.delete())
        s.commit()

    assert client.get("/api/me?secret=x", headers=owner | CLIENT).status_code == 200
    client.get("/health")
    client.get("/api/vpn/agent/peers")
    client.get("/no/such/path/kid@example.com")

    got = rows(client, name="request")
    assert [(r.target, r.detail, r.status) for r in got] == [("/api/me", "GET", 200), ("(없는 주소)", "GET", 404)]
    me = got[0]
    assert me.source == "server" and me.user_id is not None and me.ms is not None
    assert (me.platform, me.app_version, me.device_id) == ("android", 11, "dev-1")
    assert got[1].user_id is None


def test_sdui_screen_and_action_become_one_row_each(client):
    owner = login(client, OWNER)
    assert client.post("/api/ui/screen", json={"route": "home", "params": {"q": "비밀"}}, headers=owner | UI).status_code == 200
    body = {"route": "checklist/add", "params": {}, "action": "save", "args": {}, "form": {"text": "휴지"}}
    assert client.post("/api/ui/action", json=body, headers=owner | UI).status_code == 200

    assert [(r.target, r.detail, r.status) for r in rows(client, name="screen")] == [("home", None, 200)]
    assert [(r.target, r.detail, r.status) for r in rows(client, name="action")] == [("checklist/add", "save", 200)]
    assert not [r for r in rows(client, name="request") if r.target and r.target.startswith("/api/ui")]


def test_app_events_are_filtered_by_name_and_shape(client):
    owner = login(client, OWNER)
    now = datetime.now(UTC)
    events = [
        {"name": "screen_time", "at": now.isoformat(), "target": "vpn", "ms": 4200},
        {"name": "client_error", "at": "2020-01-01T00:00:00Z", "detail": "network:SocketTimeoutException", "target": "tf/node"},
        {"name": "app_start", "detail": "cold"},
        {"name": "login"},  # 모르는 이름 → 버림
        {"name": "client_error", "detail": "연결이 끊겼어요 kid@example.com"},  # 자유 글 → 버림
        {"name": "screen_time", "target": "x" * 65},  # 너무 김 → 버림
        {"name": "screen_time", "ms": "12"},  # 숫자가 아님 → 버림
    ]
    r = client.post("/api/usage/events", json={"events": events}, headers=owner | CLIENT)
    assert r.status_code == 204

    got = rows(client, source="app")
    assert [(e.name, e.target, e.detail, e.ms) for e in got] == [
        ("screen_time", "vpn", None, 4200),
        ("client_error", "tf/node", "network:SocketTimeoutException", None),
        ("app_start", None, "cold", None),
    ]
    assert all((e.platform, e.app_version, e.device_id) == ("android", 11, "dev-1") for e in got)
    # 7일보다 오래된 시각은 받은 시각으로 바꾼다
    assert got[1].at > datetime(2026, 1, 1)
    assert abs(got[0].at - now.replace(tzinfo=None)) < timedelta(seconds=1)


def test_net_route_events_are_stored(client):
    # 앱 ServerRoute 확인 한 번 = LAN·공개 두 줄, 업데이트 내려받기 한 줄(MoonletCore.trackProbe·onDownloaded)
    owner = login(client, OWNER)
    events = [
        {"name": "net_route", "target": "lan", "detail": "probe", "status": 200, "ms": 12},
        {"name": "net_route", "target": "public", "detail": "probe", "status": 0},
        {"name": "net_route", "target": "lan", "detail": "update", "ms": 3400},
    ]
    assert client.post("/api/usage/events", json={"events": events}, headers=owner | CLIENT).status_code == 204

    assert [(e.target, e.detail, e.status, e.ms) for e in rows(client, name="net_route")] == [
        ("lan", "probe", 200, 12),
        ("public", "probe", 0, None),
        ("lan", "update", None, 3400),
    ]


def test_app_events_need_login_and_limit_batch_size(client):
    assert client.post("/api/usage/events", json={"events": []}).status_code == 401
    owner = login(client, OWNER)
    too_many = {"events": [{"name": "app_start"}] * 101}
    assert client.post("/api/usage/events", json=too_many, headers=owner).status_code == 422


def test_rate_limit_per_device(client):
    owner = login(client, OWNER)
    batch = {"events": [{"name": "app_start"}] * 100}
    for _ in range(11):
        assert client.post("/api/usage/events", json=batch, headers=owner | CLIENT).status_code == 204
    assert len(rows(client, name="app_start")) == 1000


def test_privacy_page_mentions_usage_records(client):
    assert "30일" in client.get("/privacy").text


def test_client_header_parsing():
    assert parse_client_header("desktop/7/abc-123") == ("desktop", 7, "abc-123")
    assert parse_client_header("toaster/x/<script>") == (None, None, None)
    assert parse_client_header(None) == (None, None, None)


def test_recorder_buffer_is_bounded(tmp_path):
    class NoDb:
        def open(self):
            raise AssertionError("쓰지 않아야 함")

    rec = UsageRecorder(NoDb())
    for _ in range(BUFFER_LIMIT + 10):
        rec.add(source="server", name="request")
    assert len(rec._buffer) == BUFFER_LIMIT


def test_recorder_keeps_rows_when_db_is_locked(tmp_path):
    """issue #764: 다른 쓰기가 DB를 잡고 있어 flush가 실패해도 기록을 버리지 않고 다음 flush에 쓴다."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    from moonlet_server.db import Database

    real = Database(f"sqlite:///{tmp_path / 'u.db'}")
    real.create_all()

    class LockedOnce:
        calls = 0

        def open(self):
            LockedOnce.calls += 1
            if LockedOnce.calls == 1:
                raise OperationalError("INSERT", {}, sqlite3.OperationalError("database is locked"))
            return real.open()

    rec = UsageRecorder(LockedOnce())
    rec.add(source="server", name="request", target="/a")
    rec.add(source="server", name="request", target="/b")
    assert rec.flush() == 0
    rec.add(source="server", name="request", target="/c")
    assert rec.flush() == 3
    with real.open() as s:
        assert [r.target for r in s.scalars(select(UsageEvent).order_by(UsageEvent.id))] == ["/a", "/b", "/c"]
