import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from moonlet_server import claude_login
from moonlet_server.claude_login import _auth_url, merge_credentials
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.security import GoogleIdentity, InvalidToken

OWNER = "owner@example.com"
GOOD_CODE = "goodcode123#state456"

OLD_URL = "https://claude.com/cai/oauth/authorize?code=true&client_id=x&state=abc"
# CLI 2.1.331이 실제로 찍는 꼴(DV-6314, `dvops.py claude-login-probe`로 본 출력 — 토큰 45자는 가짜 값).
NEW_URL = "https://claude.ai/oauth/authorize?Kx3vQ9pL2mN8rT5wY7zA1bC4dE6fG0hJ-kM_nP3qR5sT7"
# 옛 CLI는 "visit: " 뒤에 URL을 같은 줄에, 2.1.331은 다음 줄에 찍는다.
OLD_SEP, NEW_SEP = " ", "\r\n"

# 실제 CLI처럼 OSC 하이퍼링크로 URL을 찍고 PTY에서 코드를 받는 가짜 claude.
FAKE_CLAUDE = r'''
import json, os, sys
state = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "state.json")
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.331 (Claude Code)")
elif args[:2] == ["auth", "status"]:
    logged = os.path.exists(state) or "CLAUDE_CODE_OAUTH_TOKEN" in os.environ  # 진짜 CLI도 이 토큰이 있으면 로그인으로 본다
    print(json.dumps({"loggedIn": logged, "authMethod": "claude.ai" if logged else "none",
                      **({"email": "owner@example.com", "subscriptionType": "pro"} if logged else {})}))
elif args[:2] == ["auth", "login"]:
    assert sys.stdin.isatty()
    url = os.environ.get("FAKE_CLAUDE_URL", "OLD_URL")
    sep = os.environ.get("FAKE_CLAUDE_SEP", " ")
    if url == "none":
        print("visit: https://claude.ai/login?next=abc")
        print("Error: unexpected output")
        sys.exit(1)
    sys.stdout.write("Opening browser to sign in…\r\nIf the browser didn't open, visit:" + sep +
                     f"\x1b]8;;{url}\x07\x1b[94m{url}\x1b[39m\x1b]8;;\x07\r\nPaste code here if prompted > ")
    sys.stdout.flush()
    code = sys.stdin.readline().strip()
    if code == "GOOD":
        open(state, "w").write("{}")
        print("Login successful.")
    else:
        print("Login failed: Request failed with status code 400")
        sys.exit(1)
elif args == ["setup-token"]:
    assert sys.stdin.isatty()
    # 2.1.331의 setup-token은 글자 사이 띄어쓰기를 커서 이동(ESC[1C)으로 그린다 — 정리하면 "Pastecodehere…"(#1097)
    sys.stdout.write("Opening browser to sign in…\r\nIf the browser didn't open, visit:\r\n"
                     f"\x1b]8;;{NEW}\x07{NEW}\x1b]8;;\x07\r\n"
                     "Paste\x1b[1Ccode\x1b[1Chere\x1b[1Cif\x1b[1Cprompted\r\n\x1b[2C> ")
    sys.stdout.flush()
    code = sys.stdin.readline().strip()
    if code == "GOOD":
        print("\r\n✓ Long-lived authentication token created successfully!\r\n\r\nYour OAuth token (valid for 1 year):\r\n\r\n"
              "@@TOKEN@@\r\n\r\nStore this token securely. You won't be able to see it again.")
    else:
        print("OAuth error: bad code (leaked @@TOKEN@@)")
        sys.exit(1)
'''
SETUP_TOKEN = "sk-ant-oat01-" + "Ab3_-" * 20 + "QQ"  # 가짜 값
FAKE_CLAUDE = FAKE_CLAUDE.replace('"GOOD"', repr(GOOD_CODE)).replace('"OLD_URL"', repr(OLD_URL)) \
    .replace("{NEW}", NEW_URL).replace("@@TOKEN@@", SETUP_TOKEN)


class FakeGoogle:
    def verify(self, token: str) -> GoogleIdentity:
        if not token.startswith("valid:"):
            raise InvalidToken("bad token")
        return GoogleIdentity(email=token.removeprefix("valid:"), name="Tester", picture=None)


@pytest.fixture
def client(tmp_path):
    fake = tmp_path / "claude"
    fake.write_text(f"#!{sys.executable}\n{FAKE_CLAUDE}")
    fake.chmod(0o755)
    config_dir = tmp_path / "claude-config"
    config_dir.mkdir()
    settings = Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        claude_bin=str(fake),
        claude_config_dir=str(config_dir),
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c


