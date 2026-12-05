import asyncio
import base64
import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from moonlet_server import tf
from moonlet_server.models import NoticeLink
from moonlet_server.notices import NoticeBoard
from moonlet_server.tf import TfWatcher, load_nodes
from moonlet_server.ui import markdown as md
from moonlet_server.ui.nodes import COMMAND_TYPES, NODE_TYPES, SPACE

from test_api import OWNER, login
from test_ui import action, rendered, screen, walk
from ui_fixtures import BOARD, SHOW, env  # noqa: F401  (fixture 재사용)


def texts(data):
    return [n["text"] for n in walk(data["body"]) if n.get("type") == "text"]


def done_titles(data):
    return [t for t in texts(data) if t.startswith("끝난 일")]


def calls(bin_dir):
    path = bin_dir / "calls.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def applied(bin_dir):
    """마지막 답하기(apply) 호출 — 답한 뒤 남은 결정을 찾느라 board를 한 번 더 읽는다(moonlet #221)."""
    return [c for c in calls(bin_dir) if "apply" in c["args"]][-1]


def assert_known_types(data):
    for node in walk(data["body"] + data["actions"]):
        kind = node.get("type")
        if kind is None or "label" in node and "value" in node and len(node) == 2:
            continue
        assert kind in NODE_TYPES | COMMAND_TYPES, kind


def test_owner_sees_all_screens(env):
    client, _ = env
    owner = login(client, OWNER)
    assert "tf" in {m["key"] for m in client.get("/api/me", headers=owner).json()["menus"]}
    routes = [
        ("tf", {}), ("tf/node", {"node": "tftf:/"}), ("tf/node", {"node": "tftf:/DV"}),
        ("tf/module", {"node": "tftf:/", "addr": "/DV"}), ("tf/module", {"node": "tftf:/", "addr": "/AU"}),
        ("tf/ticket", {"node": "tftf:/", "t": "UP-10"}), ("tf/log", {"node": "tftf:/", "run": "R-12"}),
        ("tf/send", {"node": "tftf:/"}), ("tf/access", {}), ("tf/past", {"node": "tftf:/"}), ("tf/flows", {"node": "tftf:/"}),
    ]
    for route, params in routes:
        r = screen(client, owner, route, **params)
        assert r.status_code == 200, (route, r.text)
        assert_known_types(r.json())
    root = json.dumps(screen(client, owner, "tf").json(), ensure_ascii=False)
    assert "의견 필요" in root and "보고" in root and "테스트 실행 중" in root
    assert root.index('"text": "1"') < root.index('"text": "의견 필요"') < root.index('"text": "2"') < root.index('"text": "보고"')


def test_stat_tile_fits_label_on_phone(env):
    # 폰 목록 카드의 타일(66dp)에서 가로 여백이 md면 '의견 필요'가 '의견 필 / 요'로 끊긴다(issue #84)
    client, _ = env
    owner = login(client, OWNER)
    data = screen(client, owner, "tf").json()
    tiles = [n for n in walk(data["body"]) if n.get("type") == "column"
             and any(c.get("text") == "의견 필요" for c in n.get("children", []))]
    assert tiles and all(t["padding"] == [SPACE["sm"]] * 2 for t in tiles)


def card_rows(data):
    """목록 카드의 결정 줄(누르면 tf/ticket) 티켓 ID, 처리 중 줄 수, 새 지시 버튼."""
    (card,) = [n for n in walk(data["body"]) if n.get("type") == "card"
               and n["click"]["params"].get("node") == "tftf:/"]
    asks = [n["click"]["params"]["t"] for n in walk(card["children"])
            if (n.get("click") or {}).get("route") == "tf/ticket"]
    # 처리 중 줄: 카드 바로 아래 줄 중 처리 중 점으로 시작하고 카드 머리(이름, title_large)가 아닌 것
    live = [n for n in card["children"][1:] if n.get("type") == "row"
            and n["children"][0].get("type") == "status" and n["children"][0].get("tone") == "live"]
    send = [n for n in walk(card["children"]) if n.get("type") == "button" and n.get("label") == "새 지시 보내기"]
    return asks, len(live), send, card


def test_root_card_opens_decisions_and_send(env):
    # 목록 카드에서 결정 답하기·새 지시를 바로 시작한다(issue #127): 결정 줄 최대 2, 결정이 있으면 처리 중 1줄
    from test_ui_snapshot import BOARD_FULL, _inbox, _post

    client, bin_dir = env
    owner = login(client, OWNER)
    asks, live, send, card = card_rows(_post(client, owner, "tf", {}).json())
    assert asks == ["UP-10"] and live == 1  # 결정 1(보고 2건은 빠짐), 처리 중 1
    assert send and send[0]["variant"] == "tonal" and send[0]["action"] == {"type": "navigate", "route": "tf/send", "params": {"node": "tftf:/"}}
    assert card["click"]["route"] == "tf/node"

    (bin_dir / "data.json").write_text(json.dumps({"board": BOARD_FULL, "show": SHOW}, ensure_ascii=False))
    asks, live, send, _ = card_rows(_post(client, owner, "tf", {}).json())
    assert asks == ["UP-10", "UP-12"] and live == 1 and send  # 처리 중 4건이어도 결정이 있으니 1줄

    board = {**BOARD_FULL, "inbox": BOARD_FULL["inbox"] + [_inbox("UP-14", "decision", "셋째 결정", ["채택", "기각"])]}
    (bin_dir / "data.json").write_text(json.dumps({"board": board, "show": SHOW}, ensure_ascii=False))
    asks, live, _, _ = card_rows(_post(client, owner, "tf", {}).json())
    assert asks == ["UP-10", "UP-12"] and live == 1  # 3건이어도 2줄까지

    board = {**BOARD_FULL, "inbox": [t for t in BOARD_FULL["inbox"] if t["kind"] == "report"]}
    (bin_dir / "data.json").write_text(json.dumps({"board": board, "show": SHOW}, ensure_ascii=False))
    asks, live, send, _ = card_rows(_post(client, owner, "tf", {}).json())
    assert asks == [] and live == 2 and send  # 결정이 없으면 처리 중 2줄


def test_module_row_wraps_long_pill(env):
    # 큰 글자(1.3배)에서 '처리 중 · 대기 · 막힘' 알약이 이름 옆 칸을 넘치면 다음 줄로 내려간다(issue #86)
    client, _ = env
    owner = login(client, OWNER)
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    rows = [n for n in walk(body) if n.get("type") == "row"
            and any(c.get("text") == "구축" for c in n.get("children", []))]
    assert rows and all(r.get("wrap") for r in rows)


def module_pills(body, name):
    rows = [n for n in walk(body) if n.get("type") == "row" and any(c.get("text") == name for c in n.get("children", []))]
    return [(c["label"], c["tone"]) for r in rows for c in r["children"] if c.get("type") == "status"]


def test_module_row_pill_per_count(env):
    # 개수마다 알약을 따로(issue #118). 블로커가 남은 티켓은 정상 기다림이라 회색 '하위 일 기다림'(LEADER-383)
    from test_ui_snapshot import BOARD_FULL, _post

    client, bin_dir = env
    owner = login(client, OWNER)
    body = _post(client, owner, "tf/node", {"node": "tftf:/"}).json()["body"]
    assert module_pills(body, "구축") == [("처리 중 1", "live")]
    assert module_pills(body, "감사") == [("멈춤", "blocked")]

    (bin_dir / "data.json").write_text(json.dumps({"board": BOARD_FULL, "show": SHOW}, ensure_ascii=False))
    body = _post(client, owner, "tf/node", {"node": "tftf:/"}).json()["body"]
    # 진행 띠 실제 모양 장면(LEADER-587)의 DV-577·DV-586(처리 중)·DV-585(기다림)이 더해졌다
    assert module_pills(body, "구축") == [("처리 중 5", "live"), ("하위 일 기다림 2", "idle")]
    assert module_pills(body, "설계") == [("대기 1", "idle")]
    assert module_pills(body, "감사") == [("멈춤", "blocked")]
    assert module_pills(body, "issue 감시") == []


def test_menu_only_with_granted_instance(env):
    client, _ = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    # captain이어도 받은 tf가 없으면 메뉴도 화면도 없다
    assert "tf" not in {m["key"] for m in client.get("/api/me", headers=kid).json()["menus"]}
    assert screen(client, kid, "tf").status_code == 403

    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    r = action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert r.status_code == 200, r.text
    assert "tf" in {m["key"] for m in client.get("/api/me", headers=kid).json()["menus"]}

    text = json.dumps(screen(client, kid, "tf").json(), ensure_ascii=False)
    assert "tftf" in text and "other" not in text
    assert screen(client, kid, "tf/node", node="tftf:/DV").status_code == 200  # 하위 노드도 같이
    assert screen(client, kid, "tf/node", node="other:/").status_code == 400
    assert screen(client, kid, "tf/access").status_code == 400
    assert action(client, kid, "tf/access", "grant", args={"user": kid_id, "instance": "other"}).status_code == 400


def test_access_entry_moved_into_tf_screen(env):
    # LEADER-662(UP-228): TF 목록에는 카드만, 접근 관리·Claude 사용량은 각 tf 화면 안. 접근 관리는 집주인에게만, 그 tf 체크만
    client, _ = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")

    home = screen(client, owner, "tf").json()
    assert home["actions"] == [] and "이 맥에서 도는 tf" not in texts(home)

    def access_route(headers, node):
        acts = screen(client, headers, "tf/node", node=node).json()["actions"]
        return [a["action"] for a in acts if a.get("description") == "접근 관리"]

    # 루트와 하위 tf 모두 같은 인스턴스의 접근 관리로 간다
    want = [{"type": "navigate", "route": "tf/access", "params": {"instance": "tftf"}}]
    assert access_route(owner, "tftf:/") == want and access_route(owner, "tftf:/DV") == want

    data = screen(client, owner, "tf/access", instance="tftf").json()
    boxes = [n["id"] for n in walk(data["body"]) if n.get("type") == "checkbox"]
    assert data["title"] == "tftf 접근 관리" and boxes == [f"{kid_id}:tftf"]
    # instance 없이 오면 지금처럼 전부
    every = [n["id"] for n in walk(screen(client, owner, "tf/access").json()["body"]) if n.get("type") == "checkbox"]
    assert set(every) > set(boxes)

    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert access_route(kid, "tftf:/") == []
    assert screen(client, kid, "tf/access", instance="tftf").status_code == 400


def claude_block(body):
    """Claude 사용량 묶음: (머리 글, [(줄 글, 톤)]). 없으면 None."""
    for n in walk(body):
        kids = n.get("children") or []
        if n.get("type") == "column" and kids and str(kids[0].get("text", "")).startswith("Claude 사용량"):
            return kids[0]["text"], [(r["children"][1]["text"], r["children"][0]["tone"]) for r in kids[1:]]
    return None


def body_now(client, headers, route="tf/node", **params):
    """지금 앱 렌더러로 그린 화면 body(옛 렌더러는 status 점을 아이콘으로 바꿔 톤이 안 보인다).
    Claude 사용량은 tf 화면(tf/node)에 있다(LEADER-662) — 기본은 루트 tf 화면."""
    from test_ui_snapshot import _post

    if route == "tf/node":
        params.setdefault("node", "tftf:/")
    return _post(client, headers, route, params).json()["body"]


def claude_texts(client, headers):
    """줄 글만(머리 글 빼고)."""
    block = claude_block(body_now(client, headers))
    return [label for label, _ in block[1]] if block else []


def kst_hm(ts):
    from datetime import datetime, timedelta, timezone

    kst = timezone(timedelta(hours=9))
    hm = datetime.fromtimestamp(ts, kst)
    days = (hm.date() - datetime.now(kst).date()).days
    return hm.strftime("%H:%M") if days == 0 else hm.strftime("내일 %H:%M") if days == 1 else hm.strftime("%m/%d %H:%M")


def write_quota(bin_dir, quota):
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"]["claude_quota"] = quota
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def test_claude_line_hidden_without_quota(env):
    # 옛 tf(board에 claude_quota 칸 없음)에서는 줄을 그리지 않는다 — tf issue #186 전에 머지해도 안전(AR-22)
    client, _ = env
    owner = login(client, OWNER)
    assert "claude_quota" not in BOARD
    assert claude_texts(client, owner) == []


def test_claude_line_usage_and_limit(env):
    # 5시간 세션·이번 주를 따로, 쓴 %로(100 = 다 씀, LEADER-916), 초기화 시각과 함께(LEADER-402)
    client, bin_dir = env
    owner = login(client, OWNER)
    now = time.time()
    resets, weekly = now + 2 * 3600, now + 5 * 86400
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": 0.62, "resets_at": resets, "at": now - 180},
        {"type": "seven_day", "status": "allowed", "utilization": 0.3, "resets_at": weekly, "at": now - 180},
    ], "limited_until": None})
    head, lines = claude_block(body_now(client, owner))
    assert head == "Claude 사용량 · 3분 전 기준"
    assert lines == [(f"5시간 세션 62% 사용 · {kst_hm(resets)}에 초기화", "human"),
                     (f"이번 주 30% 사용 · {kst_hm(weekly)}에 초기화", "live")]
    # 한도 중이면 % 대신 다시 시작 시각(UX-20과 같은 문구). 주간 창은 그대로 보인다
    until = now + 3600
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "rejected", "utilization": None, "resets_at": until, "at": now - 60},
        {"type": "seven_day", "status": "allowed", "utilization": 0.85, "resets_at": weekly, "at": now - 60},
    ], "limited_until": until})
    _, lines = claude_block(body_now(client, owner))
    assert lines == [(f"5시간 세션 한도 — {kst_hm(until)}에 다시 시작", "blocked"),
                     (f"이번 주 85% 사용 · {kst_hm(weekly)}에 초기화", "blocked")]
    # 계정 한도인데 rejected 창이 없으면 초기화 시각이 같은 창을 한도로
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": 0.4, "resets_at": resets, "at": now},
        {"type": "seven_day", "status": "allowed_warning", "utilization": 0.99, "resets_at": weekly, "at": now},
    ], "limited_until": weekly})
    assert claude_texts(client, owner) == [f"5시간 세션 40% 사용 · {kst_hm(resets)}에 초기화",
                                           f"이번 주 한도 — {kst_hm(weekly)}에 다시 시작"]
    # 사용률이 안 오면 "여유" 대신 %가 빠졌다고 쓴다(LEADER-409). 2026-11-04 운영 tf 공용 파일 값: 두 창 모두 utilization null
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": None, "resets_at": resets, "at": now},
        {"type": "seven_day", "status": "allowed_warning", "utilization": None, "resets_at": weekly, "at": now},
    ], "limited_until": None})
    lines = claude_block(body_now(client, owner))[1]
    assert lines == [(f"5시간 세션 %를 아직 못 받음 · {kst_hm(resets)}에 초기화", "idle"),
                     (f"이번 주 곧 한도 · %를 아직 못 받음 · {kst_hm(weekly)}에 초기화", "human")]
    assert not any("여유" in text for text, _ in lines)


def test_claude_quota_tone_thresholds():
    # 쓴 % 50 이하 여유(live) · 51~80 주의(human) · 80 초과 한도 색(blocked) — 남은 % 기준(50/20)이던 때와 같은 색(LEADER-916)
    from moonlet_server.claude_quota import quota_lines

    now = time.time()

    def tone(used):
        q = quota_lines([{"claude_quota": {"windows": [
            {"type": "five_hour", "status": "allowed", "utilization": used, "resets_at": now + 60, "at": now}]}}], now)
        (line,) = q["lines"]
        return line["remaining"], line["tone"], line["label"].split(" · ")[0]

    assert [tone(u) for u in (0.0, 0.5, 0.51, 0.8, 0.81, 1.0)] == [
        (100, "live", "5시간 세션 0% 사용"), (50, "live", "5시간 세션 50% 사용"), (49, "human", "5시간 세션 51% 사용"),
        (20, "human", "5시간 세션 80% 사용"), (19, "blocked", "5시간 세션 81% 사용"), (0, "blocked", "5시간 세션 100% 사용")]
    assert tone(62) == (38, "human", "5시간 세션 62% 사용")  # 백분율로 와도 같다
    assert quota_lines([{"claude_quota": {"windows": [], "limited_until": None}}]) is None  # 값 없음 → 줄 없음


def test_claude_line_ignores_reset_windows(env):
    # 초기화 시각이 지난 rejected 창은 낡은 값 — 한도로 그리지 않는다(Moonlet #143, 2026-10-30 운영 board 값)
    client, bin_dir = env
    owner = login(client, OWNER)
    now = time.time()
    weekly = now + 245011
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "rejected", "utilization": None, "resets_at": now - 4589, "at": now - 14875},
        {"type": "seven_day", "status": "allowed_warning", "utilization": 0.89, "resets_at": weekly, "at": now - 12},
    ], "limited_until": None})
    assert claude_block(body_now(client, owner))[1] == [
        ("5시간 세션 초기화됨", "idle"), (f"이번 주 89% 사용 · {kst_hm(weekly)}에 초기화", "blocked")]
    # 남은 창이 모두 지났으면 초기화됨
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "rejected", "utilization": None, "resets_at": now - 60, "at": now - 3600},
    ], "limited_until": None})
    assert claude_texts(client, owner) == ["5시간 세션 초기화됨"]


def test_claude_line_owner_only(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    now = time.time()
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": 0.5, "resets_at": now + 3600, "at": now},
    ], "limited_until": None})
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert len(claude_texts(client, owner)) == 1
    assert screen(client, kid, "tf/node", node="tftf:/").status_code == 200
    assert claude_texts(client, kid) == []


def test_claude_line_on_node_screen(env):
    # issue #129: 알림·뒤로 가기로 tf/node에 바로 와도 막힘이 한도 때문인지 보인다 — 엔진 상태 줄 바로 아래, 새 지시 위
    client, bin_dir = env
    owner = login(client, OWNER)

    def node_claude(headers, node="tftf:/"):
        body = body_now(client, headers, "tf/node", node=node)
        found =[(i, claude_block([line])) for i, line in enumerate(body) if claude_block([line])]
        return found, body

    assert node_claude(owner)[0] == []  # claude_quota 칸이 없으면 줄 없음
    now = time.time()
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "rejected", "utilization": None, "resets_at": now + 3600, "at": now - 180},
    ], "limited_until": now + 3600})
    (found, body) = node_claude(owner)
    [(at, (head, lines))] = found
    assert lines == [(f"5시간 세션 한도 — {kst_hm(now + 3600)}에 다시 시작", "blocked")]
    assert at == 1  # 상태 줄 바로 아래
    assert head == "Claude 사용량 · 3분 전 기준"
    # 평소에는 쓴 %
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": 0.62, "resets_at": now + 3600, "at": now},
    ], "limited_until": None})
    [(_, (_, lines))] = node_claude(owner)[0]
    assert [label for label, _ in lines] == [f"5시간 세션 62% 사용 · {kst_hm(now + 3600)}에 초기화"]
    # 보기 전용 하위 tf에도 같은 값(맥 한 대가 같은 계정, LEADER-662) — 집주인 아닌 사람에게는 없다
    [(_, (_, sub))] = node_claude(owner, "tftf:/DV")[0]
    assert sub == lines
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert node_claude(kid)[0] == []


def test_claude_status_api_has_same_quota_lines(env):
    # 전체메뉴 > Claude 화면도 tf 홈과 같은 계산(claude_quota)을 /api/claude/status로 받는다(LEADER-402)
    from moonlet_server.claude_login import ClaudeStatus

    client, bin_dir = env
    owner = login(client, OWNER)

    async def fake_status():  # 맥의 진짜 claude를 부르지 않게
        return ClaudeStatus(logged_in=True, email=OWNER, auth_method="claude.ai", subscription="max", error=None)

    client.app.state.claude_login.status = fake_status
    assert client.get("/api/claude/status", headers=owner).json()["quota"] is None  # 옛 tf: 칸 없음
    now = time.time()
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": 0.9, "resets_at": now + 3600, "at": now - 60},
        {"type": "seven_day", "status": "allowed", "utilization": 0.2, "resets_at": now + 86400 * 3, "at": now - 60},
    ], "limited_until": None})
    quota = client.get("/api/claude/status", headers=owner).json()["quota"]
    assert [(l["window"], l["label"], l["tone"], l["remaining"]) for l in quota["lines"]] == [
        ("five_hour", f"5시간 세션 90% 사용 · {kst_hm(now + 3600)}에 초기화", "blocked", 10),
        ("seven_day", f"이번 주 20% 사용 · {kst_hm(now + 86400 * 3)}에 초기화", "live", 80),
    ]
    assert [l for l, _ in claude_block(body_now(client, owner))[1]] == [l["label"] for l in quota["lines"]]
    assert quota["at"] and quota["lines"][0]["resets_at"]


def test_claude_quota_from_account_usage(env, monkeypatch):
    # 계정 토큰 조회(UP-177)가 되면 board에 %가 없어도(운영 2026-11-04 값) 두 화면 모두 % 줄
    from moonlet_server import claude_quota
    from moonlet_server.claude_login import ClaudeStatus

    client, bin_dir = env
    owner = login(client, OWNER)

    async def fake_status():
        return ClaudeStatus(logged_in=True, email=OWNER, auth_method="claude.ai", subscription="max", error=None)

    client.app.state.claude_login.status = fake_status
    now = time.time()
    resets, weekly = now + 7200, now + 5 * 86400
    write_quota(bin_dir, {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": None, "resets_at": resets, "at": now},
        {"type": "seven_day", "status": "allowed_warning", "utilization": None, "resets_at": weekly, "at": now},
    ], "limited_until": None})
    monkeypatch.setattr(claude_quota, "oauth_usage", lambda: {
        "five_hour": {"utilization": 0.62, "resets_at": resets, "at": now},
        "seven_day": {"utilization": 0.9, "resets_at": weekly, "at": now}})
    want = [f"5시간 세션 62% 사용 · {kst_hm(resets)}에 초기화", f"이번 주 90% 사용 · {kst_hm(weekly)}에 초기화"]
    assert claude_texts(client, owner) == want
    assert [l["label"] for l in client.get("/api/claude/status", headers=owner).json()["quota"]["lines"]] == want


def test_answer_and_bulk_ack_go_through_apply_with_via(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/", "t": "UP-10"},
               form={"choice": "수정 채택", "note": "범위는\n작게"})
    assert r.status_code == 200, r.text
    call_ = applied(bin_dir)
    assert call_["args"][:4] == ["ticket", "apply", "--via=moonlet", f"--user={OWNER}"]
    assert call_["args"][-1] == "-"
    assert "- UP-10 | 수정 채택 | 범위는 작게" in call_["stdin"]

    r = action(client, owner, "tf/node", "ack_all", params={"node": "tftf:/"})
    assert r.status_code == 200, r.text
    stdin = calls(bin_dir)[-1]["stdin"]
    assert "- UP-7 | 확인 | " in stdin and "- UP-8 | 확인 | " in stdin and "UP-10" not in stdin


def _engine_parse(stdin: str) -> list[tuple[str, str, str]]:
    """tf 엔진이 apply stdin을 읽는 것과 같은 줄 규칙(taskforce humanboard._LINE을 옮겨 둠 — 서버는 tf를 import하지 않는다)."""
    line = re.compile(r"^\s*-\s*((?:[A-Za-z0-9_-]+\.)?[A-Z][A-Z0-9]*-\d+)\s*\|\s*([^|]*?)\s*\|\s*(.*)$")
    return [m.groups() for m in map(line.match, stdin.splitlines()) if m]


def test_answer_with_pipe_in_comment_reaches_tf_intact(env):
    """#834: 코멘트의 `|`·줄바꿈류가 apply 줄의 칸을 밀지 않는다 — 가짜 taskforce가 받은 stdin을 엔진 규칙으로 읽어 본다."""
    client, bin_dir = env
    owner = login(client, OWNER)
    note = "A | B 둘 다 | 아니고\n다음 줄 여기까지"
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/", "t": "UP-10"},
               form={"choice": "수정 채택", "note": note})
    assert r.status_code == 200, r.text
    assert _engine_parse(applied(bin_dir)["stdin"]) == [("UP-10", "수정 채택", "A | B 둘 다 | 아니고 다음 줄 여기까지")]


def test_apply_line_sends_option_id_when_label_has_pipe():
    from moonlet_server.ccengine.tflink import apply_line

    for build in (tf._apply_line, apply_line):
        assert _engine_parse(build("UP-3", "B: 앱 | 서버 (추천)", "x|y")) == [("UP-3", "B", "x|y")]
        assert _engine_parse(build("UP-3", "기각", "")) == [("UP-3", "기각", "")]
    with pytest.raises(tf.TfError):
        tf._apply_line("UP-3", "채택|기각", "")


def test_positional_text_cannot_become_option(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    r = action(client, owner, "tf/ticket", "note", params={"node": "tftf:/", "t": "UP-10"}, form={"text": "--drop 장난"})
    assert r.status_code == 200, r.text
    [args] = [c["args"] for c in calls(bin_dir) if "note" in c["args"]]
    assert args[args.index("--") + 2:] == ["UP-10", "--drop 장난"]
    action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "-x 지시", "priority": "P1", "refs": "up-3 DV-1"})
    args = calls(bin_dir)[-1]["args"]
    assert "--priority=P1" in args and "--refs=UP-3,DV-1" in args and args[args.index("--") + 2:] == ["-x 지시"]


def test_prefixed_ticket_ids_are_accepted():
    """tf #326: `<인스턴스>.<역할>-<번호>` 꼴 티켓 ID도 받는다."""
    assert tf._ticket("moonlet.LEADER-1") == "moonlet.LEADER-1" and tf._ticket("LEADER-1") == "LEADER-1"
    assert tf.trace_root("/:moonlet.LEADER-679") == "moonlet.LEADER-679"
    for bad in ("../x.LEADER-1", "Moonlet.LEADER-1", "moonlet.leader-1"):
        try:
            tf._ticket(bad)
        except tf.TfError:
            continue
        raise AssertionError(bad)


