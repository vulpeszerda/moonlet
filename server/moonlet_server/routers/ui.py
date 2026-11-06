"""서버 정의 화면(SDUI) API.

  POST /api/ui/screen  {"route","params"}                         → 화면
  POST /api/ui/action  {"route","params","action","args","form"}  → {"effects":[명령…]}
화면 = {"route","params","title","body":[노드…],"actions":[노드…],"topics":[…]}. 노드·명령 형식은 ui/nodes.py.
앱은 렌더러 버전을 X-Moonlet-UI 헤더로 보낸다(그보다 새 노드·토큰은 ui/compat.py가 낮춘다). 액션이 ctx.invalidate()한 주제는 웹소켓 {"type":"ui","topics"}로 알린다.
"""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..catalog import FEATURES_BY_KEY, OWNER_FEATURES_BY_KEY, TF_FEATURE
from ..deps import CurrentUser, SessionDep
from ..releases import PLATFORMS
from ..usage import parse_client_header
from ..ui import screens  # noqa: F401  (화면·액션 등록)
from ..ui.compat import downgrade, downgrade_effects
from ..ui.nodes import render, screen, text
from ..ui.registry import ACTIONS, SCREENS, UiContext, UiError
from ..ui.screens import home as home_screen
from ..views import granted_keys

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ui", tags=["ui"])

ROUTE_PATTERN = r"^[a-z][a-z0-9._-]*(/[a-z0-9._-]+)*$"
# 역할 권한 메뉴 + 집주인 전용 메뉴 + 사람마다 주는 메뉴(tf). 권한은 granted_keys로 검사한다.
SDUI_FEATURES = {**FEATURES_BY_KEY, **OWNER_FEATURES_BY_KEY, TF_FEATURE.key: TF_FEATURE}


class ScreenRequest(BaseModel):
    route: str = Field(pattern=ROUTE_PATTERN, max_length=128)
    params: dict[str, str] = {}


class ActionRequest(ScreenRequest):
    action: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = {}
    form: dict[str, Any] = {}


UiVersion = Annotated[int, Header(alias="X-Moonlet-UI")]


def _context(body: ScreenRequest, user, session, request: Request, version: int) -> UiContext:
    feature = SDUI_FEATURES.get(body.route.split("/", 1)[0])
    if feature is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "없는 화면입니다")
    if feature.key not in granted_keys(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "권한이 없습니다")
    platform, code, _ = parse_client_header(request.headers.get("X-Moonlet-Client"))
    release = request.headers.get("X-Moonlet-Release")
    return UiContext(
        user=user, session=session, route=body.route, params=dict(body.params), client_version=version, app=request.app,
        device_platform=platform, device_version_code=code, release_platform=release if release in PLATFORMS else None,
    )


def _placeholder(ctx: UiContext) -> dict:
    """화면을 아직 안 만든 메뉴. 메뉴만 추가해도 깨지지 않게 한다."""
    feature = SDUI_FEATURES[ctx.feature]
    return screen(
        feature.title,
        text(f"{ctx.user_label}님({ctx.user.role.name})에게 보이는 {feature.title} 화면입니다.", style="body_medium"),
        text("아직 서버에 화면이 없어요. server/moonlet_server/ui/screens/ 에 추가하세요.", style="body_small", color="on_surface_variant"),
    )


def _finish(ctx: UiContext, out: dict[str, Any]) -> dict[str, Any]:
    return {
        **out,
        "route": ctx.route,
        "params": ctx.params,
        "actions": out.get("actions") or [],
        "topics": out.get("topics") or [ctx.feature],
    }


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


@router.post("/screen")
def get_screen(
    body: ScreenRequest, user: CurrentUser, session: SessionDep, request: Request, background: BackgroundTasks,
    version: UiVersion = 1,
) -> dict:
    # 이용 기록 미들웨어가 이 요청을 `request` 대신 화면 열기로 남긴다(params 값은 남기지 않는다).
    request.state.usage = ("screen", body.route, None)
    out = downgrade(_render(_context(body, user, session, request, version)), version)
    # 이 화면을 가리키는 알림이 떠 있으면 그 사람의 모든 기기에서 지운다(LEADER-512). 응답 뒤에 보낸다.
    notices = getattr(request.app.state, "notices", None)
    if notices is not None and notices.matches(user.id, body.route, body.params):
        background.add_task(notices.seen, user.id, body.route, body.params)
    return out


@router.get("/badges")
def get_badges(user: CurrentUser, session: SessionDep, request: Request) -> dict:
    """폰 하단 막대 숫자 뱃지: {"badges": {메뉴 키: 수}}. 0인 메뉴는 없다.

    메뉴 키로 주므로 다른 메뉴에 뱃지를 더할 때 서버(home.menu_counts)만 고치면 된다. 앱은 화면을 옮기거나 앞으로 올 때 다시 부른다.
    """
    ctx = UiContext(user=user, session=session, route="home", params={}, app=request.app)
    return {"badges": home_screen.menu_counts(ctx, granted_keys(user))}


@router.post("/action")
async def run_action(body: ActionRequest, user: CurrentUser, session: SessionDep, request: Request, version: UiVersion = 1) -> dict:
    """웹소켓 알림을 보내야 해서 async다. 핸들러는 외부 명령(tf)을 부르기도 하므로 스레드에서 돌린다."""
    request.state.usage = ("action", body.route, body.action)
    ctx =_context(body, user, session, request, version)
    fn = ACTIONS.get((body.route, body.action))
    if fn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "없는 동작입니다")
    ctx.form = body.form
    ctx.args = body.args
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
        effects = result

    # 액션은 스레드에서 돌아 웹소켓으로 바로 못 보낸다. 미뤄 둔 일(ctx.after)을 여기서 한다.
    for job in ctx.after:
        await job()
    if ctx.invalidated:
        await request.app.state.hub.broadcast({"type": "ui", "topics": sorted(ctx.invalidated)})
    return {"effects": downgrade_effects(effects, version)}
