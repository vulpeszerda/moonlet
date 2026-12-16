"""맥에 깔린 Claude Code CLI의 로그인을 앱에서 대신 진행한다.

`claude auth login`을 PTY로 띄워 인증 URL을 받아 두고(코드 교환용 PKCE 값은 그 프로세스 안에만 있다),
사용자가 휴대폰에서 승인한 뒤 받은 코드를 같은 프로세스의 "Paste code" 프롬프트에 넣어 끝낸다.
서버(uvicorn 단일 워커)에 진행 중인 로그인은 하나뿐이다.

같은 흐름으로 `claude setup-token`(자동 실행용 1년 토큰, UX-387)도 돌린다 — 종류(kind) LOGIN | SETUP_TOKEN.
setup-token은 코드를 받으면 CLI 출력에서 토큰을 뽑아 claude_token.write로 파일(0600)에만 쓴다.
토큰 원문은 로그·오류 글·응답 어디에도 내지 않는다(_redact).
"""

import asyncio
import contextlib
import fcntl
import getpass
import json
import logging
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
from dataclasses import dataclass
from pathlib import Path

from . import claude_token

log =logging.getLogger(__name__)

KEYCHAIN_SERVICE = "Claude Code-credentials"
_ANSI = re.compile(r"\x1b\][^\x07]*\x07|\x1b\[[0-?]*[ -/]*[@-~]")
# 휴대폰에서 열 수동 승인 URL. 옛 CLI는 `…/oauth/authorize?code=true&client_id=…`를,
# 2.1.331부터는 `https://claude.ai/oauth/authorize?<짧은 토큰>`을 찍는다(DV-6314). code=true가 있으면 그것을 먼저 고른다.
_AUTH_URL_MANUAL = re.compile(r"https://\S+?/oauth/authorize\?\S*code=true\S*")
_AUTH_URL = re.compile(r"https://\S+?/oauth/authorize\?\S+")
_QUERY = re.compile(r"\?\S+")
_CODE = re.compile(r"[A-Za-z0-9_\-#.~]{8,1024}")
# Claude 토큰처럼 생긴 글(OAuth·API 키 모두 sk-ant-로 시작). 화면·로그로 나가기 전에 가린다.
_SECRET = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
_TOKEN = re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")

LOGIN, SETUP_TOKEN = "login", "setup-token"
_ARGS = {LOGIN: ("auth", "login", "--claudeai"), SETUP_TOKEN: ("setup-token",)}


class ClaudeLoginError(Exception):
    pass


@dataclass(frozen=True)
class ClaudeStatus:
    logged_in: bool
    email: str | None = None
    auth_method: str | None = None
    subscription: str | None = None
    error: str | None = None


@dataclass
class PendingLogin:
    url: str
    started_at: float
    expires_at: float
    process: asyncio.subprocess.Process
    master_fd: int
    # 부모도 슬레이브를 쥐고 있어야 자식이 끝난 뒤에도 마지막 출력이 PTY에 남는다(macOS는 닫히면 버린다).
    slave_fd: int
    output: bytearray
    kind: str = LOGIN


@dataclass(frozen=True)
class LoginResult:
    ok: bool
    message: str
    status: ClaudeStatus


