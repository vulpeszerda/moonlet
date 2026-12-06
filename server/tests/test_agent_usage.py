"""AI 사용량(admin.usage — 지시 LEADER-895·897, 시안 UX-236). 진짜 CLI·토큰은 conftest가 막고, 여기서 가짜 명령·응답을 만든다."""

import json
import sys
import time
from datetime import datetime

import httpx
import pytest

from moonlet_server import agent_usage as au
from moonlet_server import claude_quota
from moonlet_server.claude_login import ClaudeLoginManager, ClaudeStatus
from moonlet_server.ui.screens import usage as usage_screen

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)

V28, V27 = {"X-Moonlet-UI": "28"}, {"X-Moonlet-UI": "27"}

# 가짜 brew·npm·grok: 받은 명령을 calls.log에 남기고, 업데이트는 가짜 설치 폴더의 버전만 바꾼다.
FAKE = r'''
import json, os, sys
from pathlib import Path
root = Path(os.environ["FAKE_CLI_ROOT"])
tool, args = Path(sys.argv[0]).name, sys.argv[1:]
with open(root / "calls.log", "a") as f:
    f.write(json.dumps([tool, *args]) + "\n")
if tool == "npm" and args[0] == "view":
    print({"@openai/codex": "0.169.1", "@moonshot-ai/kimi-code": "2.5.2", "opencode-ai": "1.19.6"}[args[1]])
elif tool == "npm" and args[:2] == ["install", "-g"]:
    if (root / "npm-fails").exists():
        print("npm error code EACCES\nnpm error path /opt/homebrew/lib/node_modules\nnpm error permission denied", file=sys.stderr)
        sys.exit(243)
    pkg = args[2].rsplit("@", 1)[0]
    p = root / "node_modules" / pkg / "package.json"
    p.write_text(json.dumps({"version": {"@openai/codex": "0.169.1", "opencode-ai": "1.19.6"}[pkg]}))
    print(f"changed 1 package in 3s")
elif tool == "brew" and args[0] == "info":
    print(json.dumps({"casks": [{"token": "claude-code@latest", "version": "2.1.326"}]}))
elif tool == "brew" and args[0] == "upgrade":
    new = root / "Caskroom" / "claude-code@latest" / "2.1.326"
    new.mkdir(parents=True)
    (new / "claude").write_text("")
    (root / "claude").unlink()
    (root / "claude").symlink_to(new / "claude")
'''


@pytest.fixture
def fake_clis(monkeypatch, tmp_path):
    root = tmp_path / "fake-cli"
    root.mkdir()
    monkeypatch.setenv("FAKE_CLI_ROOT", str(root))
    for tool in ("brew", "npm"):
        (root / tool).write_text(f"#!{sys.executable}\n{FAKE}")
        (root / tool).chmod(0o755)
    for pkg, v in (("@openai/codex", "0.166.0"), ("@moonshot-ai/kimi-code", "2.5.2"), ("opencode-ai", "1.19.5")):
        (root / "node_modules" / pkg).mkdir(parents=True)
        (root / "node_modules" / pkg / "package.json").write_text(json.dumps({"name": pkg, "version": v}))
    cask = root / "Caskroom" / "claude-code@latest" / "2.1.281"
    cask.mkdir(parents=True)
    (cask / "claude").write_text("")
    (root / "claude").symlink_to(cask / "claude")
    grok_real = root / "downloads" / "grok-1.0.88-macos-aarch64"
    grok_real.parent.mkdir()
    grok_real.write_text("#!/bin/sh\necho 'Checking for updates...'\necho 'error: could not reach update server' >&2\nexit 1\n")
    grok_real.chmod(0o755)
    (root / "grok").symlink_to(grok_real)
    monkeypatch.setattr(au, "BREW", str(root / "brew"))
    monkeypatch.setattr(au, "NPM", str(root / "npm"))
    monkeypatch.setattr(au, "NPM_ROOT", root / "node_modules")
    monkeypatch.setattr(au, "CLAUDE", str(root / "claude"))
    monkeypatch.setattr(au, "GROK", str(root / "grok"))
    return root


def calls(root) -> list[list[str]]:
    log = root / "calls.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def responses(monkeypatch, table: dict):
    """URL → (상태, 본문). 받은 요청 머리를 남긴다."""
    seen = []

    def get(url, timeout, headers):
        seen.append((url, headers))
        status, body = table[url]
        return httpx.Response(status, json=body)
    monkeypatch.setattr(au, "http_get", get)
    return seen


def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


def texts(node) -> list[str]:
    return [n["text"] for n in walk(node) if n.get("type") == "text"]


def screen(client, headers, version=V28):
    r = client.post("/api/ui/screen", json={"route": "admin.usage", "params": {}}, headers=headers | version)
    assert r.status_code == 200, r.text
    return r.json()


def act(client, headers, name, version=V28, **args):
    r = client.post("/api/ui/action", json={"route": "admin.usage", "params": {}, "action": name, "args": args, "form": {}},
                    headers=headers | version)
    assert r.status_code == 200, r.text
    return r.json()["effects"]


# ---- 글 모양 ----


