"""tf 첨부 받기 — GET /api/tf/attachment?u&node&ref&exp&sig

앱의 이미지 노드·브라우저 열기는 로그인 헤더를 못 실어서, 티켓 화면이 그 사람 앞으로 서명한 링크(tf.attachment_link)를 준다.
받을 때 서명·만료와 함께 그 사람이 지금도 그 노드를 볼 수 있는지 다시 확인한다.
"""

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from .. import tf
from ..deps import SessionDep
from ..models import User, UserStatus

router = APIRouter(prefix="/api/tf", tags=["tf"])


@router.get("/attachment")
async def attachment(u: int, node: str, ref: str, exp: int, sig: str, request: Request, session: SessionDep) -> FileResponse:
    settings = request.app.state.settings
    if not tf.check_link(settings.jwt_secret, u, node, ref, exp, sig):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "링크가 만료되었거나 올바르지 않습니다")
    user = session.get(User, u)
    if user is None or user.status == UserStatus.DISABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "사용할 수 없는 계정입니다")
    granted = tf.granted_instances(session, user)
    target = next((n for n in tf.load_nodes(settings) if n.id == node and (granted is None or n.instance in granted)), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "볼 수 없는 tf예요")
    try:
        info = await run_in_threadpool(request.app.state.tf.attachment, target, ref)
    except tf.TfError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    mime = info.get("mime") or "application/octet-stream"
    return FileResponse(
        info["path"],
        media_type=mime,
        filename=info.get("name") or ref[7:19],
        content_disposition_type="inline",
        # 첨부(HTML·SVG 등)는 모듈이 만든 것이라 Moonlet 주소에서 스크립트가 돌지 않게 격리한다.
        headers={"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
    )
