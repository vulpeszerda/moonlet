"""미리보기 화면·API(집주인 지시 LEADER-1472, 설계 AR-69 PR-2, UX 명세 DV-22131).

- 1절 권한·메뉴: '작업' 할 일 다음, 역할 권한(칩), Captain만 자동. 권한이 없으면 메뉴·화면·표 발급 없음(403).
- 2절 API: 목록·열기 표(preview 권한) · 공개 링크·끊기·닫기(집주인만, 만료 1·6·24시간 필수).
- 3절 목록: 줄(제목·부제 두 줄·공개 알약·⋮) · 줄 누르기 = 새 표로 열기 · [⋮] 시트(가족은 한 줄) · 빈 화면(집주인·가족) · 엔진 꺼짐.
- 5절 공개 링크 만들기: 집주인만, 기본 1시간, 만들고 공유 → 목록으로.
- 7절 대화 카드(열림·닫힘). 6절 그리핀 홈 [⋮] 관리 카드 '미리보기' 줄(PR-3 — 앱이 상태 preview 수로 같은 줄을 만든다, test_cc_store 고정본).
- 4절 2단계(PR-3): open_url의 web 속성 · 앱 안 웹뷰 화면의 액션 web(새 표·제목·주소)·menu(⋮ 시트).
"""

import time

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server import cc_view
from moonlet_server.catalog import DEFAULT_ADDITIONS, SYSTEM_ROLES
from moonlet_server.cc import closed_previews, shown_events
from moonlet_server.models import Role, RolePermission
from moonlet_server.ui.screens import cc as ui_cc
from moonlet_server.ui.screens import preview as pv
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_cc import FAMILY, _screen, _texts, action
from test_ui import walk

PID = "k3f9a1b2"


def _engine(client) -> FakeEngine:
    fake = client.app.state.cc = FakeEngine()
    fake.previews_ = fx.previews_fixture()
    return fake


def _family(client, owner, on: bool):
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    if on:
        with client.app.state.db.open() as s:
            crew = s.get(Role, "crew")
            crew.permissions.append(RolePermission(permission_key="preview"))
            s.commit()
    return login(client, FAMILY)


def _rows(page) -> list[dict]:
    """목록 카드의 줄(시트 안 줄은 빼고) — 첫 노드 = card(padding="none")."""
    assert page["body"][0]["type"] == "card" and page["body"][0]["padding"] == "none"
    return page["body"][0]["children"]


def _effects(r):
    assert r.status_code == 200, r.text
    return r.json()["effects"]


# ── 1절 ──

def test_menu_in_work_after_checklist_role_permission(client):  # noqa: F811
    owner = login(client, OWNER)
    menus = [m for m in client.get("/api/me", headers=owner).json()["menus"] if m["group_title"] == "작업"]
    keys = [m["key"] for m in menus]
    assert keys[keys.index("checklist") + 1] == "preview"  # '할 일' 다음
    item = next(m for m in menus if m["key"] == "preview")
    assert item["title"] == "미리보기" and item["icon"] == "language" and item["icon_path"] and item["pin"] is None
    assert all("preview" not in r.default_permissions for r in SYSTEM_ROLES if r.key != "captain")
    assert not any(p == "preview" for _, p in DEFAULT_ADDITIONS)
    assert "preview" in [p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()]  # 역할 화면 칩


def test_no_permission_no_menu_no_ticket(client):  # noqa: F811
    owner = login(client, OWNER)
    _engine(client)
    fam = _family(client, owner, on=False)
    assert "preview" not in [m["key"] for m in client.get("/api/me", headers=fam).json()["menus"]]
    assert _screen(client, fam, "preview").status_code == 403
    assert action(client, fam, "preview", "open", args={"id": PID}).status_code == 403
    assert client.get("/api/cc/previews", headers=fam).status_code == 403
    assert client.post(f"/api/cc/previews/{PID}/open", headers=fam).status_code == 403


# ── 3절 목록 ──

