"""claude backend: 지금 엔진의 `claude -p` 턴을 감싸기만 한다(AR-34 4.1). `_turn`·`_drive`·`_argv`는 엔진에 그대로 둔다."""

import json
import os
from pathlib import Path


class ClaudeBackend:
    name, label, pick, agent = "claude", "Claude Code", "repo", True
    options = ("model", "effort")
    joiner = "\n\n"

    def message(self, text: str, paths: list[Path]) -> str:
        from ..runner import UPLOAD_NOTE
        if not paths:
            return text
        return "\n\n".join(x for x in (text, "\n".join([UPLOAD_NOTE, *(f"- {p}" for p in paths)])) if x)

    def check(self, engine, fields: dict) -> dict:
        from ..runner import EFFORTS, EngineError
        if fields.get("effort") and fields["effort"] not in EFFORTS:
            raise EngineError("bad_effort", f"effort는 {'·'.join(EFFORTS)} 중 하나예요", 400)
        return fields

    def summary(self, engine, s: dict) -> dict:
        return {}

    async def run_turn(self, engine, sid: int, prompt: str, files: list[Path]) -> None:
        await engine._turn(sid, prompt)

    async def interrupt(self, engine, turn) -> None:
        await engine._kill(turn)

    async def stop_job(self, engine, turn, job_id: str) -> str | None:
        """그 작업만 멈추는 `stop_task` 제어 요청을 stdin에 쓴다(AR-35 4.3). 보낸 request_id, 못 보냈으면 None."""
        proc = turn.proc
        if proc is None or proc.stdin is None or proc.stdin.is_closing():
            return None
        rid = f"moonlet-stop-{os.urandom(4).hex()}"
        line = {"type": "control_request", "request_id": rid, "request": {"subtype": "stop_task", "task_id": job_id}}
        try:
            proc.stdin.write((json.dumps(line) + "\n").encode())
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            return None
        return rid

    async def teardown(self, engine, sid: int) -> None:
        pass
