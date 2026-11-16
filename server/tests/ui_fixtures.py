"""tf 화면 시험 데이터: 가짜 taskforce cli와 그 cli가 내는 보드·티켓, 그리고 그걸 쓰는 앱(env).

test_tf.py(동작 검사)와 test_ui_snapshot.py(화면 그림)가 같이 쓴다.
"""

import json
import os
import stat
import sys
import time

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app

from studio_fixtures import STAGE3_CAPS, FakeTool
from test_api import OWNER, FakeGoogle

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
if pos[0] in ("ticket", "module") and pos[1] not in ("pause", "resume"):
    cmd = {{"list": "tickets", "show": "module" if pos[0] == "module" else "show"}}.get(pos[1], pos[1])
    if cmd == "apply":
        lines = [l for l in stdin.splitlines() if l.startswith("- ")]
        out = [{{"id": l[2:].split(" | ")[0], "choice": l.split(" | ")[1], "result": "처리"}} for l in lines]
    elif cmd == "show":
        out = data.get("shows", {{}}).get(pos[-1], data["show"])
    elif cmd == "tickets":
        if os.path.exists(os.path.join(here, "old_tf")):
            print("usage: taskforce ... invalid choice: 'ticket'", file=sys.stderr); sys.exit(2)
        opt = dict(a[2:].split("=", 1) for a in args if a.startswith("--") and "=" in a)
        start = int(opt.get("before", "0"))
        limit = int(opt["limit"])
        rows = [{{"id": f"DV-{{100 - i}}", "from": "/EW", "to": "/DV", "kind": "engine-fix", "priority": "P2", "status": "done",
                 "title": f"끝난 일 {{i}}", "progress": None, "progress_at": None, "blocked_by": [], "result": "완료",
                 "created_at": 0, "updated_at": 0}} for i in range(45)]
        # 사람 앞(@up) 끝난 티켓: 확인한 보고 25건(최신순) + 감사 직통(@up:AU) 1건(issue #152)
        if opt.get("to") == "@up":
            rows = [{{"id": f"UP-{{200 - i}}", "from": "/Leader", "to": "@up", "kind": "report", "priority": "P2", "status": "done",
                     "title": f"지난 보고 {{i}}", "progress": None, "progress_at": None, "blocked_by": [], "result": "확인",
                     "created_at": 0, "updated_at": 1000 - i}} for i in range(25)]
        elif opt.get("to") == "@up:AU":
            rows = [{{"id": "UP-150", "from": "/AU", "to": "@up:AU", "kind": "report", "priority": "P2", "status": "done",
                     "title": "감사 직통 보고", "progress": None, "progress_at": None, "blocked_by": [], "result": "확인",
                     "created_at": 0, "updated_at": 997.5}}]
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
    elif cmd == "module":  # 모듈마다 다른 답(modules)이 있으면 그것, 없으면 하나(module)
        out = data.get("modules", {{}}).get(pos[-1], data.get("module", {{}}))
    else:
        out = data.get(cmd, {{}})
    print(json.dumps(out, ensure_ascii=False))
elif pos[0] == "logs":
    print("로그 내용")
elif pos[0] == "rules":
    print(data.get("rules", "(규칙 없음)"))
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
    studio_tool = FakeTool(tmp_path)  # 미디어 스튜디오 화면용 가짜 image-gen(studio_fixtures.py)
    video_tool = FakeTool(tmp_path, "shorts-factory", STAGE3_CAPS)  # 영상(AR-20)·쇼츠·캐릭터(AR-23) 도구
    settings = Settings(
        _env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(nodes), tf_watch=False,
        studio_tools=f"{studio_tool.cli},{video_tool.cli}", studio_watch=False,
        releases_dir=str(tmp_path / "releases"),
        release_lock_dir=str(tmp_path / "locks"),  # 운영 잠금 폴더를 읽지 않게(#442)
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        c.studio_tool = studio_tool
        c.video_tool = video_tool
        yield c, bin_dir
