"""계정 토큰으로 Claude 사용량 조회(UP-177) — 성공·실패·토큰 없음. 진짜 키체인·네트워크는 부르지 않는다."""

import json
import logging
import time

import httpx
import pytest

from moonlet_server import claude_quota
from moonlet_server.claude_quota import oauth_usage as real_oauth_usage  # conftest가 바꾸기 전 것
from moonlet_server.claude_quota import quota_lines

TOKEN = "sk-ant-oat01-FAKE-TOKEN-for-test"


def oauth(token=TOKEN, expires_in=3600):
    return {"claudeAiOauth": {"accessToken": token, "refreshToken": "r", "expiresAt": (time.time() + expires_in) * 1000}}


@pytest.fixture
def creds(monkeypatch, tmp_path):
    """가짜 키체인·~/.claude/.credentials.json. keychain/file에 dict를 넣으면 그게 보인다."""
    store = {"keychain": None, "file": None}

    def fake_run(args, **kw):
        assert args[:2] == ["security", "find-generic-password"]
        value = store["keychain"]
        return type("R", (), {"returncode": 0 if value else 44, "stdout": json.dumps(value) if value else ""})()

    monkeypatch.setattr(claude_quota.subprocess, "run", fake_run)
    monkeypatch.setattr(claude_quota.Path, "home", lambda: tmp_path)
    (tmp_path / ".claude").mkdir()

    def put(keychain=None, file=None):
        store["keychain"] = keychain
        if file is not None:
            (tmp_path / ".claude" / ".credentials.json").write_text(json.dumps(file))

    return put


@pytest.fixture
def api(monkeypatch):
    """httpx.get을 가짜로. calls에 받은 헤더가 쌓인다."""
    calls = []
    reply = {"status": 200, "body": None, "error": None}

    def fake_get(url, headers, timeout):
        calls.append(headers)
        if reply["error"]:
            raise reply["error"]
        return httpx.Response(reply["status"], json=reply["body"], request=httpx.Request("GET", url))

    monkeypatch.setattr(claude_quota.httpx, "get", fake_get)
    return calls, reply


def usage_body(now):
    # Claude Code `/usage`가 받는 응답 모양 — 백분율(0~100), 초기화 시각은 ISO 문자열
    iso = lambda ts: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ts))  # noqa: E731
    return {"five_hour": {"utilization": 62.0, "resets_at": iso(now + 7200)},
            "seven_day": {"utilization": 30.0, "resets_at": iso(now + 5 * 86400)},
            "seven_day_opus": None}


def test_success_gives_percent_lines(creds, api):
    calls, reply = api
    now = time.time()
    reply["body"] = usage_body(now)
    creds(keychain=oauth())
    usage = claude_quota.fetch_usage(now)
    assert calls[0]["Authorization"] == f"Bearer {TOKEN}" and calls[0]["anthropic-beta"] == "oauth-2025-04-20"
    assert usage["five_hour"]["utilization"] == pytest.approx(0.62)
    assert usage["five_hour"]["resets_at"] == pytest.approx(int(now) + 7200, abs=1)
    # board에 % 없음(2026-11-04 운영 tf 공용 파일 값: utilization null) + 조회 값 → % 줄
    board = {"claude_quota": {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": None, "resets_at": now + 7200, "at": now - 600},
        {"type": "seven_day", "status": "rejected", "utilization": None, "resets_at": now - 86400, "at": now - 9 * 86400},
    ], "limited_until": None}}
    q = quota_lines([board], now, usage)
    assert [(l["label"].split(" · ")[0], l["tone"]) for l in q["lines"]] == [
        ("5시간 세션 62% 사용", "human"), ("이번 주 30% 사용", "live")]  # 지난 주의 rejected는 남기지 않는다
    assert q["at"] == now
    # board 칸이 없는 옛 tf여도 조회 값이 있으면 그린다. 경계: 0%·100%·1%도 % 틀 안에서
    edge = claude_quota.parse_usage({"five_hour": {"utilization": 100.0, "resets_at": None},
                                     "seven_day": {"utilization": 1.0, "resets_at": None}}, now)
    assert [l["label"] for l in quota_lines([], now, edge)["lines"]] == ["5시간 세션 100% 사용", "이번 주 1% 사용"]


def test_board_limit_still_wins(creds, api):
    # 한도 중(rejected, 아직 안 지남)이면 조회 %보다 한도 문구(UX-20)가 먼저
    now = time.time()
    usage = claude_quota.parse_usage(usage_body(now), now)
    board = {"claude_quota": {"windows": [
        {"type": "five_hour", "status": "rejected", "utilization": None, "resets_at": now + 3600, "at": now},
    ], "limited_until": now + 3600}}
    assert quota_lines([board], now, usage)["lines"][0]["label"].startswith("5시간 세션 한도 — ")


@pytest.mark.parametrize("status, error", [(401, None), (500, None), (200, None), (None, httpx.ConnectTimeout("x"))])
def test_failure_falls_back(creds, api, caplog, status, error):
    # 비공식 API라 막히거나 모양이 바뀌어도 None → board 값만으로 "%를 아직 못 받음"
    calls, reply = api
    reply.update(status=status or 200, body={"error": {"message": TOKEN}} if status != 200 else {"unexpected": 1}, error=error)
    creds(keychain=oauth())
    now = time.time()
    with caplog.at_level(logging.DEBUG):
        assert claude_quota.fetch_usage(now) is None
    assert calls and TOKEN not in caplog.text  # 토큰 원문은 로그에 없다
    board = {"claude_quota": {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": None, "resets_at": now + 3600, "at": now}]}}
    assert quota_lines([board], now, None)["lines"][0]["label"].startswith("5시간 세션 %를 아직 못 받음")


def test_no_token(creds, api):
    calls, _ = api
    now = time.time()
    creds()  # 둘 다 없음
    assert claude_quota.read_token(now) is None and claude_quota.fetch_usage(now) is None
    creds(keychain=oauth(expires_in=-60), file=oauth("file-token", expires_in=-1))  # 둘 다 만료 — refresh 하지 않는다
    assert claude_quota.fetch_usage(now) is None
    assert calls == []  # 토큰이 없으면 부르지도 않는다
    creds(keychain=oauth("old", expires_in=60), file=oauth("newer", expires_in=7200))  # 더 늦게 만료되는 쪽
    assert claude_quota.read_token(now) == "newer"
    creds(file={"claudeAiOauth": "broken"})
    assert claude_quota.read_token(now) is None
    assert quota_lines([], now, None) is None  # board도 조회도 없으면 줄 없음


def test_cache(monkeypatch):
    # 화면을 열 때마다 부르지 않는다 — 성공·실패 모두 USAGE_TTL 동안 기억
    calls = []
    monkeypatch.setattr(claude_quota, "fetch_usage", lambda now: calls.append(now) or None)
    monkeypatch.setitem(claude_quota._cache, "at", 0.0)
    assert real_oauth_usage() is None and real_oauth_usage() is None
    assert len(calls) == 1
    monkeypatch.setitem(claude_quota._cache, "at", time.time() - claude_quota.USAGE_TTL - 1)
    real_oauth_usage()
    assert len(calls) == 2
