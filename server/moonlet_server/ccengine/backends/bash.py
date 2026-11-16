"""bash backend: 레포 폴더에서 띄운 tmux 지속 셸에 명령을 넣고 화면을 떠서 흘려 준다(이크란 `core/bash_runner.py`, AR-34 4.5).

- 한 턴 = 명령 하나. 도는 중 온 메시지는 줄바꿈으로 이어 다음 명령이 된다. 셸은 턴을 가로질러 산다(`cd`·변수가 남는다).
- 출력은 0.15초마다 `capture-pane` 화면을 떠서 이 명령의 시작·끝 표지 사이만 잘라 낸다. 바뀌면 지금 턴 카드를 통째로 바꾼다.
  끝나면 코드 블록 `text` 이벤트 하나(마지막 16,000자). 출력이 없으면 `(exit N)`.
- 끝남은 닫힌 끝 표지 `@@E_<tok>@@<종료 코드>@@`가 보일 때만 — 시작 표지가 화면 밖으로 밀려나도 놓치지 않는다.
- 중지 = Ctrl-C만(셸은 산다). 끝내기 = `kill-session`. 셸이 죽으면(`exit` 등) 2초 안팎에 오류로 끝내고 다음 명령 때 새로 띄운다.
  Ctrl-C 뒤 5초 안에 프롬프트로 안 돌아오면(`vim`·`less`처럼 Ctrl-C를 받는 프로그램) 그 셸을 닫는다 — 다음 명령이 그 프로그램 안으로
  들어가지 않고 새 셸에서 돈다(cd·변수는 처음으로, LEADER-739).
- 대기 말풍선 [지금 보내기] = 도는 명령의 입력에 한 줄씩 넣는다(`read`·`y/n` 물음 등에 답하기, LEADER-739). 입력을 읽지 않는 명령이면
  터미널에서 미리 친 것처럼 그 명령이 끝난 뒤 셸이 명령으로 돌린다(그 출력은 대화에 남지 않는다).
- 30초 안에 끝난 명령은 `turn_end`에 `notify: false` — 서버가 푸시하지 않는다(명령마다 알림이 가면 시끄럽다).
- 샌드박스는 걸지 않는다(UP-194 B — ssh로 맥에 들어간 것과 같다). 동시 실행 자리(sem)도 쓰지 않는다.
"""

import asyncio
import contextlib
import os
import re
import time
from pathlib import Path

from .tmux import TmuxShells

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
OUTPUT_MAX = 16000
QUIET = 30.0  # 이보다 빨리 끝난 명령은 푸시하지 않는다
CUT = "(앞부분 생략)\n"
STOP_GRACE = 5.0  # Ctrl-C 뒤 프롬프트로 돌아오길 기다리는 시간(안 돌아오면 그냥 끝낸다)
DEAD = "bash 셸이 끝났어요(exit 등). 다음 명령 때 새 셸을 띄워요"
STUCK = "Ctrl-C에도 명령이 끝나지 않아 셸을 닫았어요. 다음 명령은 새 셸에서 돌아요(cd·변수는 처음으로)"


def plain(s: str) -> str:
    return _ANSI.sub("", s)


def clip(out: str) -> str:
    return out if len(out) <= OUTPUT_MAX else CUT + out[-OUTPUT_MAX:]


def block(out: str) -> str:
    """코드 블록으로 감싼다. 출력에 ```가 있으면 더 긴 울타리를 쓴다."""
    fence = "```"
    while fence in out:
        fence += "`"
    return f"{fence}\n{out}\n{fence}"


def region(raw: str, tok: str) -> tuple[str, bool]:
    """(이 명령의 출력, 시작 표지가 보였나). 시작 표지 뒤(밀려났으면 화면 맨 위)부터 끝 표지 앞까지."""
    body = raw
    start, end = f"@@S_{tok}@@", f"@@E_{tok}@@"
    seen = start in body
    if seen:
        body = body.split(start, 1)[1]
    if end in body:
        body = body.split(end, 1)[0]
    return body.strip("\n"), seen


