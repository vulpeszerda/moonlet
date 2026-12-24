"""생일·기념일(집주인 지시 LEADER-1344, 결정 UP-397, 명세 DV-13627).

- 날짜(5절): 한국 기준 음력 → 양력, 윤달 → 평달, 작은달 30일 → 29일, 2/29 → 평년 2/28, 천문연 음양력 값과 맞댄 표.
- 메뉴·권한(1·2절): '생활' 묶음 주식 다음, Captain만 자동. 가족은 역할에서 켜야 보이고 각자 자기 목록만.
- 화면(2·3절): 빈 화면 · 다가오는 날(D-칩) · 사람 줄 · 카드(날짜·초안·복사·선물·아는 것) · 만들기 전 · 지우기.
- 노바(6절): 팩·대상 `people:u<사람>[:<카드>]`, 가족은 메뉴가 켜졌을 때 자기 대상만, 엔진은 그 대상에만 도구를 싣고 쓰기는 owner_said.
- 예약(7절): D-14 AI 한 번, D-3 0번, 같은 날 여럿 한 통, 재시작해도 두 번 안 보냄, Android·집주인만, AI 실패면 날짜만.
- 홈 줄(8절): 7일 안이면 줄, 8일이면 없음(홈 화면에 붙이는 것은 DV-13622 머지 뒤).
"""

import asyncio
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from moonlet_server import nova_packs
from moonlet_server.catalog import DEFAULT_ADDITIONS, SYSTEM_ROLES
from moonlet_server.ccengine import people_mcp, peopledesk, profile
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.models import Role, RolePermission, User
from moonlet_server.people import dates as dt
from moonlet_server.people import gifts, store
from moonlet_server.people.models import PeopleReminder
from moonlet_server.people.scheduler import PeopleScheduler
from moonlet_server.ui.screens import people as screen_mod
from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_ui import walk
from test_ui_snapshot import UI

TODAY = date(2026, 12, 14)  # 월요일
FAMILY = "family@example.com"
FATHER = [{"kind": "birthday", "label": "생신", "calendar": "lunar", "month": 11, "day": 20, "year": 1960}]


# ── 5절 날짜 ──


def test_lunar_new_year_2027_is_korean_table():
    """(a) 2027 설날 음 1.1 = 2027-02-07 — 중국 기준 표(02-06)가 아니라 한국 표."""
    assert dt.solar_of(dt.LUNAR, 1, 1, 2027) == date(2027, 2, 7)


# (e) 천문연 음양력 값(공휴일로 널리 알려진 날)과 맞댄 표: (음력 해, 달, 날) → 양력
KASI = [
    ((2025, 1, 1), date(2025, 1, 29)),  # 2025 설날
    ((2025, 8, 15), date(2025, 10, 6)),  # 2025 추석
    ((2026, 1, 1), date(2026, 2, 17)),  # 2026 설날
    ((2026, 4, 8), date(2026, 5, 24)),  # 2026 부처님오신날
    ((2026, 8, 15), date(2026, 9, 25)),  # 2026 추석
    ((2027, 1, 1), date(2027, 2, 7)),  # 2027 설날
    ((2027, 4, 8), date(2027, 5, 13)),  # 2027 부처님오신날
    ((2027, 8, 15), date(2027, 9, 15)),  # 2027 추석
]


@pytest.mark.parametrize(("lunar", "solar"), KASI)
def test_lunar_matches_kasi_table(lunar, solar):
    assert dt.solar_of(dt.LUNAR, lunar[1], lunar[2], lunar[0]) == solar


def test_leap_month_birthday_uses_plain_month():
    """(b) 윤달 생일 → 그해 평달 같은 날. 2025년은 윤6월이 있는 해(윤6.1 = 7/25) — 윤6.10 생일도 평 6.10(7/4)에 쇤다."""
    assert dt.solar_of(dt.LUNAR, 6, 1, 2025) == date(2025, 6, 25)
    assert dt.solar_of(dt.LUNAR, 6, 10, 2025) == date(2025, 7, 4)
    got = dt.next_on(dt.LUNAR, 6, 10, date(2025, 6, 1))
    assert got == (date(2025, 7, 4), 2025)


def test_small_month_30th_falls_back_to_29th():
    """(c) 그해 그 음력 달이 29일까지면 30일 생일은 29일."""
    from korean_lunar_calendar import KoreanLunarCalendar
    c = KoreanLunarCalendar()
    small = [m for m in range(1, 13) if not c.setLunarDate(2026, m, 30, False)]
    big = [m for m in range(1, 13) if m not in small]
    assert small and big
    for m in small:
        assert dt.solar_of(dt.LUNAR, m, 30, 2026) == dt.solar_of(dt.LUNAR, m, 29, 2026)
    m = big[0]
    assert dt.solar_of(dt.LUNAR, m, 30, 2026) == dt.solar_of(dt.LUNAR, m, 29, 2026) + timedelta(days=1)


