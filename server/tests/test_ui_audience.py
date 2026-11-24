"""화면 갱신 알림(ui topic)은 그 주제의 권한이 있는 사람에게만 간다(issue #831)."""

import pytest

from moonlet_server.ui.audience import allowed
from moonlet_server.ui.registry import ACTIONS

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ui import action


def _ws(client, headers, device_id):
    ws = client.websocket_connect("/ws")
    sock = ws.__enter__()
    sock.send_json({"type": "auth", "token": headers["Authorization"].removeprefix("Bearer "), "device_id": device_id,
                    "platform": "web"})
    assert sock.receive_json()["type"] == "ready"
    return ws, sock


def _fake_action(monkeypatch, route, *topics):
    def run(ctx):
        ctx.invalidate(*topics)
        return []
    monkeypatch.setitem(ACTIONS, (route, "leak"), run)


@pytest.mark.parametrize(("topic", "feature", "keys", "instances", "ok"), [
    ("checklist", "checklist", {"checklist"}, set(), True),
    ("checklist:3", "checklist", {"checklist"}, set(), True),
    ("home", "home", {"home"}, set(), True),
    ("admin.cc", "admin.cc", {"home", "checklist"}, set(), False),
    ("admin.cc:s:12", "admin.cc", {"home", "checklist"}, set(), False),
    ("admin.cc:s:12", "admin.cc", {"admin.cc"}, None, True),
    ("chat:scope:nova", "admin.cc", {"tf", "studio"}, None, False),
    ("chat:scope:nova", "admin.cc", {"admin.cc"}, None, True),
    ("tf", "tf", {"tf"}, {"moonlet"}, True),
    ("tf:moonlet:DV:moonlet.DV-1", "tf", {"tf"}, {"moonlet"}, True),
    ("tf:other:Leader", "tf", {"tf"}, {"moonlet"}, False),
    ("tf:access", "tf", {"tf"}, {"moonlet"}, False),
    ("tf:access", "tf", {"tf"}, None, True),
    ("studio:set:5", "studio.private", {"studio"}, set(), False),
    ("studio:set:5", "studio", {"studio"}, set(), True),
    ("studio:pod:comfy", "studio.private", {"studio"}, set(), False),
    ("studio:set:5", "checklist", {"studio"}, set(), False),  # 스튜디오 밖에서 낸 세트 주제는 비공개로 친다
    ("studio.private", "studio.private", {"studio"}, set(), False),
    ("mystery:1", "admin.cc", {"checklist"}, set(), False),  # 모르는 주제는 그 액션의 메뉴 권한
    ("mystery:1", "checklist", {"checklist"}, set(), True),
])
def test_topic_needs_its_menu_permission(topic, feature, keys, instances, ok):
    assert allowed(topic, feature, keys, instances) is ok


def test_crew_socket_gets_only_shared_topics(client, monkeypatch):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    crew = login(client, "kid@example.com")
    _fake_action(monkeypatch, "checklist", "checklist", "admin.cc", "admin.cc:s:7", "chat:scope:nova", "tf:moonlet:DV")
    _fake_action(monkeypatch, "studio.private", "studio.private", "studio:set:5", "studio:pod:comfy")
    owner_ws, owner_sock = _ws(client, owner, "device-owner-831")
    crew_ws, crew_sock = _ws(client, crew, "device-crew-831")
    try:
        assert action(client, owner, "checklist", "leak").status_code == 200
        assert owner_sock.receive_json() == {"type": "ui", "topics": sorted(
            ["checklist", "admin.cc", "admin.cc:s:7", "chat:scope:nova", "tf:moonlet:DV"])}
        assert crew_sock.receive_json() == {"type": "ui", "topics": ["checklist"]}

        assert action(client, owner, "studio.private", "leak").status_code == 200
        assert owner_sock.receive_json()["topics"] == ["studio.private", "studio:pod:comfy", "studio:set:5"]
        # 같이 쓰는 체크리스트 갱신은 그대로 — crew가 받는 다음 프레임이 이것이면 그 사이 비공개 알림은 안 왔다
        assert action(client, owner, "checklist", "add", form={"text": "빵"}).status_code == 200
        assert crew_sock.receive_json() == {"type": "ui", "topics": ["checklist"]}
        assert owner_sock.receive_json() == {"type": "ui", "topics": ["checklist"]}

        # 역할에서 체크리스트를 끄면 다음 알림부터 바로 안 간다(보낼 때마다 권한을 다시 본다)
        r = client.patch("/api/admin/roles/crew", json={"permissions": ["home", "messages", "studio"]}, headers=owner)
        assert r.status_code == 200, r.text
        _fake_action(monkeypatch, "home", "home")
        assert action(client, owner, "checklist", "add", form={"text": "우유"}).status_code == 200
        assert action(client, owner, "home", "leak").status_code == 200
        assert crew_sock.receive_json() == {"type": "ui", "topics": ["home"]}
    finally:
        crew_ws.__exit__(None, None, None)
        owner_ws.__exit__(None, None, None)
