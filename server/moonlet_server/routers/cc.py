"""그리핀 세션 파일 받기 — GET /api/cc/file?u&s&p&exp&sig (설계 AR-30 14절 P3)

앱은 open_url로 브라우저를 열어 받으므로 로그인 헤더가 없다. 세션 화면이 집주인 앞으로 서명한 10분짜리 링크(cc.file_link)를 준다.
받을 때 서명·만료와 함께 집주인 계정인지 다시 보고, 파일은 엔진(`GET /v1/sessions/{id}/file`)에서 그대로 흘려 보낸다.
어느 경로까지 줄지(세션 레포·worktree·올린 파일 폴더 안, 50MB까지)는 엔진이 판단한다.

네이티브 대화 화면(집주인 지시 LEADER-704, `cc_view.py`) — 노드 없이 데이터만:
  GET  /api/cc/sessions/{sid}?pages=N[&since=seq&have=h,h…] → 대화 화면 데이터. 앱은 응답 topics의 웹소켓 ui 알림을 받으면 다시 부른다.
  POST /api/cc/sessions/{sid}/op/{name} {args} → SDUI 대화 화면과 같은 액션 함수 → {toast?, undo?, back?, file?, text?, state?}
    state: 멈추기·답하기·칩 같은 동작 뒤 바뀐 상태(cc_view.head — 상단 바·지금 턴·질문·입력창, DV-1080). 앱은 화면 전체를 다시 받지 않는다
  GET  /api/cc/list[?r=|b=][&q=][&archive=1][&v=2] → 레포 목록 / 세션 목록 / 보관함 데이터(LEADER-724 4, DV-804 · v=2 홈 [⋮] LEADER-755)

작은 화면 동작의 전용 길(DV-957 — 앱이 먼저 바꾸고 실패하면 되돌린다):
  POST /api/cc/sessions/{sid}/op/rename {title} → {toast, session(엔진이 다듬은 제목의 요약)}
  POST /api/cc/sessions/{sid}/op/archive {worktree: keep|remove} → 세션 보관 화면의 고른 것도 이 길
  POST /api/cc/repos {path, name} → {repo, toast} · DELETE /api/cc/repos/{id} → {}

입력창 받아쓰기(LEADER-1305): POST /api/cc/transcribe (본문 audio/wav) → {text}
"""

import mimetypes
from pathlib import PurePath
from typing import Annotated, Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .. import cc, cc_view, chat_plugins, chat_routes, dictation, nova, nova_guest, roleplay, tf_chat
from ..deps import CurrentUser, SessionDep
from ..models import User, UserStatus
from ..ui import audience, delta
from ..ui.registry import UiError
from ..ui.screens import cc as ui
from ..ui.screens import preview as preview_ui

router = APIRouter(prefix="/api/cc", tags=["cc"])
# 그리핀 메뉴 밖 소속(#571)의 목록·새 대화·열기: tf 모듈 대화(tf_chat) · 노바(nova, LEADER-889). 그 밖의 소속은 cc_view.only_griffin이 거절한다
SCOPED = {tf_chat.SCOPE: tf_chat, nova.SCOPE: nova}
# 브라우저가 열어 보여 줄 수 있는 것만 inline — 그 밖은 내려받기
INLINE = ("image/", "text/", "application/pdf", "application/json")
# 대화 데이터 have(쉼표로 이은 12자 지문) 길이 — SDUI have와 같은 줄 수(delta.HAVE_MAX)까지
HAVE_CHARS = 13 * delta.HAVE_MAX


