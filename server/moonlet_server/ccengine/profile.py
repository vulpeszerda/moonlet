"""에이전트 프로필(집주인 지시 LEADER-935) — 에이전트 하나가 받는 설정 묶음(맥락·MCP·스킬·도구·실행 기본값·격리)을 한 꼴로.

그리핀(`Engine._argv`·다른 백엔드)·노바·tf 모듈 대화(`Engine._read_argv`)는 아래 PROFILES의 값을 읽어 실행 꼴을 만든다.
백엔드마다 argv를 만드는 코드는 그대로 두고, 무엇을 넣을지만 여기서 정한다.
칸 이름·뜻은 agentport#9(에이전트 프로필 꼴)의 할 일 목록을 따른다 — 그쪽 꼴이 나오면 이것을 그쪽 것으로 옮긴다.

| 칸 | 뜻 |
|---|---|
| context | 맥락 층. 공통(`common.md` + 답 꾸미기: skills에 package면 스킬 `moonlet-ui` 안내 한 줄, 아니면 그 스킬의 규격 전문) → 집주인 공통(`<worker>/common.md`, 모든 프로필, LEADER-949) → 프로필(그리핀 `worker/context.md` · 하네스 소속은 서버가 준 프롬프트) → 사용자(`<worker>/context.md`, user_context일 때) |
| mcp | 붙이는 엔진 MCP 서버 이름. 하네스 소속은 실은 도구가 그 서버 것일 때만 붙인다 |
| user_mcp | 사용자 MCP(`<worker>/mcp/*.json`·`MOONLET_CC_MCP_CONFIG`·레포 `.mcp.json`)도 붙이나 |
| skills | 스킬·플러그인 묶음: "package"(엔진 그리핀 스킬) · "user"(`<worker>/skills`·`plugins/*`) |
| tools · tool_limit | 미리 허락한 도구 · 실을 수 있는 도구 한도(None = 한도 없음, 승인 카드·훅이 본다). 하네스 소속은 서버가 tools를 정하고 엔진이 한도로 판정한다 |
| permission | 권한 모드(acceptEdits = 승인 카드로 묻기 · dontAsk = 묻는 권한 모두 거절) |
| backends · model · effort · switchable | 고를 수 있는 백엔드(None = 엔진의 모든 백엔드, 첫째가 기본) · 모델·노력 기본값(None = CLI 기본) · 대화에서 바꿀 수 있나 |
| isolated | 사람·프로젝트 설정(설정 파일·슬래시 명령·레포 .mcp.json)을 안 읽고, 물려받은 엔진 창구·tf env(MOONLET_CC_*·TF_*)를 뺀다 |
| env | 엔진이 턴마다 넣어 주는 창구 env 이름 |
"""

import logging
from dataclasses import dataclass, replace
from pathlib import Path

from . import worker
from .calc_mcp import SERVER_NAME as CALC_SERVER
from .calc_mcp import HOME_TOOLS as HOME_RE_TOOLS
from .calc_mcp import TOOLS as CALC_TOOLS
from .cooking_mcp import SERVER_NAME as COOKING_SERVER
from .cooking_mcp import TOOLS as COOKING_TOOLS
from .files_mcp import SERVER_NAME as FILES_SERVER
from .files_mcp import TOOLS as FILES_TOOLS
from .news_mcp import SERVER_NAME as NEWS_SERVER
from .news_mcp import TOOLS as NEWS_TOOLS
from .nova_mcp import SERVER_NAME as NOVA_SERVER
from .nova_mcp import TOOLS as NOVA_TOOLS
from .people_mcp import SERVER_NAME as PEOPLE_SERVER
from .people_mcp import TOOLS as PEOPLE_TOOLS
from .preview_mcp import SERVER_NAME as PREVIEW_SERVER
from .preview_mcp import TOOLS as PREVIEW_TOOLS
from .rp_mcp import SERVER_NAME as RP_SERVER
from .rp_mcp import HOME_TOOLS as RP_HOME_TOOLS
from .rp_mcp import TOOLS as RP_TOOLS
from .share_mcp import SERVER_NAME as SHARE_SERVER
from .share_mcp import TOOLS as SHARE_TOOLS
from .stock_mcp import SERVER_NAME as STOCK_SERVER
from .stock_mcp import TOOLS as STOCK_TOOLS
from .ui_mcp import SERVER_NAME as UI_SERVER
from .ui_mcp import TOOLS as UI_TOOLS

