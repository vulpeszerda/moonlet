"""서버 정의 화면(SDUI) API.

  POST /api/ui/screen  {"route","params","have"}                  → 화면
  POST /api/ui/action  {"route","params","action","args","form"}  → {"effects":[명령…]}
화면 = {"route","params","title","body":[노드…],"actions":[노드…],"topics":[…]}. 노드·명령 형식은 ui/nodes.py.
앱은 렌더러 버전을 X-Moonlet-UI 헤더로 보낸다(그보다 새 노드·토큰은 ui/compat.py가 낮춘다). 액션이 ctx.invalidate()한 주제는 웹소켓 {"type":"ui","topics"}로 알린다.
렌더러 21 앱에는 key 노드마다 지문 h를 붙이고, 요청 have(가진 key → h)와 같은 노드는 same으로 보낸다(ui/delta.py, 설계 AR-41).
"""

import logging
import time
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StringConstraints

from .. import cc, chat_routes, nova_guest
from ..catalog import FEATURES_BY_KEY, OWNER_FEATURES_BY_KEY, TF_FEATURE
from ..deps import CurrentUser, SessionDep
from ..releases import PLATFORMS
from ..usage import parse_client_header
from ..ui import screens  # noqa: F401  (화면·액션 등록)
from ..ui import audience, delta, figure, links
from ..ui.compat import DELTA_RENDERER, downgrade, downgrade_effects
from ..ui.nodes import render, screen, text
from ..ui.registry import ACTIONS, SCREENS, UiContext, UiError
from ..ui.screens import home as home_screen
from ..views import granted_keys

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ui", tags=["ui"])

# 첫 마디(메뉴 키)는 소문자. 뒤 마디는 새 앱 안 주소의 경로(`tf/moonlet.LEADER-646`, ui/links.py)라 대문자도 받는다.
ROUTE_PATTERN = r"^[a-z][a-z0-9._-]*(/[A-Za-z0-9._-]+)*$"
# 역할 권한 메뉴 + 집주인 전용 메뉴 + 사람마다 주는 메뉴(tf). 권한은 granted_keys로 검사한다.
SDUI_FEATURES = {**FEATURES_BY_KEY, **OWNER_FEATURES_BY_KEY, TF_FEATURE.key: TF_FEATURE}


class ScreenRequest(BaseModel):
    route: str = Field(pattern=ROUTE_PATTERN, max_length=128)
    params: dict[str, str] = {}


class ScreenGet(ScreenRequest):
    # 앱이 이미 가진 key 노드 → 지문(렌더러 21). 같은 노드는 응답에서 same이 된다.
    have: dict[Annotated[str, StringConstraints(max_length=delta.KEY_MAX)], Annotated[str, StringConstraints(max_length=32)]] = Field(
        default_factory=dict, max_length=delta.HAVE_MAX)


class ActionRequest(ScreenRequest):
    action: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = {}
    form: dict[str, Any] = {}


UiVersion = Annotated[int, Header(alias="X-Moonlet-UI")]


def _resolve(body: ScreenRequest, request: Request) -> None:
    """새 앱 안 주소의 경로(`griffin/12`)를 서버 화면 route·params로 푼다 — 새 주소를 모르는 옛 앱도 그 화면이 열린다(LEADER-661).
    공통 대화 화면의 새 이름(`chat/…`, LEADER-936)은 등록된 이름(`admin.cc/…`)으로 — 같은 화면·같은 권한·같은 이용 기록 이름."""
    body.route, body.params = links.resolve(chat_routes.incoming(body.route), body.params, request.app.state.settings.cc_tf_node)


def _scoped(ctx: UiContext) -> bool:
    """노바·tf 모듈 대화 화면(소속 params)인가 — 그 화면이 내보내는 경로는 새 이름을 아는 앱에 새 이름으로(chat_routes.retarget)."""
    return ctx.params.get("scope") in chat_routes.SCOPED


def _context(body: ScreenRequest, user, session, request: Request, version: int) -> UiContext:
    platform, code, device = parse_client_header(request.headers.get("X-Moonlet-Client"))
    release = request.headers.get("X-Moonlet-Release")
    return _new_context(body.route, dict(body.params), user, session, request.app, version, platform, code,
                        release if release in PLATFORMS else None, device, defer_guest=True)


# 메뉴 권한이 없어도 [_admit]이 들일 수 있는 메뉴: 그리핀 대화 길 위의 가족 기사 토론 노바 대화(LEADER-1177, nova_guest)
GUEST_FEATURE = "admin.cc"


