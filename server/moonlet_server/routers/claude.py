from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from ..claude_login import PERMISSION, ClaudeLoginError, ClaudeLoginManager, ClaudeStatus, PendingLogin
from ..deps import require_permission
from ..models import User

router = APIRouter(prefix="/api/claude", tags=["claude"])

ClaudeUser = Annotated[User, Depends(require_permission(PERMISSION))]


def _manager(request: Request) -> ClaudeLoginManager:
    return request.app.state.claude_login


Manager = Annotated[ClaudeLoginManager, Depends(_manager)]


class PendingOut(BaseModel):
    url: str
    started_at: datetime
    expires_at: datetime


class StatusOut(BaseModel):
    logged_in: bool
    email: str | None
    auth_method: str | None
    subscription: str | None
    error: str | None
    pending: PendingOut | None


class CodeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=1024)


class LoginResultOut(BaseModel):
    ok: bool
    message: str
    status: StatusOut


def _pending_out(p: PendingLogin | None) -> PendingOut | None:
    if p is None:
        return None
    return PendingOut(
        url=p.url,
        started_at=datetime.fromtimestamp(p.started_at, UTC),
        expires_at=datetime.fromtimestamp(p.expires_at, UTC),
    )


def _status_out(s: ClaudeStatus, manager: ClaudeLoginManager) -> StatusOut:
    return StatusOut(
        logged_in=s.logged_in,
        email=s.email,
        auth_method=s.auth_method,
        subscription=s.subscription,
        error=s.error,
        pending=_pending_out(manager.pending),
    )


@router.get("/status")
async def claude_status(_: ClaudeUser, manager: Manager) -> StatusOut:
    return _status_out(await manager.status(), manager)


@router.post("/login")
async def start_login(_: ClaudeUser, manager: Manager) -> PendingOut:
    """맥에서 `claude auth login`을 새로 띄우고 휴대폰에서 열 승인 URL을 돌려준다."""
    try:
        return _pending_out(await manager.start())
    except ClaudeLoginError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e))


@router.post("/login/code")
async def submit_code(body: CodeRequest, _: ClaudeUser, manager: Manager) -> LoginResultOut:
    """승인 후 화면에 나온 코드를 대기 중인 로그인에 넣는다. 실패하면 로그인은 끝나므로 다시 시작해야 한다."""
    try:
        result = await manager.submit(body.code)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    except ClaudeLoginError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    return LoginResultOut(ok=result.ok, message=result.message, status=_status_out(result.status, manager))


@router.delete("/login", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_login(_: ClaudeUser, manager: Manager) -> Response:
    await manager.cancel()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
