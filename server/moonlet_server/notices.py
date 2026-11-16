"""기기에 뜨는 작업 알림(type=notice·tf_ask)의 상태를 DB에 두고, 해결되면 지운다(LEADER-512, issue #589).

알림을 보내면 (kind, tag) × 받은 사람마다 한 줄(`NoticeState`)을 남긴다. 그 사람이 아무 기기에서나 그 화면을 열거나(`seen` → read),
알림이 가리키는 tf 티켓이 답해져 inbox에서 빠지면(`resolve_tickets`·`settle` → resolved) 그 사람의 안드로이드 기기 모두에
조용한 푸시 `notice_clear`(tf는 `tf_ask_clear`)를 보내 알림을 지우게 한다. DB에 두므로 서버를 다시 켜도 지울 수 있다.

순서: 바뀔 때마다 revision(밀리초 시각 이상, 늘 커짐)이 오르고, 만들기·지우기 푸시와 `GET /api/notices`가 같은 `rev`·`expires`를 싣는다.
앱은 tag마다 가장 큰 rev만 따르므로 중복·역순으로 와도, 지운 뒤 늦게 온 만들기 푸시가 와도 같은 최종 상태가 된다.
`expires`(보낸 지 NOTICE_TTL) 뒤에 도착한 만들기 푸시는 새 알림으로 띄우지 않는다. 푸시를 놓쳤으면 앱이 조회로 맞춘다.

세 가지를 섞지 않는다: FCM 접수(SENT)는 기기가 받았다는 뜻이 아니다(push.py) · 읽음(read)은 그 사람이 화면을 연 것 ·
해결(resolved)은 일이 끝난 것. 읽음은 그 사람의 기기에만, 해결은 받은 사람 모두의 기기에 반영된다.
옛 앱은 `id`가 없는 이 푸시를 메시지로 받지 않고, 모르는 `rev`·`expires`는 무시한다(알림이 지금처럼 뜨고 지워진다).
"""

import json
import logging
import time

from sqlalchemy import delete, select

from .models import Device, NoticeLink, NoticeState
from .push import PushLane

log = logging.getLogger(__name__)

NOTICE, TF_ASK = "notice", "tf_ask"
ACTIVE, READ, RESOLVED = "active", "read", "resolved"
# 이 뒤에 도착한 만들기 푸시(꺼져 있던 기기에 FCM이 늦게 넘긴 것 등)는 새 알림으로 띄우지 않는다
NOTICE_TTL_MS = 3 * 24 * 3600 * 1000
# 지운 표지까지 이만큼 남긴다 — 앱은 expires까지만 기억하면 되고, 이 기간은 그보다 길다
RETAIN_MS = 7 * 24 * 3600 * 1000


def now_ms() -> int:
    return int(time.time() * 1000)


def marks(revision: int, expires_ms: int) -> dict[str, str]:
    """푸시·조회가 함께 싣는 순서 표지(FCM data라 문자열)."""
    return {"rev": str(revision), "expires": str(expires_ms)}


def clear_payload(tag: str, mark: dict[str, str] | None = None) -> dict[str, str]:
    return {"type": "notice_clear", "tag": tag, **(mark or {})}


