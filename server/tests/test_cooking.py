"""요리(집주인 지시 LEADER-1343, 화면 UX-422 · 결정 LEADER-1345 안 A): 메뉴·권한 · 옛 레시피북 옮기기 · 넣기(글·유튜브·사진) ·
양 바꾸기(인분·재료 하나는 코드, 둘은 AI) · 장보기('할 일') · 냉장고 찾기 · 썸네일 링크. AI는 가짜(cooking_fixtures.FakeAi)."""

import json

import pytest

from moonlet_server import cooking
from moonlet_server.ui import store
from moonlet_server.ui.screens import cooking as ui

from cooking_fixtures import PNG, FakeAi, wait_idle
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ui import walk
from test_ui_snapshot import UI


def screen(client, headers, route, **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | UI)
    assert r.status_code == 200, r.text
    return r.json()


def action(client, headers, route, name, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=headers | UI)


@pytest.fixture
def ai(client):
    fake = FakeAi()
    client.app.state.cooking_ai = fake
    return fake


def rows(page):
    return [n for n in walk(page["body"]) if n.get("type") == "list_item"]


def texts(page):
    return [n.get("text") for n in walk(page) if n.get("type") == "text"]


def book(client):
    with client.app.state.db.open() as s:
        return {r.data.get("name") or f"#{r.id}": (r.id, dict(r.data)) for r in store.records(s, cooking.COLLECTION)}


def add(client, owner, **form):
    r = action(client, owner, "cooking/add", "submit", form=form)
    assert r.status_code == 200, r.text
    assert r.json()["effects"] == [{"type": "back"}]  # 기다리는 화면 없이 A1로
    wait_idle()


# ---- 메뉴·권한 ----


def test_menu_after_stock_in_life_group_captain_only(client):
    owner = login(client, OWNER)
    menus = client.get("/api/me", headers=owner).json()["menus"]
    keys = [m["key"] for m in menus]
    item = next(m for m in menus if m["key"] == "cooking")
    assert item["title"] == "요리" and item["group_title"] == "생활" and keys.index("cooking") == keys.index("people") + 1  # 주식·생일 다음
    assert item["icon"]  # restaurant — 렌더러가 그리는 경로째
    assert not item.get("pin")  # 하단 탭에 더하지 않는다
    client.post("/api/admin/members", json={"email": "crew@example.com", "role_key": "crew"}, headers=owner)
    crew = login(client, "crew@example.com")
    assert "cooking" not in [m["key"] for m in client.get("/api/me", headers=crew).json()["menus"]]
    assert client.post("/api/ui/screen", json={"route": "cooking", "params": {}}, headers=crew | UI).status_code == 403
    assert "cooking" in [p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()]  # '역할' 스위치(UP-395 3)
    roles = {r["key"]: r for r in client.get("/api/admin/roles", headers=owner).json()}
    assert "cooking" in roles["captain"]["permissions"] and "cooking" not in roles["crew"]["permissions"]


def test_pesto_moved_once_on_owner_first_open(client, ai):
    owner = login(client, OWNER)
    page = screen(client, owner, "cooking")
    screen(client, owner, "cooking")
    [pesto] = [d for name, (_, d) in book(client).items() if name.startswith("만능 바질페스토")]
    assert pesto["url"] == "https://youtu.be/x41MVZ3pDz4" and len(pesto["ingredients"]) == 8 and len(pesto["steps"]) == 5
    assert [r["headline"] for r in rows(page)] == ["만능 바질페스토 (캐슈넛 버전)"]
    assert any(n.get("title") == "레시피북 · 1" for n in walk(page["body"]))
    assert page["fab"]["label"] == "넣기" and page["fab"]["action"]["type"] == "sheet"
    a2 = page["fab"]["action"]
    assert [r["headline"] for r in rows({"body": a2["body"]})] == ["레시피 넣기", "냉장고 사진으로 메뉴 찾기"]
    assert "🧊" not in json.dumps(a2, ensure_ascii=False) and "📖" not in json.dumps(a2, ensure_ascii=False)
    assert [a["glyph"] for a in page["actions"]] == ["nova"]  # ⋮ 없음, 노바만(LEADER-1358 — test_cooking_nova)


# ---- 넣기 ----


def test_add_text_then_ready_row(client, ai):
    owner = login(client, OWNER)
    screen(client, owner, "cooking")
    add(client, owner, text="소고기 장조림: 소고기 600g, 돼지고기 400g, 간장 150ml …")
    _, d = book(client)["소고기 장조림"]
    assert d["status"] == "ready" and d["source"] == "text" and d["servings"] == 4 and len(d["ingredients"]) == 8
    page = screen(client, owner, "cooking")
    assert rows(page)[0]["headline"] == "소고기 장조림"  # 최근 넣은 것이 위
    assert rows(page)[0]["supporting"] == "4인분 · 재료 8개 · 글"
    assert [c[0] for c in ai.calls] == ["parse"]


