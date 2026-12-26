"""앱 바 [노바]가 노바 새 대화를 연다(LEADER-1051 — 계산기 [노바]가 그리핀 새 세션의 레포 고르기를 열었다).

- 노바 버튼(`chat/new` + scope=nova)을 다는 서버 화면 = 앱 `NOVA_BUTTON_MENUS`(그 메뉴 스택에 노바 대화 앱 화면이 등록된 것).
- 앱 화면이 등록되지 않은 앱이 SDUI로 열어도 `chat/new?scope=nova`는 레포 칩이 아니라 노바 새 대화를 그리고, 보내면 노바 대화를 연다.
"""

import re
from pathlib import Path

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_calc import action, screen
from test_cc import FAMILY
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
    assert with_button == {"news", "calc", "stock"} | SDUI_ONLY
    src = CLIENT_SCREEN.read_text()
    (menus,) = re.findall(r"NOVA_BUTTON_MENUS = setOf\(([^)]*)\)", src)
    keys = {re.search(rf'const val {name.strip()} = "([^"]+)"', src).group(1) for name in menus.split(",")}
    assert keys == with_button - SDUI_ONLY, "서버가 노바 버튼을 다는 메뉴는 앱 MENU_SCREENS·NOVA_BUTTON_MENUS에도 등록한다"


# 앱 배포 없이 낸 메뉴(생일·기념일, LEADER-1344 명세 9절 '서버만') — 앱 화면을 등록하기 전에는 [노바]가 SDUI 노바 새 대화(아래 시험,
# test_people.test_sdui_nova_new_from_people)로 열린다. 다음 앱 배포 때 앱에 등록하면 여기서 뺀다
# 요리(LEADER-1358, UX-432 '서버 반영만으로') — test_cooking_nova.test_sdui_nova_new_from_cooking
# 우리 집 부동산(LEADER-1434, UX-462 '앱 배포 없음') — 앱 바 [노바](DV-16923)·[노바에게 기사 붙이기](DV-16924) 모두 SDUI 새 대화
# (test_home_re_article.test_sdui_new_chat_hint_only_from_article_button)
# tf(LEADER-1478, UX-484 '앱 배포 필요 없음') — tf·tf/node 앱 바 [노바]는 SDUI 노바 새 대화(test_tf.test_tf_nova_sdui_new_chat_attaches)
SDUI_ONLY = {"people", "cooking", "home_re", "tf"}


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


# ── 파일·서재 노바(LEADER-1293, UX-397): 네이티브 화면이 앱 코드로 [노바]를 단다 — 서버 짝(_nova_button)은 없다 ──

PC = "0f9e8d7c-pc"
PLACES = [  # (대상, 앱 바 아래 줄)
    ("files", "파일"),
    ("files:dir:server:/Users/stella/Downloads", "파일 · 맥미니 · Downloads"),
    (f"files:file:{PC}:C:\\Users\\stella\\Documents\\메모.txt", "파일 · STELLA-PC · 메모.txt"),  # Windows 경로의 `:`·`\`
    ("files:dir:local:/storage/emulated/0/Download", "파일 · 이 휴대폰 · Download"),
    ("library", "서재"),
    (f"library:dir:{PC}:D:\\책", "서재"),
    ("library:book:local:/storage/emulated/0/Download/%EC%82%BC%EA%B5%AD%EC%A7%80%203%EA%B6%8C.txt", "서재 · 삼국지 3권.txt"),
]


class _Rc:
    def __init__(self, real):
        self.real = real

    def __getattr__(self, name):
        return getattr(self.real, name)

    @staticmethod
    def devices():
        return [{"id": PC, "host": "STELLA-PC", "online": True, "reason": None}]


