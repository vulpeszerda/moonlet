"""파일 탐색기 API(`files`, 설계 AR-51 2-1절) — 맥미니(`server`)와 데스크톱 기기(기기 id)를 같은 모양으로.

모든 길은 로그인 토큰 + 집주인 검사. 로그인 헤더 없는 길은 서명 링크 둘 — 받기 `/api/files/dl`(HMAC·10분)과
앱 안 재생 `/api/files/stream`(목적이 다른 HMAC·6~7시간, LEADER-1361 6번). 둘 다 부를 때마다 집주인을 다시 본다.
기기가 부르는 길(받기 조각 PUT·올리기 data·finish)은 기기의 로그인 토큰(집주인) + xfer 토큰(`X-Moonlet-Xfer`)을 함께 본다.
실패는 모두 `{"error": 코드, "detail": "한국어 한 줄"}`(files.FilesError) — 화면이 detail을 그대로 쓴다.
"""

import asyncio
import hmac
import logging
import mimetypes
import re
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from .. import wake
from ..deps import CurrentUser, SessionDep
from ..files import CHUNK, ERRORS, LOG_COLLECTION, STREAM_WAIT, FilesError, Transfers, Xfer, check_link, check_stream
from ..models import FileDeviceName, FileDeviceWake, FileDirCache, FileFavorite, FileRecent, FileTrash, Record, User, UserStatus
from ..ui import store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/files", tags=["files"])
DIR_CACHE_MAX = 50  # 기기마다 기억할 최근 폴더 수(LEADER-1361 2번)

SERVER = "server"
SERVER_NAME = "맥미니"
ALIAS_MAX = 40
SIZED_WAIT = 15.0  # 기기 받기: fs_send 답이 늦게 처리될 때 첫 조각이 기다리는 시간
READ_BLOCK = 1024 * 1024
UNDOABLE = ("rename", "move", "trash", "mkdir")  # 되돌릴 수 있는 쓰기(LEADER-1361 9번)
TRASH_DAYS = 30  # 휴지통 목록에 보이는 날 수(지난 줄은 목록에서만 뺀다)
NOVA_UNDO_MINUTES = 15  # 노바가 바꾼 묶음을 [되돌리기] 스낵바로 알릴 시간
NEEDS_UPDATE = "그 PC의 Moonlet을 업데이트해야 해요"


class PathBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class RenameBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=255)


class TrashBody(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=100)


class UploadBody(BaseModel):
    dir: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=0)
    on_conflict: Literal["fail", "rename", "replace"] = "fail"


class CopyBody(BaseModel):
    """기기끼리 보내기(LEADER-1361 7번): [from_target]의 [path] 파일을 [to_target]의 [dir] 폴더로 복사(원본은 그대로)."""
    from_target: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1, max_length=4096)
    to_target: str = Field(min_length=1, max_length=200)
    dir: str = Field(min_length=1, max_length=4096)
    on_conflict: Literal["fail", "rename", "replace"] = "fail"


class FinishBody(BaseModel):
    ok: bool
    error: dict | None = None
    path: str | None = Field(default=None, max_length=4096)  # 기기가 실제로 쓴 경로(rename이면 바뀐 이름)


XferToken = Annotated[str | None, Header(alias="X-Moonlet-Xfer")]


def _owner(user: User) -> None:
    if not user.is_owner:
        raise FilesError("not_owner")


def _transfers(request: Request) -> Transfers:
    return request.app.state.files


def _device(request: Request, target: str) -> str:
    return device_of(request.app, target)


def device_of(app, target: str) -> str:
    """기기 대상 확인 — 집주인 계정의 데스크톱 기기만."""
    for d in app.state.rc.devices():
        if d["id"] == target and d["reason"] != "not_owner":
            return target
    raise FilesError("not_found", "기기가 없어요")


async def _do(request: Request, user: User, target: str, op: str, log: dict, local_call, remote_call):
    _owner(user)
    return await perform(request.app, user.id, target, op, log, local_call, remote_call)


async def perform(app, user_id: int, target: str, op: str, log: dict, local_call, remote_call):
    """대상에 따라 맥미니·기기로 나눠 부르고, 결과와 상관없이 files_log에 한 줄. 파일 화면과 파일 노바 쓰기 도구(files_nova.py)가 함께 쓴다.
    되돌릴 수 있는 쓰기(UNDOABLE)는 결과에 그 줄 id `log_id`를 붙이고, 휴지통은 file_trash에 원래 자리를 남긴다(LEADER-1361 9번)."""
    started = time.monotonic()
    transfers: Transfers = app.state.files
    host = "맥미니" if target == SERVER else ""
    error = None
    result = None
    try:
        if target == SERVER:
            result = await local_call(app.state.files_local)
        else:
            device_id = device_of(app, target)
            host = app.state.rc.host(device_id)
            result = await remote_call(app.state.files_remote, device_id)
        if isinstance(result, dict):
            if op == "list":
                log.update(count=result.get("total"), truncated=result.get("truncated") or None)
            elif op == "search":
                log.update(count=len(result.get("entries") or []), truncated=result.get("truncated") or None,
                           timed_out=result.get("timed_out") or None)
            elif op in ("trash", "move"):
                log.update(failed=len(result.get("failed") or []) or None)
            elif op == "scan":
                log.update(count=len(result.get("entries") or result.get("groups") or []), files=result.get("files"),
                           partial=result.get("partial") or None)
        return result
    except FilesError as e:
        error = e.code
        raise
    finally:
        log_id = transfers.record({"op": op, "target": target, "host": host, **log, "ok": error is None, "error": error,
                                   "ms": int((time.monotonic() - started) * 1000)}, user_id=user_id)
        if error is None and isinstance(result, dict) and op in UNDOABLE:
            if op == "trash":
                _remember_trash(app.state.db, target, log_id, str(log.get("by") or "owner"), result.get("items") or [])
            if log_id is not None:
                result["log_id"] = log_id


