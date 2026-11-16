"""기기에 떠 있는 범용 알림(type=notice)을 해결되면 지운다(LEADER-512).

알림을 보내면 tag·받은 사람·누르면 열 화면을 기억한다. 그 사람이 아무 기기에서나 그 화면을 열거나(`seen`),
알림이 가리키는 tf 티켓이 답해져 inbox에서 빠지면(`resolve_tickets`) 그 사람의 안드로이드 기기 모두에
조용한 푸시 `notice_clear`를 보내 알림을 지우게 한다. 메모리에만 두므로 서버 재시작 전 알림은 지우지 못한다.
`id`가 없어 옛 앱은 무시한다(알림이 지금처럼 남을 뿐).
"""

import json
import logging

from sqlalchemy import select

from .models import Device
from .push import PushLane

log = logging.getLogger(__name__)


def clear_payload(tag: str) -> dict[str, str]:
    return {"type": "notice_clear", "tag": tag}


def _params(raw) -> dict[str, str]:
    """푸시의 params(JSON 문자열)와 화면 요청의 params(dict)를 같은 꼴로 맞춘다."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            return {}
    return {str(k): str(v) for k, v in (raw or {}).items()} if isinstance(raw, dict) else {}


class NoticeBoard:
    def __init__(self, db, push):
        # 알림 푸시 줄(#587): 지우기를 기다리지 않고, 앞서 줄 선 알림 만들기 뒤에 보낸다(main이 watcher와 같은 줄을 준다).
        self.db, self.push = db, PushLane.wrap(push)
        self.shown: dict[str, tuple[set[int], str, dict[str, str]]] = {}  # tag → (받은 사람, 화면 경로, params)
        self.tickets: dict[str, set[str]] = {}  # tf 티켓 → 그 소식을 실은 알림 tag

    def record(self, payload: dict[str, str], user_ids) -> None:
        """보낸 notice를 기억한다. 같은 tag면 받은 사람을 합친다."""
        users = set(user_ids)
        prev = self.shown.get(payload["tag"])
        if prev is not None:
            users |= prev[0]
        self.shown[payload["tag"]] = (users, payload.get("route", ""), _params(payload.get("params")))

    def link_tickets(self, tickets, tag: str) -> None:
        """tf 티켓 소식을 그 알림(tag)이 실었다 — 티켓이 답해지면 알림도 지운다."""
        for ticket in tickets:
            self.tickets.setdefault(ticket, set()).add(tag)

    def matches(self, user_id: int, route: str, params: dict) -> list[str]:
        """그 사람이 연 화면(route·params)을 가리키는 알림 tag. 화면 쪽에 더 붙은 params(예: pages)는 본다."""
        p = _params(params)
        return [tag for tag, (users, r, rp) in self.shown.items()
                if user_id in users and r == route and all(p.get(k) == v for k, v in rp.items())]

    async def seen(self, user_id: int, route: str, params: dict) -> None:
        """그 사람이 화면을 열었다 — 그 화면을 가리키는 알림을 그 사람의 모든 기기에서 지운다."""
        for tag in self.matches(user_id, route, params):
            await self.clear(tag)

    async def resolve_tickets(self, tickets) -> None:
        for tag in sorted({t for ticket in tickets for t in self.tickets.pop(ticket, set())}):
            await self.clear(tag)

    async def clear(self, tag: str) -> None:
        entry = self.shown.pop(tag, None)
        if entry is None:
            return
        for tags in self.tickets.values():
            tags.discard(tag)
        with self.db.open() as session:
            tokens = list(session.scalars(select(Device.push_token).where(
                Device.user_id.in_(entry[0]), Device.platform == "android", Device.push_token.is_not(None))))
        for token in tokens:
            self.push.submit(token, clear_payload(tag), label=f"알림 지우기 {tag}")
