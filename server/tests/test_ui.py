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
    params = {"checklist/item": {"id": item_id}}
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
    r = screen(client, login(client, OWNER), "vpn")
    assert r.status_code == 200
    assert r.json()["title"] == "VPN"


def test_permission_and_unknown_routes(client):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "guest@example.com", "role_key": "visitor"}, headers=owner)
    guest = login(client, "guest@example.com")
    assert screen(client, guest, "home").status_code == 200
    assert screen(client, guest, "checklist").status_code == 403
    assert action(client, guest, "checklist", "add", form={"text": "x"}).status_code == 403
    assert screen(client, owner, "nope").status_code == 404
    assert screen(client, owner, "checklist/nope").status_code == 404
    assert screen(client, owner, "alpha").status_code == 404  # 지운 더미 메뉴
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

    milk_id = next(n for n in walk(data["body"]) if n.get("headline") == "우유")["action"]["params"]["id"]
    r = action(client, owner, "checklist", "toggle", args={"id": int(milk_id)}, form={f"done:{milk_id}": True})
    # 완료로 바꾸면 실행 취소가 붙은 토스트 + 다시 불러오기
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "reload"]
    assert headlines(screen(client, owner, "checklist").json()) == ["계란"]  # 기본 필터는 남은 것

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


def test_checklist_undo_and_add_screen(client):
    owner = login(client, OWNER)
    r = client.post("/api/ui/action", json={"route": "checklist/add", "params": {}, "action": "save", "args": {},
                                            "form": {"text": "휴지", "memo": "두 묶음"}}, headers=owner | V3)
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "back"]
    page = _v3(client, owner, "checklist")
    item = next(n for n in walk(page["body"]) if n.get("type") == "list_item")
    assert item["size"] == "large" and item["leading"]["shape"] == "circle" and item["supporting"].startswith("두 묶음")
    item_id = int(item["action"]["params"]["id"])

    r = action(client, owner, "checklist", "toggle", args={"id": item_id}, form={f"done:{item_id}": True})
    undo = r.json()["effects"][0]["action"]
    assert undo["label"] == "실행 취소" and undo["command"]["args"] == {"id": item_id, "done": False}
    r = action(client, owner, "checklist", "toggle", args=undo["command"]["args"])
    assert headlines(screen(client, owner, "checklist").json()) == ["휴지"]


def test_checklist_fab_for_renderer3_and_top_button_for_old_apps(client):
    owner = login(client, OWNER)
    new = _v3(client, owner, "checklist")
    assert new["fab"]["label"] == "추가하기" and new["fab"]["action"]["route"] == "checklist/add"
    old = client.post("/api/ui/screen", json={"route": "checklist", "params": {}}, headers=owner | {"X-Moonlet-UI": "2"}).json()
    assert "fab" not in old and old["body"][0]["label"] == "추가하기"


def test_action_broadcasts_invalidation_over_websocket(client):
    owner = login(client, OWNER)
    token = owner["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": token, "device_id": "device-ui-1", "platform": "web"})
        assert ws.receive_json()["type"] == "ready"
        action(client, owner, "checklist", "add", form={"text": "빵"})
        assert ws.receive_json() == {"type": "ui", "topics": ["checklist"]}


V3 = {"X-Moonlet-UI": "3"}


def _v3(client, headers, route):
    return client.post("/api/ui/screen", json={"route": route, "params": {}}, headers=headers | V3).json()


def _invite(client, owner, email, role="crew"):
    client.post("/api/admin/members", json={"email": email, "role_key": role}, headers=owner)
    return login(client, email)


