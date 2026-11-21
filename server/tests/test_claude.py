import json
import sys

import pytest
from fastapi.testclient import TestClient

from moonlet_server.claude_login import merge_credentials
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.security import GoogleIdentity, InvalidToken

OWNER = "owner@example.com"
GOOD_CODE = "goodcode123#state456"

# 실제 CLI처럼 OSC 하이퍼링크로 URL을 찍고 PTY에서 코드를 받는 가짜 claude.
FAKE_CLAUDE = r'''
import json, os, sys
state = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "state.json")
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    logged = os.path.exists(state)
    print(json.dumps({"loggedIn": logged, "authMethod": "claude.ai" if logged else "none",
                      **({"email": "owner@example.com", "subscriptionType": "pro"} if logged else {})}))
elif args[:2] == ["auth", "login"]:
    assert sys.stdin.isatty()
    url = "https://claude.com/cai/oauth/authorize?code=true&client_id=x&state=abc"
    sys.stdout.write("Opening browser to sign in…\r\nIf the browser didn't open, visit: "
                     f"\x1b]8;;{url}\x07\x1b[94m{url}\x1b[39m\x1b]8;;\x07\r\nPaste code here if prompted > ")
    sys.stdout.flush()
    code = sys.stdin.readline().strip()
    if code == "GOOD":
        open(state, "w").write("{}")
        print("Login successful.")
    else:
        print("Login failed: Request failed with status code 400")
        sys.exit(1)
'''.replace('"GOOD"', repr(GOOD_CODE))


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


def test_login_flow_with_code(client):
    owner = login(client, OWNER)
    status = client.get("/api/claude/status", headers=owner).json()
    assert status["logged_in"] is False and status["pending"] is None

    r = client.post("/api/claude/login", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "https://claude.com/cai/oauth/authorize?code=true&client_id=x&state=abc"
    assert client.get("/api/claude/status", headers=owner).json()["pending"]["url"] == r.json()["url"]

    r = client.post("/api/claude/login/code", json={"code": f"  {GOOD_CODE}\n"}, headers=owner)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["message"] == "Login successful."
    assert body["status"]["logged_in"] is True
    assert body["status"]["email"] == OWNER
    assert body["status"]["pending"] is None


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


def test_merge_credentials_only_when_file_is_newer():
    file_raw = json.dumps({"claudeAiOauth": {"accessToken": "new", "expiresAt": 200}})
    keychain = json.dumps({"claudeAiOauth": {"accessToken": "old", "expiresAt": 100}, "mcpOAuth": {"x": 1}})
    merged = json.loads(merge_credentials(keychain, file_raw))
    assert merged == {"claudeAiOauth": {"accessToken": "new", "expiresAt": 200}, "mcpOAuth": {"x": 1}}
    assert merge_credentials(file_raw, file_raw) is None
    assert json.loads(merge_credentials(None, file_raw))["claudeAiOauth"]["accessToken"] == "new"
    assert merge_credentials(keychain, json.dumps({})) is None
