"""파일 노바 도구(집주인 지시 LEADER-1361 3번, 명세 UX-434) — 로컬 창구 `/files/{op}`(rc_local.py)가 부른다.

엔진 훅 `/v1/hook/files`(ccengine/filesdesk.py)이 세션 대상과 쓰기의 확인 말(owner_said)을 본 뒤 넘긴다. 여기는 파일 화면과 같은 길
(routers/files.perform — 맥미니 files_local · 연결된 PC files_remote, files_log 한 줄)로 집주인 몫으로 부른다. 쓰기 기록에는 `by: "nova"`.
- 진짜로 지우는 도구는 없다 — 지우기는 늘 휴지통(trash).
- 이 휴대폰·이 PC(`local`) 파일은 서버가 만질 수 없다(앱 안 파일) — 거절하고 그대로 알리게 한다.
- 기기 사이 옮기기는 없다(같은 기기 안만).
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from .files import ERRORS, FilesError, check_name, check_path
from .rc import FS_PATHS_MAX
from .routers.files import SERVER, perform

READ_OPS = ("list_dir", "stat")
WRITE_OPS = ("rename", "move", "trash", "mkdir")
OPS = READ_OPS + WRITE_OPS
LOCAL = "local"
TOPIC = "files"  # 쓰기 뒤 집주인 앱에 보내는 ui 알림 주제(앱 FilesNova.TOPIC — 열린 폴더 화면이 다시 읽는다)
LIST_SHOW = 300  # 노바에게 보이는 폴더 항목 수(긴 목록이 대화 맥락을 다 먹지 않게) — 넘으면 truncated
LOCAL_ERROR = "이 휴대폰·이 PC 파일은 아직 바꿀 수 없어요 — 계획을 세우지 말고 그대로 알려라"
# 노바가 그대로 전할 한국어(파일 화면 ERRORS와 같되, 옛 데스크톱 앱만 노바 말투로 — 명세)
NEEDS_UPDATE = "그 PC의 Moonlet을 업데이트해야 해요"


def _message(e: FilesError) -> str:
    return NEEDS_UPDATE if e.code in ("needs_update", "unsupported") else e.detail


def _fail(item: dict) -> dict:
    code = item.get("code") or "failed"
    msg = NEEDS_UPDATE if code in ("needs_update", "unsupported") else (item.get("message") or ERRORS.get(code, (0, "실패했어요"))[1])
    return {"path": item.get("path"), "error": msg}


def _paths(args: dict) -> list[str]:
    paths = args.get("paths")
    if not isinstance(paths, list) or not 1 <= len(paths) <= FS_PATHS_MAX:
        raise FilesError("bad_args", f"paths는 1~{FS_PATHS_MAX}개 경로다(한 계획은 {FS_PATHS_MAX}건까지)")
    return [check_path(p) for p in paths]


def _entry(e: dict) -> dict:
    out = {k: e.get(k) for k in ("name", "path", "kind", "size", "mtime")}
    if e.get("hidden"):
        out["hidden"] = True
    return out


async def run(app: FastAPI, user_id: int, op: str, args: dict[str, Any]) -> dict[str, Any]:
    """도구 하나. 결과는 늘 {ok, …} — 실패는 {ok: False, error}(노바가 그대로 전한다)."""
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    target = str(args.get("target") or "")
    if target == LOCAL:
        return {"ok": False, "error": LOCAL_ERROR}
    if not target:
        return {"ok": False, "error": "target(기기 — 맥미니는 server, 연결된 PC는 그 기기 id)을 줘라"}
    by = {"by": "nova"}
    try:
        match op:
            case "list_dir":
                path = str(args.get("path") or "")
                if not path:
                    r = await perform(app, user_id, target, "roots", {**by}, lambda f: f.roots(), lambda f, d: f.roots(d))
                    return {"ok": True, **r}
                path = check_path(path)
                r = await perform(app, user_id, target, "list", {"path": path, **by},
                                  lambda f: f.list(path), lambda f, d: f.list(d, path))
                entries = r.get("entries") or []
                return {"ok": True, "path": r.get("path"), "parent": r.get("parent"), "total": r.get("total"),
                        "truncated": bool(r.get("truncated")) or len(entries) > LIST_SHOW,
                        "entries": [_entry(e) for e in entries[:LIST_SHOW]]}
            case "stat":
                path = check_path(args.get("path"))
                r = await perform(app, user_id, target, "stat", {"path": path, **by}, lambda f: f.stat(path), lambda f, d: f.stat(d, path))
                return {"ok": True, **_entry(r)}
            case "mkdir":
                path = check_path(args.get("path"))
                r = await perform(app, user_id, target, "mkdir", {"path": path, **by},
                                  lambda f: f.mkdir(path), lambda f, d: f.mkdir(d, path))
                return {"ok": True, "made": r.get("path") or path}
            case "rename":
                path, name = check_path(args.get("path")), check_name(args.get("name"))
                r = await perform(app, user_id, target, "rename", {"path": path, "to": name, **by},
                                  lambda f: f.rename(path, name), lambda f, d: f.rename(d, path, name))
                return {"ok": True, "from": path, "to": r.get("path") or name}
            case "move":
                paths, to_dir = _paths(args), check_path(args.get("to_dir"))
                r = await perform(app, user_id, target, "move", {"paths": paths, "count": len(paths), "to_dir": to_dir, **by},
                                  lambda f: f.move(paths, to_dir), lambda f, d: f.move(d, paths, to_dir))
                return {"ok": True, "done": r["done"], "failed": [_fail(f) for f in r["failed"]]}
            case "trash":
                paths = _paths(args)
                # 휴지통 줄에는 원래 경로를 모두 남긴다(되살리기가 쓸 수 있게 — 명세, 9번)
                r = await perform(app, user_id, target, "trash", {"paths": paths, "count": len(paths), **by},
                                  lambda f: f.trash(paths), lambda f, d: f.trash(d, paths))
                return {"ok": True, "done": r["done"], "failed": [_fail(f) for f in r["failed"]]}
    except FilesError as e:
        return {"ok": False, "error": _message(e), "code": e.code}
    return {"ok": False, "error": "모르는 op"}


__all__ = ["OPS", "READ_OPS", "WRITE_OPS", "SERVER", "run"]
