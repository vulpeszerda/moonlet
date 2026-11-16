"""작업 폴더 git 작업(#574 4단계에서 Engine에서 뗌): 레포 맨 위인가 · 브랜치 칩 상태 · worktree 만들기·지우기·보관 전 확인 ·
브랜치 전환 검사 · strict 설정(DV-437·DV-608·LEADER-559·LEADER-605).

경로·값만 받아 결과를 돌려준다 — 세션 DB·실행 상태(도는 턴·이벤트)는 모른다. 동기 함수는 worker 스레드에서 돌린다
(`asyncio.to_thread`). 세션을 고치고 알림을 내는 일은 Engine이 루프에서 한다."""

import asyncio
import re
import subprocess
from pathlib import Path

from .errors import EngineError

BRANCH_LIMIT = 30  # 브랜치 칩 바텀시트에 보일 로컬 브랜치(최근 커밋 순)


def worktree_plan(root: Path, sid: int, repo: dict) -> tuple[Path, str]:
    """세션 worktree 자리와 브랜치: `<worktrees>/<레포 이름>/<세션 번호>` · `moonlet/<세션 번호>`."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", repo["name"]).strip("-") or f"repo{repo['id']}"
    return root / name / str(sid), f"moonlet/{sid}"


def is_git_top(path: str) -> bool:
    """git 레포의 맨 위 폴더인가 — worktree는 여기서만 만든다. 아니면(git 없음·레포 안 하위 폴더) 폴더 세션(LEADER-559)."""
    code, top = _git_sync(path, "rev-parse", "--show-toplevel")
    return code == 0 and bool(top) and Path(top).resolve() == Path(path).resolve()


def git_state(path: str) -> dict:
    """입력창 브랜치 칩(DV-608): git이 추적하나 · 지금 브랜치(떨어진 HEAD면 None과 짧은 커밋) · 로컬 브랜치 · 커밋하지 않은 변경 수
    (None = 확인 못 함) · strict 레포인가 · 기본 브랜치 · 레포 맨 위 폴더인가."""
    code, top = _git_sync(path, "rev-parse", "--show-toplevel")
    if code or not top:
        return {"git": False}
    code, branch = _git_sync(path, "symbolic-ref", "--short", "-q", "HEAD")
    head = None if code == 0 else _git_sync(path, "rev-parse", "--short", "HEAD")[1] or None
    _, refs = _git_sync(path, "for-each-ref", "--sort=-committerdate", f"--count={BRANCH_LIMIT}", "--format=%(refname:short)", "refs/heads")
    code, status = _git_sync(path, "status", "--porcelain")
    _, origin = _git_sync(path, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD")
    branches = refs.splitlines()
    default = origin.split("/", 1)[1] if "/" in origin else next((b for b in ("main", "master") if b in branches), None)
    return {"git": True, "branch": branch if branch else None, "head": head, "branches": branches,
            "changes": len(status.splitlines()) if code == 0 else None,
            "strict": _git_sync(path, "config", "ikran.policy")[1] == "strict", "default": default,
            "top": Path(top).resolve() == Path(path).resolve()}


def branch_exists(repo_path: str, branch: str) -> bool:
    return _git_sync(repo_path, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0] == 0


def add_worktree(repo_path: str, dest: Path, branch: str) -> tuple[int, str]:
    """worktree를 만든다: 브랜치가 있으면 그것으로(보관 때 남긴 브랜치, DV-437), 없으면 HEAD에서 새로. (종료 코드, 에러 글)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if branch_exists(repo_path, branch):
        return _git_run(repo_path, "worktree", "add", str(dest), branch)
    return _git_run(repo_path, "worktree", "add", "-b", branch, str(dest), "HEAD")