class ClaudeLoginManager:
    def __init__(self, claude_bin: str, config_dir: str = "", ttl_seconds: float = 600, keychain_sync: bool = True):
        self.claude_bin = claude_bin
        self.config_dir = config_dir
        self.ttl_seconds = ttl_seconds
        # 기본 설정 폴더(~/.claude)를 쓰는 macOS에서만 키체인을 맞춘다.
        self.keychain_sync = keychain_sync and sys.platform == "darwin" and not config_dir
        self._pending: PendingLogin | None = None
        self._lock = asyncio.Lock()
        # 로그인 중 CLI가 맥 화면에 브라우저를 띄우지 않도록 아무것도 안 하는 `open`을 PATH 앞에 둔다.
        self._stub_dir = tempfile.mkdtemp(prefix="moonlet-claude-")
        stub = Path(self._stub_dir) / "open"
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)

    # ---- 상태 ----

    @property
    def pending(self) -> PendingLogin | None:
        p = self._pending
        if p is not None and (time.time() > p.expires_at or p.process.returncode is not None):
            self._discard()
            return None
        return p

    def pending_of(self, kind: str) -> PendingLogin | None:
        """그 종류로 기다리는 흐름만(앱 로그인 API는 LOGIN만 본다 — 토큰 코드를 로그인 화면에서 잘못 보내지 않게)."""
        p = self.pending
        return p if p is not None and p.kind == kind else None

    async def status(self) -> ClaudeStatus:
        status = await self._status_once()
        # 앱 밖(키체인에 못 쓰는 tmux 등)에서 로그인해 새 인증이 파일에만 있으면 키체인의 낡은 값이 먼저 읽혀
        # 로그아웃으로 보인다. 그때만 파일이 더 새것인지 보고 키체인을 맞춘다(DV-6314).
        if not status.logged_in and not status.error and self.keychain_sync \
                and await asyncio.to_thread(_sync_keychain_from_file):
            log.info("Claude 인증을 .credentials.json에서 키체인으로 옮겼습니다")
            status = await self._status_once()
        return status

    async def _status_once(self) -> ClaudeStatus:
        try:
            code, out = await self._run("auth", "status")
        except (OSError, asyncio.TimeoutError) as e:
            return ClaudeStatus(False, error=f"claude 실행 실패: {e}")
        return _status_of(code, out)

    def status_now(self) -> ClaudeStatus:
        """status와 같은 `claude auth status`를 이 스레드에서(SDUI 화면 — AI 사용량 Claude 카드)."""
        status = self._status_now_once()
        if not status.logged_in and not status.error and self.keychain_sync and _sync_keychain_from_file():
            log.info("Claude 인증을 .credentials.json에서 키체인으로 옮겼습니다")
            status = self._status_now_once()
        return status

    def _status_now_once(self) -> ClaudeStatus:
        try:
            done = subprocess.run([self.claude_bin, "auth", "status"], stdin=subprocess.DEVNULL, capture_output=True,
                                  env=self._env(), timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            return ClaudeStatus(False, error=f"claude 실행 실패: {e}")
        return _status_of(done.returncode, done.stdout.decode(errors="replace"))

    # ---- 로그인 ----

    async def start(self, kind: str = LOGIN) -> PendingLogin:
        """새 로그인(또는 setup-token)을 띄우고 승인 URL을 돌려준다. 기다리는 흐름은 종류와 상관없이 버린다(이전 URL은 무효)."""
        args = _ARGS[kind]
        async with self._lock:
            self._discard()
            master, slave = os.openpty()
            # 좁은 터미널로 보이면 CLI가 URL을 줄바꿈할 수 있으니 넓게 잡는다.
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 1000, 0, 0))
            try:
                process = await asyncio.create_subprocess_exec(
                    self.claude_bin, *args,
                    stdin=slave, stdout=slave, stderr=slave,
                    env=self._env(), start_new_session=True,
                )
            except OSError as e:
                os.close(master)
                os.close(slave)
                raise ClaudeLoginError(f"claude 실행 실패: {e}")
            os.set_blocking(master, False)
            now = time.time()
            pending = PendingLogin("", now, now + self.ttl_seconds, process, master, slave, bytearray(), kind)
            self._pending = pending
            text = await self._read_until(pending, lambda t: _auth_url(t) and _code_prompt(t), timeout=30)
            url = _auth_url(text)
            if url is None:
                self._discard()
                # CLI 출력 형식이 또 바뀌면 바로 알 수 있게 버전과 출력(쿼리는 가림)을 남긴다(Sentry로 간다).
                # setup-token 출력은 남기지 않는다(UX-387 — 토큰이 섞일 수 있는 흐름).
                version = "?"
                with contextlib.suppress(OSError, asyncio.TimeoutError):
                    version = (await self._run("--version", timeout=10))[1].strip()
                shown = _redact(_QUERY.sub("?…", text))[-1500:] if kind == LOGIN else "(setup-token 출력은 남기지 않음)"
                log.error("Claude %s URL을 출력에서 찾지 못했습니다(claude %s): %s", kind, version, shown)
                raise ClaudeLoginError(_last_line(text) or "로그인 URL을 받지 못했습니다")
            pending.url = url
            return pending

    async def _send_code(self, code: str, kind: str) -> tuple[int | None, str]:
        """기다리는 그 종류의 흐름에 코드를 넣고 CLI가 끝날 때까지의 출력(원문 — 토큰이 있을 수 있다)과 종료 코드."""
        code = code.strip()
        if not _CODE.fullmatch(code):
            raise ValueError("코드 형식이 올바르지 않습니다. 화면에 나온 코드를 그대로 붙여 주세요")
        async with self._lock:
            pending = self.pending_of(kind)
            if pending is None:
                raise ClaudeLoginError("진행 중인 로그인이 없거나 만료됐습니다. 다시 시작해 주세요")
            mark = len(pending.output)
            os.write(pending.master_fd, code.encode() + b"\r")
            # 코드 교환·저장이 끝나 CLI가 종료할 때까지 기다린다.
            text = await self._read_until(pending, lambda _: False, timeout=60, start=mark)
            exit_code = pending.process.returncode
            self._discard()
        return exit_code, text

    async def submit_token(self, code: str, path: str) -> tuple[bool, str]:
        """setup-token 흐름에 코드를 넣고, 나온 토큰을 path에 0600으로 쓴다(있으면 덮어씀). (성공, 가린 메시지)."""
        exit_code, text = await self._send_code(code, SETUP_TOKEN)
        tokens = _TOKEN.findall(text) if exit_code == 0 else []
        if not tokens:
            return False, _last_line(text) or ("토큰이 출력에 없습니다" if exit_code == 0 else "토큰을 만들지 못했습니다")
        try:
            await asyncio.to_thread(claude_token.write, path, tokens[-1])
        except OSError as e:
            log.error("자동 실행 토큰 파일을 쓰지 못했습니다: %s", type(e).__name__)
            return False, "토큰 파일을 쓰지 못했습니다"
        log.info("자동 실행 토큰 파일을 새로 썼습니다")
        return True, "토큰을 만들었습니다"

    async def submit(self, code: str) -> LoginResult:
        exit_code, text = await self._send_code(code, LOGIN)
        message = _last_line(text)
        if exit_code != 0:
            return LoginResult(False, message or "로그인에 실패했습니다", await self.status())
        # CLI가 키체인에 못 쓰고 파일에만 저장했으면 status()가 키체인을 맞춘다.
        status = await self.status()
        if not status.logged_in:
            return LoginResult(False, "로그인은 끝났지만 상태 확인에서 로그인으로 보이지 않습니다", status)
        return LoginResult(True, message or "로그인했습니다", status)

    async def cancel(self, kind: str | None = None) -> None:
        """기다리는 흐름을 버린다. kind를 주면 그 종류일 때만(앱 로그인 화면의 취소가 토큰 흐름을 끊지 않게)."""
        async with self._lock:
            if kind is None or self.pending_of(kind) is not None:
                self._discard()

    def close(self) -> None:
        self._discard()
        with contextlib.suppress(OSError):
            (Path(self._stub_dir) / "open").unlink()
            os.rmdir(self._stub_dir)

    # ---- 내부 ----

    def _env(self) -> dict[str, str]:
        # 자동 실행용 1년 토큰(claude_token.py)은 넘기지 않는다 — 넘기면 `auth status`가 터미널 쪽 로그인 대신 그 토큰을 보인다(UP-379 가)
        env = {k: v for k, v in os.environ.items() if k != claude_token.ENV}
        env["PATH"] = self._stub_dir + os.pathsep + env.get("PATH", "")
        env["BROWSER"] = str(Path(self._stub_dir) / "open")
        env.setdefault("TERM", "xterm-256color")
        if self.config_dir:
            env["CLAUDE_CONFIG_DIR"] = self.config_dir
        return env

    async def _run(self, *args: str, timeout: float = 20) -> tuple[int, str]:
        process = await asyncio.create_subprocess_exec(
            self.claude_bin, *args,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=self._env(),
        )
        try:
            out, _ = await asyncio.wait_for(process.communicate(), timeout)
        except asyncio.TimeoutError:
            process.kill()
            raise
        return process.returncode, out.decode(errors="replace")

    async def _read_until(self, pending: PendingLogin, done, timeout: float, start: int = 0) -> str:
        """PTY 출력을 모으다가 done(정리된 텍스트)이 참이 되거나 프로세스가 끝나거나 시간이 지나면 돌려준다."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            # 종료를 먼저 확인하고 나서 비워야 종료 직전에 쓴 출력까지 읽는다.
            exited = pending.process.returncode is not None
            while True:
                try:
                    chunk = os.read(pending.master_fd, 65536)
                except (BlockingIOError, OSError):
                    break
                if not chunk:
                    break
                pending.output += chunk
            text = _clean(pending.output[start:])
            if done(text) or exited or loop.time() >= deadline:
                return text
            await asyncio.sleep(0.05)

    def _discard(self) -> None:
        p, self._pending = self._pending, None
        if p is None:
            return
        if p.process.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.process.pid, signal.SIGTERM)
        for fd in (p.master_fd, p.slave_fd):
            with contextlib.suppress(OSError):
                os.close(fd)


def _status_of(code: int, out: str) -> ClaudeStatus:
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return ClaudeStatus(False, error=f"상태를 읽지 못했습니다 (exit {code})")
    return ClaudeStatus(
        logged_in=bool(data.get("loggedIn")),
        email=data.get("email"),
        auth_method=data.get("authMethod"),
        subscription=data.get("subscriptionType"),
    )


def _clean(raw: bytes | bytearray) -> str:
    return _ANSI.sub("", bytes(raw).decode(errors="replace")).replace("\r", "")


def _auth_url(text: str) -> str | None:
    match = _AUTH_URL_MANUAL.search(text) or _AUTH_URL.search(text)
    return match.group(0) if match else None


def _code_prompt(text: str) -> bool:
    """CLI가 코드 입력 프롬프트("Paste code here if prompted")를 그렸나.
    2.1.331의 setup-token은 글자 사이 띄어쓰기를 커서 이동으로 그려 정리하면 `Pastecodehere…`가 되므로 공백을 지우고 본다(#1097)."""
    return "pastecode" in re.sub(r"\s+", "", text).lower()


def _redact(text: str) -> str:
    return _SECRET.sub("sk-ant-…", text)


def _last_line(text: str) -> str:
    """CLI 출력의 마지막 줄(화면·오류용) — 토큰처럼 생긴 글은 가린다."""
    lines = [line.strip() for line in _redact(text).splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def merge_credentials(keychain_raw: str | None, file_raw: str) -> str | None:
    """키체인 값에 파일의 claudeAiOauth만 덮어쓴 JSON. 파일 쪽이 더 새롭지 않으면 None."""
    fresh = json.loads(file_raw).get("claudeAiOauth")
    if not isinstance(fresh, dict) or not fresh.get("accessToken"):
        return None
    try:
        current = json.loads(keychain_raw) if keychain_raw else {}
        if not isinstance(current, dict):
            current = {}
    except json.JSONDecodeError:
        current = {}
    old = current.get("claudeAiOauth")
    if isinstance(old, dict) and old.get("expiresAt", 0) >= fresh.get("expiresAt", 0):
        return None
    current["claudeAiOauth"] = fresh
    return json.dumps(current)


def _sync_keychain_from_file() -> bool:
    import subprocess

    path = Path.home() / ".claude" / ".credentials.json"
    if not path.exists():
        return False
    account = getpass.getuser()
    # 상태 화면에서도 불리니, 키체인이 허락 창을 띄워 멈추면 기다리지 않고 포기한다.
    try:
        found = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
            capture_output=True, text=True, timeout=10,
        )
        merged = merge_credentials(found.stdout.strip() if found.returncode == 0 else None, path.read_text())
        if merged is None:
            return False
        # 비밀값이 프로세스 인자(ps)에 보이지 않도록 security 대화형 모드에 stdin으로 넘긴다.
        command = f'add-generic-password -U -a "{account}" -s "{KEYCHAIN_SERVICE}" -X {merged.encode().hex()}\n'
        done = subprocess.run(["security", "-i"], input=command, capture_output=True, text=True, timeout=10)
    except (OSError, json.JSONDecodeError, subprocess.TimeoutExpired):
        return False
    if done.returncode != 0:
        log.warning("키체인에 Claude 인증을 쓰지 못했습니다(security 종료 %s)", done.returncode)
        return False
    return True
