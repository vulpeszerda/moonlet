"""부동산 계산기 노바(집주인 지시 LEADER-1047, 화면 UX-302): 세 화면 앱 바 [노바] · 계산기 노바 팩 · 공통 계산 도구 셋.

- 서버: 앱 바 [노바](집주인 + 렌더러 34만) · 팩·대상(`calc`·`calc:<slug>`)·맥락 · 빈 화면 안내(tf 도구 없는 팩은 tf 줄 없음) ·
  로컬 창구 `/calc/*`(41종 모두 칸 설명, 노바 계산 요청 = 손 계산 요청, 결과·입력이 화면에 남음) · 대화 블록 navigate 허용.
- 엔진: 계산 도구는 노바 계산기 대상에만(하네스 한도) · 훅이 세션 대상을 보고 서버 로컬 창구로 넘긴다 · MCP 도구 이름 = 서버 팩.
"""

import asyncio
from types import SimpleNamespace

import pytest

from moonlet_server import nova_packs
from moonlet_server.calc_forms import FORMS, SECTIONS, Field, Items
from moonlet_server.ccengine import calc_mcp, calcdesk, profile
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.realcalc_spec import SPEC
from moonlet_server.ui import chat_ui
from moonlet_server.ui.screens import calc as calc_ui

from calc_fixtures import fake_realcalc
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_calc import _field, action, screen
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine
from test_nova import engine
from test_rc import call as local_call

R34 = {"X-Moonlet-UI": "34"}
R33 = {"X-Moonlet-UI": "33"}


@pytest.fixture(autouse=True)
def _fresh():
    calc_ui._FORMS.clear()
    calc_ui._RESULTS.clear()


def _ui(client, headers, route, ui, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | ui)


def _nova_target(page):
    acts = page.get("actions") or []
    assert len(acts) <= 1
    if not acts:
        return None
    (b,) = acts
    assert (b["type"], b["glyph"], b["description"]) == ("icon_button", "nova", "노바에게 묻기")
    assert b["action"]["route"] == "chat/new" and b["action"]["params"]["scope"] == "nova"
    return b["action"]["params"]["target"]


# ---- 앱 바 [노바] ------------------------------------------------------------


def test_nova_button_on_three_screens_owner_and_renderer_34_only(client):  # noqa: F811
    owner = login(client, OWNER)
    assert _nova_target(_ui(client, owner, "calc", R34).json()) == "calc"
    assert _nova_target(_ui(client, owner, "calc/form", R34, slug="acquisition").json()) == "calc:acquisition"
    # 결과가 없을 때(빈 화면)도, 있을 때도
    assert _nova_target(_ui(client, owner, "calc/result", R34, slug="acquisition").json()) == "calc:acquisition"
    with fake_realcalc():
        action(client, owner, "calc/form", "calc", params={"slug": "loan"},
               form={"amount": "30000", "rate": "4.2", "period": "360", "repayType": "pSame"})
    res = _ui(client, owner, "calc/result", R34, slug="loan").json()
    assert res["title"] == "대출이자 결과" and _nova_target(res) == "calc:loan"
    # 렌더러 33 이하 앱엔 없다(한 색 대체 그림을 보내지 않는다)
    for route, params in (("calc", {}), ("calc/form", {"slug": "loan"}), ("calc/result", {"slug": "loan"})):
        assert not _ui(client, owner, route, R33, **params).json().get("actions")


def test_nova_button_hidden_for_non_owner():
    """집주인이 아니면(가족에게 메뉴를 열어 줘도) 버튼을 뺀다 — 노바 대화 길은 집주인만."""
    ctx = SimpleNamespace(user=SimpleNamespace(is_owner=False), client_version=36)
    assert calc_ui._nova_button(ctx, "calc") is None
    assert calc_ui._nova_button(SimpleNamespace(user=SimpleNamespace(is_owner=True), client_version=36), "calc")


# ---- 팩·대상·맥락 -------------------------------------------------------------