def test_invalid_ids_and_readonly_nodes_are_rejected(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    assert screen(client, owner, "tf/ticket", node="tftf:/", t="../x").status_code == 400
    assert screen(client, owner, "tf/node", node="nope:/").status_code == 400
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/DV", "t": "UP-10"}, form={"choice": "채택"})
    assert r.status_code == 400 and "보기만" in r.json()["detail"]
    sub = json.dumps(screen(client, owner, "tf/node", node="tftf:/DV").json(), ensure_ascii=False)
    assert "새 지시" not in sub and "ack" not in sub


def test_send_button_is_node_screen_fab(env):
    client, _ = env
    owner = login(client, OWNER)
    page = client.post("/api/ui/screen", json={"route": "tf/node", "params": {"node": "tftf:/"}}, headers=owner | CHAT_UI).json()
    assert page["fab"]["label"] == "새 지시 보내기"
    assert page["fab"]["action"] == {"type": "navigate", "route": "tf/send", "params": {"node": "tftf:/"}}
    assert not any(n.get("label") == "새 지시 보내기" for n in walk(page["body"]))  # 본문에는 다시 두지 않는다
    sub = client.post("/api/ui/screen", json={"route": "tf/node", "params": {"node": "tftf:/DV"}}, headers=owner | CHAT_UI).json()
    assert "fab" not in sub and not any(n.get("label") == "새 지시 보내기" for n in walk(sub["body"]))


def _section_titles(body):
    return [line["children"][0]["text"] for line in body
            if line.get("type") == "row" and line.get("children") and line["children"][0].get("style") == "title_medium"]


def _tk(tid, to, status="doing", progress=None, ago=60, blocked_by=(), title=None, trace=None):
    """board 티켓 한 줄 — ago초 전에 마지막으로 움직였다. trace는 흐름 뿌리(없으면 자기 자신, tf #265)."""
    at = time.time() - ago
    return {"id": tid, "from": "@outer" if tid.startswith("LEADER") else "/Leader", "to": to, "kind": "ops", "priority": "P2",
            "status": status, "title": title or f"{tid} 제목", "trace": trace or f"/:{tid}", "progress": progress,
            "progress_at": at if progress else None, "blocked_by": list(blocked_by), "result": None,
            "created_at": at - 600, "updated_at": at}


def _mine_board(modules, mine, inbox=()):
    return {"layer": "/", "leader": "/Leader", "now": time.time(), "modules": modules, "inbox": list(inbox), "mine": mine}


def _mod(addr, summary, paused=False, **cols):
    return {"address": addr, "summary": summary, "paused": paused, **{k: cols.get(k, []) for k in ("todo", "doing", "blocked", "closed")}}


def _flow_group(body):
    head = next(i for i, line in enumerate(body) if line.get("type") == "row" and line.get("children")
                and line["children"][0].get("text") == "열린 흐름")
    return body[head], body[head + 1]


def _flow_rows(group):
    """흐름 줄마다 (보일 티켓 id, 알약 글, 글들) — 시작 티켓이 끝났으면 제목을 대신한 티켓(DV-256)."""
    out = []
    for r in [n for n in walk(group) if n.get("type") == "row" and (n.get("click") or {}).get("route") == "tf/ticket"]:
        pills = [n.get("text") or n.get("label") for n in walk(r) if n.get("type") in ("status", "badge")]
        out.append((r["click"]["params"]["t"], pills[0], texts({"body": [r]})))
    return out


def _tiles(body):
    """숫자 타일 (이름, 값)."""
    return [(c["children"][1]["text"], c["children"][0]["text"]) for c in walk(body) if c.get("type") == "column"
            and len(c.get("children", [])) == 2 and c["children"][0].get("style") == "headline_small"]


def test_node_sections_in_human_order(env):
    # issue #139·#178(DV-252): 의견 필요 → 보고 → 열린 흐름 → 모듈. '막혔어요'는 없다(블로커가 일하는 중이면 정상 기다림)
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    # 사람이 본 화면(LEADER-251이 /DV의 DV-175를 기다림) 그대로
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[_tk("LEADER-251", "/Leader", "todo", "원인 확인 — /DV에 맡기고 기다림", blocked_by=["DV-175"])]),
         _mod("/DV", "구축·운영 — 구축", doing=[_tk("DV-175", "/DV", progress="개발 자리 확인하고 코드 읽는 중", ago=180,
                                               trace="/:LEADER-251")])],
        [],
        data["board"]["inbox"],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    titles = _section_titles(body)
    assert "막혔어요" not in titles and "내가 보낸 지시" not in titles
    assert titles.index("의견이 필요해요") < titles.index("보고") < titles.index("열린 흐름") < titles.index("모듈")
    _, group = _flow_group(body)
    rows = {r[0]: r for r in _flow_rows(group)}
    # 흐름 4개: LEADER-251(DV-175와 한 흐름) + trace 없는 받은 일 셋(UP-7·UP-8·UP-10, issue #178)
    assert set(rows) == {"LEADER-251", "UP-7", "UP-8", "UP-10"}
    assert rows["LEADER-251"][1] == "처리 중"  # 블로커(지금 차례)가 일하는 중이면 처리 중(LEADER-383)
    assert "구축·운영 처리 중 · 개발 자리 확인하고 코드 읽는 중 · 3분 전" in rows["LEADER-251"][2]  # 블로커 사슬의 지금 단계
    assert rows["UP-7"][1] == "내 답 기다림" and "내 답을 기다려요 · 보고" in rows["UP-7"][2]  # inbox 티켓도 한 흐름(DV-252)
    assert _tiles(body) == [("의견 필요", "1"), ("보고", "2"), ("진행중", "4"), ("멈춤", "0")]
    # 보기 전용 하위 tf도 같은 흐름 단위 진행중·멈춤 두 타일(LEADER-879) — 의견 필요·보고·흐름 목록은 없다
    sub = screen(client, owner, "tf/node", node="tftf:/DV").json()["body"]
    assert _tiles(sub) == [("진행중", "4"), ("멈춤", "0")] and "열린 흐름" not in _section_titles(sub)
    # 의견·보고가 없으면 '내 처리 필요'가 보고 자리에
    data["board"]["inbox"] = []
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    titles = _section_titles(screen(client, owner, "tf/node", node="tftf:/").json()["body"])
    assert titles.index("내 처리 필요") + 1 == titles.index("열린 흐름")


def test_tf_lists_have_grouped_row_keys(env, caplog):
    # DV-934(LEADER-779): 묶음·줄·선에 key — 앱이 다시 받을 때 바뀐 줄만 펼치고 접는다. 줄 key 앞에 묶음 이름을 붙여
    # 같은 티켓이 '의견이 필요해요'와 '열린 흐름'에 함께 있어도(받은 일 UP-10은 흐름이기도 하다) 겹쳐 지워지지 않는다
    client, _ = env
    owner = login(client, OWNER)
    routes = [("tf", {}), ("tf/node", {"node": "tftf:/"}), ("tf/node", {"node": "tftf:/DV"}),
              ("tf/module", {"node": "tftf:/", "addr": "/DV"}), ("tf/module", {"node": "tftf:/", "addr": "/DV", "filter": "closed"}),
              ("tf/past", {"node": "tftf:/"}), ("tf/flows", {"node": "tftf:/"})]
    with caplog.at_level(logging.WARNING, logger="moonlet_server.ui.delta"):
        got = {(route, params.get("node"), params.get("filter")): screen(client, owner, route, **params).json() for route, params in routes}
    assert not [r.getMessage() for r in caplog.records if "ui key 지움" in r.getMessage()]

    body = got[("tf/node", "tftf:/", None)]["body"]
    keys = [n.get("key") for n in body]
    assert all(keys), keys  # 조건부 섹션이 빠져도 아래 묶음 key가 순서에 밀리지 않게 덩이마다
    assert keys.index("asks-head") + 1 == keys.index("asks") and {"reports", "flows", "modules", "past", "flows-past"} <= set(keys)
    by_key = {n["key"]: n for n in body}
    asks = [c.get("key") for c in by_key["asks"]["children"]]
    assert asks[0] == "asks/UP-10" and all(k.startswith("asks/") for k in asks)
    assert [c["key"] for c in by_key["reports"]["children"]][:3] == ["reports/UP-7", "reports/UP-8:line", "reports/UP-8"]
    flows = [c["key"] for c in by_key["flows"]["children"]]
    assert all(k.startswith("flows/") for k in flows) and any("UP-10" in k for k in flows), flows  # asks에도 있는 그 티켓
    assert all(c["key"].startswith("modules/") for c in by_key["modules"]["children"])

    module = {n.get("key") for n in got[("tf/module", "tftf:/", "closed")]["body"]}
    assert "tickets:closed" in module
    # tf 카드가 여럿이라(tftf·other) 카드 안 key 앞에 tf id — 같은 'stats'가 두 카드에 있어도 겹치지 않는다
    home = {n["key"]: n for n in got[("tf", None, None)]["body"]}
    assert {"node:tftf:/", "node:other:/"} <= set(home)
    home = home["node:tftf:/"]
    assert {"tftf://stats", "tftf://asks", "tftf://send"} <= {c.get("key") for c in home["children"]}


def test_stalled_only_when_engine_cannot_move_it(env):
    # LEADER-879: 멈춤 = 엔진이 그 흐름을 지금 진행시킬 수 없음(여기서는 맡은 모듈 멈춤). 3시간째 그대로여도 처리 중·차례 기다림은
    # 진행중이다(옛 2시간 무변화 기준을 없앰). 내 답 기다림도 멈춤이 아니다(issue #139)
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    hours = 3 * 3600
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[
            _tk("LEADER-1", "/Leader", "todo", ago=hours, blocked_by=["DV-1"]),
            _tk("LEADER-2", "/Leader", "todo", ago=hours, blocked_by=["DV-2"]),
            _tk("LEADER-3", "/Leader", "todo", ago=hours, blocked_by=["AU-3"]),
            _tk("LEADER-4", "/Leader", "todo", ago=hours, blocked_by=["UP-12"]),
        ], doing=[_tk("LEADER-5", "/Leader", progress="지시를 나누는 중", ago=hours)]),
         # DV-1은 3시간째 그대로, DV-2는 블로커 UX-2가 방금 움직임(사슬을 따라감)
         _mod("/DV", "구축", doing=[_tk("DV-1", "/DV", progress="테스트 중", ago=hours, trace="/:LEADER-1")],
              blocked=[_tk("DV-2", "/DV", "todo", ago=hours, blocked_by=["UX-2"], trace="/:LEADER-2")]),
         _mod("/UX", "화면 점검", doing=[_tk("UX-2", "/UX", progress="캡처하는 중", ago=60, trace="/:LEADER-2")]),
         _mod("/AU", "감사", paused={"by": "@up", "reason": "점검 기간"},
              todo=[_tk("AU-3", "/AU", "todo", ago=60, trace="/:LEADER-3")])],
        [_tk(f"LEADER-{i}", "/Leader", "doing" if i == 5 else "todo", ago=hours) for i in range(1, 6)],
        [_tk("UP-12", "@up", "todo", ago=hours, title="알림을 켤까요?", trace="/:LEADER-4")],
    )
    data["board"]["inbox"][0].update(kind="decision", choices=["채택", "기각"])
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    ordered = _flow_rows(_flow_group(body)[1])
    # issue #141·DV-252·DV-371: 멈춤 → 내 답 기다림 → 처리 중 → 대기, 같은 묶음은 board가 주는 순서(모듈의 todo·doing·blocked)
    assert [tid for tid, _, _ in ordered] == ["LEADER-3", "LEADER-4", "LEADER-5", "LEADER-1", "LEADER-2"]
    rows = {tid: (pill, t) for tid, pill, t in ordered}
    assert rows["LEADER-1"][0] == "처리 중" and "구축 처리 중 · 테스트 중 · 3시간 전" in rows["LEADER-1"][1]
    assert rows["LEADER-2"][0] == "처리 중" and "화면 점검 처리 중 · 캡처하는 중 · 1분 전" in rows["LEADER-2"][1]
    assert rows["LEADER-3"][0] == "멈춤" and any(s.startswith("감사 모듈이 멈춤 — 점검 기간") for s in rows["LEADER-3"][1])
    assert rows["LEADER-4"][0] == "내 답 기다림" and "내 답을 기다려요 · 알림을 켤까요?" in rows["LEADER-4"][1]
    assert rows["LEADER-5"][0] == "처리 중"  # 블로커 없는 지시는 자기 자신으로 본다 — 오래 걸려도 처리 중
    assert not any("2시간 넘게" in s for _, _, t in ordered for s in t)
    # 진행중 + 멈춤 = 열린 흐름 수(서로 겹치지 않음). 블로커·사람 답은 지시와 한 흐름
    assert _tiles(body)[2:] == [("진행중", "4"), ("멈춤", "1")] and len(ordered) == 5
    # TF 목록 카드도 같은 숫자
    root = screen(client, owner, "tf").json()["body"]
    assert _tiles(root)[:4] == [("의견 필요", "1"), ("보고", "0"), ("진행중", "4"), ("멈춤", "1")]


def test_flow_follows_blocker_in_other_trace(env):
    # LEADER-666: Leader가 지시(LEADER-645)를 trace가 다른 기존 티켓(DV-651, /:LEADER-601)에 블로커로 걸면,
    # 흐름 멤버는 지시 하나뿐이라 블로커가 일하는 중인데도 '멈춤'이 됐다. 흐름도 blocked_by 사슬을 따라간다.
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    hours = 3 * 3600
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[
            _tk("LEADER-645", "/Leader", "todo", ago=hours, blocked_by=["DV-651"]),
            _tk("LEADER-601", "/Leader", "todo", ago=hours, blocked_by=["DV-651"]),
            _tk("LEADER-700", "/Leader", "todo", ago=hours, blocked_by=["DV-700"]),
        ]),
         _mod("/DV", "구축", doing=[_tk("DV-651", "/DV", progress="세션 목록 점 그리는 중", ago=60, trace="/:LEADER-601")],
              blocked=[_tk("DV-700", "/DV", "todo", ago=hours, trace="/:LEADER-601")])],
        [],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    rows = {tid: (pill, t) for tid, pill, t in _flow_rows(_flow_group(body)[1])}
    assert rows["LEADER-645"][0] == "처리 중"
    assert "구축 처리 중 · 세션 목록 점 그리는 중 · 1분 전" in rows["LEADER-645"][1]
    # 블로커(DV-700)가 3시간째 todo여도 모듈이 다른 일(DV-651)을 하는 중이라 차례 기다림 — 멈춤이 아니다(LEADER-879)
    assert rows["LEADER-700"][0] == "대기" and "구축 차례를 기다려요 · DV-700 제목" in rows["LEADER-700"][1]
    # 흐름 수는 trace 뿌리 수 그대로(LEADER-645 · LEADER-601 · LEADER-700)
    assert _tiles(body)[2:] == [("진행중", "3"), ("멈춤", "0")]


def test_fyi_only_flow_is_waiting_not_stalled(env):
    # issue #192: 차례인 티켓이 알림(fyi) todo뿐이면 tf가 다음 실행까지 일부러 미루는 중 — 회색 '대기'와 "알림 대기".
    # 깨울 시각이 지났거나 보통 todo여도 시간만으로는 멈춤이 아니다(LEADER-879). 모듈이 멈췄으면 '멈춤'. fyi 키가 없는 옛 노드도 그대로
    from moonlet_server.ui.screens.tf import _hm

    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    hours, soon, past = 3 * 3600, time.time() + 3 * 3600, time.time() - 3 * 3600

    def fyi(tk, wake):
        return tk | {"fyi": True, "fyi_wake_at": wake}

    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[
            _tk("LEADER-394", "/Leader", "todo", ago=hours, blocked_by=["AU-28"]),
            _tk("LEADER-382", "/Leader", "todo", ago=hours, blocked_by=["LN-150"]),
            _tk("LEADER-392", "/Leader", "todo", ago=hours, blocked_by=["DV-9"]),
            _tk("LEADER-393", "/Leader", "todo", ago=hours, blocked_by=["UX-7"]),
        ]),
         # 13:15 화면의 사례: AU-135·AU-28은 아직 깨울 시각 전, LN-150은 깨울 시각도 3시간 지남
         _mod("/AU", "감사", todo=[fyi(_tk("AU-135", "/AU", "todo", ago=hours), soon),
                                   fyi(_tk("AU-28", "/AU", "todo", ago=hours, trace="/:LEADER-394"), soon)]),
         _mod("/LN", "학습", todo=[fyi(_tk("LN-150", "/LN", "todo", ago=hours, trace="/:LEADER-382"), past)]),
         _mod("/DV", "구축", todo=[_tk("DV-9", "/DV", "todo", ago=hours, trace="/:LEADER-392")]),  # 보통 todo(fyi 키 없음)
         _mod("/UX", "화면 점검", paused={"by": "@up", "reason": "점검 기간"},
              todo=[fyi(_tk("UX-7", "/UX", "todo", ago=hours, trace="/:LEADER-393"), soon)])],
        [],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    rows = {tid: (pill, t) for tid, pill, t in _flow_rows(_flow_group(body)[1])}
    for tid in ("AU-135", "LEADER-394"):
        assert rows[tid][0] == "대기", tid
        # DV-368: 사전 확인([gates])만으로 끝나는 실행은 claude를 안 띄워 알림을 못 챙긴다 — "claude가 뜨는" 차례라고 밝힌다
        assert f"감사에게 급하지 않은 알림으로 왔어요 · claude가 뜨는 다음 차례에 함께 · 늦어도 {_hm(soon)}" in rows[tid][1]
        assert not any("2시간 넘게" in s for s in rows[tid][1])
    assert rows["LEADER-382"][0] == "대기" and not any("2시간 넘게" in s for s in rows["LEADER-382"][1])
    assert rows["LEADER-392"][0] == "대기" and "구축 차례를 기다려요 · DV-9 제목" in rows["LEADER-392"][1]
    assert rows["LEADER-393"][0] == "멈춤" and any(s.startswith("화면 점검 모듈이 멈춤") for s in rows["LEADER-393"][1])
    assert _tiles(body)[2:] == [("진행중", str(len(rows) - 1)), ("멈춤", "1")]


def test_stall_causes_engine_off_and_quota():
    # LEADER-879: 엔진 꺼짐(node.alive 거짓)과 사용량 한도(차례 모듈이 일시 실패로 쉬는 중 + board claude_quota.limited_until)도 멈춤.
    # 여러 원인이 겹치면 위쪽(모듈 멈춤 → 엔진 꺼짐 → 사용량 한도) 하나만. 내 답 기다림은 엔진이 꺼져도 멈춤이 아니다
    from types import SimpleNamespace

    from moonlet_server.ui.screens.tf import _hm, _step_from

    until = time.time() + 1800
    dv = _mod("/DV", "구축", todo=[_tk("DV-1", "/DV", "todo")])
    dv["backoff_until"] = "2026-11-18T01:00:59+0900"
    board = _mine_board([dv], [])
    members = [(dv["todo"][0], dv)]
    on = SimpleNamespace(id="tftf:/", alive=True, paused=False, alive_at=time.time())
    off = SimpleNamespace(id="tftf:/", alive=False, paused=False, alive_at=time.time() - 600)
    assert _step_from(board, members, on)["stalled"] is None  # 한도 값이 없으면 쉼은 엔진이 곧 다시 시도하는 정상 대기
    board["claude_quota"] = {"windows": {}, "limited_until": until}
    assert _step_from(board, members, on)["stalled"] == f"사용량 한도에 걸려 못 해요 · {_hm(until)}에 풀려요"
    assert _step_from(board, members, off)["stalled"] == "엔진이 꺼져 있어요 · 신호 10분 전"
    dv["paused"] = {"by": "@up", "reason": "점검"}
    assert _step_from(board, members, off)["stalled"] == "구축 모듈이 멈춤 — 점검"
    # 한도가 걸려도 차례 티켓이 처리 중이면(이미 띄운 실행) 멈춤이 아니다
    dv["paused"] = False
    doing = _tk("DV-2", "/DV")
    assert _step_from(board, [(doing, dv)], on)["stalled"] is None
    mine = _tk("UP-1", "@up", "todo")
    assert _step_from(board, [(mine, None)], off)["stalled"] is None


def test_ticket_detail_shows_wait_reason_for_standalone_todo(env):
    # DV-368(집주인 신고): 흐름 줄에는 '왜 대기인지'가 보여도 상세에는 '대기' 알약뿐이었다 — 같은 글을 상세에도 보인다.
    from moonlet_server.ui.screens.tf import _hm

    client, bin_dir = env
    owner = login(client, OWNER)
    soon = time.time() + 3600
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(
        [_mod("/DV", "구축", todo=[dict(_tk("DV-366", "/DV", "todo"), fyi=True, fyi_wake_at=soon),
                                   _tk("DV-367", "/DV", "todo")])],
        [],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))

    def wait_texts(tid):
        _set_show(bin_dir, id=tid, from_addr="/Leader", to_addr="/DV", kind="ops", status="todo", body="본문", blockers=[])
        return texts(screen(client, owner, "tf/ticket", node="tftf:/", t=tid).json())

    # 알림(fyi)으로 와 쌓인 것 — 급하지 않은 알림이라는 것과, claude가 뜨는 다음 차례라는 것까지 보인다
    # '상태' 카드의 풀이 줄로 — 무엇을 말하는 줄인지는 섹션 이름표가 정한다(LEADER-496, DV-1152)
    got = wait_texts("DV-366")
    assert got[got.index("상태") + 1] == f"구축에게 급하지 않은 알림으로 왔어요 · claude가 뜨는 다음 차례에 함께 · 늦어도 {_hm(soon)}"
    # 블로커·알림도 아닌 보통 todo — 제 차례를 기다리는 중이라는 것만이라도 보인다
    assert "구축 차례를 기다려요 · DV-367 제목" in wait_texts("DV-367")


def test_waiting_flows_sorted_by_wake_time_after_working(env):
    # DV-371(집주인 요청): 멈춤·내 답 기다림이 없을 때도 처리 중이 대기보다 앞서고, 대기끼리는 예정 시각(fyi_wake_at)이
    # 빠른 순서로, 예정 시각이 없는 대기는 그 뒤에서 tf가 준 순서(board의 todo·doing·blocked 순) 그대로다.
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    soon, later = time.time() + 1000, time.time() + 5000

    def fyi(tk, wake):
        return tk | {"fyi": True, "fyi_wake_at": wake}

    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[
            _tk("LEADER-1", "/Leader", "todo", blocked_by=["DV-1"]),
            _tk("LEADER-2", "/Leader", "todo", blocked_by=["AU-2"]),
            _tk("LEADER-3", "/Leader", "todo", blocked_by=["AU-3"]),
            _tk("LEADER-4", "/Leader", "todo", blocked_by=["DV-4"]),
        ]),
         _mod("/DV", "구축", doing=[_tk("DV-1", "/DV", progress="고치는 중", trace="/:LEADER-1")],
              todo=[_tk("DV-4", "/DV", "todo", trace="/:LEADER-4")]),
         _mod("/AU", "감사", todo=[fyi(_tk("AU-2", "/AU", "todo", trace="/:LEADER-2"), later),
                                   fyi(_tk("AU-3", "/AU", "todo", trace="/:LEADER-3"), soon)])],
        [],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    ordered = _flow_rows(_flow_group(body)[1])
    # 처리 중(LEADER-1) → 대기·예정 시각 빠른 순(LEADER-3 soon, LEADER-2 later) → 대기·예정 시각 없음(LEADER-4, tf 순서 그대로)
    assert [tid for tid, _, _ in ordered] == ["LEADER-1", "LEADER-3", "LEADER-2", "LEADER-4"]


def test_flow_tile_counts_every_open_trace_root(env):
    # issue #178(UP-161): 진행중 + 멈춤 = 열린 티켓(모듈 열 todo·doing·blocked + 받은 일)의 서로 다른 trace 뿌리 수(LEADER-879).
    # 사람이 보낸 지시뿐 아니라 moonlet tf가 스스로 시작한 일(IssueWatcher의 issue 고치기, 정기 점검)도 센다. 끝난 티켓은 안 센다.
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[_tk("LEADER-392", "/Leader", "todo", blocked_by=["DV-245"])],
              closed=[_tk("LEADER-380", "/Leader", "done")]),
         _mod("/DV", "구축", doing=[_tk("DV-247", "/DV", progress="고치는 중", trace="/:IWATCH-1558")],
              todo=[_tk("DV-245", "/DV", "todo", trace="/:LEADER-392")]),
         _mod("/IssueWatcher", "issue 감시", closed=[_tk("IWATCH-1558", "/IssueWatcher", "done")]),
         _mod("/UX", "화면 점검", todo=[_tk("UX-90", "/UX", "todo")])],
        [_tk("LEADER-392", "/Leader", "todo", blocked_by=["DV-245"])],
        [_tk("UP-30", "@up", "todo", title="이대로 할까요?", trace="/:LEADER-392"),
         _tk("UP-31", "@up", "todo", title="점검 보고", trace="/:UX-90")],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    # LEADER-392(지시·DV-245·UP-30) · IWATCH-1558(DV-247) · UX-90(UX-90·UP-31) = 3. 열린 내 지시는 1개뿐이다
    assert _tiles(body)[2:] == [("진행중", "3"), ("멈춤", "0")] and "내 지시" not in [name for name, _ in _tiles(body)]
    # 보기 전용 하위 tf도 같은 흐름 단위(LEADER-879). 모듈이 멈추면 그 흐름이 진행중에서 멈춤으로 옮겨 가고 합은 그대로
    # (/DV 멈춤 — IWATCH-1558만 멈춤. LEADER-392는 내 답 UP-30도 기다려 사람 차례가 먼저라 진행중)
    data["board"]["modules"][1]["paused"] = {"by": "@up", "reason": "점검"}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    assert _tiles(screen(client, owner, "tf/node", node="tftf:/DV").json()["body"]) == [("진행중", "2"), ("멈춤", "1")]


