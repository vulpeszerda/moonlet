"""그리핀 대화 화면을 쓰는 모든 대화의 [⋮]에 '대화 링크 복사'(집주인 지시 LEADER-1230, UX 명세 DV-5907).

- 메뉴 줄: tf 모듈 대화·노바(모든 팩)·롤플레이에도 링크 줄. 노바는 이전 대화·새 대화 아래 맨 끝, 세션이 없는 새 대화에는 없다.
  옛 앱 SDUI(session_menu_items·nova_menu)도 같은 줄 — 링크 줄은 이동이 아니라 복사.
- 링크 열기: 앱 밖에서 온 링크(moonlet://griffin/<번호>)는 `GET /api/cc/sessions/{sid}/home`이 알려 준 메뉴 탭에서 연다.
  가족은 자기 기사 토론 대화만 — 그리핀·남의 대화는 지금처럼 막힌다.
- 답 참조(runner.agent_refs)는 소속과 상관없이 세션 번호로 받는다.
"""

from moonlet_server import cc_view, nova_packs
from moonlet_server import chat_plugins as cp
from moonlet_server.ccengine import runner
from moonlet_server.ui.screens import cc as ui
from test_nova_guest import _setup
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

LINK = {"icon": "link", "title": "대화 링크 복사", "note": "다른 그리핀 대화·tf 티켓·메시지에 붙이면 이 대화로 바로 와요",
        "do": {"copy": "moonlet://griffin/7", "message": "대화 링크를 복사했어요"}}
CLAUDE = {"id": 7, "status": "idle", "backend": "claude", "repo_id": 0}


def _nova(target):
    return {**CLAUDE, "scope": "nova", "target": target, "scope_target": target}


def test_every_plugin_declares_the_link_slot():
    for p in cp.PLUGINS.values():
        assert p.allows("session.link"), p.scope
    assert "session.link" not in cc_view.ROLEPLAY_DROP


def test_tf_module_and_roleplay_menu_has_link_between_rename_and_archive():
    tf = {**CLAUDE, "scope": "tf_module", "target": "moonlet:/:/DV"}
    rp = {**CLAUDE, "menu": "roleplay"}
    for s in (tf, rp):
        items = cc_view.menu_items(s)
        assert items[:2] == [items[0], LINK] and items[-1]["icon"] == "archive"
        # 목록 줄 [⋮]도(list_menu가 menu_items를 쓴다)
        assert LINK in cc_view.list_menu(s)
        assert [i["title"] for i in cc_view.list_menu(s)] == ["제목 바꾸기", "대화 링크 복사", "보관하기"]
    assert [i["title"] for i in cc_view.menu_items(tf)] == ["제목 바꾸기", "대화 링크 복사", "보관하기"]
    # 롤플레이 대화 안 [⋮]는 그 사이에 디렉터·세이브(DV-14883) — 목록 줄에는 없다
    assert [i["title"] for i in cc_view.menu_items(rp)] == ["제목 바꾸기", "대화 링크 복사", "디렉터", "세이브·불러오기", "보관하기"]


def test_nova_menu_every_pack_ends_with_link_only_when_session_exists():
    for target in (*nova_packs.PACKS, "news.article:3:u2", "rp:12", "calc:jeonse"):
        items = nova_packs.menu({"id": 7, "target": target})
        assert [i["title"] for i in items] == ["이전 대화", "새 대화", "대화 링크 복사"], target
        assert items[-1] == LINK
        # 새 대화 화면(세션 번호 없음)에는 없다
        assert [i["title"] for i in nova_packs.menu({"target": target})] == ["이전 대화", "새 대화"]
        # 노바 목록 줄 [⋮](그리핀 menu_items — 노바 칸에 session.link)
        assert LINK in cc_view.list_menu(_nova(target))