def test_calc_pack_names_engine_tools_and_greeting_ends_with_tf_line(client):  # noqa: F811
    p = nova_packs.pack("calc")
    assert (p.menu, p.label, p.greeting) == ("calc", "부동산 계산기", "계산기 이름과 값을 말하면 대신 계산해요")
    assert p.own_tools == nova_packs.CALC_TOOLS == profile.CALC_TOOLS == calc_mcp.TOOLS  # 서버 글 = 엔진 도구 이름
    assert p.tools == nova_packs.CALC_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS  # tf 창구·파일 보내기는 모든 팩에(LEADER-1176·1304)
    assert nova_packs.pack("calc:loan") is p
    for need in ("만원", "100000", "한 번에", "기본값으로 둔 것", "출처: [부동산계산기.com](https://eznm.me/realestate)",
                 '"route": "calc/result"', '"route": "calc/form"', "check_ui", "지어내지", "moonlet_tf", "owner_said"):
        assert need in nova_packs.CALC_PROMPT, need
    # 새 대화 빈 화면: 모든 팩이 tf 도구를 실어 tf 안내 줄이 맨 끝에 붙는다(UX-352). 그리핀·브리핑 홈은 그대로
    assert nova_packs.greeting(p) == f"{p.greeting}\n{nova_packs.NOTE}"
    assert nova_packs.greeting(nova_packs.pack("news.article:1:u1")) == f"이 기사에 대해 무엇이든 물어봐요\n{nova_packs.NOTE}"
    assert nova_packs.greeting(nova_packs.pack("admin.cc")).endswith(f"\n{nova_packs.NOTE}")
    assert nova_packs.greeting(nova_packs.pack("news")).endswith(f"\n{nova_packs.NOTE}")
    owner = login(client, OWNER)
    engine(client)
    for target in ("calc", "calc:acquisition"):
        d = client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=owner).json()
        assert (d["title"], d["subtitle"], d["glyph"]) == ("노바", "부동산 계산기", "nova")
        assert d["greeting"]["note"] == f"계산기 이름과 값을 말하면 대신 계산해요\n{nova_packs.NOTE}"
        assert d["start"] == {"scope": "nova", "target": target}
    for bad in ("calc:nope", "calc:loan:x", "calc:", "calcx"):
        r = client.get("/api/cc/new", params={"scope": "nova", "target": bad}, headers=owner)
        assert r.status_code == 400 and "노바가 없는 메뉴예요" in r.text, bad


def _harness(client, owner, e, target, cid):
    r = client.post("/api/cc/sessions", json={"text": "취득세 계산해 줘", "cid": cid, "backend": "claude", "scope": "nova",
                                              "target": target}, headers=owner)
    assert r.status_code == 200, r.text
    return [c for c in e.calls if c[0] == "create_session"][-1][4]["harness"]


def test_calc_slug_context_has_last_values_and_result(client):  # noqa: F811
    owner = login(client, OWNER)
    e = engine(client)
    # 메뉴 전체 대화: 맥락 없이 팩 프롬프트만, 도구는 계산 셋 + tf 창구(LEADER-1176)
    h = _harness(client, owner, e, "calc", "c1")
    assert h["prompt"] == nova_packs.CALC_PROMPT and h["tools"] == list(nova_packs.CALC_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)
    # 계산기에서 연 대화, 아직 넣은 값 없음: 지금 연 계산기만
    p = _harness(client, owner, e, "calc:acquisition", "c2")["prompt"]
    assert "## 지금 연 계산기\n- slug: acquisition · 이름: 취득세" in p
    assert "## 이 계산기에 마지막으로 넣은 값" not in p and "## 마지막 결과 요약" not in p
    # 손으로 넣고 [계산하기] 뒤: 넣은 값 + 결과 요약(강조 행)
    with fake_realcalc():
        action(client, owner, "calc/form", "calc", params={"slug": "acquisition"},
               form={"how": "buy", "amount": "85000", "own": "one", "realEstateType": "house", "conArea": True})
    p = _harness(client, owner, e, "calc:acquisition", "c3")["prompt"]
    assert '"amount": "85000"' in p and '"conArea": true' in p
    summary = p.split("## 마지막 결과 요약")[1]
    assert "- 조건: 매매 · 85,000만원 · 1주택 · 조정대상지역" in summary and "취득세 합계" in summary
    # 가족은 노바 계산기 대화를 못 연다
    client.post("/api/admin/members", json={"email": "crew@example.com", "role_key": "captain"}, headers=owner)
    crew = login(client, "crew@example.com")
    assert client.get("/api/cc/new", params={"scope": "nova", "target": "calc"}, headers=crew).status_code in (400, 403)


# ---- 도구(서버 로컬 창구 /calc/*) ----------------------------------------------


def _local(client, op, **body):
    r = local_call(client, "POST", f"/calc/{op}", body).result(10)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] is True
    return out["data"]


def test_list_calcs_in_list_screen_order(client):  # noqa: F811
    got = _local(client, "list")["calcs"]
    assert [(c["section"], c["slug"], c["name"]) for c in got] == [(t, s, n) for t, calcs in SECTIONS for s, n in calcs]
    assert len(got) == 41
    # 토큰 없이는 안 된다(로컬 창구 공통)
    assert local_call(client, "POST", "/calc/list", {}, token="wrong-token-0123456789").result(5).status_code == 401


