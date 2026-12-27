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
    params = {"checklist/item": {"id": item_id}, "admin.cc/session": {"s": "1"}, "admin.cc/options": {"s": "1"},
              "admin.cc/menu": {"s": "1"}, "admin.cc/close": {"s": "1"}, "admin.cc/rename": {"s": "1"}, "admin.cc/session/tickets": {"s": "1"},
              "admin.cc/rp/director": {"s": "350"}, "admin.cc/rp/saves": {"s": "350"},
              "admin.cc/schedule": {"id": "1"}, "home/releases/version": {"platform": "android", "version": "0.1.6"},  # 옛 기록
              "calc/form": {"slug": "acquisition"}, "calc/result": {"slug": "acquisition"}}
    for route in SCREENS:
        if route in ("stock/confirm", "stock/mandate", "home_re/brief", "novel/work", "novel/read") or route.startswith("tf/") or route.endswith(("/set", "/item", "/shorts/project", "/shorts/scene", "/character", "news/article")):
            continue  # tf 하위 화면·스튜디오 세트·장·쇼츠 프로젝트·씬·브리핑 기사는 노드·기록이 있어야 해서 test_tf.py·test_studio.py·test_news_article.py·test_novel.py·스냅샷이 따로 검사한다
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
    assert screen(client, guest, "home/all").status_code == 200  # '전체'는 home 권한으로 연다
    assert screen(client, guest, "checklist").status_code == 403
    assert action(client, guest, "checklist", "add", form={"text": "x"}).status_code == 403
    assert screen(client, owner, "nope").status_code == 404
    assert screen(client, owner, "checklist/nope").status_code == 404
    assert screen(client, owner, "alpha").status_code == 404  # 지운 더미 메뉴
    assert screen(client, owner, "../etc").status_code == 422
    assert action(client, owner, "checklist", "nope").status_code == 404


def test_rejection_reason_is_logged_without_input_or_user(client, caplog):
    """거절(400) 이유를 서버 로그에 한 줄 남긴다(#149). 폼 값·이메일은 남기지 않는다."""
    owner = login(client, OWNER)
    caplog.set_level("INFO", logger="moonlet_server.routers.ui")
    assert action(client, owner, "checklist", "add", form={"text": " \t "}).status_code == 400
    assert screen(client, owner, "checklist/item", id="999999").status_code == 400
    lines = [r.getMessage() for r in caplog.records if r.name == "moonlet_server.routers.ui"]
    assert len(lines) == 2, lines
    assert lines[0] == "ui 동작 거절 route=checklist action=add: 내용을 입력하세요"
    assert lines[1].startswith("ui 화면 거절 route=checklist/item: ")
    assert not any(OWNER in line or "\t" in line for line in lines)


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

    # 완료 항목 지우기 버튼은 기본 탭('남은 것')에서도 같은 자리에 나온다
    def clear_button(**params):
        page = screen(client, owner, "checklist", **params).json()
        return next(n for n in walk(page["body"]) if n.get("type") == "button" and "지우기" in n["label"])

    for f in ("open", "done", "all"):
        b = clear_button(filter=f)
        assert b["label"] == "완료 항목 1개 지우기" and b["enabled"] is True and b["variant"] == "danger"

    r = action(client, owner, "checklist", "clear_done", params={"filter": "all"})
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "reload"]
    b = clear_button()
    assert b["label"] == "완료 항목 지우기" and b["enabled"] is False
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


def _menu_keys(nodes):
    return [n["action"]["key"] for n in nodes if n.get("type") == "list_item" and n.get("action", {}).get("type") == "open_menu"]


