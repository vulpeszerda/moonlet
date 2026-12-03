"""공통 대화 화면 경로의 새 이름 `chat/…`(집주인 지시 LEADER-936 2단계, chat_routes.py).

노바·tf 모듈 대화는 렌더러 31 이상 앱에 새 이름을, 30 이하 앱에 옛 이름(`admin.cc/…`)을 보낸다. 서버는 두 이름을 다 받는다.
그리핀은 자기 메뉴 키 이름 그대로다. 이용 기록은 등록된 이름(`admin.cc/…`)으로 남는다.
"""

import re
from pathlib import Path

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server import cc, chat_routes, nova, tf_chat
from moonlet_server.ui.compat import CHAT_NAMES_RENDERER

from test_api import OWNER, login
from test_tf_module import make_home
from test_usage import rows
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

NEW = {"X-Moonlet-UI": str(CHAT_NAMES_RENDERER)}
OLD = {"X-Moonlet-UI": str(CHAT_NAMES_RENDERER - 1)}
NOVA = {"scope": "nova", "target": "admin.cc"}
TF = {"scope": "tf_module", "target": fx.TF_MODULE_TARGET}
NOVA_IDLE = {**fx._tf_chat(41, "버튼 색 얘기한 세션 찾아줘", "idle", 60), "model": "claude-sonnet-5", "scope": "nova", "target": "admin.cc"}
APP_ROUTES = Path(__file__).parents[2] / "client/shared/ui/src/commonMain/kotlin/com/stellaforge/moonlet/ui/chat"


def engine(client, *rows_) -> FakeEngine:
    e = FakeEngine()
    e.scoped_ = list(rows_)
    client.app.state.cc = e
    return e


def routes(data) -> set[str]:
    """데이터 안 모든 `route` 칸."""
    if isinstance(data, dict):
        return ({data["route"]} if isinstance(data.get("route"), str) else set()) | {r for v in data.values() for r in routes(v)}
    if isinstance(data, list):
        return {r for v in data for r in routes(v)}
    return set()


def test_alias_table_is_the_apps_table_and_scopes_are_the_plugins():
    """앱 ChatRoutes.kt CHAT_ROUTE_ALIASES와 같은 표 — 한쪽만 고치면 여기서 걸린다."""
    consts = {}
    for f in APP_ROUTES.glob("*.kt"):
        consts |= dict(re.findall(r'const val (\w+) = "([^"]+)"', f.read_text()))
    src = (APP_ROUTES / "ChatRoutes.kt").read_text()
    app = {new: consts.get(old, old.strip('"')) for new, old in re.findall(r'"(chat[^"]*)" to ("[^"]+"|\w+)', src)}
    assert app == chat_routes.ALIASES
    assert chat_routes.SCOPED == {tf_chat.SCOPE, nova.SCOPE}
    assert chat_routes.outgoing("admin.cc/session", CHAT_NAMES_RENDERER) == "chat/session"
    assert chat_routes.outgoing("admin.cc/session", CHAT_NAMES_RENDERER - 1) == "admin.cc/session"
    assert chat_routes.outgoing("admin.cc/repo", CHAT_NAMES_RENDERER) == "admin.cc/repo"  # 그리핀만 쓰는 화면은 새 이름이 없다
    # 경로 칸만 바꾼다 — 메뉴 키(menu)·소속 대상(target = 메뉴 키)은 경로가 아니다
    cmd = {"type": "open_menu", "menu": "admin.cc", "route": "admin.cc/new", "params": NOVA}
    assert chat_routes.retarget([cmd], CHAT_NAMES_RENDERER) == [{**cmd, "route": "chat/new"}]
    assert chat_routes.retarget([cmd], CHAT_NAMES_RENDERER - 1) == [cmd]


def test_nova_sends_new_names_only_to_apps_that_know_them(env):
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_IDLE)
    for path, params in (("/api/cc/new", NOVA), ("/api/cc/list", NOVA), ("/api/cc/list", {**NOVA, "archive": 1}),
                         ("/api/cc/sessions/41", {})):
        new = client.get(path, params=params, headers=owner | NEW).json()
        old = client.get(path, params=params, headers=owner | OLD).json()
        bare = client.get(path, params=params, headers=owner).json()  # 이 길에 헤더를 안 싣던 옛 앱
        assert not {r for r in routes(new) if r.startswith("admin.cc")}, (path, routes(new))
        assert old == bare and chat_routes.retarget(old, CHAT_NAMES_RENDERER) == new, path
    v = client.get("/api/cc/sessions/41", headers=owner | NEW).json()
    assert [i["do"] for i in v["menu"]] == [{"route": "chat", "params": NOVA}, {"route": "chat/new", "params": NOVA},
                                            {"copy": "moonlet://griffin/41", "message": "대화 링크를 복사했어요"}]  # 링크는 경로 이름이 아니다
    d = client.get("/api/cc/list", params=NOVA, headers=owner | NEW).json()
    assert d["sessions"][0]["do"] == {"route": "chat/session", "params": {"s": "41"}}
    assert d["topics"] == ["chat:scope:nova"] and cc.scope_topic("nova") == "chat:scope:nova"
    # 그리핀 대화·목록은 자기 이름 그대로
    g = client.get("/api/cc/sessions/3", headers=owner | NEW).json()
    assert "admin.cc/rename" in routes(g) and not {r for r in routes(g) if r.startswith("chat")}