log = logging.getLogger(__name__)

COMMON = Path(__file__).with_name("common.md")  # 공통 맥락 층 — 사용자 설정을 안 읽는 에이전트에도 들어간다
# 답 꾸미기 상세 규격의 원본 — 그리핀 패키지 스킬 `moonlet-ui`(LEADER-1364). 공통 층에는 언제 쓰나·검사·5개 제한만 두고,
# 스킬을 받는 프로필(skills에 "package" — 그리핀, 다섯 백엔드 모두)은 스킬을 부르라는 한 줄만, 스킬을 못 받는 프로필(노바·tf 모듈 대화)은
# 같은 파일을 읽어 공통 층 뒤에 그대로 붙인다(지금까지와 같은 규격을 받는다)
UI_SKILL = worker.PACKAGE_DIR / "skills" / "moonlet-ui"
UI_REFERENCES = ("chart.md", "canvas.md", "freeform.md")
UI_SKILL_NOTE = ("- 블록의 필드 이름·값은 여기 없습니다. 블록을 쓸 답이면 쓰기 전에 그 턴에서 도구로 `moonlet-ui` 스킬을 실제로 읽습니다"
                 f"(Skill 도구, 안 보이면 `{UI_SKILL / 'SKILL.md'}`를 Read). 차트·그림이면 같은 폴더 `references/`의 그 파일도 읽습니다. "
                 "읽지 않고 짐작해 쓴 블록은 앱이 그리지 못합니다.")
# 도구를 잘 안 부르는 모델도 틀을 맞추도록 안내 줄에 덧붙이는 스킬의 "## 최소 꼴" 절(원본은 스킬 파일, DV-14009 OpenCode 실측)
UI_MIN_HEAD = "## 최소 꼴"
# 집주인 공통 층 — 레포 밖 `<worker>/common.md`(운영 ~/srv/moonlet/data/cc/worker/common.md). 집주인 지침(말투 등)을 격리된
# 노바·tf 모듈 대화까지 모든 프로필에 붙인다(LEADER-949). 내용은 레포에 두지 않는다
OWNER_COMMON = "common.md"
TF_RULES = Path(__file__).with_name("tf_rules.md")  # tf 창구 규칙 층 — 하네스 소속이 tf 도구를 실었을 때만(노바 그리핀 팩, LEADER-934)
GRIFFIN, TF_MODULE, NOVA = "griffin", "tf_module", "nova"  # 소속(store.GRIFFIN·서버 chat_plugins와 같은 값)
TF_TOOLS = tuple(f"mcp__moonlet_tf__{t}" for t in ("send", "show", "inbox", "answer", "cancel"))
TF_SERVER = "moonlet_tf"
# tf 쓰기는 노바 세션이면 대상과 상관없이 연다(LEADER-1176 "모든 노바는 moonlet tf에 티켓 보낼 수 있어야" — 앞으로 더할 팩 포함).
# tf 모듈 대화·모르는 소속이 tf 도구를 실으면 엔진이 거절한다(LEADER-934 3절). 확인 규칙(초안 먼저·owner_said)은 tf_rules.md 그대로
# 브리핑 구성 쓰기(NEWS_TOOLS, news_mcp.py)를 여는 노바 대상 — 정확히 `news`(브리핑 홈)만(설계 AR-52 4절, ③ PR-6).
# 기사 토론(`news.article:…`)·그리핀 팩·tf 모듈 대화가 실으면 엔진이 거절한다
NOVA_NEWS_TARGETS = frozenset({"news"})
# 부동산 계산기 도구(CALC_TOOLS, calc_mcp.py)를 여는 노바 대상 — `calc`(메뉴 전체)와 `calc:<slug>`(그 계산기에서 연 대화)만(LEADER-1047)
NOVA_CALC = "calc"
# 우리 집 부동산(LEADER-1434, DV-16923): 대상 정확히 `home_re` — 계산 도구(CALC_TOOLS) + 대장 도구(HOME_RE_TOOLS, 같은 moonlet_calc 서버)
NOVA_HOME_RE = "home_re"
# 주식 도구(STOCK_TOOLS, stock_mcp.py — 읽기 + 주문 초안, 보내기 없음)를 여는 노바 대상 — `stock`(홈)과 `stock:<종목 코드>`(종목 화면에서 연 대화)만(LEADER-1141)
NOVA_STOCK = "stock"
# 롤플레이 도구(RP_TOOLS, rp_mcp.py — 그 세션 plays/<번호>/ 설정 읽기·고치기)를 여는 노바 대상 — `rp:<세션 번호>`만(LEADER-1210, AR-63 P2)
NOVA_RP = "rp"
# 롤플레이 홈 도구(RP_HOME_TOOLS — 공통 파일 읽기·쓰기, 롤플레이 목록, 모든 plays/<번호>/ 읽기·쓰기 UP-371 B)는 대상 정확히 `rp`만(LEADER-1229, UX-375). 세션 도구와 서로 못 싣는다
# 생일·기념일 도구(PEOPLE_TOOLS, people_mcp.py — 그 사람 목록 읽기·쓰기, 쓰기는 owner_said)를 여는 노바 대상 — `people:u<사람>[:<카드>]`만(LEADER-1344)
NOVA_PEOPLE = "people"
# 요리 도구(COOKING_TOOLS, cooking_mcp.py — 레시피북 읽기 + 장보기 넣기, 쓰기는 owner_said)를 여는 노바 대상 — `cooking`·`cooking:<레시피 번호>`만(LEADER-1358)
NOVA_COOKING = "cooking"
# 파일 노바 도구(FILES_TOOLS, files_mcp.py — 폴더 보기 + 이름 바꾸기·옮기기·휴지통·새 폴더, 쓰기는 owner_said)를 여는 노바 대상 —
# `files`(첫 화면) · `files:dir|file:<기기>:<경로>`만(LEADER-1361 3번). 서재(`library…`)는 읽기만이라 열지 않는다
NOVA_FILES = "files"
# 파일 보내기(SHARE_TOOLS, share_mcp.py — 글 파일을 대화 보낸 파일 폴더에 쓰고 📎 줄)는 노바면 대상과 상관없이 연다(LEADER-1304 — 모든 노바 팩).
# 가족 대화는 서버가 싣지 않고, 엔진 훅(Engine.share_file)도 하네스 sender가 있으면 거절한다
ENGINE_TOOLS = (TF_TOOLS + NEWS_TOOLS + CALC_TOOLS + HOME_RE_TOOLS + STOCK_TOOLS + RP_TOOLS + RP_HOME_TOOLS + SHARE_TOOLS + PEOPLE_TOOLS + COOKING_TOOLS
                + FILES_TOOLS)  # 훅 API에 닿는 엔진 창구 도구 — 실은 턴에만 창구 env를 넘긴다