def _spec_required(slug):
    out = set()
    for p in SPEC[slug]["params"]:
        if p["required"]:
            out.add(p["name"])
        for f in p.get("fields") or []:
            if f["required"]:
                out.add(f"{p['name']}.{f['name']}")
    return out


@pytest.mark.parametrize("slug", sorted(FORMS))
def test_describe_every_calc(client, slug):  # noqa: F811
    d = _local(client, "describe", slug=slug)
    c = FORMS[slug]
    assert (d["slug"], d["name"]) == (slug, c.title)
    assert [f["name"] for f in d["fields"]] == [f.name for f in c.fields]
    flagged = set()
    for f, src in zip(d["fields"], c.fields):
        if isinstance(src, Items):
            assert f["kind"] == "list" and f["min"] == src.min and len(f["item_fields"]) == len(src.fields)
            flagged |= {f"{src.name}.{g['name']}" for g in f["item_fields"] if g.get("required")}
            if src.kind == "lists":  # 칸마다 값 목록(간주임대료) — API 칸 이름은 항목 칸 이름
                flagged |= {g["name"] for g in f["item_fields"] if g.get("required")}
            continue
        assert f["label"] == src.label and f["kind"] == src.kind
        if f.get("required"):
            flagged.add(src.name)
        if src.kind == "pick":
            assert [o["value"] for o in f["options"]] == [v for v, _ in src.opts] and f["default"] == src.default
        if src.kind == "money":
            assert f["unit"].startswith("만원")
        if src.when:
            assert f["shown_when"] == {"field": src.when[0], "is": list(src.when[1])}
        assert f.get("detail", False) is (not src.base)
    # API가 늘 필수로 받는 칸 중 폼에 있는 것은 모두 required로 나온다
    form_names = {f.name for f in c.fields} | {f"{i.name}.{g.name}" for i in c.fields if isinstance(i, Items) for g in i.fields} \
        | {g.name for i in c.fields if isinstance(i, Items) and i.kind == "lists" for g in i.fields}
    assert _spec_required(slug) & form_names <= flagged | {i.name for i in c.fields if isinstance(i, Items)}


def test_describe_unknown_calc(client):  # noqa: F811
    assert _local(client, "describe", slug="nope") == {"ok": False, "error": "없는 계산기예요"}


def _sample(f: Field) -> object:
    if f.kind == "pick":
        return f.default
    if f.kind == "yn":
        return f.default == "Y"
    if f.kind == "date":
        return f.example or "20250115"
    return f.example or f.default or ("가" if f.kind == "text" else "100")


def _values(slug) -> dict:
    """그 계산기의 기본값 + 기본 칸·필수 칸 예시 값(노바가 채울 꼴). 목록은 최소 개수(0이면 1개)만큼."""
    c = FORMS[slug]
    req = _spec_required(slug)
    out: dict = {}
    for f in c.fields:
        if isinstance(f, Field):
            if f.base or f.name in req:
                out[f.name] = _sample(f)
            continue
        item = {g.name: _sample(g) for g in f.fields if g.base or f"{f.name}.{g.name}" in req or g.name in req}
        if f.kind == "floors":
            item["_floors"] = ["200", "150"]
        out[f.name] = [dict(item) for _ in range(max(f.min, 1))]
    return out


def _form(values: dict) -> dict:
    """같은 값을 화면 폼 꼴(칸 id → 값)로 — 손 계산 요청."""
    form: dict = {}
    for k, v in values.items():
        if not isinstance(v, list):
            form[k] = v
            continue
        for i, it in enumerate(v):
            for name, x in it.items():
                if name == "_floors":
                    form |= {f"{k}.{i}.floor.{j}": y for j, y in enumerate(x)}
                else:
                    form[f"{k}.{i}.{name}"] = x
    return form


@pytest.mark.parametrize("slug", sorted(FORMS))
def test_nova_calculate_sends_what_manual_calculate_sends(client, slug):  # noqa: F811
    """41종 모두: 노바 calculate(값 = 폼 상태 꼴)가 API로 보내는 본문 = 같은 값으로 손 [계산하기]가 보내는 본문(외부 API는 가짜)."""
    owner = login(client, OWNER)
    values = _values(slug)
    with fake_realcalc() as by_hand:
        r = action(client, owner, "calc/form", "calc", params={"slug": slug}, form=_form(values))
    manual = r.json()["effects"][0]
    calc_ui._FORMS.clear()
    calc_ui._RESULTS.clear()
    with fake_realcalc() as by_nova:
        got = _local(client, "calculate", slug=slug, values=values)
    assert by_nova == by_hand
    if manual["type"] == "toast":  # 필수 칸 안내 등 — 같은 글로 실패
        assert got == {"ok": False, "error": manual["message"]}
        return
    assert got["ok"] is True and got["slug"] == slug and got["tables"]
    assert got["open_result"] == {"route": "calc/result", "params": {"slug": slug}}
    assert got["source"] == {"name": "부동산계산기.com", "url": "https://eznm.me/realestate"}


