from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import Settings
from .messaging import Messenger
from .models import User, UserStatus
from .security import GoogleVerifier, InvalidToken, SessionClaims, read_session_claims, token_fits_user
from .sessions import session_alive

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def get_google_verifier(request: Request) -> GoogleVerifier:
    return request.app.state.google_verifier


def get_messenger(request: Request) -> Messenger:
    return request.app.state.messenger


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
MessengerDep = Annotated[Messenger, Depends(get_messenger)]
SessionDep = Annotated[Session, Depends(get_session)]


def get_current_claims(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> SessionClaims:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "로그인이 필요합니다")
    try:
        return read_session_claims(credentials.credentials, settings.jwt_secret)
    except InvalidToken:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "세션이 만료되었거나 올바르지 않습니다")


CurrentClaims = Annotated[SessionClaims, Depends(get_current_claims)]


def get_current_user(session: SessionDep, claims: CurrentClaims) -> User:
    user = session.get(User, claims.user_id)
    # 비활성화된 계정은 토큰이 남아 있어도 즉시 차단된다. 지운 계정의 토큰은 같은 id의 새 계정으로 통하지 않는다(issue #817).
    if user is None or user.status == UserStatus.DISABLED or not token_fits_user(claims, user.created_at):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "사용할 수 없는 계정입니다")
    # 로그아웃했거나 '모든 기기 로그아웃'으로 끊긴 토큰(issue #822)
    if not session_alive(session, claims):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "세션이 만료되었거나 올바르지 않습니다")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_owner(user: CurrentUser) -> User:
    if not user.is_owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "집주인만 쓸 수 있습니다")
    return user


OwnerUser = Annotated[User, Depends(require_owner)]


def require_permission(*keys: str) -> Callable[[User], User]:
    """나열한 권한 중 하나라도 있으면 통과한다."""

    def checker(user: CurrentUser) -> User:
        if user.role.permission_keys.isdisjoint(keys):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "권한이 없습니다")
        return user

    return checker