# 엔진 MCP 서버가 훅 API에 닿는 값 — 에이전트가 물려받은 env에서 이름으로 넘긴다(설정 파일에 값을 쓰지 않는다, DV-618)
MCP_ENV = ("MOONLET_CC_URL", "MOONLET_CC_HOOK_TOKEN", "MOONLET_CC_SESSION", "MOONLET_CC_TURN")
READ_TOOLS = ("Read", "Glob", "Grep")  # 하네스 소속이 실을 수 있는 CLI 도구(읽기만)
# 웹 찾기·읽기(claude 내장 도구) — 노바 주식 대상(stock_allowed)만(LEADER-1284 "주식관련해서는 폭넓은 리서치권한").
# 웹 글이 노바를 조종해도 주식 대화는 초안만 만든다(확정은 앱 + 지문). 위임장 실행(stock/mandate_runner)은 도구 없는 호출이라 여기와 무관하다
WEB_TOOLS = ("WebSearch", "WebFetch")
ISOLATED_ENV_DROP = ("TF_", "MOONLET_CC_")


@dataclass(frozen=True)
class AgentProfile:
    name: str
    prompt: str | Path = ""  # 프로필 맥락 층(Path면 그 파일). 하네스 소속은 턴마다 서버가 준 프롬프트로 채운다(with_harness)
    user_context: bool = False
    mcp: tuple[str, ...] = ()
    user_mcp: bool = False
    skills: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    tool_limit: tuple[str, ...] | None = None
    permission: str = "dontAsk"
    backends: tuple[str, ...] | None = ("claude",)
    model: str | None = None
    effort: str | None = None
    switchable: bool = False
    isolated: bool = True
    env: tuple[str, ...] = ()

    def with_harness(self, h: dict, s: dict | None = None) -> "AgentProfile":
        """서버 하네스(_check_harness를 거친 값)를 이번 턴 프로필에 채운다: 프로필 맥락 = 하네스 프롬프트(+ tf 도구를 실었으면 tf 규칙 층),
        도구, 모델·노력. 대화에서 바꿀 수 있는 프로필(switchable — 노바)은 세션에 고른 모델·노력이 하네스 기본 모델보다 앞선다.
        창구 env는 창구 도구(tf·브리핑 구성 쓰기)를 실은 턴에만 넘긴다(tf_mcp·news_mcp가 훅 API에 닿는 값 — 안 실었으면 하나도 안 받는다).
        답 꾸미기 검사 `check_ui`(UI_TOOLS, 읽기만)는 서버가 보내지 않아도 엔진이 늘 더한다(LEADER-1014) — 서버 하네스를 바꾸지 않아
        서버·엔진 재시작 순서가 어긋나도 하네스 검사가 거절하지 않는다."""
        tools = tuple(h["tools"]) + tuple(t for t in UI_TOOLS if t not in h["tools"])
        tf = any(t in TF_TOOLS for t in tools)
        desk = any(t in ENGINE_TOOLS for t in tools)
        prompt = "\n\n".join(x for x in (h["prompt"].strip(), _read(TF_RULES, "tf 규칙 맥락") if tf else "") if x)
        model, effort = h["model"], None
        if self.switchable and s:
            # 하네스 기본 모델은 claude 모델 이름이라 claude 대화에만 기본으로 쓴다 — 다른 백엔드는 고르지 않았으면 CLI 기본(#733)
            fallback = h["model"] if (s.get("backend") or "claude") == "claude" else None
            model, effort = s.get("model") or fallback, s.get("effort") or None
        return replace(self, prompt=prompt, tools=tools, model=model, effort=effort, env=self.env if desk else ())

    def limit(self, scope: str, target: str) -> tuple[str, ...]:
        """이 소속·대상이 실을 수 있는 도구: 프로필 tool_limit(+ 노바면 tf 도구, + 노바 브리핑 홈이면 구성 쓰기).
        하네스 소속은 늘 한도가 있다."""
        out = self.tool_limit or READ_TOOLS
        if scope == NOVA:
            out += TF_TOOLS + SHARE_TOOLS
        if news_allowed(scope, target):
            out += NEWS_TOOLS
        if calc_allowed(scope, target):
            out += CALC_TOOLS
        if home_re_allowed(scope, target):
            out += HOME_RE_TOOLS
        if stock_allowed(scope, target):
            out += STOCK_TOOLS + WEB_TOOLS
        if rp_allowed(scope, target):
            out += RP_TOOLS
        if rp_home_allowed(scope, target):
            out += RP_HOME_TOOLS
        if people_allowed(scope, target):
            out += PEOPLE_TOOLS
        if cooking_allowed(scope, target):
            out += COOKING_TOOLS
        if files_allowed(scope, target):
            out += FILES_TOOLS
        return out

    def servers(self) -> tuple[str, ...]:
        """이번 턴에 붙일 엔진 MCP 서버. 하네스 소속(tool_limit 있음)은 실은 도구가 그 서버 것일 때만."""
        if self.tool_limit is None:
            return self.mcp
        return tuple(m for m in self.mcp if any(t.startswith(f"mcp__{m}__") for t in self.tools))

    def mcp_tools(self) -> tuple[str, ...]:
        """실은 도구 중 엔진 MCP 도구(`mcp__서버__도구`)만 — 다른 백엔드의 노바 턴은 CLI 내장 도구를 하나도 싣지 않는다(#733)."""
        return tuple(t for t in self.tools if t.startswith("mcp__"))


