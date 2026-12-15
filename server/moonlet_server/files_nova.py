"""파일 노바 도구(집주인 지시 LEADER-1361 3번, 명세 UX-434) — 로컬 창구 `/files/{op}`(rc_local.py)가 부른다.

엔진 훅 `/v1/hook/files`(ccengine/filesdesk.py)이 세션 대상과 쓰기의 확인 말(owner_said)을 본 뒤 넘긴다. 여기는 파일 화면과 같은 길
(routers/files.perform — 맥미니 files_local · 연결된 PC files_remote, files_log 한 줄)로 집주인 몫으로 부른다. 쓰기 기록에는 `by: "nova"`.
- 진짜로 지우는 도구는 없다 — 지우기는 늘 휴지통(trash).
- 이 휴대폰·이 PC(`local`) 파일은 서버가 만질 수 없다(앱 안 파일) — 바꾸기는 거절하고 그대로 알리게 한다.
  읽기(폴더 보기·파일 읽기)는 그 대화를 열어 둔 앱이 읽어 넘긴다(files_bridge.py, LEADER-1360).
- 기기 사이 옮기기는 없다(같은 기기 안만).

파일 읽기 도구(집주인 지시 LEADER-1360, 설계 UX-433 — inspect·read·archive_list·archive_read·zip_check): 기기마다 바이트 범위 읽기만
(맥미니 직접 · 연결된 PC rc `fs_read` · local 앱)하고, 해석은 files_read.py 한 곳에서 한다. 압축을 기기에 풀어 쓰지 않는다(UP-410 ㄱ).
맥미니의 보호 폴더(도는 서버 ~/srv/moonlet — 설정·비밀)는 읽지 않는다(읽은 내용이 노바 백엔드로 가므로).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from . import files_bundle, files_read, files_scope
from .files import ERRORS, FilesError, check_name, check_path, check_query, is_within
from .files_local import entry as local_entry
from .rc import FS_PATHS_MAX
from .routers.files import SERVER, perform

# find(이름을 몰라도 모든 기기에서 찾기, LEADER-1362 1번 1단계, 명세 UX-435): 파일 첫 화면 찾기(routers/files.search)와 같은 길을
# 기기마다 나란히 부른다 — 기기마다 50개·10초 한도 그대로. 내용은 보내지 않는다(이름·경로·크기·날짜와 내용으로 맞았는지만).
FIND_KINDS: dict[str, frozenset[str]] = {
    "document": frozenset({"pdf", "hwp", "hwpx", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md"}),
    "image": frozenset({"jpg", "jpeg", "png", "gif", "heic", "heif", "webp", "bmp", "tif", "tiff", "raw", "dng", "svg"}),
    "video": frozenset({"mp4", "mov", "m4v", "avi", "mkv", "wmv", "webm", "3gp", "mts"}),
    "archive": frozenset({"zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "xz", "alz", "egg", "dmg", "iso"}),
}
LOCAL_SKIP = "이 기기 파일은 아직 노바가 못 찾아요"
SERVER_LABEL = "맥미니"


def _never_shown(path: str) -> bool:
    """어느 기기에서 왔든 노바에게 내지 않는 곳: 숨김 폴더(.ssh·.git 등)·node_modules·Keychains·`srv/moonlet`(운영 데이터·비밀 값).
    기기 쪽 찾기(search_skip·protected)가 이미 빼지만 노바 결과는 한 번 더 거른다."""
    parts = [p.lower() for p in re.split(r"[\\/]+", path) if p]
    if any(p.startswith(".") or p in ("node_modules", "keychains") for p in parts):
        return True
    return any(a == "srv" and b == "moonlet" for a, b in zip(parts, parts[1:]))


def _day(value: Any, name: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise FilesError("bad_args", f"{name}는 YYYY-MM-DD 날짜다") from None


def _find_targets(app: FastAPI, devices: Any) -> tuple[list[tuple[str, str]], list[dict]]:
    """찾을 기기 [(id, 이름)]와 건너뛴 기기 [{device, reason}]. 집주인 계정 기기만(not_owner는 아예 안 보인다 — 가족 기기)."""
    want = None
    if devices not in (None, [], ""):
        if not isinstance(devices, list) or not all(isinstance(d, str) for d in devices):
            raise FilesError("bad_args", "devices는 기기 id 목록이다(맥미니 \"server\")")
        want = set(devices)
    targets: list[tuple[str, str]] = []
    skipped: list[dict] = []
    if want is None or SERVER in want:
        targets.append((SERVER, SERVER_LABEL))
    if want is None or LOCAL in want:
        skipped.append({"device": "이 휴대폰/이 PC", "reason": LOCAL_SKIP})
    known = {SERVER, LOCAL}
    for d in app.state.rc.devices():
        if d["reason"] == "not_owner":
            continue
        known.add(d["id"])
        if want is not None and d["id"] not in want:
            continue
        name = d.get("alias") or d.get("host") or f"기기 {d['id'][:8]}"
        reason = None if d["reason"] == "files_only" else d["reason"]
        if reason is None and "fs_search" not in (d.get("ops") or ()):
            reason = "needs_update"
        if reason is None:
            targets.append((d["id"], name))
        else:
            msg = NEEDS_UPDATE if reason in ("needs_update", "unsupported") else ERRORS.get(reason, (0, "준비되지 않았어요"))[1]
            skipped.append({"device": name, "reason": msg})
    for d in sorted((want or set()) - known):
        skipped.append({"device": d, "reason": "그런 기기가 없어요(집주인 계정 기기만 찾는다)"})
    return targets, skipped


async def _find(app: FastAPI, user_id: int, args: dict[str, Any]) -> dict[str, Any]:
    q = check_query(args.get("query"))
    kind = str(args.get("kind") or "any")
    if kind != "any" and kind not in FIND_KINDS:
        raise FilesError("bad_args", f"kind는 {'·'.join(FIND_KINDS)}·any다")
    after, before = _day(args.get("modified_after"), "modified_after"), _day(args.get("modified_before"), "modified_before")
    targets, skipped = _find_targets(app, args.get("devices"))

    async def one(target: str):
        try:
            return await perform(app, user_id, target, "search", {"q": q[:100], "by": "nova"},
                                 lambda f: f.search(q), lambda f, d: f.search(d, q))
        except FilesError as e:
            return e

    found = await asyncio.gather(*(one(t) for t, _ in targets))
    results, notes = [], []
    for (target, name), r in zip(targets, found):
        if isinstance(r, FilesError):
            skipped.append({"device": name, "reason": _message(r)})
            continue
        if r.get("truncated"):
            notes.append(f"{name}: 50개가 넘어 앞 50개만 봤다 — 낱말을 좁혀 다시 찾아라")
        if r.get("timed_out"):
            notes.append(f"{name}: 10초 안에 다 못 찾았다")
        for e in r.get("entries") or []:
            path = str(e.get("path") or "")
            if not path or _never_shown(path):
                continue
            ext = str(e.get("name") or "").rpartition(".")[2].lower() if "." in str(e.get("name") or "") else ""
            if kind != "any" and (e.get("kind") == "dir" or ext not in FIND_KINDS[kind]):
                continue
            mtime = e.get("mtime")
            day = datetime.fromtimestamp(mtime / 1000).date() if isinstance(mtime, (int, float)) else None
            if (after and (day is None or day < after)) or (before and (day is None or day > before)):
                continue
            results.append({"device": name, "target": target, "name": e.get("name"), "path": path, "kind": e.get("kind"),
                            "size": e.get("size"), "modified": day.isoformat() if day else None,
                            "content_match": e.get("match") == "content"})
    # today: 오늘(한국) — 서류 묶음 계획의 '만들 곳' 날짜와 "작년" 같은 때를 노바가 짐작하지 않게
    out: dict[str, Any] = {"ok": True, "query": q, "today": files_bundle.today().isoformat(), "count": len(results), "results": results,
                           "skipped": skipped}
    if notes:
        out["notes"] = notes
    return out


FILE_OPS = ("inspect", "read", "archive_list", "archive_read", "zip_check")
# storage_scan = 저장 공간 분석(파일 메뉴 개선 10번) — 분석 화면 [큰 파일·중복 찾기]와 같은 함수(files_storage.scan · 기기 fs_scan)
READ_OPS = ("find", "list_dir", "stat", "storage_scan") + FILE_OPS
WRITE_OPS = ("rename", "move", "trash", "mkdir")
# 주간 정리안(LEADER-1362 3번, files_tidy.py): 정리안 보기·끝내기·때 바꾸기(tidy_schedule은 엔진이 owner_said를 본다)
TIDY_OPS = ("tidy_plan", "tidy_close", "tidy_schedule")
# 읽을 폴더 목록(LEADER-1362 1번 2단계, files_scope.py — 집주인 결정 UP-417 D) · 두 버전 비교(2번)
SCOPE_OPS = ("read_scope", "allow_folder", "disallow_folder")
BUNDLE = "bundle"  # 서류 묶음(LEADER-1362 4번 — files_bundle.py): 맥미니에 폴더·PDF로 복사
OPS = READ_OPS + WRITE_OPS + TIDY_OPS + SCOPE_OPS + ("compare", BUNDLE)
LOCAL = "local"
SERVER_BUDGET = 512 * 1024 * 1024  # 맥미니는 디스크라 한 호출에 많이 읽어도 싸다(zip 진단 CRC). 기기는 files_read.Source 기본(64MB)
TOPIC = "files"  # 쓰기 뒤 집주인 앱에 보내는 ui 알림 주제(앱 FilesNova.TOPIC — 열린 폴더 화면이 다시 읽는다)
LIST_SHOW = 300  # 노바에게 보이는 폴더 항목 수(긴 목록이 대화 맥락을 다 먹지 않게) — 넘으면 truncated
LOCAL_ERROR = "이 휴대폰·이 PC 파일은 아직 바꿀 수 없어요 — 계획을 세우지 말고 그대로 알려라"
LOCAL_SCAN = "이 휴대폰·이 PC 저장 공간은 노바가 못 훑는다 — 파일 화면 그 기기 카드 머리를 눌러 [큰 파일·중복 찾기]로 보라고 알려라"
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


def _file_entry(e: dict, path: str) -> dict:
    kind = e.get("kind")
    if kind == "dir" or (kind == "link" and (e.get("link") or {}).get("kind") == "dir") or e.get("link_kind") == "dir":
        raise FilesError("is_dir", "폴더예요 — 폴더는 list_dir로 본다")
    if e.get("readable") is False:
        raise FilesError("permission", "이 파일을 읽을 권한이 없어요")
    return {"name": str(e.get("name") or path), "size": int(e.get("size") or 0), "mtime": e.get("mtime")}


async def _server_source(f, path: str) -> files_read.Source:
    p = Path(check_path(path))
    if not p.is_absolute():
        raise FilesError("bad_args", "절대 경로여야 해요")
    real = Path(os.path.realpath(p))
    if real == f.protected or is_within(real, f.protected):
        raise FilesError("protected", "Moonlet 서버가 쓰는 폴더(설정·비밀)라 노바가 읽지 않아요")
    try:
        e = _file_entry(await asyncio.to_thread(local_entry, p), path)
    except OSError:
        raise FilesError("not_found") from None

    def pread(offset: int, n: int) -> bytes:
        with open(p, "rb") as fh:
            fh.seek(offset)
            return fh.read(n)

    async def read(offset: int, n: int) -> bytes:
        try:
            return await asyncio.to_thread(pread, offset, n)
        except OSError:
            raise FilesError("failed", "파일을 읽다 실패했어요") from None

    async def thumb(side: int) -> bytes:
        return await asyncio.to_thread(f.thumb_fn, p, side)

    return files_read.Source(e["name"], str(p), e["size"], e["mtime"], read, thumb, budget=SERVER_BUDGET)


async def _remote_source(f, device_id: str, path: str) -> files_read.Source:
    e = _file_entry(await f.stat(device_id, path), path)
    return files_read.Source(e["name"], path, e["size"], e["mtime"],
                             lambda o, n: f.read(device_id, path, o, n),
                             lambda side: f.preview(device_id, path, "thumb", side))


async def _local_source(bridge, session: int | None, path: str) -> files_read.Source:
    e = _file_entry(await bridge.call(session, "stat", {"path": path}), path)
    return files_read.Source(e["name"], path, e["size"], e["mtime"],
                             lambda o, n: bridge.read(session, path, o, n),
                             lambda side: bridge.thumb(session, path, side))


def _device_name(app: FastAPI, target: str, path: str = "") -> str:
    """노바가 말할 기기 이름(위치 줄은 늘 기기 이름부터 — UX-435)."""
    if target == SERVER:
        return SERVER_LABEL
    if target == LOCAL:
        return "이 휴대폰" if str(path).startswith(("/storage/", "/sdcard")) else "이 PC"
    d = next((d for d in app.state.rc.devices() if d["id"] == target), None)
    return (d.get("alias") or d.get("host") or f"기기 {target[:8]}") if d else f"기기 {target[:8]}"


def _owner_devices(app: FastAPI) -> list[tuple[str, str]]:
    """읽기 목록을 둘 수 있는 기기 [(target, 이름)] — 맥미니·이 기기·집주인 계정 연결 PC(가족 기기 not_owner는 빼고)."""
    out = [(SERVER, SERVER_LABEL), (LOCAL, "이 휴대폰/이 PC")]
    for d in app.state.rc.devices():
        if d["reason"] != "not_owner":
            out.append((d["id"], d.get("alias") or d.get("host") or f"기기 {d['id'][:8]}"))
    return out


async def _scope_error(app: FastAPI, target: str, path: str, why: Any) -> dict[str, Any] | None:
    """읽을 폴더 규칙(files_scope) — 읽어도 되면 None. why는 엔진이 맞대 본 값(pointed|self), 그 밖은 self로."""
    if target == SERVER and files_scope.never_read(os.path.realpath(path)):  # 링크로 숨김·보호 폴더를 가리켜도
        return {"ok": False, "code": "protected", "error": "숨김·보호 폴더(설정·비밀)라 노바가 읽지 않아요 — 그대로 알려라"}
    why = "pointed" if why == "pointed" else "self"
    return await asyncio.to_thread(files_scope.check, app.state.db, target, _device_name(app, target, path), path, why)


async def _scope_tool(app: FastAPI, op: str, args: dict) -> dict[str, Any]:
    """read_scope · allow_folder · disallow_folder(뒤 둘은 엔진이 owner_said를 맞대 봤다)."""
    devices = _owner_devices(app)
    if op == "read_scope":
        return await asyncio.to_thread(files_scope.scope, app.state.db, devices)
    target = str(args.get("device") or "")
    if target not in dict(devices):
        return {"ok": False, "error": "device는 기기 id다(맥미니 server · 이 기기 local · 연결된 PC는 read_scope의 target) — 집주인 기기만"}
    fn = files_scope.allow if op == "allow_folder" else files_scope.disallow
    try:
        r = await asyncio.to_thread(fn, app.state.db, target, args.get("folder"))
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if r.get("ok"):
        r = {**r, "device": dict(devices)[target], "target": target}
    return r


async def _side_lines(app: FastAPI, user_id: int, side: dict, session: int | None) -> tuple[list[str], list[int | None], bool]:
    """compare 한쪽: 그 기기 읽기 길로 글 줄을 뽑는다(files_log 한 줄, op compare). 못 하면 ValueError(한국어)."""
    target, path = str(side.get("target") or ""), check_path(side.get("path"))
    log = {"path": path, "by": "nova"}

    async def lines(source):
        return await files_read.text_lines(await source)

    if target == LOCAL:
        return await _local_logged(app, user_id, "compare", log,
                                   lambda: lines(_local_source(app.state.files_bridge, session, path)))
    return await perform(app, user_id, target, "compare", log,
                         lambda f: lines(_server_source(f, path)), lambda f, d: lines(_remote_source(f, d, path)))


async def _compare(app: FastAPI, user_id: int, args: dict, session: int | None) -> dict[str, Any]:
    sides = [args.get("a"), args.get("b")]
    if not all(isinstance(s, dict) and s.get("target") and s.get("path") for s in sides):
        return {"ok": False, "error": "a·b는 각각 {target, path}다(두 파일은 다른 기기여도 된다)"}
    for label, s in zip("ab", sides):
        if bad := await _scope_error(app, str(s["target"]), str(s["path"]), s.get("why")):
            return {**bad, "side": label}
    got = []
    for label, s in zip("ab", sides):
        try:
            got.append(await _side_lines(app, user_id, s, session))
        except ValueError as e:
            return {"ok": False, "side": label, "error": f"{s['path']}: {e}"}
        except FilesError as e:
            return {"ok": False, "side": label, "error": f"{_device_name(app, str(s['target']), str(s['path']))}: {_message(e)}"}
    out = await asyncio.to_thread(files_read.diff, got[0][:2], got[1][:2])
    names = [f"{_device_name(app, str(s['target']), str(s['path']))} · {s['path']}" for s in sides]
    cut = [n for n, g in zip(names, got) if g[2]]
    res: dict[str, Any] = {"ok": True, "a": names[0], "b": names[1], **out}
    if cut:
        res["cut"] = f"1MB가 넘어 앞부분만 비교했다: {', '.join(cut)}"
    return res


async def _read_file(app: FastAPI, user_id: int, target: str, op: str, args: dict, session: int | None) -> dict[str, Any]:
    """읽기 도구(FILE_OPS) — 읽을 폴더 규칙을 본 뒤 기기에 맞는 Source를 만들어 files_read에 넘긴다. 결과와 상관없이 files_log 한 줄(by nova)."""
    path = check_path(args.get("path"))
    if bad := await _scope_error(app, target, path, args.get("why")):
        return bad
    log = {"path": path, "by": "nova"} | ({"member": str(args.get("member"))[:300]} if args.get("member") else {})
    if target == LOCAL:
        return await _local_logged(app, user_id, op, log, lambda: _local_file(app, session, path, op, args))
    return await perform(app, user_id, target, op, log,
                         lambda f: _then(_server_source(f, path), op, args),
                         lambda f, d: _then(_remote_source(f, d, path), op, args))


async def _then(source, op: str, args: dict) -> dict[str, Any]:
    return await files_read.run(await source, op, args)


async def _local_file(app: FastAPI, session: int | None, path: str, op: str, args: dict) -> dict[str, Any]:
    return await files_read.run(await _local_source(app.state.files_bridge, session, path), op, args)


async def _local_logged(app: FastAPI, user_id: int, op: str, log: dict, call) -> dict[str, Any]:
    """local 읽기도 파일 화면 기록(files_log)에 한 줄 — host는 '이 기기'."""
    started, error = time.monotonic(), None
    try:
        return await call()
    except FilesError as e:
        error = e.code
        raise
    finally:
        app.state.files.record({"op": op, "target": LOCAL, "host": "이 기기", **log, "ok": error is None, "error": error,
                                "ms": int((time.monotonic() - started) * 1000)}, user_id=user_id)


async def _local_dir(app: FastAPI, user_id: int, op: str, args: dict, session: int | None) -> dict[str, Any]:
    bridge = app.state.files_bridge
    path = str(args.get("path") or "")
    log = {"path": path, "by": "nova"}
    if op == "stat":
        r = await _local_logged(app, user_id, "stat", log, lambda: bridge.call(session, "stat", {"path": check_path(path)}))
        return {"ok": True, **_entry(r)}
    if not path:
        r = await _local_logged(app, user_id, "roots", log, lambda: bridge.call(session, "roots", {}))
        return {"ok": True, **r}
    r = await _local_logged(app, user_id, "list", log, lambda: bridge.call(session, "list", {"path": check_path(path)}))
    entries = r.get("entries") or []
    return {"ok": True, "path": r.get("path"), "parent": r.get("parent"), "total": r.get("total"),
            "truncated": bool(r.get("truncated")) or len(entries) > LIST_SHOW, "entries": [_entry(e) for e in entries[:LIST_SHOW]]}


PHONE_UPDATE = "이 휴대폰의 Moonlet 앱을 업데이트해야 해요"


def _local_message(e: FilesError) -> str:
    return PHONE_UPDATE if e.code == "bad_op" else _message(e)


async def _local_write(app: FastAPI, user_id: int, op: str, args: dict, session: int | None) -> dict[str, Any]:
    """정리안의 휴대폰 줄 실행(files_tidy.local_planned가 맞댔다) — 그 대화를 열어 둔 앱이 옮기기·새 폴더·이름 바꾸기를 한다."""
    bridge = app.state.files_bridge
    by = {"by": "nova"}
    if op == "mkdir":
        path = check_path(args.get("path"))
        r = await _local_logged(app, user_id, "mkdir", {"path": path, **by}, lambda: bridge.call(session, "mkdir", {"path": path}))
        return {"ok": True, "made": r.get("path") or path}
    if op == "rename":
        path, name = check_path(args.get("path")), check_name(args.get("name"))
        r = await _local_logged(app, user_id, "rename", {"path": path, "to": name, **by},
                                lambda: bridge.call(session, "rename", {"path": path, "name": name}))
        return {"ok": True, "from": path, "to": r.get("path") or name}
    paths, to_dir = _paths(args), check_path(args.get("to_dir"))
    done, failed = [], []
    for p in paths:  # 한 줄씩 — 같은 이름이 있으면 그 줄만 실패(덮지 않는다)
        try:
            await _local_logged(app, user_id, "move", {"path": p, "to_dir": to_dir, **by},
                                lambda p=p: bridge.call(session, "move", {"path": p, "to_dir": to_dir}))
            done.append(p)
        except FilesError as e:
            if e.code in ("not_open", "disconnected", "timeout", "bad_op"):
                raise
            failed.append({"path": p, "error": _local_message(e)})
    return {"ok": True, "done": done, "failed": failed}


def batch_of(session: int | None, owner_said: Any) -> str | None:
    """노바 쓰기 묶음 id — 같은 대화에서 같은 확인 말(owner_said)로 한 쓰기는 한 묶음이다(엔진이 '한 번 확인 = 그 계획 그대로만'을 지킨다)."""
    said = " ".join(str(owner_said or "").split())
    if session is None or not said:
        return None
    return f"{session}:{hashlib.sha1(said.encode()).hexdigest()[:10]}"


async def run(app: FastAPI, user_id: int, op: str, args: dict[str, Any], session: int | None = None) -> dict[str, Any]:
    """도구 하나. 결과는 늘 {ok, …} — 실패는 {ok: False, error}(노바가 그대로 전한다). session은 엔진 대화 번호(local 읽기가 그 대화를 연 기기를 찾는다)."""
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    if op == "find":  # 기기를 고르지 않는다 — 켜진 모든 기기(또는 devices)
        try:
            return await _find(app, user_id, args)
        except FilesError as e:
            return {"ok": False, "error": _message(e), "code": e.code}
    if op in TIDY_OPS:
        from . import files_tidy
        if op == "tidy_plan":  # Android에서 연 대화면 이 휴대폰 Download를 한 번 더한다(DV-14463)
            return await files_tidy.plan(app, user_id, args, session)
        return await asyncio.to_thread(files_tidy.tool, app.state.db, user_id, op, args)
    if op in SCOPE_OPS:
        return await _scope_tool(app, op, args)
    if op == "compare":
        try:
            return await _compare(app, user_id, args, session)
        except FilesError as e:
            return {"ok": False, "error": _message(e), "code": e.code}
    if op == BUNDLE:
        return await files_bundle.run(app, user_id, args, session)
    target = str(args.get("target") or "")
    if target == LOCAL and op in WRITE_OPS:
        from . import files_tidy
        if not await asyncio.to_thread(files_tidy.local_planned, app.state.db, user_id, op, args):
            return {"ok": False, "error": LOCAL_ERROR}
        try:
            return await _local_write(app, user_id, op, args, session)
        except FilesError as e:
            return {"ok": False, "error": _local_message(e), "code": e.code}
    if not target:
        return {"ok": False, "error": "target(기기 — 맥미니는 server, 연결된 PC는 그 기기 id, 이 휴대폰·이 PC는 local)을 줘라"}
    by = {"by": "nova"}
    if op in WRITE_OPS and (b := batch_of(session, args.get("owner_said"))):
        by["batch"] = b  # 한 번 확인에 한 여러 건 — [되돌리기] 한 번에 묶음 전부(LEADER-1361 9번)
    try:
        if op in FILE_OPS:
            return await _read_file(app, user_id, target, op, args, session)
        if target == LOCAL and op == "storage_scan":  # 이 기기 훑기는 앱 화면이 직접 한다(명세 UX-434 10번)
            return {"ok": False, "error": LOCAL_SCAN}
        if target == LOCAL:
            return await _local_dir(app, user_id, op, args, session)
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
            case "storage_scan":
                kind = args.get("kind")
                if kind not in ("large", "dup"):
                    return {"ok": False, "error": "kind는 large(큰 파일 50개)·dup(같은 파일 묶음)이다"}
                path = check_path(args.get("path")) if args.get("path") else None
                r = await perform(app, user_id, target, "scan", {"path": path, "kind": kind, **by},
                                  lambda f: f.scan(path, kind), lambda f, d: f.scan(d, path, kind))
                return {"ok": True, **r}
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


__all__ = ["OPS", "READ_OPS", "WRITE_OPS", "TIDY_OPS", "SERVER", "run"]