def test_owner_list_rows_pill_and_hint(client):  # noqa: F811
    owner = login(client, OWNER)
    _engine(client)
    page = _screen(client, owner, "preview").json()
    assert page["title"] == "미리보기" and page["bg"] == "bg_grouped" and not page.get("actions")
    rows = _rows(page)
    assert [r["headline"] for r in rows] == ["가계부 대시보드", "포트 3000"]
    assert rows[0]["supporting"] == "포트 5173 · 10분 전 열림\nledger-web · 가계부 화면 만들기"  # 뒤가 잘려도 포트·연 시각은 보인다(#1166)
    assert rows[1]["supporting"] == "2시간 전 열림"  # 제목이 이미 '포트 3000'이고 레포·세션이 없다
    assert rows[0]["action"] == {"type": "call", "name": "open", "args": {"id": PID}}  # 표는 화면 JSON에 싣지 않는다
    assert "__moonlet/open" not in str(page)
    pills = [[n["label"] for n in walk(r["trailing"]) if n.get("type") == "status"] for r in rows]
    assert pills == [["공개 · 52분"], []]
    assert all(any(n.get("type") == "icon_button" for n in walk(r["trailing"])) for r in rows)  # ⋮는 늘
    assert all(r["leading"]["children"][0]["path"] == pv.icon_badge("language")["children"][0]["path"] for r in rows)
    assert "열려요. 30분 동안 아무도 안 보면 저절로 닫혀요." in _texts(page)[-1]  # 첫 문장은 앱마다(test_hint_says_in_app_for_webview_apps)