def login(client, email: str) -> dict:
    r = client.post("/api/auth/google", json={"id_token": f"valid:{email}"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.parametrize("url,sep", [(OLD_URL, OLD_SEP), (NEW_URL, NEW_SEP)], ids=["old", "2.1.331"])
def test_login_flow_with_code(client, monkeypatch, url, sep):
    monkeypatch.setenv("FAKE_CLAUDE_URL", url)
    monkeypatch.setenv("FAKE_CLAUDE_SEP", sep)
    owner = login(client, OWNER)
    status = client.get("/api/claude/status", headers=owner).json()
    assert status["logged_in"] is False and status["pending"] is None

    r = client.post("/api/claude/login", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["url"] == url
    assert client.get("/api/claude/status", headers=owner).json()["pending"]["url"] == r.json()["url"]

    r = client.post("/api/claude/login/code", json={"code": f"  {GOOD_CODE}\n"}, headers=owner)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["message"] == "Login successful."
    assert body["status"]["logged_in"] is True
    assert body["status"]["email"] == OWNER
    assert body["status"]["pending"] is None


def test_status_shows_terminal_login_and_auto_token_apart(client, monkeypatch):
    """UP-379 가: 로그인 화면의 `auth status`는 자동 실행용 1년 토큰을 받지 않는다(서버 환경에 있어도) — 터미널 쪽 로그인만 보인다.
    토큰은 따로 auto_token(있음/없음·쓴 시각)으로만 내고, 원문은 응답에 없다."""
    owner = login(client, OWNER)
    token_file = Path(os.environ["MOONLET_CLAUDE_TOKEN_FILE"])  # conftest가 가리킨 시험용 자리
    status = client.get("/api/claude/status", headers=owner).json()
    assert status["auto_token"] == {"present": False, "written_at": None}

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-env")
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text("sk-ant-oat01-file\n")
    r = client.get("/api/claude/status", headers=owner)
    status = r.json()
    assert status["logged_in"] is False  # 토큰이 넘어갔다면 가짜 CLI가 로그인으로 답했다
    assert status["auto_token"]["present"] is True and status["auto_token"]["written_at"]
    assert "sk-ant-oat01" not in r.text


def test_wrong_code_ends_login(client):
    owner = login(client, OWNER)
    client.post("/api/claude/login", headers=owner)
    body = client.post("/api/claude/login/code", json={"code": "wrongcode#state"}, headers=owner).json()
    assert body["ok"] is False
    assert "status code 400" in body["message"]
    assert body["status"]["logged_in"] is False
    # 실패하면 그 로그인은 끝났으므로 다시 시작해야 한다.
    assert client.post("/api/claude/login/code", json={"code": GOOD_CODE}, headers=owner).status_code == 409


def test_code_format_and_cancel(client):
    owner = login(client, OWNER)
    client.post("/api/claude/login", headers=owner)
    assert client.post("/api/claude/login/code", json={"code": "has space; rm"}, headers=owner).status_code == 400
    assert client.delete("/api/claude/login", headers=owner).status_code == 204
    assert client.get("/api/claude/status", headers=owner).json()["pending"] is None


def _usage_action(client, headers, action: str, **form):
    r = client.post("/api/ui/action", json={"route": "admin.usage", "params": {}, "action": action, "form": form, "args": {}},
                    headers=headers)
    assert r.status_code == 200, r.text
    return r


def test_setup_token_flow_writes_0600_file_and_never_shows_token(client, caplog):
    """UX-387: [자동 실행 토큰 만들기] → 승인 페이지 열기 → 코드 → 토큰 파일 0600. 토큰 글자는 응답·로그 어디에도 없다.
    기다리는 동안 앱 로그인 API는 '기다리는 로그인 없음'(pending 없음, 코드 409)."""
    owner = login(client, OWNER)
    token_file = Path(os.environ["MOONLET_CLAUDE_TOKEN_FILE"])
    assert not token_file.exists()
    with caplog.at_level(logging.DEBUG):
        started = time.monotonic()
        r = _usage_action(client, owner, "token_start")
        # 프롬프트를 바로 알아봐야 한다 — 30초 대기로 끝나면 Android(읽기 한도 10초)가 먼저 끊는다(#1097)
        assert time.monotonic() - started < 8
        assert r.json()["effects"] == [{"type": "open_url", "url": NEW_URL}, {"type": "reload"}]
        manager = client.app.state.claude_login
        assert manager.pending_of(claude_login.SETUP_TOKEN).url == NEW_URL
        # 앱 로그인 화면에는 안 보이고, 그 화면에서 코드를 보내도 토큰 흐름에 들어가지 않는다
        assert client.get("/api/claude/status", headers=owner).json()["pending"] is None
        assert client.post("/api/claude/login/code", json={"code": GOOD_CODE}, headers=owner).status_code == 409
        assert client.delete("/api/claude/login", headers=owner).status_code == 204  # 로그인 취소는 토큰 흐름을 끊지 않는다
        assert manager.pending_of(claude_login.SETUP_TOKEN) is not None

        r = _usage_action(client, owner, "token_code", token_code=f" {GOOD_CODE}\n")
    effects = r.json()["effects"]
    assert effects[0]["type"] == "toast" and effects[0]["message"].startswith("자동 실행 토큰을 만들었어요 (")
    assert effects[0]["message"].endswith("까지)") and effects[1] == {"type": "reload"}
    assert token_file.read_text().strip() == SETUP_TOKEN
    assert token_file.stat().st_mode & 0o777 == 0o600
    assert manager.pending is None
    assert SETUP_TOKEN not in r.text and "sk-ant-" not in caplog.text
    assert not list(token_file.parent.glob(".*.tmp"))  # 임시 파일이 남지 않는다


def test_setup_token_failure_redacts_and_cancel(client, caplog):
    owner = login(client, OWNER)
    token_file = Path(os.environ["MOONLET_CLAUDE_TOKEN_FILE"])
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text("sk-ant-oat01-old\n")
    # 형식이 틀린 코드는 흐름을 끊지 않고 알려 준다
    _usage_action(client, owner, "token_start")
    r = _usage_action(client, owner, "token_code", token_code="has space; rm")
    assert r.json()["effects"] == [{"type": "toast", "message": "코드 형식이 올바르지 않아요. 승인 페이지에 나온 코드를 그대로 붙여 주세요"}]
    manager = client.app.state.claude_login
    assert manager.pending_of(claude_login.SETUP_TOKEN) is not None
    # CLI가 실패하며 토큰처럼 생긴 글을 찍어도 가린다. 있던 파일은 그대로
    with caplog.at_level(logging.DEBUG):
        r = _usage_action(client, owner, "token_code", token_code="wrongcode#state")
    toast_ = r.json()["effects"][0]
    assert toast_["message"] == "토큰을 만들지 못했어요: OAuth error: bad code (leaked sk-ant-…)"
    assert SETUP_TOKEN not in r.text and SETUP_TOKEN not in caplog.text
    assert token_file.read_text() == "sk-ant-oat01-old\n"
    # 취소
    _usage_action(client, owner, "token_start")
    assert _usage_action(client, owner, "token_cancel").json()["effects"] == [{"type": "reload"}]
    assert manager.pending is None
    # 로그인 흐름을 새로 시작하면 기다리던 토큰 흐름은 버려진다(한 번에 하나)
    _usage_action(client, owner, "token_start")
    client.post("/api/claude/login", headers=owner)
    assert manager.pending_of(claude_login.SETUP_TOKEN) is None and manager.pending_of(claude_login.LOGIN) is not None


def test_last_line_redacts_token_like_text():
    assert claude_login._last_line(f"a\n{SETUP_TOKEN} done\n") == "sk-ant-… done"


def test_claude_is_owner_only_even_for_other_captains(client):
    owner = login(client, OWNER)
    assert "admin.claude" in {m["key"] for m in client.get("/api/me", headers=owner).json()["menus"]}
    # 역할 권한이 아니므로 Roles에서 켤 수도 없다.
    assert "admin.claude" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    r = client.patch("/api/admin/roles/crew", json={"permissions": ["home", "admin.claude"]}, headers=owner)
    assert r.status_code == 400

    client.post("/api/admin/members", json={"email": "mate@example.com", "role_key": "captain"}, headers=owner)
    mate = login(client, "mate@example.com")
    assert "admin.claude" not in {m["key"] for m in client.get("/api/me", headers=mate).json()["menus"]}
    assert client.get("/api/claude/status", headers=mate).status_code == 403
    # 원격 조종 관리(admin.remote)도 같은 집주인 전용이다.
    assert "admin.remote" in {m["key"] for m in client.get("/api/me", headers=owner).json()["menus"]}
    assert "admin.remote" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    assert client.patch("/api/admin/roles/crew", json={"permissions": ["home", "admin.remote"]}, headers=owner).status_code == 400
    assert "admin.remote" not in {m["key"] for m in client.get("/api/me", headers=mate).json()["menus"]}
    remote = {"route": "admin.remote", "params": {}}
    assert client.post("/api/ui/screen", json=remote, headers=mate).status_code == 403
    assert client.post("/api/ui/action", json={**remote, "action": "off"}, headers=mate).status_code == 403
    assert client.post("/api/claude/login", headers=mate).status_code == 403
    # 파일 탐색기(files, AR-51)도 집주인 전용 — 역할로 줄 수 없고, 다른 Captain도 API가 막는다.
    assert "files" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    assert client.patch("/api/admin/roles/crew", json={"permissions": ["home", "files"]}, headers=owner).status_code == 400
    assert client.get("/api/files/targets", headers=mate).json()["error"] == "not_owner"


def test_auth_url_prefers_manual_code_url():
    assert _auth_url(f"visit:\n{NEW_URL}\nPaste code here if prompted > ") == NEW_URL
    # 옛 CLI가 두 URL을 함께 찍어도 휴대폰용 code=true를 고른다.
    both = f"https://claude.ai/oauth/authorize?client_id=x&redirect_uri=http://localhost:5555\n{OLD_URL}"
    assert _auth_url(both) == OLD_URL
    assert _auth_url("https://claude.ai/login?next=x") is None


def test_code_prompt_ignores_spacing():
    # 옛 CLI(띄어쓰기 있음)와 2.1.331 setup-token(커서 이동을 지워 붙은 글) 둘 다 프롬프트로 본다(#1097)
    assert claude_login._code_prompt("Paste code here if prompted > ")
    assert claude_login._code_prompt("Pastecodehereifprompted\n╭──")
    assert not claude_login._code_prompt("Opening browser to sign in…\nhttps://claude.ai/oauth/authorize?x")


def test_missing_url_is_logged_with_cli_version(client, monkeypatch, caplog):
    monkeypatch.setenv("FAKE_CLAUDE_URL", "none")
    owner = login(client, OWNER)
    with caplog.at_level(logging.ERROR, logger="moonlet_server.claude_login"):
        r = client.post("/api/claude/login", headers=owner)
    assert r.status_code == 502 and "unexpected output" in r.text
    [record] = [r for r in caplog.records if "URL을 출력에서 찾지 못했습니다" in r.getMessage()]
    assert "2.1.331" in record.getMessage() and "next=abc" not in record.getMessage()


def test_status_syncs_keychain_when_only_file_has_new_login(tmp_path, monkeypatch):
    # 앱 밖(tmux)에서 로그인해 새 인증이 파일에만 있으면, 상태를 볼 때 키체인을 맞춰 로그인으로 보여야 한다.
    fake = tmp_path / "claude"
    fake.write_text(f"#!{sys.executable}\n{FAKE_CLAUDE}")
    fake.chmod(0o755)
    config_dir = tmp_path / "claude-config"
    config_dir.mkdir()
    synced = []

    def sync():  # 키체인에 옮기면 CLI가 로그인으로 본다
        synced.append(1)
        (config_dir / "state.json").write_text("{}")
        return True

    monkeypatch.setattr(claude_login, "_sync_keychain_from_file", sync)
    manager = claude_login.ClaudeLoginManager(str(fake), str(config_dir))
    try:
        manager.keychain_sync = False
        assert asyncio.run(manager.status()).logged_in is False and not synced
        manager.keychain_sync = True
        assert asyncio.run(manager.status()).logged_in is True and synced == [1]
        # 이미 로그인이면 키체인을 건드리지 않는다.
        assert asyncio.run(manager.status()).logged_in is True and synced == [1]
    finally:
        manager.close()


def test_auto_token_file_default_is_same_for_server_and_engine(monkeypatch):
    """UP-379 가: 토큰 파일 자리는 코드 기본값 하나(~/.secrets 밑) — 서버(브리핑·주식 위임)와 그리핀 엔진이 같은 파일을 본다."""
    from moonlet_server import claude_token
    from moonlet_server.ccengine.config import EngineConfig

    monkeypatch.delenv("MOONLET_CLAUDE_TOKEN_FILE")
    monkeypatch.delenv("MOONLET_CC_CLAUDE_TOKEN_FILE")
    expected = str(Path.home() / ".secrets" / "claude-code-oauth-token")
    assert claude_token.DEFAULT_FILE == expected
    assert Settings(_env_file=None).claude_token_file == expected == str(EngineConfig().claude_token_file)


def test_merge_credentials_only_when_file_is_newer():
    file_raw = json.dumps({"claudeAiOauth": {"accessToken": "new", "expiresAt": 200}})
    keychain = json.dumps({"claudeAiOauth": {"accessToken": "old", "expiresAt": 100}, "mcpOAuth": {"x": 1}})
    merged = json.loads(merge_credentials(keychain, file_raw))
    assert merged == {"claudeAiOauth": {"accessToken": "new", "expiresAt": 200}, "mcpOAuth": {"x": 1}}
    assert merge_credentials(file_raw, file_raw) is None
    assert json.loads(merge_credentials(None, file_raw))["claudeAiOauth"]["accessToken"] == "new"
    assert merge_credentials(keychain, json.dumps({})) is None
