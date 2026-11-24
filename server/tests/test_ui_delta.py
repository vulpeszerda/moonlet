"""SDUI 부분 갱신(설계 AR-41 PR-1): key · 지문 h · have → same, key 겹침 지우기, 엔진 200개 너머 나눠 받기, 응답 크기 로그·압축."""

import copy
import logging

from moonlet_server.cc import EngineClient
from moonlet_server.ui import delta
from moonlet_server.ui.nodes import column, disclosure, list_group, list_item, screen, text

from cc_fixtures import FakeEngine, _ev
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_ui import walk

V21 = {"X-Moonlet-UI": "21"}


def _page(*body):
    return delta.mark(delta.dedupe(screen("시험", *body)))


def _have(page) -> dict[str, str]:
    return {n["key"]: n["h"] for n in delta._walk(page["body"]) if "key" in n}


def test_same_when_unchanged_and_children_only_when_child_changes():
    rows = [list_item(f"세션 {i}", key=f"s:{i}") for i in range(3)]
    before = _page(text("머리"), list_group(*rows, key="open"))
    have = _have(before)
    # 아무것도 안 바뀜 → key 노드는 same 하나로, key 없는 노드는 그대로
    same, n = delta.shrink(_page(text("머리"), list_group(*copy.deepcopy(rows), key="open")), have)
    assert same["body"] == [text("머리"), {"type": "same", "key": "open"}] and n == 1
    # 한 줄만 바뀜 → 부모 지문이 바뀌어 부모는 오고, 그 안에서 바뀐 줄만 내용째
    rows2 = [*copy.deepcopy(rows[:2]), list_item("세션 2 · 새 답", key="s:2")]
    after = _page(text("머리"), list_group(*rows2, key="open"))
    assert after["body"][1]["h"] != before["body"][1]["h"]
    sent, n = delta.shrink(after, have)
    kids = sent["body"][1]["children"]
    assert kids[:2] == [{"type": "same", "key": "s:0"}, {"type": "same", "key": "s:1"}] and n == 2
    assert kids[2]["headline"] == "세션 2 · 새 답"
    # 줄이 빠지면 그 key가 응답에 없고, 새 줄은 그 자리에 내용째(삽입·삭제·이동을 따로 정의하지 않는다)
    rows3 = [list_item("새 세션", key="s:9"), copy.deepcopy(rows[1])]
    sent, _ = delta.shrink(_page(list_group(*rows3, key="open")), have)
    assert [c.get("key") for c in sent["body"][0]["children"]] == ["s:9", "s:1"]
    assert sent["body"][0]["children"][0]["type"] == "list_item"


def test_no_have_means_whole_screen():
    page = _page(list_group(list_item("a", key="s:1"), key="open"))
    assert delta.shrink(page, {}) == (page, 0)


def test_duplicate_and_bad_keys_are_dropped(caplog):
    with caplog.at_level(logging.WARNING):
        page = delta.dedupe(screen("시험", text("a", key="x"), text("b", key="x"), text("c", key="#1"), text("d", key="y" * 65),
                                   column(text("e", key="x"))))
    keys = [n.get("key") for n in delta._walk(page["body"])]
    assert keys == ["x", None, None, None, None, None]
    assert "ui key 지움" in caplog.text


def test_fallback_and_commands_are_not_looked_at():
    """disclosure는 children을 fallback에 한 번 더 싣는다 — 거기까지 보면 key가 겹친다."""
    d = disclosure("도구 2개", text("하나", key="t:1"), text("둘", key="t:2"))
    page = _page(d)
    assert [n.get("key") for n in delta._walk(page["body"])] == [None, "t:1", "t:2"]
    assert all("h" not in n for n in walk(page["body"][0]["fallback"]))


def _owner(client):
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    return owner


def _get(client, owner, have=None, v=V21, params=None):
    body = {"route": "admin.cc/session", "params": params or {"s": "2"}, **({"have": have} if have is not None else {})}
    return client.post("/api/ui/screen", json=body, headers=owner | v)


def test_session_screen_pin_is_last_user_bubble(client):
    """렌더러 23(LEADER-643): pin = 마지막 내 말 줄의 key — 앱이 보낸 뒤 그 줄을 맨 위에 붙인다. 보낸 글이 바로 그 key가 된다."""
    owner = _owner(client)
    page = _get(client, owner).json()
    assert page["pin"] == "ev:4"  # FakeEngine 세션 2의 마지막 user 이벤트
    # 엔진은 보낸 글을 바로 user 이벤트로 적는다(runner.send_message) — 다음 화면의 pin이 그 줄이 된다
    eng = client.app.state.cc
    old = eng.events
    eng.events = lambda sid, limit=30: [*old(sid, limit), _ev(99, "user", {"text": "하나 더"}, 2)]
    after = _get(client, owner).json()
    assert after["pin"] != page["pin"]
    pinned = next(n for n in after["body"] if n.get("key") == after["pin"])
    assert "하나 더" in [n.get("text") for n in delta._walk([pinned])]