@router.get("/file")
async def file(u: int, s: int, p: str, exp: int, sig: str, request: Request, session: SessionDep) -> StreamingResponse:
    settings = request.app.state.settings
    if not cc.check_link(settings.jwt_secret, u, s, p, exp, sig):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "링크가 만료되었거나 올바르지 않습니다")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED or not user.is_owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "집주인만 받을 수 있어요")
    token = cc.engine_token(settings.cc_token_file)
    if token is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "세션 엔진이 꺼져 있어요")
    client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0))
    req = client.build_request("GET", f"{settings.cc_engine_url.rstrip('/')}/v1/sessions/{s}/file", params={"path": p},
                               headers={"Authorization": f"Bearer {token}"})
    try:
        r = await client.send(req, stream=True)
    except httpx.HTTPError:
        await client.aclose()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "세션 엔진이 꺼져 있어요") from None
    if r.status_code >= 400:
        await r.aread()
        await client.aclose()
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = None
        raise HTTPException(r.status_code, detail or "파일을 받지 못했어요")

    async def close() -> None:
        await r.aclose()
        await client.aclose()

    name = PurePath(p).name or "file"
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if mime.startswith("text/") or mime == "application/json":
        mime += "; charset=utf-8"
    disposition = "inline" if mime.startswith(INLINE) else "attachment"
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "private, no-store",
    }
    # 세션이 쓴 HTML·SVG를 inline으로 열어도 스크립트·폼이 우리 출처에서 돌지 않게(#823, tf.py와 같은 머리).
    # PDF만 뺀다 — 브라우저 PDF 보기가 sandbox 문서에서는 열리지 않아 미리보기가 깨진다.
    if not mime.startswith("application/pdf"):
        headers["Content-Security-Policy"] = "sandbox"
    if length := r.headers.get("content-length"):
        headers["Content-Length"] = length
    return StreamingResponse(r.aiter_raw(), media_type=mime, headers=headers, background=BackgroundTask(close))


class OpRequest(BaseModel):
    args: dict[str, Any] = Field(default_factory=dict)


def _owner(user: User) -> None:
    if not user.is_owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "집주인만 쓸 수 있습니다")


def _guest(ctx, sid: int | None = None, target: str | None = None) -> None:
    """가족이면 그 대화(sid·target)가 자기 기사 토론 노바 대화일 때만 들인다(nova_guest.admit, LEADER-1177).
    아니면 "없는 대화" — 가족은 지금처럼 403, 집주인(남의 기사 토론 세션)은 400."""
    try:
        nova_guest.admit(ctx, sid=sid, target=target)
    except UiError as e:
        code = status.HTTP_400_BAD_REQUEST if ctx.user.is_owner else status.HTTP_403_FORBIDDEN
        raise HTTPException(code, str(e)) from None


def _renderer(request: Request) -> int:
    """앱 렌더러 번호(X-Moonlet-UI). 이 길에 헤더를 싣지 않는 옛 앱은 1 — 옛 경로 이름을 받는다(LEADER-936)."""
    try:
        return int(request.headers.get("X-Moonlet-UI") or 1)
    except ValueError:
        return 1


def _scoped_session(ctx, sid: int) -> bool:
    """방금 그린(또는 앞서 그린) 대화가 노바·tf 모듈 대화인가 — 엔진을 다시 부르지 않고 그 화면이 기억한 세션 값으로 본다.
    기억이 없으면 아니라고 본다(옛 이름을 보낸다 — 앱은 두 이름 모두 받는다)."""
    info = (ui._recall(ctx, sid) or {}).get("info") or {}
    return chat_plugins.scope_of(info.get("session") or {}) in chat_routes.SCOPED


def _scoped_page(ctx) -> bool:
    """작은 화면이 노바·tf 모듈 대화 것인가 — params의 소속, 또는 세션(s)이면 그 대화."""
    if ctx.params.get("scope") in chat_routes.SCOPED:
        return True
    s = ctx.params.get("s", "")
    return s.isdigit() and _scoped_session(ctx, int(s))


def _names(out: Any, request: Request, scoped: bool) -> Any:
    """노바·tf 모듈 대화 데이터 안의 경로를 새 이름을 아는 앱에 새 이름(chat/…)으로(chat_routes.retarget)."""
    return chat_routes.retarget(out, _renderer(request)) if scoped else out


async def _announce(request: Request, ctx) -> None:
    """화면·동작이 바꾼 주제(읽음 표시·세션 목록 등)를 웹소켓으로 알린다 — SDUI 라우터와 같이(routers/ui.py).
    가족 요청이면 그 사람 기기에만(nova_guest.announce — 가족 대화 주제가 집주인 기기로 가지 않게)."""
    for job in ctx.after:
        await job()
    if await nova_guest.announce(request.app, ctx):
        return
    if ctx.invalidated:
        await audience.announce(request.app, ctx.invalidated, ctx.feature)  # 그 주제의 권한이 있는 사람에게만(issue #831)
        cc.touch(request.app, ctx.invalidated)


