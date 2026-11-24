"""세션 파일 자리(P3·DV-432·DV-436, #574 4단계에서 Engine에서 뗌): 집주인이 올린 파일(uploads)·세션 없이 맡긴 파일(_staged)·
moonlet-files로 보낸 파일의 복사본(outbox), 그리고 받을·보낼 파일의 경로 검사.

실행 상태(턴·대기열·이벤트)는 모른다 — 경로·바이트만 받아 결과를 돌려주므로 worker 스레드에서 불러도 된다.
세션이 닫혔나·이벤트를 낼까는 Engine이 정한다."""

import contextlib
import os
import re
import shutil
import time
from pathlib import Path

from .errors import EngineError

UPLOAD_MAX = 500 * 1024 * 1024  # 올리는 파일 한 개(P3·LEADER-549 휴대폰 동영상). 큰 파일은 앱이 조각으로 나눠 이어 붙인다
CHUNK_MAX = 20 * 1024 * 1024  # 한 요청에 싣는 조각(또는 나누지 않은 파일) 하나 — 요청이 Cloudflare 한도(100MB)보다 한참 작게
STAGED = "st_"  # 세션 없이 맡긴 파일 id 앞머리(DV-432 — 새 세션 화면은 세션을 만들기 전에 올린다)
STAGED_TTL = 24 * 3600  # 쓰이지 않은 맡긴 파일을 지우는 나이
FILE_MAX = 50 * 1024 * 1024  # 받는·보내는 파일 한 개(설계 5.1)