def _new_context(route: str, params: dict[str, str], user, session, app, version: int,
                 platform: str | None = None, code: int | None = None, release: str | None = None,
                 device: str | None = None, defer_guest: bool = False) -> UiContext:
    """defer_guest: 그리핀 메뉴 권한이 없는 사람도 ctx를 만들어 준다 — 부른 쪽이 args까지 채운 뒤 반드시 [_admit]을 부른다."""
    feature = SDUI_FEATURES.get(route.split("/", 1)[0])
    if feature is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "없는 화면입니다")
    if feature.key not in granted_keys(user) and not (defer_guest and feature.key == GUEST_FEATURE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "권한이 없습니다")
    return UiContext(
        user=user, session=session, route=route, params=params, client_version=version, app=app,
        device_platform=platform, device_version_code=code, release_platform=release, device_id=device,
    )


def _admit(ctx: UiContext, action: str | None) -> None:
    """메뉴 권한이 없는 사람(가족)의 그리핀 대화 길 요청: 자기 기사 토론 노바 대화의 정해진 화면·액션만(nova_guest.admit_sdui).
    권한이 있는 사람은 그대로. 거절은 다른 메뉴처럼 403."""
    if ctx.feature in granted_keys(ctx.user):
        return
    try:
        nova_guest.admit_sdui(ctx, action)
    except UiError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "권한이 없습니다") from None


def render_for(app, user, session, route: str, params: dict[str, str], version: int, platform: str | None = None) -> dict[str, Any]:
    """그리핀 화면 보기(screen.py, LEADER-1029): 앱이 보고한 route·params의 화면을 그 사람 권한으로 다시 만든다.
    앱이 받은 것과 같은 꼴(낮추기까지, 지문·same 없이 통째). 알림 지우기·이용 기록은 하지 않는다 — 사람이 연 것이 아니다."""
    body = ScreenRequest(route=route, params=params)
    body.route, body.params = links.resolve(chat_routes.incoming(body.route), body.params, app.state.settings.cc_tf_node)
    ctx = _new_context(body.route, dict(body.params), user, session, app, version, platform, defer_guest=True)
    _admit(ctx, None)
    out = _render(ctx)
    if _scoped(ctx):
        out = chat_routes.retarget(out, version)
    return downgrade(out, version)


def _placeholder(ctx: UiContext) -> dict:
    """화면을 아직 안 만든 메뉴. 메뉴만 추가해도 깨지지 않게 한다."""
    feature = SDUI_FEATURES[ctx.feature]
    return screen(
        feature.title,
        text(f"{ctx.user_label}님({ctx.user.role.name})에게 보이는 {feature.title} 화면입니다.", style="body_medium"),
        text("아직 서버에 화면이 없어요. server/moonlet_server/ui/screens/ 에 추가하세요.", style="body_small", color="on_surface_variant"),
    )


def _finish(ctx: UiContext, out: dict[str, Any]) -> dict[str, Any]:
    return delta.dedupe({
        **figure.place_screen(out),  # 차트·그림의 바탕 규칙(UX-317)
        "route": ctx.route,
        "params": ctx.params,
        "actions": out.get("actions") or [],
        "topics": out.get("topics") or [ctx.feature],
    }, ctx.route)


def _mark_renders(effects: list[dict[str, Any]], version: int) -> list[dict[str, Any]]:
    """액션 결과 render 화면에도 지문을 단다 — 그 뒤 갱신이 have로 바뀐 것만 받게(렌더러 21). 결과 자체는 통째로."""
    if version >= DELTA_RENDERER:
        for e in effects:
            if e.get("type") == "render" and isinstance(e.get("screen"), dict):
                delta.mark(delta.dedupe(e["screen"]))
    return effects


def _render(ctx: UiContext) -> dict[str, Any]:
    fn = SCREENS.get(ctx.route)
    if fn is None:
        if "/" in ctx.route:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "없는 화면입니다")
        fn = _placeholder
    try:
        return _finish(ctx, fn(ctx))
    except UiError as e:
        # 거절 이유를 로그에 남긴다(#149). 입력 값·사용자는 남기지 않는다.
        log.info("ui 화면 거절 route=%s: %s", ctx.route, e)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


def _log_size(route: str, version: int, full: dict, sent: dict, have: int, same: int, built: float) -> None:
    """응답 크기 로그(AR-41 PR-1) — key를 단 화면만(그리핀 대화·세션 목록). full = have 없이 줬을 크기, sent = 보낸 크기(압축 전 바이트).
    보류한 다음 일(액션 have·이어 붙이기·화면 캐시)을 할지 이 줄로 잰다(설계 7절). params 값·내용은 남기지 않는다."""
    if not any("key" in n for n in full.get("body") or [] if isinstance(n, dict)):
        return
    whole = delta.size(full)
    log.info("ui 화면 크기 route=%s v=%d full=%d sent=%d have=%d same=%d build_ms=%d",
             route, version, whole, whole if sent is full else delta.size(sent), have, same, round(built * 1000))


