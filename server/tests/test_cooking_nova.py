"""요리 노바(집주인 지시 LEADER-1358, 명세 UX-432): 앱 바 [노바] · 팩·대상 `cooking`·`cooking:<레시피>` · 도구 셋(레시피 찾기·읽기·장보기 넣기) ·
엔진은 요리 대상에만 도구를 싣고 장보기 넣기는 owner_said · 노바 넣기와 화면 [할 일에 n개 넣기]가 같은 줄을 만든다. 가족에게는 없다."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from moonlet_server import cooking, nova_packs
from moonlet_server.ccengine import cooking_mcp, cookingdesk, profile
from moonlet_server.ccengine.backends import opencode
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.models import Role, RolePermission
from moonlet_server.rc_local import create_rc_local_app
from moonlet_server.ui import store

from cooking_fixtures import FakeAi, wait_idle
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_cooking import action, book, screen
from test_ui import walk
from test_ui_snapshot import UI

FAMILY = "family@example.com"
TOKEN = "t" * 20
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def ai(client):  # noqa: F811
    fake = FakeAi()
    client.app.state.cooking_ai = fake
    return fake


def _jang(client, owner) -> int:  # noqa: F811
    screen(client, owner, "cooking")
    r = action(client, owner, "cooking/add", "submit", form={"text": "장조림"})
    assert r.status_code == 200, r.text
    wait_idle()
    return book(client)["소고기 장조림"][0]


def _family_with_cooking(client, owner):  # noqa: F811
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    with client.app.state.db.open() as s:
        crew = s.get(Role, "crew")
        crew.permissions.append(RolePermission(permission_key="cooking"))
        s.commit()
    return login(client, FAMILY)


def _nova(actions):
    return [a for a in actions or [] if a.get("glyph") == "nova"]


def _checklist(client):  # noqa: F811
    with client.app.state.db.open() as s:
        return [(r.id, {k: r.data[k] for k in ("text", "memo", "done")}) for r in store.records(s, cooking.CHECKLIST)]


# ── 1. 앱 바 [노바] ──


def test_app_bar_nova_owner_only_new_chat(client, ai):  # noqa: F811
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    home = screen(client, owner, "cooking")
    [a] = home["actions"]  # ⋮ 없는 화면 — 노바가 맨 오른쪽(혼자)
    assert a["glyph"] == "nova" and a["description"] == "노바에게 묻기"
    assert a["action"]["route"] == "chat/new" and a["action"]["params"] == {"scope": "nova", "target": "cooking"}
    recipe = screen(client, owner, "cooking/recipe", id=str(rid))
    nova, more = recipe["actions"]  # ⋮ 바로 왼쪽
    assert nova["glyph"] == "nova" and nova["action"]["params"] == {"scope": "nova", "target": f"cooking:{rid}"}
    assert more["description"] == "메뉴"
    # 넣기·고치기·냉장고 화면은 그대로(달지 않음)
    for route, params in (("cooking/add", {}), ("cooking/edit", {"id": str(rid)}), ("cooking/fridge/new", {})):
        assert not _nova(screen(client, owner, route, **params).get("actions")), route
    # 노바 문양을 못 그리는 옛 앱엔 없다
    old = client.post("/api/ui/screen", json={"route": "cooking", "params": {}}, headers=owner | {"X-Moonlet-UI": "33"}).json()
    assert not _nova(old.get("actions"))
    # 요리 메뉴가 역할로 켜진 가족에게도 없다
    fam = _family_with_cooking(client, owner)
    assert not _nova(screen(client, fam, "cooking").get("actions"))
    assert [a["description"] for a in screen(client, fam, "cooking/recipe", id=str(rid))["actions"]] == ["메뉴"]


# ── 2. 팩·대상 ──


def test_pack_targets_and_tools_match_engine():
    p = nova_packs.pack(f"{nova_packs.COOKING}:5")
    assert p is nova_packs.PACKS["cooking"] and p.label == "요리"
    assert p.greeting == "레시피를 찾고 장보기를 맡겨요. 넣기 전에 먼저 보여 주고 물어봐요."
    assert nova_packs.greeting(p).endswith(nova_packs.NOTE)
    assert nova_packs.COOKING_TOOLS == profile.COOKING_TOOLS == cooking_mcp.TOOLS
    assert p.tools == nova_packs.COOKING_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
    assert "cooking" not in nova_packs.GUEST_PACKS
    for words in ("1. 이대로 · 2. 다르게 · 3. 그만", "owner_said", "read_recipe", "add_shopping", "memo: 장보기 · 김치찌개", "레시피 고치기"):
        assert words in p.prompt, words
    assert nova_packs.parse_cooking("cooking") is None and nova_packs.parse_cooking("cooking:12") == 12
    assert profile.cooking_allowed("nova", "cooking") and profile.cooking_allowed("nova", "cooking:12")
    for bad in ("cookin", "cooking:", "cooking:x", "cooking:1:2", "cooking:１", "people:u1", "calc"):
        assert nova_packs.parse_cooking(bad) is False, bad
        assert not profile.cooking_allowed("nova", bad), bad
    assert not profile.cooking_allowed("griffin", "cooking") and not profile.cooking_allowed("tf_module", "cooking:1")


def test_nova_chat_doors_owner_only(client, ai):  # noqa: F811
    from moonlet_server import nova
    from moonlet_server.models import User
    from moonlet_server.ui.registry import UiContext
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    for target in ("cooking", f"cooking:{rid}"):
        r = client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=owner)
        assert r.status_code == 200, r.text
        assert r.json()["subtitle"] == "요리" and r.json()["greeting"]["note"].startswith("레시피를 찾고 장보기를 맡겨요")
    for target in (f"cooking:{rid + 99}", "cooking:x"):
        assert client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=owner).status_code in (400, 403), target
    # 레시피에서 연 대화는 '이 레시피' 맥락이 있다
    with client.app.state.db.open() as s:
        user = s.scalar(select(User).where(User.is_owner.is_(True)))
        ctx = UiContext(user=user, session=s, route="admin.cc/new", params={}, app=client.app)
        p = nova.resolve(ctx, f"cooking:{rid}")
        h = nova.harness(p, ctx)
    assert f"id {rid} 「소고기 장조림」" in p.prompt and p.menu == f"cooking:{rid}"
    assert h["tools"] == list(nova_packs.COOKING_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)
    # 가족은 요리 메뉴가 켜져 있어도 노바를 못 연다
    fam = _family_with_cooking(client, owner)
    for target in ("cooking", f"cooking:{rid}"):
        assert client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=fam).status_code == 403, target


def test_sdui_nova_new_from_cooking(client, ai):  # noqa: F811
    """앱에 노바 대화 화면을 등록하지 않은 메뉴(서버만): [노바] `chat/new`는 SDUI 노바 새 대화(레포 칩 없음)를 그리고 보내기는 그 대상으로."""
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    for target in ("cooking", f"cooking:{rid}"):
        r = client.post("/api/ui/screen", json={"route": "chat/new", "params": {"scope": "nova", "target": target}}, headers=owner | UI)
        assert r.status_code == 200, r.text
        page = r.json()
        assert page["title"] == "노바" and "요리" in page.get("subtitle", "")
        assert not [n for n in walk(page) if n.get("type") == "chips" and n.get("id") in ("r", "repo")]
        assert (page["composer"]["send"]["name"], page["composer"]["send"]["args"]) == ("start", {"scope": "nova", "target": target})


# ── 3. 도구(서버) ──


def test_find_and_read_scale_like_servings_chip(client, ai):  # noqa: F811
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    with client.app.state.db.open() as s:
        found = cooking.nova(s, 1, "find_recipes", {"query": "장조림"})
        assert [x["name"] for x in found["recipes"]] == ["소고기 장조림"] and found["recipes"][0]["this_week"] is False
        assert [x["id"] for x in cooking.nova(s, 1, "find_recipes", {"query": "메추리알 소고기"})["recipes"]] == [rid]  # 재료로도
        assert cooking.nova(s, 1, "find_recipes", {"query": "김치"})["recipes"] == []
        assert len(cooking.nova(s, 1, "find_recipes", {})["recipes"]) == 2  # 장조림 + 옮긴 바질페스토
        got = cooking.nova(s, 1, "read_recipe", {"id": rid, "servings": 8})
        assert cooking.nova(s, 1, "read_recipe", {"id": rid + 99})["ok"] is False
        assert cooking.nova(s, 1, "read_recipe", {"id": rid, "servings": 0})["ok"] is False
    assert got["servings"] == "8" and got["base_servings"] == "4" and got["memo"] == "장보기 · 소고기 장조림"
    # 화면 8인분 칩과 같은 양
    action(client, owner, "cooking/recipe", "serve", params={"id": str(rid)}, form={"servings": "8"})
    page = screen(client, owner, "cooking/recipe", id=str(rid))
    shown = {r["headline"]: r["trailing"]["text"] for r in walk(page["body"]) if r.get("type") == "list_item" and r.get("trailing", {}).get("type") == "text"}
    assert {x["name"]: x["amount"] for x in got["ingredients"]} == shown
    assert got["ingredients"][0]["line"] == f"소고기 (홍두깨) {shown['소고기 (홍두깨)']}"


def test_add_shopping_same_lines_as_button(client, ai):  # noqa: F811
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    page = screen(client, owner, "cooking/recipe", id=str(rid))
    a6 = next(n for n in walk(page["body"]) if n.get("type") == "button" and n["label"] == "이번 주에 해 먹기")["action"]
    boxes = [n["id"] for n in walk(a6["body"]) if n.get("type") == "checkbox"]
    form = {b: b in ("buy0:0", "buy0:2") for b in boxes}
    assert action(client, owner, "cooking/recipe", "shop", params={"id": str(rid)}, args={"gen": 0}, form=form).status_code == 200
    by_button = _checklist(client)
    names = [book(client)["소고기 장조림"][1]["ingredients"][j]["name"] for j in (0, 2)]
    with client.app.state.db.open() as s:
        got = cooking.nova(s, 1, "add_shopping", {"id": rid, "names": names, "owner_said": "1"})
    assert got["ok"] and got["added"] == 2 and got["memo"] == "장보기 · 소고기 장조림"
    by_nova = _checklist(client)[len(by_button):]
    assert [d for _, d in by_nova] == [d for _, d in by_button]  # text·memo·done 같다
    assert got["lines"] == [d["text"] for _, d in by_nova]
    plan = book(client)["소고기 장조림"][1]["plan"]
    assert plan["items"] == [i for i, _ in by_button] + [i for i, _ in by_nova]  # 이번 주에 해 먹을 것 — 둘 다 이어 붙는다
    home = screen(client, owner, "cooking")
    assert any(n.get("headline") == "소고기 장조림" and n.get("supporting") == "장보기 4개 남음 · 할 일에 있음" for n in walk(home["body"]))
    # 레시피 밖 물건·빈 목록은 넣지 않는다
    with client.app.state.db.open() as s:
        bad = cooking.nova(s, 1, "add_shopping", {"id": rid, "names": [names[0], "우유"], "owner_said": "1"})
        assert bad["ok"] is False and "우유" in bad["error"] and "레시피 밖" in bad["error"]
        assert cooking.nova(s, 1, "add_shopping", {"id": rid, "names": [], "owner_said": "1"})["ok"] is False
        assert cooking.nova(s, 1, "save_recipe", {"id": rid})["ok"] is False  # 고치기 도구는 없다
    assert len(_checklist(client)) == 4


def test_local_window_add_shopping_scaled(client, ai):  # noqa: F811
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    local = TestClient(create_rc_local_app(client.app, TOKEN))
    read = local.post("/cooking/read_recipe", json={"target": f"cooking:{rid}", "args": {"id": rid, "servings": 2}}, headers=AUTH).json()["data"]
    first = read["ingredients"][0]
    got = local.post("/cooking/add_shopping", json={"target": "cooking", "args": {"id": rid, "servings": 2, "names": [first["name"]],
                                                                                  "owner_said": "1"}}, headers=AUTH).json()["data"]
    assert got["ok"] and got["lines"] == [first["line"]] and first["line"] == "소고기 (홍두깨) 300g"
    todo = screen(client, owner, "checklist")
    assert any(n.get("headline") == "소고기 (홍두깨) 300g" and n.get("supporting", "").startswith("장보기 · 소고기 장조림")
               for n in walk(todo["body"]))
    assert local.post("/cooking/find_recipes", json={"target": "people:u1", "args": {}}, headers=AUTH).json()["data"]["ok"] is False


# ── 4. 엔진 ──


def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def test_engine_allows_cooking_tools_only_for_cooking_targets(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    for target in ("cooking", "cooking:5"):
        assert e._check_harness(_h(home, profile.COOKING_TOOLS), "nova", target)["tools"] == list(profile.COOKING_TOOLS)
    for scope, target in (("nova", "admin.cc"), ("nova", "people:u1"), ("nova", "calc"), ("nova", "cooking:x"), ("griffin", "cooking"),
                          ("tf_module", "cooking")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, profile.COOKING_TOOLS[-1:]), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    p = profile.of("nova").with_harness(e._check_harness(_h(home, nova_packs.pack("cooking").tools), "nova", "cooking"), {})
    assert p.servers() == ("moonlet_tf", "moonlet_share", "moonlet_cooking", "moonlet_ui") and p.env == profile.MCP_ENV
    assert e.engine_servers(("moonlet_cooking",))["moonlet_cooking"]["args"] == ["-m", "moonlet_server.ccengine.cooking_mcp"]
    # OpenCode 백엔드가 `moonlet_cooking_add_shopping`을 엔진 도구 이름으로 읽는다(긴 이름 먼저)
    assert opencode.ENGINE_SERVERS.index("moonlet_cooking") < opencode.ENGINE_SERVERS.index("moonlet")


def test_engine_hook_checks_target_and_owner_said(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None):
        calls.append((method, path, body))
        return {"ok": True, "data": {"ok": True, "recipes": []}}

    monkeypatch.setattr(cookingdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="cooking:3")["id"]
    assert asyncio.run(cookingdesk.call(e, sid, 1, "find_recipes", {})) == {"ok": True, "recipes": []}
    assert calls == [("POST", "/cooking/find_recipes", {"target": "cooking:3", "args": {}})]
    args = {"id": 3, "names": ["대파"]}
    for said in ("", "이대로 넣어"):  # 없음 · 대화에 없는 말 → 서버에 안 감
        got = asyncio.run(cookingdesk.call(e, sid, 1, "add_shopping", {**args, "owner_said": said}))
        assert got["ok"] is False and "owner_said" in got["error"]
    assert len(calls) == 1
    e.store.add_event(sid, None, "user", {"text": "김치찌개 장보기 넣어 줘"})
    e.store.add_event(sid, None, "user", {"text": "1"})
    assert asyncio.run(cookingdesk.call(e, sid, 1, "add_shopping", {**args, "owner_said": "1"}))["ok"]
    assert calls[-1][1] == "/cooking/add_shopping"
    for scope, target in (("griffin", ""), ("nova", "calc"), ("nova", "people:u1"), ("tf_module", "cooking")):
        other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope=scope, target=target)["id"]
        assert asyncio.run(cookingdesk.call(e, other, 1, "find_recipes", {}))["ok"] is False, (scope, target)
        e.store.add_event(other, None, "user", {"text": "1"})
        assert asyncio.run(cookingdesk.call(e, other, 1, "add_shopping", {**args, "owner_said": "1"}))["ok"] is False
    assert len(calls) == 2
    assert asyncio.run(cookingdesk.call(e, sid, 1, "save_recipe", {}))["ok"] is False


def test_mcp_server_relays_tools(monkeypatch):
    seen = []
    monkeypatch.setattr(cooking_mcp, "_post", lambda path, body, env: seen.append((path, body)) or {"ok": True})
    listed = cooking_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert tuple(t["name"] for t in listed) == cooking_mcp.OPS == ("find_recipes", "read_recipe", "add_shopping")
    assert all("owner_said" in t["inputSchema"]["required"] for t in listed if t["name"] in cooking_mcp.WRITE_OPS)
    cooking_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "read_recipe", "arguments": {"id": 1}}}, {})
    assert seen == [("/v1/hook/cooking", {"op": "read_recipe", "args": {"id": 1}})]
    assert cooking_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "save_recipe"}}, {})["error"]["code"] == -32602