def worktree_status(path: str | None, base: str, branch: str | None) -> dict:
    """보관 전 확인: worktree 경로·브랜치 · 커밋 안 한 변경(`git status --porcelain` 줄, changes_count None = 확인 못 함)
    · base(레포 폴더) HEAD에 없는 커밋 수(ahead). worktree가 없으면 path None."""
    info = {"path": None, "branch": branch, "changes": [], "changes_count": 0, "ahead": 0}
    if not path or not Path(path).is_dir():
        return info
    code, out = _git_sync(path, "status", "--porcelain")
    changes = out.splitlines() if code == 0 else []
    code_b, head = _git_sync(base or path, "rev-parse", "HEAD")
    code_a, ahead = _git_sync(path, "rev-list", "--count", f"{head}..HEAD") if code_b == 0 else (1, "")
    return {**info, "path": path, "changes": changes[:20], "changes_count": len(changes) if code == 0 else None,
            "ahead": int(ahead) if code_a == 0 and ahead.isdigit() else None}


def remove_worktree(repo_path: str, path: str) -> tuple[int, str]:
    return _git_run(repo_path, "worktree", "remove", path)


def check_switch(st: dict, branch: str, in_worktree: bool) -> None:
    """git_state(st)로 본 폴더를 branch로 바꿔도 되나 — 안 되면 EngineError. 커밋하지 않은 변경이 있으면 바꾸지 않는다(옮기거나 버리지 않는다).
    strict 레포(`ikran.policy=strict`)는 레포 폴더를 바꾸지 않고, worktree도 기본 브랜치로는 바꾸지 않는다(그 레포는 main에 바로 쓰지 않는다)."""
    if not st.get("git"):
        raise EngineError("not_git", "git 레포가 아니에요", 400)
    if not st.get("top"):
        raise EngineError("not_top", "git 레포 맨 위 폴더가 아니라 브랜치를 바꾸지 않아요", 400)
    if branch not in st["branches"]:
        raise EngineError("bad_branch", f"로컬 브랜치가 아니에요: {branch}", 400)
    if branch == st["branch"]:
        raise EngineError("same_branch", f"이미 `{branch}` 브랜치예요", 400)
    if st["strict"] and not in_worktree:
        raise EngineError("strict", "strict 레포라 레포 폴더의 브랜치는 바꾸지 않아요. 새 worktree에서 작업해 주세요", 409)
    if st["strict"] and branch == st["default"]:
        raise EngineError("strict", f"strict 레포라 기본 브랜치 `{branch}`(으)로는 바로 전환하지 않아요", 409)
    if st["changes"] is None:
        raise EngineError("unknown_changes", "커밋하지 않은 변경이 있는지 확인하지 못해 바꾸지 않았어요", 409)
    if st["changes"]:
        raise EngineError("dirty", f"커밋하지 않은 변경 {st['changes']}개가 있어 브랜치를 바꾸지 않았어요. "
                                   "커밋하거나 되돌린 뒤 바꿔 주세요", 409)


def switch(path: str, branch: str) -> tuple[int, str]:
    return _git_run(path, "switch", branch)


def set_policy(path: str, on: bool) -> tuple[int, str]:
    """레포의 `git config ikran.policy`를 strict로 쓰거나 지운다(LEADER-605). 지울 줄이 없었으면(5) 성공으로 본다."""
    if on:
        return _git_run(path, "config", "ikran.policy", "strict")
    code, err = _git_run(path, "config", "--unset", "ikran.policy")
    return (0 if code == 5 else code), err


def _git_run(cwd: str, *args: str) -> tuple[int, str]:
    """(종료 코드, 에러 글 또는 출력)."""
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return r.returncode, (r.stderr or r.stdout).strip()


def _git_sync(cwd: str, *args: str) -> tuple[int, str]:
    """(종료 코드, 출력 앞뒤 공백 뺀 것). git을 못 띄우면 (1, "")."""
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return r.returncode, r.stdout.strip()


async def _git_out(cwd: str, *args: str) -> str:
    """루프에서 짧은 git 하나(설정 한 줄 읽기 등) — 실패면 ""."""
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await proc.communicate()
    return out.decode("utf-8", "replace").strip() if proc.returncode == 0 else ""