@router.post("/screen")
def get_screen(
    body: ScreenGet, user: CurrentUser, session: SessionDep, request: Request, background: BackgroundTasks,
    version: UiVersion = 1,
) -> dict:
    _resolve(body, request)
    # 이용 기록 미들웨어가 이 요청을 `request` 대신 화면 열기로 남긴다(params 값은 남기지 않는다).
    request.state.usage = ("screen", body.route, None)
    started = time.perf_counter()
    ctx = _context(body, user, session, request, version)
    _admit(ctx, None)
    out = _render(ctx)
    if _scoped(ctx):
        out = chat_routes.retarget(out, version)
    out = downgrade(out, version)
    built = time.perf_counter() - started
    full, same = out, 0
    if version >= DELTA_RENDERER:
        full = delta.mark(out)
        out, same = delta.shrink(full, body.have)
    _log_size(body.route, version, full, out, len(body.have), same, built)
    # 이 화면을 가리키는 알림이 떠 있으면 그 사람의 모든 기기에서 지운다(LEADER-512). 응답 뒤에 보낸다.
    notices = getattr(request.app.state, "notices", None)
    if notices is not None and notices.matches(user.id, body.route, body.params):
        background.add_task(notices.seen, user.id, body.route, body.params)
    return out


@router.get("/badges")
def get_badges(user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """메뉴 숫자 뱃지: {"badges": {메뉴 키: 수}, "quiet": {메뉴 키: 수}, "new": [메뉴 키]}. 0인 메뉴는 없다.
    badges는 폰 하단 막대·사이드바, quiet는 사이드바만, new는 숫자 대신 "N"(막대·사이드바, 숫자가 있으면 숫자가 먼저).

    메뉴 키로 주므로 다른 메뉴에 뱃지를 더할 때 서버(home.menu_counts)만 고치면 된다. 앱은 화면을 옮기거나 앞으로 올 때 다시 부른다.
    """
    ctx = UiContext(user=user, session=session, route="home", params={}, app=request.app)
    granted = granted_keys(user)
    out = {"badges": home_screen.menu_counts(ctx, granted)}
    # quiet: 데스크톱 사이드바(와 '전체' 줄)에만 붙이고 폰 하단 막대 '전체' 합에는 더하지 않는 수 — 브리핑 새 소식(LEADER-1000).
    # 0뿐이면 칸을 뺀다. 옛 앱은 모르는 칸을 무시한다.
    if quiet := home_screen.quiet_counts(ctx, granted):
        out["quiet"] = quiet
    # new: 숫자 대신 "N" 표시를 켤 메뉴 키(브리핑 새 기사, LEADER-1033 · 결정 UP-299 A). 비면 칸을 뺀다. 옛 앱은 무시한다.
    if new := home_screen.new_marks(ctx, granted):
        out["new"] = new
    return out


@router.post("/action")
async def run_action(body: ActionRequest, user: CurrentUser, session: SessionDep, request: Request, version: UiVersion = 1) -> dict:
    """웹소켓 알림을 보내야 해서 async다. 핸들러는 외부 명령(tf)을 부르기도 하므로 스레드에서 돌린다."""
    _resolve(body, request)
    request.state.usage = ("action", body.route, body.action)
    ctx =_context(body, user, session, request, version)
    fn = ACTIONS.get((body.route, body.action))
    if fn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "없는 동작입니다")
    ctx.form = body.form
    ctx.args = body.args
    await run_in_threadpool(_admit, ctx, body.action)  # 가족 들이기는 args의 s까지 본다(엔진을 부를 수 있어 스레드에서)
    try:
        result = await run_in_threadpool(fn, ctx)
    except UiError as e:
        session.rollback()
        log.info("ui 동작 거절 route=%s action=%s: %s", body.route, body.action, e)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None

    # None이면 같은 화면을 다시 그리고(폼 초기화), 화면 dict면 그걸로 바꾸고, 리스트면 명령 그대로.
    if result is None:
        effects = [render(await run_in_threadpool(_render, ctx))]
    elif isinstance(result, dict):
        effects = [render(_finish(ctx, result))]
    else:
        effects = figure.place(result)  # 시트·render 안 차트·그림

    # 액션은 스레드에서 돌아 웹소켓으로 바로 못 보낸다. 미뤄 둔 일(ctx.after)을 여기서 한다.
    for job in ctx.after:
        await job()
    if await nova_guest.announce(request.app, ctx):  # 가족 대화 요청: 그 사람 기기에만(집주인 기기로 가지 않게, LEADER-1177)
        pass
    elif ctx.invalidated:
        await audience.announce(request.app, ctx.invalidated, ctx.feature)  # 그 주제의 권한이 있는 사람에게만(issue #831)
        cc.touch(request.app, ctx.invalidated)  # 그리핀 목록이 바뀌었으면 새 앱 저장소에 cc 이벤트로(DV-922 2단계)
    if _scoped(ctx):
        effects = chat_routes.retarget(effects, version)
    return {"effects": _mark_renders(downgrade_effects(effects, version), version)}