def test_feb_29_on_common_year_is_feb_28():
    """(d) 양력 2/29 → 평년 2/28, 윤년은 2/29."""
    assert dt.solar_of(dt.SOLAR, 2, 29, 2027) == date(2027, 2, 28)
    assert dt.solar_of(dt.SOLAR, 2, 29, 2028) == date(2028, 2, 29)
    assert dt.next_on(dt.SOLAR, 2, 29, TODAY) == (date(2027, 2, 28), 2027)


def test_lunar_december_lands_next_solar_year_and_checks():
    """음력 12월 날은 다음 양력 해 1·2월일 수 있다 — 그날의 해는 음력 해. 꼴이 틀리면 ValueError."""
    when, year = dt.next_on(dt.LUNAR, 12, 20, TODAY)
    assert year == 2026 and when.year == 2027 and when > TODAY
    for bad in ((dt.SOLAR, 2, 30, False), (dt.SOLAR, 4, 31, False), (dt.LUNAR, 13, 1, False), (dt.LUNAR, 1, 31, False), (dt.SOLAR, 3, 1, True)):
        with pytest.raises(ValueError):
            dt.check(*bad)


def test_parse_dates_takes_solar_31_and_rejects_lunar_31():
    """양력 달은 31일까지 저장된다(#1140). 음력 31일·양력 4월 31일은 dt.check가 거절한다."""
    for m in (1, 3, 5, 7, 8, 10, 12):
        [d] = store.parse_dates([{"kind": dt.BIRTHDAY, "calendar": dt.SOLAR, "month": m, "day": 31}])
        assert (d["month"], d["day"]) == (m, 31)
    for bad in ((dt.LUNAR, 1, 31), (dt.SOLAR, 4, 31), (dt.SOLAR, 1, 32)):
        with pytest.raises(store.PeopleError):
            store.parse_dates([{"kind": dt.BIRTHDAY, "calendar": bad[0], "month": bad[1], "day": bad[2]}])


# ── 1절 메뉴·권한 ──


def _uid(client, email):
    with client.app.state.db.open() as s:
        return s.scalar(select(User.id).where(User.email == email))


def _family(client, owner, people_on=True):
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    if people_on:
        _crew_people(client)
    return login(client, FAMILY)


def _crew_people(client):
    with client.app.state.db.open() as s:
        crew = s.get(Role, "crew")
        crew.permissions.append(RolePermission(permission_key="people"))
        s.commit()


