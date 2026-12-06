"""자동 실행용 Claude 토큰(UP-379 가, LEADER-1252) — `claude setup-token`으로 만든 1년짜리 토큰을 파일에서 읽는다.

자동으로 도는 `claude`(브리핑 news/ai.py·주식 위임 stock/mandate_runner.py·그리핀 세션 엔진 ccengine/runner.py)에만
`CLAUDE_CODE_OAUTH_TOKEN`으로 넣는다. 이 토큰을 받은 CLI는 키체인 사본을 쓰지 않고 갱신도 하지 않아,
터미널 Claude와 같은 refresh 토큰을 두고 다투지 않는다(DV-6918에서 CLI 코드로 확인).

- 파일이 없거나 비면 아무것도 넣지 않는다 — 지금처럼 키체인 사본으로 돈다.
- 부를 때마다 읽는다. 토큰을 새로 넣거나 바꿔도 서버·엔진을 다시 켤 필요가 없다.
- 앱 로그인 화면의 `claude auth status`(claude_login.py)에는 넣지 않는다 — 그 화면은 터미널 쪽 로그인을 보인다.
- 토큰 원문은 이 파일 밖으로 나가지 않게 한다: 로그·오류·상태 값 어디에도 넣지 않는다(상태는 있음/없음·쓴 시각만).
- 자리는 집주인 맥 전체 비밀 저장소 ~/.secrets 밑(UP-214·UP-219), 권한 0600. plist·server.env에 값을 두지 않는다.
"""

import os
from pathlib import Path

ENV = "CLAUDE_CODE_OAUTH_TOKEN"
DEFAULT_FILE = str(Path.home() / ".secrets" / "claude-code-oauth-token")


def read(path: str | os.PathLike | None) -> str | None:
    """파일의 토큰(앞뒤 공백·줄바꿈 뺌). 경로가 비었거나 파일이 없거나 비었으면 None."""
    if not path:
        return None
    try:
        token = Path(path).expanduser().read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return token or None


def env(path: str | os.PathLike | None) -> dict[str, str]:
    """자식 `claude` 환경에 더할 값 — 토큰이 있으면 {CLAUDE_CODE_OAUTH_TOKEN: 토큰}, 없으면 빈 dict."""
    token = read(path)
    return {ENV: token} if token else {}


def write(path: str | os.PathLike, token: str) -> None:
    """토큰을 파일에 0600으로 쓴다(앱에서 만들기, UX-387). 같은 폴더 임시 파일(처음부터 0600)에 쓰고 이름을 바꿔,
    읽는 쪽이 반쯤 쓴 파일을 보지 않게 한다. 폴더가 없으면 0700으로 만든다. 있던 파일은 덮어쓴다."""
    p = Path(path).expanduser()
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, (token.strip() + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.replace(tmp, p)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


MISSING, PRESENT, UNREADABLE ="missing", "present", "unreadable"


def file_state(path: str | os.PathLike | None) -> tuple[str, float | None]:
    """화면용 상태(UX-386): (MISSING|PRESENT|UNREADABLE, 파일을 쓴 시각 — PRESENT일 때만). 빈 파일은 MISSING.
    UNREADABLE은 파일은 있는데 권한 등으로 못 읽는 경우다. 토큰 원문은 돌려주지 않는다."""
    if not path:
        return MISSING, None
    p = Path(path).expanduser()
    try:
        has = bool(p.read_text().strip())
        written_at = p.stat().st_mtime
    except FileNotFoundError:
        return MISSING, None
    except (OSError, UnicodeDecodeError):
        return UNREADABLE, None
    return (PRESENT, written_at) if has else (MISSING, None)


def status(path: str | os.PathLike | None) -> dict:
    """자동 실행 토큰 상태: present(쓸 수 있는 토큰이 있나) · written_at(파일을 마지막으로 쓴 시각, 유닉스 초 — 1년 만료의 기준)."""
    present = read(path) is not None
    written_at = None
    if present:
        try:
            written_at = Path(path).expanduser().stat().st_mtime
        except OSError:
            present = False
    return {"present": present, "written_at": written_at}