def test_open_gives_fresh_ticket_and_closed_toast(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = _engine(client)
    first = _effects(action(client, owner, "preview", "open", args={"id": PID}))
    second = _effects(action(client, owner, "preview", "open", args={"id": PID}))
    # web = 앱 안에서 열 화면(렌더러 45 앱) — 모르는 앱은 칸을 무시하고 url을 브라우저로(UX 명세 4절)
    assert first == [{"type": "open_url", "url": f"https://pv-{PID}.stella-forge.com/__moonlet/open?t=t1",
                      "web": {"route": "preview", "params": {"id": PID}}}]
    assert second[0]["url"].endswith("t=t2")  # 누를 때마다 새 표
    assert "web" not in _effects(action(client, owner, "preview", "browser", args={"id": PID}))[0]  # [⋮] 브라우저로 열기는 늘 밖
    gone =_effects(action(client, owner, "preview", "open", args={"id": "zzzz0000"}))
    assert gone[0] == {"type": "toast", "message": "미리보기가 닫혔어요"} and gone[1] == {"type": "reload"}
    assert ("preview_ticket", "zzzz0000") in fake.calls


def test_sheet_owner_and_family(client):  # noqa: F811
    owner = login(client, OWNER)
    _engine(client)
    page = _screen(client, owner, "preview").json()
    sheets = [n["action"] for r in _rows(page) for n in walk(r["trailing"]) if n.get("type") == "icon_button"]
    public, plain = sheets
    assert public["type"] == "sheet" and public["title"] == "가계부 대시보드"
    heads = lambda sh: [(n["headline"], n.get("color")) for n in walk(sh["body"]) if n.get("type") == "list_item"]  # noqa: E731
    assert heads(public) == [("브라우저로 열기", None), ("이 미리보기를 연 대화로", None), ("공개 링크 다시 공유", None),
                             ("공개 링크 끊기", "danger"), ("미리보기 닫기", "danger")]
    assert heads(plain) == [("브라우저로 열기", None), ("이 미리보기를 연 대화로", None), ("공개 링크 만들기", None), ("미리보기 닫기", "danger")]
    items = {n["headline"]: n for n in walk(public["body"]) if n.get("type") == "list_item"}
    assert items["공개 링크 다시 공유"]["supporting"] == "52분 남음 · 로그인 없이 열려요"
    assert items["이 미리보기를 연 대화로"]["action"] == {"type": "open_menu", "key": "admin.cc", "route": "admin.cc/session", "params": {"s": "1"}}
    assert items["공개 링크 끊기"]["action"]["confirm"] == "공개 링크를 끊을까요? 링크를 가진 사람은 더 못 열어요."
    assert items["미리보기 닫기"]["action"]["confirm"] == "이 미리보기를 닫을까요? 공개 링크도 함께 끊겨요."
    make = next(n for n in walk(plain["body"]) if n.get("headline") == "공개 링크 만들기")
    assert make["action"] == {"type": "navigate", "route": "preview/share", "params": {"id": "77c0de55"}}
    # 가족(권한 켬): '브라우저로 열기' 한 줄만, 공개 링크 주소도 안 보인다
    fam = _family(client, owner, on=True)
    fpage = _screen(client, fam, "preview").json()
    for sh in (n["action"] for r in _rows(fpage) for n in walk(r["trailing"]) if n.get("type") == "icon_button"):
        assert heads(sh) == [("브라우저로 열기", None)]
    assert "share?k=" not in str(fpage)
    assert _effects(action(client, fam, "preview", "open", args={"id": PID}))[0]["type"] == "open_url"
    for name in ("unshare", "close", "reshare"):
        assert action(client, fam, "preview", name, args={"id": PID}).status_code == 400, name  # 집주인만


def test_empty_and_engine_off(client):  # noqa: F811
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    [e] = [n for n in walk(_screen(client, owner, "preview").json()["body"]) if n.get("type") == "empty_state"]
    assert e["text"] == "열린 미리보기가 없어요\n그리핀 대화에서 \"개발 서버 미리보기 열어 줘\"라고 하면 여기에 생겨요"
    fam = _family(client, owner, on=True)
    [f] = [n for n in walk(_screen(client, fam, "preview").json()["body"]) if n.get("type") == "empty_state"]
    assert f["text"] == "열린 미리보기가 없어요\n집주인이 열면 여기에 보여요"
    client.app.state.cc = FakeEngine(off=True)
    off = _screen(client, owner, "preview").json()
    assert "세션 엔진이 꺼져 있어요" in _texts(off) and off["refresh"] == ui_cc.RECONNECT_REFRESH


def test_unshare_close_and_reshare(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = _engine(client)
    again = _effects(action(client, owner, "preview", "reshare", args={"id": PID}))
    assert again == [{"type": "share", "url": f"https://pv-{PID}.stella-forge.com/__moonlet/share?k=k1", "title": "가계부 대시보드"}]
    assert _effects(action(client, owner, "preview", "unshare", args={"id": PID}))[0]["message"] == "공개 링크를 끊었어요"
    page = _screen(client, owner, "preview").json()
    assert not [n for r in _rows(page) for n in walk(r["trailing"]) if n.get("type") == "status"]  # 알약 사라짐
    assert _effects(action(client, owner, "preview", "close", args={"id": PID}))[0]["message"] == "미리보기를 닫았어요"
    assert [p["id"] for p in fake.previews_] == ["77c0de55"] and ("preview_close", PID) in fake.calls


def test_hint_says_in_app_for_webview_apps(client):  # noqa: F811
    """목록 안내 첫 문장: 웹뷰를 아는 앱(렌더러 45, 웹 클라이언트 빼고)은 "앱 안에서", 아니면 "브라우저에서"(UX 명세 3절)."""
    owner = login(client, OWNER)
    _engine(client)
    hint = lambda h: _texts(client.post("/api/ui/screen", json={"route": "preview", "params": {}},  # noqa: E731
                                        headers=owner | h).json())[-1]
    assert hint({"X-Moonlet-UI": "45", "X-Moonlet-Client": "android/200/dev-1"}).startswith("줄을 누르면 앱 안에서 열려요. 30분")
    assert hint({"X-Moonlet-UI": "45", "X-Moonlet-Client": "desktop/200/dev-2"}).startswith("줄을 누르면 앱 안에서")
    assert hint({"X-Moonlet-UI": "45", "X-Moonlet-Client": "web//dev-3"}).startswith("줄을 누르면 브라우저에서")
    assert hint({"X-Moonlet-UI": "44", "X-Moonlet-Client": "android/199/dev-1"}).startswith("줄을 누르면 브라우저에서")


# ── 4절 2단계 앱 안 웹뷰(렌더러 45 앱 화면 preview?id=…) ──

def test_web_action_fresh_ticket_title_host_and_closed(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = _engine(client)
    got = _effects(action(client, owner, "preview", "web", params={"id": PID}))
    assert got == [{"type": "preview_web", "url": f"https://pv-{PID}.stella-forge.com/__moonlet/open?t=t1",
                    "title": "가계부 대시보드", "host": f"pv-{PID}.stella-forge.com"}]
    assert _effects(action(client, owner, "preview", "web", params={"id": PID}))[0]["url"].endswith("t=t2")  # 다시 열면 새 표
    assert _effects(action(client, owner, "preview", "web", params={"id": "77c0de55"}))[0]["title"] == "포트 3000"
    # 앱 링크·대화 카드로 왔는데 닫혔으면: 토스트 + 그 화면을 빼고 목록으로(UX 명세 3절 ?id)
    gone = _effects(action(client, owner, "preview", "web", params={"id": "zzzz0000"}))
    assert gone == [{"type": "toast", "message": "미리보기가 닫혔어요"}, {"type": "back"},
                    {"type": "navigate", "route": "preview", "params": {}}]
    assert ("preview_ticket", "zzzz0000") not in fake.calls  # 목록에 없으면 표를 받지 않는다
    fam = _family(client, owner, on=False)
    assert action(client, fam, "preview", "web", params={"id": PID}).status_code == 403


def test_web_menu_sheet_and_close_leaves_the_page(client):  # noqa: F811
    """앱 바 ⋮ = 목록 줄 [⋮]과 같은 시트(누를 때마다 새로). 웹뷰에서 닫으면 그 화면을 빼고(back), 끊으면 화면을 그대로 둔다."""
    owner = login(client, OWNER)
    fake = _engine(client)
    [sh] = _effects(action(client, owner, "preview", "menu", params={"id": PID}))
    heads = [n["headline"] for n in walk(sh["body"]) if n.get("type") == "list_item"]
    assert sh["type"] == "sheet" and heads == ["브라우저로 열기", "이 미리보기를 연 대화로", "공개 링크 다시 공유", "공개 링크 끊기", "미리보기 닫기"]
    items = {n["headline"]: n["action"] for n in walk(sh["body"]) if n.get("type") == "list_item"}
    assert items["미리보기 닫기"]["args"] == {"id": PID, "web": "1"} and items["공개 링크 끊기"]["args"] == {"id": PID, "web": "1"}
    assert _effects(action(client, owner, "preview", "unshare", params={"id": PID}, args=items["공개 링크 끊기"]["args"])) == [
        {"type": "toast", "message": "공개 링크를 끊었어요"}]
    assert _effects(action(client, owner, "preview", "close", params={"id": PID}, args=items["미리보기 닫기"]["args"])) == [
        {"type": "toast", "message": "미리보기를 닫았어요"}, {"type": "back"}]
    assert ("preview_close", PID) in fake.calls
    assert _effects(action(client, owner, "preview", "menu", params={"id": PID})) == [{"type": "toast", "message": "미리보기가 닫혔어요"}]
    fam = _family(client, owner, on=True)
    [fsh] = _effects(action(client, fam, "preview", "menu", params={"id": "77c0de55"}))
    assert [n["headline"] for n in walk(fsh["body"]) if n.get("type") == "list_item"] == ["브라우저로 열기"]  # 가족은 한 줄


# ── 6절 그리핀 홈 [⋮] 관리 카드 ──

def test_griffin_manage_card_preview_row(client):  # noqa: F811
    """관리 카드: 예약 작업 · 미리보기 · 보관함(v4 앱 — 레포 관리 줄이 없다). 부제는 열린 수, 없으면 안내 글. 상태에는 preview 수."""
    owner = login(client, OWNER)
    fake = _engine(client)
    v = cc_view.HOME_REPO_SHEET_VERSION
    manage = client.get("/api/cc/list", params={"v": v}, headers=owner).json()["menu"][-1]
    assert [m["title"] for m in manage] == ["예약 작업", "미리보기", "보관함"]
    row = manage[1]
    assert row == {"icon": "language", "title": "미리보기", "note": "열린 개발 서버 2개", "do": {"route": "preview", "params": {}}}
    assert client.get("/api/cc/state", headers=owner).json()["preview"] == 2
    fake.previews_ = []
    manage = client.get("/api/cc/list", params={"v": v}, headers=owner).json()["menu"][-1]
    assert manage[1]["note"] == "그리핀이 띄운 개발 서버를 열어 봐요"
    assert client.get("/api/cc/state", headers=owner).json()["preview"] == 0
    old = client.get("/api/cc/list", params={"v": 3}, headers=owner).json()["menu"][-1]
    assert "미리보기" not in [m["title"] for m in old]  # 옛 앱(지구본 아이콘을 모름)은 '전체' 메뉴로


# ── 5절 공개 링크 만들기 ──

def test_share_screen_owner_only_default_one_hour(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = _engine(client)
    page = _screen(client, owner, "preview/share", {"id": "77c0de55"}).json()
    assert page["title"] == "공개 링크 만들기" and page["bg"] == "bg_grouped"
    [seg] = [n for n in walk(page["body"]) if n.get("type") == "chips"]
    assert seg["style"] == "segmented" and seg["value"] == "1" and [o["label"] for o in seg["options"]] == ["1시간", "6시간", "24시간"]
    # 카드 바탕은 color(카드 모양 안) — bg는 카드 뒤 네모에 칠해져 흰 카드의 모서리에만 비친다
    warn = next(n for n in page["body"] if n.get("type") == "card" and n.get("color") == "warning_bg")
    assert "bg" not in warn
    assert any(r.get("bold") and r["text"] == "로그인 없이" for t in walk(warn) for r in t.get("runs") or [])
    [btn] = [n for n in walk(page["body"]) if n.get("type") == "button"]
    assert btn["label"] == "링크 만들고 공유" and btn["width"] == "fill"
    out = _effects(action(client, owner, "preview/share", "make", params={"id": "77c0de55"}, args={"id": "77c0de55"},
                          form={"hours": "1"}))
    assert out[0]["type"] == "share" and "/__moonlet/share?k=" in out[0]["url"] and out[1] == {"type": "back"}
    assert ("preview_public", "77c0de55", 1) in fake.calls
    row = next(n for n in _rows(_screen(client, owner, "preview").json()) if n.get("headline") == "포트 3000")
    assert [n["label"] for n in walk(row["trailing"]) if n.get("type") == "status"] == ["공개 · 59분"]
    for bad in ("", "2", "48"):  # 만료 없음·목록 밖은 거절
        r = action(client, owner, "preview/share", "make", args={"id": "77c0de55"}, form={"hours": bad})
        assert r.status_code == 400, bad
    # 공유 시트를 모르는 옛 앱(렌더러 32)은 링크 복사
    old = client.post("/api/ui/action", json={"route": "preview/share", "params": {}, "action": "make", "args": {"id": PID},
                                              "form": {"hours": "6"}}, headers=owner | {"X-Moonlet-UI": "32"}).json()["effects"]
    assert old[0]["type"] == "copy" and old[0]["message"] == "링크를 복사했어요"
    fam = _family(client, owner, on=True)
    assert _screen(client, fam, "preview/share", {"id": PID}).status_code == 400
    assert action(client, fam, "preview/share", "make", args={"id": PID}, form={"hours": "1"}).status_code == 400


def test_share_first_card_does_not_repeat_port(client):  # noqa: F811
    """제목이 없으면 제목 자리가 '포트 N'이라 회색 글에서 포트를 빼고, 남는 글이 없으면 회색 글도 뺀다(#1166)."""
    owner = login(client, OWNER)
    fake = _engine(client)

    def first_card(pid):
        return [n["text"] for n in _screen(client, owner, "preview/share", {"id": pid}).json()["body"][0]["children"]]

    assert first_card(PID) == ["가계부 대시보드", "ledger-web · 포트 5173"]
    assert first_card("77c0de55") == ["포트 3000"]
    next(p for p in fake.previews_ if p["id"] == "77c0de55")["repo"] = "ledger-web"
    assert first_card("77c0de55") == ["포트 3000", "ledger-web"]


def test_left_label_boundaries():
    now = 1000.0
    assert pv.left_label(None, now) is None and pv.left_label(now - 1, now) is None
    assert pv.left_label(now + 30, now) == "1분" and pv.left_label(now + 3599, now) == "59분"
    assert pv.left_label(now + 3600, now) == "1시간" and pv.left_label(now + 24 * 3600, now) == "24시간"


# ── 2절 API ──

def test_rest_api_permissions(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = _engine(client)
    rows = client.get("/api/cc/previews", headers=owner).json()
    assert [r["id"] for r in rows] == [PID, "77c0de55"] and rows[0]["public_url"]
    assert client.post(f"/api/cc/previews/{PID}/open", headers=owner).json()["url"].endswith("/__moonlet/open?t=t1")
    assert client.post("/api/cc/previews/zzzz0000/open", headers=owner).status_code == 404
    for bad in ({}, {"hours": 2}, {"hours": 25}):
        assert client.post(f"/api/cc/previews/{PID}/public", json=bad, headers=owner).status_code in (400, 422), bad
    assert client.post(f"/api/cc/previews/{PID}/public", json={"hours": 24}, headers=owner).json()["expires_at"] > time.time() + 23 * 3600
    fam = _family(client, owner, on=True)
    assert all("public_url" not in r for r in client.get("/api/cc/previews", headers=fam).json())
    assert client.post(f"/api/cc/previews/{PID}/open", headers=fam).status_code == 200
    assert client.post(f"/api/cc/previews/{PID}/public", json={"hours": 1}, headers=fam).status_code == 403
    assert client.delete(f"/api/cc/previews/{PID}/public", headers=fam).status_code == 403
    assert client.delete(f"/api/cc/previews/{PID}", headers=fam).status_code == 403
    assert client.delete(f"/api/cc/previews/{PID}/public", headers=owner).status_code == 200
    assert client.delete(f"/api/cc/previews/{PID}", headers=owner).status_code == 200
    assert ("preview_close", PID) in fake.calls


# ── 6절 그리핀 홈 · 7절 대화 카드 ──

def _notice(seq, state, pid=PID):
    return {"seq": seq, "kind": "notice", "at": fx.NOW, "data": {
        "text": f"🌐 미리보기 {'열림' if state == 'open' else '닫음'}", "preview": pid, "preview_state": state, "title": "가계부 대시보드",
        "port": 5173}}


def test_chat_card_open_then_closed():
    opened = _notice(1, "open")
    card = ui_cc.event_node(opened)
    texts = [n["text"] for n in walk(card) if n.get("type") == "text"]
    assert texts == ["미리보기 열림", "가계부 대시보드 · 포트 5173"] and card["bg"] == "surface_container_high"
    [btn] = [n for n in walk(card) if n.get("type") == "button"]
    assert btn["label"] == "열기" and btn["variant"] == "text" and "enabled" not in btn
    assert btn["action"] == {"type": "navigate", "route": "preview", "params": {"id": PID}}
    assert "share" not in str(card) and "공개" not in str(card)  # 공개 링크 버튼 없음(UP-445 A)
    # 뒤에 닫힘 알림이 오면 "미리보기 닫힘" · [열기] 꺼짐. 닫힘 알림 자체는 지금처럼 한 줄
    events = shown_events([opened, _notice(2, "open", "other000"), _notice(3, "closed")])
    shut = ui_cc.event_node(events[0])
    assert [n["text"] for n in walk(shut) if n.get("type") == "text"][0] == "미리보기 닫힘"
    assert next(n for n in walk(shut) if n.get("type") == "button")["enabled"] is False
    assert "enabled" not in next(n for n in walk(ui_cc.event_node(events[1])) if n.get("type") == "button")
    assert ui_cc.event_node(events[2])["type"] == "text"
    assert closed_previews([opened]) == [opened]  # 닫힘이 없으면 그대로
    # 네이티브 대화: 같은 카드를 답 안 UI 블록으로(지금 앱이 그대로 그린다)
    item = cc_view.line_item(events[0], None, None)
    assert item["type"] == "answer" and item["doc"][0]["t"] == "ui" and item["doc"][0]["node"] == shut
    assert cc_view.line_item(events[2], None, None)["type"] == "line"