def test_add_youtube_uses_transcript(client, ai, monkeypatch):
    owner = login(client, OWNER)
    seen = []
    monkeypatch.setattr(cooking, "youtube_text", lambda url, script: seen.append(url) or "제목: 장조림\n자막: 소고기 600g …")
    add(client, owner, text="https://youtu.be/x41MVZ3pDz4")
    _, d = book(client)["소고기 장조림"]
    assert seen == ["https://youtu.be/x41MVZ3pDz4"] and d["source"] == "youtube" and d["url"] == "https://youtu.be/x41MVZ3pDz4"
    assert "자막: 소고기" in ai.calls[0][1]


def test_add_photo_upload_goes_to_ai_as_image(client, ai):
    owner = login(client, OWNER)
    r = action(client, owner, "cooking/add", "upload", form={"photos": [{"name": "recipe.png", "mime": "image/png", "data": PNG}]})
    assert r.status_code == 200, r.text
    [att] = r.json()["effects"]
    assert att["type"] == "attached" and att["id"] == "photos"
    add(client, owner, text="", photos=[{"name": "recipe.png", "file_id": att["file_id"]}])
    _, d = book(client)["소고기 장조림"]
    assert d["source"] == "photo" and ai.calls == [("parse", ai.calls[0][1], 1)]
    assert not list((cooking.root(client.app.state.settings) / "jobs").glob("r*/*"))  # 정리가 끝나면 맡긴 사진은 지운다


def test_failed_row_then_retry(client, ai):
    owner = login(client, OWNER)
    ai.fail.add("parse")
    add(client, owner, text="장조림")
    page = screen(client, owner, "cooking")
    [row] = [r for r in rows(page) if "레시피" in r["headline"] and r.get("action", {}).get("name") == "retry"]
    assert row["supporting"].startswith("정리하지 못했어요 — 눌러서 다시")
    ai.fail.clear()
    assert action(client, owner, "cooking", "retry", args={"id": row["action"]["args"]["id"]}).status_code == 200
    wait_idle()
    assert book(client)["소고기 장조림"][1]["status"] == "ready"


def test_not_a_recipe_and_empty_input(client, ai):
    owner = login(client, OWNER)
    assert action(client, owner, "cooking/add", "submit", form={"text": ""}).status_code == 400
    add(client, owner, text="레시피 아님 — 오늘 날씨")
    [(_, d)] = [v for v in book(client).values() if v[1].get("status") == "failed"]
    assert d["error"] == "레시피가 아니에요"


# ---- 양 바꾸기 ----


def _jang(client, owner):
    add(client, owner, text="장조림")
    return str(book(client)["소고기 장조림"][0])


def _amounts(page):
    return {r["headline"]: r["trailing"]["text"] for r in rows(page) if r.get("trailing", {}).get("type") == "text"}


def test_servings_chip_scales_by_code(client, ai):
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    page = screen(client, owner, "cooking/recipe", id=rid)
    chip = next(n for n in walk(page["body"]) if n.get("type") == "chips")
    assert [o["label"] for o in chip["options"]] == ["2인분", "4인분", "6인분", "8인분"] and chip["value"] == "4"
    assert "글 · 1시간 · 레시피는 4인분 기준" in texts(page)
    r = action(client, owner, "cooking/recipe", "serve", params={"id": rid}, form={"servings": "8"})
    page = [e for e in r.json()["effects"] if e["type"] == "render"][0]["screen"]
    a = _amounts(page)
    assert a["소고기 (홍두깨)"] == "1.2kg" and a["간장"] == "300ml" and a["후추"] == "약간"
    assert not any("바꾼 양" in (t or "") for t in texts(page))  # 인분 칩만이면 띠 없음
    changed = next(r for r in rows(page) if r["headline"] == "간장")["trailing"]
    assert changed["color"] == "accent" and changed["font_weight"] == "bold"
    assert [c[0] for c in ai.calls] == ["parse"]  # AI 0회


