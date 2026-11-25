"""GPU 디스패처 멈춤 감시(gpu_watch.py, DV-1843): 멈춤 → 집주인에게 한 번, 풀림 → 한 번."""

import json

import pytest
from sqlalchemy import select

from moonlet_server.gpu_watch import GpuWatch
from moonlet_server.models import Delivery, Message, User

from test_api import OWNER, client, login  # noqa: F401 — client는 fixture

STOP, BACK = "GPU 디스패처가 멈췄어요", "GPU 디스패처가 다시 돌아요"


class Sent(list):
    """Messenger 자리. 실제 Messenger로 집주인에게만 가는지는 test_only_owner가 본다."""

    fail = False

    def send(self, user_id, title, body, kind, platforms):
        if self.fail:
            raise RuntimeError("database is locked")
        self.append((user_id, title, body))
        return type("M", (), {"id": "m"})


class World:
    def __init__(self, tmp_path, db):
        self.dir, self.db, self.now, self.sent = tmp_path / "gpu", db, 1_795_000_000.0, Sent()
        self.dir.mkdir()
        (self.dir / "enabled").write_text("# 주석\nimage-gen\nshorts-factory\n")
        self.restart()

    def restart(self):
        self.w = GpuWatch(self.dir, self.dir, self.dir / "state.json", self.db, self.sent, clock=lambda: self.now)

    def beat(self, at=None):
        (self.dir / "dispatcher.json").write_text(json.dumps({"pid": 1, "alive_at": self.now if at is None else at}))

    def run(self, minutes, beat=False):
        for _ in range(minutes):
            self.now += 60
            if beat:
                self.beat()
            self.w.tick()

    @property
    def titles(self):
        return [t for _, t, _ in self.sent]


@pytest.fixture
def world(client, tmp_path):  # noqa: F811
    login(client, OWNER)
    return World(tmp_path, client.app.state.db)


def test_normal_is_quiet(world):
    world.run(60, beat=True)
    assert world.sent == [] and not world.w.path.exists()


def test_stop_once_then_back_once(world):
    world.run(3, beat=True)
    world.run(5)  # 마지막 heartbeat에서 딱 5분 — 아직 아니다
    assert world.sent == []
    world.run(2)
    assert world.titles == [STOP]
    world.run(600)  # 이어져도 더 안 간다
    assert world.titles == [STOP]
    world.run(1, beat=True)
    assert world.titles == [STOP]
    world.run(1, beat=True)
    assert world.titles == [STOP, BACK]
    assert "부터 약 60" in world.sent[1][2]
    world.run(30, beat=True)
    assert world.titles == [STOP, BACK]
    world.run(10)  # 다음 사건은 새로 알린다
    assert world.titles == [STOP, BACK, STOP]


def test_restart_does_not_repeat_or_lose(world):
    world.beat()
    world.run(8)
    assert world.titles == [STOP]
    for _ in range(3):  # 멈춘 동안 서버를 여러 번 다시 켜도
        world.restart()
        world.run(10)
    assert world.titles == [STOP]
    world.restart()  # 서버가 꺼진 사이 풀렸어도 풀림을 한 번
    world.run(5, beat=True)
    assert world.titles == [STOP, BACK]


def test_wake_from_sleep_is_not_a_stop(world):
    world.run(3, beat=True)
    world.now += 8 * 3600  # 맥이 자는 동안 둘 다 멈췄다
    world.w.tick()  # 감시가 먼저 깼다
    world.run(3, beat=True)
    assert world.sent == []


def test_restart_right_after_deploy_reads_fresh_heartbeat(world):
    world.beat()
    world.restart()
    world.w.tick()
    world.run(2, beat=True)
    assert world.sent == []


@pytest.mark.parametrize("text", [None, "", "{깨짐", "[]", "3", '{"pid": 1}', '{"alive_at": null}', '{"alive_at": NaN}',
                                  '{"alive_at": 99999999999}'])
def test_missing_or_broken_file(world, text):
    if text is not None:
        (world.dir / "dispatcher.json").write_text(text)
    world.run(5)  # 잠깐 없거나 깨진 것은 알리지 않는다
    assert world.sent == []
    world.run(4)
    assert world.titles == [STOP]
    world.run(20)
    assert world.titles == [STOP]
    world.run(2, beat=True)
    assert world.titles == [STOP, BACK]


def test_broken_for_a_moment_is_not_a_stop(world):
    for _ in range(10):
        world.run(1, beat=True)
        (world.dir / "dispatcher.json").write_text("")
        world.run(1)
    assert world.sent == []


def test_switch_off(world):
    (world.dir / "enabled").write_text("# 아무 도구도 안 맡김\n")
    world.run(30)
    assert world.sent == []
    (world.dir / "enabled").write_text("image-gen\n")
    world.run(10)
    assert world.titles == [STOP]
    (world.dir / "enabled").unlink()  # 알린 뒤 스위치를 끄면 "다시 돌아요"라고 하지 않는다
    world.run(5)
    assert world.titles == [STOP, "GPU 디스패처 감시를 멈췄어요"]


def test_failed_send_is_retried(world):
    world.beat()
    world.sent.fail = True
    with pytest.raises(RuntimeError):
        world.run(10)
    assert world.w.alerted is None
    world.sent.fail = False
    world.run(1)
    assert world.titles == [STOP]


def test_broken_state_file_starts_clean(world):
    world.w.path.write_text("{깨짐")
    world.restart()
    world.run(3, beat=True)
    assert world.sent == []


def test_only_owner(client, tmp_path):  # noqa: F811
    """진짜 Messenger: 집주인의 안드로이드 기기에만 전달을 만든다(가족·집주인 데스크톱은 아님)."""
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "mate@example.com", "role_key": "captain"}, headers=owner)
    mate = login(client, "mate@example.com")
    for device, platform, headers in (("android-0001", "android", owner), ("desktop-0001", "desktop", owner),
                                      ("android-0002", "android", mate)):
        assert client.put("/api/devices", json={"device_id": device, "platform": platform, "push_token": device},
                          headers=headers).status_code == 204
    db, messenger = client.app.state.db, client.app.state.messenger
    world = World(tmp_path, db)

    async def go():
        world.w.messenger = messenger
        world.beat()
        world.run(30)
        world.run(5, beat=True)
        await messenger.drain()

    client.portal.call(go)
    with db.open() as session:
        me = session.scalars(select(User.id).where(User.is_owner.is_(True))).one()
        messages = list(session.scalars(select(Message)))
        assert [(m.user_id, m.kind) for m in messages] == [(me, "gpu")] * 2
        assert {m.title for m in messages} == {STOP, BACK}
        assert [d.device_id for d in session.scalars(select(Delivery))] == ["android-0001"] * 2