def test_owner_home_is_today_and_family_and_all_is_every_menu(client):
    owner = login(client, OWNER)
    action(client, owner, "checklist", "add", form={"text": "휴지"})
    data = _v3(client, owner, "home")
    assert data["title"] == "홈"
    nodes = list(walk(data["body"]))
    # 집주인 '오늘' 카드는 "오늘 꼭 알 것" 줄(결정 UP-396 ①, test_morning.py) — 할 일 수는 하단 막대 숫자에만 남는다
    assert not [n for n in nodes if str(n.get("text") or "").startswith("오늘 할 일")]
    today = next(n for n in nodes if n.get("type") == "card" and n.get("variant") == "tinted")
    assert "click" not in today or today["click"] is None
    # 홈에는 메뉴 목록을 두지 않는다(폰 막대 끝 '전체'가 연다)
    assert [n["title"] for n in nodes if n.get("type") == "section"] == ["가족"]
    assert _menu_keys(nodes) == ["me"]
    assert set(data["topics"]) == {"home", "checklist"}

    data = _v3(client, owner, "home/all")
    assert data["title"] == "전체"
    nodes = list(walk(data["body"]))
    # 묶음은 사용 빈도·비슷한 것끼리(집주인 지시 LEADER-650, DV-659)
    # '실험실'·'그리핀 알파'는 그리핀이 네이티브판으로 올라가며 뺐다(LEADER-743)
    # '생활'(부동산 계산기)은 미디어와 기기·연결 사이 새 묶음(UP-297 A)
    assert [n["title"] for n in nodes if n.get("type") == "section"] == ["작업", "미디어", "생활", "기기·연결", "관리", "앱"]
    # 맨 위 내 이름 줄 → 앱 '나' 화면, 그다음 묶음별 모든 메뉴(막대에서 빠진 알림·할 일도 여기서 연다 — UP-101)
    # 'AI 사용량'이 'Claude' 자리(UP-262). 'Claude'는 그 안 화면을 모르는 옛 앱(렌더러 27 이하 — 이 시험은 1)에만 남는다
    # '브리핑'(news, LEADER-987) 다음 '롤플레이'(집주인만, 서재 다음 — 서재는 그 화면을 아는 앱에만, UX 명세 DV-5532)
    keys = ["tf", "admin.cc", "messages", "checklist", "preview", "studio", "studio.private", "news", "roleplay", "calc", "stock", "people", "cooking",
            "home_re", "admin.remote", "vpn", "admin.usage", "admin.claude", "admin.secrets", "admin.members", "admin.roles"]
    assert _menu_keys(nodes) == ["me", *keys]
    # 데스크톱 사이드바는 /me의 메뉴 순서와 묶음 제목을 그대로 그린다 — '전체'와 같은 순서·묶음
    menus = client.get("/api/me", headers=owner).json()["menus"]
    assert [m["key"] for m in menus] == ["home", *keys]
    assert list(dict.fromkeys(m["group_title"] for m in menus)) == ["", "작업", "미디어", "생활", "기기·연결", "관리"]
    menu = {n["headline"]: n for n in nodes if n.get("type") == "list_item"}
    assert menu["할 일"]["leading"]["name"] == "task_alt"
    assert {"type": "count", "value": 1, "tone": "accent"} in list(walk(menu["할 일"]["trailing"]))
    assert set(data["topics"]) == {"home", "checklist"}


