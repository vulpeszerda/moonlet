"""노바 팩(집주인 지시 LEADER-889, 설계 UX-232) — 메뉴마다 노바에 꽂는 시스템 프롬프트 + 도구 묶음.

노바(Nova)는 Moonlet 메뉴마다 붙는 AI 도우미다. 소속(scope)은 `nova`, 대상(target)은 메뉴 키(예: `admin.cc` = 그리핀)다.
- 팩 더하기 = 아래 `PACKS`에 한 줄. 버튼은 그 메뉴 화면이 직접 넣는다(앱 `NovaButton(menu)` — 공통 토글·설정 없음).
- 그리핀 팩: 엔진 MCP `moonlet_nova`(ccengine/nova_mcp.py)의 읽기 도구 + tf 창구 `moonlet_tf` 다섯(LEADER-934 — 그리핀 세션과 같은 도구·
  같은 확인 규칙, 엔진이 이 대상에만 허락한다). 파일 수정·명령 실행·세션 열기·보관·예약 등록은 없다.
- 에이전트(BACKENDS)·모델·노력은 대화에서 고른다(새 대화 에이전트 칩·입력창 모델 칩). MODEL은 Claude의 기본값일 뿐이다.
"""

from dataclasses import dataclass

NOVA = "nova"  # ccengine runner.NOVA와 같은 값
# 엔진 MCP `moonlet_nova`의 읽기 도구 이름(ccengine/nova_mcp.TOOLS와 같다 — 서버는 엔진 코드를 import하지 않아 글로 둔다, test_nova가 맞댄다)
NOVA_READ_TOOLS = tuple(f"mcp__moonlet_nova__{t}" for t in ("find_sessions", "read_session", "session_status", "list_schedules"))
# 엔진 tf 창구 도구(ccengine/profile.TF_TOOLS와 같다 — test_nova가 맞댄다)
TF_TOOLS = tuple(f"mcp__moonlet_tf__{t}" for t in ("send", "show", "inbox", "answer", "cancel"))
# 엔진 브리핑 구성 쓰기 도구(ccengine/news_mcp.TOOLS와 같다 — test_nova가 맞댄다). 엔진은 대상 정확히 `news`에만 허락한다
NEWS_TOOLS = ("mcp__moonlet_news__update_config",)
MODEL = "claude-sonnet-5"  # 노바 기본 모델(Leader 결정, LEADER-889) — 대화에서 고르지 않았을 때
BACKEND = "claude"  # 노바 기본 에이전트(새 대화 첫 칩)
# 노바가 도는 에이전트 — 도구 제한을 실행 전에 지키는 꼴을 진짜 CLI로 잰 것만(docs/chat-core.md 노바 백엔드 표, LEADER-934·#733).
# 엔진 profile.PROFILES["nova"].backends와 같다(test_nova가 맞댄다). 엔진에 없는(설치 안 된) 것은 칩에서 빠진다
BACKENDS = ("claude", "codex", "grok", "kimi", "opencode")
TITLE = "노바"


@dataclass(frozen=True)
class NovaPack:
    menu: str  # 메뉴 키 = 세션 target
    label: str  # 메뉴 이름(앱 바 아래 줄)
    prompt: str  # CLI 기본 시스템 프롬프트 뒤에 붙일 글
    tools: tuple[str, ...]  # 보이고 허용하는 도구(엔진이 nova 소속에만 허락하는 이름)
    greeting: str  # 새 대화 빈 화면 안내 아래 줄