PROFILES: dict[str, AgentProfile] = {p.name: p for p in (
    # 그리핀: 집주인이 레포에서 일하는 쓰기 세션. 사용자 덮어쓰기(context·skills·plugins·mcp)를 모두 받는다(DV-436)
    # 미리보기 `moonlet_preview`(개발 서버를 앱·브라우저로, LEADER-1472)는 그리핀만 — 노바·tf 모듈 대화는 셸이 없어 띄울 서버가 없다
    AgentProfile(GRIFFIN, prompt=worker.PACKAGE_DIR / "context.md", user_context=True, mcp=("moonlet", "moonlet_tf", UI_SERVER, PREVIEW_SERVER),
                 user_mcp=True, skills=("package", "user"), tools=("mcp__moonlet__ask_choice", *TF_TOOLS, *UI_TOOLS, *PREVIEW_TOOLS),
                 tool_limit=None,
                 permission="acceptEdits", backends=None, switchable=True, isolated=False,
                 env=(*MCP_ENV, "MOONLET_CC_PROTECTED", "MOONLET_CC_TOOL", "MOONLET_CC_TF_GUARD")),
    # tf 모듈 대화(#571 3단계): 모듈 홈을 읽기만. 서버 하네스(모듈 프롬프트·모델·도구)로 돈다
    AgentProfile(TF_MODULE, mcp=(UI_SERVER,), tool_limit=READ_TOOLS),
    # 노바(LEADER-889): 메뉴별 도우미. 엔진 MCP moonlet_nova의 읽기 도구 + tf 창구 다섯(모든 노바 팩, LEADER-934·1176).
    # 모델·노력은 대화에서 고른다(switchable). 백엔드는 도구 제한을 실행 전에 지키는 꼴(백엔드마다 nova_argv)을 진짜 CLI로 잰 것만
    # (docs/chat-core.md 노바 백엔드 표, Moonlet #733 — 셸·쓰기·밖 읽기·다른 MCP가 실행 전에 막힘)
    # 브리핑 홈(NOVA_NEWS_TARGETS)만 구성 쓰기 `moonlet_news`(설계 AR-52 4절), 계산기 대상(calc_allowed)만 계산 `moonlet_calc`(LEADER-1047),
    # 주식 대상(stock_allowed)만 주식 `moonlet_stock`(LEADER-1141), 롤플레이 대상(rp_allowed)만 `moonlet_rp`(LEADER-1210)
    # 파일 보내기 `moonlet_share`는 모든 집주인 노바 팩(LEADER-1304), 생일·기념일 대상(people_allowed)만 `moonlet_people`(LEADER-1344),
    # 요리 대상(cooking_allowed)만 `moonlet_cooking`(LEADER-1358), 파일 대상(files_allowed)만 `moonlet_files`(LEADER-1361)
    AgentProfile(NOVA, mcp=(NOVA_SERVER, TF_SERVER, NEWS_SERVER, CALC_SERVER, STOCK_SERVER, RP_SERVER, SHARE_SERVER, PEOPLE_SERVER, COOKING_SERVER,
                            FILES_SERVER,
                            UI_SERVER), tool_limit=READ_TOOLS + NOVA_TOOLS, switchable=True, env=MCP_ENV,
                 backends=("claude", "codex", "grok", "kimi", "opencode")),
)}


