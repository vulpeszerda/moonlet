"""Claude Code 세션 화면(admin.cc, 설계 AR-30 P0-b): 집주인 전용 · 엔진이 꺼져도 안 깨짐 · 진짜 엔진(가짜 claude)과 끝에서 끝까지."""

import base64
import json
import subprocess
import sys
import time
from urllib.parse import parse_qsl

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from moonlet_server.cc import TOPIC, CcWatcher, check_link, file_link, notice_payload, session_topic
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.models import User
from moonlet_server.notices import NoticeBoard
from moonlet_server.ui.screens.cc import RECONNECTING

from cc_fixtures import FakeEngine
from test_api import OWNER, FakeGoogle, client, login  # noqa: F401  (client fixture 재사용)
from test_ccengine import TOKEN, EngineRunner, cfg, git_repo  # noqa: F401  (cfg fixture 재사용)
from test_ui import walk
from test_ui_snapshot import UI  # 지금 앱 렌더러 버전


def action(client, headers, route, name, params=None, args=None, form=None):
    body = {"route": route, "params": params or {}, "action": name, "args": args or {}, "form": form or {}}
    return client.post("/api/ui/action", json=body, headers=headers | UI)

FAMILY = "kid@example.com"


def _screen(client, headers, route, params=None, v=None):
    ui = {"X-Moonlet-UI": v} if v else UI
    return client.post("/api/ui/screen", json={"route": route, "params": params or {}}, headers=headers | ui)


def _screen11(client, headers, route, params=None):
    """렌더러 11 앱(DV-432 전 배포본)이 받는 화면 — 바텀시트·카드 입력창 없이 예전 모양 그대로."""
    return _screen(client, headers, route, params, "11")


def _texts(page) -> list[str]:
    return [n["text"] for n in walk(page) if n.get("type") in ("text", "empty_state") and n.get("text")]


def test_owner_only(client):
    owner = login(client, OWNER)
    menus = {m["key"]: m for m in client.get("/api/me", headers=owner).json()["menus"]}
    assert menus["admin.cc"]["title"] == "그리핀" and menus["admin.cc"]["icon"] == "terminal"
    assert menus["admin.cc"]["pin"] == 1  # 폰 하단 막대 [홈·그리핀·TF·미디어·전체] — UP-101에 그리핀을 더함(LEADER-455), 순서 LEADER-463
    # 역할 권한이 아니라 Roles에서도, captain으로 올려도 못 준다
    assert "admin.cc" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    assert client.patch("/api/admin/roles/crew", json={"permissions": ["home", "admin.cc"]}, headers=owner).status_code == 400
    for email, role in ((FAMILY, "crew"), ("mate@example.com", "captain")):
        client.post("/api/admin/members", json={"email": email, "role_key": role}, headers=owner)
        other = login(client, email)
        assert "admin.cc" not in {m["key"] for m in client.get("/api/me", headers=other).json()["menus"]}
        for route in ("admin.cc", "admin.cc/session", "admin.cc/repos"):
            assert _screen(client, other, route, {"s": "1"}).status_code == 403
        assert action(client, other, "admin.cc/session", "send", params={"s": "1"}, form={"msg": "x"}).status_code == 403
        all_page = _screen(client, other, "home/all").json()
        assert "admin.cc" not in str(all_page)


def test_engine_off_screens_do_not_break(client):
    # conftest가 없는 토큰 파일·닫힌 포트를 가리킨다 = 엔진을 설치하기 전 운영 상태
    owner = login(client, OWNER)
    for route, params in (("admin.cc", {}), ("admin.cc/repos", {}), ("admin.cc/new", {}), ("admin.cc/session", {"s": "1"})):
        r = _screen(client, owner, route, params)
        assert r.status_code == 200, (route, r.text)
        assert "세션 엔진이 꺼져 있어요" in _texts(r.json())
    r = action(client, owner, "admin.cc/session", "send", params={"s": "1"}, form={"msg": "안녕"})
    assert r.status_code == 400 and r.json()["detail"] == "세션 엔진이 꺼져 있어요"
    # 토큰 파일은 있는데 엔진이 안 떠 있을 때(launchd가 다시 띄우는 사이)도 같다
    token = client.app.state.cc.token_file
    with open(token, "w") as f:
        f.write("x" * 32)
    assert "세션 엔진이 꺼져 있어요" in _texts(_screen(client, owner, "admin.cc").json())


def test_engine_restart_keeps_conversation(client):
    # LEADER-636: 앱 서버는 살아 있고 세션 엔진만 재시작되는 사이에 화면을 다시 받아도 대화가 '꺼져 있어요'로 바뀌지 않는다
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    keys = lambda page: [n.get("key") for n in page["body"]]  # noqa: E731
    for v in ("21", "12", "11"):
        before = _screen(client, owner, "admin.cc/session", {"s": "3"}, v).json()  # 도는 턴이 있는 세션
        fake.off = True
        during = _screen(client, owner, "admin.cc/session", {"s": "3"}, v).json()
        fake.off = False
        after = _screen(client, owner, "admin.cc/session", {"s": "3"}, v).json()
        texts = _texts(during)
        assert "세션 엔진이 꺼져 있어요" not in texts and RECONNECTING in texts, v
        assert during["title"] == before["title"] and during["refresh"] == 3
        # 지난 대화·지금 턴 글은 같은 줄·같은 key(앱이 스크롤 자리를 지킨다), 입력창도 같은 칸(쓰던 글이 남는다)
        assert [k for k in keys(during) if k] == [k for k in keys(before) if k and not k.startswith("ask:")]
        assert during["composer"]["id"] == before["composer"]["id"] == "msg"
        # 지금 턴은 '실행 중'(움직이는 점·[중지]) 대신 멈춘 '연결 복구 중' — 턴이 끊겼는지는 엔진에 닿아야 안다
        marks = [n for n in walk(during) if n.get("type") == "status"]
        assert not [n for n in marks if n.get("style") == "working" or n.get("label") == "실행 중"]
        assert [n for n in marks if "연결 복구 중" in n["label"]] and not during["composer"].get("stop")
        if v == "21":  # 안내는 입력창 위 버블 — 대화를 밀지 않는다
            assert RECONNECTING in _texts({"body": [during["dock"]]}) and RECONNECTING not in _texts({"body": during["body"]})
        # 다시 닿으면 엔진 값 그대로 — 연결 줄이 사라지고 대화가 겹치지 않는다
        assert after == before and RECONNECTING not in _texts(after)
    assert _screen(client, owner, "admin.cc/session", {"s": "3"}, "12").json()["subtitle"].startswith("실행 중")
    fake.off = True
    assert _screen(client, owner, "admin.cc/session", {"s": "3"}, "12").json()["subtitle"].startswith("다시 연결 중")
    # 한 번도 그리지 않은 대화는 기억이 없으니 '꺼져 있어요' — 그래도 앱이 스스로 다시 받아 엔진이 뜨면 이어진다
    off = _screen(client, owner, "admin.cc/session", {"s": "2"}, "12").json()
    assert "세션 엔진이 꺼져 있어요" in _texts(off) and off["refresh"] == 3


def test_screens_with_engine_data(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    # DV-432: 1단계 레포 목록 → 2단계 레포의 세션 목록
    page = _screen(client, owner, "admin.cc").json()
    # 집주인 지시 LEADER-651·652: 본문은 받은편지함(질문 대기 2 + 안 읽은 새 답 1, LEADER-653)과 레포 목록뿐 — '레포' 머리·OpenRouter·예약 작업·사용량 줄이 없다
    assert [n.get("title") for n in page["body"] if n["type"] == "section"] == ["답을 기다려요 · 3"]
    assert not any(n.get("headline") in ("OpenRouter 채팅", "예약 작업") for n in walk({"body": page["body"]}))
    repos = [n for n in walk(page) if n.get("type") == "list_item" and "r" in (n.get("action") or {}).get("params", {})]
    assert [r["headline"] for r in repos] == ["moonlet", "image-gen"] and page["topics"] == [TOPIC] and "fab" not in page
    assert repos[0]["action"] == {"type": "navigate", "route": "admin.cc/repo", "params": {"r": "1"}}
    assert repos[0]["supporting"].startswith("열린 세션 2개 · 보관 1개 · ")
    marks = [(n["label"], n["tone"]) for n in walk(repos[0]["trailing"]) if n.get("type") == "status"]
    assert marks == [("실행 1", "live"), ("질문 1", "human")]
    assert [(n["label"], n["tone"]) for n in walk(repos[1]["trailing"]) if n.get("type") == "status"] == [("실행 1", "live"), ("질문 1", "human")]
    r1 = _screen(client, owner, "admin.cc/repo", {"r": "1"}).json()
    assert r1["title"] == "moonlet" and r1["subtitle"] == "/Users/stella/workspace/moonlet"
    # DV-570: [+ 새 세션]은 떠 있는 버튼(맨 위 버튼 대신), 왼쪽 아래 거르기
    assert r1["fab"]["label"] == "새 세션" and r1["fab"]["action"] == {"type": "navigate", "route": "admin.cc/new", "params": {"r": "1"}}
    assert r1["search"] == {"placeholder": "세션 필터링", "action": "search"} and not any(n.get("label") == "새 세션" for n in walk({"body": r1["body"]}))
    # LEADER-584·585: 열린 세션은 카드 없는 전폭 목록(list_group) 하나. LEADER-629: 섹션 머리 '열린 세션' 없이 바로 목록
    assert [(n["type"], n.get("variant"), n.get("padding")) for n in r1["body"]] == [("card", "list", "none")]
    assert "열린 세션" not in str(r1)
    # LEADER-599: '예약 작업'·'보관함'은 목록 맨 아래 줄이 아니라 상단 바 오른쪽 아이콘 버튼(접근성 설명 = 이름)
    assert [(n["type"], n["description"], n["action"]) for n in r1["actions"]] == [
        ("icon_button", "예약 작업", {"type": "navigate", "route": "admin.cc/schedules", "params": {"r": "1"}}),
        ("icon_button", "보관함", {"type": "navigate", "route": "admin.cc/archive", "params": {"r": "1"}})]
    rows = r1["body"][0]["children"]  # 열린 세션
    # 거르기 글: 제목 · 레포 · 브랜치 · 모델(DV-570)
    assert rows[0]["filter"].startswith("체크리스트 정렬이 이상해, 고쳐 줘 moonlet") and "opus" in rows[0]["filter"]
    assert [n.get("search_key") for n in rows] == ["3", "2"]  # 대화 내용 찾기가 가리키는 이름(DV-577)
    assert [n["headline"] for n in rows] == ["체크리스트 정렬이 이상해, 고쳐 줘", "README 첫 줄 읽어 줘"]
    # LEADER-581: 상태는 왼쪽 아이콘 4종뿐 — 모델·컨텍스트·질문 대기 같은 상태 글은 목록에 없다
    assert rows[0]["supporting"].startswith("worktree · ") and "opus" not in rows[0]["supporting"]
    assert "컨텍스트" not in str(r1) and "모델" not in rows[1]["supporting"]
    # LEADER-629: 렌더러 22는 좁은 표시 칸의 작은 표시 — 새 답 = 10dp 꽉 찬 파랑 점(12 틀의 dot), 끝남 = 표시 없음.
    # LEADER-645: 렌더러 24는 진행 중이 같은 크기의 깜빡이는 초록 점(status_live), 23 이하는 지금의 10dp 스피너
    assert all(n["leading_style"] == "mark" for n in rows)
    run = rows[0]["leading"]
    assert (run["type"], run["name"], run["size"], run["color"], run["pulse"], run["description"]) == (
        "icon", "dot", 12, "status_live", True, "진행 중")
    v23 = _screen(client, owner, "admin.cc/repo", {"r": "1"}, "23").json()["body"][0]["children"]
    assert v23[0]["leading"] == {"type": "progress", "variant": "circular", "size": 10, "color": "accent", "description": "진행 중"}
    dot = rows[1]["leading"]
    assert "pulse" not in dot  # 새 답 점은 가만히 있다
    assert (dot["type"], dot["name"], dot["size"], dot["color"], dot["description"]) == ("icon", "dot", 12, "accent", "끝남 · 안 읽음")
    from moonlet_server.ui.screens.cc import state_mark
    assert state_mark({"status": "idle"}) is None
    err = state_mark({"status": "interrupted"})
    assert (err["name"], err["color"], err["size"]) == ("warning", "error", 12)
    # 21 이하 앱은 표시 칸을 모르니 지금의 원 틀 아이콘(LEADER-586·601): 진행 중은 아이콘 크기 스피너, 16 이하는 정지 아이콘
    v21 = _screen(client, owner, "admin.cc/repo", {"r": "1"}, "21").json()["body"][0]["children"]
    assert not any("leading_style" in n for n in v21)
    assert v21[0]["leading"] == {"type": "progress", "variant": "circular", "size": "m", "color": "accent", "description": "진행 중"}
    assert (v21[1]["leading"]["name"], v21[1]["leading"]["description"]) == ("state_new", "끝남 · 안 읽음")
    old_rows = _screen(client, owner, "admin.cc/repo", {"r": "1"}, "16").json()["body"][0]["children"]
    assert [(n["leading"]["type"], n["leading"].get("name")) for n in old_rows] == [("icon", "pending"), ("icon", "state_new")]
    # LEADER-601: 끝남(idle)은 가장 조용한 가는 링 — 꽉 찬 체크 원을 쓰지 않는다. 모든 상태 아이콘은 스피너와 같은 m 크기
    from moonlet_server.ui.screens.cc import state_icon
    idle = state_icon({"status": "idle"})
    assert (idle["name"], idle["color"], idle["size"]) == ("state_idle", "line_strong", "m")
    assert {state_icon({"status": st, "unread": u})["size"] for st, u in [("running", 0), ("idle", 1), ("idle", 0), ("interrupted", 0)]} == {"m"}
    assert not [n for n in walk(rows[1]["trailing"]) if n.get("type") == "status"]
    # 대화 내용 찾기(DV-577): 그 화면의 세션(레포 1의 열린 세션)만 엔진에 묻고, 결과를 search_hits로 돌려준다
    fake.calls.clear()
    eff = action(client, owner, "admin.cc/repo", "search", params={"r": "1"}, args={"q": "가이드"}).json()["effects"]
    assert eff == [{"type": "search_hits", "q": "가이드", "hits": {"2": "…첫 줄은 ‘# Moonlet — 작업 가이드’예요"}}]
    assert ("search", "가이드", [3, 2]) in fake.calls
    # 보관함 화면은 보관한 세션만
    action(client, owner, "admin.cc/archive", "search", params={"r": "1"}, args={"q": "시험"})
    assert ("search", "시험", [1]) in fake.calls
    fake.calls.clear()
    assert action(client, owner, "admin.cc/repo", "search", params={"r": "1"}, args={"q": "  "}).json()["effects"][0]["hits"] == {}
    assert not any(c[0] == "search" for c in fake.calls)  # 빈 낱말은 엔진을 부르지 않는다
    # DV-484: 밀어 보관 — 답을 만드는 중(세션 3)인 줄은 밀 수 없고(⋮로만), 질문 대기 줄은 확인 없이 보관 + [되돌리기]
    assert "swipe" not in rows[0]
    swipe = rows[1]["swipe"]
    assert swipe["label"] == "보관" and swipe["icon"]["name"] == "archive"
    assert swipe["action"] == {"type": "call", "name": "archive", "args": {"s": int(rows[1]["action"]["params"]["s"])}}
    eff = action(client, owner, "admin.cc/repo", "archive", params={"r": "1"}, args=swipe["action"]["args"]).json()["effects"]
    assert eff[0]["message"] == "보관했어요" and eff[0]["action"]["command"]["name"] == "reopen"
    menu = next(n for n in walk(rows[0]["trailing"]) if n.get("type") == "icon_button")["action"]  # 렌더러 12: [⋮] = 바텀시트
    assert menu["type"] == "sheet" and menu["title"] == "체크리스트 정렬이 이상해, 고쳐 줘"
    acts = [n["action"] for n in walk({"body": menu["body"]}) if n.get("type") == "list_item"]
    assert acts[0] == {"type": "navigate", "route": "admin.cc/rename", "params": {"s": "3"}}  # 제목 바꾸기(LEADER-581)
    assert acts[2] == {"type": "navigate", "route": "admin.cc/close", "params": {"s": "3", "from": "list"}}
    r1_11 = _screen11(client, owner, "admin.cc/repo", {"r": "1"}).json()  # 11 이하: [⋮] = 메뉴 화면
    assert next(n for n in walk(r1_11) if n.get("type") == "icon_button")["action"]["route"] == "admin.cc/menu"
    assert [n["headline"] for n in walk(_screen(client, owner, "admin.cc/archive", {"r": "2"}).json())
            if n.get("type") == "list_item"] == []  # 보관한 세션 1은 moonlet 것

    s3 = _screen11(client, owner, "admin.cc/session", {"s": "3"}).json()
    assert s3["topics"] == [session_topic(3)]
    # issue #234: 중지는 앱 바가 아니라 글자 버튼(지금 턴 상태 줄 끝). DV-437: 보관·링크는 앱 바 [⋮] 하나 → 세션 메뉴
    assert s3["actions"] == [{"type": "icon_button", "path": s3["actions"][0]["path"], "description": "세션 메뉴",
                              "action": {"type": "navigate", "route": "admin.cc/menu", "params": {"s": "3", "from": "session"}}}]
    stop = {"type": "call", "name": "stop", "args": {}}
    # 렌더러 10(DV-404): 상태·레포는 상단 바 부제, 머리 줄은 모델 한 줄 + [바꾸기] (+ 중지)
    assert s3["subtitle"] == "실행 중 · moonlet · worktree moonlet/3"
    head = s3["body"][0]
    assert [n.get("label") for n in head["children"] if n["type"] == "button"] == ["바꾸기"]
    live_row = next(n for n in walk(s3) if n.get("type") == "card" and "도구 Bash · 1분 12초 · 하위 작업 1" in _texts(n))["children"][-1]
    assert live_row["children"][-1]["label"] == "중지" and live_row["children"][-1]["action"] == stop
    assert [n["label"] for n in walk(s3) if n.get("type") == "button" and n["action"].get("name") == "stop"] == ["중지"]
    s5 = _screen11(client, owner, "admin.cc/session", {"s": "5"}).json()  # 대기 중이고 지금 턴 카드가 없으면 머리 줄 끝에
    assert [n["label"] for n in s5["body"][0]["children"] if n["type"] == "button"] == ["바꾸기", "중지"]
    # 렌더러 9 이하는 머리 줄 그대로(상태 표시 + 레포 · 중지, 그 아래 모델 줄)이고 부제를 모른다. [⋮]는 같다
    r9 = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "5"}},
                     headers=owner | {"X-Moonlet-UI": "9"}).json()
    head9 = r9["body"][0]["children"][0]
    assert head9["children"][0]["type"] == "status" and "subtitle" not in r9
    assert [n["label"] for n in head9["children"] if n["type"] == "button"] == ["중지"]
    assert r9["actions"][0]["action"]["route"] == "admin.cc/menu"
    texts = _texts(s3)
    # 렌더러 8: 지난 대화(옛것 위) → 지금 턴(본문·작업 목록·상태 줄) → 맨 아래 고정 입력창(composer, 본문 밖)
    order = [texts.index(t) for t in ("체크리스트 정렬이 이상해, 고쳐 줘", "  ✕ Exit code 1: 시험 2개 실패",
                                     "시험을 다시 돌리는 중이에요. 실패한 둘은 정렬 기준", "▸ 고치기", "도구 Bash · 1분 12초 · 하위 작업 1")]
    assert order == sorted(order)
    # 엔진 안내의 ` 기호는 걷어 내고 같은 글자 모양으로(#235)
    notice = next(n for n in walk(s3) if n.get("type") == "text" and n["text"].startswith("worktree "))
    assert notice["text"] == "worktree ~/srv/moonlet/worktrees/moonlet/3(브랜치 moonlet/3)로 옮겨 이어서 해요"
    assert (notice["style"], notice["color"]) == ("label_small", "text_muted")
    attach = s3["composer"].pop("attach")  # 렌더러 9: 입력창의 파일 붙이기(P3)
    assert (attach["type"], attach["id"], attach["accept"], attach["max"], attach["value"]) == ("image_picker", "files", "any", 4, [])
    assert s3["composer"] == {"id": "msg", "send": {"type": "call", "name": "send", "args": {}}, "placeholder": "메시지를 적어요",
                              "hint": "지금 턴이 끝나면 이어서 보내요"}
    r8 = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "3"}},
                     headers=owner | {"X-Moonlet-UI": "8"}).json()
    assert r8["composer"] == s3["composer"]  # 렌더러 8은 첨부 칸만 빠지고 입력창은 그대로(compat)
    assert s3["stick_bottom"] is True and "fab" not in s3  # composer와 fab은 같은 아래 자리
    assert "start_top" not in s3  # 그리핀 대화는 지금처럼 맨 아래부터(LEADER-596은 tf 티켓 화면만)
    assert not any(n.get("type") == "text_field" for n in walk(s3))

    # 렌더러 7 이하(설계 11.3): composer는 본문 맨 위 카드로 낮추고, 순서는 질문·지금 턴 → 지난 대화(새것이 위)
    old = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "3"}},
                      headers=owner | {"X-Moonlet-UI": "7"}).json()
    assert "composer" not in old and "stick_bottom" not in old
    top = old["body"][0]
    assert top["type"] == "card" and next(n for n in walk(top) if n.get("type") == "text_field")["id"] == "msg"
    assert next(n for n in walk(top) if n.get("type") == "button")["action"] == s3["composer"]["send"]
    texts = _texts(old)
    order = [texts.index(t) for t in ("지금 턴이 끝나면 이어서 보내요", "시험을 다시 돌리는 중이에요. 실패한 둘은 정렬 기준",
                                     "  ✕ Exit code 1: 시험 2개 실패", "체크리스트 정렬이 이상해, 고쳐 줘")]
    assert order == sorted(order)

    # 보관한 세션(DV-437): 입력창은 막히고 머리에 [다시 시작], 옛 앱에는 입력 카드 없이 안내만
    s1 = _screen11(client, owner, "admin.cc/session", {"s": "1"}).json()
    hint ="보관한 세션이에요 · 위 [다시 시작]으로 이어 가요"
    assert s1["composer"]["disabled"] is True and s1["composer"]["hint"] == hint and "attach" not in s1["composer"]
    assert not any(n.get("type") == "button" and n["action"].get("name") == "stop" for n in walk(s1))
    assert [n["label"] for n in walk(s1) if n.get("type") == "button" and n["action"].get("name") == "reopen"] == ["다시 시작"]
    old1 = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "1"}},
                       headers=owner | {"X-Moonlet-UI": "7"}).json()
    assert old1["body"][0]["text"] == hint and not any(n.get("type") == "text_field" for n in walk(old1))
    assert any(n.get("type") == "button" and n["action"].get("name") == "reopen" for n in walk(old1))

    s2 = _screen11(client, owner, "admin.cc/session", {"s": "2"}).json()
    assert s2["body"][-1].get("variant") == "tinted"  # 답을 기다리는 질문은 맨 아래(입력창 바로 위)
    assert s2["composer"]["hint"] == "질문의 답은 위 카드에서 보내요 · 여기 글은 턴이 끝난 뒤 가요"  # 답 자리 안내(#248)
    old2 = client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "2"}},
                       headers=owner | {"X-Moonlet-UI": "7"}).json()
    assert "질문의 답은 위 카드에서 보내요 · 여기 글은 턴이 끝난 뒤 가요" in _texts(old2)  # 7 이하 입력 카드도 같은 안내
    answers = [n["action"]["args"] for n in walk(s2) if n.get("type") == "button" and n["action"].get("name") == "answer"]
    assert answers == [{"ask": 2, "choice": "worktree"}, {"ask": 2, "choice": "main"}]
    assert "main에서는 커밋이 막힐 수 있어요" in " ".join(_texts(s2))
    assert action(client, owner, "admin.cc/session", "answer", params={"s": "2"}, args={"ask": 2, "choice": "main"}).status_code == 200
    assert ("answer", 2, "main") in fake.calls

    r = action(client, owner, "admin.cc/repos", "add", form={"path": "/Users/stella/srv/moonlet/app"})
    assert r.status_code == 400 and "배포 클론" in r.json()["detail"]
    r = action(client, owner, "admin.cc/new", "start", form={"repo": "1", "text": "README 읽어 줘"})
    assert r.json()["effects"] == [{"type": "back"}, {"type": "navigate", "route": "admin.cc/session", "params": {"s": "9"}}]
    assert ("create_session", 1, "README 읽어 줘", []) in fake.calls