def test_sample_values_reach_the_api_for_most_calcs(client):  # noqa: F811
    """위 맞대기가 '둘 다 같은 안내로 실패'로만 통과하지 않게: 예시 값으로 API까지 간 계산기 수를 센다."""
    reached = []
    for slug in sorted(FORMS):
        with fake_realcalc() as sent:
            got = _local(client, "calculate", slug=slug, values=_values(slug))
        if sent and got["ok"]:
            reached.append(slug)
    assert len(reached) == 41, sorted(set(FORMS) - set(reached))


def test_nova_result_and_values_stay_for_screens(client):  # noqa: F811
    """노바 계산 뒤 [결과 자세히 보기]는 API를 다시 안 부르고 그 결과를, [계산 화면에서 고치기]는 노바가 넣은 값으로 채운 폼을 연다."""
    owner = login(client, OWNER)
    values = {"how": "buy", "amount": 100000, "own": "one", "realEstateType": "house", "conArea": "N"}
    with fake_realcalc() as sent:
        got = _local(client, "calculate", slug="acquisition", values=values)
    assert sent == [("acquisition", {"how": "buy", "amount": 100000, "own": "one", "realEstateType": "house", "areaType": "85"})]
    assert got["summary"] == "매매 · 100,000만원 · 1주택"
    rows = got["tables"][0]["rows"]
    assert (rows[-1]["label"], rows[-1]["strong"], rows[-1]["note"]) == ("취득세 합계", True, "취득세 + 지방교육세")
    assert "strong" not in rows[0] and "<" not in got["basis"]
    with fake_realcalc() as again:
        res = screen(client, owner, "calc/result", slug="acquisition").json()
    assert again == [] and res["body"][0]["text"] == "매매 · 100,000만원 · 1주택"
    form = screen(client, owner, "calc/form", slug="acquisition").json()
    assert _field(form, "amount")["value"] == "100000" and _field(form, "conArea")["value"] is False


def test_nova_calculate_rejects_unknown_fields_and_bad_shapes(client):  # noqa: F811
    with fake_realcalc() as sent:
        assert _local(client, "calculate", slug="acquisition", values={"price": 1}) == {
            "ok": False, "error": "모르는 칸: price — describe_calc의 칸 이름으로 주세요"}
        assert _local(client, "calculate", slug="loan", values={"adjust": {"serial": 1}})["ok"] is False
        assert _local(client, "calculate", slug="loan", values={"adjust": [{"nope": 1}]})["error"] == "중도상환·금리 변경 목록(adjust)에 모르는 칸: nope"
        assert _local(client, "calculate", slug="nope", values={}) == {"ok": False, "error": "없는 계산기예요"}
        # 필수 칸이 비면 API를 부르지 않고 손 계산과 같은 안내
        assert _local(client, "calculate", slug="commission", values={"dealType": "sale"}) == {"ok": False, "error": "거래금액을 적어 주세요"}
    assert sent == []


def test_chat_block_may_open_calc_screens():
    """노바 계산 답의 [결과 자세히 보기][계산 화면에서 고치기] — 대화 안 actions 블록의 navigate가 계산기 두 화면을 연다."""
    block = ('{"template": "actions", "data": {"items": ['
             '{"label": "결과 자세히 보기", "do": {"type": "navigate", "route": "calc/result", "params": {"slug": "acquisition"}}},'
             '{"label": "계산 화면에서 고치기", "do": {"type": "navigate", "route": "calc/form", "params": {"slug": "acquisition"}}}]}}')
    r = chat_ui.check(block)
    assert r.errors == [] and r.node is not None
    assert "calc/result" in str(r.node) and "calc/form" in str(r.node)
    bad = chat_ui.check('{"template": "actions", "data": {"items": [{"label": "x", "do": {"type": "navigate", "route": "admin.users"}}]}}')
    assert bad.node is None or bad.errors


# ---- 엔진 ---------------------------------------------------------------------