def test_owner_home_is_menu_list(client):
    owner = login(client, OWNER)
    texts = [n.get("text") for n in walk(screen(client, owner, "home").json()["body"])]
    assert "오늘 할 일이 아직 없어요" in texts

    action(client, owner, "checklist", "add", form={"text": "휴지"})
    data = _v3(client, owner, "home")
    nodes = list(walk(data["body"]))
    assert "오늘 할 일 1개 남음 · 0/1 끝냄" in [n.get("text") for n in nodes]
    assert [n["title"] for n in nodes if n.get("type") == "section"] == ["메뉴", "가족"]
    menu = {n["headline"]: n for n in nodes if n.get("type") == "list_item"}
    assert {"체크리스트", "메시지", "VPN", "관리"} <= set(menu)
    # 체크리스트 줄 끝에 남은 개수 숫자 배지, 관리 줄은 하위 화면으로
    assert {"type": "count", "value": 1, "tone": "accent"} in list(walk(menu["체크리스트"]["trailing"]))
    assert menu["관리"]["action"] == {"type": "navigate", "route": "home/admin", "params": {}}
    assert set(data["topics"]) == {"home", "checklist"}


def test_family_home_is_cards_with_todos_and_recent_messages(client):
    owner = login(client, OWNER)
    family = _invite(client, owner, "kid@example.com")
    for name in ("우유", "계란"):
        action(client, owner, "checklist", "add", form={"text": name})
    kid_id = next(u["id"] for u in client.get("/api/admin/members", headers=owner).json() if u["email"] == "kid@example.com")
    client.post("/api/messages", json={"to_user_id": kid_id, "title": "저녁", "body": "몇 시?"}, headers=owner)

    nodes = list(walk(_v3(client, family, "home")["body"]))
    assert not [n for n in nodes if n.get("type") == "section" and n["title"] == "메뉴"]
    todos = [n for n in nodes if n.get("type") == "checkbox"]
    assert [t["label"] for t in todos] == ["우유", "계란"]
    assert todos[0]["action"]["name"] == "toggle_todo"
    # 최근 메시지: 제목 앞의 "이름: "은 빼고 보낸 사람은 위 줄과 아바타로
    [msg] = [n for n in nodes if n.get("type") == "list_item"]
    assert msg["headline"] == "저녁" and msg["overline"] == "Tester" and msg["leading"]["type"] == "avatar"
    # 가족 줄: 활성 구성원 아바타, 초대 권한이 없으니 초대 버튼 없음
    assert len([n for n in nodes if n.get("type") == "avatar" and n["size"] == "l"]) == 2
    assert not [n for n in nodes if n.get("label") == "초대"]


def test_home_toggle_todo_marks_done(client):
    owner = login(client, OWNER)
    action(client, owner, "checklist", "add", form={"text": "휴지"})
    family = _invite(client, owner, "kid@example.com")
    item = next(n for n in walk(_v3(client, family, "home")["body"]) if n.get("type") == "checkbox")
    r = action(client, family, "home", "toggle_todo", args=item["action"]["args"])
    assert r.json()["effects"] == [{"type": "toast", "message": "완료했어요"}]
    assert headlines(screen(client, owner, "checklist", filter="done").json()) == ["휴지"]


def test_home_admin_lists_only_granted_admin_menus(client):
    owner = login(client, OWNER)
    keys = [n["action"]["key"] for n in walk(_v3(client, owner, "home/admin")["body"]) if n.get("type") == "list_item"]
    assert keys == ["admin.members", "tf", "admin.roles", "admin.claude"]  # 집주인은 tf도 받는다
    family = _invite(client, owner, "kid@example.com")
    assert not [n for n in walk(_v3(client, family, "home/admin")["body"]) if n.get("type") == "list_item"]


def test_home_renderer2_gets_lowered_nodes(client):
    owner = login(client, OWNER)
    old = client.post("/api/ui/screen", json={"route": "home", "params": {}}, headers=owner | {"X-Moonlet-UI": "2"}).json()
    kinds = {n.get("type") for n in walk(old["body"])}
    assert not kinds & {"section", "count", "avatar", "status", "empty_state"}
    assert not [n for n in walk(old["body"]) if isinstance(n.get("padding"), str) or isinstance(n.get("spacing"), str)]


def test_unknown_icon_is_rejected_at_build_time():
    assert icon("add")["path"].startswith("M")
    with pytest.raises(ValueError):
        icon("no-such-icon")