# ---- 대상 목록 ----

@router.get("/targets")
def targets(user: CurrentUser, request: Request, session: SessionDep) -> list[dict]:
    """기기에 묻지 않고 서버가 아는 것만(빠르게). 준비 안 된 기기는 reason·detail(화면이 알약·이유로).

    name = 집주인이 붙인 별칭(alias) → 기기가 알린 이름(host, 꺼져도 file_device_names에 남음) → `기기 <앞 8자>`(LEADER-1361 1번).
    """
    _owner(user)
    server_row = session.get(FileDeviceName, SERVER)
    server_alias = server_row.alias if server_row else None
    out = [{"id": SERVER, "name": server_alias or SERVER_NAME, "alias": server_alias, "host": SERVER_NAME,
            "kind": "server", "os": "macos", "online": True, "ready": True, "reason": None, "detail": None,
            "last_seen": None, "wakeable": False}]
    nets = {w.device_id: w for w in session.scalars(select(FileDeviceWake))}
    here = wake.server_ip() if nets else None
    for d in request.app.state.rc.devices():
        if d["reason"] == "not_owner":
            continue
        reason = None if d["reason"] == "files_only" else d["reason"]
        if reason is None and "fs_list" not in (d.get("ops") or ()):
            reason = "needs_update"
        net = nets.get(d["id"])
        out.append({"id": d["id"], "name": d.get("alias") or d["host"] or f"기기 {d['id'][:8]}",
                    "alias": d.get("alias"), "host": d["host"] or None, "kind": "desktop", "os": d.get("os"),
                    "online": d["online"], "ready": reason is None, "reason": reason,
                    "detail": ERRORS[reason][1] if reason else None, "last_seen": d.get("last_seen"),
                    # 깨울 수 있나(LEADER-1361 2번): 꺼져 있고, MAC을 알고, 마지막 사설 IP가 맥미니와 같은 서브넷
                    "wakeable": not d["online"] and net is not None and wake.wakeable(net.mac, net.ip, here)})
    return out


@router.post("/targets/{target}/wake")
def wake_target(target: str, user: CurrentUser, request: Request, session: SessionDep) -> dict:
    """꺼진 PC 깨우기(Wake-on-LAN) — 맥미니가 매직 패킷을 브로드캐스트로 보낸다. 집주인만. 결과와 상관없이 files_log에 한 줄.
    켜졌는지는 앱이 targets를 다시 보며 안다(보낸 것이 곧 켜짐은 아니다)."""
    _owner(user)
    started = time.monotonic()
    error = None
    try:
        _device(request, target)
        net = session.get(FileDeviceWake, target)
        if net is None or not wake.wakeable(net.mac, net.ip, wake.server_ip()):
            raise FilesError("unsupported", "이 기기는 네트워크로 깨울 수 없어요")
        try:
            wake.send(net.mac, net.ip)
        except OSError as e:
            raise FilesError("failed", f"깨우기 신호를 못 보냈어요({e.strerror or e})") from None
        return {"ok": True}
    except FilesError as e:
        error = e.code
        raise
    finally:
        _transfers(request).record({"op": "wake", "target": target, "host": request.app.state.rc.host(target),
                                    "ok": error is None, "error": error,
                                    "ms": int((time.monotonic() - started) * 1000)}, user_id=user.id)


@router.get("/tidy")
def tidy(user: CurrentUser, request: Request) -> dict:
    """파일 첫 화면 맨 위 줄(LEADER-1362 3번, UX-435): 열린 주간 정리안 {id, count, summary} 또는 null. 집주인만."""
    from ..files_tidy import open_brief
    _owner(user)
    return {"tidy": open_brief(request.app.state.db, user.id)}


class BackupLogBody(BaseModel):
    """휴대폰 자동 백업 한 번(LEADER-1361 8번)의 결과 — 파일은 올리기 API로 이미 갔고, 이것은 files_log 한 줄만."""
    device: str = Field(min_length=1, max_length=200)  # 백업 폴더 이름(~/Moonlet 백업/<device>)
    trigger: Literal["auto", "now"] = "auto"
    count: int = Field(ge=0)  # 새로 보낸 파일 수
    skipped: int = Field(default=0, ge=0)  # 이미 있어 건너뛴 수
    failed: int = Field(default=0, ge=0)
    error: str | None = Field(default=None, max_length=300)  # 멈춘 이유 한 줄(끝까지 돌았으면 null)
    ms: int = Field(default=0, ge=0)


@router.post("/backup-log")
def backup_log(body: BackupLogBody, user: CurrentUser, request: Request) -> dict:
    """휴대폰 자동 백업이 한 번 돌 때마다 files_log에 op=backup 한 줄(개수 포함). 집주인만."""
    _owner(user)
    _transfers(request).record({"op": "backup", "target": SERVER, "host": SERVER_NAME, "device": body.device,
                                "trigger": body.trigger, "count": body.count, "skipped": body.skipped,
                                "failed": body.failed or None, "ok": body.error is None and body.failed == 0,
                                "error": body.error, "ms": body.ms}, user_id=user.id)
    return {"ok": True}


class TargetNameBody(BaseModel):
    name: str = Field(max_length=200)  # 앞뒤 공백을 뗀 뒤 40자까지(아래에서 확인)


