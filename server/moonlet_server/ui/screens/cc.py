"""Claude Code 세션(집주인 전용, admin.cc — 설계 AR-30). 전부 SDUI.

  admin.cc            세션 목록 · [새 세션] · [레포 관리] · 엔진이 꺼져 있으면 "세션 엔진이 꺼져 있어요"
  admin.cc/repos      세션을 열 레포 등록·지우기(검사는 엔진이 한다: git 맨 위 폴더 · 홈 아래 · ~/srv 밖)
  admin.cc/new        레포 고르기 + 첫 메시지 → 세션 화면으로
  admin.cc/session    지난 대화(옛것 위, 30개씩) → 지금 턴(본문·작업 목록·상태 줄) → 답을 기다리는 질문 → 맨 아래 고정 입력창
                      입력창에 파일 붙이기(렌더러 9) · 올린 파일·Claude가 쓴 파일에 [받기](서명 링크 /api/cc/file, P3)
                      상단 바: [대화 링크 복사] · [보관] (보관한 세션은 [다시 시작])
  admin.cc/archive    보관함 — 보관한 세션(DV-437). 목록에서는 접힌 한 줄로 들어온다
  admin.cc/menu       세션 항목 메뉴: 대화 링크 복사 · 보관하기 / 다시 시작
  admin.cc/close      worktree가 있는 세션 보관: 남기기 / 지우기(커밋 안 한 변경이 있으면 지우기를 막는다)
보관(닫기) = 턴 멈춤 + 상태 closed. 대화 기록은 엔진에 그대로 남고, [다시 시작]하면 같은 Claude Code 세션을 --resume한다.
대화 링크는 `moonlet://admin.cc/session?s=<id>` — 앱이 그 화면을 연다(글 안 링크·다른 앱에서 연 링크 모두).
렌더러 8 앱은 화면 칸 composer로 맨 아래 고정 입력창을 그린다(키보드·탭 바 위, 설계 11.2). 7 이하 앱에는 compat.py가 입력창을
본문 맨 위 카드로 낮추고, 이 화면이 순서를 새것이 위로 바꾼다(키보드가 가리지 않게, 설계 11.1).
엔진 호출은 cc.EngineClient(app.state.cc). 실시간 갱신은 cc.CcWatcher가 주제 `admin.cc`·`admin.cc:s:<id>`로 보낸다.
"""

