"""세션 토큰을 서버에서 끊는다(issue #822).

토큰은 상태 없는 JWT라 서버가 기억하는 것이 없으면 만료(30일)까지 통한다. 두 가지로 끊는다.
- 기기 하나 로그아웃: 그 토큰을 (사람, iat)로 revoked_sessions에 남긴다. 앱은 로그아웃 때 이미 `DELETE /api/devices/{id}`를 부른다.
- 모든 기기 로그아웃: session_cuts에 끊은 시각을 둔다. 그보다 먼저 나온 토큰은 모두 거절된다(issue의 token_version).
두 표에 행이 없는 사람의 토큰은 지금처럼 통한다 — 배포 직후 기존 로그인은 그대로다.
HTTP(get_current_user)와 웹소켓(인증·ping)이 같은 session_alive로 본다.
"""

import time

from sqlalchemy import delete
from sqlalchemy.orm import Session

from .models import RevokedSession, SessionCut
from .security import SessionClaims


def session_alive(session: Session, claims: SessionClaims) -> bool:
    cut = session.get(SessionCut, claims.user_id)
    if cut is not None and claims.issued_at < cut.not_before:
        return False
    return session.get(RevokedSession, (claims.user_id, int(claims.issued_at))) is None


def end_session(session: Session, claims: SessionClaims) -> None:
    """이 토큰 하나를 끊는다(같은 사람의 다른 기기는 그대로). 커밋은 부르는 쪽이 한다."""
    session.execute(delete(RevokedSession).where(RevokedSession.expires_at < int(time.time())))
    if session.get(RevokedSession, (claims.user_id, int(claims.issued_at))) is None:
        session.add(RevokedSession(user_id=claims.user_id, issued_at=int(claims.issued_at),
                                   expires_at=int(claims.expires_at) + 1))


def end_all_sessions(session: Session, user_id: int) -> None:
    """지금까지 나온 이 사람의 토큰을 모두 끊는다. 이 뒤에 로그인하면 새 토큰은 통한다. 커밋은 부르는 쪽이 한다.

    iat는 초 단위라, 끊은 그 초에 나온 토큰은 통한다(끊은 직후 다시 로그인한 기기가 막히지 않게).
    """
    now = int(time.time())
    cut = session.get(SessionCut, user_id)
    if cut is None:
        session.add(SessionCut(user_id=user_id, not_before=now))
    else:
        cut.not_before = max(cut.not_before, now)
