"""평일 아침 출근 알림·집주인 홈 '오늘' 카드(morning.py, 결정 UP-396). 공공데이터 API·claude는 가짜로."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)

from moonlet_server import morning
from moonlet_server.models import User

KST = morning.KST
TUE_0830 = datetime(2026, 12, 15, 8, 30, tzinfo=KST)
BUS = "343 4분 · 3420 9분 · 345 13분 뒤(송례초앞)"
PICK = {"lines": [{"kind": "stock", "text": "밤사이 보유 종목 하나 −3%(실적 발표)"},
                  {"kind": "weather", "text": "오후 3시부터 눈 60% — 우산 챙기세요"}]}


@pytest.fixture
def fake_api(monkeypatch):
    """키 있음 · 버스 셋 · 기온 −5.8 · 공휴일 없음. calls에 부른 API를 남긴다."""
    calls = []
    monkeypatch.setattr(morning, "datago_key", lambda: "k")
    monkeypatch.setattr(morning, "bus_arrivals", lambda key, t: calls.append("bus") or [("343", 4, ""), ("3420", 9, ""), ("345", 13, "")])
    monkeypatch.setattr(morning, "now_temp", lambda key, now, t: calls.append("temp") or -5.8)
    monkeypatch.setattr(morning, "holidays", lambda key, y, m, t: {"20261225"})
    morning._kept.clear()
    morning._holiday_failed.clear()
    return calls


def brief(tmp_path, ask=None, messenger=None, db=None):
    settings = SimpleNamespace(morning_file=str(tmp_path / "morning.json"), releases_dir=str(tmp_path / "releases"))
    asked = []

    def default_ask(system, prompt):
        asked.append(json.loads(prompt))
        return PICK
    b = morning.MorningBrief(settings, db, messenger, ask=ask or default_ask, gather=lambda now, key: {"weather": {"now_temp": -5.8}})
    b.asked = asked
    return b


def test_bus_text_and_minutes():
    assert morning._minutes("4분12초후[2번째 전]") == 4 and morning._minutes("곧 도착") == 0 and morning._minutes("운행종료") is None
    assert morning.bus_text([("343", 4, ""), ("3420", 9, ""), ("345", 13, "")]) == BUS
    assert morning.bus_text([("343", None, "운행종료")]) == "343 운행종료 (송례초앞)"
    assert morning.bus_text([]) is None


def test_job_retries_once_on_server_error_and_logs_code_without_key(monkeypatch, caplog):
    """운영 첫날 밤 apis.data.go.kr HTTPError(DV-13622): 아침 모으기는 5xx에 한 번 더, 홈(짧은 시간)은 바로 포기. 로그엔 코드만."""
    import io
    import urllib.error
    calls = []

    def urlopen(req, timeout):
        calls.append(timeout)
        if len(calls) % 2:
            raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, None)
        return io.BytesIO(b"ok")
    monkeypatch.setattr(morning.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(morning, "RETRY_WAIT", 0)
    assert morning._get("http://x", "SECRETKEY", {}, morning.JOB_TIMEOUT) == "ok" and len(calls) == 2
    calls.clear()
    with pytest.raises(urllib.error.HTTPError) as e:
        morning._get("http://x", "SECRETKEY", {}, morning.HOME_TIMEOUT)
    assert len(calls) == 1 and morning.why(e.value) == "HTTPError 503"
    assert "SECRETKEY" not in caplog.text


def test_parse_pick_orders_and_limits():
    got = morning.parse_pick({"lines": [{"kind": "tf", "text": "tf: 집주인 차례 2건"}, {"kind": "news", "text": "x"},
                                        {"kind": "weather", "text": ""}, {"kind": "tf", "text": "다시"}, {"kind": "bus", "text": "x"}]})
    assert [x["kind"] for x in got] == ["weather", "news"]  # 날씨→보유 종목→브리핑→tf 순, 두 줄까지
    with pytest.raises(ValueError):
        morning.parse_pick({"lines": [{"kind": "stock", "text": ""}]})


def test_owner_weekday_0830_bus_on_top_then_ai_lines(tmp_path):
    """(b) 집주인 평일 8:30 = 버스 줄 맨 위 + AI 줄(날씨 줄 기온은 지금 값)."""
    record = {"day": "2026-12-15", "lines": morning.parse_pick(PICK)}
    assert morning.lines(record, TUE_0830, BUS, -5.8) == [
        ("bus", BUS), ("weather", "지금 −6°C, 오후 3시부터 눈 60% — 우산 챙기세요"), ("stock", "밤사이 보유 종목 하나 −3%(실적 발표)")]


def test_after_nine_no_bus_line():
    """(c) 9:00 뒤에는 버스 줄이 빠지고 아침 줄은 그대로."""
    record = {"lines": [{"kind": "news", "text": "금리 동결"}]}
    assert morning.lines(record, TUE_0830.replace(hour=9, minute=0), BUS, 1.0) == [("news", "금리 동결")]


def test_weekend_and_holiday_card_is_temp_only_and_no_alert(tmp_path, fake_api):
    """(d) 토요일·공휴일 = 알림 안 감·AI 안 부름, 카드는 날짜 + 기온 한 줄(버스 안 받음)."""
    b = brief(tmp_path)
    for day in (datetime(2026, 12, 19, 8, 10, tzinfo=KST), datetime(2026, 12, 25, 8, 10, tzinfo=KST)):
        assert b.step(day) is None
        assert morning.card_lines(b.settings, day) == (False, [("weather", "지금 −6°C")])
    assert b.asked == [] and not (tmp_path / "morning.json").exists() and "bus" not in fake_api


def test_ai_failure_falls_back_to_bus_and_temp(tmp_path, fake_api):
    """(e) AI 실패 = 버스 + 기온 두 줄(알림도 카드도)."""
    def boom(system, prompt):
        raise RuntimeError("limit")
    b = brief(tmp_path, ask=boom)
    out = b.step(datetime(2026, 12, 15, 8, 10, tzinfo=KST))
    assert out == {"body": f"{BUS}\n지금 −6°C"}
    assert json.loads((tmp_path / "morning.json").read_text())["ai"] is False
    assert morning.card_lines(b.settings, TUE_0830) == (True, [("bus", BUS), ("weather", "지금 −6°C")])


def test_before_0805_nothing_then_card_falls_back(tmp_path, fake_api):
    """8:05 전에는 모으지 않는다 — 카드는 코드만으로 버스 + 기온."""
    b = brief(tmp_path)
    early = datetime(2026, 12, 15, 7, 50, tzinfo=KST)
    assert b.step(early) is None and b.asked == []
    assert morning.card_lines(b.settings, early) == (True, [("bus", BUS), ("weather", "지금 −6°C")])


def test_collect_at_0805_send_at_0810_only_once(tmp_path, fake_api):
    """(f) 8:05 모으고 8:10 한 번 보낸다. 같은 날 다시(서버 재시작 포함) 보내지 않는다."""
    b = brief(tmp_path)
    assert b.step(datetime(2026, 12, 15, 8, 5, tzinfo=KST)) is None  # 모으기만
    assert len(b.asked) == 1 and b.asked[0]["weather"] == {"now_temp": -5.8}
    out = b.step(datetime(2026, 12, 15, 8, 10, tzinfo=KST))
    assert out["body"].split("\n") == [BUS, "지금 −6°C, 오후 3시부터 눈 60% — 우산 챙기세요", "밤사이 보유 종목 하나 −3%(실적 발표)"]
    assert b.step(datetime(2026, 12, 15, 8, 11, tzinfo=KST)) is None
    again = brief(tmp_path)  # 다시 켠 서버
    assert again.step(datetime(2026, 12, 15, 8, 20, tzinfo=KST)) is None and again.asked == []
    assert len(b.asked) == 1  # AI는 하루 한 번
    # 9시가 지나서야 켜졌으면 모으기만 하고 보내지 않는다
    (tmp_path / "morning.json").unlink()
    late = brief(tmp_path)
    assert late.step(datetime(2026, 12, 15, 9, 30, tzinfo=KST)) is None and len(late.asked) == 1


def test_alert_goes_to_owner_android_only(client, tmp_path):
    """(g) 알림은 집주인에게만, platforms={"android"}, 누르면 홈."""
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "mom@example.com", "role_key": "crew"}, headers=owner)
    login(client, "mom@example.com")
    sent = []
    messenger = SimpleNamespace(send=lambda *a, **k: sent.append((a, k)) or SimpleNamespace(id="m1"))
    brief(tmp_path, messenger=messenger, db=client.app.state.db).send("줄1\n줄2")
    with client.app.state.db.open() as s:
        owner_id = s.query(User).filter(User.email == OWNER).one().id
    assert sent == [((owner_id, "오늘 꼭 알 것", "줄1\n줄2"),
                     {"kind": "morning", "platforms": {"android"}, "link": {"menu": "home", "route": "home", "params": "{}"}})]


def _home(client, headers) -> str:
    r = client.post("/api/ui/screen", json={"route": "home", "params": {}}, headers=headers | {"X-Moonlet-UI": "1"})
    assert r.status_code == 200, r.text
    return json.dumps(r.json(), ensure_ascii=False)


def test_family_home_has_no_personal_lines(client, fake_api):
    """(a) 가족 홈 응답에는 버스·기온·보유 종목·브리핑·tf 글이 없다 — 지금처럼 할 일 줄, 누르면 할 일."""
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "mom@example.com", "role_key": "crew"}, headers=owner)
    morning.store_for(client.app.state.settings).save({"day": datetime.now(KST).date().isoformat(), "lines": morning.parse_pick(PICK)})
    fake_api.clear()
    mom = _home(client, login(client, "mom@example.com"))
    for word in ("송례초앞", "°C", "보유 종목", "우산", "tf:", "umbrella", '"bus"'):
        assert word not in mom
    assert "오늘 할 일" in mom and fake_api == []  # 가족 홈은 바깥 API를 부르지 않는다
    mine = _home(client, owner)
    assert "지금 −6°C" in mine and "오늘 할 일" not in mine