def test_tf_module_chat_entry_follows_the_renderer(env):
    client, bin_dir = env
    make_home(client, bin_dir)
    owner = login(client, OWNER)
    engine(client)
    body = {"route": "tf/module", "params": {"node": "tftf:/", "addr": "/DV"}, "action": "chat_open", "args": {}, "form": {}}
    opened = lambda ui: client.post("/api/ui/action", json=body, headers=owner | ui).json()["effects"]  # noqa: E731
    assert [(e["route"], e["params"]) for e in opened(NEW)] == [("chat/new", TF)]
    assert [(e["route"], e["params"]) for e in opened(OLD)] == [("admin.cc/new", TF)]
    engine(client, fx.TF_CHAT_ARCHIVED)
    assert [e["route"] for e in opened(NEW)] == ["chat"]
    engine(client, *fx.TF_CHATS)
    d = client.get("/api/cc/list", params=TF, headers=owner | NEW).json()
    assert d["fab"]["do"] == {"route": "chat/new", "params": TF} and d["actions"][0]["do"]["route"] == "chat/archive"
    v = client.get("/api/cc/sessions/32", headers=owner | NEW).json()
    assert "chat/rename" in routes(v) and not {r for r in routes(v) if r.startswith("admin.cc")}


def test_old_and_new_names_open_the_same_screens(env):
    """옛 경로(`admin.cc/new?scope=nova&target=admin.cc`)·옛 딥링크(`griffin/<번호>`)는 그대로 열리고, 새 이름도 같은 화면·같은 동작이다.
    이용 기록은 둘 다 등록된 이름(admin.cc/…)으로 남는다 — 집계가 끊기지 않는다."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_IDLE)
    rows(client)

    def screen(route, params, ui=NEW):
        return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=owner | ui)

    old, new, same = screen("admin.cc/new", NOVA, OLD), screen("chat/new", NOVA), screen("admin.cc/new", NOVA)
    assert old.status_code == new.status_code == same.status_code == 200
    assert new.json()["body"] == same.json()["body"] and new.json()["title"] == old.json()["title"]  # 같은 렌더러면 두 이름이 같은 화면
    for route, params in (("griffin/3", {}), ("admin.cc/session", {"s": "3"}), ("chat/session", {"s": "3"}), ("chat/session", {"s": "41"})):
        r = screen(route, params)
        assert r.status_code == 200 and r.json()["title"], route
    act = {"route": "chat/new", "params": NOVA, "action": "draft", "args": {"model": "opus"}, "form": {"backend": "claude"}}
    assert client.post("/api/ui/action", json=act, headers=owner | NEW).status_code == 200
    nova._DRAFTS.clear()  # 고른 모델은 서버 메모리(사람·메뉴마다) — 다음 시험의 기본 모델을 바꾸지 않게
    for route in ("chat/rename", "admin.cc/rename"):
        assert client.get("/api/cc/page", params={"route": route, "s": "41"}, headers=owner | NEW).status_code == 200, route
    assert client.post("/api/ui/screen", json={"route": "chat/repo", "params": {}}, headers=owner | NEW).status_code == 404  # 그리핀만 쓰는 화면
    seen = {(r.name, r.target) for r in rows(client) if r.name in ("screen", "action")}
    assert ("screen", "admin.cc/new") in seen and ("action", "admin.cc/new") in seen and ("screen", "admin.cc/rename") in seen
    assert {t for _, t in seen if t and t.startswith("chat")} == {"chat/repo"}  # 없는 화면(404)만 받은 이름 그대로


def test_family_member_still_cannot_open_chat_by_new_name(env):
    """새 이름도 권한은 그대로(그리핀 메뉴 = 집주인만)."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, NOVA_IDLE)
    from test_cc import FAMILY
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    kid = login(client, FAMILY)
    for route, params in (("chat/new", NOVA), ("chat/session", {"s": "41"}), ("chat", NOVA)):
        assert client.post("/api/ui/screen", json={"route": route, "params": params}, headers=kid | NEW).status_code == 403, route
    assert client.get("/api/cc/page", params={"route": "chat/rename", "s": "41"}, headers=kid | NEW).status_code == 403