@router.get("/list")
async def session_list(user: CurrentUser, session: SessionDep, request: Request, r: int | None = None, b: str | None = None,
                       q: str = "", archive: bool = False, v: int = 1, scope: str | None = None, target: str | None = None,
                       list_: Annotated[str | None, Query(alias="list")] = None, pages: int = 1) -> dict:
    """그리핀 알파의 목록 데이터(LEADER-724 4): 아무것도 없으면 레포 목록, r(레포)·b(레포 없는 backend)면 그 세션 목록.
    archive면 보관함(r·b로 거름, 없으면 모두 — DV-804). q는 세션 목록·보관함·홈 최근 대화 탭의 대화 내용 찾기.
    v는 앱이 아는 목록 모양 — HOME_MENU_VERSION 이상이면 레포 목록 상단 바를 [⋮] 시트·fab로 준다(LEADER-755),
    HOME_RECENT_VERSION 이상이면 '답을 기다려요' 대신 최근 대화 탭 줄을 준다(LEADER-776),
    HOME_REPO_SHEET_VERSION 이상이면 최근 대화 [+ 새 대화]·레포 줄 [⋮]을 주고 [⋮] 시트의 '레포 관리'를 뺀다(LEADER-791),
    HOME_MORE_VERSION 이상이면 pages(받은 쪽수)만큼 7일보다 오래된 열린 세션을 최근 대화에 붙이고 남았으면 recent_more를 준다(LEADER-1474).
    scope·target은 그리핀 메뉴 밖에서 연 목록의 소속(#571) — tf_module이면 그 모듈의 대화 목록·보관함(tf_chat), 모르는 소속은 거절.
    옛 앱·기존 그리핀은 이 길을 부르지 않는다(SDUI 목록 그대로). 가족은 자기 기사 토론 노바 목록만(LEADER-1177)."""
    if scope != nova.SCOPE:
        _owner(user)
    params = {"r": str(r)} if r is not None else {"b": b} if b else {}
    ctx = cc_view.list_context(user, session, request.app, params, archive)
    if scope == nova.SCOPE:
        _guest(ctx, target=target or "")
    request.state.usage = ("screen", ctx.route, "native")
    try:
        if list_ == roleplay.MENU:  # 롤플레이 메뉴의 목록·보관함(UX 명세 DV-5532)
            return _names(await run_in_threadpool(roleplay.sessions, ctx, None, archive, q), request, True)
        if scope in SCOPED:
            return _names(await run_in_threadpool(SCOPED[scope].sessions, ctx, target, archive, q), request, True)
        cc_view.only_griffin(scope)
        if archive:
            return await run_in_threadpool(cc_view.archived, ctx, r, b, q)
        if params:
            return await run_in_threadpool(cc_view.sessions, ctx, r, b, q)
        return await run_in_threadpool(cc_view.home, ctx, v >= cc_view.HOME_MENU_VERSION, v >= cc_view.HOME_RECENT_VERSION,
                                       v >= cc_view.HOME_REPO_SHEET_VERSION, q, v >= cc_view.HOME_MORE_VERSION, pages)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.get("/new")