@router.post("/targets/{target}/name")
def rename_target(target: str, body: TargetNameBody, user: CurrentUser, request: Request, session: SessionDep) -> dict:
    """기기 별칭 바꾸기 — 빈 글이면 별칭을 지워 원래 이름으로 돌린다. 집주인만, 대상은 맥미니와 기기 목록의 기기."""
    _owner(user)
    if target != SERVER:
        _device(request, target)
    name = body.name.strip()
    if len(name) > ALIAS_MAX:
        raise FilesError("bad_name", f"이름은 {ALIAS_MAX}자까지예요")
    row = session.get(FileDeviceName, target) or FileDeviceName(device_id=target)
    row.alias = name or None
    row.updated_at = datetime.now(UTC)
    session.add(row)
    session.commit()
    return next(t for t in targets(user, request, session) if t["id"] == target)


# ---- 첫 화면 즐겨찾기·최근 연 파일(LEADER-1361 5번) ----
# 집주인 계정 하나 기준(표에 사용자 열 없음). 대상이 지금 기기 목록에 없어도 지우지 않는다 — 꺼진 기기 줄은 앱이 흐리게 그린다.

RECENT_MAX = 20


class FavoriteBody(BaseModel):
    target: str = Field(min_length=1, max_length=64)
    path: str = Field(min_length=1, max_length=4096)


class RecentBody(FavoriteBody):
    name: str = Field(min_length=1, max_length=255)


def _iso(at: datetime) -> str:
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def home_lists(session) -> dict:
    """즐겨찾기(넣은 순서)와 최근 연 파일(최근 것부터 20개). 7번 받는 곳 시트도 이것을 쓴다."""
    favs = session.scalars(select(FileFavorite).order_by(FileFavorite.added_at, FileFavorite.path)).all()
    recent = session.scalars(select(FileRecent).order_by(FileRecent.opened_at.desc()).limit(RECENT_MAX)).all()
    return {"favorites": [{"target": f.target, "path": f.path, "added_at": _iso(f.added_at)} for f in favs],
            "recent": [{"target": r.target, "path": r.path, "name": r.name, "opened_at": _iso(r.opened_at)} for r in recent]}


@router.get("/home")
def home(user: CurrentUser, session: SessionDep) -> dict:
    _owner(user)
    return home_lists(session)


@router.post("/favorites")
def add_favorite(body: FavoriteBody, user: CurrentUser, session: SessionDep) -> dict:
    """즐겨찾기에 넣기 — 이미 있으면 그대로."""
    _owner(user)
    if session.get(FileFavorite, (body.target, body.path)) is None:
        session.add(FileFavorite(target=body.target, path=body.path, added_at=datetime.now(UTC)))
        session.commit()
    return home_lists(session)


@router.delete("/favorites")
def remove_favorite(target: str, path: str, user: CurrentUser, session: SessionDep) -> dict:
    _owner(user)
    session.execute(delete(FileFavorite).where(FileFavorite.target == target, FileFavorite.path == path))
    session.commit()
    return home_lists(session)


@router.post("/recent")
def add_recent(body: RecentBody, user: CurrentUser, session: SessionDep) -> dict:
    """파일 메뉴에서 열거나 받은 파일 — 같은 파일이면 맨 위로 올리고, 20개를 넘는 오래된 줄은 지운다."""
    _owner(user)
    row = session.get(FileRecent, (body.target, body.path)) or FileRecent(target=body.target, path=body.path)
    row.name = body.name
    row.opened_at = datetime.now(UTC)
    session.add(row)
    session.commit()
    old = session.scalars(select(FileRecent).order_by(FileRecent.opened_at.desc()).offset(RECENT_MAX)).all()
    for r in old:
        session.delete(r)
    if old:
        session.commit()
    return home_lists(session)


@router.delete("/recent")
def remove_recent(target: str, path: str, user: CurrentUser, session: SessionDep) -> dict:
    """최근 목록에서 지우기(파일은 그대로)."""
    _owner(user)
    session.execute(delete(FileRecent).where(FileRecent.target == target, FileRecent.path == path))
    session.commit()
    return home_lists(session)


# ---- 전송(대상 길보다 먼저 — /xfer/…가 /{target}/…에 잡히지 않게) ----

@router.put("/xfer/{xfer_id}")
async def put_chunk(xfer_id: str, offset: int, user: CurrentUser, request: Request, token: XferToken = None) -> dict:
    _owner(user)
    transfers = _transfers(request)
    xfer = transfers.get(xfer_id, user.id)
    if xfer.dir in ("down", "copy"):  # 받기·보내기 조각은 기기가 올린다 — xfer 토큰이 있어야 한다
        _check_token(xfer, token)
        if xfer.sized is not None and not xfer.sized.is_set():
            try:
                await asyncio.wait_for(xfer.sized.wait(), SIZED_WAIT)
            except TimeoutError:
                raise FilesError("bad_state") from None
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > CHUNK:
        raise FilesError("too_large", f"조각은 {CHUNK}바이트까지예요", status=413)
    data = await request.body()
    received = await asyncio.to_thread(transfers.write_chunk, xfer, offset, data)
    if transfers.complete_if_full(xfer):
        await _complete(request, xfer)
    return {"received": received, "state": xfer.state}


async def _complete(request: Request, xfer: Xfer) -> None:
    if xfer.dir == "down":
        _transfers(request).mark_ready(xfer)
    elif xfer.dir == "copy":
        await hand_off(request.app, xfer)
    elif xfer.target == SERVER:
        await request.app.state.files_local.finish_upload(xfer)
    else:
        await request.app.state.files_remote.deliver(xfer)


async def hand_off(app, xfer: Xfer) -> None:
    """보내기: 원본 바이트가 맥미니에 닿았다(맥미니 원본은 바로) → 받는 쪽에 넘긴다. 맥미니는 제자리로, 기기는 fs_recv(기기가 받아 감)."""
    if xfer.to_target == SERVER:
        await app.state.files_local.copy_in(xfer)
    else:
        await app.state.files_remote.deliver(xfer)


