"""가족 노바 대화의 tf 카드·진행 띠·글 속 번호는 누를 수 없는 읽기 전용(UX-354 → DV-3775, 집주인 결정 LEADER-1177).

가족은 tf 메뉴 권한이 없어 tf/ticket·admin.cc/session/tickets가 403이다. 그래서 그 대화에서는
- 티켓 카드 do 없음 · 사람 차례 글은 "집주인 차례"(가족은 답할 수 없다)
- 진행 띠 행 do 없음 · ask 없음(내 답 알약·개수 없음) · [모두 보기] 없음
- 글 속 티켓 번호는 링크가 아닌 그냥 글
집주인이 보는 같은 데이터는 지금 그대로다(do = tf/ticket, "내 차례", [모두 보기]).
"""

import json

import pytest

from cc_fixtures import NOW, _ev
from moonlet_server.ui.screens import cc as ui
from test_nova_guest import _setup, _ui
from test_tf import _row
from test_ui import walk
from ui_fixtures import BOARD, SHOW, env  # noqa: F401  (fixture 재사용)

V = "33"  # 지금 앱 렌더러
TF_URL = "moonlet://tf"


def _events(sid):
    """tf에 맡긴 지시(UP-10 — board inbox에 있어 사람 차례) · 끝난 지시(LEADER-99) · 번호가 든 글."""
    return [_ev(1, "user", {"text": "다크 모드 tf에 보내 줘"}, sid),
            _ev(2, "tf_ticket", {"ticket": "UP-10", "title": "다크 모드", "node": "tftf:/"}, sid),
            _ev(3, "text", {"text": "UP-10으로 보냈어요. 진행은 아래 띠에서 보여요."}, sid),
            _ev(4, "tf_ticket", {"ticket": "LEADER-99", "title": "지난 요청", "node": "tftf:/"}, sid),
            _ev(5, "turn_end", {"status": "ok", "duration_ms": 3000}, sid)]


def _links(sid):
    """진행 띠: 이 대화가 보낸 LEADER-5가 집주인 결정 UP-10을 기다린다(가족에게는 답할 수 없는 '내 답')."""
    return [{"id": 90 + sid, "session_id": sid, "node": "tftf:/", "root": "LEADER-5", "title": "다크 모드", "origin": "send",
             "session_status": "idle", "session_updated_at": NOW}]


@pytest.fixture
def t(env):  # noqa: F811
    _, bin_dir = env
    board = {**BOARD, "modules": [*BOARD["modules"], {"address": "/Leader", "summary": "창구", "paused": False, "doing": [],
                                                      "todo": [], "closed": [], "blocked": [_row("LEADER-5", "/Leader", "todo", ["UP-10"])]}]}
    (bin_dir / "data.json").write_text(json.dumps({"board": board, "show": SHOW}, ensure_ascii=False))
    t = _setup(env)
    t.client.app.state.settings.cc_tf_node = "tftf:/"
    for cache in (ui._TF_BOARDS, ui._TF_PREFIXES, ui._TF_ANSWERS):
        cache.clear()
    t.e.events = lambda sid, limit=30: _events(sid)[-limit:]
    t.e.tf_links = lambda sid=None: [x for s in (801, 802) for x in _links(s) if sid is None or x["session_id"] == sid]
    return t


def _native(t, headers, sid):
    r = t.client.get(f"/api/cc/sessions/{sid}", headers=headers | {"X-Moonlet-UI": V})
    assert r.status_code == 200, r.text
    v = r.json()
    cards = [i for i in v["items"] if i["type"] == "tf_ticket"]
    urls = [r["url"] for n in walk(v["items"]) for r in n.get("runs") or [] if str(r.get("url") or "").startswith(TF_URL)]
    return v, cards, urls


def _sdui(t, headers, sid):
    r = t.client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": str(sid)}},
                      headers=headers | {"X-Moonlet-UI": V})
    assert r.status_code == 200, r.text
    page = r.json()
    nodes = list(walk(page))
    clicks = [(n.get("click") or {}).get("route") or (n.get("click") or {}).get("params", {}).get("route")
              for n in nodes if n.get("click")]
    labels = [n.get("text") or n.get("label") for n in nodes if n.get("type") in ("text", "status", "button")]
    urls = [r["url"] for n in nodes for r in n.get("runs") or [] if str(r.get("url") or "").startswith(TF_URL)]
    return page, clicks, labels, urls