def tf_allowed(scope: str | None, target: str | None) -> bool:
    """tf 창구(`/v1/hook/tf`)를 쓸 수 있는 세션 소속: 그리핀 세션, 또는 노바 세션(대상 무관 — `stock:<코드>`·`calc:<slug>`·
    `news.article:<기사>:u<사람>` 포함, LEADER-1176). 그 밖(tf 모듈 대화 등)은 토큰이 있어도 거절(LEADER-934 3절)."""
    return (scope or GRIFFIN) == GRIFFIN or scope == NOVA


NOVA_TF = "tf"  # tf 메뉴 노바 대상(서버 nova_packs.TF와 같다): `tf` · `tf:<인스턴스>`


def nova_attach_allowed(scope: str | None, target: str | None) -> bool:
    """사진·파일을 올릴 수 있는 griffin 밖 대화: tf 메뉴 노바(`tf`·`tf:<인스턴스>`)만(LEADER-1478, UX-484 — 옛 tf/send 화면의 첨부를
    이 대화로 옮겼다). 올린 파일은 tf send·answer의 files(업로드 file_id)로만 쓴다. 다른 노바·tf 모듈 대화는 지금처럼 거절."""
    t = target or ""
    name = t.removeprefix(f"{NOVA_TF}:")
    return scope == NOVA and (t == NOVA_TF or (t.startswith(f"{NOVA_TF}:") and bool(name) and ":" not in name))