def _params(raw) -> dict[str, str]:
    """푸시의 params(JSON 문자열)와 화면 요청의 params(dict)를 같은 꼴로 맞춘다."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            return {}
    return {str(k): str(v) for k, v in (raw or {}).items()} if isinstance(raw, dict) else {}


class NoticeBoard:
    def __init__(self, db, push, clock=now_ms):
        # 알림 푸시 줄(#587): 지우기를 기다리지 않고, 앞서 줄 선 알림 만들기 뒤에 보낸다(main이 watcher와 같은 줄을 준다).
        # 순서가 뒤바뀌어도 앱이 rev로 거른다 — 줄은 순서를 덜 흔들 뿐이다.
        self.db, self.push, self.clock = db, PushLane.wrap(push), clock

    def record(self, payload: dict[str, str], user_ids, kind: str = NOTICE) -> dict[str, str]:
        """보낼 알림을 남기고 순서 표지(rev·expires)를 붙인 payload를 돌려준다 — 보낼 때 이것을 쓴다.
        같은 tag면 다시 활성이 되고 rev가 오른다. tf_ask의 tag는 티켓 번호다."""
        users = set(user_ids)
        if not users:
            return payload
        tag = payload["ticket"] if kind == TF_ASK else payload["tag"]
        now = self.clock()
        expires = now + NOTICE_TTL_MS
        with self.db.open() as session:
            session.execute(delete(NoticeState).where(NoticeState.updated_ms < now - RETAIN_MS))
            session.execute(delete(NoticeLink).where(NoticeLink.created_ms < now - RETAIN_MS))
            rows = {r.user_id: r for r in session.scalars(select(NoticeState).where(
                NoticeState.kind == kind, NoticeState.tag == tag, NoticeState.user_id.in_(users)))}
            revision = max([now, *(r.revision + 1 for r in rows.values())])
            for user_id in users:
                row = rows.get(user_id)
                if row is None:
                    row = NoticeState(user_id=user_id, kind=kind, tag=tag)
                    session.add(row)
                row.revision, row.state, row.expires_ms, row.updated_ms = revision, ACTIVE, expires, now
                # 화면을 열면 읽음으로 치는 것은 범용 알림만(tf 의견 요청은 답해야 지운다 — 지금 규칙 그대로)
                row.route = payload.get("route", "") if kind == NOTICE else ""
                row.params = _params(payload.get("params")) if kind == NOTICE else {}
            session.commit()
        return {**payload, **marks(revision, expires)}

    def link_tickets(self, tickets, tag: str) -> None:
        """tf 티켓 소식을 그 알림(tag)이 실었다 — 티켓이 답해지면 알림도 지운다."""
        now = self.clock()
        with self.db.open() as session:
            for ticket in set(tickets):
                if session.get(NoticeLink, (ticket, tag)) is None:
                    session.add(NoticeLink(ticket=ticket, tag=tag, created_ms=now))
            session.commit()

    def matches(self, user_id: int, route: str, params: dict) -> list[str]:
        """그 사람이 연 화면(route·params)을 가리키는 떠 있는 알림 tag. 화면 쪽에 더 붙은 params(예: pages)는 본다."""
        p = _params(params)
        with self.db.open() as session:
            rows = session.scalars(select(NoticeState).where(
                NoticeState.user_id == user_id, NoticeState.kind == NOTICE,
                NoticeState.state == ACTIVE, NoticeState.route == route))
            return sorted(r.tag for r in rows if all(p.get(k) == v for k, v in (r.params or {}).items()))

    async def seen(self, user_id: int, route: str, params: dict) -> None:
        """그 사람이 화면을 열었다(읽음) — 그 화면을 가리키는 알림을 그 사람의 모든 기기에서 지운다."""
        tags = self.matches(user_id, route, params)
        if tags:
            await self._clear(self.settle(NOTICE, tags, READ, user_id=user_id))

    async def resolve_tickets(self, tickets) -> None:
        """답해진 tf 티켓의 소식을 실은 알림을 해결로 치고 받은 사람 모두의 기기에서 지운다."""
        tickets = set(tickets)
        if not tickets:
            return
        with self.db.open() as session:
            tags = set(session.scalars(select(NoticeLink.tag).where(NoticeLink.ticket.in_(tickets))))
            session.execute(delete(NoticeLink).where(NoticeLink.ticket.in_(tickets)))
            session.commit()
        if tags:
            await self._clear(self.settle(NOTICE, sorted(tags), RESOLVED))

    def settle(self, kind: str, tags, state: str, user_id: int | None = None) -> dict[str, tuple[set[int], dict[str, str]]]:
        """떠 있는 알림을 read·resolved로 바꾸고 rev를 올린다(DB만). user_id를 주면 그 사람 것만.
        → 바뀐 tag마다 (받은 사람, 지우기에 실을 표지). 이미 지운 것은 빠진다(두 번 지우지 않는다)."""
        tags = set(tags)
        if not tags:
            return {}
        now = self.clock()
        out: dict[str, tuple[set[int], dict[str, str]]] = {}
        with self.db.open() as session:
            query = select(NoticeState).where(NoticeState.kind == kind, NoticeState.tag.in_(tags), NoticeState.state == ACTIVE)
            if user_id is not None:
                query = query.where(NoticeState.user_id == user_id)
            by_tag: dict[str, list[NoticeState]] = {}
            for row in session.scalars(query):
                by_tag.setdefault(row.tag, []).append(row)
            for tag, rows in by_tag.items():
                revision = max(now, *(r.revision + 1 for r in rows))
                expires = max(r.expires_ms for r in rows)
                for row in rows:
                    row.state, row.revision, row.updated_ms = state, revision, now
                out[tag] = ({r.user_id for r in rows}, marks(revision, expires))
            if kind == NOTICE and out:  # 지운 알림의 티켓 묶음도 푼다 — 같은 tag로 새로 뜬 알림을 옛 티켓이 지우지 않게
                session.execute(delete(NoticeLink).where(NoticeLink.tag.in_(out)))
            session.commit()
        return out

    async def _clear(self, settled: dict[str, tuple[set[int], dict[str, str]]]) -> None:
        if not settled:
            return
        with self.db.open() as session:
            tokens = {tag: list(session.scalars(select(Device.push_token).where(
                Device.user_id.in_(users), Device.platform == "android", Device.push_token.is_not(None))))
                for tag, (users, _) in settled.items()}
        for tag, (_, mark) in sorted(settled.items()):
            for token in tokens[tag]:
                self.push.submit(token, clear_payload(tag, mark), label=f"알림 지우기 {tag}")

    def states(self, user_id: int) -> list[dict]:
        """그 사람의 알림 상태(지운 표지 포함, RETAIN_MS 안) — 앱이 시작·복귀 때 놓친 지우기를 맞춘다(`GET /api/notices`)."""
        with self.db.open() as session:
            rows = session.scalars(select(NoticeState).where(
                NoticeState.user_id == user_id, NoticeState.updated_ms >= self.clock() - RETAIN_MS
            ).order_by(NoticeState.revision))
            return [{"kind": r.kind, "tag": r.tag, "state": r.state, "rev": r.revision, "expires": r.expires_ms} for r in rows]