def test_reset_text_within_hour_day_and_beyond():
    now = datetime(2026, 11, 18, 13, 27, tzinfo=claude_quota.KST).timestamp()
    assert usage_screen.reset_text(now + 2 * 3600 + 13 * 60, now) == "2시간 13분 뒤 초기화 (15:40)"
    assert usage_screen.reset_text(now + 42 * 60, now) == "42분 뒤 초기화 (14:09)"
    # 하루 넘으면 날짜·요일까지(2026-11-21은 토요일)
    assert usage_screen.reset_text(now + 2 * 86400 + 19 * 3600 + 33 * 60, now) == "2일 19시간 뒤 초기화 (11/21 토 09:00)"


def test_bar_color_by_used():
    # 쓴 ≤50 초록 · 51~80 주황 · >80 빨강 — 남은 % 기준(50/20)이던 때와 같은 상태면 같은 색(LEADER-916)
    assert [usage_screen.bar_color(u) for u in (0, 50, 51, 80, 81, 100)] == ["success", "success", "warning", "warning", "danger", "danger"]


# ---- 한도 ----


def test_codex_reads_token_and_used_percent(monkeypatch, tmp_path, caplog):
    home = tmp_path / ".codex"
    home.mkdir()
    (home / "auth.json").write_text(json.dumps({"tokens": {"access_token": "secret-codex-token", "account_id": "acc-1"}}))
    seen = responses(monkeypatch, {au.CODEX_USAGE_URL: (200, {"rate_limit": {
        "primary_window": {"used_percent": 0, "reset_after_seconds": 3600},
        "secondary_window": {"used_percent": 64, "reset_at": 1795000000},
    }})})
    q = au.codex(home)
    assert q["fail"] is None
    assert [(w["name"], w["used"]) for w in q["windows"]] == [("5시간 세션", 0), ("이번 주", 64)]
    assert q["windows"][1]["resets_at"] == 1795000000
    assert seen[0][1]["ChatGPT-Account-Id"] == "acc-1"
    # 401 → 로그인 만료, 그 밖 → 받지 못함. 토큰은 로그에 없다
    responses(monkeypatch, {au.CODEX_USAGE_URL: (401, {"error": "expired"})})
    assert au.codex(home)["fail"] == au.LOGIN
    responses(monkeypatch, {au.CODEX_USAGE_URL: (502, {})})
    assert au.codex(home)["fail"] == au.OTHER
    responses(monkeypatch, {au.CODEX_USAGE_URL: (200, {"something": "else"})})
    assert au.codex(home)["fail"] == au.OTHER
    assert "secret-codex-token" not in caplog.text
    assert au.codex(tmp_path / "nothing")["fail"] == au.LOGIN


def test_kimi_expired_token_is_login_without_calling(monkeypatch, tmp_path):
    home = tmp_path / ".kimi-code"
    (home / "credentials").mkdir(parents=True)
    cred = home / "credentials" / "kimi-code.json"
    cred.write_text(json.dumps({"access_token": "secret-kimi", "expires_at": time.time() - 3.7 * 86400}))
    responses(monkeypatch, {})  # 부르면 KeyError → 받지 못함으로 바뀌어 아래가 깨진다
    assert au.kimi(home)["fail"] == au.LOGIN
    # 밀리초로 와도 같다
    cred.write_text(json.dumps({"access_token": "secret-kimi", "expires_at": (time.time() + 3600) * 1000}))
    responses(monkeypatch, {au.KIMI_USAGE_URL: (200, {"usages": {
        "limit_5h": {"used_ratio": 0.25, "reset_time": "2026-11-18T06:40:00Z"},
        "limit_7d": {"used_ratio": 0.9, "reset_time": "2026-11-21T00:00:00Z"},
    }})})
    q = au.kimi(home)
    assert [(w["name"], w["used"]) for w in q["windows"]] == [("5시간 세션", 25), ("이번 주", 90)]
    # 직접 본 적 없는 응답이라, 다른 모양이면 받지 못함(숫자를 지어내지 않는다)
    responses(monkeypatch, {au.KIMI_USAGE_URL: (200, {"usages": [{"scope": "5h", "used": 3}]})})
    assert au.kimi(home)["fail"] == au.OTHER
    responses(monkeypatch, {au.KIMI_USAGE_URL: (401, {})})
    assert au.kimi(home)["fail"] == au.LOGIN


def test_claude_uses_same_numbers_as_tf_home(monkeypatch):
    now = time.time()
    lines = claude_quota.quota_lines([], now=now, usage={
        "five_hour": {"utilization": 0.37, "resets_at": now + 3600, "at": now},
        "seven_day": {"utilization": 0.5, "resets_at": now + 3 * 86400, "at": now},
    })
    monkeypatch.setattr(claude_quota, "read_quota", lambda settings, cli: lines)
    q = au.claude(None, None, True)
    # tf 홈 줄("5시간 세션 37% 사용 · …")과 같은 쓴 %
    assert [l["label"].split(" · ")[0] for l in lines["lines"]] == ["5시간 세션 37% 사용", "이번 주 50% 사용"]
    assert [(w["name"], w["used"]) for w in q["windows"]] == [("5시간 세션", 37), ("이번 주", 50)]
    assert au.claude(None, None, False)["fail"] == au.LOGIN
    monkeypatch.setattr(claude_quota, "read_quota", lambda settings, cli: None)
    assert au.claude(None, None, True)["fail"] == au.OTHER