def test_flow_row_id_title_link_agree_when_root_closed(env):
    # LEADER-398(집주인 신고): 타이머가 시작한 흐름은 시작 티켓(EW-1768)이 '정기 일정 watch' 같은 빈 껍데기로 먼저 끝나,
    # 번호·링크는 EW-1768인데 제목은 대신한 DV-257 것이라 눌러도 엉뚱한 티켓으로 갔다(DV-256). 셋이 같은 티켓을 가리켜야 한다.
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(
        [_mod("/EngineWatcher", "엔진 점검", closed=[_tk("EW-1768", "/EngineWatcher", "done", title="정기 일정 watch")]),
         _mod("/DV", "구축", doing=[_tk("DV-257", "/DV", progress="고치는 중", trace="/:EW-1768",
                                       title="엔진 메인 루프가 매 바퀴 스스로 깨워 CPU를 계속 씀")])],
        [],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    rows = {tid: (pill, t) for tid, pill, t in _flow_rows(_flow_group(body)[1])}
    assert set(rows) == {"DV-257"}  # 번호가 이미 DV-257이면 제목·링크도 DV-257일 수밖에 없다
    assert "엔진 메인 루프가 매 바퀴 스스로 깨워 CPU를 계속 씀" in rows["DV-257"][1]
    clicks = {n["click"]["params"]["t"] for n in walk(body) if (n.get("click") or {}).get("route") == "tf/ticket"}
    assert clicks == {"DV-257"}  # 눌러도 EW-1768(끝난 빈 껍데기)이 아니라 지금 일하는 DV-257로 간다


def test_mine_pill_is_who_is_working(env):
    # LEADER-383: 알약은 "지금 누가 손대고 있나" 하나로 — 차례만 기다리면 회색 대기, 누가 처리 중이면 초록 처리 중.
    # 사람이 본 경우(LEADER-382가 처리 중인 DV-236을 기다림)는 목록 '처리 중', 상세는 빨강 '막힘'이 아닌 '하위 일 기다림'
    from test_ui_snapshot import _post

    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[_tk("LEADER-382", "/Leader", "todo", blocked_by=["DV-236"]),
                                          _tk("LEADER-390", "/Leader", "todo", blocked_by=["DV-240"])]),
         _mod("/DV", "구축", doing=[_tk("DV-236", "/DV", progress="여백 고치는 중", trace="/:LEADER-382")],
              todo=[_tk("DV-240", "/DV", "todo", trace="/:LEADER-390")])],
        [],
    )
    data["show"] = {**data["show"], "id": "LEADER-382", "from_addr": "@outer", "to_addr": "/Leader", "kind": "ops", "priority": "P2",
                    "body": "본문", "blockers": [{"blocker_id": "DV-236", "resolved_at": None, "outcome": None}]}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    body = _post(client, owner, "tf/node", {"node": "tftf:/"}).json()["body"]
    pills = {tid: pill for tid, pill, _ in _flow_rows(_flow_group(body)[1])}
    assert pills == {"LEADER-382": "처리 중", "LEADER-390": "대기"}
    tones = {n["label"]: n["tone"] for n in walk(_flow_group(body)[1]) if n.get("type") == "status"}
    assert tones == {"처리 중": "live", "대기": "idle"}
    assert not any(n.get("label") == "진행 중" for n in walk(body))

    def head_page():
        return _post(client, owner, "tf/ticket", {"node": "tftf:/", "t": "LEADER-382"}).json()

    def head_pills():
        return [(n["label"], n["tone"]) for n in walk(_state_card(head_page()["body"])) if n.get("type") == "status"]

    def card_texts():
        return texts({"body": [_state_card(head_page()["body"])]})

    assert ("하위 일 기다림", "idle") in head_pills() and not any(label == "막힘" for label, _ in head_pills())
    # LEADER-496·902: 차례인 DV-236은 단계 목록의 '지금 여기' 한 번만 — progress도 그 단계에 한 번
    assert sum("여백 고치는 중 · 1분 전" in s for s in texts(head_page())) == 1
    assert "바로 아래 하위 일에서 구축이 움직이는 중이에요" in card_texts() and "DV-236 · 구축" in card_texts()
    # 사슬이 더 깊으면(DV-237이 차례) 같은 세로선의 다음 단계로 — 따로 '그 아래에서 지금' 줄은 없다(LEADER-902)
    data["board"]["modules"][1]["doing"] = [_tk("DV-237", "/DV", progress="여백 고치는 중", trace="/:LEADER-382")]
    data["board"]["modules"][1]["blocked"] = [_tk("DV-236", "/DV", "todo", blocked_by=["DV-237"], trace="/:LEADER-382")]
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    assert "하위 일 2단계 아래에서 구축이 움직이는 중이에요" in card_texts() and "여백 고치는 중 · 1분 전" in card_texts()
    assert not any("그 아래에서 지금" in s for s in card_texts())
    assert _ticket_targets(_state_card(head_page()["body"])) == ["DV-236", "DV-237"]
    # 블로커 쪽 모듈이 멈추면 그때만 빨강 막힘, 풀이도 "모듈이 멈춤"으로 바뀐다(단계는 그대로)
    data["board"]["modules"][1]["paused"] = {"by": "@up", "reason": "점검"}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    assert ("막힘", "blocked") in head_pills()
    assert "구축 모듈이 멈춤 — 점검" in card_texts() and "DV-236 · 구축" in card_texts()


def test_module_order_is_fixed_regardless_of_state(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    idle = {"paused": False, "doing": [], "todo": [], "blocked": [], "closed": []}
    busy = BOARD["modules"][0]
    modules = [
        {**idle, "address": "/AU", "summary": "감사"},
        {**busy, "address": "/DV", "summary": "구축"},
        {**idle, "address": "/Leader", "summary": "창구"},
        {**idle, "address": "/UX", "summary": "화면", "todo": busy["doing"]},
    ]
    (bin_dir / "data.json").write_text(json.dumps({"board": {**BOARD, "modules": modules}, "show": SHOW}, ensure_ascii=False))
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    order = [n["params"]["addr"] for n in walk(body) if n.get("type") == "navigate" and n.get("route") == "tf/module"]
    # 처리 중·대기가 섞여 있어도 Leader → tf가 주는 순서(알파벳순)
    assert order == ["/Leader", "/AU", "/DV", "/UX"]


def test_tf_error_is_shown(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    (bin_dir / "fail").write_text("이미 done")
    r = action(client, owner, "tf/node", "ack", params={"node": "tftf:/"}, args={"t": "UP-7"})
    assert r.status_code == 400 and r.json()["detail"] == "이미 done"


def test_modules_are_shown_by_korean_name(env):
    client, _ = env
    owner = login(client, OWNER)
    node = screen(client, owner, "tf/node", node="tftf:/").json()
    heads = texts(node)
    assert "구축" in heads and "감사" in heads and "DV" not in heads
    ticket = json.dumps(screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json(), ensure_ascii=False)
    assert "→ 나" in ticket and "엔진" in ticket and "@engine" not in ticket


def test_report_is_confirmed_with_button_choice(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/", "t": "UP-7"}, args={"choice": "확인"},
               form={"note": "잘 봤어요"})
    assert r.status_code == 200, r.text
    assert "- UP-7 | 확인 | 잘 봤어요" in applied(bin_dir)["stdin"]


def test_answer_opens_next_decision(env):
    """답한 뒤 남은 결정(보고 제외, 방금 답한 것 제외)이 있으면 목록에 들르지 않고 첫 번째를 연다(moonlet #221)."""
    client, bin_dir = env
    owner = login(client, OWNER)
    params = {"node": "tftf:/", "t": "UP-10"}
    # 남은 것이 보고뿐(UP-7·UP-8) — 지금처럼 목록으로
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "채택"})
    assert r.status_code == 200, r.text
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "back"]
    assert r.json()["effects"][0]["message"] == "'채택'로 답했어요"

    from test_ui_snapshot import _inbox
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"]["inbox"] += [_inbox("UP-12", "decision", "둘째 결정", ["채택", "기각"]),
                               _inbox("UP-14", "decision", "셋째 결정", ["채택", "기각"])]
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "기각"})
    assert r.status_code == 200, r.text
    toast_, back_, nav = r.json()["effects"]
    assert (toast_["type"], back_["type"], nav["type"]) == ("toast", "back", "navigate")
    assert toast_["message"] == "'기각'로 답했어요 · 남은 결정 2건"
    assert nav["route"] == "tf/ticket" and nav["params"] == {"node": "tftf:/", "t": "UP-12"}
    # 보고에 답해도 남은 결정으로 간다(UP-10이 첫째)
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/", "t": "UP-7"}, args={"choice": "확인"})
    assert r.json()["effects"][2]["params"]["t"] == "UP-10" and "남은 결정 3건" in r.json()["effects"][0]["message"]


def test_closed_tab_loads_more(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    params = {"node": "tftf:/", "addr": "/DV", "filter": "closed"}
    first = screen(client, owner, "tf/module", **params).json()
    heads = done_titles(first)
    assert len(heads) == 20 and heads[0] == "끝난 일 0"
    assert any(n.get("label") == "더 보기" for n in walk(first["body"]))

    r = action(client, owner, "tf/module", "more", params=params)
    second = rendered(r.json()["effects"])
    assert second["params"]["pages"] == "2"
    assert len(done_titles(second)) == 40

    third = screen(client, owner, "tf/module", **params, pages="3").json()
    heads = done_titles(third)
    assert len(heads) == 45 and heads[-1] == "끝난 일 44"
    assert not any(n.get("label") == "더 보기" for n in walk(third["body"]))


def labels(nodes):
    return [n.get("label") for n in walk(nodes) if n.get("type") == "button"]


def test_pause_is_at_bottom_unless_paused(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    params = {"node": "tftf:/", "addr": "/DV"}
    body = screen(client, owner, "tf/module", **params).json()["body"]
    # 멈추지 않은 모듈: 머리 카드에는 상태·설명만, 멈추기는 맨 아래 작은 버튼
    assert not labels(body[0]) and not any(n.get("type") == "text_field" for n in walk(body[0]))
    assert labels(body[-1]) == ["이 모듈 멈추기"]

    r = action(client, owner, "tf/module", "pausing", params=params, args={"on": "1"})
    opened = rendered(r.json()["effects"])
    assert opened["params"]["pausing"] == "1"
    assert labels(opened["body"][-1]) == ["취소", "멈춤"]
    assert any(n.get("id") == "reason" for n in walk(opened["body"][-1]))

    r = action(client, owner, "tf/module", "pause", params={**params, "pausing": "1"}, form={"reason": "점검"})
    assert r.status_code == 200, r.text
    args = calls(bin_dir)[-1]["args"]
    assert "pause" in args and args[-1] == "DV" and any("점검" in a for a in args)

    # 멈춘 모듈: 머리 카드에 멈춤 정보와 다시 켜기, 아래에는 멈추기가 없다
    paused = screen(client, owner, "tf/module", node="tftf:/", addr="/AU").json()["body"]
    assert labels(paused[0]) == ["다시 켜기"] and any("점검" in t for t in texts({"body": paused[0:1]}))
    assert "이 모듈 멈추기" not in labels(paused)


def test_closed_tab_falls_back_on_old_tf(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    (bin_dir / "old_tf").write_text("")
    r = screen(client, owner, "tf/module", node="tftf:/", addr="/DV", filter="closed")
    assert r.status_code == 200, r.text
    assert not any(n.get("label") == "더 보기" for n in walk(r.json()["body"]))


def test_blockers_split_and_link(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    data["show"]["blockers"] = [
        {"blocker_id": "AU-2", "resolved_at": 1793183809.4, "outcome": "done"},
        {"blocker_id": "DV-9", "resolved_at": None, "outcome": None},
    ]
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    for page in (screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json(), _page(client, owner)):  # 옛 앱·지금 앱
        raw = json.dumps(page, ensure_ascii=False)
        assert "blocker_id" not in json.dumps(texts(page), ensure_ascii=False)
        # 아직 기다리는 것은 상태 카드에만, 풀린 블로커는 스레드에만 — 따로 '기다리는 티켓' 섹션은 없다(DV-1152)
        assert "기다리는 티켓" not in raw and "풀린 블로커" not in raw
        assert _ticket_targets(_state_card(page["body"])) == ["DV-9"]
        assert _ticket_targets(_thread_part(page["body"])) == ["AU-2"]


def _page(client, owner, t="UP-10"):
    """지금 앱(렌더러 27)이 받는 티켓 상세 — 상태 알약이 badge로 낮춰지지 않는다."""
    from test_ui_snapshot import _post

    return _post(client, owner, "tf/ticket", {"node": "tftf:/", "t": t}).json()


def _state_card(body):
    """티켓 상세의 '상태' 섹션 머리 바로 아래 카드(DV-1152)."""
    i = next(i for i, n in enumerate(body) if n.get("type") == "row" and any(x.get("text") == "상태" for x in n.get("children", [])))
    return body[i + 1]


def _section_titles(body):
    return [c["text"] for n in body if n.get("type") == "row" for c in n.get("children", [])[:1]
            if c.get("type") == "text" and c.get("style") == "title_medium"]


def test_state_card_holds_waiting_blockers(env):
    """LEADER-894(집주인: "진행중 상태와 그 아래는 뭔지 잘모르겠고, 기다리는 티켓하고 본문하고 뭐가 뭔지 잘 안들어옴"):
    상태 알약·풀이·기다리는 티켓을 '상태' 카드 하나에, 본문은 '내용' 이름표 아래에. 같은 블로커를 한 번만 말한다(LEADER-496 —
    옛 '지금 하는 일 · 자동' 카드·'지금 차례' 줄·'기다리는 티켓' 섹션·스레드 카드). progress가 있으면 그 글이 풀이에(LEADER-583)."""
    client, bin_dir = env
    owner = login(client, OWNER)
    blockers = [{"blocker_id": "AU-2", "resolved_at": 1793183809.4, "outcome": "done"},
                {"blocker_id": "DV-576", "resolved_at": None, "outcome": None},
                {"blocker_id": "DV-577", "resolved_at": None, "outcome": None}]
    # LEADER-578 모양: 리더에게 간 지시, progress 없음 + 기다리는 하위 티켓 둘. 엔진이 남긴 "블로커 … 걸려" 기록도 있다
    _set_show(bin_dir, from_addr="@outer", to_addr="/Leader", status="todo", progress=None, progress_at=None, blockers=blockers,
              thread=[{"seq": 1, "at": 1793183000.0, "author": "@engine", "type": "system",
                       "text": "블로커 DV-576가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"}])
    body = _page(client, owner)["body"]
    card = _state_card(body)
    got = texts({"body": [card]})
    assert [(n["label"], n["tone"]) for n in walk(card) if n.get("type") == "status"][0] == ("하위 일 기다림", "idle")
    # 이 티켓이 board에 없으면 [이 티켓, 첫 블로커]로 잇고 나머지는 '다른 갈래'(LEADER-902). 시험 tf에는 모듈 이름표가 없다
    assert "바로 아래 하위 일에서 Leader 차례를 기다려요" in got
    assert _no_relation(got) and _disclosures(card) == ["다른 갈래 1건"]
    # 같은 블로커는 상태 카드 안 한 번 — 스레드에는 엔진 원래 기록 한 줄, 풀린 AU-2만 '기다린 티켓' 카드
    assert _ticket_targets(body).count("DV-576") == 1 and _ticket_targets(card) == ["DV-576", "DV-577"]
    thread = _thread_part(body)
    assert _ticket_targets(thread) == ["AU-2"]
    assert any("블로커 DV-576가 걸려" in x for x in texts({"body": thread}))
    all_texts = texts({"body": body})
    assert not any("지금 하는 일 · 자동" in x or "지금 차례:" in x or "기다리는 중" in x for x in all_texts)
    assert "기다리는 티켓" not in _section_titles(body)
    # 머리에는 상태 알약이 없고, 이름표는 상태 → 내용 순
    assert not any(n.get("type") == "status" and n["label"] == "하위 일 기다림" for n in walk(body[0]))
    assert _section_titles(body)[:2] == ["상태", "내용"]
    # LEADER-580 모양: 모듈이 progress를 남김 → 머리 풀이는 사슬 그대로, 메모는 '이 티켓' 단계에(LEADER-902)
    _set_show(bin_dir, progress="DV-576 결과 기다리는 중", progress_at=time.time() - 300)
    got = texts({"body": [_state_card(_page(client, owner)["body"])]})
    assert "Leader 메모 · DV-576 결과 기다리는 중 · 5분 전" in got and "바로 아래 하위 일에서 Leader 차례를 기다려요" in got
    # 블로커 하나면 갈래 없음
    _set_show(bin_dir, progress=None, progress_at=None, blockers=blockers[:2])
    card = _state_card(_page(client, owner)["body"])
    assert _no_relation(texts({"body": [card]})) and not _disclosures(card)
    # 끝난 티켓: 블로커 줄 없이 끝난 상태, 결과는 바로 아래 '결과' 섹션
    _set_show(bin_dir, status="done", result="고쳤어요", updated_at=time.time() - 120)
    body = _page(client, owner)["body"]
    card = _state_card(body)
    assert [n["label"] for n in walk(card) if n.get("type") == "status"] == ["완료"] and not _ticket_targets(card)
    assert "2분 전에 끝났어요" in texts({"body": [card]})
    assert _section_titles(body)[:3] == ["상태", "결과", "내용"]


def test_state_card_per_status(env):
    """DV-1152 상태 카드 규칙: 처리 중은 progress가 '지금 하는 일'(LEADER-583), 사람 차례는 답하기 칸 안내, 블로커 없는 대기는 차례 글."""
    client, bin_dir = env
    owner = login(client, OWNER)

    def card_texts():
        return texts({"body": [_state_card(_page(client, owner)["body"])]})

    def card_pills():
        return [n["label"] for n in walk(_state_card(_page(client, owner)["body"])) if n.get("type") == "status"]

    _set_show(bin_dir, to_addr="/DV", status="doing", progress="여백 고치는 중", progress_at=time.time() - 60, blockers=[])
    assert card_pills() == ["처리 중"] and card_texts()[:2] == ["여백 고치는 중", "지금 하는 일 · 1분 전"]
    _set_show(bin_dir, progress=None)
    assert "구축이 처리하고 있어요" in card_texts()  # 받침 있는 이름은 '이'(_josa)
    _set_show(bin_dir, to_addr="@up", from_addr="/Leader", kind="decision", status="todo")
    assert card_pills() == ["내 답 기다림"] and card_texts() == ["맨 아래 답하기 칸에서 답해 주세요"]


def _no_relation(got):
    """단계 사이 고정 글("↓ 이걸 기다려요 · 외 N건")은 뺐다(LEADER-1013)."""
    return not any("이걸 기다려요" in x or "외 1건" in x for x in got)


def _chain_board(bin_dir, modules, show_id, blockers, **show):
    """상태 카드 사슬 시험용 board와 이 티켓 show."""
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(modules, [])
    data["show"] = {**data["show"], "id": show_id, "from_addr": "/DV", "to_addr": "/Leader", "kind": "report", "status": "todo",
                    "progress": None, "body": "본문", "blockers": [{"blocker_id": b, "resolved_at": None, "outcome": None} for b in blockers],
                    **show}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def _chain_page(client, owner, tid):
    from test_ui_snapshot import _post

    return _post(client, owner, "tf/ticket", {"node": "tftf:/", "t": tid}).json()["body"]


def _steps(card):
    """단계 목록의 단계마다 첫 줄 글(앱이 그리는 것만 — disclosure fallback 빼고). 접힌 단계도 순서대로."""
    out = []
    for n in _drawn(card):
        if n.get("type") == "row" and n.get("align") == "top" and n.get("children") and n["children"][0].get("width") == 20:
            first = next(x for x in _drawn(n["children"][1]) if x.get("type") == "text")
            out.append(first["text"])
    return out


def test_await_chain_is_one_line_of_steps(env):
    """LEADER-902(시안 안 1): LEADER-849 → DV-1036 → AW-181 `await: bash …` 실제 모양 — 한 세로선 위 단계 [이 티켓, DV-1036, AW-181].
    끝 단계에 '지금 여기', 자동 대기는 명령 대신 무엇을 하는지만(DV-1152). 카드 안 같은 번호는 한 번, '그 아래에서 지금' 줄은 없다."""
    client, bin_dir = env
    owner = login(client, OWNER)
    _chain_board(bin_dir, [
        _mod("/Leader", "리더", blocked=[_tk("LEADER-849", "/Leader", "todo", blocked_by=["DV-1036"])]),
        _mod("/DV", "구축·운영", blocked=[_tk("DV-1036", "/DV", "todo", blocked_by=["AW-181"], trace="/:LEADER-849",
                                           title="PR #661이 실린 Android 배포 뒤, 푸시 종류별 도착을 전후 비교")]),
        _mod("@await", "", doing=[_tk("AW-181", "@await", title="await: bash work/dv1036-wait.sh 48", trace="/:LEADER-849", ago=33 * 60)])],
        "LEADER-849", ["DV-1036"])
    body = _chain_page(client, owner, "LEADER-849")
    card = _state_card(body)
    got = texts({"body": [card]})
    assert _steps(card) == ["이 티켓 · 리더", "DV-1036 · 구축·운영", "지금 여기 ·"]
    assert "AW-181 · 자동 대기" in got and "자동 대기 중 · 조건이 맞으면 저절로 이어져요 · 33분 전" in got
    assert "하위 일 2단계 아래에서 자동 대기가 움직이는 중이에요" in got
    assert _no_relation(got)
    assert not any("그 아래에서 지금" in x for x in got)
    assert not any("await: bash" in x or "@await" in x for x in texts({"body": body}))
    assert _ticket_targets(card) == ["DV-1036", "AW-181"]  # 이 티켓 단계는 누를 곳이 없고, 번호마다 한 번
    drawn_texts = [n["text"] for n in _drawn(card) if n.get("type") == "text"]
    assert sum("DV-1036" in x for x in drawn_texts) == 1 and sum("AW-181" in x for x in drawn_texts) == 1
    # 끝 단계 점은 처리 중(live), 가운데는 회색, 이 티켓은 속이 빈 점(box) — 끝 단계에는 선이 없다
    assert [n["tone"] for n in _drawn(card) if n.get("type") == "status" and n.get("style") == "dot"] == ["idle", "live"]
    assert sum(1 for n in _drawn(card) if n.get("bg") == "line_strong" and n.get("height") == "fill") == 2
    assert not _disclosures(card)
    # 흐름 줄도 주소 대신 '자동 대기'
    node_body = _chain_node(client, owner)
    assert any("자동 대기 처리 중" in x for x in texts({"body": node_body}))


def _chain_node(client, owner):
    from test_ui_snapshot import _post

    return _post(client, owner, "tf/node", {"node": "tftf:/"}).json()["body"]


def test_long_chain_folds_middle(env):
    """단계 5개 이상이면 이 티켓 + 끝에서 두 단계만 펼치고 가운데를 '… N단계 더'로 접는다. 4개면 다 보인다(UX-237)."""
    client, bin_dir = env
    owner = login(client, OWNER)

    def chain(ids):
        tickets = [_tk(tid, "/DV", "todo", blocked_by=[nxt], trace="/:LEADER-1") for tid, nxt in zip(ids[1:-1], ids[2:])]
        return [_mod("/Leader", "리더", blocked=[_tk("LEADER-1", "/Leader", "todo", blocked_by=[ids[1]])]),
                _mod("/DV", "구축", blocked=tickets, doing=[_tk(ids[-1], "/DV", progress="고치는 중", trace="/:LEADER-1")])]

    four = ["LEADER-1", "DV-1", "DV-2", "DV-3"]
    _chain_board(bin_dir, chain(four), "LEADER-1", ["DV-1"])
    card = _state_card(_chain_page(client, owner, "LEADER-1"))
    assert _steps(card) == ["이 티켓 · 리더", "DV-1 · 구축", "DV-2 · 구축", "지금 여기 ·"] and not _disclosures(card)
    assert "하위 일 3단계 아래에서 구축이 움직이는 중이에요" in texts({"body": [card]})
    six = ["LEADER-1", "DV-1", "DV-2", "DV-3", "DV-4", "DV-5"]
    _chain_board(bin_dir, chain(six), "LEADER-1", ["DV-1"])
    card = _state_card(_chain_page(client, owner, "LEADER-1"))
    assert _disclosures(card) == ["… 3단계 더"]
    # 펼쳐 둔 단계: 이 티켓 · DV-4(지금 여기를 기다림) · 지금 여기(DV-5), 접힌 것 안에 DV-1~3
    top = [c for c in card["children"][0]["children"][1]["children"]]
    assert [c.get("type") for c in top] == ["row", "disclosure", "row", "row"]
    assert _ticket_targets(card) == ["DV-1", "DV-2", "DV-3", "DV-4", "DV-5"]
    assert "하위 일 5단계 아래에서 구축이 움직이는 중이에요" in texts({"body": [card]})


def test_chain_branches_pick_step_leaf(env):
    """갈래: 경로는 _step이 고른 잎 하나(사람 차례 → 최근 처리 중 → tf 순서 첫 잎)로만 잇고, 나머지는 맨 아래 '다른 갈래 N건'."""
    client, bin_dir = env
    owner = login(client, OWNER)
    lead = _tk("LEADER-2", "/Leader", "todo", blocked_by=["DV-10", "UX-10"])

    def board(dv10, ux10, extra=()):
        return [_mod("/Leader", "리더", blocked=[lead]), _mod("/DV", "구축", **dv10), _mod("/UX", "화면", **ux10), *extra]

    # 하나만 처리 중(UX-10) → 그 길
    _chain_board(bin_dir, board({"todo": [_tk("DV-10", "/DV", "todo")]}, {"doing": [_tk("UX-10", "/UX", progress="시안 그리는 중")]}),
                 "LEADER-2", ["DV-10", "UX-10"])
    card = _state_card(_chain_page(client, owner, "LEADER-2"))
    got = texts({"body": [card]})
    assert _steps(card) == ["이 티켓 · 리더", "지금 여기 ·"] and "UX-10 · 화면" in got
    assert _no_relation(got) and _disclosures(card) == ["다른 갈래 1건"]
    assert _ticket_targets(card) == ["UX-10", "DV-10"]  # 경로 한 번 + 다른 갈래 한 번
    # 둘 다 처리 중 → progress가 더 최근인 것(_step과 같음)
    _chain_board(bin_dir, board({"doing": [_tk("DV-10", "/DV", progress="고치는 중", ago=10)]},
                                {"doing": [_tk("UX-10", "/UX", progress="시안", ago=600)]}), "LEADER-2", ["DV-10", "UX-10"])
    assert _ticket_targets(_state_card(_chain_page(client, owner, "LEADER-2")))[0] == "DV-10"
    # 아무도 처리 중이 아니면 tf 순서 첫 잎
    _chain_board(bin_dir, board({"todo": [_tk("DV-10", "/DV", "todo")]}, {"todo": [_tk("UX-10", "/UX", "todo")]}),
                 "LEADER-2", ["DV-10", "UX-10"])
    card = _state_card(_chain_page(client, owner, "LEADER-2"))
    assert _ticket_targets(card)[0] == "DV-10" and "바로 아래 하위 일에서 구축 차례를 기다려요" in texts({"body": [card]})
    # 사람 차례 잎이 있으면 그것 — 깊은 갈래(DV-10 → UP-3)라도
    modules = board({"blocked": [_tk("DV-10", "/DV", "todo", blocked_by=["UP-3"])]}, {"doing": [_tk("UX-10", "/UX", progress="시안")]})
    _chain_board(bin_dir, modules, "LEADER-2", ["DV-10", "UX-10"])
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"]["inbox"] = [{**_tk("UP-3", "@up", "todo", title="어느 쪽으로 할까요?"), "kind": "decision"}]
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    card = _state_card(_chain_page(client, owner, "LEADER-2"))
    got = texts({"body": [card]})
    assert _steps(card) == ["이 티켓 · 리더", "DV-10 · 구축", "지금 여기 ·"]
    assert "하위 일 2단계 아래에서 내 답을 기다려요" in got and "UP-3 · 나" in got
    assert [n["tone"] for n in _drawn(card) if n.get("type") == "status" and n.get("style") == "dot"] == ["idle", "human"]
    assert _no_relation(got) and _ticket_targets(card) == ["DV-10", "UP-3", "UX-10"]


def test_no_chain_without_open_blockers(env):
    """블로커 없음·처리 중·끝남이면 단계 목록 없이 PR #711 상태 카드 그대로."""
    client, bin_dir = env
    owner = login(client, OWNER)
    _chain_board(bin_dir, [_mod("/Leader", "리더", todo=[_tk("LEADER-3", "/Leader", "todo")])], "LEADER-3", [])
    for fields in ({}, {"status": "doing", "progress": "정리 중", "progress_at": time.time() - 60},
                   {"status": "done", "updated_at": time.time() - 60}):
        _set_show(bin_dir, **fields)
        card = _state_card(_chain_page(client, owner, "LEADER-3"))
        assert not _steps(card) and not _ticket_targets(card) and not any("↓" in x for x in texts({"body": [card]}))


def _thread_part(body):
    """진행 스레드 제목 뒤 노드들(글 달기·맨 아래 버튼 줄 포함)."""
    i = next(i for i, n in enumerate(body) if any(x.get("text") == "진행 스레드" for x in walk(n)))
    return body[i + 1:]


def _drawn(value):
    """앱이 그리는 노드·명령만(disclosure의 fallback — 옛 앱용 같은 내용 — 은 빼고)."""
    if isinstance(value, dict):
        yield value
        for k, v in value.items():
            if k != "fallback":
                yield from _drawn(v)
    elif isinstance(value, list):
        for v in value:
            yield from _drawn(v)


def _disclosures(nodes):
    return [n["title"] for n in _drawn(nodes) if n.get("type") == "disclosure"]


def _ticket_targets(nodes):
    return [n["params"]["t"] for n in _drawn(nodes) if n.get("type") == "navigate" and n.get("route") == "tf/ticket"]


def test_blockers_sit_in_thread_at_blocked_time(env):
    """실제 tf 모양 두 가지: 엔진이 '블로커 X가 걸려…' 기록을 남긴 블로커는 그 자리에, 기록이 없는 블로커는 풀린 때(없으면 맨 끝)에."""
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, blockers=[
        {"blocker_id": "UX-19", "resolved_at": 1793326011.5, "outcome": "done"},  # DV-131에서 본 그대로
        {"blocker_id": "AU-2", "resolved_at": 1793325700.0, "outcome": "done"},  # 엔진 기록 없음 → 풀린 때
        {"blocker_id": "DV-9", "resolved_at": None, "outcome": None},  # 엔진 기록 없음·안 풀림 → 맨 끝
    ], thread=[
        {"seq": 1, "at": 1793325615.7, "author": "@engine", "type": "system", "text": "/DV가 꺼냄(todo → doing) — 실행 R-001067 시작"},
        {"seq": 2, "at": 1793325623.2, "author": "@engine", "type": "system",
         "text": "블로커 UX-19가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"},
        {"seq": 3, "at": 1793325626.0, "author": "/DV", "type": "note", "text": "UX-19가 끝나면 캡처한다."},
        {"seq": 4, "at": 1793326200.0, "author": "/DV", "type": "note", "text": "다시 시작"},
    ])
    body = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()["body"]
    part = _thread_part(body)
    entries = part[0]["children"]
    # 꺼냄 → UX-19(엔진 기록 대신) → 노트 → AU-2(풀린 때) → 다시 시작. 아직 기다리는 DV-9는 상태 카드에만(DV-1152)
    order = [(_ticket_targets(e) or [None])[0] or texts({"body": [e]})[-1] for e in entries]
    assert order == ["구축이 꺼냄(대기 → 처리 중) — 실행 R-001067 시작", "UX-19", "UX-19가 끝나면 캡처한다.", "AU-2", "다시 시작"]
    assert not any("블로커 UX-19가 걸려" in t for t in texts({"body": part}))  # 같은 일을 두 번 안 보인다
    # 누르면 같은 화면(tf/ticket)을 그 티켓으로 쌓아 연다 — 앱은 navigate마다 쌓고 뒤로가기로 하나씩 뺀다
    assert _ticket_targets(entries) == ["UX-19", "AU-2"]
    assert _ticket_targets(_state_card(body)) == ["DV-9"]


def test_rare_actions_are_small_buttons_at_bottom(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, from_addr="@outer", status="doing")
    body = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()["body"]
    last = body[-1]
    buttons = [n for n in walk(last) if n.get("type") == "button"]
    assert [b["label"] for b in buttons] == ["로그 R-12", "지시 취소"]
    # 한 줄에 하나씩, 모두 아이콘을 달아 글자 시작이 한 세로선에(LEADER-492)
    assert all(b.get("variant") == "text" and b.get("icon") for b in buttons)
    assert last["type"] == "column"
    # 진행 스레드·글 달기보다 아래
    assert any(n.get("id") == "text" for n in walk(body[-2]))


CHAT_UI = {"X-Moonlet-UI": "11"}
# 실제 tf 스레드 모양(moonlet tf DV-433): 엔진 기록 · 모듈 진행·노트 · 사람 글 · 실행 실패
REAL_THREAD = [
    {"seq": 1, "at": 1793895674.1, "author": "@engine", "type": "system", "text": "/DV가 꺼냄(todo → doing) — 실행 R-004079 시작"},
    {"seq": 2, "at": 1793895691.0, "author": "/DV", "type": "progress", "text": "개발 자리 대기: DV-428"},
    {"seq": 3, "at": 1793896100.0, "author": "@outer", "via": "moonlet", "type": "note", "text": "PDF도 붙일 수 있게 해 줘"},
    {"seq": 4, "at": 1793896145.2, "author": "/DV", "type": "note",
     "text": "엔진 issue 올림: vulpeszerda/taskforce-engine#292\n새 티켓 첨부는 엔진이 모든 파일을 받음"},
    {"seq": 5, "at": 1793896200.0, "author": "@engine", "type": "error", "text": "실행 실패(종료 코드 1)"},
]


def _chat_ticket(client, owner):
    return client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}},
                       headers=owner | CHAT_UI).json()