def news_allowed(scope: str | None, target: str | None) -> bool:
    """브리핑 구성 쓰기(`/v1/hook/news`)를 쓸 수 있는 세션: 노바 브리핑 홈 대상(정확히 `news`)만. 그리핀 세션도 안 된다."""
    return scope == NOVA and (target or "") in NOVA_NEWS_TARGETS


def calc_allowed(scope: str | None, target: str | None) -> bool:
    """부동산 계산기 도구(`/v1/hook/calc`)를 쓸 수 있는 세션: 노바 계산기 대상(`calc`·`calc:<slug>`)만. 그리핀 세션도 안 된다.
    slug가 있는 계산기인지는 서버(nova.resolve)가 본다 — 엔진은 꼴만(`calc:` 뒤에 `:`가 더 있으면 안 됨)."""
    t = target or ""
    if scope != NOVA:
        return False
    if t in (NOVA_CALC, NOVA_HOME_RE):  # 우리 집 부동산 노바도 계산 도구를 쓴다(DV-16923)
        return True
    slug = t.removeprefix(f"{NOVA_CALC}:")
    return t.startswith(f"{NOVA_CALC}:") and bool(slug) and ":" not in slug


def home_re_allowed(scope: str | None, target: str | None) -> bool:
    """우리 집 부동산 대장 도구(HOME_RE_TOOLS)를 쓸 수 있는 세션: 노바 대상 정확히 `home_re`만. 계산기 대화(`calc…`)·그리핀은 안 된다."""
    return scope == NOVA and (target or "") == NOVA_HOME_RE


def stock_allowed(scope: str | None, target: str | None) -> bool:
    """주식 도구(`/v1/hook/stock`)를 쓸 수 있는 세션: 노바 주식 대상(`stock`·`stock:<종목 코드>`)만. 그리핀 세션도 안 된다.
    종목 코드 꼴은 서버(nova.resolve)가 본다 — 엔진은 꼴만(`stock:` 뒤에 `:`가 더 있으면 안 됨)."""
    t = target or ""
    if scope != NOVA:
        return False
    if t == NOVA_STOCK:
        return True
    code = t.removeprefix(f"{NOVA_STOCK}:")
    return t.startswith(f"{NOVA_STOCK}:") and bool(code) and ":" not in code


def rp_allowed(scope: str | None, target: str | None) -> bool:
    """롤플레이 도구(`/v1/hook/rp`)를 쓸 수 있는 세션: 노바 롤플레이 대상(`rp:<세션 번호>`)만. 그리핀 세션도 안 된다.
    그 번호가 롤플레이 레포의 열린 세션인지는 훅(rpdesk.play_of)이 부를 때마다 본다 — 여기는 꼴만."""
    t = target or ""
    n = t.removeprefix(f"{NOVA_RP}:")
    return scope == NOVA and t.startswith(f"{NOVA_RP}:") and n.isdigit() and n.isascii()


def rp_home_allowed(scope: str | None, target: str | None) -> bool:
    """롤플레이 홈 도구(`/v1/hook/rp`의 HOME_OPS)를 쓸 수 있는 세션: 노바 롤플레이 홈 대상(정확히 `rp`)만(LEADER-1229, UX-375).
    세션 대상(`rp:<번호>`)·그리핀 세션은 안 된다 — rp_allowed와 서로의 대상을 받지 않는다."""
    return scope == NOVA and (target or "") == NOVA_RP


def people_allowed(scope: str | None, target: str | None) -> bool:
    """생일·기념일 도구(`/v1/hook/people`)를 쓸 수 있는 세션: 노바 대상 `people:u<사람>` · `people:u<사람>:<카드>`만(서버 nova_packs.parse_people과
    같은 꼴). 그리핀 세션도 안 된다. 그 사람에게 메뉴가 켜져 있는지·카드가 그 사람 것인지는 서버가 본다."""
    if scope != NOVA:
        return False
    parts = (target or "").split(":")
    if not (2 <= len(parts) <= 3) or parts[0] != NOVA_PEOPLE or not parts[1].startswith("u"):
        return False
    return all(x.isascii() and x.isdigit() for x in [parts[1][1:], *parts[2:]])


