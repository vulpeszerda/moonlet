"""노바 앱 화면이 없는 메뉴 스택(계산기 — 지금 깔린 앱)이 노바를 SDUI로 열 때의 [⋮]와 이전 대화(집주인 지시 LEADER-1056).

앱 화면 노바와 같은 메뉴: 새 대화 [⋮] = 이전 대화, 대화 [⋮] = 이전 대화 · 새 대화(nova_packs.menu).
이전 대화(`admin.cc?scope=nova&target=…`)·보관함은 그 메뉴 노바 대화만 — 그리핀 세션이 섞이지 않는다.
"""

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server.ui.compat import CHAT_NAMES_RENDERER, SHEET_RENDERER

from test_api import OWNER, login
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

NEW = {"X-Moonlet-UI": str(CHAT_NAMES_RENDERER)}
CALC = {"scope": "nova", "target": "calc"}
NOVA_CALC = {**fx._tf_chat(41, "취득세 계산해 줘", "idle", 60), "model": "claude-sonnet-5", "scope": "nova", "target": "calc"}
NOVA_OTHER = {**fx._tf_chat(42, "버튼 색 얘기", "idle", 90), "model": "claude-sonnet-5", "scope": "nova", "target": "admin.cc"}
NOVA_CLOSED = {**fx._tf_chat(43, "지난 양도세", "closed", 900), "model": "claude-sonnet-5", "scope": "nova", "target": "calc"}
CHAT = ("admin.cc", "chat")  # 렌더러 31부터 소속 대화 경로는 새 이름(chat/…)으로 나간다(chat_routes.retarget)


def nodes(data):
    if isinstance(data, dict):
        yield data
        for v in data.values():
            yield from nodes(v)
    elif isinstance(data, list):
        for v in data:
            yield from nodes(v)


def texts(data) -> set[str]:
    return {v for n in nodes(data) for k, v in n.items() if k in ("text", "title", "label", "headline") and isinstance(v, str)}


def menu_button(screen: dict) -> dict:
    """앱 바 [⋮] 하나(앱 화면과 같은 설명 '세션 메뉴')."""
    found = [a for a in screen.get("actions") or [] if a.get("description") == "세션 메뉴"]
    assert len(found) == 1, screen.get("actions")
    return found[0]


def rows_of(sheet_cmd: dict) -> list[tuple[str, str, dict]]:
    """[⋮] 시트의 줄 → (글, 가는 경로, params)."""
    return [(n["headline"], n["action"]["route"], n["action"].get("params") or {}) for n in nodes(sheet_cmd)
            if n.get("type") == "list_item" and isinstance(n.get("action"), dict) and n["action"].get("type") == "navigate"]


def open_(client, owner, route, params, ui=NEW):
    r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=owner | ui)
    assert r.status_code == 200, (route, r.text)
    return r.json()


def engine(client, *rows):
    e = FakeEngine()
    e.scoped_ = list(rows)
    client.app.state.cc = e
    return e


def test_sdui_nova_new_menu_has_history_only(env):
    """새 대화 [⋮]: 이전 대화 한 줄 — 앱 화면 nova.new와 같다(이미 새 대화라 '새 대화' 줄은 없다)."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_CALC)
    d = open_(client, owner, "admin.cc/new", CALC)
    cmd = menu_button(d)["action"]
    assert cmd["type"] == "sheet"
    rows = rows_of(cmd)
    assert [r[0] for r in rows] == ["이전 대화"], rows
    assert rows[0][1] in CHAT and rows[0][2] == CALC


def test_sdui_nova_session_menu_is_the_nova_menu(env):
    """노바 대화 [⋮]: 이전 대화 · 새 대화(앱 화면 chat_plugins nova menu=). 그리핀 세션 메뉴(제목 바꾸기·링크·보관)가 아니다."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_CALC)
    d = open_(client, owner, "admin.cc/session", {"s": "41"})
    rows = rows_of(menu_button(d)["action"])
    assert [(t, r in CHAT, p) for t, r, p in rows] == [("이전 대화", True, CALC), ("새 대화", False, CALC)], rows
    assert rows[1][1] in ("admin.cc/new", "chat/new")
    # 그리핀 대화는 그대로 그리핀 세션 메뉴
    g = open_(client, owner, "admin.cc/session", {"s": "3"})
    assert "제목 바꾸기" in texts(menu_button(g)["action"])


def test_old_renderer_goes_straight_to_history(env):
    """시트를 모르는 앱(렌더러 12 아래)은 [⋮]가 이전 대화로 바로 간다."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_CALC)
    old = {"X-Moonlet-UI": str(SHEET_RENDERER - 1)}
    d = open_(client, owner, "admin.cc/session", {"s": "41"}, old)
    cmd = menu_button(d)["action"]
    assert cmd["type"] == "navigate" and cmd["route"] in CHAT and cmd["params"] == CALC


def test_sdui_history_lists_only_that_menus_nova_chats(env):
    """이전 대화(SDUI): 그 메뉴(calc) 노바 대화만 — 그리핀 세션·다른 메뉴 노바 대화가 섞이지 않는다. 그리핀 첫 화면(레포 목록)이 아니다."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_CALC, NOVA_OTHER, NOVA_CLOSED)
    for route in ("admin.cc", "chat"):
        d = open_(client, owner, route, CALC)
        seen = texts(d)
        assert d["title"] == "이전 대화" and "취득세 계산해 줘" in seen, (route, seen)
        assert "버튼 색 얘기" not in seen and "지난 양도세" not in seen
        assert not seen & {s["title"] for s in fx.SESSIONS}, seen & {s["title"] for s in fx.SESSIONS}  # 그리핀 세션 없음
        assert not seen & {r["name"] for r in FakeEngine().repos()}  # 그리핀 첫 화면(레포 줄)이 아니다
        assert d["fab"]["action"]["route"] in ("admin.cc/new", "chat/new") and d["fab"]["action"]["params"] == CALC
        archive = [a for a in d["actions"] if a.get("description") == "보관함"]
        assert archive and archive[0]["action"]["route"] in ("admin.cc/archive", "chat/archive") and archive[0]["action"]["params"] == CALC
    a = open_(client, owner, "admin.cc/archive", CALC)
    seen = texts(a)
    assert a["title"] == "보관함" and "지난 양도세" in seen and "취득세 계산해 줘" not in seen
    assert not seen & {s["title"] for s in fx.SESSIONS}
    # 그리핀 목록·보관함은 그대로(scope 없음)
    g = open_(client, owner, "admin.cc", {})
    assert "취득세 계산해 줘" not in texts(g)


def test_history_row_opens_the_nova_chat_and_archive_works_on_list(env):
    """이전 대화 줄을 누르면 그 노바 대화(→ [⋮]가 노바 메뉴), 줄 밀어 보관은 목록에서 바로 된다."""
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, NOVA_CALC)
    d = open_(client, owner, "admin.cc", CALC)
    row = next(n for n in nodes(d) if n.get("key") == "s:41")
    assert row["action"]["route"] in ("admin.cc/session", "chat/session") and row["action"]["params"] == {"s": "41"}
    body = {"route": "admin.cc", "params": CALC, "action": "archive", "args": {"s": "41"}, "form": {}}
    r = client.post("/api/ui/action", json=body, headers=owner | NEW)
    assert r.status_code == 200, r.text
    assert ("close", 41, "keep") in [c[:3] for c in e.calls if c and c[0] == "close"]
    body = {"route": "admin.cc", "params": CALC, "action": "search", "args": {"q": "취득세"}, "form": {}}
    assert client.post("/api/ui/action", json=body, headers=owner | NEW).status_code == 200