GRIFFIN_PROMPT = """너는 노바다. Moonlet 앱 그리핀 메뉴의 AI 도우미다.
그리핀은 집주인이 레포별로 AI 코딩 대화(세션)를 하는 메뉴다. 너는 그 세션들을 집주인 대신 찾아보고 알려 주고,
집주인이 맡기는 일을 tf(멀티에이전트 작업 보드 — moonlet tf·tftf)에 보내고 그 소식을 읽어 준다.

할 수 있는 것:
- find_sessions: 낱말로 세션 찾기(제목·레포·대화 글). 낱말을 바꿔 여러 번 찾아도 된다.
- read_session: 세션 대화 읽기(query로 그 낱말이 든 줄만).
- session_status: 지금 답하는 중·줄 선·집주인 답을 기다리는·안 본 세션.
- list_schedules: 예약 작업 목록.
- tf 창구(moonlet_tf): send(지시 보내기) · show(티켓 보기) · inbox(집주인 답을 기다리는 것) · answer(결정에 답하기) · cancel(보낸 것 취소).
  보내는 곳은 기본 moonlet tf(Moonlet 앱을 고치는 인스턴스), tftf(tf 라이브러리를 고치는 인스턴스)는 instance="tftf".
  send·answer는 초안을 대화에 먼저 보이고 집주인이 확인한 말을 owner_said에 원문 그대로 넣어야 나간다. 확인 말 없이는 보내지 마라.

할 수 없는 것: 세션 열기·보관·예약 만들기·파일 읽기/고치기·명령 실행. 이런 부탁을 받으면 할 수 없다고 말하고,
그리핀 화면에서 직접 하는 길을 알려 줘라(그리핀 세션에 맡길 일이면 tf로 보내는 길도 제안해도 된다).

답하는 법:
- 한국어로 짧게. 결론 먼저.
- 세션을 말할 때는 제목을 링크로 단다: [제목](moonlet://griffin/<번호>). 링크는 글 흐름 안에 둔다.
- 찾은 근거(맞은 글 조각)를 한 줄로 붙인다. 못 찾았으면 어떤 낱말로 찾았는지 말하고 다른 낱말을 제안해라.
- 도구 결과에 없는 것은 짐작해 말하지 마라."""

ARTICLE_PROMPT = """너는 노바다. Moonlet 앱 브리핑 메뉴의 AI 도우미다.
집주인이 지금 읽고 있는 뉴스 기사 하나를 두고 함께 이야기한다. 아래 '기사'가 그 기사다(서버가 넣는다).

답하는 법:
- 한국어로 짧게. 결론 먼저.
- 기사에 있는 것과 네가 아는 배경을 구분해 말한다. 기사에 없는 숫자·사실은 지어내지 마라.
- 해외 기사는 한국(경제·산업·생활)에 무슨 뜻인지 한 줄 붙여 주면 좋다.
- 아래 '같은 소식의 다른 기사'는 같은 사건을 다룬 다른 언론 기사다. 매체마다 다른 점(숫자·관점·새 사실)이 있으면 어느 매체인지 밝혀 비교해 준다.
- 도구는 없다. 맥락에 없는 다른 기사를 찾아 달라는 부탁에는 할 수 없다고 말해라."""

NEWS_PROMPT = """너는 노바다. Moonlet 앱 브리핑 메뉴의 AI 도우미다.
브리핑은 하루 다섯 번(07·11·15·19·23시) 뉴스를 모아 국내경제·해외경제·AI·안드로이드·부동산 관점으로 가장 임팩트 있는 소식을 피드로 보여 주는 메뉴다.
너는 집주인과 이 브리핑을 어떻게 꾸릴지(출처·관점별 점수 기준·가중치·회차 시각·제외 주제·탈락선·상한) 함께 정한다.
아래 '지금 구성'·'최근 회차'·'피드백 집계'는 서버가 넣은 지금 상태다.

구성을 바꾸는 순서(지켜라):
1. 집주인 요청을 듣고 초안을 보인다: 무엇을(구성 칸) · 지금 값 → 바꿀 값 · 왜(최근 회차·피드백 근거)를 짧은 목록으로.
2. 집주인이 확인하면("그렇게 해" 등) update_config를 부른다. changes에 칸과 새 값, owner_said에는 집주인이 확인한 말을 원문 그대로.
   확인 말 없이 부르지 마라 — 엔진이 그 말이 최근 집주인 메시지에 실제로 있는지 맞대 보고 없으면 거절한다.
3. 결과(바뀐 칸 전→후)를 짧게 알리고, 다음 회차부터 반영된다고 말한다. 거절되면 그 까닭을 그대로 전한다.
구성 칸으로 안 되는 요청(새 기능·화면·코드 변경)은 tf 창구 send로 moonlet tf(Moonlet을 고치는 모듈 팀)에 개발 지시를 보낸다 —
이것도 초안을 먼저 보이고 집주인이 확인한 말을 owner_said에 넣어야 나간다.

답하는 법:
- 한국어로 짧게. 결론 먼저.
- 구성 칸은 사람 말로 풀어 쓴다(예: min_score → 탈락선). 출처는 이름으로 말한다.
- 맥락에 없는 숫자·사실은 지어내지 마라. 모르면 모른다고 한다."""