def test_family_home_and_all_list_own_menus_and_family(client):
    owner = login(client, OWNER)
    family = _invite(client, owner, "kid@example.com")
    for name in ("우유", "계란"):
        action(client, owner, "checklist", "add", form={"text": name})

    nodes = list(walk(_v3(client, family, "home")["body"]))
    assert [n["title"] for n in nodes if n.get("type") == "section"] == ["가족"]
    assert "오늘 할 일 2개 남음 · 0/2 끝냄" in [n.get("text") for n in nodes]
    # 가족 줄: 활성 구성원 아바타, 초대 권한이 없으니 초대 버튼 없음
    assert len([n for n in nodes if n.get("type") == "avatar" and n["size"] == "l"]) == 2
    assert not [n for n in nodes if n.get("label") == "초대"]
    # '전체': 자기 권한의 메뉴가 다 보인다
    nodes = list(walk(_v3(client, family, "home/all")["body"]))
    # 권한 있는 메뉴가 없는 묶음(기기·연결·관리)은 숨긴다
    assert [n["title"] for n in nodes if n.get("type") == "section"] == ["작업", "미디어", "앱"]
    assert _menu_keys(nodes) == ["me", "messages", "checklist", "studio"]  # 비공개 메뉴는 없다
    # 맨 아래 '업데이트 기록'은 가족도 연다(LEADER-418)
    updates = next(n for n in nodes if n.get("headline") == "업데이트 기록")
    assert updates["action"] == {"type": "navigate", "route": "home/releases", "params": {}}
    assert screen(client, family, "home/releases").status_code == 200
    # 그 위 '배포 상태'도 가족이 연다(LEADER-533). 하단 막대는 그대로다(아래 막대 시험).
    deploy = next(n for n in nodes if n.get("headline") == "배포 상태")
    assert deploy["action"] == {"type": "navigate", "route": "home/deploy", "params": {}}
    assert screen(client, family, "home/deploy").status_code == 200


def test_badges_count_unfinished_checklist_per_user(client):
    owner = login(client, OWNER)
    family = _invite(client, owner, "kid@example.com")
    assert client.get("/api/ui/badges", headers=owner).json() == {"badges": {}}  # 0이면 키가 없다
    for name in ("우유", "계란"):
        action(client, owner, "checklist", "add", form={"text": name})
    assert client.get("/api/ui/badges", headers=owner).json() == {"badges": {"checklist": 2}}
    assert client.get("/api/ui/badges", headers=family).json() == {"badges": {"checklist": 2}}
    assert client.get("/api/ui/badges").status_code == 401


def test_me_menus_carry_icon_and_pin(client):
    owner = login(client, OWNER)
    menus = {m["key"]: m for m in client.get("/api/me", headers=owner).json()["menus"]}
    # 폰 하단 막대 = [홈 · 그리핀 · TF · 미디어 · 전체] — 집주인 결정 UP-101("할일 지우고 넣어 … 하단 순서는 홈/tf/미디어/전체")에
    # 그 뒤 생긴 그리핀(UP-189)을 집주인 지시로 더하고(LEADER-455 "그리핀 왜 탭에 안뜨냐"),
    # 순서를 집주인 지시로 바꿈(LEADER-463 "하단 탭 순서는 홈/그리핀/tf/미디어/전체메뉴 순이야").
    # 홈·전체 칸은 앱이 늘 붙이고, 가운데는 pin 순서다. 알림·할 일은 막대에서 빠지고 홈·'전체' 화면에서 연다.
    # 미디어 자리에 브리핑(집주인 지시 LEADER-1033 "이 메뉴를 미디어 스튜디오 대신 탭에서 보이게해", UX-298):
    # 앱은 권한 있는 pin 중 앞 3개만 막대에 올리므로 집주인 막대는 [홈 · 그리핀 · TF · 브리핑 · 전체], 미디어는 '전체'로.
    assert {k: m["pin"] for k, m in menus.items() if m["pin"]} == {"admin.cc": 1, "tf": 2, "news": 3, "studio": 4}
    assert [k for k, m in sorted(menus.items(), key=lambda kv: kv[1]["pin"] or 99) if m["pin"]][:3] == ["admin.cc", "tf", "news"]
    assert menus["vpn"]["pin"] is None and menus["studio.private"]["pin"] is None
    assert (menus["studio"]["title"], menus["studio"]["icon"]) == ("미디어 스튜디오", "image")
    # 가족(crew): 받은 tf·브리핑 권한이 없으면 [홈 · 미디어 · 전체] 그대로 — 그리핀은 집주인 전용이라 오르지 않는다. studio 권한이 없는 visitor는 미디어 칸도 없다.
    family = _invite(client, owner, "kid@example.com")
    assert [m["key"] for m in client.get("/api/me", headers=family).json()["menus"] if m["pin"]] == ["studio"]
    client.post("/api/admin/members", json={"email": "guest@example.com", "role_key": "visitor"}, headers=owner)
    guest = login(client, "guest@example.com")
    assert [m["key"] for m in client.get("/api/me", headers=guest).json()["menus"] if m["pin"]] == []
    # '대화' → 앱 안 알림센터 '알림'(UP-90). 키는 그대로.
    assert menus["messages"]["title"] == "알림"
    assert menus["messages"]["icon"] == "notifications" and menus["messages"]["icon_path"] == icon("notifications")["path"]
    # 막대 칸은 윤곽 모양을 함께 준다(moonlet #180). 막대에 안 오르는 메뉴는 없음 — 앱이 채운 모양을 쓴다.
    assert menus["home"]["icon_path_outlined"] and menus["home"]["icon_path_outlined"] != menus["home"]["icon_path"]
    assert menus["messages"]["icon_path_outlined"] is None