class FileStore:
    """`<data_dir>/uploads/<세션>`·`uploads/_staged`·`outbox/<세션>` 폴더."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir

    def uploads_dir(self, sid: int) -> Path:
        return self.data_dir / "uploads" / str(sid)

    def outbox_dir(self, sid: int) -> Path:
        """moonlet-files로 보낸 파일의 복사본(DV-436). 보낸 뒤 원본을 지워도 [받기]가 된다."""
        return self.data_dir / "outbox" / str(sid)

    def _staged_dir(self) -> Path:
        return self.data_dir / "uploads" / "_staged"

    def save(self, sid: int, name: str, data: bytes) -> dict:
        """집주인이 올린 파일을 세션 업로드 폴더에 둔다."""
        _check_upload(data)
        path = _numbered(self.uploads_dir(sid), name)
        path.write_bytes(data)
        return {"file_id": path.name, "path": str(path), "name": path.name.split("-", 1)[1]}

    def stage(self, name: str, data: bytes, size: int | None = None) -> dict:
        """세션 없이 파일 하나를 맡긴다(DV-432). 앱은 파일을 고르는 즉시 하나씩 올리고, 보낼 때 id만 실어 보낸다 —
        한 요청에 여러 파일을 base64로 싣던 때는 개수를 4개로 묶어 둬야 했다. take가 세션 폴더로 옮긴다.
        큰 파일은 첫 조각만 여기로, 나머지는 append로 이어 붙인다. size: 앱이 아는 전체 크기 — 넘으면 받기 전에 거절한다."""
        _check_upload(data)
        if size is not None and size > UPLOAD_MAX:
            raise _too_big()
        d = self._staged_dir()
        d.mkdir(parents=True, exist_ok=True)
        old = time.time() - STAGED_TTL
        for p in d.iterdir():
            with contextlib.suppress(OSError):
                if p.stat().st_mtime < old:
                    p.unlink()
        safe = _safe_name(name)
        path = d / f"{STAGED}{os.urandom(8).hex()}-{safe}"
        path.write_bytes(data)
        return {"file_id": path.name, "name": safe}

    def append(self, file_id: str, data: bytes) -> dict:
        """맡긴 파일 뒤에 다음 조각을 붙인다(LEADER-549). 다 붙인 크기가 UPLOAD_MAX를 넘으면 그 파일을 지우고 거절한다."""
        _check_upload(data)
        path = self.staged(file_id)
        if path.stat().st_size + len(data) > UPLOAD_MAX:
            path.unlink(missing_ok=True)
            raise _too_big()
        with path.open("ab") as f:
            f.write(data)
        return {"file_id": file_id, "name": file_id.split("-", 1)[1]}

    def staged(self, file_id: str) -> Path:
        path = self._staged_dir() / file_id
        if "/" in file_id or not file_id.startswith(STAGED) or not path.is_file():
            raise EngineError("bad_file", "올린 파일을 찾지 못했어요. 다시 붙여 주세요", 400)
        return path

    def take(self, sid: int, file_id: str) -> Path:
        """메시지에 붙인 파일 id → 세션 업로드 폴더 안의 경로. 맡긴 파일이면 이 세션 폴더로 옮긴다."""
        if file_id.startswith(STAGED):
            src = self.staged(file_id)
            dst = _numbered(self.uploads_dir(sid), file_id.split("-", 1)[1])
            shutil.move(src, dst)
            return dst
        path = self.uploads_dir(sid) / file_id
        if "/" in file_id or file_id.startswith(".") or not path.is_file():
            raise EngineError("bad_file", "올린 파일을 찾지 못했어요", 400)
        return path

    def outbox_slot(self, sid: int, name: str) -> Path:
        """보낼 파일의 새 자리(번호 붙은 이름)를 빈 파일로 잡는다 — 함께 보낸 파일끼리 겹치지 않게 루프에서 부른다."""
        dest = _numbered(self.outbox_dir(sid), name)
        dest.touch(exist_ok=False)
        return dest


# 비밀이 드는 폴더·파일 이름(#825) — 레포 안에 있어도 [받기]·tf 첨부·moonlet-files로 내보내지 않는다.
SECRET_DIRS = {".git", ".secrets", ".ssh", ".gnupg"}
_SECRET_NAME = re.compile(
    r"^(\.env(\..+)?|.+\.env|local\.properties|id_(rsa|dsa|ecdsa|ed25519)(_sk)?)$"
    r"|\.(jks|keystore|p12|pfx|pem|key)$",
    re.IGNORECASE,
)
_ENV_TEMPLATE = re.compile(r"^\.env\.(example|sample|template)$", re.IGNORECASE)  # 커밋된 견본은 비밀이 아니다


def _under(real: Path, dirs) -> bool:
    return any(real == d.resolve() or d.resolve() in real.parents for d in dirs)


def secret_path(real: Path, protected=()) -> bool:
    """real(resolve한 경로)이 비밀 폴더(protected_dirs·SECRET_DIRS) 안이거나 비밀 파일 이름이면 True."""
    if _under(real, protected) or any(part in SECRET_DIRS for part in real.parts):
        return True
    return bool(_SECRET_NAME.search(real.name)) and not _ENV_TEMPLATE.match(real.name)


def repo_refusal(real: Path, home: Path, forbidden=(), protected=()) -> str | None:
    """레포(작업 폴더)로 쓰면 안 되는 폴더면 그 이유(#825): 홈 폴더 자체·그 위 · forbidden_roots(~/srv) 아래 · 비밀 폴더 안.
    홈을 통째로 레포로 두면 vault·ssh 키가 그 레포의 '안쪽 파일'이 된다."""
    home = home.resolve()
    if real == home or real in home.parents:
        return "홈 폴더 자체나 그 위 폴더는 등록할 수 없어요. 그 아래 작업 폴더를 골라 주세요"
    for root in forbidden:
        if _under(real, [root]):
            return f"{root} 아래 폴더는 등록할 수 없어요(배포 클론 보호)"
    if secret_path(real, protected):
        return "비밀 폴더는 등록할 수 없어요"
    return None


def readable(roots: list[Path], base: str, raw: str, protected=(), trusted=()) -> Path:
    """받을 파일(GET .../file·tf 첨부): roots 안의 파일만, FILE_MAX까지. 상대 경로는 base(작업 폴더) 기준.
    .git·비밀 폴더(protected·SECRET_DIRS) 안과 비밀 파일 이름(.env·*.jks·id_rsa 등)은 주지 않는다(#825).
    trusted(집주인이 올린 파일·보낼 때 이미 검사한 outbox 복사본) 안은 이름 검사를 하지 않는다."""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path(base) / p
    real = p.resolve()
    if not _under(real, roots):
        raise EngineError("forbidden", "이 세션의 레포·worktree·올린 파일만 받을 수 있어요", 403)
    if not _under(real, trusted) and secret_path(real, protected):
        raise EngineError("forbidden", "비밀 폴더나 .git 안 파일, 비밀 파일(.env·키)은 받을 수 없어요", 403)
    if not real.is_file():
        raise EngineError("not_found", "그런 파일이 없어요", 404)
    if real.stat().st_size > FILE_MAX:
        raise EngineError("too_big", f"{FILE_MAX // 1024 // 1024}MB가 넘는 파일은 받을 수 없어요", 413)
    return real


def sendable(raw: str, protected: list[Path]) -> Path:
    """보낼 파일(moonlet-files): 절대 경로 · 비밀 폴더·.git 밖 · FILE_MAX까지."""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise EngineError("bad_path", "절대 경로로 주세요", 400)
    real = p.resolve()
    if secret_path(real, protected):
        raise EngineError("forbidden", "비밀 폴더나 .git 안 파일, 비밀 파일(.env·키)은 보낼 수 없어요", 403)
    if not real.is_file():
        raise EngineError("not_found", "그런 파일이 없어요", 404)
    if real.stat().st_size > FILE_MAX:
        raise EngineError("too_big", f"{FILE_MAX // 1024 // 1024}MB가 넘는 파일은 보낼 수 없어요", 413)
    return real


def copy_out(real: Path, dest: Path) -> None:
    """outbox_slot이 잡은 자리에 복사(worker에서). 못 하면 자리를 지우고 거절한다."""
    try:
        shutil.copyfile(real, dest)
    except OSError as e:
        dest.unlink(missing_ok=True)
        raise EngineError("copy_failed", f"파일을 복사하지 못했어요: {e}", 500) from None


def _check_upload(data: bytes) -> None:
    """한 요청에 실린 것(조각 하나, 또는 나누지 않은 파일 하나)."""
    if not data:
        raise EngineError("empty", "빈 파일이에요", 400)
    if len(data) > CHUNK_MAX:
        raise EngineError("too_big", f"한 번에 {CHUNK_MAX // 1024 // 1024}MB까지 올릴 수 있어요 — 앱을 업데이트하면 더 큰 파일도 돼요", 413)


def _too_big() -> EngineError:
    return EngineError("too_big", f"파일 하나는 {UPLOAD_MAX // 1024 // 1024}MB까지 올릴 수 있어요", 413)


def _safe_name(name: str) -> str:
    return re.sub(r"[^\w.\- ]+", "_", Path(name).name).strip(" .")[:80] or "file"


def _numbered(d: Path, name: str) -> Path:
    """d 안의 새 파일 자리 `<번호>-<안전한 이름>`. 같은 이름을 또 넣어도 덮지 않는다."""
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{sum(1 for _ in d.iterdir()) + 1}-{_safe_name(name)}"
