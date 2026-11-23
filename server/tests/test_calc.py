"""부동산 계산기 화면(LEADER-1031, UX-297 · 결정 LEADER-1032): 메뉴·권한, 폼 정의 = API 칸, 첫 화면 높이, 흐름."""

import json

import pytest

from moonlet_server.calc_forms import FORMS, SECTIONS, Field, Items
from moonlet_server.realcalc_spec import SPEC
from moonlet_server.ui.screens import calc as calc_screen

from calc_fixtures import KEY, fake_realcalc
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ui import rendered, walk
from test_ui_snapshot import UI

FIRST_SCREEN = 780  # 360dp 폭 폰 첫 화면(앱 바 포함, UX-297 3절 수치 규칙)


def screen(client, headers, route, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | UI)


def action(client, headers, route, name, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=headers | UI)


@pytest.fixture(autouse=True)
def _fresh():
    calc_screen._FORMS.clear()
    calc_screen._RESULTS.clear()


def walk_shown(value):
    """walk와 같되 disclosure의 fallback(옛 앱용 펼친 사본)은 건너뛴다 — 같은 칸이 두 번 세지지 않게."""
    if isinstance(value, dict):
        yield value
        for k, v in value.items():
            if k != "fallback":
                yield from walk_shown(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_shown(v)


def _texts(page):
    return [n.get("text") for n in walk(page["body"]) if n.get("type") == "text"]


def _field(page, fid):
    return next((n for n in walk(page["body"]) if n.get("id") == fid), None)


# ---- 메뉴·권한 ---------------------------------------------------------------


def test_menu_in_new_life_group_captain_only(client):
    """'전체'·사이드바: 새 묶음 '생활'(미디어와 기기·연결 사이, UP-297 A). Crew는 메뉴도 화면도 없다(UP-298 A)."""
    owner = login(client, OWNER)
    menus = client.get("/api/me", headers=owner).json()["menus"]
    calc = next(m for m in menus if m["key"] == "calc")
    assert calc["title"] == "부동산 계산기" and calc["group_title"] == "생활"
    groups = list(dict.fromkeys(m["group_title"] for m in menus))
    assert groups.index("생활") == groups.index("미디어") + 1 and groups.index("기기·연결") == groups.index("생활") + 1
    client.post("/api/admin/members", json={"email": "crew@example.com", "role_key": "crew"}, headers=owner)
    crew = login(client, "crew@example.com")
    assert "calc" not in [m["key"] for m in client.get("/api/me", headers=crew).json()["menus"]]
    assert screen(client, crew, "calc").status_code == 403
    assert screen(client, crew, "calc/form", slug="acquisition").status_code == 403
    assert action(client, crew, "calc/form", "calc", params={"slug": "acquisition"}).status_code == 403
    # 역할 화면에는 스위치가 있다(집주인이 가족에게 열 수 있게)
    assert "calc" in [p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()]
    roles = {r["key"]: r for r in client.get("/api/admin/roles", headers=owner).json()}
    assert "calc" in roles["captain"]["permissions"]
    assert "calc" not in roles["crew"]["permissions"] and "calc" not in roles["visitor"]["permissions"]


def test_list_has_sections_and_only_built_calculators(client):
    page = screen(client, login(client, OWNER), "calc").json()
    built = [(t, [n for s, n in calcs if s in FORMS]) for t, calcs in SECTIONS]
    assert [n["title"] for n in walk(page["body"]) if n.get("type") == "section"] == [t for t, names in built if names]
    rows = [n for n in walk(page["body"]) if n.get("type") == "list_item"]
    assert [r["headline"] for r in rows] == [n for _, names in built for n in names]
    assert all(r["action"] == {"type": "navigate", "route": "calc/form", "params": {"slug": r["action"]["params"]["slug"]}} for r in rows)
    assert not any(r.get("supporting") for r in rows) and page.get("bg") is None


# ---- 폼 정의 = API 칸 --------------------------------------------------------


def _spec_names(slug):
    out = {}
    for p in SPEC[slug]["params"]:
        out[p["name"]] = p
    return out


@pytest.mark.parametrize("slug", sorted(FORMS))
def test_form_fields_match_api_spec(slug):
    """폼의 칸 이름은 모두 API 칸이고, API 필수 칸(반복 입력 안 필수 칸 포함)은 하나도 빠지지 않는다."""
    c = FORMS[slug]
    spec = _spec_names(slug)
    assert c.title == SPEC[slug]["title"]
    names = set()
    for f in c.fields:
        if isinstance(f, Items):
            kinds = {"items": "items", "floors": "list2"}
            if f.kind == "lists":
                for g in f.fields:
                    assert spec[g.name].get("kind") == "list", g.name
                    names.add(g.name)
                continue
            p = spec[f.name]
            assert p.get("kind") == kinds[f.kind], f.name
            names.add(f.name)
            sub = {x["name"]: x for x in p.get("fields") or []}
            assert {g.name for g in f.fields} <= set(sub), f.name
            assert {n for n, x in sub.items() if x["required"]} <= {g.name for g in f.fields}, f.name
            if f.flag:
                assert f.flag in spec
                names.add(f.flag)
        else:
            assert f.name in spec, f.name
            assert spec[f.name].get("kind") is None, f.name
            names.add(f.name)
            if f.kind == "date":
                assert spec[f.name]["date"], f.name
            if f.kind == "pick":
                assert f.default in dict(f.opts), f.name
    assert {n for n, p in spec.items() if p["required"]} <= names
    # 금액 칸 단위(만원·만원/㎡)는 원 단위 칸(won)과 맞는다
    for f in c.fields:
        for g in (f.fields if isinstance(f, Items) else (f,)):
            p = spec.get(f.name) if not isinstance(f, Items) else None
            if p is not None and p["won"]:
                assert g.kind == "money" and g.unit in ("만원", "만원/㎡"), g.name


def _chips_lines(node) -> int:
    if node.get("style") == "segmented":
        return 1
    width = sum(len(o["label"]) * 14 + 32 for o in node["options"]) + 8 * (len(node["options"]) - 1)
    return 1 if width <= 328 else 2


def _height(node) -> int:
    """UX-297 3절 칸 높이 근사(dp): 글 칸 68 · 칩 줄(섹션 포함) 84/두 줄 132 · 스위치 56 · 접힌 줄 64 · 버튼 60."""
    t = node["type"]
    if t == "text_field":
        return 68
    if t == "chips":
        return 84 if _chips_lines(node) == 1 else 132
    if t == "switch":
        return 56
    if t == "disclosure":
        return 64
    if t == "button":
        return 60
    if t == "text":
        return 20
    if t == "card" and node.get("variant") == "list":
        return 72 * len(node["children"])
    if t == "card":
        kids = node["children"]
        return 32 + 40 + sum(_height(k) for k in kids[1:]) + 12 * (len(kids) - 1)
    return 0  # section(칩 줄 몫에 포함)


def first_screen_bottom(page) -> int:
    y = 80
    for node in page["body"]:
        y += _height(node)
        if node["type"] == "button" and node["label"] == "계산하기":
            return y
    raise AssertionError("계산하기 없음")


@pytest.mark.parametrize("slug", sorted(FORMS))
def test_calculate_button_on_first_screen(client, slug):
    """세부 조건이 접힌 처음 모습에서 [계산하기] 아래 끝이 780dp 안(UX-297 3절). 출처는 계산 화면에 있다."""
    page = screen(client, login(client, OWNER), "calc/form", slug=slug).json()
    assert first_screen_bottom(page) <= FIRST_SCREEN, (slug, first_screen_bottom(page))
    assert page["max_width"] == calc_screen.FORM_WIDTH and page.get("bg") is None
    src = page["body"][-1]
    assert src["text"] == "출처: 부동산계산기.com" and src["links"] == [{"text": "부동산계산기.com", "url": "https://eznm.me/realestate"}]
    assert src["style"] == "body_large" and src["color"] == "text_muted" and "opacity" not in src
    ids = [n["id"] for n in walk_shown(page["body"]) if "id" in n and n.get("type") in ("text_field", "chips", "switch")]
    assert len(ids) == len(set(ids)), slug  # 같은 때 보이는 칸 이름은 겹치지 않는다
    for n in walk(page["body"]):
        if n.get("type") == "disclosure":
            assert "remember" not in n


# ---- 흐름 ----------------------------------------------------------------------


def test_acquisition_conditional_fields_and_calculate(client):
    owner = login(client, OWNER)
    page = screen(client, owner, "calc/form", slug="acquisition").json()
    assert page["title"] == "취득세"
    assert _field(page, "amount")["label"] == "취득가액 (만원)" and _field(page, "amount")["keyboard"] == "number"
    assert _field(page, "how")["action"] == {"type": "call", "name": "preview", "args": {}}
    dis = next(n for n in page["body"] if n["type"] == "disclosure")
    assert dis["title"].startswith("세부 조건 · ") and "생애최초" in dis["title"]
    # 증여를 고르면 취득가액이 사라지고(값도 안 감) 시가표준액만
    r = action(client, owner, "calc/form", "preview", params={"slug": "acquisition"},
               form={"how": "free", "amount": "85000", "standardPrice": "62000", "own": "one"})
    free = rendered(r.json()["effects"])
    assert _field(free, "amount") is None and _field(free, "standardPrice")["value"] == "62000"
    assert _field(free, "how")["value"] == "free"
    # 매매 · 85,000만원 · 1주택 · 조정 → 결과 화면
    form = {"how": "buy", "amount": "85,000", "standardPrice": "", "own": "one", "realEstateType": "house", "conArea": True,
            "firstOfLife": False, "areaType": "85"}
    with fake_realcalc() as sent:
        r = action(client, owner, "calc/form", "calc", params={"slug": "acquisition"}, form=form)
    assert r.json()["effects"] == [{"type": "navigate", "route": "calc/result", "params": {"slug": "acquisition"}}]
    [(slug, body)] = sent
    assert slug == "acquisition"
    assert body == {"how": "buy", "amount": 85000, "own": "one", "realEstateType": "house", "conArea": "Y", "areaType": "85"}
    res = screen(client, owner, "calc/result", slug="acquisition").json()
    assert res["title"] == "취득세 결과" and res["max_width"] == calc_screen.FORM_WIDTH and res.get("bg") is None
    assert res["body"][0]["text"] == "매매 · 85,000만원 · 1주택 · 조정대상지역"
    rows = [n for n in walk(res["body"]) if n.get("type") == "row" and n.get("padding") == "lg"]
    assert len(rows) == 7
    total = rows[-1]  # 취득세 합계(옵션 font-weight:bold) = 강조 행
    label, value = total["children"][0]["children"][0], total["children"][1]
    assert label["text"] == "취득세 합계" and label["font_weight"] == "bold"
    assert value["style"] == "title_medium" and value["font_weight"] == "bold" and "color" not in value
    plain = rows[0]["children"][1]
    assert plain["style"] == "body_large" and plain["font_weight"] == "semibold"
    basis = next(n for n in res["body"] if n["type"] == "disclosure")
    assert basis["title"] == "계산 근거" and "농어촌특별세" in basis["children"][0]["text"]
    assert res["body"][-1]["links"][0]["url"] == "https://eznm.me/realestate"
    assert KEY not in json.dumps(res) and KEY not in json.dumps(r.json())
    # 결과 화면을 다시 열어도(앱 복귀 갱신) API를 다시 부르지 않는다
    with fake_realcalc() as again:
        assert screen(client, owner, "calc/result", slug="acquisition").status_code == 200
    assert again == []
    # ←: 앱이 계산 화면을 다시 받으면 쓴 값 그대로
    back = screen(client, owner, "calc/form", slug="acquisition").json()
    assert _field(back, "amount")["value"] == "85,000" and _field(back, "conArea")["value"] is True
    assert _field(back, "how")["value"] == "buy"


def test_failure_stays_on_form_with_toast(client):
    owner = login(client, OWNER)
    with fake_realcalc(fail="건물 구조를 선택해주세요!") as sent:
        r = action(client, owner, "calc/form", "calc", params={"slug": "commission"},
                   form={"dealType": "sale", "amount": "85000", "realEstateType": "house"})
    assert r.json()["effects"] == [{"type": "toast", "message": "건물 구조를 선택해주세요!"}] and len(sent) == 1
    # 필수 칸이 비면 API를 부르지 않고 안내
    with fake_realcalc() as sent:
        r = action(client, owner, "calc/form", "calc", params={"slug": "commission"}, form={"dealType": "sale", "amount": ""})
    assert r.json()["effects"] == [{"type": "toast", "message": "거래금액을 적어 주세요"}] and sent == []
    assert screen(client, owner, "calc/result", slug="commission").json()["body"][0]["type"] == "empty_state"


def test_commission_rent_field_only_for_monthly(client):
    owner = login(client, OWNER)
    assert _field(screen(client, owner, "calc/form", slug="commission").json(), "rent") is None
    page = rendered(action(client, owner, "calc/form", "preview", params={"slug": "commission"},
                           form={"dealType": "rent", "amount": "5000"}).json()["effects"])
    assert _field(page, "rent")["label"] == "월세 (만원)" and _field(page, "amount")["value"] == "5000"
    assert _field(page, "dealType")["style"] == "segmented"
    with fake_realcalc() as sent:
        action(client, owner, "calc/form", "calc", params={"slug": "commission"},
               form={"dealType": "rent", "amount": "5000", "rent": "100", "realEstateType": "house", "customVatRate": ""})
    assert sent[0][1] == {"dealType": "rent", "amount": 5000, "rent": 100, "realEstateType": "house"}


def test_loan_adjust_list_add_remove_and_multi_table_result(client):
    owner = login(client, OWNER)
    page = screen(client, owner, "calc/form", slug="loan").json()
    # 중도상환은 0개부터 — 카드 없이 더하기 버튼만
    assert not [n for n in page["body"] if n["type"] == "card"]
    add = next(n for n in page["body"] if n["type"] == "button" and n["label"].startswith("＋"))
    assert add["label"] == "＋ 중도상환·금리 변경 더하기" and add["variant"] == "outlined" and add["width"] == "fill"
    form = {"amount": "30000", "rate": "4.2", "period": "360", "repayType": "pSame", "delay": "0"}
    page = rendered(action(client, owner, "calc/form", "item_add", params={"slug": "loan"}, args={"list": "adjust"}, form=form).json()["effects"])
    cards = [n for n in page["body"] if n["type"] == "card"]
    assert len(cards) == 1 and cards[0]["variant"] == "filled"
    assert cards[0]["children"][0]["children"][0]["text"] == "중도상환·금리 변경 1"
    assert _field(page, "amount")["value"] == "30000"  # 더하기는 쓴 값을 잃지 않는다
    form |= {"adjust.0.serial": "24", "adjust.0.prerepayType": "part", "adjust.0.repayAmt": "1000", "adjust.0.newRate": "4.7"}
    page = rendered(action(client, owner, "calc/form", "item_add", params={"slug": "loan"}, args={"list": "adjust"}, form=form).json()["effects"])
    assert len([n for n in page["body"] if n["type"] == "card"]) == 2 and _field(page, "adjust.0.serial")["value"] == "24"
    two = form | {"adjust.1.serial": "60", "adjust.1.prerepayType": "all", "adjust.1.newRate": ""}
    # 전액 상환이면 일부 상환 금액 칸이 없다
    page = rendered(action(client, owner, "calc/form", "preview", params={"slug": "loan"}, form=two).json()["effects"])
    assert _field(page, "adjust.1.repayAmt") is None and _field(page, "adjust.0.repayAmt") is not None
    page = rendered(action(client, owner, "calc/form", "item_remove", params={"slug": "loan"}, args={"list": "adjust", "i": 1},
                           form=two).json()["effects"])
    assert len([n for n in page["body"] if n["type"] == "card"]) == 1 and _field(page, "adjust.1.serial") is None
    with fake_realcalc() as sent:
        action(client, owner, "calc/form", "calc", params={"slug": "loan"}, form=form)
    assert sent[0][1] == {"amount": 30000, "rate": 4.2, "period": 360, "repayType": "pSame", "delay": 0, "adjustYn": "Y",
                          "adjust": [{"serial": 24, "prerepayType": "part", "repayAmt": 1000, "newRate": 4.7}]}
    res = screen(client, owner, "calc/result", slug="loan").json()
    assert [n["title"] for n in res["body"] if n["type"] == "section"] == ["계산서", "상환 테이블"]
    fold = next(n for n in res["body"] if n["type"] == "disclosure" and n["title"].endswith("펼쳐 보기"))
    assert fold["title"] == "360줄 펼쳐 보기"
    first = fold["children"][0]["children"][0]["children"][0]["children"]
    assert first[0]["text"] == "1회" and first[1]["text"] == "상환원금 833,333 · 이자액 1,050,000 · 납부액 1,883,333 · 잔액 299,166,667 · 이율 4.2%"
    assert res["body"][0]["text"] == "30,000만원 · 연 이자율 4.2% · 원금균등 · 360개월"


def test_all_41_built_and_listed(client):
    """2단계: 목록의 41종이 모두 폼이 있다(UX-297 0절)."""
    listed = [s for _, calcs in SECTIONS for s, _ in calcs]
    assert len(listed) == 41 and set(listed) == set(FORMS) == set(SPEC)
    rows = [n for n in walk(screen(client, login(client, OWNER), "calc").json()["body"]) if n.get("type") == "list_item"]
    assert len(rows) == 41


def _calc_sent(client, owner, slug, form):
    with fake_realcalc() as sent:
        r = action(client, owner, "calc/form", "calc", params={"slug": slug}, form=form)
    assert r.json()["effects"][0]["type"] == "navigate", r.text
    return sent[0][1]


def test_condition_field_hidden_hides_dependents(client):
    """조건 칸 자신이 숨으면 그 칸에 달린 칸도 숨고 보내지 않는다(추정소득: 인정소득이면 신고 대상·카드사용액 없음)."""
    owner = login(client, OWNER)
    page = screen(client, owner, "calc/form", slug="income").json()
    assert _field(page, "reportType") is None and _field(page, "creditCardAmt") is None
    assert _field(page, "monthPaymentAmt")["label"] == "월 납부액 (만원)"
    # 원 단위 칸(월 납부액)은 만원으로 받아 ×10,000
    body = _calc_sent(client, owner, "income", {"incomeType": "admit", "admitType": "pension", "monthPaymentAmt": "20",
                                                "creditCardAmt": "999"})
    assert body == {"incomeType": "admit", "admitType": "pension", "monthPaymentAmt": 200000}
    page = rendered(action(client, owner, "calc/form", "preview", params={"slug": "income"},
                           form={"incomeType": "report"}).json()["effects"])
    assert _field(page, "monthPaymentAmt") is None and _field(page, "creditCardAmt") is not None
    assert _field(page, "etcIncomeAmt") is None


def test_capacity_floors_sent_top_floor_first(client):
    """건폐율: 화면은 1층부터 적고 API에는 최상층부터(마지막이 1층). [＋ 층 더하기]는 그 건물에 칸 하나."""
    owner = login(client, OWNER)
    form = {"ground": "500", "buildings.0.floor.0": "250", "buildings.0.floor.1": "200"}
    page = rendered(action(client, owner, "calc/form", "item_add", params={"slug": "capacity"}, args={"list": "buildings", "i": 0},
                           form=form).json()["effects"])
    assert _field(page, "buildings.0.floor.2")["label"] == "3층 면적 (㎡)" and _field(page, "buildings.0.floor.0")["value"] == "250"
    body = _calc_sent(client, owner, "capacity", form | {"buildings.0.floor.2": "200", "buildings.1.floor.0": "50"})
    assert body == {"ground": 500, "buildings": [[200, 200, 250], [50]]}


def test_deemedrent_lists_and_inherit_zero_start_lists(client):
    owner = login(client, OWNER)
    body = _calc_sent(client, owner, "deemedrent", {"deposits.0.deposit": "50000", "deposits.1.deposit": "30000", "rate": "3.1",
                                                    "realEstateType": "house"})
    assert body == {"deposit": [50000, 30000], "rate": 3.1, "realEstateType": "house"}
    page = screen(client, owner, "calc/form", slug="inherit").json()
    adds = [n["label"] for n in page["body"] if n["type"] == "button" and n["label"].startswith("＋")]
    assert adds == ["＋ 미성년 상속인 더하기", "＋ 장애인 상속인 더하기"] and not [n for n in page["body"] if n["type"] == "card"]
    body = _calc_sent(client, owner, "inherit", {"amount": "120000", "spouse": "Y", "disabledList.0.sex": "F",
                                                 "disabledList.0.age": "40"})
    assert body == {"amount": 120000, "spouse": "Y", "disabledList": [{"sex": "F", "age": 40}]}


def test_newdti_loan_type_sheet_and_defaults(client):
    """고르기 7개 이상(대출 종류 11개)은 줄 하나 → 시트. 기본 켜짐 스위치를 끄면 N을 보낸다(양도세 기본공제)."""
    owner = login(client, OWNER)
    page = screen(client, owner, "calc/form", slug="newdti").json()
    row_ = next(n for n in walk(page["body"]) if n.get("type") == "list_item" and n.get("overline") == "대출 종류")
    assert row_["headline"] == "주택담보대출" and row_["action"]["type"] == "sheet"
    body = _calc_sent(client, owner, "newdti", {"yIncome": "7000", "loan.0.amountTotal": "30000", "loan.0.periodTotal": "360",
                                                "loan.0.rate": "4.2"})
    assert body["loan"] == [{"loanType": "mortgage", "repayType": "pSame", "amountTotal": 30000, "periodTotal": 360, "rate": 4.2}]
    body = _calc_sent(client, owner, "transfer", {"buyAmt": "70000", "sellAmt": "95000", "buyDate": "20200115",
                                                  "sellDate": "20260628", "baseDeduct": False})
    assert body["baseDeduct"] == "N" and body["realEstateType"] == "house"


def test_unknown_calculator(client):
    owner = login(client, OWNER)
    assert screen(client, owner, "calc/form", slug="nope").status_code == 400
    assert action(client, owner, "calc/form", "item_add", params={"slug": "loan"}, args={"list": "nope"}).status_code == 400