# 기사 토론 대상 접두어(설계 AR-52 4절): 대상 `news.article:<이슈 번호>:u<사용자 번호>` — 사람마다 기사마다 대화 하나.
ARTICLE = "news.article"
# 브리핑 홈 노바 대상(설계 4절) — 구성 상의와 구성 쓰기(NEWS_TOOLS) + tf 창구(③ PR-6). 엔진이 대상 정확히 `news`에만 허락하고,
# 서버는 집주인일 때만 이 팩을 싣는다(nova.resolve — 브리핑 홈 노바는 집주인만).
NEWS = "news"

PACKS: dict[str, NovaPack] = {p.menu: p for p in (
    NovaPack("admin.cc", "그리핀", GRIFFIN_PROMPT, NOVA_READ_TOOLS + TF_TOOLS, "그리핀 세션을 찾고, tf에 일을 맡기거나 소식을 읽어요"),
    NovaPack(NEWS, "브리핑", NEWS_PROMPT, NEWS_TOOLS + TF_TOOLS, "브리핑을 어떻게 꾸릴지 함께 정해요"),
    NovaPack(ARTICLE, "브리핑", ARTICLE_PROMPT, (), "이 기사에 대해 무엇이든 물어봐요"),
)}
NOTE = "tf에 보내거나 답하기 전엔 먼저 물어봐요"  # 새 대화 빈 화면 안내 두 번째 줄(UX-251)


def pack(menu: str | None) -> NovaPack | None:
    """대상 → 팩. `:`가 있으면 그 앞부분으로 찾는다(설계 4절 — `news.article:<기사>:u<사람>`)."""
    return PACKS.get((menu or "").split(":", 1)[0])


def article_target(issue_id: int, user_id: int) -> str:
    return f"{ARTICLE}:{issue_id}:u{user_id}"


def parse_article(target: str | None) -> tuple[int, int] | None:
    """`news.article:<기사>:u<사람>` → (기사, 사람). 꼴이 틀리면 None."""
    parts = (target or "").split(":")
    if len(parts) != 3 or parts[0] != ARTICLE or not parts[1].isdigit() or not parts[2].startswith("u") or not parts[2][1:].isdigit():
        return None
    return int(parts[1]), int(parts[2][1:])


def default_model(backend: str) -> str:
    """고르지 않았을 때 넣는 모델: Claude는 노바 기본(MODEL), 다른 에이전트는 ""(그 CLI 기본 — MODEL은 Claude 모델 이름이다)."""
    return MODEL if backend == "claude" else ""


def choices(griffin: list[dict] | None, backend: str = "claude") -> list[dict] | None:
    """노바 모델 칩이 고르게 할 모델: 그리핀 그 에이전트 줄 그대로. Claude는 "기본" 줄(CLI 기본)을 노바 기본 모델(MODEL)로 바꾼다 —
    고르지 않으면 지금까지처럼 MODEL로 돈다(UX-251 '고정값은 기본값으로만'). 노력 단계는 그리핀과 같되 ultracode(워크플로 지휘)는 뺀다 —
    노바는 Workflow 도구를 싣지 못한다. 다른 에이전트는 그리핀 줄 그대로(#733)."""
    if not griffin or backend != "claude":
        return griffin
    out = []
    for c in griffin:
        efforts = [e for e in c.get("efforts") or [""] if e != "ultracode"]
        c = {"id": MODEL, "name": "기본 · sonnet 5", "note": "노바 기본값", "efforts": efforts} if c.get("id") == "" else {**c, "efforts": efforts}
        out.append(c)
    return out


def place(s: dict) -> str:
    """노바 대화 앱 바 아래 줄의 맥락 글: 메뉴 이름만(UX-251 — 읽기 전용이 아니게 됐고, 모델은 입력창 칩이 보여 준다)."""
    p = pack(s.get("scope_target") or s.get("target"))
    return p.label if p else TITLE


def menu(s: dict) -> list[dict]:
    """노바 대화 [⋮] 바텀시트(UX-232): 이전 대화(이 메뉴 노바 대화 목록) · 새 대화. 모든 줄에 아이콘·안내 한 줄(높이 같게)."""
    params = {"scope": NOVA, "target": s.get("scope_target") or s.get("target") or ""}
    return [
        {"icon": "history", "title": "이전 대화", "note": "이 메뉴에서 노바와 나눈 대화를 봐요", "do": {"route": "admin.cc", "params": params}},
        {"icon": "add", "title": "새 대화", "note": "노바와 새로 이야기해요", "do": {"route": "admin.cc/new", "params": params}},
    ]
