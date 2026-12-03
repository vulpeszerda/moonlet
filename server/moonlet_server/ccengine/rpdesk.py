"""롤플레이 훅 `/v1/hook/rp`(집주인 지시 LEADER-1210, 설계 AR-63 P2, 화면 UX-366) — 엔진 몫.

노바 롤플레이 대화의 도구(rp_mcp.py)가 부른다. 엔진은
  ① 노바 세션이 롤플레이 대상(profile.rp_allowed — 소속 nova, 대상 `rp:<세션 번호>`)인지 보고
  ② 그 번호의 세션이 보관되지 않은 그리핀 세션이고 그 레포가 롤플레이 레포(git config `ikran.nova = rp`)인지 본 뒤
  ③ 그 레포 `plays/<번호>/` 안의 설정 파일(play.md · scenes/ · prompts/)만 읽고 고친다. 다른 plays·레포 밖은 닿지 않는다.
쓰기(write_file·use_scene)는 owner_said가 이 노바 대화의 집주인 메시지에 실제로 있어야 돈다(tf send와 같은 확인 꼴, LEADER-753·769).
고친 뒤 `plays/<번호>/`의 그 파일만 커밋한다(되돌리기용). 상황극 대화에는 아무것도 넣지 않는다 — 다음 턴 `rp turn`이 새 설정을 싣는다.
롤플레이 홈 노바(대상 정확히 `rp`, profile.rp_home_allowed — LEADER-1229·UX-375)는 홈 op(HOME_OPS)만: 레포 공통 파일
(plays/·tools/·숨은 폴더 밖의 *.md) 읽기·쓰기, 열린 롤플레이 목록, 레포에 있는 plays/<번호>/ 설정 읽기·쓰기(집주인 결정 UP-371 B —
세션 write_file과 같은 검사, 지우기·씬 고르기는 없음). tools/는 못 쓴다. 세션 대화는 홈 op를, 홈 대화는 세션 op를 못 부른다.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import menus, profile
from .newsconf import said_recently
from .rp_mcp import HOME_OPS, OPS
from .workspace import _git_sync

NOVA_KEY = "ikran.nova"  # 레포 git config — 이 값이 RP면 그 레포 세션에 노바 롤플레이 팩이 붙는다(서버 cc_view와 같은 키)
RP = "rp"
NAME = re.compile(r"[\w가-힣.-]{1,40}")  # tools/rp.py 씬 이름 꼴과 같다
FOLDERS = ("scenes", "prompts")
TEXT_CAP = 20_000  # 파일 하나 글자 상한
SUMMARY = "summary.md"  # 줄거리 — 읽기만(캐릭터 세션이 20턴마다 고쳐 쓴다)


class Bad(Exception):
    pass


def play_of(engine, target: str) -> tuple[int, Path]:
    """`rp:<번호>` → (번호, 레포 뿌리). 롤플레이 레포의 열린 그리핀 세션이 아니면 Bad."""
    n = int(target.split(":", 1)[1])
    t = engine.store.session(n)
    if not t or (t.get("scope") or profile.GRIFFIN) != profile.GRIFFIN or t["status"] == "closed":
        raise Bad(f"세션 {n}은 열린 롤플레이 세션이 아니다")
    repo = engine.store.repo(t["repo_id"]) or {}
    root = str(repo.get("path") or "")
    if not root or _git_sync(root, "config", "--get", NOVA_KEY)[1] != RP:
        raise Bad(f"세션 {n}은 롤플레이 레포의 세션이 아니다")
    return n, Path(root).resolve()


def _inside(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def file_of(base: Path, rel: str) -> Path:
    """path 글 → `plays/<번호>/` 안의 허락된 파일(play.md · scenes/<이름>.md · prompts/<이름>.md)."""
    rel = str(rel or "").strip()
    parts = rel.split("/")
    ok = rel == "play.md" or (len(parts) == 2 and parts[0] in FOLDERS and parts[1].endswith(".md") and NAME.fullmatch(parts[1][:-3]))
    if not ok:
        raise Bad("path는 play.md · scenes/<이름>.md · prompts/<이름>.md만 된다")
    f = (base / rel).resolve()
    if not _inside(f, base):  # base는 resolve한 레포 뿌리 아래 — 씬 파일이 밖을 가리키는 링크여도 막힌다
        raise Bad("이 롤플레이 폴더 밖은 고칠 수 없다")
    return f


def _read(f: Path) -> str:
    try:
        return f.read_text(encoding="utf-8")
    except OSError:
        return ""


def _state(base: Path) -> dict:
    try:
        return json.loads((base / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def read_play(n: int, root: Path) -> dict:
    base = root / "plays" / str(n)
    files = {"play.md": _read(base / "play.md")}
    for d in FOLDERS:
        for f in sorted((base / d).glob("*.md")):
            files[f"{d}/{f.name}"] = _read(f)
    out = {"ok": True, "session": n, "scene": _state(base).get("scene") or "", "files": files,
           "summary": _read(base / SUMMARY)}
    if not files["play.md"]:
        out["note"] = "play.md가 아직 없다(첫 턴 전) — 쓰면 그 글로 시작한다. 틀은 templates/play.md 꼴"
        out["template"] = _read(root / "templates" / "play.md")
    return out


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=rp-nova", "-c", "user.email=rp@localhost", *args],
                          capture_output=True, text=True, timeout=30)


def commit(root: Path, rel: str, msg: str) -> str:
    """그 파일 하나만 커밋한다. 다른 롤플레이가 동시에 커밋하면 git 잠금이 부딪혀 몇 번 다시 한다. 결과 글(실패면 그 까닭)."""
    err = ""
    for i in range(4):
        a = _git(root, "add", "-A", "--", rel)
        c = _git(root, "commit", "-q", "-m", msg, "--", rel) if a.returncode == 0 else a
        err = (c.stderr + c.stdout).strip()
        if c.returncode == 0:
            return "커밋함"
        if "nothing" in err or "no changes" in err:
            return "바뀐 것 없음"
        if "index.lock" not in err:
            break
        time.sleep(0.5 * (i + 1))
    return f"커밋 못 함 — {err[:120]}"


def write_file(n: int, root: Path, args: dict) -> dict:
    base = root / "plays" / str(n)
    rel = str(args.get("path") or "").strip()
    f = file_of(base, rel)
    text = str(args.get("text") if args.get("text") is not None else "")
    if len(text) > TEXT_CAP:
        raise Bad(f"글이 너무 길다({len(text):,}자 — {TEXT_CAP:,}자까지)")
    before = _read(f)
    if not text.strip():
        if rel == "play.md":
            raise Bad("play.md는 지울 수 없다 — 새 글을 줘라")
        if not f.exists():
            raise Bad(f"{rel}이 없다")
        f.unlink()
        done = "지움"
    else:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f".{f.name}.tmp")
        tmp.write_text(text.strip() + "\n", encoding="utf-8")
        tmp.replace(f)
        done = "새로 씀" if not before else "바꿈"
    rel_repo = f"plays/{n}/{rel}"
    return {"ok": True, "path": rel, "done": done, "commit": commit(root, rel_repo, f"rp-nova: 세션 {n} {rel} {done}"),
            "message": "고쳤다. 다음 턴부터 그 롤플레이에 실린다. 무엇이 어떻게 바뀌었는지 집주인에게 짧게 알려라."}


def use_scene(n: int, root: Path, args: dict) -> dict:
    name = str(args.get("name") or "").strip().removesuffix(".md")
    if not NAME.fullmatch(name):
        raise Bad("씬 이름은 글자·숫자·.-_ 40자까지")
    if not (root / "plays" / str(n) / "scenes" / f"{name}.md").is_file():
        raise Bad(f"씬 '{name}'이 없다 — 먼저 write_file로 scenes/{name}.md를 만들어라")
    tool = root / "tools" / "rp.py"
    if not tool.is_file():
        raise Bad("롤플레이 레포에 tools/rp.py가 없다 — 집주인에게 알려라")
    r = subprocess.run([sys.executable, str(tool), "--session", str(n), "scene", name], capture_output=True, text=True,
                       timeout=30, cwd=str(root))
    if r.returncode != 0:
        raise Bad(f"씬을 바꾸지 못했다 — {(r.stderr or r.stdout).strip()[:200]}")
    return {"ok": True, "scene": name, "message": r.stdout.strip()}


# ── 롤플레이 홈 노바(대상 정확히 `rp`, LEADER-1229·UX-375): 레포 공통 파일 읽기·쓰기, 롤플레이 목록 ──
COMMON_OUT = ("plays", "tools")  # 레포 뿌리 바로 아래의 이 폴더는 공통 파일이 아니다(세션 설정·디렉터 코드)
COMMON_FILES = 60  # read_common이 주는 파일 수 상한
HEAD_LINES = 6  # list_plays가 보이는 play.md 첫 줄 수


def home_root(engine) -> tuple[int, Path]:
    """롤플레이 레포(git config `ikran.nova = rp`)의 첫 줄 — 서버 roleplay.repo_of와 같은 줄(엔진 /v1/repos?menu=roleplay). 번호를 박지 않는다."""
    rows = menus.filter_repos(engine.store.repos(), menus.ROLEPLAY)
    if not rows or not rows[0].get("path"):
        raise Bad("롤플레이 레포가 세션 엔진에 없다 — 집주인에게 알려라")
    return int(rows[0]["id"]), Path(rows[0]["path"]).resolve()


def _common_parts(parts: tuple[str, ...]) -> bool:
    """레포 뿌리에서 본 경로 조각이 공통 파일 꼴인가: *.md · plays/·tools/ 밖 · 숨은 폴더·파일 아님 · 조각마다 이름 꼴(NAME)."""
    if not parts or parts[0] in COMMON_OUT or not parts[-1].endswith(".md") or len(parts[-1]) <= 3:
        return False
    names = (*parts[:-1], parts[-1][:-3])
    return all(p and not p.startswith(".") and NAME.fullmatch(p) for p in names)


def common_of(root: Path, rel: str) -> tuple[str, Path]:
    """path 글 → (레포 기준 경로, 파일). 공통 파일 꼴이 아니거나, 링크 등으로 풀면 레포 밖·plays/·tools/·숨은 곳을 가리키면 Bad."""
    rel = str(rel or "").strip()
    parts = tuple(rel.split("/"))
    if not _common_parts(parts):
        raise Bad("path는 plays/·tools/·숨은 폴더 밖의 *.md만 된다(예 templates/play.md) — read_common이 준 경로를 써라")
    f = (root / rel).resolve()
    if not _inside(f, root) or f == root or not _common_parts(f.relative_to(root).parts):
        raise Bad("그 경로는 공통 파일 밖을 가리킨다 — 고칠 수 없다")
    return rel, f


def read_common(root: Path) -> dict:
    files: dict[str, str] = {}
    for d, dirs, names in os.walk(root):  # 링크 폴더는 따라가지 않는다(followlinks 기본 False)
        here = Path(d).relative_to(root).parts
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and not (not here and x in COMMON_OUT))
        for name in sorted(names):
            rel = "/".join((*here, name))
            try:
                _, f = common_of(root, rel)
            except Bad:
                continue
            if len(files) < COMMON_FILES:
                files[rel] = _read(f)[:TEXT_CAP]
    out = {"ok": True, "paths": list(files), "files": files}
    if not files:
        out["note"] = "공통 파일이 아직 없다 — write_common으로 새로 만들 수 있다(예 rules.md)"
    return out


def list_plays(engine, repo_id: int, root: Path) -> dict:
    plays = []
    for s in engine.store.sessions("open", 100, repo_id=repo_id, scope=profile.GRIFFIN):
        base = root / "plays" / str(s["id"])
        head = [x for x in _read(base / "play.md").splitlines() if x.strip()][:HEAD_LINES]
        plays.append({"session": s["id"], "title": s.get("title") or "", "scene": _state(base).get("scene") or "",
                      "play_head": "\n".join(head), "nova_target": f"{RP}:{s['id']}"})
    return {"ok": True, "plays": plays}


def write_common(root: Path, args: dict) -> dict:
    rel, f = common_of(root, args.get("path"))
    text = str(args.get("text") if args.get("text") is not None else "")
    if len(text) > TEXT_CAP:
        raise Bad(f"글이 너무 길다({len(text):,}자 — {TEXT_CAP:,}자까지)")
    if not text.strip():
        raise Bad("빈 글은 쓸 수 없다 — 공통 파일은 지우지 않는다. 새 글 전체를 줘라")
    before = _read(f)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.tmp")
    tmp.write_text(text.strip() + "\n", encoding="utf-8")
    tmp.replace(f)
    done = "새로 씀" if not before else "바꿈"
    return {"ok": True, "path": rel, "done": done, "commit": commit(root, rel, f"rp-nova: 공통 {rel} {done}"),
            "message": "고쳤다. 다음 턴부터 모든 롤플레이에 실린다. 무엇이 어떻게 바뀌었는지 집주인에게 짧게 알려라."}


def _owner_said(engine, sid: int, args: dict) -> None:
    said = " ".join(str(args.get("owner_said") or "").split())[:500]
    if not said:
        raise Bad("owner_said(집주인이 이 대화에서 확인한 말, 원문 그대로)를 줘라 — 바뀔 내용을 전/후로 보이고 먼저 물어라")
    if not said_recently(engine.store, sid, said, recent=None):
        raise Bad("owner_said가 이 대화의 집주인 메시지에 없다 — 집주인이 실제로 쓴 말을 원문 그대로 넣어라. "
                  "아직 확인하지 않았으면 부르지 말고 먼저 물어라")


def any_play(root: Path, play) -> int:
    """홈 노바의 play 인자 → 번호. 레포에 이미 있는 plays/<번호>/ 폴더만(보관된 것 포함, 새로 만들지 않음, 밖을 가리키는 링크 폴더는 안 됨)."""
    s = str(play if play is not None else "").strip()
    if not (s.isdigit() and s.isascii()):
        raise Bad("play는 롤플레이 번호(list_plays의 session)다")
    n = int(s)
    plays = (root / "plays").resolve()
    base = root / "plays" / str(n)
    if not base.is_dir() or base.resolve() != plays / str(n) or not _inside(plays, root):
        raise Bad(f"롤플레이 {n}의 설정 폴더(plays/{n}/)가 없다 — list_plays로 번호를 찾아라")
    return n


def write_play_file(root: Path, args: dict) -> dict:
    """홈 노바가 롤플레이 하나의 plays/<번호>/ 파일을 쓴다(UP-371 B) — 세션 write_file 검사 그대로, 다만 빈 글(지우기)은 거절."""
    n = any_play(root, args.get("play"))
    if not str(args.get("text") or "").strip():
        raise Bad("빈 글은 쓸 수 없다 — 홈 노바는 설정 파일을 지우지 않는다. 새 글 전체를 줘라")
    return write_file(n, root, args)


def run_home(engine, sid: int, op: str, args: dict) -> dict:
    """홈 op(HOME_OPS) — 대상 정확히 `rp`인 노바 대화만(run이 가른다)."""
    repo_id, root = home_root(engine)
    if op == "read_common":
        return read_common(root)
    if op == "list_plays":
        return list_plays(engine, repo_id, root)
    if op == "read_any_play":
        return read_play(any_play(root, args.get("play")), root)
    _owner_said(engine, sid, args)
    return write_common(root, args) if op == "write_common" else write_play_file(root, args)


def run(engine, sid: int, op: str, args: dict) -> dict:
    s = engine.store.session(sid)
    scope, target = (s or {}).get("scope"), (s or {}).get("scope_target")
    home = bool(s) and profile.rp_home_allowed(scope, target)
    if not s or not (home or profile.rp_allowed(scope, target)):
        return {"ok": False, "error": "이 대화는 롤플레이 설정을 볼 수 없다"}
    ops = HOME_OPS if home else OPS  # 홈 대화는 홈 op만, 세션 대화는 세션 op만 — 엇갈려 부르면 거절
    if op not in ops:
        return {"ok": False, "error": f"이 대화의 op는 {'·'.join(ops)}다"}
    try:
        if home:
            return run_home(engine, sid, op, args)
        n, root = play_of(engine, target)
        if op == "read_play":
            return read_play(n, root)
        _owner_said(engine, sid, args)
        return write_file(n, root, args) if op == "write_file" else use_scene(n, root, args)
    except Bad as e:
        return {"ok": False, "error": str(e)}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "error": f"롤플레이 파일을 다루지 못했다 — {e}. 집주인에게 그대로 알려라"}


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 집주인에게 전한다."""
    engine._live_turn(sid, turn_id)
    return await asyncio.to_thread(run, engine, sid, op, args)