def test_ticket_thread_is_a_chat(env):
    """LEADER-469: 렌더러 8 이상 앱은 메신저 대화창 — 맨 아래 고정 입력 바(composer)·열면 맨 아래·말풍선."""
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, kind="moonlet-fix", to_addr="/DV", from_addr="/Leader", status="doing", thread=REAL_THREAD)
    page = _chat_ticket(client, owner)
    assert page["composer"] == {"id": "text", "send": {"type": "call", "name": "note", "args": {}}, "placeholder": "스레드에 글 달기"}
    assert page["stick_bottom"] is True
    assert page["start_top"] is True  # 열면 맨 위(제목·본문)부터(LEADER-596)
    # 본문에는 옛 입력 칸이 없다
    assert not [n for n in walk(page["body"]) if n.get("type") == "text_field"]
    # 글 하나가 목록 한 줄 — 맨 아래 따라가기가 마지막 글에 맞춘다
    body = page["body"]
    i = next(i for i, n in enumerate(body) if any(x.get("text") == "진행 스레드" for x in walk(n)))
    engine_start, progress, mine, note, error = body[i + 1:i + 6]
    assert i + 6 == len(body)
    # 엔진 기록: 말풍선 없는 작은 회색 글, 다른 글과 같은 왼쪽 기준선·머리줄(LEADER-492 — 전에는 가운데)
    assert engine_start["align"] == "start" and engine_start["children"][0]["text"].startswith("엔진 · ")
    assert engine_start["children"][1]["type"] == "text" and engine_start["children"][1]["text"].startswith("구축이 꺼냄")
    # 사람 글: 오른쪽 파란 말풍선 / 모듈 글: 왼쪽 흰 말풍선, 위에 누가·언제
    bubble = lambda n: n["children"][1]  # noqa: E731
    assert mine["align"] == "end" and bubble(mine)["bg"] == "accent_soft"
    assert mine["children"][0]["text"].startswith("나 · ")
    for n in (progress, note):
        assert n["align"] == "start" and bubble(n)["bg"] == "surface" and n["children"][0]["text"].startswith("구축 · ")
    assert "taskforce-engine#292" in json.dumps(note, ensure_ascii=False)  # 여러 줄 글은 마크다운으로
    assert bubble(error)["bg"] == "status_blocked_bg"


def test_chat_thread_items_share_one_left_line_in_time_order(env):
    """LEADER-492: 엔진 줄(가운데)·기다리는 티켓(점+들여쓰기)·리더 글(왼쪽 말풍선)이 섞여 읽는 선이 흔들렸다.
    실제 LEADER-491 모양으로: 내 글이 아닌 항목은 모두 같은 틀 — 머리줄(누가·언제) 아래 내용, 왼쪽 여백 없음, 시간순."""
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, from_addr="@outer", status="todo", blockers=[{"blocker_id": "DV-455", "resolved_at": None, "outcome": None}], thread=[
        {"seq": 1, "at": 1793920700.0, "author": "@engine", "type": "system", "text": "사람(사람)이 그리핀 세션 21 경유로 처리: send"},
        {"seq": 2, "at": 1793920701.0, "author": "@engine", "type": "system", "text": "/Leader가 꺼냄(todo → doing) — 실행 R-004244 시작"},
        # 노트가 블로커 기록보다 먼저 왔어도(seq 순서와 다르게) 시각대로 놓인다
        {"seq": 4, "at": 1793920790.0, "author": "/Leader", "type": "note", "text": "DV-455(build)로 그대로 넘김."},
        {"seq": 3, "at": 1793920760.0, "author": "@engine", "type": "system",
         "text": "블로커 DV-455가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"},
    ])
    entries = _thread_part(_chat_ticket(client, owner)["body"])[:4]  # 그 뒤는 답하기 칸
    heads = [e["children"][0]["text"] for e in entries]
    # 아직 기다리는 블로커는 스레드에 엔진 원래 기록 한 줄 — 카드는 상태 카드에만(DV-1152)
    assert [h.split(" · ")[0] for h in heads] == ["엔진", "엔진", "엔진", "Leader"]  # 시험 tf에는 모듈 이름표가 없다
    times = [h.split(" · ")[1] for h in heads]
    assert times == sorted(times)
    for e in entries:
        assert e["type"] == "column" and e["align"] == "start" and e["padding"][3] == "none"
        assert e["children"][0]["style"] == "label_small"
    assert not _ticket_targets(entries) and "블로커 DV-455가 걸려" in entries[2]["children"][1]["text"]
    assert not any(n.get("type") == "text" and n.get("align") == "center" for n in walk(entries))


def test_chat_ticket_puts_answer_last_and_rare_actions_above_thread(env):
    # 답하기 칸은 그리핀의 질문처럼 입력 바 바로 위, 로그·취소 버튼은 스레드 위(스레드와 입력 바 사이에 끼지 않게)
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, thread=REAL_THREAD)
    body = _chat_ticket(client, owner)["body"]
    assert any(x.get("text") == "답하기" for x in walk(body[-1]))
    i = next(i for i, n in enumerate(body) if any(x.get("text") == "진행 스레드" for x in walk(n)))
    assert [b["label"] for b in walk(body[i - 1]) if b.get("type") == "button"] == ["로그 R-12", "로그 R-004079"]
    # 하위 tf(보기만)에는 입력 바가 없다
    page = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/DV", "t": "UP-10"}},
                       headers=owner | CHAT_UI).json()
    assert "composer" not in page


def test_old_app_keeps_inline_thread_input(env):
    # composer를 모르는 앱(렌더러 7 이하)은 전처럼 스레드 아래 입력 칸 — compat가 입력창을 맨 위로 올리지 않게
    client, bin_dir = env
    owner = login(client, OWNER)
    page = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}},
                       headers=owner | {"X-Moonlet-UI": "7"}).json()
    assert "composer" not in page and "stick_bottom" not in page and "start_top" not in page
    assert any(n.get("type") == "text_field" and n.get("id") == "text" for n in walk(page["body"]))


def test_non_image_attachment_is_a_file_chip(env, tmp_path):
    # 이미지가 아닌 첨부는 파일 칩: 이름 · 크기 · 형식, 줄 어디를 눌러도 연다(LEADER-469)
    client, bin_dir = env
    owner = login(client, OWNER)
    _with_attachments(bin_dir, tmp_path)
    data = json.loads((bin_dir / "data.json").read_text())
    data["show"]["attachments"].append({"hash": "f" * 64, "name": "견적서 11월.pdf", "size": 245_760, "mime": "application/pdf"})
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    page = _chat_ticket(client, owner)
    chips_ = [n for n in walk(page["body"]) if n.get("type") == "column" and (n.get("click") or {}).get("type") == "open_url"]
    shown = [[x["text"] for x in walk(c) if x.get("type") == "text"] for c in chips_]
    assert shown == [["compare.html", "2 KB · HTML"], ["견적서 11월.pdf", "240 KB · PDF"]]
    assert "f" * 64 in chips_[1]["click"]["url"]
    # 이미지는 칸 전체가 아니라 미리보기를 누르면 연다(그대로)
    assert len([n for n in walk(page["body"]) if n.get("type") == "image"]) == 1


def test_blocked_ticket_row_links_blockers(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    dv = data["board"]["modules"][0]
    dv["blocked"] = [dict(dv["doing"][0], id="DV-50", status="todo", blocked_by=["AU-7", "LN-3"])]
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    page = screen(client, owner, "tf/module", node="tftf:/", addr="/DV", filter="blocked").json()
    pills = [n for n in walk(page["body"]) if n.get("type") == "badge" and n.get("text") in ("AU-7", "LN-3")]
    assert len(pills) == 2 and all(p["click"]["params"]["t"] == p["text"] for p in pills)


def _set_show(bin_dir, **fields):
    data = json.loads((bin_dir / "data.json").read_text())
    data["show"].update(fields)
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def test_ticket_uses_tf_title_body_data(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, kind="directive", title="타이머 주기를 앞당긴다", body="## 배경\n학습을 더 자주 돌린다.\n\n- LN 매시",
              data={"url": "https://github.com/vulpeszerda/taskforce-engine/issues/80", "secret_field": 1})
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()
    t = texts(page)
    assert "타이머 주기를 앞당긴다" in t and "배경" in t and "학습을 더 자주 돌린다." in t and "LN 매시" in t
    assert "secret_field" not in t  # data 중 사람이 볼 것만
    assert any(n.get("label") == "taskforce-engine issue #80" for n in walk(page["body"]))


def test_answer_card_comes_after_body(env):
    # moonlet #29: 질문을 다 읽은 자리 바로 아래에서 답한다
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, title="결정", body="## 배경\n질문 본문", data={})
    t = texts(screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json())
    assert t.index("질문 본문") < t.index("답하기") < t.index("진행 스레드")


def test_migrated_ticket_shows_data_with_korean_labels(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, kind="improve", title="improve 티켓", body="**observation**\n\n관찰한 것\n\n**suggestion**\n\n주기를 바꾼다",
              data={"observation": "관찰한 것", "suggestion": "주기를 바꾼다"})
    t = texts(screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json())
    assert "주기를 바꾼다" in t and "관찰" in t and "관찰한 것" in t
    assert "improve 티켓" not in t and "observation" not in t and "**observation**" not in t


def test_migrated_bullet_format_is_detected(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, kind="improve", title="improve 티켓",
              body="- **observation**: 두 번 있었다\n\n**suggestion**\n\n규칙을 넣자\n둘째 줄",
              data={"observation": "두 번 있었다", "suggestion": "규칙을 넣자\n둘째 줄"})
    t = texts(screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json())
    assert "규칙을 넣자" in t and "관찰" in t and "두 번 있었다" in t
    assert not any("observation" in x or "suggestion" in x for x in t)


# ---- 티켓별 선택지(moonlet #23, tf #131) ----


def _set_inbox(bin_dir, tid, **fields):
    data = json.loads((bin_dir / "data.json").read_text())
    for item in data["board"]["inbox"]:
        if item["id"] == tid:
            item.update(fields)
            if item.get("choices") is None:
                item.pop("choices")
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def _answer_click(n):
    c = n.get("click")
    c = c[0] if isinstance(c, list) and c else c
    return c if isinstance(c, dict) and c.get("type") == "call" and c.get("name") == "answer" else None


def _choice_rows(page):
    """답하기 칸의 선택지 줄(moonlet #220) — 누르면 바로 그 답을 보내는 줄들의 choice 값."""
    return [_answer_click(n)["args"]["choice"] for n in walk(page["body"]) if n.get("type") == "column" and _answer_click(n)]


def _row_of(page, choice):
    return next(n for n in walk(page["body"]) if n.get("type") == "column" and (_answer_click(n) or {}).get("args", {}).get("choice") == choice)


def test_decision_with_options_uses_tf_choices(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    options = [{"id": "A", "label": "작게", "effect": "이번 주 안", "recommended": True}, {"id": "B", "label": "크게"}]
    _set_show(bin_dir, title="결정", body="둘 중 하나", data={"options": options})
    _set_inbox(bin_dir, "UP-10", choices=["A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향"])
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()
    # 선택지마다 한 줄, 칩·"답 보내기" 없음(moonlet #220)
    assert _choice_rows(page) == ["A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향"]
    assert not [n for n in walk(page["body"]) if n.get("type") == "chips" and n.get("id") == "choice"]
    assert "답 보내기" not in json.dumps(page, ensure_ascii=False)
    # 추천 줄: 라벨 + "· 추천" + 효과 한 줄, 테두리 강조
    a = _row_of(page, "A: 작게 (추천)")
    assert texts({"body": [a]}) == ["A: 작게", "· 추천", "이번 주 안"] and a.get("border")
    b = _row_of(page, "B: 크게")
    assert texts({"body": [b]}) == ["B: 크게"] and not b.get("border")
    assert texts({"body": [_row_of(page, "기각")]}) == ["기각"]  # data.options에 없는 답은 라벨만
    # 답하기 칸이 있으면 본문 아래 "선택지" 카드는 그리지 않는다(중복)
    assert "선택지" not in texts(page) and not any("• A: 작게" in x for x in texts(page))

    params = {"node": "tftf:/", "t": "UP-10"}
    r = action(client, owner, "tf/ticket", "answer", params=params, args=_answer_click(a)["args"])
    assert r.status_code == 200, r.text
    assert "- UP-10 | A: 작게 (추천) | " in applied(bin_dir)["stdin"]

    # 답하기 칸이 없는 끝난 티켓은 "선택지" 카드를 지금처럼 그린다
    _set_show(bin_dir, title="결정", body="둘 중 하나", data={"options": options}, status="done")
    done = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()
    assert not _choice_rows(done) and "선택지" in texts(done)
    assert any("A: 작게 (추천)" in x and "이번 주 안" in x for x in texts(done))
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "다른 방향"})
    assert r.status_code == 400 and "코멘트" in r.json()["detail"]
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "B: 크게"})
    assert r.status_code == 200, r.text
    assert "- UP-10 | B: 크게 | " in applied(bin_dir)["stdin"]


# ---- 답하기 입력창(LEADER-920 안 B — 칩·첨부를 맨 아래 입력창 하나로) ----

V30 = {"X-Moonlet-UI": "30"}
OPTIONS = [{"id": "A", "label": "작게", "effect": "이번 주 안"}, {"id": "B", "label": "크게", "effect": "다음 달", "recommended": True}]
CHOICES = ["A: 작게", "B: 크게 (추천)", "기각", "보류", "다른 방향"]


def _v30(client, owner, route, name=None, form=None, args=None, **params):
    if name is None:
        return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=owner | V30).json()
    body = {"route": route, "params": params, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=owner | V30)


def _decision(bin_dir):
    _set_show(bin_dir, title="노바 문양을 골라 주세요", body="둘 중 하나", data={"options": OPTIONS, "question": "어느 문양으로 할까요?"})
    _set_inbox(bin_dir, "UP-10", choices=CHOICES)


def test_answer_composer_holds_chips_and_body_has_no_buttons(env):
    """집주인 안 B(UP-273): 답하는 곳은 맨 아래 입력창 하나 — 머리 "UP-10에 답하기" + 질문, 칩(선택지·기각·보류, 추천만 강조),
    ↑ = 다른 방향, X = 보통 입력창. 본문에는 고르는 버튼·코멘트 칸·노란 큰 면이 없고 선택지는 표로. 내용이 상태보다 먼저(첫 화면)."""
    client, bin_dir = env
    owner = login(client, OWNER)
    _decision(bin_dir)
    page = _v30(client, owner, "tf/ticket", node="tftf:/", t="UP-10")
    box = page["composer"]
    assert box["style"] == "answer" and box["id"] == "note" and box["label"] == "UP-10에 답하기"
    assert box["question"] == "어느 문양으로 할까요?"
    assert [(c["label"], c.get("recommended")) for c in box["choices"]] == [
        ("A: 작게", None), ("B: 크게", True), ("기각", None), ("보류", None)]  # 첫 번째라서 강조하지 않는다
    assert [c["send"]["args"] for c in box["choices"]][1] == {"choice": "B: 크게 (추천)"}
    assert box["send"]["args"] == {"free": "1"} and box["dismiss"]["name"] == "compose_plain"
    assert box["placeholder"] == "덧붙일 말 · 다른 방향이면 여기에"
    assert box["attach"]["max"] == 5 and box["attach"]["upload"] == "upload" and box["attach"]["accept"] == "media"
    # 본문: 답 버튼·코멘트 칸·노란 면 없음, 선택지 표(추천 표시)
    assert not _choice_rows(page) and not [n for n in walk(page["body"]) if n.get("type") == "text_field"]
    assert "status_human_bg" not in json.dumps(page["body"])
    t = texts(page)
    assert t[t.index("선택지"):t.index("선택지") + 7] == ["선택지", "선택지", "무엇이 달라지나", "A: 작게", "이번 주 안", "B: 크게 · 추천", "다음 달"]
    # 머리 줄 = "내 답 기다림" 알약 + 우선순위, 내용이 상태 카드보다 위
    head = page["body"][0]["children"][0]["children"]
    assert (head[0]["label"], head[0]["tone"], len(head)) == ("내 답 기다림", "human", 2) and "click" not in head[0]
    assert t.index("노바 문양을 골라 주세요") < t.index("내용") < t.index("상태")

    # X → 보통 입력창, 알약을 누르면 다시 답하기(결정은 열린 채)
    plain = rendered(_v30(client, owner, "tf/ticket", "compose_plain", node="tftf:/", t="UP-10").json()["effects"])
    assert plain["composer"]["placeholder"] == "스레드에 글 달기" and "style" not in plain["composer"]
    pill = next(n for n in walk(plain["body"]) if n.get("type") == "status" and n.get("label") == "내 답 기다림")
    assert pill["click"]["name"] == "compose_answer"
    back_ = rendered(_v30(client, owner, "tf/ticket", "compose_answer", node="tftf:/", t="UP-10", plain="1").json()["effects"])
    assert back_["composer"]["style"] == "answer"
    assert not [c for c in calls(bin_dir) if "apply" in c["args"] or "answer" in c["args"]]

    # 옛 앱(29)은 지금의 답하기 카드 그대로
    old = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}},
                      headers=owner | {"X-Moonlet-UI": "29"}).json()
    assert _choice_rows(old) == CHOICES and old["composer"]["placeholder"] == "스레드에 글 달기"


LONG_DECISION = """노바 문양을 하나 골라 주세요. 앱 아이콘과 시작 화면에 같이 씁니다.

## 배경
지금 문양은 임시로 넣은 것이라 작은 화면에서 흐리게 보입니다.

가족이 휴대폰 첫 화면에서 앱을 찾기 어렵다고 했습니다.

## 문제
- 작은 크기(48dp)에서 선이 뭉개집니다.
- 어두운 배경에서 대비가 낮습니다.
- 시작 화면과 아이콘 모양이 다릅니다.

## 선택지
| 안 | 좋은 점 | 아쉬운 점 |
|---|---|---|
| A: 작게 | 이번 주 안에 끝남 | 시작 화면은 그대로 |
| B: 크게 | 아이콘·시작 화면이 맞음 | 다음 달까지 걸림 |

## 추천
- B: 크게 — 두 곳 모양이 같아야 찾기 쉽습니다.
- 급하면 A 먼저 하고 B를 이어 해도 됩니다."""


def test_decision_body_not_folded_and_options_table_once(env):
    """moonlet #782: 답하기 입력창이 있는 결정은 본문을 접지 않고('전체 펼치기' 없음), 본문에 표가 있으면 data 선택지 표를 또 붙이지 않는다."""
    client, bin_dir = env
    owner = login(client, OWNER)
    assert len(md.blocks(LONG_DECISION)) > 8  # 예전에는 8블록에서 잘려 선택지 표·추천이 안 보였다
    _set_show(bin_dir, title="노바 문양을 골라 주세요", body=LONG_DECISION, data={"options": OPTIONS, "question": "어느 문양으로 할까요?"})
    _set_inbox(bin_dir, "UP-10", choices=CHOICES)
    page = _v30(client, owner, "tf/ticket", node="tftf:/", t="UP-10")
    body = json.dumps(page["body"], ensure_ascii=False)
    assert "급하면 A 먼저 하고 B를 이어 해도 됩니다." in body and "좋은 점" in body  # 본문 표·맨 끝 추천 불릿까지 보인다
    assert "전체 펼치기" not in labels(page["body"])
    assert "무엇이 달라지나" not in body and body.count("A: 작게") == 1  # data 표는 안 붙음 — 표는 한 번만
    assert page["composer"]["style"] == "answer" and len(page["composer"]["choices"]) == 4  # 답하기 입력창·칩은 그대로

    # 본문에 표가 없는 결정은 지금처럼 data 선택지 표를 붙인다
    _set_show(bin_dir, title="노바 문양을 골라 주세요", body="둘 중 하나\n\n## 추천\n- B가 낫습니다.", data={"options": OPTIONS, "question": "어느 문양으로 할까요?"})
    t2 = texts(_v30(client, owner, "tf/ticket", node="tftf:/", t="UP-10"))
    assert "무엇이 달라지나" in t2 and "B: 크게 · 추천" in t2

    # 답하기 입력창이 없는 옛 앱(29)은 지금처럼 접는다
    _set_show(bin_dir, title="노바 문양을 골라 주세요", body=LONG_DECISION, data={"options": OPTIONS, "question": "어느 문양으로 할까요?"})
    old = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}},
                      headers=owner | {"X-Moonlet-UI": "29"}).json()
    assert "전체 펼치기" in labels(old["body"]) and "급하면 A 먼저" not in json.dumps(old["body"], ensure_ascii=False)