def _screen(client, headers, route, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": {k: str(v) for k, v in params.items()}}, headers=headers | UI)


def _action(client, headers, route, name, params=None):
    body = {"route": route, "params": params or {}, "action": name, "args": {}, "form": {}}
    return client.post("/api/ui/action", json=body, headers=headers | UI)


def _add(client, uid, name, relation, rows, **kw):
    with client.app.state.db.open() as s:
        out = store.save_person(s, uid, {"name": name, "relation": relation, "dates": rows, "owner_said": "1", **kw}, TODAY)
    return out["person"]["id"], [d["id"] for d in out["person"]["dates"]]


def _solar_in(days: int, kind="birthday", label="생일"):
    d = TODAY + timedelta(days=days)
    return [{"kind": kind, "label": label, "calendar": "solar", "month": d.month, "day": d.day}]


@pytest.fixture
def fixed_today(monkeypatch):
    monkeypatch.setattr(screen_mod, "_today", lambda: TODAY)


def test_menu_after_stock_captain_only(client):  # noqa: F811
    owner = login(client, OWNER)
    menus = [m for m in client.get("/api/me", headers=owner).json()["menus"] if m["group_title"] == "생활"]
    assert [m["key"] for m in menus] == ["calc", "stock", "people", "cooking", "home_re"]  # 우리 집 부동산은 요리 다음(LEADER-1436 B)
    assert menus[2]["title"] == "생일·기념일" and menus[2]["icon"] == "cake"
    assert all("people" not in r.default_permissions for r in SYSTEM_ROLES if r.key != "captain")
    assert ("crew", "people") not in DEFAULT_ADDITIONS
    fam = _family(client, owner, people_on=False)
    assert "people" not in [m["key"] for m in client.get("/api/me", headers=fam).json()["menus"]]
    assert _screen(client, fam, "people").status_code == 403
    assert "people" in [p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()]


# ── 2·3절 화면 ──


def test_empty_list(client, fixed_today):  # noqa: F811
    page = _screen(client, login(client, OWNER), "people").json()
    [e] = [n for n in walk(page["body"]) if n.get("type") == "empty_state"]
    assert e["text"].startswith("아직 챙길 사람이 없어요") and "음력 11월 20일" in e["text"]
    assert e["button"]["action"]["route"] == "chat/new" and page["bg"] == "bg_grouped" and not page.get("fab")
    nova = page["actions"][0]
    assert nova["glyph"] == "nova" and nova["action"]["params"]["target"] == f"people:u{_uid(client, OWNER)}"


def test_list_upcoming_and_people(client, fixed_today):  # noqa: F811
    owner = login(client, OWNER)
    uid = _uid(client, OWNER)
    _add(client, uid, "아버지", "아버지", FATHER, likes="등산·막걸리", budget_won=100000)
    _add(client, uid, "아내", "배우자", _solar_in(26, "anniversary", "결혼기념일") + _solar_in(150))
    _add(client, uid, "민수", "친구", _solar_in(90))
    page = _screen(client, owner, "people").json()
    secs = [n["title"] for n in walk(page["body"]) if n.get("type") == "section"]
    assert secs == ["다가오는 날 (60일 안)", "사람 3명"]
    up, folks = [n for n in page["body"] if n.get("type") == "card"]
    # bg_grouped 화면이라 목록은 흰 카드(card padding="none"), 전폭 list_group(variant="list")이 아니다(#1039)
    assert all(c.get("variant") is None and c["padding"] == "none" for c in (up, folks))
    rows = up["children"]
    assert [r["headline"] for r in rows] == ["아버지 생신", "결혼기념일"]
    assert rows[0]["supporting"] == "12월 28일(월) · 음력 11.20 · 아버지" and rows[0]["trailing"]["type"] == "count"
    assert rows[0]["trailing"]["label"] == "D-14" and rows[1]["trailing"] == {"type": "badge", "text": "D-26", "color": "accent_soft"}
    assert rows[0]["leading"]["name"] == "cake" and rows[1]["leading"]["name"] == "favorite"
    assert [r["headline"] for r in folks["children"]] == ["아버지", "아내 · 배우자", "민수 · 친구"]  # 이름=관계면 이름만
    assert folks["children"][0]["supporting"] == "생신 음력 11.20 · 등산·막걸리 · 10만원"
    assert folks["children"][0]["action"] == rows[0]["action"]  # 가장 가까운 날 카드로


def test_list_without_near_days(client, fixed_today):  # noqa: F811
    owner = login(client, OWNER)
    _add(client, _uid(client, OWNER), "민수", "친구", _solar_in(90))
    page = _screen(client, owner, "people").json()
    texts = [n.get("text") for n in walk(page["body"]) if n.get("type") == "text"]
    assert "60일 안에 다가오는 날이 없어요" in texts


def _fake_ask(calls, gifts_n=3):
    def ask(system, prompt):
        calls.append(json.loads(prompt))
        return {"gifts": [{"kind": f"선물{i}", "price_range": "7~10만원", "why": "주말 등산(취향)"} for i in range(gifts_n)],
                "draft": f"아버지, 생신 축하드려요 {len(calls)}"}
    return ask


def test_card_before_and_after_making(client, fixed_today):  # noqa: F811
    owner = login(client, OWNER)
    uid = _uid(client, OWNER)
    pid, [did] = _add(client, uid, "아버지", "아버지", FATHER, likes="등산·막걸리", budget_won=100000)
    page = _screen(client, owner, "people/item", id=did).json()
    assert page["title"] == "아버지 생신"
    texts = [n.get("text") for n in walk(page["body"]) if n.get("type") == "text"]
    nxt = dt.solar_of(dt.LUNAR, 11, 20, 2027)
    assert texts[:3] == ["12월 28일(월) · D-14", "음력 11월 20일 · 66번째 생신", f"내년엔 {dt.ymd(nxt)}"]
    assert "아직 선물 후보와 초안이 없어요" in texts and "고치려면 노바에게 말해 주세요" in texts
    assert page["actions"][0]["action"]["params"]["target"] == f"people:u{uid}:{pid}"
    calls = []
    client.app.state.people_ask = _fake_ask(calls)
    assert _action(client, owner, "people/item", "make", {"id": str(did)}).status_code == 200
    assert len(calls) == 1 and calls[0]["사람"]["예산"] == "10만원" and calls[0]["말투 예시"] == "(없음)"
    page = _screen(client, owner, "people/item", id=did).json()
    nodes = list(walk(page["body"]))
    secs = [n["title"] for n in nodes if n.get("type") == "section"]
    assert secs == ["메시지 초안", "선물 후보 · 예산 10만원", "아버지에 대해 아는 것"]
    copy_btn = next(n for n in nodes if n.get("type") == "button" and n["label"] == "복사")
    assert copy_btn["action"] == {"type": "copy", "text": "아버지, 생신 축하드려요 1", "message": "초안을 복사했어요"}
    gift_rows = [n for n in nodes if n.get("type") == "list_item"]
    assert [g["headline"] for g in gift_rows] == ["선물0", "선물1", "선물2"]
    [gift_card] = [n for n in page["body"] if n.get("type") == "card" and gift_rows[0] in n.get("children", [])]
    assert gift_card.get("variant") is None and gift_card["padding"] == "none"  # 흰 카드(#1039)
    assert gift_rows[0]["action"]["url"] == "https://search.shopping.naver.com/search/all?query=%EC%84%A0%EB%AC%BC0"
    texts = [n.get("text") for n in nodes if n.get("type") == "text"]
    assert "말투 예시 없음 — 노바에 보낸 메시지를 붙여 넣으면 맞춰 써요" in texts
    # 다시 쓰기: 초안만 새로(AI 한 번 더), 선물은 그대로
    assert _action(client, owner, "people/item", "redraft", {"id": str(did)}).status_code == 200
    page = _screen(client, owner, "people/item", id=did).json()
    texts = [n.get("text") for n in walk(page["body"]) if n.get("type") == "text"]
    assert "아버지, 생신 축하드려요 2" in texts and len(calls) == 2
    # 목록 줄에 '선물 후보 3'
    row = next(n for n in walk(_screen(client, owner, "people").json()["body"]) if n.get("type") == "list_item")
    assert row["supporting"] == "12월 28일(월) · 음력 11.20 · 선물 후보 3"


def test_card_far_away_and_ai_failure(client, fixed_today):  # noqa: F811
    owner = login(client, OWNER)
    _, [did] = _add(client, _uid(client, OWNER), "민수", "친구", _solar_in(40))
    texts = [n.get("text") for n in walk(_screen(client, owner, "people/item", id=did).json()["body"]) if n.get("type") == "text"]
    when = TODAY + timedelta(days=26)
    assert f"2주 전({when.month}월 {when.day}일)에 선물 후보와 초안을 만들어요" in texts

    def broken(system, prompt):
        raise TimeoutError
    client.app.state.people_ask = broken
    r = _action(client, owner, "people/item", "make", {"id": str(did)})
    assert r.status_code == 400 and "AI" in r.json()["detail"]


def test_delete_from_sheet_only(client, fixed_today):  # noqa: F811
    owner = login(client, OWNER)
    _, [did] = _add(client, _uid(client, OWNER), "민수", "친구", _solar_in(40))
    page = _screen(client, owner, "people/item", id=did).json()
    assert not [n for n in walk(page["body"]) if n.get("type") == "button" and n.get("variant") == "danger"]
    sheet_rows = [n for n in walk(page["actions"]) if n.get("type") == "list_item"]
    rm = next(r for r in sheet_rows if r["headline"] == "이 사람 지우기")
    assert rm["action"]["confirm"] == "‘민수’를 지울까요? 날짜·메모·선물 후보가 함께 지워져요." and rm["color"] == "danger"
    r = _action(client, owner, "people/item", "delete", {"id": str(did)})
    assert r.status_code == 200 and r.json()["effects"][0] == {"type": "back"}
    assert _screen(client, owner, "people/item", id=did).status_code == 400


def test_family_sees_only_own_list(client, fixed_today):  # noqa: F811
    owner = login(client, OWNER)
    fam = _family(client, owner)
    oid, fid = _uid(client, OWNER), _uid(client, FAMILY)
    _, [odid] = _add(client, oid, "아버지", "아버지", FATHER)
    with client.app.state.db.open() as s:
        store.save_tone(s, oid, {"text": "아빠 생신 축하해요~", "owner_said": "1"})
    _, [fdid] = _add(client, fid, "할머니", "할머니", _solar_in(5))
    body = json.dumps(_screen(client, fam, "people").json(), ensure_ascii=False)
    assert "할머니" in body and "아버지" not in body and "말투 예시 0개" in body
    assert _screen(client, fam, "people/item", id=odid).status_code == 400  # 남의 날
    assert _action(client, fam, "people/item", "delete", {"id": str(odid)}).status_code == 400
    assert _screen(client, owner, "people/item", id=fdid).status_code == 400
    assert "할머니" not in json.dumps(_screen(client, owner, "people").json(), ensure_ascii=False)
    with client.app.state.db.open() as s:
        assert store.nova(s, fid, "list_people", {}, TODAY)["tone_count"] == 0
        assert store.nova(s, fid, "delete_person", {"id": odid, "owner_said": "1"}, TODAY)["ok"] is False


# ── 6절 노바 ──


def test_pack_and_targets():
    p = nova_packs.pack("people:u3:7")
    assert p is nova_packs.PACKS["people"] and p.label == "생일·기념일"
    assert nova_packs.PEOPLE_TOOLS == profile.PEOPLE_TOOLS == people_mcp.TOOLS
    assert p.greeting == "챙길 사람과 날짜를 말로 알려 주세요\n바꾸기 전에 먼저 보여 주고 물어봐요"
    for words in ("1. 이대로 · 2. 다르게 · 3. 그만", "owner_said", "check_dates", "예산", "말투 예시"):
        assert words in p.prompt, words
    assert nova_packs.parse_people("people:u3") == (3, None) and nova_packs.parse_people("people:u3:7") == (3, 7)
    for bad in ("people", "people:3", "people:u", "people:ux", "people:u3:x", "people:u3:7:8", "people:u３"):
        assert nova_packs.parse_people(bad) is None, bad
        assert not profile.people_allowed("nova", bad), bad
    assert profile.people_allowed("nova", "people:u3:7") and not profile.people_allowed("griffin", "people:u3")
    assert nova_packs.guest_target("people:u3", 3) and not nova_packs.guest_target("people:u3", 4)
    assert nova_packs.target_user("news.article:5:u9") == 9 and nova_packs.target_user("stock") is None


def test_nova_chat_doors(client):  # noqa: F811
    owner = login(client, OWNER)
    oid = _uid(client, OWNER)
    fam = _family(client, owner, people_on=False)
    fid = _uid(client, FAMILY)
    pid, _ = _add(client, oid, "아버지", "아버지", FATHER)
    new = client.get("/api/cc/new", params={"scope": "nova", "target": f"people:u{oid}:{pid}"}, headers=owner)
    assert new.status_code == 200, new.text
    assert new.json()["subtitle"] == "생일·기념일 · 아버지"
    assert new.json()["greeting"]["note"].startswith("챙길 사람과 날짜를")
    for target in (f"people:u{fid}", f"people:u{oid}:{pid + 99}"):  # 남의 목록 · 없는 카드
        assert client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=owner).status_code in (400, 403), target
    # 메뉴가 꺼진 가족은 자기 대상도 막힌다
    assert client.get("/api/cc/new", params={"scope": "nova", "target": f"people:u{fid}"}, headers=fam).status_code == 403
    _crew_people(client)
    r = client.get("/api/cc/new", params={"scope": "nova", "target": f"people:u{fid}"}, headers=fam)
    assert r.status_code == 200, r.text
    assert r.json()["greeting"]["note"].endswith(nova_packs.GUEST_NOTE)
    for target in (f"people:u{oid}", f"people:u{oid}:{pid}", "stock", "calc"):
        assert client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=fam).status_code == 403, target


