"""서버가 뜰 때 하는 가벼운 보안 손질(issue #832) — 기능은 그대로 두고 노출만 줄인다.

- `SecurityHeaders`: 모든 HTTP 응답에 nosniff·X-Frame-Options·Referrer-Policy를, https로 온 요청에는 HSTS를 붙인다.
  응답이 이미 붙인 같은 이름의 헤더(파일 응답 등)는 덮어쓰지 않는다. 응답이 CSP frame-ancestors로 끼울 수 있는 곳을 직접 정했으면
  X-Frame-Options를 붙이지 않는다(붙이면 DENY가 함께 걸린다) — 브리핑 번역 읽기 화면(routers/news.py) 한 곳이다(LEADER-1101).
- `private_paths`: DB·엔진 데이터 폴더와 그 바로 안 파일에서 그룹·남의 권한을 뗀다(0755→0700, 0644→0600).
  하위 폴더 안까지 내려가지 않는다 — 폴더가 0700이면 그 안은 남이 닿지 못한다.
- `private_log_fds`: 표준 출력·오류가 일반 파일(launchd 로그)이면 그 파일을 0600으로.
"""

import logging
import os
import stat
from pathlib import Path

log = logging.getLogger(__name__)

_BASE = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
)
_HSTS = (b"strict-transport-security", b"max-age=31536000")


def _https(scope) -> bool:
    if scope.get("scheme") == "https":
        return True
    for k, v in scope.get("headers") or ():
        if k == b"x-forwarded-proto":
            return v.split(b",")[0].strip().lower() == b"https"
    return False


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        extra = (*_BASE, _HSTS) if _https(scope) else _BASE

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or ())
                have = {k.lower() for k, _ in headers}
                if any(k.lower() == b"content-security-policy" and b"frame-ancestors" in v for k, v in headers):
                    have.add(b"x-frame-options")
                headers += [(k, v) for k, v in extra if k not in have]
                message = {**message, "headers": headers}
            await send(message)

        return await self.app(scope, receive, send_with_headers)


def _strip(path: Path) -> None:
    try:
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
            return
        mode = stat.S_IMODE(st.st_mode)
        if mode & 0o077:
            os.chmod(path, mode & ~0o077)
    except OSError as e:
        log.warning("권한 맞추기 실패 %s: %s", path.name, e)


def private_paths(*dirs: Path) -> None:
    for d in dirs:
        if not d.is_dir() or d.is_symlink():
            continue
        _strip(d)
        for child in d.iterdir():
            if child.is_file() and not child.is_symlink():
                _strip(child)


def private_log_fds(fds=(1, 2)) -> None:
    for fd in fds:
        try:
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) & 0o077:
                os.fchmod(fd, stat.S_IMODE(st.st_mode) & ~0o077)
        except OSError:
            pass


def sqlite_dir(database_url: str) -> Path | None:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix) or ":memory:" in database_url:
        return None
    return Path(database_url[len(prefix):].split("?", 1)[0]).parent
