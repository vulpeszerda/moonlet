import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select

from ..deps import SessionDep, SettingsDep, get_google_verifier
from ..models import User, UserStatus, utcnow
from ..schemas import DevLoginRequest, GoogleLoginRequest, LoginResponse
from ..security import GoogleIdentity, GoogleVerifier, InvalidToken, issue_session_token
from ..views import me_out
from .me import UiVersion

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger(__name__)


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


def client_ip(request: Request) -> str:
    """요청을 보낸 기기 주소. 공개 경로는 Cloudflare가 Cf-Connecting-Ip를, LAN 경로는 Caddy가 X-Forwarded-For를 단다.

    LAN 기기가 꾸민 Cf-Connecting-Ip는 Caddy가 지우고(ops/caddy/Caddyfile), X-Forwarded-For 끝 값은 Caddy가 본 주소다.
    """
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[-1].strip()
    return request.client.host if request.client else "?"


def limit_login(request: Request) -> None:
    """로그인 시도는 IP별로 1분 30번까지(issue #830)."""
    if not request.app.state.login_limiter.allow(client_ip(request)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "로그인 시도가 너무 많아요. 잠시 뒤 다시 해 주세요")


@router.post("/google", dependencies=[Depends(limit_login)])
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
        # 라이브러리 예외 문구는 로그에만 — 응답은 고정 문구(issue #830)
        if "too early" in str(e):
            # 발급 시각이 서버 시계보다 앞 — 서버 시계가 늦다(LEADER-1166)
            log.warning("Google 토큰 검증 실패(서버 시계 확인): %s", e)
        else:
            log.info("Google 토큰 검증 실패: %s", e)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google 토큰 검증 실패")
    return _login(session, settings, identity, version)


@router.post("/dev", dependencies=[Depends(limit_login)])
def login_dev(body: DevLoginRequest, session: SessionDep, settings: SettingsDep, version: UiVersion = 0) -> LoginResponse:
    """OAuth 클라이언트 없이 개발할 때 쓰는 이메일 로그인. MOONLET_DEV_AUTH=true일 때만 열린다."""
    if not settings.dev_auth:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    identity = GoogleIdentity(email=body.email.strip().lower(), name=None, picture=None)
    return _login(session, settings, identity, version)
