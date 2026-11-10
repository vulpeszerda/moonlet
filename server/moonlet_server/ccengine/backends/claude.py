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
        """model_used: 마지막 턴이 실제로 쓴 모델(init 줄) — 그 뒤 모델을 바꿨으면 None(다음 턴부터라 아직 모름, LEADER-702).
        effort_used: 마지막으로 배운 실제 effort 단계(훅) — 그 뒤 effort를 바꿨으면 None(LEADER-705)."""
        d = (engine.store.last_event(s["id"], "turn_start") or {}).get("data") or {}
        e = (engine.store.last_event(s["id"], "effort") or {}).get("data") or {}
        return {"model_used": d.get("model") if d.get("asked", s["model"] or "") == (s["model"] or "") else None,
                "effort_used": e.get("level") if e.get("asked") == (s["effort"] or "") else None}

    def default_model(self, engine) -> str | None:
        """기본(--model 없음)이 풀린 실제 모델 — claude가 정하니 마지막 기본 턴의 init 줄에서 배운다(LEADER-702)."""
        return engine.store.default_model(self.name)

    def default_effort(self, engine) -> str | None:
        """기본(--effort 없음)이 풀린 실제 단계 — init 줄에는 없어(`per_turn_effort_active`는 캐시 방식 표시일 뿐) 훅 입력에서 배운다(LEADER-705)."""
        return engine.store.default_effort(self.name)

    regen_fork = True  # [다시 받기]는 앞 답 uuid에서 갈라 낸다 — 그 uuid가 없는 옛 기록이면 막는다

    def regen(self, engine, sid: int, p: dict) -> str:
        """[다시 받기](LEADER-641): 다음 턴이 앞 답에서 갈라 낸 대화로 돈다(`--resume-session-at` + `--fork-session`). 첫 턴이면 새 대화로."""
        if p["at"]:
            engine.forks[sid] = (p["session"], p["at"])
        else:  # 앞 대화는 그대로 남는다
            engine.store.update_session(sid, claude_name=f"moonlet-{sid}-r{p['after']}", started=0, claude_session_id=None)
        return ""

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
