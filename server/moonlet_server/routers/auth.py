from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from ..deps import SessionDep, SettingsDep, get_google_verifier
from ..models import User, UserStatus, utcnow
from ..schemas import DevLoginRequest, GoogleLoginRequest, LoginResponse
from ..security import GoogleIdentity, GoogleVerifier, InvalidToken, issue_session_token
from ..views import me_out
from .me import UiVersion

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _login(session, settings, identity: GoogleIdentity, version: int = 0) -> LoginResponse:
    user = session.scalar(select(User).where(User.email == identity.email))
    # 초대 목록에 없는 계정은 로그인할 수 없다.
    if user is None or user.status == UserStatus.DISABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "초대되지 않은 계정입니다")
    user.display_name = identity.name or user.display_name
    user.picture_url = identity.picture or user.picture_url
    user.status = UserStatus.ACTIVE
    user.last_login_at = utcnow()
    session.commit()
    token = issue_session_token(user.id, settings.jwt_secret, settings.jwt_ttl_days)
    return LoginResponse(access_token=token, me=me_out(user, version))


@router.post("/google")
def login_with_google(
    body: GoogleLoginRequest,
    session: SessionDep,
    settings: SettingsDep,
    verifier: Annotated[GoogleVerifier, Depends(get_google_verifier)],
    version: UiVersion = 0,
) -> LoginResponse:
    try:
        identity = verifier.verify(body.id_token)
    except InvalidToken as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Google 토큰 검증 실패: {e}")
    return _login(session, settings, identity, version)


@router.post("/dev")
def login_dev(body: DevLoginRequest, session: SessionDep, settings: SettingsDep, version: UiVersion = 0) -> LoginResponse:
    """OAuth 클라이언트 없이 개발할 때 쓰는 이메일 로그인. MOONLET_DEV_AUTH=true일 때만 열린다."""
    if not settings.dev_auth:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    identity = GoogleIdentity(email=body.email.strip().lower(), name=None, picture=None)
    return _login(session, settings, identity, version)
