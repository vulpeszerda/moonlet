"""소설 읽기 화면(앱 화면 novel/read)의 데이터 — 화 목록·본문·읽던 자리·책갈피(집주인 지시 LEADER-1507).

모두 집주인만. 주소에는 작품 해시와 화 번호만 있다 — 제목은 접근 로그·이용 기록에 남지 않는다. 오류 글에도 제목을 넣지 않는다.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from pydantic import BaseModel, Field

from ..deps import OwnerUser, SessionDep, SettingsDep
from ..novel import store
from ..novel.models import NovelReading
from ..ui import audience

router = APIRouter(prefix="/api/novel", tags=["novel"])
TOPIC = "novel"
Number = Annotated[int, Field(ge=0, le=999_999)]
Offset = Annotated[int, Field(ge=0, le=100_000_000)]


class Place(BaseModel):
    """n화의 pos번째 글자. snip은 그 자리부터의 글 조각, len은 그 화의 글자 수(글이 고쳐진 뒤 자리를 다시 찾는 데 쓴다)."""

    n: Number
    pos: Offset
    snip: str = Field("", max_length=80)
    len: Offset


class PlaceIn(Place):
    done: list[Number] = Field(default_factory=list, max_length=10_000)


class MarkIn(Place):
    on: bool


def _work(settings, wid: str) -> store.Work:
    try:
        work = store.find(settings.novel_dir, wid)
    except store.NovelBlocked:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "소설 폴더를 열지 못했어요") from None
    if work is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "이 소설을 찾지 못했어요")
    return work


@router.get("/{wid}")
def detail(wid: str, user: OwnerUser, session: SessionDep, settings: SettingsDep) -> dict:
    return store.detail(_work(settings, wid), session.get(NovelReading, (user.id, wid)))


@router.get("/{wid}/{n}")
def episode(wid: str, n: int, _: OwnerUser, settings: SettingsDep) -> dict:
    found = _work(settings, wid).episode(n)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "이 화를 찾지 못했어요")
    try:
        return {"n": found.n, "title": found.title, "text": store.read_text(found)}
    except store.NovelBlocked:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "이 화를 열지 못했어요") from None


@router.put("/{wid}/place")
def place(wid: str, body: PlaceIn, user: OwnerUser, session: SessionDep, settings: SettingsDep, request: Request, later: BackgroundTasks) -> dict:
    _work(settings, wid)
    store.save_place(session, user.id, wid, body.n, body.pos, body.snip, body.len, body.done)
    later.add_task(audience.announce, request.app, {TOPIC}, TOPIC)  # 다른 기기·왼쪽 칸 목록의 "23화 41%"
    return {"ok": True}


@router.put("/{wid}/mark")
def mark(wid: str, body: MarkIn, user: OwnerUser, session: SessionDep, settings: SettingsDep) -> dict:
    _work(settings, wid)
    return {"marks": store.save_mark(session, user.id, wid, body.model_dump(include={"n", "pos", "snip", "len"}), body.on)}