def test_list_state_icons_and_rename(client):
    """LEADER-581: 엔진 상태 → 목록 아이콘 4종, [⋮] 제목 바꾸기, 대화를 열면 안 읽음을 지운다."""
    from moonlet_server.ui.screens.cc import list_state
    base = {"unread": False, "failed": False}
    cases = [({"status": "running"}, "running"), ({"status": "queued"}, "running"),
             ({"status": "running", "answered": True, "asks": 1}, "running"),
             ({"status": "interrupted"}, "error"), ({"status": "idle", "failed": True, "unread": True}, "error"),
             ({"status": "idle", "unread": True}, "unread"), ({"status": "closed", "unread": True}, "unread"),
             ({"status": "idle", "asks": 1}, "done"), ({"status": "closed"}, "done")]
    assert [list_state(base | s) for s, _ in cases] == [want for _, want in cases]
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    page = _screen(client, owner, "admin.cc/rename", {"s": "2"}).json()
    field = next(n for n in walk(page) if n.get("type") == "text_field")
    assert page["title"] == "제목 바꾸기" and field["value"] == "README 첫 줄 읽어 줘" and field["submit"]["name"] == "rename"
    eff = action(client, owner, "admin.cc/rename", "rename", params={"s": "2"}, form={"title": "README 보기"}).json()["effects"]
    assert eff[0]["type"] == "back" and eff[1]["message"] == "제목을 바꿨어요" and ("rename", 2, "README 보기") in fake.calls
    # 안 읽은 세션(2)을 열면 seen, 이미 본 세션(1)은 부르지 않는다
    _screen(client, owner, "admin.cc/session", {"s": "2"})
    _screen(client, owner, "admin.cc/session", {"s": "1"})
    assert [c for c in fake.calls if c[0] == "seen"] == [("seen", 2)]


def test_p2_permission_choice_options_and_quota(client, monkeypatch):
    """설계 AR-30 P2: [허용]/[거부]/[항상] 카드 · 선택지 카드(직접 쓰기) · model·effort chips · 목록 머리 사용량 한 줄."""
    from moonlet_server import claude_quota

    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    s4 = _screen11(client, owner, "admin.cc/session", {"s": "4"}).json()
    texts = " ".join(_texts(s4))
    assert "이 도구를 써도 될까요?" in texts and ".claude/settings.json" in texts and "10분 안에 답이 없으면 거부" in texts
    assert s4["composer"]["hint"] == "질문의 답은 위 카드에서 보내요 · 여기 글은 턴이 끝난 뒤 가요"  # 실행 중이어도 질문이 있으면(#248)
    answers = [(n["label"], n["action"]["args"]) for n in walk(s4) if n.get("type") == "button" and n["action"].get("name") == "answer"]
    assert answers == [("허용", {"ask": 5, "choice": "allow"}), ("거부", {"ask": 5, "choice": "deny"}), ("항상", {"ask": 5, "choice": "always"}),
                       ("7일 넘은 것", {"ask": 6, "choice": "7일 넘은 것"}), ("30일 넘은 것", {"ask": 6, "choice": "30일 넘은 것"}),
                       ("지우지 않기", {"ask": 6, "choice": "지우지 않기"}), ("보내기", {"ask": 6, "free": 1})]
    assert "로그를 어디까지 지울까요?" in texts
    assert action(client, owner, "admin.cc/session", "answer", params={"s": "4"}, args={"ask": 5, "choice": "always"}).status_code == 200
    assert action(client, owner, "admin.cc/session", "answer", params={"s": "4"}, args={"ask": 6, "free": 1},
                  form={"ask_6": "14일 넘은 것"}).status_code == 200
    assert action(client, owner, "admin.cc/session", "answer", params={"s": "4"}, args={"ask": 6, "free": 1}).status_code == 400
    assert ("answer", 5, "always") in fake.calls and ("answer", 6, "14일 넘은 것") in fake.calls

    # model·effort: 세션 머리 한 줄 → [바꾸기] → admin.cc/options의 chips(고르면 바로 PATCH, 다음 턴부터)
    assert "모델 기본 · effort 기본" in texts
    to_opts = next(n["action"] for n in walk(s4) if n.get("type") == "button" and n.get("label") == "바꾸기")
    assert to_opts == {"type": "navigate", "route": "admin.cc/options", "params": {"s": "4"}}
    opts = _screen(client, owner, "admin.cc/options", {"s": "4"}).json()
    chips_ = {n["id"]: n for n in walk(opts) if n.get("type") == "chips"}
    assert chips_["model"]["value"] == "" and [o["value"] for o in chips_["model"]["options"]] == ["", "fable", "opus", "sonnet", "haiku"]
    assert [o["value"] for o in chips_["effort"]["options"]] == ["", "low", "medium", "high", "xhigh", "max", "ultracode"]
    assert chips_["effort"]["action"] == {"type": "call", "name": "options", "args": {}}
    r = action(client, owner, "admin.cc/options", "options", params={"s": "4"}, form={"model": "sonnet", "effort": "high"})
    assert r.status_code == 200 and ("set_options", 4, {"model": "sonnet", "effort": "high"}) in fake.calls
    r = action(client, owner, "admin.cc/options", "options", params={"s": "4"}, form={"model": "", "effort": "turbo"})
    assert r.status_code == 400 and "effort는" in r.json()["detail"]
    s1 = _screen11(client, owner, "admin.cc/session", {"s": "1"}).json()  # 끝난 세션에는 바꾸기 줄이 없다
    assert not any(n.get("label") == "바꾸기" for n in walk(s1))

    # 사용량 줄은 그리핀 첫 화면에서 뺐다(집주인 지시 LEADER-652) — 계정 조회 값이 있어도 그리지 않는다('Claude' 메뉴에 있다)
    now = time.time()
    monkeypatch.setattr(claude_quota, "oauth_usage", lambda: {
        "five_hour": {"utilization": 0.3, "resets_at": now + 3600, "at": now},
        "seven_day": {"utilization": 0.85, "resets_at": now + 86400 * 3, "at": now},
    })
    page = _screen(client, owner, "admin.cc").json()
    assert "사용량" not in str(page) and "남음" not in str(page)


def test_conversation_marks_speakers_links_and_code():
    """DV-404: 말한 사람이 바뀌는 자리마다 이름 줄, 글 안 링크는 색(links), 코드 블록은 고정폭."""
    from moonlet_server.ui.screens.cc import conversation

    reply = "고쳤어요. [PR](https://github.com/vulpeszerda/moonlet/pull/9) 보세요.\n\n```\nuv run pytest\n```\n\n- 참고 https://example.com/a."
    nodes = conversation([
        {"kind": "user", "data": {"text": "고쳐 줘"}},
        {"kind": "notice", "data": {"text": "worktree에서 해요"}},
        {"kind": "tool", "data": {"name": "Bash", "summary": "ls"}},
        {"kind": "text", "data": {"text": reply}},
        {"kind": "turn_end", "data": {"status": "ok"}},
        {"kind": "user", "data": {"text": "고마워"}},
    ], spans=True)
    names = [n["children"][1]["text"] for n in nodes if n["type"] == "row" and n["children"][0]["type"] == "avatar"]
    assert names == ["나", "Claude", "나"]  # notice·turn_end는 앞사람을 잇는다
    texts = [n for n in walk({"body": nodes}) if n.get("type") == "text"]
    para = next(n for n in texts if n["text"].startswith("고쳤어요"))
    assert para["text"] == "고쳤어요. PR 보세요." and para["links"] == [{"text": "PR", "url": "https://github.com/vulpeszerda/moonlet/pull/9"}]
    item = next(n for n in texts if n["text"].startswith("참고"))
    assert item["links"] == [{"text": "https://example.com/a", "url": "https://example.com/a"}]
    code = next(n for n in texts if n["text"] == "uv run pytest")
    assert code["font"] == "mono"
    assert not any(n.get("type") == "button" for n in walk({"body": nodes}))  # 링크 버튼 줄 대신 글 안 링크
    # 렌더러 9 이하(spans 없음)는 링크 버튼 줄 그대로
    old = conversation([{"kind": "text", "data": {"text": reply}}])
    assert [n["label"] for n in walk({"body": old}) if n.get("type") == "button"] == ["PR", "example.com/a"]


def test_rich_conversation_bubbles_me_and_marks_claude(client):
    """DV-411: 렌더러 11은 내 메시지를 오른쪽 말풍선으로(이름 줄 없음), Claude 답은 이름 줄 + 꾸민 본문(runs)."""
    from moonlet_server.ui.screens.cc import conversation

    nodes = conversation([
        {"kind": "user", "data": {"text": "왜 눈에 안 들어오지"}},
        {"kind": "text", "data": {"text": "**1. 제 글 자체가 빽빽해요**\n`/mcp` 같은 용어"}},
        {"kind": "user", "data": {"text": "고쳐 줘"}},
    ], spans=True, rich=True)
    names = [n["children"][1]["text"] for n in nodes if n["type"] == "row" and n["children"][0]["type"] == "avatar"]
    assert names == ["Claude"]
    bubbles = [n for n in nodes if n["type"] == "row" and n.get("arrange") == "end"]
    assert len(bubbles) == 2 and bubbles[0]["children"][0]["bg"] == "accent_soft"
    para = next(n for n in walk({"body": nodes}) if n.get("type") == "text" and n["text"].startswith("1."))
    assert para["runs"][0] == {"text": "1. 제 글 자체가 빽빽해요", "bold": True}
    assert {"text": "/mcp", "code": True} in para["runs"]

    # 실제 화면: 렌더러 11 앱은 runs를 받고, 10 앱은 지금처럼 기호를 걷은 글을 받는다
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    new, old = (client.post("/api/ui/screen", json={"route": "admin.cc/session", "params": {"s": "6"}},
                            headers=owner | {"X-Moonlet-UI": v}).json() for v in ("11", "10"))
    assert any(n.get("runs") for n in walk(new["body"]))
    assert not any(n.get("runs") for n in walk(old["body"]))
    assert "**" not in str(old["body"])  # 10 앱은 기호를 걷은 글 그대로


def test_hidden_events_keep_tool_group():
    """LEADER-777: 화면에 안 그리는 이벤트(effort·state, 마지막 것이 아닌 결정 카드 등)가 도구 사이에 끼어도 도구 묶음은 한 줄.
    세션 173의 seq 9701~9708 모양. 그리는 이벤트(안내 줄)는 여전히 묶음을 끊는다. 네이티브 줄 데이터(cc_view.chat)도 같다."""
    from moonlet_server import cc_view
    from moonlet_server.ui.screens.cc import chat

    events = [
        {"kind": "user", "seq": 9700, "data": {"text": "봐 줘"}},
        {"kind": "tool", "seq": 9701, "data": {"name": "ToolSearch", "summary": "select:Bash"}},
        {"kind": "tool_result", "seq": 9702, "data": {"ok": True, "summary": ""}},
        {"kind": "tool", "seq": 9703, "data": {"name": "Bash", "summary": "git status"}},
        {"kind": "effort", "seq": 9704, "data": {"level": "high", "asked": "", "model": ""}},
        {"kind": "state", "seq": 9705, "data": {"status": "running"}},
        {"kind": "tool_result", "seq": 9706, "data": {"ok": True, "summary": ""}},
        {"kind": "tool", "seq": 9707, "data": {"name": "Bash", "summary": "git log"}},
        {"kind": "tool_result", "seq": 9708, "data": {"ok": True, "summary": ""}},
        {"kind": "text", "seq": 9709, "data": {"text": "깨끗해요."}},
        {"kind": "turn_end", "seq": 9710, "data": {"status": "ok"}},
    ]
    nodes = chat(events)
    groups = [n for n in nodes if n["type"] == "disclosure"]
    assert [(g["key"], g["title"]) for g in groups] == [("tools:9701", "도구 1개 · 명령어 2개 실행됨")]
    assert not any(n["key"] in ("ev:9704", "ev:9705") for n in nodes)
    items = cc_view.chat(events)
    assert [(i["key"], i["title"]) for i in items if i["type"] == "tools"] == [("tools:9701", "도구 1개 · 명령어 2개 실행됨")]

    shown = [*events[:4], {"kind": "notice", "seq": 9705, "data": {"text": "자동 압축했어요"}}, *events[6:]]
    assert [n["key"] for n in chat(shown) if n["type"] == "disclosure"] == ["tools:9701", "tools:9706"]
    assert [i["key"] for i in cc_view.chat(shown) if i["type"] == "tools"] == ["tools:9701", "tools:9706"]


