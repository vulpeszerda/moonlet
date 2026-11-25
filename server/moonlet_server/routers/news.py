"""브리핑 해외 기사 번역 읽기 화면(집주인 지시 LEADER-1033, 결정 UP-300 가) — 폰 웹뷰와 데스크톱·웹 브라우저가 같은 주소로 연다.

웹뷰·브라우저는 앱 로그인 머리글을 못 보내므로 주소의 서명(t)으로 로그인을 확인한다: 앱이 받은 기사 값(article_data)에만 실리고,
그 사람·그 기사 전용, 7일. 쓸 수 없는 계정·브리핑 권한이 없는 사람이면 막는다.
"""

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from ..deps import SessionDep, SettingsDep
from ..models import User, UserStatus
from ..news import translate
from ..views import granted_keys

router = APIRouter(prefix="/api/news", tags=["news"])


@router.get("/article/{article_id}/ko", response_class=HTMLResponse)
def translated(article_id: int, request: Request, session: SessionDep, settings: SettingsDep, t: str = "",
               theme: str | None = None) -> HTMLResponse:
    user_id = translate.read_link(settings.jwt_secret, t, article_id) if t else None
    user = session.get(User, user_id) if user_id is not None else None
    if user is None or user.status == UserStatus.DISABLED or "news" not in granted_keys(user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "링크가 만료됐어요. 앱에서 기사를 다시 열어 주세요")
    body = translate.translation(request.app.state.db, article_id)
    if body is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "번역본이 없어요")
    # Moonlet 웹만 기사 칸에 끼운다(LEADER-1101) — 다른 경로는 X-Frame-Options DENY 그대로(harden.py)
    frames = " ".join(settings.cors_origin_list) or "'none'"
    return HTMLResponse(translate.page(body, theme if theme in ("light", "dark") else None),
                        headers={"Cache-Control": "private, max-age=3600", "Content-Security-Policy": f"frame-ancestors {frames}"})
