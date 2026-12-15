"""파일 탐색기(`files`, 설계 AR-51) 공통부 — 실패 코드, 전송(xfer) 상태·한도·정리, 서명 링크, 기록(Record `files_log`).

대상은 맥미니(`target="server"`, files_local.py)와 데스크톱 기기(`target=<기기 id>`, files_remote.py → rc `fs_*`)이고,
라우터(routers/files.py)는 두 대상을 같은 메서드(roots·list·stat·preview·mkdir·rename·trash·download·upload)로 부른다.

전송 상태는 메모리에만 둔다 — 서버가 다시 켜지면 도중 전송은 사라지고(앱이 처음부터 다시) 임시 폴더는 시작 때 비운다.
파일 내용은 웹소켓에 싣지 않는다: 8MB 조각 `PUT /api/files/xfer/{id}?offset=`로 `files-tmp/`에 모은 뒤 넘긴다.
"""

import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select

from .db import Database
from .models import Record
from .ui import store

log = logging.getLogger(__name__)

LOG_COLLECTION = "files_log"
LOG_KEEP = 10_000
LOG_PATHS = 20  # trash 기록에 남길 경로 수

CHUNK = 8 * 1024 * 1024  # 조각 크기(Cloudflare 요청 본문 100MB 한도보다 한참 작게)
LIST_MAX = 5000
TEXT_MAX = 64 * 1024
THUMB_SIDE = 320
PAGE_SIDE = 1600  # PDF 쪽 보기(kind=page) 그림의 긴 변 — 휴대폰에서 두 손가락으로 키워도 글이 읽히게
PDF_EXT = frozenset({".pdf"})
VIDEO_EXT = frozenset({".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".3gp", ".wmv"})
# 모든 기기에서 찾기(UX-434 4번): 기기마다 결과 50개·10초까지. 넘으면 truncated·timed_out으로 알린다.
SEARCH_MAX = 50
SEARCH_SECONDS = 10.0
SEARCH_Q_MIN, SEARCH_Q_MAX = 2, 100
# 찾을 때 들어가지 않는 폴더(소문자) — 숨김(.으로 시작)은 따로 뺀다. 앱 기기 쪽(RemoteFiles.kt SEARCH_SKIP)과 같은 표.
SEARCH_SKIP = frozenset({
    "node_modules", "__pycache__", "library", "system", "applications", "private", "usr", "bin", "sbin", "cores", "dev",
    "opt", "etc", "var", "tmp", "volumes", "windows", "program files", "program files (x86)", "programdata", "appdata",
    "$recycle.bin", "system volume information", "recovery", "perflogs",
})
FILE_MAX = 10 * 1024**3  # 파일 하나
TMP_MAX = 20 * 1024**3  # 임시 폴더 합계
FREE_MIN = 10 * 1024**3  # 디스크 빈 공간은 늘 이만큼 남긴다
OWNER_ACTIVE_MAX = 4  # 집주인 한 명이 동시에 돌리는 전송
DEVICE_ACTIVE_MAX = 2  # 기기 하나가 동시에 돌리는 전송
READY_KEEP = 3600  # 받기: ready 뒤 임시 파일을 남겨 두는 시간(링크 10분 + 이어받기 여유)
STALE = 15 * 60  # 이 시간 동안 조각이 안 오면 failed
DONE_KEEP = 3600  # 끝난 전송을 진행률 묻기에 답하려고 메모리에 두는 시간
SWEEP_EVERY = 300
LINK_STEP = 300  # 서명 링크: 5분 단위로 올려 10분 안에 끝난다(cc.file_link와 같은 방식)
# 재생 링크(앱 안 동영상, LEADER-1361 6번): 재생기는 보는 동안 넘기기(Range)마다 다시 부른다 — 영화 한 편 길이(1시간 단위로 올려 6~7시간)
STREAM_STEP = 3600
STREAM_STEPS = 7
STREAM_WAIT = 30.0  # 기기 받기: 재생기가 아직 안 온 바이트를 부르면 기기 조각이 닿기를 이만큼 기다린다

ACTIVE = ("receiving", "delivering")
ENDED = ("done", "failed", "canceled")

# (HTTP 상태, 앱이 그대로 보여 줄 한국어 한 줄). 설계 2-2절.
ERRORS: dict[str, tuple[int, str]] = {
    "not_owner": (403, "집주인만 쓸 수 있어요"),
    "offline": (409, "기기가 꺼져 있어요"),
    "disabled": (409, "기기에서 원격 조종 허용이 꺼져 있어요"),
    "needs_update": (409, "이 기기는 Moonlet 앱 업데이트가 필요해요"),
    "unsupported": (409, "이 기기는 Moonlet 앱 업데이트가 필요해요"),
    "not_found": (404, "파일이 없어요"),
    "not_dir": (409, "폴더가 아니에요"),
    "is_dir": (409, "폴더는 받을 수 없어요"),
    "permission": (403, "이 폴더를 열 권한이 없어요"),
    "exists": (409, "같은 이름이 이미 있어요"),
    "no_trash": (409, "휴지통에 넣을 수 없는 곳이에요(지우지 않았어요)"),
    "protected": (409, "Moonlet 서버가 쓰는 폴더라 바꿀 수 없어요"),
    "too_large": (413, "너무 커요(최대 10GB)"),
    "no_space": (507, "맥미니 저장 공간이 모자라요"),
    "busy": (429, "전송이 많아요 — 앞 전송이 끝나면 다시 해 보세요"),
    "timeout": (504, "기기가 답하지 않아요 — 다시 해 보세요"),
    "disconnected": (502, "도중에 기기 연결이 끊겼어요"),
    "bad_args": (400, "요청이 올바르지 않아요"),
    "bad_name": (400, "쓸 수 없는 이름이에요"),
    "not_image": (409, "그림 파일이 아니에요"),
    "offset": (409, "조각 순서가 어긋났어요 — 받은 곳부터 다시 보내요"),
    "bad_token": (403, "전송 토큰이 맞지 않아요"),
    "bad_state": (409, "지금 할 수 없는 전송 상태예요"),
    "bad_link": (403, "링크가 만료되었거나 올바르지 않아요"),
    "failed": (409, "기기에서 실패했어요"),
}


class FilesError(Exception):
    def __init__(self, code: str, detail: str | None = None, status: int | None = None, **extra: Any):
        default_status, default_detail = ERRORS.get(code, (409, "실패했어요"))
        self.code = code
        self.detail = detail or default_detail
        self.status = status or default_status
        self.extra = extra
        super().__init__(self.detail)

    def body(self) -> dict[str, Any]:
        return {"error": self.code, "detail": self.detail, **self.extra}


def check_name(name: Any) -> str:
    """같은 폴더 안 이름 하나. 경로 구분자·`.`·`..`·빈 값은 안 된다."""
    if not isinstance(name, str) or not name.strip() or len(name) > 255 or name in (".", "..") \
            or any(c in name for c in "/\\\0") or name.endswith(".moonlet-part"):
        raise FilesError("bad_name")
    return name


def check_path(path: Any) -> str:
    if not isinstance(path, str) or not 1 <= len(path) <= 4096 or "\0" in path:
        raise FilesError("bad_args", "경로가 올바르지 않아요")
    return path


def search_skip(name: str) -> bool:
    """찾기에서 들어가지 않을 폴더 이름인가(숨김·시스템·node_modules·앱 묶음)."""
    low = name.lower()
    return low.startswith(".") or low in SEARCH_SKIP or low.endswith((".app", ".bundle", ".photoslibrary"))


def check_query(q: Any) -> str:
    q = str(q or "").strip()
    if not SEARCH_Q_MIN <= len(q) <= SEARCH_Q_MAX:
        raise FilesError("bad_args", f"{SEARCH_Q_MIN}~{SEARCH_Q_MAX}자로 찾아 주세요")
    return q


def numbered(name: str, n: int) -> str:
    """'보고서.pdf' → '보고서 (2).pdf'."""
    stem, dot, ext = name.rpartition(".")
    if not stem:  # 확장자 없음 또는 '.bashrc'
        return f"{name} ({n})"
    return f"{stem} ({n}){dot}{ext}"


# ---- 서명 링크 ----

def sign_link(secret: str, user_id: int, xfer_id: str, now: float | None = None) -> str:
    exp = (int(now or time.time()) // LINK_STEP + 2) * LINK_STEP
    query = urlencode({"x": xfer_id, "u": user_id, "exp": exp, "sig": _sign(secret, user_id, xfer_id, exp)})
    return f"/api/files/dl?{query}"


def check_link(secret: str, user_id: int, xfer_id: str, exp: int, sig: str, now: float | None = None) -> bool:
    now = now or time.time()
    if not now < exp <= now + 2 * LINK_STEP:
        return False
    return hmac.compare_digest(sig, _sign(secret, user_id, xfer_id, exp))


def sign_stream(secret: str, user_id: int, xfer_id: str, now: float | None = None) -> str:
    """재생 링크 — 받기 링크와 서명 목적(files-stream)이 달라 서로 바꿔 쓸 수 없다."""
    exp = (int(now or time.time()) // STREAM_STEP + STREAM_STEPS) * STREAM_STEP
    query = urlencode({"x": xfer_id, "u": user_id, "exp": exp, "sig": _sign(secret, user_id, xfer_id, exp, "files-stream")})
    return f"/api/files/stream?{query}"


def check_stream(secret: str, user_id: int, xfer_id: str, exp: int, sig: str, now: float | None = None) -> bool:
    now = now or time.time()
    if not now < exp <= now + STREAM_STEPS * STREAM_STEP:
        return False
    return hmac.compare_digest(sig, _sign(secret, user_id, xfer_id, exp, "files-stream"))


def _sign(secret: str, user_id: int, xfer_id: str, exp: int, purpose: str = "files-dl") -> str:
    msg = f"{purpose}\n{user_id}\n{xfer_id}\n{exp}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


# ---- 전송 ----

@dataclass
class Xfer:
    id: str
    user_id: int
    target: str  # "server" 또는 기기 id(보내기 copy면 보내는 쪽)
    dir: str  # "down"(받기) | "up"(올리기) | "copy"(기기끼리 보내기 — target의 파일을 to_target 폴더로, LEADER-1361 7번)
    path: str  # 받기·보내기: 원본 경로 · 올리기: 최종 경로(충돌 처리 전)
    name: str
    size: int
    state: str = "receiving"
    received: int = 0
    delivered: int = 0
    error: str | None = None
    detail: str | None = None
    on_conflict: str = "fail"
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))  # 기기용 길(조각 PUT·data·finish)에만
    tmp: Path | None = None  # 서버 임시 파일. 맥미니 받기는 없음(원본을 바로 내려 줌)
    source: Path | None = None  # 맥미니 받기의 원본
    final: str | None = None  # 올리기가 끝나 실제로 쓴 경로
    touched: float = field(default_factory=time.monotonic)
    ended_at: float | None = None
    started: float = field(default_factory=time.monotonic)
    host: str = ""
    # 기기 받기: fs_send 답(크기)이 오기 전에 기기의 첫 조각이 닿을 수 있다 — 조각 PUT은 이것이 켜질 때까지 기다린다.
    sized: asyncio.Event | None = None
    # 보내기(copy): 받는 쪽 대상·최종 경로(충돌 처리 전)·이름
    to_target: str | None = None
    dest: str | None = None
    to_host: str = ""
    quiet: bool = False  # 끝날 때 files_log 줄을 남기지 않는다(파일 노바 서류 묶음 — 묶음 하나에 한 줄)

    def out(self, url: str | None = None, stream: str | None = None) -> dict[str, Any]:
        out = {"id": self.id, "target": self.target, "dir": self.dir, "path": self.final or self.path, "name": self.name,
               "size": self.size, "state": self.state, "received": self.received, "delivered": self.delivered,
               "url": url, "stream": stream, "error": self.error, "detail": self.detail}
        if self.dir == "copy":
            out.update(path=self.path, to_target=self.to_target, to=self.final or self.dest)
        return out


class Transfers:
    """전송 상태(메모리)와 임시 폴더. 맥미니·기기 대상이 함께 쓴다."""

    def __init__(self, tmp_dir: Path, db: Database, secret: str,
                 free_space: Callable[[Path], int] | None = None, clock: Callable[[], float] = time.monotonic):
        self.tmp_dir = tmp_dir
        self.db = db
        self.secret = secret
        self.free_space = free_space or (lambda p: shutil.disk_usage(p).free)
        self.clock = clock
        self.items: dict[str, Xfer] = {}
        self._task: asyncio.Task | None = None

    def reset(self) -> None:
        """서버 시작 때: 메모리 상태가 없으므로 임시 폴더를 모두 비운다."""
        if self.tmp_dir.exists():
            for child in self.tmp_dir.iterdir():
                try:
                    shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
                except OSError:
                    log.warning("파일 임시 폴더 정리 실패")
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    def start(self) -> None:
        self.reset()
        self._task = asyncio.get_running_loop().create_task(self._sweeper())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()

    async def _sweeper(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_EVERY)
            try:
                self.sweep()
            except Exception:
                log.exception("파일 전송 정리 실패")

    def sweep(self) -> None:
        now = self.clock()
        for x in list(self.items.values()):
            if x.state == "receiving" and now - x.touched > STALE:
                self.end(x, "failed", "timeout", "오래 조각이 오지 않아 멈췄어요 — 다시 해 보세요")
            elif x.state == "ready" and now - x.touched > READY_KEEP:
                self._drop_tmp(x)
                self.items.pop(x.id, None)
            elif x.state in ENDED and x.ended_at is not None and now - x.ended_at > DONE_KEEP:
                self.items.pop(x.id, None)

    # ---- 만들기 ----

    def reserve(self, size: int, user_id: int, target: str, needs_tmp: bool = True) -> None:
        """새 전송 전에 한도를 본다. 넘으면 FilesError."""
        if size > FILE_MAX:
            raise FilesError("too_large")
        if sum(1 for x in self.items.values() if x.user_id == user_id and x.state in ACTIVE) >= OWNER_ACTIVE_MAX:
            raise FilesError("busy")
        if target != "server" and sum(1 for x in self.items.values()
                                      if target in (x.target, x.to_target) and x.state in ACTIVE) >= DEVICE_ACTIVE_MAX:
            raise FilesError("busy")
        if not needs_tmp:
            return
        used = sum(x.size for x in self.items.values() if x.tmp is not None and x.state not in ENDED)
        if used + size > TMP_MAX or self.free_space(self.tmp_dir) - size < FREE_MIN:
            raise FilesError("no_space")

    def create(self, **kwargs: Any) -> Xfer:
        xfer = Xfer(id=f"x_{secrets.token_hex(8)}", touched=self.clock(), started=self.clock(), **kwargs)
        if xfer.source is None:
            xfer.tmp = self.tmp_dir / f"{xfer.id}.part"
            xfer.tmp.write_bytes(b"")
        self.items[xfer.id] = xfer
        return xfer

    def get(self, xfer_id: str, user_id: int) -> Xfer:
        xfer = self.items.get(xfer_id)
        if xfer is None or xfer.user_id != user_id:
            raise FilesError("not_found", "전송이 없어요(끝났거나 서버가 다시 켜졌어요)")
        return xfer

    def url(self, xfer: Xfer) -> str | None:
        return sign_link(self.secret, xfer.user_id, xfer.id) if xfer.state == "ready" else None

    def stream_url(self, xfer: Xfer) -> str | None:
        """앱 안 재생 링크 — 받기는 기기 조각이 아직 오는 중(receiving)이어도 준다(온 데까지 바로 재생, LEADER-1361 6번)."""
        if xfer.dir != "down" or xfer.state not in ("receiving", "ready"):
            return None
        return sign_stream(self.secret, xfer.user_id, xfer.id)

    def out(self, xfer: Xfer) -> dict[str, Any]:
        return xfer.out(self.url(xfer), self.stream_url(xfer))

    # ---- 조각 ----

    def write_chunk(self, xfer: Xfer, offset: int, data: bytes) -> int:
        """한 번에 한 조각, 순서대로. 이미 받은 범위면 쓰지 않고 지금 received를 돌려준다."""
        if xfer.state != "receiving" or xfer.tmp is None:
            raise FilesError("bad_state", received=xfer.received)
        if len(data) > CHUNK:
            raise FilesError("too_large", f"조각은 {CHUNK}바이트까지예요", status=413)
        if offset + len(data) <= xfer.received and offset >= 0:
            return xfer.received
        if offset != xfer.received:
            raise FilesError("offset", received=xfer.received)
        if xfer.received + len(data) > xfer.size:
            raise FilesError("bad_args", "알린 크기보다 많이 보냈어요", received=xfer.received)
        with xfer.tmp.open("r+b") as f:
            f.seek(offset)
            f.write(data)
        xfer.received += len(data)
        xfer.touched = self.clock()
        return xfer.received

    def complete_if_full(self, xfer: Xfer) -> bool:
        return xfer.state == "receiving" and xfer.received == xfer.size

    def end(self, xfer: Xfer, state: str, error: str | None = None, detail: str | None = None) -> None:
        if xfer.state in ENDED:
            return
        xfer.state, xfer.error, xfer.detail = state, error, detail
        xfer.ended_at = self.clock()
        if xfer.sized is not None:
            xfer.sized.set()
        if xfer.dir != "down" or state != "done":
            self._drop_tmp(xfer)  # 보내기는 맥미니에 남기지 않는다 — 끝나면(성공·실패) 중계 임시 파일을 지운다
        if xfer.quiet:
            return
        op ={"down": "download", "up": "upload"}.get(xfer.dir, xfer.dir)
        extra = {"to_target": xfer.to_target, "to_host": xfer.to_host} if xfer.dir == "copy" else {}
        self.record({"op": op, "target": xfer.target, "host": xfer.host, **extra,
                     "path": xfer.path, "to": xfer.final or xfer.dest, "bytes": xfer.received,
                     "xfer": xfer.id, "state": state,
                     "ok": state == "done", "error": error, "ms": int((self.clock() - xfer.started) * 1000)},
                    user_id=xfer.user_id)

    def mark_ready(self, xfer: Xfer) -> None:
        xfer.state = "ready"
        xfer.touched = self.clock()
        self.record({"op": "download", "target": xfer.target, "host": xfer.host, "path": xfer.path, "bytes": xfer.size,
                     "xfer": xfer.id, "state": "done", "ok": True, "error": None,
                     "ms": int((self.clock() - xfer.started) * 1000)}, user_id=xfer.user_id)

    def _drop_tmp(self, xfer: Xfer) -> None:
        if xfer.tmp is not None:
            try:
                xfer.tmp.unlink(missing_ok=True)
            except OSError:
                log.warning("파일 임시 조각 지우기 실패 xfer=%s", xfer.id)

    # ---- 기록 ----

    def record(self, entry: dict[str, Any], user_id: int | None = None) -> int | None:
        """files_log 한 줄. 그 줄 id(되돌리기가 찾는다 — LEADER-1361 9번)를 돌려준다. 기록이 실패하면 None."""
        entry = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "actor": f"user:{user_id}" if user_id else "",
                 **{k: v for k, v in entry.items() if v is not None or k in ("error",)}}
        # 서버 로그 파일에는 경로·이름을 쓰지 않는다(경로는 files_log에만).
        log.info("파일 %s target=%s ok=%s %sms", entry.get("op"), entry.get("target"), entry.get("ok"), entry.get("ms", 0))
        try:
            with self.db.open() as session:
                rid = store.add(session, LOG_COLLECTION, entry).id
                old = list(session.scalars(select(Record.id).where(Record.collection == LOG_COLLECTION)
                                           .order_by(Record.id.desc()).offset(LOG_KEEP)))
                if old:
                    for row in session.scalars(select(Record).where(Record.id.in_(old))):
                        session.delete(row)
                    session.commit()
                return rid
        except Exception:
            log.exception("파일 기록 실패")
            return None

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.open() as session:
            rows = session.scalars(select(Record).where(Record.collection == LOG_COLLECTION)
                                   .order_by(Record.id.desc()).limit(max(1, min(limit, 500))))
            return [dict(r.data) for r in rows]


def tmp_dir_for(releases_dir: str) -> Path:
    """`releases_dir` 옆 `files-tmp/` — server.env 새 줄 없이 기존 설정에서 만든다(설계 4-6)."""
    return Path(releases_dir).parent / "files-tmp"


def elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def is_within(child: str | os.PathLike, root: str | os.PathLike) -> bool:
    try:
        Path(child).relative_to(root)
        return True
    except ValueError:
        return False
