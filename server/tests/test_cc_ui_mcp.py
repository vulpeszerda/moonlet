"""답 꾸미기 검사 MCP `moonlet_ui`의 `check_ui`(LEADER-1014 PR 3) — 앱에 그릴 때와 같은 검사(chat_ui.check)를 돌려준다."""

import json
import os
import re
import subprocess

from moonlet_server.ccengine import profile
from moonlet_server.ccengine.ui_mcp import TOOLS, handle
from moonlet_server.ui import chat_ui, figure


def _call(block) -> dict:
    return handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "check_ui", "arguments": {"block": block}}})["result"]


def test_lists_one_tool():
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert [t["name"] for t in r["result"]["tools"]] == ["check_ui"]
    assert TOOLS == ("mcp__moonlet_ui__check_ui",)


def test_passes_good_template():
    block = json.dumps({"template": "stats", "data": {"items": [{"label": "방문", "value": "12"}, {"label": "사진", "value": "48"}]}})
    r = _call(block)
    assert not r.get("isError") and r["content"][0]["text"].startswith("통과(템플릿 stats)")


def test_guide_command_shapes_pass():
    """common.md "답 꾸미기"에 적은 명령 꼴 넷이 그대로 통과한다(안내와 검사기가 어긋나지 않게)."""
    sheet = {"type": "sheet", "title": "자세히", "body": [{"type": "text", "text": "내용"}]}
    items = [{"label": "열기", "do": {"type": "open_url", "url": "https://example.com"}},
             {"label": "복사", "do": {"type": "copy", "text": "주소"}},
             {"label": "대화", "do": {"type": "navigate", "route": "griffin/12"}},
             {"label": "더 보기", "do": sheet}]
    r = _call(json.dumps({"template": "actions", "data": {"items": items}}))
    assert not r.get("isError"), r["content"][0]["text"]


def test_guide_figure_examples_pass():
    """답 꾸미기 규격(스킬 moonlet-ui)의 차트·그림 예시가 오류 없이 통과한다(LEADER-1092, LEADER-1364)."""
    lines = [ln.strip().strip("`") for ln in profile.ui_spec().splitlines() if ln.strip().startswith('`{"template":')]
    assert [json.loads(ln)["template"] for ln in lines] == ["chart", "canvas"]
    for ln in lines:
        r = _call(ln)
        assert not r.get("isError"), r["content"][0]["text"]


def test_guide_figure_text_colors_match_checker():
    """common.md가 글 색으로 알려 주는 이름 = 검사기가 받는 글 색(LEADER-1092). 채우기 줄과 글 줄이 섞이면 paper 글이 안 보인다."""
    line = next(ln for ln in profile.ui_spec().splitlines() if ln.strip().startswith("- 그림 글 `color`"))
    assert set(re.findall(r"`(\w+)`", line)) - {"color", "fill"} == figure.DRAW_TEXT_COLORS


def test_object_input_is_checked_like_text():
    r = _call({"template": "card", "data": {"title": "택배 도착"}})
    assert not r.get("isError")


def test_reports_path_and_fix_same_as_renderer():
    block = json.dumps({"tree": {"type": "column", "children": [{"type": "text", "text": "a"}, {"type": "text", "text": "b", "color": "#ff0000"}]}})
    r = _call(block)
    assert r["isError"] and r["content"][0]["text"].startswith("일부만 그려짐(자유형) — 아래 부분은 빠지거나 원문 글로 보이거나 읽기 어렵습니다. 고칠 것:")
    for e in chat_ui.check(block).errors:  # 그릴 때와 같은 오류 글
        assert e in r["content"][0]["text"]
    assert "tree.children[1].color" in r["content"][0]["text"]


def test_broken_json_and_blocked_node_fall_back_whole():
    r = _call('{"template": "card", ')
    assert r["isError"] and "원래 코드 블록" in r["content"][0]["text"] and "JSON이 깨짐" in r["content"][0]["text"]
    r = _call(json.dumps({"tree": {"type": "text_field", "key": "x"}}))
    assert r["isError"] and "원래 코드 블록" in r["content"][0]["text"]


def test_empty_block_and_unknown_tool():
    assert _call("")["isError"]
    r = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "approve", "arguments": {}}})
    assert r["error"]["code"] == -32602


def test_server_process_answers_over_stdio(tmp_path):
    """엔진이 쓰는 꼴(runner.mcp_servers — `python -m moonlet_server.ccengine.ui_mcp`)로 띄워 실제로 주고받는다."""
    from moonlet_server.ccengine.runner import mcp_servers

    spec = mcp_servers(("moonlet_ui",))["moonlet_ui"]
    reqs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "check_ui", "arguments": {"block": '{"template":"steps","data":{"items":[{"title":"짐 싸기","state":"done"}]}}'}}}]
    out = subprocess.run([spec["command"], *spec["args"]], input="\n".join(json.dumps(r) for r in reqs) + "\n",
                         capture_output=True, text=True, timeout=30, env={**os.environ, **spec["env"]}, cwd=tmp_path)
    lines = [json.loads(x) for x in out.stdout.splitlines()]
    assert [x["id"] for x in lines] == [1, 2], out.stderr
    assert lines[0]["result"]["serverInfo"]["name"] == "moonlet_ui"
    assert lines[1]["result"]["content"][0]["text"].startswith("통과(템플릿 steps)")


def test_every_profile_gets_check_ui():
    """그리핀은 프로필 도구로, 하네스 소속(노바·tf 모듈 대화)은 서버가 보내지 않아도 엔진이 더한다."""
    g = profile.PROFILES[profile.GRIFFIN]
    assert TOOLS[0] in g.tools and "moonlet_ui" in g.servers()
    for scope, tools in ((profile.TF_MODULE, ["Read", "Glob", "Grep"]), (profile.NOVA, []), (profile.NOVA, ["mcp__moonlet_nova__find_sessions"])):
        p = profile.of(scope).with_harness({"prompt": "p", "model": None, "tools": tools})
        assert p.tools[-1] == TOOLS[0] and p.tools.count(TOOLS[0]) == 1
        assert "moonlet_ui" in p.servers() and p.env == ()  # 창구 env는 주지 않는다