def test_chat12_follows_claude_app(client):
    """DV-432(LEADER-470·472): 렌더러 12 대화 = 시각 구분선 · 오른쪽 어두운 말풍선(이름 줄 없음) · 접힌 도구 줄 · 답 아래 복사 ·
    움직이는 점 · 두 줄 카드 입력창([+] 시트 · 모델 칩 시트 · 실행 중엔 중지) · 세로 버튼 권한 카드 · 경고 아이콘 오류 줄."""
    from moonlet_server.ui.screens.cc import chat, time_label

    t0 = 1793800000.0  # 같은 날 안의 두 턴(30분 넘게 벌어짐) + 한 번 실패
    nodes = chat([
        {"kind": "user", "at": t0, "data": {"text": "이크란 살려 줘", "files": [{"name": "로그.txt", "path": "/u/1-로그.txt"},
                                                                              {"name": "화면.png", "path": "/u/2-화면.png"}]}},
        {"kind": "tool", "at": t0 + 1, "data": {"name": "Bash", "summary": "ps aux"}},
        {"kind": "tool_result", "at": t0 + 2, "data": {"ok": True, "summary": ""}},
        {"kind": "tool", "at": t0 + 3, "data": {"name": "Bash", "summary": "launchctl list"}},
        {"kind": "tool", "at": t0 + 4, "data": {"name": "Read", "summary": "README.md"}},
        {"kind": "tool_result", "at": t0 + 5, "data": {"ok": False, "summary": "Exit code 1"}},
        {"kind": "text", "at": t0 + 6, "data": {"text": "다시 띄웠어요."}},
        {"kind": "turn_end", "at": t0 + 7, "data": {"status": "ok", "duration_ms": 9000}},
        {"kind": "user", "at": t0 + 600, "data": {"text": "고마워"}},  # 10분 뒤 — 구분선 없음
        {"kind": "turn_end", "at": t0 + 601, "data": {"status": "error", "error": "Not logged in · Please run /login"}},
        {"kind": "user", "at": t0 + 4000, "data": {"text": "다시"}},  # 한 시간 뒤 — 구분선
    ], link=lambda p: {"type": "open_url", "url": p}, url=lambda p: p, now=t0 + 5000)
    types = [n["type"] for n in nodes]
    assert not any(n.get("type") == "avatar" for n in walk({"body": nodes}))  # 이름 줄 없음
    dividers = [n for n in nodes if n["type"] == "row" and n["children"][0]["type"] == "divider"]
    assert [d["children"][1]["text"] for d in dividers] == [time_label(t0, t0 + 5000), time_label(t0 + 4000, t0 + 5000)]
    bubbles = [n for n in nodes if n["type"] == "row" and n.get("arrange") == "end"]
    assert len(bubbles) == 3 and bubbles[0]["children"][0]["bg"] == "surface_container_high"
    first = bubbles[0]["children"][0]["children"]
    assert first[1]["type"] == "row" and first[1]["click"] == {"type": "open_url", "url": "/u/1-로그.txt"}  # 파일 칩
    assert [n["text"] for n in walk(first[1]) if n.get("type") == "text"] == ["로그.txt", "TXT"]
    assert first[2]["type"] == "image" and first[2]["url"] == "/u/2-화면.png"  # 사진은 작은 그림
    group = next(n for n in nodes if n["type"] == "disclosure")
    assert group["title"] == "명령어 2개 · 파일 읽기 1개 실행됨 · 실패 1" and types.count("disclosure") == 1
    assert group["fallback"]["children"] == group["children"]  # 모르는 앱은 펼친 내용
    copy_rows = [n for n in nodes if n["type"] == "row" and n["children"][0].get("description") == "답 복사"]
    assert [c["children"][0]["click"] for c in copy_rows] == [{"type": "copy", "text": "다시 띄웠어요.", "message": "답을 복사했어요"}]
    err = next(n for n in nodes if n["type"] == "row" and n["children"][0].get("name") == "warning")
    assert err["children"][1]["text"] == "Not logged in · Please run /login" and err["children"][1]["color"] == "danger"
    one = chat([{"kind": "tool", "at": t0, "data": {"name": "Bash", "summary": "ls -la"}}])
    assert one[0]["title"] == "실행됨 명령어 ls -la"

    def copies(answer: str) -> list[str]:  # 끝난 턴 한 번의 복사 아이콘 이름들(issue #358)
        out = chat([{"kind": "text", "at": t0, "data": {"text": answer}}, {"kind": "turn_end", "at": t0 + 1, "data": {"status": "ok"}}])
        return [n["description"] for n in walk({"body": out}) if n.get("name") == "content_copy"]
    assert copies("```\ntotal 8\ndrwxr-xr-x  2 me  staff\n```") == ["코드 복사"]  # 코드 블록 하나뿐 → [답 복사] 없음
    assert copies("  ```bash\n$ ls\na.txt\n```\n") == ["코드 복사"]
    assert copies("파일 목록이에요.\n```\na.txt\n```") == ["코드 복사", "답 복사"]  # 글+코드 → 둘 다
    assert copies("```\na\n```\n```\nb\n```") == ["코드 복사", "코드 복사", "답 복사"]  # 블록 둘
    assert copies("```\nsrc\n└── a.py\n```") == ["답 복사"]  # 트리 그림은 [코드 복사]가 없으니 [답 복사]를 둔다
    assert copies("```\n\n```") == ["답 복사"]

    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    s3 = _screen(client, owner, "admin.cc/session", {"s": "3"}, "12").json()
    c = s3["composer"]
    assert c["style"] == "card" and c["placeholder"] == "메시지를 대기열에 추가…" and c["stop"] == {"type": "call", "name": "stop", "args": {}}
    chip = c["tools"][0]
    # 칩은 마지막 턴이 실제로 쓴 모델(엔진 model_used — claude init 줄)로 푼다(LEADER-702): opus → Opus 5.5, 기본 → Opus 5.5 (1M)
    # ("기본 · "을 붙이면 옆 브랜치 칩이 잘려 뺐다 — LEADER-705. 기본인지는 시트의 체크로)
    assert chip["label"] == "Opus 5.5 · 중간"
    # 노력이 기본이어도 풀린 실제 단계를 붙인다(LEADER-708 — 엔진 default_effort, 훅이 배운 값)
    assert _screen(client, owner, "admin.cc/session", {"s": "2"}).json()["composer"]["tools"][0]["label"] == "Opus 5.5 (1M) · 높음"  # 세션 2가 배운 단계
    assert chip["action"]["type"] == "sheet" and chip["action"]["title"] == "모델 선택"
    models = chip["action"]["body"][0]["children"] + chip["action"]["body"][1]["children"]
    assert [m["headline"] for m in models] == ["기본", "fable", "opus", "sonnet", "haiku", "노력"]
    assert models[0]["supporting"] == "지금 Opus 5.5 (1M) · 노력 중간"  # 엔진이 배운 기본 모델·노력(default_model·default_effort)
    assert models[2]["trailing"]["name"] == "check" and not models[1].get("trailing") and not models[3].get("trailing")  # 지금 모델(opus)에 체크
    assert models[1]["supporting"] == "가장 어렵고 긴 작업"  # fable은 기본 아래·opus 위(LEADER-1481)
    assert models[3]["action"] == {"type": "call", "name": "options", "args": {"model": "sonnet"}}
    assert models[5]["action"]["type"] == "sheet"  # 노력 행 → 고르기 시트
    plus = [n["headline"] for box in c["menu"] for n in box["children"]]
    assert plus == ["작업 위치"]  # 모델·노력은 칩, 대화 링크·보관은 ⋮(LEADER-506)
    assert c["menu"][0]["children"][0]["leading"]["bg"] == "surface_container_high"  # 원형 아이콘 면(icon_badge)
    assert not any(n.get("label") in ("중지", "바꾸기") for n in walk(s3["body"]))  # 중지·모델은 입력창으로
    assert next(n for n in walk(s3["body"]) if n.get("type") == "status")["style"] == "working"
    # 지금 턴이 도는 화면만 알림 없이도 다시 받는다(DV-480) — 쉬는 세션·옛 렌더러 화면도 같은 칸을 쓴다
    assert s3["refresh"] == 5 and _screen11(client, owner, "admin.cc/session", {"s": "3"}).json()["refresh"] == 5
    assert "refresh" not in _screen(client, owner, "admin.cc/session", {"s": "2"}, "12").json()
    assert s3["actions"][0]["action"]["type"] == "sheet"
    # 바텀시트의 모델 고르기: 고른 칸만 PATCH
    r = action(client, owner, "admin.cc/session", "options", params={"s": "3"}, args={"model": "sonnet"})
    assert r.status_code == 200 and ("set_options", 3, {"model": "sonnet"}) in fake.calls
    # 권한 카드: 제목 · 고정폭 명령 · 세로로 꽉 찬 버튼(한 번 허용이 주 버튼)
    s4 = _screen(client, owner, "admin.cc/session", {"s": "4"}, "12").json()
    perm = next(n for n in s4["body"] if n["type"] == "card" and "작업을 허용할까요?" in n["children"][0]["text"])
    assert perm["children"][0]["text"] == "Write 작업을 허용할까요?" and perm["children"][1]["font"] == "mono"
    btns = [(n["label"], n.get("variant"), n.get("width")) for n in perm["children"] if n["type"] == "button"]
    assert btns == [("한 번 허용", None, "fill"), ("이 세션 동안 항상 허용", "outlined", "fill"), ("거부", "outlined", "fill")]


def test_event_node_strips_markdown_marks_only_from_engine_prose():
    from moonlet_server.ui.screens.cc import event_node
    # 엔진 안내·턴 실패 글은 마크다운이라 기호를 걷어 낸다(#235)
    ev = event_node({"kind": "notice", "data": {"text": "다음 턴부터 **opus**(으)로 해요"}})
    assert ev["text"] == "다음 턴부터 opus(으)로 해요"
    ev = event_node({"kind": "turn_end", "data": {"status": "error", "error": "`git push`가 거절됐어요"}})
    assert ev["text"] == "턴 실패: git push가 거절됐어요" and ev["color"] == "danger"
    # 도구 요약은 명령 원문이라 그대로 둔다(셸의 ` 는 글자 그대로 의미가 있다)
    assert event_node({"kind": "tool", "data": {"name": "Bash", "summary": "echo `date`"}})["text"] == "▸ Bash echo `date`"


def test_tf_send_card_and_tf_lines():
    """tf 창구(AR-32): 보내기 확인 카드에 제목·앞 3줄·파일, [보내기]/[고쳐 쓰기]·고칠 점 쓰기(LEADER-753 — LEADER-557 되돌림).
    보낸 것은 tf_ticket 한 줄로 대화에 보인다."""
    from moonlet_server.ui.screens.cc import ask_card, event_node
    c = ask_card({"id": 3, "kind": "tf_send", "payload": {"title": "화면 고치기", "preview": "배경\n할 일", "files": ["a.png"],
                                                          "choices": ["보내기", "고쳐 쓰기"], "free": True}})
    shown = [n.get("text") for n in walk(c)] + [n.get("label") for n in walk(c)]
    assert {"tf에 이 지시를 보낼까요?", "화면 고치기", "배경\n할 일", "📎 a.png", "보내기", "고쳐 쓰기", "전하기"} <= set(shown)
    acts = [n["action"] for n in walk(c) if n.get("type") == "button"]
    assert {"type": "call", "name": "answer", "args": {"ask": 3, "choice": "보내기"}} in acts
    assert {"type": "call", "name": "answer", "args": {"ask": 3, "free": 1}} in acts  # 고칠 점(거절 이유)을 글로
    push = notice_payload({"kind": "ask", "session": 4, "data": {"kind": "tf_send", "title": "화면 고치기"}})
    assert push["title"] == "그리핀: tf에 보낼 지시를 확인해 달라고 해요" and push["body"] == "화면 고치기"
    assert event_node({"kind": "tf_ticket", "data": {"ticket": "LEADER-7", "title": "화면 고치기"}})["text"] == "📮 tf에 맡겼어요: LEADER-7 화면 고치기"
    line = event_node({"kind": "tf_notice", "data": {"items": [{"ticket": "UP-1", "kind": "decision"}], "wake": "closed"}})["text"]
    assert "UP-1 결정 요청" in line and "알림만" in line
    assert "한도" in event_node({"kind": "tf_unwoken", "data": {"items": [], "text": "자동 요약 한도를 넘어 알림만 남겼어요"}})["text"]


def test_tf_push_only_when_claude_is_not_woken():
    """푸시 합치기(AR-32 4.3): 깨우는 소식(pending)은 푸시하지 않는다 — 깨운 턴 끝 푸시가 요약을 싣는다.
    끝난 대화(closed)·한도(tf_unwoken)일 때만 그리핀 푸시 하나. 누르면 그 대화(D2), 같은 세션 tag로 덮는다."""
    items = [{"ticket": "UP-5", "kind": "decision", "title": "배포할까요"}, {"ticket": "UP-6", "kind": "report", "title": "머지함"}]
    assert notice_payload({"kind": "tf_notice", "session": 8, "data": {"items": items, "wake": "pending"}}) is None
    assert notice_payload({"kind": "tf_wake", "session": 8, "data": {"items": items}}) is None
    closed = notice_payload({"kind": "tf_notice", "session": 8, "data": {"items": items, "wake": "closed"}})
    assert closed["title"] == "그리핀: tf 결정 요청 외 1건"
    assert closed["body"].startswith("UP-5 배포할까요 · UP-6 머지함 — 끝난 대화예요")
    assert (closed["route"], json.loads(closed["params"]), closed["tag"]) == ("admin.cc/session", {"s": 8}, "cc:8")
    limit = notice_payload({"kind": "tf_unwoken", "session": 8,
                            "data": {"items": items[1:], "reason": "limit", "text": "자동 요약 한도를 넘어 알림만 남겼어요"}})
    assert limit["title"] == "그리핀: tf 보고" and "한도" in limit["body"]


def _tf_ctx(tmp_path, board, version):
    """tf_states가 쓰는 것만 있는 화면 문맥: 노드 목록 파일 + board를 돌려주는 tf 손님."""
    from types import SimpleNamespace
    nodes = tmp_path / "nodes.toml"
    nodes.write_text(f'[[nodes]]\nid = "moonlet:/"\npath = "{tmp_path}"\ncli = "x"\nstate = "running"\n')
    calls = []

    class Tf:
        def board(self, node):
            calls.append(node.id)
            if board is None:
                from moonlet_server.tf import TfError
                raise TfError("꺼짐")
            return board
    state = SimpleNamespace(settings=Settings(_env_file=None, tf_nodes_file=str(nodes)), tf=Tf())
    owner = SimpleNamespace(is_owner=True)  # 집주인 — tf 티켓을 열 수 있다(가족 읽기 전용은 test_nova_guest_tf_readonly)
    return SimpleNamespace(app=SimpleNamespace(state=state), client_version=version, user=owner, session=None), calls


def test_tf_ticket_card_status_owner_and_open(tmp_path):
    """티켓 카드(AR-32 4.2): 번호 · 상태 알약 · 지금 담당 · 제목. 상태·담당은 board 한 번(5초 기억)으로 채우고, board에 없으면 '끝남'.
    누르면 렌더러 12는 tf 메뉴의 그 티켓까지, 11 이하는 tf 메뉴 첫 화면만(open_menu route를 모름)."""
    from moonlet_server.ui.screens import cc as ui
    board = {"leader": "/Leader", "inbox": [], "modules": [
        {"address": "/Leader", "summary": "리더", "todo": [], "doing": [], "closed": [],
         "blocked": [{"id": "LEADER-301", "status": "todo", "blocked_by": ["DV-9"]}]},
        {"address": "/DV", "summary": "구축", "todo": [], "doing": [{"id": "DV-9", "status": "doing"}], "blocked": [],
         "closed": [{"id": "LEADER-302", "status": "dropped"}]},
    ]}
    events = [{"kind": "tf_ticket", "data": {"ticket": t, "title": f"{t} 제목", "node": "moonlet:/"}}
              for t in ("LEADER-301", "LEADER-302", "LEADER-299")]
    ui._TF_BOARDS.clear()
    ctx, calls = _tf_ctx(tmp_path, board, 12)
    info = ui.tf_states(ctx, events)
    ui.tf_states(ctx, events)
    assert calls == ["moonlet:/"]  # 5초 안에 다시 그려도 tf는 한 번

    def card_of(ev, info):
        block = ui.event_node(ev, tf=info)
        over, _title, meta = (block["children"] + [None])[:3]
        dot, owner = (meta["children"] + [None])[:2] if meta else (None, None)
        return over["text"], owner and owner["text"], dot and dot["label"], block["click"]
    over, sup, pill, go = card_of(events[0], info)
    # 지시는 리더에 있지만 일은 하위 일(DV-9)을 하는 구축이 한다
    assert (over, sup, pill) == ("tf에 맡김 · LEADER-301", "· 지금 구축", "하위 일 기다림")
    # LEADER-598: 아이콘 없음 · 상태는 아랫줄 점 + 글(제목 폭을 먹지 않게) · 카드가 아닌 얇은 테두리 블록
    block = ui.event_node(events[0], tf=info)
    assert block["type"] == "column" and block["border"] == "line" and block["radius"] == "md"
    assert not [n for n in walk(block) if n.get("type") == "icon"]
    assert block["children"][2]["children"][0]["style"] == "dot_text"
    assert go == {"type": "open_menu", "key": "tf", "route": "tf/ticket", "params": {"node": "moonlet:/", "t": "LEADER-301"}}
    assert card_of(events[1], info)[1:3] == (None, "포기")  # 끝난 티켓은 담당 없이
    assert card_of(events[2], info)[2] == "끝남"  # board에 없다 = 끝난 지 오래
    ui._TF_BOARDS.clear()
    old, _ = _tf_ctx(tmp_path, board, 11)
    assert card_of(events[0], ui.tf_states(old, events))[3] == {"type": "open_menu", "key": "tf"}
    # tf를 못 읽으면 상태 없이 카드만(대화 화면은 그대로 열린다)
    ui._TF_BOARDS.clear()
    off, _ = _tf_ctx(tmp_path, None, 12)
    block = ui.event_node(events[0], tf=ui.tf_states(off, events))
    assert len(block["children"]) == 2 and block["children"][1]["text"] == "LEADER-301 제목"
    ui._TF_BOARDS.clear()


def test_tf_unwoken_limit_line_has_summarize_button(client):
    """한도를 넘어 못 깨운 알림 줄에는 [요약해 줘] — 누르면 보통 메시지 한 통(AR-32 4.3). 끝난 대화 줄에는 없다."""
    from moonlet_server.ui.screens.cc import event_node
    tf_info = {"v": 12, "tickets": {}, "read": set()}
    limit = {"kind": "tf_unwoken", "data": {"items": [{"ticket": "UP-5", "kind": "report"}, {"ticket": "UP-6", "kind": "report"}],
                                           "reason": "limit", "text": "자동 요약 한도를 넘어 알림만 남겼어요"}}
    node = event_node(limit, tf=tf_info)
    btn = next(n for n in walk(node) if n.get("type") == "button")
    assert btn["label"] == "요약해 줘" and btn["action"]["args"] == {"tickets": "UP-5·UP-6"}
    closed = {"kind": "tf_unwoken", "data": {"items": [{"ticket": "UP-5"}], "reason": "closed", "text": "끝난 대화예요"}}
    assert not [n for n in walk(event_node(closed, tf=tf_info)) if n.get("type") == "button"]
    fake = client.app.state.cc = FakeEngine()
    owner = login(client, OWNER)
    r = action(client, owner, "admin.cc/session", "tf_summarize", params={"s": "8"}, args={"tickets": "UP-5·UP-6·rm -rf"})
    assert r.status_code == 200, r.text
    sent = next(c for c in fake.calls if c[0] == "send")
    assert sent[1] == 8 and "tf 소식(UP-5, UP-6)" in sent[2] and "rm" not in sent[2]