def test_one_ingredient_by_code_two_by_ai(client, ai):
    """#401 '소고기 1.3 돼지고기 0.7키로': 하나만 적으면 비례(AI 0회), 둘이면 AI 한 번 + 바꾼 양 띠 "(AI)"."""
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    page = screen(client, owner, "cooking/recipe", id=rid)
    a5 = next(r for r in rows(page) if r["headline"] == "소고기 (홍두깨)")["action"]
    assert a5["type"] == "sheet" and a5["title"] == "소고기 (홍두깨) — 가진 양"
    assert {n["id"] for n in walk(a5["body"]) if n.get("type") == "text_field"} >= {"have0:0", "have0:1"}  # 시트를 닫지 않고 둘 이상
    r = action(client, owner, "cooking/recipe", "fit", params={"id": rid}, args={"row": 0}, form={"have0:0": "1.2kg"})
    page = [e for e in r.json()["effects"] if e["type"] == "render"][0]["screen"]
    assert _amounts(page)["돼지고기 (앞다리)"] == "800g"
    assert any(t.startswith("바꾼 양: 소고기 (홍두깨) 1.2kg → 다른 재료도 같은 비율로") for t in texts(page) if t)
    assert [c[0] for c in ai.calls] == ["parse"]
    r = action(client, owner, "cooking/recipe", "fit", params={"id": rid}, args={"row": 0}, form={"have0:0": "1.3kg", "have0:1": "0.7kg"})
    page = [e for e in r.json()["effects"] if e["type"] == "render"][0]["screen"]
    a = _amounts(page)
    assert a["소고기 (홍두깨)"] == "1.3kg" and a["돼지고기 (앞다리)"] == "700g" and a["간장"] == "300ml"
    assert any("양념도 맞춰 바꿨어요 (AI)" in t for t in texts(page) if t)
    assert [c[0] for c in ai.calls] == ["parse", "fit"]
    menu = page["actions"][-1]["action"]
    assert [r["headline"] for r in rows({"body": menu["body"]})] == ["고치기", "이 양으로 저장", "지우기"]
    # 저장 전에는 레시피 그대로, 저장하면 남는다
    assert book(client)["소고기 장조림"][1]["ingredients"][0]["qty"] == 600
    action(client, owner, "cooking/recipe", "save_amounts", params={"id": rid})
    assert book(client)["소고기 장조림"][1]["ingredients"][0]["qty"] == 1300
    assert action(client, owner, "cooking/recipe", "fit", params={"id": rid}, args={"row": 0}, form={"have0:0": "많이"}).status_code == 400


# ---- 장보기 ----


def test_shop_into_checklist_and_week_section(client, ai):
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    page = screen(client, owner, "cooking/recipe", id=rid)
    a6 = next(n for n in walk(page["body"]) if n.get("type") == "button" and n["label"] == "이번 주에 해 먹기")["action"]
    boxes = [n for n in walk(a6["body"]) if n.get("type") == "checkbox"]
    assert a6["title"] == "할 일에 넣을 재료" and len(boxes) == 8 and all(b["value"] for b in boxes)  # 처음엔 모두 체크
    form = {b["id"]: b["id"] != "buy0:7" for b in boxes}  # 후추 빼기
    r = action(client, owner, "cooking/recipe", "shop", params={"id": rid}, args={"gen": 0}, form=form)
    assert r.json()["effects"][0] == {"type": "toast", "message": "할 일에 7개 넣었어요"}
    todo = screen(client, owner, "checklist")
    sub = {r["headline"]: r["supporting"] for r in rows(todo)}
    assert sub["소고기 (홍두깨) 600g"].startswith("장보기 · 소고기 장조림 · ") and len(sub) == 7
    home = screen(client, owner, "cooking")
    assert any(n.get("title") == "이번 주에 해 먹을 것" for n in walk(home["body"]))
    assert rows(home)[0]["supporting"] == "장보기 7개 남음 · 할 일에 있음"
    # 하나 끝내면 남은 수가 준다
    first = next(r for r in rows(todo) if r["headline"] == "소고기 (홍두깨) 600g")
    action(client, owner, "checklist", "toggle", args={"id": first["action"]["params"]["id"]}, form={f"done:{first['action']['params']['id']}": True})
    assert rows(screen(client, owner, "cooking"))[0]["supporting"] == "장보기 6개 남음 · 할 일에 있음"


def test_fridge_photo_unchecks_in_sheet(client, ai):
    owner = login(client, OWNER)
    rid = _jang(client, owner)
    ai.have = [0, 2]
    form = {f"buy0:{j}": True for j in range(8)} | {"fridge0": [{"name": "f.png", "mime": "image/png", "data": PNG}]}
    r = action(client, owner, "cooking/recipe", "uncheck", params={"id": rid}, args={"gen": 0}, form=form)
    toast, sheet = r.json()["effects"]
    assert toast["message"] == "사진에서 2개를 찾아 체크를 뺐어요" and sheet["type"] == "sheet"
    vals = {n["id"]: n["value"] for n in walk(sheet["body"]) if n.get("type") == "checkbox"}
    assert vals["buy1:0"] is False and vals["buy1:2"] is False and vals["buy1:1"] is True  # 새 판 id(앱 폼의 옛 값과 섞이지 않게)
    assert any(n.get("label") == "할 일에 6개 넣기" for n in walk(sheet["body"]))
    r = action(client, owner, "cooking/recipe", "uncheck", params={"id": rid}, args={"gen": 1}, form={})
    assert r.json()["effects"][0]["message"] == "먼저 냉장고 사진을 골라 주세요"


