"""그리핀 [이전 보기]·세션 목록 [더 보기] = load_more(설계 AR-41 PR-3, 집주인 지시 LEADER-611 A · 지적 LEADER-612).

렌더러 21 앱은 같은 화면 안에서 params만 바꿔 이어 받는다(화면을 쌓지 않음). 20 이하 앱은 지금 동작 그대로(대화는 navigate 버튼, 목록은 200개 한 번에).
"""

import time
from types import SimpleNamespace

from moonlet_server import cc as cc_mod
from moonlet_server.ui import delta
from moonlet_server.ui.nodes import NODE_TYPES

from cc_fixtures import NOW, SESSIONS, FakeEngine, _ev
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_ui import walk

V21, V20 = {"X-Moonlet-UI": "21"}, {"X-Moonlet-UI": "20"}


def _screen(client, owner, route, params, v=V21, have=None):
    body = {"route": route, "params": params, **({"have": have} if have else {})}
    r = client.post("/api/ui/screen", json=body, headers=owner | v)
    assert r.status_code == 200, r.text
    return r.json()


def _owner(client, n_events=95, n_closed=120):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    events = [_ev(i, "user" if i % 5 == 1 else "text", {"text": f"말 {i}"}, 2) for i in range(1, n_events + 1)]
    fake.events = lambda sid, limit=30: events[-limit:]
    # 줄 아래 '마지막 활동'은 지금 시각 기준 상대 표시(elapsed_label)라, NOW - i초면 나란히 돌 때 두 요청 사이에
    # 한 줄이 '방금'→'1분 전'으로 넘어가 지문(h)이 바뀐다(issue #857). '3일 전' 한가운데에 두어 시험 중 안 바뀌게 한다.
    closed = [{**SESSIONS[0], "id": 1000 + i, "status": "closed", "title": f"보관 {i}", "updated_at": NOW - 3.5 * 86400 - i}
              for i in range(n_closed)]
    real = fake.sessions

    def sessions(status=None, limit=50, repo_id=None, backend=None):
        if status == "closed":
            return [s for s in closed if repo_id in (None, s["repo_id"])][:limit]
        return real(status, limit, repo_id, backend)

    fake.sessions = sessions
    return owner


def _more(page):
    return next((n for n in page["body"] if n.get("key") == "more"), None)


def test_load_more_is_known_node():
    assert "load_more" in NODE_TYPES


def test_conversation_older_is_load_more_in_place(client):
    owner = _owner(client)
    page = _screen(client, owner, "admin.cc/session", {"s": "2"})
    more = _more(page)
    assert more["type"] == "load_more" and more["params"] == {"pages": "2"} and more["label"] == "이전 보기"
    # 모르는 앱이 그릴 fallback = 지금 버튼(같은 화면을 쌓는 navigate)
    legacy = more["fallback"]
    assert legacy["type"] == "button" and legacy["action"]["type"] == "navigate" and str(legacy["action"]["params"]["pages"]) == "2"
    # 이어 받으면(pages=2) 위에 옛 대화가 붙고, 이미 가진 줄은 same
    have = {n["key"]: n["h"] for n in delta._walk(page["body"]) if "key" in n}
    older = _screen(client, owner, "admin.cc/session", {"s": "2", "pages": "2"}, have=have)
    keys = [n.get("key") for n in older["body"]]
    assert keys.index("more") < keys.index("ev:36") < keys.index("ev:66")  # 31~60이 more 아래, 원래 줄 위에
    assert next(n for n in older["body"] if n.get("key") == "ev:66")["type"] == "same"
    assert next(n for n in older["body"] if n.get("key") == "ev:36")["type"] != "same"
    assert older["params"]["pages"] == "2"  # 그 뒤 갱신도 "지금부터 거기까지"를 한 번에


def test_conversation_old_renderer_keeps_navigate_button(client):
    owner = _owner(client)
    more = _more(_screen(client, owner, "admin.cc/session", {"s": "2"}, v=V20))
    assert more["type"] == "button" and more["action"]["type"] == "navigate"
    assert not any(n.get("type") == "load_more" for n in walk(_screen(client, owner, "admin.cc/session", {"s": "2"}, v=V20)["body"]))


def test_conversation_stops_when_everything_shown(client):
    owner = _owner(client, n_events=40)
    assert _more(_screen(client, owner, "admin.cc/session", {"s": "2", "pages": "2"})) is None
    assert _more(_screen(client, owner, "admin.cc/session", {"s": "2"})) is not None


def test_conversation_exactly_one_page_has_no_older(client):
    """딱 PAGE개(30)뿐인 대화는 앞이 없다 — [이전 보기]를 띄우지 않는다(issue #572). 31개면 띄우고 맨 앞 하나는 숨긴다."""
    owner = _owner(client, n_events=30)
    assert _more(_screen(client, owner, "admin.cc/session", {"s": "2"})) is None
    native = client.get("/api/cc/sessions/2", headers=owner).json()
    assert native["more"] is False and native["items"][0]["key"] in ("time:1", "ev:1")
    owner = _owner(client, n_events=31)
    assert _more(_screen(client, owner, "admin.cc/session", {"s": "2"})) is not None
    native = client.get("/api/cc/sessions/2", headers=owner).json()
    assert native["more"] is True and not any(it["key"] in ("time:1", "ev:1") for it in native["items"])


def _rows(page, group):
    return [c for n in page["body"] if n.get("key") == group for c in n["children"]]


def test_archive_pages_past_first_page(client, monkeypatch):
    owner = _owner(client)
    first = _screen(client, owner, "admin.cc/archive", {})
    assert len(_rows(first, "archive")) == 50 and _more(first)["params"] == {"pages": "2"}
    last = _screen(client, owner, "admin.cc/archive", {"pages": "3"})
    assert len(_rows(last, "archive")) == 120 and _more(last) is None
    # 이어 받은 응답: 이미 가진 50줄은 same, 새 줄만 내용째
    have = {n["key"]: n["h"] for n in delta._walk(first["body"]) if "key" in n}
    # 두 요청 사이에 시간이 흘러도(나란히 돌 때 몇십 초) 같은 줄은 same이어야 한다(issue #857)
    later = time.time() + 90
    monkeypatch.setattr(cc_mod, "time", SimpleNamespace(time=lambda: later))
    nxt = _screen(client, owner, "admin.cc/archive", {"pages": "2"}, have=have)
    kids = _rows(nxt, "archive")
    assert len(kids) == 100 and sum(k["type"] == "same" for k in kids) == 50


def test_archive_old_renderer_unchanged(client):
    """20 이하 앱은 지금처럼 200개까지 한 번에, [더 보기] 없음."""
    owner = _owner(client, n_closed=230)
    page = _screen(client, owner, "admin.cc/archive", {}, v=V20)
    assert len(_rows(page, "archive")) == 200 and _more(page) is None


def test_archive_search_looks_at_loaded_rows(client):
    owner = _owner(client)
    seen = []
    fake = client.app.state.cc
    fake.search = lambda q, ids: seen.append(ids) or {}
    r = client.post("/api/ui/action", json={"route": "admin.cc/archive", "params": {"pages": "2"}, "action": "search",
                                            "args": {"q": "가이드"}, "form": {}}, headers=owner | V21)
    assert r.status_code == 200 and len(seen[0]) == 100
