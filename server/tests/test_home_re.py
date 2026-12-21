"""우리 집 부동산 1단계(집주인 지시 LEADER-1434·1435, 화면 UX-462, 메뉴 LEADER-1436 B → DV-16923).

메뉴·권한 · 빈 상태 · 대장 저장·사람마다 분리 · 대장 → 계산 입력 변환 · 조건부 세금 줄 · 결과 화면(계산기 것 그대로) ·
금액 글 · 노바(팩·엔진 도구 한도·훅·로컬 창구). 계산 API는 가짜 전송 — 응답은 DV-16923이 실제 API로 받은 것(보유세 25억 1주택,
주택임대소득세 보증금 3억·월세 150만, 양도세 7억→9.5억)을 줄인 것.
"""

import asyncio
import contextlib
import json
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

import httpx
import pytest

from moonlet_server import nova_packs, realcalc
from moonlet_server.ccengine import calc_mcp, calcdesk, profile
from moonlet_server.home_re import store
from moonlet_server.home_re.models import HomeAsset, HomeHousehold
from moonlet_server.ui.screens import calc as calc_ui
from moonlet_server.ui.screens import home_re as home_re_ui

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine
from test_nova import engine
from test_rc import call as local_call
from test_ui import walk
from test_ui_snapshot import UI

KEY = "rc-test-key-home-re-0123456789"
R34 = {"X-Moonlet-UI": "34"}


def _rows(*rows):
    return [{"적요": a, "값": b, "비고": c, **({"옵션": "font-weight:bold"} if s else {})} for a, b, c, s in rows]


BODIES = {
    "holding": {"success": True, "basis": "<p>1주택자로 공제금액 12억원을 초과하여 종합부동산세 과세 대상입니다.</p>", "data": _rows(
        ("공시지가", "2,500,000,000", "입력값", 0), ("재산세", "3,870,000", "570,000 원 + 3억원 초과금액의 0.4%", 0),
        ("도시지역분", "1,575,000", "과세표준액의 0.14%", 1), ("지방교육세", "774,000", "재산세액의 20%", 0),
        ("종합부동산세", "5,400,000", "12억 원 이하 세율 1%", 0), ("중복분 차감후", "3,996,000", "", 1),
        ("농어촌특별세", "799,200", "종합부동산세의 20%", 0), ("종부세 합산금액", "4,795,200", "종합부동산세 + 농어촌특별세", 1),
        ("총 납부액", "11,014,200", "재산세+지방교육세+도시지역분+종부세+농어촌특별세", 1))},
    "houserent": {"success": True, "basis": "", "data": _rows(
        ("기준 수입금액", "18,000,000", "간주임대료 + 월세 × 12", 0), ("과세표준", "7,000,000", "", 1),
        ("납부할 세액", "980,000", "계산 결과", 1))},
    "transfer": {"success": True, "basis": "<p>연 1회 인별 기본공제 250만원이 적용되었습니다.</p>", "data": _rows(
        ("양도차익", "250,000,000", "", 0), ("양도소득세", "58,910,000", "", 1), ("지방소득세", "5,891,000", "", 0),
        ("총 납부금액", "64,801,000", "양도소득세 + 지방소득세", 1))},
}


@contextlib.contextmanager
def fake_api(fail: str | None = None):
    """진짜 realcalc.calculate(입력·응답 다듬기)를 그대로, 전송만 가짜로. sent = [(slug, API로 간 본문)]."""
    sent: list[tuple[str, dict]] = []
    real = realcalc.calculate

    def handler(request: httpx.Request) -> httpx.Response:
        slug = request.url.path.rsplit("/", 1)[-1]
        sent.append((slug, json.loads(request.content)))
        if fail:
            return httpx.Response(200, json={"success": False, "msg": fail})
        return httpx.Response(200, json=BODIES[slug])

    async def calculate(slug, params, **_):
        return await real(slug, params, api_key=KEY, transport=httpx.MockTransport(handler))

    with mock.patch.object(realcalc, "calculate", calculate):
        yield sent


@pytest.fixture(autouse=True)
def _fresh():
    calc_ui._RESULTS.clear()


def screen(client, headers, route, ui=UI, **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | ui)
    assert r.status_code == 200, r.text
    return r.json()