def test_answer_with_files_attaches_to_result(env, tmp_path, monkeypatch):
    """모든 답에 그림·동영상(LEADER-920): 고르는 즉시 맡기고(큰 파일은 조각으로) 답할 때 id만. tf apply는 첨부를 못 받아서
    결정의 답은 `ticket answer --attach`(결과 attachments에 붙는다), 보류는 `note --attach` 뒤 apply(열린 채)."""
    monkeypatch.setenv("MOONLET_TF_STAGE", str(tmp_path / "stage"))
    client, bin_dir = env
    owner = login(client, OWNER)
    _decision(bin_dir)
    p = {"node": "tftf:/", "t": "UP-10"}

    def up(name, data, **extra):
        item = {"name": name, "mime": "image/png", "data": base64.b64encode(data).decode(), **extra}
        r = _v30(client, owner, "tf/ticket", "upload", form={"files": [item]}, **p)
        assert r.status_code == 200, r.text
        (got,) = [e for e in r.json()["effects"] if e["type"] == "attached"]
        return got

    img = up("문양.png", PNG)
    first = up("영상.mp4", b"abc", size=6)  # 두 조각으로
    assert up("x", b"def", file_id=first["file_id"])["file_id"] == first["file_id"]
    files = [{"file_id": img["file_id"], "name": "문양.png"}, {"file_id": first["file_id"], "name": "영상.mp4"}]

    # 칩 없이 글·첨부만 ↑ = 다른 방향
    r = _v30(client, owner, "tf/ticket", "answer", form={"note": "이 그림처럼", "files": files}, args={"free": "1"}, **p)
    assert r.status_code == 200, r.text
    assert "'다른 방향'로 답했어요(첨부 2개)" in r.json()["effects"][0]["message"]
    (ans,) = [c["args"] for c in calls(bin_dir) if c["args"][:2] == ["ticket", "answer"]]
    attach = [a.split("=", 1)[1] for a in ans if a.startswith("--attach=")]
    assert [os.path.basename(a) for a in attach] == ["문양.png", "영상.mp4"] and ans[-2:] == ["UP-10", "다른 방향 — 이 그림처럼"]
    assert (bin_dir / "sent-문양.png").read_bytes() == PNG and (bin_dir / "sent-영상.mp4").read_bytes() == b"abcdef"
    assert not [c for c in calls(bin_dir) if "apply" in c["args"]]

    # 추천 칩 + 첨부: "(추천)"을 뗀 선택이 결과 글
    img2 = up("b.png", PNG)
    _v30(client, owner, "tf/ticket", "answer", form={"note": "", "files": [img2]}, args={"choice": "B: 크게 (추천)"}, **p)
    assert [c["args"] for c in calls(bin_dir) if c["args"][:2] == ["ticket", "answer"]][-1][-1] == "B: 크게"

    # 보류 + 첨부: 스레드 note에 붙이고 apply(티켓은 열린 채 — 엔진 규칙)
    img3 = up("c.png", PNG)
    r = _v30(client, owner, "tf/ticket", "answer", form={"note": "더 볼게요", "files": [img3]}, args={"choice": "보류"}, **p)
    assert r.status_code == 200, r.text
    note_ = [c["args"] for c in calls(bin_dir) if c["args"][:2] == ["ticket", "note"]][-1]
    assert any(a.startswith("--attach=") and a.endswith("c.png") for a in note_) and note_[-1] == "[보류] 답에 붙인 파일 — 더 볼게요"
    assert "- UP-10 | 보류 | 더 볼게요" in applied(bin_dir)["stdin"]

    # 글도 첨부도 없는 ↑, 올리는 중인 첨부, 너무 많은 첨부는 거절
    r = _v30(client, owner, "tf/ticket", "answer", form={"note": ""}, args={"free": "1"}, **p)
    assert r.status_code == 400 and "덧붙일 말" in r.json()["detail"]
    r = _v30(client, owner, "tf/ticket", "answer", form={"note": "a", "files": [{"name": "x", "uploading": True}]}, args={"free": "1"}, **p)
    assert r.status_code == 400 and "올리는 중" in r.json()["detail"]
    r = _v30(client, owner, "tf/ticket", "answer", form={"note": "a", "files": [img] * 6}, args={"free": "1"}, **p)
    assert r.status_code == 400 and "5개" in r.json()["detail"]
    r = _v30(client, owner, "tf/ticket", "upload", form={"files": [{"name": "big.mp4", "data": "AA==", "size": 101 * 1024 * 1024}]}, **p)
    assert r.status_code == 400 and "100MB" in r.json()["detail"]


def test_answer_steps_match_engine_rules():
    """첨부 붙은 답의 tf 명령(엔진 tflink.answer_steps와 같은 규칙)."""
    from pathlib import Path

    from moonlet_server.ccengine.tflink import answer_steps as engine_steps

    f = [Path("/tmp/a.png")]
    for kind, choice, note in (("decision", "B: 크게 (추천)", "x"), ("decision", "보류", ""), ("report", "후속 지시", "y")):
        assert tf.answer_steps("UP-1", kind, choice, note, f) == engine_steps("UP-1", kind, choice, note, f)
    assert tf.free_choice(["채택", "수정 채택", "기각", "보류"]) == "수정 채택"
    assert tf.free_choice(["했어요", "결과 붙임", "못 해요", "보류"]) == "결과 붙임"
    assert tf.free_choice(["확인"]) is None


# ---- 첨부(moonlet #45, tf #143) ----

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
UI2 = {"X-Moonlet-UI": "2"}
REF_IMG = "sha256:" + "a" * 64
REF_HTML = "sha256:" + "b" * 64


def test_send_with_images_passes_attach_and_cleans_up(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    images = [{"name": "cap.png", "mime": "image/png", "data": base64.b64encode(PNG).decode()},
              {"name": "b.jpg", "mime": "image/jpeg", "data": base64.b64encode(b"jpeg").decode()}]
    r = action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "버튼 위치가 이상해", "images": images})
    assert r.status_code == 200, r.text
    assert "첨부 2개" in json.dumps(r.json(), ensure_ascii=False)
    args = calls(bin_dir)[-1]["args"]
    attach = [a.split("=", 1)[1] for a in args if a.startswith("--attach=")]
    assert [os.path.basename(p) for p in attach] == ["cap.png", "b.jpg"]
    assert args[args.index("--") + 2:] == ["버튼 위치가 이상해"]
    assert (bin_dir / "sent-cap.png").read_bytes() == PNG
    assert not any(os.path.exists(p) for p in attach)  # 보낸 뒤 지운다


def test_send_takes_any_file_kind(env):
    # 이미지만 받던 허용 목록을 없앴다(LEADER-469): 사진 선택기(images)와 파일 선택기(files)를 합쳐 tf에 이름 그대로 붙인다.
    # 사진 선택기는 고를 때마다 image-1부터 이름을 붙여 겹칠 수 있다 — 겹쳐도 둘 다 간다.
    client, bin_dir = env
    owner = login(client, OWNER)
    pdf = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\n"
    photos = [{"name": "image-1.jpeg", "mime": "image/jpeg", "data": base64.b64encode(b"jpeg").decode()}]
    files = [{"name": "견적서 11월.pdf", "mime": "application/pdf", "data": base64.b64encode(pdf).decode()},
             {"name": "../../etc/x.zip", "mime": "application/zip", "data": base64.b64encode(b"PK\x03\x04").decode()},
             {"name": "image-1.jpeg", "mime": "image/jpeg", "data": base64.b64encode(b"other").decode()}]
    r = action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "견적서 봐 줘", "images": photos, "files": files})
    assert r.status_code == 200, r.text
    attach = [a.split("=", 1)[1] for a in calls(bin_dir)[-1]["args"] if a.startswith("--attach=")]
    assert [os.path.basename(p) for p in attach] == ["image-1.jpeg", "견적서 11월.pdf", ".._.._etc_x.zip", "image-1.jpeg"]
    assert len(set(attach)) == 4
    assert (bin_dir / "sent-견적서 11월.pdf").read_bytes() == pdf


def test_send_limits_count_and_size_not_kind(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    send = lambda **form: action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "지시", **form})  # noqa: E731
    one = {"name": "a.bin", "mime": "application/octet-stream", "data": base64.b64encode(b"x").decode()}
    r = send(images=[one] * 2, files=[one] * 3)
    assert r.status_code == 400 and "4개" in r.json()["detail"]
    big = {**one, "data": base64.b64encode(b"x" * (10 * 1024 * 1024 + 1)).decode()}
    r = send(files=[big])
    assert r.status_code == 400 and "10MB" in r.json()["detail"]
    assert send(files=[{"mime": "image/png", "data": "!!!"}]).status_code == 400
    assert not [c for c in calls(bin_dir) if "send" in c["args"]]
    # 이름이 없거나 '.'뿐이면 file-<n>
    assert send(files=[{**one, "name": ".."}]).status_code == 200
    attach = [a.split("=", 1)[1] for a in calls(bin_dir)[-1]["args"] if a.startswith("--attach=")]
    assert [os.path.basename(p) for p in attach] == ["file-1"]


def test_same_send_twice_makes_one_ticket(env, monkeypatch):
    # 보내기를 두 번 눌러 같은 지시가 겹쳐 오면 Leader 티켓이 둘 생겼다(moonlet tf DV-151 — LEADER-181/182 등)
    client, bin_dir = env
    owner = login(client, OWNER)
    form = {"text": "중복 티켓이 자꾸 생기는데 근본적으로 고쳐", "priority": "P1", "refs": "LEADER-181"}
    sends = lambda: [c for c in calls(bin_dir) if "send" in c["args"]]  # noqa: E731

    # 동시에 두 번(앱에서 빠르게 두 번 누름)
    with ThreadPoolExecutor(2) as pool:
        rs = list(pool.map(lambda _: action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form=form), range(2)))
    assert [r.status_code for r in rs] == [200, 200]
    assert all("LEADER-9로 보냈어요" in json.dumps(r.json(), ensure_ascii=False) for r in rs)  # 둘 다 같은 티켓을 본다
    assert len(sends()) == 1
    # 조금 뒤에 다시 와도(앞 요청이 끝난 뒤 다시 누름) 보내지 않는다
    assert action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form=form).status_code == 200
    assert len(sends()) == 1

    # 내용·우선순위·참고·사진 중 하나라도 다르면 다른 지시다
    for other in ({**form, "text": "버튼 위치가 이상해"}, {**form, "priority": "P2"}, {**form, "refs": ""},
                  {**form, "images": [{"mime": "image/png", "data": base64.b64encode(PNG).decode()}]}):
        assert action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form=other).status_code == 200
    assert len(sends()) == 5

    # 시간이 지나면 같은 글도 새 지시로 보낸다
    real = time.monotonic
    monkeypatch.setattr(tf.time, "monotonic", lambda: real() + tf.SEND_DEDUPE_SECONDS + 1)
    action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form=form)
    assert len(sends()) == 6


def test_failed_send_is_not_remembered(env):
    # tf가 실패하면 기억하지 않아 다시 누르면 다시 보낸다
    client, bin_dir = env
    owner = login(client, OWNER)
    (bin_dir / "fail").write_text("x")
    assert action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "다시 보내기"}).status_code == 400
    (bin_dir / "fail").unlink()
    assert action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "다시 보내기"}).status_code == 200
    assert len([c for c in calls(bin_dir) if "send" in c["args"]]) == 2


def test_send_screen_has_image_picker_with_fallback(env):
    client, _ = env
    owner = login(client, OWNER)
    page = screen(client, owner, "tf/send", node="tftf:/").json()
    [picker] = [n for n in walk(page["body"]) if n.get("type") == "image_picker"]
    assert picker["id"] == "images" and picker["value"] == [] and picker["fallback"]["type"] == "text"
    # 파일 선택기를 아는 앱(렌더러 9)에는 사진 옆에 [파일 붙이기](accept="any")
    page = client.post("/api/ui/screen", json={"route": "tf/send", "params": {"node": "tftf:/"}}, headers=owner | {"X-Moonlet-UI": "11"}).json()
    pickers = [(n["id"], n["label"], n.get("accept")) for n in walk(page["body"]) if n.get("type") == "image_picker"]
    assert pickers == [("images", "사진 붙이기", None), ("files", "파일 붙이기", "any")]


def test_send_screen_explains_priority_direction(env):
    # P0~P3만으로는 어느 쪽이 급한지 모르니 머리 글에 방향을 적는다(#85).
    client, _ = env
    owner = login(client, OWNER)
    page = screen(client, owner, "tf/send", node="tftf:/").json()
    texts = [n.get("text") for n in walk(page["body"]) if n.get("type") == "text"]
    assert "우선순위 · P0 가장 급함 → P3 여유" in texts


def test_send_button_is_in_top_bar(env):
    # 본문 끝의 보내기는 지시를 쓰는 동안 키보드에 가려서, 늘 보이는 상단 바로 옮겼다(#217).
    client, _ = env
    owner = login(client, OWNER)
    page = screen(client, owner, "tf/send", node="tftf:/").json()
    [send] = page["actions"]
    assert send["type"] == "icon_button" and send["description"] == "보내기" and send["color"] in ("accent", "primary")  # 옛 렌더러는 primary로 옮겨 받는다(compat)
    assert send["action"]["type"] == "call" and send["action"]["name"] == "send"
    assert not [n for n in walk(page["body"]) if n.get("type") == "button"]


def _with_attachments(bin_dir, tmp):
    img, html = tmp / "img", tmp / "page"
    img.write_bytes(PNG)
    html.write_text("<html><script>alert(1)</script></html>")
    data = json.loads((bin_dir / "data.json").read_text())
    data["show"]["attachments"] = [{"hash": REF_IMG, "name": "cap.png", "size": len(PNG), "mime": "image/png"},
                                   {"hash": "b" * 64, "name": "compare.html", "size": 2048, "mime": "text/html"}]
    data["attachments"] = {REF_IMG: {"ref": REF_IMG, "name": "cap.png", "size": len(PNG), "mime": "image/png", "path": str(img)},
                           REF_HTML: {"ref": REF_HTML, "name": "compare.html", "size": 2048, "mime": "text/html", "path": str(html)}}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def test_ticket_shows_attachments_with_signed_links(env, tmp_path):
    client, bin_dir = env
    owner = login(client, OWNER)
    _with_attachments(bin_dir, tmp_path)
    r = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}}, headers=owner | UI2)
    page = r.json()
    assert "첨부" in texts(page) and "compare.html" in texts(page) and "2 KB · HTML" in texts(page)
    [img] = [n for n in walk(page["body"]) if n.get("type") == "image"]
    links = {n["url"] for n in walk(page["body"]) if n.get("type") == "open_url"}
    assert img["url"] in links and len(links) == 2  # HTML은 미리보기 없이 열기만

    got = client.get(img["url"])
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["content-type"] == "image/png" and got.headers["content-security-policy"] == "sandbox"
    html_url = next(u for u in links if u != img["url"])
    assert "sha256%3A" + "b" * 64 in html_url  # 해시만 준 tf도 sha256: 참조로
    assert client.get(html_url).headers["content-security-policy"] == "sandbox"

    # 서명을 바꾸거나 다른 노드로 돌려 쓰면 막는다
    assert client.get(img["url"].replace("sig=", "sig=0")).status_code == 403
    assert client.get(img["url"].replace("tftf%3A%2F", "other%3A%2F")).status_code == 403


def test_attachment_link_follows_node_access(env, tmp_path):
    client, bin_dir = env
    owner = login(client, OWNER)
    _with_attachments(bin_dir, tmp_path)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    page = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}}, headers=kid | UI2).json()
    [img] = [n for n in walk(page["body"]) if n.get("type") == "image"]
    assert client.get(img["url"]).status_code == 200
    # 접근을 거두면 받은 링크도 더는 안 열린다
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": False})
    assert client.get(img["url"]).status_code == 404


def test_expired_link_is_rejected():
    from moonlet_server import tf as tfmod
    url = tfmod.attachment_link("s", 1, "tftf:/", REF_IMG, now=time.time() - 3 * 3600)
    q = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
    assert not tfmod.check_link("s", 1, "tftf:/", REF_IMG, int(q["exp"]), q["sig"])
    fresh = dict(p.split("=", 1) for p in tfmod.attachment_link("s", 1, "tftf:/", REF_IMG).split("?", 1)[1].split("&"))
    assert tfmod.check_link("s", 1, "tftf:/", REF_IMG, int(fresh["exp"]), fresh["sig"])


def test_old_app_sees_attachment_names_only(env, tmp_path):
    client, bin_dir = env
    owner = login(client, OWNER)
    _with_attachments(bin_dir, tmp_path)
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()  # 렌더러 1
    assert not [n for n in walk(page["body"]) if n.get("type") == "image"]
    assert "앱을 업데이트하면 첨부를 볼 수 있어요" in texts(page)


def test_decision_without_choices_falls_back_to_old_list(env):
    # choices가 없는 옛 tf
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_inbox(bin_dir, "UP-10", choices=None)
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()
    assert _choice_rows(page) == ["채택", "수정 채택", "기각", "보류"]


def test_inbox_splits_asks_and_reports_by_kind(env):
    # report는 tf가 붙인 선택지("확인 / 다시 해 줘 / 후속 지시", tf #131)가 있어도 보고다(#137).
    # 옛 tf의 choices=["확인"] 보고(UP-7)와 지금 tf의 선택지 붙은 보고(UP-8)가 함께 보고 구역·모두 확인에 든다.
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_inbox(bin_dir, "UP-8", choices=["확인", "다시 해 줘", "후속 지시"])
    page = screen(client, owner, "tf/node", node="tftf:/").json()
    t = texts(page)
    asks = t.index("의견이 필요해요")
    reports = t.index("보고", asks)
    assert asks < t.index("결정") < reports < t.index("보고", reports + 1) < t.index("보고2")
    assert "모두 확인" in _buttons(page)

    r = action(client, owner, "tf/node", "ack_all", params={"node": "tftf:/"})
    assert r.status_code == 200, r.text
    stdin = calls(bin_dir)[-1]["stdin"]
    assert "- UP-7 | 확인 | " in stdin and "- UP-8 | 확인 | " in stdin and "UP-10" not in stdin


def test_non_report_with_only_ack_is_report(env):
    # 종류가 report가 아니어도 고를 답이 "확인" 하나뿐이면 보고(#54), 결정은 의견 필요.
    assert tf.is_report({"kind": "notice", "choices": ["확인"]})
    assert not tf.is_report({"kind": "decision", "choices": ["채택", "기각"]})
    assert not tf.is_report({"kind": "decision"})
    assert tf.is_report({"kind": "report", "choices": ["확인", "다시 해 줘", "후속 지시"]})


def test_single_report_has_ack_all_and_empty_inbox_says_nothing_to_do(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"]["inbox"] = data["board"]["inbox"][:1]
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    page = screen(client, owner, "tf/node", node="tftf:/").json()
    assert "모두 확인" in _buttons(page) and "의견이 필요해요" not in texts(page)

    data["board"]["inbox"] = []
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    page = screen(client, owner, "tf/node", node="tftf:/").json()
    t = texts(page)
    assert "처리할 일이 없어요" in t and "의견이 필요해요" not in t and "모두 확인" not in _buttons(page)


def _buttons(page):
    return [n["label"] for n in walk(page["body"]) if n.get("type") == "button"]


def test_past_reports_merge_human_addrs_newest_first(env):
    # 확인한 보고는 tf에서 끝남이 될 뿐이라 사람 주소(@up·@up:AU)의 끝난 티켓을 최신순으로 보여 준다(moonlet #152)
    client, bin_dir = env
    owner = login(client, OWNER)
    node = screen(client, owner, "tf/node", node="tftf:/").json()
    entry = next(n for n in walk(node["body"]) if (n.get("click") or {}).get("route") == "tf/past")
    assert entry["click"]["params"] == {"node": "tftf:/"}

    page = screen(client, owner, "tf/past", node="tftf:/").json()
    assert_known_types(page)
    asked = [c["args"] for c in calls(bin_dir) if c["args"][:2] == ["ticket", "list"]]
    assert {a for args in asked for a in args if a.startswith("--to=")} == {"--to=@up", "--to=@up:AU"}
    heads = [t for t in texts(page) if t.startswith("지난 보고") or t == "감사 직통 보고"]
    assert heads[:5] == ["지난 보고 0", "지난 보고 1", "지난 보고 2", "감사 직통 보고", "지난 보고 3"]
    assert len(heads) == 20 and "더 보기" in _buttons(page)
    # 누르면 지금 보고와 같은 상세(tf/ticket)
    targets = [n["click"]["params"]["t"] for n in walk(page["body"]) if (n.get("click") or {}).get("route") == "tf/ticket"]
    assert targets[:4] == ["UP-200", "UP-199", "UP-198", "UP-150"]

    r = action(client, owner, "tf/past", "more", params={"node": "tftf:/"})
    second = rendered(r.json()["effects"])
    heads = [t for t in texts(second) if t.startswith("지난 보고") or t == "감사 직통 보고"]
    assert len(heads) == 26 and "더 보기" not in _buttons(second)


def test_past_reports_on_old_tf_and_readonly(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    (bin_dir / "old_tf").write_text("")
    page = screen(client, owner, "tf/past", node="tftf:/").json()
    assert "이 tf 버전에서는 볼 수 없어요" in json.dumps(page, ensure_ascii=False)
    # 하위 tf에는 사람 inbox가 없어 진입 줄도 화면도 없다
    sub = screen(client, owner, "tf/node", node="tftf:/DV").json()
    assert not any((n.get("click") or {}).get("route") == "tf/past" for n in walk(sub["body"]))
    assert screen(client, owner, "tf/past", node="tftf:/DV").status_code != 200


def test_flows_past_shows_closed_flows_newest_first(env):
    # 끝난 흐름은 '진행 중인 흐름'에서 빠지니 '지난 흐름' 화면에서 최신순으로 본다(moonlet #178, DV-252)
    client, bin_dir = env
    owner = login(client, OWNER)
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", blocked=[_tk("LEADER-200", "/Leader", "todo", blocked_by=["DV-60"])],
              closed=[_tk("LEADER-100", "/Leader", "done", title="첫 배포", ago=60)]),
         _mod("/DV", "구축",
              closed=[_tk("DV-50", "/DV", "done", title="고친 것", trace="/:LEADER-90", ago=600),
                      _tk("DV-60", "/DV", "done", trace="/:LEADER-200", ago=30)])],
        [],
    )
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    node = screen(client, owner, "tf/node", node="tftf:/").json()
    entry = next(n for n in walk(node["body"]) if (n.get("click") or {}).get("route") == "tf/flows")
    assert entry["click"]["params"] == {"node": "tftf:/"}

    page = screen(client, owner, "tf/flows", node="tftf:/").json()
    assert_known_types(page)
    # DV-60은 아직 열린 LEADER-200 흐름과 한 흐름이라 빠진다(일부만 끝난 흐름은 '진행 중인 흐름' 쪽)
    targets = [n["click"]["params"]["t"] for n in walk(page["body"]) if (n.get("click") or {}).get("route") == "tf/ticket"]
    # LEADER-90(시작 티켓)은 안 보여 DV-50으로 제목을 대신하니, 번호·링크도 DV-50으로 함께 바뀐다(DV-256)
    assert targets == ["LEADER-100", "DV-50"]  # 최신(1분 전) 먼저
    heads = [t for t in texts(page) if t in ("첫 배포", "고친 것")]
    assert heads == ["첫 배포", "고친 것"]

    # 하위 tf에는 흐름 진입 줄도 화면도 없다
    sub = screen(client, owner, "tf/node", node="tftf:/DV").json()
    assert not any((n.get("click") or {}).get("route") == "tf/flows" for n in walk(sub["body"]))
    assert screen(client, owner, "tf/flows", node="tftf:/DV").status_code != 200


def test_report_new_choices_need_comment(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, id="UP-7", kind="report", title="보고", body="머지했어요", data={})
    _set_inbox(bin_dir, "UP-7", choices=["확인", "다시 해 줘", "후속 지시"])
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-7").json()
    assert _choice_rows(page) == ["확인", "다시 해 줘", "후속 지시"]
    params = {"node": "tftf:/", "t": "UP-7"}
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "다시 해 줘"})
    assert r.status_code == 400 and "코멘트" in r.json()["detail"]
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "후속 지시", "note": "테스트도 더해 줘"})
    assert r.status_code == 200, r.text
    assert "- UP-7 | 후속 지시 | 테스트도 더해 줘" in applied(bin_dir)["stdin"]


# ---- 의견 요청 알림(#55) ----


class _FakePush:
    def __init__(self):
        self.sent = []

    async def send(self, token, data):
        self.sent.append((token, data))
        return "sent"