def test_sdui_nova_new_from_people(client):  # noqa: F811
    """앱에 화면을 등록하지 않은 메뉴(서버만, 명세 9절): [노바] `chat/new`는 SDUI 노바 새 대화를 그리고 보내기는 그 대상으로 — 가족도(메뉴가 켜졌을 때)."""
    owner = login(client, OWNER)
    fam = _family(client, owner)
    for who, email in ((owner, OWNER), (fam, FAMILY)):
        target = f"people:u{_uid(client, email)}"
        r = _screen(client, who, "chat/new", scope="nova", target=target)
        assert r.status_code == 200, r.text
        page = r.json()
        assert page["title"] == "노바" and "생일·기념일" in page.get("subtitle", "")
        assert not [n for n in walk(page) if n.get("type") == "chips" and n.get("id") in ("r", "repo")]
        assert (page["composer"]["send"]["name"], page["composer"]["send"]["args"]) == ("start", {"scope": "nova", "target": target})


def test_family_harness_is_guest(client):  # noqa: F811
    from moonlet_server import nova
    from moonlet_server.ui.registry import UiContext
    owner = login(client, OWNER)
    _family(client, owner)
    fid = _uid(client, FAMILY)
    with client.app.state.db.open() as s:
        user = s.get(User, fid)
        ctx = UiContext(user=user, session=s, route="admin.cc/new", params={}, app=client.app)
        p = nova.resolve(ctx, f"people:u{fid}")
        h = nova.harness(p, ctx)
    assert h["tools"] == list(nova_packs.PEOPLE_TOOLS + nova_packs.GUEST_TF_TOOLS)
    assert h["sender"]["menu"] == "생일·기념일" and nova_packs.GUEST_PROMPT in h["prompt"]


