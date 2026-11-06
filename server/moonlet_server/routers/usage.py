"""앱이 보내는 이용 기록(설계 AR-17).

  POST /api/usage/events  {"events":[{"name","at","target","detail","status","ms"}…]}  → 204
  X-Moonlet-Client: <platform>/<versionCode>/<deviceId>
앱 이벤트 4개만 받고, 모르는 이름·형식이 틀린 이벤트는 조용히 버린다(앱이 새 이벤트를 먼저 보내도 깨지지 않게).
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, Response, status
from pydantic import BaseModel, Field

from ..deps import CurrentUser
from ..usage import SAFE_TEXT, UsageRecorder, naive_utc, parse_client_header

router = APIRouter(prefix="/api/usage", tags=["usage"])

# net_route: 주소 고르기 측정(AR-36 9절) — target = lan·public, detail = probe·update, status 200·0, ms 왕복 시간.
APP_EVENTS = {"app_start", "screen_time", "client_error", "net_route"}
MAX_EVENTS = 100
# 앱이 준 시각이 이보다 오래됐거나 미래면 받은 시각으로 바꾼다(기기 시계가 틀린 경우).
MAX_AGE = timedelta(days=7)
MAX_SKEW = timedelta(minutes=5)
MAX_INT = 2**31 - 1


class EventsRequest(BaseModel):
    events: list[dict[str, Any]] = Field(max_length=MAX_EVENTS)


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not SAFE_TEXT.match(value):
        raise ValueError
    return value


def _int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_INT:
        raise ValueError
    return value


def _at(value: Any, now: datetime) -> datetime:
    try:
        at = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        at = None
    if at is None or at.tzinfo is None:
        return naive_utc(now)
    return naive_utc(at) if now - MAX_AGE <= at <= now + MAX_SKEW else naive_utc(now)


@router.post("/events", status_code=status.HTTP_204_NO_CONTENT)
def post_events(
    body: EventsRequest,
    user: CurrentUser,
    request: Request,
    client: Annotated[str | None, Header(alias="X-Moonlet-Client")] = None,
) -> Response:
    recorder: UsageRecorder = request.app.state.usage
    platform, version, device = parse_client_header(client)
    if not recorder.allow(device or f"user:{user.id}", len(body.events)):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    now = datetime.now(UTC)
    for event in body.events:
        if event.get("name") not in APP_EVENTS:
            continue
        try:
            row = dict(target=_text(event.get("target")), detail=_text(event.get("detail")),
                       status=_int(event.get("status")), ms=_int(event.get("ms")))
        except ValueError:
            continue
        recorder.add(
            at=_at(event.get("at"), now), source="app", name=event["name"], user_id=user.id,
            device_id=device, platform=platform, app_version=version, **row,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
