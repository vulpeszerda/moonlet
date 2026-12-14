"""요리 냉장고 사진 썸네일 — GET /api/cooking/photo?u&j&exp&sig (LEADER-1343, UX-422 A7).

앱의 이미지 노드는 로그인 머리를 못 실어 화면이 그 사람 앞으로 서명한 짧은 링크(ui/screens/cooking.photo_link)를 준다.
URL에는 경로가 없다(찾기 작업 id만). 받을 때 서명·만료와 함께 계정·'요리' 권한을 다시 본다. 사진은 그 사람이 낸 찾기의 것만.
"""

import re

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse

from .. import cooking
from ..deps import SessionDep
from ..models import User, UserStatus
from ..ui.screens import cooking as screen
from ..views import granted_keys

router = APIRouter(prefix="/api/cooking", tags=["cooking"])
JOB = re.compile(r"^[0-9a-f]{16}$")


@router.get("/photo")
async def photo(u: int, j: str, exp: int, sig: str, request: Request, session: SessionDep) -> FileResponse:
    settings = request.app.state.settings
    if not JOB.match(j) or not screen.check_link(settings.jwt_secret, u, j, exp, sig):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "링크가 만료되었거나 올바르지 않습니다")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED or "cooking" not in granted_keys(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "사용할 수 없는 계정입니다")
    job = screen._FRIDGE.get(j)
    path = cooking.root(settings) / "fridge" / j / "thumb"
    if job is None or job.get("user") != u or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "사진이 없어요")
    kind = cooking._media_type(path.read_bytes()[:16]) or "image/jpeg"
    return FileResponse(path, media_type=kind, content_disposition_type="inline", filename="fridge",
                        headers={"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                                 "Content-Security-Policy": "sandbox", "Cache-Control": "private, no-store"})