def test_store_nova_ops(client):  # noqa: F811
    login(client, OWNER)
    uid = _uid(client, OWNER)
    with client.app.state.db.open() as s:
        assert store.nova(s, uid, "save_person", {"name": "아버지", "dates": FATHER}, TODAY)["ok"] is False  # owner_said 없음
        got = store.nova(s, uid, "check_dates", {"dates": FATHER}, TODAY)
        [d] = got["dates"]
        assert d["next_text"] == "12월 28일(월)" and d["following_text"] == dt.ymd(dt.solar_of(dt.LUNAR, 11, 20, 2027))
        bad = store.nova(s, uid, "check_dates", {"dates": [{"kind": "birthday", "calendar": "solar", "month": 2, "day": 30}]}, TODAY)
        assert bad == {"ok": False, "error": "양력 2월은 29일까지다"}
        saved = store.nova(s, uid, "save_person", {"name": "아버지", "relation": "아버지", "budget_won": 100000, "dates": FATHER,
                                                   "owner_said": "1"}, TODAY)
        pid = saved["person"]["id"]
        [did] = [x["id"] for x in saved["person"]["dates"]]
        # 같은 날을 다시 주면 그 줄(과 알림 기록)이 그대로 남는다
        s.add(PeopleReminder(date_id=did, target_year=2026, sent_d14_at=datetime(2026, 12, 14)))
        s.commit()
        again = store.nova(s, uid, "save_person", {"id": pid, "likes": "등산", "dates": FATHER, "owner_said": "응"}, TODAY)
        assert [x["id"] for x in again["person"]["dates"]] == [did] and again["person"]["likes"] == "등산"
        assert s.get(PeopleReminder, (did, 2026)) is not None
        assert store.nova(s, uid, "save_tone", {"text": "아빠 생신 축하해요~ 🎂", "owner_said": "1"}, TODAY)["count"] == 1
        listed = store.nova(s, uid, "list_people", {}, TODAY)
        assert listed["tone_count"] == 1 and listed["people"][0]["budget_text"] == "10만원"
        assert store.nova(s, uid, "delete_person", {"id": pid, "owner_said": "1"}, TODAY)["ok"]
        assert s.get(PeopleReminder, (did, 2026)) is None  # CASCADE
        assert store.nova(s, uid, "confirm", {}, TODAY)["ok"] is False


