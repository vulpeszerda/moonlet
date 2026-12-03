"""공통 채팅 기반의 플러그인 등록과 하네스 계약(#571 1단계 — 설계는 docs/chat-core.md).

  - 플러그인 = 세션 소속(scope) 하나. 무엇을 지원하는지(capability)를 여기 한 곳에서 선언한다.
    서버 화면 데이터는 이 선언으로 칸을 채우거나 비우고, 앱은 빈 칸을 그리지 않을 뿐 기능 이름으로 나누지 않는다.
    서버 실행 권한도 같은 선언을 따른다 — 숨기기만으로 막지 않는다.
  - 서버 안 등록형이다. 동적 로딩은 하지 않는다. 플러그인 더하기 = 아래 `PLUGINS`에 한 줄.
  - 2단계부터 그리핀 대화 화면 데이터(cc_view)가 이 선언을 읽는다(cc_view.slots).
  - 3단계에 `tf_module`(tf 모듈 대화)을 등록했다. 소속별 목록·새 대화·하네스는 `tf_chat`이 만든다.
  - `nova`(메뉴별 AI 도우미 노바, LEADER-889)를 등록했다. 팩은 `nova_packs`, 목록·새 대화·하네스는 `nova`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import nova_packs

GRIFFIN = "griffin"  # ccengine store.GRIFFIN과 같은 값 — 소속 줄이 없는 세션
TF_MODULE = "tf_module"  # tf 모듈 대화(3단계에서 등록). target = `<노드 id>:<모듈 주소>`

# 플러그인이 채우거나 비우는 화면 데이터 칸(docs/chat-core.md "capability 계약")
SLOTS = (
    "input.attach", "input.model", "input.branch", "input.plus", "input.stop", "input.queues", "input.bang",
    "session.menu", "session.link", "session.place", "session.chips", "session.band", "session.regen",
    "row.menu", "row.swipe",
    "list.actions", "list.schedules",
)


@dataclass(frozen=True)
class ChatPlugin:
    """place·status_words·row_words는 기능별 화면 몫의 글(docs/chat-core.md "책임 경계") — 앱 바 아래 줄의 맥락 글(session.place 칸이
    없는 소속), 대화 상태 글(엔진 상태 → 글), 목록 줄 아래 줄 앞의 상태 글(목록 표시 → 글). 없으면 그리핀 글 그대로.
    menu: 대화 [⋮] 줄(session.menu 칸) — 없으면 그리핀 세션 메뉴(cc_view.menu_items). glyph: 대화 앱 바 제목 앞 문양 이름(앱이 아는 것만 그린다)."""
    scope: str
    label: str
    capabilities: frozenset[str]
    place: Callable[[dict], str] | None = None
    status_words: Mapping[str, str] = field(default_factory=dict)
    row_words: Mapping[str, str] = field(default_factory=dict)
    menu: Callable[[dict], list[dict]] | None = None
    glyph: str | None = None

    def __post_init__(self):
        unknown = self.capabilities - set(SLOTS)
        if unknown:
            raise ValueError(f"모르는 칸: {sorted(unknown)}")

    def allows(self, slot: str) -> bool:
        return slot in self.capabilities


# 그리핀은 모든 칸을 쓴다. backend마다 값이 없는 칸(OpenRouter 채팅에 브랜치 칩 없음 등)은 cc_view.slots가 한 곳에서 뺀다.
# tf 모듈 대화(3단계, UX-184 시안 5절 표 — 집주인 결정 UP-247 안 A)는 중지·대기열·세션 ⋮(제목·보관)·줄 ⋮·밀어서 보관·보관함만 쓴다.
# 첨부·모델·브랜치 칩·[+]·`!`·맥락 글·칩 줄·tf 띠·다시 답하기·예약은 없다. 앱 바 아래 줄은 플러그인 글(tf_chat.place)이다.
# 대화 링크는 둔다(집주인 지시 LEADER-1230 — 그리핀 대화 화면을 쓰는 모든 대화의 [⋮]에 링크 줄, UX 명세 DV-5907). 노바도 이어받는다.
TF_MODULE_SLOTS = frozenset({"input.stop", "input.queues", "session.menu", "session.link", "row.menu", "row.swipe", "list.actions"})


def module_model(model: str | None) -> str:
    """tf 모듈 대화가 쓰는 모델 글(모듈 agent.toml model — backend가 claude가 아니면 CLI 기본)."""
    return model or "CLI 기본 모델"


def tf_place(s: dict) -> str:
    """tf 모듈 대화의 앱 바 아래 줄 맥락 글: 읽기 전용임을 늘 보이게(옛 화면의 '읽기만 해요' 알약을 옮김, UX-184)."""
    return f"읽기만 해요 · {module_model(s.get('model'))}"


# 노바(메뉴별 AI 도우미, LEADER-889 · UX-232): tf 모듈 대화 칸(중지·대기열·세션 ⋮·줄 ⋮·밀어서 보관·보관함) + 모델 칩·tf 진행 띠(LEADER-934 · UX-251).
# 세션 ⋮는 이전 대화·새 대화(nova_packs.menu), 앱 바 아래 줄은 메뉴 이름, 제목 앞에 노바 문양. 쉬는 상태 글은 비운다(아래 줄이 맥락 글만).
# 첨부·[+]·브랜치 칩·`!`는 그대로 없다.
NOVA = nova_packs.NOVA
NOVA_SLOTS = TF_MODULE_SLOTS | {"input.model", "session.band"}

PLUGINS: dict[str, ChatPlugin] = {p.scope: p for p in (
    ChatPlugin(GRIFFIN, "그리핀", frozenset(SLOTS)),
    ChatPlugin(TF_MODULE, "tf 모듈 대화", TF_MODULE_SLOTS, place=tf_place,
               status_words={"running": "답하는 중", "queued": "기다리는 중", "idle": "답 끝"},
               row_words={"running": "답하는 중", "unread": "안 읽음", "error": "오류"}),
    ChatPlugin(NOVA, "노바", NOVA_SLOTS, place=nova_packs.place,
               status_words={"running": "답하는 중", "queued": "기다리는 중", "idle": ""},
               row_words={"running": "답하는 중", "unread": "안 읽음", "error": "오류"},
               menu=nova_packs.menu, glyph="nova"),
)}


def plugin(scope: str) -> ChatPlugin | None:
    return PLUGINS.get(scope)


def scope_of(s: dict) -> str:
    """세션 요약의 소속. 소속이 없는 세션(지금 있는 세션 모두)은 griffin이다(엔진 표 9와 같은 규칙)."""
    return s.get("scope") or GRIFFIN


@dataclass(frozen=True)
class Harness:
    """세션 하나가 돌 환경. 턴마다 다시 만든다(갱신 정책: 바뀐 설정은 다음 턴부터) — 세션에 남기는 것은 소속·대상뿐.

    permission: "read_only"(보이는 도구·허용 도구 = tools, 묻는 권한은 모두 거절) — 지금 계약은 이것 하나다.
    tools에 tf 창구(mcp__moonlet_tf__*)를 실을 수 있는 것은 엔진이 허락한 노바 대상(admin.cc)뿐이다 — tf 쓰기는 owner_said로 막는다(LEADER-934).
    model은 기본값이다: 대화에서 모델을 고르는 소속(노바)은 엔진이 세션에 고른 모델·노력을 쓴다.
    3단계부터 griffin 밖 소속 세션은 엔진(ccengine)이 돈다: 서버는 [payload]를 메시지마다 싣고, 엔진이 읽기 전용 argv를 고정해 만든다
    (`runner._read_argv` — MCP·스킬·설정·훅 없음, 엔진 창구·TF_* env 없음, 대화는 CLI 세션으로 이어 간다).
    그리핀의 쓰기 하네스(승인 카드·MCP·스킬)는 엔진 `Engine._argv`에 그대로 있다."""

    prompt: str  # CLI 기본 시스템 프롬프트 뒤에 덧붙이는 글
    backend: str  # 한 턴을 도는 CLI(지금 "claude"만)
    model: str | None  # None이면 CLI 기본
    cwd: Path  # 실행 위치
    tools: tuple[str, ...]  # 보이고 허용하는 도구
    permission: str = "read_only"
    mcp: tuple[str, ...] = ()  # 붙일 MCP 설정 파일 — 비면 하나도 안 붙인다(레포 .mcp.json 포함)
    skills: bool = False  # 사용자·프로젝트 설정·스킬·슬래시 명령을 읽나
    env_drop: tuple[str, ...] = ()  # 물려주지 않는 환경 변수 접두어(엔진은 TF_*·MOONLET_CC_*를 늘 뺀다)

    def payload(self) -> dict:
        """엔진 `POST /v1/sessions`·`/messages`의 harness 몸통. 읽기 전용 claude 하네스만 — 엔진도 같은 검사를 한다."""
        if self.backend != "claude" or self.permission != "read_only" or self.mcp or self.skills:
            raise ValueError("지금은 읽기 전용 claude 하네스만 엔진에 싣는다")
        return {"prompt": self.prompt, "model": self.model, "cwd": str(self.cwd), "tools": list(self.tools)}
