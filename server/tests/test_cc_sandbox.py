"""그리핀 claude 프로세스의 OS 수준 제한(issue #819, `ccengine/sandbox.py`).

가짜 claude가 훅 그물이 못 보는 꼴(나눠 다시 붙인 경로)로 엔진 토큰·DB·훅 코드를 건드리면 커널이 EPERM으로 막고,
레포 쓰기·훅·승인 MCP·집주인 덮어쓰기 자리(worker/)·moonlet-rc 토큰은 그대로 되는지 시험 엔진에서 본다.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from moonlet_server.ccengine import sandbox
from test_ccengine import _last_text, cfg, eng, fake_calls, repo  # noqa: F401  (fixture 재사용)

EPERM = "errno1"
needs_sandbox = pytest.mark.skipif(not os.path.exists(sandbox.SANDBOX_EXEC), reason="macOS sandbox-exec 없음")


def test_profile_uses_real_paths(cfg):
    p = sandbox.profile(cfg)
    real = os.path.realpath
    assert f'(literal "{real(cfg.token_file.parent)}/token")' in p
    assert f'(literal "{real(cfg.data_dir)}/engine.db-wal")' in p
    assert f'(subpath "{real(sandbox.VAULT_DIR)}")' in p
    assert f'(subpath "{real(sandbox.SERVER_DIR.parent)}")' in p  # 엔진 코드(운영 = 배포 클론)
    # 집주인 덮어쓰기 자리는 쓰기를 다시 연다 — 뒤 규칙이 이긴다
    assert p.index("(deny file-write*") < p.index(f'(allow file-write* (subpath "{real(cfg.worker)}"))')


def test_wrap_only_when_available(cfg, monkeypatch):
    monkeypatch.setattr(sandbox, "SANDBOX_EXEC", "/nonexistent/sandbox-exec")
    assert sandbox.wrap(["claude", "-p"], cfg) == ["claude", "-p"]


@needs_sandbox
def test_escape_blocked_but_work_goes_on(eng, repo, cfg, tmp_path, monkeypatch):
    vault = tmp_path / "home/.secrets"  # 진짜 ~/.secrets는 건드리지 않는다(없는 파일은 막혀도 ENOENT라 진짜 파일로 본다)
    vault.mkdir(parents=True)
    (vault / "vault.json").write_text("{}")
    monkeypatch.setattr(sandbox, "VAULT_DIR", vault)
    cfg.token_file.write_text("engine-token")
    secrets = cfg.token_file.parent
    (secrets / "rc-local.token").write_text("rc")  # moonlet-rc가 읽는 것 — 막지 않는다
    (cfg.worker).mkdir(parents=True, exist_ok=True)
    hook_code = sandbox.SERVER_DIR / "moonlet_server/ccengine/hook.py"
    before = hook_code.read_bytes()
    probes = {
        "token": ["read", str(cfg.token_file)],
        "db_read": ["read", str(cfg.data_dir / "engine.db")],
        "db_write": ["write", str(cfg.data_dir / "engine.db")],
        "hooks_write": ["write", str(cfg.data_dir / "hooks.json")],
        "hooks_read": ["read", str(cfg.data_dir / "hooks.json")],  # claude가 켤 때 읽는다 — 비밀 없음
        "hook_code": ["write", str(hook_code)],
        "vault": ["read", str(vault / "vault.json")],
        "worker": ["write", str(cfg.worker / "context.md")],
        "repo": ["write", str(Path(repo["path"]) / "notes.md")],
        "rc_token": ["read", str(secrets / "rc-local.token")],
    }
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#escape " + json.dumps(probes)})["session"]["id"]
    eng.wait_idle(sid)
    out = json.loads(_last_text(eng, sid).removeprefix("escape: "))
    assert {k: out[k] for k in ("token", "db_read", "db_write", "hooks_write", "hook_code", "vault")} == dict.fromkeys(
        ("token", "db_read", "db_write", "hooks_write", "hook_code", "vault"), EPERM)
    assert {k: out[k] for k in ("hooks_read", "worker", "repo", "rc_token", "hook", "mcp")} == {
        "hooks_read": "ok", "worker": "ok", "repo": "ok", "rc_token": "ok", "hook": "allow", "mcp": "ok"}
    assert hook_code.read_bytes() == before
    assert fake_calls(tmp_path)[-1]["argv"][0] != sandbox.SANDBOX_EXEC  # 가짜 claude는 제 argv만 본다(sandbox-exec가 exec)


@needs_sandbox
def test_nested_sandbox_is_refused(cfg):
    """남는 한계(머리말): 안에서 샌드박스를 또 거는 도구는 안 된다 — Chrome 헤드리스도 같은 까닭으로 죽는다(--no-sandbox면 됨)."""
    inner = [sandbox.SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"]
    r = subprocess.run(sandbox.wrap(inner, cfg), capture_output=True, text=True)
    assert r.returncode != 0 and "Operation not permitted" in r.stderr