async def new_session(user: CurrentUser, session: SessionDep, request: Request, r: int | None = None, b: str | None = None,
                      m: str | None = None, p: str | None = None, tf: str | None = None, title: str | None = None, v: int = 1,
                      scope: str | None = None, target: str | None = None,
                      list_: Annotated[str | None, Query(alias="list")] = None) -> dict:
    """그리핀 알파의 새 세션 화면 데이터(DV-804, cc_view.new_view). 동작은 SDUI 액션(route admin.cc/new)을 그대로 쓴다.
    v는 앱이 아는 모양 — NEW_REPO_LINE_VERSION 이상이면 레포 칩 대신 레포 줄(시트로 고르기, LEADER-791).
    scope·target: tf_module이면 그 모듈과의 새 대화(tf_chat.new — 보내기는 POST /api/cc/sessions에 소속을 실어).
    옛 앱·기존 그리핀은 이 길을 부르지 않는다(SDUI 화면 그대로). 가족은 자기 기사 토론 노바 새 대화만(LEADER-1177)."""
    if scope != nova.SCOPE:
        _owner(user)
    params = {k: str(v) for k, v in (("r", r), ("b", b), ("m", m), ("p", p), ("tf", tf), ("title", title)) if v is not None}
    ctx = cc_view.new_context(user, session, request.app, params)
    if scope == nova.SCOPE:
        _guest(ctx, target=target or "")
    request.state.usage = ("screen", cc_view.NEW_ROUTE, "native")
    try:
        if list_ == roleplay.MENU:  # 새 롤플레이(레포 고르기 없음, UX 명세 DV-5532 3절)
            return _names(await run_in_threadpool(roleplay.new, ctx, None), request, True)
        if scope in SCOPED:
            return _names(await run_in_threadpool(SCOPED[scope].new, ctx, target), request, True)
        cc_view.only_griffin(scope)
        return await run_in_threadpool(cc_view.new_view, ctx, v >= cc_view.NEW_REPO_LINE_VERSION)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.get("/state")
async def griffin_state(user: CurrentUser, session: SessionDep, request: Request, open: int = 0) -> dict:
    """그리핀 도메인 데이터(DV-924, cc_view.state_data): 레포·에이전트. 새 앱은 이것을 저장소(GriffinData)에 두고 새 세션 화면을 바로 그린다.
    open은 열린 세션 요약을 몇 개까지 받을지 — 홈 최근 대화 [더 보기]가 200개 너머를 이어 받을 때 키운다(LEADER-1474). 0이면 기본."""
    _owner(user)
    ctx = cc_view.new_context(user, session, request.app, {})
    request.state.usage = ("screen", cc_view.NEW_ROUTE, "state")
    try:
        return await run_in_threadpool(cc_view.state_data, ctx, open)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.post("/transcribe")
async def transcribe(user: CurrentUser, request: Request) -> dict:
    """입력창 받아쓰기(LEADER-1305, dictation.py): 본문 = 녹음 WAV(16kHz 모노 16비트) → {text}. 그리핀 사용자(집주인)만.
    소리는 메모리에서만 쓰고 버린다 — 저장·로그 없음."""
    _owner(user)
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > dictation.MAX_BYTES:
        raise HTTPException(413, "2분까지 받아써요")
    data = await request.body()
    request.state.usage = ("action", "chat/composer", "transcribe")
    try:
        text = await run_in_threadpool(dictation.transcribe, data)
    except dictation.DictationError as e:
        raise HTTPException(e.status, str(e)) from None
    finally:
        del data
    return {"text": text}


