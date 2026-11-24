"""미디어 스튜디오 파일 받기 — GET /api/studio/file?u&s&i&v&exp&sig (설계 AR-19 3.4)

앱의 이미지 노드는 로그인 헤더를 못 실어서, 화면이 그 사람 앞으로 서명한 짧은 링크(tools.file_link)를 준다.
URL에는 경로가 없다(세트 번호·장 id만). 받을 때 서명·만료와 함께 계정·메뉴 권한·소유·공유·숨김을 다시 확인하고,
경로는 도구 CLI `file`로 받아 그 도구의 data_roots 안인지 본다. 영상(2단계, AR-20)도 같은 길이다.
"""

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from .. import tools
from ..deps import SessionDep
from ..models import StudioSet, User, UserStatus

router = APIRouter(prefix="/api/studio", tags=["studio"])
MEDIA_TYPES = {".png": "image/png", ".mp4": "video/mp4"}  # 그 밖(썸네일·미리보기 .jpg)은 image/jpeg


@router.get("/file")
async def file(u: int, s: int, i: str, v: str, exp: int, sig: str, request: Request, session: SessionDep) -> FileResponse:
    settings = request.app.state.settings
    row = session.get(StudioSet, s)
    if row is None or not tools.check_link(settings.jwt_secret, u, s, i, v, exp, sig, row.track):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "링크가 만료되었거나 올바르지 않습니다")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "사용할 수 없는 계정입니다")
    if not tools.has_menu(user, row.track) or not tools.can_view_set(user, row) or row.status == "deleted":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "볼 수 없는 기록이에요")
    cli: tools.ToolCli = request.app.state.studio
    tool = await run_in_threadpool(cli.tool, row.tool)
    if tool is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "도구가 준비 중이에요")
    try:
        detail = await run_in_threadpool(cli.set, tool, row.set_key)
        _check_image(user, detail, i)
        path = await run_in_threadpool(cli.file, tool, row.set_key, i, v)
    except tools.ToolError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, e.message) from None
    private = row.track != "sfw"
    return FileResponse(
        path,
        # 영상 원본(mp4)은 Range로 나눠 받는다 — FileResponse가 Accept-Ranges·206을 이미 한다
        media_type=MEDIA_TYPES.get(path.suffix.lower(), "image/jpeg"),
        content_disposition_type="inline",
        filename=f"{i}{path.suffix.lower()}",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "sandbox",  # 지금은 png·mp4·jpeg뿐이지만 cc·tf 파일 받기와 같은 머리(#823)
            # 비공개 기록은 기기 디스크 캐시에도 남기지 않는다(앱 Coil이 이 머리를 따른다).
            "Cache-Control": "private, no-store" if private else "private, max-age=3600",
        },
    )


def _check_image(user: User, detail: dict, image: str) -> None:
    """지운 장은 없고, 숨긴 장(노출 판별)은 집주인에게만 준다. 시트는 숨긴 장이 섞일 수 있어 숨긴 장이 있으면 집주인만."""
    images = detail.get("images") or []
    if image == "sheet":
        if not user.is_owner and any(im.get("hidden") for im in images):
            raise tools.ToolError("자동으로 숨긴 장이에요", "hidden", 4)
        return
    im = next((im for im in images if im.get("image") == image), None)
    if im is None or im.get("state") != "ok":
        raise tools.ToolError("지워진 장이에요", "file_missing", 4)
    if im.get("hidden") and not user.is_owner:
        raise tools.ToolError("자동으로 숨긴 장이에요", "hidden", 4)
