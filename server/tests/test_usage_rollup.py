import json
from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import func, insert, select

from moonlet_server.bootstrap import seed
from moonlet_server.config import Settings
from moonlet_server.db import Database
from moonlet_server.models import UsageEvent, User
from moonlet_server.usage_rollup import KST, Period, UsageRollup, usage_dir

DAY = date(2026, 10, 30)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    """한국 시간 → 표에 저장하는 시간대 없는 UTC."""
    return datetime.combine(day, time(hour, minute), KST).astimezone(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def env(tmp_path):
    settings = Settings(_env_file=None, owner_email="owner@example.com", database_url=f"sqlite:///{tmp_path / 'test.db'}",
                        releases_dir=str(tmp_path / "data" / "releases"))
    db = Database(settings.database_url)
    db.create_all()
    with db.open() as s:
        seed(s, settings.owner_email)
        owner_id = s.scalar(select(User.id))
    return settings, db, owner_id


def add(db, **row):
    base = dict(source="server", name="request", user_id=None)
    with db.open() as s:
        s.execute(insert(UsageEvent), [base | row])
        s.commit()


def test_daily_summary_counts_visits_errors_and_cleans_old_rows(env):
    settings, db, owner = env
    # 같은 화면을 10분 안에 다시 연 것은 방문 1회, 그 뒤 다시 연 것은 2회째
    for minute in (0, 3, 30):
        add(db, at=at(DAY, 10, minute), name="screen", target="checklist", user_id=owner, status=200, ms=40)
    add(db, at=at(DAY, 11), name="action", target="checklist/add", detail="save", user_id=owner, status=400, ms=20)
    add(db, at=at(DAY, 11, 1), name="action", target="checklist/add", detail="save", user_id=owner, status=200, ms=20)
    for i in range(6):
        add(db, at=at(DAY, 12, i), name="request", target="/api/vpn/peer", detail="POST", user_id=owner,
            status=500 if i < 2 else 200, ms=3000)
    for i in range(5):
        add(db, at=at(DAY, 13, i * 11), source="app", name="screen_time", target="vpn", user_id=owner, ms=1200,
            device_id="d1", platform="android", app_version=11)
    add(db, at=at(DAY, 14), source="app", name="client_error", target="tf/node", detail="network:SocketTimeoutException",
        user_id=owner, device_id="d2", platform="android", app_version=10)
    add(db, at=at(DAY - timedelta(days=31), 9), name="request", target="/api/me", detail="GET", status=200, ms=5)

    written = UsageRollup(settings, db).run_once(DAY)

    out = usage_dir(settings)
    assert out / "daily" / "2026-10-30.md" in written and out / "latest.md" in written
    text = (out / "daily" / "2026-10-30.md").read_text()
    assert "| checklist | 2 | 1 |" in text
    assert "| vpn | 5 | 1 |" in text  # 네이티브 화면은 머문 시간 기록으로 센다(11분 간격이라 모두 따로)
    assert "| checklist/add save | 2 | 50% |" in text
    assert "서버 500 POST /api/vpn/peer 2회 새" in text
    assert "새 오류: Android `client_error network:SocketTimeoutException` tf/node 1회(전날 0)" in text
    assert "느린 API: POST /api/vpn/peer p95 3.0초" in text
    assert "열자마자 떠나는 화면: vpn — 5초 미만 100%(방문 5)" in text
    assert "쓰는 사람 1명(captain 1) · 기기 Android 2 · 옛 버전 기기 1(Android v10)" in text
    notable = text.split("## 눈여겨볼 것\n")[1].split("\n\n")[0].splitlines()
    assert len(notable) <= 5
    assert "owner@example.com" not in text
    data = json.loads((out / "daily" / "2026-10-30.json").read_text())
    assert data["visits"]["checklist"] == 2

    latest = (out / "latest.md").read_text()
    assert latest.startswith("# Moonlet 이용 요약 — 2026-10-24 ~ 2026-10-30 (지난 7일 대비)")
    assert len(latest.splitlines()) <= 60
    with db.open() as s:  # 31일 전 줄만 지워졌다
        assert s.scalar(select(func.count()).select_from(UsageEvent).where(UsageEvent.target == "/api/me")) == 0
        assert s.scalar(select(func.count()).select_from(UsageEvent)) == 17


def _ev(minute: int, name: str, detail: str | None = None, ms: int | None = None, target: str = "admin.cc/new") -> UsageEvent:
    return UsageEvent(at=at(DAY, 10) + timedelta(minutes=minute), source="app" if name == "screen_time" else "server",
                      name=name, user_id=1, target=target, detail=detail, status=None if name == "screen_time" else 200, ms=ms)


def test_visits_count_the_same_way_for_old_and_new_apps():
    """옛 앱(서버 화면 + 떠날 때 기록)이 연 주와 새 앱(앱이 그림 + 재료 받기 state·git)이 연 주의 방문 수가 같다(DV-1597).
    10분 안 다시 열기는 앱 기록도 묶고, 재료 받기(state·git)는 방문이 아니다."""
    # 세 번 열기: 0분(30초 머묾), 3분(10분 안 다시 열기), 40분
    old_app = [_ev(0, "screen"), _ev(0, "screen_time", ms=30_000), _ev(3, "screen"), _ev(4, "screen_time", ms=60_000),
               _ev(40, "screen"), _ev(41, "screen_time", ms=60_000)]
    new_app = [_ev(0, "screen", "native"), _ev(0, "screen_time", ms=30_000), _ev(4, "screen_time", ms=60_000),
               _ev(41, "screen_time", ms=60_000)]
    new_app += [_ev(m, "screen", "state") for m in range(0, 120, 7)] + [_ev(20, "screen", "git"), _ev(90, "screen", "git")]
    # 서버 기록이 한 줄이라도 있으면 앱 기록을 버리던 옛 셈이 갈리던 경우: 앱이 그리는 목록에 옛 앱 한 번 + 새 앱 두 번
    mixed = [_ev(0, "screen", target="admin.cc"), _ev(30, "screen_time", ms=5_000, target="admin.cc"),
             _ev(60, "screen_time", ms=5_000, target="admin.cc")]
    assert Period(old_app, {}).visits()["admin.cc/new"] == 2
    assert Period(new_app, {}).visits()["admin.cc/new"] == 2
    assert Period(new_app, {}).screen_people() == {"admin.cc/new": 1}
    assert Period(mixed, {}).visits()["admin.cc"] == 3


def test_network_error_on_new_version_is_not_new(env):
    """연결 끊김은 버전이 바뀌어도 같은 오류로 센다. 코드 오류(http)는 버전별로 새로 본다(#299)."""
    settings, db, owner = env
    week_ago = DAY - timedelta(days=7)
    for day, version in ((week_ago, 37), (DAY, 40)):
        add(db, at=at(day, 14), source="app", name="client_error", target="tf", detail="network",
            user_id=owner, device_id="d1", platform="android", app_version=version)
        add(db, at=at(day, 15), source="app", name="client_error", target="tf", detail="http",
            user_id=owner, device_id="d1", platform="android", app_version=version)

    UsageRollup(settings, db).run_once(DAY)

    latest = (usage_dir(settings) / "latest.md").read_text()
    assert "새 오류: Android `client_error network` tf" not in latest
    assert "새 오류: Android v40 `client_error http` tf 1회(지난주 0)" in latest
    daily = (usage_dir(settings) / "daily" / "2026-10-30.md").read_text()
    assert "새 오류: Android `client_error network` tf 1회(전날 0)" in daily


@pytest.mark.parametrize("offsets, expected", [
    ([5 * i for i in range(10)], 1),  # 5초 간격 10개 = 끊김 1번
    ([5 * i for i in range(5)] + [37 + 5 * i for i in range(5)], 1),  # 17초 간격으로 끊긴 두 덩어리 = 1번
    ([5 * i for i in range(5)] + [140 + 5 * i for i in range(5)], 2),  # 2분 떨어진 두 덩어리 = 2번
])
def test_network_error_burst_is_counted_once(env, offsets, expected):
    """같은 기기·같은 화면의 연결 끊김은 60초 안으로 이어지면 길이와 상관없이 끊김 1번으로 센다(DV-612·#607)."""
    settings, db, owner = env
    base = at(DAY, 14)
    for s in offsets:
        add(db, at=base + timedelta(seconds=s), source="app", name="client_error", target="admin.cc/session",
            detail="network", user_id=owner, device_id="d1", platform="android", app_version=64)
    add(db, at=base, source="app", name="client_error", target="admin.cc/session",  # 다른 기기는 따로 센다
        detail="network", user_id=owner, device_id="d2", platform="android", app_version=64)

    UsageRollup(settings, db).run_once(DAY)

    daily = (usage_dir(settings) / "daily" / "2026-10-30.md").read_text()
    assert f"- Android `client_error network` admin.cc/session {expected + 1}회 새" in daily


def test_streaming_file_download_is_not_slow_api(env):
    """`/api/cc/file`은 내려받기가 끝날 때까지 재므로 느린 API로 올리지 않는다(#607)."""
    settings, db, owner = env
    for i in range(6):
        add(db, at=at(DAY, 12, i), name="request", target="/api/cc/file", detail="GET", status=200, ms=270000)
        add(db, at=at(DAY, 13, i), name="request", target="/api/vpn/peer", detail="POST", status=200, ms=3000)

    UsageRollup(settings, db).run_once(DAY)

    daily = (usage_dir(settings) / "daily" / "2026-10-30.md").read_text()
    assert "/api/cc/file" not in daily
    assert "느린 API: POST /api/vpn/peer p95 3.0초" in daily


def test_fills_missing_days_and_reports_unused_menus(env):
    settings, db, owner = env
    add(db, at=at(DAY - timedelta(days=2), 9), name="screen", target="home", user_id=owner, status=200, ms=10)

    written = UsageRollup(settings, db).run_once(DAY)

    daily = usage_dir(settings) / "daily"
    assert [p.name for p in written if p.parent == daily] == ["2026-10-28.md", "2026-10-29.md", "2026-10-30.md"]
    assert "특이 사항 없음" in (daily / "2026-10-30.md").read_text()
    latest = (usage_dir(settings) / "latest.md").read_text()
    assert "7일 동안 아무도 안 연 메뉴:" in latest and "checklist" in latest.split("안 연 메뉴:")[1].splitlines()[0]
    assert "home," not in latest.split("안 연 메뉴:")[1].splitlines()[0]


def test_empty_table_still_writes_latest(env):
    settings, db, _ = env
    UsageRollup(settings, db).run_once(DAY)
    assert "특이 사항 없음" in (usage_dir(settings) / "latest.md").read_text()