@router.get("/xfer/{xfer_id}")
def get_xfer(xfer_id: str, user: CurrentUser, request: Request) -> dict:
    _owner(user)
    transfers = _transfers(request)
    return {"xfer": transfers.out(transfers.get(xfer_id, user.id))}


@router.delete("/xfer/{xfer_id}")
def cancel_xfer(xfer_id: str, user: CurrentUser, request: Request) -> dict:
    _owner(user)
    transfers = _transfers(request)
    xfer = transfers.get(xfer_id, user.id)
    if xfer.state in ("receiving", "delivering", "ready"):
        transfers.end(xfer, "canceled")  # 받기 ready면 링크도 닫힌다(/dl은 ready만 준다)
    return {"xfer": transfers.out(xfer)}


@router.get("/xfer/{xfer_id}/data")
async def xfer_data(xfer_id: str, user: CurrentUser, request: Request, token: XferToken = None,
                    range_header: Annotated[str | None, Header(alias="Range")] = None) -> Response:
    """올리기: 기기가 서버에 모인 파일을 받아 간다(Range로 이어받기). 내보낸 바이트를 delivered에 센다."""
    _owner(user)
    transfers = _transfers(request)
    xfer = transfers.get(xfer_id, user.id)
    _check_token(xfer, token)
    path = xfer.tmp or xfer.source  # 보내기의 맥미니 원본은 임시 파일 없이 원본을 바로
    if xfer.dir not in ("up", "copy") or xfer.state != "delivering" or path is None:
        raise FilesError("bad_state")
    start, end = 0, xfer.size - 1
    status = 200
    if range_header and (m := re.fullmatch(r"bytes=(\d+)-(\d*)", range_header.strip())):
        start = int(m.group(1))
        end = min(int(m.group(2)), xfer.size - 1) if m.group(2) else xfer.size - 1
        status = 206
        if start > end and xfer.size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{xfer.size}"})
    length = max(0, end - start + 1)

    async def stream() -> AsyncIterator[bytes]:
        position = start
        with path.open("rb") as f:
            f.seek(start)
            while position <= end:
                block = await asyncio.to_thread(f.read, min(READ_BLOCK, end - position + 1))
                if not block:
                    break
                position += len(block)
                xfer.delivered = max(xfer.delivered, position)
                xfer.touched = transfers.clock()
                yield block

    headers = {"Content-Length": str(length), "Accept-Ranges": "bytes"}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{xfer.size}"
    return StreamingResponse(stream(), status_code=status, headers=headers, media_type="application/octet-stream")


@router.post("/xfer/{xfer_id}/finish")
def xfer_finish(xfer_id: str, body: FinishBody, user: CurrentUser, request: Request, token: XferToken = None) -> dict:
    _owner(user)
    transfers = _transfers(request)
    xfer = transfers.get(xfer_id, user.id)
    _check_token(xfer, token)
    receiver = xfer.to_target if xfer.dir == "copy" else xfer.target
    if xfer.dir not in ("up", "copy") or receiver == SERVER:
        raise FilesError("bad_state")
    request.app.state.files_remote.finish(xfer, body.ok, body.error, body.path)
    return {"xfer": transfers.out(xfer)}


def _check_token(xfer: Xfer, token: str | None) -> None:
    # 기기 길(조각 PUT·data·finish)은 기기가 낀 전송만 — 맥미니끼리면 토큰을 쓸 일이 없다
    devices = {xfer.target, xfer.to_target} - {SERVER, None}
    if not devices or not token or not hmac.compare_digest(token.encode(), xfer.token.encode()):
        raise FilesError("bad_token")


@router.post("/copy")
async def copy(body: CopyBody, user: CurrentUser, request: Request) -> dict:
    """기기끼리 보내기(LEADER-1361 7번, UX-434) — 원본은 그대로 두는 복사. 앱(휴대폰)을 거치지 않는다.

    받는 쪽 폴더·같은 이름을 먼저 본다(같은 이름이면 바로 exists — 앱이 올리기와 같은 [둘 다 두기/바꾸기/건너뛰기]를 묻고 다시 부른다).
    원본이 기기면 fs_send로 조각을 맥미니 임시 파일에 모으고, 다 오면 받는 쪽에 넘긴다(기기는 fs_recv, 맥미니는 제자리로).
    맥미니 원본은 임시 파일 없이 바로 넘긴다. 임시 파일은 끝나면(성공·실패) 지운다 — 맥미니에 쌓아 두지 않는다.
    앱은 `GET /api/files/xfer/{id}`로 receiving → delivering → done을 본다. files_log에 op=copy 한 줄(끝날 때).
    """
    _owner(user)
    xfer = await start_copy(request.app, user.id, body.from_target, body.path, body.to_target, body.dir, body.on_conflict)
    return {"xfer": _transfers(request).out(xfer)}