def test_turn_end_line_shows_context_left_not_cost():
    """턴 끝 줄: 금액은 빼고 컨텍스트 남은 %(DV-429). 20% 이하는 주황. 값이 없으면(옛 턴) 짐작하지 않고 시간만.
    '턴 끝' 머리말은 없고, 보일 값이 하나도 없으면 줄을 내지 않는다(#594)."""
    from moonlet_server import cc_view
    from moonlet_server.ui.screens.cc import event_node

    def line(**d):
        return event_node({"kind": "turn_end", "data": {"status": "ok", "cost_usd": 0.62, "duration_ms": 22000, **d}})
    ev = line(context_tokens=74000, context_window=200000)
    assert ev["text"] == "22초 · 컨텍스트 63% 남음" and ev["color"] == "text_muted" and "$" not in ev["text"]
    assert cc_view.line_item({"kind": "turn_end", "data": {"status": "ok", "duration_ms": 22000, "context_tokens": 74000,
                                                           "context_window": 200000}}, None, None)["text"] == "22초 · 컨텍스트 63% 남음"
    for empty in ({"status": "ok"}, {"status": "ok", "duration_ms": 0, "cost_usd": 0.62, "context_tokens": 74000}):
        ev = {"kind": "turn_end", "data": empty}
        assert event_node(ev) is None and cc_view.line_item(ev, None, None) is None
    assert line(context_tokens=160000, context_window=200000)["color"] == "warning"  # 딱 20%
    assert line(context_tokens=158000, context_window=200000)["color"] == "text_muted"  # 21%
    assert line(context_tokens=159000, context_window=200000)["text"].endswith("20% 남음")  # 79.5% 씀 → 올려 80%
    assert line(context_tokens=250000, context_window=200000)["text"].endswith("컨텍스트 0% 남음")
    assert line(context_tokens=10, context_window=1000000)["text"].endswith("컨텍스트 99% 남음")
    assert line()["text"] == "22초"
    assert line(context_tokens=74000, context_window=None)["text"] == "22초"


def test_server_does_not_import_engine():
    # 엔진 코드가 바뀌었나를 ccengine/ 폴더 하나로 판단하려면 서버가 ccengine을 불러오지 않아야 한다(설계 4.1)
    code = "import sys, moonlet_server.main; print(sorted(m for m in sys.modules if 'ccengine' in m))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_watcher_handles_hello_reset_and_events():
    w = CcWatcher(Settings(_env_file=None), db=None, hub=None)
    w.handle({"type": "hello", "seq": 40})
    w.handle({"type": "reset"})
    assert w.last == 40 and {TOPIC, f"{TOPIC}:*"} <= w.pending
    w.pending.clear()
    w.handle({"type": "event", "seq": 41, "session": 7})
    w.handle({"type": "live", "session": 8, "rev": 3})
    w.handle({"type": "ping"})
    assert w.last == 41 and w.pending == {TOPIC, session_topic(7), session_topic(8)}
    w.handle({"type": "hello", "seq": 5})  # 엔진 DB가 바뀌어 seq가 작아짐 → 거기서부터
    assert w.last == 5


def test_file_rows_and_send_with_attachments(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    s2 = _screen11(client, owner, "admin.cc/session", {"s": "2"}).json()
    gets ={n["action"]["url"] for n in walk(s2) if n.get("type") == "button" and n["label"] == "받기"}
    assert len(gets) == 3 and all(u.startswith("/api/cc/file?") for u in gets)  # 올린 메모 · 고친 README · 보낸 파일(DV-436)
    assert "📎 메모.txt" in _texts(s2)
    data = base64.b64encode("안녕".encode()).decode()
    r = action(client, owner, "admin.cc/session", "send", params={"s": "2"},
               form={"msg": "", "files": [{"name": "a.txt", "mime": "text/plain", "data": data}]})
    assert r.status_code == 200  # 렌더러 11 앱: base64를 한 번에 → 서버가 하나씩 엔진에 맡기고 id로 보낸다
    staged = next(c for c in fake.calls if c[0] == "stage")
    assert staged == ("stage", "a.txt", "text/plain") and ("send", 2, "", [f"st_{fake.calls.index(staged) + 1}-a.txt"]) in fake.calls
    assert action(client, owner, "admin.cc/session", "send", params={"s": "2"}, form={"msg": ""}).status_code == 400
    many = [{"name": "x", "data": data}] * 21
    r = action(client, owner, "admin.cc/session", "send", params={"s": "2"}, form={"msg": "x", "files": many})
    assert r.status_code == 400 and "20개" in r.json()["detail"]
    # 렌더러 11 앱의 입력창은 4개까지(한 요청 크기), 12 앱은 20개 + 한 파일씩 맡기기(upload)
    pick11 = _screen11(client, owner, "admin.cc/session", {"s": "2"}).json()["composer"]["attach"]
    pick12 = _screen(client, owner, "admin.cc/session", {"s": "2"}, "12").json()["composer"]["attach"]
    assert (pick11["max"], pick11.get("upload")) == (4, None) and (pick12["max"], pick12["upload"]) == (20, "upload")


def test_upload_one_file_at_a_time_and_start_with_files_only(client):
    """DV-432(LEADER-470·471): 렌더러 12 입력창은 고르는 즉시 한 파일씩 맡기고(upload → attached), 보낼 때 id만 싣는다.
    새 세션도 같은 입력창이라 글 없이 파일만으로 시작한다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    data = base64.b64encode(b"%PDF-1.4 x").decode()
    for route, params in (("admin.cc/session", {"s": "2"}), ("admin.cc/new", {"r": "1"})):
        r = action(client, owner, route, "upload", params=params,
                   form={"files": [{"name": "견적서.pdf", "mime": "application/pdf", "data": data}]})
        assert r.status_code == 200
        eff = r.json()["effects"]
        assert eff == [{"type": "attached", "id": "files", "file_id": eff[0]["file_id"], "name": "견적서.pdf"}]
        assert eff[0]["file_id"].startswith("st_")
    two = [{"name": "a", "data": data}] * 2  # 한 번에 하나만
    assert action(client, owner, "admin.cc/new", "upload", params={"r": "1"}, form={"files": two}).status_code == 400
    big = base64.b64encode(b"x" * (20 * 1024 * 1024 + 3)).decode()
    r = action(client, owner, "admin.cc/new", "upload", params={"r": "1"}, form={"files": [{"name": "big.bin", "data": big}]})
    assert r.status_code == 400 and "20MB" in r.json()["detail"]
    # LEADER-549: 큰 동영상은 나눠 올린다 — 첫 조각(전체 크기 size와 함께) → 다음 조각은 그 id에 이어 붙이기
    r = action(client, owner, "admin.cc/session", "upload", params={"s": "2"},
               form={"files": [{"name": "VID_1.mp4", "mime": "video/mp4", "size": 300 * 1024 * 1024, "data": data}]})
    vid = r.json()["effects"][0]["file_id"]
    assert ("stage", "VID_1.mp4", "video/mp4", 300 * 1024 * 1024) in fake.calls
    r = action(client, owner, "admin.cc/session", "upload", params={"s": "2"},
               form={"files": [{"name": "VID_1.mp4", "mime": "video/mp4", "file_id": vid, "data": data}]})
    assert r.json()["effects"] == [{"type": "attached", "id": "files", "file_id": vid, "name": "VID_1.mp4"}]
    assert ("append", vid, len(data)) in fake.calls
    r = action(client, owner, "admin.cc/session", "upload", params={"s": "2"}, form={"files": [{"file_id": vid, "data": big}]})
    assert r.status_code == 400 and "20MB" in r.json()["detail"]  # 조각 하나도 한 요청 한도 안
    # 맡긴 id(20개)만으로 시작 — 글 없음
    ids = [{"name": f"p{i}.png", "mime": "image/png", "file_id": f"st_{i}-p{i}.png"} for i in range(20)]
    r = action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "", "files": ids})
    assert r.status_code == 200 and ("create_session", 1, "", [f["file_id"] for f in ids]) in fake.calls
    assert action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": ""}).status_code == 400
    # 새 세션 화면: 레포가 정해진 입력창(카드 + 파일 붙이기), 빈 세션 인사말
    new = _screen(client, owner, "admin.cc/new", {"r": "1"}, "12").json()
    # 레포에서 도는 backend 칩: Claude Code · grok · Codex · OpenCode · Kimi Code · bash(AR-34 PR-3·4, DV-471·470·654). 레포는 정해져 있어 레포 칩은 없다
    assert new["subtitle"] == "moonlet" and [[o["value"] for o in n["options"]] for n in walk(new) if n.get("type") == "chips"] == [
        ["claude", "grok", "codex", "opencode", "kimi", "bash"]]
    c = new["composer"]
    assert c["style"] == "card" and c["send"] == {"type": "call", "name": "start", "args": {"r": 1}}
    assert (c["attach"]["max"], c["attach"]["upload"], c["attach"]["accept"], c["attach"]["chunk"]) == (20, "upload", "any", 8 * 1024 * 1024)
    assert "무엇을 할까요?" in _texts(new)
    # 열면 바로 입력 칸에 포커스(렌더러 14, AR-40). 세션 화면 입력창은 읽으러 오는 일이 많아 켜지 않는다
    assert c["autofocus"] is True
    assert "autofocus" not in _screen(client, owner, "admin.cc/session", {"s": "2"}).json()["composer"]
    # 옛 링크(r 없음)는 레포를 고른다. 입력창을 모르는 앱(7)은 예전 글 칸 + [시작]
    assert any(n.get("type") == "chips" for n in walk(_screen(client, owner, "admin.cc/new", {}, "12").json()))
    old = _screen(client, owner, "admin.cc/new", {"r": "1"}, "7").json()
    assert any(n.get("type") == "text_field" for n in walk(old)) and "composer" not in old


def test_openrouter_chat_screens(client):
    """DV-443(AR-33 4.8·AR-34 4.9): backend 표에 있는 것만 보이고, OpenRouter는 레포 없이 모델을 골라 대화한다.
    답마다 모델 이름 · 턴 끝 입력/출력 토큰·$ · 머리 줄 세션 비용 · 옵션에서 모델·시스템 프롬프트."""
    from moonlet_server.cc import EngineError
    from moonlet_server.ui.screens.cc import money

    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    # 1단계: 그리핀 첫 화면 상단 바의 대화 아이콘 → 대화 목록(그 backend 세션만). 본문 줄은 뺐다(집주인 지시 LEADER-651)
    home = _screen(client, owner, "admin.cc").json()
    assert "OpenRouter 채팅" not in str(home["body"])
    entry = next(a for a in home["actions"] if a.get("description") == "OpenRouter 채팅")
    assert entry["action"] == {"type": "navigate", "route": "admin.cc/repo", "params": {"b": "openrouter"}}
    chats = _screen(client, owner, "admin.cc/repo", {"b": "openrouter"}).json()
    rows = [n for n in walk(chats) if n.get("type") == "list_item" and (n.get("action") or {}).get("route") == "admin.cc/session"]
    assert [r["headline"] for r in rows] == ["제주 2박 3일 일정 짜 줘"]
    assert rows[0]["supporting"].startswith("$0.012 · ")  # 목록에 모델 이름은 없다(LEADER-581) — 대화 화면 칩에 있다
    assert chats["fab"]["label"] == "새 대화" and chats["search"] and "gpt-4o-mini" in rows[0]["filter"]  # DV-570
    assert "제주 2박 3일 일정 짜 줘" not in str(_screen(client, owner, "admin.cc/repo", {"r": "1"}).json())
    # backend 표를 모르는 옛 엔진이면 줄이 없다(표에 있는 것만)
    client.app.state.cc = FakeEngine(backends=EngineError("not_found", "없음", 404))
    assert "OpenRouter 채팅" not in str(_screen(client, owner, "admin.cc").json())
    client.app.state.cc = fake

    # 새 대화: 레포 대신 모델 줄(기본) → 시작하면 repo 0 · backend · model
    new = _screen(client, owner, "admin.cc/new", {"b": "openrouter"}).json()
    line = next(n for n in walk(new) if n.get("type") == "list_item" and n.get("overline") == "모델")
    assert (line["headline"], line["supporting"]) == ("DeepSeek: DeepSeek V3", "deepseek/deepseek-chat")
    assert line["action"]["route"] == "admin.cc/models"
    assert new["composer"]["send"]["args"] == {"b": "openrouter", "m": "deepseek/deepseek-chat"}
    assert new["composer"]["autofocus"] is True  # 새 대화도 첫 메시지를 쓰는 화면(AR-40)
    assert not any(n.get("type") == "chips" for n in walk(new))
    r = action(client, owner, "admin.cc/new", "start", params={"b": "openrouter"}, args={"b": "openrouter", "m": "openai/gpt-4o-mini"},
               form={"text": "안녕"})
    assert r.status_code == 200
    assert ("create_session", 0, "안녕", [], {"backend": "openrouter", "model": "openai/gpt-4o-mini"}) in fake.calls

    # 모델 고르기: 기본 · 최근 쓴 · 모든 모델(이미지 표시) — [찾기]는 q만 바꿔 다시 연다
    page = _screen(client, owner, "admin.cc/models", {"b": "openrouter", "m": "deepseek/deepseek-chat"}).json()
    items = [n for n in walk(page) if n.get("type") == "list_item"]
    assert items[0]["headline"] == "DeepSeek: DeepSeek V3" and items[0]["trailing"]  # 지금 것 체크
    assert [i["headline"] for i in items[1:3]] == ["OpenAI: GPT-4o-mini", "DeepSeek: DeepSeek V3"]
    assert len(items) == 3 + 6 and "openai/gpt-4o-mini · 128K · 이미지" in [i["supporting"] for i in items]
    eff = action(client, owner, "admin.cc/models", "search", params={"b": "openrouter", "m": "x/y"}, form={"q": "gemini"}).json()["effects"]
    assert eff == [{"type": "back"}, {"type": "navigate", "route": "admin.cc/models", "params": {"b": "openrouter", "m": "x/y", "q": "gemini"}}]
    found = _screen(client, owner, "admin.cc/models", {"b": "openrouter", "q": "gemini"}).json()
    assert "‘gemini’ 찾은 모델" in str(found) and "Google: Gemini 2.5 Flash" in str(found) and "Qwen" not in str(found)
    # 새 대화에서 고르면 고른 모델로 새 대화 화면을 다시 연다 · 세션에서 고르면 PATCH
    eff = action(client, owner, "admin.cc/models", "pick", params={"b": "openrouter"}, args={"model": "qwen/qwen3-32b"}).json()["effects"]
    assert eff == [{"type": "back"}, {"type": "back"},
                   {"type": "navigate", "route": "admin.cc/new", "params": {"b": "openrouter", "m": "qwen/qwen3-32b"}}]
    eff = action(client, owner, "admin.cc/models", "pick", params={"b": "openrouter", "s": "10"}, args={"model": "qwen/qwen3-32b"}).json()["effects"]
    assert ("set_options", 10, {"model": "qwen/qwen3-32b"}) in fake.calls and eff[0] == {"type": "back"}

    # 대화(렌더러 12): 답마다 모델 이름 · 턴 끝 토큰·$ · 부제에 세션 비용 · 모델 칩은 고르기 화면 · [+]에 작업 위치 없음
    chat = _screen(client, owner, "admin.cc/session", {"s": "10"}).json()
    texts = _texts(chat)
    assert texts.index("deepseek-chat") < texts.index("gpt-4o-mini")
    assert "4초 · 입력 1,200 · 출력 340 토큰 · $0.0008" in texts
    assert "3초 · 입력 1,610 · 출력 250 토큰 · $0.011" in texts  # 유효 숫자 둘
    assert chat["subtitle"] == "내 차례 · 이 세션 $0.012 · 3.4천 토큰"
    chip = chat["composer"]["tools"][0]
    assert chip["label"] == "gpt-4o-mini" and chip["action"]["route"] == "admin.cc/models"
    menu = str(chat["composer"]["menu"])
    assert "작업 위치" not in menu and "시스템 프롬프트" in menu and "이 세션 $0.012" not in menu  # 비용은 부제에만(LEADER-506)
    # 렌더러 11(지금 배포본): 말한 사람 줄이 모델 이름, 머리 줄에 모델 · 세션 비용 + [바꾸기]
    old = _screen11(client, owner, "admin.cc/session", {"s": "10"}).json()
    names = [n["text"] for n in walk(old) if n.get("type") == "text" and n.get("style") == "label_large"]
    assert names == ["deepseek-chat", "gpt-4o-mini"]
    assert "모델 gpt-4o-mini · 이 세션 $0.012 · 3.4천 토큰" in _texts(old)
    # 옵션: 모델 줄 + 시스템 프롬프트(비우면 기본)
    opt = _screen11(client, owner, "admin.cc/options", {"s": "10"}).json()
    assert any(n.get("type") == "text_field" and n["id"] == "system_prompt" for n in walk(opt))
    r = action(client, owner, "admin.cc/options", "prompt", params={"s": "10"}, form={"system_prompt": "짧게 답해"})
    assert r.status_code == 200 and ("set_options", 10, {"system_prompt": "짧게 답해"}) in fake.calls
    assert (money(0.012), money(0.0008), money(2.347e-05), money(1.5), money(0)) == ("$0.012", "$0.0008", "$0.000023", "$1.50", "$0")


def test_repo_backend_chips_only_when_table_has_more(client):
    """레포에서 도는 backend가 표에 둘 이상일 때만 새 세션에 칩(AR-34 4.9 — grok·bash가 들어오면). 레포 화면에는 openrouter를 빼고.
    칩 아래 엔진별 설명 줄은 없다(DV-495, 집주인 지시) — 자동 승인은 세션 부제에 남는다(UP-193)."""
    from cc_fixtures import BACKENDS

    owner = login(client, OWNER)
    alone = client.app.state.cc = FakeEngine(backends=[b for b in BACKENDS if b["name"] in ("claude", "openrouter")])
    assert not any(n.get("type") == "chips" for n in walk(_screen(client, owner, "admin.cc/new", {"r": "1"}).json()))
    assert alone.calls
    fake = client.app.state.cc = FakeEngine()
    new = _screen(client, owner, "admin.cc/new", {"r": "1"}).json()
    chips_ = next(n for n in walk(new) if n.get("type") == "chips")
    assert [o["value"] for o in chips_["options"]] == ["claude", "grok", "codex", "opencode", "kimi", "bash"]
    assert not [t for t in _texts(new) if any(t.startswith(f"{b['label']}:") for b in BACKENDS)]  # 엔진별 설명 줄 없음
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "x", "backend": "grok"})
    assert ("create_session", 1, "x", [], {"backend": "grok"}) in fake.calls
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "y", "backend": "claude"})
    assert ("create_session", 1, "y", []) in fake.calls  # claude는 지금처럼 backend를 싣지 않는다


def test_bash_session_screen_has_no_claude_only_controls(client):
    """bash 세션(AR-34 PR-3): 모델 칩·[tf에 맡기기]·첨부·tf 칩이 없고 안내는 '명령을 입력하세요'. 옛 화면의 [tf에 맡기기]도 명령으로 들어가지 않는다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    s = _screen(client, owner, "admin.cc/session", {"s": "15"}, "12").json()
    c = s["composer"]
    assert c.get("tools") is None and c.get("attach") is None and c["placeholder"] == "명령을 입력하세요"
    assert "tf에 맡기기" not in _texts(s) and "```" not in " ".join(_texts(s))  # 출력은 코드 블록으로 그린다
    assert not [x for x in fake.calls if x[0] == "tf_links"]
    r = action(client, owner, "admin.cc/session", "tf_delegate", params={"s": "15"})
    assert r.status_code == 400 and not [x for x in fake.calls if x[0] == "send"]
    old = _screen(client, owner, "admin.cc/session", {"s": "15"}, "10").json()  # 렌더러 10~11 머리 줄: [바꾸기] 없음
    assert "바꾸기" not in _texts(old) and "bash" in _texts(old)


def test_grok_session_screen_says_auto_approve_and_has_tf(client):
    """grok 세션(AR-34 PR-4, UP-193): 부제에 'grok · 자동 승인' · 끊은 턴의 알림이 보임 · 모델·노력 칩(DV-5464) · 첨부는 됨
    · tf 연결은 있다(DV-618, 집주인 지시 LEADER-614 — 모든 에이전트 세션). [tf에 맡기기] 칩은 없다(LEADER-625)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    s = _screen(client, owner, "admin.cc/session", {"s": "16"}, "12").json()
    assert "grok · 자동 승인" in s["subtitle"]
    c = s["composer"]
    # 기본이면 엔진이 배운 실제 값(LEADER-708 — init 줄·대화 기록에서 배운 grok-4.7 · high)
    assert [b["label"] for b in c["tools"]] == ["grok-4.7 · 높음", "moonlet/16"] and c.get("attach") is not None
    items = _sheet_items(c["tools"][0]["action"])
    # Codex·Kimi Code와 같은 시트(DV-5464): 기본 + grok 모델 넷을 고를 수 있고, 아래 노력 행
    # (_sheet_items는 노력 행 안 시트의 줄까지 펼친다 — 모델 다섯 · 노력 행 · 노력 넷)
    assert [i["headline"] for i in items] == ["기본", "grok-4.7", "grok-4.7-build-fast", "grok-4.6", "grok-4.5", "노력",
                                             "기본", "low", "medium", "high"]
    assert items[0]["supporting"] == "지금 grok-4.7 · 노력 높음"
    assert [i["action"]["args"] for i in items[1:5]] == [{"model": m} for m in ("grok-4.7", "grok-4.7-build-fast", "grok-4.6", "grok-4.5")]
    assert [i["action"]["args"] for i in items[6:]] == [{"effort": e} for e in ("", "low", "medium", "high")]
    assert any("이 턴을 끊었어요" in t for t in _texts(s))
    assert [x for x in fake.calls if x[0] == "tf_links"]
    assert action(client, owner, "admin.cc/session", "tf_delegate", params={"s": "16"}).status_code == 200


def _sheet_items(cmd) -> list[dict]:
    return [n for n in walk({"children": cmd["body"]}) if n.get("type") == "list_item"]


def test_new_chat_chips_before_first_message(client):
    """새 대화 첫 화면에도 입력창 아랫줄 칩(DV-608): 에이전트를 고르면 그 에이전트 칩으로 바뀌고, 고른 모델·노력·worktree는 첫 메시지에 실린다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    new = lambda: _screen(client, owner, "admin.cc/new", {"r": "1"}, "12").json()  # noqa: E731
    tools = new()["composer"]["tools"]
    assert [t["label"] for t in tools] == ["Opus 5.5 (1M) · 중간", "main"]  # Claude Code: 모델·노력(엔진이 배운 기본, LEADER-702·708) · 브랜치
    models = _sheet_items(tools[0]["action"])
    assert [m["headline"] for m in models][:5] == ["기본", "fable", "opus", "sonnet", "haiku"]  # fable은 기본 아래·opus 위(LEADER-1481)
    assert next(m for m in models if m["headline"] == "fable").get("supporting") == "가장 어렵고 긴 작업"
    act = lambda **a: action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args=a, form={"backend": "claude"})  # noqa: E731
    assert act(model="opus").json()["effects"] == [{"type": "reload"}]  # 쓰던 글을 지키는 다시 그리기
    act(effort="high")
    branch = new()["composer"]["tools"][1]
    wt = next(i for i in _sheet_items(branch["action"]) if i["headline"] == "새 worktree에서 시작")
    assert wt["action"]["args"] == {"wt": "1"}
    act(wt="1")
    assert [t["label"] for t in new()["composer"]["tools"]] == ["opus · 높음", "새 worktree"]
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "x", "backend": "claude"})
    assert ("create_session", 1, "x", [], {"model": "opus", "effort": "high", "worktree": True}) in fake.calls
    assert [t["label"] for t in new()["composer"]["tools"]] == ["Opus 5.5 (1M) · 중간", "main"]  # 보내면 처음으로
    # Codex로 바꾸면 Codex CLI 모델 목록 · 모델마다 노력 단계 · worktree는 첫 턴부터라 고르지 않는다
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "codex"})
    tools = new()["composer"]["tools"]
    assert [m["headline"] for m in _sheet_items(tools[0]["action"])][:3] == ["기본", "GPT-6.1-Sol", "GPT-6-Luna"]
    # 기본 = 엔진이 Codex 대화 기록에서 배운 모델 · 그 모델의 목록 기본 노력(LEADER-708)
    assert tools[0]["label"] == "GPT-6.1-Sol · 낮음"
    assert _sheet_items(tools[0]["action"])[0]["supporting"] == "지금 GPT-6.1-Sol · 노력 낮음"
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args={"model": "gpt-6-luna"}, form={"backend": "codex"})
    assert new()["composer"]["tools"][0]["label"] == "GPT-6-Luna · 중간"  # 모델마다 기본 노력이 다르다
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args={"model": "gpt-6.1-sol", "effort": "ultra"}, form={"backend": "codex"})
    tools = new()["composer"]["tools"]
    assert tools[0]["label"] == "GPT-6.1-Sol · ultra"
    luna = next(m for m in _sheet_items(tools[0]["action"]) if m["headline"] == "GPT-6-Luna")
    assert luna["action"]["args"] == {"model": "gpt-6-luna", "effort": ""}  # Luna는 ultra를 받지 않아 노력을 기본으로 함께
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "y", "backend": "codex"})
    assert ("create_session", 1, "y", [], {"backend": "codex", "model": "gpt-6.1-sol", "effort": "ultra"}) in fake.calls
    # Kimi Code(DV-654): 같은 바텀시트로 kimi 설정의 모델 별칭 · 노력 행 없음 · 고른 모델이 첫 메시지에 실린다
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "kimi"})
    tools = new()["composer"]["tools"]
    # 기본 = kimi 설정의 default_model과 그 모델이 늘 쓰는 노력(LEADER-708) · 노력은 못 고르고 보이기만
    items = _sheet_items(tools[0]["action"])
    assert tools[0]["label"] == "K2.8 Preview · 최대"
    assert [m["headline"] for m in items] == ["기본", "K2.8 Preview", "K2.7 Code Highspeed", "노력"]
    assert items[0]["supporting"] == "지금 K2.8 Preview · 노력 최대" and items[-1].get("action") is None
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args={"model": "kimi-code/kimi-for-coding-highspeed"}, form={"backend": "kimi"})
    tools = new()["composer"]["tools"]
    assert tools[0]["label"] == "K2.7 Code Highspeed · 노력 없음"  # 설정에 노력 단계가 없는 모델
    assert _sheet_items(tools[0]["action"])[-1]["trailing"]["text"] == "노력 없음"
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args={"model": "kimi-code/kimi-for-coding"}, form={"backend": "kimi"})
    assert new()["composer"]["tools"][0]["label"] == "K2.8 Preview · 최대"
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "k", "backend": "kimi"})
    assert ("create_session", 1, "k", [], {"backend": "kimi", "model": "kimi-code/kimi-for-coding"}) in fake.calls
    # grok은 고를 모델이 없어도 기본 모델·노력 칩(LEADER-708) · bash는 브랜치 칩만 · git 레포가 아니면 칩 없음
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "grok"})
    assert [t["label"] for t in new()["composer"]["tools"]] == ["grok-4.7 · 높음", "main"]
    # grok·Codex·OpenCode도 Claude Code와 같은 [새 worktree에서 시작] 선택 — 기본은 레포 폴더 지금 브랜치(LEADER-623)
    assert "새 worktree에서 시작" in [i["headline"] for i in _sheet_items(new()["composer"]["tools"][-1]["action"])]
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args={"wt": "1"}, form={"backend": "grok"})
    assert [t["label"] for t in new()["composer"]["tools"]] == ["grok-4.7 · 높음", "새 worktree"]
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "g", "backend": "grok"})
    assert ("create_session", 1, "g", [], {"backend": "grok", "worktree": True}) in fake.calls
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "bash"})
    assert "새 worktree에서 시작" not in [i["headline"] for i in _sheet_items(new()["composer"]["tools"][0]["action"])]
    # OpenCode는 대화 화면처럼 찾기가 있는 모델 고르기 화면 — 첫 메시지 전에 고른 모델이 첫 턴에 실린다(DV-614)
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "opencode"})
    chip = new()["composer"]["tools"][0]
    assert chip["label"] == "기본 모델" and chip["action"]["params"] == {"b": "opencode", "r": "1"}
    picked = action(client, owner, "admin.cc/models", "pick", params={"b": "opencode", "r": "1"}, args={"model": "qwen/qwen3-coder"}).json()["effects"]
    assert picked[0] == {"type": "back"} and len(picked) == 2  # 새 세션 화면으로 돌아가 쓰던 글을 그대로 둔다
    assert new()["composer"]["tools"][0]["label"] == "qwen3-coder"
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "z", "backend": "opencode"})
    assert ("create_session", 1, "z", [], {"backend": "opencode", "model": "qwen/qwen3-coder"}) in fake.calls
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "grok"})
    fake.git_ = {"git": False}
    assert [t["label"] for t in new()["composer"]["tools"]] == ["grok-4.7 · 높음"]  # 브랜치 칩만 빠진다
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "bash"})
    assert new()["composer"].get("tools") is None
    # 렌더러 11 이하 앱은 그대로(칩 없음)
    fake.git_ = {}
    assert _screen(client, owner, "admin.cc/new", {"r": "1"}, "11").json()["composer"].get("tools") is None


