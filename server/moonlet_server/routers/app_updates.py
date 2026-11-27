from datetime import datetime, timedelta, timezone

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
KST = timezone(timedelta(hours=9))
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


class ReleaseNoteOut(BaseModel):
    version_code: int
    version_name: str
    date: str  # 게시 날짜(한국 시각) "11월 27일"
    notes: str


class ReleaseNotesOut(BaseModel):
    # after 버전의 이름(기록에 없으면 None) — 앱 팝업 부제 "0.1.118 → 0.1.122"의 왼쪽
    from_version_name: str | None
    items: list[ReleaseNoteOut]


def _day(at: str) -> str:
    t = datetime.fromisoformat(at).astimezone(KST)
    return f"{t.month}월 {t.day}일"


@router.get("/{platform}/notes")
def release_notes(platform: str, after: int, upto: int, request: Request, _: CurrentUser) -> ReleaseNotesOut:
    """업데이트 뒤 첫 실행 팝업(집주인 지시 LEADER-1159): after < version_code <= upto인 게시 기록의 변경 내용, 최신순.
    빈 노트는 뺀다. 업데이트 기록 화면(home/releases)과 같은 history.jsonl을 읽는다."""
    try:
        history = _store(request).history(platform)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    by_code = {r.version_code: r for r in history}
    items = [
        ReleaseNoteOut(version_code=r.version_code, version_name=r.version_name, notes=r.notes.strip(), date=_day(r.published_at))
        for r in sorted(by_code.values(), key=lambda r: r.version_code, reverse=True)
        if after < r.version_code <= upto and r.notes.strip()
    ]
    return ReleaseNotesOut(from_version_name=by_code[after].version_name if after in by_code else None, items=items)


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
