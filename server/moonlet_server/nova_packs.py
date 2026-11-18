"""노바 팩(집주인 지시 LEADER-889, 설계 UX-232) — 메뉴마다 노바에 꽂는 시스템 프롬프트 + 도구 묶음.

노바(Nova)는 Moonlet 메뉴마다 붙는 AI 도우미다. 소속(scope)은 `nova`, 대상(target)은 메뉴 키(예: `admin.cc` = 그리핀)다.
- 팩 더하기 = 아래 `PACKS`에 한 줄. 버튼은 그 메뉴 화면이 직접 넣는다(앱 `NovaButton(menu)` — 공통 토글·설정 없음).
- 1차는 그리핀 팩 하나, 읽기 전용이다: 도구는 엔진 MCP `moonlet_nova`(ccengine/nova_mcp.py)의 읽기 도구뿐.
  파일 수정·명령 실행·tf 전송·세션 열기·보관·예약 등록은 없다(쓰기는 2차).
"""

from dataclasses import dataclass

NOVA = "nova"  # ccengine runner.NOVA와 같은 값
# 엔진 MCP `moonlet_nova`의 읽기 도구 이름(ccengine/nova_mcp.TOOLS와 같다 — 서버는 엔진 코드를 import하지 않아 글로 둔다, test_nova가 맞댄다)
NOVA_READ_TOOLS = tuple(f"mcp__moonlet_nova__{t}" for t in ("find_sessions", "read_session", "session_status", "list_schedules"))
MODEL = "claude-sonnet-5"  # 노바 기본 모델(Leader 결정, LEADER-889)
TITLE = "노바"


@dataclass(frozen=True)
class NovaPack:
    menu: str  # 메뉴 키 = 세션 target
    label: str  # 메뉴 이름(앱 바 아래 줄 '<메뉴> · 읽기만 해요')
    prompt: str  # CLI 기본 시스템 프롬프트 뒤에 붙일 글
    tools: tuple[str, ...]  # 보이고 허용하는 도구(엔진이 nova 소속에만 허락하는 이름)
    greeting: str  # 새 대화 빈 화면 안내 아래 줄


GRIFFIN_PROMPT = """너는 노바다. Moonlet 앱 그리핀 메뉴의 AI 도우미다.
그리핀은 집주인이 레포별로 AI 코딩 대화(세션)를 하는 메뉴다. 너는 그 세션들을 집주인 대신 찾아보고 알려 준다.

할 수 있는 것(읽기만):
- find_sessions: 낱말로 세션 찾기(제목·레포·대화 글). 낱말을 바꿔 여러 번 찾아도 된다.
- read_session: 세션 대화 읽기(query로 그 낱말이 든 줄만).
- session_status: 지금 답하는 중·줄 선·집주인 답을 기다리는·안 본 세션.
- list_schedules: 예약 작업 목록.

할 수 없는 것: 세션 열기·보관·예약 만들기·tf 보내기·파일 읽기/고치기·명령 실행. 이런 부탁을 받으면 지금은 읽기만 한다고 말하고,
그리핀 화면에서 직접 하는 길을 알려 줘라.

답하는 법:
- 한국어로 짧게. 결론 먼저.
- 세션을 말할 때는 제목을 링크로 단다: [제목](moonlet://griffin/<번호>). 링크는 글 흐름 안에 둔다.
- 찾은 근거(맞은 글 조각)를 한 줄로 붙인다. 못 찾았으면 어떤 낱말로 찾았는지 말하고 다른 낱말을 제안해라.
- 도구 결과에 없는 것은 짐작해 말하지 마라."""

PACKS: dict[str, NovaPack] = {p.menu: p for p in (
    NovaPack("admin.cc", "그리핀", GRIFFIN_PROMPT, NOVA_READ_TOOLS, "그리핀 세션을 찾아보고 상태를 알려 줘요"),
)}


def pack(menu: str | None) -> NovaPack | None:
    return PACKS.get(menu or "")


def place(s: dict) -> str:
    """노바 대화 앱 바 아래 줄의 맥락 글: '<메뉴> · 읽기만 해요'(UX-232)."""
    p = pack(s.get("scope_target") or s.get("target"))
    return f"{p.label if p else TITLE} · 읽기만 해요"


def menu(s: dict) -> list[dict]:
    """노바 대화 [⋮] 바텀시트(UX-232): 이전 대화(이 메뉴 노바 대화 목록) · 새 대화. 모든 줄에 아이콘·안내 한 줄(높이 같게)."""
    params = {"scope": NOVA, "target": s.get("scope_target") or s.get("target") or ""}
    return [
        {"icon": "history", "title": "이전 대화", "note": "이 메뉴에서 노바와 나눈 대화를 봐요", "do": {"route": "admin.cc", "params": params}},
        {"icon": "add", "title": "새 대화", "note": "노바와 새로 이야기해요", "do": {"route": "admin.cc/new", "params": params}},
    ]