def test_branch_sheet_switch_worktree_and_strict(client):
    """대화 브랜치 칩(DV-608·LEADER-605): 지금 브랜치 · 새 worktree · 다른 브랜치(막힌 이유가 보임) · 항상 worktree(strict)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    chip = lambda sid: next(t for t in _screen(client, owner, "admin.cc/session", {"s": sid}, "21").json()["composer"]["tools"]  # noqa: E731
                            if t["label"].startswith(("main", "moonlet/", "fix/")))
    tools = lambda v: [t["label"] for t in _screen(client, owner, "admin.cc/session", {"s": "2"}, v).json()["composer"]["tools"]]  # noqa: E731
    # 모델 · 브랜치 — [tf에 맡기기] 칩은 없앴다(LEADER-625). 칩 둘은 옛 앱(첫 칩만 줄임)에도 그대로
    assert tools("21") == tools("20") == ["Opus 5.5 (1M) · 높음", "main"]
    c = chip("2")  # 레포 폴더 · 내 차례
    items = {i["headline"]: i for i in _sheet_items(c["action"])}
    assert items["새 worktree 만들기"]["action"]["args"] == {"op": "worktree"}
    assert items["fix/checklist-sort"]["action"]["args"] == {"op": "switch", "branch": "fix/checklist-sort"}
    assert items["main"].get("action") is None  # 지금 브랜치
    strict = items["항상 worktree에서 작업(strict)"]
    assert strict["action"]["args"] == {"r": 1, "on": "1"} and strict["action"]["confirm"]
    assert action(client, owner, "admin.cc/session", "git", params={"s": "2"}, args={"op": "switch", "branch": "fix/checklist-sort"}).status_code == 200
    assert ("git_op", 2, "switch", "fix/checklist-sort") in fake.calls
    assert action(client, owner, "admin.cc/session", "strict", params={"s": "2"}, args={"r": 1, "on": "1"}).status_code == 200
    assert ("set_strict", 1, True) in fake.calls
    # 커밋 안 한 변경이 있으면 전환 줄을 누를 수 없고 이유를 보인다
    fake.git_ = {"changes": 2}
    items = {i["headline"]: i for i in _sheet_items(chip("2")["action"])}
    assert items["fix/checklist-sort"].get("action") is None and "커밋하지 않은 변경 2개" in items["다른 브랜치로 전환"]["supporting"]
    # strict 레포: 칩에 표시 · 레포 폴더는 전환 막힘 · worktree 세션도 기본 브랜치로는 막힘(이유 글)
    fake.git_ = {"strict": True}
    assert chip("2")["label"] == "main · strict"
    items = {i["headline"]: i for i in _sheet_items(chip("2")["action"])}
    assert "레포 폴더의 브랜치는 바꾸지 않아요" in items["다른 브랜치로 전환"]["supporting"]
    items = {i["headline"]: i for i in _sheet_items(next(t for t in _screen(client, owner, "admin.cc/session", {"s": "3"}, "21").json()["composer"]["tools"]
                                                         if t["label"].startswith("moonlet/3"))["action"])}
    # 세션 3은 응답 중 — 전부 막힘
    assert "끝난 뒤에 바꿀 수 있어요" in items["다른 브랜치로 전환"]["supporting"]
    fake.git_ = {"strict": True}
    s2 = {**fake.session_git(2), "where": "worktree", "busy": False, "branch": "moonlet/3"}
    from moonlet_server.ui.screens.cc import branch_sheet
    items = {i["headline"]: i for i in _sheet_items(branch_sheet(s2, None, 1))}
    assert items["main"].get("action") is None and "기본 브랜치로는 바로 전환하지 않아요" in items["main"]["supporting"]
    assert items["fix/checklist-sort"]["action"]["args"] == {"op": "switch", "branch": "fix/checklist-sort"}
    assert items["항상 worktree에서 작업(strict)"]["action"]["args"]["on"] == "0"


def test_opencode_new_chip_and_session_screen(client):
    """OpenCode(DV-470, UP-197): 새 세션 칩(설명 줄 없음, DV-495) · 시작하면 backend만 싣는다(모델은 엔진 기본)
    · 세션 부제 'OpenCode · 자동 승인' · 입력창 칩은 OpenRouter 모델 → 모델 고르기 · [+] 시트는 엔진을 보여 주기만(바꾸기 없음)
    · tf 연결 있음(DV-618, [tf에 맡기기] 칩은 없음 — LEADER-625) · 첨부는 됨 · 모델 고르기에서 고르면 그 세션 PATCH."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    new = _screen(client, owner, "admin.cc/new", {"r": "1"}, "12").json()
    chips_ = next(n for n in walk(new) if n.get("type") == "chips")
    assert "opencode" in [o["value"] for o in chips_["options"]] and not any(t.startswith("OpenCode:") for t in _texts(new))
    action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1}, form={"text": "x", "backend": "opencode"})
    assert ("create_session", 1, "x", [], {"backend": "opencode"}) in fake.calls
    s = _screen(client, owner, "admin.cc/session", {"s": "17"}, "12").json()
    assert "OpenCode · 자동 승인" in s["subtitle"]
    c = s["composer"]
    assert [t["label"] for t in c["tools"]] == ["qwen3-coder", "moonlet/17"]
    chip = c["tools"][0]
    assert chip["label"] == "qwen3-coder" and chip["action"] == {"type": "navigate", "route": "admin.cc/models",
                                                                   "params": {"b": "opencode", "s": "17"}}
    assert c.get("attach") is not None and "tf에 맡기기" not in _texts(s)
    # [+] 시트: 엔진은 보여 주기만(바꾸기는 새 세션 화면에서만, Leader 결정) · 작업 위치. 모델은 입력창 칩에만(LEADER-506)
    assert [(n["headline"], n.get("supporting"), n.get("action")) for box in c["menu"] for n in box["children"]] == [
        ("엔진", "OpenCode · 자동 승인", None), ("작업 위치", "worktree · moonlet/17", None)]
    assert [x for x in fake.calls if x[0] == "tf_links"]
    action(client, owner, "admin.cc/models", "pick", params={"s": "17", "b": "opencode"}, args={"model": "deepseek/deepseek-chat"})
    assert ("set_options", 17, {"model": "deepseek/deepseek-chat"}) in fake.calls
    old = _screen(client, owner, "admin.cc/session", {"s": "17"}, "10").json()  # 렌더러 10~11 머리 줄
    assert "OpenCode · 모델 qwen3-coder" in _texts(old)
    assert any(n.get("label") == "모델 바꾸기" and n["action"]["route"] == "admin.cc/models" for n in walk(old) if n.get("type") == "button")


def test_file_download_headers_sandbox_html_svg(client, monkeypatch):
    """#823: 세션이 쓴 HTML·SVG를 [받기]로 열어도 스크립트가 돌지 않게 CSP sandbox. 미리보기·받기 방식(inline/attachment)은 그대로."""
    import httpx

    from moonlet_server.routers import cc as cc_router

    login(client, OWNER)
    with open(client.app.state.cc.token_file, "w") as f:
        f.write("x" * 32)
    real = httpx.AsyncClient
    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=httpx.ByteStream(b"<svg onload=alert(1)>")))
    monkeypatch.setattr(cc_router.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))
    secret = client.app.state.settings.jwt_secret
    with client.app.state.db.open() as db:
        owner_id = db.scalars(select(User.id).where(User.email == OWNER)).one()

    def get(path):
        r = client.get(file_link(secret, owner_id, 3, path))
        assert r.status_code == 200, r.text
        return r.headers

    for path, mime, disposition, csp in [
        ("/r/report.html", "text/html", "inline", "sandbox"),
        ("/r/logo.svg", "image/svg+xml", "inline", "sandbox"),
        ("/r/out.txt", "text/plain", "inline", "sandbox"),
        ("/r/shot.png", "image/png", "inline", "sandbox"),
        ("/r/data.json", "application/json", "inline", "sandbox"),
        ("/r/doc.pdf", "application/pdf", "inline", None),  # 브라우저 PDF 보기는 sandbox 문서에서 안 열린다
        ("/r/app.zip", "application/zip", "attachment", "sandbox"),
    ]:
        h = get(path)
        assert h["content-type"].startswith(mime), path
        assert h["content-disposition"].startswith(disposition), path
        assert h.get("content-security-policy") == csp, path
        assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer", path