def test_old_app_sdui_menus_copy_the_link():
    copy = ui.copy_link(7)
    # 롤플레이 세션도 링크 줄(예외를 걷었다)
    rows = ui.session_menu_items({"id": 7, "status": "idle", "menu": "roleplay"})
    assert [r.get("action") for r in rows if r.get("action") == copy] == [copy]
    # 노바 [⋮]: 링크 줄은 이동이 아니라 복사, 다른 줄은 이동 그대로
    sheet = ui.nova_menu({"id": 7, "target": "news"}, ui.SHEET_RENDERER, "노바")
    acts = [r.get("action") for r in str_rows(sheet)]
    assert acts[-1] == copy and all(a["type"] == "navigate" for a in acts[:-1]) and len(acts) == 3
    # 새 대화 화면(세션 없음)은 이전 대화만
    assert len(str_rows(ui.nova_menu({"target": "news"}, ui.SHEET_RENDERER, "노바", new=False))) == 1


def str_rows(node):
    """시트 안의 icon_item 줄(action이 있는 노드)을 순서대로."""
    out = []

    def walk(n):
        if isinstance(n, dict):
            if "action" in n and n.get("type") != "sheet":
                out.append(n)
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(node.get("screen") or node.get("content") or node.get("body") or {k: v for k, v in node.items() if k != "type"})
    return out


def test_home_menu_by_scope():
    assert cc_view.home_menu(CLAUDE) == "admin.cc"
    assert cc_view.home_menu({**CLAUDE, "menu": "roleplay"}) == "roleplay"
    assert cc_view.home_menu({**CLAUDE, "scope": "tf_module", "target": "moonlet:/:/DV"}) == "tf"
    want = {"admin.cc": "admin.cc", "news": "news", "news.article:3:u2": "news", "calc": "calc", "calc:jeonse": "calc",
            "stock": "stock", "rp:12": "roleplay", "rp": "roleplay", "nope": "admin.cc"}  # rp = 롤플레이 홈 노바(#978)
    assert {t: cc_view.home_menu(_nova(t)) for t in want} == want


def test_home_endpoint_owner_and_family(env):
    t = _setup(env)
    c = t.client
    got = {sid: c.get(f"/api/cc/sessions/{sid}/home", headers=t.owner) for sid in (803, 804)}
    assert {sid: r.json() for sid, r in got.items()} == {803: {"menu": "stock"}, 804: {"menu": "admin.cc"}}
    # 가족: 자기 기사 토론 대화는 브리핑 메뉴, 남의 대화·다른 노바는 지금처럼 막힌다
    assert c.get("/api/cc/sessions/801/home", headers=t.family).json() == {"menu": "news"}
    # 가족 자기 대화 [⋮]에도 링크 줄(맨 끝)
    menu = c.get("/api/cc/sessions/801", headers=t.family).json()["menu"]
    assert [i["icon"] for i in menu] == ["history", "add", "link"] and menu[-1]["do"]["copy"] == "moonlet://griffin/801"
    for sid in (802, 803, 804):
        assert c.get(f"/api/cc/sessions/{sid}/home", headers=t.family).status_code == 403, sid
    # 집주인도 남의 기사 토론 대화는 "없는 대화"(대화 화면과 같다)
    assert c.get("/api/cc/sessions/801/home", headers=t.owner).status_code == 400


def test_answer_refs_take_any_scope_session_number():
    """노바·롤플레이·tf 모듈 대화의 답 참조도 번호만 본다 — 소속을 가리지 않는다."""
    for peer in (801, 338, 12):
        text = f"이거 봐 [앞 글…](moonlet://griffin/{peer}?m=5)"
        assert runner.agent_refs(1, text) == f'이거 봐 [인용: 다른 그리핀 대화(#{peer})의 답 "앞 글…" — 대화 #{peer} m=5]'
    assert runner.agent_refs(801, "moonlet://griffin/801?m=2") == "[인용: 이 대화의 앞선 답 — 대화 #801 m=2]"