async def start_copy(app, user_id: int, src: str, path: str, dst: str, dir: str, on_conflict: str, quiet: bool = False) -> Xfer:
    """보내기 한 건을 시작한다(파일 화면 /copy와 파일 노바 서류 묶음 files_bundle.py가 함께 쓴다). 끝은 xfer.state로 본다.
    quiet면 끝날 때 files_log 줄을 남기지 않는다(묶음은 묶음 하나에 한 줄)."""
    transfers: Transfers = app.state.files
    for t in (src, dst):
        if t != SERVER:
            device_of(app, t)
    if src == SERVER:
        source, size = await app.state.files_local.readable(path)
        name = source.name
    else:
        source, size = None, 0
        name = re.split(r"[\\/]", path.rstrip("\\/"))[-1] or path
    if dst == SERVER:
        dest = await app.state.files_local.writable(dir, name, on_conflict)
    else:
        dest = await app.state.files_remote.writable(dst, dir, name, on_conflict)
    # 맥미니끼리만 임시 파일이 필요 없는 길이 없다(복사본을 임시 파일로 만든 뒤 옮긴다)
    transfers.reserve(size, user_id, src, needs_tmp=src != SERVER or dst == SERVER)
    if dst != SERVER:
        transfers.reserve(0, user_id, dst, needs_tmp=False)
    host = SERVER_NAME if src == SERVER else app.state.rc.host(src)
    to_host = SERVER_NAME if dst == SERVER else app.state.rc.host(dst)
    xfer = transfers.create(user_id=user_id, target=src, dir="copy", path=path if source is None else str(source),
                            name=name, size=size, source=source, on_conflict=on_conflict, host=host,
                            to_target=dst, dest=dest, to_host=to_host, quiet=quiet,
                            sized=asyncio.Event() if source is None else None)
    if source is not None:  # 맥미니 원본: 임시 파일 없이(맥미니로 받을 때만 copy_in이 만든다)
        xfer.received = size
        await hand_off(app, xfer)
    else:
        await app.state.files_remote.send(xfer)
        if xfer.size == 0 and xfer.state == "receiving":
            await hand_off(app, xfer)
    return xfer


@router.get("/dl")
def download_link(x: str, u: int, exp: int, sig: str, request: Request, session: SessionDep) -> FileResponse:
    """서명 링크(로그인 헤더 없음 — 앱이 브라우저로 연다). 서명·만료 + 집주인 재확인. Range(이어받기)는 FileResponse가 받는다."""
    transfers = _transfers(request)
    if not check_link(request.app.state.settings.jwt_secret, u, x, exp, sig):
        raise FilesError("bad_link")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED or not user.is_owner:
        raise FilesError("not_owner")
    xfer = transfers.items.get(x)
    if xfer is None or xfer.user_id != u or xfer.state != "ready" or xfer.dir != "down":
        raise FilesError("not_found", "받을 파일이 없어요(시간이 지났어요) — 다시 받기를 눌러요")
    file = xfer.source or xfer.tmp
    if file is None or not file.exists():
        raise FilesError("not_found")
    return FileResponse(file, filename=xfer.name, content_disposition_type="attachment")


STREAM_POLL = 0.2


@router.get("/stream")
async def stream_link(x: str, u: int, exp: int, sig: str, request: Request, session: SessionDep,
                      range_header: Annotated[str | None, Header(alias="Range")] = None) -> Response:
    """앱 안 동영상 재생(LEADER-1361 6번) — 서명 링크(files-stream, 6~7시간) + 집주인 재확인. 보이는 그대로(inline), Range로 끊어 받는다.

    맥미니는 원본을 바로(FileResponse가 Range를 받는다). 기기는 받기 조각이 서버에 오는 대로 넘긴다 — 아직 안 온 바이트는
    STREAM_WAIT까지 기다리고, 그래도 안 오면(기기 끊김) 거기서 끝낸다. 앱 휴대폰에는 파일이 남지 않는다.
    """
    transfers = _transfers(request)
    if not check_stream(request.app.state.settings.jwt_secret, u, x, exp, sig):
        raise FilesError("bad_link")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED or not user.is_owner:
        raise FilesError("not_owner")
    xfer = transfers.items.get(x)
    if xfer is None or xfer.user_id != u or xfer.dir != "down" or xfer.state not in ("receiving", "ready"):
        raise FilesError("not_found", "재생할 파일이 없어요(시간이 지났어요) — 다시 눌러 주세요")
    if xfer.state == "ready":
        xfer.touched = transfers.clock()  # 보는 동안은 임시 파일을 지우지 않는다(READY_KEEP은 마지막 요청부터)
    media = mimetypes.guess_type(xfer.name)[0] or "application/octet-stream"
    if xfer.source is not None:
        if not xfer.source.exists():
            raise FilesError("not_found")
        return FileResponse(xfer.source, media_type=media, filename=xfer.name, content_disposition_type="inline")
    if xfer.sized is not None and not xfer.sized.is_set():
        try:
            await asyncio.wait_for(xfer.sized.wait(), SIZED_WAIT)
        except TimeoutError:
            raise FilesError("bad_state") from None
    size, path = xfer.size, xfer.tmp
    if path is None or xfer.state not in ("receiving", "ready"):
        raise FilesError("not_found")
    start, end, status = 0, size - 1, 200
    if range_header and (m := re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())) and (m.group(1) or m.group(2)):
        if m.group(1):
            start = int(m.group(1))
            end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
        else:  # 끝에서 N바이트(mp4 moov 찾기)
            start = max(0, size - int(m.group(2)))
        status = 206
        if start > end or start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})

    async def stream() -> AsyncIterator[bytes]:
        position = start
        waited = 0.0
        with path.open("rb") as f:
            while position <= end and xfer.state in ("receiving", "ready"):
                have = size if xfer.state == "ready" else xfer.received
                if position >= have:
                    if waited >= STREAM_WAIT:
                        break
                    await asyncio.sleep(STREAM_POLL)
                    waited += STREAM_POLL
                    continue
                waited = 0.0
                f.seek(position)
                block = await asyncio.to_thread(f.read, min(READ_BLOCK, end - position + 1, have - position))
                if not block:
                    break
                position += len(block)
                yield block

    headers = {"Content-Length": str(max(0, end - start + 1)), "Accept-Ranges": "bytes", "Content-Disposition": "inline"}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(stream(), status_code=status, headers=headers, media_type=media)


# ---- 휴지통·되돌리기(LEADER-1361 9번, UX-434, UP-416 = C) ----