def test_file_link_expiry_and_signature():
    secret = "s" * 40
    url = file_link(secret, 1, 3, "/r/out.txt", now=1000.0)
    q = dict(parse_qsl(url.split("?", 1)[1]))
    args = (secret, 1, 3, "/r/out.txt", int(q["exp"]), q["sig"])
    assert check_link(*args, now=1000.0)
    assert int(q["exp"]) - 1000 <= 600  # 10분 안
    assert not check_link(*args, now=int(q["exp"]) + 1)  # 만료
    assert not check_link(secret, 1, 3, "/etc/passwd", int(q["exp"]), q["sig"], now=1000.0)  # 경로를 바꾸면 서명이 안 맞음
    assert not check_link(secret, 2, 3, "/r/out.txt", int(q["exp"]), q["sig"], now=1000.0)  # 다른 사람


def test_notice_push_turn_end_and_ask_to_owner_android_only(client):
    """턴 끝·질문 → 집주인 안드로이드에만 type=notice(누르면 그 세션 화면). 다른 이벤트·다른 사람에게는 안 감."""
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    for who, device_id, platform in [(owner, "android-0001", "android"), (owner, "desktop-0001", "desktop"),
                                     (family, "android-0002", "android")]:
        body = {"device_id": device_id, "platform": platform, "push_token": f"tok-{device_id}"}
        assert client.put("/api/devices", json=body, headers=who).status_code == 204
    push, hub = _FakePush(), _Hub()
    w = CcWatcher(client.app.state.settings, client.app.state.db, hub, push)
    w.handle({"type": "event", "seq": 1, "session": 7, "kind": "text", "data": {"text": "중간 글"}})
    w.handle({"type": "event", "seq": 2, "session": 7, "kind": "turn_end",
              "data": {"status": "ok", "result": "\n고쳤어요. 시험 통과\n둘째 줄"}})
    w.handle({"type": "event", "seq": 3, "session": 8, "kind": "ask",
              "data": {"ask": 4, "kind": "permission", "tool": "Write", "summary": "/r/.claude/x"}})
    client.portal.call(w.flush)
    assert [t for t, _ in push.sent] == ["tok-android-0001", "tok-android-0001"]
    done, ask = (d for _, d in push.sent)
    assert done == {"type": "notice", "title": "그리핀: 턴이 끝났어요", "body": "고쳤어요. 시험 통과", "menu": "admin.cc",
                    "route": "admin.cc/session", "params": '{"s": 7}', "tag": "cc:7"}
    assert ask["title"] == "그리핀: 도구를 써도 될지 물어요" and ask["body"] == "Write /r/.claude/x" and ask["tag"] == "cc:8"
    push.sent.clear()
    w.handle({"type": "event", "seq": 4, "session": 7, "kind": "state", "data": {"status": "idle"}})
    client.portal.call(w.flush)
    assert push.sent == []
    assert notice_payload({"kind": "turn_end", "session": 1, "data": {"status": "error", "error": "boom"}})["title"] == "그리핀: 턴이 실패했어요"
    assert notice_payload({"kind": "ask", "session": 1, "data": {"kind": "choice", "question": "사과? 배?"}})["body"] == "사과? 배?"
    # bash의 짧은 명령(30초 안)은 푸시하지 않는다 — 오래 걸린 명령만(AR-34 4.5)
    assert notice_payload({"kind": "turn_end", "session": 1, "data": {"status": "ok", "result": "x", "notify": False}}) is None
    assert notice_payload({"kind": "turn_end", "session": 1, "data": {"status": "ok", "result": "x", "notify": True}})["body"] == "x"


def test_notify_skill_pushes_to_owner_and_skips_that_turn_end(client):
    """DV-697: 세션이 moonlet-notify로 남긴 줄(notice + push) → 집주인 안드로이드에만 그 글 그대로(누르면 그 세션).
    알림마다 tag가 달라 서로·턴 끝 알림을 덮지 않고, 알림을 보낸 턴의 턴 끝 알림은 보내지 않는다(실패는 보냄)."""
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    for who, device_id, platform in [(owner, "android-0001", "android"), (owner, "ios-0001", "ios"), (family, "android-0002", "android")]:
        body = {"device_id": device_id, "platform": platform, "push_token": f"tok-{device_id}"}
        assert client.put("/api/devices", json=body, headers=who).status_code == 204
    push, hub = _FakePush(), _Hub()
    board = NoticeBoard(client.app.state.db, push)
    w = CcWatcher(client.app.state.settings, client.app.state.db, hub, push, notices=board)
    joke = {"title": "농담 하나", "body": "왜 개발자는 바다에 안 갈까요?\n버그가 무서워서요."}
    w.handle({"type": "event", "seq": 10, "session": 7, "turn": 3, "kind": "notice", "data": {"text": "…", "push": joke}})
    w.handle({"type": "event", "seq": 11, "session": 7, "turn": 3, "kind": "notice", "data": {"text": "그냥 안내"}})
    w.handle({"type": "event", "seq": 12, "session": 7, "turn": 3, "kind": "turn_end", "data": {"status": "ok", "result": "보냈어요"}})
    client.portal.call(w.flush)
    assert [(t, _unmarked(d)) for t, d in push.sent] == [("tok-android-0001", {
        "type": "notice", "title": "농담 하나", "body": "왜 개발자는 바다에 안 갈까요? 버그가 무서워서요.", "menu": "admin.cc",
        "route": "admin.cc/session", "params": '{"s": 7}', "tag": "cc:7:notify:10"})]
    push.sent.clear()
    # 두 번 보내면 두 알림, 다음 턴(알림 없음)의 턴 끝은 평소처럼, 알림 뒤 실패한 턴은 실패 알림이 간다
    w.handle({"type": "event", "seq": 20, "session": 7, "turn": 4, "kind": "notice", "data": {"push": {"title": "", "body": "하나"}}})
    w.handle({"type": "event", "seq": 21, "session": 7, "turn": 4, "kind": "notice", "data": {"push": {"title": "", "body": "둘"}}})
    w.handle({"type": "event", "seq": 22, "session": 7, "turn": 4, "kind": "turn_end", "data": {"status": "error", "error": "boom"}})
    w.handle({"type": "event", "seq": 23, "session": 8, "turn": 5, "kind": "turn_end", "data": {"status": "ok", "result": "끝"}})
    client.portal.call(w.flush)
    assert sorted((d["tag"], d["title"], d["body"]) for _, d in push.sent) == [
        ("cc:7", "그리핀: 턴이 실패했어요", "boom"), ("cc:7:notify:20", "그리핀 알림", "하나"),
        ("cc:7:notify:21", "그리핀 알림", "둘"), ("cc:8", "그리핀: 턴이 끝났어요", "끝")]
    assert {t for t, _ in push.sent} == {"tok-android-0001"}
    # 집주인이 그 세션을 열면 보낸 알림도 지워진다(같은 화면을 가리킴)
    owner_id = client.app.state.db.open().scalar(select(User.id).where(User.email == OWNER))
    assert board.matches(owner_id, "admin.cc/session", {"s": "7"}) == ["cc:7", "cc:7:notify:10", "cc:7:notify:20", "cc:7:notify:21"]


def test_notice_cleared_on_all_devices_when_session_opened(client):
    """그리핀 알림(cc:7)은 집주인이 아무 기기(여기선 데스크톱)에서 그 세션을 열면 안드로이드 기기 모두에서 지워진다
    (notice_clear, LEADER-512). 다른 세션·두 번째 열기는 지우기를 보내지 않는다. 푸시는 화면 갱신보다 먼저 간다."""
    owner = login(client, OWNER)
    for device_id in ("android-0001", "android-0003"):
        body = {"device_id": device_id, "platform": "android", "push_token": f"tok-{device_id}"}
        assert client.put("/api/devices", json=body, headers=owner).status_code == 204
    push, hub = _FakePush(), _Hub()
    order = []
    push.on_send = lambda: order.append("push")
    hub.on_broadcast = lambda: order.append("ui")
    board = client.app.state.notices = NoticeBoard(client.app.state.db, push)
    client.app.state.cc = FakeEngine()
    w = CcWatcher(client.app.state.settings, client.app.state.db, hub, push, notices=board)
    w.handle({"type": "event", "seq": 1, "session": 7, "kind": "turn_end", "data": {"status": "ok", "result": "끝"}})
    client.portal.call(w.flush)
    assert order == ["push", "push", "ui"]
    push.sent.clear()
    assert _screen(client, owner, "admin.cc/session", {"s": "8"}).status_code == 200
    assert push.sent == []  # 다른 세션
    assert _screen(client, owner, "admin.cc/session", {"s": "7", "pages": "2"}).status_code == 200
    client.portal.call(board.push.drain)
    assert sorted((t, _unmarked(d)) for t, d in push.sent) == [("tok-android-0001", {"type": "notice_clear", "tag": "cc:7"}),
                                                              ("tok-android-0003", {"type": "notice_clear", "tag": "cc:7"})]
    # 다른 기기도 놓친 지우기를 조회로 맞춘다 — 읽음 표지(#589)
    assert [(s["tag"], s["state"]) for s in client.get("/api/notices", headers=owner).json()] == [("cc:7", "read")]
    push.sent.clear()
    assert _screen(client, owner, "admin.cc/session", {"s": "7"}).status_code == 200
    assert push.sent == []  # 이미 지움


def test_notice_cleared_when_linked_tf_decision_answered(client):
    """그리핀 대화로 넘긴 tf 결정 요청이 답해지면(inbox에서 빠짐) 그 대화의 알림도 지운다. 답하지 않은 티켓은 그대로."""
    owner = login(client, OWNER)
    body = {"device_id": "android-0001", "platform": "android", "push_token": "tok-a"}
    assert client.put("/api/devices", json=body, headers=owner).status_code == 204
    push = _FakePush()
    board = NoticeBoard(client.app.state.db, push)
    owner_id = client.app.state.db.open().scalar(select(User.id).where(User.email == OWNER))
    board.record(notice_payload({"kind": "turn_end", "session": 5, "data": {"status": "ok", "result": "x"}}), {owner_id})
    board.link_tickets(["UP-1"], "cc:5")
    client.portal.call(board.resolve_tickets, ["UP-2"])
    assert push.sent == []
    client.portal.call(board.resolve_tickets, ["UP-1"])
    client.portal.call(board.push.drain)  # 지우기는 푸시 줄에서 뒤에 간다(#587)
    assert [(t, _unmarked(d)) for t, d in push.sent] == [("tok-a", {"type": "notice_clear", "tag": "cc:5"})]


def _unmarked(payload: dict) -> dict:
    """순서 표지(rev·expires, #589)를 뺀 푸시 — 표지는 test_notices.py가 본다."""
    assert payload["rev"].isdigit() and payload["expires"].isdigit()
    return {k: v for k, v in payload.items() if k not in ("rev", "expires")}


class _FakePush:
    def __init__(self):
        self.sent = []
        self.on_send = lambda: None

    async def send(self, token, data):
        self.on_send()
        self.sent.append((token, data))
        return "sent"


class _Hub:
    def __init__(self):
        self.sent: list[tuple[list[str], set | None]] = []
        self.on_broadcast = lambda: None

    async def broadcast(self, payload, user_ids=None):
        if payload["type"] != "ui":  # 새 앱 저장소의 cc 이벤트(DV-928)는 test_cc_store.py가 본다
            return
        self.on_broadcast()
        self.sent.append((payload["topics"], user_ids))


def test_engine_only_restart_with_real_engine(cfg, tmp_path):
    """LEADER-636 재현: 앱 서버는 그대로, 진짜 세션 엔진만 턴이 도는 중에 멈췄다 같은 포트로 다시 뜬다.
    멈춘 동안: 대화가 '꺼져 있어요'로 바뀌지 않고 '다시 연결 중'. 다시 뜬 뒤: 서버가 놓친 이벤트를 받아 화면을 갱신하고,
    턴은 '끊김'(엔진 안내 줄)으로 — 연결 복구 중과 구분된다. 대화 줄은 겹치지 않는다."""
    first = EngineRunner(cfg)
    port = first.cfg.port
    token_file = tmp_path / "cc.token"
    token_file.write_text(TOKEN + "\n")
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        cc_engine_url=f"http://127.0.0.1:{port}", cc_token_file=str(token_file), cc_watch=False,
    )
    second = None
    try:
        with TestClient(create_app(settings, FakeGoogle())) as c:
            owner = login(c, OWNER)
            hub = _Hub()
            watcher = CcWatcher(settings, c.app.state.db, hub, retry_seconds=0.2, flush_seconds=0.2)

            async def start():
                watcher.start()

            c.portal.call(start)
            repo = git_repo(tmp_path / "work/demo")
            assert action(c, owner, "admin.cc/repos", "add", form={"path": str(repo), "name": "demo"}).status_code == 200
            r = action(c, owner, "admin.cc/new", "start", form={"repo": "1", "text": "#slow 오래 걸리는 일"})
            sid = int(r.json()["effects"][-1]["params"]["s"])
            first.wait(lambda: any(e["kind"] == "text" for e in first.events(sid)), what="턴 시작")
            page = lambda: _screen(c, owner, "admin.cc/session", {"s": str(sid)}, "21").json()  # noqa: E731
            before = page()
            assert before["subtitle"].startswith("실행 중") and "천천히 하는 중" in _texts(before)

            first.stop()  # 엔진만 멈춤(launchctl kickstart -k 사이) — 앱 서버 c는 그대로
            during = page()
            texts = _texts(during)
            assert "세션 엔진이 꺼져 있어요" not in texts and "천천히 하는 중" in texts
            assert during["subtitle"].startswith("다시 연결 중") and during["refresh"] == 3 and RECONNECTING in texts

            hub.sent.clear()
            second = EngineRunner(cfg, port=port)  # 같은 DB·같은 포트로 다시 뜸 → recover()가 돌던 턴을 끊김으로
            topic = session_topic(sid)
            second.wait(lambda: any(topic in topics for topics, _ in hub.sent), what="엔진이 다시 뜬 뒤 화면 갱신 알림")
            after = page()
            texts = _texts(after)
            assert after["subtitle"].startswith("끊김")
            assert any("엔진이 다시 시작돼 이 턴이 끊겼어요" in t for t in texts)
            assert RECONNECTING not in texts
            assert texts.count("#slow 오래 걸리는 일") == 1 and texts.count("천천히 하는 중") == 1  # 놓친 것만 더해지고 겹치지 않는다
            keys = [n.get("key") for n in after["body"] if n.get("key")]
            assert len(keys) == len(set(keys))
            c.portal.call(watcher.close)
    finally:
        (second or first).stop()


