"""공통 채팅 기반의 플러그인 등록·하네스 계약(#571 1단계, docs/chat-core.md)."""

from pathlib import Path

import pytest

from moonlet_server import chat_plugins as cp
from moonlet_server.ccengine import store
from moonlet_server.tf import TfError
from moonlet_server.tf_module import CHAT_NOTE, Doc, ModuleInfo, module_harness


def test_plugins_griffin_declares_every_slot_and_tf_module_only_its_own():
    """griffin은 그리핀 화면이 그리는 칸을 모두 쓴다(cc_view가 이 선언을 읽는다 — test_chat_slots).
    tf_module(3단계)은 UX-184 5절 표의 '있다' 칸만: 중지·대기열·세션 ⋮·줄 ⋮·밀어서 보관·보관함."""
    assert list(cp.PLUGINS) == ["griffin", "tf_module", "nova"]
    # 노바(LEADER-889, UX-232): tf 모듈 대화 칸 + 모델 칩·tf 진행 띠(LEADER-934, UX-251). 첨부·[+]·브랜치·`!`는 없다
    assert cp.plugin("nova").capabilities == cp.TF_MODULE_SLOTS | {"input.model", "session.band"}
    assert {"input.attach", "input.plus", "input.branch", "input.bang"}.isdisjoint(cp.plugin("nova").capabilities)
    g = cp.plugin("griffin")
    assert g.capabilities == frozenset(cp.SLOTS) and all(g.allows(s) for s in cp.SLOTS)
    assert cp.GRIFFIN == store.GRIFFIN  # 엔진의 "소속 줄이 없는 세션"과 같은 이름
    t = cp.plugin("tf_module")
    # 대화 링크(session.link)도 — 그리핀 대화 화면을 쓰는 모든 대화의 [⋮]에 링크 줄(LEADER-1230, DV-5907)
    assert t.capabilities == {"input.stop", "input.queues", "session.menu", "session.link", "row.menu", "row.swipe", "list.actions"}
    assert t.place({"model": "opus"}) == "읽기만 해요 · opus" and t.place({"model": None}) == "읽기만 해요 · CLI 기본 모델"
    with pytest.raises(ValueError):
        cp.ChatPlugin("x", "x", frozenset({"input.attach", "input.camera"}))  # 모르는 칸은 선언하지 못한다


def info(home: Path | None, model: str | None = "opus", backend: str = "claude") -> ModuleInfo:
    return ModuleInfo(home, {}, {"model": model, "backend": backend}, [Doc("playbook", "플레이북", "", "운영 반장이다")], [],
                      prompt="엔진이 준 시스템 프롬프트 전문")


def test_module_harness_reuses_tf_prompt_model_home_and_is_read_only(tmp_path):
    h = module_harness(info(tmp_path))
    # tf가 실행 때 쓰는 것을 그대로(엔진 module show) — Moonlet이 프롬프트를 따로 짜지 않는다
    assert h.prompt == "엔진이 준 시스템 프롬프트 전문" + CHAT_NOTE and h.model == "opus" and h.cwd == tmp_path
    # 읽기 전용: 읽기 도구 셋 · MCP·스킬 없음 · TF_* 환경을 물려주지 않음(엔진이 argv·env를 이 꼴로 고정한다 — test_ccengine_scope)
    assert (h.permission, h.tools, h.mcp, h.skills, h.env_drop) == ("read_only", ("Read", "Glob", "Grep"), (), False, ("TF_",))
    assert h.payload() == {"prompt": h.prompt, "model": "opus", "cwd": str(tmp_path), "tools": ["Read", "Glob", "Grep"]}
    # 다른 backend 모듈도 대화는 claude, 모델은 CLI 기본(실행 때 규칙과 같다)
    assert module_harness(info(tmp_path, backend="codex")).payload()["model"] is None
    with pytest.raises(TfError):
        module_harness(info(None))


def test_harness_payload_only_for_read_only():
    """그리핀 쓰기 하네스는 엔진 _argv에 있다 — 읽기 전용이 아닌 꼴을 엔진에 실어 권한을 넓히지 못한다."""
    base = dict(prompt="p", backend="claude", model=None, cwd=Path("/"), tools=("Read",))
    for extra in ({"permission": "ask"}, {"mcp": ("/m.json",)}, {"skills": True}, {"backend": "codex"}):
        with pytest.raises(ValueError):
            cp.Harness(**{**base, **extra}).payload()
