"""공통 채팅 기반의 플러그인 등록과 하네스 계약(#571 1단계 — 설계는 docs/chat-core.md).

  - 플러그인 = 세션 소속(scope) 하나. 무엇을 지원하는지(capability)를 여기 한 곳에서 선언한다.
    서버 화면 데이터는 이 선언으로 칸을 채우거나 비우고, 앱은 빈 칸을 그리지 않을 뿐 기능 이름으로 나누지 않는다.
    서버 실행 권한도 같은 선언을 따른다 — 숨기기만으로 막지 않는다.
  - 서버 안 등록형이다. 동적 로딩은 하지 않는다. 플러그인 더하기 = 아래 `PLUGINS`에 한 줄.
  - 1단계는 꼴만: `griffin` 하나를 등록하고, 그리핀 화면(cc_view·ui/screens/cc.py)은 아직 이 선언을 읽지 않는다(2단계).
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

GRIFFIN = "griffin"  # ccengine store.GRIFFIN과 같은 값 — 소속 줄이 없는 세션
TF_MODULE = "tf_module"  # tf 모듈 대화(3단계에서 등록). target = `<노드 id>:<모듈 주소>`

# 플러그인이 채우거나 비우는 화면 데이터 칸(docs/chat-core.md "capability 계약")
SLOTS = (
    "input.attach", "input.tools", "input.plus", "input.stop", "input.queues", "input.bang",
    "session.menu", "session.chips", "session.band",
    "row.menu", "row.swipe",
    "list.actions",
)


@dataclass(frozen=True)
class ChatPlugin:
    scope: str
    label: str
    capabilities: frozenset[str]

    def __post_init__(self):
        unknown = self.capabilities - set(SLOTS)
        if unknown:
            raise ValueError(f"모르는 칸: {sorted(unknown)}")

    def allows(self, slot: str) -> bool:
        return slot in self.capabilities


# 그리핀은 모든 칸을 쓴다. backend마다 다른 것(OpenRouter 채팅에 브랜치 칩 없음 등)은 아직 cc_view가 나눈다(2단계에서 옮김).
PLUGINS: dict[str, ChatPlugin] = {p.scope: p for p in (
    ChatPlugin(GRIFFIN, "그리핀", frozenset(SLOTS)),
)}


def plugin(scope: str) -> ChatPlugin | None:
    return PLUGINS.get(scope)


@dataclass(frozen=True)
class Harness:
    """세션 하나가 돌 환경. 턴마다 다시 만든다(갱신 정책: 바뀐 설정은 다음 턴부터) — 세션에 남기는 것은 소속·대상뿐.

    permission: "read_only"(보이는 도구·허용 도구 = tools, 묻는 권한은 모두 거절) — 지금 계약은 이것 하나다.
    그리핀의 쓰기 하네스(승인 카드·MCP·스킬)는 아직 엔진 `Engine._argv`에 있다(2단계에서 이 꼴로)."""

    prompt: str  # CLI 기본 시스템 프롬프트 뒤에 덧붙이는 글
    backend: str  # 한 턴을 도는 CLI(지금 "claude"만)
    model: str | None  # None이면 CLI 기본
    cwd: Path  # 실행 위치
    tools: tuple[str, ...]  # 보이고 허용하는 도구
    permission: str = "read_only"
    mcp: tuple[str, ...] = ()  # 붙일 MCP 설정 파일 — 비면 하나도 안 붙인다(레포 .mcp.json 포함)
    skills: bool = False  # 사용자·프로젝트 설정·스킬·슬래시 명령을 읽나
    persist: bool = False  # CLI가 대화 기록을 남기나(남기지 않으면 지난 대화는 서버가 글로 붙인다)
    env_drop: tuple[str, ...] = ()  # 물려주지 않는 환경 변수 접두어

    def claude_argv(self, claude_bin: str) -> list[str]:
        """한 번 묻고 JSON 답을 받는 claude argv(프롬프트는 stdin)."""
        if self.backend != "claude" or self.permission != "read_only" or self.mcp or self.skills or self.persist:
            raise ValueError("지금은 읽기 전용 claude 하네스만 argv로 만든다")
        argv = [
            claude_bin, "-p", "--output-format", "json",
            "--restricted", "--tools", ",".join(self.tools), "--allowedTools", *self.tools,
            "--permission-mode", "dontAsk", "--setting-sources", "", "--strict-mcp-config",
            "--no-session-persistence", "--disable-slash-commands",
            "--append-system-prompt", self.prompt,
        ]
        if self.model:
            argv += ["--model", self.model]
        return argv

    def env(self, base: Mapping[str, str] | None = None) -> dict[str, str]:
        base = os.environ if base is None else base
        return {k: v for k, v in base.items() if not k.startswith(self.env_drop)}