def _set_board_inbox(bin_dir, inbox):
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"]["inbox"] = inbox
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def test_new_ask_is_pushed_once_to_android_and_reports_are_not(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    for device_id, platform in [("android-0001", "android"), ("ios-00000001", "ios")]:
        body = {"device_id": device_id, "platform": platform, "push_token": f"tok-{platform}"}
        assert client.put("/api/devices", json=body, headers=owner).status_code == 204
    app = client.app
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    push = _FakePush()

    def run(watcher):
        asyncio.run(watcher.notify_asks(root))

    watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push)
    run(watcher)  # 처음 보는 노드: 쌓여 있던 요청(UP-10)은 기록만 하고 울리지 않는다
    assert push.sent == []

    new_ask = dict(BOARD["inbox"][2], id="UP-11", title="새 결정")
    new_report = dict(BOARD["inbox"][0], id="UP-12")
    _set_board_inbox(bin_dir, [*BOARD["inbox"], new_ask, new_report])
    run(watcher)
    assert [(t, d["ticket"]) for t, d in push.sent] == [("tok-android", "UP-11")]  # 안드로이드만, 보고(UP-12)는 빼고
    payload = push.sent[0][1]
    assert "id" not in payload and payload["type"] == "tf_ask" and payload["body"] == "새 결정"
    assert (payload["menu"], payload["route"]) == ("tf", "tf/ticket")
    assert json.loads(payload["params"]) == {"node": "tftf:/", "t": "UP-11"}
    assert all(isinstance(v, str) for v in payload.values())
    # 앱 안 알림 목록에도 kind=tf로 한 번 남는다(UP-90). 쌓여 있던 UP-10·보고 UP-12는 남지 않는다.
    notices = client.get("/api/messages", headers=owner).json()
    assert [(m["kind"], m["title"], m["body"]) for m in notices] == [("tf", payload["title"], "새 결정")]
    # 목록에서 눌러도 푸시와 같은 티켓 화면을 연다(issue #158).
    assert {k: notices[0][k] for k in ("menu", "route", "params")} == {k: payload[k] for k in ("menu", "route", "params")}

    # 같은 사건이 다시 와도(재연결), 서버를 다시 띄워도(새 watcher) 두 번 보내지 않는다.
    run(watcher)
    run(TfWatcher(app.state.settings, app.state.db, app.state.hub, push))
    assert len(push.sent) == 1
    assert len(client.get("/api/messages", headers=owner).json()) == 1

    # 답했거나 취소된 요청(UP-11, 그리고 기능을 켜기 전부터 있던 UP-10)은 inbox에서 빠지면 알림을 지우라고 보낸다.
    asks_before = [t["id"] for t in BOARD["inbox"] if not tf.is_report(t)]
    _set_board_inbox(bin_dir, [t for t in BOARD["inbox"] if tf.is_report(t)])
    run(TfWatcher(app.state.settings, app.state.db, app.state.hub, push))  # 서버를 다시 띄운 뒤에도 기억한다
    cleared = push.sent[1:]
    assert sorted(d["ticket"] for _, d in cleared) == sorted([*asks_before, "UP-11"])
    assert all(t == "tok-android" and d == {"type": "tf_ask_clear", "ticket": d["ticket"]} for t, d in cleared)
    run(watcher)  # 한 번만 보낸다
    assert len(push.sent) == 1 + len(cleared)


class _FakeCc:
    """그리핀 엔진 손님 자리(tf_links·tf_notify만). off면 엔진이 꺼진 것."""

    def __init__(self, links, off=False):
        self.links, self.off, self.notified = links, off, []

    def tf_links(self, sid=None):
        from moonlet_server.cc import EngineOff
        if self.off:
            raise EngineOff("꺼짐")
        return self.links

    def tf_notify(self, sid, items):
        self.notified.append((sid, items))
        return {"ok": True, "wake": "pending"}


def _link(lid, sid, root, status="idle", updated=0.0):
    return {"id": lid, "session_id": sid, "node": "tftf:/", "root": root, "title": f"{root} 지시", "origin": "send",
            "session_status": status, "session_updated_at": updated}


def _griffin_events():
    return [
        # 그리핀이 보낸 LEADER-9에서 나온 사람 앞 결정·보고 → 대화로
        {"type": "ticket.created", "ticket": "UP-11", "from": "/Leader", "to": "@up", "kind": "decision", "trace": "/:LEADER-9"},
        {"type": "ticket.created", "ticket": "UP-13", "from": "/Leader", "to": "@up", "kind": "report", "trace": "/:LEADER-9"},
        # 같은 trace의 모듈끼리 티켓 · 연결 안 된 지시의 결정 → 대화로 가지 않는다
        {"type": "ticket.created", "ticket": "DV-50", "from": "/Leader", "to": "/DV", "kind": "build", "trace": "/:LEADER-9"},
        {"type": "ticket.created", "ticket": "UP-12", "from": "/Leader", "to": "@up", "kind": "decision", "trace": "/:LEADER-99"},
        # 연결된 뿌리가 끝남 → '지시가 끝남' · 집주인이 직접 취소한 것은 깨우지 않는다(4.3)
        {"type": "ticket.transition", "ticket": "LEADER-20", "from": "doing", "to": "done", "by": "/Leader"},
        {"type": "ticket.transition", "ticket": "LEADER-21", "from": "todo", "to": "cancelled", "by": "@up"},
        {"type": "ticket.transition", "ticket": "LEADER-9", "from": "todo", "to": "doing", "by": "/Leader"},
    ]


def test_griffin_gets_linked_tickets_and_one_push(env):
    """그리핀이 보낸 지시(AR-32 4.2): trace 뿌리가 연결 표에 있는 사람 앞 티켓만 그 대화로 넘긴다.
    같은 뿌리가 여러 세션에 있으면 가장 최근의 열린 세션. 넘긴 결정은 tf 푸시를 보내지 않는다(그리핀 푸시 하나, D2) —
    앱 안 알림 목록에는 그대로 남는다. 연결 안 된 결정은 지금처럼 tf 푸시."""
    client, bin_dir = env
    owner = login(client, OWNER)
    body = {"device_id": "android-0001", "platform": "android", "push_token": "tok"}
    assert client.put("/api/devices", json=body, headers=owner).status_code == 204
    app = client.app
    app.state.settings.cc_tf_node = "tftf:/"
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    links = [_link(1, 5, "LEADER-9", "closed", 30.0), _link(2, 7, "LEADER-9", "idle", 10.0), _link(3, 6, "LEADER-9", "idle", 5.0),
             _link(4, 8, "LEADER-20")]
    cc, push = _FakeCc(links), _FakePush()
    board = NoticeBoard(app.state.db, push)
    watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, cc=cc, notices=board)
    asyncio.run(watcher.notify_asks(root))  # 처음 보는 노드 기록(쌓인 것은 울리지 않음)
    new = [dict(BOARD["inbox"][2], id="UP-11", title="배포할까요"), dict(BOARD["inbox"][2], id="UP-12", title="다른 결정"),
           dict(BOARD["inbox"][0], id="UP-13", title="PR 머지")]
    _set_board_inbox(bin_dir, [*BOARD["inbox"], *new])
    for ev in _griffin_events():
        watcher._collect(root, ev)
    asyncio.run(watcher._flush())

    assert cc.notified == [
        (7, [{"ticket": "UP-11", "kind": "decision", "title": "배포할까요", "choices": ["채택", "수정 채택", "기각", "보류"],
              "question": "question: 진행할까요?", "node": "tftf:/"},
             {"ticket": "UP-13", "kind": "report", "title": "PR 머지", "choices": [], "question": "summary: 재시작 확인",
              "node": "tftf:/"}]),
        (8, [{"ticket": "LEADER-20", "kind": "done", "title": "LEADER-20 지시", "node": "tftf:/"}]),
    ]
    assert [d["ticket"] for _, d in push.sent] == ["UP-12"]  # 대화로 간 UP-11은 tf 푸시 없음
    notices = client.get("/api/messages", headers=owner).json()
    assert sorted(m["body"] for m in notices) == ["다른 결정", "배포할까요"]  # 목록 기록은 그대로

    # 사건이 다시 와도(같은 묶음은 이미 비움) 두 번 넘기지 않는다
    asyncio.run(watcher._flush())
    assert len(cc.notified) == 2

    # 대화로 넘긴 결정(UP-11)에 답하면 그 대화의 알림(cc:7)도 지운다(LEADER-512). 보고(UP-13)는 묶지 않는다.
    with app.state.db.open() as session:
        assert [(x.ticket, x.tag) for x in session.scalars(select(NoticeLink))] == [("UP-11", "cc:7")]
    owner_id = next(iter(tf.users_for_instance(app.state.db.open(), root.instance)))
    board.record({"type": "notice", "tag": "cc:7", "route": "admin.cc/session", "params": '{"s": 7}'}, {owner_id})
    push.sent.clear()
    _set_board_inbox(bin_dir, [t for t in [*BOARD["inbox"], *new] if t["id"] != "UP-11"])
    asyncio.run(watcher.notify_asks(root))
    # UP-11은 tf 푸시를 보내지 않아(대화로 감) 표지 없이 지운다. 그리핀 알림 지우기는 rev를 싣는다(#589).
    assert [(t, {k: v for k, v in d.items() if k not in ("rev", "expires")}) for t, d in push.sent] == [
        ("tok", {"type": "tf_ask_clear", "ticket": "UP-11"}), ("tok", {"type": "notice_clear", "tag": "cc:7"})]
    assert "rev" not in push.sent[0][1] and push.sent[1][1]["rev"].isdigit()


def test_griffin_off_falls_back_to_tf_push(env):
    """엔진이 꺼져 연결을 못 읽으면 지금처럼 tf 푸시가 간다 — 소식을 잃지 않는다.
    다른 루트 tf의 소식도 모으지만(LEADER-688) 그 tf에 맺은 연결로만 넘긴다 — 같은 번호라도 다른 인스턴스의 연결로 가지 않는다."""
    client, bin_dir = env
    owner = login(client, OWNER)
    body = {"device_id": "android-0001", "platform": "android", "push_token": "tok"}
    assert client.put("/api/devices", json=body, headers=owner).status_code == 204
    app = client.app
    app.state.settings.cc_tf_node = "tftf:/"
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    cc, push = _FakeCc([_link(2, 7, "LEADER-9")], off=True), _FakePush()
    watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, cc=cc)
    asyncio.run(watcher.notify_asks(root))
    _set_board_inbox(bin_dir, [*BOARD["inbox"], dict(BOARD["inbox"][2], id="UP-11", title="배포할까요")])
    watcher._collect(root, _griffin_events()[0])
    asyncio.run(watcher._flush())
    assert cc.notified == [] and [d["ticket"] for _, d in push.sent] == ["UP-11"]

    other = next(n for n in load_nodes(app.state.settings) if n.id == "other:/")
    cc.off = False
    watcher._collect(other, _griffin_events()[0])
    assert list(watcher.griffin_new) == ["other:/"]
    asyncio.run(watcher.notify_griffin(other))
    assert cc.notified == [] and watcher.griffin_new == {}  # 연결(LEADER-9)은 tftf:/ 것이라 other:/ 소식은 넘기지 않는다


# ---- Claude 로그인 끊김 알림(UP-378 B) ----


def _backoff(module, attempt):
    return {"type": "module.backoff", "module": module, "attempt": attempt, "seconds": 60, "failure": "auth"}


def _ended(module, backend="claude", code=0):
    return {"type": "run.ended", "run": "R-1", "module": module, "exit_code": code,
            "summary": {"handled": [], "note": "", **({"backend": backend} if backend else {})}}


def test_login_out_pushes_owner_once_and_clears_on_recovery(env):
    """끊김 약 31분(6번째 쉼)에 집주인 안드로이드에만 한 번. 다른 모듈의 6번째·7번째 쉼, 서버 재시작 뒤에도 다시 안 보낸다.
    claude 실행이 정상으로 끝나면 알림을 지우고, 다음 끊김에서 다시 보낸다. 사용량 한도면 보내지 않는다."""
    client, bin_dir = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    assert action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"},
                  form={f"{kid_id}:tftf": True}).status_code == 200  # 가족도 이 tf를 본다 — 그래도 알림은 집주인만
    for headers, token in [(owner, "tok-owner"), (kid, "tok-kid")]:
        body = {"device_id": f"android-{token}", "platform": "android", "push_token": token}
        assert client.put("/api/devices", json=body, headers=headers).status_code == 204
    app = client.app
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    push = _FakePush()
    board = NoticeBoard(app.state.db, push)

    def feed(watcher, *events):
        for ev in events:
            watcher._collect(root, ev)
        asyncio.run(watcher._flush())

    try:
        watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, notices=board)
        feed(watcher, _backoff("Leader", 5))
        assert push.sent == []  # 5번째 쉼(약 15분) — 아직
        feed(watcher, _backoff("Leader", 6))
        assert [t for t, _ in push.sent] == ["tok-owner"]  # 집주인만
        payload = {k: v for k, v in push.sent[0][1].items() if k not in ("rev", "expires")}
        assert payload == {
            "type": "notice", "title": "Claude 로그인이 끊겼어요 · tftf",
            "body": "30분 넘게 tf가 일을 못 하고 있어요. 맥에서 Claude에 다시 로그인해 주세요.",
            "menu": "tf", "route": "tf/node", "params": json.dumps({"node": "tftf:/"}), "tag": "tf-login:tftf:/"}
        assert push.sent[0][1]["rev"].isdigit()
        notices = client.get("/api/messages", headers=owner).json()  # 앱 안 알림 목록 — 눌러도 같은 화면
        assert [(m["title"], m["route"], m["params"]) for m in notices] == [(payload["title"], "tf/node", payload["params"])]
        assert client.get("/api/messages", headers=kid).json() == []

        # 같은 끊김: 다른 모듈의 6번째 쉼, 7번째 쉼, 사전 확인만 돈 실행(backend 없음)·실패 실행 → 더 없음
        feed(watcher, _backoff("AU", 6), _backoff("LN", 6), _backoff("UX", 7), _ended("AU", backend=None),
             _ended("LN", code=75))
        assert len(push.sent) == 1
        # 서버 재시작(상태를 DB에서 다시 읽음) 뒤 같은 끊김의 6번째 쉼 → 다시 안 보냄
        tf.LOGIN_OUT.clear()
        watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, notices=board)
        assert "tftf:/" in tf.LOGIN_OUT
        feed(watcher, _backoff("Leader", 6))
        assert len(push.sent) == 1

        # 멈춘 흐름에 같은 이유가 한 줄로 보인다(가족 화면으로 본다 — 집주인이 열면 기존 seen 규칙으로 알림이 읽음 처리된다)
        page = json.dumps(screen(client, kid, "tf/node", node="tftf:/").json(), ensure_ascii=False)
        assert "Claude 로그인이 끊겨 못 해요 · 맥에서 다시 로그인해 주세요" in page

        # 로그인 복구: claude 모듈 하나가 정상으로 끝남 → 집주인 기기의 알림 지우기, 화면 줄도 사라짐
        feed(watcher, _ended("UX"))
        assert [(t, d["type"], d["tag"]) for t, d in push.sent[1:]] == [("tok-owner", "notice_clear", "tf-login:tftf:/")]
        assert "tftf:/" not in tf.LOGIN_OUT
        page = json.dumps(screen(client, owner, "tf/node", node="tftf:/").json(), ensure_ascii=False)
        assert "Claude 로그인이 끊겨" not in page
        feed(watcher, _ended("Leader"))
        assert len(push.sent) == 2  # 두 번 지우지 않는다

        # 다음 끊김: 사용량 한도가 걸려 있으면 보내지 않고 "보냄"으로 치지도 않는다
        data = json.loads((bin_dir / "data.json").read_text())
        data["board"]["claude_quota"] = {"windows": {}, "limited_until": time.time() + 1800}
        (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
        feed(watcher, _backoff("Leader", 6))
        assert len(push.sent) == 2 and "tftf:/" not in tf.LOGIN_OUT
        page = json.dumps(screen(client, owner, "tf/node", node="tftf:/").json(), ensure_ascii=False)
        assert "Claude 로그인이 끊겨" not in page
        # 한도가 풀린 뒤 6번째 쉼(로그인 끊김) → 다시 한 번
        data["board"]["claude_quota"] = {"windows": {}, "limited_until": None}
        (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
        feed(watcher, _backoff("AU", 6))
        assert [(t, d["type"]) for t, d in push.sent[2:]] == [("tok-owner", "notice")]
    finally:
        tf.LOGIN_OUT.clear()


# ---- 모듈 오래 쉼 알림(LEADER-1257) ----


def test_backoff_long_pushes_owner_once_per_module_until_it_runs_again(env):
    """attempt 8에 그 노드·모듈마다 집주인 안드로이드에만 한 번. 쉼 한 번이 끝나는 module.backoff_ended·9번째 쉼·서버 재시작에도
    다시 안 보낸다. claude 실행이 정상으로 끝나거나 쉼을 처음부터 다시 세면(attempt < 8) 기기 알림을 지우고 다음 멈춤에 다시 보낸다.
    로그인 끊김 알림(6번째, 노드 하나)과 따로 간다 — 사용량 한도여도 failure 글로 보낸다. busy(자리 대기)는 보내지 않는다."""
    client, _ = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    for headers, token in [(owner, "tok-owner"), (kid, "tok-kid")]:
        body = {"device_id": f"android-{token}", "platform": "android", "push_token": token}
        assert client.put("/api/devices", json=body, headers=headers).status_code == 204
    app = client.app
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    push = _FakePush()
    board = NoticeBoard(app.state.db, push)

    def feed(watcher, *events):
        for ev in events:
            watcher._collect(root, ev)
        asyncio.run(watcher._flush())

    def long(module, attempt, failure="auth"):
        return {**_backoff(module, attempt), "failure": failure, "until": "2026-12-05T10:00:00+09:00"}

    def backoff_sent():
        return [(t, d) for t, d in push.sent if str(d.get("tag", "")).startswith("tf-backoff:")]

    try:
        watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, notices=board)
        feed(watcher, _backoff("Leader", 6))  # 로그인 끊김 알림(노드) — 그대로 간다
        assert [d["tag"] for _, d in push.sent] == ["tf-login:tftf:/"]
        feed(watcher, long("Leader", 7))
        assert backoff_sent() == []  # 7번째 — 아직
        feed(watcher, long("Leader", 8), long("AU", 10))
        sent = backoff_sent()
        assert [t for t, _ in sent] == ["tok-owner", "tok-owner"]  # 집주인만, 모듈마다 하나
        payload = {k: v for k, v in sent[0][1].items() if k not in ("rev", "expires")}
        assert payload == {
            "type": "notice", "title": "tftf /Leader이 로그인 만료로 오래 쉬고 있음",
            "body": "1시간 반 넘게 이 모듈이 일을 못 하고 있어요. 다시 돌면 이 알림은 저절로 지워져요.",
            "menu": "tf", "route": "tf/node", "params": json.dumps({"node": "tftf:/"}), "tag": "tf-backoff:tftf:/:Leader"}
        titles = [m["title"] for m in client.get("/api/messages", headers=owner).json()]
        assert "tftf /AU이 로그인 만료로 오래 쉬고 있음" in titles  # 앱 안 알림 목록에도
        assert client.get("/api/messages", headers=kid).json() == []

        # 같은 멈춤: 쉼 한 번이 끝남(backoff_ended — 재시도 신호), 9번째 쉼, 사전 확인만 돈 실행, 서버 재시작 → 더 없음
        feed(watcher, {"type": "module.backoff_ended", "module": "Leader", "attempt": 8}, long("Leader", 9),
             _ended("Leader", backend=None))
        watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, notices=board)
        feed(watcher, long("Leader", 10), long("AU", 11))
        assert len(backoff_sent()) == 2

        # Leader가 다시 돎 → Leader 알림만 지움(두 번 지우지 않음). 다음 멈춤의 8번째에서 다시 보낸다
        n = len(push.sent)
        feed(watcher, _ended("Leader"), _ended("Leader"))  # 로그인 끊김 알림도 이때 함께 지워진다(기존 동작)
        assert [(d["type"], d["tag"]) for _, d in push.sent[n:]] == [
            ("notice_clear", "tf-login:tftf:/"), ("notice_clear", "tf-backoff:tftf:/:Leader")]
        feed(watcher, long("Leader", 8, failure="quota"))
        assert backoff_sent()[-1][1]["title"] == "tftf /Leader이 사용량 한도로 오래 쉬고 있음"

        # AU는 실행 없이 쉼 횟수가 처음부터(정상 종료가 claude 밖이었음) → 지우고, 다음 8번째에 다시
        n = len(push.sent)
        feed(watcher, long("AU", 1))
        assert [d["tag"] for _, d in push.sent[n:]] == ["tf-backoff:tftf:/:AU"]
        feed(watcher, long("AU", 8, failure=None))
        assert backoff_sent()[-1][1]["title"] == "tftf /AU이 알 수 없는 이유로 오래 쉬고 있음"

        # 자리 대기(busy)는 8번째여도 몇 분 — 보내지 않는다
        n = len(push.sent)
        feed(watcher, long("UX", 8, failure="busy"))
        assert push.sent[n:] == []
    finally:
        tf.LOGIN_OUT.clear()


def _v(client, headers, route, version, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": params},
                       headers=headers | {"X-Moonlet-UI": str(version)}).json()


def _act(client, headers, route, name, version=12, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=headers | {"X-Moonlet-UI": str(version)})


def _griffin(env):
    from cc_fixtures import FakeEngine
    from moonlet_server.ui.screens import cc as ui
    client, bin_dir = env
    client.app.state.cc = FakeEngine()
    client.app.state.settings.cc_tf_node = "tftf:/"
    for cache in (ui._TF_BOARDS, ui._TF_PREFIXES, ui._TF_ANSWERS):
        cache.clear()
    return client, bin_dir, login(client, OWNER), ui


def test_decision_card_answers_tf_directly(env):
    """결정 카드(AR-32 4.5): tf가 준 선택지 버튼 + 코멘트 칸. 누르면 서버가 바로 `human apply`(집주인 이름) — Claude 턴을 거치지 않는다.
    코멘트가 필요한 답은 코멘트 없이 막고, inbox에서 빠지면(여기서든 tf 메뉴에서든 답함) 카드가 "답함" 줄로 바뀐다."""
    client, bin_dir, owner, ui = _griffin(env)
    page = _v(client, owner, "admin.cc/session", 12, s="8")
    labels = [n.get("label") for n in walk(page["body"]) if n.get("type") == "button"]
    assert {"A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향", "tf에서 보기"} <= set(labels)
    assert "다른 방향은 코멘트를 적어야 해요" in texts(page)
    btn = next(n for n in walk(page["body"]) if n.get("type") == "button" and n.get("label") == "B: 크게")
    assert btn["action"]["args"] == {"node": "tftf:/", "ticket": "UP-10", "choice": "B: 크게"}

    r = _act(client, owner, "admin.cc/session", "tf_answer", params={"s": "8"}, args={**btn["action"]["args"], "choice": "다른 방향"})
    assert r.status_code == 400 and "코멘트" in r.json()["detail"]
    r = _act(client, owner, "admin.cc/session", "tf_answer", params={"s": "8"}, args=btn["action"]["args"],
             form={"tfnote_UP-10": "알림 많아 보여"})
    assert r.status_code == 200, r.text
    call_ = applied(bin_dir)
    assert "- UP-10 | B: 크게 | 알림 많아 보여" in call_["stdin"] and f"--user={OWNER}" in call_["args"]
    # 하위 노드·모르는 노드에는 답하지 않는다
    for node in ("tftf:/DV", "nope:/"):
        assert _act(client, owner, "admin.cc/session", "tf_answer", params={"s": "8"},
                    args={**btn["action"]["args"], "node": node}).status_code == 400

    _set_board_inbox(bin_dir, BOARD["inbox"][:2])  # UP-10이 inbox에서 빠짐 = 답함
    ui._TF_BOARDS.clear()
    page = _v(client, owner, "admin.cc/session", 12, s="8")
    assert not [n for n in walk(page["body"]) if n.get("type") == "button" and n.get("label") == "B: 크게"]
    assert any(t.startswith("답함") for t in texts(page))


def test_native_griffin_answers_decision_from_composer_with_file(env, tmp_path, monkeypatch):
    """네이티브 그리핀(LEADER-920 안 B): 대화 안 결정은 기록, 답은 맨 아래 답하기 입력창 — 데이터에 머리(label)·칩(추천만 강조)·↑ 답(free).
    [+]로 붙인 그림은 tf 답 자리에 맡기고(tf_upload), 답(tf_answer)의 결과 첨부로 간다."""
    monkeypatch.setenv("MOONLET_TF_STAGE", str(tmp_path / "stage"))
    client, bin_dir, owner, ui = _griffin(env)
    data = client.get("/api/cc/sessions/8", headers=owner).json()
    (item,) = [x for x in data["items"] if x.get("type") == "tf_ask"]
    assert item["label"] == "UP-10에 답하기" and item["free"] == "다른 방향" and item["max_files"] == 5
    assert [(c["label"], c["recommended"]) for c in item["chips"]] == [
        ("A: 작게", True), ("B: 크게", False), ("기각", False), ("보류", False)]
    file = {"name": "문양.png", "mime": "image/png", "data": base64.b64encode(PNG).decode()}
    r = client.post("/api/cc/sessions/8/op/tf_upload", json={"args": {"file": file}}, headers=owner)
    assert r.status_code == 200, r.text
    staged = r.json()["file"]
    r = client.post("/api/cc/sessions/8/op/tf_answer", headers=owner, json={"args": {
        "node": "tftf:/", "ticket": "UP-10", "choice": "다른 방향", "note": "", "files": [staged]}})
    assert r.status_code == 200, r.text
    (ans,) = [c["args"] for c in calls(bin_dir) if c["args"][:2] == ["ticket", "answer"]]
    assert ans[-2:] == ["UP-10", "다른 방향 — 첨부 참고"] and (bin_dir / "sent-문양.png").read_bytes() == PNG


def test_ticket_numbers_link_to_tf_only_on_renderer_12(env):
    """Claude 글 안 번호 자동 링크(4.5): 이 tf의 접두어(board에 보이는 번호 + UP)에 맞는 것만. `UTF-8` 같은 글자, 코드 안 번호는 그대로.
    링크는 앱 안 주소 `moonlet://tf/<인스턴스>.<번호>`(LEADER-661) — 렌더러 12 앱만 받으므로 11 이하에는 넣지 않는다."""
    from moonlet_server.ui.screens.cc import link_tickets, ticket_pattern
    from moonlet_server.ui.markdown import blocks
    pattern = ticket_pattern(BOARD)
    node = {"type": "column", "children": blocks("DV-45가 끝났고 UP-7도 왔어요. UTF-8·AB-3·`DV-46`은 아님", rich=True)}
    link_tickets(node, {"pattern": pattern, "node": "moonlet:/"})
    runs = next(n for n in walk(node) if n.get("type") == "text")["runs"]
    linked = [(r["text"], r["url"]) for r in runs if r.get("url")]
    assert linked == [("DV-45", "moonlet://tf/moonlet.DV-45"), ("UP-7", "moonlet://tf/moonlet.UP-7")]
    assert any(r.get("code") and r["text"] == "DV-46" and not r.get("url") for r in runs)
    assert "".join(r["text"] for r in runs) == "DV-45가 끝났고 UP-7도 왔어요. UTF-8·AB-3·DV-46은 아님"

    client, bin_dir, owner, ui = _griffin(env)
    from cc_fixtures import TF_EVENTS, _ev
    TF_EVENTS.append(_ev(9, "text", {"text": "UP-10 결정을 기다려요"}, 8))
    try:
        for version, want in ((12, ["moonlet://tf/tftf.UP-10"]), (11, [])):
            page = _v(client, owner, "admin.cc/session", version, s="8")
            urls = [r["url"] for n in walk(page["body"]) for r in n.get("runs") or [] if (r.get("url") or "").startswith("moonlet://tf")]
            assert urls == want, version
    finally:
        TF_EVENTS.pop()


