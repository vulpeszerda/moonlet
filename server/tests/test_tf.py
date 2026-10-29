import base64
import json
import os
import stat
import sys
import time

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.ui.nodes import COMMAND_TYPES, NODE_TYPES

from test_api import OWNER, FakeGoogle, login
from test_ui import action, rendered, screen, walk

# 실제 taskforce처럼 동작하는 가짜 cli: 받은 인자·stdin을 calls.jsonl에 남기고, 명령마다 정해 둔 JSON을 낸다.
FAKE_CLI = r'''#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
stdin = sys.stdin.read() if "apply" in args else None
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"args": args, "stdin": stdin}}) + "\n")
fail = os.path.join(here, "fail")
if os.path.exists(fail):
    print(json.dumps({{"error": open(fail).read()}}), file=sys.stderr); sys.exit(1)
pos = [a for a in args if not a.startswith("--")]
data = json.load(open(os.path.join(here, "data.json")))
if pos[0] == "human":
    cmd = pos[2]
    if cmd == "apply":
        lines = [l for l in stdin.splitlines() if l.startswith("- ")]
        out = [{{"id": l[2:].split(" | ")[0], "choice": l.split(" | ")[1], "result": "처리"}} for l in lines]
    elif cmd == "show":
        out = data["show"]
    elif cmd == "tickets":
        if os.path.exists(os.path.join(here, "old_tf")):
            print("usage: taskforce human ... invalid choice: 'tickets'", file=sys.stderr); sys.exit(2)
        opt = dict(a[2:].split("=", 1) for a in args if a.startswith("--") and "=" in a)
        start = int(opt.get("before", "0"))
        limit = int(opt["limit"])
        rows = [{{"id": f"DV-{{100 - i}}", "from": "/EW", "to": "/DV", "kind": "engine-fix", "priority": "P2", "status": "done",
                 "title": f"끝난 일 {{i}}", "progress": None, "progress_at": None, "blocked_by": [], "result": "완료",
                 "created_at": 0, "updated_at": 0}} for i in range(45)]
        page = rows[start:start + limit]
        out = {{"tickets": page, "next": str(start + limit) if start + limit < len(rows) else None}}
    elif cmd == "send":
        # 붙인 파일은 부르는 동안만 있으니 내용을 옮겨 둔다
        for a in args:
            if a.startswith("--attach="):
                p = a.split("=", 1)[1]
                open(os.path.join(here, "sent-" + os.path.basename(p)), "wb").write(open(p, "rb").read())
        out = {{"id": "LEADER-9"}}
    elif cmd == "attachment":
        out = data["attachments"][pos[-1]]
    else:
        out = data.get(cmd, {{}})
    print(json.dumps(out, ensure_ascii=False))
elif pos[0] == "logs":
    print("로그 내용")
else:
    print("ok")
'''

BOARD = {
    "layer": "/", "leader": "/Leader", "now": 0,
    "modules": [
        {"address": "/DV", "summary": "구축", "paused": False,
         "doing": [{"id": "DV-45", "from": "/EW", "to": "/DV", "kind": "engine-fix", "priority": "P2", "status": "doing",
                    "title": "#80 한도 분류", "progress": "테스트 실행 중", "progress_at": 0, "blocked_by": [], "result": None,
                    "created_at": 0, "updated_at": 0}],
         "todo": [], "blocked": [], "closed": []},
        {"address": "/AU", "summary": "감사", "paused": {"by": "@outer", "reason": "점검", "at": "x"},
         "doing": [], "todo": [], "blocked": [], "closed": []},
    ],
    "inbox": [
        {"id": "UP-7", "from": "/Leader", "to": "@up", "kind": "report", "priority": "P2", "status": "todo", "title": "보고",
         "created_at": 0, "body": {"summary": "재시작 확인"}, "choices": ["확인"], "via": "/Leader"},
        {"id": "UP-8", "from": "/Leader", "to": "@up", "kind": "report", "priority": "P2", "status": "todo", "title": "보고2",
         "created_at": 0, "body": {"summary": "머지 완료"}, "choices": ["확인"], "via": "/Leader"},
        {"id": "UP-10", "from": "/Leader", "to": "@up", "kind": "decision", "priority": "P1", "status": "todo", "title": "결정",
         "created_at": 0, "body": {"question": "진행할까요?"}, "choices": ["채택", "수정 채택", "기각", "보류"], "via": "/Leader"},
    ],
    "mine": [],
}
SHOW = {
    "id": "UP-10", "from_addr": "/Leader", "to_addr": "@up", "kind": "decision", "priority": "P1", "status": "todo",
    "body": {"question": "진행할까요?", "recommendation": "진행", "options": [{"choice": "A", "effect": "바로"}]},
    "result": None, "run_id": "R-12", "progress": None, "progress_at": None, "created_at": 0, "blockers": [],
    "thread": [{"seq": 1, "at": 0, "author": "@engine", "type": "error", "text": "실행 실패"}],
}