def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def test_engine_allows_calc_tools_only_for_calc_targets(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    for target in ("calc", "calc:acquisition"):
        assert e._check_harness(_h(home, profile.CALC_TOOLS), "nova", target)["tools"] == list(profile.CALC_TOOLS)
    for scope, target in (("nova", "admin.cc"), ("nova", "news"), ("nova", "calc:a:b"), ("nova", "calc:"), ("nova", "calcx"),
                          ("griffin", "calc"), ("tf_module", "calc")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, profile.CALC_TOOLS[:1]), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    # 계산기 대화도 셸·쓰기·주식 도구는 못 싣는다(tf 창구는 실린다 — LEADER-1176)
    for bad in ("Bash", "Write", *profile.STOCK_TOOLS[:1]):
        with pytest.raises(EngineError):
            e._check_harness(_h(home, (*profile.CALC_TOOLS, bad)), "nova", "calc")
    assert e._check_harness(_h(home, (*profile.CALC_TOOLS, *profile.TF_TOOLS)), "nova", "calc:loan")["tools"] == [*profile.CALC_TOOLS,
                                                                                                             *profile.TF_TOOLS]
    # 계산 턴은 moonlet_calc 서버와 창구 env를 받는다
    p = profile.of("nova").with_harness(e._check_harness(_h(home, profile.CALC_TOOLS), "nova", "calc:loan"), {})
    assert p.servers() == ("moonlet_calc", "moonlet_ui") and p.env == profile.MCP_ENV
    assert e.engine_servers(("moonlet_calc",))["moonlet_calc"]["args"] == ["-m", "moonlet_server.ccengine.calc_mcp"]


def test_hook_forwards_to_server_local_window_only_for_calc_sessions(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None):
        calls.append((url, method, path, body))
        return {"ok": True, "data": {"ok": True, "summary": "매매"} if path == "/calc/calculate" else {"calcs": []}}

    monkeypatch.setattr(calcdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="calc:acquisition")["id"]
    got = asyncio.run(calcdesk.call(e, sid, 1, "calculate", {"slug": "acquisition", "values": {"amount": 1}}))
    assert got == {"ok": True, "summary": "매매"}
    assert calls == [(cfg.rc_url, "POST", "/calc/calculate", {"slug": "acquisition", "values": {"amount": 1}})]
    assert asyncio.run(calcdesk.call(e, sid, 1, "list_calcs", {})) == {"ok": True, "calcs": []}
    assert asyncio.run(calcdesk.call(e, sid, 1, "rm", {}))["ok"] is False
    # 그리핀 세션·다른 노바 대상은 거절(서버에 묻지 않는다)
    n = len(calls)
    for scope, target in (("griffin", ""), ("nova", "news"), ("nova", "admin.cc")):
        other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope=scope, target=target)["id"]
        assert asyncio.run(calcdesk.call(e, other, 1, "list_calcs", {})) == {"ok": False, "error": "이 대화는 부동산 계산기를 쓸 수 없다"}
    assert len(calls) == n

    # 서버가 꺼져 있으면 노바가 전할 한 줄
    def down(*a, **k):
        raise EngineError("server_down", "Moonlet 서버 로컬 창구에 닿지 않아요: refused", 503)
    monkeypatch.setattr(calcdesk.link, "request", down)
    got = asyncio.run(calcdesk.call(e, sid, 1, "list_calcs", {}))
    assert got["ok"] is False and "로컬 창구에 닿지 않아요" in got["error"]


def test_mcp_server_relays_tools(monkeypatch):
    seen = []
    monkeypatch.setattr(calc_mcp, "_post", lambda path, body, env: seen.append((path, body)) or {"ok": True, "calcs": []})
    listed = calc_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    # 계산 셋 + 우리 집 부동산 대장 넷(DV-16923) + 기사 링크 읽기(DV-16924) — 엔진은 뒤 다섯을 `home_re` 대상에만 싣는다
    assert [t["name"] for t in listed] == ["list_calcs", "describe_calc", "calculate", "list_assets", "save_asset", "delete_asset",
                                           "save_household", "read_article"]
    out = calc_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "list_calcs", "arguments": {}}}, {})
    assert seen == [("/v1/hook/calc", {"op": "list_calcs", "args": {}})] and "isError" not in out["result"]
    assert calc_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "rm"}}, {})["error"]["code"] == -32602


def test_every_greeting_is_one_sentence_per_line():
    """새 대화 안내는 한 문장에 한 줄, 끝 마침표 없음(UX-438) — 두 문장을 한 줄로 이으면 360dp에서 줄 끝에서 섞여 접힌다."""
    packs = [*nova_packs.PACKS.values(), nova_packs.RP_HOME]
    assert len(packs) >= 11
    for p in packs:
        for line in nova_packs.greeting(p).split("\n"):
            assert line and not line.endswith("."), (p.menu, line)
            assert ". " not in line, (p.menu, line)