def test_ticket_numbers_link_when_board_ids_have_instance_prefix():
    """board 번호에 인스턴스 접두어가 붙어 와도(`moonlet.LEADER-684`, tf #326) 글 속 옛 꼴 `LEADER-667`이 링크가 된다(LEADER-684 —
    접두어째 접두어로 모아 하나도 안 잡혔다). 표 칸·굵게·목록 안도, 이 인스턴스 접두어를 붙인 번호도. 다른 인스턴스(`tftf.DV-313`)는 아님."""
    from moonlet_server.ui.screens.cc import link_tickets, ticket_pattern, ticket_tops
    from moonlet_server.ui.markdown import blocks
    board = {"modules": [{"todo": [{"id": "moonlet.DV-699"}], "doing": [{"id": "moonlet.LEADER-684"}]}],
             "inbox": [{"id": "moonlet.UP-180"}]}
    # 그리핀 대화 110의 실제 답 꼴: 다른 인스턴스 번호를 접두어 없이 쓴 LEADER-1119는 이 tf에 없어 링크하지 않는다(눌러 "티켓이 없어요"가 났다)
    text = ("**LEADER-667**에서 정했고 DV-678이 고쳤어요.\n\n"
            "| 티켓 | 상태 |\n|---|---|\n| LEADER-677 | 끝 |\n| **DV-690** | 진행 |\n\n"
            "- 목록 안 LEADER-661\n- 접두어째 moonlet.LEADER-646\n- 다른 인스턴스 tftf.DV-313, UTF-8\n"
            "- tftf에서는 후속 LEADER-1119가 남아 있어요")
    node = {"type": "column", "children": blocks(text, rich=True)}
    link_tickets(node, {"pattern": ticket_pattern(board), "tops": ticket_tops(board), "node": "moonlet:/"})
    linked = [r["url"] for n in walk(node) for r in n.get("runs") or [] if r.get("url")]
    assert linked == [f"moonlet://tf/moonlet.{t}" for t in
                      ("LEADER-667", "DV-678", "LEADER-677", "DV-690", "LEADER-661", "LEADER-646")]
    assert ticket_tops(board) == {"DV": 699, "LEADER": 684}


def test_just_sent_ticket_links_before_number_cache_expires(env):
    """막 맡긴 티켓 번호는 기억한 가장 큰 번호(5분)보다 커도 링크가 된다(DV-752 — 03:02에 맡긴 moonlet.LEADER-702가
    2분 뒤 대화에서 링크 안 됨). 이 대화의 tf 카드 번호와 방금 읽은 board로 올리고, 그 밖의 큰 번호는 그대로 거른다."""
    import time
    from moonlet_server.ui.screens.cc import fresh_tops, link_tickets, ticket_pattern
    from moonlet_server.ui.markdown import blocks
    board = {"modules": [{"doing": [{"id": "moonlet.LEADER-701"}, {"id": "moonlet.DV-750"}]}]}
    stale = {"LEADER": 701, "DV": 750}
    text = "moonlet.LEADER-702(P2)로 맡겼어요. LEADER-702도, DV-751도, LEADER-1119는 아님"

    def linked(tops):
        node = {"type": "column", "children": blocks(text, rich=True)}
        link_tickets(node, {"pattern": ticket_pattern(board), "tops": tops, "node": "moonlet:/"})
        return [r["text"] for n in walk(node) for r in n.get("runs") or [] if r.get("url")]

    assert linked(stale) == []  # 고치기 전: 둘 다 "없는 번호"
    assert linked(fresh_tops(stale, None, ["moonlet.LEADER-702"])) == ["moonlet.LEADER-702", "LEADER-702"]
    fresh = {"modules": [{"doing": [{"id": "moonlet.LEADER-702"}, {"id": "moonlet.DV-751"}]}]}
    assert linked(fresh_tops(stale, fresh, [])) == ["moonlet.LEADER-702", "LEADER-702", "DV-751"]
    assert stale == {"LEADER": 701, "DV": 750}  # 기억한 값은 그대로

    # 화면째: 번호 기억이 카드 티켓(LEADER-301)보다 낮아도 글 속 LEADER-301이 링크된다
    client, bin_dir, owner, ui = _griffin(env)
    ui._TF_PREFIXES["tftf:/"] = (time.time(), (ticket_pattern({"modules": [{"closed": [{"id": "tftf.LEADER-1"}]}]}), {"LEADER": 1}))
    try:
        page = _v(client, owner, "admin.cc/session", 12, s="8")
        urls = [r["url"] for n in walk(page["body"]) for r in n.get("runs") or [] if (r.get("url") or "").startswith("moonlet://tf")]
        assert "moonlet://tf/tftf.LEADER-301" in urls
    finally:
        ui._TF_PREFIXES.clear()


def test_path_link_opens_ticket_screen(env):
    """경로형 tf 주소(LEADER-661): 앱은 `moonlet://tf/tftf.UP-10`의 경로를 route로 보낸다(옛 앱도). 서버가 풀어 같은 티켓 화면 —
    접두어 없는 번호는 그리핀이 잇는 tf로, 옛 주소(node·t)도 그대로. 같은 route로 오는 액션도 푼다."""
    client, bin_dir, owner, ui = _griffin(env)
    want = _v(client, owner, "tf/ticket", 12, node="tftf:/", t="UP-10")
    assert want.get("title"), want
    for route, params in (("tf/tftf.UP-10", {}), ("tf/UP-10", {}), ("tf/ticket", {"t": "tftf.UP-10"})):
        page = _v(client, owner, route, 12, **params)
        assert (page["route"], page["params"], page["title"]) == ("tf/ticket", {"node": "tftf:/", "t": "UP-10"}, want["title"]), route
    assert _act(client, owner, "tf/tftf.UP-10", "expand").status_code != 404


def test_ticket_screen_opens_the_griffin_chat_that_sent_it(env):
    """tf 티켓 화면의 '이 지시를 낸 대화'(4.5): trace 뿌리(없으면 티켓 자신)가 연결 표에 있으면 그 그리핀 대화를 연다.
    집주인 · 렌더러 12 앱 · 그리핀 노드만. 엔진이 꺼져 있으면 버튼 없이 화면은 그대로."""
    client, bin_dir, owner, ui = _griffin(env)

    def chat_buttons(version=12):
        page = _v(client, owner, "tf/ticket", version, node="tftf:/", t="UP-10")
        return [n["action"] for n in walk(page["body"]) if n.get("type") == "button" and n.get("label") == "이 지시를 낸 대화"]
    assert chat_buttons() == [{"type": "open_menu", "key": "admin.cc", "route": "admin.cc/session", "params": {"s": "8"}}]
    assert chat_buttons(11) == []
    # 그리핀 기본 tf(cc_tf_node)가 아닌 인스턴스의 티켓에도 그 인스턴스 연결이면 보인다(LEADER-688 — 전에는 cc_tf_node만이라 빠졌다)
    client.app.state.settings.cc_tf_node = "moonlet:/"
    assert len(chat_buttons()) == 1
    client.app.state.cc.off = True
    assert chat_buttons() == []


def test_delegate_button_sends_fixed_message(env):
    """'tf에 맡기기'(4.5): 정해진 메시지를 보낸다. 지시는 Claude가 send 도구로 간다.
    입력창 버튼은 없앴고(LEADER-625) 이미 받아 둔 옛 화면에서 누를 때만 온다."""
    client, bin_dir, owner, ui = _griffin(env)
    page = _v(client, owner, "admin.cc/session", 12, s="3")
    assert "tf에 맡기기" not in [t.get("label") for t in page["composer"]["tools"]]
    assert _act(client, owner, "admin.cc/session", "tf_delegate", params={"s": "3"}).status_code == 200
    sent = [c for c in client.app.state.cc.calls if c[0] == "send"][-1]
    assert sent[1] == 3 and "mcp__moonlet_tf__send" in sent[2]


def test_griffin_inbox_shows_only_griffin_sessions(env):
    """그리핀 첫 화면 "답을 기다려요"(집주인 지시 LEADER-653): 그리핀 세션만 — 질문 대기 세션 → 안 읽은 새 답 세션.
    tf 결정은 board에 사람 차례가 많아도 여기 없고 TF 탭(사람 차례)에만 있다. 대화를 열면 안 읽음이 지워져 목록에서 빠진다."""
    client, bin_dir, owner, ui = _griffin(env)
    many = [dict(BOARD["inbox"][2], id=f"UP-{30 + i}", title=f"결정 {i}") for i in range(9)]
    _set_board_inbox(bin_dir, [*BOARD["inbox"], *many])
    from cc_fixtures import SESSIONS
    live = sorted((s for s in SESSIONS if s["status"] != "closed"), key=lambda s: -s["updated_at"])
    asking = [s for s in live if s.get("asks")]
    unread = [s for s in live if s.get("unread") and not s.get("asks")]
    assert asking and unread  # 진짜 시험 데이터에 둘 다 있다

    def inbox(version=24):
        page = _v(client, owner, "admin.cc", version)
        group = next((n for n in walk(page["body"]) if n.get("type") == "card" and n.get("key") == "waiting"), None)
        titles = [n.get("title") for n in walk(page["body"]) if n.get("type") == "section"]
        buttons = [n.get("label") for n in walk(page["body"]) if n.get("type") == "button"]
        return [(n["overline"], n["action"]) for n in (group or {}).get("children", [])], titles, buttons
    for version in (12, 20, 24):
        rows, titles, buttons = inbox(version)
        assert [o for o, _ in rows] == ["그리핀 질문"] * len(asking) + ["새 답"] * len(unread), version
        assert [a for _, a in rows] == [{"type": "navigate", "route": "admin.cc/session", "params": {"s": str(s["id"])}}
                                        for s in asking + unread]
        assert titles[:1] == [f"답을 기다려요 · {len(asking) + len(unread)}"]
        assert not [b for b in buttons if b and b.startswith("tf에서")]
    # tf 결정은 TF 탭의 노드 화면 '의견이 필요해요'에 그대로 있다
    assert "의견이 필요해요" in _section_titles(screen(client, owner, "tf/node", node="tftf:/").json()["body"])

    # 대화를 열면 엔진에 '봤음'을 알리고(안 읽음 지움, 진짜 엔진은 test_cc), 안 읽음이 없으면 첫 화면에서 빠진다
    first = unread[0]
    _v(client, owner, "admin.cc/session", 24, s=str(first["id"]))
    assert ("seen", first["id"]) in client.app.state.cc.calls
    first["unread"] = False
    try:
        rows, _, _ = inbox()
    finally:
        first["unread"] = True
    assert str(first["id"]) not in [a["params"]["s"] for _, a in rows]


def test_no_session_chip_and_its_ticket_list(env):
    """대화 맨 위 tf 칩("tf 진행 중 N · 보고 N")은 없다(집주인 지시 LEADER-796 — [모두 보기]는 좌상단 배지 메뉴에만).
    진행 띠가 없어도(진행 0개) SDUI 화면에도 네이티브 chips에도 tf 칩이 없다. 이 대화의 tf 지시 목록 화면은 남는다."""
    client, bin_dir, owner, ui = _griffin(env)
    for sid in ("8", "3"):  # 8: 지시 이력 있음(진행 0개) · 3: 연결 없음
        assert not [n for n in walk(_v(client, owner, "admin.cc/session", 12, s=sid)["body"])
                    if n.get("type") == "button" and n.get("label", "").startswith("tf ")], sid
        assert client.get(f"/api/cc/sessions/{sid}", headers=owner).json()["chips"] == [], sid
    tickets = _v(client, owner, "admin.cc/session/tickets", 12, s="8")
    items = [n for n in walk(tickets["body"]) if n.get("type") == "list_item"]
    assert [n["headline"] for n in items] == ["결정"]  # 답을 기다리는 UP-10(제목 '결정')
    texts = [n.get("text") or n.get("label") for n in walk(tickets["body"]) if n.get("type") in ("text", "status")]
    assert texts[-3:] == ["tf에 맡김 · UP-10", "알림 화면", "내 차례"]  # 맡긴 지시 카드 — inbox에 있는 티켓은 끝난 게 아니라 사람 차례
    # 그리핀 알파는 같은 목록을 데이터로 받아 네이티브로 그린다(DV-804) — 같은 줄·같은 카드
    page = client.get("/api/cc/page", params={"route": "admin.cc/session/tickets", "s": "8"}, headers=owner).json()["tickets"]
    assert [(w["overline"], w["title"]) for w in page["waiting"]] == [("결정 요청 · UP-10", "결정")]
    assert page["waiting"][0]["do"] == {"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}}
    card = page["sent"][0]
    assert (card["head"], card["title"], card["state"]["label"]) == ("tf에 맡김 · UP-10", "알림 화면", "내 차례") and not page["taken"]
    none = client.get("/api/cc/page", params={"route": "admin.cc/session/tickets", "s": "3"}, headers=owner).json()
    assert none["empty"]["title"] == "이 대화에서 tf에 맡긴 지시가 없어요" and "tickets" not in none


def test_continued_ticket_looks_like_sent(env, monkeypatch):
    """[그리핀에서 이어 얘기하기]로 이어 받은 티켓(origin='continue')도 이 대화가 보낸 지시와 똑같이 보인다(집주인 지시 LEADER-797 —
    "이어받은 티켓이라는 개념 없애"). 티켓 카드 · 대화의 tf 지시 목록 · 진행 띠. tf 티켓 화면의 [이어 얘기한 대화]는 다른 정보라 남는다."""
    from cc_fixtures import TF_LINKS
    client, bin_dir, owner, ui = _griffin(env)
    monkeypatch.setitem(TF_LINKS[0], "origin", "continue")  # 세션 8이 UP-10을 이어 받음
    tickets = _v(client, owner, "admin.cc/session/tickets", 12, s="8")
    sections = [n["title"] for n in walk(tickets["body"]) if n.get("type") == "section"]
    assert "맡긴 지시" in sections and "이어 받은 티켓" not in sections
    assert "tf에 맡김 · UP-10" in texts(tickets) and not [t for t in texts(tickets) if "이어 받음" in t]
    page = client.get("/api/cc/page", params={"route": "admin.cc/session/tickets", "s": "8"}, headers=owner).json()["tickets"]
    assert [c["head"] for c in page["sent"]] == ["tf에 맡김 · UP-10"] and page["taken"] == []
    overlines = [n["overline"] for n in walk(_v(client, owner, "admin.cc", 12)["body"]) if n.get("type") == "list_item" and n.get("overline")]
    assert not [o for o in overlines if o.startswith("tf 결정")]  # 그리핀 첫 화면에는 tf 결정이 없다(LEADER-653)
    ticket = _v(client, owner, "tf/ticket", 12, node="tftf:/", t="UP-10")
    assert [n["label"] for n in walk(ticket["body"]) if n.get("type") == "button" and "대화" in n.get("label", "")][:1] == ["이어 얘기한 대화"]

    from moonlet_server import cc_view
    from moonlet_server.ui.screens.cc import band_entries, tf_band
    board = {"inbox": [], "modules": [{"address": "/Leader", "doing": [_row("UP-10", "/Leader"), _row("LEADER-1", "/Leader")]},
                                      {"address": "/DV", "name": "구축", "doing": [_row("DV-2", "/DV")]}]}
    board["modules"][0]["doing"][1]["blocked_by"] = ["DV-2"]  # LEADER-1은 DV-2(구축)에 넘김
    links = [{**TF_LINKS[0], "root": "UP-10"}, {**TF_LINKS[0], "id": 9, "root": "LEADER-1", "origin": "send"}]
    entries = band_entries(links, board, {})
    assert "continued" not in entries[0]
    band = tf_band({"node": "tftf:/", "band": entries, "links": links}, board, 8, 18)
    heads = [n["text"] for n in walk(band) if n.get("type") == "text" and n.get("style") == "label_small"]
    who = cc_view.band_data({"node": "tftf:/", "band": entries, "links": links}, board, 8)["rows"]
    assert [(r["id"], r["who"]) for r in who] == [("LEADER-1", heads[0].split(" · ")[1]), ("UP-10", heads[1].split(" · ")[1])]
    assert heads[0].startswith("LEADER-1 · ") and heads[1].startswith("UP-10 · ") and who[0]["who"] != who[1]["who"]
    assert [n["max_lines"] for n in walk(band) if n.get("type") == "text" and n.get("style") == "body_medium"] == [2, 2]


def _row(tid, to, status="doing", blocked_by=(), trace=None, progress=None):
    return {"id": tid, "from": "/Leader", "to": to, "kind": "moonlet-fix", "priority": "P2", "status": status, "title": f"{tid} 제목",
            "trace": trace or f"/:{tid}", "progress": progress, "progress_at": 0, "blocked_by": list(blocked_by), "result": None,
            "created_at": 0, "updated_at": 0}


# 실제 모양(LEADER-582, 2026-11-07): 그리핀 세션 63이 LEADER-581을 보낸 뒤 refs=LEADER-581로 LEADER-582를 보냈다 —
# LEADER-582의 trace는 `/:LEADER-581`. 리더는 각 지시를 DV-580·DV-581에 넘겨 기다린다(블로커).
# DV-581은 머지 요청(리더 앞 결정 LEADER-590)을 걸었고, 리더는 그것을 집주인(@up UP-14)에게 올렸다.
BAND_BOARD = {
    **BOARD,
    "modules": [
        {"address": "/Leader", "summary": "창구", "paused": False, "doing": [], "closed": [],
         "todo": [], "blocked": [_row("LEADER-581", "/Leader", "todo", ["DV-580"]),
                                 _row("LEADER-582", "/Leader", "todo", ["DV-581"], "/:LEADER-581"),
                                 _row("LEADER-590", "/Leader", "todo", ["UP-14"], "/:LEADER-581")]},
        {"address": "/DV", "summary": "구축", "paused": False, "todo": [], "closed": [],
         "doing": [_row("DV-580", "/DV", trace="/:LEADER-581", progress="아이콘 4종 그리는 중")],
         "blocked": [_row("DV-581", "/DV", "todo", ["LEADER-590"], "/:LEADER-581", progress="머지 요청 대기: PR #370")]},
    ],
    "inbox": [*BOARD["inbox"], {**BOARD["inbox"][2], "id": "UP-14", "title": "머지 요청: PR #370", "trace": "/:LEADER-581"}],
}


def test_linked_root_follows_blockers_before_trace():
    """사람 앞 티켓이 어느 그리핀 지시 것인가(LEADER-582): 블로커를 거꾸로 올라가 만난 지시가 먼저, 아니면 trace 뿌리 —
    trace만 보면 UP-14(trace `/:LEADER-581`)는 LEADER-581 것이 되지만, 실제로 기다리는 것은 DV-581 → LEADER-582다."""
    both = {"LEADER-581": {}, "LEADER-582": {}}
    assert tf.linked_root(BAND_BOARD, "UP-14", "/:LEADER-581", both) == "LEADER-582"
    assert tf.linked_root(BAND_BOARD, "UP-14", "/:LEADER-581", {"LEADER-581": {}}) == "LEADER-581"  # 블로커 길에 없으면 trace
    # LEADER-582만 이어져 있고 블로커 길이 끊긴 결정: 연결된 지시의 trace 뿌리(LEADER-581)가 같으면 그 지시
    assert tf.linked_root(BAND_BOARD, "UP-99", "/:LEADER-581", {"LEADER-582": {}}) == "LEADER-582"
    assert tf.linked_root(BAND_BOARD, "UP-99", "/:LEADER-7", both) is None
    assert tf.linked_root(None, "UP-99", "/:LEADER-581", both) == "LEADER-581"  # board를 못 읽으면 지금처럼 trace


def test_griffin_question_from_sub_module_goes_to_the_session_that_sent_it(env):
    """하위 모듈의 질문(DV-581 → 리더 → @up UP-14)도 그 지시를 낸 대화(63)로 간다 — 같은 trace의 다른 대화(50)가 아니다."""
    client, bin_dir = env
    app = client.app
    app.state.settings.cc_tf_node = "tftf:/"
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    data = json.loads((bin_dir / "data.json").read_text())
    (bin_dir / "data.json").write_text(json.dumps({**data, "board": BAND_BOARD}, ensure_ascii=False))
    cc = _FakeCc([_link(1, 50, "LEADER-581", "idle", 10.0), _link(2, 63, "LEADER-582", "idle", 5.0)])
    watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, None, cc=cc)
    watcher._collect(root, {"type": "ticket.created", "ticket": "UP-14", "from": "/Leader", "to": "@up", "kind": "decision",
                            "trace": "/:LEADER-581"})
    asyncio.run(watcher._flush())
    assert [(sid, [i["ticket"] for i in items]) for sid, items in cc.notified] == [(63, ["UP-14"])]


def _band_rows(band: dict) -> list[tuple]:
    """진행 띠의 행: (`지시 번호 · 담당`, 상태 표시(점 tone 또는 알약 글), 제목 줄 수, 누르면 열 티켓).
    행은 두 줄(LEADER-797): [상태 · 번호 · 담당] / 제목 두 줄까지. 진행 한 줄은 그리지 않는다.
    행은 접히지 않는다(LEADER-590 — 두 단계 접힘 금지): 행 안에 disclosure·button이 없고 행 자체를 누른다."""
    out = []
    for n in band["children"]:
        if n["type"] != "column":
            continue
        (head, title) = n["children"]
        mark, tid = head["children"]
        assert not [x for x in walk(n) if x.get("type") in ("disclosure", "button")]
        assert tid["max_lines"] == 1 and title["style"] == "body_medium"
        out.append((tid["text"], mark.get("label") or mark["tone"], title["max_lines"], n["click"]["params"]["t"]))
    return out


def test_progress_band_above_composer(env):
    """진행 띠(LEADER-582 → 587 → 590): 입력창 위에 떠 있는 버블(dock, 렌더러 18).
    지시가 둘 이하면 접지 않고 행(상태 점 · 번호 · 제목 한 줄 + 진행 한 줄)을 바로, 셋부터 "tf 진행 중 N · 내 답 N" 한 줄로 접는다.
    펼치면 모든 행이 진행 한 줄까지 보인다(행 안에 또 접힌 메모 없음). 17 이하 앱은 대화 맨 끝.
    띠의 티켓마다 갱신 주제. 끝난 지시는 빠지고, 다 끝나면 띠가 없어진다(맨 위 칩도 없다 — LEADER-796)."""
    from cc_fixtures import TF_LINKS
    client, bin_dir, owner, ui = _griffin(env)
    data = json.loads((bin_dir / "data.json").read_text())
    (bin_dir / "data.json").write_text(json.dumps({**data, "board": BAND_BOARD}, ensure_ascii=False))
    links = [{**TF_LINKS[0], "id": 30, "session_id": 8, "root": "LEADER-581", "title": "세션 목록 아이콘"},
             {**TF_LINKS[0], "id": 31, "session_id": 8, "root": "LEADER-582", "title": "입력창 위 진행 띠"}]
    TF_LINKS.extend(links)
    try:
        page = _v(client, owner, "admin.cc/session", 18, s="8")
        band = page["dock"]
        assert band["type"] == "column"  # 둘이면 접지 않는다
        assert not [n for n in walk(page["body"]) if n.get("type") == "column" and n.get("click", {}).get("params", {}).get("t") == "DV-580"]
        assert not [n for n in walk(band) if n.get("type") == "icon"]  # 전송 아이콘 없음
        assert _band_rows(band) == [
            ("LEADER-582 · 구축", "내 답", 2, "UP-14"),
            ("LEADER-581 · 구축", "live", 2, "DV-580"),
        ]
        assert "tf:tftf:/:DV-580" in page["topics"] and "tf:tftf:/:UP-14" in page["topics"]
        assert not [n for n in walk(page["body"]) if n.get("type") == "button" and n.get("label", "").startswith("tf 진행 중")]
        # 세션 엔진이 재시작되는 사이에도 띠는 마지막 것 그대로(LEADER-636 — 연결 표는 엔진에 있다)
        client.app.state.cc.off = True
        try:
            dock = _v(client, owner, "admin.cc/session", 18, s="8")["dock"]  # 안내 줄 · 구분선 · 띠
            assert _band_rows(dock["children"][-1]) == _band_rows(band) and "다시 연결하는 중" in json.dumps(dock["children"][0], ensure_ascii=False)
        finally:
            client.app.state.cc.off = False
        # 옛 앱(렌더러 17 이하 — 스피너까지만 아는 앱 포함)은 dock을 모른다 → 같은 띠를 대화 맨 끝에
        for old_v in (12, 17):
            old = _v(client, owner, "admin.cc/session", old_v, s="8")
            assert "dock" not in old and _band_rows(old["body"][-1]) == _band_rows(band), old_v

        # 셋이면 요약 한 줄로 접는다 — 내 답 기다림은 접혀도 요약 줄의 노란 알약. 펼치면 모든 행이 진행 한 줄까지.
        TF_LINKS.append({**TF_LINKS[0], "id": 33, "session_id": 8, "root": "LEADER-590", "title": "진행 띠를 버블로"})
        page = _v(client, owner, "admin.cc/session", 18, s="8")
        band = page["dock"]
        assert band["type"] == "disclosure" and not band.get("open") and band["scroll"] is True
        assert band["remember"] == "cc.tf_band"  # 접음·펼침을 기기에 기억(렌더러 19)
        assert band["title"] == "tf 진행 중 3 · 내 답 2"
        assert [x.get("text") or x.get("label") for x in band["head"]["children"]] == ["tf 진행 중 3", "내 답 2"]
        assert band["head"]["children"][1]["tone"] == "human"
        assert [r[0].split(" · ")[0] for r in _band_rows(band)] == ["LEADER-590", "LEADER-582", "LEADER-581"]  # 내 답 기다림이 위
        assert band["children"][-1]["label"] == "이 대화의 tf 지시 모두 보기"
        del TF_LINKS[-1:]

        # DV-580이 끝나 리더가 이어 받음(처리 중) · LEADER-582는 끝남 → 띠에서 빠짐. tf 사건이 오면 기억한 board를 다시 읽는다.
        board = {**BAND_BOARD, "inbox": BOARD["inbox"], "modules": [
            {**BAND_BOARD["modules"][0], "blocked": [], "doing": [_row("LEADER-581", "/Leader", progress="결과 정리 중")]},
            {**BAND_BOARD["modules"][1], "doing": [], "blocked": []}]}
        (bin_dir / "data.json").write_text(json.dumps({**data, "board": board}, ensure_ascii=False))
        tf.CHANGED_AT["tftf:/"] = time.time() + 1
        page = _v(client, owner, "admin.cc/session", 18, s="8")
        assert _band_rows(page["dock"]) == [("LEADER-581 · 리더", "live", 2, "LEADER-581")]  # 넘기지 않았으면 담당 = 리더

        # 다 끝나면 띠가 없고 위쪽 tf 칩도 없다(LEADER-796)
        (bin_dir / "data.json").write_text(json.dumps({**data, "board": BOARD}, ensure_ascii=False))
        tf.CHANGED_AT["tftf:/"] = time.time() + 2
        page = _v(client, owner, "admin.cc/session", 18, s="8")
        assert "dock" not in page
        assert not [n for n in walk(page["body"]) if n.get("type") == "button" and n.get("label", "").startswith("tf ")]
    finally:
        del TF_LINKS[-2:]
        tf.CHANGED_AT.pop("tftf:/", None)