def test_end_to_end_with_real_engine(cfg, tmp_path):
    """진짜 엔진(가짜 claude) ↔ 서버 화면·액션 ↔ 이벤트 이어 받기."""
    eng = EngineRunner(cfg)
    token_file = tmp_path / "cc.token"
    token_file.write_text(TOKEN + "\n")
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        cc_engine_url=f"http://127.0.0.1:{eng.cfg.port}", cc_token_file=str(token_file), cc_watch=False,
    )
    try:
        with TestClient(create_app(settings, FakeGoogle())) as c:
            owner = login(c, OWNER)
            hub = _Hub()
            watcher = CcWatcher(settings, c.app.state.db, hub, retry_seconds=0.2, flush_seconds=0.2)

            async def start():
                watcher.start()

            c.portal.call(start)
            repo = git_repo(tmp_path / "work/demo")
            assert action(c, owner, "admin.cc/repos", "add", form={"path": str(repo), "name": "demo"}).status_code == 200
            new = _screen(c, owner, "admin.cc/new").json()
            chip = next(n for n in walk(new) if n.get("type") == "chips")
            assert chip["options"] == [{"value": "1", "label": "demo"}]
            r = action(c, owner, "admin.cc/new", "start", form={"repo": "1", "text": "#tool 읽어 줘"})
            sid = int(r.json()["effects"][-1]["params"]["s"])
            eng.wait_idle(sid)
            page = _screen(c, owner, "admin.cc/session", {"s": str(sid)}).json()
            assert "README를 읽었어요" in _texts(page)
            assert action(c, owner, "admin.cc/session", "send", params={"s": str(sid)}, form={"msg": "이어서"}).status_code == 200
            eng.wait_idle(sid)
            assert "받은 글: 이어서" in _texts(_screen(c, owner, "admin.cc/session", {"s": str(sid)}).json())

            # P3: 파일을 붙여 보냄 → 엔진이 업로드 폴더에 두고 턴에 경로를 알림 → Claude가 쓴 파일을 서명 링크로 받음
            data = base64.b64encode(b"hello file").decode()
            r = action(c, owner, "admin.cc/session", "send", params={"s": str(sid)},
                       form={"msg": "#attach 대문자로", "files": [{"name": "메모 1.txt", "mime": "text/plain", "data": data}]})
            assert r.status_code == 200, r.text
            eng.wait_idle(sid)
            assert (repo / "out.txt").read_text() == "HELLO FILE"
            page12 = _screen(c, owner, "admin.cc/session", {"s": str(sid)}).json()  # 12: 말풍선 안 파일 칩(누르면 받기)
            chip = next(n for n in walk(page12) if n.get("type") == "row" and n.get("click") and "메모 1.txt" in _texts(n))
            assert c.get(chip["click"]["url"]).content == b"hello file"
            page = _screen11(c, owner, "admin.cc/session", {"s": str(sid)}).json()
            assert "📎 메모 1.txt" in _texts(page) and "올린 파일 1개를 읽고 out.txt를 만들었어요" in _texts(page)
            urls = [n["action"]["url"] for n in walk(page) if n.get("type") == "button" and n["label"] == "받기"]
            assert len(urls) == 2
            got = c.get(urls[-1])  # Claude가 쓴 out.txt — 로그인 헤더 없이 서명만으로
            assert got.status_code == 200 and got.content == b"HELLO FILE"
            assert got.headers["cache-control"] == "private, no-store" and got.headers["content-type"].startswith("text/plain")
            assert c.get(urls[0]).content == b"hello file"  # 올린 파일
            assert c.get(urls[-1].replace("sig=", "sig=0")).status_code == 403
            q = dict(parse_qsl(urls[-1].split("?", 1)[1]))
            secret = c.app.state.settings.jwt_secret
            outside = file_link(secret, 1, sid, str(tmp_path / "token"))  # 서명이 맞아도 세션 폴더 밖은 엔진이 거절
            assert c.get(outside).status_code == 403
            c.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
            login(c, FAMILY)
            with c.app.state.db.open() as db:
                family_id = db.scalars(select(User.id).where(User.email == FAMILY)).one()
            assert c.get(file_link(secret, family_id, sid, q["p"])).status_code == 403  # 집주인만

            # DV-432: 새 세션 화면에서 파일 하나를 맡기고(upload) 글 없이 그 파일만으로 시작 → 새 세션 폴더로 옮겨진다
            r = action(c, owner, "admin.cc/new", "upload", params={"r": "1"},
                       form={"files": [{"name": "견적서.txt", "mime": "text/plain", "data": data}]})
            fid = r.json()["effects"][0]["file_id"]
            r = action(c, owner, "admin.cc/new", "start", params={"r": "1"}, args={"r": 1},
                       form={"text": "", "files": [{"name": "견적서.txt", "mime": "text/plain", "file_id": fid}]})
            assert r.status_code == 200, r.text
            sid2 = int(r.json()["effects"][-1]["params"]["s"])
            eng.wait_idle(sid2)
            first = next(e for e in c.app.state.cc.events(sid2, 30) if e["kind"] == "user")
            assert first["data"]["text"] == "" and first["data"]["files"][0]["name"] == "견적서.txt"
            assert open(first["data"]["files"][0]["path"], "rb").read() == b"hello file"
            assert c.app.state.cc.session(sid2)["session"]["title"] == "견적서.txt"

            owner_ids = {1}
            eng.wait(lambda: any(session_topic(sid) in t for t, _ in hub.sent), what="세션 주제 갱신")
            assert TOPIC in hub.sent[0][0]  # 처음 붙을 때 목록 전체 갱신
            assert all(ids == owner_ids for _, ids in hub.sent)  # 집주인 기기에만
            assert watcher.last and watcher.last > 0
            c.portal.call(watcher.close)

            home = _screen(c, owner, "admin.cc").json()  # 1단계: 레포 하나, 열린 세션 둘
            rows = lambda page: [(n["headline"], n["supporting"][:8]) for n in walk(page) if n.get("type") == "list_item"]  # noqa: E731
            # 끝났는데 아직 안 연 대화는 '답을 기다려요'에 '새 답'으로(LEADER-653) — 열면 엔진의 안 읽음이 지워져 빠진다
            assert rows(home) == [("견적서.txt", "demo"), ("demo", "열린 세션 2개")]
            _screen(c, owner, "admin.cc/session", {"s": str(sid2)}, "12")
            home = _screen(c, owner, "admin.cc").json()
            assert rows(home) == [("demo", "열린 세션 2개")]
            # OpenRouter 채팅(엔진 backend 표, DV-443)·예약 작업(DV-544)은 상단 바 [+] 옆 아이콘(집주인 지시 LEADER-651)
            assert [n["description"] for n in home["actions"]] == ["OpenRouter 채팅", "예약 작업", "레포 추가·관리"]
            listing = _screen11(c, owner, "admin.cc/repo", {"r": "1"}).json()
            assert [n["headline"] for n in walk(listing) if n.get("type") == "list_item"] == ["견적서.txt", "#tool 읽어 줘"]
            # 진짜 엔진(예약 API 있음, 예약·보관 없음)에서도 상단 바 [예약 작업]·[보관함](LEADER-599)
            assert [n["description"] for n in listing["actions"]] == ["예약 작업", "보관함"]
            # 보관(DV-437): 목록 [⋮] → 메뉴 [보관하기](worktree 없음 = 확인 한 번) → 상단 바 [보관함] → 다시 시작
            row_ = next(n for n in walk(listing) if n.get("type") == "list_item" and n["headline"] == "#tool 읽어 줘")
            assert row_["trailing"]["action"] == {"type": "navigate", "route": "admin.cc/menu", "params": {"s": str(sid)}}
            assert row_["leading"]["description"] == "끝남"  # 진짜 엔진: 위에서 대화를 열어 봐서 안 읽음이 지워졌다(LEADER-581)
            # 밀어 보관(DV-484) → 목록에서 빠짐 → 알림의 [되돌리기]로 다시 열린 목록에
            r = action(c, owner, "admin.cc/repo", "archive", params={"r": "1"}, args=row_["swipe"]["action"]["args"])
            undo = r.json()["effects"][0]["action"]["command"]
            assert eng.session(sid)["session"]["status"] == "closed"
            listing = _screen(c, owner, "admin.cc/repo", {"r": "1"}).json()
            assert "#tool 읽어 줘" not in [n["headline"] for n in walk(listing) if n.get("type") == "list_item"]
            assert action(c, owner, "admin.cc/repo", undo["name"], params={"r": "1"}, args=undo["args"]).status_code == 200
            assert eng.session(sid)["session"]["status"] == "idle"
            menu = _screen(c, owner, "admin.cc/menu", {"s": str(sid)}).json()
            items = {n["headline"]: n["action"] for n in walk(menu) if n.get("type") == "list_item"}
            assert items["대화 링크 복사"] == {"type": "copy", "text": f"moonlet://griffin/{sid}", "message": "대화 링크를 복사했어요"}
            # 그 링크(경로형, LEADER-661)를 옛 앱처럼 route로 보내도 같은 대화 화면 — 옛 주소의 route·params도 그대로
            for route, params in ((f"griffin/{sid}", {}), ("admin.cc/session", {"s": str(sid)})):
                page = _screen(c, owner, route, params).json()
                assert (page["route"], page["params"]) == ("admin.cc/session", {"s": str(sid)}), route
            assert items["보관하기"]["name"] == "archive" and items["보관하기"]["confirm"]
            r = action(c, owner, "admin.cc/menu", "archive", params={"s": str(sid)}, args=items["보관하기"]["args"])
            effects = r.json()["effects"]
            assert effects[0] == {"type": "back"} and effects[1]["message"] == "보관했어요"
            assert effects[1]["action"] == {"label": "되돌리기", "command": {"type": "call", "name": "reopen", "args": {"s": sid}}}
            listing = _screen11(c, owner, "admin.cc/repo", {"r": "1"}).json()
            assert "#tool 읽어 줘" not in [n["headline"] for n in walk(listing) if n.get("type") == "list_item"]
            box = next(n for n in listing["actions"] if n["description"] == "보관함")
            assert box["action"] == {"type": "navigate", "route": "admin.cc/archive", "params": {"r": "1"}}
            archived = _screen11(c, owner, "admin.cc/archive").json()
            assert [n["headline"] for n in walk(archived) if n.get("type") == "list_item"] == ["#tool 읽어 줘"]
            page = _screen(c, owner, "admin.cc/session", {"s": str(sid)}).json()  # 보관해도 대화는 그대로 보인다
            assert "README를 읽었어요" in _texts(page) and "받은 글: 이어서" in _texts(page) and page["composer"]["disabled"]
            # 알림의 [되돌리기]는 목록에서 부른다
            assert action(c, owner, "admin.cc", "reopen", args={"s": sid}).json()["effects"] == [{"type": "toast", "message": "보관을 되돌렸어요"}]
            assert eng.session(sid)["session"]["status"] == "idle"
            assert action(c, owner, "admin.cc/session", "archive", params={"s": str(sid)}).status_code == 200
            assert action(c, owner, "admin.cc/session", "reopen", params={"s": str(sid)}).status_code == 200
            assert action(c, owner, "admin.cc/session", "send", params={"s": str(sid)}, form={"msg": "다시 왔어"}).status_code == 200
            eng.wait_idle(sid)
            reply = _texts(_screen(c, owner, "admin.cc/session", {"s": str(sid)}).json())
            at = next(i for i, t in enumerate(reply) if t.startswith("받은 글: (Moonlet 안내) 집주인이 보관했던 이 대화를 다시 열었다"))
            assert reply[at + 1] == "다시 왔어"  # 안내 문단 뒤에 보낸 글(답 본문은 문단마다 따로 그린다)
    finally:
        eng.stop()


def test_folder_repo_screens_with_real_engine(cfg, tmp_path):
    """git이 아닌 폴더(LEADER-559): 레포 관리에 'git 없음' · 세션 [+]의 작업 위치 · [보관]은 worktree 화면 없이 확인 한 번."""
    eng = EngineRunner(cfg)
    token_file = tmp_path / "cc.token"
    token_file.write_text(TOKEN + "\n")
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        cc_engine_url=f"http://127.0.0.1:{eng.cfg.port}", cc_token_file=str(token_file), cc_watch=False,
    )
    try:
        with TestClient(create_app(settings, FakeGoogle())) as c:
            owner = login(c, OWNER)
            folder = tmp_path / "work/notes"
            folder.mkdir(parents=True)
            assert action(c, owner, "admin.cc/repos", "add", form={"path": str(folder)}).status_code == 200
            assert f"{folder} · git 없음" in [n.get("supporting") for n in walk(_screen(c, owner, "admin.cc/repos").json())]
            r = action(c, owner, "admin.cc/new", "start", form={"repo": "1", "text": "#write"})
            sid = int(r.json()["effects"][-1]["params"]["s"])
            eng.wait_idle(sid)
            assert (folder / "note.txt").read_text() == "hello"
            page = _screen(c, owner, "admin.cc/session", {"s": str(sid)}, "12").json()
            where = [n for box in page["composer"]["menu"] for n in box["children"]][0]
            assert where["headline"] == "작업 위치" and where["supporting"] == "폴더에 바로(git 없음)"
            menu = json.dumps(page, ensure_ascii=False)
            assert "admin.cc/close" not in menu  # worktree가 없으니 남기기·지우기 화면 대신 확인 한 번
    finally:
        eng.stop()


def _engine_app(cfg, tmp_path):
    eng = EngineRunner(cfg)
    token_file = tmp_path / "cc.token"
    token_file.write_text(TOKEN + "\n")
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"), tf_watch=False,
        cc_engine_url=f"http://127.0.0.1:{eng.cfg.port}", cc_token_file=str(token_file), cc_watch=False,
    )
    return eng, settings


def _chips(page, id_):
    return next(n for n in walk(page) if n.get("type") == "chips" and n["id"] == id_)


def test_schedule_screens_with_real_engine(cfg, tmp_path):
    """DV-544 예약 작업 화면: 빈 상태 → [+]의 '이 프롬프트를 예약으로' → 프리셋 칩마다 다음 실행 미리보기·잦으면 경고 → 저장 →
    목록(Claude가 대화에서 만든 것도) → 일시정지·지금 한 번 → 예약이 연 세션에서 원래 예약으로 → 고치기 → 지우기."""
    from test_ccengine import _cc
    eng, settings = _engine_app(cfg, tmp_path)
    try:
        with TestClient(create_app(settings, FakeGoogle())) as c:
            owner = login(c, OWNER)
            repo = git_repo(tmp_path / "work/demo")
            assert action(c, owner, "admin.cc/repos", "add", form={"path": str(repo), "name": "demo"}).status_code == 200
            home = _screen(c, owner, "admin.cc").json()
            entry = next(a for a in home["actions"] if a.get("description") == "예약 작업")  # 상단 바 시계(LEADER-651)
            assert entry["action"] == {"type": "navigate", "route": "admin.cc/schedules", "params": {}}
            empty = _screen(c, owner, "admin.cc/schedules").json()
            assert "예약 작업이 없어요" in _texts(empty)
            # 새 세션 [+] → 쓴 글을 들고 예약 만들기로
            new = _screen(c, owner, "admin.cc/new", {"r": "1"}).json()
            quick = [n for box in new["composer"]["menu"] for n in box["children"]][0]
            assert quick["headline"] == "이 프롬프트를 예약으로"
            eff = action(c, owner, "admin.cc/new", quick["action"]["name"], params={"r": "1"}, args=quick["action"]["args"],
                         form={"text": "#text 어제 커밋 요약"}).json()["effects"]
            assert eff[-1] == {"type": "navigate", "route": "admin.cc/schedule/edit", "params": {"r": "1", "p": "#text 어제 커밋 요약"}}
            params = eff[-1]["params"]
            form_page = _screen(c, owner, "admin.cc/schedule/edit", params).json()
            assert next(n for n in walk(form_page) if n.get("id") == "prompt")["value"] == "#text 어제 커밋 요약"
            assert _chips(form_page, "kind")["value"] == "daily" and any(t.startswith("다음 실행: ") for t in _texts(form_page))
            assert "매일 09:00" in _texts(form_page)
            # 칩을 누르면(preview) 그 값으로 다시 그린다: 평일 08:20 / 매주 월·금 / 15분마다(경고)
            form = {"name": "아침 요약", "prompt": "#text 어제 커밋 요약", "kind": "weekdays", "ampm": "am", "h12": "8", "minute": "20",
                    "model": "", "effort": "high"}
            page = action(c, owner, "admin.cc/schedule/edit", "preview", params=params, form=form).json()["effects"][0]["screen"]
            assert "평일 08:20" in _texts(page) and _chips(page, "effort")["value"] == "high"
            nxt = next(t for t in _texts(page) if t.startswith("다음 실행: "))
            assert nxt.count("08:20") == 3 and "(토)" not in nxt and "(일)" not in nxt
            page = action(c, owner, "admin.cc/schedule/edit", "preview", params=params,
                          form={**form, "kind": "weekly", "days": ["5", "1"]}).json()["effects"][0]["screen"]
            assert "매주 월·금 08:20" in _texts(page) and _chips(page, "days")["multi"] is True
            page = action(c, owner, "admin.cc/schedule/edit", "preview", params=params,
                          form={**form, "kind": "minutes", "every_m": "15"}).json()["effects"][0]["screen"]
            assert "15분마다" in _texts(page) and any("30분보다 잦은 예약" in t for t in _texts(page))
            assert not any(n.get("id") == "h12" for n in walk(page))  # N분마다는 시각 칩이 없다
            page = action(c, owner, "admin.cc/schedule/edit", "preview", params=params,
                          form={**form, "kind": "cron", "cron": "0 9 * *"}).json()["effects"][0]["screen"]
            assert any("5칸" in t for t in _texts(page))
            eff = action(c, owner, "admin.cc/schedule/edit", "save", params=params, form=form).json()["effects"]
            sc_id = int(eff[1]["params"]["id"])
            assert eff[1]["route"] == "admin.cc/schedule" and eff[2]["message"] == "예약을 만들었어요 · 평일 08:20"
            # 그리핀 대화에서 Claude가 만든 예약도 같은 목록에
            sid = int(action(c, owner, "admin.cc/new", "start", form={"repo": "1", "text": "#text 시작"}).json()["effects"][-1]["params"]["s"])
            eng.wait_idle(sid)
            assert _cc(eng, sid, "schedule add --cron '0 */2 * * *' --name 점검 --prompt '#text 점검'")[0] == 0
            listed = _screen(c, owner, "admin.cc/schedules").json()
            rows = [n for n in walk(listed) if n.get("type") == "list_item"]
            # 목록 한 줄(LEADER-701): 이름 · 아래 "주기 · 다음" 한 줄 · 그 아래 프롬프트 앞부분(Claude Code면 에이전트 이름 없음)
            lines = [r["supporting"].split("\n") for r in rows]
            assert [(r["headline"], ln[0].split(" · ")[0]) for r, ln in zip(rows, lines)] == [("아침 요약", "평일 08:20"), ("점검", "2시간마다 정각")]
            assert lines[0][0].split(" · ")[1].startswith("다음 ") and lines[0][1] == "#text 어제 커밋 요약" and not rows[0].get("overline")
            assert "demo" in [n.get("title") for n in walk(listed) if n.get("type") == "section"]
            # 한 번짜리(DV-697): 목록·화면에 그 시각, [고치기] 없음
            from datetime import datetime, timedelta

            from moonlet_server.ui.screens.cc_schedule import when_label
            at = (datetime.now() + timedelta(days=30)).replace(hour=7, minute=30, second=0, microsecond=0)
            code, out = _cc(eng, sid, f"schedule add --at '{at:%Y-%m-%d %H:%M}' --name 한번 --prompt '#text 한 번'")
            assert code == 0
            rows = [n for n in walk(_screen(c, owner, "admin.cc/schedules").json()) if n.get("type") == "list_item"]
            label = when_label(at.timestamp())
            assert rows[-1]["headline"] == "한번" and rows[-1]["supporting"].split("\n")[0] == f"한 번 · {at:%Y-%m-%d %H:%M} · 다음 {label}"
            once = _screen(c, owner, "admin.cc/schedule", {"id": str(out["schedule"]["id"])}).json()
            heads = {n.get("overline"): n["headline"] for n in walk(once) if n.get("type") == "list_item"}
            assert heads["다음 실행"] == label and heads["주기"] == f"한 번 · {at:%Y-%m-%d %H:%M}" and "cron" not in json.dumps(once)
            assert not any(n.get("label") == "고치기" or n.get("description") == "고치기" for n in walk(once))
            assert _cc(eng, sid, f"schedule remove {out['schedule']['id']}")[0] == 0
            # 한 예약: 일시정지 → 목록에 표시 → 재개 / 지금 한 번 → 실행 기록 · 세션의 '원래 예약 보기'
            detail = _screen(c, owner, "admin.cc/schedule", {"id": str(sc_id)}).json()
            assert detail["title"] == "아침 요약" and detail["subtitle"] == "demo" and "Claude Code · 노력 높음" in json.dumps(detail, ensure_ascii=False)
            assert action(c, owner, "admin.cc/schedule", "pause", params={"id": str(sc_id)}, args={"paused": True}).status_code == 200
            rows = [n for n in walk(_screen(c, owner, "admin.cc/schedules", {"r": "1"}).json()) if n.get("type") == "list_item"]
            assert rows[0]["supporting"].split("\n")[0] == "평일 08:20 · 일시정지" and rows[0]["leading"]["name"] == "pause"
            eff = action(c, owner, "admin.cc/schedule", "run", params={"id": str(sc_id)}).json()["effects"]
            run_sid = int(eff[-1]["params"]["s"])
            eng.wait_idle(run_sid)
            session = _screen(c, owner, "admin.cc/session", {"s": str(run_sid)}).json()
            back_to = next(n for n in walk(session) if n.get("type") == "button" and n["label"] == "원래 예약 보기")
            assert back_to["action"] == {"type": "navigate", "route": "admin.cc/schedule", "params": {"id": str(sc_id)}}
            repo_page = _screen(c, owner, "admin.cc/repo", {"r": "1"}).json()
            assert any(n.get("supporting", "").startswith("예약 실행 · ") for n in walk(repo_page) if n.get("type") == "list_item")
            detail = _screen(c, owner, "admin.cc/schedule", {"id": str(sc_id)}).json()
            run_rows = [n for n in walk(detail) if n.get("type") == "list_item" and n.get("action", {}).get("route") == "admin.cc/session"]
            assert run_rows[0]["headline"] == "⏰ 아침 요약" and run_rows[0]["supporting"].endswith("지금 한 번")
            rows = [n for n in walk(_screen(c, owner, "admin.cc/schedules").json()) if n.get("type") == "list_item"]
            assert rows[0]["trailing"]["action"]["params"] == {"s": str(run_sid)}  # 마지막 실행 세션으로 바로
            # 고치기: 저장된 값이 칩에 채워져 열리고, 저장하면 바뀐다
            edit = _screen(c, owner, "admin.cc/schedule/edit", {"id": str(sc_id)}).json()
            assert [_chips(edit, k)["value"] for k in ("kind", "ampm", "h12", "minute")] == ["weekdays", "am", "8", "20"]
            eff = action(c, owner, "admin.cc/schedule/edit", "save", params={"id": str(sc_id)},
                         form={**form, "kind": "monthly", "dom": "15", "ampm": "pm", "h12": "12", "minute": "0"}).json()["effects"]
            assert eff[-1]["message"] == "‘아침 요약’을(를) 고쳤어요 · 매월 15일 12:00"  # 오후 12시 = 정오
            claude_made = next(r for r in eng.get("/v1/schedules") if r["name"] == "점검")
            edit = _screen(c, owner, "admin.cc/schedule/edit", {"id": str(claude_made["id"])}).json()
            assert (_chips(edit, "kind")["value"], _chips(edit, "every_h")["value"]) == ("hours", "2")
            # 에이전트(LEADER-701): 칩을 grok으로 바꾸면 grok 모델·노력 칩(DV-5464) → 기본으로 저장하면 엔진 표 8에, 목록·상세에 이름
            edit = _screen(c, owner, "admin.cc/schedule/edit", {"id": str(sc_id)}).json()
            assert _chips(edit, "backend")["value"] == "claude" and [o["value"] for o in _chips(edit, "backend")["options"]] == \
                ["claude", "grok", "codex", "opencode", "kimi"]  # 레포 없는 채팅(openrouter)·bash는 예약이 없다
            page = action(c, owner, "admin.cc/schedule/edit", "preview", params={"id": str(sc_id)}, args={"agent": "1"},
                          form={**form, "backend": "grok"}).json()["effects"][0]["screen"]
            assert [o["value"] for o in _chips(page, "model")["options"]] == ["", "grok-4.7", "grok-4.7-build-fast", "grok-4.6", "grok-4.5"]
            assert [o["value"] for o in _chips(page, "effort")["options"]] == ["", "low", "medium", "high"]
            eff = action(c, owner, "admin.cc/schedule/edit", "save", params={"id": str(sc_id)},
                         form={**form, "backend": "grok", "model": "", "effort": ""}).json()["effects"]
            assert eff[-1]["message"].startswith("‘아침 요약’을(를) 고쳤어요")
            assert eng.get(f"/v1/schedules/{sc_id}")["backend"] == "grok"
            rows = [n for n in walk(_screen(c, owner, "admin.cc/schedules", {"r": "1"}).json()) if n.get("type") == "list_item"]
            assert next(r for r in rows if r["headline"] == "아침 요약")["supporting"].split("\n")[1].startswith("grok · ")
            assert "grok · 기본 모델" in json.dumps(_screen(c, owner, "admin.cc/schedule", {"id": str(sc_id)}).json(), ensure_ascii=False)
            r = action(c, owner, "admin.cc/schedule/edit", "save", params={"id": str(sc_id)}, form={**form, "backend": "openrouter"})
            assert r.status_code == 400 and "예약은 claude·grok·codex·opencode·kimi 중 하나로" in r.json()["detail"]
            r = action(c, owner, "admin.cc/schedule/edit", "save", params={"id": str(sc_id)},
                       form={**form, "backend": "grok", "effort": "max"})  # grok이 안 받는 노력(DV-5464)
            assert r.status_code == 400 and "노력은 low·medium·high 중 하나예요" in r.json()["detail"]
            # 다시 Claude Code로 → 표 8 줄이 지워진다
            action(c, owner, "admin.cc/schedule/edit", "save", params={"id": str(sc_id)}, form={**form, "backend": "claude"})
            assert eng.get(f"/v1/schedules/{sc_id}")["backend"] == "claude"
            # 그리핀 대화의 스킬: --backend로 다른 에이전트(모델·노력은 그 에이전트 기본), 레포 밖 backend는 거절
            code, out = _cc(eng, sid, "schedule add --cron '0 7 * * *' --name 코덱스 --prompt '#text x' --backend codex")
            assert code == 0 and (out["schedule"]["backend"], out["schedule"]["model"], out["schedule"]["effort"]) == ("codex", None, None)
            assert _cc(eng, sid, "schedule add --cron '0 7 * * *' --name 셸 --prompt 'ls' --backend bash")[0] == 1
            assert _cc(eng, sid, f"schedule remove {out['schedule']['id']}")[0] == 0
            assert action(c, owner, "admin.cc/schedule", "delete", params={"id": str(sc_id)}).status_code == 200
            assert [x["name"] for x in _cc(eng, sid, "schedule list")[1]["schedules"]] == ["점검"]
    finally:
        eng.stop()


