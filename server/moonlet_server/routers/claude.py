import asyncio
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from .. import claude_quota, claude_token
from ..claude_login import LOGIN, ClaudeLoginError, ClaudeLoginManager, ClaudeStatus, PendingLogin
from ..deps import OwnerUser

router = APIRouter(prefix="/api/claude", tags=["claude"])


def _manager(request: Request) -> ClaudeLoginManager:
    return request.app.state.claude_login


Manager = Annotated[ClaudeLoginManager, Depends(_manager)]


class PendingOut(BaseModel):
    url: str
    started_at: datetime
    expires_at: datetime


class QuotaLineOut(BaseModel):
    window: str  # five_hour · seven_day
    label: str  # 그대로 보여 줄 글(예: "5시간 세션 62% 사용 · 15:20에 초기화")
    tone: str  # status 톤: live(여유)·human(주의)·blocked(한도)·idle(초기화됨)
    remaining: int | None  # 남은 %(앱 모델이 받는 이름이라 그대로 둔다 — 화면 글은 label의 쓴 %)
    resets_at: datetime | None


class QuotaOut(BaseModel):
    lines: list[QuotaLineOut]
    at: datetime | None  # tf가 값을 받은 시각


class AutoTokenOut(BaseModel):
    present: bool  # 토큰 파일이 있고 비지 않음
    written_at: datetime | None  # 파일을 마지막으로 쓴 시각 — 1년 만료의 기준


class StatusOut(BaseModel):
    logged_in: bool
    email: str | None
    auth_method: str | None
    subscription: str | None
    error: str | None
    pending: PendingOut | None
    # 사용량 — tf 홈과 같은 계산(claude_quota). tf가 값을 안 주면 없음
    quota: QuotaOut | None = None
    # 자동 실행(브리핑·주식 위임·그리핀) 쪽 1년 토큰(UP-379 가, claude_token.py). 위 logged_in은 터미널 쪽 로그인만 보인다
    auto_token: AutoTokenOut | None = None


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
        # 앱 로그인 화면은 로그인만 본다 — setup-token(AI 사용량 카드, UX-387)이 기다리는 중이면 "없음"
        pending=_pending_out(manager.pending_of(LOGIN)),
    )


def _quota_out(q: dict | None) -> QuotaOut | None:
    if not q:
        return None
    ts = lambda v: datetime.fromtimestamp(v, UTC) if v else None  # noqa: E731
    return QuotaOut(
        lines=[QuotaLineOut(window=l["window"], label=l["label"], tone=l["tone"], remaining=l["remaining"],
                            resets_at=ts(l["resets_at"])) for l in q["lines"]],
        at=ts(q["at"]),
    )


@router.get("/status")
async def claude_status(request: Request, _: OwnerUser, manager: Manager) -> StatusOut:
    state = request.app.state
    quota = await asyncio.to_thread(claude_quota.read_quota, state.settings, state.tf)
    token = claude_token.status(state.settings.claude_token_file)
    auto = AutoTokenOut(present=token["present"],
                        written_at=datetime.fromtimestamp(token["written_at"], UTC) if token["written_at"] else None)
    return _status_out(await manager.status(), manager).model_copy(update={"quota": _quota_out(quota), "auto_token": auto})


@router.post("/login")
async def start_login(_: OwnerUser, manager: Manager) -> PendingOut:
    """맥에서 `claude auth login`을 새로 띄우고 휴대폰에서 열 승인 URL을 돌려준다."""
    try:
        return _pending_out(await manager.start())
    except ClaudeLoginError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e))


@router.post("/login/code")
async def submit_code(body: CodeRequest, _: OwnerUser, manager: Manager) -> LoginResultOut:
    """승인 후 화면에 나온 코드를 대기 중인 로그인에 넣는다. 실패하면 로그인은 끝나므로 다시 시작해야 한다."""
    try:
        result = await manager.submit(body.code)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    except ClaudeLoginError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    return LoginResultOut(ok=result.ok, message=result.message, status=_status_out(result.status, manager))


@router.delete("/login", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_login(_: OwnerUser, manager: Manager) -> Response:
    await manager.cancel(LOGIN)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
