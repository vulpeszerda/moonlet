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


def test_bar_color_by_remaining():
    assert [usage_screen.bar_color(r) for r in (100, 50, 49, 20, 19, 0)] == ["success", "success", "warning", "warning", "danger", "danger"]


# ---- 한도 ----


def test_codex_reads_token_and_turns_used_into_remaining(monkeypatch, tmp_path, caplog):
    home = tmp_path / ".codex"
    home.mkdir()
    (home / "auth.json").write_text(json.dumps({"tokens": {"access_token": "secret-codex-token", "account_id": "acc-1"}}))
    seen = responses(monkeypatch, {au.CODEX_USAGE_URL: (200, {"rate_limit": {
        "primary_window": {"used_percent": 0, "reset_after_seconds": 3600},
        "secondary_window": {"used_percent": 64, "reset_at": 1795000000},
    }})})
    q = au.codex(home)
    assert q["fail"] is None
    assert [(w["name"], w["remaining"]) for w in q["windows"]] == [("5시간 세션", 100), ("이번 주", 36)]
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
    assert [(w["name"], w["remaining"]) for w in q["windows"]] == [("5시간 세션", 75), ("이번 주", 10)]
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
    # tf 홈 줄("5시간 세션 63% 남음 · …")과 같은 남은 %
    assert [l["label"].split(" · ")[0] for l in lines["lines"]] == ["5시간 세션 63% 남음", "이번 주 50% 남음"]
    assert [(w["name"], w["remaining"]) for w in q["windows"]] == [("5시간 세션", 63), ("이번 주", 50)]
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
    assert texts(claude)[1:] == ["5시간 세션", "63% 남음", "2시간 13분 뒤 초기화 (" + texts(claude)[3][-6:],
                                 "이번 주", "15% 남음", texts(claude)[6], "버전 2.1.281 · 새 버전 2.1.326"]
    assert texts(claude)[6].startswith("2일 19시간 뒤 초기화 (")
    bars = [n for n in walk(claude) if n.get("type") == "progress"]
    assert [(b["value"], b["color"], b["variant"]) for b in bars] == [(0.63, "success", "linear"), (0.15, "danger", "linear")]
    assert [b["value"] for b in walk(codex) if b.get("type") == "progress"] == [1.0, 0.36]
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
    claude_update = next(b for b in walk(claude) if b.get("type") == "button")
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


def test_update_is_blocked_while_that_agent_has_a_running_turn(client, fake_clis, monkeypatch):
    _with_quota(monkeypatch)
    owner = login(client, OWNER)
    asked = []

    def sessions(**k):
        asked.append(k)
        return [{"id": 7}] if k["backend"] == "kimi" and k["status"] == "running" else []
    monkeypatch.setattr(client.app.state.cc, "sessions", sessions)
    assert act(client, owner, "update", a="kimi") == [{"type": "toast", "message": "Kimi Code로 도는 대화가 끝난 뒤 다시 눌러 주세요"}]
    assert not [c for c in calls(fake_clis) if c[:2] == ["npm", "install"]]
    assert {(k["status"], k["scope"]) for k in asked} <= {("running", "griffin"), ("queued", "griffin"), ("running", "tf_module"),
                                                          ("queued", "tf_module")}
    assert act(client, owner, "update", a="grok")[0]["type"] == "render"  # 다른 에이전트는 막지 않는다(그 대신 grok 가짜는 실패)
    with pytest.raises(AssertionError):
        act(client, owner, "update", a="nobody")
