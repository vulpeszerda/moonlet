from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select

from ..catalog import CAPTAIN
from ..deps import CurrentUser, MessengerDep, SessionDep
from ..models import User, UserStatus
from ..releases import DEVICE_PLATFORMS, PLATFORMS, Release, ReleaseStore

router = APIRouter(prefix="/api/app", tags=["app-updates"])
# 첫 설치용 공개 다운로드. 앱이 없으니 로그인 토큰을 실을 수 없다(받아도 초대된 계정만 로그인된다).
public_router = APIRouter(tags=["app-updates"])
PUBLIC_DOWNLOAD_PLATFORMS = {"desktop", "windows"}
APP_NAMES = {"android": "Moonlet", "desktop": "Moonlet 데스크톱", "windows": "Moonlet 데스크톱"}


class ReleaseOut(BaseModel):
    version_code: int
    version_name: str
    sha256: str
    size: int
    notes: str
    mandatory: bool
    published_at: str
    download_path: str
    # 데스크톱만: 오프라인 키로 만든 서명(issue #826). 앱이 자기 공개 키로 확인한다 — 서버는 만들 수도 고칠 수도 없다.
    signature: str = ""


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
        signature=release.signature,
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
    """인앱 업데이트용. 로그인한 구성원만 받을 수 있다."""
    try:
        path = _store(request).artifact(platform, version_code)
    except ValueError:
        path = None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    media_type, suffix = PLATFORMS[platform][1], PLATFORMS[platform][0]
    return FileResponse(path, media_type=media_type, filename=f"moonlet-{version_code}{suffix}")


@public_router.get("/download/{platform}")
def download_latest_public(platform: str, request: Request) -> FileResponse:
    """첫 설치용 최신본(데스크톱만). 예: https://moonlet.stella-forge.com/download/windows (macOS는 /download/desktop)"""
    if platform not in PUBLIC_DOWNLOAD_PLATFORMS:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    release = _latest_or_404(request, platform)
    path = _store(request).artifact(platform, release.version_code)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return FileResponse(path, media_type=release.media_type, filename=f"Moonlet-{release.version_name}{PLATFORMS[platform][0]}")


@router.post("/{platform}/announce", status_code=status.HTTP_202_ACCEPTED)
async def announce_release(
    platform: str, request: Request, user: CurrentUser, session: SessionDep, messenger: MessengerDep
) -> ReleaseOut:
    """최신 릴리스를 구성원의 그 플랫폼 기기에 알린다(배포 스크립트가 게시 직후 호출). Captain만 가능."""
    if user.role_key != CAPTAIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Captain만 업데이트를 알릴 수 있습니다")
    release = _latest_or_404(request, platform)
    recipients = session.scalars(select(User.id).where(User.status == UserStatus.ACTIVE))
    for user_id in recipients:
        messenger.send(
            user_id,
            title=f"{APP_NAMES.get(platform, 'Moonlet')} 업데이트",
            body=f"{release.version_name} 버전이 나왔어요. {release.notes}".strip(),
            kind="app_update",
            platforms={DEVICE_PLATFORMS[platform]},
        )
    return _out(release)
