"""파일 노바가 읽을 수 있는 폴더(집주인 지시 LEADER-1362 1번 2단계, 명세 UX-435 · 집주인 결정 LEADER-1371 / UP-417 D).

서버가 지킨다(프롬프트만으로 두지 않는다):
- 늘 빼는 곳: 숨김 폴더(.ssh 등)·키체인·`srv/moonlet`(도는 서버의 설정·비밀) — 집주인이 가리켜도·허락해도 읽지 않는다.
- 집주인이 가리킨 파일(why=pointed — 엔진 filesdesk가 '보던 화면'·집주인 메시지와 맞대 본 것)은 읽는다.
- 노바가 스스로 고른 파일(why=self)은 기기의 문서·다운로드·데스크톱 아래와 허락 목록(files_read_allow) 폴더 아래만.
  그 밖은 내용 없이 need_permission {device, target, folder} — 노바가 집주인에게 묻고, 허락하면 allow_folder.
- 기본 세 폴더도 빼 달라면 allowed 거짓 줄. 겹치면 가장 안쪽(긴) 폴더 줄이 이긴다.
기본 세 폴더는 경로 꼴로 안다(기기에 묻지 않는다): `/Users/<이름>/…`(맥) · `C:\\Users\\<이름>\\…`(Windows, OneDrive 문서·데스크톱 포함) ·
`/home/<이름>/…` · Android `/storage/emulated/<n>/Download|Documents`.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from .models import FilesReadAllow, utcnow

HOME_DIRS = ("documents", "downloads", "desktop")
ANDROID_DIRS = ("download", "documents")
DEFAULT_LABEL = "문서·다운로드·데스크톱"
FOLDER_MAX = 4096


def parts(path: str) -> list[str]:
    """경로 → 소문자 마디들(구분자 / \\ 모두, Windows 드라이브 `c:`는 첫 마디)."""
    return [p.lower() for p in re.split(r"[\\/]+", str(path or "")) if p]


def never_read(path: str) -> bool:
    """가리켜도·허락해도 읽지 않는 곳: 숨김 폴더(마지막 마디 앞의 `.`으로 시작하는 마디)·Keychains·`srv/moonlet`·node_modules."""
    ps = parts(path)
    dirs = ps[:-1]
    if any(p.startswith(".") or p in ("keychains", "node_modules") for p in dirs):
        return True
    return any(a == "srv" and b == "moonlet" for a, b in zip(ps, ps[1:]))


def default_root(path: str) -> list[str] | None:
    """path가 기본 세 폴더 아래면 그 폴더의 마디들, 아니면 None."""
    ps = parts(path)
    if ps and re.fullmatch(r"[a-z]:", ps[0]):
        ps_home = ps[1:]  # Windows: 드라이브 뒤 users\<이름>
    else:
        ps_home = ps
    if len(ps_home) >= 4 and ps_home[0] in ("users", "home"):
        cut = len(ps) - len(ps_home)
        if ps_home[2] in HOME_DIRS:
            return ps[:cut + 3]
        if ps_home[2].startswith("onedrive") and ps_home[3] in ("documents", "desktop") and len(ps_home) >= 5:
            return ps[:cut + 4]
    for i in range(len(ps) - 1):  # Android 공용 저장소
        if ps[i] == "emulated" and i >= 1 and ps[i - 1] == "storage" and i + 2 < len(ps) and ps[i + 2] in ANDROID_DIRS and i + 3 < len(ps):
            return ps[:i + 3]
    if len(ps) >= 3 and ps[0] == "sdcard" and ps[1] in ANDROID_DIRS:
        return ps[:2]
    return None


def _under(path_parts: list[str], folder: str) -> bool:
    fp = parts(folder)
    return bool(fp) and path_parts[:len(fp)] == fp and len(path_parts) > len(fp)


def parent(path: str) -> str:
    """파일이 든 폴더(그 기기의 구분자 그대로)."""
    s = str(path).rstrip("\\/")
    i = max(s.rfind("/"), s.rfind("\\"))
    return s[:i] if i > 0 else s[:i + 1] or s


def rows(db, device: str | None = None) -> list[dict[str, Any]]:
    with db.open() as s:
        q = select(FilesReadAllow).order_by(FilesReadAllow.id)
        if device is not None:
            q = q.where(FilesReadAllow.device == device)
        return [{"device": r.device, "folder": r.folder, "allowed": bool(r.allowed), "added_at": r.added_at.isoformat()}
                for r in s.scalars(q)]


def self_ok(db, device: str, path: str) -> bool:
    """노바가 스스로 고른 파일을 읽어도 되나 — 가장 안쪽 목록 줄, 없으면 기본 세 폴더인지."""
    pp = parts(path)
    hits = [r for r in rows(db, device) if _under(pp, r["folder"])]
    if hits:
        return max(hits, key=lambda r: len(parts(r["folder"])))["allowed"]
    return default_root(path) is not None


def check(db, device: str, device_name: str, path: str, why: str) -> dict[str, Any] | None:
    """읽어도 되면 None, 아니면 노바에게 돌려줄 결과(내용 없음)."""
    if never_read(path):
        return {"ok": False, "code": "protected", "error": "숨김·보호 폴더(설정·비밀)라 노바가 읽지 않아요 — 가리켜도 허락해도 읽지 않는다. 그대로 알려라"}
    if why == "pointed" or self_ok(db, device, path):
        return None
    folder = parent(path)
    return {"ok": False, "code": "need_permission", "need_permission": {"device": device_name, "target": device, "folder": folder},
            "error": f"{device_name} · {folder} 폴더는 아직 읽기 목록에 없다 — 읽지 말고 집주인에게 물어라: "
                     f"'{device_name} · {folder} 폴더도 읽어 볼까요? 허락하시면 앞으로도 이 폴더는 바로 읽어요.' "
                     "허락하면 그 말을 owner_said로 allow_folder를 부른 뒤 읽는다"}


def _folder_arg(folder: Any) -> str:
    f = str(folder or "").strip()
    if not f or len(f) > FOLDER_MAX:
        raise ValueError("folder(폴더 전체 경로)를 줘라")
    if not (f.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", f) or f.startswith("\\\\")):
        raise ValueError("folder는 절대 경로다(그 기기의 구분자 그대로)")
    if never_read(f + "/x"):
        raise ValueError("숨김·보호 폴더(설정·비밀)는 목록에 넣을 수 없다 — 그대로 알려라")
    return f.rstrip("\\/") or f


def _upsert(db, device: str, folder: str, allowed: bool) -> None:
    with db.open() as s:
        row = s.scalar(select(FilesReadAllow).where(FilesReadAllow.device == device, FilesReadAllow.folder == folder))
        if row is None:
            s.add(FilesReadAllow(device=device, folder=folder, allowed=allowed, added_at=utcnow()))
        else:
            row.allowed, row.added_at = allowed, utcnow()
        s.commit()


def _delete(db, device: str, folder: str) -> bool:
    with db.open() as s:
        row = s.scalar(select(FilesReadAllow).where(FilesReadAllow.device == device, FilesReadAllow.folder == folder))
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


def allow(db, device: str, folder: Any) -> dict[str, Any]:
    f = _folder_arg(folder)
    _upsert(db, device, f, True)
    return {"ok": True, "device": device, "folder": f, "allowed": True}


def disallow(db, device: str, folder: Any) -> dict[str, Any]:
    """허락 줄이면 지우고, 기본 세 폴더(또는 그 안)면 빼기 줄(allowed 거짓)을 남긴다."""
    f = _folder_arg(folder)
    removed = _delete(db, device, f)
    if default_root(f + "/x") is not None:
        _upsert(db, device, f, False)
        return {"ok": True, "device": device, "folder": f, "allowed": False}
    if not removed:
        return {"ok": False, "error": "그 폴더는 읽기 목록에 없다 — read_scope로 목록을 다시 보고 경로를 그대로 줘라"}
    return {"ok": True, "device": device, "folder": f, "allowed": False}


def scope(db, devices: list[tuple[str, str]]) -> dict[str, Any]:
    """read_scope: 기기마다 기본 세 폴더(뺀 것 표시) + 허락 목록. devices = [(target, 이름)]."""
    all_rows = rows(db)
    names = dict(devices)
    out = []
    for target, name in devices:
        mine = [r for r in all_rows if r["device"] == target]
        out.append({"device": name, "target": target, "default": DEFAULT_LABEL,
                    "allowed": [r["folder"] for r in mine if r["allowed"]],
                    "removed": [r["folder"] for r in mine if not r["allowed"]]})
    for r in all_rows:  # 지금 안 보이는 기기(꺼짐·떼어 냄)의 줄도 보인다
        if r["device"] not in names:
            names[r["device"]] = r["device"]
            mine = [x for x in all_rows if x["device"] == r["device"]]
            out.append({"device": f"기기 {r['device'][:8]}", "target": r["device"], "default": DEFAULT_LABEL,
                        "allowed": [x["folder"] for x in mine if x["allowed"]], "removed": [x["folder"] for x in mine if not x["allowed"]]})
    return {"ok": True, "devices": out,
            "rule": "노바가 스스로 고를 때는 기본(문서·다운로드·데스크톱, 하위 폴더 포함)과 allowed만 읽고 removed는 읽지 않는다. "
                    "집주인이 가리킨 파일은 늘 읽는다. 숨김·보호 폴더는 늘 읽지 않는다."}
