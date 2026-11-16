"""작업 알림 상태를 DB에 두고 rev로 순서를 잇는다(issue #589)."""

from sqlalchemy import select

from moonlet_server.models import User
from moonlet_server.notices import NOTICE_TTL_MS, RESOLVED, RETAIN_MS, TF_ASK, NoticeBoard
from moonlet_server.push import PushResult

from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)

FAMILY = "kid@example.com"

CC7 = {"type": "notice", "title": "그리핀: 턴이 끝났어요", "body": "끝", "menu": "admin.cc", "route": "admin.cc/session",
       "params": '{"s": 7}', "tag": "cc:7"}
ASK = {"type": "tf_ask", "title": "의견이 필요해요 · moonlet", "body": "배포할까요", "ticket": "UP-1",
       "menu": "tf", "route": "tf/ticket", "params": '{"node": "moonlet:/", "t": "UP-1"}'}


class Push:
    def __init__(self):
        self.sent = []

    async def send(self, token, data, on_result=None):
        self.sent.append((token, data))
        return PushResult.SENT


class Clock:
    def __init__(self, at=1_800_000_000_000):
        self.at = at

    def __call__(self):
        return self.at


def _users(client):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    for who, device_id in [(owner, "android-0001"), (owner, "android-0002"), (family, "android-0003")]:
        body = {"device_id": device_id, "platform": "android", "push_token": f"tok-{device_id}"}
        assert client.put("/api/devices", json=body, headers=who).status_code == 204
    with client.app.state.db.open() as session:
        ids = {u.email: u.id for u in session.scalars(select(User))}
    return owner, family, ids[OWNER], ids[FAMILY]


def test_revision_grows_through_create_read_recreate_and_survives_restart(client):
    """만들기 → 읽음 → 같은 tag로 다시 만들기마다 rev가 커진다(같은 밀리초여도). 서버를 다시 켜도(새 보드) 이어서 지운다."""
    owner, _, owner_id, _ = _users(client)
    clock, push = Clock(), Push()
    board = client.app.state.notices = NoticeBoard(client.app.state.db, push, clock=clock)
    first = board.record(CC7, {owner_id})
    assert first["expires"] == str(clock.at + NOTICE_TTL_MS)
    client.portal.call(board.seen, owner_id, "admin.cc/session", {"s": "7"})
    client.portal.call(board.push.drain)
    cleared = push.sent[-1][1]
    assert cleared["type"] == "notice_clear" and int(cleared["rev"]) > int(first["rev"])
    again = board.record(CC7, {owner_id})  # 다음 턴 끝 — 시계가 그대로여도 앞 지우기보다 크다
    assert int(again["rev"]) > int(cleared["rev"])

    # 다시 켠 서버: 메모리는 비었지만 DB의 알림과 티켓 묶음으로 지운다
    board.link_tickets(["UP-9"], "cc:7")
    push.sent.clear()
    restarted = client.app.state.notices = NoticeBoard(client.app.state.db, push, clock=clock)
    client.portal.call(restarted.resolve_tickets, ["UP-9"])
    client.portal.call(restarted.push.drain)
    assert [(t, d["tag"]) for t, d in push.sent] == [("tok-android-0001", "cc:7"), ("tok-android-0002", "cc:7")]
    assert int(push.sent[0][1]["rev"]) > int(again["rev"])
    states = client.get("/api/notices", headers=owner).json()
    assert states == [{"kind": "notice", "tag": "cc:7", "state": RESOLVED, "rev": int(push.sent[0][1]["rev"]),
                       "expires": clock.at + NOTICE_TTL_MS}]


def test_read_is_per_person_and_resolve_reaches_everyone(client):
    """읽음은 연 사람의 기기에만, 해결은 받은 사람 모두의 기기에. 남의 읽음이 내 알림을 지우지 않는다."""
    owner, family, owner_id, family_id = _users(client)
    push = Push()
    board = NoticeBoard(client.app.state.db, push)
    shared = dict(CC7, tag="studio:j1", route="studio/set", params='{"s": 3}')
    board.record(shared, {owner_id, family_id})
    client.portal.call(board.seen, family_id, "studio/set", {"s": "3"})
    client.portal.call(board.push.drain)
    assert [t for t, _ in push.sent] == ["tok-android-0003"]
    assert [s["state"] for s in client.get("/api/notices", headers=owner).json()] == ["active"]
    assert [s["state"] for s in client.get("/api/notices", headers=family).json()] == ["read"]

    # tf 의견 요청: 두 사람에게 보냄 → 답해지면 둘 다 해결, 두 번째 해결은 아무것도 내지 않는다
    sent = board.record(ASK, {owner_id, family_id}, kind=TF_ASK)
    assert board.matches(owner_id, "tf/ticket", {"node": "moonlet:/", "t": "UP-1"}) == []  # 열기만으로는 안 지운다(지금 규칙)
    settled = board.settle(TF_ASK, ["UP-1"], RESOLVED)
    assert settled["UP-1"][0] == {owner_id, family_id} and int(settled["UP-1"][1]["rev"]) > int(sent["rev"])
    assert board.settle(TF_ASK, ["UP-1"], RESOLVED) == {}
    assert [(s["kind"], s["state"]) for s in client.get("/api/notices", headers=family).json()] == [
        ("notice", "read"), ("tf_ask", "resolved")]


def test_old_tombstones_are_forgotten_after_retention(client):
    """지운 표지는 RETAIN_MS(앱이 기억하는 expires보다 길다) 뒤 다음 기록 때 지운다 — 표가 끝없이 늘지 않는다."""
    owner, _, owner_id, _ = _users(client)
    clock = Clock()
    board = client.app.state.notices = NoticeBoard(client.app.state.db, Push(), clock=clock)
    board.record(CC7, {owner_id})
    board.link_tickets(["UP-1"], "cc:7")
    assert RETAIN_MS > NOTICE_TTL_MS
    clock.at += RETAIN_MS + 1
    assert client.get("/api/notices", headers=owner).json() == []
    board.record(dict(CC7, tag="cc:8"), {owner_id})
    assert [s["tag"] for s in client.get("/api/notices", headers=owner).json()] == ["cc:8"]
    client.portal.call(board.resolve_tickets, ["UP-1"])  # 묶음도 지워져 아무 일 없음
    assert [s["state"] for s in client.get("/api/notices", headers=owner).json()] == ["active"]


def test_notices_endpoint_without_board_and_auth(client):
    owner = login(client, OWNER)
    client.app.state.notices = None
    assert client.get("/api/notices", headers=owner).json() == []
    assert client.get("/api/notices").status_code == 401
