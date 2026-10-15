from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select

from ..catalog import CAPTAIN
from ..deps import CurrentUser, MessengerDep, SessionDep
from ..models import User, UserStatus
from ..releases import Release, ReleaseStore

router = APIRouter(prefix="/api/app", tags=["app-updates"])


class ReleaseOut(BaseModel):
    version_code: int
    version_name: str
    sha256: str
    size: int
    notes: str
    mandatory: bool
    published_at: str
    download_path: str


def _store(request: Request) -> ReleaseStore:
    return ReleaseStore(request.app.state.settings.releases_dir)


def _out(release: Release) -> ReleaseOut:
    return ReleaseOut(
        version_code=release.version_code,
        version_name=release.version_name,
        sha256=release.sha256,
        size=release.size,
        notes=release.notes,
        mandatory=release.mandatory,
        published_at=release.published_at,
        download_path=f"/api/app/{release.platform}/download/{release.version_code}",
    )


def _latest_or_404(request: Request, platform: str) -> Release:
    try:
        release = _store(request).latest(platform)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if release is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "게시된 릴리스가 없습니다")
    return release


@router.get("/{platform}/latest")
def latest_release(platform: str, request: Request, _: CurrentUser) -> ReleaseOut:
    return _out(_latest_or_404(request, platform))


@router.get("/{platform}/download/{version_code}")
def download_release(platform: str, version_code: int, request: Request, _: CurrentUser) -> FileResponse:
    """로그인한 구성원만 받을 수 있다(공개 링크 없음)."""
    try:
        path = _store(request).artifact(platform, version_code)
    except ValueError:
        path = None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return FileResponse(
        path,
        media_type="application/vnd.android.package-archive",
        filename=f"moonlet-{version_code}.apk",
    )


@router.post("/{platform}/announce", status_code=status.HTTP_202_ACCEPTED)
async def announce_release(
    platform: str, request: Request, user: CurrentUser, session: SessionDep, messenger: MessengerDep
) -> ReleaseOut:
    """최신 릴리스를 모든 구성원 기기에 알린다(배포 스크립트가 게시 직후 호출). Captain만 가능."""
    if user.role_key != CAPTAIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Captain만 업데이트를 알릴 수 있습니다")
    release = _latest_or_404(request, platform)
    recipients = session.scalars(select(User.id).where(User.status == UserStatus.ACTIVE))
    for user_id in recipients:
        messenger.send(
            user_id,
            title="Moonlet 업데이트",
            body=f"{release.version_name} 버전이 나왔어요. {release.notes}".strip(),
            kind="app_update",
        )
    return _out(release)