def test_cron_form_round_trip():
    from moonlet_server.ui.screens.cc_schedule import from_cron, to_cron
    for expr in ("0 9 * * *", "20 8 * * 1-5", "0 9 * * 1,3,5", "30 7 * * 0", "0 0 15 * *", "5 */3 * * *", "0 * * * *",
                 "*/15 * * * *", "7 8 * * *", "0 9 1 1 *", "*/7 * * * *"):
        assert to_cron(from_cron(expr)) == expr, expr
    assert from_cron("0 9 1 1 *")["kind"] == "cron" and from_cron("7 8 * * *")["minute"] == "7"


def _headlines(nodes) -> set:
    return {n["headline"] for n in walk({"body": nodes}) if n.get("type") == "list_item"}


def test_session_items_live_in_one_place(client):
    """LEADER-506: 그리핀 대화(렌더러 12)의 [+] 시트 · ⋮ 메뉴 · 모델 칩에 같은 항목이 두 자리에 나오지 않는다.
    [+] = 이 대화에 넣는 설정, ⋮ = 세션 자체(대화 링크·보관), 모델 칩 = 모델·노력."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    seen = {}
    for sid in (3, 10, 15, 16):  # Claude Code · OpenRouter · bash · grok
        s = _screen(client, owner, "admin.cc/session", {"s": str(sid)}, "12").json()
        plus = _headlines(s["composer"].get("menu") or [])
        dots = _headlines(s["actions"][0]["action"]["body"])
        assert "대화 링크 복사" in dots and not plus & dots, (sid, plus & dots)
        if s["composer"].get("tools"):  # 모델 칩이 있으면 [+]에 모델 줄이 없다
            assert not any("모델" in h for h in plus), (sid, plus)
        seen[sid] = plus
    assert seen == {3: {"작업 위치"}, 10: {"시스템 프롬프트"}, 15: set(), 16: set()}
    # bash는 붙일 파일도 넣을 설정도 없어 [+] 목록이 빈다(앱이 [+]를 그리지 않는다)
    bash = _screen(client, owner, "admin.cc/session", {"s": "15"}, "12").json()
    assert not bash["composer"].get("menu") and not bash["composer"].get("attach")


def test_badges_count_waiting_griffin_questions(client):
    """#403: 하단 막대 그리핀 칸·'전체' 그리핀 줄에 질문이 걸린 열린 세션 수. 엔진이 꺼지면 그 수만 빠진다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    waiting = sum(1 for s in fake.sessions("open") if s.get("asks"))
    assert waiting == 2  # 시험 데이터: 세션 2(질문 1)·4(질문 2) — 질문 개수가 아니라 세션 수
    assert client.get("/api/ui/badges", headers=owner).json()["badges"]["admin.cc"] == waiting
    row = next(n for n in walk(_screen(client, owner, "home/all").json()) if n.get("type") == "list_item"
               and (n.get("action") or {}).get("key") == "admin.cc")
    assert row["supporting"] == "답을 기다려요"
    assert [(n["value"], n["tone"]) for n in walk(row["trailing"]) if n.get("type") == "count"] == [(waiting, "human")]
    client.app.state.cc = FakeEngine(off=True)
    assert "admin.cc" not in client.get("/api/ui/badges", headers=owner).json()["badges"]
    assert _screen(client, owner, "home/all").status_code == 200


def test_waiting_bubble_above_composer(client):
    """답하는 중에 보낸 글(LEADER-656): 렌더러 25는 입력창 위 queue에 대기 말풍선·[취소]·[지금 보내기], 24는 dock에, 누르면 엔진으로.
    [취소]는 말풍선마다(LEADER-700), [지금 보내기]는 모두 보내므로 맨 아래 하나."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    fake.waiting[3] = {"items": [{"id": 7, "text": "이어서 이것도", "files": []}, {"id": 8, "text": "", "files": ["a.png"]}], "now": True}
    page = _screen(client, owner, "admin.cc/session", {"s": "3"}).json()
    q = page["queue"]
    assert [n.get("text") or n.get("label") for n in walk([q]) if n.get("type") in ("text", "button")] == [
        "이어서 이것도", "취소", "📎 a.png", "취소", "지금 보내기"]
    assert [n["action"]["args"] for n in walk([q]) if n.get("label") == "취소"] == [{"id": 7}, {"id": 8}]
    assert not [n for n in walk([q]) if n.get("type") == "icon_button"]
    assert [c["key"] for c in q["children"]] == ["w:7", "w:8"]  # 말풍선+버튼 줄 한 덩이마다 key(issue #603)
    assert "이어서 이것도" not in [n.get("text") for n in walk(page["body"])]  # 대화에는 아직 없다
    old = _screen(client, owner, "admin.cc/session", {"s": "3"}, "24").json()
    assert "queue" not in old and "이어서 이것도" in [n.get("text") for n in walk([old["dock"]])]
    fake.waiting[3]["now"] = False  # 도는 claude에 못 넣으면 [지금 보내기] 없이 말풍선과 [취소]만
    later = _screen(client, owner, "admin.cc/session", {"s": "3"}).json()["queue"]
    assert [n["label"] for n in walk([later]) if n.get("type") == "button"] == ["취소", "취소"]
    # 멈추고 보내는 엔진(#595, UX-190): 맨 아래 [취소]와 [지금 보내기] 사이, 같은 줄에 옆 글 — 남는 너비를 채워 끝 정렬
    def bottom(waiting):
        fake.waiting[3] |= waiting
        q = _screen(client, owner, "admin.cc/session", {"s": "3"}).json()["queue"]
        return q["children"][-1]["children"][-1], [n.get("text") or n.get("label") for n in walk([q]) if n.get("type") in ("text", "button")]
    row, seen = bottom({"now": True, "now_note": "현재 응답을 멈추고 보내요"})
    assert seen == ["이어서 이것도", "취소", "📎 a.png", "취소", "현재 응답을 멈추고 보내요", "지금 보내기"]
    assert [c.get("text") or c.get("label") for c in row["children"]] == ["취소", "현재 응답을 멈추고 보내요", "지금 보내기"]
    note = row["children"][1]
    assert (note["style"], note["color"], note["max_lines"], note["weight"], note["align"]) == ("label_medium", "text_muted", 2, 1, "end")
    assert row["align"] == "center"
    row, seen = bottom({"now": False, "now_note": "응답을 멈추는 중이에요. 끝나면 바로 보내요"})  # 멈추는 중: 버튼 없이 글만
    assert [c.get("text") or c.get("label") for c in row["children"]] == ["취소", "응답을 멈추는 중이에요. 끝나면 바로 보내요"]
    row, seen = bottom({"now": True, "now_note": ""})  # Claude: 옆 글 없음(지금과 같음)
    assert [c.get("text") or c.get("label") for c in row["children"]] == ["취소", "지금 보내기"]
    assert action(client, owner, "admin.cc/session", "send_now", {"s": "3"}).status_code == 200
    assert ("send_now", 3) in fake.calls
    fake.waiting.clear()
    assert "queue" not in _screen(client, owner, "admin.cc/session", {"s": "3"}).json()


def test_default_model_resolved_names(client):
    """기본 모델이 무엇으로 풀렸는지(LEADER-702): claude init 줄의 실제 id → 사람 이름. 엔진이 아직 모르면 예전 글 그대로."""
    from moonlet_server.ui.screens.cc import claude_model_name, model_chip_label, model_choices, options_label

    # 실제 id 꼴: 지시를 보낸 세션(claude-opus-5-5[1m]) · Claude 5 계열 · 날짜가 붙은 Haiku 4.5 · 모르는 꼴은 그대로
    assert [claude_model_name(m) for m in ("claude-opus-5-5[1m]", "claude-sonnet-5", "claude-fable-5-1", "claude-haiku-4-5-20251001",
                                           "fake-model", None)] == ["Opus 5.5 (1M)", "Sonnet 5", "Fable 5.1", "Haiku 4.5", "fake-model", None]
    unknown = model_choices({"name": "claude"})  # 엔진이 기본 턴을 아직 못 봄(새 엔진 · 옛 엔진)
    assert model_chip_label({"model": "", "effort": ""}, unknown) == "기본 모델" and unknown[0]["note"] == "Claude Code 기본값"
    fable = next(c for c in unknown if c["id"] == "fable")  # LEADER-1481: Fable도 고를 수 있고 노력은 다른 줄과 같다(low~max 실측 OK, DV-22186)
    assert (fable["name"], fable["note"], fable["efforts"]) == ("fable", "가장 어렵고 긴 작업", unknown[2]["efforts"])
    assert model_chip_label({"model": "fable", "effort": "", "model_used": "claude-fable-5-2"}, unknown).startswith("Fable 5.2")
    from moonlet_server.ui.screens import cc_schedule, news_ai
    sched = cc_schedule.agent_data({"backend": "claude", "model": "", "effort": ""}, [{"name": "claude", "label": "Claude Code", "options": ["model", "effort"]}])
    assert ("fable", "fable") in sched["models"]  # 예약 실행 폼도 새 대화와 같은 목록(DV-804)
    assert news_ai._short("claude", "claude-fable-5-2") == "fable"  # 뉴스 AI 지난 회차 줄
    assert options_label({"backend": "claude", "model": "", "effort": ""}) == "모델 기본 · effort 기본"
    assert options_label({"backend": "claude", "model": "", "effort": "", "model_used": "claude-opus-5-5[1m]"}) == "모델 기본(Opus 5.5 (1M)) · effort 기본"
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    model = next(c for c in walk(_screen(client, owner, "admin.cc/options", {"s": "2"}).json()["body"]) if c.get("id") == "model")
    assert model["options"][0] == {"value": "", "label": "기본 · Opus 5.5 (1M)"}  # 옛 렌더러의 모델·effort 화면 칩도 같은 값


def test_default_effort_resolved(client):
    """effort "기본"이 풀린 실제 단계(LEADER-705): 세션이 배운 것(effort_used), 없으면 엔진이 배운 기본(default_effort).
    init 줄의 per_turn_effort_active는 단계가 아니라 쓰지 않는다. 엔진이 아직 모르면 예전 글 그대로."""
    from moonlet_server.ui.screens.cc import model_chip_label, model_choices, model_sheet, options_label

    s = {"backend": "claude", "model": "", "effort": ""}
    assert options_label(s) == "모델 기본 · effort 기본"  # 모름
    assert options_label({**s, "effort_used": "high"}) == "모델 기본 · effort 기본(high)"
    assert options_label({**s, "effort": "low", "effort_used": "low"}) == "모델 기본 · effort low"  # 고른 단계는 그대로
    learned = model_choices({"name": "claude", "default_model": "claude-opus-5-5[1m]", "default_effort": "xhigh"})
    # 입력창 칩은 "기본 · "을 붙이지 않는다(브랜치 칩이 잘리지 않게, LEADER-705) · 예약 화면 줄은 기본임을 그대로
    # 노력이 기본이어도 풀린 실제 단계를 붙인다(LEADER-708). 모르면 모델만
    assert model_chip_label(s, learned, short=True) == "Opus 5.5 (1M) · 매우 높음"
    assert model_chip_label(s, learned) == "기본 · Opus 5.5 (1M) · 매우 높음"
    assert model_chip_label(s, model_choices({"name": "claude", "default_model": "claude-opus-5-5[1m]"}), short=True) == "Opus 5.5 (1M)"
    sheet = model_sheet(s, learned)
    effort_row = sheet["body"][1]["children"][0]
    assert effort_row["headline"] == "노력" and effort_row["trailing"]["children"][0]["text"] == "기본 · 매우 높음"
    assert effort_row["action"]["body"][0]["children"][0]["supporting"] == "지금 xhigh · 모델마다 정해진 기본값"
    unknown = model_sheet(s, model_choices({"name": "claude"}))["body"][1]["children"][0]
    assert unknown["trailing"]["children"][0]["text"] == "기본"
    assert unknown["action"]["body"][0]["children"][0]["supporting"] == "모델마다 정해진 기본값"
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    effort = next(c for c in walk(_screen(client, owner, "admin.cc/options", {"s": "2"}).json()["body"]) if c.get("id") == "effort")
    assert effort["options"][0] == {"value": "", "label": "기본 · high"}  # 세션 2가 배운 단계
    effort = next(c for c in walk(_screen(client, owner, "admin.cc/options", {"s": "4"}).json()["body"]) if c.get("id") == "effort")
    assert effort["options"][0] == {"value": "", "label": "기본 · medium"}  # 아직 모르는 세션은 엔진이 배운 기본


def test_waiting_cancel_back_to_composer(client):
    """대기 말풍선 [취소](LEADER-700): 그 글 하나만 엔진에서 빼고, 입력창으로 되돌린다.
    쓰던 글은 지우지 않고 그 뒤에 줄을 바꿔 붙인다. 고르던 첨부는 그대로. 이미 간 글이면 거절."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    fake.waiting[3] = {"items": [{"id": 7, "text": "첫 대기 글", "files": []}, {"id": 8, "text": "둘째 대기 글", "files": []}], "now": True}

    def composer_of(r):
        assert r.status_code == 200, r.text
        (eff,) = [e for e in r.json()["effects"] if e["type"] == "render"]
        return eff["screen"]

    out = composer_of(action(client, owner, "admin.cc/session", "cancel_waiting", {"s": "3"}, {"id": 8}))
    assert ("cancel_waiting", 3, 8) in fake.calls
    assert out["composer"]["value"] == "둘째 대기 글"  # 빈 입력창이면 그 글만
    assert [n.get("text") for n in walk([out["queue"]]) if n.get("type") == "text"] == ["첫 대기 글"]  # 다른 글은 남는다
    picked = [{"name": "a.png", "mime": "image/png", "file_id": "f1"}]
    out = composer_of(action(client, owner, "admin.cc/session", "cancel_waiting", {"s": "3"}, {"id": 7},
                             form={"msg": "쓰던 글\n", "files": picked}))
    assert out["composer"]["value"] == "쓰던 글\n첫 대기 글"
    assert out["composer"]["attach"]["value"] == picked
    assert "queue" not in out  # 다 거두면 대기열이 없다
    gone = action(client, owner, "admin.cc/session", "cancel_waiting", {"s": "3"}, {"id": 7})
    assert gone.status_code == 400 and "이미 보냈" in gone.json()["detail"]
    assert action(client, owner, "admin.cc/session", "cancel_waiting", {"s": "3"}, {"id": "x"}).status_code == 400
