"""공통 채팅 기반의 플러그인 등록·하네스 계약(#571 1단계, docs/chat-core.md)."""

from pathlib import Path

import pytest

from moonlet_server import chat_plugins as cp
from moonlet_server.ccengine import store
from moonlet_server.tf import TfError
from moonlet_server.tf_module import CHAT_NOTE, Doc, ModuleInfo, module_harness


def test_griffin_is_the_only_plugin_and_declares_every_slot():
    """등록한 플러그인은 griffin 하나 — 그리핀 화면이 지금 그리는 칸을 모두 쓴다(cc_view가 이 선언을 읽는다 — test_chat_slots)."""
    assert list(cp.PLUGINS) == ["griffin"]
    g = cp.plugin("griffin")
    assert g.capabilities == frozenset(cp.SLOTS) and all(g.allows(s) for s in cp.SLOTS)
    assert cp.GRIFFIN == store.GRIFFIN  # 엔진의 "소속 줄이 없는 세션"과 같은 이름
    assert cp.plugin("tf_module") is None  # 3단계에서 등록
    with pytest.raises(ValueError):
        cp.ChatPlugin("x", "x", frozenset({"input.attach", "input.camera"}))  # 모르는 칸은 선언하지 못한다


def info(home: Path | None, model: str | None = "opus", backend: str = "claude") -> ModuleInfo:
    return ModuleInfo(home, {}, {"model": model, "backend": backend}, [Doc("playbook", "플레이북", "", "운영 반장이다")], [],
                      prompt="엔진이 준 시스템 프롬프트 전문")


def test_module_harness_reuses_tf_prompt_model_home_and_is_read_only(tmp_path):
    h = module_harness(info(tmp_path))
    # tf가 실행 때 쓰는 것을 그대로(엔진 module show) — Moonlet이 프롬프트를 따로 짜지 않는다
    assert h.prompt == "엔진이 준 시스템 프롬프트 전문" + CHAT_NOTE and h.model == "opus" and h.cwd == tmp_path
    # 읽기 전용: 읽기 도구 셋 · MCP·스킬·CLI 대화 기록 없음 · TF_* 환경을 물려주지 않음
    assert (h.permission, h.tools, h.mcp, h.skills, h.persist) == ("read_only", ("Read", "Glob", "Grep"), (), False, False)
    assert h.env({"TF_TICKET": "DV-1", "TF_HOME": "/x", "PATH": "/bin"}) == {"PATH": "/bin"}
    argv = h.claude_argv("claude")
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep" and argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert {"--restricted", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"} <= set(argv)
    assert argv[argv.index("--model") + 1] == "opus"
    # 다른 backend 모듈도 대화는 claude, 모델은 CLI 기본(실행 때 규칙과 같다)
    assert "--model" not in module_harness(info(tmp_path, backend="codex")).claude_argv("claude")
    with pytest.raises(TfError):
        module_harness(info(None))


def test_harness_argv_only_for_read_only():
    """쓰기 하네스는 아직 엔진 _argv에 있다 — 읽기 전용이 아닌 꼴로 argv를 만들어 권한을 넓히지 못한다."""
    base = dict(prompt="p", backend="claude", model=None, cwd=Path("/"), tools=("Read",))
    for extra in ({"permission": "ask"}, {"mcp": ("/m.json",)}, {"skills": True}, {"persist": True}, {"backend": "codex"}):
        with pytest.raises(ValueError):
            cp.Harness(**{**base, **extra}).claude_argv("claude")