def _remember_trash(db, target: str, log_id: int | None, by: str, items: list) -> None:
    """휴지통으로 보낸 줄마다 원래 자리·휴지통 안 자리. 실패해도 휴지통 보내기 결과는 그대로."""
    try:
        with db.open() as session:
            for i in items:
                if isinstance(i, dict) and i.get("path"):
                    session.add(FileTrash(target=target, orig_path=str(i["path"]), trash_path=i.get("trash_path") or None,
                                          by=by[:16], log_id=log_id))
            session.commit()
    except Exception:
        log.exception("휴지통 기록 실패 target=%s", target)


def _base(path: str) -> str:
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1] or path


def _parent(path: str) -> str:
    p = path.rstrip("\\/")
    cut = max(p.rfind("/"), p.rfind("\\"))
    if cut <= 0:
        return p[:cut + 1] or "/"
    head = p[:cut]
    return head + "\\" if re.fullmatch(r"[A-Za-z]:", head) else head  # C:\a → C:\


def _join(dir: str, name: str) -> str:
    sep = "\\" if "\\" in dir or re.match(r"^[A-Za-z]:", dir) else "/"
    return dir.rstrip(sep) + sep + name


def _since() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None) - timedelta(days=TRASH_DAYS)


def _trash_row(r: FileTrash) -> dict:
    return {"id": r.id, "target": r.target, "name": _base(r.orig_path), "orig_path": r.orig_path, "by": r.by,
            "trashed_at": _iso(r.trashed_at), "restorable": r.trash_path is not None}


@router.get("/trash")
def trash_counts(user: CurrentUser, session: SessionDep) -> dict:
    """기기 카드 "휴지통" 줄의 개수 — Moonlet에서 지운 것이 30일 안에 있는 기기만."""
    _owner(user)
    rows = session.execute(select(FileTrash.target, func.count()).where(FileTrash.trashed_at >= _since()).group_by(FileTrash.target))
    return {"counts": {t: n for t, n in rows}}


@router.get("/{target}/trash")
def trash_list(target: str, user: CurrentUser, session: SessionDep) -> dict:
    """그 기기 휴지통 목록(Moonlet에서 지운 것만, 30일까지, 최근 것부터)."""
    _owner(user)
    rows = session.scalars(select(FileTrash).where(FileTrash.target == target, FileTrash.trashed_at >= _since())
                           .order_by(FileTrash.trashed_at.desc(), FileTrash.id.desc()).limit(500))
    return {"items": [_trash_row(r) for r in rows]}


async def _restore(app, user_id: int, row: FileTrash, of: int | None = None) -> dict:
    """줄 하나를 원래 자리로. 성공하면 줄을 지운다. 돌려준 entry의 path가 실제로 놓인 자리(같은 이름이면 "이름 (2)")."""
    if row.trash_path is None:
        raise FilesError("needs_update", NEEDS_UPDATE if row.target != SERVER else "휴지통 안 자리를 몰라 되살릴 수 없어요")
    tp, op_ = row.trash_path, row.orig_path
    try:
        out = await perform(app, user_id, row.target, "restore", {"path": op_, "from": tp, "of": of},
                            lambda f: f.restore(tp, op_), lambda f, d: f.restore(d, tp, op_))
    except FilesError as e:
        if e.code == "needs_update":
            raise FilesError("needs_update", NEEDS_UPDATE) from None
        raise
    with app.state.db.open() as session:
        session.execute(delete(FileTrash).where(FileTrash.id == row.id))
        session.commit()
    return out


@router.post("/{target}/trash/{row_id}/restore")
async def trash_restore(target: str, row_id: int, user: CurrentUser, request: Request) -> dict:
    """휴지통 줄 하나 되살리기. 같은 이름이 있으면 "이름 (2)", 원래 폴더가 없으면 만든다."""
    _owner(user)
    with request.app.state.db.open() as session:
        row = session.get(FileTrash, row_id)
        if row is None or row.target != target:
            raise FilesError("not_found", "휴지통 목록에 없어요")
        session.expunge(row)
    entry = await _restore(request.app, user.id, row)
    return {"entry": entry, "path": entry.get("path") or row.orig_path}


class UndoBody(BaseModel):
    log_id: int


def _log_rows(session, log_id: int) -> list[Record]:
    """되돌릴 기록 줄들 — 노바 묶음(batch)이면 그 묶음 전부(최근 것부터), 아니면 그 줄 하나."""
    first = session.get(Record, log_id)
    if first is None or first.collection != LOG_COLLECTION:
        raise FilesError("not_found", "되돌릴 기록이 없어요")
    batch = first.data.get("batch")
    if not batch:
        return [first]
    recent = session.scalars(select(Record).where(Record.collection == LOG_COLLECTION, Record.id >= log_id - 2000)
                             .order_by(Record.id.desc()).limit(3000))
    return [r for r in recent if r.data.get("batch") == batch]


async def _undo_one(app, user_id: int, d: dict, log_id: int) -> tuple[int, list[dict]]:
    """기록 한 줄을 반대로. (되돌린 건수, 실패 줄)."""
    target, op = str(d.get("target") or ""), d.get("op")

    async def call(local_fn, remote_fn):
        if target == SERVER:
            return await local_fn(app.state.files_local)
        return await remote_fn(app.state.files_remote, device_of(app, target))

    if op == "rename":
        old, to = str(d["path"]), str(d["to"])
        new = _join(_parent(old), to)
        name = _base(old)
        await call(lambda f: f.rename(new, name), lambda f, dv: f.rename(dv, new, name))
        return 1, []
    if op == "move":
        by_dir: dict[str, list[str]] = {}
        for p in d.get("paths") or []:
            by_dir.setdefault(_parent(p), []).append(_join(str(d["to_dir"]), _base(p)))
        done, failed = 0, []
        for back, paths in by_dir.items():
            r = await call(lambda f, b=back, ps=paths: f.move(ps, b), lambda f, dv, b=back, ps=paths: f.move(dv, ps, b))
            done += len(r.get("done") or [])
            failed += r.get("failed") or []
        return done, failed
    if op == "trash":
        with app.state.db.open() as session:
            rows = list(session.scalars(select(FileTrash).where(FileTrash.log_id == log_id)))
            for r in rows:
                session.expunge(r)
        done, failed = 0, []
        for r in rows:
            try:
                await _restore(app, user_id, r, of=log_id)
                done += 1
            except FilesError as e:
                failed.append({"path": r.orig_path, "code": e.code, "message": e.detail})
        return done, failed
    if op == "mkdir":
        path = str(d["path"])
        listed = await call(lambda f: f.list(path), lambda f, dv: f.list(dv, path))
        if listed.get("total") or listed.get("entries"):
            return 0, [{"path": path, "code": "not_empty", "message": "새 폴더에 무언가 들어 있어 그대로 뒀어요"}]
        r = await call(lambda f: f.trash([path]), lambda f, dv: f.trash(dv, [path]))
        return len(r.get("done") or []), r.get("failed") or []
    return 0, []