def action(client, headers, route, name, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    r = client.post("/api/ui/action", json=body, headers=headers | UI)
    assert r.status_code == 200, r.text
    return r.json()


def items(page):
    return [n for n in walk(page["body"]) if n.get("type") == "list_item"]


def texts(page):
    return [n.get("text") for n in walk(page["body"]) if n.get("type") == "text"]


HOME = {"name": "반포 ○○아파트", "price": "250000", "acquired": "20180512", "use": "live", "city_area": True, "con_area": False,
        "share": "100", "one_house": True, "age": "52", "joint": False}


def save(client, owner, **form):
    return action(client, owner, "home_re/asset", "save", args={"id": form.pop("id", "")}, form={**HOME, **form})


# ---- 메뉴·권한 ----


def test_menu_in_life_after_cooking_captain_only(client):  # noqa: F811
    owner = login(client, OWNER)
    menus = client.get("/api/me", headers=owner).json()["menus"]
    keys = [m["key"] for m in menus]
    item = next(m for m in menus if m["key"] == "home_re")
    assert item["title"] == "우리 집 부동산" and item["group_title"] == "생활" and keys.index("home_re") == keys.index("cooking") + 1
    assert item["icon"] and not item.get("pin")  # apartment 경로 · 막대 고정 없음
    client.post("/api/admin/members", json={"email": "crew@example.com", "role_key": "crew"}, headers=owner)
    crew = login(client, "crew@example.com")
    assert "home_re" not in [m["key"] for m in client.get("/api/me", headers=crew).json()["menus"]]
    assert client.post("/api/ui/screen", json={"route": "home_re", "params": {}}, headers=crew | UI).status_code == 403
    roles = {r["key"]: r for r in client.get("/api/admin/roles", headers=owner).json()}
    assert "home_re" in roles["captain"]["permissions"] and "home_re" not in roles["crew"]["permissions"]


def test_empty_state_on_top_then_calc_line(client):  # noqa: F811
    owner = login(client, OWNER)
    page = screen(client, owner, "home_re")
    assert page["title"] == "우리 집 부동산" and page["bg"] == "bg_grouped"
    first = page["body"][0]
    assert first["type"] == "empty_state" and first["text"] == "내 부동산을 먼저 적어 주세요"
    assert first["button"]["label"] == "＋ 부동산 더하기" and first["button"]["action"]["route"] == "home_re/asset"
    assert "노바에게 말로 적어도 돼요" in texts(page)
    add, calc = items(page)  # 4단계 '관심 단지' 칸(DV-16926)은 부동산이 없어도 있다
    assert add["headline"] == "＋ 관심 단지 더하기"
    assert calc["headline"] == "부동산 계산기 41종" and calc["action"] == {"type": "navigate", "route": "calc", "params": {}}


# ---- 대장 저장 → 세금 ----


def test_one_home_shows_property_and_synth_lines_total_base_line_source(client):  # noqa: F811
    owner = login(client, OWNER)
    with fake_api() as sent:
        out = save(client, owner)
    assert out["effects"][0] == {"type": "back"}
    assert [s for s, _ in sent] == ["holding"]  # 임대·팔 계획이 없으니 보유세 하나만
    page = screen(client, owner, "home_re", ui=R34)
    assert page["actions"][0]["action"]["params"] == {"scope": "nova", "target": "home_re"}  # 앱 바 노바
    t = texts(page)
    assert t[0] == "1,102만원"  # 합계 = 보이는 줄 합 622+480(원 합 11,014,200을 한 번에 반올림한 1,101이 아니다, issue #1124)
    rows = items(page)
    tax = {r["headline"]: r for r in rows}
    assert tax["재산세"]["supporting"] == "7월 · 9월" and tax["재산세"]["trailing"]["text"] == "622만원"  # 11,014,200 − 4,795,200
    assert tax["종합부동산세"]["supporting"] == "12월 1~15일" and tax["종합부동산세"]["trailing"]["text"] == "480만원"
    assert "주택임대소득세" not in tax and not any(h.startswith("예상 양도소득세") for h in tax)
    assert any(x and x.startswith(f"{date.today().year}년 세법 · 개편안 반영 · ") and x.endswith(" 계산") for x in t)
    assert "출처: 부동산계산기.com" in t
    mine = tax["반포 ○○아파트"]
    assert mine["supporting"] == "공시 25억 · 거주" and mine["action"]["route"] == "home_re/asset"
    assert "＋ 부동산 더하기" in tax and tax["부동산 계산기 41종"]["action"]["route"] == "calc"
    # 순서: 세금 카드 → 출처 → 내 부동산 → 계산기 줄
    order = [n.get("title") or n.get("text") for n in page["body"] if n["type"] in ("section", "text")]
    assert order[:3] == ["우리 집 세금", "출처: 부동산계산기.com", "내 부동산"]  # 칸 제목 issue #1120
    assert not any(x and x.startswith("해마다 ") for x in t)  # 팔 계획이 없으면 나눔 줄 없음


def test_rent_and_sale_plan_add_lines(client):  # noqa: F811
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
        with client.app.state.db.open() as s:
            aid = store.assets(s, 1)[0].id
    with fake_api() as sent:
        save(client, owner, id=str(aid), deposit="30000", rent="150", sell_date="20270315", sell_price="95000", buy_price="70000")
    assert sorted(s for s, _ in sent) == ["holding", "houserent", "transfer"]
    tax = {r["headline"]: r for r in items(screen(client, owner, "home_re"))}
    assert tax["주택임대소득세"]["supporting"] == "다음 해 5월" and tax["주택임대소득세"]["trailing"]["text"] == "98만원"
    assert tax["예상 양도소득세"]["supporting"] == "2027년 5월 31일까지 예정신고"
    assert tax["예상 양도소득세"]["trailing"]["text"] == "6,480만원"
    t = texts(screen(client, owner, "home_re"))
    assert t[0] == "7,680만원"  # 11,014,200 + 980,000 + 64,801,000 = 76,795,200
    # 합계 바로 아래 나눔 줄(issue #1120): 해마다(재산세+종부세+임대소득세) + 팔 때(양도세 64,801,000).
    # 줄에 보이는 값(622+480+98)을 더한다 — 원 합 11,994,200을 한 번에 반올림한 1,199가 아니다(issue #1124).
    assert t[1] == "해마다 1,200만원 + 팔 때 6,480만원(예상)"


def test_split_line_and_head_add_shown_row_values():
    """줄마다 반올림하면 합이 1만원 어긋나는 값(issue #1124): 합계 = 해마다 + 팔 때 = 세금 줄 합."""
    # 줄마다 622·480·98만원으로 보이지만, 원 합 11,985,000을 한 번에 반올림하면 1,198만원이 된다
    lines = [{"calc": "holding", "won": 6_215_000}, {"calc": "holding", "won": 4_795_000},
             {"calc": "houserent", "won": 975_000}, {"calc": "transfer:2", "won": 64_801_000}]
    assert [store.won_text(ln["won"]) for ln in lines] == ["622만원", "480만원", "98만원", "6,480만원"]
    assert store.won_text(11_985_000) == "1,198만원"
    assert home_re_ui._split_line(lines) == "해마다 1,200만원 + 팔 때 6,480만원(예상)"
    assert home_re_ui._shown_sum(lines) == "7,680만원"


def test_tax_card_writes_over_100m_to_man_won_so_rows_add_up():
    """1억 넘는 세금도 만원까지(issue #1128): '1.2억' 대신 '1억 2,500만원' — 합계 = 해마다 + 팔 때 = 줄 합."""
    lines = [{"calc": "holding", "title": "재산세", "when": "7월 · 9월", "won": 6_220_000},
             {"calc": "holding", "title": "종합부동산세", "when": "12월 1~15일", "won": 4_800_000},
             {"calc": "houserent", "title": "주택임대소득세", "when": "다음 해 5월", "won": 980_000},
             {"calc": "transfer:2", "title": "예상 양도소득세", "when": "2027년 5월 31일까지 예정신고", "won": 125_000_000}]
    h = SimpleNamespace(taxes={"lines": lines, "complete": True}, computed_at=datetime(2026, 12, 20, 0, 0))
    card = home_re_ui._taxes(h)[1]
    shown = [c.get("text") for c in card["children"] if c["type"] == "text"]
    assert shown[:2] == ["1억 3,700만원", "해마다 1,200만원 + 팔 때 1억 2,500만원(예상)"]
    rows = {c["headline"]: c["trailing"]["text"] for c in card["children"] if c["type"] == "list_item"}
    assert rows["예상 양도소득세"] == "1억 2,500만원" and rows["재산세"] == "622만원"
    assert store.won_text(125_000_000) == "1.2억"  # 공용 표기(집값·관심 단지)는 그대로


def test_tax_won_bounds():
    w = home_re_ui._tax_won
    assert w(100_000_000) == "1억원" and w(99_990_000) == "9,999만원" and w(137_004_999) == "1억 3,700만원"
    assert w(12_000_000) == "1,200만원" and w(0) == "0원" and w(4_999) == "4,999원" and w(None) == "-"
    assert w(99_995_000) == "1억원"  # 만원으로 반올림해 1억이 되면 억 꼴
    assert w(2_050_000_000) == "20억 5,000만원"


def test_split_line_marks_side_with_failed_rows():
    lines = [{"calc": "holding", "won": 11_014_200}, {"calc": "houserent", "won": None},
             {"calc": "transfer:2", "won": 64_801_000}]
    assert home_re_ui._split_line(lines) == "해마다 1,101만원+ + 팔 때 6,480만원(예상)"
    lines[2]["won"] = None
    assert home_re_ui._split_line(lines) == "해마다 1,101만원+ + 팔 때 0원+(예상)"
    assert home_re_ui._split_line(lines[:2]) is None


def test_tax_row_opens_calc_result_screen_even_after_restart(client):  # noqa: F811
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
    row = next(r for r in items(screen(client, owner, "home_re")) if r["headline"] == "종합부동산세")
    assert row["action"] == {"type": "navigate", "route": "home_re/result", "params": {"key": "holding"}}
    calc_ui._RESULTS.clear()  # 서버를 다시 켠 것처럼 — 결과는 DB에 있다
    res = screen(client, owner, "home_re/result", **row["action"]["params"])
    assert res["title"] == "보유세 결과"
    assert any(n.get("type") == "disclosure" and n.get("title") == "계산 근거" for n in walk(res["body"]))
    assert "출처: 부동산계산기.com" in texts(res)
    labels = [n.get("text") for n in walk(res["body"]) if n.get("type") == "text"]
    assert "종부세 합산금액" in labels and "4,795,200" in labels  # 계산기 결과 표 그대로


def test_api_failure_shows_retry_rows(client):  # noqa: F811
    owner = login(client, OWNER)
    with fake_api(fail="계산 한도(1시간 500회)를 넘었어요. 잠시 뒤 다시 해 주세요"):
        out = save(client, owner)
    assert "계산 못 한 세금" in out["effects"][1]["message"]
    rows = {r["headline"]: r for r in items(screen(client, owner, "home_re"))}
    assert rows["재산세"]["trailing"]["text"] == "다시 계산" and rows["재산세"]["action"]["name"] == "recalc"
    assert "한도" in rows["재산세"]["supporting"]
    raw = json.dumps(screen(client, owner, "home_re"), ensure_ascii=False)  # 한 줄도 못 했으면 '0원 + …'을 쓰지 않는다
    assert "계산하지 못했어요" in raw and "0원 + 계산 못 한 줄" not in raw
    with fake_api():
        action(client, owner, "home_re", "recalc")
    assert items(screen(client, owner, "home_re"))[0]["trailing"]["text"] == "622만원"


def test_ledger_is_per_person_and_validated(client):  # noqa: F811
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "cap@example.com", "role_key": "captain"}, headers=owner)
    other = login(client, "cap@example.com")
    with fake_api():
        save(client, owner)
    assert screen(client, other, "home_re")["body"][0]["type"] == "empty_state"
    with client.app.state.db.open() as s:
        aid = store.assets(s, 1)[0].id
    r = client.post("/api/ui/screen", json={"route": "home_re/asset", "params": {"id": str(aid)}}, headers=other | UI)
    assert r.status_code != 200 or "없는 부동산" in r.text
    bad = client.post("/api/ui/action", json={"route": "home_re/asset", "params": {}, "action": "save", "args": {"id": ""},
                                               "form": {**HOME, "price": ""}}, headers=owner | UI)
    assert "공시가격" in bad.text
    # 지우기 → 부동산이 없으면 결과도 비운다
    with fake_api():
        action(client, owner, "home_re/asset", "delete", args={"id": aid})
    with client.app.state.db.open() as s:
        assert store.assets(s, 1) == [] and s.get(HomeHousehold, 1).taxes is None