def test_session_screen_keys_unique_and_same_round_trip(client, caplog):
    owner = _owner(client)
    first = _get(client, owner).json()
    keys = [n["key"] for n in delta._walk(first["body"]) if "key" in n]
    assert len(keys) == len(set(keys)) and "ev:1" in keys and any(k.startswith("copy:") for k in keys)
    assert all("h" in n for n in delta._walk(first["body"]) if "key" in n)
    # 앱이 가진 것을 have로 보내면 지난 대화는 모두 same
    with caplog.at_level(logging.INFO, logger="moonlet_server.routers.ui"):
        again = _get(client, owner, _have(first)).json()
    top = [n for n in again["body"] if "key" in n]
    assert top and all(n["type"] == "same" for n in top)
    assert again["title"] == first["title"] and again["composer"] == first["composer"]
    line = [r.getMessage() for r in caplog.records if "ui 화면 크기" in r.getMessage()][-1]
    full, sent, have, same = (int(line.split(f" {k}=")[1].split()[0]) for k in ("full", "sent", "have", "same"))
    assert sent < full and have == same == len(top), line


def test_old_renderer_gets_no_h_nor_same(client):
    owner = _owner(client)
    first = _get(client, owner).json()
    old = _get(client, owner, _have(first), v={"X-Moonlet-UI": "20"}).json()
    assert not any(n.get("type") == "same" or "h" in n for n in walk(old["body"]))


def test_have_limits(client):
    owner = _owner(client)
    assert _get(client, owner, {f"k{i}": "x" for i in range(delta.HAVE_MAX + 1)}).status_code == 422
    assert _get(client, owner, {"k" * 65: "x"}).status_code == 422


def test_ui_responses_are_gzipped(client):
    owner = _owner(client)
    r = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "2"}},
                    headers=owner | V21 | {"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip" and r.json()["title"]
    # 다른 경로는 그대로(설치 파일·세션 파일 받기는 Range·길이가 그대로여야 한다)
    # (운영 설정에서는 /openapi.json이 꺼져 있어 1KB 넘는 다른 길을 시험용으로 붙인다, issue #832)
    client.app.get("/big")(lambda: {"x": "a" * 4096})
    assert "content-encoding" not in client.get("/big", headers={"Accept-Encoding": "gzip"}).headers


class _Paged(EngineClient):
    """엔진 /v1/sessions/{id}/events·/v1/sessions처럼 한 번에 200개까지만 주는 가짜."""

    def __init__(self, n_events=250, n_sessions=450, old=False):
        self.events_ = [_ev(i, "text", {"text": f"답 {i}"}, 2) for i in range(1, n_events + 1)]
        self.sessions_ = [{"id": i, "repo_id": 1 + i % 2, "status": "closed"} for i in range(n_sessions, 0, -1)]
        self.old, self.calls = old, []

    def _req(self, method, path, body=None, params=None):
        self.calls.append((path, dict(params or {})))
        limit = min(int(params["limit"]), 200)
        if path.endswith("/events"):
            before = int(params.get("before", 2**62))
            return [e for e in self.events_ if e["seq"] < before][-limit:]
        rows = [s for s in self.sessions_ if self.old or params.get("repo_id") in (None, s["repo_id"])]
        offset = 0 if self.old else int(params.get("offset", 0))
        return rows[offset:offset + limit]


def test_events_past_engine_cap():
    """이벤트 250개인 세션을 pages=9(270개)로 열면 250개가 다 온다 — 전에는 엔진 상한 200에서 멈췄다."""
    e = _Paged()
    got = e.events(2, 270)
    assert [x["seq"] for x in got] == list(range(1, 251))
    assert [p.get("before") for _, p in e.calls] == [None, 51]
    assert [x["seq"] for x in e.events(2, 30)] == list(range(221, 251))


def test_sessions_past_engine_cap_and_old_engine():
    e = _Paged()
    got = e.sessions("closed", 450)
    assert len(got) == 450 and len({s["id"] for s in got}) == 450
    assert [p["offset"] for _, p in e.calls if "offset" in p] == [200, 400]
    assert all(s["repo_id"] == 2 for s in _Paged().sessions("closed", 300, repo_id=2))
    # offset을 모르는 옛 엔진(재시작 전): 같은 처음 200개가 또 오면 거기서 멈춘다(겹쳐 그리지 않는다)
    old = _Paged(old=True)
    assert len(old.sessions("closed", 450)) == 200


def test_session_screen_draws_all_events_past_cap(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    paged = _Paged()
    fake.events = lambda sid, limit=30: paged.events(sid, limit)
    page = _get(client, owner, params={"s": "2", "pages": "9"}).json()
    seqs = {int(n["key"][3:]) for n in delta._walk(page["body"]) if str(n.get("key", "")).startswith("ev:")}
    assert seqs == set(range(1, 251))