# ── 6절 엔진 ──


def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def test_engine_allows_people_tools_only_for_people_targets(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    for target in ("people:u1", "people:u1:5"):
        assert e._check_harness(_h(home, profile.PEOPLE_TOOLS), "nova", target)["tools"] == list(profile.PEOPLE_TOOLS)
    for scope, target in (("nova", "admin.cc"), ("nova", "stock"), ("nova", "people"), ("nova", "people:1"), ("griffin", "people:u1"),
                          ("tf_module", "people:u1")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, profile.PEOPLE_TOOLS[:1]), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    p = profile.of("nova").with_harness(e._check_harness(_h(home, nova_packs.pack("people:u1").tools), "nova", "people:u1"), {})
    assert p.servers() == ("moonlet_tf", "moonlet_share", "moonlet_people", "moonlet_ui") and p.env == profile.MCP_ENV
    assert e.engine_servers(("moonlet_people",))["moonlet_people"]["args"] == ["-m", "moonlet_server.ccengine.people_mcp"]


def test_engine_hook_checks_target_and_owner_said(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None):
        calls.append((method, path, body))
        return {"ok": True, "data": {"ok": True, "people": []}}

    monkeypatch.setattr(peopledesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="people:u2")["id"]
    assert asyncio.run(peopledesk.call(e, sid, 1, "list_people", {})) == {"ok": True, "people": []}
    assert calls == [("POST", "/people/list_people", {"target": "people:u2", "args": {}})]
    # 쓰기: owner_said 없음 · 대화에 없는 말 → 거절(서버에 안 감)
    for said in ("", "이대로 해"):
        got = asyncio.run(peopledesk.call(e, sid, 1, "save_person", {"name": "아버지", "owner_said": said}))
        assert got["ok"] is False and "owner_said" in got["error"]
    assert len(calls) == 1
    e.store.add_event(sid, None, "user", {"text": "아버지 생신은 음력 11월 20일이야"})
    e.store.add_event(sid, None, "user", {"text": "1"})
    assert asyncio.run(peopledesk.call(e, sid, 1, "save_person", {"name": "아버지", "owner_said": "1"}))["ok"]
    assert calls[-1][1] == "/people/save_person"
    for scope, target in (("griffin", ""), ("nova", "stock"), ("nova", "news.article:1:u2")):
        other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope=scope, target=target)["id"]
        assert asyncio.run(peopledesk.call(e, other, 1, "list_people", {}))["ok"] is False
    assert len(calls) == 2


def test_mcp_server_relays_tools(monkeypatch):
    seen = []
    monkeypatch.setattr(people_mcp, "_post", lambda path, body, env: seen.append((path, body)) or {"ok": True})
    listed = people_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert tuple(t["name"] for t in listed) == people_mcp.OPS
    assert all("owner_said" in t["inputSchema"]["required"] for t in listed if t["name"] in people_mcp.WRITE_OPS)
    people_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "list_people", "arguments": {}}}, {})
    assert seen == [("/v1/hook/people", {"op": "list_people", "args": {}})]
    assert people_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "confirm"}}, {})["error"]["code"] == -32602