class BashBackend:
    name, label, pick, agent = "bash", "bash", "repo", False
    options = ()
    joiner = "\n"
    poll = 0.15

    def shells(self, engine) -> TmuxShells:
        from ..runner import build_env
        return TmuxShells(engine.cfg.tmux_bin, engine.cfg.tmux_socket, build_env(dict(os.environ), {}))

    def message(self, text: str, paths: list[Path]) -> str:
        from ..runner import EngineError
        if paths:
            raise EngineError("bad_file", "bash 세션은 파일을 받지 않아요", 400)
        return text

    def check(self, engine, fields: dict) -> dict:
        from ..runner import EngineError
        if fields.get("model"):
            raise EngineError("bad_option", "bash 세션은 model을 받지 않아요", 400)
        return fields

    def summary(self, engine, s: dict, f: dict) -> dict:
        return {}

    async def boot(self, engine) -> None:
        """엔진이 켤 때: 끝난(closed)·없는 세션의 셸을 치운다. 도는 세션의 셸은 그대로(엔진 재시작을 넘어 산다)."""
        sh = self.shells(engine)
        with contextlib.suppress(OSError):  # tmux가 없는 맥이면 치울 셸도 없다
            for sid in await sh.sessions():
                s = engine.store.session(sid)
                if s is None or s["status"] == "closed":
                    await sh.kill(sid)

    async def interrupt(self, engine, turn) -> None:
        await self.shells(engine).interrupt(turn.session_id)

    def live_input(self, engine, turn, prompt: str) -> bool:
        """[지금 보내기]: 명령을 셸에 넣은 뒤(끝 표지 토큰이 있음)."""
        return turn.shell_tok is not None

    async def put_input(self, engine, turn, prompt: str) -> bool:
        try:
            await self.shells(engine).send_input(turn.session_id, prompt)
        except OSError:
            return False
        return True

    async def teardown(self, engine, sid: int) -> None:
        with contextlib.suppress(OSError):
            await self.shells(engine).kill(sid)

    async def run_turn(self, engine, sid: int, prompt: str, files: list[Path]) -> None:
        from ..runner import Turn, _elapsed
        s = engine._session(sid)
        repo = engine.store.repo(s["repo_id"]) or {}
        turn = Turn(engine.store.add_turn(sid), sid, tool="bash")
        engine.turns[sid] = turn
        engine._state(sid, "running", turn.id)
        sh = self.shells(engine)
        try:
            await sh.ensure(sid, repo.get("path") or str(Path.home()))
            tok = turn.shell_tok = await sh.send_command(sid, prompt)
            rc, out, timed_out = await self._watch(engine, sh, turn, tok)
            turn.shell_tok = None
            engine.store.update_session(sid, recover_pending=0)
            if out or rc is not None:
                engine.emit(sid, turn.id, "text", {"text": block(clip(out)) if out else f"(exit {rc})"})
            if turn.abandoned:
                if not engine.closing:
                    if rc is None and await sh.has(sid):  # Ctrl-C에도 프롬프트로 안 돌아옴 — 다음 명령이 그 안으로 가지 않게
                        await sh.kill(sid)
                        engine.emit(sid, turn.id, "notice", {"text": STUCK})
                    engine.store.end_turn(turn.id, "stopped", abandoned=True)
                return
            took = time.time() - turn.started
            end = {"duration_ms": int(took * 1000), "notify": took >= QUIET, "exit_code": rc}
            if timed_out:
                end |= {"status": "error", "error": f"명령이 {_elapsed(engine.cfg.turn_timeout)}를 넘어 Ctrl-C로 멈췄어요"}
            elif rc is None:
                end |= {"status": "error", "error": DEAD}
            elif rc:
                end |= {"status": "error", "error": f"명령이 코드 {rc}로 끝났어요"}
            else:
                end |= {"status": "ok", "result": clip(out) or "(exit 0)"}
            engine._end(turn, end)
        finally:
            engine.turns.pop(sid, None)
            if not engine.closing:
                engine._live(sid, force=True)

    async def _watch(self, engine, sh: TmuxShells, turn, tok: str) -> tuple[int | None, str, bool]:
        """(종료 코드 — 셸이 죽었거나 Ctrl-C 뒤 안 돌아오면 None, 마지막 출력, 시간 초과였나)."""
        sid = turn.session_id
        done = re.compile(re.escape(f"@@E_{tok}@@") + r"(\d+)@@")
        last, alive, give_up, timed_out, started = "", 0.0, None, False, False
        deadline = turn.started + engine.cfg.turn_timeout
        while True:
            raw = plain(await sh.capture(sid))
            m = done.search(raw)
            out, seen = region(raw, tok)
            if not seen:
                # 시작 표지 전 화면은 지난 명령의 것이라 보이지 않는다. 보였다가 사라졌으면(또는 못 보고 끝났으면) 앞이 밀려난 것
                out = CUT + out if (started or m) and out else ""
            started = started or seen
            if out != last:
                last = out
                if out and not turn.abandoned:  # 빈 화면은 알리지 않는다
                    turn.text = block(clip(out))
                    engine._live(sid)
            if m is not None:
                return int(m.group(1)), last, timed_out
            await asyncio.sleep(self.poll)
            now = time.time()
            if now >= deadline and not timed_out:
                timed_out = True
                await sh.interrupt(sid)
            if (turn.abandoned or timed_out) and give_up is None:
                give_up = now + STOP_GRACE
            if give_up is not None and now >= give_up:
                return None, last, timed_out
            alive += self.poll
            if alive >= 2.0:
                alive = 0.0
                if not await sh.has(sid):
                    return None, last, False