def test_catalog_icons_exist_and_pins_are_unique():
    from moonlet_server.catalog import ALL_FEATURES
    from moonlet_server.ui.icons import ICON_PATHS

    assert all(f.icon in ICON_PATHS for f in ALL_FEATURES)
    pins = [f.pin for f in ALL_FEATURES if f.pin is not None]
    # 하단 막대에 오르는 칸(홈 + pin 메뉴)은 안 고른 때 그릴 윤곽 모양도 있다(moonlet #180).
    from moonlet_server.ui.icons import OUTLINED_ICON_PATHS

    on_bar = [f.icon for f in ALL_FEATURES if f.pin is not None or f.key == "home"]
    assert all(OUTLINED_ICON_PATHS.get(i) not in (None, ICON_PATHS[i]) for i in on_bar)
    # 앱 막대는 홈·전체 포함 5칸(Shell.kt MAX_TABS)이라 권한 있는 pin 메뉴 중 앞 3개만 막대에 오른다.
    # 4번째(미디어 스튜디오)는 브리핑 권한이 없는 사람(Crew)에게만 막대에 오른다(LEADER-1033).
    assert len(pins) == len(set(pins)) <= 4


def test_home_renderer2_gets_lowered_nodes(client):
    owner = login(client, OWNER)
    old = client.post("/api/ui/screen", json={"route": "home", "params": {}}, headers=owner | {"X-Moonlet-UI": "2"}).json()
    kinds = {n.get("type") for n in walk(old["body"])}
    assert not kinds & {"section", "count", "avatar", "status", "empty_state"}
    assert not [n for n in walk(old["body"]) if isinstance(n.get("padding"), str) or isinstance(n.get("spacing"), str)]


def _sheet_rows(page) -> dict:
    """overline → 그 list_item(예약 만들기의 '시각'·'모델 · 노력' 줄)."""
    return {n["overline"]: n for n in walk(page["body"]) if n.get("type") == "list_item" and n.get("overline")}


