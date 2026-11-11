"""에이전트 세션의 `!` 명령(LEADER-740): `! ls`처럼 `!`로 시작하는 메시지는 에이전트에게 보내지 않고 엔진이 셸로 바로 돌린다.

Claude Code CLI의 `!` 모드와 같게 맞춘다:
- 그 세션의 작업 폴더(worktree가 있으면 그것, 레포 없는 세션은 홈)에서 집주인의 로그인 셸(`$SHELL -lc`)로 돈다.
  집주인이 직접 친 명령이라 bash 세션처럼 샌드박스는 걸지 않는다(UP-194 B). 동시 실행 자리(sem)도 쓰지 않는다.
- 결과는 `shell` 이벤트 하나(명령·출력·종료 코드·걸린 시간·끝난 까닭). 에이전트 턴은 시작하지 않는다.
- 다음 에이전트 턴 앞에 `<bash-input>`·`<bash-stdout>`·`<bash-stderr>` 꼴로 붙여 넘긴다(Claude Code가 대화에 남기는 꼴).
- 시간 제한 `shell_timeout`(기본 10분)을 넘거나 [중지]·Esc면 프로세스 그룹을 끝낸다.
- 에이전트마다 CLI의 `!` 지원이 달라(claude만 대화형 모드에 있음, `-p`·다른 CLI·OpenRouter에는 없음) CLI에 넘기지 않고 엔진이 돌린다.
bash 세션은 이 길을 타지 않는다 — 메시지 자체가 명령이다.
"""

import asyncio
import codecs
import os
import time
from pathlib import Path

from .backends.bash import CUT, OUTPUT_MAX, block, plain

LIVE_STATUS = "셸 명령 실행 중"
NOTE = ("(Moonlet 안내) 집주인이 이 대화에서 `!`로 셸 명령을 직접 돌렸다(Claude Code의 `!` 모드와 같다). "
        "아래는 그 명령과 결과다. 따로 묻지 않으면 결과를 참고만 해라.")


class Command(str):
    """대기열(pending·waiting)에 든 `!` 명령 — 보통 메시지(str)와 갈라 본다. 값은 `!` 뒤 명령 글."""


def command_of(backend: str, text: str, paths: list) -> Command | None:
    """이 메시지가 `!` 명령이면 그 명령. bash 세션·`!` 하나뿐·파일을 붙인 메시지는 아니다(에이전트에게 그대로 간다)."""
    t = text.strip()
    if backend == "bash" or paths or not t.startswith("!"):
        return None
    cmd = t[1:].strip()
    return Command(cmd) if cmd else None


class Tail:
    """끝에서 OUTPUT_MAX자만 쥔다 — 출력이 아무리 길어도 메모리는 그만큼."""

    def __init__(self):
        self.text, self.cut = "", False

    def add(self, s: str) -> None:
        self.text += s
        if len(self.text) > 2 * OUTPUT_MAX:
            self.text, self.cut = self.text[-OUTPUT_MAX:], True

    def value(self) -> str:
        out = self.text.strip("\n")
        if len(out) > OUTPUT_MAX:
            out, self.cut = out[-OUTPUT_MAX:], True
        return CUT + out if self.cut and out else out


def note(d: dict) -> str:
    """다음 턴 앞에 붙일 글(shell 이벤트 data → Claude Code가 남기는 꼴)."""
    parts = [f"<bash-input>{d['command']}</bash-input>",
             f"<bash-stdout>{d.get('stdout') or ''}</bash-stdout><bash-stderr>{d.get('stderr') or ''}</bash-stderr>"]
    if d.get("status") == "timeout":
        parts.append(f"(시간 제한 {d.get('limit_s', 0) // 60}분에 걸려 멈춤)")
    elif d.get("status") == "stopped":
        parts.append("(집주인이 중지함)")
    else:
        parts.append(f"(종료 코드 {d.get('exit_code')})")
    return "\n".join(parts)


async def run(engine, turn, cmd: str, cwd: str, limit: float) -> dict:
    """명령 하나를 돌려 shell 이벤트 data를 돌려준다. 도는 동안 turn.text(코드 블록)를 바꿔 지금 턴 카드로 흘린다.
    turn.abandoned(중지)면 그 자리에서 끝낸다 — 프로세스는 Engine.stop이 끝낸다."""
    from .runner import build_env
    shell = os.environ.get("SHELL") or "/bin/zsh"
    merged, outs = Tail(), {"stdout": Tail(), "stderr": Tail()}
    status, rc = "done", None
    try:
        proc = await asyncio.create_subprocess_exec(
            shell, "-lc", cmd, cwd=cwd if Path(cwd).is_dir() else str(Path.home()),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=build_env(dict(os.environ), {}), start_new_session=True)
    except OSError as e:
        merged.add(f"셸을 띄우지 못했어요: {e}")
        outs["stderr"].add(str(e))
        rc = 127
    else:
        turn.proc = proc

        async def read(stream, name: str) -> None:
            dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
            while chunk := await stream.read(4096):
                s = plain(dec.decode(chunk))
                merged.add(s)
                outs[name].add(s)
                if not turn.abandoned and (shown := merged.value()):
                    turn.text = block(shown)
                    engine._live(turn.session_id)

        readers = [asyncio.create_task(read(proc.stdout, "stdout")), asyncio.create_task(read(proc.stderr, "stderr"))]
        try:
            rc = await asyncio.wait_for(proc.wait(), limit)
        except TimeoutError:
            status = "timeout"
            await engine._kill(turn)
        # 셸이 끝나도 백그라운드로 띄운 자식이 출력 관을 쥐고 있을 수 있다 — 조금만 더 읽고 놓는다
        await asyncio.wait(readers, timeout=1)
        for r in readers:
            r.cancel()
    if turn.abandoned and status == "done":
        status = "stopped"
    out = merged.value()
    return {"command": cmd, "output": block(out) if out else "", "exit_code": rc if status == "done" else None,
            "duration_ms": int((time.time() - turn.started) * 1000), "status": status, "limit_s": int(limit),
            "stdout": outs["stdout"].value(), "stderr": outs["stderr"].value()}