# ---- 버전 ----


def test_versions_from_files_and_latest_from_fake_commands(fake_clis):
    v = {c.key: au.version(c) for c in au.CLIS}
    assert {k: (x["current"], x["latest"], x["state"]) for k, x in v.items()} == {
        "claude": ("2.1.281", "2.1.326", "new"),
        "codex": ("0.166.0", "0.169.1", "new"),
        "kimi": ("2.5.2", "2.5.2", "latest"),
        "opencode": ("1.19.5", "1.19.6", "new"),
        "grok": ("1.0.88", None, "unknown"),
    }
    assert usage_screen.version_label(v["claude"], named=False) == "버전 2.1.281 · 새 버전 2.1.326"
    assert usage_screen.version_label(v["kimi"], named=False) == "버전 2.5.2 · 최신"
    assert usage_screen.version_label(v["grok"], named=True) == "1.0.88 · 최신 확인 안 됨"
    assert usage_screen.version_label(v["opencode"], named=True) == "1.19.5 · 새 1.19.6"
    # 최신 조회는 기억한다 — 다시 물어도 명령을 또 띄우지 않는다
    n = len(calls(fake_clis))
    au.version(au.CLI_BY_KEY["codex"])
    assert len(calls(fake_clis)) == n
    assert ["brew", "info", "--json=v2", "--cask", "claude-code@latest"] in calls(fake_clis)


# ---- 화면 ----


def _with_quota(monkeypatch, codex_status=200, logged_in=True):
    now = time.time()
    monkeypatch.setattr(claude_quota, "read_quota", lambda settings, cli: claude_quota.quota_lines([], now=now, usage={
        "five_hour": {"utilization": 0.37, "resets_at": now + 2 * 3600 + 13 * 60 + 30, "at": now},
        "seven_day": {"utilization": 0.85, "resets_at": now + 2 * 86400 + 19 * 3600 + 30, "at": now}}))
    monkeypatch.setattr(ClaudeLoginManager, "status_now", lambda self: ClaudeStatus(logged_in))
    monkeypatch.setattr(au, "codex", lambda: au.quota([au.window("5시간 세션", 0, now + 3600), au.window("이번 주", 64, now + 86400 * 4)])
                        if codex_status == 200 else au.quota(fail=au.LOGIN))
    monkeypatch.setattr(au, "kimi", lambda: au.quota(fail=au.LOGIN))  # 이 맥의 지금처럼 Kimi 토큰 만료