def test_family_today_gets_403_on_tf_screens(t):
    """지금 동작 박기: tf 권한 없는 가족은 tf 티켓 화면·이 대화의 tf 지시 목록이 403 — 그래서 누를 수 없게 그린다."""
    assert _ui(t, t.family, "tf/ticket", {"node": "tftf:/", "t": "UP-10"}).status_code == 403
    assert _ui(t, t.family, "admin.cc/session/tickets", {"s": "801"}).status_code == 403
    assert _ui(t, t.owner, "tf/ticket", {"node": "tftf:/", "t": "UP-10"}).status_code == 200


def test_family_native_cards_band_and_links_are_read_only(t):
    v, cards, urls = _native(t, t.family, 801)
    assert [(c["head"], c["state"]["label"], c["do"]) for c in cards] == [
        ("tf에 맡김 · UP-10", "집주인 차례", None), ("tf에 맡김 · LEADER-99", "끝남", None)]
    assert cards[0]["state"]["tone"] == "human"  # 색은 그대로
    band = v["band"]
    assert band and band["rows"]
    assert [(r["id"], r["do"], r["ask"]) for r in band["rows"]] == [("LEADER-5", None, False)]
    assert band["rows"][0]["tone"] == "human"  # 점 색은 그 행 tone 그대로
    assert (band["asks"], band["all"]) == (0, None) and "내 답" not in band["summary"]
    assert urls == []  # 글 속 UP-10은 그냥 글


def test_owner_native_cards_band_and_links_unchanged(t):
    v, cards, urls = _native(t, t.owner, 802)
    do = {"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}}
    assert [(c["state"]["label"], c["do"]) for c in cards][0] == ("내 차례", do)
    assert cards[1]["do"]["route"] == "tf/ticket"
    band = v["band"]
    assert [(r["id"], r["do"], r["ask"]) for r in band["rows"]] == [("LEADER-5", do, True)]  # 누르면 그 결정
    assert band["asks"] == 1 and "내 답 1" in band["summary"]
    assert band["all"]["route"].endswith("/session/tickets") and band["all"]["params"] == {"s": "802"}  # 새 앱은 chat/… 이름
    assert urls  # 글 속 UP-10은 링크


def test_old_sdui_path_same_split(t):
    """옛 앱 SDUI 길(admin.cc/session): 가족은 카드·띠 click 없음 · '집주인 차례' · 내 답 알약·[모두 보기] 없음 · 번호 링크 없음."""
    _, clicks, labels, urls = _sdui(t, t.family, 801)
    assert "tf/ticket" not in str(clicks) and "admin.cc/session/tickets" not in str(clicks)
    assert "집주인 차례" in labels and "내 차례" not in labels and "내 답" not in labels
    assert "이 대화의 tf 지시 모두 보기" not in labels and urls == []
    _, clicks, labels, urls = _sdui(t, t.owner, 802)
    assert "tf/ticket" in str(clicks)
    assert "내 차례" in labels and "내 답" in labels and urls


def test_band_locked_unit():
    """접히는 띠(지시 3개 이상)에서도 가족은 [모두 보기] 버튼·내 답 개수가 없다(SDUI tf_band · 네이티브 band_data)."""
    from moonlet_server import cc_view
    entries = [{"root": {"id": f"LEADER-{i}", "to": "/Leader"}, "chain": [{"id": f"LEADER-{i}", "to": "/Leader", "column": "doing"}],
                "ask": {"id": "UP-1", "title": "결정"} if i == 1 else None, "title": f"지시 {i}"} for i in (1, 2, 3)]
    summary = {"node": "tftf:/", "band": entries, "links": []}
    for locked in (False, True):
        band = ui.tf_band(summary, None, 8, 33, locked=locked)
        nodes = list(walk(band))
        buttons = [n["label"] for n in nodes if n.get("type") == "button"]
        assert ("이 대화의 tf 지시 모두 보기" in buttons) is not locked
        assert bool([n for n in nodes if n.get("click")]) is not locked
        assert ("내 답" in band["title"]) is not locked
        data = cc_view.band_data(summary, None, 8, locked=locked)
        assert (data["asks"], data["all"] is None, any(r["ask"] for r in data["rows"])) == ((0, True, False) if locked else (1, False, True))