@router.post("/undo")
async def undo(body: UndoBody, user: CurrentUser, request: Request) -> dict:
    """[되돌리기]: 이름 바꾸기·옮기기는 반대로, 휴지통은 되살리기, 새 폴더는 비어 있을 때만 휴지통으로.
    노바 묶음(한 번 확인에 여러 건)은 묶음 전부를 최근 것부터. 되돌린 것도 files_log에 op=undo 한 줄. 이미 되돌렸으면 already."""
    _owner(user)
    app = request.app
    started = time.monotonic()
    with app.state.db.open() as session:
        rows = _log_rows(session, body.log_id)
        todo = [(r.id, dict(r.data)) for r in rows if r.data.get("op") in UNDOABLE and r.data.get("ok") and not r.data.get("undone")
                and r.data.get("target") != "local"]
    if not todo:
        return {"done": 0, "failed": [], "already": True}
    done, failed = 0, []
    for rid, d in todo:
        try:
            n, f = await _undo_one(app, user.id, d, rid)
        except FilesError as e:
            n, f = 0, [{"path": d.get("path") or (d.get("paths") or [""])[0], "code": e.code, "message": e.detail}]
        done += n
        failed += f
        with app.state.db.open() as session:
            if (rec := session.get(Record, rid)) is not None:
                store.update(session, rec, undone=True)
    target = todo[0][1].get("target")
    app.state.files.record({"op": "undo", "target": target, "of": body.log_id, "batch": todo[0][1].get("batch"),
                            "count": done, "failed": len(failed) or None, "ok": True, "error": None,
                            "ms": int((time.monotonic() - started) * 1000)}, user_id=user.id)
    return {"done": done, "failed": failed[:20], "already": False}


@router.get("/undo/nova")
def nova_last(user: CurrentUser, session: SessionDep) -> dict:
    """노바가 마지막으로 파일을 바꾼 묶음(15분 안) — 폴더 화면이 "노바가 14개를 바꿨어요" + [되돌리기]를 띄운다. 없으면 last: null."""
    _owner(user)
    since = (datetime.now(UTC) - timedelta(minutes=NOVA_UNDO_MINUTES)).isoformat(timespec="seconds")
    rows = list(session.scalars(select(Record).where(Record.collection == LOG_COLLECTION).order_by(Record.id.desc()).limit(300)))
    # 이 휴대폰(target "local") 줄은 그 휴대폰 앱이 한 일이라 서버가 되돌릴 수 없다 — 스낵바에 올리지 않는다
    last = next((r for r in rows if r.data.get("by") == "nova" and r.data.get("op") in UNDOABLE and r.data.get("ok")
                 and r.data.get("target") != "local" and str(r.data.get("at") or "") >= since), None)
    if last is None:
        return {"last": None}
    batch = last.data.get("batch")
    group = [r for r in rows if r.data.get("op") in UNDOABLE and r.data.get("ok") and
             (r.id == last.id or (batch and r.data.get("batch") == batch))]
    count = sum(int(r.data.get("count") or 1) - int(r.data.get("failed") or 0) for r in group)
    return {"last": {"log_id": last.id, "count": max(count, 1), "at": last.data.get("at"),
                     "undone": any(r.data.get("undone") for r in group)}}


# ---- 대상(맥미니·기기) ----

@router.get("/{target}/list")
async def list_dir(target: str, user: CurrentUser, request: Request, path: str = "") -> dict:
    """폴더 목록(빈 path = 시작 정보). 기기 결과는 "마지막으로 본 목록"으로 기억하고, 기기가 꺼져 있으면
    기억한 것을 `stale: true`·`seen_at`과 함께 돌려준다(LEADER-1361 2번). 기억이 없으면 꺼짐 오류 그대로."""
    try:
        if not path:
            result = await _do(request, user, target, "roots", {}, lambda f: f.roots(), lambda f, d: f.roots(d))
        else:
            result = await _do(request, user, target, "list", {"path": path},
                               lambda f: f.list(path), lambda f, d: f.list(d, path))
    except FilesError as e:
        if e.code == "offline" and (seen := _cached(request.app.state.db, target, path)):
            return seen
        raise
    if target != SERVER and isinstance(result, dict):
        _remember(request.app.state.db, target, path, result)
    return result