def test_progress_band_shows_own_ticket_and_what_it_waits_on(env):
    """LEADER-587 지적("LEADER-585 행에 DV-577이 보인다"): 지시가 직접 맡긴 DV-585가 다른 지시(trace LEADER-578)의 DV-577을
    기다릴 때, 행의 단계는 DV-585 기준(하위 일 기다림)이고 메모는 DV-585 진행 + "기다리는 일: DV-577 …"으로 나눠 보인다.
    예전에는 블로커 끝(DV-577)의 진행만 보여 DV-577이 이 지시의 일처럼 읽혔다. 누르면 직접 맡은 DV-585가 열린다."""
    from cc_fixtures import TF_LINKS
    client, bin_dir, owner, ui = _griffin(env)
    data = json.loads((bin_dir / "data.json").read_text())
    board = {**BOARD, "modules": [
        {"address": "/Leader", "summary": "창구", "paused": False, "doing": [], "todo": [], "closed": [],
         "blocked": [_row("LEADER-585", "/Leader", "todo", ["DV-585"], "/:LEADER-581")]},
        {"address": "/DV", "summary": "구축", "paused": False, "todo": [], "closed": [],
         "doing": [{**_row("DV-577", "/DV", trace="/:LEADER-578", progress="PR #364 rebase 뒤 시험"), "title": "대화 검색"}],
         "blocked": [_row("DV-585", "/DV", "todo", ["DV-577"], "/:LEADER-581", progress="PR #364 머지 대기 후 시작")]},
    ]}
    (bin_dir / "data.json").write_text(json.dumps({**data, "board": board}, ensure_ascii=False))
    TF_LINKS.append({**TF_LINKS[0], "id": 32, "session_id": 8, "root": "LEADER-585", "title": "공통 목록·여백"})
    tf.CHANGED_AT["tftf:/"] = time.time() + 1  # 앞 시험이 기억해 둔 board를 쓰지 않게
    try:
        page = _v(client, owner, "admin.cc/session", 18, s="8")
        # 담당은 직접 맡은 DV-585의 모듈 — 블로커 끝 DV-577이 아니다(LEADER-587). 진행 한 줄은 옛 앱용 line에만(LEADER-797)
        assert _band_rows(page["dock"]) == [("LEADER-585 · 구축", "done", 2, "DV-585")]
        native = client.get("/api/cc/sessions/8", headers=owner).json()["band"]["rows"]
        assert [(r["id"], r["who"], r["line"]) for r in native] == [("LEADER-585", "구축", "구축 · DV-585 — PR #364 머지 대기 후 시작")]
        # 직접 맡은 티켓에 진행 글이 없으면 그 한 줄에 무엇을 기다리는지(남의 일을 내 진행으로 읽지 않게)
        mods = [board["modules"][0], {**board["modules"][1], "blocked": [_row("DV-585", "/DV", "todo", ["DV-577"], "/:LEADER-581")]}]
        (bin_dir / "data.json").write_text(json.dumps({**data, "board": {**board, "modules": mods}}, ensure_ascii=False))
        tf.CHANGED_AT["tftf:/"] = time.time() + 2
        page = _v(client, owner, "admin.cc/session", 18, s="8")
        assert _band_rows(page["dock"]) == [("LEADER-585 · 구축", "done", 2, "DV-585")]
    finally:
        del TF_LINKS[-1:]
        tf.CHANGED_AT.pop("tftf:/", None)


def test_continue_ticket_in_a_new_griffin_chat(env):
    """[그리핀에서 이어 얘기하기](4.6): tf 폴더를 레포로(없으면 등록) 새 대화 화면을 열고, 입력창에 티켓 링크만 채운다 —
    누르는 것만으로는 Claude 턴을 돌리지 않는다(LEADER-618, 집주인 지시). 집주인이 보내면 그때 세션이 열리며 trace 뿌리를 잇는다
    (tf_root → origin='continue'). 집주인 · 렌더러 12 · 그리핀 노드에서만 버튼이 보인다."""
    client, bin_dir, owner, ui = _griffin(env)

    def talk(version=12, node="tftf:/"):
        page = _v(client, owner, "tf/ticket", version, node=node, t="UP-10")
        return [n for n in walk(page["body"]) if n.get("type") == "button" and n.get("label") == "그리핀에서 이어 얘기하기"]
    assert len(talk()) == 1 and talk(11) == []
    client.app.state.settings.cc_tf_node = "moonlet:/"  # 기본 tf가 아닌 인스턴스(tftf)의 루트 티켓에도 보인다(LEADER-688)
    assert len(talk()) == 1 and talk(node="tftf:/DV") == []
    client.app.state.settings.cc_tf_node = "tftf:/"
    r = _act(client, owner, "tf/ticket", "griffin_continue", params={"node": "tftf:/", "t": "UP-10"})
    assert r.status_code == 200, r.text
    calls_ = client.app.state.cc.calls
    added = next(c for c in calls_ if c[0] == "add_repo")
    assert added[1] == load_nodes(client.app.state.settings)[0].path and added[2] == "tftf tf"
    assert not any(c[0] == "create_session" for c in calls_)  # 묻지 않은 요약 턴이 없다
    [eff] = r.json()["effects"]
    link = "moonlet://tf/tftf.UP-10"  # 경로형 주소(LEADER-661)
    assert eff["type"] == "open_menu" and eff["route"] == "admin.cc/new"
    params = eff["params"]
    assert params["p"] == link and params["tf"] == "UP-10" and params["title"].startswith("UP-10 이어 얘기하기: ")
    rid = int(params["r"])
    # 새 대화 화면: 입력창에 링크와 빈칸 하나만 채워져 있다(렌더러 8+ 앱이 composer.value를 처음 글로 쓴다), 옛 앱은 글 칸에.
    # 빈칸은 링크 칩 뒤에 바로 친 글자가 URL에 붙지 않게(LEADER-664)
    page = _v(client, owner, "admin.cc/new", 12, **params)
    assert page["composer"]["value"] == link + " " and page["composer"]["send"]["args"] == {"r": rid, "tf": "UP-10", "title": params["title"]}
    old = _v(client, owner, "admin.cc/new", 7, **params)
    assert [n["value"] for n in walk(old["body"]) if n.get("type") == "text_field"] == [link + " "]
    # 링크만 두고 보내도 끝 빈칸은 빠진다
    _act(client, owner, "admin.cc/new", "start", params=params, args=page["composer"]["send"]["args"], form={"text": link + " "})
    assert next(c for c in client.app.state.cc.calls if c[0] == "create_session")[2] == link
    client.app.state.cc.calls.clear()
    # 그냥 새 세션(tf 없이)은 그대로 — 빈 입력창, 보내도 tf를 잇지 않는다
    plain = _v(client, owner, "admin.cc/new", 12, r=params["r"])
    assert "value" not in plain["composer"] and plain["composer"]["send"]["args"] == {"r": rid}
    # 집주인이 보내면 그때 첫 턴: 쓴 글 그대로 + trace 뿌리 · 제목
    r = _act(client, owner, "admin.cc/new", "start", params=params, args=page["composer"]["send"]["args"], form={"text": link + " 이거 왜 멈췄어?"})
    assert r.status_code == 200, r.text
    made = next(c for c in client.app.state.cc.calls if c[0] == "create_session")
    assert made[1] == rid and made[2] == link + " 이거 왜 멈췄어?"
    assert made[4] == {"tf_root": "UP-10", "title": params["title"]}
    # 그리핀 기본 tf가 아니어도 루트 층이면 된다(LEADER-688). 하위 층에서는 막는다(사람 창구가 루트에 있다)
    client.app.state.settings.cc_tf_node = "moonlet:/"
    assert _act(client, owner, "tf/ticket", "griffin_continue", params={"node": "tftf:/", "t": "UP-10"}).status_code == 200
    assert _act(client, owner, "tf/ticket", "griffin_continue", params={"node": "tftf:/DV", "t": "UP-10"}).status_code == 400


def test_trace_root_and_pick_sessions():
    assert tf.trace_root("/:LEADER-479") == "LEADER-479"
    assert tf.trace_root("/DV:DV-3") == "DV-3"
    assert tf.trace_root(None) is None and tf.trace_root("/:x") is None
    picked = tf.pick_sessions([_link(1, 5, "A-1", "closed", 30.0), _link(2, 7, "A-1", "idle", 10.0), _link(3, 9, "B-1", "closed")])
    assert picked["A-1"]["session_id"] == 7  # 열린 세션이 끝난 세션보다 먼저
    assert picked["B-1"]["session_id"] == 9  # 끝난 세션뿐이면 그곳(엔진이 '알림만'으로 둔다)


def test_badges_count_human_turns(env):
    client, _ = env
    owner = login(client, OWNER)
    # 막대 뱃지 = '전체' 화면 TF 줄 알약(볼 수 있는 루트 tf마다 보고가 아닌 inbox를 더한 수)
    roots = len([n for n in load_nodes(client.app.state.settings) if n.is_root and n.alive])
    asks = roots * sum(1 for t in BOARD["inbox"] if not tf.is_report(t))
    assert asks and client.get("/api/ui/badges", headers=owner).json()["badges"]["tf"] == asks


def test_copy_ticket_id_by_tapping_title(env):
    # 지시에 티켓 번호를 직접 치지 않게 번호 복사(moonlet #145). 줄마다 붙던 복사 버튼은 빼고 티켓 화면 제목을 누르면 복사(moonlet #156).
    # copy를 모르는 옛 앱(렌더러 4 이하)에는 click을 넣지 않는다.
    client, bin_dir = env
    owner = login(client, OWNER)
    pages = [("tf/node", {"node": "tftf:/"}), ("tf/module", {"node": "tftf:/", "addr": "/DV"}), ("tf/ticket", {"node": "tftf:/", "t": "UP-10"})]

    def get(route, params, ui):
        r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=owner | {"X-Moonlet-UI": ui})
        assert r.status_code == 200, r.text
        data = r.json()
        assert_known_types(data)
        return data

    def copies(data):
        return [n for n in walk(data["body"] + data["actions"]) if n.get("type") == "copy"]

    for route, params in pages:
        assert copies(get(route, params, "4")) == [], route
        data = get(route, params, "5")
        assert not [n for n in walk(data["body"] + data["actions"]) if n.get("icon") == "content_copy"], route

    # 목록 줄(받은 일·내 지시·모듈 티켓)은 짧게 누르면 어디든(번호 포함) 그 티켓을 열고, 길게 누르면 번호 복사(moonlet #166).
    # long_click을 모르는 옛 앱(렌더러 6 이하)에는 long_click을 넣지 않는다 — 짧게 누르기만 #159 이전으로.
    def id_copies(data):
        found = []
        for r in walk(data["body"]):
            click = r.get("click") or {}
            if click.get("type") == "navigate" and click.get("route") == "tf/ticket" and r.get("type") == "row":
                assert not [n for n in walk(r["children"]) if n.get("click")], r  # 줄 안에 따로 누르는 글자가 없다
                if "long_click" in r:
                    tid = click["params"]["t"]
                    assert r["long_click"] == {"type": "copy", "text": tid, "message": f"{tid} 복사했어요"}
                    found.append(tid)
        return found

    for ui in ("5", "6"):
        assert id_copies(get(*pages[0], ui)) == [] and id_copies(get(*pages[1], ui)) == [], ui
    assert "UP-10" in id_copies(get(*pages[0], "7"))  # 받은 일 줄
    module_ids = id_copies(get(*pages[1], "7"))  # 모듈 티켓 줄
    assert module_ids and all(i.startswith("DV-") for i in module_ids), module_ids
    data = json.loads((bin_dir / "data.json").read_text())
    data["board"] = _mine_board(
        [_mod("/Leader", "리더", todo=[_tk("LEADER-251", "/Leader", "todo", title="흐름")])], [], data["board"]["inbox"])
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    assert "LEADER-251" in id_copies(get(*pages[0], "7"))  # 흐름 줄
    assert copies(get(*pages[0], "4")) == []
    (bin_dir / "data.json").write_text(json.dumps({"board": BOARD, "show": SHOW}, ensure_ascii=False))
    detail = get(*pages[2], "5")
    assert detail["actions"] == []  # 위 막대는 비었다
    (node,) = [n for n in walk(detail["body"]) if n.get("click", {}).get("type") == "copy"]
    assert node["type"] == "text" and node["style"] == "title_large"
    assert node["click"] == {"type": "copy", "text": "UP-10", "message": "UP-10 복사했어요"}

    # 제목이 없는 옛 티켓은 그 아래 '보낸 이 → 받는 이' 줄을 누르면 복사
    (bin_dir / "data.json").write_text(json.dumps({"board": BOARD, "show": {**SHOW, "kind": "", "body": {}}}, ensure_ascii=False))
    (node,) = [n for n in walk(get(*pages[2], "5")["body"]) if n.get("click", {}).get("type") == "copy"]
    assert "→" in node["text"] and node["click"]["text"] == "UP-10"


def test_copy_ticket_id_by_tapping_top_bar_title(env):
    # 상단 바 제목(번호)을 눌러도 번호 복사(moonlet #163). title_click을 모르는 옛 앱(렌더러 5 이하)에는 보내지 않는다.
    client, _ = env
    owner = login(client, OWNER)

    def get(ui):
        r = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}},
                        headers=owner | {"X-Moonlet-UI": ui})
        assert r.status_code == 200, r.text
        return r.json()

    for ui in ("4", "5"):
        assert "title_click" not in get(ui), ui
    data = get("6")
    assert data["title"] == "UP-10"
    assert data["title_click"] == {"type": "copy", "text": "UP-10", "message": "UP-10 복사했어요"}
    assert data["actions"] == []  # 상단 바에 복사 아이콘을 다시 두지 않는다(#156)
    # 본문 제목 누르기(#156)도 그대로
    assert [n for n in walk(data["body"]) if n.get("click", {}).get("type") == "copy"]


# ---- 인스턴스 멈춤·다시 켜기(집주인 지시 LEADER-918, 화면 명세 UX-243, taskforce-engine#448) ----


@pytest.fixture
def clean_instance_state():
    for d in (tf.RESUMING, tf.RESUME_FAILED, tf.ROLLED_BACK):
        d.clear()
    yield
    for d in (tf.RESUMING, tf.RESUME_FAILED, tf.ROLLED_BACK):
        d.clear()


def set_state(bin_dir, node_id, state):
    """가짜 노드 목록에서 그 노드의 state만 바꾼다(엔진이 멈추기·다시 켜기 때 하는 일)."""
    nodes = bin_dir.parent / "nodes.toml"
    blocks = nodes.read_text().split("\n\n")
    out = []
    for b in blocks:
        if f'id = "{node_id}"\n' in b:
            b = "\n".join(f'state = "{state}"' if ln.startswith("state = ") else ln for ln in b.split("\n"))
        out.append(b)
    nodes.write_text("\n\n".join(out))


def set_paused_at(bin_dir, hours_ago):
    """`ticket summary`가 낼 paused(엔진은 ISO 시각을 "+0900" 꼴로 준다)."""
    data = json.loads((bin_dir / "data.json").read_text())
    at = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - hours_ago * 3600))
    data["summary"] = {"paused": {"by": "@outer", "reason": "[moonlet · x] ", "at": at}}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


NEW_APP = {"X-Moonlet-UI": "31"}  # ⋮ 바텀시트·떠 있는 버튼을 그리는 앱


def new_screen(client, headers, route, **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | NEW_APP)
    assert r.status_code == 200, r.text
    return r.json()


def home_card(client, headers, node="tftf:/"):
    data = new_screen(client, headers, "tf")
    (card,) = [n for n in walk(data["body"]) if n.get("type") == "card" and n["click"]["params"].get("node") == node]
    return card


def menu_items(client, headers, node):
    acts = new_screen(client, headers, "tf/node", node=node)["actions"]
    return {n["headline"]: n for n in walk(acts) if n.get("type") == "list_item"}


def test_pause_from_node_menu_with_confirm(env, clean_instance_state):
    client, bin_dir = env
    owner = login(client, OWNER)
    items = menu_items(client, owner, "tftf:/")
    pause = items["이 tf 멈추기"]["action"]
    assert pause["type"] == "call" and pause["name"] == "pause"
    assert pause["confirm"] == "멈춘 동안 새 일·정기점검·자동 업데이트를 하지 않아요. 다시 켜면 밀린 tf 업데이트부터 해요"
    assert "이 tf 멈추기" not in menu_items(client, owner, "tftf:/DV")  # 하위 tf는 보기 전용

    r = action(client, owner, "tf/node", "pause", params={"node": "tftf:/"})
    assert r.status_code == 200, r.text
    args = calls(bin_dir)[-1]["args"]
    assert args[:2] == ["instance", "pause"] and args[-2:] == ["--", str(bin_dir.parent / "tftf")]
    assert any(a.startswith("--reason=[moonlet · ") for a in args)
    assert any(e.get("message") == "멈췄어요" for e in r.json()["effects"])
    # 하위 tf에는 엔진 명령을 부르지 않는다
    assert action(client, owner, "tf/node", "pause", params={"node": "tftf:/DV"}).status_code == 400


def test_moonlet_node_pause_warns_leader_and_dv_rest_too(env, clean_instance_state):
    # moonlet 노드 자신: 엔진은 멈춘 동안에도 떠 있고(taskforce-engine#448) 다시 켜기는 서버가 CLI를 직접 부르니 버튼을 두고 문구만 바꾼다
    client, _ = env
    owner = login(client, OWNER)
    client.app.state.settings.cc_tf_node = "tftf:/"
    confirm = menu_items(client, owner, "tftf:/")["이 tf 멈추기"]["action"]["confirm"]
    assert "Moonlet을 고치는 Leader·DV도 함께 쉬어요" in confirm and "[다시 켜기]" in confirm


def test_paused_node_shows_resume_instead_of_send(env, clean_instance_state):
    client, bin_dir = env
    owner = login(client, OWNER)
    set_state(bin_dir, "tftf:/", "paused")
    set_state(bin_dir, "tftf:/DV", "paused")
    set_paused_at(bin_dir, 3)

    card = home_card(client, owner)
    t = [n["text"] for n in walk(card["children"]) if n.get("type") == "text"]
    assert "멈춤" in t and "3시간 전부터 쉬는 중 · 점검·업데이트도 쉬어요" in t
    buttons = [n for n in walk(card["children"]) if n.get("type") == "button"]
    assert [b["label"] for b in buttons] == ["다시 켜기"]
    act = buttons[0]["action"]
    assert act["type"] == "call" and act["name"] == "resume" and act["args"] == {"node": "tftf:/"} and not act.get("confirm")
    assert [s for s in walk(card["children"]) if s.get("type") == "status"][0]["tone"] == "idle"

    data = new_screen(client, owner, "tf/node", node="tftf:/")
    assert "멈춤 · 3시간 전부터 쉬는 중 · 점검·업데이트도 쉬어요" in texts(data)
    assert data["fab"]["label"] == "다시 켜기" and data["fab"]["action"]["name"] == "resume"
    assert "이 tf 멈추기" not in menu_items(client, owner, "tftf:/")
    assert "멈춤 · 보기 전용" in texts(data)  # 하위 tf 줄은 표시만
    assert "멈춤 · 3시간 전부터 쉬는 중 · 점검·업데이트도 쉬어요 · 보기 전용" in texts(new_screen(client, owner, "tf/node", node="tftf:/DV"))

    # 접근을 받은 가족은 표시만(버튼 없음)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    kcard = home_card(client, kid)
    assert not [n for n in walk(kcard["children"]) if n.get("type") == "button"]
    assert "멈춤" in [n["text"] for n in walk(kcard["children"]) if n.get("type") == "text"]
    assert new_screen(client, kid, "tf/node", node="tftf:/").get("fab") is None
    assert action(client, kid, "tf", "resume", args={"node": "tftf:/"}).status_code == 400


def test_resume_shows_updating_then_normal(env, clean_instance_state):
    client, bin_dir = env
    owner = login(client, OWNER)
    set_state(bin_dir, "tftf:/", "paused")
    r = action(client, owner, "tf", "resume", args={"node": "tftf:/"})
    assert r.status_code == 200, r.text
    assert calls(bin_dir)[-1]["args"][:2] == ["instance", "resume"]
    assert any("tf 업데이트부터" in (e.get("message") or "") for e in r.json()["effects"])

    set_state(bin_dir, "tftf:/", "running")  # 엔진이 바로 running으로 고친다 — 업데이트는 그 뒤 하트비트에서
    card = home_card(client, owner)
    t = [n["text"] for n in walk(card["children"]) if n.get("type") == "text"]
    assert "켜는 중" in t and "tf 업데이트부터 하고 있어요" in t
    assert not [n for n in walk(card["children"]) if n.get("type") == "button"]  # 버튼을 없앤다
    assert "켜는 중 · tf 업데이트부터 하고 있어요" in texts(new_screen(client, owner, "tf/node", node="tftf:/"))

    # watch 사건: 업데이트가 실패해 되돌렸으면 실행 중 카드에 한 줄, 업데이트를 끝내면 평소 카드
    node = next(n for n in load_nodes(client.app.state.settings) if n.id == "tftf:/")
    assert tf.instance_event(node.id, {"type": "engine.upgrade_failed", "rolled_back": True})
    assert tf.instance_event(node.id, {"type": "instance.resume_upgraded", "restart": False})
    assert not node.resuming
    card = home_card(client, owner)
    t = [n["text"] for n in walk(card["children"]) if n.get("type") == "text"]
    assert "실행 중" in t and "다시 켤 때 tf 업데이트가 안 돼 이전 버전으로 되돌렸어요" in t
    assert "새 지시 보내기" in [n["label"] for n in walk(card["children"]) if n.get("type") == "button"]
    # 다시 멈추면 되돌림 줄은 지운다
    assert tf.instance_event(node.id, {"type": "instance.paused"}) and not tf.rolled_back(node.id)


def test_resume_failure_shows_reason_and_retry(env, clean_instance_state):
    client, bin_dir = env
    owner = login(client, OWNER)
    set_state(bin_dir, "tftf:/", "paused")
    (bin_dir / "fail").write_text("인스턴스 다시 켜기는 사람만 해요")
    r = action(client, owner, "tf/node", "resume", params={"node": "tftf:/"})
    assert r.status_code == 200, r.text
    assert any(e.get("message") == "다시 켜지 못했어요" for e in r.json()["effects"])
    (bin_dir / "fail").unlink()
    card = home_card(client, owner)
    red = [n for n in walk(card["children"]) if n.get("type") == "text" and n.get("color") == "error"]
    assert [n["text"] for n in red] == ["다시 켜지 못했어요: 인스턴스 다시 켜기는 사람만 해요"]
    assert [n["label"] for n in walk(card["children"]) if n.get("type") == "button"] == ["다시 켜기"]
    data = new_screen(client, owner, "tf/node", node="tftf:/")
    assert "다시 켜지 못했어요: 인스턴스 다시 켜기는 사람만 해요" in texts(data) and data["fab"]["label"] == "다시 켜기"
    # 다시 시도해 되면 실패 줄을 지운다
    assert action(client, owner, "tf/node", "resume", params={"node": "tftf:/"}).status_code == 200
    assert "tftf:/" not in tf.RESUME_FAILED


def test_paused_node_is_up_but_not_alive(env, clean_instance_state):
    # 엔진은 멈춘 동안에도 떠 있다: watch는 계속 붙이고(다시 켜기 사건을 받게), 홈 배지·Claude 사용량은 세지 않는다(UX-243 '그대로')
    client, bin_dir = env
    set_state(bin_dir, "tftf:/", "paused")
    node = next(n for n in load_nodes(client.app.state.settings) if n.id == "tftf:/")
    assert node.up and node.paused and not node.alive and not node.resuming
    w = TfWatcher(client.app.state.settings, None, None)

    async def go():
        w._sync([node])
        assert "tftf:/" in w.tasks
        await w.close()
    asyncio.run(go())
    # 열린 흐름의 멈춤 까닭은 '엔진이 꺼져 있어요'가 아니라 'tf가 멈춰 있어요'
    from moonlet_server.ui.screens import tf as tfs
    x = {"id": "DV-1", "to": "/DV", "status": "todo"}
    assert tfs._stall(BOARD, {}, [(x, None)], x, None, node) == "tf가 멈춰 있어요"


def test_iso_ts_reads_engine_time():
    from datetime import datetime, timezone
    assert tf.iso_ts("2026-11-18T19:45:00+0900") == datetime(2026, 11, 18, 10, 45, tzinfo=timezone.utc).timestamp()
    assert tf.iso_ts(None) is None and tf.iso_ts("x") is None