@pytest.fixture
def env(tmp_path):
    bin_dir = tmp_path / "tfbin"
    bin_dir.mkdir()
    cli = bin_dir / "taskforce"
    cli.write_text(FAKE_CLI.format(python=sys.executable))
    cli.chmod(cli.stat().st_mode | stat.S_IEXEC)
    (bin_dir / "data.json").write_text(json.dumps({"board": BOARD, "show": SHOW}, ensure_ascii=False))
    inst = tmp_path / "tftf"
    inst.mkdir()
    now = time.time()
    nodes = tmp_path / "nodes.toml"
    nodes.write_text(
        "".join(
            f'[[nodes]]\nid = "{i}"\npath = "{inst}"\nparent = "{p}"\npid = {os.getpid()}\ncli = "{cli}"\n'
            f'alive_at = {now}\nbeat = 30.0\nstate = "running"\n\n'
            for i, p in [("tftf:/", ""), ("tftf:/DV", "tftf:/"), ("other:/", "")]
        )
    )
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(nodes), tf_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c, bin_dir


def texts(data):
    return [n["text"] for n in walk(data["body"]) if n.get("type") == "text"]


def done_titles(data):
    return [t for t in texts(data) if t.startswith("끝난 일")]


def calls(bin_dir):
    path = bin_dir / "calls.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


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
        ("tf/send", {"node": "tftf:/"}), ("tf/access", {}),
    ]
    for route, params in routes:
        r = screen(client, owner, route, **params)
        assert r.status_code == 200, (route, r.text)
        assert_known_types(r.json())
    root = json.dumps(screen(client, owner, "tf").json(), ensure_ascii=False)
    assert '"text": "3"' in root and "사람 대기" in root and "테스트 실행 중" in root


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


def test_answer_and_bulk_ack_go_through_apply_with_via(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/", "t": "UP-10"},
               form={"choice": "수정 채택", "note": "범위는\n작게"})
    assert r.status_code == 200, r.text
    call_ = calls(bin_dir)[-1]
    assert call_["args"][:4] == ["human", "--via=moonlet", f"--user={OWNER}", call_["args"][3]]
    assert "apply" in call_["args"]
    assert "- UP-10 | 수정 채택 | 범위는 작게" in call_["stdin"]

    r = action(client, owner, "tf/node", "ack_all", params={"node": "tftf:/"})
    assert r.status_code == 200, r.text
    stdin = calls(bin_dir)[-1]["stdin"]
    assert "- UP-7 | 확인 | " in stdin and "- UP-8 | 확인 | " in stdin and "UP-10" not in stdin


def test_positional_text_cannot_become_option(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    r = action(client, owner, "tf/ticket", "note", params={"node": "tftf:/", "t": "UP-10"}, form={"text": "--drop 장난"})
    assert r.status_code == 200, r.text
    [args] = [c["args"] for c in calls(bin_dir) if "note" in c["args"]]
    assert args[args.index("--"):] == ["--", "UP-10", "--drop 장난"]
    action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "-x 지시", "priority": "P1", "refs": "up-3 DV-1"})
    args = calls(bin_dir)[-1]["args"]
    assert "--priority=P1" in args and "--refs=UP-3,DV-1" in args and args[-2:] == ["--", "-x 지시"]