from ... import claude_quota
from ...cc import TOPIC, EngineError, EngineOff, elapsed_label, file_link, session_topic
from ..compat import CHAT_RENDERER, COMPOSER_RENDERER, RICH_RENDERER
from ..markdown import blocks, inline, inline_links
from ..nodes import (
    avatar, back, button, call, card, chips, column, composer, copy, empty_state, icon, icon_button, image_picker, list_item,
    navigate, open_url,
    reload, row, screen, section, status, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

PAGE = 30
FILES, MAX_FILES, MAX_FILE_BYTES = "files", 4, 20 * 1024 * 1024  # composer 첨부(P3). 크기는 엔진 UPLOAD_MAX와 같게
MENU_TITLE = "그리핀"  # 메뉴 이름(집주인 결정 UP-189). 안내 문구의 "Claude Code"는 도구 이름이라 그대로 둔다.
STATUS = {
    "running": ("실행 중", "live"),
    "queued": ("기다리는 중", "idle"),
    "idle": ("내 차례", "human"),
    "interrupted": ("끊김", "blocked"),
    "closed": ("보관됨", "done"),
}
ARCHIVE_LIMIT = 200
TODO_MARK = {"completed": "✓", "in_progress": "▸", "pending": "○"}
# `claude --model`·`--effort`에 넘길 값. "" = 넘기지 않음(claude 기본값)
MODELS = [("", "기본"), ("opus", "opus"), ("sonnet", "sonnet"), ("haiku", "haiku")]
EFFORTS = [("", "기본"), ("low", "low"), ("medium", "medium"), ("high", "high"), ("xhigh", "xhigh"), ("max", "max"),
           ("ultracode", "ultracode")]  # ultracode = xhigh + 워크플로 자동 지휘(DV-436)


def _owner_only(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def _engine(ctx: UiContext):
    return ctx.app.state.cc


def _call(fn, *args):
    """액션 안에서 엔진을 부른다. 꺼져 있거나 거절하면 사용자에게 보일 UiError로."""
    try:
        return fn(*args)
    except EngineOff:
        raise UiError("세션 엔진이 꺼져 있어요") from None
    except EngineError as e:
        raise UiError(e.detail) from None


def engine_off(title: str, topics: list[str]) -> dict:
    return screen(
        title,
        empty_state("terminal", "세션 엔진이 꺼져 있어요", variant="error"),
        text("이 맥에서 Claude Code를 띄우는 세션 엔진이 아직 설치되지 않았거나 멈춰 있어요. "
             "엔진이 다시 뜨면 이 화면이 저절로 이어져요.", style="body_small", color="text_muted"),
        topics=topics,
    )


def _sid(ctx: UiContext) -> int:
    """화면 params의 s. 목록 화면의 액션(메뉴 없이 부르는 보관·되돌리기)은 args의 s."""
    try:
        return int(ctx.arg("s") or ctx.params.get("s", ""))
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None


def session_link(sid: int) -> str:
    """대화 링크(DV-437). 앱이 글 안 링크·다른 앱에서 받은 링크를 이 화면으로 연다(ScreenLink.parse)."""
    return f"moonlet://admin.cc/session?s={sid}"


def copy_link(sid: int) -> dict:
    return copy(session_link(sid), "대화 링크를 복사했어요")


def archive_command(s: dict) -> dict:
    """[보관]: worktree가 있으면 남길지 지울지 묻는 화면으로, 없으면 가벼운 확인 한 번."""
    if s.get("worktree_path"):
        return navigate("admin.cc/close", s=s["id"])
    return call("archive", s=s["id"], confirm="이 세션을 보관할까요? 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요.")


# ── 목록 ──

def session_row(s: dict) -> dict:
    label, tone = STATUS.get(s["status"], (s["status"], "idle"))
    detail = [s.get("repo_name") or "", s.get("last_line") or "", elapsed_label(s.get("updated_at"))]
    return list_item(
        s.get("title") or f"세션 {s['id']}",
        supporting=" · ".join(d for d in detail if d) or None,
        trailing=row(status(label, tone), icon_button("more_vert", navigate("admin.cc/menu", s=s["id"]), description="세션 메뉴"),
                     spacing="none", align="center"),
        action=navigate("admin.cc/session", s=s["id"]),
    )


def archive_row(n: int) -> dict:
    """목록 맨 아래 접힌 보관함 한 줄 — 누르면 보관함 화면."""
    return card(list_item("보관함", supporting=f"보관한 세션 {n}개 · 열어서 대화를 보거나 다시 시작해요",
                          leading=icon("archive", color="text_muted"), trailing=icon("chevron_right", color="text_muted"),
                          action=navigate("admin.cc/archive")), padding="none", spacing="none")


def quota_line(quota: dict | None) -> dict | None:
    """목록 머리의 Claude 사용량 한 줄(설계 12절 — Ikran·tf 모듈과 같은 한도를 나눠 쓴다). 계산은 claude_quota.
    이 화면은 세션 이벤트마다 다시 그려져서, tf board를 읽지 않고 60초 기억되는 계정 조회 값만 쓴다. 없으면 그리지 않는다."""
    if not quota:
        return None
    worst = min(quota["lines"], key=lambda l: l["remaining"] if l["remaining"] is not None else 101)
    return row(
        status("사용량", worst["tone"], style="dot_text"),
        text(" · ".join(l["label"] for l in quota["lines"]), style="label_small", color="text_muted", weight=1),
        spacing="sm", align="center",
    )


@ui_screen("admin.cc")
def sessions(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        open_ = _engine(ctx).sessions("open", 50)
        closed = _engine(ctx).sessions("closed", ARCHIVE_LIMIT)
    except EngineOff:
        return engine_off(MENU_TITLE, [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    return screen(
        MENU_TITLE,
        quota_line(claude_quota.quota_lines([], usage=claude_quota.oauth_usage())),
        text("이 맥에서 Claude Code 세션을 열어 일을 시켜요. 도구는 자동으로 허용되고, 첫 파일 쓰기 때 worktree·main을, "
             "보호된 경로를 고칠 때는 허용 여부를 물어요.",
             style="body_small", color="text_muted"),
        section("열린 세션"),
        open_ and card(*[session_row(s) for s in open_], padding="none", spacing="none"),
        not open_ and empty_state("terminal", "열린 세션이 없어요"),
        closed and archive_row(len(closed)),
        actions=[icon_button("description", navigate("admin.cc/repos"), description="레포 관리")],
        fab=button("새 세션", navigate("admin.cc/new"), icon="add"),
        topics=[TOPIC],
    )


@ui_screen("admin.cc/archive")
def archive(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        closed = _engine(ctx).sessions("closed", ARCHIVE_LIMIT)
    except EngineOff:
        return engine_off("보관함", [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    return screen(
        "보관함",
        text("보관한 세션의 대화는 그대로 남아 있어요. 열어서 보거나 [다시 시작]으로 이어 가요.",
             style="body_small", color="text_muted"),
        closed and card(*[session_row(s) for s in closed], padding="none", spacing="none"),
        not closed and empty_state("archive", "보관한 세션이 없어요"),
        topics=[TOPIC],
    )


def _summary(ctx: UiContext, sid: int) -> dict:
    try:
        return _engine(ctx).session(sid)["session"]
    except EngineError as e:
        raise UiError(e.detail) from None


@ui_screen("admin.cc/menu")
def session_menu(ctx: UiContext) -> dict:
    """세션 항목 메뉴(목록의 ⋮): 대화 링크 복사 · 보관하기 / 다시 시작."""
    _owner_only(ctx)
    try:
        s = _summary(ctx, _sid(ctx))
    except EngineOff:
        return engine_off("세션 메뉴", [TOPIC])
    closed = s["status"] == "closed"
    items = [
        list_item("대화 링크 복사", supporting="다른 그리핀 대화·tf 티켓·메시지에 붙이면 이 대화로 바로 와요",
                  leading=icon("link", color="text_muted"), action=copy_link(s["id"])),
        list_item("다시 시작", supporting="보관함에서 꺼내 이 대화를 이어 가요", leading=icon("unarchive", color="text_muted"),
                  action=call("reopen")) if closed else
        list_item("보관하기", supporting="턴을 멈추고 보관함으로 옮겨요. 대화는 남아요", leading=icon("archive", color="text_muted"),
                  action=archive_command(s)),
    ]
    return screen(
        s.get("title") or f"세션 {s['id']}",
        card(*items, padding="none", spacing="none"),
        topics=[TOPIC, session_topic(s["id"])],
    )


@ui_screen("admin.cc/close")
def close_screen(ctx: UiContext) -> dict:
    """worktree가 있는 세션 보관: 남기기 / 지우기. 커밋 안 한 변경이 있거나 확인을 못 하면 지우기를 막는다."""
    _owner_only(ctx)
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


@ui_action("admin.cc/session", "archive")
@ui_action("admin.cc/menu", "archive")
def archive_quick(ctx: UiContext):
    """worktree 없는 세션: 확인 한 번 뒤 보관하고 목록으로."""
    _owner_only(ctx)
    return [back(), _archive(ctx)]


@ui_action("admin.cc/close", "archive")
def archive_choose(ctx: UiContext):
    _owner_only(ctx)
    worktree = "remove" if ctx.arg("worktree") == "remove" else "keep"
    return [back(), back(), _archive(ctx, worktree)]  # 보관 화면 → 세션(또는 메뉴) → 목록


@ui_action("admin.cc", "reopen")  # 보관 알림의 [되돌리기] — 목록에서 부른다
@ui_action("admin.cc/session", "reopen")
@ui_action("admin.cc/menu", "reopen")
def reopen(ctx: UiContext):
    """다시 시작: 보관함에서 꺼낸다. 다음 메시지가 같은 Claude Code 세션을 --resume한다(엔진)."""
    _owner_only(ctx)
    sid = _sid(ctx)
    _call(_engine(ctx).reopen, sid)
    ctx.invalidate(TOPIC, session_topic(sid))
    if ctx.route == "admin.cc/session":
        return None
    if ctx.route == "admin.cc":
        return [toast("보관을 되돌렸어요")]
    if ctx.params.get("from") == "session":  # 대화 화면의 [⋮]에서 — 그 화면으로 돌아간다
        return [back(), toast("다시 열었어요")]
    return [toast("다시 열었어요"), navigate("admin.cc/session", s=sid)]


# ── 레포 ──

@ui_screen("admin.cc/repos")
def repos(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        items = _engine(ctx).repos()
    except EngineOff:
        return engine_off("레포 관리", [TOPIC])
    return screen(
        "레포 관리",
        text("세션을 열 git 레포의 맨 위 폴더를 등록해요. 홈 폴더 아래만 되고, ~/srv 아래(운영 배포 클론)는 안 돼요.",
             style="body_small", color="text_muted"),
        items and card(*[
            list_item(r["name"], supporting=r["path"],
                      trailing=icon_button("delete", call("delete", id=r["id"], confirm=f"‘{r['name']}’ 레포를 목록에서 뺄까요? 폴더는 그대로예요."),
                                           description="빼기"))
            for r in items
        ], padding="none", spacing="none"),
        not items and empty_state("description", "등록한 레포가 없어요"),
        section("레포 추가"),
        card(
            text_field("path", label="폴더 경로", placeholder="/Users/stella/workspace/moonlet"),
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


# ── 새 세션 ──

@ui_screen("admin.cc/new")
def new_session(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        items = _engine(ctx).repos()
    except EngineOff:
        return engine_off("새 세션", [TOPIC])
    if not items:
        return screen("새 세션", empty_state("description", "먼저 세션을 열 레포를 등록해 주세요",
                                            button=button("레포 관리", navigate("admin.cc/repos"))), topics=[TOPIC])
    return screen(
        "새 세션",
        section("레포"),
        chips("repo", [(str(r["id"]), r["name"]) for r in items], str(items[0]["id"])),
        section("첫 메시지"),
        text_field("text", placeholder="무엇을 할까요?", multiline=True),
        button("시작", call("start"), icon="play_arrow"),
        topics=[TOPIC],
    )


@ui_action("admin.cc/new", "start")
def start(ctx: UiContext):
    _owner_only(ctx)
    msg = ctx.text("text")
    if not msg:
        raise UiError("첫 메시지를 적어 주세요")
    try:
        repo_id = int(ctx.text("repo"))
    except ValueError:
        raise UiError("레포를 골라 주세요") from None
    s = _call(_engine(ctx).create_session, repo_id, msg)
    ctx.invalidate(TOPIC)
    return [navigate("admin.cc/session", s=s["id"])]


# ── 세션 ──

def ask_card(ask: dict) -> dict:
    p = ask.get("payload") or {}
    aid = ask["id"]
    if ask.get("kind") == "permission":  # 보호 경로 등 Claude Code가 사람에게 물은 도구(설계 7.3)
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
    if ask.get("kind") == "tf_send":  # Claude가 tf에 보내려는 지시(AR-32) — 집주인이 [보내기]를 골라야만 간다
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


def session_actions(s: dict) -> list[dict]:
    """상단 바 [⋮] 하나 → 세션 메뉴(대화 링크 복사 · 보관하기 / 다시 시작). 동작마다 아이콘을 두지 않는다 —
    제목 자리를 지키고, 위험해 보이는 아이콘이 맨 위에 맨몸으로 있지 않게(issue #234). from=session: 메뉴에서 한 일 뒤 이 화면으로 돌아온다."""
    return [icon_button("more_vert", navigate("admin.cc/menu", s=s["id"], **{"from": "session"}), description="세션 메뉴")]


def _answer(value: str, spans: bool = False, rich: bool = False) -> dict:
    """Claude 답 본문. rich(렌더러 11): 글자 꾸밈·블록 간격을 서버가 정한다(간격은 블록 padding, 바깥은 spacing none)."""
    return column(*blocks(value, link_spans=spans, rich=rich), spacing="none" if rich else "xs", width="fill")


def live_card(live: dict | None, stoppable: bool = False, spans: bool = False, rich: bool = False) -> dict | None:
    """지금 턴의 고정 프레임: 본문 → 작업 목록 → 상태 줄(끝에 [중지] — 입력창 바로 위라 쓸 때 바로 찾는다, issue #234).
    spans: 링크를 글 안에서 색으로(렌더러 10). rich: 글자 꾸밈(렌더러 11)."""
    if not live:
        return None
    return card(
        live.get("text") and _answer(live["text"], spans, rich),
        *todo_nodes(live.get("todos") or []),
        row(status("실행 중", "live", style="dot_text"),
            text(live.get("status") or "", style="label_small", color="text_muted", weight=1),
            stoppable and STOP, spacing="sm", align="center"),
    )


def _file_row(label: str, path: str, link) -> dict:
    """파일 한 줄 + [받기](서명 링크를 브라우저로, P3). link가 없으면(시험) 글만."""
    return row(text(label, style="label_small", color="text_muted", max_lines=2, weight=1),
               link and button("받기", link(path), variant="text"), spacing="sm", align="center")


def user_bubble(body: str | None, files: list[dict]) -> dict:
    """내 메시지(렌더러 11, DV-411): 오른쪽 말풍선. Claude 답은 바탕 없는 본문이라 바탕·자리로 말한 사람이 갈린다.
    왼쪽을 xxl 비워 긴 글도 화면 끝까지 차지 않게 한다(짧은 글은 오른쪽 끝에 붙는다)."""
    return row(
        # 붙여 넣은 링크(대화 링크 등)는 글 안에서 누른다(DV-437)
        column(body and text(body, style="body_large", color="on_accent_soft", links=inline_links(body) or None), *files,
               bg="accent_soft", radius="lg", padding=["sm", "md"], spacing="xs"),
        arrange="end", width="fill", padding=["none", "none", "none", "xxl"],
    )


LOW_CONTEXT = 20  # 이 %(남은 양) 이하면 턴 끝 줄을 눈에 띄게


def context_left(d: dict) -> int | None:
    """턴 끝 데이터 → 컨텍스트 남은 %(0~100). 마지막 호출의 토큰(엔진이 붙임) ÷ Claude Code가 준 창 크기.
    둘 중 하나라도 없으면(엔진이 붙이기 전의 옛 턴 등) None — 짐작한 창 크기로 채우지 않는다."""
    used, size = d.get("context_tokens"), d.get("context_window")
    if not isinstance(used, int) or not isinstance(size, int) or size <= 0:
        return None
    return max(0, min(100, 100 + (-used * 100 // size)))  # 쓴 양은 올림 — 남은 양을 부풀리지 않는다


def event_node(ev: dict, link=None, spans: bool = False, rich: bool = False) -> dict | None:
    """저장된 이벤트 하나 → 노드(그리지 않는 것은 None). 순수 함수.
    link(path) → 그 파일을 받는 명령. 올린 파일과 Claude가 만들거나 고친 파일(Write·Edit 등)에 [받기]를 붙인다.
    spans: 링크를 글 안에서 색으로(렌더러 10). rich: 글자 꾸밈·내 메시지 말풍선(렌더러 11)."""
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
    if kind == "turn_end":
        if d.get("status") == "error":
            return text(inline(f"턴 실패: {d.get('error') or d.get('result') or ''}"), style="label_small", color="danger")
        left = context_left(d)
        bits = [f"{(d.get('duration_ms') or 0) / 1000:.0f}초" if d.get("duration_ms") else "",
                f"컨텍스트 {left}% 남음" if left is not None else ""]
        # 금액은 빼고 컨텍스트 남은 양(DV-429, 사람 지시). 20% 이하면 곧 자동 압축되니 주황으로.
        return text(" · ".join(["턴 끝", *[b for b in bits if b]]), style="label_small",
                    color="warning" if left is not None and left <= LOW_CONTEXT else "text_muted")
    if kind == "notice":  # 엔진 안내는 `경로`처럼 마크다운이라 기호를 걷어 낸다(#235). 도구 요약은 명령 원문이라 그대로 둔다.
        return text(inline(d.get("text", "")), style="label_small", color="text_muted")
    if kind == "answer":
        return text(f"답: {d.get('choice', '')}", style="label_small", color="text_muted")
    if kind in TF_LINES:  # tf 창구(AR-32). 티켓·결정 카드는 다음 단계에서 — 지금은 한 줄로
        return text(inline(tf_line(kind, d)), style="label_small", color="text_muted", max_lines=3)
    return None


TF_KIND = {"report": "보고", "decision": "결정 요청", "done": "끝남"}
TF_LINES = ("tf_ticket", "tf_notice", "tf_unwoken", "tf_ask")


def tf_line(kind: str, d: dict) -> str:
    if kind == "tf_ticket":
        return f"📮 tf에 맡겼어요: {d.get('ticket', '')} {d.get('title', '')}"
    if kind == "tf_ask":
        return f"🗳 결정 요청 {d.get('ticket', '')} {d.get('title', '')} — tf 메뉴에서 답해 주세요"
    items = " · ".join(f"{i.get('ticket', '')} {TF_KIND.get(i.get('kind'), '소식')}" for i in d.get("items") or [])
    if kind == "tf_unwoken" or d.get("wake") == "closed":
        return f"🔔 tf 소식: {items} — {d.get('text') or '끝난 대화예요 — 알림만 남겼어요'}"
    return f"🔔 tf 소식: {items} — 곧 Claude가 요약해요"


# 이벤트 종류 → 말한 사람. 없는 종류(notice 등)는 앞사람을 이어 간다.
SPEAKERS = {"user": "나", "answer": "나", "text": "Claude", "tool": "Claude", "tool_result": "Claude", "todos": "Claude", "file": "Claude"}
SPEAKER_SEED = {"나": 1, "Claude": 0}  # 아바타 색(avatar_<seed % 4 + 1>): 나 = 파랑, Claude = 주황


def speaker_line(who: str) -> dict:
    """메시지 묶음 머리: 아바타 + 이름(DV-404 — 누가 말했는지·메시지 경계를 보인다)."""
    return row(avatar(who, SPEAKER_SEED[who], size="s"), text(who, style="label_large", font_weight="semibold"),
               spacing="sm", align="center", padding=["sm", "none", "none", "none"])


def conversation(events: list[dict], link=None, spans: bool = False, rich: bool = False) -> list[dict]:
    """지난 대화(옛것 위) → 노드. 말한 사람이 바뀌는 자리마다 이름 줄을 넣는다. 순수 함수.
    rich(렌더러 11): 내 메시지는 말풍선이 말한 사람을 보이므로 "나" 이름 줄은 넣지 않는다."""
    out, who = [], None
    for ev in events:
        node = event_node(ev, link, spans, rich)
        if not node:
            continue
        speaker = SPEAKERS.get(ev.get("kind"), who)
        if speaker and speaker != who and not (rich and speaker == "나"):
            out.append(speaker_line(speaker))
        who = speaker
        out.append(node)
    return out


def options_row(s: dict) -> dict:
    """세션 머리의 한 줄: 지금 model·effort + [바꾸기](admin.cc/options). chips를 여기 두면 대화가 네 줄 밀려서 따로 뺐다."""
    label = f"모델 {s.get('model') or '기본'} · effort {s.get('effort') or '기본'}"
    return row(text(label, style="label_small", color="text_muted", weight=1),
               button("바꾸기", navigate("admin.cc/options", s=s["id"]), variant="text"), spacing="sm", align="center")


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
    models = list(MODELS)
    if s.get("model") and s["model"] not in dict(models):
        models.append((s["model"], s["model"]))
    return screen(
        "모델·effort",
        text("고르면 다음 턴부터 바뀌어요. 지금 도는 턴은 그대로예요.", style="body_small", color="text_muted"),
        section("모델"),
        chips("model", models, s.get("model") or "", action=call("options")),
        section("effort(생각 깊이)"),
        chips("effort", EFFORTS, s.get("effort") or "", action=call("options")),
        topics=[session_topic(sid)],
    )


@ui_screen("admin.cc/session")
def session_screen(ctx: UiContext) -> dict:
    _owner_only(ctx)
    sid = _sid(ctx)
    topics = [session_topic(sid)]
    try:
        pages = max(1, min(int(ctx.params.get("pages", "1")), 20))
    except ValueError:
        pages = 1
    try:
        info = _engine(ctx).session(sid)
        events = _engine(ctx).events(sid, PAGE * pages)
    except EngineOff:
        return engine_off("세션", topics)
    except EngineError as e:
        raise UiError(e.detail) from None
    s, live, asks = info["session"], info.get("live"), info.get("asks") or []
    label, tone = STATUS.get(s["status"], (s["status"], "idle"))
    closed = s["status"] == "closed"
    where = {"worktree": f"worktree {s.get('branch') or ''}", "main": "main"}.get(s.get("workspace"), "")
    # 중지·끝내기는 앱 바가 아니라 쓰는 자리 옆 글자 버튼(issue #234 — 위험 동작은 화면 맨 위에 두지 않는다).
    # 중지는 지금 턴 카드 상태 줄 끝, 그 카드가 없으면(대기 중 등) 머리 줄 끝.
    stoppable = s["status"] in ("running", "queued")
    secret = ctx.app.state.settings.jwt_secret
    link = lambda path: open_url(file_link(secret, ctx.user.id, sid, path))  # noqa: E731
    more = len(events) >= PAGE * pages and button("이전 보기", navigate("admin.cc/session", s=sid, pages=pages + 1), variant="text")
    place = " · ".join(x for x in (s.get("repo_name"), where) if x)
    ask_cards = [ask_card(a) for a in asks]
    extra = {}
    # 렌더러 10은 상태·레포를 상단 바 부제로 올리고(DV-404), 대화는 말한 사람 이름 줄로 나눈다.
    # 8~9는 채팅 순서: 지난 대화(옛것 위) → 지금 턴 → 답을 기다리는 질문 → 맨 아래 composer.
    # 7 이하는 입력 카드(compat가 맨 위에 넣음) → 질문 → 지금 턴 → 지난 대화(새것이 위).
    if ctx.client_version >= CHAT_RENDERER:
        rich = ctx.client_version >= RICH_RENDERER
        history = conversation(events, link, spans=True, rich=rich)
        extra["subtitle"] = " · ".join(x for x in (label, place) if x)
        head = archived_card() if closed else row(
            text(f"모델 {s.get('model') or '기본'} · effort {s.get('effort') or '기본'}", style="label_small",
                 color="text_muted", max_lines=1, weight=1),
            button("바꾸기", navigate("admin.cc/options", s=sid), variant="text"),
            stoppable and not live and STOP, spacing="xs", align="center")
        last = next((SPEAKERS[e.get("kind")] for e in reversed(events) if e.get("kind") in SPEAKERS), None)
        now = live and [last != "Claude" and speaker_line("Claude"), live_card(live, stoppable, spans=True, rich=rich)]
        body = [head, more, *history, *(now or []), *ask_cards]
    else:
        history = [n for n in (event_node(e, link) for e in events) if n]
        head = row(status(label, tone), text(place, style="label_small", color="text_muted", max_lines=1, weight=1),
                   stoppable and not live and STOP, spacing="sm", align="center")
        head = column(head, archived_card() if closed else options_row(s), spacing="xs")
        title = history and section("대화")
        if ctx.client_version >= COMPOSER_RENDERER:
            body = [head, more, title, *history, live_card(live, stoppable), *ask_cards]
        else:
            body = [head, *ask_cards, live_card(live, stoppable), title, *reversed(history), more]
    return screen(
        s.get("title") or f"세션 {sid}",
        *body,
        not history and not live and empty_state("chat", "아직 대화가 없어요"),
        actions=session_actions(s),
        topics=topics,
        **extra,
        composer=composer(
            "msg", call("send"), placeholder="메시지를 적어요", disabled=closed,
            # 질문이 열린 동안 여기 글은 답이 아니라 다음 턴으로 줄 선다 — 답 자리를 알려 준다(issue #248).
            hint=ARCHIVED_HINT if closed else ASK_HINT if asks
            else "지금 턴이 끝나면 이어서 보내요" if s["status"] in ("running", "queued") else None,
            attach=None if closed else image_picker(FILES, label="파일 붙이기", max=MAX_FILES, accept="any"),
        ),
        stick_bottom=True,
    )


def _attachments(value) -> list[dict]:
    """composer 첨부 값 [{"name","mime","data"(base64)}] 검사. 크기는 base64 길이로 어림한다(정확한 검사는 엔진)."""
    if not value:
        return []
    if not isinstance(value, list) or len(value) > MAX_FILES:
        raise UiError(f"파일은 {MAX_FILES}개까지 붙일 수 있어요")
    out = []
    for item in value:
        if not isinstance(item, dict) or not item.get("data"):
            raise UiError("파일을 읽지 못했어요")
        if len(str(item["data"])) * 3 // 4 > MAX_FILE_BYTES:
            raise UiError(f"파일 하나는 {MAX_FILE_BYTES // 1024 // 1024}MB까지예요")
        out.append({"name": str(item.get("name") or "file")[:200], "mime": str(item.get("mime") or "")[:200],
                    "data": str(item["data"])})
    return out


@ui_action("admin.cc/session", "send")
def send(ctx: UiContext):
    _owner_only(ctx)
    msg, sid = ctx.text("msg"), _sid(ctx)
    files = _attachments(ctx.form.get(FILES))
    if not msg and not files:
        raise UiError("메시지를 적어 주세요")
    ids = [_call(_engine(ctx).upload, sid, f["name"], f["mime"], f["data"])["file_id"] for f in files]
    _call(_engine(ctx).send, sid, msg, ids)
    return None  # 같은 화면을 다시 그려 입력 칸·첨부를 비운다


@ui_action("admin.cc/session", "stop")
def stop(ctx: UiContext):
    _owner_only(ctx)
    _call(_engine(ctx).stop, _sid(ctx))
    return [toast("중지했어요"), reload()]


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
def set_options(ctx: UiContext):
    _owner_only(ctx)
    _call(_engine(ctx).set_options, _sid(ctx), {"model": ctx.text("model"), "effort": ctx.text("effort")})
    ctx.invalidate(session_topic(_sid(ctx)))
    return [toast("다음 턴부터 바뀌어요"), reload()]
