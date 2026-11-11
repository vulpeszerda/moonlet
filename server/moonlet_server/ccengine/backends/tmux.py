"""따로 띄운 tmux 서버 위의 세션당 지속 셸(이크란 `core/shell_tmux.py` 그대로, AR-34 4.5).

셸을 엔진의 자식이 아니라 별도 tmux 서버(`tmux -L <server> -f /dev/null`)의 detached 세션으로 둔다 —
엔진이 다시 켜져도 셸이 살고, 사람의 tmux(`tmux ls`)와 섞이지 않는다.
끝남은 입력 줄이 아니라 프롬프트 복귀(PROMPT_COMMAND)에 건다: Ctrl-C가 tty 입력을 비워도 닫힌 끝 표지가 나온다.
"""

import asyncio
import base64
import uuid

# 프롬프트로 돌아올 때마다, 토큰이 있는 턴이면 직전 명령의 종료 코드를 닫힌 끝 표지로 찍고 토큰을 비운다
_PROMPT_FN = (
    "__moonlet_prompt(){ local rc=$?; "
    '[ -n "$MOONLET_TOK" ] && '
    "printf '\\n@@E_%s@@%s@@\\n' \"$MOONLET_TOK\" \"$rc\" && MOONLET_TOK=; }"
)


def name(sid: int) -> str:
    return f"cc-{sid}"


class TmuxShells:
    def __init__(self, tmux_bin: str, server: str, env: dict, cols: int = 100, rows: int = 40, scrollback: int = 3000):
        self.bin, self.server, self.env = tmux_bin, server, env
        self.cols, self.rows, self.scroll = cols, rows, scrollback

    async def _raw(self, *args: str) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            self.bin, "-L", self.server, "-f", "/dev/null", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=self.env,
        )
        out, _ = await proc.communicate()
        return proc.returncode or 0, out.decode(errors="replace")

    async def has(self, sid: int) -> bool:
        return (await self._raw("has-session", "-t", name(sid)))[0] == 0

    async def ensure(self, sid: int, cwd: str) -> None:
        """셸이 없으면 띄운다(프롬프트 지움·입력 에코 끔·COLUMNS 고정·끝 표지 훅). 있으면 그대로."""
        if await self.has(sid):
            return
        await self._raw("new-session", "-d", "-s", name(sid), "-x", str(self.cols), "-y", str(self.rows), "-c", cwd,
                        "bash", "--norc", "--noprofile")
        await self._raw("set-option", "-t", name(sid), "history-limit", "100000")
        await self._send_line(sid, f"export PS1= ; stty -echo ; export COLUMNS={self.cols}")
        await self._send_line(sid, _PROMPT_FN)
        await self._send_line(sid, "PROMPT_COMMAND=__moonlet_prompt")
        await asyncio.sleep(0.2)

    async def _send_line(self, sid: int, line: str) -> None:
        await self._raw("send-keys", "-t", name(sid), "-l", "--", line)
        await self._raw("send-keys", "-t", name(sid), "Enter")

    async def send_command(self, sid: int, cmd: str) -> str:
        """토큰·시작 표지·명령을 한 입력 줄로. 여러 줄 명령은 base64로 감싸 eval한다(줄마다 따로 실행되지 않게)."""
        tok = uuid.uuid4().hex[:8]
        b64 = base64.b64encode(cmd.encode()).decode()
        await self._send_line(sid, f"MOONLET_TOK={tok}; printf '\\n@@S_{tok}@@\\n'; eval \"$(printf %s '{b64}' | base64 -d)\"")
        return tok

    async def send_input(self, sid: int, text: str) -> None:
        """도는 명령의 입력에 줄마다 글 + Enter(대기 말풍선 [지금 보내기], LEADER-739). 셸 입력 줄이 아니라 그 명령이 읽는다."""
        for line in text.split("\n"):
            await self._send_line(sid, line)

    async def capture(self, sid: int) -> str:
        return (await self._raw("capture-pane", "-p", "-J", "-S", f"-{self.scroll}", "-t", name(sid)))[1]

    async def interrupt(self, sid: int) -> None:
        await self._raw("send-keys", "-t", name(sid), "C-c")

    async def kill(self, sid: int) -> None:
        await self._raw("kill-session", "-t", name(sid))

    async def sessions(self) -> list[int]:
        """이 서버의 `cc-<id>` 세션 번호. 서버가 없으면 빈 목록."""
        code, out = await self._raw("list-sessions", "-F", "#S")
        if code:
            return []
        return [int(n[3:]) for n in out.split() if n.startswith("cc-") and n[3:].isdigit()]