def test_invalid_ids_and_readonly_nodes_are_rejected(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    assert screen(client, owner, "tf/ticket", node="tftf:/", t="../x").status_code == 400
    assert screen(client, owner, "tf/node", node="nope:/").status_code == 400
    r = action(client, owner, "tf/ticket", "answer", params={"node": "tftf:/DV", "t": "UP-10"}, form={"choice": "채택"})
    assert r.status_code == 400 and "보기만" in r.json()["detail"]
    sub = json.dumps(screen(client, owner, "tf/node", node="tftf:/DV").json(), ensure_ascii=False)
    assert "새 지시" not in sub and "ack" not in sub


def test_send_button_is_at_top_of_node_screen(env):
    client, _ = env
    owner = login(client, OWNER)
    body = screen(client, owner, "tf/node", node="tftf:/").json()["body"]
    labels = [[n.get("label") for n in walk(line) if n.get("type") == "button"] for line in body]
    at = [i for i, ls in enumerate(labels) if "새 지시 보내기" in ls]
    assert at == [1]  # 엔진 상태 줄 바로 아래 한 번만 — 통계·목록보다 위
    sub = screen(client, owner, "tf/node", node="tftf:/DV").json()["body"]
    assert not any(n.get("label") == "새 지시 보내기" for n in walk(sub))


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
    assert "- UP-7 | 확인 | 잘 봤어요" in calls(bin_dir)[-1]["stdin"]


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
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()
    raw = json.dumps(page, ensure_ascii=False)
    assert "blocker_id" not in json.dumps(texts(page), ensure_ascii=False)
    assert "기다리는 티켓" in raw and "풀린 블로커" in raw
    targets = [n["params"]["t"] for n in walk(page["body"]) if n.get("type") == "navigate" and "t" in n.get("params", {})]
    assert "DV-9" in targets and "AU-2" in targets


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


def _chip_labels(page):
    return [o["label"] for n in walk(page["body"]) if n.get("type") == "chips" and n.get("id") == "choice" for o in n["options"]]


def test_decision_with_options_uses_tf_choices(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    options = [{"id": "A", "label": "작게", "effect": "이번 주 안", "recommended": True}, {"id": "B", "label": "크게"}]
    _set_show(bin_dir, title="결정", body="둘 중 하나", data={"options": options})
    _set_inbox(bin_dir, "UP-10", choices=["A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향"])
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-10").json()
    assert _chip_labels(page) == ["A: 작게 (추천)", "B: 크게", "기각", "보류", "다른 방향"]
    t = texts(page)
    assert any("A: 작게 (추천)" in x and "이번 주 안" in x for x in t) and any("B: 크게" in x for x in t)

    params = {"node": "tftf:/", "t": "UP-10"}
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "다른 방향"})
    assert r.status_code == 400 and "코멘트" in r.json()["detail"]
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "B: 크게"})
    assert r.status_code == 200, r.text
    assert "- UP-10 | B: 크게 | " in calls(bin_dir)[-1]["stdin"]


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
    assert "사진 2장" in json.dumps(r.json(), ensure_ascii=False)
    args = calls(bin_dir)[-1]["args"]
    attach = [a.split("=", 1)[1] for a in args if a.startswith("--attach=")]
    assert [os.path.basename(p) for p in attach] == ["image-1.png", "image-2.jpg"]
    assert args[-2:] == ["--", "버튼 위치가 이상해"]
    assert (bin_dir / "sent-image-1.png").read_bytes() == PNG
    assert not any(os.path.exists(p) for p in attach)  # 보낸 뒤 지운다


def test_send_rejects_non_images(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    bad = [{"name": "x.html", "mime": "text/html", "data": base64.b64encode(b"<script>").decode()}]
    r = action(client, owner, "tf/send", "send", params={"node": "tftf:/"}, form={"text": "지시", "images": bad})
    assert r.status_code == 400 and "사진" in r.json()["detail"]
    r = action(client, owner, "tf/send", "send", params={"node": "tftf:/"},
               form={"text": "지시", "images": [{"mime": "image/png", "data": "!!!"}]})
    assert r.status_code == 400
    assert not [c for c in calls(bin_dir) if "send" in c["args"]]


def test_send_screen_has_image_picker_with_fallback(env):
    client, _ = env
    owner = login(client, OWNER)
    page = screen(client, owner, "tf/send", node="tftf:/").json()
    [picker] = [n for n in walk(page["body"]) if n.get("type") == "image_picker"]
    assert picker["id"] == "images" and picker["value"] == [] and picker["fallback"]["type"] == "text"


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
    assert "첨부" in texts(page) and any("compare.html" in x and "2 KB" in x for x in texts(page))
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
    assert _chip_labels(page) == ["채택", "수정 채택", "기각", "보류"]


def test_report_new_choices_need_comment(env):
    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, id="UP-7", kind="report", title="보고", body="머지했어요", data={})
    _set_inbox(bin_dir, "UP-7", choices=["확인", "다시 해 줘", "후속 지시"])
    page = screen(client, owner, "tf/ticket", node="tftf:/", t="UP-7").json()
    assert _chip_labels(page) == ["확인", "다시 해 줘", "후속 지시"]
    params = {"node": "tftf:/", "t": "UP-7"}
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "다시 해 줘"})
    assert r.status_code == 400 and "코멘트" in r.json()["detail"]
    r = action(client, owner, "tf/ticket", "answer", params=params, form={"choice": "후속 지시", "note": "테스트도 더해 줘"})
    assert r.status_code == 200, r.text
    assert "- UP-7 | 후속 지시 | 테스트도 더해 줘" in calls(bin_dir)[-1]["stdin"]