# ---- 냉장고 ----


def test_fridge_flow_and_thumbnail(client, ai):
    owner = login(client, OWNER)
    screen(client, owner, "cooking")
    _jang(client, owner)
    assert action(client, owner, "cooking/fridge/new", "submit", form={"text": "점심"}).status_code == 400  # 사진 필수
    r = action(client, owner, "cooking/fridge/new", "submit", form={"text": "점심", "photos": [{"name": "f.png", "mime": "image/png", "data": PNG}]})
    back, nav = r.json()["effects"]
    assert nav["route"] == "cooking/fridge"
    wait_idle()
    page = screen(client, owner, "cooking/fridge", j=nav["params"]["j"])
    sections = [n["title"] for n in walk(page["body"]) if n.get("type") == "section"]
    assert sections == ["레시피북에서 — 지금 바로 되는 것", "레시피북에서 — 조금만 사면 되는 것", "새 메뉴 추천(AI)"]
    assert any(t.startswith("찍은 사진에서 찾은 재료 7개 · 달걀, 양파") for t in texts(page) if t)
    sub = {r["headline"]: r["supporting"] for r in rows(page)}
    assert sub["만능 바질페스토 (캐슈넛 버전)"] == "재료 8/8 있음" and sub["소고기 장조림"] == "모자람: 꽈리고추, 메추리알"
    assert "점심" in ai.calls[-1][1] and ai.calls[-1][2] == 1
    img = next(n for n in walk(page["body"]) if n.get("type") == "image")
    assert client.get(img["url"]).status_code == 200
    assert client.get(img["url"].replace("sig=", "sig=0")).status_code == 403
    # 새 메뉴 → A4(⋮ 레시피북에 넣기)
    new = next(r for r in rows(page) if r["headline"] == "김치 두부조림")
    a4 = screen(client, owner, "cooking/recipe", **new["action"]["params"])
    assert [r["headline"] for r in rows({"body": a4["actions"][-1]["action"]["body"]})] == ["레시피북에 넣기"]
    action(client, owner, "cooking/recipe", "save_draft", params=new["action"]["params"])
    assert "김치 두부조림" in book(client)


# ---- 양 글 ----


@pytest.mark.parametrize("value,want", [("1.3kg", (1.3, "kg")), ("3/4큰술", (0.75, "큰술")), ("1 1/2컵", (1.5, "컵")), ("300", (300.0, "")),
                                        ("약간", (None, "약간")), ("약 3컵", (3.0, "컵"))])
def test_parse_amount(value, want):
    assert cooking.parse_amount(value) == want


def test_fmt_and_units():
    assert [cooking.fmt_qty(x, "큰술") for x in (0.75, 1.5, 2, 12.5, 1300, 0.1)] == ["3/4", "1 1/2", "2", "12.5", "1300", "0.1"]
    assert cooking.fmt_qty(1.3, "kg") == "1.3" and cooking.fmt_qty(1.5, "kg") == "1.5" and cooking.fmt_qty(1.3, "큰술") == "1.3"
    assert cooking.amount_text({"qty": 1300, "unit": "g"}) == "1.3kg"
    assert cooking.factor_for({"name": "소고기", "qty": 600, "unit": "g"}, "1.2kg") == 2
    with pytest.raises(cooking.CookError):
        cooking.factor_for({"name": "소고기", "qty": 600, "unit": "g"}, "2개")


def test_photo_claude_sends_image_block(tmp_path):
    """사진은 도구 없이 stream-json 입력의 그림 조각으로(--tools ""는 그대로)."""
    cli = cooking._PhotoClaude("claude", photos=[("image/png", PNG)])
    argv, line, _ = cli.command(tmp_path, tmp_path, "sonnet", "sys", "글", "")
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--input-format") + 1] == "stream-json"
    assert argv[argv.index("--output-format") + 1] == "stream-json" and "--verbose" in argv
    msg = json.loads(line)["message"]["content"]
    assert msg[0]["type"] == "image" and msg[-1] == {"type": "text", "text": "글"}
    out = "\n".join([json.dumps({"type": "system"}), json.dumps({"type": "result", "result": '{"a": 1}', "usage": {}, "modelUsage": {"x": {}}})])
    assert cli.read(0, out, "", tmp_path)["text"] == '{"a": 1}'
