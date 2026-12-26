"""Claude Code 세션(집주인 전용, admin.cc — 설계 AR-30). 전부 SDUI.

그리핀은 3단계다(DV-432, 사람 지시 "레포 리스트 → 그 안에서 세션 리스트"):
  admin.cc            1단계 레포 목록 — 답을 기다리는 세션 · 레포마다 열린 세션 수·실행 중·질문 대기·마지막 활동
  admin.cc/repo       2단계 한 레포의 세션 목록(r=레포) — 떠 있는 [+ 새 세션]·왼쪽 아래 거르기(DV-570), 항목마다 상태·모델·컨텍스트·worktree, 상단 바에 [예약 작업]·[보관함](LEADER-599)
  admin.cc/session    3단계 대화 — 지난 대화(옛것 위) → 지금 턴 → 답을 기다리는 질문 → 맨 아래 고정 입력창
  admin.cc/repos      레포 등록·지우기(검사는 엔진이 한다: 홈 아래 · ~/srv 밖, git이 아니어도 됨 — LEADER-559)
  admin.cc/new        새 세션(r=레포) — 세션 화면과 같은 입력창(파일 붙이기 포함, 파일만으로도 시작)
  admin.cc/archive    보관함 — 보관한 세션(DV-437, r가 있으면 그 레포만). 목록 상단 바의 [보관함]으로 들어온다
  admin.cc/menu       세션 항목 메뉴(렌더러 11 이하 — 12는 같은 내용을 바텀시트로): 대화 링크 복사 · 보관하기 / 다시 시작
  admin.cc/close      worktree가 있는 세션 보관: 남기기 / 지우기(커밋 안 한 변경이 있으면 지우기를 막는다)
  admin.cc/options    model·effort(렌더러 11 이하 — 12는 입력창 모델 칩의 바텀시트). OpenRouter 세션은 모델·시스템 프롬프트
  admin.cc/models     OpenRouter 모델 고르기(b, s=세션 또는 새 세션, m=지금 고른 것, q=찾기) — 기본 · 최근 쓴 5개 · 찾은 것
backend(AR-34 — 한 턴을 누가 도나)는 엔진 `GET /v1/backends`의 표에 있는 것만 보인다. 레포를 고르는 backend(claude 등)는
레포 안에서, 모델을 고르는 backend(openrouter)는 레포 목록 상단 바의 아이콘(admin.cc/repo?b=…, LEADER-651)에서 연다. tf 연결은 에이전트 세션 모두(DV-618).
보관(닫기) = 턴 멈춤 + 상태 closed. 대화 기록은 엔진에 그대로 남고, [다시 시작]하면 같은 Claude Code 세션을 --resume한다.
대화 링크는 `moonlet://griffin/<id>`(ui/links.py, LEADER-661) — 앱이 그 화면을 연다(글 안 링크·다른 앱에서 연 링크 모두).
옛 `moonlet://admin.cc/session?s=<id>`도 그대로 열린다.

렌더러 12(SHEET_RENDERER) 대화 화면은 Claude 앱 모양을 따른다(LEADER-470·472): 두 줄 카드 입력창(윗줄 글, 아랫줄 [+]·모델 칩·
보내기/중지), [+]와 모델 칩은 바텀시트, 도구 실행은 접힌 한 줄, 턴 사이 시각 구분선, 내 말은 오른쪽 회색 말풍선, 답 아래 복사.
렌더러 8 앱은 화면 칸 composer로 맨 아래 고정 입력창을 그린다(키보드·탭 바 위, 설계 11.2). 7 이하 앱에는 compat.py가 입력창을
본문 맨 위 카드로 낮추고, 이 화면이 순서를 새것이 위로 바꾼다(키보드가 가리지 않게, 설계 11.1).
첨부: 렌더러 12 앱은 파일을 고르는 즉시 하나씩 액션 upload로 엔진에 맡기고(20개까지) 보낼 때 id만 싣는다. 11 이하 앱은 한 요청에
base64로 실어 보내므로 4개까지(요청 크기). 엔진 호출은 cc.EngineClient(app.state.cc). 실시간 갱신은 cc.CcWatcher가
주제 `admin.cc`·`admin.cc:s:<id>`로 보낸다.
"""

import contextlib
import math
import re
import time
from datetime import datetime

