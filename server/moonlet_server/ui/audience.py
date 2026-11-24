"""화면 갱신 알림(웹소켓 {"type":"ui","topics"})을 받을 사람 고르기(issue #831).

액션·대화 API가 ctx.invalidate()한 주제는 그 주제의 메뉴 권한이 있는 사람의 기기에만 보낸다 — 그리핀·비공개 스튜디오·tf 티켓의
주제 이름과 활동 시각이 권한 없는 기기에 새지 않게(CLAUDE.md "비공개 갱신은 집주인 기기에만"). 권한은 보낼 때마다 DB로 다시 보므로
역할·메뉴 권한·tf 인스턴스를 바꾸면 다음 알림부터 바로 맞는다. 비활성·삭제는 그 자리에서 연결을 끊는다(routers/admin.py, #588).

주제 → 권한(주제 이름은 `<메뉴 키>[:<하위>…]`):
- `chat:…`(공통 대화, cc.CHAT_TOPIC)은 그리핀(admin.cc) — 엔진 감시(cc.py)가 같은 주제를 집주인에게만 보내는 것과 같다.
- `tf`·`tf:<인스턴스>[:…]`는 tf 메뉴, 하위가 있으면 그 인스턴스를 받은 사람만(tf.py의 users_for_instance와 같다).
- `studio:set:…`·`studio:pod:…`는 그 액션의 메뉴(studio 또는 studio.private) — 비공개 세트 번호가 공개 쪽에 가지 않게.
- 그 밖은 앞 마디의 메뉴 키. 모르는 이름은 그 액션의 메뉴 권한으로(새 주제를 만들어도 넓게 새지 않게).
"""

import asyncio

from sqlalchemy import select

from .. import tf
from ..catalog import FEATURES_BY_KEY, OWNER_FEATURES_BY_KEY, TF_FEATURE
from ..models import User, UserStatus
from ..views import granted_keys

MENU_KEYS = frozenset({*FEATURES_BY_KEY, *OWNER_FEATURES_BY_KEY, TF_FEATURE.key})
STUDIO_MENUS = ("studio", "studio.private")


def allowed(topic: str, feature: str, keys: set[str], instances: set[str] | None) -> bool:
    """keys(granted_keys)·instances(tf.granted_instances, None이면 전부)를 가진 사람이 feature 메뉴의 액션이 낸 topic을 받나."""
    head, _, rest = topic.partition(":")
    if head == "chat":
        return "admin.cc" in keys
    if head == TF_FEATURE.key:
        if TF_FEATURE.key not in keys:
            return False
        return not rest or instances is None or rest.split(":", 1)[0] in instances
    if head == "studio" and rest:
        return (feature if feature in STUDIO_MENUS else "studio.private") in keys
    return (head if head in MENU_KEYS else feature) in keys


def groups(session, user_ids: set[int], topics: set[str], feature: str) -> dict[frozenset[str], set[int]]:
    """받을 주제 묶음 → 그 묶음을 받을 사람. 비활성 계정·받을 주제가 없는 사람은 빠진다."""
    out: dict[frozenset[str], set[int]] = {}
    for user in session.scalars(select(User).where(User.id.in_(user_ids), User.status != UserStatus.DISABLED)):
        keys, instances = granted_keys(user), tf.granted_instances(session, user)
        mine = frozenset(t for t in topics if allowed(t, feature, keys, instances))
        if mine:
            out.setdefault(mine, set()).add(user.id)
    return out


async def announce(app, topics: set[str], feature: str) -> None:
    """지금 붙어 있는 기기 가운데 권한 있는 사람의 기기에만 ui 알림을 보낸다."""
    hub = app.state.hub
    connected = {c.user_id for c in hub.connections()}
    if not topics or not connected:
        return

    def pick() -> dict[frozenset[str], set[int]]:
        with app.state.db.open() as session:
            return groups(session, connected, set(topics), feature)

    for mine, user_ids in (await asyncio.to_thread(pick)).items():
        await hub.broadcast({"type": "ui", "topics": sorted(mine)}, user_ids=user_ids)
