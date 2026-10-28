import pytest

from moonlet_server.ui.nodes import COMMAND_TYPES, NODE_TYPES, icon
from moonlet_server.ui.registry import SCREENS

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)

UI = {"X-Moonlet-UI": "1"}


def screen(client, headers, route, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | UI)


def action(client, headers, route, name, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=headers | UI)


def walk(value):
    """화면 JSON 안의 모든 노드·명령 dict."""
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk(v)


def rendered(effects):
    [effect] = [e for e in effects if e["type"] == "render"]
    return effect["screen"]


def headlines(screen_json):
    return [n["headline"] for n in walk(screen_json["body"]) if n.get("type") == "list_item"]


def test_every_registered_screen_uses_only_known_types(client):
    owner = login(client, OWNER)
    action(client, owner, "checklist", "add", form={"text": "우유"})
    item_id = next(
        n["action"]["params"]["id"] for n in walk(screen(client, owner, "checklist").json()) if n.get("type") == "list_item"
    )
    params = {"checklist/item": {"id": item_id}, "alpha/detail": {"n": "1"}}
    for route in SCREENS:
        if route.startswith("tf/"):
            continue  # tf 하위 화면은 노드가 있어야 해서 test_tf.py가 따로 검사한다
        r = screen(client, owner, route, **params.get(route, {}))
        assert r.status_code == 200, (route, r.text)
        data = r.json()
        assert data["route"] == route and data["topics"]
        for node in walk(data["body"] + data["actions"]):
            kind = node.get("type")
            if kind is None or "label" in node and "value" in node and len(node) == 2:
                continue  # chips 옵션
            assert kind in NODE_TYPES | COMMAND_TYPES, (route, kind)


def test_unregistered_menu_gets_placeholder_screen(client):
    r = screen(client, login(client, OWNER), "beta")
    assert r.status_code == 200
    assert r.json()["title"] == "시험 메뉴 베타"


def test_permission_and_unknown_routes(client):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "guest@example.com", "role_key": "visitor"}, headers=owner)
    guest = login(client, "guest@example.com")
    assert screen(client, guest, "home").status_code == 200
    assert screen(client, guest, "checklist").status_code == 403
    assert action(client, guest, "checklist", "add", form={"text": "x"}).status_code == 403
    assert screen(client, owner, "nope").status_code == 404
    assert screen(client, owner, "alpha/nope").status_code == 404
    assert screen(client, owner, "../etc").status_code == 422
    assert action(client, owner, "checklist", "nope").status_code == 404


def test_checklist_flow(client):
    owner = login(client, OWNER)
    r = action(client, owner, "checklist", "add", form={"text": "  "})
    assert r.status_code == 400 and r.json()["detail"] == "내용을 입력하세요"

    for name in ("우유", "계란"):
        r = action(client, owner, "checklist", "add", form={"text": name})
        assert r.status_code == 200
    data = rendered(r.json()["effects"])
    assert headlines(data) == ["우유", "계란"]
    # 추가 후 다시 그린 화면의 입력 칸은 비어 있다.
    assert next(n for n in walk(data["body"]) if n.get("id") == "text")["value"] == ""

    milk_id = next(n for n in walk(data["body"]) if n.get("headline") == "우유")["action"]["params"]["id"]
    r = action(client, owner, "checklist", "toggle", args={"id": int(milk_id)}, form={f"done:{milk_id}": True})
    assert headlines(rendered(r.json()["effects"])) == ["계란"]  # 기본 필터는 남은 것

    r = action(client, owner, "checklist", "filter", form={"filter": "done"})
    data = rendered(r.json()["effects"])
    assert data["params"] == {"filter": "done"} and headlines(data) == ["우유"]

    # 상세 화면에서 수정 → 뒤로
    detail = screen(client, owner, "checklist/item", id=milk_id).json()
    assert detail["topics"] == [f"checklist:{milk_id}"]
    r = action(client, owner, "checklist/item", "save", params={"id": milk_id}, form={"text": "저지방 우유", "memo": "2개"})
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "back"]

    r = action(client, owner, "checklist", "clear_done", params={"filter": "all"})
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "reload"]
    assert headlines(screen(client, owner, "checklist", filter="all").json()) == ["계란"]
    assert screen(client, owner, "checklist/item", id=milk_id).status_code == 400


def test_action_broadcasts_invalidation_over_websocket(client):
    owner = login(client, OWNER)
    token = owner["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": token, "device_id": "device-ui-1", "platform": "web"})
        assert ws.receive_json()["type"] == "ready"
        action(client, owner, "checklist", "add", form={"text": "빵"})
        assert ws.receive_json() == {"type": "ui", "topics": ["checklist"]}


def test_home_shows_checklist_summary_and_shortcuts(client):
    owner = login(client, OWNER)
    texts = [n.get("text") for n in walk(screen(client, owner, "home").json()["body"])]
    assert "아직 항목이 없어요" in texts and not any(t and t.endswith("개 남음") for t in texts)

    action(client, owner, "checklist", "add", form={"text": "휴지"})
    data = screen(client, owner, "home").json()
    nodes = list(walk(data["body"]))
    texts = [n.get("text") for n in nodes]
    assert "1개 남음" in texts and "휴지" in texts
    assert next(n for n in nodes if n.get("text") == "휴지")["max_lines"] == 2
    assert {"type": "open_menu", "key": "alpha"} in list(walk(data["body"]))
    assert set(data["topics"]) == {"home", "checklist"}


def test_home_entries_are_cards_with_chevrons(client):
    data = screen(client, login(client, OWNER), "home").json()
    cards = [n for n in data["body"] if n.get("type") == "card"]
    rows = [n for c in cards for n in c["children"] if n.get("type") == "list_item"]
    # 메시지 줄과 바로가기 줄은 모두 카드 안에 있고, 줄마다 › 화살표가 있다.
    assert not [n for n in data["body"] if n.get("type") == "list_item"]
    assert rows and all(n["trailing"]["name"] == "chevron_right" for n in rows)
    shortcuts = next(c for c in cards if c.get("spacing") == 0)
    assert len(shortcuts["children"]) > 1 and shortcuts["padding"] == 0


def test_gallery_echo_action(client):
    owner = login(client, OWNER)
    r = action(client, owner, "alpha", "echo", form={"name": "달", "count": "2", "polite": True, "mood": "happy", "tags": ["a", "c"]})
    [effect] = r.json()["effects"]
    assert effect == {"type": "toast", "message": "안녕하세요 달 ×2 · 기분 happy · 태그 a,c"}
    assert action(client, owner, "alpha", "echo", form={"count": "많이"}).status_code == 400


def test_unknown_icon_is_rejected_at_build_time():
    assert icon("add")["path"].startswith("M")
    with pytest.raises(ValueError):
        icon("no-such-icon")