def test_screen_cards_bars_and_versions(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    data = screen(client, owner)
    assert data["title"] == "AI 사용량" and data["bg"] == "bg_grouped"
    cards = [n for n in data["body"] if n["type"] == "card"]
    assert [texts(c)[0] for c in cards] == ["Claude", "Codex", "Kimi Code", "한도 조회가 안 되는 에이전트"]
    claude, codex, kimi, rest = cards
    # 숫자·막대는 쓴 %(100 = 다 씀, 막대는 쓴 만큼 참 — LEADER-916)
    assert texts(claude)[1:] == ["5시간 세션", "37% 사용", "2시간 13분 뒤 초기화 (" + texts(claude)[3][-6:],
                                 "이번 주", "85% 사용", texts(claude)[6], "브리핑 기사 모음에 쓰는 중",
                                 "자동 실행 토큰", "없음", "브리핑·그리핀은 터미널 로그인으로 실행", "버전 2.1.281 · 새 버전 2.1.326"]
    # 자동 실행 토큰 줄은 Claude 카드에만(UX-386)
    assert not [c for c in (codex, kimi, rest) if "자동 실행 토큰" in texts(c)]
    assert texts(claude)[6].startswith("2일 19시간 뒤 초기화 (")
    bars = [n for n in walk(claude) if n.get("type") == "progress"]
    assert [(b["value"], b["color"], b["variant"]) for b in bars] == [(0.37, "success", "linear"), (0.85, "danger", "linear")]
    assert [b["value"] for b in walk(codex) if b.get("type") == "progress"] == [0.0, 0.64]
    # 로그인이 멀쩡하면 Claude 카드에 로그인 버튼이 없다(⋮에만)
    assert not [b for b in walk(claude) if b.get("type") == "button" and b["label"] == "Claude 다시 로그인"]
    # Kimi 토큰 만료 — 오류 화면이 아니라 카드 안 한 줄
    assert texts(kimi)[1] == "로그인 만료 — 한도를 받지 못함"
    assert "버전 2.5.2 · 최신" in texts(kimi) and not [b for b in walk(kimi) if b.get("type") == "button"]
    assert texts(rest) == ["한도 조회가 안 되는 에이전트", "OpenCode", "1.19.5 · 새 1.19.6", "grok", "1.0.88 · 최신 확인 안 됨"]
    update = [b for b in walk(rest) if b.get("type") == "button"]
    assert [(b["label"], b["variant"], b["action"]["args"]["a"]) for b in update] == [("업데이트", "text", "opencode"), ("업데이트", "text", "grok")]
    assert update[0]["action"]["confirm"] == "맥의 OpenCode를 1.19.6으로 업데이트할까요?"
    assert update[1]["action"]["confirm"] == "맥의 grok을 최신 버전으로 업데이트할까요?"
    claude_update = next(b for b in walk(claude) if b.get("type") == "button" and b["label"] == "업데이트")
    assert claude_update["action"]["confirm"] == "맥의 Claude Code를 2.1.326으로 업데이트할까요?"
    # ⋮ 하나: 새로고침 · Claude 다시 로그인(렌더러 28 → 앱 화면, 27 → 옛 'Claude' 메뉴)
    (more,) = data["actions"]
    assert more["type"] == "icon_button" and more["action"]["type"] == "sheet"
    items = {n["headline"]: n["action"] for n in walk(more) if n.get("type") == "list_item"}
    assert items["새로고침"] == {"type": "call", "name": "refresh", "args": {}}
    assert items["Claude 다시 로그인"] == {"type": "navigate", "route": "admin.usage/claude", "params": {}}
    old = screen(client, owner, V27)
    assert {n["headline"]: n["action"] for n in walk(old["actions"]) if n.get("type") == "list_item"}["Claude 다시 로그인"] == \
        {"type": "open_menu", "key": "admin.claude"}
    assert not [c for c in calls(fake_clis) if c[:2] in (["npm", "install"], ["brew", "upgrade"])]


def test_claude_logged_out_shows_big_login_button(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch, logged_in=False)
    owner = login(client, OWNER)
    claude = screen(client, owner)["body"][0]
    assert texts(claude)[1] == "로그인 만료 — 한도를 받지 못함"
    (btn,) = [b for b in walk(claude) if b.get("type") == "button" and b["label"] == "Claude 다시 로그인"]
    assert btn["variant"] == "tonal" and btn["width"] == "fill" and btn["action"]["route"] == "admin.usage/claude"


def test_token_line_states_and_boundaries(tmp_path):
    """자동 실행 토큰 줄(UX-386): 다섯 상태의 오른쪽 글·색·아래 줄. 만료 = 쓴 날(KST) + 365일, 남은 31일 muted · 30일 warning · 0일↓ danger."""
    day = 86400
    now = datetime(2026, 12, 6, 10, 0, tzinfo=claude_quota.KST).timestamp()
    line = usage_screen.token_line
    assert line("missing", None, now) == ("없음", "text_muted", "브리핑·그리핀은 터미널 로그인으로 실행")
    assert line("unreadable", None, now) == ("확인 못 함", "text_muted", None)
    written = datetime(2026, 12, 5, 23, 30, tzinfo=claude_quota.KST).timestamp()  # 만료 2027-12-05
    assert line("present", written, now) == ("2027-12-05까지", "text_muted", None)
    assert line("present", now - 334 * day, now) == ("2027-01-06까지", "text_muted", None)  # 남은 31일
    assert line("present", now - 335 * day, now) == ("30일 뒤 만료 (01/05)", "warning", None)
    assert line("present", now - 364 * day, now) == ("1일 뒤 만료 (12/07)", "warning", None)
    expired = ("만료됨", "danger", "브리핑·그리핀이 멈출 수 있어요")
    assert line("present", now - 365 * day, now) == expired  # 만료일 당일 = 남은 0일
    assert line("present", now - 400 * day, now) == expired


def _token_texts(client, owner, token_file, content: str | None, mode: int | None = None):
    if content is not None:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(content)
        if mode is not None:
            token_file.chmod(mode)
    claude = screen(client, owner)["body"][0]
    rows = [n for n in walk(claude) if n.get("type") == "row" and texts(n)[:1] == ["자동 실행 토큰"]]
    assert len(rows) == 1
    return claude, rows[0]


def test_token_row_on_screen_and_secret_never_shown(client, fake_clis, monkeypatch):
    """화면에서 상태별 줄과 색 — 토큰 원문은 화면 어디에도 없다. 파일을 못 읽으면 '확인 못 함'."""
    import os
    from pathlib import Path
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    token_file = Path(os.environ["MOONLET_CLAUDE_TOKEN_FILE"])
    claude, row = _token_texts(client, owner, token_file, None)
    assert [(n["text"], n.get("color")) for n in walk(row) if n.get("type") == "text"][1] == ("없음", "text_muted")
    assert row["arrange"] == "space_between" and row["align"] == "center" and row["width"] == "fill"
    # 줄 순서: 브리핑 줄 → 자동 실행 토큰 → 버전
    t = texts(claude)
    assert t.index("브리핑 기사 모음에 쓰는 중") < t.index("자동 실행 토큰") < t.index("버전 2.1.281 · 새 버전 2.1.326")
    claude, row = _token_texts(client, owner, token_file, "sk-ant-oat01-secret-value\n")
    right = [n for n in walk(row) if n.get("type") == "text"][1]
    assert right["text"].endswith("까지") and right["color"] == "text_muted"
    assert "sk-ant-oat01-secret-value" not in json.dumps(claude)
    # 빈 파일은 없음과 같다
    _, row = _token_texts(client, owner, token_file, "\n")
    assert texts(row)[1] == "없음"
    # 권한으로 못 읽음
    _, row = _token_texts(client, owner, token_file, "sk-ant-oat01-x", mode=0o000)
    try:
        if os.access(token_file, os.R_OK):  # root로 돌면 권한을 무시한다
            pytest.skip("권한을 무시하는 실행 환경")
        assert texts(row)[1] == "확인 못 함"
    finally:
        token_file.chmod(0o600)


def test_token_button_label_states_and_boundaries():
    """UX-387 2-1: 없음 → 만들기 · 30일 이하·만료 → 다시 만들기 · 31일↑·확인 못 함 → 버튼 없음(⋮에만)."""
    day = 86400
    now = datetime(2026, 12, 6, 10, 0, tzinfo=claude_quota.KST).timestamp()
    label = usage_screen.token_button_label
    assert label("missing", None, now) == "자동 실행 토큰 만들기"
    assert label("unreadable", None, now) is None
    assert label("present", now - 334 * day, now) is None  # 남은 31일
    assert label("present", now - 335 * day, now) == "자동 실행 토큰 다시 만들기"  # 남은 30일
    assert label("present", now - 365 * day, now) == "자동 실행 토큰 다시 만들기"  # 만료
    assert label("present", now, now) is None


def _token_buttons(claude):
    return [b for b in walk(claude) if b.get("type") == "button" and "자동 실행 토큰" in b["label"]]


def _menu_token_item(data):
    (more,) = data["actions"]
    return next(n for n in walk(more) if n.get("type") == "list_item" and n["headline"] == "자동 실행 토큰 만들기")


def test_token_button_and_menu_on_screen(client, fake_clis, monkeypatch):
    """카드: 토큰 줄 바로 아래 큰 버튼(조건부) · ⋮: 늘 '자동 실행 토큰 만들기', 토큰이 있으면 확인 창(UX-387)."""
    import os
    from pathlib import Path
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    token_file = Path(os.environ["MOONLET_CLAUDE_TOKEN_FILE"])
    data = screen(client, owner)
    claude = data["body"][0]
    (btn,) = _token_buttons(claude)
    assert (btn["label"], btn["variant"], btn["width"], btn["action"]) == \
        ("자동 실행 토큰 만들기", "tonal", "fill", {"type": "call", "name": "token_start", "args": {}})
    assert btn["icon"]  # key 아이콘(다시 로그인 버튼과 같은 모양)
    # 카드 순서: 토큰 줄 → 버튼 → 버전 줄
    order = [n.get("text") or n.get("label") for n in walk(claude) if n.get("type") in ("text", "button")]
    assert order.index("없음") < order.index("자동 실행 토큰 만들기") < order.index("버전 2.1.281 · 새 버전 2.1.326")
    item = _menu_token_item(data)
    assert item["action"] == {"type": "call", "name": "token_start", "args": {}}  # 토큰이 없으면 확인 창 없이
    heads = [n["headline"] for n in walk(data["actions"]) if n.get("type") == "list_item"]
    assert heads == ["새로고침", "Claude 다시 로그인", "자동 실행 토큰 만들기"]

    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text("sk-ant-oat01-x")
    data = screen(client, owner)
    assert not _token_buttons(data["body"][0])  # 365일 남음 — ⋮에만
    assert _menu_token_item(data)["action"]["confirm"] == "자동 실행 토큰을 새로 만들까요? 지금 토큰은 새 토큰으로 바뀌어요"

    for days, want in ((334, None), (335, "자동 실행 토큰 다시 만들기"), (400, "자동 실행 토큰 다시 만들기")):
        t = time.time() - days * 86400
        os.utime(token_file, (t, t))
        got = [b["label"] for b in _token_buttons(screen(client, owner)["body"][0])]
        assert got == ([want] if want else []), days


def test_token_waiting_shows_code_field_instead_of_button(client, fake_clis, monkeypatch):
    """setup-token이 기다리는 중이면 버튼 대신 안내 글 · 인증 코드 칸 · [코드 보내기][취소][승인 페이지 열기](UX-387 2-3)."""
    from types import SimpleNamespace
    _with_quota(monkeypatch, logged_in=False)  # 다시 로그인 버튼과 함께 떠도 순서대로
    url = "https://claude.ai/oauth/authorize?abc"
    expires = datetime(2026, 12, 6, 14, 37, tzinfo=claude_quota.KST).timestamp()
    monkeypatch.setattr(ClaudeLoginManager, "pending_of",
                        lambda self, kind: SimpleNamespace(url=url, expires_at=expires) if kind == "setup-token" else None)
    owner = login(client, OWNER)
    claude = screen(client, owner)["body"][0]
    assert not _token_buttons(claude)
    t = texts(claude)
    hint = "Claude 승인 페이지에서 승인하고, 나온 코드를 붙여 넣어 주세요 (14:37까지)"
    assert t.index("없음") < t.index(hint) < t.index("버전 2.1.281 · 새 버전 2.1.326")
    (field,) = [n for n in walk(claude) if n.get("type") == "text_field"]
    assert (field["id"], field["label"], field["submit"]) == ("token_code", "인증 코드", {"type": "call", "name": "token_code", "args": {}})
    (buttons,) = [n for n in walk(claude) if n.get("type") == "row" and n.get("wrap")]
    got = [(b["label"], b.get("variant"), b["action"]) for b in buttons["children"]]
    assert got == [("코드 보내기", None, {"type": "call", "name": "token_code", "args": {}}),
                   ("취소", "text", {"type": "call", "name": "token_cancel", "args": {}}),
                   ("승인 페이지 열기", "text", {"type": "open_url", "url": url})]
    labels = [b["label"] for b in walk(claude) if b.get("type") == "button"]
    assert labels.index("Claude 다시 로그인") < labels.index("코드 보내기")


def test_login_expired_line_says_terminal_only_when_token_file_exists(client, fake_clis, monkeypatch):
    """한도 줄의 로그인 만료 문구: 토큰 파일이 있으면 '터미널 로그인 만료', 없으면 그대로(UX-386). 버튼은 둘 다 그대로."""
    import os
    from pathlib import Path
    _with_quota(monkeypatch, logged_in=False)
    owner = login(client, OWNER)
    claude = screen(client, owner)["body"][0]
    assert texts(claude)[1] == "로그인 만료 — 한도를 받지 못함"
    token_file = Path(os.environ["MOONLET_CLAUDE_TOKEN_FILE"])
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text("sk-ant-oat01-x")
    data = screen(client, owner)
    claude, kimi = data["body"][0], data["body"][2]
    assert texts(claude)[1] == "터미널 로그인 만료 — 한도를 받지 못함"
    assert [b["label"] for b in walk(claude) if b.get("type") == "button"][0] == "Claude 다시 로그인"
    assert texts(kimi)[1] == "로그인 만료 — 한도를 받지 못함"  # 다른 카드는 그대로


def test_owner_only_and_menu_replaces_claude_on_new_app(client):
    owner = login(client, OWNER)
    menus = lambda h: [m["key"] for m in client.get("/api/me", headers=h).json()["menus"]]  # noqa: E731
    assert "admin.usage" in menus(owner) and "admin.claude" in menus(owner)  # 옛 앱: 로그인 길이 남는다
    new = menus(owner | V28)
    assert "admin.usage" in new and "admin.claude" not in new
    assert new.index("admin.usage") == new.index("admin.secrets") - 1  # 'Claude'가 있던 자리
    # 권한은 그대로 — 새 앱에서도 Claude 로그인 API는 집주인에게 열려 있다
    me = client.get("/api/me", headers=owner | V28).json()
    assert "admin.claude" in me["permissions"]
    # 가족에게는 둘 다 없고, 역할로도 줄 수 없다
    client.post("/api/admin/members", json={"email": "mate@example.com", "role_key": "captain"}, headers=owner)
    mate = login(client, "mate@example.com")
    assert not {"admin.usage", "admin.claude"} & set(menus(mate) + menus(mate | V28))
    assert "admin.usage" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    r = client.post("/api/ui/screen", json={"route": "admin.usage", "params": {}}, headers=mate | V28)
    assert r.status_code == 403


# ---- 업데이트 ----


def test_update_runs_fake_command_and_toasts_new_version(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    monkeypatch.setattr(client.app.state.cc, "sessions", lambda **k: [])
    effects = act(client, owner, "update", a="codex")
    assert effects == [{"type": "toast", "message": "Codex 0.169.1로 업데이트했어요"}, {"type": "reload"}]
    assert ["npm", "install", "-g", "@openai/codex@latest"] in calls(fake_clis)
    codex = screen(client, owner)["body"][1]
    assert "버전 0.169.1 · 최신" in texts(codex)
    effects = act(client, owner, "update", a="claude")
    assert effects[0] == {"type": "toast", "message": "Claude Code 2.1.326으로 업데이트했어요"}
    assert ["brew", "upgrade", "--cask", "claude-code@latest"] in calls(fake_clis)
    assert "버전 2.1.326 · 최신" in texts(screen(client, owner)["body"][0])


def test_update_failure_shows_output_tail_in_card(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    monkeypatch.setattr(client.app.state.cc, "sessions", lambda **k: [])
    (fake_clis / "npm-fails").write_text("")
    effects = act(client, owner, "update", a="opencode")
    assert effects[0]["type"] == "render"
    rest = effects[0]["screen"]["body"][3]
    (fail,) = [n for n in walk(rest) if n.get("type") == "text" and n.get("color") == "danger"]
    assert fail["style"] == "body_small" and fail["text"].endswith("npm error permission denied")
    # grok: 자체 update 명령이 실패하면 그 출력
    act(client, owner, "update", a="grok")
    rest = screen(client, owner)["body"][3]
    assert "error: could not reach update server" in [n["text"] for n in walk(rest) if n.get("color") == "danger"][-1]


# ---- 업데이트 대기(LEADER-912, UX-238) ----


class Turns:
    """가짜 엔진 턴: backend → 도는 세션 수(running으로). 받은 질문을 남긴다."""

    def __init__(self, monkeypatch, client, **busy):
        self.busy, self.asked = busy, []
        monkeypatch.setattr(client.app.state.cc, "sessions", self)

    def __call__(self, **k):
        self.asked.append(k)
        # 엔진처럼 griffin 목록 기본(menu 없음)만 세션을 준다 — 롤플레이 목록(menu=roleplay, AR-64)은 test_roleplay_menu가 본다
        return [{"id": i} for i in range(self.busy.get(k["backend"], 0))] \
            if k["status"] == "running" and k["scope"] == "griffin" and not k.get("menu") else []


def version_line(card_node, key) -> tuple[list, list]:
    """그 카드의 (버튼 [(글, 동작 이름)], 버전 줄 아래 한 줄 [(색, 글)])."""
    buttons = [(b["label"], b["action"]["name"]) for b in walk(card_node) if b.get("type") == "button" and b["action"].get("args", {}).get("a") == key]
    # 버전 글(" · ")·초기화 시각 글·자동 실행 토큰 줄(시험에서는 늘 "없음", UX-386)을 뺀 작은 글
    lines = [(n["color"], n["text"]) for n in walk(card_node) if n.get("type") == "text" and n.get("style") == "body_small"
             and " · " not in n["text"] and "초기화" not in n["text"] and "브리핑" not in n["text"] and n["text"] != "없음"]
    return buttons, lines


def test_update_waits_while_turns_then_runs_when_they_end(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    q = client.app.state.agent_updates
    turns = Turns(monkeypatch, client, codex=1)
    assert act(client, owner, "update", a="codex") == [{"type": "toast", "message": "대화가 끝나면 자동으로 업데이트해요"}, {"type": "reload"}]
    assert not [c for c in calls(fake_clis) if c[:2] == ["npm", "install"]]
    assert {(k["status"], k["scope"]) for k in turns.asked} == {("running", "griffin"), ("queued", "griffin"),
                                                                ("running", "tf_module"), ("queued", "tf_module"),
                                                                ("running", "nova"), ("queued", "nova")}  # 노바 대화도 센다(LEADER-889)
    rec = q.get("codex")
    assert rec["state"] == "waiting" and 1799 <= rec["until"] - time.time() <= 1800
    codex = screen(client, owner)["body"][1]
    until = datetime.fromtimestamp(rec["until"], usage_screen.KST).strftime("%H:%M")
    assert version_line(codex, "codex") == ([("취소", "cancel_update")],
                                            [("info", f"업데이트 대기 중 — 도는 대화 1개가 끝나면 자동으로 해요 ({until}까지)")])
    assert "버전 0.166.0 · 새 버전 0.169.1" in texts(codex)  # 왼쪽 버전 글은 그대로
    # 턴이 남아 있으면 확인해도 돌리지 않는다
    assert q.tick() == []
    assert not [c for c in calls(fake_clis) if c[:2] == ["npm", "install"]]
    # 대화가 끝나면 다음 확인에서 돈다
    turns.busy = {}
    ((key, done),) = q.tick()
    assert key == "codex" and done["state"] == "done" and done["new"] == "0.169.1"
    assert ["npm", "install", "-g", "@openai/codex@latest"] in calls(fake_clis)
    codex = screen(client, owner)["body"][1]
    at = datetime.fromtimestamp(done["at"], usage_screen.KST).strftime("%H:%M")
    assert "버전 0.169.1 · 최신" in texts(codex)
    assert version_line(codex, "codex") == ([], [("text_muted", f"{at} 자동 업데이트함 (새 버전 0.169.1)")])
    # 다음 요청(바로 돈 업데이트)은 지난 결과 줄을 지운다
    act(client, owner, "update", a="codex")
    assert q.get("codex") is None


def test_grok_does_not_wait_and_unknown_agent_is_refused(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    Turns(monkeypatch, client, grok=3)
    assert act(client, owner, "update", a="grok")[0]["type"] == "render"  # 옛 파일이 남는 grok은 바로 돈다(가짜는 실패)
    assert client.app.state.agent_updates.get("grok") is None
    with pytest.raises(AssertionError):
        act(client, owner, "update", a="nobody")
    with pytest.raises(AssertionError):
        act(client, owner, "cancel_update", a="nobody")


def test_cancel_pending_update(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    turns = Turns(monkeypatch, client, opencode=2)
    act(client, owner, "update", a="opencode")
    rest = screen(client, owner)["body"][3]
    buttons, lines = version_line(rest, "opencode")
    assert buttons == [("취소", "cancel_update")] and lines[0][1].startswith("업데이트 대기 중 — 도는 대화 2개가")
    assert act(client, owner, "cancel_update", a="opencode") == [{"type": "toast", "message": "업데이트 대기를 취소했어요"}, {"type": "reload"}]
    assert version_line(screen(client, owner)["body"][3], "opencode") == ([("업데이트", "update")], [])
    turns.busy = {}
    assert client.app.state.agent_updates.tick() == []
    assert not [c for c in calls(fake_clis) if c[:2] == ["npm", "install"]]
    # 대기 중이 아니면 취소할 것이 없다 — 다시 그리기만
    assert act(client, owner, "cancel_update", a="opencode") == [{"type": "reload"}]


def test_pending_update_gives_up_after_30_minutes(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    q = client.app.state.agent_updates
    now = [time.time()]
    monkeypatch.setattr(q, "clock", lambda: now[0])
    Turns(monkeypatch, client, claude=1)
    act(client, owner, "update", a="claude")
    now[0] += 29 * 60
    assert q.tick() == []
    now[0] += 61
    ((key, rec),) = q.tick()
    assert key == "claude" and rec["state"] == "expired"
    assert not [c for c in calls(fake_clis) if c[:2] == ["brew", "upgrade"]]
    claude = screen(client, owner)["body"][0]
    assert version_line(claude, "claude") == ([("업데이트", "update")],
                                              [("text_muted", "30분 동안 대화가 끝나지 않아 업데이트하지 않았어요 — 다시 눌러 주세요")])
    # 하루가 지나면 끝난 줄은 사라진다
    now[0] += 24 * 3600 + 1
    assert q.get("claude") is None


def test_auto_update_failure_line(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    q = client.app.state.agent_updates
    turns = Turns(monkeypatch, client, opencode=1)
    act(client, owner, "update", a="opencode")
    (fake_clis / "npm-fails").write_text("")
    turns.busy = {}
    ((_, rec),) = q.tick()
    assert rec["state"] == "failed"
    at = datetime.fromtimestamp(rec["at"], usage_screen.KST).strftime("%H:%M")
    buttons, lines = version_line(screen(client, owner)["body"][3], "opencode")
    assert buttons == [("업데이트", "update")]
    ((color, line),) = lines  # 실패 출력은 한 번만(자동 업데이트 실패 줄 안에)
    assert color == "danger" and line.startswith(f"{at} 자동 업데이트 실패\n") and line.endswith("npm error permission denied")


def test_pending_survives_restart_and_running_becomes_cut(client, fake_clis, monkeypatch):
    from moonlet_server.agent_updates import AgentUpdates

    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    q = client.app.state.agent_updates
    Turns(monkeypatch, client, codex=1, kimi=1)
    act(client, owner, "update", a="codex")
    until = q.get("codex")["until"]
    q._set("kimi", {"state": "running", "until": until})  # 업데이트를 돌리던 중 서버가 꺼졌다
    again = AgentUpdates(q.path, client.app.state.cc)
    assert again.get("codex") == {"state": "waiting", "until": until}  # 남은 기한으로 이어 기다린다
    assert again.get("kimi")["state"] == "cut"
    monkeypatch.setattr(client.app.state, "agent_updates", again)
    kimi = screen(client, owner)["body"][2]
    assert version_line(kimi, "kimi") == ([("업데이트", "update")],
                                          [("danger", "서버가 다시 시작돼 업데이트가 끊겼어요 — 버전을 확인하고 다시 눌러 주세요")])
    assert version_line(screen(client, owner)["body"][1], "codex")[0] == [("취소", "cancel_update")]
    # 저장 파일이 깨졌으면 대기 없이 시작한다(화면은 평소대로)
    q.path.write_text("{깨짐")
    assert AgentUpdates(q.path, client.app.state.cc).get("codex") is None


def test_running_line_and_owner_push(client, fake_clis, monkeypatch):
    import asyncio

    from moonlet_server.agent_updates import AgentUpdates, notice_payload

    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    q = client.app.state.agent_updates
    Turns(monkeypatch, client)
    q._set("codex", {"state": "running", "until": time.time() + 600})
    assert version_line(screen(client, owner)["body"][1], "codex") == ([], [("info", "업데이트 중…")])
    # 대기로 끝난 업데이트는 집주인 안드로이드 기기에만 알림 한 번(누르면 'AI 사용량')
    assert client.put("/api/devices", json={"device_id": "android-0002", "platform": "android", "push_token": "own"},
                      headers=owner).status_code == 204
    client.post("/api/admin/members", json={"email": "mate@example.com", "role_key": "captain"}, headers=owner)
    mate = login(client, "mate@example.com")
    client.put("/api/devices", json={"device_id": "android-0003", "platform": "android", "push_token": "mate"}, headers=mate)
    sent = []

    class Push:
        def submit(self, token, data, label=""):
            sent.append((token, data))
    at = time.time()
    done = {"state": "done", "at": at, "new": "0.169.1"}
    asyncio.run(AgentUpdates(q.path, client.app.state.cc, client.app.state.db, Push())._notify([("codex", done)]))
    hm = datetime.fromtimestamp(at, usage_screen.KST).strftime("%H:%M")
    assert sent == [("own", {"type": "notice", "title": f"Codex {hm} 자동 업데이트함 (새 버전 0.169.1)", "body": "",
                             "menu": "admin.usage", "tag": "agent-update:codex"})]
    assert notice_payload("kimi", {"state": "expired", "at": at})["body"] == "30분 동안 대화가 끝나지 않아 업데이트하지 않았어요 — 다시 눌러 주세요"
    assert notice_payload("opencode", {"state": "failed", "at": at, "tail": "npm error"})["title"] == f"OpenCode {hm} 자동 업데이트 실패"
