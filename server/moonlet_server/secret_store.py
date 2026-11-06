"""맥 전체 비밀 토큰 저장소(설계 AR-38, 집주인 답 UP-214) — 파일 하나(0600, 폴더 0700).

Moonlet 전용이 아니라 이 맥 계정의 스크립트·스킬이 함께 쓰는 자리다. Moonlet 서버는 쓰는 곳 중 하나일 뿐이다.
  ~/.secrets/vault.json        {"<이름>": {"value", "description", "updated_at", "updated_by"}}
  ~/.secrets/vault-audit.jsonl {"at","actor","op","name"} 한 줄씩 — 값·끝 글자는 남기지 않는다
위치는 환경 변수 SECRETS_VAULT_FILE로 바꾼다(시험용). 감사 기록은 늘 같은 폴더의 vault-audit.jsonl.
표준 라이브러리만 쓴다 — 맥의 `secret` 명령(scripts/secret)이 서버 패키지 없이 이 파일만 불러 쓴다.
맥 기본 /usr/bin/python3(3.9)로도 돌게 3.9 문법만 쓴다.
동기화는 없다: 서버는 화면을 열 때마다 파일을 읽으므로 맥에서 바꾼 것이 다음 화면에 그대로 보인다.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_FILE = "~/.secrets/vault.json"
NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
# 이 이름으로 시작하는 값은 Moonlet 서버·배포 스크립트가 쓴다 — 앱에서 바꾸거나 지울 때 경고한다(DV-535).
SERVER_PREFIX = "MOONLET_"
MAX_VALUE = 64 * 1024
# 값이 이보다 짧으면 끝 글자도 숨긴다(짧은 값은 끝 4자가 값의 큰 부분이다).
MASK_MIN = 12


class SecretError(ValueError):
    """사용자에게 그대로 보여 줄 오류(이름 형식·없는 이름 등)."""


def vault_path() -> Path:
    return Path(os.environ.get("SECRETS_VAULT_FILE") or DEFAULT_FILE).expanduser()


def audit_path(path: Path | None = None) -> Path:
    return (path or vault_path()).parent / "vault-audit.jsonl"


def is_server_value(name: str) -> bool:
    return name.startswith(SERVER_PREFIX)


def mask(value: str) -> str:
    return "••••" + value[-4:] if len(value) >= MASK_MIN else "••••"


def check_name(name: str) -> str:
    if not NAME_PATTERN.match(name or ""):
        raise SecretError("이름은 영어 대문자로 시작하고 대문자·숫자·밑줄만 2~64자(환경 변수 이름처럼)")
    return name


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _ensure_dir(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise SecretError(f"저장소 파일 형식이 아님: {path}")
    return data


@contextmanager
def _locked(path: Path):
    """쓰기 잠금 — 서버·CLI가 동시에 고쳐도 한쪽 변경이 사라지지 않게. 잠금 파일은 저장소 옆에 둔다."""
    _ensure_dir(path)
    fd = os.open(path.parent / ".vault.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _write(path: Path, data: dict) -> None:
    # 임시 파일(0600)에 다 쓴 뒤 이름을 바꾼다 — 중간에 끊겨도 저장소가 반쯤 쓰인 채 남지 않는다.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".vault-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _audit(path: Path, actor: str, op: str, name: str) -> None:
    log = audit_path(path)
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps({"at": _now(), "actor": actor, "op": op, "name": name}, ensure_ascii=False) + "\n")


def entries(path: Path | None = None) -> list[dict]:
    """이름순 목록. 값 대신 mask(끝 4자)만 담는다 — 화면·list 명령이 쓴다."""
    data = _read(path or vault_path())
    return [{"name": n, "description": e.get("description", ""), "mask": mask(e.get("value", "")),
             "updated_at": e.get("updated_at", ""), "updated_by": e.get("updated_by", ""), "server": is_server_value(n)}
            for n, e in sorted(data.items())]


def get(name: str, path: Path | None = None) -> str | None:
    entry = _read(path or vault_path()).get(name)
    return entry.get("value") if entry else None


def values(prefix: str = "", path: Path | None = None) -> dict[str, str]:
    """prefix로 시작하는 이름의 값 전부(서버 시작 등 코드가 쓰는 길). 화면에는 쓰지 않는다."""
    return {n: e.get("value", "") for n, e in _read(path or vault_path()).items() if n.startswith(prefix)}


def put(name: str, value: str | None, description: str | None, actor: str, path: Path | None = None) -> str:
    """추가·수정. value가 None이나 ""이면 값은 그대로 두고 설명만 바꾼다(새 이름이면 값이 있어야 한다).
    돌려주는 것: "add" | "update"."""
    path = path or vault_path()
    check_name(name)
    if value is not None and len(value) > MAX_VALUE:
        raise SecretError(f"값이 너무 김(최대 {MAX_VALUE // 1024}KB)")
    with _locked(path):
        data = _read(path)
        old = data.get(name)
        if old is None and not value:
            raise SecretError("새 토큰은 값을 넣어야 해요")
        entry = dict(old or {})
        if value:
            entry["value"] = value
        if description is not None:
            entry["description"] = description.strip()[:200]
        entry.setdefault("description", "")
        entry["updated_at"] = _now()
        entry["updated_by"] = actor
        data[name] = entry
        _write(path, data)
        op = "update" if old else "add"
        _audit(path, actor, op, name)
    return op


def remove(name: str, actor: str, path: Path | None = None) -> None:
    path = path or vault_path()
    with _locked(path):
        data = _read(path)
        if name not in data:
            raise SecretError(f"없는 이름: {name}")
        del data[name]
        _write(path, data)
        _audit(path, actor, "delete", name)


def audit(n: int = 20, path: Path | None = None) -> list[dict]:
    """최근 감사 기록 n줄(최신이 먼저)."""
    try:
        lines = audit_path(path).read_text().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in reversed(lines[-n:]):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out
