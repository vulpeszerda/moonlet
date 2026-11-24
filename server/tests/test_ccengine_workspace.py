"""Engine에서 뗀 작업 폴더 git(`workspace`)과 파일 폴더(`files`)(#574 4단계).

둘 다 세션 DB·실행 상태 없이 경로·값만으로 돈다 — 진짜 git 레포와 임시 폴더로 직접 부른다.
Engine 쪽 동작(새 worktree·보관·브랜치 칩·파일 올리기)은 test_ccengine*.py가 그대로 본다."""

import inspect
import subprocess
from pathlib import Path

import pytest

from moonlet_server.ccengine import files, runner, workspace
from moonlet_server.ccengine.errors import EngineError


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path) -> Path:
    path = tmp_path / "demo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@t")
    _git(path, "config", "user.name", "t")
    (path / "a.txt").write_text("a")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "init")
    return path


def test_engine_has_no_git_of_its_own():
    """git 명령은 workspace에서만 띄운다 — Engine(runner)은 그 함수를 부를 뿐 subprocess로 git을 직접 돌리지 않는다."""
    src = inspect.getsource(runner)
    assert '"git", ' not in src and '["git"' not in src and "subprocess.run" not in src
    assert not hasattr(runner, "_git_sync") and not hasattr(runner, "_git_run")


def test_worktree_add_again_status_remove(repo, tmp_path):
    dest, branch = workspace.worktree_plan(tmp_path / "wt", 7, {"id": 1, "name": "my repo!"})
    assert (dest, branch) == (tmp_path / "wt" / "my-repo" / "7", "moonlet/7")
    assert workspace.branch_exists(str(repo), branch) is False
    assert workspace.add_worktree(str(repo), dest, branch)[0] == 0
    assert _git(dest, "branch", "--show-current") == branch
    # 커밋 하나 + 커밋 안 한 변경 하나 → 보관 전 확인이 둘 다 센다
    (dest / "b.txt").write_text("b")
    _git(dest, "add", "b.txt")
    _git(dest, "commit", "-qm", "b")
    (dest / "c.txt").write_text("c")
    st = workspace.worktree_status(str(dest), str(repo), branch)
    assert st["path"] == str(dest) and st["changes_count"] == 1 and st["ahead"] == 1 and st["changes"] == ["?? c.txt"]
    (dest / "c.txt").unlink()
    assert workspace.remove_worktree(str(repo), str(dest))[0] == 0 and not dest.exists()
    assert workspace.worktree_status(str(dest), str(repo), branch) == {
        "path": None, "branch": branch, "changes": [], "changes_count": 0, "ahead": 0}
    # 보관 때 남긴 브랜치로 다시 붙인다(DV-437) — 커밋이 그대로
    assert workspace.branch_exists(str(repo), branch) is True
    assert workspace.add_worktree(str(repo), dest, branch)[0] == 0
    assert (dest / "b.txt").read_text() == "b"


def test_check_switch_rules(repo):
    _git(repo, "branch", "feat")
    st = workspace.git_state(str(repo))
    assert st["branch"] == "main" and set(st["branches"]) == {"main", "feat"} and st["changes"] == 0 and st["top"]
    workspace.check_switch(st, "feat", in_worktree=False)  # 바꿔도 됨
    cases = [
        ({"git": False}, "feat", False, "not_git"),
        ({**st, "top": False}, "feat", False, "not_top"),
        (st, "nope", False, "bad_branch"),
        (st, "main", False, "same_branch"),
        ({**st, "strict": True}, "feat", False, "strict"),
        ({**st, "strict": True, "branch": "feat"}, "main", True, "strict"),
        ({**st, "changes": None}, "feat", False, "unknown_changes"),
        ({**st, "changes": 2}, "feat", False, "dirty"),
    ]
    for state, branch, in_wt, code in cases:
        with pytest.raises(EngineError) as e:
            workspace.check_switch(state, branch, in_wt)
        assert e.value.code == code, (state, branch)
    assert workspace.switch(str(repo), "feat")[0] == 0 and workspace.git_state(str(repo))["branch"] == "feat"


def test_strict_policy_round_trip(repo):
    assert workspace.set_policy(str(repo), True)[0] == 0 and workspace.git_state(str(repo))["strict"] is True
    assert workspace.set_policy(str(repo), False)[0] == 0 and workspace.git_state(str(repo))["strict"] is False
    assert workspace.set_policy(str(repo), False)[0] == 0  # 지울 줄이 없어도 성공


def test_not_git_folder(tmp_path):
    assert workspace.is_git_top(str(tmp_path)) is False and workspace.git_state(str(tmp_path)) == {"git": False}