def test_files_and_library_nova_new_chat_names_the_place(client):  # noqa: F811
    """새 대화 앱 바 아래 줄 = `파일 · <기기> · <폴더·파일>` / `서재 · <책>`, 안내 한 줄은 팩 안내(UX-397).
    도구: 파일은 파일 노바 도구(계획 → 확인 뒤 쓰기, LEADER-1361 3번) + tf 창구 + 파일 보내기, 서재는 tf 창구 + 파일 보내기(읽기만)."""
    from moonlet_server import nova_packs
    from moonlet_server.ccengine import profile
    owner = login(client, OWNER)
    engine(client)
    client.app.state.rc = _Rc(client.app.state.rc)
    for target, place in PLACES:
        d = client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=owner)
        assert d.status_code == 200, (target, d.text)
        d = d.json()
        assert (d["title"], d["subtitle"], d["start"]) == ("노바", place, {"scope": "nova", "target": target}), target
        first = d["greeting"]["note"].split("\n")[0]
        files = target.startswith("files")
        assert first == ("이름을 몰라도 물어보면 찾아요" if files else "읽고 있는 책과 위치를 알고 있어요")
        p = nova_packs.pack(target)
        own = nova_packs.FILES_TOOLS if files else ()
        assert p.tools == own + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
        assert set(p.tools) <= set(profile.of("nova").limit("nova", target)), "엔진이 그대로 받는다"


def test_files_and_library_nova_rejects_bad_targets_and_family(client):  # noqa: F811
    owner = login(client, OWNER)
    engine(client)
    bad = ["files:x", "files:dir:server:", "files:dir::/a", "files:book:server:/a", "library:file:server:/a", "filesx",
           "files:dir:server:/" + "가" * 200]
    for target in bad:
        assert client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=owner).status_code == 400, target
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    kid = login(client, FAMILY)
    for target in ("files", "library:book:server:/a.txt"):
        assert client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=kid).status_code in (400, 403)
        assert client.post("/api/cc/sessions", json={"scope": "nova", "target": target, "text": "뭐 있어?"},
                           headers=kid).status_code in (400, 403)


def test_files_nova_start_hands_the_screen_to_the_engine_as_hidden_context(client):  # noqa: F811
    """앱이 넘긴 '보던 화면'(폴더 항목·읽는 위치·쪽 글)은 엔진 context로(첫 질문 앞, 대화 줄에는 안 보임). 다른 팩은 받지 않는다."""
    owner = login(client, OWNER)
    e = engine(client)
    seen = "기기: 맥미니\n경로: /Users/stella/Downloads\n항목 2개\n- 보고서.pdf · 파일 · 1.2MB · 2026-12-01\n- 사진 · 폴더"
    r = client.post("/api/cc/sessions", json={"scope": "nova", "target": "files:dir:server:/Users/stella/Downloads",
                                               "text": "이 폴더에 뭐 있어?", "context": seen}, headers=owner)
    assert r.status_code == 200, r.text
    (call,) = [c for c in e.calls if c[0] == "create_session"]
    extra = call[4]
    assert extra["target"] == "files:dir:server:/Users/stella/Downloads" and extra["context"].endswith(seen)
    assert extra["context"].startswith("## 보던 화면") and "파일 메뉴" in extra["harness"]["prompt"]
    # 글이 길어도 2만 자까지만 싣는다
    client.post("/api/cc/sessions", json={"scope": "nova", "target": "library:book:server:/a.txt", "text": "요약해 줘",
                                          "context": "가" * 30_000}, headers=owner)
    assert len([c for c in e.calls if c[0] == "create_session"][-1][4]["context"]) < 20_100
    # 계산기 노바는 context를 받지 않는다(맥락은 서버가 만든다)
    client.post("/api/cc/sessions", json={"scope": "nova", "target": "calc", "text": "계산해 줘", "context": "x"}, headers=owner)
    assert "context" not in [c for c in e.calls if c[0] == "create_session"][-1][4]


def test_app_sent_first_message_is_marked_auto(client):  # noqa: F811
    """주간 정리안(LEADER-1362 3번): 알림·첫 화면 줄이 연 대화의 첫 말은 앱이 대신 보냈다 → 엔진 origin "auto"(확인 말로 안 친다).
    사람이 친 첫 말은 표시가 없다."""
    owner = login(client, OWNER)
    e = engine(client)
    client.post("/api/cc/sessions", json={"scope": "nova", "target": "files", "text": "이번 주 정리안 보여 줘", "context": "정리안 id: 3",
                                          "auto": True}, headers=owner)
    client.post("/api/cc/sessions", json={"scope": "nova", "target": "files", "text": "다운로드 정리해 줘"}, headers=owner)
    first, second = [c[4] for c in e.calls if c[0] == "create_session"]
    assert first["origin"] == "auto" and first["context"].endswith("정리안 id: 3")
    assert "origin" not in second