# ---- 대장 → 계산 입력 ----


def _a(**kw):
    base = dict(id=1, owner_user_id=1, name="집", price=120000, acquired="20180512", use="live", city_area=True, con_area=False,
                share=100.0, loan=None, sell_date=None, sell_price=None, buy_price=None, deposit=None, rent=None)
    return HomeAsset(**(base | kw))


def test_to_values_maps_ledger_to_calc_inputs():
    h = HomeHousehold(owner_user_id=1, one_house=True, age=63, joint=True)
    today = date(2026, 12, 19)
    rows = [_a(), _a(id=2, name="오피스텔", use="rent", share=50.0, con_area=True, deposit=30000, rent=150,
                   sell_date="20270315", sell_price=95000, buy_price=70000)]
    v = store.to_values(rows, h, today)
    assert set(v) == {"holding", "houserent", "transfer:2"}
    hv = v["holding"][1]
    assert hv["property"] == [{"amount": 120000, "cityArea": True, "share": 100, "resident": True, "conArea": False},
                              {"amount": 120000, "cityArea": True, "share": 50, "resident": False, "conArea": True}]
    assert (hv["oneHouse"], hv["oldone"], hv["age"], hv["longone"], hv["long"], hv["jointSpecial"]) == (True, True, 63, True, 8, True)
    assert (hv["baseYear"], hv["taxReform2026"]) == (2026, True)
    assert v["houserent"][1] == {"rent": 150, "deposit": 30000, "register": False}
    tv = v["transfer:2"][1]
    assert (tv["buyAmt"], tv["sellAmt"], tv["buyDate"], tv["sellDate"], tv["own"], tv["conArea"], tv["liveYear"]) == (
        70000, 95000, "20180512", "20270315", "one", True, 0)
    assert (tv["jointOwnership"], tv["jointRate"]) == (True, 50)
    # 보낸 입력은 계산기 폼과 같은 길(to_params)로 API 칸이 된다 — 필수 칸이 빠지지 않는다
    from moonlet_server.calc_forms import FORMS
    p = calc_ui.to_params(FORMS["holding"], dict(hv))
    assert p["property"][0]["amount"] == "120000" and p["oneHouse"] is True and p["baseYear"] == "2026"
    # 1세대 1주택이 아니면 나이 60 미만·보유기간 공제 없음, 주택 수는 대장 수
    h2 = HomeHousehold(owner_user_id=1, one_house=False, age=40, joint=False)
    v2 = store.to_values(rows + [_a(id=3)], h2, today)
    assert "oldone" not in v2["holding"][1] and "longone" not in v2["holding"][1]
    assert v2["transfer:2"][1]["own"] == "more" and "jointOwnership" not in v2["transfer:2"][1]
    assert store.to_values([], h2, today) == {}