def cooking_allowed(scope: str | None, target: str | None) -> bool:
    """요리 도구(`/v1/hook/cooking`)를 쓸 수 있는 세션: 노바 요리 대상(`cooking`·`cooking:<레시피 번호>`)만(서버 nova_packs.parse_cooking과
    같은 꼴). 그리핀 세션도 안 된다. 그 번호가 있는 레시피인지는 서버가 본다."""
    t = target or ""
    if scope != NOVA:
        return False
    if t == NOVA_COOKING:
        return True
    n = t.removeprefix(f"{NOVA_COOKING}:")
    return t.startswith(f"{NOVA_COOKING}:") and n.isascii() and n.isdigit()


def files_allowed(scope: str | None, target: str | None) -> bool:
    """파일 노바 도구(`/v1/hook/files`)를 쓸 수 있는 세션: 노바 대상 `files`(첫 화면) · `files:dir:<기기>:<경로>` · `files:file:<기기>:<경로>`만
    (서버 nova_packs.parse_place와 같은 꼴). 서재·그리핀 세션은 안 된다. 그 기기가 집주인 것인지는 서버가 본다."""
    if scope != NOVA:
        return False
    t = target or ""
    if t == NOVA_FILES:
        return True
    parts = t.split(":", 3)
    return len(parts) == 4 and parts[0] == NOVA_FILES and parts[1] in ("dir", "file") and bool(parts[2]) and bool(parts[3])


def of(scope: str | None) -> AgentProfile:
    """소속의 프로필. 모르는 소속은 tf 모듈 대화와 같은 읽기 전용 꼴(엔진이 늘 읽기 전용으로 고정한다)."""
    return PROFILES.get(scope or GRIFFIN) or replace(PROFILES[TF_MODULE], name=scope or TF_MODULE)


def _read(path: Path, what: str) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except OSError as e:
        log.warning("%s을 못 읽음(%s): %s", what, path, e)
        return ""


def ui_spec() -> str:
    """스킬을 못 받는 프로필에 붙일 답 꾸미기 상세 규격 — 스킬 `moonlet-ui`의 본문(앞머리·제목·"더 읽을 것" 절 뺌) + references 전부."""
    body = _read(UI_SKILL / "SKILL.md", "답 꾸미기 스킬")
    if body.startswith("---"):
        body = body.split("\n---", 1)[-1].strip()
    body = body.split("\n## 더 읽을 것", 1)[0]
    body = "\n".join(ln for ln in body.splitlines() if not ln.startswith("# ")).strip()
    return "\n\n".join(x for x in (body, *(_read(UI_SKILL / "references" / r, "답 꾸미기 규격") for r in UI_REFERENCES)) if x)


def common(p: AgentProfile) -> str:
    """공통 층: `common.md` + 답 꾸미기 규격(스킬을 받으면 스킬 안내 한 줄, 못 받으면 규격 전문). 백엔드와 상관없이 프로필로만 가른다."""
    base = _read(COMMON, "공통 맥락")
    if not base:
        return ""
    if "package" in p.skills:  # "## 답 꾸미기" 목록의 마지막 줄로 잇는다
        return f"{base}\n{UI_SKILL_NOTE}" + (f" 최소 꼴: {m}" if (m := ui_min()) else "")
    return "\n\n".join(x for x in (base, ui_spec()) if x)


def ui_min() -> str:
    """스킬 `moonlet-ui`의 "## 최소 꼴" 절 본문(한 줄로) — 없으면 빈 글."""
    body = _read(UI_SKILL / "SKILL.md", "답 꾸미기 스킬")
    if UI_MIN_HEAD not in body:
        return ""
    sec = body.split(UI_MIN_HEAD, 1)[1].split("\n## ", 1)[0]
    return " ".join(ln.strip() for ln in sec.splitlines() if ln.strip())


def context(p: AgentProfile, worker_dir: Path) -> str:
    """맥락 층을 앞에서부터 쌓는다: 공통 → 집주인 공통 → 프로필 → 사용자. 빈 층(파일 없음 포함)은 건너뛴다.
    매번 새로 읽어, 고치면 다음 턴부터 바뀐다."""
    layers = [common(p),
              _read(worker_dir / OWNER_COMMON, "집주인 공통 맥락"),
              _read(p.prompt, "프로필 맥락") if isinstance(p.prompt, Path) else p.prompt.strip()]
    if p.user_context:
        layers.append(_read(worker_dir / "context.md", "그리핀 사용자 context.md"))
    return "\n\n".join(x for x in layers if x)