def test_file_store_stage_take_and_limits(tmp_path, monkeypatch):
    fs = files.FileStore(tmp_path)
    st = fs.stage("사진 1.jpg", b"ab")
    assert st["file_id"].startswith(files.STAGED) and st["name"] == "사진 1.jpg"
    assert fs.append(st["file_id"], b"cd")["file_id"] == st["file_id"]
    moved = fs.take(3, st["file_id"])
    assert moved == fs.uploads_dir(3) / "1-사진 1.jpg" and moved.read_bytes() == b"abcd"
    with pytest.raises(EngineError):  # 옮긴 뒤엔 맡긴 자리에 없다
        fs.staged(st["file_id"])
    assert fs.take(3, moved.name) == moved
    for bad in ("../x", ".hidden", "st_nope-x"):
        with pytest.raises(EngineError):
            fs.take(3, bad)
    up = fs.save(3, "a/b.txt", b"x")
    assert up["name"] == "b.txt" and Path(up["path"]).parent == fs.uploads_dir(3)
    monkeypatch.setattr(files, "UPLOAD_MAX", 3)
    with pytest.raises(EngineError) as e:
        fs.stage("큰", b"x", size=4)
    assert e.value.status == 413


def test_readable_and_sendable(tmp_path, repo):
    (repo / ".git" / "x").write_text("x")
    inside = files.readable([repo], str(repo), "a.txt")
    assert inside == (repo / "a.txt").resolve()
    for raw, code in ((str(tmp_path / "밖.txt"), "forbidden"), (".git/x", "forbidden"), ("없음.txt", "not_found")):
        with pytest.raises(EngineError) as e:
            files.readable([repo], str(repo), raw)
        assert e.value.code == code, raw
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "k").write_text("k")
    assert files.sendable(str(repo / "a.txt"), [secret]) == (repo / "a.txt").resolve()
    for raw, code in (("a.txt", "bad_path"), (str(secret / "k"), "forbidden"), (str(repo / ".git/x"), "forbidden")):
        with pytest.raises(EngineError) as e:
            files.sendable(raw, [secret])
        assert e.value.code == code, raw
    fs = files.FileStore(tmp_path / "data")
    dest = fs.outbox_slot(5, "a.txt")
    assert dest.exists() and fs.outbox_slot(5, "a.txt") != dest  # 같은 이름도 자리가 겹치지 않는다
    files.copy_out(repo / "a.txt", dest)
    assert dest.read_text() == "a"


def test_secret_files_in_repo_are_refused(tmp_path, repo):
    """#825: 레포 안이어도 비밀 폴더·비밀 파일 이름은 받기·보내기 모두 거부, 일반 결과 파일·견본·올린 파일은 그대로."""
    vault = tmp_path / "vault"
    vault.mkdir()
    secrets = ["vault/v.json", "demo/.secrets/x", "demo/.ssh/config", "demo/server/.env", "demo/.env.local",
               "demo/server.env", "demo/release.jks", "demo/k.keystore", "demo/id_ed25519", "demo/a.pem",
               "demo/client/local.properties"]
    for rel in secrets:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("s")
    ok = ["out/report.html", ".env.example", "identity.py", "id_card.png", "docs/env.md"]
    for rel in ok:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("o")
    for rel in secrets:
        with pytest.raises(EngineError) as e:
            files.readable([repo, vault], str(repo), str(tmp_path / rel), [vault])
        assert e.value.code == "forbidden", rel
        with pytest.raises(EngineError) as e:
            files.sendable(str(tmp_path / rel), [vault])
        assert e.value.code == "forbidden", rel
    for rel in ok:
        assert files.readable([repo], str(repo), rel, [vault]) == (repo / rel).resolve()
        assert files.sendable(str(repo / rel), [vault]) == (repo / rel).resolve()
    up = tmp_path / "uploads"  # 집주인이 올린 파일(1-.env)은 이름 검사 없이 다시 받는다
    up.mkdir()
    (up / "1-.env").write_text("u")
    assert files.readable([repo, up], str(repo), str(up / "1-.env"), [vault], [up]) == (up / "1-.env").resolve()


def test_repo_refusal(tmp_path):
    """#825: 홈 자체·그 위·~/srv 아래·비밀 폴더는 레포로 못 쓴다. 홈 아래 일반 폴더는 된다."""
    home, srv, vault = tmp_path / "home", tmp_path / "home/srv", tmp_path / "home/.secrets"
    for d in (home / "work/app", srv / "app", vault, home / "work/app/.ssh"):
        d.mkdir(parents=True, exist_ok=True)
    def why(p):
        return files.repo_refusal(p.resolve(), home, [srv], [vault])
    assert why(home / "work/app") is None
    assert "홈 폴더" in why(home) and "홈 폴더" in why(tmp_path)
    assert "배포 클론" in why(srv / "app")
    assert "비밀" in why(vault) and "비밀" in why(home / "work/app/.ssh")