@router.get("/repos/{rid}/git")
async def repo_git(rid: int, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """새 세션 브랜치 칩 재료(DV-924, cc_view.repo_git_data) — git 명령이 여럿이라 화면과 따로 받는다."""
    _owner(user)
    ctx = cc_view.new_context(user, session, request.app, {"r": str(rid)})
    request.state.usage = ("screen", cc_view.NEW_ROUTE, "git")
    try:
        return await run_in_threadpool(cc_view.repo_git_data, ctx, rid)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


class SwitchRequest(BaseModel):
    branch: str = ""


@router.post("/repos/{rid}/switch")
async def repo_switch(rid: int, body: SwitchRequest, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """새 세션 브랜치 시트의 [다른 브랜치로 전환](DV-924) — 레포 폴더 자체를 그 브랜치로. → {toast}"""
    _owner(user)
    ctx = cc_view.new_context(user, session, request.app, {"r": str(rid)})
    request.state.usage = ("action", cc_view.NEW_ROUTE, "switch_repo")
    try:
        out = await run_in_threadpool(cc_view.switch_branch, ctx, rid, body.branch)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    await _announce(request, ctx)
    return out


class RepoRequest(BaseModel):
    path: str = ""
    name: str = ""


@router.post("/repos")
async def repo_add(body: RepoRequest, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """레포 추가 시트 [추가](DV-957, cc_view.add_repo) → {repo: {id, name, path, closed}, toast}. 앱은 받은 레포를 저장소에 바로 얹는다."""
    _owner(user)
    ctx = cc_view.new_context(user, session, request.app, {})
    request.state.usage = ("action", cc_view.REPOS_ROUTE, "add")
    try:
        out = await run_in_threadpool(cc_view.add_repo, ctx, body.path, body.name)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    await _announce(request, ctx)
    return out


@router.delete("/repos/{rid}")
async def repo_delete(rid: int, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """레포 줄 [⋮] 목록에서 빼기(DV-957) — 폴더는 그대로. 앱은 줄을 먼저 빼고, 실패하면 되돌린다. → {}"""
    _owner(user)
    ctx = cc_view.new_context(user, session, request.app, {})
    request.state.usage = ("action", cc_view.REPOS_ROUTE, "delete")
    try:
        out = await run_in_threadpool(cc_view.delete_repo, ctx, rid)
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    await _announce(request, ctx)
    return out


# ── 미리보기(설계 AR-69 PR-2, UX 명세 DV-22131 2절) — 화면은 ui/screens/preview.py, 등록·관문·표는 엔진 ──
# 보기·열기 = 역할 권한 preview(UP-444 C), 공개 링크·닫기 = 집주인만(UP-445 A). 서버는 엔진 API만 부른다.

def _can_preview(user: User) -> None:
    if not user.is_owner and preview_ui.MENU not in user.role.permission_keys:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "미리보기 권한이 없습니다")


async def _preview_engine(request: Request, name: str, *args) -> Any:
    try:
        return await run_in_threadpool(getattr(request.app.state.cc, name), *args)
    except cc.EngineOff:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "세션 엔진이 꺼져 있어요") from None
    except cc.EngineError as e:
        raise HTTPException(e.status if e.status in (400, 404) else status.HTTP_502_BAD_GATEWAY, e.detail) from None


async def _preview_touch(request: Request) -> None:
    await request.app.state.hub.broadcast({"type": "ui", "topics": [preview_ui.MENU]})


class PublicRequest(BaseModel):
    hours: int  # 만료 필수 — 1·6·24시간(UP-445 A)


@router.get("/previews")
async def preview_list(user: CurrentUser, request: Request) -> list[dict]:
    """열린 미리보기(최근에 연 것 먼저). 공개 링크 주소는 집주인에게만 싣는다."""
    _can_preview(user)
    items = await _preview_engine(request, "previews")
    return [p if user.is_owner else {k: v for k, v in p.items() if k != "public_url"} for p in items]


@router.post("/previews/{pid}/open")
async def preview_open(pid: str, user: CurrentUser, request: Request) -> dict:
    """열기 표 발급 → {url: https://pv-<id>.stella-forge.com/__moonlet/open?t=<표>}. 누를 때마다 새 표(60초·한 번)."""
    _can_preview(user)
    return {"url": (await _preview_engine(request, "preview_ticket", pid))["url"]}


@router.post("/previews/{pid}/public")
async def preview_public(pid: str, body: PublicRequest, user: CurrentUser, request: Request) -> dict:
    """공개 링크 만들기(집주인만) → {url, expires_at}. 1·6·24시간 밖은 거절."""
    _owner(user)
    if str(body.hours) not in {h for h, _ in preview_ui.HOURS}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "열어 둘 시간은 1·6·24시간 중 하나예요")
    out = await _preview_engine(request, "preview_public", pid, body.hours)
    await _preview_touch(request)
    return out


@router.delete("/previews/{pid}/public")
async def preview_unshare(pid: str, user: CurrentUser, request: Request) -> dict:
    _owner(user)
    await _preview_engine(request, "preview_unshare", pid)
    await _preview_touch(request)
    return {}


@router.delete("/previews/{pid}")
async def preview_close(pid: str, user: CurrentUser, request: Request) -> dict:
    """미리보기 닫기(집주인만) — 등록만 지운다. 개발 서버 프로세스는 그대로."""
    _owner(user)
    await _preview_engine(request, "preview_close", pid)
    await _preview_touch(request)
    return {}


class StartRequest(BaseModel):
    repo_id: int | None = None
    backend: str | None = None
    model: str | None = None
    effort: str | None = None
    worktree: bool = False
    text: str = ""
    files: list[str] = Field(default_factory=list)
    tf: str | None = None
    title: str | None = None
    cid: str | None = None
    scope: str | None = None
    target: str | None = None
    list_: str | None = Field(None, alias="list")  # 롤플레이 메뉴의 새 롤플레이(list=roleplay, UX 명세 DV-5532)
    context: str | None = Field(None, max_length=40_000)  # 파일·서재 노바: 앱이 넘긴 '보던 화면'(UX-397 — nova.start가 2만 자로 자른다)
    auto: bool = False  # 첫 메시지를 앱이 대신 보냄(파일 노바 주간 정리안, LEADER-1362 3번) — 엔진이 확인 말(owner_said)로 치지 않는다


@router.post("/sessions")
async def start_session(body: StartRequest, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """세션 열기(DV-924, cc_view.start_session): 앱이 고른 값을 몸통에 싣는다. 같은 cid면 같은 세션(again). → {session: {id}, again?}
    거절 상태는 cc_view.CommandError(#590): 400 몸통 · 409 같은 cid에 다른 내용 · 503 엔진에 못 닿음(같은 cid로 다시 보내도 됨).
    가족은 자기 기사 토론 노바 대화만 연다(LEADER-1177)."""
    if body.scope != nova.SCOPE:
        _owner(user)
    ctx = cc_view.new_context(user, session, request.app, {})
    if body.scope == nova.SCOPE:
        _guest(ctx, target=body.target or "")
    request.state.usage = ("action", cc_view.NEW_ROUTE, "start")
    try:
        start = (roleplay.start if body.list_ == roleplay.MENU else
                 SCOPED[body.scope].start if body.scope in SCOPED else cc_view.start_session)
        out = await run_in_threadpool(start, ctx, body.model_dump())
    except UiError as e:
        raise HTTPException(getattr(e, "status", status.HTTP_400_BAD_REQUEST), str(e)) from None
    await _announce(request, ctx)
    return out


@router.get("/commands/{cid}")
async def command(cid: str, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """세션 열기 결과를 cid로 보기(#590) → {state: "done", session: {id}}. 404면 그 cid로 연 것이 없다(다시 보내도 겹치지 않는다).
    요청 번호는 사람마다 따로다 — 가족은 자기가 연 기사 토론 대화만(cc_view.command_data가 다시 본다)."""
    ctx = cc_view.new_context(user, session, request.app, {})
    try:
        return await run_in_threadpool(cc_view.command_data, ctx, cid)
    except UiError as e:
        raise HTTPException(getattr(e, "status", status.HTTP_400_BAD_REQUEST), str(e)) from None


@router.get("/page")
async def small_page(user: CurrentUser, session: SessionDep, request: Request, route: str) -> dict:
    """그리핀 알파의 작은 화면 데이터(DV-804, cc_view.PAGES — 제목 바꾸기·세션 보관·레포 관리·세션 메뉴).
    route 밖의 쿼리는 그 화면의 params다. 모르는 route는 404 — 앱은 SDUI로 그린다. 동작은 그 route의 SDUI 액션을 그대로 쓴다."""
    route = chat_routes.incoming(route)  # 새 이름(chat/rename 등)도 같은 화면(LEADER-936)
    if route not in cc_view.PAGES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "네이티브로 그리지 않는 화면이에요")
    params = {k: v for k, v in request.query_params.items() if k != "route"}
    ctx = cc_view.page_context(user, session, request.app, route, params)
    _guest_page(user, ctx)
    request.state.usage = ("screen", route, "native")
    try:
        return _names(await run_in_threadpool(cc_view.page_view, ctx), request, _scoped_page(ctx))
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


def _guest_page(user: User, ctx) -> None:
    """작은 화면: 집주인은 모두. 가족은 nova_guest.PAGES(제목 바꾸기·메뉴·보관)를 자기 대화(params s)로만."""
    if user.is_owner:
        return
    s = ctx.params.get("s", "")
    if ctx.route not in nova_guest.PAGES or not s.isdigit():
        _owner(user)
    _guest(ctx, sid=int(s))


class PageForm(BaseModel):
    route: str
    params: dict[str, str] = {}
    form: dict[str, Any] = {}
    args: dict[str, Any] = {}


@router.post("/page")
async def small_page_form(body: PageForm, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """작은 화면을 지금 칸 값(form)으로 다시 그린 데이터(DV-804 — 예약 폼의 칩을 고를 때, SDUI 액션 preview와 같다). 읽기만 한다."""
    route = chat_routes.incoming(body.route)
    if route not in cc_view.PAGES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "네이티브로 그리지 않는 화면이에요")
    ctx = cc_view.page_context(user, session, request.app, route, body.params)
    ctx.form, ctx.args = body.form, body.args
    _guest_page(user, ctx)
    request.state.usage = ("screen", route, "native")
    try:
        return _names(await run_in_threadpool(cc_view.page_view, ctx), request, _scoped_page(ctx))
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.get("/sessions/{sid}")
async def session_view(sid: int, user: CurrentUser, session: SessionDep, request: Request, pages: int = 1,
                       since: int | None = None, have: Annotated[str, Query(max_length=HAVE_CHARS)] = "") -> dict:
    """대화 화면 데이터. 엔진·tf를 부르므로 스레드에서 만든다(웹소켓 루프를 막지 않게).
    since(앞서 받은 데이터의 seq)를 주면 대화 줄은 바뀐 것만 싣는다(DV-782) — 주지 않는 앱은 지금처럼 전체.
    have(앱이 가진 줄의 지문 h를 쉼표로)를 함께 주면 지금 턴 줄도 같은 것은 same(LEADER-880) — 안 주는 옛 앱은 지금처럼.
    가족은 자기 기사 토론 노바 대화만 — 그리핀 세션·남의 대화 번호는 "없는 대화"(LEADER-1177)."""
    # 이용 기록은 SDUI 대화 화면과 같은 route, detail "native" — 옛 SDUI 화면을 언제 걷을지 이 기록으로 본다
    request.state.usage = ("screen", cc_view.ROUTE, "native")
    ctx = cc_view.context(user, session, request.app, sid, {"pages": str(pages)})
    _guest(ctx, sid=sid)
    try:
        out = await run_in_threadpool(cc_view.view, ctx, sid, pages, since, frozenset(filter(None, have.split(","))))
    except cc.EngineError as e:
        raise HTTPException(e.status if 400 <= e.status < 500 else status.HTTP_502_BAD_GATEWAY, e.detail) from None
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    await _announce(request, ctx)
    return _names(out, request, _scoped_session(ctx, sid))


@router.get("/sessions/{sid}/home")
async def session_home(sid: int, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """대화 링크(moonlet://griffin/<번호>)를 앱 밖에서 열 때 그 대화가 사는 메뉴(DV-5907) → {"menu": 메뉴 키}.
    노바는 그 노바가 붙은 메뉴, 롤플레이는 롤플레이, tf 모듈 대화는 tf. 권한은 대화 화면과 같다(가족은 자기 기사 토론 대화만)."""
    ctx = cc_view.context(user, session, request.app, sid, {})
    _guest(ctx, sid=sid)
    try:
        return await run_in_threadpool(cc_view.home_data, ctx, sid)
    except cc.EngineOff:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "세션 엔진이 꺼져 있어요") from None
    except cc.EngineError as e:
        raise HTTPException(e.status if 400 <= e.status < 500 else status.HTTP_502_BAD_GATEWAY, e.detail) from None
    except UiError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.post("/sessions/{sid}/op/{name}")
async def session_op(sid: int, name: str, body: OpRequest, user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """대화 화면 동작 하나(cc_view.run_op) — SDUI 액션과 같은 함수·같은 검사. 거절은 400과 사용자에게 보일 이유.
    가족은 nova_guest.OPS(보내기·멈추기·모델·보관·제목 등 — tf 답하기·파일은 빼고)를 자기 기사 토론 대화에만."""
    if not user.is_owner and name not in nova_guest.OPS:
        _owner(user)
    known = name in cc_view.OPS or name in cc_view.OWN_OPS
    request.state.usage = ("action", cc_view.ROUTE, name if known else None)
    ctx = cc_view.context(user, session, request.app, sid, args=body.args)
    _guest(ctx, sid=sid)
    try:
        out = await run_in_threadpool(cc_view.run_op, ctx, name)
    except UiError as e:
        session.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    await _announce(request, ctx)
    return _names(out, request, _scoped_session(ctx, sid))
