"""그리핀 세션 파일 받기 — GET /api/cc/file?u&s&p&exp&sig (설계 AR-30 14절 P3)

앱은 open_url로 브라우저를 열어 받으므로 로그인 헤더가 없다. 세션 화면이 집주인 앞으로 서명한 10분짜리 링크(cc.file_link)를 준다.
받을 때 서명·만료와 함께 집주인 계정인지 다시 보고, 파일은 엔진(`GET /v1/sessions/{id}/file`)에서 그대로 흘려 보낸다.
어느 경로까지 줄지(세션 레포·worktree·올린 파일 폴더 안, 50MB까지)는 엔진이 판단한다.
"""

import mimetypes
from pathlib import PurePath
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from .. import cc
from ..deps import SessionDep
from ..models import User, UserStatus

router = APIRouter(prefix="/api/cc", tags=["cc"])
# 브라우저가 열어 보여 줄 수 있는 것만 inline — 그 밖은 내려받기
INLINE = ("image/", "text/", "application/pdf", "application/json")


@router.get("/file")
async def file(u: int, s: int, p: str, exp: int, sig: str, request: Request, session: SessionDep) -> StreamingResponse:
    settings = request.app.state.settings
    if not cc.check_link(settings.jwt_secret, u, s, p, exp, sig):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "링크가 만료되었거나 올바르지 않습니다")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED or not user.is_owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "집주인만 받을 수 있어요")
    token = cc.engine_token(settings.cc_token_file)
    if token is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "세션 엔진이 꺼져 있어요")
    client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0))
    req = client.build_request("GET", f"{settings.cc_engine_url.rstrip('/')}/v1/sessions/{s}/file", params={"path": p},
                               headers={"Authorization": f"Bearer {token}"})
    try:
        r = await client.send(req, stream=True)
    except httpx.HTTPError:
        await client.aclose()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "세션 엔진이 꺼져 있어요") from None
    if r.status_code >= 400:
        await r.aread()
        await client.aclose()
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = None
        raise HTTPException(r.status_code, detail or "파일을 받지 못했어요")

    async def close() -> None:
        await r.aclose()
        await client.aclose()

    name = PurePath(p).name or "file"
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if mime.startswith("text/") or mime == "application/json":
        mime += "; charset=utf-8"
    disposition = "inline" if mime.startswith(INLINE) else "attachment"
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "private, no-store",
    }
    if length := r.headers.get("content-length"):
        headers["Content-Length"] = length
    return StreamingResponse(r.aiter_raw(), media_type=mime, headers=headers, background=BackgroundTask(close))