def test_server_local_window_uses_target_user_and_menu(client):  # noqa: F811
    from fastapi.testclient import TestClient

    from moonlet_server.rc_local import create_rc_local_app
    owner = login(client, OWNER)
    _family(client, owner, people_on=False)
    oid, fid = _uid(client, OWNER), _uid(client, FAMILY)
    _add(client, oid, "아버지", "아버지", FATHER)
    local = TestClient(create_rc_local_app(client.app, "t" * 20))
    auth = {"Authorization": "Bearer " + "t" * 20}
    got = local.post("/people/list_people", json={"target": f"people:u{oid}", "args": {}}, headers=auth).json()["data"]
    assert [p["name"] for p in got["people"]] == ["아버지"]
    off = local.post("/people/list_people", json={"target": f"people:u{fid}", "args": {}}, headers=auth).json()["data"]
    assert off["ok"] is False and "꺼져" in off["error"]
    assert local.post("/people/list_people", json={"target": "stock", "args": {}}, headers=auth).json()["data"]["ok"] is False


# ── 7절 예약 ──


def _sched(client, calls, ask=None):
    return PeopleScheduler(client.app.state.db, None, None, ask or _fake_ask(calls))


def _at(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=dt.KST)


def test_d14_makes_once_and_sends_android_owner_only(client):  # noqa: F811
    owner = login(client, OWNER)
    _family(client, owner)
    oid, fid = _uid(client, OWNER), _uid(client, FAMILY)
    _, [d14] = _add(client, oid, "아버지", "아버지", FATHER, budget_won=100000)
    _add(client, fid, "할머니", "할머니", _solar_in(14))
    calls = []
    sch = _sched(client, calls)
    assert sch.tick(_at(TODAY, 8, 50)).tells == []  # 8:55 전
    early = sch.tick(_at(TODAY, 8, 56))
    assert early.tells == [] and len(calls) == 2  # 만들기는 두 목록 다(가족 목록은 화면으로만)
    done = sch.tick(_at(TODAY, 9, 0))
    assert len(calls) == 2  # 다시 만들지 않는다
    [t] = done.tells
    assert t.user_id == oid and t.title == "아버지 생신 2주 전 — 12월 28일(월)"
    assert t.body == "선물 후보 3개(10만원 안)와 메시지 초안을 준비했어요. 음력 11월 20일."
    assert t.link == {"menu": "people", "route": "people/item", "params": json.dumps({"id": d14})}
    # 재시작(새 스케줄러)해도 같은 단계는 다시 안 보낸다
    assert _sched(client, calls).tick(_at(TODAY, 9, 30)).tells == []
    # D-3: AI 0번, 같은 초안으로 알림
    d3 = TODAY + timedelta(days=11)
    [t3] = _sched(client, calls).tick(_at(d3, 9, 1)).tells
    assert len(calls) == 2 and t3.title == "아버지 생신 3일 전 — 12월 28일(월)"
    # 실제 보내기: android만, kind people
    sent = []
    sch.messenger = SimpleNamespace(send=lambda *a, **k: sent.append((a, k)))
    asyncio.run(sch.deliver(done))
    assert sent[0][1]["platforms"] == {"android"} and sent[0][1]["kind"] == "people" and sent[0][0][0] == oid


def test_same_day_many_is_one_message(client):  # noqa: F811
    login(client, OWNER)
    oid = _uid(client, OWNER)
    _add(client, oid, "아버지", "아버지", _solar_in(3, label="생신"))
    _add(client, oid, "민수", "친구", _solar_in(14))
    calls = []
    [t] = _sched(client, calls).tick(_at(TODAY, 9, 5)).tells
    assert t.title == "3일 뒤 아버지 생신 · 외 1" and t.link["route"] == "people"
    assert len(calls) == 2  # 두 날 모두 14일 안이라 선물·초안을 만든다


def test_ai_failure_sends_date_only_and_retries_next_day(client):  # noqa: F811
    login(client, OWNER)
    oid = _uid(client, OWNER)
    _, [did] = _add(client, oid, "민수", "친구", _solar_in(14))
    tries = []

    def broken(system, prompt):
        tries.append(1)
        raise TimeoutError
    sch = PeopleScheduler(client.app.state.db, None, None, broken)
    [t] = sch.tick(_at(TODAY, 9, 0)).tells
    assert t.body == "선물 후보와 메시지 초안은 내일 다시 만들어요." and len(tries) == 1
    sch.tick(_at(TODAY, 9, 30))
    assert len(tries) == 1  # 같은 날은 다시 안 부른다
    calls = []
    sch.ask = _fake_ask(calls)
    sch.tick(_at(TODAY + timedelta(days=1), 8, 56))
    assert len(calls) == 1
    with client.app.state.db.open() as s:
        o = store.occ_of_date(s, oid, did, TODAY)
        assert o.made


