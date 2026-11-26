"""앱 바 [노바]가 노바 새 대화를 연다(LEADER-1051 — 계산기 [노바]가 그리핀 새 세션의 레포 고르기를 열었다).

- 노바 버튼(`chat/new` + scope=nova)을 다는 서버 화면 = 앱 `NOVA_BUTTON_MENUS`(그 메뉴 스택에 노바 대화 앱 화면이 등록된 것).
- 앱 화면이 등록되지 않은 앱이 SDUI로 열어도 `chat/new?scope=nova`는 레포 칩이 아니라 노바 새 대화를 그리고, 보내면 노바 대화를 연다.
"""

import re
from pathlib import Path

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_calc import action, screen
from test_nova import engine

SERVER = Path(__file__).resolve().parents[1]
CLIENT_SCREEN = SERVER.parent / "client/shared/ui/src/commonMain/kotlin/com/stellaforge/moonlet/ui/sdui/ServerScreen.kt"


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_every_nova_button_menu_is_registered_in_app():
    """서버 화면 파일(메뉴 키 = 파일 이름) 중 노바 버튼을 다는 것 = 앱이 노바 대화 앱 화면을 등록한 메뉴."""
    with_button = {f.stem for f in (SERVER / "moonlet_server/ui/screens").glob("*.py")
                   if re.search(r'navigate\("chat/new", scope=', f.read_text())}
    assert with_button == {"news", "calc", "stock"}
    src = CLIENT_SCREEN.read_text()
    (menus,) = re.findall(r"NOVA_BUTTON_MENUS = setOf\(([^)]*)\)", src)
    keys = {re.search(rf'const val {name.strip()} = "([^"]+)"', src).group(1) for name in menus.split(",")}
    assert keys == with_button, "서버가 노바 버튼을 다는 메뉴는 앱 MENU_SCREENS·NOVA_BUTTON_MENUS에도 등록한다"


def test_sdui_nova_new_is_nova_chat_not_repo_picker(client):  # noqa: F811
    owner = login(client, OWNER)
    e = engine(client)
    for route in ("chat/new", "admin.cc/new"):
        for target, place in (("calc", "부동산 계산기"), ("calc:loan", "부동산 계산기"), ("news", "브리핑")):
            page = screen(client, owner, route, scope="nova", target=target).json()
            nodes = list(_walk(page))
            assert page["title"] == "노바" and place in page.get("subtitle", ""), (route, target, page.get("subtitle"))
            assert not [n for n in nodes if n.get("type") == "chips"], "레포·에이전트 칩이 없다"
            assert not any(n.get("text") in ("레포", "새 세션") for n in nodes)
            assert any(n.get("text") == "노바에게 물어봐요" for n in nodes)
            send = page["composer"]["send"]
            assert (send["name"], send["args"]) == ("start", {"scope": "nova", "target": target})
    # 없는 대상은 그리핀 새 세션으로 새지 않고 거절
    assert screen(client, owner, "chat/new", scope="nova", target="calcx").status_code == 400
    # 보내면 노바 대화(그 대상·노바 하네스)를 열고 대화로
    r = action(client, owner, "chat/new", "start", params={"scope": "nova", "target": "calc:loan"},  # 앱은 화면 params·send args를 함께 싣는다
               args={"scope": "nova", "target": "calc:loan"}, form={"text": "대출이자 계산해 줘"})
    assert r.status_code == 200, r.text
    (call,) = [c for c in e.calls if c[0] == "create_session"]
    assert call[4]["scope"] == "nova" and call[4]["target"] == "calc:loan" and call[4]["harness"]["tools"]
    assert any(c.get("route") in ("admin.cc/session", "chat/session") for c in _walk(r.json())), r.json()