def test_texts():
    assert [store.won_text(x) for x in (0, 4_000, 12_840_000, 980_000, 2_050_000_000, 200_000_000, None)] == [
        "0원", "4,000원", "1,284만원", "98만원", "20.5억", "2억", "-"]
    assert [store.transfer_when(x) for x in ("20270315", "20271105", "20271220", None)] == [
        "2027년 5월 31일까지 예정신고", "2028년 1월 31일까지 예정신고", "2028년 2월 29일까지 예정신고", "판 달 말일부터 2개월 안 예정신고"]


# ---- 노바 ----


def test_pack_tools_match_engine_and_only_home_re_gets_ledger_tools(client, cfg, tmp_path):  # noqa: F811
    p = nova_packs.pack("home_re")
    assert p.own_tools == nova_packs.HOME_RE_TOOLS + nova_packs.CALC_TOOLS
    assert nova_packs.HOME_RE_TOOLS == profile.HOME_RE_TOOLS == calc_mcp.HOME_TOOLS
    n = profile.of("nova")
    assert set(profile.HOME_RE_TOOLS + profile.CALC_TOOLS) <= set(n.limit("nova", "home_re"))
    assert not set(profile.HOME_RE_TOOLS) & set(n.limit("nova", "calc:loan"))
    assert not set(profile.HOME_RE_TOOLS) & set(n.limit("nova", "calc"))
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    h = {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(p.own_tools)}
    assert e._check_harness(h, "nova", "home_re")["tools"] == list(p.own_tools)
    # 새 대화: 집주인만, 대상 정확히 home_re
    owner = login(client, OWNER)
    engine(client)
    d = client.get("/api/cc/new", params={"scope": "nova", "target": "home_re"}, headers=owner).json()
    assert d["subtitle"] == "우리 집 부동산"
    assert client.get("/api/cc/new", params={"scope": "nova", "target": "home_re:x"}, headers=owner).status_code == 400