def _remember(db, device_id: str, path: str, result: dict) -> None:
    """기기 폴더 하나를 기억한다 — 기기마다 최근 DIR_CACHE_MAX개, 넘으면 오래된 것부터 지운다. 실패해도 목록은 그대로 보인다."""
    try:
        with db.open() as session:
            row = session.scalar(select(FileDirCache).where(FileDirCache.device_id == device_id, FileDirCache.path == path))
            row = row or FileDirCache(device_id=device_id, path=path)
            row.entries, row.seen_at = result, datetime.now(UTC)
            session.add(row)
            session.flush()
            old = session.scalars(select(FileDirCache.id).where(FileDirCache.device_id == device_id)
                                  .order_by(FileDirCache.seen_at.desc(), FileDirCache.id.desc()).offset(DIR_CACHE_MAX)).all()
            if old:
                session.execute(delete(FileDirCache).where(FileDirCache.id.in_(old)))
            session.commit()
    except Exception:
        log.exception("폴더 기억 실패 device=%s", device_id)


def _cached(db, device_id: str, path: str) -> dict | None:
    if device_id == SERVER:
        return None
    with db.open() as session:
        row = session.scalar(select(FileDirCache).where(FileDirCache.device_id == device_id, FileDirCache.path == path))
        if row is None:
            return None
        return {**row.entries, "stale": True, "seen_at": row.seen_at.replace(tzinfo=UTC).isoformat()}


@router.get("/{target}/search")
async def search(target: str, q: str, user: CurrentUser, request: Request) -> dict:
    """이름(맥미니는 글 내용까지)으로 찾기 — 모든 기기에서 찾기(UX-434 4번). 앱이 기기마다 따로 부른다."""
    return await _do(request, user, target, "search", {"q": q[:100]}, lambda f: f.search(q), lambda f, d: f.search(d, q))


class ScanBody(BaseModel):
    """저장 공간 훑기(파일 메뉴 개선 10번): path가 없으면 그 기기 홈."""
    path: str | None = Field(default=None, min_length=1, max_length=4096)
    kind: Literal["large", "dup"]


@router.get("/{target}/usage")
async def usage(target: str, user: CurrentUser, request: Request) -> dict:
    """기기 시트의 사용량 막대 {total, used, free}(바이트) — 시트를 열 때만 부른다(기기 목록에 붙이지 않는다)."""
    _owner(user)
    if target == SERVER:
        return await request.app.state.files_local.usage()
    return await request.app.state.files_remote.usage(_device(request, target))


@router.post("/{target}/scan")
async def scan(target: str, body: ScanBody, user: CurrentUser, request: Request) -> dict:
    """[큰 파일·중복 찾기](파일 메뉴 개선 10번, 결정 UP-421 = A). 누를 때만 훑고 저장하지 않는다. 60초까지 — 넘으면 partial."""
    return await _do(request, user, target, "scan", {"path": body.path, "kind": body.kind},
                     lambda f: f.scan(body.path, body.kind), lambda f, d: f.scan(d, body.path, body.kind))


@router.get("/{target}/stat")
async def stat(target: str, path: str, user: CurrentUser, request: Request) -> dict:
    return await _do(request, user, target, "stat", {"path": path}, lambda f: f.stat(path), lambda f, d: f.stat(d, path))


@router.get("/{target}/preview")
async def preview(target: str, path: str, user: CurrentUser, request: Request,
                  kind: Literal["text", "thumb", "page", "pages"] = "text", n: Annotated[int, Query(ge=1, le=100_000)] = 1):
    """text(앞 64KB) · thumb(그림·PDF 첫 장·동영상 한 장면) · page(PDF n쪽 큰 그림) · pages(PDF 쪽 수) — LEADER-1361 6번."""
    log = {"path": path, "kind": kind, **({"n": n} if kind == "page" else {})}
    result = await _do(request, user, target, "preview", log,
                       lambda f: f.preview(path, kind, n), lambda f, d: f.preview(d, path, kind, n=n))
    if isinstance(result, bytes):
        return Response(result, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})
    return result


@router.post("/{target}/mkdir")
async def mkdir(target: str, body: PathBody, user: CurrentUser, request: Request) -> dict:
    return await _do(request, user, target, "mkdir", {"path": body.path},
                     lambda f: f.mkdir(body.path), lambda f, d: f.mkdir(d, body.path))


@router.post("/{target}/rename")
async def rename(target: str, body: RenameBody, user: CurrentUser, request: Request) -> dict:
    return await _do(request, user, target, "rename", {"path": body.path, "to": body.name},
                     lambda f: f.rename(body.path, body.name), lambda f, d: f.rename(d, body.path, body.name))


@router.post("/{target}/trash")
async def trash(target: str, body: TrashBody, user: CurrentUser, request: Request) -> dict:
    log = {"paths": body.paths[:20], "count": len(body.paths)}
    return await _do(request, user, target, "trash", log, lambda f: f.trash(body.paths), lambda f, d: f.trash(d, body.paths))


@router.post("/{target}/download")
async def download(target: str, body: PathBody, user: CurrentUser, request: Request) -> dict:
    """받기 시작. 맥미니는 바로 ready + url, 기기는 receiving(기기가 조각을 올리면 ready). 기록은 끝날 때 Transfers가."""
    _owner(user)
    if target == SERVER:
        xfer = await request.app.state.files_local.download(user.id, body.path)
    else:
        xfer = await request.app.state.files_remote.download(user.id, _device(request, target), body.path)
    return {"xfer": _transfers(request).out(xfer)}


@router.post("/{target}/upload")
async def upload(target: str, body: UploadBody, user: CurrentUser, request: Request) -> dict:
    """올리기 시작. 앱은 받은 chunk 크기로 `PUT /api/files/xfer/{id}?offset=`를 순서대로 보낸다."""
    _owner(user)
    if target == SERVER:
        xfer = await request.app.state.files_local.upload(user.id, body.dir, body.name, body.size, body.on_conflict)
    else:
        xfer = await request.app.state.files_remote.upload(user.id, _device(request, target), body.dir, body.name,
                                                            body.size, body.on_conflict)
    return {"xfer": _transfers(request).out(xfer), "chunk": CHUNK}