from ... import tf as tfcore
from ...cc import TOPIC, EngineError, EngineOff, elapsed_label, file_link, preview_notice, session_topic, shown_events
from ..compat import (
    CHAT_RENDERER, COMPOSER_RENDERER, DELTA_RENDERER, DOCK_RENDERER, LINK_RENDERER, MARK_RENDERER, PULSE_RENDERER, QUEUE_RENDERER,
    RICH_RENDERER, SHEET_RENDERER, SPINNER_RENDERER,
)
from .. import links as app_links
from ..markdown import blocks, code_copy_text, inline, named_links
from ..nodes import (
    FORM_WIDTH, avatar, back, button, call, card, chips, column, composer, copy, disclosure, divider, empty_state, icon, icon_badge, icon_button,
    icon_item, image, image_picker, keyed, list_group, list_item, load_more, navigate, open_menu, open_url, progress,
    reload, row, screen, search, section, sheet, status, swipe_action, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import tf as tf_ui

PAGE = 30
MAX_PAGES = 20  # 대화는 600개 이벤트까지(갱신마다 화면을 통째로 만드므로 — AR-41 7절 캐시 보류)
LIST_PAGE = 50  # 세션 목록(열린 세션·보관함) 한 번에 그리는 줄 — 넘으면 load_more로 이어 받는다(집주인 답 A, LEADER-611)
LIST_MAX_PAGES = 40
FILES = "files"
MAX_FILES = 20  # 렌더러 12: 한 파일씩 맡기므로 요청 크기와 상관없다(LEADER-470 "최소 20개")
LEGACY_MAX_FILES = 4  # 렌더러 9~11: 한 요청에 base64로 다 싣는다 — Cloudflare 요청 한도(100MB) 안
MAX_FILE_BYTES = 20 * 1024 * 1024  # 한 요청에 싣는 것(나누지 않은 파일 또는 조각 하나). 엔진 CHUNK_MAX와 같게
CHUNK_BYTES = 8 * 1024 * 1024  # 큰 파일(동영상)을 나눠 올리는 조각 — base64로 ~11MB 요청(LEADER-549). 전체 한도는 엔진 UPLOAD_MAX(500MB)
MENU_TITLE = "그리핀"  # 메뉴 이름(집주인 결정 UP-189). 안내 문구의 "Claude Code"는 도구 이름이라 그대로 둔다.
STATUS = {
    "running": ("실행 중", "live"),
    "queued": ("기다리는 중", "idle"),
    "idle": ("내 차례", "human"),
    "interrupted": ("끊김", "blocked"),
    "closed": ("보관됨", "done"),
}
ASKING = ("질문 대기", "human")  # 답을 기다리는 질문이 있으면 상태보다 먼저 보인다
ARCHIVE_LIMIT = 200
TODO_MARK = {"completed": "✓", "in_progress": "▸", "pending": "○"}
# `claude --model`·`--effort`에 넘길 값. "" = 넘기지 않음(claude 기본값)
# fable: CLI 2.1.358에서 `claude-fable-5-2`로 풀리고 low~max 노력을 모두 받는다(집주인 지시 LEADER-1481, DV-22186 실측)
MODELS = [("", "기본"), ("fable", "fable"), ("opus", "opus"), ("sonnet", "sonnet"), ("haiku", "haiku")]
MODEL_NOTES = {"": "Claude Code 기본값", "fable": "가장 어렵고 긴 작업", "opus": "복잡한 작업과 일상 업무", "sonnet": "간단한 작업에 효율적", "haiku": "가장 빠른 답"}
EFFORTS = [("", "기본"), ("low", "low"), ("medium", "medium"), ("high", "high"), ("xhigh", "xhigh"), ("max", "max"),
           ("ultracode", "ultracode")]  # ultracode = xhigh + 워크플로 자동 지휘(DV-436)
EFFORT_LABELS = {"": "기본", "low": "낮음", "medium": "중간", "high": "높음", "xhigh": "매우 높음", "max": "최대",
                 "ultracode": "ultracode"}


def _owner_only(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def _member_only(ctx: UiContext) -> None:
    """집주인, 또는 입구(nova_guest.admit)가 자기 기사 토론 대화로 들인 가족(LEADER-1177). 가족에게 연 핸들러만 쓴다 —
    그 안의 그리핀 갈래(scope가 nova가 아닌 것)는 다시 _owner_only."""
    if not ctx.user.is_owner and not ctx.nova_guest:
        raise UiError("집주인만 쓸 수 있습니다")


def _engine(ctx: UiContext):
    return ctx.app.state.cc


def _call(fn, *args, **kw):
    """액션 안에서 엔진을 부른다. 꺼져 있거나 거절하면 사용자에게 보일 UiError로."""
    try:
        return fn(*args, **kw)
    except EngineOff:
        raise UiError("세션 엔진이 꺼져 있어요") from None
    except EngineError as e:
        raise UiError(e.detail) from None


RECONNECT_REFRESH = 3  # 엔진에 못 닿는 동안 앱이 화면을 다시 받는 간격(초) — 엔진이 뜨면 갱신 알림 없이도 이어지게(LEADER-636)
SEEN_MAX = 20  # 엔진이 잠깐 꺼진 동안에도 그대로 보여 줄 대화 수(서버 메모리에만, 재시작하면 비워짐)


def engine_off(title: str, topics: list[str]) -> dict:
    return screen(
        title,
        empty_state("terminal", "세션 엔진이 꺼져 있어요", variant="error"),
        text("이 맥에서 Claude Code를 띄우는 세션 엔진이 아직 설치되지 않았거나 멈춰 있어요. "
             "엔진이 다시 뜨면 이 화면이 저절로 이어져요.", style="body_small", color="text_muted"),
        topics=topics,
        refresh=RECONNECT_REFRESH,
    )


def _remember(ctx: UiContext, sid: int, data: dict) -> None:
    """대화 화면을 그린 엔진 값(info·events·입력창 칩 tools)을 기억한다 — 엔진이 재시작되는 몇 초 동안 화면을 비우지 않으려고(LEADER-636)."""
    seen = getattr(ctx.app.state, "cc_seen", None)
    if seen is None:
        seen = ctx.app.state.cc_seen = {}
    seen.pop(sid, None)
    seen[sid] = data
    while len(seen) > SEEN_MAX:
        seen.pop(next(iter(seen)))


def _recall(ctx: UiContext, sid: int) -> dict | None:
    return (getattr(ctx.app.state, "cc_seen", None) or {}).get(sid)


RECONNECTING = "세션 엔진에 다시 연결하는 중이에요. 보던 대화는 그대로 두고, 연결되면 놓친 내용을 채워요."
OFFLINE_LIVE = "연결 복구 중 — 이 턴이 이어졌는지는 연결되면 보여요"


def reconnecting_line() -> dict:
    """엔진에 못 닿을 때의 안내 줄. 엔진이 다시 떠서 턴이 끊겼으면 그건 '끊김' 상태와 엔진 안내 줄이 따로 알린다."""
    return row(icon("refresh", color="text_muted"), text(RECONNECTING, style="body_small", weight=1), spacing="sm", align="center")


def offline_live(live: dict | None) -> dict | None:
    """못 닿는 동안의 지금 턴: 마지막에 보인 글·작업 목록은 두고, 움직이는 점·[멈추기] 대신 멈춘 '연결 복구 중' 줄."""
    return live and {"text": live.get("text"), "todos": live.get("todos"), "status": OFFLINE_LIVE, "offline": True}


def _sid(ctx: UiContext) -> int:
    """화면 params의 s. 목록 화면의 액션(메뉴 없이 부르는 보관·되돌리기)은 args의 s."""
    try:
        return int(ctx.arg("s") or ctx.params.get("s", ""))
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None


def _rid(ctx: UiContext) -> int | None:
    try:
        return int(ctx.params.get("r", ""))
    except (TypeError, ValueError):
        return None


def session_link(sid: int) -> str:
    """대화 링크(DV-437 → 경로형 LEADER-661). 앱이 글 안 링크·다른 앱에서 받은 링크를 이 화면으로 연다(ScreenLink.parse)."""
    return app_links.griffin(sid)


def copy_link(sid: int) -> dict:
    return copy(session_link(sid), app_links.COPY_DONE)


def archive_command(s: dict, from_list: bool = False) -> dict:
    """[보관]: worktree가 있으면 남길지 지울지 묻는 화면으로, 없으면 가벼운 확인 한 번.
    from_list: 목록의 바텀시트에서 열었다 — 보관 화면을 닫으면 목록으로 한 번만 돌아간다."""
    if s.get("worktree_path"):
        return navigate("admin.cc/close", s=s["id"], **({"from": "list"} if from_list else {}))
    return call("archive", s=s["id"], confirm="이 세션을 보관할까요? 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요.")


def state_of(s: dict) -> tuple[str, str]:
    """목록·부제에 보일 상태(라벨, tone). 열린 질문이 있으면 '질문 대기'가 먼저다."""
    if s.get("asks") and s["status"] != "closed":
        return ASKING
    if s.get("answered") and s["status"] == "running":  # 답은 끝났고 백그라운드 작업만 남음 — 집주인 차례(AR-35)
        return (f"답 끝 · 작업 {s.get('jobs') or 0}개", "human")
    return STATUS.get(s["status"], (s["status"], "idle"))


# ── backend(AR-34) ──

CLAUDE_BACKEND = {"name": "claude", "label": "Claude Code", "pick": "repo", "agent": True, "options": ["model", "effort"]}


def _backends(ctx: UiContext) -> list[dict]:
    """엔진의 backend 표. 표를 모르는 옛 엔진이면 Claude Code 하나(EngineOff는 부른 화면이 처리)."""
    try:
        return _engine(ctx).backends()
    except EngineError:
        return [CLAUDE_BACKEND]


def backend_of(s: dict) -> str:
    return s.get("backend") or "claude"


def is_chat(s: dict) -> bool:
    """레포 없이 모델과 대화하는 세션(openrouter) — 도구·worktree·tf가 없다."""
    return backend_of(s) == "openrouter"


def is_claude(s: dict) -> bool:
    """모델·노력 칩은 Claude Code 세션만(AR-34 4.8)."""
    return backend_of(s) == "claude"


def is_agent(s: dict) -> bool:
    """tf 연결·[tf에 맡기기]: 도구를 쓰는 에이전트 세션 모두(DV-618, 집주인 지시 LEADER-614 — 전에는 Claude Code만)."""
    return backend_of(s) == "claude" or backend_of(s) in AUTO_APPROVE


def is_opencode(s: dict) -> bool:
    """OpenCode 세션(UP-197): 레포에서 도는 에이전트인데 모델은 OpenRouter 것 — 모델은 OpenRouter 고르기 화면으로."""
    return backend_of(s) == "opencode"


FOLDER_WHERE = "폴더에 바로(git 없음)"  # workspace "folder": git 레포 맨 위가 아닌 폴더 세션(LEADER-559)
AUTO_APPROVE = {"grok": "grok · 자동 승인", "codex": "Codex · 자동 승인", "opencode": "OpenCode · 자동 승인",
                "kimi": "Kimi Code · 자동 승인"}  # 세션 머리 줄(UP-193·UP-199, DV-654)


def is_shell(s: dict) -> bool:
    """bash 세션: 한 메시지 = 명령 하나, 파일을 받지 않는다(AR-34 4.9)."""
    return backend_of(s) == "bash"


SHELL_HINT = "명령을 입력하세요"


def short_model(model: str | None) -> str:
    """`deepseek/deepseek-chat` → `deepseek-chat`(답마다 붙이는 이름)."""
    return (model or "").split("/", 1)[-1]


def claude_model_name(model_id: str | None) -> str | None:
    """claude가 실제로 쓴 모델 id → 사람 이름(LEADER-702): `claude-opus-5-5[1m]` → `Opus 5.5 (1M)`. 모르는 꼴이면 id 그대로."""
    if not model_id:
        return None
    m = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(\[1m\])?", model_id)
    if not m:
        return model_id
    family, major, minor, big = m.groups()
    return f"{family.capitalize()} {major}{f'.{minor}' if minor else ''}{' (1M)' if big else ''}"


def money(usd: float | None) -> str | None:
    """$ 금액을 유효 숫자 두 자리로: 0.012 → $0.012, 0.0008 → $0.0008, 1.5 → $1.50."""
    if usd is None:
        return None
    if usd <= 0:
        return "$0"
    digits = min(6, max(2, 1 - math.floor(math.log10(usd))))
    out = f"{usd:.{digits}f}"
    return "$" + (out.rstrip("0").rstrip(".") if digits > 2 else out)


def token_count(n: int | None) -> str | None:
    if not n:
        return None
    return f"{n:,}" if n < 1000 else f"{n / 1000:.1f}천" if n < 10000 else f"{n / 10000:.1f}만"


def chat_usage(s: dict) -> str:
    """OpenRouter 세션 머리 줄: '이 세션 $0.012 · 3.4천 토큰'(턴이 없으면 비용 $0)."""
    tokens = token_count(s.get("tokens"))
    return " · ".join(x for x in (f"이 세션 {money(s.get('cost_usd') or 0)}", tokens and f"{tokens} 토큰") if x)


# ── 1단계: 레포 목록 ──

def repo_counts(open_: list[dict], closed: int) -> tuple[str, int, int]:
    """레포 한 줄의 아래 줄(열린 세션 수 · 보관 수 · 마지막 활동)과 실행 중·질문 대기 수. 네이티브 목록(cc_view)도 쓴다."""
    last = max((s.get("updated_at") or 0 for s in open_), default=0)
    running = sum(1 for s in open_ if s["status"] in ("running", "queued"))
    asking = sum(1 for s in open_ if s.get("asks"))
    detail = [f"열린 세션 {len(open_)}개" if open_ else "열린 세션 없음", closed and f"보관 {closed}개", elapsed_label(last or None)]
    return " · ".join(d for d in detail if d), running, asking


def repo_row(r: dict, open_: list[dict], closed: int) -> dict:
    """레포 한 줄: 이름 · 열린 세션 수 · 마지막 활동, 오른쪽에 실행 중·질문 대기 표시."""
    detail, running, asking = repo_counts(open_, closed)
    return list_item(
        r["name"],
        supporting=detail,
        leading=icon("folder", color="accent" if open_ else "text_muted"),
        trailing=row(running and status(f"실행 {running}", "live", style="dot_text"),
                     asking and status(f"질문 {asking}", "human"),
                     icon("chevron_right", color="text_muted"), spacing="sm", align="center"),
        action=navigate("admin.cc/repo", r=r["id"]),
        size="large",
    )


def _schedules(ctx: UiContext, rid: int | None = None) -> list[dict] | None:
    """예약 목록(DV-544). 예약 API를 모르는 옛 엔진이면 None — 들어가는 줄을 그리지 않는다."""
    try:
        return _engine(ctx).schedules(rid)
    except EngineError:
        return None


def inbox_rows(open_: list[dict]) -> list[dict]:
    """첫 화면 "답을 기다려요": 그리핀 세션만 — 질문·권한 확인에 집주인 답을 기다리는 세션 → 새 답을 아직 안 읽은 세션.
    tf 결정은 TF 탭에서만 본다(집주인 지시 LEADER-653). 안 읽음은 엔진의 세션 표시(LEADER-581, 서버 하나라 기기 모두 같다) —
    대화를 열면 지워져 목록에서 빠진다."""
    recent = sorted(open_, key=lambda s: -(s.get("updated_at") or 0))
    asking = [list_item(s.get("title") or f"세션 {s['id']}", overline="그리핀 질문", supporting=s.get("repo_name") or None,
                        leading=icon("chat", color="accent"), trailing=status(f"질문 {s['asks']}", "human"),
                        action=navigate("admin.cc/session", s=s["id"]))
              for s in recent if s.get("asks")]
    unread = [list_item(s.get("title") or f"세션 {s['id']}", overline="새 답", supporting=s.get("repo_name") or None,
                        leading=icon("chat", color="accent"), trailing=icon("chevron_right", color="text_muted"),
                        action=navigate("admin.cc/session", s=s["id"]))
              for s in recent if s.get("unread") and not s.get("asks")]
    return asking + unread


@ui_screen("admin.cc")
def repos_home(ctx: UiContext) -> dict:
    _member_only(ctx)
    if ctx.params.get("scope") == "nova":  # 노바 [⋮] '이전 대화'(nova_packs.menu)를 SDUI로 연 앱 — 그 메뉴 노바 대화만(LEADER-1056)
        return nova_list(ctx)
    _owner_only(ctx)
    try:
        items = _engine(ctx).repos()
        open_ = _engine(ctx).sessions("open", ARCHIVE_LIMIT)
        closed = _engine(ctx).sessions("closed", ARCHIVE_LIMIT)
        chats = [b for b in _backends(ctx) if b["pick"] != "repo"]
        scheduled = _schedules(ctx) if items else None
    except EngineOff:
        return engine_off(MENU_TITLE, [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    by_repo = {r["id"]: [s for s in open_ if s["repo_id"] == r["id"]] for r in items}
    closed_by = {r["id"]: sum(1 for s in closed if s["repo_id"] == r["id"]) for r in items}
    # 최근에 일한 레포가 위 — 열린 세션의 마지막 활동, 없으면 등록 순서대로 아래
    items = sorted(items, key=lambda r: -max((s.get("updated_at") or 0 for s in by_repo[r["id"]]), default=0))
    waiting = inbox_rows(open_)
    # 집주인 지시(LEADER-651·652): 사용량 줄·'OpenRouter 채팅'·'예약 작업' 줄·'레포' 머리를 뺐다 — 첫 화면은 기다리는 답과 레포만.
    # OpenRouter 채팅(레포 없는 대화)과 예약 작업은 상단 바 [+] 옆 아이콘으로 들어간다. 사용량은 'Claude' 메뉴에 그대로 있다.
    return screen(
        MENU_TITLE,
        waiting and section(f"답을 기다려요 · {len(waiting)}"),
        waiting and list_group(*waiting, key="waiting"),
        items and list_group(*[keyed(repo_row(r, by_repo[r["id"]], closed_by[r["id"]]), f"r:{r['id']}") for r in items], key="repos"),
        not items and empty_state("folder", "세션을 열 레포를 먼저 등록해 주세요",
                                  button=button("레포 추가", navigate("admin.cc/repos"), icon="add")),
        text("레포를 누르면 그 레포의 세션이 보여요. 도구는 자동으로 허용되고, 작업 브랜치·worktree는 입력창 브랜치 칩에서 정해요.",
             style="body_small", color="text_muted"),
        actions=[a for a in (
            *[icon_button("chat", navigate("admin.cc/repo", b=b["name"]), description=b["label"]) for b in chats],
            scheduled is not None and icon_button("schedule", navigate("admin.cc/schedules"), description="예약 작업"),
            icon_button("add", navigate("admin.cc/repos"), description="레포 추가·관리"),
        ) if a],
        topics=[TOPIC],
    )


# ── 2단계: 한 레포의 세션 목록 ──

def context_left(d: dict) -> int | None:
    """턴 끝 데이터(또는 엔진 세션 요약) → 컨텍스트 남은 %(0~100). 마지막 호출의 토큰(엔진이 붙임) ÷ Claude Code가 준 창 크기.
    둘 중 하나라도 없으면(엔진이 붙이기 전의 옛 턴 등) None — 짐작한 창 크기로 채우지 않는다."""
    used, size = d.get("context_tokens"), d.get("context_window")
    if not isinstance(used, int) or not isinstance(size, int) or size <= 0:
        return None
    return max(0, min(100, 100 + (-used * 100 // size)))  # 쓴 양은 올림 — 남은 양을 부풀리지 않는다


def menu_command(s: dict, version: int, from_session: bool = False) -> dict:
    """세션 메뉴: 렌더러 12는 바텀시트(같은 화면에서), 그 아래는 메뉴 화면(admin.cc/menu)."""
    if version < SHEET_RENDERER:
        extra = {"from": "session"} if from_session else {}
        return navigate("admin.cc/menu", s=s["id"], **extra)
    return sheet(s.get("title") or f"세션 {s['id']}", card(*session_menu_items(s, sid_arg=not from_session), padding="none", spacing="none"))


def nova_menu(s: dict, version: int, title: str, new: bool = True) -> dict:
    """노바 대화 [⋮] — 앱 화면과 같은 줄(nova_packs.menu: 이전 대화 · 새 대화, LEADER-1056). 새 대화 화면에서는 '새 대화' 줄을 뺀다(nova.new와 같다).
    시트를 모르는 앱(렌더러 12 아래)은 이전 대화로 바로 간다."""
    from ... import nova_packs
    items = [m for m in nova_packs.menu(s) if new or m["icon"] == "history"]
    # 대화 링크 복사 줄(세션이 있을 때만, DV-5907)은 이동이 아니라 복사
    go = [copy_link(s["id"]) if "copy" in m["do"] else navigate(m["do"]["route"], **m["do"]["params"]) for m in items]
    if version < SHEET_RENDERER:
        return go[0]
    return sheet(title, card(*[icon_item(m["title"], m["icon"], supporting=m["note"], action=g) for m, g in zip(items, go)],
                             padding="none", spacing="none"))


def session_menu_items(s: dict, sid_arg: bool = False) -> list[dict]:
    """대화 링크 복사 · 보관하기 / 다시 시작 — 세션 자체를 다루는 것은 ⋮에만(LEADER-506). 바텀시트는 카드에, 메뉴 화면은 전폭 목록에 담는다.
    sid_arg: 목록 화면에서 부르면 액션 인자로 세션을 넘긴다."""
    closed = s["status"] == "closed"
    sid = {"s": s["id"]} if sid_arg else {}
    from ... import cc_view  # 늦은 가져오기 — cc_view가 이 파일을 가져온다
    # 롤플레이 대화 [⋮]의 디렉터·세이브 줄(DV-14883) — 대화 안에서만(목록 줄 [⋮]인 sid_arg면 없음)
    rp = [] if sid_arg else [icon_item(m["title"], m["icon"], supporting=m["note"], action=navigate(m["do"]["route"], **m["do"]["params"]))
                             for m in cc_view.rp_menu_rows(s)]
    return [x for x in (
        icon_item("제목 바꾸기", "edit", supporting="목록에 보이는 이름을 고쳐요", action=navigate("admin.cc/rename", s=s["id"])),
        # 롤플레이 세션에도 링크 줄을 둔다(집주인 지시 LEADER-1230, UX 명세 DV-5907)
        icon_item(app_links.COPY_TITLE, "link", supporting=app_links.COPY_NOTE, action=copy_link(s["id"])),
        *rp,
        icon_item("다시 시작", "unarchive", supporting="보관함에서 꺼내 이 대화를 이어 가요", action=call("reopen", **sid)) if closed else
        icon_item("보관하기", "archive", supporting="턴을 멈추고 보관함으로 옮겨요. 대화는 남아요",
                  action=archive_command(s, from_list=sid_arg)),
    ) if x]


# 세션 목록 상태 아이콘 4종(집주인 지시 LEADER-581): 이것 말고 다른 상태(질문 대기·내 차례·끊김·모델·컨텍스트)는 목록에 없다.
# 진행 중은 돌아가는 스피너(LEADER-586 — 정지된 화살표는 새로고침 버튼처럼 보였다). 스피너를 모르는 16 이하 앱에는 정지 아이콘 pending.
# 모두 스피너와 같은 지름의 원 틀, 무게는 새 답 > 진행 중 > 끝남(LEADER-601 — 꽉 찬 체크 원이 가장 눈에 띄던 것을 뒤집음).
LIST_STATES = {
    "running": ("pending", "accent", "진행 중"),
    "unread": ("state_new", "accent", "끝남 · 안 읽음"),
    "done": ("state_idle", "line_strong", "끝남"),
    "error": ("warning", "error", "에러"),
}


def list_state(s: dict) -> str:
    """엔진 세션 상태 → 목록 아이콘. 돌고 있으면(답 끝·질문 대기 포함) 진행 중, 끊겼거나 마지막 턴이 에러면 에러,
    끝났는데 집주인이 대화를 아직 안 열었으면 안 읽음, 나머지(쉼·보관·아직 안 돈 세션)는 끝남."""
    if s["status"] in ("running", "queued"):
        return "running"
    if s["status"] == "interrupted" or s.get("failed"):
        return "error"
    return "unread" if s.get("unread") else "done"


# 렌더러 22(집주인 지시 LEADER-629): 넓은 아이콘 칸 대신 좁은 표시 칸의 작은 표시 — 메일 앱의 안 읽음 점처럼.
# 지름 10dp 틀, 무게는 그대로 새 답(꽉 찬 점) > 진행 중(같은 지름 스피너) > 끝남(표시 없음). 에러는 같은 틀의 작은 경고 삼각형.
# icons.py "dot"·"warning"은 24 틀 안에서 지름 20·폭 22라 12dp로 그리면 10~11dp가 된다.
LIST_MARKS = {
    "unread": ("dot", "accent"),
    "error": ("warning", "error"),
}
MARK_SIZE = 12
SPINNER_MARK = 10
# 렌더러 24(집주인 지시 LEADER-645): 진행 중은 회전 휠 대신 깜빡이는 초록 점. 새 답(파랑 점)과 색으로, 가만히 있는 점과 깜빡임으로 가른다.
# 초록(status_live)은 그리핀 첫 화면 레포 줄의 '● 실행 N'과 같은 '돌고 있음' 색이다.
RUNNING_MARK = ("dot", "status_live")


def state_mark(s: dict, version: int = PULSE_RENDERER) -> dict | None:
    state = list_state(s)
    label = LIST_STATES[state][2]
    if state == "running" and version >= PULSE_RENDERER:
        name, color = RUNNING_MARK
        return icon(name, size=MARK_SIZE, color=color, pulse=True, description=label)
    if state == "running":
        return progress(variant="circular", size=SPINNER_MARK, color="accent", description=label)
    if state in LIST_MARKS:
        name, color = LIST_MARKS[state]
        return icon(name, size=MARK_SIZE, color=color, description=label)
    return None


def state_icon(s: dict, version: int = SPINNER_RENDERER) -> dict:
    state = list_state(s)
    name, color, label = LIST_STATES[state]
    if state == "running" and version >= SPINNER_RENDERER:
        return progress(variant="circular", size="m", color=color, description=label)
    return icon(name, size="m", color=color, description=label)


def session_detail(s: dict) -> str:
    """세션 한 줄의 아래 줄: 예약·backend·worktree · 마지막 활동(OpenRouter는 이 세션 비용). 네이티브 목록(cc_view)도 쓴다.
    롤플레이 세션(엔진 menu)은 마지막 활동만(UX 명세 DV-5532 2절)."""
    if s.get("menu") == "roleplay":
        return elapsed_label(s.get("updated_at"))
    if is_chat(s):
        detail = [money(s.get("cost_usd") or 0), elapsed_label(s.get("updated_at"))]
    else:
        detail = [s.get("schedule_id") and "예약 실행", not is_claude(s) and backend_of(s),
                  s.get("worktree_path") and "worktree", elapsed_label(s.get("updated_at"))]
    return " · ".join(d for d in detail if d)


def session_row(s: dict, version: int = SHEET_RENDERER) -> dict:
    """세션 한 줄: 왼쪽 상태 표시 · 제목, 아래 줄에 예약·backend·worktree · 마지막 활동. 오른쪽 [⋮]."""
    marks = version >= MARK_RENDERER
    return list_item(
        s.get("title") or f"세션 {s['id']}",
        supporting=session_detail(s),
        leading=state_mark(s, version) if marks else state_icon(s, version),
        leading_style="mark" if marks else None,
        trailing=icon_button("more_vert", menu_command(s, version), description="세션 메뉴"),
        action=navigate("admin.cc/session", s=s["id"]),
        swipe=swipe_archive(s),
        filter=session_filter(s),
        search_key=str(s["id"]),  # 대화 내용 찾기(렌더러 16, DV-577)가 이 줄을 가리키는 이름
        key=f"s:{s['id']}",  # 부분 갱신(AR-41): 다른 세션이 돌아도 이 줄은 same
    )


# 세션 목록 왼쪽 아래 거르기(렌더러 15, DV-570 — Claude 앱 Code 세션 목록).
# 렌더러 16(DV-577): 앱이 입력을 멈추면 액션 search로 대화 내용까지 찾는다.
SEARCH = search("세션 필터링", action="search")


def session_filter(s: dict) -> str:
    """거르기 칸이 찾는 글(DV-570): 세션 제목 · 레포 이름 · 브랜치 · 모델."""
    return " ".join(x for x in (s.get("title") or f"세션 {s['id']}", s.get("repo_name"), s.get("branch"),
                                s.get("model_name") or s.get("model")) if x)


def swipe_archive(s: dict) -> dict | None:
    """열린 세션 목록에서 밀어 보관(DV-484): 확인 없이 바로 보관하고, 알림의 [되돌리기]로 되돌린다. worktree는 남긴다(지우기는 ⋮).
    답을 만드는 중(running·queued)인 세션은 밀어 보관하지 않는다 — 되돌려도 멈춘 턴은 돌아오지 않으니, 확인을 거치는 ⋮ 메뉴로만."""
    if s["status"] in ("closed", "running", "queued"):
        return None
    return swipe_action("보관", "archive", call("archive", s=s["id"]))


def list_actions(rid: int | None = None, backend: str | None = None, schedules: bool = False) -> list[dict]:
    """세션 목록 상단 바 오른쪽 입구(집주인 지시 LEADER-599): [예약 작업] · [보관함].
    목록 맨 아래 줄로 두면 세션이 늘수록 묻히고 세션 줄과 헷갈렸다. 보관함은 비어도 늘 둔다(아이콘 자리가 흔들리지 않게)."""
    params = {"r": rid} if rid else {"b": backend} if backend else {}
    return [b for b in (
        schedules and icon_button("schedule", navigate("admin.cc/schedules", **params), description="예약 작업"),
        icon_button("archive", navigate("admin.cc/archive", **params), description="보관함"),
    ) if b]


def older(ctx: UiContext, params: dict, label: str, legacy: dict) -> dict:
    """이어 받는 줄(AR-41 4.4): 렌더러 21은 load_more — 스크롤해 보이면 같은 화면 안에서 params를 바꿔 이어 받는다(화면을 쌓지 않음,
    집주인 지적 LEADER-612). 20 이하 앱은 지금 버튼(legacy 명령)."""
    fallback = button(label, legacy, variant="text")
    return load_more("more", params, label, fallback) if ctx.client_version >= DELTA_RENDERER else fallback


def _list_pages(ctx: UiContext) -> int:
    try:
        return max(1, min(int(ctx.params.get("pages", "1")), LIST_MAX_PAGES))
    except ValueError:
        return 1


def page_of(events: list[dict], pages: int) -> tuple[list[dict], bool]:
    """대화 이벤트(PAGE × pages + 1개를 받은 것) → (보일 PAGE × pages개, 앞에 더 있나). 하나 더 받아 앞이 정말 있는지 본다 —
    딱 PAGE개뿐인 대화에도 [이전 보기]가 떠서 눌러도 아무것도 안 붙던 것(issue #572)."""
    n = PAGE * pages
    return events[-n:], len(events) > n and pages < MAX_PAGES


def list_limit(ctx: UiContext) -> int:
    """세션 목록에 그릴 줄 수. 렌더러 21은 LIST_PAGE씩 이어 받는다(200개 너머까지, 집주인 답 A). 20 이하 앱은 지금처럼 200개까지 한 번에."""
    return LIST_PAGE * _list_pages(ctx) if ctx.client_version >= DELTA_RENDERER else ARCHIVE_LIMIT


def list_more(ctx: UiContext, rows: list[dict]) -> dict | None:
    """세션 목록 끝 [더 보기](렌더러 21만 — load_more). 그린 줄이 한도만큼 찼을 때만(그보다 적으면 다 그렸다)."""
    pages = _list_pages(ctx)
    if ctx.client_version < DELTA_RENDERER or len(rows) < list_limit(ctx) or pages >= LIST_MAX_PAGES:
        return None
    return load_more("more", {"pages": pages + 1}, "더 보기")


def in_list(s: dict, rid: int | None, b: str | None) -> bool:
    """목록·보관함 거르기: r(레포) 또는 b(레포 없는 backend). 둘 다 없으면 모두."""
    if b:
        return backend_of(s) == b
    return rid is None or s["repo_id"] == rid


def chat_sessions(ctx: UiContext, b: str) -> dict:
    """레포 없는 backend(openrouter)의 세션 목록 — 레포의 세션 목록과 같은 모양(AR-33 4.8)."""
    try:
        meta = next((x for x in _backends(ctx) if x["name"] == b), None)
        open_ = [s for s in _engine(ctx).sessions("open", list_limit(ctx), backend=b) if backend_of(s) == b]
    except EngineOff:
        return engine_off(MENU_TITLE, [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    if meta is None:
        return screen("대화", empty_state("chat", "세션 엔진에 없는 종류예요"), topics=[TOPIC])
    return screen(
        meta["label"],
        open_ and list_group(*[session_row(s, ctx.client_version) for s in open_], key="open"),
        list_more(ctx, open_),
        not open_ and empty_state("chat", "열린 대화가 없어요"),
        actions=list_actions(backend=b),
        fab=button("새 대화", navigate("admin.cc/new", b=b), icon="add"),  # 떠 있는 [+ 새 대화](DV-570)
        search=SEARCH,
        topics=[TOPIC],
    )


@ui_screen("admin.cc/repo")
def repo_sessions(ctx: UiContext) -> dict:
    _owner_only(ctx)
    if b := ctx.params.get("b"):
        return chat_sessions(ctx, b)
    rid = _rid(ctx)
    try:
        repo = next((r for r in _engine(ctx).repos() if r["id"] == rid), None)
        open_ = [s for s in _engine(ctx).sessions("open", list_limit(ctx), repo_id=rid) if s["repo_id"] == rid]
        scheduled = _schedules(ctx, rid) if repo else None
    except EngineOff:
        return engine_off(MENU_TITLE, [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    if repo is None:
        return screen("레포", empty_state("folder", "목록에서 뺀 레포예요"), topics=[TOPIC])
    return screen(
        repo["name"],  # 섹션 머리 '열린 세션'은 뺐다 — 예약 작업·보관함이 상단 바로 가 섹션이 하나뿐(집주인 지시 LEADER-629)
        open_ and list_group(*[session_row(s, ctx.client_version) for s in open_], key="open"),
        list_more(ctx, open_),
        not open_ and empty_state("terminal", "열린 세션이 없어요"),
        actions=list_actions(rid, schedules=scheduled is not None),
        # 떠 있는 [+ 새 세션](DV-570): 맨 위 버튼 대신 — 목록을 내려도 보이고, 같은 일을 하는 버튼을 두 곳에 두지 않는다
        fab=button("새 세션", navigate("admin.cc/new", r=rid), icon="add"),
        search=SEARCH,
        subtitle=repo["path"],
        topics=[TOPIC],
    )


@ui_screen("admin.cc/archive")
def archive(ctx: UiContext) -> dict:
    _member_only(ctx)
    if ctx.params.get("scope") == "nova":  # 노바 이전 대화의 [보관함] — 그 메뉴 노바 대화만(LEADER-1056)
        return nova_list(ctx, archive=True)
    if ctx.params.get("list") == "roleplay":  # 롤플레이 메뉴의 [보관함] — 롤플레이 세션만(UX 명세 DV-5532)
        from ... import roleplay
        return roleplay.archive_screen(ctx)
    _owner_only(ctx)
    rid, b = _rid(ctx), ctx.params.get("b")
    try:
        closed = [s for s in _engine(ctx).sessions("closed", list_limit(ctx), repo_id=rid if not b else None, backend=b)
                  if in_list(s, rid, b)]
    except EngineOff:
        return engine_off("보관함", [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    return screen(
        "보관함",
        text("보관한 세션의 대화는 그대로 남아 있어요. 열어서 보거나 [다시 시작]으로 이어 가요.",
             style="body_small", color="text_muted"),
        closed and list_group(*[session_row(s, ctx.client_version) for s in closed], key="archive"),
        list_more(ctx, closed),
        not closed and empty_state("archive", "보관한 세션이 없어요"),
        # 보관함은 가장 길어 찾기가 가장 쓸모 있다(DV-570). 거르기·대화 찾기는 지금 불러온 세션 안에서(집주인 답 A의 설명대로)
        search=SEARCH,
        topics=[TOPIC],
    )


def _nova_rows(ctx: UiContext, status: str) -> list[dict]:
    """그 메뉴(target)의 노바 대화만 — 엔진이 scope·target으로 거른다. 그리핀 세션은 섞이지 않는다(LEADER-1056)."""
    from ... import nova  # 노바는 이 화면 모듈을 import한다 — 부를 때만
    return _engine(ctx).sessions(status, list_limit(ctx), scope=nova.SCOPE, target=nova.resolve(ctx, ctx.params.get("target")).menu)


def nova_list(ctx: UiContext, archive: bool = False) -> dict:
    """노바 이전 대화·보관함의 SDUI 꼴(앱 화면 nova.sessions와 같은 제목·부제·[보관함]·[+ 새 대화]) — 노바 앱 화면이 없는 메뉴 스택(계산기)에서.
    줄은 그리핀 세션 줄(session_row)을 그대로 쓴다. 누르면 admin.cc/session — 소속 nova면 [⋮]가 노바 메뉴다."""
    from ... import nova, nova_packs
    p = nova.resolve(ctx, ctx.params.get("target"))
    title, v = "보관함" if archive else "이전 대화", ctx.client_version
    try:
        rows = _nova_rows(ctx, "closed" if archive else "open")
    except EngineOff:
        return engine_off(title, [nova.TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    rows_ = rows and list_group(*[session_row(s, v) for s in rows], key="archive" if archive else "open")
    if archive:
        return screen(title, text("보관한 노바 대화예요. 열어서 보거나 [다시 시작]으로 이어 가요.", style="body_small", color="text_muted"),
                      rows_, list_more(ctx, rows), not rows and empty_state("archive", "보관한 대화가 없어요"),
                      search=SEARCH, topics=[nova.TOPIC])
    return screen(
        title, rows_, list_more(ctx, rows), not rows and empty_state("chat", "노바와 나눈 대화가 없어요"),
        actions=[icon_button("archive", navigate("admin.cc/archive", **nova.params(p)), description="보관함")],
        fab=button("새 대화", navigate("admin.cc/new", **nova.params(p)), icon="add"),
        search=SEARCH,
        subtitle=f"{nova_packs.TITLE} · {p.label}",
        topics=[nova.TOPIC],
    )


def _listed(ctx: UiContext) -> list[dict]:
    """찾기 액션이 볼 세션 — 그 화면이 그리는 목록과 같다(레포·대화 화면은 열린 세션, 보관함은 보관한 세션)."""
    rid, b = _rid(ctx), ctx.params.get("b")
    status = "closed" if ctx.route == "admin.cc/archive" else "open"
    if ctx.params.get("scope") == "nova":
        return _call(_nova_rows, ctx, status)
    if ctx.params.get("list") == "roleplay":
        from ... import roleplay
        return _call(roleplay.rows_of, ctx, status, list_limit(ctx))
    return [s for s in _call(_engine(ctx).sessions, status, list_limit(ctx), repo_id=rid if not b else None, backend=b)
            if in_list(s, rid, b)]


@ui_action("admin.cc", "search")  # 노바 이전 대화(scope nova)의 찾기 칸 — 그리핀 첫 화면엔 찾기 칸이 없다
@ui_action("admin.cc/repo", "search")
@ui_action("admin.cc/archive", "search")
def search_sessions(ctx: UiContext):
    """세션 목록 찾기(DV-577): 대화 내용(집주인 글 + 답)에 낱말이 있는 세션 → 명령 search_hits {q, hits: {search_key: 맞은 글 조각}}.
    제목·레포·브랜치·모델로 맞는 것은 앱이 filter로 이미 거른다. 앱이 입력을 멈출 때마다 부른다."""
    _member_only(ctx)
    if ctx.params.get("scope") != "nova":
        _owner_only(ctx)
    q = str(ctx.arg("q") or "")[:200]
    ids = [s["id"] for s in _listed(ctx)] if q.strip() else []
    return [{"type": "search_hits", "q": q, "hits": _call(_engine(ctx).search, q, ids) if ids else {}}]


def _summary(ctx: UiContext, sid: int) -> dict:
    try:
        return _engine(ctx).session(sid)["session"]
    except EngineError as e:
        raise UiError(e.detail) from None


@ui_screen("admin.cc/menu")
def session_menu(ctx: UiContext) -> dict:
    """세션 항목 메뉴(렌더러 11 이하 목록의 ⋮): 대화 링크 복사 · 보관하기 / 다시 시작."""
    _member_only(ctx)
    try:
        s = _summary(ctx, _sid(ctx))
    except EngineOff:
        return engine_off("세션 메뉴", [TOPIC])
    return screen(s.get("title") or f"세션 {s['id']}", list_group(*session_menu_items(s)), topics=[TOPIC, session_topic(s["id"])])


@ui_screen("admin.cc/rename")
def rename_screen(ctx: UiContext) -> dict:
    """[⋮] '제목 바꾸기'(LEADER-581). 세션 워커는 같은 엔진 rename을 스킬 moonlet-rename으로 부른다."""
    _member_only(ctx)
    sid = _sid(ctx)
    try:
        s = _summary(ctx, sid)
    except EngineOff:
        return engine_off("제목 바꾸기", [session_topic(sid)])
    save = call("rename")
    return screen(
        "제목 바꾸기",
        text_field("title", label="제목", value=s.get("title") or "", submit=save),
        button("저장", save, icon="check"),
        text("40자까지예요. 이 세션의 Claude도 일의 내용에 맞게 제목을 고칠 수 있어요.", style="body_small", color="text_muted"),
        topics=[session_topic(sid)],
        max_width=FORM_WIDTH,
    )


@ui_action("admin.cc/rename", "rename")
def rename(ctx: UiContext):
    _member_only(ctx)
    sid = _sid(ctx)
    _call(_engine(ctx).rename, sid, ctx.text("title"))
    ctx.invalidate(TOPIC, session_topic(sid))
    return [back(), toast("제목을 바꿨어요")]


@ui_screen("admin.cc/close")
def close_screen(ctx: UiContext) -> dict:
    """worktree가 있는 세션 보관: 남기기 / 지우기. 커밋 안 한 변경이 있거나 확인을 못 하면 지우기를 막는다."""
    _member_only(ctx)
    sid = _sid(ctx)
    try:
        s = _summary(ctx, sid)
    except EngineOff:
        return engine_off("세션 보관", [session_topic(sid)])
    try:
        wt = _engine(ctx).worktree(sid)
    except (EngineOff, EngineError):  # 확인을 못 하면 지우기를 막는다(changes_count None)
        wt = {"path": s.get("worktree_path"), "branch": s.get("branch"), "changes": [], "changes_count": None, "ahead": None}
    keep = button("보관(worktree 남기기)", call("archive", worktree="keep"), icon="archive")
    if not wt.get("path"):
        return screen("세션 보관", text("돌던 턴은 멈추고, 대화는 보관함에 남아요.", style="body_medium"), keep, topics=[session_topic(sid)])
    dirty = wt.get("changes_count")
    if dirty is None:
        block = "변경이 있는지 확인하지 못해 지울 수 없어요."
    elif dirty:
        block = f"커밋하지 않은 변경 {dirty}개가 있어 지울 수 없어요. 커밋하거나 남겨 두고 보관해 주세요."
    else:
        block = None
    ahead = wt.get("ahead")
    return screen(
        "세션 보관",
        text("보관하면 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요. 이 세션의 worktree는 어떻게 할까요?",
             style="body_medium"),
        card(
            list_item(wt["path"], overline="worktree", supporting=f"브랜치 {wt.get('branch') or '-'}",
                      leading=icon("account_tree", color="text_muted")),
            text(f"커밋하지 않은 변경 {dirty}개" if dirty else "커밋하지 않은 변경 없음" if dirty == 0 else "변경 확인 못 함",
                 style="label_medium", color="warning" if dirty or dirty is None else "text_muted"),
            *[text(line, style="label_small", font="mono", color="text_muted", max_lines=1) for line in wt.get("changes") or []][:5],
            ahead and text(f"레포 main에 없는 커밋 {ahead}개 — 지워도 브랜치에 남아요", style="label_medium", color="text_muted"),
            spacing="xs",
        ),
        keep,
        button("보관(worktree 지우기)", call("archive", worktree="remove"), variant="outlined", icon="delete", enabled=not block),
        text(block or "지워도 브랜치와 커밋은 남아요. 다시 시작하면 레포 폴더에서 이어 가고, 첫 파일 쓰기 때 그 브랜치로 worktree를 다시 만들 수 있어요.",
             style="body_small", color="warning" if block else "text_muted"),
        topics=[session_topic(sid)],
    )


def _archive(ctx: UiContext, worktree: str = "keep") -> dict:
    sid = _sid(ctx)
    result = _call(_engine(ctx).close, sid, worktree) or {}
    ctx.invalidate(TOPIC, session_topic(sid))
    note = " · worktree를 지웠어요" if result.get("worktree_removed") else ""
    if worktree == "remove" and not result.get("worktree_removed"):
        note = " · 변경이 남아 worktree는 남겼어요"
    return toast(f"보관했어요{note}", action={"label": "되돌리기", "command": call("reopen", s=sid)})


@ui_action("admin.cc", "archive")  # 노바 이전 대화(scope nova) 줄의 밀어 보관·[⋮] 보관
@ui_action("admin.cc/repo", "archive")  # 렌더러 12 목록의 [⋮] 바텀시트 — 목록에 그대로 남는다
def archive_in_list(ctx: UiContext):
    _member_only(ctx)
    return [_archive(ctx)]


@ui_action("admin.cc/session", "archive")
@ui_action("admin.cc/menu", "archive")
def archive_quick(ctx: UiContext):
    """worktree 없는 세션: 확인 한 번 뒤 보관하고 목록으로. 네이티브 앱은 세션 보관 화면의 고른 것도 여기로 싣는다(args worktree, DV-957)."""
    _member_only(ctx)
    return [back(), _archive(ctx, "remove" if ctx.arg("worktree") == "remove" else "keep")]


@ui_action("admin.cc/close", "archive")
def archive_choose(ctx: UiContext):
    _member_only(ctx)
    worktree = "remove" if ctx.arg("worktree") == "remove" else "keep"
    if ctx.params.get("from") == "list":  # 목록 바텀시트에서 왔다 → 목록으로
        return [back(), _archive(ctx, worktree)]
    return [back(), back(), _archive(ctx, worktree)]  # 보관 화면 → 세션(또는 메뉴) → 목록


@ui_action("admin.cc", "reopen")  # 보관 알림의 [되돌리기] — 목록에서 부른다
@ui_action("admin.cc/repo", "reopen")
@ui_action("admin.cc/archive", "reopen")
@ui_action("admin.cc/session", "reopen")
@ui_action("admin.cc/menu", "reopen")
def reopen(ctx: UiContext):
    """다시 시작: 보관함에서 꺼낸다. 다음 메시지가 같은 Claude Code 세션을 --resume한다(엔진)."""
    _member_only(ctx)
    sid = _sid(ctx)
    _call(_engine(ctx).reopen, sid)
    ctx.invalidate(TOPIC, session_topic(sid))
    if ctx.route == "admin.cc/session":
        return None
    if ctx.route in ("admin.cc", "admin.cc/repo"):
        return [toast("보관을 되돌렸어요")]
    if ctx.params.get("from") == "session":  # 대화 화면의 [⋮]에서 — 그 화면으로 돌아간다
        return [back(), toast("다시 열었어요")]
    return [toast("다시 열었어요"), navigate("admin.cc/session", s=sid)]


# ── 레포 ──

@ui_screen("admin.cc/repos")
def repos(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        items = _engine(ctx).repos(git=True)
    except EngineOff:
        return engine_off("레포 관리", [TOPIC])
    return screen(
        "레포 관리",
        text("세션을 열 폴더를 등록해요. 홈 폴더 아래만 되고 ~/로 시작해 적어도 돼요. ~/srv 아래(운영 배포 클론)는 안 돼요. "
             "git 레포가 아닌 폴더는 worktree 없이 그 폴더에 바로 써요.",
             style="body_small", color="text_muted"),
        items and list_group(*[
            list_item(r["name"], supporting=r["path"] if r.get("git", True) else f"{r['path']} · git 없음",
                      trailing=icon_button("delete", call("delete", id=r["id"], confirm=f"‘{r['name']}’ 레포를 목록에서 뺄까요? 폴더는 그대로예요."),
                                           description="빼기"))
            for r in items
        ]),
        not items and empty_state("description", "등록한 레포가 없어요"),
        section("레포 추가"),
        card(
            text_field("path", label="폴더 경로", placeholder="~/workspace/moonlet"),
            text_field("name", label="이름(비우면 폴더 이름)"),
            button("추가", call("add"), icon="add"),
        ),
        topics=[TOPIC],
    )


@ui_action("admin.cc/repos", "add")
def add_repo(ctx: UiContext):
    _owner_only(ctx)
    path = ctx.text("path")
    if not path:
        raise UiError("폴더 경로를 적어 주세요")
    repo = _call(_engine(ctx).add_repo, path, ctx.text("name"))
    ctx.invalidate(TOPIC)
    return [toast(f"‘{repo['name']}’를 등록했어요"), reload()]


@ui_action("admin.cc/repos", "delete")
def delete_repo(ctx: UiContext):
    _owner_only(ctx)
    _call(_engine(ctx).delete_repo, ctx.int_arg("id"))
    ctx.invalidate(TOPIC)
    return None


# ── 첨부(세션·새 세션 공통) ──

def attach_picker(version: int) -> dict:
    """입력창 [+]의 파일 붙이기. 렌더러 12는 고르는 즉시 한 파일씩 액션 upload로 맡긴다(20개), 그 아래는 base64를 한 번에(4개).
    chunk: 이만큼씩 나눠 올려도 된다(LEADER-549 — 큰 동영상). 모르는 앱은 지금처럼 통째로 하나씩(20MB까지)."""
    if version >= SHEET_RENDERER:
        return image_picker(FILES, label="파일 붙이기", max=MAX_FILES, accept="any", upload="upload", chunk=CHUNK_BYTES)
    return image_picker(FILES, label="파일 붙이기", max=LEGACY_MAX_FILES, accept="any")


def _file_ids(ctx: UiContext) -> list[str]:
    """composer 첨부 값 → 엔진에 맡긴 파일 id. 렌더러 12는 [{"name","mime","file_id"}](이미 맡김),
    11 이하는 [{"name","mime","data"(base64)}] — 여기서 하나씩 맡긴다. 크기는 base64 길이로 어림한다(정확한 검사는 엔진)."""
    value = ctx.form.get(FILES)
    if not value:
        return []
    if not isinstance(value, list) or len(value) > MAX_FILES:
        raise UiError(f"파일은 {MAX_FILES}개까지 붙일 수 있어요")
    ids = []
    for item in value:
        if isinstance(item, dict) and isinstance(item.get("file_id"), str) and item["file_id"]:
            ids.append(item["file_id"])
            continue
        ids.append(_stage(ctx, item)["file_id"])
    return ids


def _check_size(item) -> None:
    """한 요청에 실린 것(파일 하나 또는 조각 하나)의 크기. 크기는 base64 길이로 어림한다(정확한 검사는 엔진)."""
    if not isinstance(item, dict) or not item.get("data"):
        raise UiError("파일을 읽지 못했어요")
    if len(str(item["data"])) * 3 // 4 > MAX_FILE_BYTES:
        raise UiError(f"파일 하나는 {MAX_FILE_BYTES // 1024 // 1024}MB까지예요")


def _stage(ctx: UiContext, item) -> dict:
    _check_size(item)
    size = item.get("size") if isinstance(item.get("size"), int) else None
    return _call(_engine(ctx).stage, str(item.get("name") or "file")[:200], str(item.get("mime") or "")[:200], str(item["data"]),
                 size)


@ui_action("admin.cc/session", "upload")
@ui_action("admin.cc/new", "upload")
def upload(ctx: UiContext):
    """렌더러 12 입력창이 고른 파일을 하나씩 맡긴다: form[files] = [그 파일 하나]. → 명령 attached(앱이 그 파일 자리에 id를 둔다).
    나눠 올리면(attach.chunk) 첫 조각은 {name, mime, size, data}, 다음 조각부터는 {file_id(첫 조각이 받은 id), data}."""
    _owner_only(ctx)
    value = ctx.form.get(FILES)
    if not isinstance(value, list) or len(value) != 1:
        raise UiError("파일을 읽지 못했어요")
    item = value[0]
    if isinstance(item, dict) and isinstance(item.get("file_id"), str) and item["file_id"]:
        _check_size(item)
        got = _call(_engine(ctx).append, item["file_id"], str(item["data"]))
    else:
        got = _stage(ctx, item)
    return [{"type": "attached", "id": FILES, "file_id": got["file_id"], "name": got["name"]}]


# ── 새 세션 ──

def greeting(title: str, note: str | None = None, mark: str = "terminal") -> dict:
    """빈 대화 가운데 인사말 + 큰 여백(LEADER-470 — Claude 앱의 빈 세션)."""
    return column(
        icon(mark, size="xl", color="accent"),
        text(title, style="headline_small", align="center"),
        note and text(note, style="body_medium", color="text_muted", align="center"),
        align="center", spacing="md", width="fill", padding=["xxl", "lg", "xxl", "lg"],
    )


def model_line(name: str, model_id: str, action) -> dict:
    """새 대화·옵션의 모델 한 줄: 이름 · id + [바꾸기](모델 고르기 화면)."""
    return card(list_item(name, overline="모델", supporting=model_id, leading=icon("chat", color="text_muted"),
                          trailing=text("바꾸기", style="label_large", color="accent"), action=action),
                padding="none", spacing="none")


def new_chat(ctx: UiContext, b: dict) -> dict:
    """레포 없이 모델을 고르는 새 대화(openrouter, AR-33 4.8). m = 모델 고르기 화면에서 고른 id(없으면 엔진 기본)."""
    try:
        default = _engine(ctx).models("", 1)["default"]
    except EngineOff:
        return engine_off("새 대화", [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    m = ctx.params.get("m") or default["id"]
    name = default["name"] if m == default["id"] else short_model(m)
    v = ctx.client_version
    start_ = call("start", b=b["name"], m=m)
    head = [model_line(name, m, navigate("admin.cc/models", b=b["name"], m=m))]
    if v < COMPOSER_RENDERER:
        return screen(f"새 {b['label']}", *head, section("첫 메시지"), text_field("text", placeholder="무엇을 물어볼까요?", multiline=True),
                      button("시작", start_, icon="play_arrow"), topics=[TOPIC])
    return screen(
        f"새 {b['label']}",
        *head,
        greeting("무엇을 물어볼까요?", "첫 메시지를 보내면 대화가 열려요. 사진은 이미지를 보는 모델만 받아요.", "chat"),
        composer=composer("text", start_, placeholder="무엇을 물어볼까요?", attach=attach_picker(v),
                          style="card" if v >= SHEET_RENDERER else None, autofocus=True),
        topics=[TOPIC],
    )


@ui_screen("admin.cc/new")
def new_session(ctx: UiContext) -> dict:
    _member_only(ctx)
    if ctx.params.get("scope") == "nova":  # 앱 바 [노바](브리핑·계산기)를 SDUI로 연 앱 — 레포 고르기가 아니라 노바 새 대화(LEADER-1051)
        return nova_new(ctx)
    if ctx.params.get("list") == "roleplay":  # 롤플레이 메뉴의 [+ 새 롤플레이] — 레포 고르기 없음(UX 명세 DV-5532 3절)
        from ... import roleplay
        return roleplay.new_screen(ctx)
    _owner_only(ctx)
    try:
        items = _engine(ctx).repos()
        backends = _backends(ctx)
    except EngineOff:
        return engine_off("새 세션", [TOPIC])
    except EngineError as e:  # 엔진 오류는 500이 아니라 이유를 보인다(new_chat과 같다, LEADER-843)
        raise UiError(e.detail) from None
    chosen = next((b for b in backends if b["name"] == ctx.params.get("b") and b["pick"] != "repo"), None)
    if chosen:
        return new_chat(ctx, chosen)
    if not items:
        return screen("새 세션", empty_state("description", "먼저 세션을 열 레포를 등록해 주세요",
                                            button=button("레포 관리", navigate("admin.cc/repos"))), topics=[TOPIC])
    repo = next((r for r in items if r["id"] == _rid(ctx)), None)
    v = ctx.client_version
    # tf 티켓 [그리핀에서 이어 얘기하기](LEADER-618): 입력창에 링크(p)만 채워 두고, 보낼 때 trace 뿌리(tf)와 제목을 함께 싣는다
    cont = {k: str(ctx.params[k]) for k in ("tf", "title") if repo and ctx.params.get(k)}
    # 링크 뒤 빈칸 하나(LEADER-664): 앱이 링크를 칩으로 그리고 커서를 끝에 두니, 바로 친 글자가 URL에 붙지 않게. 보낼 때 앞뒤 빈칸은 빠진다(ctx.text)
    prefill = f"{ctx.params['p']} " if ctx.params.get("p") else ""
    start_ = call("start", **({"r": repo["id"]} if repo else {}), **cont)
    # 레포 목록에서 들어오면(r) 레포는 정해져 있다. 옛 링크(r 없음)는 레포를 고른다.
    pick = None if repo else column(section("레포"), chips("repo", [(str(r["id"]), r["name"]) for r in items], str(items[0]["id"])),
                                    spacing="xs")
    # 레포에서 도는 backend가 둘 이상이면(claude·grok·bash) 고르는 칩만(AR-34 4.9). 엔진별 설명 줄은 두지 않는다(DV-495, 집주인 지시).
    in_repo = [b for b in backends if b["pick"] == "repo"]
    d = _draft(ctx, repo, in_repo) if repo and v >= SHEET_RENDERER else {}
    if len(in_repo) > 1:
        # 렌더러 12는 고르면 바로 아랫줄 칩이 그 에이전트 것으로 바뀐다(DV-608)
        pick = column(pick, chips("backend", [(b["name"], b["label"]) for b in in_repo], d.get("b") or in_repo[0]["name"],
                                  action=call("draft") if d else None), spacing="xs")
    if v < COMPOSER_RENDERER:  # 입력창 칸을 모르는 앱: 예전 그대로 글 칸 + [시작]
        return screen("새 세션", pick, section("첫 메시지"), text_field("text", value=prefill, placeholder="무엇을 할까요?", multiline=True),
                      button("시작", start_, icon="play_arrow"), topics=[TOPIC])
    # [+] 바텀시트의 "이 프롬프트를 예약으로"(DV-544): 쓴 글을 들고 예약 만들기로 — 한 번 돌릴지 정해진 때마다 돌릴지를 같은 자리에서 고른다
    to_schedule = [card(icon_item("이 프롬프트를 예약으로", "schedule", supporting="지금 말고 정해진 때마다 새 세션에서 돌려요",
                                  action=call("to_schedule", **({"r": repo["id"]} if repo else {})), more=True),
                        padding="none", spacing="none")] if v >= SHEET_RENDERER else None
    return screen(
        "새 세션",
        pick,
        greeting("무엇을 할까요?", f"{cont['tf']} 이야기를 이어요. 보내면 세션이 열리고, 이 일의 보고·결정이 이 대화로 와요." if cont.get("tf")
                 else "첫 메시지를 보내면 세션이 열려요. 파일만 붙여 보내도 돼요."),
        composer=composer("text", start_, value=prefill, placeholder="무엇을 할까요?",
                          attach=attach_picker(v), style="card" if v >= SHEET_RENDERER else None, menu=to_schedule,
                          tools=d and new_tools(ctx, repo, d, in_repo) or None,
                          autofocus=True),  # 첫 지시를 쓰러 오는 화면이라 바로 키보드를(AR-40)
        subtitle=repo and repo["name"],
        topics=[TOPIC],
    )


def nova_new(ctx: UiContext) -> dict:
    """노바 새 대화의 SDUI 꼴 — 그 메뉴 스택에 노바 앱 화면이 등록되지 않은 앱(계산기, LEADER-1051)이 `chat/new?scope=nova`를 SDUI로 열 때.
    앱 화면(`/api/cc/new` → nova.new)과 같은 제목·부제·안내 · 입력창만. 모델 칩은 앱 화면에만(보내면 노바 기본 모델)."""
    from ... import nova, nova_packs  # 노바는 이 화면 모듈을 import한다 — 부를 때만
    p = nova.resolve(ctx, ctx.params.get("target"))
    start_ = call("start", **nova.params(p))
    return screen(
        nova_packs.TITLE,
        greeting("노바에게 물어봐요", nova_packs.greeting(p), "chat"),
        composer=composer("text", start_, placeholder=nova_packs.HINTS.get((p.menu, ctx.params.get("hint")), "메시지를 적어요"),
                          style="card" if ctx.client_version >= SHEET_RENDERER else None, autofocus=True,
                          # tf 노바만 사진·파일 붙이기(LEADER-1478, UX-484 — 옛 tf/send 첨부를 옮김). 맡기기는 이 화면의 upload 액션
                          attach=attach_picker(ctx.client_version) if nova.attaches(p) else None),
        subtitle=p.label,  # 앱 화면 nova.new와 같다(롤플레이는 `롤플레이 · <세션 제목>`)
        # 앱 바 [⋮] — 보내기 전에도 지난 대화로(앱 화면 nova.new와 같다, LEADER-1056). 이미 새 대화라 '새 대화' 줄은 뺀다.
        actions=[icon_button("more_vert", nova_menu({"target": p.menu}, ctx.client_version, nova_packs.TITLE, new=False),
                             description="세션 메뉴")],  # 앱 화면 [⋮]와 같은 설명(ChatNew.kt)
        topics=[nova.TOPIC],
    )


# 새 대화 화면에서 첫 메시지 전에 고른 것(DV-608): (집주인, 레포) → {b, model, effort, wt}. 보내면(start) 그 세션에 싣고 지운다.
# 화면 params가 아니라 여기 두는 것은, 고를 때마다 reload(쓰던 글을 지키는 다시 그리기)로 칩만 바꾸기 위해서다.
_DRAFTS: dict[tuple[int, int], dict] = {}
DRAFT_TTL = 6 * 3600  # 고르고 보내지 않은 것은 이만큼 뒤 잊는다


def _draft(ctx: UiContext, repo: dict, in_repo: list[dict]) -> dict:
    """처음 열 때 에이전트는 링크의 b(레포에서 도는 것이면), 없으면 표의 첫 것."""
    key, names = (ctx.user.id, repo["id"]), [b["name"] for b in in_repo] or ["claude"]
    d = _DRAFTS.get(key)
    if d is None or time.time() - d["at"] > DRAFT_TTL or d["b"] not in names:
        b = ctx.params.get("b") if ctx.params.get("b") in names else names[0]
        d = _DRAFTS[key] = {"b": b, "model": "", "effort": "", "wt": False, "at": time.time()}
    return d


def new_tools(ctx: UiContext, repo: dict, d: dict, in_repo: list[dict]) -> list[dict] | None:
    """새 대화 입력창 아랫줄 칩 — 대화 화면과 같은 칩을 첫 메시지 전에(DV-608). 고른 값은 첫 메시지에 바로 실린다."""
    b = next((x for x in in_repo if x["name"] == d["b"]), {"name": d["b"]})
    choices = model_choices(b)
    if d["b"] == "opencode":  # OpenRouter 모델은 수백 개라 대화 화면처럼 찾기가 있는 고르기 화면으로(DV-614) — 고른 것은 draft에
        model = button(short_model(d["model"]) if d["model"] else "기본 모델",
                       navigate("admin.cc/models", b="opencode", r=repo["id"], **({"m": d["model"]} if d["model"] else {})), variant="tonal")
    else:
        model = choices and button(model_chip_label(d, choices, short=True), model_sheet(d, choices, act="draft", note="첫 메시지부터 이 모델로 해요."),
                                   variant="tonal")
    branch = None
    with contextlib.suppress(EngineOff, EngineError):
        g = _engine(ctx).repo_git(repo["id"])
        if g.get("git"):
            if g.get("top") and is_agent({"backend": d["b"]}):  # 에이전트 모두 같은 선택 — 기본은 레포 폴더 지금 브랜치(LEADER-623)
                wt = icon_item("새 worktree에서 시작" if not d["wt"] else "레포 폴더에서 시작", "add" if not d["wt"] else "account_tree",
                               supporting="브랜치 moonlet/<세션 번호> · 첫 메시지 전에 만들어요" if not d["wt"] else f"지금 브랜치 {g.get('branch') or g.get('head')}에서 그대로",
                               action=call("draft", wt="0" if d["wt"] else "1"))
            else:
                wt = None
            branch = button(branch_chip_label(g, d["wt"]), branch_sheet(g, wt, repo["id"], act="switch_repo"), variant="tonal")
    return [t for t in (model, branch) if t] or None


@ui_action("admin.cc/new", "draft")
def set_draft(ctx: UiContext):
    """새 대화 칩에서 고른 것: 에이전트(chips backend) · model · effort · wt. 에이전트를 바꾸면 모델·노력·worktree는 처음으로.
    노바 새 대화(scope nova)는 레포가 없어 노바 draft로(LEADER-934)."""
    _member_only(ctx)
    if ctx.params.get("scope") == "nova":
        from ... import nova  # 노바는 이 화면 모듈을 import한다 — 부를 때만
        return nova.set_draft(ctx)
    if ctx.params.get("list") == "roleplay":
        from ... import roleplay
        return roleplay.set_draft(ctx)
    _owner_only(ctx)
    rid = _rid(ctx)
    if rid is None:
        return [reload()]
    backend = ctx.text("backend")
    d = _DRAFTS.setdefault((ctx.user.id, rid), {"b": backend or "claude", "model": "", "effort": "", "wt": False, "at": time.time()})
    if backend and backend != d["b"]:
        d.update(b=backend, model="", effort="", wt=False)
    for k in ("model", "effort"):
        if ctx.arg(k) is not None:
            d[k] = str(ctx.arg(k))
    if ctx.arg("wt") is not None:
        d["wt"] = str(ctx.arg("wt")) == "1"
    d["at"] = time.time()
    return [reload()]


@ui_action("admin.cc/new", "switch_repo")
def switch_repo(ctx: UiContext):
    """새 대화 브랜치 칩의 [다른 브랜치로 전환]: 레포 폴더 자체를 그 브랜치로(커밋 안 한 변경·strict·다른 세션이 돌면 엔진이 막는다)."""
    _owner_only(ctx)
    rid = _rid(ctx)
    if rid is None:
        raise UiError("레포를 골라 주세요")
    _call(_engine(ctx).repo_switch, rid, str(ctx.arg("branch") or ""))
    ctx.invalidate(TOPIC)
    return [toast(f"레포 폴더를 {ctx.arg('branch')} 브랜치로 바꿨어요"), reload()]


@ui_action("admin.cc/new", "start")
def start(ctx: UiContext):
    _member_only(ctx)
    msg = ctx.text("text")
    if ctx.arg("scope") == "nova":  # SDUI 노바 새 대화(nova_new): 앱 화면과 같은 길로 연다(팩·권한·draft는 nova.start)
        from ... import nova
        s = nova.start(ctx, {"target": ctx.arg("target"), "text": msg, "files": _file_ids(ctx)})["session"]
        return [back(), navigate("admin.cc/session", s=s["id"])]
    if ctx.arg("list") == "roleplay" or ctx.params.get("list") == "roleplay":  # SDUI 새 롤플레이(roleplay.new_screen)
        from ... import roleplay
        return roleplay.sdui_start(ctx)
    _owner_only(ctx)
    backend = str(ctx.arg("b") or ctx.text("backend") or "claude")
    extra = {} if backend == "claude" else {"backend": backend}
    if ctx.arg("m"):  # 레포 없는 backend(openrouter): 레포 대신 모델
        repo_id, extra["model"] = 0, str(ctx.arg("m"))
    else:
        try:
            repo_id = int(ctx.arg("r") or ctx.text("repo"))
        except (TypeError, ValueError):
            raise UiError("레포를 골라 주세요") from None
    files = _file_ids(ctx)
    if not msg and not files:
        raise UiError("첫 메시지를 적거나 파일을 붙여 주세요")
    d = _DRAFTS.get((ctx.user.id, repo_id)) if repo_id else None
    if d and d["b"] == backend:  # 첫 메시지 전에 칩에서 고른 것(DV-608)
        extra.update({k: d[k] for k in ("model", "effort") if d[k]})
        if d["wt"]:
            extra["worktree"] = True
    if ctx.arg("tf") and repo_id:  # [그리핀에서 이어 얘기하기]로 연 새 대화(LEADER-618) — 첫 메시지가 링크뿐이라 제목도 따로
        extra.update(tf_root=str(ctx.arg("tf")), title=str(ctx.arg("title") or ""))
    s = _call(_engine(ctx).create_session, repo_id, msg, files, **extra)
    _DRAFTS.pop((ctx.user.id, repo_id), None)
    ctx.invalidate(TOPIC)
    return [back(), navigate("admin.cc/session", s=s["id"])]  # 새 세션 화면은 빼고 대화로 — 뒤로 가면 세션 목록


@ui_action("admin.cc/new", "to_schedule")
def to_schedule(ctx: UiContext):
    """새 세션 [+]의 "이 프롬프트를 예약으로"(DV-544): 쓴 글을 프롬프트 칸에 채워 예약 만들기를 연다.
    위에서 고른 에이전트도 들고 간다(LEADER-701 — 전에는 Claude Code만 됐다). bash는 예약이 없어 거기서 Claude Code로 고른다."""
    _owner_only(ctx)
    rid = ctx.arg("r") or ctx.text("repo")
    b = ctx.text("backend")
    agent = {"b": b} if b in AUTO_APPROVE else {}  # 레포에서 도는 에이전트(grok·Codex·OpenCode·Kimi Code). 없으면 Claude Code
    return [back(), navigate("admin.cc/schedule/edit", **({"r": rid} if rid else {}), **agent, p=ctx.text("text"))]


# ── 세션 ──

def ask_card(ask: dict, version: int = 0) -> dict:
    p = ask.get("payload") or {}
    aid = ask["id"]
    if ask.get("kind") == "permission":  # 보호 경로 등 Claude Code가 사람에게 물은 도구(설계 7.3)
        if version >= SHEET_RENDERER:  # Claude 앱 권한 카드(LEADER-472): 제목 · 고정폭 명령 · 세로로 꽉 찬 버튼
            return card(
                text(f"{p.get('tool') or '도구'} 작업을 허용할까요?", style="title_small"),
                p.get("summary") and text(p["summary"], style="body_small", font="mono", max_lines=12,
                                          bg="track", radius="md", padding="md", width="fill"),
                button("한 번 허용", call("answer", ask=aid, choice="allow"), width="fill"),
                button("이 세션 동안 항상 허용", call("answer", ask=aid, choice="always"), variant="outlined", width="fill"),
                button("거부", call("answer", ask=aid, choice="deny"), variant="outlined", width="fill"),
                text("항상: 이 세션 안에서 같은 도구·같은 경로는 다시 묻지 않아요. 10분 안에 답이 없으면 거부해요.",
                     style="label_small", color="text_muted"),
                spacing="sm",
            )
        return card(
            text("이 도구를 써도 될까요?", style="title_small"),
            text(f"{p.get('tool', '')} {p.get('summary') or ''}".rstrip(), style="body_small", color="text_muted", max_lines=4),
            text("항상: 이 세션이 끝날 때까지 같은 도구·같은 경로는 묻지 않아요. 10분 안에 답이 없으면 거부해요.",
                 style="body_small", color="text_muted"),
            row(
                button("허용", call("answer", ask=aid, choice="allow")),
                button("거부", call("answer", ask=aid, choice="deny"), variant="outlined"),
                button("항상", call("answer", ask=aid, choice="always"), variant="outlined"),
                spacing="sm", wrap=True,
            ),
            variant="tinted",
        )
    if ask.get("kind") == "choice":  # Claude가 낸 선택지(설계 7.5) — 고르거나 직접 써서 답한다
        return card(
            text(p.get("question") or "골라 주세요", style="title_small"),
            row(*[button(c, call("answer", ask=aid, choice=c), variant="outlined") for c in p.get("choices") or []],
                spacing="sm", wrap=True),
            row(text_field(f"ask_{aid}", placeholder="직접 쓰기", weight=1),
                button("보내기", call("answer", ask=aid, free=1), variant="text"), spacing="sm", align="center"),
            variant="tinted",
        )
    if ask.get("kind") == "tf_send":  # 옛 tf 보내기 확인 카드(LEADER-753) — LEADER-769부터 새로 뜨지 않고, 남은 기록만 그린다
        files = p.get("files") or []
        return card(
            text("tf에 이 지시를 보낼까요?", style="title_small"),
            text(p.get("title") or "", style="body_medium", font_weight="semibold", max_lines=2),
            p.get("preview") and text(p["preview"], style="body_small", color="text_muted", max_lines=3),
            text(f"📎 {' · '.join(files)}", style="body_small", color="text_muted", max_lines=2) if files else None,
            row(button("보내기", call("answer", ask=aid, choice="보내기")),
                button("고쳐 쓰기", call("answer", ask=aid, choice="고쳐 쓰기"), variant="outlined"), spacing="sm", wrap=True),
            row(text_field(f"ask_{aid}", placeholder="고칠 점 쓰기", weight=1),
                button("전하기", call("answer", ask=aid, free=1), variant="text"), spacing="sm", align="center"),
            variant="tinted",
        )
    if ask.get("kind") == "workspace":
        return card(
            text("첫 파일 쓰기예요. 어디서 작업할까요?", style="title_small"),
            p.get("summary") and text(f"{p.get('tool', '')} {p['summary']}", style="body_small", color="text_muted"),
            text(f"worktree: 따로 브랜치에서 · main: 지금 폴더에서({p.get('note') or ''})", style="body_small", color="text_muted"),
            row(
                button("worktree에서", call("answer", ask=ask["id"], choice="worktree")),
                button("main에서", call("answer", ask=ask["id"], choice="main"), variant="outlined"),
                spacing="sm", wrap=True,
            ),
            variant="tinted",
        )
    return card(text(f"답을 기다리는 질문({ask.get('kind')})", style="title_small"),
                row(*[button(c, call("answer", ask=ask["id"], choice=c), variant="outlined") for c in p.get("choices") or []],
                    spacing="sm", wrap=True), variant="tinted")


def todo_nodes(items: list[dict]) -> list[dict]:
    return [text(f"{TODO_MARK.get(i.get('status'), '○')} {i.get('text', '')}", style="body_small",
                 color="text_muted" if i.get("status") == "completed" else None) for i in items]


LIVE_REFRESH = 5  # 지금 턴이 도는 대화 화면을 앱이 알림 없이도 다시 받는 간격(초, 화면 refresh — DV-480)
ASK_HINT = "질문의 답은 위 카드에서 보내요 · 여기 글은 턴이 끝난 뒤 가요"
STOP = button("중지", call("stop"), variant="text")
ARCHIVED_HINT = "보관한 세션이에요 · 위 [다시 시작]으로 이어 가요"


def archived_card() -> dict:
    """보관한 세션 머리: 대화는 그대로 · [다시 시작](같은 Claude Code 세션을 --resume)."""
    return card(
        row(icon("archive", color="text_muted"),
            text("보관한 세션이에요. 대화는 그대로 남아 있어요.", style="body_medium", weight=1),
            button("다시 시작", call("reopen"), variant="tonal", icon="unarchive"), spacing="sm", align="center"),
        variant="tinted",
    )


def _answer(value: str, spans: bool = False, rich: bool = False, live: bool = False) -> dict:
    """Claude 답 본문. rich(렌더러 11): 글자 꾸밈·블록 간격을 서버가 정한다(간격은 블록 padding, 바깥은 spacing none).
    live: 지금 흘러오는 답 — 안 닫힌 ```moonlet-ui 블록은 '그리는 중…'(UX-286)."""
    return column(*blocks(value, link_spans=spans, rich=rich, live=live), spacing="none" if rich else "xs", width="fill")


def live_card(live: dict | None, stoppable: bool = False, spans: bool = False, rich: bool = False) -> dict | None:
    """지금 턴의 고정 프레임: 본문 → 작업 목록 → 상태 줄(끝에 [중지] — 입력창 바로 위라 쓸 때 바로 찾는다, issue #234).
    spans: 링크를 글 안에서 색으로(렌더러 10). rich: 글자 꾸밈(렌더러 11)."""
    if not live:
        return None
    answered = bool(live.get("answered"))
    label, tone = ("연결 복구 중", "idle") if live.get("offline") else ("답 끝", "idle") if answered else ("실행 중", "live")
    return card(
        live.get("text") and _answer(live["text"], spans, rich, live=not answered),
        *todo_nodes(live.get("todos") or []),
        row(status(label, tone, style="dot_text"),
            text(live.get("status") or "", style="label_small", color="text_muted", weight=1),
            stoppable and STOP, spacing="sm", align="center"),
        *job_rows(live),
    )


JOB_WORDS = {"bash": "명령", "agent": "서브에이전트", "workflow": "워크플로", "other": "작업"}


def job_rows(live: dict) -> list[dict]:
    """답 끝(AR-35 4.1): 남은 백그라운드 작업마다 `⚙ <명령·설명> · <종류> · 경과 [멈추기]`. 답 앞에는 그리지 않는다."""
    if not live.get("answered"):
        return []
    return [row(text(f"⚙ {j.get('label', '')} · {JOB_WORDS.get(j.get('kind'), '작업')} · {j.get('elapsed', '')}",
                     style="label_small", color="text_muted", max_lines=2, weight=1),
                button("멈추기", call("stop_job", job=j["id"]), variant="text"), spacing="sm", align="center")
            for j in live.get("jobs") or [] if j.get("id")]


def live_now(live: dict | None) -> list[dict]:
    """렌더러 12 지금 턴: 바탕 없는 본문 → 작업 목록 → 움직이는 점 + 짧은 상태 글(Claude 앱 'Noodling…'). 중지는 입력창 오른쪽.
    답 끝(AR-35)이면 움직이는 점 대신 멈춘 상태 줄 + 작업 줄."""
    if not live:
        return []
    now = (status(live["status"], "idle", style="dot_text") if live.get("offline")  # 회색 — 빨강은 엔진이 알린 '끊김'
           else status(live.get("status") or "답 끝", "idle", style="dot_text") if live.get("answered")
           else status(live.get("status") or "생각하는 중…", "live", style="working"))
    return [n for n in (
        live.get("text") and _answer(live["text"], True, True, live=not live.get("answered")),
        *todo_nodes(live.get("todos") or []),
        now,
        *job_rows(live),
    ) if n]


def _file_row(label: str, path: str, link) -> dict:
    """파일 한 줄 + [받기](서명 링크를 브라우저로, P3). link가 없으면(시험) 글만."""
    return row(text(label, style="label_small", color="text_muted", max_lines=2, weight=1),
               link and button("받기", link(path), variant="text"), spacing="sm", align="center")


IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def _attachment(f: dict, link, url) -> dict:
    """렌더러 12 말풍선 안 첨부: 사진은 작은 그림(누르면 크게), 그 밖은 파일 칩(이름·형식, 누르면 받기)."""
    name, path = f.get("name", ""), f["path"]
    if url and name.lower().endswith(IMAGE_EXT):
        return image(url(path), shape="rounded", scale="crop", aspect=1.0, width=120, description=name, click=link(path))
    kind = name.rsplit(".", 1)[-1].upper() if "." in name else "파일"
    return row(icon("description", color="text_muted"),
               column(text(name, style="label_medium", max_lines=1), text(kind, style="label_small", color="text_muted"),
                      spacing="none", weight=1),
               spacing="sm", align="center", bg="track", radius="md", padding=["xs", "sm"],
               click=link and link(path))


def user_bubble(body: str | None, files: list[dict], dark: bool = False) -> dict:
    """내 메시지(렌더러 11, DV-411): 오른쪽 말풍선. Claude 답은 바탕 없는 본문이라 바탕·자리로 말한 사람이 갈린다.
    왼쪽을 xxl 비워 긴 글도 화면 끝까지 차지 않게 한다(짧은 글은 오른쪽 끝에 붙는다).
    dark(렌더러 12): 회색 면 + 본문 글자색(LEADER-472). 면은 surface_container_high — 라이트 surface_raised는 바탕과 같은 흰색이라
    말풍선이 안 보인다(LEADER-505, Moonlet 테마 그대로)."""
    # 붙여 넣은 링크(대화 링크 등)는 글 안에서 누른다(DV-437). 앱 안 주소는 이름으로 보인다(`그리핀 대화 #12`, LEADER-661)
    shown, found = named_links(body) if body else (body, [])
    return row(
        column(body and text(shown, style="body_large", color="text" if dark else "on_accent_soft", links=found or None),
               *files, bg="surface_container_high" if dark else "accent_soft", radius="lg", padding=["sm", "md"], spacing="xs"),
        arrange="end", width="fill", padding=["none", "none", "none", "xxl"],
    )


def waiting_node(waiting: dict | None) -> dict | None:
    """답하는 중에 보낸 대기 말풍선(LEADER-656, Claude 앱): 입력창 바로 위에 오른쪽 말풍선, 그 아래 [취소]·[지금 보내기].
    대화에는 아직 없다 — 지금 턴이 끝나면 엔진이 대화에 넣어 보낸다.
    [취소]는 말풍선마다 그 하나를 거둬 입력창으로 되돌린다(LEADER-700 — LEADER-680의 "지우기 없음"을 바꿈).
    [지금 보내기]는 기다리는 글을 모두 보내므로 맨 아래 말풍선 줄에 하나, 도는 턴에 바로 넣을 수 있을 때(엔진 now)만 — 모든 엔진 같은 뜻(LEADER-739).
    바로 넣을 길이 없는 엔진은 [지금 보내기]가 지금 답을 멈추고 보낸다 — 버튼 바로 왼쪽에 엔진 now_note 글(#595, UX-190).
    멈추는 중이면 버튼 없이 그 글만. 글은 남는 너비를 채워 끝 정렬, 길면 두 줄로 접힌다(버튼을 밀지 않게).
    말풍선과 그 아래 버튼 줄은 key를 단 한 덩이 — 앱이 새 말풍선은 펼치고 [취소]한 것만 접는다(issue #603)."""
    items = (waiting or {}).get("items") or []
    if not items:
        return None
    out = []
    for i, w in enumerate(items):
        last = i == len(items) - 1
        bubble = row(
            column(w.get("text") and text(w["text"], style="body_large", color="text", max_lines=6),
                   *[text(f"📎 {f}", style="label_medium", color="text_muted", max_lines=1) for f in w.get("files") or []],
                   bg="surface_container_high", radius="lg", padding=["sm", "md"], spacing="xs"),
            arrange="end", align="center", spacing="xs", width="fill", padding=["none", "none", "none", "xxl"],
        )
        note = last and waiting.get("now_note") and text(waiting["now_note"], style="label_medium", color="text_muted", max_lines=2,
                                                         align="end", weight=1)
        now = last and waiting.get("now") and button("지금 보내기", call("send_now"), variant="text")
        buttons = row(button("취소", call("cancel_waiting", id=w["id"]), variant="text"), note, now,
                      arrange="end", align="center", width="fill")
        out.append(keyed(column(bubble, buttons, spacing="xs"), f"w:{w['id']}"))
    return column(*out, spacing="xs")


LOW_CONTEXT = 20  # 이 %(남은 양) 이하면 턴 끝 줄을 눈에 띄게


def event_node(ev: dict, link=None, spans: bool = False, rich: bool = False, tf: dict | None = None) -> dict | None:
    """저장된 이벤트 하나 → 노드(그리지 않는 것은 None). 순수 함수.
    link(path) → 그 파일을 받는 명령. 올린 파일과 Claude가 만들거나 고친 파일(Write·Edit 등)에 [받기]를 붙인다.
    spans: 링크를 글 안에서 색으로(렌더러 10). rich: 글자 꾸밈·내 메시지 말풍선(렌더러 11).
    tf: tf_states() — 있으면 tf에 맡긴 지시를 티켓 카드로, 한도로 못 깨운 알림 줄에 [요약해 줘]를 붙인다."""
    kind, d = ev.get("kind"), ev.get("data") or {}
    if kind == "user":
        files = [_file_row(f"📎 {f.get('name', '')}", f["path"], link) for f in d.get("files") or [] if f.get("path")]
        if rich:
            return user_bubble(d.get("text"), files)
        return card(d.get("text") and text(d["text"], style="body_medium"), *files, variant="tinted")
    if kind == "text":
        return _answer(d.get("text", ""), spans, rich)
    if kind == "tool":
        line = f"▸ {d.get('name', '')} {d.get('summary', '')}".rstrip()
        if d.get("path"):
            return _file_row(line, d["path"], link)
        return text(line, style="label_small", color="text_muted", max_lines=2)
    if kind == "file" and d.get("path"):  # moonlet-files 스킬로 Claude가 보낸 파일(DV-436)
        return _file_row(f"📎 {d.get('name', '')}", d["path"], link)
    if kind == "tool_result" and not d.get("ok", True):
        return text(f"  ✕ {d.get('summary', '')}", style="label_small", color="danger", max_lines=3)
    if kind == "todos":
        return column(*todo_nodes(d.get("items") or []), spacing="none")
    if kind == "shell":  # `! 명령` 결과(LEADER-740) — 렌더러 12 chat()은 두 줄로 따로 넣는다
        return column(*shell_nodes(d), spacing="xs", width="fill")
    if kind == "turn_end":
        if d.get("status") == "error":
            return text(inline(f"턴 실패: {d.get('error') or d.get('result') or ''}"), style="label_small", color="danger")
        left = context_left(d)
        bits = [f"{(d.get('duration_ms') or 0) / 1000:.0f}초" if d.get("duration_ms") else "",
                f"컨텍스트 {left}% 남음" if left is not None else ""]
        if isinstance(d.get("usage"), dict):  # OpenRouter 턴(AR-33): 입력·출력 토큰과 그 턴 비용
            u = d["usage"]
            bits += [f"입력 {u.get('prompt_tokens') or 0:,} · 출력 {u.get('completion_tokens') or 0:,} 토큰",
                     money(d.get("cost_usd")) or ""]
        # 금액은 빼고 컨텍스트 남은 양(DV-429, 사람 지시). 20% 이하면 곧 자동 압축되니 주황으로.
        # '턴 끝' 머리말은 내부 용어라 빼고, 보일 값이 없으면 줄을 내지 않는다(#594).
        bits = [b for b in bits if b]
        if not bits:
            return None
        return text(" · ".join(bits), style="label_small",
                    color="warning" if left is not None and left <= LOW_CONTEXT else "text_muted")
    if kind == "notice":  # 엔진 안내는 `경로`처럼 마크다운이라 기호를 걷어 낸다(#235). 도구 요약은 명령 원문이라 그대로 둔다.
        if d.get("preview_state") == "open" and preview_notice(ev):  # 미리보기 열림 → 카드(UX 명세 DV-22131 7절)
            from .preview import chat_card
            return chat_card(d)
        return text(inline(d.get("text", "")), style="label_small", color="text_muted")
    if kind == "answer":
        return text(f"답: {d.get('choice', '')}", style="label_small", color="text_muted")
    if kind == "tf_ticket" and tf is not None:  # tf에 맡긴 지시 → 티켓 카드(AR-32 4.2)
        return tf_ticket_card(d, tf)
    if kind == "tf_ask" and tf is not None:  # 결정 카드(AR-32 4.5) — 같은 티켓 카드가 또 오면 마지막 것만
        return tf_ask_card(d, tf) if tf["last_ask"].get(d.get("ticket")) == ev.get("seq") else None
    if kind in ("tf_notice", "tf_unwoken"):
        return tf_notice_line(kind, d, tf is not None and kind == "tf_unwoken" and d.get("reason") == "limit")
    if kind in TF_LINES:  # 카드를 그릴 정보가 없을 때(시험·옛 화면)는 한 줄로
        return text(inline(tf_line(kind, d)), style="label_small", color="text_muted", max_lines=3)
    return None


TF_KIND = {"report": "보고", "decision": "결정 요청", "done": "끝남"}
TF_LINES = ("tf_ticket", "tf_notice", "tf_unwoken", "tf_ask")
TF_TTL = 5.0  # 대화 화면이 board를 다시 읽는 간격(초) — 실시간 갱신이 잦아도 tf를 한 번만 부른다
BAND_DEPTH = 5  # 진행 띠가 블로커를 따라 내려가는 깊이(지시 → 하위 일 → 그 하위 일 …)
_TF_BOARDS: dict[str, tuple[float, dict | None]] = {}  # 노드 → (읽은 시각, board 또는 못 읽음)
PREFIX_TTL = 300.0  # 티켓 번호 접두어(모듈 구성)는 잘 안 바뀐다
_TF_PREFIXES: dict[str, tuple[float, tuple[re.Pattern | None, dict[str, int]]]] = {}  # 노드 → (읽은 시각, (번호 정규식, 가장 큰 번호))
_TF_ANSWERS: dict[str, str] = {}  # 답한 결정 → "답함" 줄(끝난 티켓은 바뀌지 않으니 한 번만 show)
SUMMARIZE = "tf 소식({tickets})을 mcp__moonlet_tf__show로 읽고 3줄 안으로 요약해 줘. 짚을 점도 말해 줘."
DELEGATE = ("지금까지 얘기한 것을 tf 지시로 맡기려 한다. 첫 줄 요약·배경·약어 풀기 형식으로 초안을 쓰고 "
            "대화에 먼저 보여 주고, 내가 확인하면 그 말을 owner_said로 mcp__moonlet_tf__send를 불러라.")


def tf_line(kind: str, d: dict) -> str:
    if kind == "tf_ticket":
        return f"📮 tf에 맡겼어요: {d.get('ticket', '')} {d.get('title', '')}"
    if kind == "tf_ask":
        return f"🗳 결정 요청 {d.get('ticket', '')} {d.get('title', '')} — tf 메뉴에서 답해 주세요"
    items = " · ".join(f"{i.get('ticket', '')} {TF_KIND.get(i.get('kind'), '소식')}" for i in d.get("items") or [])
    if kind == "tf_unwoken" or d.get("wake") == "closed":
        return f"🔔 tf 소식: {items} — {d.get('text') or '끝난 대화예요 — 알림만 남겼어요'}"
    return f"🔔 tf 소식: {items} — 곧 Claude가 요약해요"


def tf_notice_line(kind: str, d: dict, summarize: bool) -> dict:
    """알림 줄: 종 + 소식 한 줄. 한도를 넘어 깨우지 못했으면 [요약해 줘](보통 메시지로 보낸다, 4.3)."""
    line = text(inline(tf_line(kind, d)), style="label_small", color="text_muted", max_lines=3, weight=1)
    if not summarize:
        return line
    tickets = "·".join(str(i.get("ticket", "")) for i in d.get("items") or [])
    return row(line, button("요약해 줘", call("tf_summarize", tickets=tickets), variant="text"), spacing="sm", align="center")


def tf_board(ctx: UiContext, node_id: str, ttl: float = TF_TTL) -> dict | None:
    """그 노드의 board(ttl 동안 기억). 못 읽으면 None — 카드는 상태 없이 그린다."""
    hit = _TF_BOARDS.get(node_id)
    # 읽은 뒤 tf 사건이 왔으면 ttl 전이라도 다시 읽는다(진행 띠가 한 박자 늦지 않게). 다시 읽는 수는 화면 그리기가 아니라 tf 사건 수만큼이다.
    if hit and time.time() - hit[0] < ttl and hit[0] >= tfcore.CHANGED_AT.get(node_id, 0):
        return hit[1]
    board = None
    node = next((n for n in tfcore.load_nodes(ctx.app.state.settings) if n.id == node_id), None)
    if node is not None:
        try:
            board = ctx.app.state.tf.board(node)
        except tfcore.TfError:
            board = None
    _TF_BOARDS[node_id] = (time.time(), board)
    return board


def tf_node(ctx: UiContext, node_id: str):
    return next((n for n in tfcore.load_nodes(ctx.app.state.settings) if n.id == node_id), None)


def tf_openable(ctx: UiContext, node_id: str) -> bool:
    """이 사람이 그 tf 인스턴스의 티켓 화면(tf/ticket)을 열 수 있나 — tf 화면과 같은 권한 검사(tf.granted_instances).
    못 여는 사람(가족 노바 대화, LEADER-1177)에게는 카드·진행 띠·글 속 번호를 누를 수 없게 그린다(UX-354 — 누르면 403이었다)."""
    granted = tfcore.granted_instances(ctx.session, ctx.user)
    if granted is None:
        return True
    node = tf_node(ctx, node_id)
    return node is not None and node.instance in granted


def human_turn(is_owner: bool) -> str:
    """사람 차례 상태 글: 집주인에게는 "내 차례", 가족에게는 "집주인 차례"(가족은 tf에 답할 수 없다, UX-354)."""
    return "내 차례" if is_owner else "집주인 차례"


def ticket_pattern(board: dict) -> re.Pattern | None:
    """그 tf의 티켓 번호 꼴(`LEADER-123`). 접두어는 board에 보이는 티켓 번호에서 모은다 + 사람 앞 UP.
    `UTF-8`·`ISO-8601` 같은 글자는 접두어가 아니라 잡히지 않는다.
    board 번호에 인스턴스 접두어가 붙어 와도(`moonlet.LEADER-1`, tf #326) 접두어는 `LEADER`다 — 글에는 대개 옛 꼴로 쓴다(LEADER-684).
    이 tf의 인스턴스 접두어를 붙인 번호도 잡고, 다른 인스턴스 번호(`tftf.DV-1`)의 뒷부분은 잡지 않는다."""
    ids = [x.get("id") or "" for m in board.get("modules") or [] for k in ("todo", "doing", "blocked", "closed")
           for x in m.get(k) or []] + [i.get("id") or "" for i in board.get("inbox") or []]
    split = [app_links.split_ticket(i) for i in ids if tfcore.TICKET_ID.match(i)]
    prefixes = {tid.rsplit("-", 1)[0] for _, tid in split} | {"UP"}
    insts = {inst for inst, _ in split if inst}
    alt = lambda xs: "|".join(sorted(map(re.escape, xs), key=len, reverse=True))  # noqa: E731
    # 경계는 영문·숫자로만 본다 — "DV-45가"처럼 조사가 바로 붙는다
    return re.compile(r"(?<![A-Za-z0-9_.-])" + (rf"(?:(?:{alt(insts)})\.)?" if insts else "")
                      + rf"(?:{alt(prefixes)})-\d+(?![A-Za-z0-9_-])")


def ticket_tops(board: dict) -> dict[str, int]:
    """접두어마다 board에 보이는 가장 큰 번호. 번호는 늘기만 하니 이보다 큰 번호는 이 tf에 아직 없다 —
    Claude가 다른 인스턴스 번호를 접두어 없이 쓴 것(`tftf에서는 … LEADER-1119`)을 없는 티켓 링크로 만들지 않는다(LEADER-684)."""
    tops: dict[str, int] = {}
    for m in board.get("modules") or []:
        for k in ("todo", "doing", "blocked", "closed"):
            for x in m.get(k) or []:
                if tfcore.TICKET_ID.match(x.get("id") or ""):
                    prefix, _, num = app_links.split_ticket(x["id"])[1].rpartition("-")
                    tops[prefix] = max(tops.get(prefix, 0), int(num))
    return tops


def fresh_tops(tops: dict[str, int], board: dict | None, tickets: list[str]) -> dict[str, int]:
    """가장 큰 번호(5분 기억)를 이 대화가 맡긴·물은 티켓과 방금 읽은 board(5초 기억)로 올린다. 막 맡긴 티켓 번호는
    기억한 가장 큰 번호보다 커서 "없는 번호"로 걸러졌다(DV-752 — 03:02에 맡긴 moonlet.LEADER-702가 2분 뒤에도 링크 안 됨)."""
    out = dict(tops)
    found = ticket_tops(board) if board is not None else {}
    for tid in tickets:
        prefix, _, num = app_links.split_ticket(tid)[1].rpartition("-")
        if tfcore.TICKET_ID.match(tid):
            found[prefix] = max(found.get(prefix, 0), int(num))
    for prefix, num in found.items():
        if prefix in out:
            out[prefix] = max(out[prefix], num)
    return out


def tf_prefix(ctx: UiContext, node_id: str) -> tuple[re.Pattern | None, dict[str, int]]:
    hit = _TF_PREFIXES.get(node_id)
    if hit and time.time() - hit[0] < PREFIX_TTL:
        return hit[1]
    board = tf_board(ctx, node_id)
    found = (ticket_pattern(board), ticket_tops(board)) if board is not None else (None, {})
    _TF_PREFIXES[node_id] = (time.time(), found)
    return found


def tf_states(ctx: UiContext, events: list[dict], links: bool = True) -> dict:
    """대화의 tf 카드를 채울 것. 노드마다 board 한 번(5초 기억).
      tickets: {티켓: (상태, 담당 이름)} — board에 없는 티켓은 끝난 지 오래된 것("끝남"). 하위 일을 기다리는 지시의 담당은
               그 하위 일을 하는 모듈이다(지시는 리더에 있지만 일은 블로커가 한다).
      inbox: 읽은 노드마다 답을 기다리는 티켓 · answered: 답한 결정의 "답함" 줄 · last_ask: 티켓마다 마지막 결정 카드 이벤트
      pattern·node: 글 안 티켓 번호를 링크로 만들 정규식과 노드(렌더러 12 이상, links일 때만 — 4.5)."""
    states: dict[str, tuple[str, str]] = {}
    read: set[str] = set()
    inbox: set[str] = set()
    tf_events = [e for e in events if e.get("kind") in ("tf_ticket", "tf_ask")]
    for node_id in {(e.get("data") or {}).get("node") for e in tf_events} - {None, ""}:
        board = tf_board(ctx, node_id)
        if board is None:
            continue
        read.add(node_id)
        inbox.update(i.get("id") for i in board.get("inbox") or [])
        states.update({i["id"]: ("human", "") for i in board.get("inbox") or [] if i.get("id")})  # 사람 차례
        waits: dict[str, list[str]] = {}
        for m in board.get("modules") or []:
            name = tf_ui._module_name(m, board.get("leader", ""))
            for k in ("todo", "doing", "blocked", "closed"):
                for x in m.get(k) or []:
                    states[x["id"]] = ((x.get("status") or "done") if k == "closed" else k, name)
                    if k == "blocked":
                        waits[x["id"]] = list(x.get("blocked_by") or [])
        for tid, blockers in waits.items():
            busy = [states[b][1] for b in blockers if states.get(b, ("closed",))[0] in ("todo", "doing", "blocked")]
            if busy:
                states[tid] = ("blocked", busy[0])
    last_ask = {(e.get("data") or {}).get("ticket"): e.get("seq") for e in tf_events if e.get("kind") == "tf_ask"}
    answered = {}
    for e in tf_events:
        d = e.get("data") or {}
        tid = d.get("ticket")
        if e.get("kind") == "tf_ask" and d.get("node") in read and tid not in inbox:
            answered[tid] = tf_answered(ctx, d["node"], tid)
    # 글 안 번호는 이 대화가 마지막으로 쓴 tf 인스턴스 것으로 본다(없으면 그리핀 기본 tf, LEADER-688)
    node_id = next((d["node"] for e in reversed(tf_events) if (d := e.get("data") or {}).get("node")),
                   ctx.app.state.settings.cc_tf_node)
    # 티켓을 열 수 없는 사람(가족)에게는 카드·번호를 누를 수 없게(UX-354). 노드마다 한 번.
    locked = {n for n in {(e.get("data") or {}).get("node") or "" for e in tf_events} | {node_id}
              if not tf_openable(ctx, n)}
    links = links and node_id not in locked
    pattern, tops = tf_prefix(ctx, node_id) if links and ctx.client_version >= LINK_RENDERER else (None, {})
    if pattern:
        tops = fresh_tops(tops, tf_board(ctx, node_id) if node_id in read else None,
                          [d.get("ticket") or "" for e in tf_events if (d := e.get("data") or {}).get("node") == node_id])
    return {"v": ctx.client_version, "tickets": states, "read": read, "inbox": inbox, "answered": answered,
            "last_ask": last_ask, "pattern": pattern, "tops": tops, "node": node_id,
            "locked": locked, "owner": ctx.user.is_owner}


def tf_answered(ctx: UiContext, node_id: str, tid: str) -> str:
    """답한(또는 inbox에서 빠진) 결정의 한 줄: tf show의 결과 첫 줄. 끝난 것은 바뀌지 않아 한 번만 읽는다."""
    if tid in _TF_ANSWERS:
        return _TF_ANSWERS[tid]
    node = tf_node(ctx, node_id)
    try:
        t = ctx.app.state.tf.show(node, tid) if node is not None else None
    except tfcore.TfError:
        t = None
    if t is None:
        return "답함"  # 못 읽으면 기억하지 않고 다음에 다시
    first = next((ln.strip() for ln in str(t.get("result") or "").splitlines() if ln.strip()), "")
    line = f"답함: {first[:120]}" if first else f"답함 · {tf_ui.STATUS_LABELS.get(t.get('status'), t.get('status') or '')}"
    if t.get("status") in tfcore.CLOSED_STATUSES:
        _TF_ANSWERS[tid] = line
    return line


def tf_ask_card(d: dict, tf_info: dict) -> dict:
    """결정 카드(AR-32 4.5): 번호 · 제목 · 질문 · tf가 준 선택지 버튼 + 코멘트 칸. 버튼은 서버가 바로 tf에 답한다
    (Claude 턴을 거치지 않고 시간 제한도 없다). inbox에서 빠졌으면(여기든 tf 메뉴든 이미 답함) "답함: …" 줄."""
    tid, node_id = str(d.get("ticket") or ""), str(d.get("node") or "")
    word = TF_KIND.get(d.get("kind"), "결정 요청")
    answered = tf_info["answered"].get(tid)
    choices = [str(c) for c in d.get("choices") or []] or ["확인"]
    open_ticket = tf_info["v"] >= LINK_RENDERER and node_id not in tf_info.get("locked", ()) and button(
        "tf에서 보기", open_menu("tf", "tf/ticket", node=node_id, t=tid), variant="text")
    if answered:  # 끝난 결정은 티켓 카드와 같은 가벼운 블록(LEADER-598). 답을 기다리는 카드는 눈에 띄게 tinted 그대로.
        return tf_block(
            text(f"{word} · {tid}", style="label_small", color="text_muted"),
            text(d.get("title") or tid, style="body_medium", font_weight="medium", max_lines=2),
            row(icon("check_circle", size="s", color="text_muted"),
                text(answered, style="body_small", color="text_muted", max_lines=2, weight=1), open_ticket,
                spacing="sm", align="center"),
        )
    needs = [c for c in choices if c in tf_ui.NEEDS_COMMENT]
    return card(
        row(text(f"{word} · {tid}", style="label_small", color="text_muted", weight=1), open_ticket,
            spacing="sm", align="center"),
        text(d.get("title") or tid, style="title_small", max_lines=2),
        d.get("question") and text(inline(d["question"]), style="body_small", color="text_muted", max_lines=8),
        # 첫 번째라서 채우지 않는다 — 추천 안만(LEADER-920)
        row(*[button(c, call("tf_answer", node=node_id, ticket=tid, choice=c),
                     variant="filled" if c.endswith(tfcore.RECOMMENDED) else "outlined")
              for c in choices], spacing="sm", wrap=True),
        text_field(f"tfnote_{tid}", placeholder="코멘트(선택)", multiline=True),
        needs and text(f"{'·'.join(needs)}{tf_ui._josa(needs[-1], '은')} 코멘트를 적어야 해요", style="label_small",
                       color="text_muted"),
        variant="tinted",
    )


def tf_session_links(ctx: UiContext, sid: int) -> dict | None:
    """이 세션에 이어진 tf 지시(AR-32 4.6, 진행 띠·tf 지시 목록):{links, open: 아직 진행 중인 지시, waiting: 사람 차례 티켓(보고·결정)}.
    연결 표 + board 한 번. 연결이 없거나 엔진을 못 읽으면 None(칩 없음). board를 못 읽으면 open·waiting은 None."""
    try:
        links = _engine(ctx).tf_links(sid)
    except (EngineOff, EngineError):
        return None
    if not links:
        return None
    # 이 대화가 마지막으로 맡긴 인스턴스의 지시만(세션 레포의 tf로 보낸다, LEADER-688 — 다른 인스턴스의 같은 번호와 섞지 않게)
    node_id = links[-1].get("node") or ctx.app.state.settings.cc_tf_node
    links = [x for x in links if (x.get("node") or node_id) == node_id]
    board = tf_board(ctx, node_id)
    if board is None:
        return {"links": links, "open": None, "waiting": None, "node": node_id}
    rows = tfcore.open_rows(board)
    roots = {x["root"] for x in links}
    owner = {i["id"]: tfcore.linked_root(board, i["id"], i.get("trace"), roots) for i in board.get("inbox") or [] if i.get("id")}
    waiting = [i for i in board.get("inbox") or [] if owner.get(i.get("id"))]
    return {"links": links, "open": [x for x in links if x["root"] in rows], "waiting": waiting, "node": node_id,
            "band": band_entries(links, board, owner)}


def band_entries(links: list[dict], board: dict, owner: dict[str, str | None]) -> list[dict]:
    """진행 띠의 줄(LEADER-582): 이 대화가 맡긴 지시 중 아직 안 끝난 것(board에 열려 있는 것), 최근 것이 위.
    지시마다 블로커를 따라 내려가 지금 일하는 티켓(chain 끝)을 찾는다 — Leader가 하위 모듈에 넘겼으면 그 하위 티켓의 진행 한 줄.
    ask: 이 지시 흐름에서 집주인 답을 기다리는 결정(블로커 길 위의 사람 앞 티켓, 없으면 linked_root가 이 지시인 결정)."""
    rows = tfcore.open_rows(board)
    inbox = {i["id"]: i for i in board.get("inbox") or [] if i.get("id")}
    out, seen = [], set()
    for link in sorted(links, key=lambda x: -(x.get("id") or 0)):
        root = link["root"]
        if root in seen or root not in rows:
            continue
        seen.add(root)
        chain, ask = [rows[root]], None
        while len(chain) < BAND_DEPTH:
            blockers = chain[-1].get("blocked_by") or []
            ask = next((inbox[b] for b in blockers if b in inbox), None)
            nxt = next((rows[b] for b in blockers if b in rows and rows[b] not in chain), None)
            if ask or nxt is None:
                break
            chain.append(nxt)
        ask = ask or next((i for tid, i in inbox.items() if owner.get(tid) == root and not tfcore.is_report(i)), None)
        out.append({"root": rows[root], "title": link.get("title") or rows[root].get("title") or root, "chain": chain, "ask": ask})
    return out


# 진행 띠 단계 색(LEADER-587): 처리 중 초록 · 하위 일 기다림 청록 · 대기 회색 · 내 답 기다림만 노란 알약(눈에 띄게)
BAND_TONES = {"doing": "live", "blocked": "done", "todo": "idle"}


def band_stage(e: dict) -> tuple[str, str]:
    """진행 띠 한 줄의 단계 글·색: 내 답 기다림 / 하위 일 기다림 / 처리 중 / 대기.
    단계는 지시가 직접 맡긴 티켓(chain[1], 없으면 지시 자신) 기준 — 블로커 끝은 다른 지시의 일일 수 있다(LEADER-587, DV-585 → DV-577)."""
    if e["ask"]:
        return "내 답 기다림", "human"
    col = band_own(e)["column"]
    return tf_ui.STATUS_LABELS.get(col, col), BAND_TONES.get(col, "idle")


def band_own(e: dict) -> dict:
    """지시가 직접 맡긴 티켓(Leader가 넘긴 하위 티켓). 넘기지 않았으면 지시 자신."""
    return e["chain"][1] if len(e["chain"]) > 1 else e["chain"][0]


def band_who(e: dict, names: dict[str, str]) -> str:
    """행 첫 줄의 담당: 지금 그 일을 맡은 모듈 이름(Leader가 안 넘겼으면 "리더", LEADER-797)."""
    return tf_ui._who(names, band_own(e).get("to") or "")


def band_line(e: dict, names: dict[str, str]) -> str:
    """행의 진행 한 줄: 내 답을 기다리면 그 결정, 아니면 직접 맡은 티켓과 그 진행(예: `구축 · DV-585 — PR #364 머지 대기`).
    직접 맡은 티켓에 진행 글이 없고 다른 일을 기다리면 `기다리는 일: 구축 · DV-577 대화 검색 — …`(남의 일을 내 진행으로 읽지 않게, LEADER-587)."""
    root, own, ask = e["root"], band_own(e), e["ask"]
    if ask:
        return f"내 답 기다림: {ask['id']} {ask.get('title') or ''}".strip()
    if not own.get("progress") and len(e["chain"]) > 2:
        end = e["chain"][-1]
        what = f"{tf_ui._who(names, end.get('to') or '')} · {end['id']} {end.get('title') or ''}".strip()
        return " — ".join(x for x in (f"기다리는 일: {what}", end.get("progress")) if x)
    who = tf_ui._who(names, own.get("to") or "")
    head = f"{who} · {own['id']}" if own is not root else who
    return " — ".join(x for x in (head, own.get("progress")) if x)


# 진행 띠 접는 기준(LEADER-590): 지시가 이만큼 이하면 접지 않고 행을 바로 보인다. 넘으면 요약 한 줄로 접는다.
BAND_FOLD_OVER = 2


def tf_band(summary: dict | None, board: dict | None, sid: int, v: int, locked: bool = False) -> dict | None:
    """입력창 바로 위 진행 띠(LEADER-582 → 587 → 590 → 797): 행은 지시마다 [상태 점(내 답 기다림은 노란 알약) · 번호 · 담당]
    + 제목 두 줄까지. 누르면 그 tf 티켓(내 답 기다림이면 그 결정)을 바로 연다. 행 안에 접힌 메모는 없다(두 단계 접힘 금지).
    지시가 [BAND_FOLD_OVER]개 이하면 행을 그대로, 넘으면 "tf 진행 중 N · 내 답 N" 한 줄로 접고 펼치면 모든 행을 보인다.
    접음·펼침은 앱이 기기에 기억한다(disclosure remember, 렌더러 19 — 18 앱은 화면을 열 때마다 접힌 채).
    렌더러 18 앱은 화면 dock(입력창 위에 떠 있는 버블)에, 17 이하는 본문 끝에 넣는다(cc.session). 끝난 지시는 board에서 빠져 띠에서도 사라진다.
    locked: 티켓을 열 수 없는 사람(가족, UX-354) — 행을 누를 수 없고, 답할 수 없는 "내 답"을 세지 않고, [모두 보기]가 없다."""
    entries = (summary or {}).get("band") or []
    if not entries:
        return None
    node_id = summary["node"]
    names = {m["address"]: tf_ui._module_name(m, (board or {}).get("leader", "")) for m in (board or {}).get("modules") or []}
    asks = 0 if locked else sum(1 for e in entries if e["ask"])
    rows = []
    for e in sorted(entries, key=lambda e: not e["ask"]):  # 내 답을 기다리는 행이 위 — 목록이 길어 스크롤돼도 먼저 보이게
        _, tone = band_stage(e)
        root, ask = e["root"], (None if locked else e["ask"])
        target = ask["id"] if ask else band_own(e)["id"]
        go = None if locked else open_menu("tf", "tf/ticket", node=node_id, t=target) if v >= LINK_RENDERER else open_menu("tf")
        mark = status("내 답", "human") if ask else status("", tone, style="dot")
        who = band_who(e, names)
        rows.append(column(
            row(mark, text(f"{root['id']} · {who}" if who else root["id"], style="label_small", color="text_muted",
                           max_lines=1, weight=1), spacing="sm", align="center"),
            text(e["title"], style="body_medium", max_lines=2),
            spacing="none", width="fill", padding=["xs", "none"], click=go,
        ))
    if len(entries) <= BAND_FOLD_OVER:
        return column(*rows, spacing="xs")
    summary_head = row(text(f"tf 진행 중 {len(entries)}", style="label_medium", color="text_muted"),
                       asks and status(f"내 답 {asks}", "human"), spacing="sm", align="center")
    return disclosure(
        " · ".join(x for x in (f"tf 진행 중 {len(entries)}", asks and f"내 답 {asks}") if x),
        *rows,
        not locked and button("이 대화의 tf 지시 모두 보기", navigate("admin.cc/session/tickets", s=sid), variant="text"),
        head=summary_head, scroll=True, remember="cc.tf_band",
    )


def band_topics(summary: dict | None) -> list[str]:
    """진행 띠의 티켓마다 갱신 주제 — 진행 한 줄·상태가 바뀌면 이 화면을 다시 그린다(tf watch, 거의 실시간)."""
    if not summary:
        return []
    ids = {x["root"] for x in summary["links"]}
    for e in summary.get("band") or []:
        ids.update(t["id"] for t in e["chain"])
        if e["ask"]:
            ids.add(e["ask"]["id"])
    return [f"tf:{summary['node']}:{t}" for t in sorted(ids)]


@ui_screen("admin.cc/session/tickets")
def session_tickets(ctx: UiContext) -> dict:
    """이 대화의 tf 지시(좌상단 배지 메뉴 [모두 보기]를 누르면): 사람 차례인 티켓 → 맡긴 지시(티켓 카드). 누르면 tf 메뉴의 그 티켓."""
    _owner_only(ctx)
    sid = _sid(ctx)
    summary = tf_session_links(ctx, sid)
    if summary is None:
        return screen("이 대화의 tf 지시", empty_state("send", "이 대화에서 tf에 맡긴 지시가 없어요"), topics=[session_topic(sid)])
    node_id = summary["node"]
    v12 = ctx.client_version >= LINK_RENDERER

    def go(tid):
        return open_menu("tf", "tf/ticket", node=node_id, t=tid) if v12 else open_menu("tf")
    waiting = [list_item(i.get("title") or i["id"], overline=f"{TF_KIND.get('report' if tfcore.is_report(i) else 'decision')} · {i['id']}",
                         leading=icon("task_alt", color="accent"), trailing=icon("chevron_right", color="text_muted"),
                         action=go(i["id"])) for i in summary["waiting"] or []]
    # 이어 받은 티켓도 맡긴 지시와 한 섹션(집주인 지시 LEADER-797 — 구분이 의미 없다)
    events = [{"kind": "tf_ticket", "data": {"ticket": x["root"], "title": x.get("title") or x["root"], "node": node_id}}
              for x in reversed(summary["links"])]
    info = tf_states(ctx, events, links=False)
    sent = [tf_ticket_card(e["data"], info) for e in events]
    return screen(
        "이 대화의 tf 지시",
        waiting and section("답을 기다려요"),
        *waiting,
        sent and section("맡긴 지시"),
        *sent,
        topics=[session_topic(sid), "tf"],
    )


def link_tickets(node, tf_info: dict | None):
    """Claude 글 안의 tf 티켓 번호를 tf 티켓 화면 링크로(렌더러 12, 4.5). 코드·이미 링크인 조각은 건드리지 않는다."""
    pattern = tf_info and tf_info.get("pattern")
    if not pattern:
        return node
    for n in walk_nodes(node):
        if n.get("type") != "text" or not pattern.search(n.get("text") or ""):
            continue
        n["runs"] = ticket_runs(n.get("runs") or [{"text": n["text"]}], tf_info)
    return node


def ticket_runs(parts: list[dict], tf_info: dict | None) -> list[dict]:
    """글자 조각 안의 tf 티켓 번호를 링크 조각으로 가른다(link_tickets와 네이티브 대화 데이터가 같이 쓴다, LEADER-704)."""
    pattern = tf_info and tf_info.get("pattern")
    if not pattern:
        return parts
    url = lambda tid: app_links.tf_ticket(tf_info["node"], tid)  # noqa: E731
    tops = tf_info.get("tops") or {}

    def known(tid: str) -> bool:  # board의 가장 큰 번호보다 크면 이 tf에 없는 번호(ticket_tops)
        prefix, _, num = app_links.split_ticket(tid)[1].rpartition("-")
        return prefix not in tops or int(num) <= tops[prefix]

    out = []
    for part in parts:
        if part.get("code") or part.get("url"):
            out.append(part)
            continue
        at = 0
        for m in filter(lambda m: known(m.group(0)), pattern.finditer(part["text"])):
            out.append({**part, "text": part["text"][at:m.start()]})
            out.append({**part, "text": m.group(0), "url": url(m.group(0))})
            at = m.end()
        out.append({**part, "text": part["text"][at:]})
    return [p for p in out if p["text"]]


def walk_nodes(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk_nodes(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk_nodes(v)


def tf_block(*children, **mod) -> dict:
    """대화 흐름 안의 tf 블록(티켓 카드·답한 결정, LEADER-598): 얇은 테두리 + 모서리 md + 좁은 여백.
    card는 흰 대화 바탕 위에서 테두리 + 그림자 + 모서리 20dp라 무겁다. 첨부 칩(_attachment)과 같은 무게로 맞춘다.
    면을 칠하지 않는 것은 회색 면이 내 말풍선(surface_container_high)과 헷갈리지 않게다."""
    return column(*children, spacing="xs", border="line", radius="md", padding=["sm", "md"], width="fill", **mod)


def tf_ticket_card(d: dict, tf_info: dict) -> dict:
    """티켓 카드(LEADER-598): 윗줄 `tf에 맡김 · 번호` → 제목(두 줄까지, 폭 전부) → `● 상태 · 지금 담당`.
    아이콘은 뺐다 — 윗줄 글이 같은 말을 하고 폭만 먹는다(입력창 위 진행 띠도 같은 이유로 뺌, DV-587).
    상태는 오른쪽 알약이 아니라 아랫줄 점 + 글이라 제목 폭을 먹지 않는다. 누르면 tf 메뉴의 그 티켓(렌더러 12 — 옛 앱은 tf 메뉴 첫 화면)."""
    tid, node_id = str(d.get("ticket") or ""), str(d.get("node") or "")
    state = tf_info["tickets"].get(tid)
    if state is None and node_id in tf_info["read"]:
        state = ("gone", "")
    dot = None
    if state:
        label, tone = {"gone": ("끝남", "done"), "human": (human_turn(tf_info.get("owner", True)), "human")}.get(
            state[0], (tf_ui.STATUS_LABELS.get(state[0], state[0]), tf_ui.STATUS_TONES.get(state[0], "idle")))
        dot = status(label, tone, style="dot_text")
    go = (None if node_id in tf_info.get("locked", ()) else  # 티켓을 열 수 없는 가족에게는 눌림 없음(UX-354)
          open_menu("tf", "tf/ticket", node=node_id, t=tid) if tf_info["v"] >= LINK_RENDERER else open_menu("tf"))
    owner = state and state[0] in ("todo", "doing", "blocked") and state[1]
    return tf_block(
        text(f"tf에 맡김 · {tid}", style="label_small", color="text_muted"),
        text(d.get("title") or tid, style="body_medium", font_weight="medium", max_lines=2),
        dot and row(dot, owner and text(f"· 지금 {owner}", style="label_small", color="text_muted", max_lines=1, weight=1),
                    spacing="xs", align="center"),
        click=go,
    )


# 이벤트 종류 → 말한 사람. 없는 종류(notice 등)는 앞사람을 이어 간다.
SPEAKERS = {"user": "나", "answer": "나", "text": "Claude", "tool": "Claude", "tool_result": "Claude", "todos": "Claude", "file": "Claude"}
SPEAKER_SEED = {"나": 1, "Claude": 0}  # 아바타 색(avatar_<seed % 4 + 1>): 나 = 파랑, Claude = 주황


def speaker_line(who: str) -> dict:
    """메시지 묶음 머리: 아바타 + 이름(DV-404 — 누가 말했는지·메시지 경계를 보인다).
    OpenRouter 답은 모델 짧은 이름이 말한 사람이고, 아바타 색은 이름에서 정한다(AR-33 4.8)."""
    seed = SPEAKER_SEED.get(who, sum(map(ord, who)))
    return row(avatar(who, seed, size="s"), text(who, style="label_large", font_weight="semibold"),
               spacing="sm", align="center", padding=["sm", "none", "none", "none"])


def speaker_of(ev: dict, prev: str | None) -> str | None:
    """이벤트를 말한 사람. OpenRouter 답(text의 data.model)은 모델 짧은 이름 — 모델을 바꾸면 그다음 답부터 이름이 바뀐다."""
    model = (ev.get("data") or {}).get("model") if ev.get("kind") == "text" else None
    return short_model(model) if model else SPEAKERS.get(ev.get("kind"), prev)


def conversation(events: list[dict], link=None, spans: bool = False, rich: bool = False, tf: dict | None = None) -> list[dict]:
    """지난 대화(옛것 위) → 노드. 말한 사람이 바뀌는 자리마다 이름 줄을 넣는다. 순수 함수.
    rich(렌더러 11): 내 메시지는 말풍선이 말한 사람을 보이므로 "나" 이름 줄은 넣지 않는다."""
    out, who = [], None
    for ev in events:
        node = event_node(ev, link, spans, rich, tf)
        if not node:
            continue
        speaker = speaker_of(ev, who)
        if speaker and speaker != who and not (rich and speaker == "나"):
            out.append(speaker_line(speaker))
        who = speaker
        out.append(node)
    return out


# ── 렌더러 12 대화(Claude 앱 모양, LEADER-470·472) ──

TOOL_KINDS = {"Bash": "명령어", "Read": "파일 읽기", "Edit": "파일 수정", "MultiEdit": "파일 수정", "Write": "파일 쓰기",
              "Grep": "검색", "Glob": "검색", "WebSearch": "웹 검색", "WebFetch": "웹 읽기", "Task": "하위 작업", "Agent": "하위 작업"}
GAP_SECONDS = 30 * 60  # 내 말 사이가 이만큼 벌어지면(또는 날이 바뀌면) 시각 구분선


def time_label(at: float, now: float | None = None) -> str:
    """구분선 시각: 오늘이면 '오전 1:22', 다른 날이면 '8월 24일 오후 10:03'(Claude 앱과 같은 꼴)."""
    t = datetime.fromtimestamp(at)
    clock = f"{'오전' if t.hour < 12 else '오후'} {t.hour % 12 or 12}:{t.minute:02d}"
    today = datetime.fromtimestamp(now) if now else datetime.now()
    if t.date() == today.date():
        return clock
    return f"{t.month}월 {t.day}일 {clock}"


def time_divider(at: float, now: float | None = None) -> dict:
    return row(divider(weight=1), text(time_label(at, now), style="label_small", color="text_muted"),
               divider(weight=1), spacing="md", align="center", padding=["md", "none"])


def tools_title(tools: list[dict], failed: int) -> str:
    """접힌 도구 줄 제목: 하나면 '실행됨 <요약>', 여럿이면 '명령어 3개 · 파일 읽기 2개 실행됨'."""
    if not tools:  # 앞 화면에서 넘어온 결과만 남은 묶음
        return "실행 결과" + (f" · 실패 {failed}" if failed else "")
    if len(tools) == 1:
        d = tools[0]
        head = f"{TOOL_KINDS.get(d.get('name', ''), d.get('name', ''))} {d.get('summary', '')}".strip()
        title = f"실행됨 {head}"
    else:
        counts: dict[str, int] = {}
        for d in tools:
            k = TOOL_KINDS.get(d.get("name", ""), "도구")
            counts[k] = counts.get(k, 0) + 1
        title = " · ".join(f"{k} {n}개" for k, n in counts.items()) + " 실행됨"
    return title + (f" · 실패 {failed}" if failed else "")


def tool_group(evs: list[dict], link) -> dict:
    """이어진 도구 실행을 한 줄로 접는다(누르면 펼침). 펼치면 도구마다 한 줄 + 실패 줄 + 쓴 파일의 [받기]."""
    tools = [e.get("data") or {} for e in evs if e.get("kind") == "tool"]
    failed = sum(1 for e in evs if e.get("kind") == "tool_result" and not (e.get("data") or {}).get("ok", True))
    lines = [n for n in (event_node(e, link) for e in evs) if n]
    return disclosure(tools_title(tools, failed), *lines)


def error_line(message: str) -> dict:
    """오류: 경고 아이콘 + 강조색 한 줄(Claude 앱)."""
    return row(icon("warning", size="s", color="danger"), text(inline(message), style="body_medium", color="danger", weight=1),
               spacing="sm", align="center")


# 사용 한도 오류(issue #1135): 엔진 영어 원문 → 한국어 한 줄 + 풀리는 시각. 실제 원문(운영 2026-12-15):
#   Codex  "You've hit your usage limit. … try again at 3:48 PM."
#   Claude "You've hit your limit · resets 4:50pm (Asia/Seoul)" · 주간 "… resets Nov 2 at 7pm (Asia/Seoul)" · "Claude AI usage limit reached|<epoch>"
LIMIT_ERROR = re.compile(r"usage limit|hit your (?:[\w-]+ )?limit|limit reached|out of extra usage|limit\b.*\bresets\b", re.I | re.S)
LIMIT_AT = re.compile(r"(?:try again at|resets)\s+(?:(?P<mon>[A-Z][a-z]{2})[a-z]* (?P<day>\d{1,2})(?:st|nd|rd|th)?,? (?:at )?)?"
                      r"(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<half>[ap]m)\b", re.I)
LIMIT_EPOCH = re.compile(r"\|(\d{10})\b")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def limit_until(message: str, at: float) -> float | None:
    """한도 원문에서 풀리는 시각(epoch). 시각만 있으면 오류가 난 시각([at]) 뒤 처음 오는 그 시각(자정을 넘으면 다음 날). 못 읽으면 None."""
    if m := LIMIT_EPOCH.search(message):
        return float(m.group(1))
    if not (m := LIMIT_AT.search(message)):
        return None
    hour, minute = int(m["hour"]), int(m["min"] or 0)
    if not (1 <= hour <= 12 and minute < 60):
        return None
    hour = hour % 12 + (12 if m["half"].lower() == "pm" else 0)
    base = datetime.fromtimestamp(at)
    if m["mon"]:
        if m["mon"][:3].lower() not in MONTHS:
            return None
        try:
            t = base.replace(month=MONTHS.index(m["mon"][:3].lower()) + 1, day=int(m["day"]), hour=hour, minute=minute, second=0, microsecond=0)
        except ValueError:
            return None
        if t.timestamp() < at - 86400:  # 해를 넘긴 날짜(12월 말 → 1월)
            t = t.replace(year=t.year + 1)
        return t.timestamp()
    t = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return t.timestamp() if t.timestamp() > at else t.timestamp() + 86400


def until_label(until: float, now: float) -> str:
    """풀리는 시각 글: 오늘이면 '오후 3:48', 내일이면 '내일 오전 2:50', 그 뒤면 '11월 2일 오후 7:00'."""
    t, today = datetime.fromtimestamp(until), datetime.fromtimestamp(now).date()
    clock = f"{'오전' if t.hour < 12 else '오후'} {t.hour % 12 or 12}:{t.minute:02d}"
    days = (t.date() - today).days
    return clock if days == 0 else f"내일 {clock}" if days == 1 else f"{t.month}월 {t.day}일 {clock}"


def limit_error(message: str | None, at: float | None, now: float | None = None) -> tuple[str, float | None] | None:
    """사용 한도 오류면 (한국어 문구, 풀리는 시각 또는 None), 아니면 None. 한도를 올리라는 안내는 넣지 않는다(UP-113·150)."""
    if not message or not LIMIT_ERROR.search(message):
        return None
    now = time.time() if now is None else now
    agent = ("Codex" if re.search(r"try again at|codex", message, re.I)
             else "Claude" if re.search(r"resets|claude", message, re.I) else "AI")
    until = limit_until(message, at or now)
    head = f"{agent} 사용 한도에 걸렸어요"
    return (f"{head} · {until_label(until, now)}에 풀려요", until) if until is not None else (head, None)


def turn_error(d: dict, at: float | None, now: float | None) -> tuple[str, float | None]:
    """실패한 턴의 오류 줄 글과, 한도 오류면 풀리는 시각(그 전에는 [다시 받기]를 주지 않는다 — issue #1135)."""
    raw = d.get("error") or d.get("result") or "턴이 실패했어요"
    return limit_error(raw, at, now) or (raw, None)


SHELL_PASS ="다음 답에 넘겨요"  # 결과가 다음 턴 문맥에 들어간다는 표시 — 넘긴 뒤에도 그대로 둔다


def shell_status(d: dict) -> tuple[str, str]:
    """`! 명령` 결과(엔진 shell 이벤트, LEADER-740) 아래 작은 상태 줄: (글, 톤 muted|danger)."""
    st = d.get("status")
    if st == "timeout":
        limit = d.get("limit_s") or 0
        return f"시간 제한({f'{limit // 60}분' if limit >= 60 and not limit % 60 else f'{limit}초'})에 걸려 멈췄어요 · {SHELL_PASS}", "danger"
    if st == "stopped":
        return f"중지했어요 · {SHELL_PASS}", "muted"
    rc, sec = d.get("exit_code"), (d.get("duration_ms") or 0) / 1000
    took = f"{sec:.1f}초" if sec < 60 else f"{int(sec) // 60}분 {int(sec) % 60}초"
    head = "" if d.get("output") else "출력 없음 · "
    return f"{head}종료 코드 {rc} · {took} · {SHELL_PASS}", "muted" if rc == 0 else "danger"


def shell_nodes(d: dict) -> list[dict]:
    """`! 명령` 결과 두 줄: 출력 코드 블록(바탕 없는 답 본문, 출력이 없으면 뺀다) → 작은 상태 줄. [복사]·모델 이름 줄은 없다."""
    label, tone = shell_status(d)
    return [n for n in (d.get("output") and _answer(d["output"], True, True),
                        text(label, style="label_small", color="danger" if tone == "danger" else "text_muted")) if n]


def answer_tools(answer: str, regen: dict | None = None, copyable: bool = True) -> dict:
    """턴 끝 답 아래 작은 동작 — 복사(Claude 앱처럼 작은 회색 아이콘), 마지막 답이면 그 옆에 [다시 받기](LEADER-641)."""
    return row(copyable and icon("content_copy", size="m", color="text_muted", description="답 복사", padding="xs",
                                 click=copy(answer, "답을 복사했어요")),
               regen and icon("refresh", size="m", color="text_muted", description="다시 받기", padding="xs", click=regen),
               spacing="none")


def only_copyable_code(answer: str) -> bool:
    """답이 펜스 코드 블록 하나뿐이고 그 블록에 [코드 복사]가 붙으면 True — [답 복사]는 같은 것을 또 복사한다(issue #358)."""
    lines = answer.strip().split("\n")
    if len(lines) < 2 or not lines[0].strip().startswith("```") or not lines[-1].strip().startswith("```"):
        return False
    code = lines[1:-1]
    if any(ln.strip().startswith("```") for ln in code):
        return False
    return code_copy_text(lines[0].strip()[3:].strip(), code) is not None


OWN_ROWS = ("user", "text", "shell", "turn_end")  # chat()이 event_node 없이(또는 답 묶음을 닫고) 그리는 이벤트


def chat(events: list[dict], link=None, url=None, now: float | None = None, tf: dict | None = None,
         regen: dict | None = None) -> list[dict]:
    """렌더러 12 지난 대화(옛것 위) → 노드. 순수 함수.
    이름 줄 없이 자리·바탕으로 말한 사람을 가른다(내 말 = 오른쪽 어두운 말풍선, Claude = 바탕 없는 본문).
    도구 실행은 이어진 것끼리 접힌 한 줄(사이에 그리지 않는 이벤트가 끼어도 — LEADER-777), 내 말 앞에는 시각 구분선(30분 넘게 벌어졌거나 날이 바뀌면), Claude 답 묶음 끝에 [복사].
    regen: [다시 받기] 액션 — 대화의 마지막 답(그 뒤에 내 말이 없는 끝난 턴)에만 [복사] 옆에 붙인다(LEADER-641).
    답 없이 오류로 끝난 마지막 턴이면 오류 줄 바로 아래에 붙인다(LEADER-657).
    노드마다 key는 엔진 이벤트 번호에서(ev:<seq> · tools:<첫 seq> · time:<seq> · copy:<seq> · model:<seq>, AR-41) — 같은 이벤트는 늘 같은 key."""
    out: list[dict] = []
    pending: list[dict] = []  # 접기 전 이어진 도구 이벤트
    answer: list[str] = []  # 지금 Claude 답 묶음의 글(복사할 것)
    last: list = []  # 마지막 끝난 답: [out 안 자리, 글, seq, [복사]가 붙었나] — 그 뒤 내 말이 오면 비운다
    last_at = None
    limited = None  # 마지막 턴이 사용 한도 오류면 풀리는 시각 — 그 전에는 [다시 받기]를 주지 않는다(issue #1135)
    now = time.time() if now is None else now

    def flush_tools():
        if pending:
            out.append(keyed(tool_group(pending, link), f"tools:{pending[0].get('seq')}"))
            pending.clear()

    def flush_answer(seq=None, show: bool = True):
        """[복사]는 끝난 턴의 답에만 — 아직 도는 턴은 답이 다 오지 않았다. 코드 블록 하나뿐인 답은 블록 안 [코드 복사]로 충분."""
        if answer and show:
            copyable = not only_copyable_code(joined := "\n\n".join(answer))
            last[:] = [len(out), joined, seq, copyable]
            if copyable:
                out.append(keyed(answer_tools(joined), f"copy:{seq}"))
        answer.clear()

    for ev in events:
        kind, d, at, seq = ev.get("kind"), ev.get("data") or {}, ev.get("at"), ev.get("seq")
        if kind in ("tool", "tool_result"):
            pending.append(ev)
            continue
        node = None
        if kind not in OWN_ROWS and not (node := event_node(ev, link, tf=tf)):
            if at:  # 그리지 않는 이벤트(state·effort 등)는 도구 묶음을 끊지 않는다(LEADER-777)
                last_at = at
            continue
        flush_tools()
        if kind == "user":
            flush_answer(show=False)  # 끝난 턴은 turn_end에서 이미 붙였다
            last.clear()
            limited = None
            if at and (last_at is None or at - last_at > GAP_SECONDS
                       or datetime.fromtimestamp(at).date() != datetime.fromtimestamp(last_at).date()):
                out.append(keyed(time_divider(at, now), f"time:{seq}"))
            files = [_attachment(f, link, url) for f in d.get("files") or [] if f.get("path")]
            out.append(keyed(user_bubble(d.get("text"), files, dark=True), f"ev:{seq}"))
        elif kind == "text":
            if d.get("model") and not answer:  # OpenRouter: 답마다 맨 위에 그 답을 한 모델 이름(AR-33 4.8)
                out.append(keyed(text(short_model(d["model"]), style="label_medium", color="text_muted"), f"model:{seq}"))
            out.append(keyed(link_tickets(_answer(d.get("text", ""), True, True), tf), f"ev:{seq}"))
            if d.get("text", "").strip():
                answer.append(d["text"].strip())
        elif kind == "shell":
            out += [keyed(n, f"{'ev' if i == 0 else 'shell'}:{seq}") for i, n in enumerate(shell_nodes(d))]
        elif kind == "turn_end" and d.get("status") == "error":
            had_answer = bool(answer)
            flush_answer(seq)
            message, limited = turn_error(d, at, now)
            out.append(keyed(error_line(message), f"ev:{seq}"))
            if not had_answer:  # 답 없이 실패한 턴(다시 받기가 실패한 것도) — [다시 받기]는 오류 줄 바로 아래에(LEADER-657)
                last[:] = [len(out), "", seq, False]
        else:
            if kind == "turn_end":
                limited = None
                flush_answer(seq)
                node = event_node(ev, link, tf=tf)
            if node:
                out.append(keyed(node, f"ev:{seq}"))
        if at:
            last_at = at
    flush_tools()
    flush_answer(show=False)
    if regen and last and not (limited and now < limited):
        at, joined, seq, copyable = last
        node = keyed(answer_tools(joined, regen, copyable), f"copy:{seq}")
        out[at:at + copyable] = [node]  # [복사] 줄을 [복사][다시 받기]로(코드 블록 하나뿐인 답은 [다시 받기]만 끼운다)
    return out


CLI_MODELS = {"codex": "Codex CLI", "kimi": "Kimi Code CLI", "grok": "grok CLI"}  # 엔진이 실어 준 CLI 모델 목록으로 칩을 그리는 에이전트


def model_choices(b: dict) -> list[dict] | None:
    """입력창 모델 칩이 고르게 할 모델(DV-608 — 에이전트마다 다르다). 한 줄: id("" = 그 CLI 기본) · 이름 · 설명 · 노력 단계.
    Claude Code는 이 화면의 MODELS·EFFORTS, Codex·Kimi Code·grok은 엔진이 실어 준 CLI 모델 목록(모델마다 노력 단계가 다르다 —
    grok은 DV-5464부터).
    None = 이 칩이 없는 에이전트(bash는 고를 것이 없고, OpenCode·OpenRouter는 찾기가 있는 고르기 화면).
    "기본" 줄은 엔진이 실어 준 실제 값(LEADER-702·705·708 — 앱에 박지 않는다): resolved = 기본이 풀린 모델 이름,
    effort_default = 그 모델이 노력을 안 줬을 때 쓰는 단계, no_effort = 그 모델에는 노력이 없다(Kimi Code 일부 모델).
    엔진이 어디서 배웠나: Claude Code는 init 줄·Stop 훅, Codex는 대화 기록 turn_context와 모델 목록, Kimi Code는 설정 파일,
    grok은 init 줄과 대화 기록 summary.json. fixed = 고를 수 없는 줄(보여 주기만 — 지금 내는 에이전트는 없다)."""
    if b["name"] == "claude":
        default = claude_model_name(b.get("default_model"))
        effort = {"effort_default": b["default_effort"]} if b.get("default_effort") else {}
        return [{"id": v, "name": label, "efforts": [e for e, _ in EFFORTS], **effort,
                 "note": now_note(default, b.get("default_effort")) if not v and default else MODEL_NOTES.get(v),
                 **({"resolved": default} if not v and default else {})} for v, label in MODELS]
    if b["name"] in CLI_MODELS and "model" in b.get("options", ()):  # 몇 개뿐이라 바텀시트로(Kimi Code는 노력을 못 고른다, DV-654)
        listed = [m for m in b.get("models") or [] if m.get("id")]
        every = list(dict.fromkeys(e for m in listed for e in m.get("efforts") or []))
        row = next((m for m in listed if m["id"] == b.get("default_model")), None)
        resolved = (row or {}).get("name") or b.get("default_model")
        no_effort = bool(row and row.get("no_effort"))
        return [{"id": "", "name": "기본", "efforts": ["", *every], "effort_default": b.get("default_effort"), "no_effort": no_effort,
                 "note": now_note(resolved, b.get("default_effort"), no_effort) or f"{CLI_MODELS[b['name']]} 기본값",
                 **({"resolved": resolved} if resolved else {})},
                *[{"id": m["id"], "name": m.get("name") or m["id"], "note": m.get("note"), "efforts": ["", *(m.get("efforts") or [])],
                   "effort_default": m.get("default_effort"), "no_effort": bool(m.get("no_effort"))} for m in listed]]
    return None


def now_note(model: str | None, effort: str | None, no_effort: bool = False) -> str | None:
    """시트 "기본" 줄 설명: '지금 GPT-6.1 Sol · 노력 낮음'(LEADER-708). 모델을 아직 모르면 None."""
    if not model:
        return None
    tail = " · 노력 없음" if no_effort else f" · 노력 {EFFORT_LABELS.get(effort, effort)}" if effort else ""
    return f"지금 {model}{tail}"


def model_chip_label(s: dict, choices: list[dict] | None = None, short: bool = False) -> str:
    """입력창 모델 칩 글(Claude 앱 "Opus 5.5 중간"): 모델 · 노력. 노력이 기본이어도 그것이 풀린 실제 단계를 붙인다(LEADER-708),
    그 모델에 노력이 없으면 "노력 없음". 모델은 마지막 턴이 실제로 쓴 것(model_used), 아직 안 돈 기본이면 엔진이 배운 기본 모델(LEADER-702).
    short: 입력창 칩은 "기본 · "을 붙이지 않는다 — 옆 브랜치 칩이 줄 끝에서 잘렸다(LEADER-705). 기본인지는 칩을 누른 시트에 체크로."""
    names = {c["id"]: c for c in choices or []}
    used = model_name(s.get("model_used"), names)
    if s.get("model"):
        model = used or (names.get(s["model"]) or {}).get("name") or s["model"]
    else:
        resolved = used or (names.get("") or {}).get("resolved")
        model = (resolved if short else f"기본 · {resolved}") if resolved else "기본 모델"
    effort = s.get("effort") or effort_default(s, choices)
    if effort:
        return f"{model} · {EFFORT_LABELS.get(effort, effort)}"
    return f"{model} · 노력 없음" if no_effort(s, choices) else model


def model_name(model_id: str | None, names: dict[str, dict]) -> str | None:
    """실제 모델 id → 사람 이름: CLI 모델 목록에 있으면 그 이름(Codex·Kimi Code), 아니면 claude 꼴 풀기(없으면 id 그대로)."""
    if model_id and model_id in names:
        return names[model_id].get("name") or model_id
    return claude_model_name(model_id)


def effort_default(s: dict, choices: list[dict] | None = None) -> str | None:
    """effort "기본"이 풀린 실제 단계: 이 세션이 배운 것(effort_used), 없으면 지금 모델 줄의 effort_default(엔진이 실어 준 것,
    LEADER-705·708 — Codex는 모델마다 다르다). claude init 줄의 `per_turn_effort_active`는 단계가 아니라 캐시 방식 표시라 쓰지 않는다."""
    if s.get("effort"):
        return None
    cur = next((c for c in choices or [] if c["id"] == (s.get("model") or "")), None)
    return s.get("effort_used") or (cur or {}).get("effort_default")


def no_effort(s: dict, choices: list[dict] | None = None) -> bool:
    """지금 모델에는 노력 단계가 없다(CLI 설정이 그렇게 말함 — Kimi Code 일부 모델, LEADER-708)."""
    cur = next((c for c in choices or [] if c["id"] == (s.get("model") or "")), None)
    return bool(cur and cur.get("no_effort")) and not s.get("effort_used")


def model_sheet(s: dict, choices: list[dict] | None = None, act: str = "options", note: str = "고르면 다음 턴부터 바뀌어요. 지금 도는 턴은 그대로예요.") -> dict:
    """입력창 모델 칩 → 바텀시트(LEADER-470 #3): 모델마다 이름 + 한 줄 설명, 지금 모델에 체크, 아래 노력 행.
    choices: model_choices(없으면 Claude Code 것). act: 고른 값을 받을 액션(대화 = options, 새 대화 = draft — DV-608).
    노력 단계는 지금 모델이 받는 것만. 모델을 바꿀 때 지금 노력을 그 모델이 받지 않으면 노력을 기본으로 함께 돌린다."""
    choices = list(choices or model_choices(CLAUDE_BACKEND))
    now, effort = s.get("model") or "", s.get("effort") or ""
    if now and now not in {c["id"] for c in choices}:
        choices.append({"id": now, "name": now, "note": None, "efforts": [""]})
    cur = next(c for c in choices if c["id"] == now)
    fit = lambda c: {} if effort in c["efforts"] else {"effort": ""}  # noqa: E731
    learned = effort_default({**s, "effort": ""}, choices)  # 기본이 풀린 실제 단계(LEADER-705)
    base = f"지금 {learned} · 모델마다 정해진 기본값" if learned else "모델마다 정해진 기본값"
    efforts = sheet("노력(생각 깊이)", card(*[
        list_item(v or "기본", supporting=EFFORT_LABELS.get(v, v) if v else base,
                  trailing=v == effort and icon("check", color="accent"), action=call(act, effort=v))
        for v in cur["efforts"]], padding="none", spacing="none"))
    shown = EFFORT_LABELS.get(effort, effort) if effort or not learned else f"기본 · {EFFORT_LABELS.get(learned, learned)}"
    if len(cur["efforts"]) > 1:
        effort_row = list_item("노력", trailing=row(text(shown, style="body_medium", color="text_muted"),
                                                   icon("chevron_right", color="text_muted"), spacing="xs", align="center"), action=efforts)
    elif learned or no_effort(s, choices):  # 고를 수는 없어도 무엇으로 도는지는 보인다(Kimi Code·grok, LEADER-708)
        effort_row = list_item("노력", supporting="이 에이전트에서는 못 바꿔요",
                               trailing=text("노력 없음" if not learned else shown, style="body_medium", color="text_muted"))
    else:
        effort_row = None
    if all(c.get("fixed") for c in choices):
        note = "이 에이전트는 CLI 기본 모델·노력으로만 돌아요."
    return sheet(
        "모델 선택",
        card(*[list_item(c["name"], supporting=c.get("note"), trailing=c["id"] == now and icon("check", color="accent"),
                         action=None if c.get("fixed") else call(act, model=c["id"], **fit(c))) for c in choices],
             padding="none", spacing="none"),
        effort_row and card(effort_row, padding="none", spacing="none"),
        text(note, style="label_small", color="text_muted"),
    )


# ── 입력창 브랜치 칩(DV-608 · LEADER-604·605): 지금 브랜치 보기 · 새 worktree · 다른 브랜치로 전환 · 항상 worktree(strict) ──

BRANCH_CHIP_MAX = 24  # 칩 글 자르기(모델 칩·[tf에 맡기기]와 한 줄에 서므로)


def branch_chip_label(g: dict, new_worktree: bool = False) -> str:
    """'main', 'moonlet/12 · strict', 떨어진 HEAD면 'HEAD a1b2c3d'. 새 대화에서 새 worktree를 골랐으면 그것."""
    name = "새 worktree" if new_worktree else g.get("branch") or f"HEAD {g.get('head') or ''}".strip()
    if len(name) > BRANCH_CHIP_MAX:
        name = name[:BRANCH_CHIP_MAX - 1] + "…"
    return f"{name} · strict" if g.get("strict") else name


def switch_block(g: dict) -> str | None:
    """브랜치를 바꿀 수 없는 이유(바꿀 수 있으면 None). 엔진도 같은 것을 다시 본다."""
    if g.get("busy"):  # 대화(repo_id가 실림)는 그 대화가 응답 중, 새 대화는 그 레포 폴더에서 다른 세션이 도는 중
        return "응답을 만드는 중이라 끝난 뒤에 바꿀 수 있어요" if "repo_id" in g else "이 레포 폴더에서 다른 세션이 도는 중이라 지금은 바꾸지 않아요"
    if not g.get("top"):
        return "git 레포 맨 위 폴더가 아니라 브랜치를 바꾸지 않아요"
    if g.get("strict") and g.get("where") == "repo":
        return "항상 worktree(strict) 레포라 레포 폴더의 브랜치는 바꾸지 않아요. 새 worktree에서 작업해요"
    if g.get("changes") is None:
        return "커밋하지 않은 변경이 있는지 확인하지 못해 바꾸지 않아요"
    if g.get("changes"):
        return f"커밋하지 않은 변경 {g['changes']}개가 있어 바꾸지 않아요. 커밋하거나 되돌린 뒤 바꿔 주세요(변경은 옮기거나 지우지 않아요)"
    return None


def branch_sheet(g: dict, worktree_item: dict | None, rid: int | None, act: str = "git") -> dict:
    """브랜치 칩 → 바텀시트. 위: 지금 어디서(레포 폴더/worktree · 브랜치 · 커밋 안 한 변경). 아래: 새 worktree · 다른 브랜치로 · strict.
    act: 브랜치 전환 액션(대화 = git, 새 대화 = switch_repo)."""
    blocked = switch_block(g)
    current = g.get("branch")
    strict_main = lambda b: g.get("strict") and b == g.get("default")  # noqa: E731
    branches = sheet("다른 브랜치로 전환", *[
        blocked and text(blocked, style="body_small", color="text_muted"),
        card(*[list_item(b, supporting="지금 브랜치" if b == current else
                         "항상 worktree(strict) 레포라 기본 브랜치로는 바로 전환하지 않아요" if strict_main(b) else None,
                         trailing=b == current and icon("check", color="accent"),
                         action=None if blocked or b == current or strict_main(b) else call(act, op="switch", branch=b))
               for b in g.get("branches") or []], padding="none", spacing="none"),
        text("로컬 브랜치만, 최근 커밋 순이에요.", style="label_small", color="text_muted"),
    ])
    where = "worktree" if g.get("where") == "worktree" else "레포 폴더"
    changes = g.get("changes")
    now = f"{where} · {current or 'HEAD ' + (g.get('head') or '')}" + (f" · 커밋 안 한 변경 {changes}개" if changes else "")
    strict = g.get("strict")
    strict_item = rid is not None and list_item(
        "항상 worktree에서 작업(strict)",
        supporting="켜면 첫 쓰기 때 자동으로 새 worktree로 옮기고, 기본 브랜치로 바로 전환하지 않아요 · 이 레포의 git config ikran.policy",
        trailing=text("켜짐" if strict else "꺼짐", style="label_large", color="accent" if strict else "text_muted"),
        action=call("strict", r=rid, on="0" if strict else "1",
                    confirm="이 레포를 항상 worktree에서 작업하게 할까요?" if not strict else "이 레포의 항상 worktree(strict)를 끌까요?"))
    return sheet(
        "브랜치",
        text(now, style="body_medium"),
        card(worktree_item, icon_item("다른 브랜치로 전환", "account_tree", supporting=blocked or "로컬 브랜치에서 골라요",
                                      action=branches, more=True), padding="none", spacing="none"),
        strict_item and card(strict_item, padding="none", spacing="none"),
    )


def session_branch_chip(ctx: UiContext, s: dict) -> dict | None:
    """대화 입력창의 브랜치 칩. git 레포가 아니면(폴더·레포 없는 대화·확인 못 함) 없음."""
    if is_chat(s):
        return None
    try:
        g = _engine(ctx).session_git(s["id"])
    except (EngineOff, EngineError):
        return None
    if not g.get("git"):
        return None
    wt = None
    if g.get("can_worktree"):
        wt = icon_item("새 worktree 만들기", "add", supporting=f"브랜치 moonlet/{s['id']} · 다음 턴부터 그 폴더에서 해요",
                       action=None if g.get("busy") else call("git", op="worktree"))
    elif g.get("where") == "repo" and g.get("bound") and is_agent(s):
        wt = icon_item("새 worktree 만들기", "account_tree", supporting="이 대화는 레포 폴더에서 시작해 그 폴더에 묶여 있어요 · 새 worktree는 새 대화에서 골라요")
    return button(branch_chip_label(g), branch_sheet(g, wt, g.get("repo_id")), variant="tonal")


def session_tools(ctx: UiContext, s: dict) -> list[dict] | None:
    """대화 입력창 아랫줄 칩(에이전트마다 다르다, DV-608): 모델(·노력) · 브랜치.
    [tf에 맡기기] 칩은 없앴다(집주인 지시 LEADER-625) — tf에 맡기기는 대화에서 Claude가 send 도구로 한다."""
    b = next((x for x in _backends(ctx) if x["name"] == backend_of(s)), {"name": backend_of(s)})
    choices = model_choices(b)
    if is_chat(s) or is_opencode(s):  # OpenRouter 모델은 수백 개라 바텀시트 대신 찾기가 있는 고르기 화면으로
        model = button(s.get("model_name") or short_model(s.get("model")), navigate("admin.cc/models", b=backend_of(s), s=s["id"]), variant="tonal")
    else:
        model = choices and button(model_chip_label(s, choices, short=True), model_sheet(s, choices), variant="tonal")
    return [t for t in (model, session_branch_chip(ctx, s)) if t] or None


@ui_action("admin.cc/session", "git")
def session_git_op(ctx: UiContext):
    """브랜치 칩의 [새 worktree 만들기]·[브랜치 전환] — 엔진이 응답 중·커밋 안 한 변경·strict를 다시 본다."""
    _owner_only(ctx)
    sid, op = _sid(ctx), str(ctx.arg("op") or "")
    s = _call(_engine(ctx).git_op, sid, op, str(ctx.arg("branch") or ""))
    ctx.invalidate(TOPIC, session_topic(sid))
    msg = f"worktree를 만들었어요 — 다음 턴부터 {s.get('branch')}에서 해요" if op == "worktree" else f"{ctx.arg('branch')} 브랜치로 바꿨어요"
    return [toast(msg), reload()]


@ui_action("admin.cc/session", "strict")
@ui_action("admin.cc/new", "strict")
def set_strict(ctx: UiContext):
    """[항상 worktree에서 작업(strict)] 켜고 끄기(LEADER-605) — 엔진이 레포의 git config ikran.policy에 바로 쓴다."""
    _owner_only(ctx)
    on = str(ctx.arg("on")) == "1"
    _call(_engine(ctx).set_strict, ctx.int_arg("r"), on)
    ctx.invalidate(TOPIC)
    return [toast("항상 worktree(strict)를 켰어요" if on else "항상 worktree(strict)를 껐어요"), reload()]


def plus_menu(s: dict) -> list[dict]:
    """입력창 [+] 바텀시트의 아래 목록(사진·파일 타일은 앱이 그린다) — 이 대화에 넣는 설정만(LEADER-506, 항목 하나는 한 자리에만):
    Claude Code는 작업 위치, OpenRouter는 시스템 프롬프트. 대화 링크·보관은 ⋮(menu_command), 모델·노력은 입력창 모델 칩,
    OpenRouter 비용은 상단 바 부제에 있다. bash 등은 넣을 설정이 없어 비운다(파일도 못 붙이면 [+]가 안 보인다)."""
    if is_chat(s):
        return [card(icon_item("시스템 프롬프트", "edit", supporting=(s.get("system_prompt") or "기본").split("\n", 1)[0][:60],
                               action=navigate("admin.cc/options", s=s["id"]), more=True),
                     padding="none", spacing="none")]
    if is_opencode(s):  # 엔진은 보여 주기만(바꾸려면 새 세션, Leader 결정 DV-470) · 모델은 입력창 칩
        where = {"worktree": f"worktree · {s.get('branch') or ''}", "folder": FOLDER_WHERE}.get(s.get("workspace"), "레포 폴더 지금 브랜치 — 입력창 브랜치 칩")
        return [card(icon_item("엔진", "computer", supporting=AUTO_APPROVE["opencode"]),
                     icon_item("작업 위치", "account_tree", supporting=where), padding="none", spacing="none")]
    if not is_claude(s):
        return []
    where = {"worktree": f"worktree · {s.get('branch') or ''}", "main": "main(레포 폴더)",
             "folder": FOLDER_WHERE}.get(s.get("workspace"), "레포 폴더 지금 브랜치(strict 레포는 첫 쓰기 때 worktree로) — 입력창 브랜치 칩")
    return [card(icon_item("작업 위치", "account_tree", supporting=where), padding="none", spacing="none")]


def options_label(s: dict) -> str:
    """세션 머리 줄 글. OpenRouter: '모델 deepseek-chat · 이 세션 $0.012 · 3.4천 토큰'(effort 없음)."""
    if is_chat(s):
        return f"모델 {s.get('model_name') or short_model(s.get('model'))} · {chat_usage(s)}"
    if is_opencode(s):
        return f"OpenCode · 모델 {s.get('model_name') or short_model(s.get('model'))}"
    if not is_claude(s):
        return backend_of(s)
    used = claude_model_name(s.get("model_used"))  # 실제로 쓴 모델(LEADER-702)
    effort = effort_default(s)  # 기본 effort가 풀린 실제 단계(LEADER-705)
    return f"모델 {s.get('model') or '기본'}{f'({used})' if used else ''} · effort {s.get('effort') or '기본'}{f'({effort})' if effort else ''}"


def options_row(s: dict) -> dict:
    """세션 머리의 한 줄: 지금 model·effort + [바꾸기](admin.cc/options). chips를 여기 두면 대화가 네 줄 밀려서 따로 뺐다."""
    label = options_label(s)
    return row(text(label, style="label_small", color="text_muted", weight=1),
               (is_claude(s) or is_chat(s)) and button("바꾸기", navigate("admin.cc/options", s=s["id"]), variant="text"),
               is_opencode(s) and button("모델 바꾸기", navigate("admin.cc/models", b=backend_of(s), s=s["id"]), variant="text"),
               spacing="sm", align="center")


@ui_screen("admin.cc/options")
def options_screen(ctx: UiContext) -> dict:
    """model·effort 고르기(P2). 고르면 바로 엔진에 PATCH — 지금 도는 턴은 그대로, 다음 턴부터. 빈 값 = claude 기본값."""
    _owner_only(ctx)
    sid = _sid(ctx)
    try:
        s = _engine(ctx).session(sid)["session"]
    except EngineOff:
        return engine_off("모델·effort", [session_topic(sid)])
    except EngineError as e:
        raise UiError(e.detail) from None
    if is_chat(s):  # OpenRouter: 모델(→ 고르기 화면)과 시스템 프롬프트(AR-33 4.8)
        return screen(
            "모델·시스템 프롬프트",
            model_line(s.get("model_name") or short_model(s.get("model")), s.get("model") or "기본 모델",
                       navigate("admin.cc/models", b=backend_of(s), s=sid)),
            section("시스템 프롬프트"),
            text_field("system_prompt", value=s.get("system_prompt") or "", multiline=True,
                       placeholder="비우면 기본(한국어로, 마크다운으로 답하기)"),
            button("저장", call("prompt"), icon="check"),
            text(f"고르면 다음 턴부터 바뀌어요. {chat_usage(s)}", style="body_small", color="text_muted"),
            topics=[session_topic(sid)],
        )
    choices = model_choices(next((b for b in _backends(ctx) if b["name"] == "claude"), CLAUDE_BACKEND))
    models = [(c["id"], f"기본 · {c['resolved']}" if c.get("resolved") else c["name"]) for c in choices]
    if s.get("model") and s["model"] not in dict(models):
        models.append((s["model"], s["model"]))
    learned = effort_default({**s, "effort": ""}, choices)  # "기본 · high"(LEADER-705)
    efforts = [(v, f"기본 · {learned}" if not v and learned else label) for v, label in EFFORTS]
    return screen(
        "모델·effort",
        text("고르면 다음 턴부터 바뀌어요. 지금 도는 턴은 그대로예요.", style="body_small", color="text_muted"),
        section("모델"),
        chips("model", models, s.get("model") or "", action=call("options")),
        section("effort(생각 깊이)"),
        chips("effort", efforts, s.get("effort") or "", action=call("options")),
        topics=[session_topic(sid)],
    )


MODEL_LIMIT = 30


def model_item(m: dict, current: str) -> dict:
    """모델 한 줄: 이름, 아래 id · 컨텍스트 · 이미지 가능. 지금 것에 체크."""
    ctx_len = m.get("context_length")
    detail = [m["id"], ctx_len and f"{ctx_len // 1000}K", m.get("vision") and "이미지"]
    return list_item(m["name"], supporting=" · ".join(d for d in detail if d),
                     trailing=m["id"] == current and icon("check", color="accent"), action=call("pick", model=m["id"]))


@ui_screen("admin.cc/models")
def models_screen(ctx: UiContext) -> dict:
    """OpenRouter 모델 고르기(AR-33 4.8): 찾기 칸 + [찾기](누를 때만 묻는다) → 기본 · 최근 쓴 5개 · 찾은 것 30개.
    s가 있으면 그 세션의 모델을 바꾸고(PATCH), 없으면 새 대화 화면에 고른 것을 넣는다."""
    _owner_only(ctx)
    q = ctx.params.get("q", "")
    try:
        sid = int(ctx.params["s"]) if ctx.params.get("s") else None
        data = _engine(ctx).models(q, MODEL_LIMIT)
        current = (_summary(ctx, sid).get("model") if sid else ctx.params.get("m")) or data["default"]["id"]
    except EngineOff:
        return engine_off("모델 고르기", [TOPIC])
    except (EngineError, ValueError):
        raise UiError("모델 목록을 받지 못했어요") from None
    return screen(
        "모델 고르기",
        *model_list_nodes(data, q, current),
        text("‘이미지’가 붙은 모델만 사진을 봐요. " + ("고르면 첫 메시지부터 이 모델로 해요." if ctx.params.get("r") else "고르면 다음 턴부터 바뀌어요."),
             style="body_small", color="text_muted"),
        topics=[TOPIC],
    )


def model_list_nodes(data: dict, q: str, current: str) -> list:
    """OpenRouter 모델 고르기의 본문(찾기 칸 · 기본 · 최근 · 찾은 것) — 브리핑 기사 모음 AI(news/ai/models)도 같이 쓴다.
    그 화면은 액션 search(찾기 칸 q)·pick(args model)을 둔다."""
    found = data.get("models") or []
    return [
        row(text_field("q", value=q, placeholder="이름이나 id로 찾기(예: gpt, claude, llama)", weight=1),
            button("찾기", call("search"), variant="tonal", icon="search"), spacing="sm", align="center"),
        section("기본"),
        list_group(model_item(data["default"], current)),
        data.get("recent") and section("최근 쓴 모델"),
        data.get("recent") and list_group(*[model_item(m, current) for m in data["recent"]]),
        section(f"‘{q}’ 찾은 모델" if q else "모든 모델"),
        found and list_group(*[model_item(m, current) for m in found]),
        not found and empty_state("search", "찾은 모델이 없어요" if data.get("catalog") else "모델 목록을 아직 받지 못했어요"),
        len(found) >= MODEL_LIMIT and text(f"앞 {MODEL_LIMIT}개만 보여요 · 더 좁혀 찾아 주세요", style="label_small", color="text_muted"),
    ]


@ui_action("admin.cc/models", "search")
def search_models(ctx: UiContext):
    """같은 화면을 찾는 말(q)만 바꿔 다시 연다."""
    _owner_only(ctx)
    params = {k: v for k, v in ctx.params.items() if k != "q"}
    return [back(), navigate("admin.cc/models", **params, q=ctx.text("q"))]


@ui_action("admin.cc/models", "pick")
def pick_model(ctx: UiContext):
    _owner_only(ctx)
    model = str(ctx.arg("model") or "")
    if not model:
        raise UiError("모델을 골라 주세요")
    if ctx.params.get("s"):
        sid = _sid(ctx)
        _call(_engine(ctx).set_options, sid, {"model": model})
        ctx.invalidate(session_topic(sid))
        return [back(), toast(f"다음 턴부터 {short_model(model)}(으)로 해요")]
    if ctx.params.get("r"):  # 레포의 새 세션(OpenCode, DV-614): 첫 메시지 전에 고른 것으로 두고, 쓰던 글은 그대로 새 세션 화면으로 돌아간다
        try:
            rid = int(ctx.params["r"])
        except ValueError:
            raise UiError("레포를 골라 주세요") from None
        d = _DRAFTS.setdefault((ctx.user.id, rid), {"b": ctx.params.get("b") or "opencode", "model": "", "effort": "", "wt": False})
        d.update(model=model, at=time.time())
        ctx.invalidate(TOPIC)
        return [back(), toast(f"첫 메시지부터 {short_model(model)}(으)로 해요")]
    # 새 대화: 모델 고르기 → 새 대화 화면을 빼고, 고른 모델로 새 대화 화면을 다시 연다
    return [back(), back(), navigate("admin.cc/new", b=ctx.params.get("b") or "openrouter", m=model)]


@ui_screen("admin.cc/session")
def session_screen(ctx: UiContext) -> dict:
    _member_only(ctx)
    sid = _sid(ctx)
    topics = [session_topic(sid)]
    try:
        pages = max(1, min(int(ctx.params.get("pages", "1")), MAX_PAGES))
    except ValueError:
        pages = 1
    offline = False
    try:
        info = _engine(ctx).session(sid)
        events = _engine(ctx).events(sid, PAGE * pages + 1)
        _remember(ctx, sid, seen := {"info": info, "events": events})
    except EngineOff:
        # 엔진이 재시작되는 사이(앱 서버는 살아 있음)에 받은 갱신이 대화를 '꺼져 있어요'로 통째로 바꿔
        # 화면이 사라졌다 돌아왔다(LEADER-636). 마지막에 그린 대화를 같은 모양·같은 key로 다시 그려 입력 글·스크롤을 지킨다.
        if (seen := _recall(ctx, sid)) is None:
            return engine_off("세션", topics)
        info, events, offline = seen["info"], seen["events"], True
    except EngineError as e:
        raise UiError(e.detail) from None
    s, live, asks = info["session"], info.get("live"), info.get("asks") or []
    from ... import nova_guest
    nova_guest.not_others(ctx, s)  # 남의 기사 토론 대화는 집주인에게도 "없는 대화"(LEADER-1177)
    if offline:  # 지금 턴·질문은 엔진에 닿아야 알 수 있다 — 보인 것은 두되 멈춘 표시로, 연결되면 엔진 값으로 다시 그린다
        live, asks = offline_live(live), []
    # 대화를 열었다 = 집주인이 봤다 → 목록의 안 읽음 점을 지운다(LEADER-581). 바뀐 때만 목록을 다시 그린다
    with contextlib.suppress(EngineOff, EngineError):
        if not offline and s.get("unread") and _engine(ctx).seen(sid):
            ctx.invalidate(TOPIC)
    label, tone = ("다시 연결 중", "idle") if offline else state_of({**s, "asks": len(asks)})
    closed = s["status"] == "closed"
    where = {"worktree": f"worktree {s.get('branch') or ''}", "main": "main", "folder": "폴더"}.get(s.get("workspace"), "")
    # 중지·끝내기는 앱 바가 아니라 쓰는 자리 옆(issue #234 — 위험 동작은 화면 맨 위에 두지 않는다).
    # 렌더러 12는 입력창 오른쪽 버튼이 실행 중엔 중지(Claude 앱). 그 아래는 지금 턴 카드 상태 줄 끝, 그 카드가 없으면 머리 줄 끝.
    stoppable = not offline and s["status"] in ("running", "queued")
    secret = ctx.app.state.settings.jwt_secret
    link = lambda path: open_url(file_link(secret, ctx.user.id, sid, path))  # noqa: E731
    url = lambda path: file_link(secret, ctx.user.id, sid, path)  # noqa: E731
    events, more = page_of(events, pages)
    more = more and older(
        ctx, {"pages": pages + 1}, "이전 보기", navigate("admin.cc/session", s=sid, pages=pages + 1))
    events = shown_events(events)  # [다시 받기]로 바뀐 옛 답은 빼고 그린다(LEADER-641)
    # Claude Code 밖의 레포 세션은 머리에 backend 이름, grok·Codex·OpenCode는 묻지 않고 실행한다는 것까지(AR-34 4.9, UP-193·UP-199)
    who = None if is_claude(s) else AUTO_APPROVE.get(backend_of(s), backend_of(s))
    place = " · ".join(x for x in (who, s.get("repo_name"), where) if x)
    chat_s = is_chat(s)
    if chat_s:  # OpenRouter: 레포 자리에 모델 · 이 세션 비용·토큰(AR-33 4.8)
        place = f"{s.get('model_name') or short_model(s.get('model'))} · {chat_usage(s)}"
    v = ctx.client_version
    ask_cards = [ask_card(a, v) for a in asks]
    extra = {}
    v12 = v >= SHEET_RENDERER
    claude_s, shell_s, agent_s = is_claude(s), is_shell(s), is_agent(s)
    tf_info = tf_states(ctx, events, links=agent_s)  # tf와 잇는 것은 에이전트 세션 모두(DV-618 — 전에는 Claude Code만)
    if not offline:  # 연결 표는 엔진에 있다 — 못 닿는 동안은 마지막 것으로 칩·진행 띠를 그대로 둔다
        seen["tf_sum"] = tf_session_links(ctx, sid) if agent_s else None
    tf_sum = seen.get("tf_sum")
    chip = None  # 맨 위 tf 칩은 없앴다 — 이 대화의 tf 지시 [모두 보기]는 좌상단 배지 메뉴에만(LEADER-796)
    # 진행 띠는 입력창 바로 위에 떠 있는 버블(dock, 렌더러 18 — LEADER-587·590). 17 이하는 대화 맨 끝, 칩을 쓰는 옛 앱(렌더러 7 이하)은 칩 자리에.
    band = tf_band(tf_sum, tf_board(ctx, tf_sum["node"]) if tf_sum else None, sid, v,
                   locked=bool(tf_sum) and not tf_openable(ctx, tf_sum["node"]))
    if v >= DOCK_RENDERER:
        extra["dock"], band = band, None
    topics += band_topics(tf_sum)
    if s.get("schedule_id"):  # 예약이 연 세션(DV-544) — 원래 예약으로 돌아가는 칩
        back_to = button("원래 예약 보기", navigate("admin.cc/schedule", id=s["schedule_id"]), variant="tonal", icon="schedule")
        chip = row(back_to, spacing="none")
    # 12는 Claude 앱 모양(시각 구분선·말풍선·접힌 도구 줄·움직이는 점, 모델은 입력창 칩).
    # 10~11은 상태·레포를 상단 바 부제로 올리고(DV-404), 대화는 말한 사람 이름 줄로 나눈다.
    # 8~9는 채팅 순서: 지난 대화(옛것 위) → 지금 턴 → 답을 기다리는 질문 → 맨 아래 composer.
    # 7 이하는 입력 카드(compat가 맨 위에 넣음) → 질문 → 지금 턴 → 지난 대화(새것이 위).
    if v12:
        # [다시 받기]는 끝난 마지막 답에만 — 도는 중·줄 선 중·끊긴 동안·보관함에서는 숨긴다(LEADER-641).
        # 되는지(이 backend가 다시 받을 수 있나, 답이 있나, 갈라 낼 자리가 기록돼 있나)는 엔진이 센다(LEADER-642 — 모든 에이전트)
        can_regen = s.get("regen") and not closed and not offline and not stoppable and not live
        history = chat(events, link, url, tf=tf_info, regen=can_regen and call("regen") or None)
        # 렌더러 23: 마지막 내 말 줄의 key — 보낸 뒤 앱이 그 줄을 맨 위에 붙이고 답을 아래로 채운다(Claude 앱, LEADER-643). 옛 앱은 무시
        if last_user := next((e for e in reversed(events) if e.get("kind") == "user"), None):
            extra["pin"] = f"ev:{last_user.get('seq')}"
        # OpenRouter 모델 이름은 입력창 칩에 있으니 부제는 비용까지 잘리지 않게 상태 · 세션 비용만
        extra["subtitle"] = " · ".join(x for x in (label, chat_usage(s) if chat_s else place) if x)
        # 대화 밖 줄도 자리 이름 key(AR-41) — 지금 턴 줄은 순서 번호, 질문 카드는 질문 id
        body = [keyed(closed and archived_card(), "archived"), keyed(chip, "chip"), keyed(more, "more"), *history,
                *[keyed(n, f"live:{i}") for i, n in enumerate(live_now(live))],
                *[keyed(c, f"ask:{a['id']}") for a, c in zip(asks, ask_cards)], keyed(band, "band")]
    elif v >= CHAT_RENDERER:
        rich = v >= RICH_RENDERER
        history = conversation(events, link, spans=True, rich=rich, tf=tf_info)
        extra["subtitle"] = " · ".join(x for x in (label, place) if x)
        head = archived_card() if closed else row(
            text(options_label(s), style="label_small", color="text_muted", max_lines=1, weight=1),
            (claude_s or chat_s) and button("바꾸기", navigate("admin.cc/options", s=sid), variant="text"),
            is_opencode(s) and button("모델 바꾸기", navigate("admin.cc/models", b=backend_of(s), s=sid), variant="text"),
            stoppable and not live and STOP, spacing="xs", align="center")
        last = next((speaker_of(e, None) for e in reversed(events) if e.get("kind") in SPEAKERS), None)
        bot = (s.get("model_name") or short_model(s.get("model"))) if chat_s else "Claude" if claude_s else "OpenCode" if is_opencode(s) else backend_of(s)
        now = live and [last != bot and speaker_line(bot), live_card(live, stoppable, spans=True, rich=rich)]
        body = [head, chip, more, *history, *(now or []), *ask_cards, band]
    else:
        history = [n for n in (event_node(e, link, tf=tf_info) for e in events) if n]
        head = row(status(label, tone), text(place, style="label_small", color="text_muted", max_lines=1, weight=1),
                   stoppable and not live and STOP, spacing="sm", align="center")
        title = history and section("대화")
        if v >= COMPOSER_RENDERER:
            head = column(head, archived_card() if closed else options_row(s), chip, spacing="xs")
            body = [head, more, title, *history, live_card(live, stoppable), *ask_cards, band]
        else:
            head = column(head, archived_card() if closed else options_row(s), chip, band, spacing="xs")
            body = [head, *ask_cards, live_card(live, stoppable), title, *reversed(history), more]
    empty = not history and not live
    if live and not live.get("answered"):
        # 턴이 도는 동안은 갱신 알림을 하나 놓쳐도 '생각 중'에 머물지 않게 앱이 스스로 다시 받는다(DV-480)
        extra["refresh"] = LIVE_REFRESH
    if offline:
        # 안내는 입력창 바로 위 버블(dock) — 대화를 밀지 않고 어디까지 스크롤했든 보인다. dock을 모르는 앱은 대화 맨 위 카드
        if v >= DOCK_RENDERER:
            extra["dock"] = column(reconnecting_line(), divider(), extra["dock"], spacing="xs") if extra.get("dock") else reconnecting_line()
        else:
            body.insert(0, card(reconnecting_line(), variant="tinted"))
        extra["refresh"] = RECONNECT_REFRESH
    # 답하는 중에 보낸 대기 말풍선(LEADER-656): 입력창 바로 위. 엔진에 못 닿는 동안은 모른다(엔진이 다시 켜지면 취소 알림 줄로 남는다)
    if wait := not offline and waiting_node(info.get("waiting")):
        if v >= QUEUE_RENDERER:
            extra["queue"] = wait
        elif v >= DOCK_RENDERER:
            extra["dock"] = column(wait, divider(), extra["dock"], spacing="xs") if extra.get("dock") else wait
        else:
            body.append(wait)
    # 답 끝(백그라운드 작업만 남음)인 Claude Code 턴에 쓴 글은 줄 서지 않고 바로 간다(AR-35 4.4)
    queues = stoppable and not (claude_s and live and live.get("answered"))
    if v12:
        empty_node = keyed(empty and greeting(SHELL_HINT if shell_s else "무엇을 할까요?", place or None), "empty")
        hint = ARCHIVED_HINT if closed else ASK_HINT if asks else None
        if not offline:
            seen["tools"] = None if closed else session_tools(ctx, s)
        box = composer(
            "msg", call("send"), disabled=closed, hint=hint, style="card",
            # 실행 중에 쓴 글은 턴이 끝나면 이어서 간다 — 안내 글이 그것을 말한다(Claude 앱 "메시지를 대기열에 추가…")
            placeholder="메시지를 대기열에 추가…" if queues else SHELL_HINT if shell_s else "메시지를 적어요",
            attach=None if closed or shell_s else attach_picker(v),
            tools=seen.get("tools"),
            menu=plus_menu(s), stop=stoppable and call("stop") or None,
        )
    else:
        empty_node = empty and empty_state("chat", "아직 대화가 없어요")
        box = composer(
            "msg", call("send"), placeholder="메시지를 적어요", disabled=closed,
            # 질문이 열린 동안 여기 글은 답이 아니라 다음 턴으로 줄 선다 — 답 자리를 알려 준다(issue #248).
            hint=ARCHIVED_HINT if closed else ASK_HINT if asks
            else "지금 턴이 끝나면 이어서 보내요" if queues else None,
            attach=None if closed or shell_s else attach_picker(v),
        )
    return screen(
        s.get("title") or f"세션 {sid}",
        *body,
        empty_node,
        # 소속 nova는 앱 화면과 같은 노바 메뉴(이전 대화 · 새 대화 — chat_plugins nova menu=, LEADER-1056)
        actions=[icon_button("more_vert", nova_menu(s, v, s.get("title") or f"세션 {sid}") if s.get("scope") == "nova"
                             else menu_command(s, v, from_session=True), description="세션 메뉴")],
        topics=topics,
        **extra,
        composer=box,
        stick_bottom=True,
    )


@ui_action("admin.cc/session", "send")
def send(ctx: UiContext):
    _member_only(ctx)
    msg, sid = ctx.text("msg"), _sid(ctx)
    files, cid = _file_ids(ctx), ctx.text("cid")
    ooc = ctx.text("ooc")  # 롤플레이 OOC 지시(UX-371) — 네이티브 앱만, 대사와 따로
    if not msg and not files and not ooc:
        raise UiError("메시지를 적어 주세요")
    extra = {"cid": cid} if cid else {}  # cid: 네이티브 앱만(LEADER-775)
    if ooc:
        extra["ooc"] = ooc
    s = _call(_engine(ctx).session, sid)["session"]
    if s.get("scope") != "nova":  # 가족은 자기 노바 대화에만 보낸다(LEADER-1177)
        _owner_only(ctx)
    elif files and not ctx.user.is_owner:
        raise UiError("이 대화는 파일을 받지 않아요")
    from ... import nova_guest
    nova_guest.not_others(ctx, s)  # 남의 기사 토론 대화엔 집주인도 글을 넣지 않는다 — 확인 말(owner_said)이 그 사람 것이게
    if (s.get("scope") or "griffin") != "griffin":  # 소속 세션(#571 3단계): 플러그인이 이번 턴의 하네스·맥락을 싣는다
        from ... import nova, tf_chat  # 이 화면 모듈을 쓴다(순환을 피해 여기서)
        chats = {tf_chat.SCOPE: tf_chat, nova.SCOPE: nova}
        if (chat := chats.get(s.get("scope"))) is None:
            raise UiError("아직 열 수 없는 대화 묶음이에요")
        extra.update(chat.harness_for(ctx, s, msg[:4000]))
    _call(_engine(ctx).send, sid, msg, files, **extra)
    return None  # 같은 화면을 다시 그려 입력 칸·첨부를 비운다


@ui_action("admin.cc/session", "tf_delegate")
def tf_delegate(ctx: UiContext):
    """[tf에 맡기기]: 정해진 메시지 한 통 — Claude가 초안을 쓰고 집주인 확인을 받아 send 도구를 부른다(새 장치가 아니라 버튼 하나).
    버튼은 없앴고(LEADER-625), 이미 받아 둔 옛 화면에서 누를 때만 온다."""
    _owner_only(ctx)
    sid = _sid(ctx)
    if not is_agent(_summary(ctx, sid)):  # 옛 화면의 버튼이 bash에 명령으로 들어가지 않게(AR-34 4.8)
        raise UiError("tf에 맡기기는 에이전트 세션(Claude Code·grok·Codex·OpenCode)에서만 돼요")
    _call(_engine(ctx).send, sid, DELEGATE)
    return None


TF_FILES = "tf_files"  # 답하기 입력창(결정)에 붙인 그림·동영상 — tf_upload로 맡긴 id(LEADER-920)


@ui_action("admin.cc/session", "tf_answer")
def tf_answer(ctx: UiContext):
    """결정 카드 버튼·답하기 입력창 → tf에 바로 답한다(`human apply`, 집주인 이름 — tf 메뉴의 답하기와 같은 길). Claude 턴을 거치지 않는다.
    첨부(form tf_files)는 모든 답에 — tf 메뉴 답하기와 같은 [tfcore.answer_steps] 길(LEADER-920)."""
    _owner_only(ctx)
    tid, choice, node_id = str(ctx.arg("ticket") or ""), str(ctx.arg("choice") or ""), str(ctx.arg("node") or "")
    node = next((n for n in tf_ui._visible_nodes(ctx) if n.id == node_id), None)
    if node is None or not node.is_root or not tfcore.TICKET_ID.match(tid) or not choice:
        raise UiError("잘못된 요청입니다")
    note = ctx.text(f"tfnote_{tid}")
    files = tf_ui._tf(tfcore.staged_files, ctx.form.get(TF_FILES))
    if choice in tf_ui.NEEDS_COMMENT and not note:
        if not files:
            raise UiError(f"'{choice}'{tf_ui._josa(choice, '은')} 코멘트를 적어 주세요")
        note = "첨부 참고"
    tf_ui._answered(tf_ui._tf(ctx.app.state.tf.answer, node, ctx.user, [(tid, choice, note)], files))
    _TF_BOARDS.pop(node.id, None)  # 다시 그릴 때 "답함"으로
    ctx.invalidate("tf", f"tf:{node.id}", f"tf:{node.id}:{tid}")
    return [toast(f"'{choice.removesuffix(tfcore.RECOMMENDED)}'로 답했어요" + (f"(첨부 {len(files)}개)" if files else "")), reload()]


@ui_action("admin.cc/session", "tf_upload")
def tf_upload(ctx: UiContext):
    """답하기 입력창(결정) [+]가 고른 파일 하나(또는 조각)를 맡긴다 — 그리핀 엔진이 아니라 tf 답 자리에(tf 메뉴 답하기와 같은 곳)."""
    _owner_only(ctx)
    value = ctx.form.get(TF_FILES)
    if not isinstance(value, list) or len(value) != 1:
        raise UiError("파일을 읽지 못했어요")
    got = tf_ui._tf(tfcore.stage_item, value[0])
    return [{"type": "attached", "id": TF_FILES, "file_id": got["file_id"], "name": got["name"]}]


@ui_action("admin.cc/session", "tf_summarize")
def tf_summarize(ctx: UiContext):
    """한도를 넘어 깨우지 못한 tf 소식을 집주인이 [요약해 줘]로 — 보통 메시지 한 통(AR-32 4.3)."""
    _owner_only(ctx)
    tickets = [t for t in str(ctx.arg("tickets") or "").split("·") if tfcore.TICKET_ID.match(t)]
    if not tickets:
        raise UiError("잘못된 요청입니다")
    _call(_engine(ctx).send, _sid(ctx), SUMMARIZE.format(tickets=", ".join(tickets)))
    return None


@ui_action("admin.cc/session", "stop")
def stop(ctx: UiContext):
    _member_only(ctx)
    _call(_engine(ctx).stop, _sid(ctx))
    return [toast("중지했어요"), reload()]


@ui_action("admin.cc/session", "send_now")
def send_now(ctx: UiContext):
    """대기 말풍선 [지금 보내기](LEADER-656): 도는 Claude Code에 바로 넣는다 — 지금 답을 멈추지 않고 그 사이에 집어 들게.
    바로 넣을 길이 없는 엔진은 지금 답을 멈추고 이어 보낸다(#595). 확인 팝업은 없다."""
    _member_only(ctx)
    _call(_engine(ctx).send_now, _sid(ctx))
    return None


@ui_action("admin.cc/session", "cancel_waiting")
def cancel_waiting(ctx: UiContext):
    """대기 말풍선 [취소](LEADER-700): 그 글 하나를 엔진 대기열에서 빼고(턴이 끝나도 안 간다) 입력창으로 되돌린다.
    입력창에 쓰던 글은 지우지 않고 그 뒤에 줄을 바꿔 붙인다. 고르던 첨부도 그대로 둔다(다시 그리면 폼이 처음 값으로 돌아가서)."""
    _member_only(ctx)
    try:
        wid = int(ctx.arg("id"))
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None
    item = _call(_engine(ctx).cancel_waiting, _sid(ctx), wid)
    draft = str(ctx.form.get("msg") or "").rstrip()
    back = item.get("text") or ""
    out = session_screen(ctx)
    box = out.get("composer")
    if box is not None:
        box["value"] = f"{draft}\n{back}" if draft and back else draft or back
        if box.get("attach") and ctx.form.get(FILES):
            box["attach"]["value"] = ctx.form[FILES]
    return out  # 그 글에 붙였던 파일은 되돌리지 않는다(엔진 세션 폴더로 이미 옮겨져 입력창 첨부가 아니다)


@ui_action("admin.cc/session", "regen")
def regenerate(ctx: UiContext):
    """마지막 답 [다시 받기](LEADER-641): 같은 질문을 그 앞 답에서 갈라 낸 대화로 다시 보낸다. 옛 답은 새 답으로 바뀌어 보인다."""
    _member_only(ctx)
    _call(_engine(ctx).regenerate, _sid(ctx))
    return None  # 같은 화면을 다시 그린다 — 옛 답이 빠지고 '생각 중'


@ui_action("admin.cc/session", "edit")
def edit(ctx: UiContext):
    """내 말 [✎ 수정](LEADER-1228·UX-374, 네이티브 앱만): 고른 내 말(seq)부터 뒤 대화를 지우고 고친 글로 새로 잇는다.
    그리핀 세션만 — 엔진이 그 밖 소속·답 만드는 중을 거절한다."""
    _owner_only(ctx)
    try:
        seq = int(ctx.arg("seq"))
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None
    msg, files, ooc = ctx.text("msg"), _file_ids(ctx), ctx.text("ooc")
    if not msg and not files and not ooc:
        raise UiError("메시지를 적어 주세요")
    _call(_engine(ctx).edit, _sid(ctx), seq, msg, files, ooc=ooc, cid=ctx.text("cid"))
    return None


@ui_action("admin.cc/session", "stop_job")
def stop_job(ctx: UiContext):
    """작업 줄 [멈추기](AR-35 4.3): 그 백그라운드 작업만. 결과는 엔진이 대화에 알림 줄로 남긴다."""
    _owner_only(ctx)
    job = str(ctx.arg("job") or "")
    if not job or len(job) > 100:
        raise UiError("잘못된 요청입니다")
    _call(_engine(ctx).stop_job, _sid(ctx), job)
    return [toast("멈추는 중이에요"), reload()]


@ui_action("admin.cc/session", "answer")
def answer(ctx: UiContext):
    _owner_only(ctx)
    try:
        ask_id = int(ctx.arg("ask"))
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None
    choice = ctx.text(f"ask_{ask_id}") if ctx.arg("free") else str(ctx.arg("choice") or "")
    if not choice:
        raise UiError("답을 적어 주세요")
    _call(_engine(ctx).answer, ask_id, choice)
    return None


@ui_action("admin.cc/options", "options")
@ui_action("admin.cc/session", "options")  # 렌더러 12 모델 바텀시트 — 고른 값은 args로 온다
def set_options(ctx: UiContext):
    _member_only(ctx)
    sid = _sid(ctx)
    if ctx.route == "admin.cc/session":
        fields = {k: str(ctx.arg(k)) for k in ("model", "effort") if ctx.arg(k) is not None}
    else:
        fields = {"model": ctx.text("model"), "effort": ctx.text("effort")}
    _call(_engine(ctx).set_options, sid, fields)
    ctx.invalidate(session_topic(sid))
    return [toast("다음 턴부터 바뀌어요"), reload()]


@ui_action("admin.cc/options", "prompt")
def set_prompt(ctx: UiContext):
    """OpenRouter 세션 시스템 프롬프트. 비우면 엔진 기본값."""
    _owner_only(ctx)
    sid = _sid(ctx)
    _call(_engine(ctx).set_options, sid, {"system_prompt": ctx.text("system_prompt")})
    ctx.invalidate(session_topic(sid))
    return [toast("다음 턴부터 이 지시로 해요"), reload()]