def test_nova_context_has_ledger_and_last_taxes(client):  # noqa: F811
    owner = login(client, OWNER)
    e = engine(client)
    with fake_api():
        save(client, owner)
    r = client.post("/api/cc/sessions", json={"text": "공시가격 12억으로 바꿔 줘", "cid": "h1", "backend": "claude", "scope": "nova",
                                              "target": "home_re"}, headers=owner)
    assert r.status_code == 200, r.text
    h = [c for c in e.calls if c[0] == "create_session"][-1][4]["harness"]
    assert "## 지금 대장" in h["prompt"] and '"price_manwon": 250000' in h["prompt"]
    assert "## 마지막 세금 결과" in h["prompt"] and '"total_text": "1,101만원"' in h["prompt"]
    assert h["tools"][:len(nova_packs.HOME_RE_TOOLS)] == list(nova_packs.HOME_RE_TOOLS)


def _local(client, op, args):
    r = local_call(client, "POST", f"/calc/{op}", {"args": args}).result(10)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_local_window_reads_writes_owner_ledger_and_recomputes(client):  # noqa: F811
    login(client, OWNER)
    assert _local(client, "home_list", {}) == {"ok": True, "assets": [], "household": {"one_house": True, "age": None, "joint": False},
                                               "taxes": None}
    with fake_api() as sent:
        got = _local(client, "home_save", {"name": "잠실 ○○ 84㎡", "price": 250000, "use": "live"})
    assert got["ok"] and got["done"] == "넣음" and [s for s, _ in sent] == ["holding"]
    assert got["taxes"]["total_text"] == "1,101만원"
    aid = got["asset"]["id"]
    with fake_api():
        got = _local(client, "home_save", {"id": aid, "price": 120000})
    assert got["done"] == "고침" and got["assets"][0]["price_manwon"] == 120000 and got["assets"][0]["name"] == "잠실 ○○ 84㎡"
    assert _local(client, "home_save", {"id": 999})["ok"] is False
    assert _local(client, "home_save", {"name": "x", "price": 1, "use": "shop"})["error"].startswith("쓰임은")
    with fake_api():
        assert _local(client, "home_household", {"age": 61})["household"]["age"] == 61
        assert _local(client, "home_delete", {"id": aid})["assets"] == []


def test_hook_ledger_ops_only_for_home_re_sessions(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None):
        calls.append((path, body))
        return {"ok": True, "data": {"ok": True, "assets": []}}

    monkeypatch.setattr(calcdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="home_re")["id"]
    assert asyncio.run(calcdesk.call(e, sid, 1, "save_asset", {"id": 3, "price": 120000})) == {"ok": True, "assets": []}
    assert calls == [("/calc/home_save", {"args": {"id": 3, "price": 120000}})]
    asyncio.run(calcdesk.call(e, sid, 1, "list_calcs", {}))  # 계산 도구도 쓴다
    assert calls[-1][0] == "/calc/list"
    other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope="nova", target="calc:loan")["id"]
    got = asyncio.run(calcdesk.call(e, other, 1, "save_asset", {"price": 1}))
    assert got == {"ok": False, "error": "이 대화는 우리 집 부동산 대장을 쓸 수 없다"} and len(calls) == 2
