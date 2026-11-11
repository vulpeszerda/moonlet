"""backend 시임(AR-34 4.1): 한 턴을 누가 도나.

엔진 공용 부분(대기열·Turn 기록·상태·이벤트·푸시)은 엔진이 하고, backend는 "한 턴 돌리기·멈추기·끝낼 때 치우기"만 맡는다.
backend 더하기 = 이 폴더에 파일 하나 + 아래 `BACKENDS`에 한 줄. 화면은 `GET /v1/backends`로 고르기 칸을 그린다.
"""

from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from ..runner import Engine, Turn


class Backend(Protocol):
    name: str  # "claude" | "openrouter" | …
    label: str  # 화면 이름
    pick: str  # 새 세션에서 고르는 것: "repo" | "model"
    agent: bool  # 파일을 고치는 코딩 에이전트인가 — 참이면 동시 실행 자리(sem)를 함께 쓴다
    options: tuple[str, ...]  # PATCH로 바꿀 수 있는 칸
    joiner: str  # 도는 중 쌓인 메시지를 이을 때

    def message(self, text: str, paths: list[Path]) -> str: ...
    def check(self, engine: "Engine", fields: dict) -> dict: ...  # 새 세션·PATCH 값 검사(틀리면 EngineError). 고친 값을 돌려준다
    def summary(self, engine: "Engine", s: dict) -> dict: ...  # 세션 요약에 더할 칸
    async def run_turn(self, engine: "Engine", sid: int, prompt: str, files: list[Path]) -> None: ...
    async def interrupt(self, engine: "Engine", turn: "Turn") -> None: ...
    async def teardown(self, engine: "Engine", sid: int) -> None: ...
    # 있으면 엔진이 켤 때 한 번 부른다: async def boot(self, engine) -> None (bash: 끝난 세션의 셸 치우기)
    # 있으면 고를 수 있는 모델 목록: def model_list(self, engine) -> list[dict] ({id, name, note, efforts, default_effort} — Codex, DV-608).
    #   `GET /v1/backends`의 그 줄 models로 실려 그리핀 모델 칩이 그린다. 없으면(claude) 화면이 가진 목록을 쓴다.
    # 있으면 기본 모델이 풀린 실제 id: def default_model(self, engine) -> str | None — 그 줄 default_model(LEADER-702·708).
    # 있으면 기본 effort가 풀린 실제 단계: def default_effort(self, engine) -> str | None — 그 줄 default_effort(LEADER-705·708).
    #   둘 다 CLI가 알려 준 값만(앱·엔진에 박지 않는다): 지난 기본 턴에서 배운 것(store) 또는 CLI 설정·모델 목록. 모르면 None.
    # 있으면 마지막 답 [다시 받기](LEADER-641·642)가 된다: def regen(self, engine, sid, plan) -> str — 다음 턴을 어디서 이을지 맞추고
    #   새 대화에 붙일 앞 대화 맥락(없으면 "")을 돌려준다. 흐름·화면은 엔진 공용(`Engine.regenerate`, `regen.plan`). 없으면(bash) 아이콘이 없다.
    #   regen_fork = True면 앞 답 uuid에서 갈라 낸다(claude) — uuid 없는 옛 기록은 막는다.
    # 있으면 답 뒤 남은 작업 하나만 멈춘다(AR-35 4.7): async def stop_job(self, engine, turn, job_id) -> str | None
    #   (보낸 제어 요청 id, 못 보냈으면 None). 없으면 엔진이 짧은 작업만 남았을 때 프로세스를 끝낸다.
    #   답 뒤 작업 분류·기한·화면 상태는 엔진 공용(`Turn.jobs`·`_answered`·`_watch_jobs`) — result를 받으면 `engine._answered`.
    # 있으면 대기 말풍선 [지금 보내기]가 된다(LEADER-656·739): 지금 답을 멈추지 않고 도는 턴에 메시지를 넣는다.
    #   def live_input(self, engine, turn, prompt) -> bool — 지금 넣을 수 있나 · async def put_input(self, engine, turn, prompt) -> bool — 넣기.
    #   claude는 stdin, bash는 도는 명령의 입력(tmux). 흐름·화면은 엔진 공용(`Engine.waiting_of`·`send_now`).
    #   없으면(헤드리스 한 번 실행 CLI·OpenRouter 채팅) 답이 끝나면 보내고, 대기 말풍선에 그 까닭(`no_now`)이 보인다.


def no_now(b: Backend) -> str:
    """[지금 보내기]가 없는 backend의 대기 말풍선 설명줄(UX-136). 조사는 `who`(이·을·은)가 있으면 그것."""
    topic = (getattr(b, "who", None) or ("", "", f"{b.label}은"))[2]
    return f"{topic} 답하는 중에 끼워 넣을 수 없어 이 답이 끝나면 보내요"


def _registry() -> dict[str, Backend]:
    from .bash import BashBackend
    from .claude import ClaudeBackend
    from .codex import CodexBackend
    from .grok import GrokBackend
    from .kimi import KimiBackend
    from .opencode import OpenCodeBackend
    from .openrouter import OpenRouterBackend
    return {b.name: b for b in (ClaudeBackend(), GrokBackend(), CodexBackend(), OpenCodeBackend(), KimiBackend(), OpenRouterBackend(),
                                BashBackend())}


BACKENDS: dict[str, Backend] = _registry()


def learned(engine: "Engine", s: dict) -> dict:
    """세션 요약 칸 model_used·effort_used: 마지막 턴이 실제로 쓴 모델(turn_start·model 이벤트)과 노력(effort 이벤트).
    그 뒤 모델·노력을 바꿨으면 None(다음 턴부터라 아직 모름, LEADER-702·705·708)."""
    d = engine.store.last_model(s["id"]) or {}
    e = (engine.store.last_event(s["id"], "effort") or {}).get("data") or {}
    return {"model_used": d.get("model") if d.get("asked", s["model"] or "") == (s["model"] or "") else None,
            "effort_used": e.get("level") if e.get("asked") == (s["effort"] or "")
            and e.get("model", s["model"] or "") == (s["model"] or "") else None}  # 모델마다 기본 노력이 다르다(Codex)


def view(b: Backend, engine: "Engine | None" = None) -> dict:
    out = {"name": b.name, "label": b.label, "pick": b.pick, "agent": b.agent, "options": list(b.options)}
    if engine is not None and hasattr(b, "model_list"):
        out["models"] = b.model_list(engine)
    for k in ("default_model", "default_effort"):  # 화면이 "기본 · Opus 5.5 · 중간"으로 풀어 보인다(LEADER-702·705·708)
        if engine is not None and callable(getattr(b, k, None)):
            out[k] = getattr(b, k)(engine)
    return out
