"""롤플레이 훅 `/v1/hook/rp`(집주인 지시 LEADER-1210, 설계 AR-63 P2, 화면 UX-366) — 엔진 몫.

노바 롤플레이 대화의 도구(rp_mcp.py)가 부른다. 엔진은
  ① 노바 세션이 롤플레이 대상(profile.rp_allowed — 소속 nova, 대상 `rp:<세션 번호>`)인지 보고
  ② 그 번호의 세션이 보관되지 않은 그리핀 세션이고 그 레포가 롤플레이 레포(git config `ikran.nova = rp`)인지 본 뒤
  ③ 그 레포 `plays/<번호>/` 안의 설정 파일(play.md · scenes/ · prompts/)만 읽고 고친다. 다른 plays·레포 밖은 닿지 않는다.
쓰기(write_file·use_scene)는 owner_said가 이 노바 대화의 집주인 메시지에 실제로 있어야 돈다(tf send와 같은 확인 꼴, LEADER-753·769).
고친 뒤 `plays/<번호>/`의 그 파일만 커밋한다(되돌리기용). 상황극 대화에는 아무것도 넣지 않는다 — 다음 턴 `rp turn`이 새 설정을 싣는다.
"""

import asyncio
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from . import profile
from .newsconf import said_recently
from .rp_mcp import OPS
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


def run(engine, sid: int, op: str, args: dict) -> dict:
    s = engine.store.session(sid)
    if not s or not profile.rp_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 롤플레이 설정을 볼 수 없다"}
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    try:
        n, root = play_of(engine, s["scope_target"])
        if op == "read_play":
            return read_play(n, root)
        said = " ".join(str(args.get("owner_said") or "").split())[:500]
        if not said:
            raise Bad("owner_said(집주인이 이 대화에서 확인한 말, 원문 그대로)를 줘라 — 바뀔 내용을 전/후로 보이고 먼저 물어라")
        if not said_recently(engine.store, sid, said, recent=None):
            raise Bad("owner_said가 이 대화의 집주인 메시지에 없다 — 집주인이 실제로 쓴 말을 원문 그대로 넣어라. "
                      "아직 확인하지 않았으면 부르지 말고 먼저 물어라")
        return write_file(n, root, args) if op == "write_file" else use_scene(n, root, args)
    except Bad as e:
        return {"ok": False, "error": str(e)}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "error": f"롤플레이 파일을 다루지 못했다 — {e}. 집주인에게 그대로 알려라"}


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 집주인에게 전한다."""
    engine._live_turn(sid, turn_id)
    return await asyncio.to_thread(run, engine, sid, op, args)