def test_schedule_edit_picks_agent_and_folds_chips(client):
    """LEADER-701 예약 만들기: 칩을 다 펼치지 않는다 — 시각·모델은 한 줄(→ 바텀시트), 저장은 상단 바에도.
    에이전트 칩을 바꾸면 모델 줄이 그 에이전트 목록(Codex 모델·노력)으로 바뀌고 앞 에이전트 모델은 비운다."""
    from cc_fixtures import FakeEngine

    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    page = screen(client, owner, "admin.cc/schedule/edit", r="1").json()
    in_sheets = [id(c) for s in walk(page["body"]) if s.get("type") == "sheet" for c in walk(s["body"])]
    assert [n["id"] for n in walk(page["body"]) if n.get("type") == "chips" and id(n) not in in_sheets] == ["kind", "backend"]
    rows = _sheet_rows(page)
    assert rows["시각"]["headline"] == "오전 9:00" and rows["시각"]["action"]["type"] == "sheet"
    assert [n["id"] for n in walk(rows["시각"]["action"]["body"]) if n.get("type") == "chips"] == ["ampm", "h12", "minute"]
    assert rows["모델 · 노력"]["headline"].startswith("기본")  # Claude Code 기본은 엔진이 배운 실제 모델까지(LEADER-702)
    assert page["actions"][0]["action"]["name"] == "save"  # 상단 바 저장
    form = {"name": "아침", "prompt": "요약해 줘", "kind": "daily", "ampm": "pm", "h12": "6", "minute": "30",
            "backend": "codex", "model": "opus", "effort": "high"}
    eff = action(client, owner, "admin.cc/schedule/edit", "preview", params={"r": "1"}, args={"agent": "1"}, form=form).json()["effects"]
    rows = _sheet_rows(rendered(eff))
    assert rows["시각"]["headline"] == "오후 6:30" and rows["모델 · 노력"]["headline"] == "기본 · GPT-6.1-Sol · 낮음"  # 에이전트를 바꿔 opus·high를 비움 — 기본이 풀린 실제 값(LEADER-708)
    models = next(n for n in walk(rows["모델 · 노력"]["action"]["body"]) if n.get("id") == "model")
    assert [o["value"] for o in models["options"]] == ["", "gpt-6.1-sol", "gpt-6-luna"]
    # OpenCode는 모델 id 글 칸, grok은 Codex처럼 모델·노력 칩(DV-5464)
    eff = action(client, owner, "admin.cc/schedule/edit", "preview", params={"r": "1"}, form={**form, "backend": "opencode"}).json()["effects"]
    assert any(n.get("type") == "text_field" and n["id"] == "model" for n in walk(rendered(eff)["body"]))
    eff = action(client, owner, "admin.cc/schedule/edit", "preview", params={"r": "1"}, args={"agent": "1"},
                 form={**form, "backend": "grok"}).json()["effects"]
    grok = {n["id"]: [o["value"] for o in n["options"]] for n in walk(rendered(eff)["body"]) if n.get("id") in ("model", "effort")}
    assert grok == {"model": ["", "grok-4.7", "grok-4.7-build-fast", "grok-4.6", "grok-4.5"], "effort": ["", "low", "medium", "high"]}
    # 저장하면 엔진에 에이전트를 함께 보낸다
    action(client, owner, "admin.cc/schedule/edit", "save", params={"r": "1"}, form={**form, "model": "gpt-6-luna", "effort": "max"})
    add = next(c for c in fake.calls if c[0] == "add_schedule")
    assert (add[2]["backend"], add[2]["model"], add[2]["effort"], add[2]["cron"]) == ("codex", "gpt-6-luna", "max", "30 18 * * *")


def test_form_screens_cap_width_but_lists_stay_full(client):
    """렌더러 26 max_width(LEADER-701): 폼·예약 상세는 데스크톱에서 칸 끝까지 늘어나지 않게 폭을 준다.
    목록은 주지 않는다 — 넓은 창에서 칸 폭을 다 쓴다(집주인 지시 LEADER-646, DV-655)."""
    from cc_fixtures import FakeEngine
    from moonlet_server.ui.nodes import FORM_WIDTH

    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    for route, params in [("admin.cc/schedule/edit", {"r": "1"}), ("checklist/add", {}), ("admin.secrets/edit", {})]:
        assert screen(client, owner, route, **params).json().get("max_width") == FORM_WIDTH, route
    for route in ["admin.cc/schedules", "checklist", "admin.secrets"]:
        assert "max_width" not in screen(client, owner, route).json(), route


def test_unknown_icon_is_rejected_at_build_time():
    assert icon("add")["path"].startswith("M")
    with pytest.raises(ValueError):
        icon("no-such-icon")