def test_gifts_prompt_uses_tones_and_parse_rejects_bad_answers(client):  # noqa: F811
    login(client, OWNER)
    oid = _uid(client, OWNER)
    _, [did] = _add(client, oid, "아버지", "아버지", FATHER)
    with client.app.state.db.open() as s:
        for i in range(10):
            store.save_tone(s, oid, {"text": f"예시{i}", "relation": "아버지" if i == 0 else "친구", "owner_said": "1"})
        o = store.occ_of_date(s, oid, did, TODAY)
        sent = json.loads(gifts.prompt(o, store.tones(s, oid)))
    assert sent["말투 예시"][0] == "예시0" and len(sent["말투 예시"]) == gifts.TONE_SAMPLES
    assert sent["사람"]["예산"].startswith("(없음") and sent["사람"]["날"]["몇 번째"] == "66번째 생신"
    for bad in ({}, {"gifts": [], "draft": "x"}, {"gifts": [{"kind": "a"}] * 3, "draft": "x"}, {"gifts": [{"kind": "a", "price_range": "b", "why": "c"}] * 3}):
        with pytest.raises(gifts.GiftError):
            gifts.parse(bad)


# ── 8절 홈 줄 ──


def _home_card(client, headers):
    page = _screen(client, headers, "home").json()
    return next(n for n in page["body"] if n.get("type") == "card" and n.get("variant") == "tinted")


def _real_in(days, label="생신"):
    d = dt.today_kst() + timedelta(days=days)
    return [{"kind": "birthday", "label": label, "calendar": "solar", "month": d.month, "day": d.day}]


def test_home_card_line_owner_and_family(client, monkeypatch):  # noqa: F811
    from moonlet_server import morning
    owner = login(client, OWNER)
    rows = [("bus", "343 4분 · 3420 9분"), ("weather", "지금 −6°C"), ("news", "브리핑 한 줄")]
    monkeypatch.setattr(morning, "card_lines", lambda settings, now: (True, list(rows)))
    oid = _uid(client, OWNER)
    _add(client, oid, "민수", "친구", _real_in(7, "생일"))  # 8일째 — 줄 없음
    card = _home_card(client, owner)
    assert [n["headline"] for n in card["children"] if n.get("type") == "list_item"] == [r[1] for r in rows]
    _, [did] = _add(client, oid, "아버지", "아버지", _real_in(3))
    card = _home_card(client, owner)
    items = [n for n in card["children"] if n.get("type") == "list_item"]
    assert [n["headline"] for n in items] == ["343 4분 · 3420 9분", "3일 뒤 아버지 생신", "지금 −6°C"]  # 버스 다음, AI 줄은 1개까지
    assert items[1]["leading"]["name"] == "cake" and items[1]["max_lines"] == 2
    assert items[1]["action"] == {"type": "open_menu", "key": "people", "route": "people/item", "params": {"id": str(did)}}
    # 주말·공휴일(날짜 + 기온)에도 줄이 나온다
    monkeypatch.setattr(morning, "card_lines", lambda settings, now: (False, [("weather", "지금 −6°C")]))
    card = _home_card(client, owner)
    assert [n.get("headline") or n.get("text") for n in card["children"]][1:] == ["지금 −6°C", "3일 뒤 아버지 생신"]
    # 가족: 메뉴가 꺼져 있으면 없음 · 켜면 자기 목록 것만
    fam = _family(client, owner, people_on=False)
    _add(client, _uid(client, FAMILY), "할머니", "할머니", _real_in(0))
    assert not [n for n in _home_card(client, fam)["children"] if n.get("type") == "list_item"]
    _crew_people(client)
    body = json.dumps(_home_card(client, fam), ensure_ascii=False)
    assert "오늘 할머니 생신" in body and "아버지" not in body


def test_home_line_within_7_days(client):  # noqa: F811
    login(client, OWNER)
    oid = _uid(client, OWNER)
    db = client.app.state.db
    _add(client, oid, "민수", "친구", _solar_in(7))
    with db.open() as s:
        assert store.home_line(s, oid, TODAY) is None  # 8일째(7일 뒤)는 없음
        assert store.home_line(s, oid, TODAY + timedelta(days=1))[0] == "6일 뒤 민수 생일"  # 7일째는 있음
    _, [did] = _add(client, oid, "아버지", "아버지", _solar_in(3, label="생신"))
    with db.open() as s:
        assert store.home_line(s, oid, TODAY) == ("3일 뒤 아버지 생신", {"route": "people/item", "id": str(did)})
        o = store.occ_of_date(s, oid, did, TODAY)
        rem = store.reminder(s, o)
        rem.gifts, rem.draft, rem.made_at = [{"kind": "a", "price_range": "b", "why": "c"}] * 3, "초안", datetime(2026, 12, 1)
        s.commit()
        assert store.home_line(s, oid, TODAY)[0] == "3일 뒤 아버지 생신 — 초안 준비됨"
        assert store.home_line(s, oid, TODAY + timedelta(days=3))[0] == "오늘 아버지 생신 외 1"  # 그날엔 민수(4일 뒤)도 7일 안
    _add(client, oid, "할머니", "할머니", _solar_in(5, label="생신"))
    with db.open() as s:
        assert store.home_line(s, oid, TODAY) == ("3일 뒤 아버지 생신 외 1", {"route": "people"})
