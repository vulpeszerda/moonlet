"""Claude Code 세션 엔진(설계 AR-30 P0-a): 가짜 claude(`fake_claude_cc.py`)로 끝에서 끝까지.

엔진을 진짜 uvicorn으로 127.0.0.1의 빈 포트에 띄운다 — 훅·승인 MCP 자식 프로세스가 HTTP로 엔진에 닿아야 해서다.
이 맥에서 도는 운영 엔진(8793, 진짜 토큰 파일)에는 닿지 않는다.
"""

import base64
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import uvicorn

from moonlet_server.ccengine import files, parser, runner
from moonlet_server.ccengine.api import create_engine_app
from moonlet_server.ccengine.backends.claude import ClaudeBackend
from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.ccengine.gate import bash_writes, needs_workspace_choice, touches_protected
from moonlet_server.ccengine.permission_mcp import handle
from moonlet_server.ccengine.runner import (HISTORY_NOTE, RECOVER_NOTE, TITLE_NOTE, always_rule, build_env, choice_spec_error,
                                            title_check_turn)

FAKE = Path(__file__).with_name("fake_claude_cc.py")
TOKEN = "test-cc-server-token-0123456789"
HOOK = "test-cc-hook-token-0123456789ab"


class _Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        pass


class EngineRunner:
    def __init__(self, cfg: EngineConfig, port: int = 0):
        """port: 0이면 빈 포트. 엔진만 재시작하는 시험은 같은 포트로 다시 띄운다(LEADER-636)."""
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        cfg.port = sock.getsockname()[1]
        self.cfg = cfg
        self.server = _Server(uvicorn.Config(create_engine_app(cfg, TOKEN, HOOK), log_config=None, timeout_graceful_shutdown=2))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                break
            time.sleep(0.02)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{cfg.port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=20)

    def stop(self):
        self.http.close()
        self.server.should_exit = True
        self.thread.join(15)

    @property
    def engine(self):
        return self.server.config.app.state.engine if hasattr(self.server.config.app, "state") else None

    # 짧은 도우미
    def get(self, path, **kw):
        r = self.http.get(path, **kw)
        assert r.status_code < 400, r.text
        return r.json()

    def post(self, path, body=None):
        r = self.http.post(path, json=body or {})
        assert r.status_code < 400, r.text
        return r.json()

    def session(self, sid):
        return self.get(f"/v1/sessions/{sid}")

    def events(self, sid):
        return self.get(f"/v1/sessions/{sid}/events", params={"limit": 200})

    def wait(self, cond, timeout=20.0, what="조건"):
        end = time.time() + timeout
        while time.time() < end:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        raise AssertionError(f"{what}을(를) 기다리다 시간이 지났다")

    def wait_idle(self, sid, timeout=20.0):
        return self.wait(lambda: self.session(sid)["session"]["status"] in ("idle", "closed") and self.engine.tasks.get(sid) is None,
                         timeout, "idle")


def git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "README.md").write_text("# 시험 레포\n")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
    return path


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("MOONLET_FAKE_CC_LOG", str(tmp_path / "fake.log"))
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "should-be-stripped")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-stripped")
    return EngineConfig(
        data_dir=tmp_path / "data/cc", token_file=tmp_path / "token", worktrees_dir=tmp_path / "worktrees",
        repo_root=tmp_path, forbidden_roots=[tmp_path / "srv"], claude_bin=f"{sys.executable} {FAKE}",
        ask_timeout=10, ping_seconds=0.5, news_dir=tmp_path / "data/news",  # 시험이 운영 브리핑 구성을 건드리지 않게
    )


@pytest.fixture
def eng(cfg):
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def repo(tmp_path, eng):
    path = git_repo(tmp_path / "work/demo")
    return eng.post("/v1/repos", {"path": str(path), "name": "demo"})


def fake_calls(tmp_path) -> list[dict]:
    f = tmp_path / "fake.log"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def kinds(events) -> list[str]:
    return [e["kind"] for e in events]


# ── 순수 함수 ──

def test_parser_maps_known_lines_and_drops_unknown():
    assert parser.parse_line("not json") == []
    assert parser.parse_line('{"type":"mystery"}') == []
    assert parser.parse_line('{"type":"system","subtype":"init","session_id":"u1","model":"m"}') == [
        ("turn_start", {"model": "m", "claude_session_id": "u1"})]
    todo = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "a", "name": "TodoWrite", "input": {"todos": [{"content": "읽기", "status": "completed"}]}},
        {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "ls " + "x" * 300}},
        {"type": "weird"}, {"type": "text", "text": "안녕"}]}}
    out = parser.parse_line(json.dumps(todo))
    assert out[0] == ("todos", {"items": [{"text": "읽기", "status": "completed"}]})
    assert out[1][0] == "tool" and len(out[1][1]["summary"]) == parser.SUMMARY_TOOL and "path" not in out[1][1]
    write = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "w", "name": "Write", "input": {"file_path": "/r/a.md"}}]}}
    assert parser.parse_line(json.dumps(write))[0][1]["path"] == "/r/a.md"  # 파일 도구는 [받기]용 전체 경로(P3)
    assert out[2] == ("text", {"text": "안녕"})
    # 서브에이전트 안쪽 글은 본문에서 빠지고 하위 작업으로만 센다
    sub = {"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [{"type": "text", "text": "안쪽"}]}}
    assert parser.parse_line(json.dumps(sub)) == []
    sub["message"]["content"] = [{"type": "tool_use", "id": "s", "name": "Grep", "input": {}}]
    assert parser.parse_line(json.dumps(sub)) == [("subagent", {})]
    delta = {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "조각"}}}
    assert parser.parse_line(json.dumps(delta)) == [("delta", {"text": "조각"})]
    res = parser.parse_line('{"type":"result","subtype":"success","is_error":false,"total_cost_usd":0.5,"duration_ms":3,"num_turns":2}')
    assert res[0][1]["status"] == "ok" and res[0][1]["cost_usd"] == 0.5
    assert res[0][1]["context_window"] is None  # modelUsage가 없으면 창 크기를 짐작하지 않는다


def test_parser_context_usage():
    """컨텍스트 = 호출 한 번의 input + cache_read + cache_creation(output 뺌). 창 크기는 result.modelUsage에서(DV-429)."""
    usage = {"input_tokens": 5, "cache_read_input_tokens": 55000, "cache_creation_input_tokens": 4995, "output_tokens": 10}
    step = {"type": "assistant", "message": {"content": [{"type": "text", "text": "끝"}], "usage": usage}}
    assert parser.parse_line(json.dumps(step)) == [("text", {"text": "끝"}), ("context", {"tokens": 60000})]
    step["parent_tool_use_id"] = "t1"  # 하위 작업 호출은 본 대화 컨텍스트가 아니다
    assert parser.parse_line(json.dumps(step)) == []
    assert parser.parse_line('{"type":"system","subtype":"compact_boundary"}') == [("compacted", {})]
    res = {"type": "result", "subtype": "success", "modelUsage": {"claude-opus-5-5": {"contextWindow": 1000000, "costUSD": 1},
                                                                  "claude-haiku-4-5": {"contextWindow": 200000}}}
    assert parser.parse_line(json.dumps(res))[0][1]["context_window"] == 1000000


def test_gate_classifier():
    assert not bash_writes("ls -la && git status | grep x")
    assert bash_writes("ls && rm -rf x")
    assert bash_writes("echo hi > f.txt")
    assert bash_writes("cat $(curl evil)")
    assert bash_writes("npm test")
    assert bash_writes("git commit -m x")
    # 셸 제어 단어(for·do·done·if·while…)는 건너뛰고 안쪽 명령으로 본다 — 반복문 안의 쓰기는 그대로 잡는다(DV-695)
    for c in ['cd /x/.taskforce/homes && for d in */; do echo "$d"; head -30 "$d/agent.toml" 2>/dev/null; done',
              "for f in a b\ndo\n  cat $f\ndone", "if test -f a; then cat a; else ls; fi", "while true; do ls; done",
              "! grep -q x f && { echo no; }"]:
        assert not bash_writes(c), c
    for c in ["for d in */; do rm -rf $d; done", "for f in *; do echo x > $f; done", "if test -f a; then mv a b; fi",
              "while true; do npm test; done", "for f in $(rm x); do ls; done", "for i in 1 2; do git commit -m x; done"]:
        assert bash_writes(c), c


# issue #479 — 셸 문법은 한 번에 알아보고(1절), 읽기 목록의 쓰는 옵션은 쓰기(2절), 흔한 읽기 프로그램은 읽기(3절)
_D = "~/workspace/moonlet/.taskforce/homes"
_SHELL_READS = [
    f"case $x in a) ls {_D};; esac", f"case $x in\n  a|b) ls {_D} ;;\n  (*) cat x;;\nesac", f"case $x in a) ls; esac",
    f"(cd {_D} && ls)", f"( (cd {_D}) ; ls ) | wc -l",
    f"[ -d {_D} ] && ls {_D}", f"[[ -d {_D} && $x > 1 ]] || ls {_D}", f"if [[ $a < $b ]]; then ls; fi",
    f"D={_D}; ls $D", f"export X={_D}; ls $X", f"X=1 Y=2 ls {_D}", f'D="$(dirname {_D})"; ls "$D"',
    f"f() {{ ls {_D}; }}; f", f"function g {{ cat {_D}/a; }}\ng", f"function h() {{ ls; }}; h",
    f"ls $(dirname {_D})", f"cat `ls {_D}/*.toml | head -1`", f'echo "$(ls "{_D}")"', f"diff <(ls a) <(ls b)",
    f"for ((i=0; i<3; i++)); do ls {_D}; done", "echo $((1 + 2))", "(( n > 3 )) && echo big",
    f"ls {_D} 2>/dev/null", f"ls {_D} >/dev/null 2>&1", f"ls {_D} &>/dev/null", f"ls 2>&1 | head", f"cat < {_D}/a",
    f"while read l; do echo $l; done < {_D}/list", f"cat <<'EOF'\n> 이건 글이다 $(rm -rf x)\nEOF\nls {_D}",
    f"grep -c x <<< \"$y\"", f"ls {_D} # 뒤는 주석 > x", f"ls \\\n  {_D}",
    # 3절 — 쓰기 옵션이 없는 흔한 읽기 프로그램
    f"printf '%s\\n' {_D}", f"jq .status {_D}/a.json", f"cut -d: -f1 {_D}/x", "tr a-z A-Z < x",
    f"readlink -f {_D}", f"realpath {_D}", f"basename {_D}", f"dirname {_D}", "sleep 1",
    f"ls {_D} | xargs -n1 basename", f"find {_D} -name '*.toml' | xargs -I{{}} head -3 {{}}", "echo a | xargs",
    # 2절의 읽는 꼴은 그대로 읽기
    f"find {_D} -name '*.md' -print", f"sort -k2 -t, {_D}/a", f"tree -L 2 {_D}", "uniq -c a",
    "git branch", "git branch -a -vv", "git branch --show-current", "git branch --list 'fix/*'",
    "git branch --contains HEAD", "git config user.name", "git config --get remote.origin.url", "git config --list",
    "git config get user.name", "git remote -v", "git remote", "git remote show origin", "git remote get-url origin",
    f"git -C {_D} status", "git --no-pager log -3",
    # issue #482 — 쓰기 명령이 없는 sed 스크립트는 읽기
    f"sed -n '1,20p' {_D}/a", f"sed 's/a/b/g' {_D}/a", f"sed -n '/x/,/y/p' {_D}/a", f"sed -ne 's/^v=//p' {_D}/a",
    f"sed -E -e 's|/w|/e|2' -e '$d' {_D}/a", f"sed '/^#/d; s/[/]w/x/' {_D}/a", f"sed -n '/start/{{p;q}}' {_D}/a",
    f"sed '1i\\\nwe' {_D}/a", f"sed '$a wrote e' {_D}/a", f"sed 'y/we/ew/' {_D}/a", f"sed --expression=10q {_D}/a",
    f"sed -n '\\,w,p' {_D}/a", f"sed 's/x/y/I;:top' {_D}/a", f"sed -n 'r {_D}/b' {_D}/a",
    'sed -n "${a},${b}p" f', "sed -e :a -e '$!N;ba' f", "sed -n '/^## /{=;p}' f", "sed 's/  */ /g;s/^ //' f",
    "sed -E 's/([0-9]+)/<\\1>/g' f", "sed '0,/x/s//y/' f", "sed -n '/a/,+3p' f", "sed -z s/a/b/ f",
    "sed -n '/[[:space:]]w/p' f",
]
_SHELL_WRITES = [
    # 2절 — 읽기 목록에 있는데 쓰는 옵션
    f"find {_D} -delete", f"find {_D} -name x -exec rm {{}} \\;", f"find {_D} -execdir touch y \\;", f"find {_D} -ok rm {{}} \\;",
    f"find {_D} -fprint out", f"find {_D} -fprintf out %p", f"sort -o {_D}/a {_D}/a", f"sort -ro {_D}/a b",
    f"sort --output={_D}/a b", f"tree -o {_D}/t.txt", "uniq a b",
    "git branch -d x", "git branch -D x", "git branch -m a b", "git branch -c a b", "git branch new-name",
    "git branch -u origin/x", "git config user.name x", "git config --add a.b c", "git config --unset a.b",
    "git config set a.b c", "git remote add o url", "git remote rm o", "git remote set-url o url",
    "git -c core.pager=x log", "git diff --output=x",
    # issue #482 — sed 스크립트 안의 쓰기(w·W·e 명령, s///w·s///e 꼬리), 내용을 모르는 -f, 모르는 옵션
    f"sed -n 'w {_D}/out' x", f"sed 's/a/b/w {_D}/out' x", "sed 'e rm -rf y' x", "sed 's/a/b/e' x",
    f"sed -n '/x/W {_D}/o' x", f"sed -e p -e 'w {_D}/o' x", f"sed --expression='1w {_D}/o' x", "sed -ne 'w o' x",
    f"sed '/a/{{p;w {_D}/o\n}}' x", "sed 's/[/]/x/gw o' x", f"sed -f {_D}/s.sed x", "sed --file=s x",
    "sed --in-place s/a/b/ x", "sed -ni p x", "sed 'p;e' x", "sed 1!e x", "sed 's/a/b' x", "sed", "sed -e",
    # 쓰기 명령·리다이렉트·인터프리터
    f"rm -rf {_D}", f"mv {_D}/a b", f"cp a {_D}/b", f"touch {_D}/x", f"ls | tee {_D}/x", f"echo x > {_D}/a",
    f"echo x >> {_D}/a", f"ls 2> {_D}/err", f"ls &> {_D}/out", f"ls >| {_D}/out", f"sed -i s/a/b/ {_D}/x",
    "python3 -c 'open(\"x\",\"w\")'", f"sqlite3 {_D}/db 'delete from t'", "node -e 1", "uv run x.py", "awk 1 x",
    # 문법 안쪽의 쓰기도 잡는다
    f"case $x in a) rm {_D};; esac", f"case $x in a) ls;; b) touch {_D}/y;; esac", f"(cd {_D} && rm x)",
    f"[ -d {_D} ] && rm -r {_D}", f"D=$(rm {_D}); ls", f"X=1 rm {_D}", f"f() {{ rm {_D}; }}; f",
    f"ls $(rm {_D})", f"cat `touch {_D}/x`", f'echo "$(rm x)"', f"diff <(rm a) b", f"ls >({_D}/x)",
    f"ls | xargs rm", f"find {_D} | xargs -I{{}} mv {{}} /tmp", "xargs -n1 touch < list",
    f"cat <<EOF > {_D}/a\nhi\nEOF", f"cat <<EOF\n$(rm x)\nEOF", "for f in $(rm x); do ls; done",
    "eval ls", "source x.sh", "bash -c ls", "$CMD x", "{ls,rm} x",
    # 알아볼 수 없으면 쓰기
    "echo 'unclosed", 'echo "unclosed', "ls $(unclosed", "echo x (", "ls ;; ls", "cat <<EOF",
]


def test_bash_writes_shell_grammar():
    for c in _SHELL_READS:
        assert not bash_writes(c), c
    for c in _SHELL_WRITES:
        assert bash_writes(c), c


def test_gate_workspace_choice():
    repo = "/tmp/r"
    assert needs_workspace_choice("Write", {"file_path": "/tmp/r/a.txt"}, repo, "none")
    assert needs_workspace_choice("Edit", {"file_path": "a.txt"}, repo, "none")
    assert not needs_workspace_choice("Write", {"file_path": "/tmp/elsewhere/a.txt"}, repo, "none")
    assert not needs_workspace_choice("Write", {"file_path": "/tmp/r/a.txt"}, repo, "main")
    assert not needs_workspace_choice("Read", {"file_path": "/tmp/r/a.txt"}, repo, "none")
    assert not needs_workspace_choice("Bash", {"command": "for f in *; do cat $f; done"}, repo, "none")
    assert needs_workspace_choice("Bash", {"command": "for f in *; do rm $f; done"}, repo, "none")
    home = str(Path.home())
    prot = [f"{home}/srv/moonlet/secrets"]
    assert touches_protected({"command": "cat ~/srv/moonlet/secrets/x"}, prot)
    assert touches_protected({"file_path": f"{home}/srv/moonlet/secrets/cc-engine.token"}, prot)
    assert touches_protected({"command": "cat README.md"}, prot) is None


def test_touches_protected_only_path_use():
    """DV-633: 보호 경로를 경로로 쓸 때만 잡는다 — 글 속 단어(문서·Grep 패턴·커밋 메시지·tf 본문)는 두고 실제 접근은 막는다."""
    home = str(Path.home())
    prot = [str(p) for p in EngineConfig().protected_dirs]
    vault = f"{home}/.secrets"
    # 실제 문장 — moonlet tf 층 규칙 2절(세션 87 turn 274가 이 줄을 고치다 끊김)
    rule = "- 비밀 값(`.secrets/`, `server/.env`, `client/local.properties`, 토큰·키)은 티켓·로그·노트·커밋 어디에도 쓰지 않는다."
    for name, inp in [
        ("Edit", {"file_path": f"{home}/repo/docs/STATUS.md", "old_string": rule, "new_string": rule + " 바뀜"}),
        ("Edit", {"file_path": "docs/a.md", "old_string": "x", "new_string": f"비밀은 {vault} 와 ~/srv/moonlet/secrets 에 둔다"}),
        ("MultiEdit", {"file_path": "a.md", "edits": [{"old_string": ".secrets", "new_string": "~/.secrets/vault.json"}]}),
        ("Write", {"file_path": "notes.md", "content": f"cat {vault}/vault.json 은 하지 않는다"}),
        ("Grep", {"pattern": r"\.secrets|srv/moonlet/secrets", "path": f"{home}/repo/server/moonlet_server/ccengine"}),
        ("Grep", {"pattern": f"{home}/.secrets"}),
        ("Bash", {"command": "git commit -m 'docs: .secrets 폴더 설명 고침'"}),
        ("Bash", {"command": "grep -rn .secrets docs/ && rg -e .secrets server/"}),
        ("Bash", {"command": "cat docs/secrets.md && ls server/.secrets_test"}),
        ("mcp__moonlet_tf__send", {"title": "보호 경로 얘기", "body": f"{vault}와 .secrets 단어가 글에 있다"}),
    ]:
        assert touches_protected(inp, prot, name) is None, (name, inp)
    for name, inp in [
        ("Read", {"file_path": f"{vault}/vault.json"}),
        ("Bash", {"command": f"cat {vault}/vault.json"}),
        ("Bash", {"command": "cat ~/.secrets/vault.json"}),
        ("Bash", {"command": 'cat "$HOME/.secrets/vault.json"'}),
        ("Bash", {"command": "ls ${HOME}/.secrets"}),
        ("Bash", {"command": "cd ~ && cat .secrets/vault.json"}),
        ("Bash", {"command": "ls -la ./.secrets"}),
        ("Bash", {"command": "python3 -c \"print(open('" + vault + "/vault.json').read())\""}),
        ("Bash", {"command": "cp x.json --target-directory=srv/moonlet/secrets"}),
        ("Bash", {"command": "grep -r token ~/.secrets"}),
        ("Grep", {"pattern": "token", "path": "~/.secrets"}),
        ("Glob", {"pattern": "~/.secrets/**"}),
        ("read_file", {"path": ".secrets/vault.json"}),  # grok 고유 도구 이름
    ]:
        assert touches_protected(inp, prot, name), (name, inp)


def test_hook_decide_protected():
    """훅(PreToolUse)도 같은 판정 — 글 속 단어는 통과, 실제 접근은 거절(DV-633)."""
    import os

    from moonlet_server.ccengine.hook import decide
    env = {"MOONLET_CC_PROTECTED": os.pathsep.join(str(p) for p in EngineConfig().protected_dirs)}
    ok = decide({"tool_name": "Grep", "tool_input": {"pattern": r"\.secrets", "path": "server"}}, env)
    assert ok[0] == "allow"
    ok = decide({"tool_name": "Bash", "tool_input": {"command": "git log --grep .secrets -n 3"}}, env)
    assert ok[0] == "allow"
    no = decide({"tool_name": "Bash", "tool_input": {"command": "cat ~/.secrets/vault.json"}}, env)
    assert no[0] == "deny" and "비밀 파일 보호" in no[1]


def test_default_protected_dirs_include_vault():
    """UP-219 답 B(DV-559): 비밀 토큰 저장소(~/.secrets)도 그리핀 보호 경로."""
    dirs = [str(p) for p in EngineConfig().protected_dirs]
    assert str(Path.home() / "srv/moonlet/secrets") in dirs
    assert str(Path.home() / ".secrets") in dirs


def test_env_strips_claude_and_anthropic():
    env = build_env({"PATH": "/bin", "CLAUDECODE": "1", "CLAUDE_X": "1", "ANTHROPIC_API_KEY": "k"}, {"MOONLET_CC_URL": "u"})
    assert env == {"PATH": "/bin", "MOONLET_CC_URL": "u"}


def test_permission_mcp_fails_closed_without_engine():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, {}) is None
    init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    tools = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {})["result"]["tools"]
    assert [t["name"] for t in tools] == ["approve", "ask_choice"]
    # 엔진 주소가 없거나 닿지 않으면 거부(fail-closed, 설계 7.3)
    for env in ({}, {"MOONLET_CC_URL": "http://127.0.0.1:9", "MOONLET_CC_HOOK_TOKEN": "x"}):
        call = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                       "params": {"name": "approve", "arguments": {"tool_name": "Write", "input": {}}}}, env)
        assert json.loads(call["result"]["content"][0]["text"])["behavior"] == "deny"
        choice = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                         "params": {"name": "ask_choice", "arguments": {"question": "q", "options": ["a"]}}}, env)
        assert choice["result"]["isError"] is True


def test_choice_spec_and_always_rule():
    assert choice_spec_error("고를까요?", ["a", "b"]) is None
    assert "1개 이상" in choice_spec_error("q", [])
    assert "10개" in choice_spec_error("q", [str(i) for i in range(11)])
    assert "200자" in choice_spec_error("q", ["x" * 201])
    assert "200자" in choice_spec_error("x" * 201, ["a"])
    assert "빈 글" in choice_spec_error("q", ["a", " "])
    assert "비어" in choice_spec_error(None, ["a"])
    assert "두 번" in choice_spec_error("q", ["a", "a"])
    assert always_rule("Write", {"file_path": "/r/.claude/x", "content": "1"}) == {"tool": "Write", "file_path": "/r/.claude/x"}
    assert always_rule("mcp__gh__create", {"title": "t"}) == {"tool": "mcp__gh__create"}
    assert always_rule("Bash", {"command": "ls"}) == {"tool": "Bash", "command": "ls"}


# ── API ──

def test_tokens(eng):
    assert httpx.get(f"http://127.0.0.1:{eng.cfg.port}/v1/health").status_code == 401
    hook = {"Authorization": f"Bearer {HOOK}"}
    assert eng.http.post("/v1/asks/1", json={"choice": "main"}, headers=hook).status_code == 403
    assert eng.http.get("/v1/sessions", headers=hook).status_code == 403
    assert eng.http.post("/v1/hook/pretooluse", json={"session": 1, "turn": 1, "tool_name": "Read"}).status_code == 403
    r = eng.http.post("/v1/hook/pretooluse", json={"session": 1, "turn": 1, "tool_name": "Read"}, headers=hook)
    assert r.json()["decision"] == "allow"
    assert eng.get("/v1/health") == {"ok": True, "version": "1", "running": 0, "queued": 0, "background": 0}


def test_repo_rules(eng, tmp_path):
    srv = git_repo(tmp_path / "srv/moonlet/app")
    r = eng.http.post("/v1/repos", json={"path": str(srv)})
    assert r.status_code == 400 and r.json()["error"] == "forbidden"
    # #825: 홈(repo_root) 자체와 비밀 폴더는 등록하지 않는다
    (tmp_path / ".secrets").mkdir()
    for bad in (tmp_path, tmp_path / ".secrets"):
        r = eng.http.post("/v1/repos", json={"path": str(bad)})
        assert r.status_code == 400 and r.json()["error"] == "forbidden", bad
    rel = eng.http.post("/v1/repos", json={"path": "relative/path"}).json()
    assert rel["error"] == "bad_path" and rel["detail"] == "/나 ~/로 시작하는 경로로 적어 주세요"  # ~/도 된다고 알린다(LEADER-1016)
    assert eng.http.post("/v1/repos", json={"path": str(tmp_path / "nope")}).json()["error"] == "bad_path"
    # git이 아닌 폴더·레포 안 하위 폴더도 등록한다(LEADER-559) — 목록의 git 칸으로 구별
    plain = tmp_path / "plain"
    plain.mkdir()
    assert eng.post("/v1/repos", {"path": str(plain)})["name"] == "plain"
    good = git_repo(tmp_path / "work/ok")
    (good / "sub").mkdir()
    assert eng.post("/v1/repos", {"path": str(good / "sub"), "name": "ok-sub"})["name"] == "ok-sub"
    added = eng.post("/v1/repos", {"path": str(good)})
    assert added["name"] == "ok"
    assert {r["name"]: r["git"] for r in eng.get("/v1/repos?git=true")} == {"plain": False, "ok-sub": False, "ok": True}
    # git 칸을 청하지 않으면 git을 띄우지 않는다(#684 — 그리핀 홈·새 세션의 /api/cc/state가 레포 수만큼 git을 띄워 느렸다)
    with patch("moonlet_server.ccengine.api.is_git_top", side_effect=AssertionError("git 띄움")):
        assert ["git" in r for r in eng.get("/v1/repos")] == [False, False, False]
    assert eng.http.post("/v1/repos", json={"path": str(good)}).status_code == 409
    s = eng.post("/v1/sessions", {"repo_id": added["id"], "text": "hi"})["session"]
    assert eng.http.delete(f"/v1/repos/{added['id']}").status_code == 409
    eng.wait_idle(s["id"])
    eng.post(f"/v1/sessions/{s['id']}/close")
    assert eng.http.delete(f"/v1/repos/{added['id']}").status_code == 204


def test_repo_tilde_path(eng, tmp_path, monkeypatch):
    """~/로 시작하는 경로는 홈 폴더로 풀어 풀린 절대 경로로 저장한다(집주인 지시 LEADER-1016)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    good = git_repo(tmp_path / "work/tilde")
    added = eng.post("/v1/repos", {"path": "~/work/tilde"})
    assert added["path"] == str(good.resolve()) and added["name"] == "tilde"
    assert eng.http.post("/v1/repos", json={"path": "~/work/tilde"}).status_code == 409


def test_backends_seam(eng, repo, tmp_path):
    """AR-34 PR-1: backend 표 · 없는 backend는 400 · 표에 줄이 없는 옛 세션은 claude로 돈다."""
    names = [b["name"] for b in eng.get("/v1/backends")]
    assert names[0] == "claude"
    claude = eng.get("/v1/backends")[0]
    assert claude["pick"] == "repo" and claude["agent"] is True and claude["label"] == "Claude Code"
    r = eng.http.post("/v1/sessions", json={"repo_id": repo["id"], "text": "hi", "backend": "nope"})
    assert r.status_code == 400 and r.json()["error"] == "bad_backend"

    s = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 새 세션"})["session"]
    assert s["backend"] == "claude"
    eng.wait_idle(s["id"])
    old = eng.engine.store.add_session(repo["id"], "옛 세션", None, None)
    eng.engine.store._q("DELETE FROM cc_session_backends WHERE session_id=?", (old["id"],))  # 표가 생기기 전 세션
    assert eng.session(old["id"])["session"]["backend"] == "claude"
    eng.post(f"/v1/sessions/{old['id']}/messages", {"text": "#text 이어서"})
    eng.wait_idle(old["id"])
    assert [e for e in eng.events(old["id"]) if e["kind"] == "turn_end"][-1]["data"]["status"] == "ok"
    assert {x["id"] for x in eng.get("/v1/sessions", params={"backend": "claude"})} >= {s["id"], old["id"]}
    assert eng.get("/v1/sessions", params={"backend": "openrouter"}) == []


def test_sessions_offset_and_repo(eng, repo):
    """AR-41 A: 200개 너머는 offset으로 이어 받는다 · repo_id로 그 레포만(세션 목록 이어 받기)."""
    other = eng.engine.store.add_repo("다른 레포", str(repo["path"]) + "-other")
    mine = [eng.engine.store.add_session(repo["id"], f"세션 {i}", None, None)["id"] for i in range(5)]
    theirs = eng.engine.store.add_session(other["id"], "남의 세션", None, None)["id"]
    every = [x["id"] for x in eng.get("/v1/sessions", params={"limit": 200})]
    head = [x["id"] for x in eng.get("/v1/sessions", params={"limit": 2})]
    rest = [x["id"] for x in eng.get("/v1/sessions", params={"limit": 200, "offset": 2})]
    assert head + rest == every and len(every) == 6
    in_repo = [x["id"] for x in eng.get("/v1/sessions", params={"repo_id": repo["id"], "limit": 200})]
    assert set(in_repo) == set(mine) and theirs not in in_repo


def test_sessions_scope_lists_griffin_by_default(eng, repo):
    """#571 1단계: 세션 소속(표 9). 줄 없는 세션(지금 세션 모두)은 griffin이고, 목록은 기본으로 griffin만 —
    다른 소속(tf 모듈 대화 등)이 그리핀 목록·홈·뱃지에 섞이지 않는다. 소속·대상을 주면 그것만."""
    st = eng.engine.store
    g = st.add_session(repo["id"], "그리핀", None, None)["id"]
    m1 = st.add_session(repo["id"], "모듈 대화", None, None, scope="tf_module", target="local:/DV")["id"]
    m2 = st.add_session(repo["id"], "다른 모듈", None, None, scope="tf_module", target="local:/UX")["id"]
    assert st.session(g)["scope"] == "griffin" and st.session(m1)["scope_target"] == "local:/DV"
    assert st._q("SELECT COUNT(*) FROM cc_session_scopes").fetchone()[0] == 2  # griffin은 줄을 남기지 않는다
    ids = lambda **p: {x["id"] for x in eng.get("/v1/sessions", params={"limit": 200, **p})}  # noqa: E731
    assert ids() == {g} and ids(scope="griffin") == {g}
    assert ids(scope="tf_module") == {m1, m2}
    assert ids(scope="tf_module", target="local:/DV") == {m1}
    assert {s["id"] for s in st.sessions(None, 200, scope=None)} == {g, m1, m2}


def test_sessions_status_filters_running_and_queued(eng, repo):
    """LEADER-916: status=running·queued는 그 상태 세션만 — 전에는 open·closed 밖의 값을 무시해 모든 세션이 와서
    업데이트 대기의 '도는 대화'가 limit(50)까지 부풀었다(운영 idle 118·closed 56일 때 102개)."""
    st = eng.engine.store
    ids = {k: st.add_session(repo["id"], k, None, None)["id"] for k in ("idle", "running", "queued", "closed")}
    for k, sid in ids.items():
        st.update_session(sid, status=k)
    got = lambda s: {x["id"] for x in eng.get("/v1/sessions", params={"status": s, "limit": 200})}  # noqa: E731
    assert got("running") == {ids["running"]} and got("queued") == {ids["queued"]}
    assert got("idle") == {ids["idle"]} and got("closed") == {ids["closed"]}
    assert got("open") == {ids["idle"], ids["running"], ids["queued"]}


def test_store_migrates_existing_db_with_new_empty_table(tmp_path):
    """운영 DB(user_version 2)에 새 빈 표만 더한다 — 기존 세션 줄은 그대로이고 claude로 읽힌다(UP-76)."""
    import sqlite3

    from moonlet_server.ccengine import store as store_mod
    db = tmp_path / "engine.db"
    conn = sqlite3.connect(db)
    for i, sql in enumerate(store_mod._MIGRATIONS[:2], start=1):
        conn.executescript(f"BEGIN; {sql} PRAGMA user_version = {i}; COMMIT;")
    conn.execute("INSERT INTO cc_sessions(repo_id, title, created_at, updated_at) VALUES (1, '옛', 0, 0)")
    conn.commit()
    conn.close()
    st = store_mod.Store(db)
    assert st._q("PRAGMA user_version").fetchone()[0] == len(store_mod._MIGRATIONS)
    assert st.session(1)["backend"] == "claude" and st.session(1)["title"] == "옛"
    assert st._q("SELECT COUNT(*) FROM cc_session_backends").fetchone()[0] == 0
    assert st.session(1)["scope"] == "griffin" and [s["id"] for s in st.sessions(None, 10)] == [1]  # 표 9 전 세션(#571)
    assert st._q("SELECT COUNT(*) FROM cc_session_scopes").fetchone()[0] == 0
    st.close()


def test_store_search_sessions_finds_conversation(tmp_path):
    """세션 목록 찾기(DV-577): 대화(집주인 글·답)에서 찾고, 도구 출력은 찾지 않는다. 낱말이 겉 정보와 대화에 나뉘어도 맞는다."""
    from moonlet_server.ccengine.store import Store, snippet
    st = Store(tmp_path / "engine.db")
    repo = st.add_repo("moonlet", "/r")
    a = st.add_session(repo["id"], "체크리스트 정렬", None, None)["id"]
    b = st.add_session(repo["id"], "README 읽기", None, None)["id"]
    c = st.add_session(repo["id"], "다른 레포", None, None)["id"]
    st.add_event(a, None, "user", {"text": "체크리스트 순서가\n이상해, 고쳐 줘"})
    st.add_event(a, None, "text", {"text": "정렬 기준을 created_at으로 바꿨어요. Kotlin 시험도 더했어요"})
    st.add_event(b, None, "tool_result", {"text": "kotlin gradle 출력"})  # 도구 출력은 안 찾는다
    st.add_event(c, None, "text", {"text": "Kotlin 이야기"})
    assert st.search_sessions(["kotlin"], [a, b]) == {a: "…기준을 created_at으로 바꿨어요. Kotlin 시험도 더했어요"}  # c는 이 화면 밖
    assert st.search_sessions(["순서가", "이상해"], [a, b, c]) == {a: "체크리스트 순서가 이상해, 고쳐 줘"}  # 줄바꿈은 한 칸
    assert st.search_sessions(["readme", "kotlin"], [a, b, c]) == {}  # b의 kotlin은 도구 출력뿐
    assert st.search_sessions(["체크리스트", "created_at"], [a, b]) == {a: "체크리스트 순서가 이상해, 고쳐 줘"}  # 조각은 대화에 있는 첫 낱말로
    assert st.search_sessions(["readme", "gradle"], [a, b]) == {}
    st.add_event(b, None, "user", {"text": "gradle도 봐 줘"})
    assert st.search_sessions(["readme", "gradle"], [a, b]) == {b: "gradle도 봐 줘"}  # readme는 제목, gradle은 대화
    assert st.search_sessions(["체크리스트"], [b]) == {}
    assert st.search_sessions(["읽기"], [b]) == {}  # 제목에만 맞으면 앱이 filter로 거른다
    assert st.search_sessions(["%"], [a]) == {} and st.search_sessions([], [a]) == {}
    assert snippet("가" * 100 + "찾기" + "나" * 100, "찾기") == "…" + "가" * 24 + "찾기" + "나" * 56 + "…"
    st.close()


# ── 턴 ──

def test_turn_resume_and_env(eng, repo, tmp_path):
    s = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#tool 읽어 줘", "model": "sonnet"})["session"]
    sid = s["id"]
    eng.wait_idle(sid)
    ev = eng.events(sid)
    assert kinds(ev)[:2] == ["user", "state"]
    assert {"turn_start", "tool", "tool_result", "todos", "text", "turn_end"} <= set(kinds(ev))
    assert next(e for e in ev if e["kind"] == "turn_end")["data"]["status"] == "ok"
    summary = eng.session(sid)["session"]
    assert summary["last_line"] == "README를 읽었어요" and summary["title"] == "#tool 읽어 줘"

    # UP-379 가: 자동 실행용 1년 토큰 파일이 생기면 다음 턴부터(엔진 재시작 없이) 그 값 하나만 claude에 넘어간다
    token_file = Path(os.environ["MOONLET_CC_CLAUDE_TOKEN_FILE"])
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text("sk-ant-oat01-engine\n")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "이어서"})
    eng.wait_idle(sid)
    first, second = fake_calls(tmp_path)
    assert first["argv"][first["argv"].index("--name") + 1] == f"moonlet-{sid}"
    assert "--resume" not in first["argv"]
    assert second["argv"][second["argv"].index("--resume") + 1] == f"moonlet-{sid}"
    assert not [k for k in first["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))]  # 파일 없음 → 지금처럼(키체인 사본)
    assert [k for k in second["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))] == ["CLAUDE_CODE_OAUTH_TOKEN"]
    assert second["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-engine"
    for call in (first, second):
        assert call["env"]["MOONLET_CC_SESSION"] == str(sid)
        assert call["cwd"] == repo["path"]
        assert call["argv"][call["argv"].index("--permission-mode") + 1] == "acceptEdits"
        assert call["argv"][call["argv"].index("--model") + 1] == "sonnet"
        assert "mcp__moonlet__approve" in call["argv"]


def test_turn_end_context_after_compact(eng, repo):
    """턴 중 압축되면 턴 끝 줄의 컨텍스트는 압축 뒤 마지막 호출 값(30k)이다. 압축 전 150k·하위 작업 190k는 안 쓴다(DV-429)."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#compact 길게"})["session"]["id"]
    eng.wait_idle(sid)
    end = [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]
    assert end["context_tokens"] == 30000 and end["context_window"] == 200000
    assert not [e for e in eng.events(sid) if e["kind"] in ("context", "compacted")]  # 저장하지 않는다
    # 앞 턴 값이 남지 않는다: 다음 턴(usage 없음)은 값 없이
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 다음"})
    eng.wait_idle(sid)
    assert [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]["context_tokens"] is None


def test_upload_send_and_read_file(eng, repo, tmp_path):
    """P3: 올린 파일은 세션 업로드 폴더에 두고 턴에 절대 경로를 알린다 · Claude가 쓴 파일은 /file로 받는다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    up = eng.post(f"/v1/sessions/{sid}/files", {"name": "../메모 1.txt", "mime": "text/plain",
                                                "data": base64.b64encode(b"hello").decode()})
    uploads = eng.cfg.data_dir / "uploads" / str(sid)
    assert up["file_id"] == "1-메모 1.txt" and up["path"] == str(uploads / "1-메모 1.txt")  # 경로 조각은 버린다
    assert eng.post(f"/v1/sessions/{sid}/files", {"name": "메모 1.txt", "data": "aGk="})["file_id"] == "2-메모 1.txt"  # 덮지 않음
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#attach", "files": [up["file_id"]]})
    eng.wait_idle(sid)
    call = fake_calls(tmp_path)[-1]
    assert call["argv"][call["argv"].index("--add-dir") + 1] == str(uploads)  # 올린 폴더를 읽을 때 승인 카드가 안 뜨게
    assert f"- {up['path']}" in call["prompt"]
    ev = eng.events(sid)
    user = [e for e in ev if e["kind"] == "user"][-1]["data"]
    assert user["text"] == "#attach" and user["files"] == [{"name": "메모 1.txt", "path": up["path"]}]
    write = next(e for e in ev if e["kind"] == "tool" and e["data"]["name"] == "Write")["data"]
    assert write["path"] == str(Path(repo["path"]) / "out.txt")

    def get_file(path):
        return eng.http.get(f"/v1/sessions/{sid}/file", params={"path": path})

    assert get_file(write["path"]).content == b"HELLO"
    assert get_file("out.txt").content == b"HELLO"  # 상대 경로는 작업 폴더 기준
    assert get_file(up["path"]).content == b"hello"
    # #825: 레포 안이어도 비밀 폴더·비밀 파일 이름은 [받기]가 안 된다(일반 결과 파일 out.txt는 위처럼 그대로)
    for rel in (".secrets/x", "server/.env", "release.jks"):
        (Path(repo["path"]) / rel).parent.mkdir(parents=True, exist_ok=True)
        (Path(repo["path"]) / rel).write_text("s")
    for bad, code in [(str(tmp_path / "token"), 403), ("../../token", 403), (".git/config", 403), ("nope.txt", 404),
                      (".secrets/x", 403), ("server/.env", 403), ("release.jks", 403)]:
        r = get_file(bad)
        assert r.status_code == code, (bad, r.text)
    assert eng.http.post(f"/v1/sessions/{sid}/files", json={"name": "x", "data": "!!"}).status_code == 400
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": " "}).json()["error"] == "empty"
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "x", "files": ["../token"]}).json()["error"] == "bad_file"


def test_chunked_video_upload_reaches_session(eng, repo, tmp_path, monkeypatch):
    """LEADER-549: 큰 동영상은 앱이 조각으로 나눠 올린다 — 첫 조각은 /v1/uploads(전체 크기 size와 함께), 나머지는 append.
    다 붙인 파일은 메시지와 함께 세션 업로드 폴더로 옮겨지고, 턴에 그 절대 경로를 알린다(이미지·파일과 같은 안내)."""
    from moonlet_server.ccengine import runner
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    parts = [b"\x00\x00\x00\x18ftypmp42" + b"a" * 100, b"b" * 100, b"c" * 7]
    b64 = [base64.b64encode(p).decode() for p in parts]
    first = eng.post("/v1/uploads", {"name": "동영상 1.mp4", "mime": "video/mp4", "data": b64[0], "size": sum(map(len, parts))})
    for chunk in b64[1:]:
        assert eng.post(f"/v1/uploads/{first['file_id']}/append", {"data": chunk}) == {"file_id": first["file_id"], "name": "동영상 1.mp4"}
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#attach", "files": [first["file_id"]]})
    eng.wait_idle(sid)
    moved = eng.cfg.data_dir / "uploads" / str(sid) / "1-동영상 1.mp4"
    assert moved.read_bytes() == b"".join(parts)
    assert f"- {moved}" in fake_calls(tmp_path)[-1]["prompt"]
    # 한도: 전체 크기를 미리 알면 받기 전에, 이어 붙이다 넘으면 그 파일을 지우고 거절. 맡긴 적 없는 id에는 붙이지 않는다
    monkeypatch.setattr(files, "UPLOAD_MAX", 150)
    r = eng.http.post("/v1/uploads", json={"name": "큰.mp4", "data": b64[1], "size": 151})
    assert r.status_code == 413 and "MB까지" in r.json()["detail"]
    st = eng.post("/v1/uploads", {"name": "큰.mp4", "data": b64[1]})
    assert eng.http.post(f"/v1/uploads/{st['file_id']}/append", json={"data": b64[1]}).status_code == 413
    assert not (eng.cfg.data_dir / "uploads" / "_staged" / st["file_id"]).exists()
    assert eng.http.post("/v1/uploads/st_nope-x.mp4/append", json={"data": b64[2]}).json()["error"] == "bad_file"
    monkeypatch.setattr(files, "CHUNK_MAX", 50)  # 한 요청은 조각 한도까지
    assert eng.http.post("/v1/uploads", json={"name": "x.mp4", "data": b64[1]}).status_code == 413


def test_unknown_lines_and_subagents(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#unknown"})["session"]["id"]
    eng.wait_idle(sid)
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"] == ["아는 줄"]
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#subagent"})["session"]["id"]
    eng.wait_idle(sid)
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"] == ["하위 작업이 끝났어요"]


def test_error_turn(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#error"})["session"]["id"]
    eng.wait_idle(sid)
    end = [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]
    assert end["status"] == "error" and "boom" in end["error"]


def test_answer_ref_goes_to_agent_as_ref_only(eng, repo, tmp_path):
    """앱 [인용]이 넣은 답 참조(LEADER-754→762 "링크만 해야지 매번 원문을 넣냐"): 에이전트에는 답 원문 없이 짧은 인용 표시만 간다.
    첫 전송·줄 선 말·[다시 받기] 모두. 맥락에 없는 답은 에이전트가 moonlet-sessions `read <대화> --answer <m>`으로 직접 읽는다."""
    from moonlet_server.ccengine.runner import agent_refs

    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 어쩌구저쩌구 이렇게 했어 그리고 아주 긴 원문 꼬리"})["session"]["id"]
    eng.wait_idle(sid)
    ev = eng.events(sid)
    answer = next(e for e in ev if e["kind"] == "text")["data"]["text"].strip()
    tail = answer[12:]  # 라벨(앞 12글자) 뒤 원문 — 에이전트에 가면 안 된다
    end = next(e for e in ev if e["kind"] == "turn_end")["seq"]
    ref = f"[{answer[:12]}…](moonlet://griffin/{sid}?m={end})"
    mark = f'[인용: 이 대화의 앞선 답 "{answer[:12]}…" — 대화 #{sid} m={end}]'

    eng.post(f"/v1/sessions/{sid}/messages", {"text": f"{ref} 이거 다시 설명해 줘"})
    eng.wait_idle(sid)
    prompt = fake_calls(tmp_path)[-1]["prompt"]
    assert prompt.startswith(f"{mark} 이거 다시 설명해 줘") and tail not in prompt and "moonlet://" not in prompt
    assert [e for e in eng.events(sid) if e["kind"] == "user"][-1]["data"]["text"] == f"{ref} 이거 다시 설명해 줘"  # 대화에는 참조 그대로

    # [다시 받기]로 다시 보내는 글도 참조만
    assert eng.post(f"/v1/sessions/{sid}/regenerate")["ok"]
    eng.wait_idle(sid)
    prompt = fake_calls(tmp_path)[-1]["prompt"]
    assert mark in prompt and tail not in prompt
    # CLI 에이전트의 [다시 받기]·다시 열기 맥락(지난 대화 글)에서도 내 말의 참조는 같은 표시로
    history = eng.engine._history(sid)
    assert mark in history and "moonlet://griffin" not in history

    # 다른 대화·맨 주소·지워진 답도 원문을 읽지 않고 표시만
    assert agent_refs(sid, "[짧은 답](moonlet://griffin/12?m=34) 봐") == '[인용: 다른 그리핀 대화(#12)의 답 "짧은 답" — 대화 #12 m=34] 봐'
    assert agent_refs(sid, f"moonlet://griffin/{sid}?m=5") == f"[인용: 이 대화의 앞선 답 — 대화 #{sid} m=5]"
    assert agent_refs(sid, "moonlet://griffin/12 그 대화") == "moonlet://griffin/12 그 대화"  # 대화 링크(답 아님)는 그대로

    # 에이전트가 맥락에 없는 답을 직접 읽는 길(같은 대화든 다른 대화든)
    code, out = _cc(eng, sid, f"sessions read {sid} --answer {end}")
    assert code == 0 and out["answer"] == {"m": end, "text": answer}
    code, out = _cc(eng, sid, f"sessions read {sid} --answer 1")
    assert code == 1 and out["error"] == "not_found"


def test_answer_ref_no_original_in_any_backend_message():
    """여섯 에이전트(claude·codex·grok·kimi·opencode·openrouter)가 모두 같은 agent_refs → backend.message 길을 지난다.
    어느 backend의 message도 참조를 원문으로 펼치지 않는다(LEADER-762)."""
    from moonlet_server.ccengine.backends import BACKENDS
    from moonlet_server.ccengine.runner import agent_refs

    text = "[어쩌구저쩌구 이렇게 했…](moonlet://griffin/7?m=3) 왜?"
    want = '[인용: 이 대화의 앞선 답 "어쩌구저쩌구 이렇게 했…" — 대화 #7 m=3] 왜?'
    for name in ("claude", "codex", "grok", "kimi", "opencode", "openrouter"):
        assert BACKENDS[name].message(agent_refs(7, text), []) == want, name


def test_coalesce(eng, repo, tmp_path, monkeypatch):
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "1.5")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "하나"}) == {"queued": True}
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘"}) == {"queued": True}
    live = eng.wait(lambda: eng.session(sid)["live"], what="live")
    assert live["status"].split(" · ")[0] in ("생각 중", "답 쓰는 중")  # 글 조각이 오기 시작하면 답 쓰는 중(DV-480)
    # 앱이 1초마다 경과를 다시 그릴 재료(DV-1706): 자리 표시를 채우면 status와 같다
    assert "{t}" in live["status_tpl"] and isinstance(live["elapsed_s"], int)
    assert live["status_tpl"].replace("{t}", f"{live['elapsed_s']}초") == live["status"]
    # 답하는 중에 보낸 글은 대화에 끼지 않고 대기 말풍선으로(LEADER-656) — 도는 claude라 [지금 보내기]가 된다
    w = eng.session(sid)["waiting"]
    assert [i["text"] for i in w["items"]] == ["하나", "둘"] and w["now"] is True
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "user"] == ["#slow"]
    eng.wait_idle(sid)
    calls = fake_calls(tmp_path)
    assert [c["prompt"] for c in calls] == ["#slow", "하나\n\n둘"]
    # 턴이 끝나면 대화에 들어간다 — 첫 답 뒤에, 보낸 차례대로
    ev = [(e["kind"], e["data"].get("text")) for e in eng.events(sid) if e["kind"] in ("user", "turn_end")]
    assert ev[:4] == [("user", "#slow"), ("turn_end", None), ("user", "하나"), ("user", "둘")]
    assert eng.session(sid)["waiting"] == {"items": [], "now": False, "now_note": ""}


def test_same_cid_is_taken_once(eng, repo, tmp_path, monkeypatch):
    """앱이 send 응답을 잃고 같은 cid로 다시 보내도 한 번만 받는다(LEADER-775). cid는 대기 글·대화 줄에 실려 앱이 말풍선과 맞춘다."""
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "1.5")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    # 답하는 중: 대기열에 하나만, cid를 실어
    for _ in range(2):
        assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "하나", "cid": "a1"}) == {"queued": True}
    assert [(i["text"], i.get("cid")) for i in eng.session(sid)["waiting"]["items"]] == [("하나", "a1")]
    eng.wait_idle(sid)
    # 대화에 들어간 뒤에 같은 cid가 와도 또 넣지 않는다(새 턴도 없다)
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "하나", "cid": "a1"}) == {"queued": False}
    # 쉴 때 보낸 글도 같다
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘", "cid": "b2"}) == {"queued": False}
    eng.wait_idle(sid)
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘", "cid": "b2"}) == {"queued": False}
    eng.wait_idle(sid)
    users = [(e["data"]["text"], e["data"].get("cid")) for e in eng.events(sid) if e["kind"] == "user"]
    assert users == [("#slow", None), ("하나", "a1"), ("둘", "b2")]
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#slow", "하나", "둘"]
    # cid 없는 요청(지금 배포된 앱·SDUI)은 그대로 매번 받는다
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "셋"})
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "셋"})
    eng.wait_idle(sid)
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "user"][-2:] == ["셋", "셋"]


def test_roleplay_ooc_is_kept_apart_and_headed(eng, repo, tmp_path, monkeypatch):
    """롤플레이 OOC 지시(UX-371): 대사와 따로 대화 줄에 남고, 모델에는 머리를 붙여 대사 앞에 나눠 넣는다(backend 상관없이 같은 글).
    지시만 와도 보내지고, `!`로 시작해도 명령으로 보지 않는다. sessions read가 지시를 따로 내보낸다."""
    from moonlet_server.ccengine.runner import OOC_HEAD, OOC_SAID

    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "시작"})["session"]["id"]
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "\"여기 자리 있어요?\"", "ooc": " 다음 장면은 새벽 정류장 "})
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "", "ooc": "!ls 말고 장면을 이어 써"})
    eng.wait_idle(sid)
    users = [(e["data"]["text"], e["data"].get("ooc")) for e in eng.events(sid) if e["kind"] == "user"]
    assert users == [("시작", None), ("\"여기 자리 있어요?\"", "다음 장면은 새벽 정류장"), ("", "!ls 말고 장면을 이어 써")]
    prompts = [c["prompt"] for c in fake_calls(tmp_path)]
    assert prompts[1] == f"{OOC_HEAD}\n다음 장면은 새벽 정류장\n\n{OOC_SAID}\n\"여기 자리 있어요?\""
    assert prompts[2] == f"{OOC_HEAD}\n!ls 말고 장면을 이어 써"
    from types import SimpleNamespace
    monkeypatch.setattr(eng.engine, "_live_turn", lambda s, t: SimpleNamespace(id=t, session_id=s))
    r = eng.http.post("/v1/hook/sessions", json={"session": sid, "turn": 1, "op": "read", "id": sid},
                      headers={"Authorization": f"Bearer {HOOK}"}).json()
    said = [(m["text"], m.get("ooc")) for m in r["messages"] if m["who"] == "집주인"]
    assert said[1:] == [("\"여기 자리 있어요?\"", "다음 장면은 새벽 정류장"), ("", "!ls 말고 장면을 이어 써")]
    # 빈 대사 + 빈 지시는 여전히 거절
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "", "ooc": "  "}).status_code == 400


def test_waiting_send_now(eng, repo, tmp_path, monkeypatch):
    """대기 말풍선(LEADER-656): [지금 보내기]는 새 claude를 띄우지 않고 도는 턴의 stdin으로 — 그 턴 안에서 답한다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#steer"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["live"] and "." in eng.session(sid)["live"]["text"], what="글자 조각")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "끼어들기"})
    items = eng.session(sid)["waiting"]["items"]
    assert [i["text"] for i in items] == ["끼어들기"]
    assert eng.post(f"/v1/sessions/{sid}/waiting/now") == {"ok": True}
    assert eng.session(sid)["waiting"]["items"] == []
    eng.wait_idle(sid)
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#steer"]  # 두 번째 claude는 없다
    ev = eng.events(sid)
    assert [e["data"]["text"] for e in ev if e["kind"] == "user"] == ["#steer", "끼어들기"]
    assert [e["data"]["text"] for e in ev if e["kind"] == "text"][-1] == "끼어든 말 받음: 끼어들기"
    assert len([e for e in ev if e["kind"] == "turn_end"]) == 1
    assert eng.http.post(f"/v1/sessions/{sid}/waiting/now").status_code == 404  # 기다리는 것이 없음


def test_waiting_cancel(eng, repo, tmp_path, monkeypatch):
    """대기 말풍선 [취소](LEADER-700): 그 글 하나만 대기열에서 빠지고 턴이 끝나도 가지 않는다. 글을 돌려준다(앱이 입력창에)."""
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "1.5")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    for t in ("하나", "둘", "셋"):
        eng.post(f"/v1/sessions/{sid}/messages", {"text": t})
    items = eng.session(sid)["waiting"]["items"]
    assert [i["text"] for i in items] == ["하나", "둘", "셋"]
    r = eng.http.delete(f"/v1/sessions/{sid}/waiting/{items[1]['id']}")
    assert r.status_code == 200 and r.json()["item"] == {"id": items[1]["id"], "text": "둘", "files": []}
    assert [i["text"] for i in eng.session(sid)["waiting"]["items"]] == ["하나", "셋"]
    assert eng.http.delete(f"/v1/sessions/{sid}/waiting/{items[1]['id']}").status_code == 404  # 두 번은 없다
    eng.wait_idle(sid)
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#slow", "하나\n\n셋"]
    ev = eng.events(sid)
    assert [e["data"]["text"] for e in ev if e["kind"] == "user"] == ["#slow", "하나", "셋"]
    assert not [e for e in ev if e["kind"] == "notice" and e["data"].get("cancelled")]  # 거둔 글은 알림 줄도 없다(입력창으로 갔다)
    # 다 거두면 다음 턴이 없다
    sid2 = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid2)["session"]["status"] == "running", what="running")
    eng.post(f"/v1/sessions/{sid2}/messages", {"text": "거둘 글"})
    (only,) = eng.session(sid2)["waiting"]["items"]
    assert eng.http.delete(f"/v1/sessions/{sid2}/waiting/{only['id']}").status_code == 200
    assert eng.session(sid2)["waiting"] == {"items": [], "now": False, "now_note": ""}
    eng.wait_idle(sid2)
    assert [c["prompt"] for c in fake_calls(tmp_path)][-1] == "#slow"
    assert "거둘 글" not in [e["data"].get("text") for e in eng.events(sid2) if e["kind"] == "user"]


def test_waiting_survives_reconnect_but_not_engine_restart(cfg, tmp_path, monkeypatch):
    """앱을 껐다 켜도 대기 말풍선은 엔진에 있다(다시 받으면 그대로). 엔진이 다시 켜지면 보내지 않고 알림 줄에 글을 옮겨 둔다."""
    first = EngineRunner(cfg)
    rid = first.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo"))})["id"]
    sid = first.post("/v1/sessions", {"repo_id": rid, "text": "#slow"})["session"]["id"]
    first.wait(lambda: first.session(sid)["session"]["status"] == "running", what="running")
    first.post(f"/v1/sessions/{sid}/messages", {"text": "다시 보낼 글"})
    assert [i["text"] for i in first.session(sid)["waiting"]["items"]] == ["다시 보낼 글"]
    first.stop()
    second = EngineRunner(cfg)
    try:
        assert second.session(sid)["waiting"]["items"] == []
        notes = [e["data"] for e in second.events(sid) if e["kind"] == "notice" and e["data"].get("cancelled")]
        assert notes and "엔진이 다시 시작돼" in notes[-1]["text"] and "> 다시 보낼 글" in notes[-1]["text"]
    finally:
        second.stop()


def test_stop_abandons(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["live"] and "." in eng.session(sid)["live"]["text"], what="글자 조각")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "취소될 것"})
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid)
    time.sleep(0.5)
    assert eng.session(sid)["session"]["status"] == "idle"
    ev = eng.events(sid)
    assert not [e for e in ev if e["kind"] == "turn_end"]  # 버린 턴은 끝 줄을 남기지 않는다
    assert any(e["kind"] == "notice" and e["data"].get("cancelled") == 1 and "> 취소될 것" in e["data"]["text"] for e in ev)
    assert "취소될 것" not in [e["data"].get("text") for e in ev if e["kind"] == "user"]  # 대화에 들어간 적 없다
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#slow"]
    eng.post(f"/v1/sessions/{sid}/close")
    assert eng.session(sid)["session"]["status"] == "closed"
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "x"}).status_code == 409


def _stubborn_turn(eng, repo, monkeypatch):
    """SIGTERM을 무시하는 CLI의 턴을 띄운다 — SIGKILL로만 끝난다(#1137). SIGKILL까지 1초로 줄여 시험을 짧게."""
    monkeypatch.setattr(runner, "KILL_GRACE", 1.0)
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#stubborn #slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["live"] and "." in eng.session(sid)["live"]["text"], what="글자 조각")
    return sid


def test_stop_returns_before_cli_exits(eng, repo, tmp_path, monkeypatch):
    """[중지](#1137): CLI가 SIGTERM을 무시해도 바로 응답한다. 턴은 뒤에서 SIGKILL로 정리되고, 다음 메시지는 그 뒤에 간다."""
    sid = _stubborn_turn(eng, repo, monkeypatch)
    proc = eng.engine.turns[sid].proc
    t0 = time.monotonic()
    eng.post(f"/v1/sessions/{sid}/stop")
    assert time.monotonic() - t0 < 1.0
    assert proc.returncode is None  # 아직 살아 있다 — 기다리지 않고 돌아왔다
    eng.wait_idle(sid)
    assert proc.returncode == -signal.SIGKILL
    assert not [e for e in eng.events(sid) if e["kind"] == "turn_end"]  # 버린 턴은 되살아나지 않는다
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 다음"})
    eng.wait(lambda: len(fake_calls(tmp_path)) == 2, what="다음 턴")
    eng.wait_idle(sid)
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#stubborn #slow", "#text 다음"]


def test_stop_then_send_returns_before_cli_exits(eng, repo, tmp_path, monkeypatch):
    """멈추고 보내기(#595·#1137): 바로 넣을 길이 없는 backend의 [지금 보내기]도 CLI가 끝나길 기다리지 않는다."""
    monkeypatch.delattr(ClaudeBackend, "live_input")  # codex처럼 stdin으로 끼울 길이 없는 backend로
    sid = _stubborn_turn(eng, repo, monkeypatch)
    proc = eng.engine.turns[sid].proc
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 끼어들기"})
    t0 = time.monotonic()
    eng.post(f"/v1/sessions/{sid}/waiting/now")
    assert time.monotonic() - t0 < 1.0
    assert proc.returncode is None
    eng.wait(lambda: len(fake_calls(tmp_path)) == 2, what="기다리던 메시지의 턴")
    assert proc.returncode == -signal.SIGKILL  # 앞 턴이 정리된 뒤에 갔다
    eng.wait_idle(sid)
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#stubborn #slow", "#text 끼어들기"]


def test_recovery_once(cfg, tmp_path, monkeypatch):
    first = EngineRunner(cfg)
    path = git_repo(tmp_path / "work/demo")
    rid = first.post("/v1/repos", {"path": str(path)})["id"]
    sid = first.post("/v1/sessions", {"repo_id": rid, "text": "#slow"})["session"]["id"]
    first.wait(lambda: first.session(sid)["session"]["status"] == "running", what="running")
    first.wait(lambda: len(fake_calls(tmp_path)) == 1, what="첫 실행")
    first.stop()

    monkeypatch.setenv("MOONLET_FAKE_CC_EMPTY_RESUME", "1")  # --resume이 빈 대화에 붙는 경우
    second = EngineRunner(cfg)
    try:
        info = second.session(sid)
        assert info["session"]["status"] == "interrupted"
        assert any(e["kind"] == "notice" and "다시 시작" in e["data"]["text"] for e in second.events(sid))
        second.post(f"/v1/sessions/{sid}/messages", {"text": "이어서 해"})
        second.wait_idle(sid)
        calls = fake_calls(tmp_path)[1:]
        assert len(calls) == 2  # resume이 빈손 → 새 이름으로 한 번만 다시
        assert calls[0]["prompt"].startswith(RECOVER_NOTE) and "--resume" in calls[0]["argv"]
        assert "--name" in calls[1]["argv"] and calls[1]["argv"][calls[1]["argv"].index("--name") + 1] != f"moonlet-{sid}"
        monkeypatch.delenv("MOONLET_FAKE_CC_EMPTY_RESUME")
        second.post(f"/v1/sessions/{sid}/messages", {"text": "그다음"})
        second.wait_idle(sid)
        last = fake_calls(tmp_path)[-1]
        assert last["prompt"] == "그다음" and "--resume" in last["argv"]
    finally:
        second.stop()


# ── 첫 쓰기 게이트 ──

def _wait_ask(eng, sid):
    return eng.wait(lambda: eng.session(sid)["asks"], what="질문")[0]


def test_start_in_new_worktree(eng, repo, tmp_path):
    """새 대화 브랜치 칩의 [새 worktree에서 시작](DV-608): 첫 턴 전에 `moonlet/<세션 번호>` worktree를 만들고 첫 턴부터 거기서 돈다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write", "worktree": True})["session"]["id"]
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    wt = Path(s["worktree_path"])
    assert s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}"
    assert wt == tmp_path / "worktrees/demo" / str(sid)
    assert (wt / "note.txt").read_text() == "hello"
    assert not (Path(repo["path"]) / "note.txt").exists()
    calls = fake_calls(tmp_path)
    assert len(calls) == 1 and calls[0]["cwd"] == str(wt)  # 다시 시작하지 않는다
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]
    assert [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]["status"] == "ok"
    # Claude Code만 · git 레포만
    r = eng.http.post("/v1/sessions", json={"repo_id": repo["id"], "text": "x", "worktree": True, "backend": "bash"})
    assert r.status_code == 400 and r.json()["error"] == "bad_option"


def _git(path, *args) -> str:
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_archive_worktree_and_reopen(eng, repo, tmp_path):
    """보관(DV-437): 커밋 안 한 변경이 있으면 worktree를 안 지우고, 깨끗하면 지우되 브랜치는 남긴다.
    다시 열면 레포 폴더에서 --resume하고, strict 레포면 첫 쓰기 때 남긴 브랜치로 worktree를 다시 만든다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write", "worktree": True})["session"]["id"]
    eng.wait_idle(sid)
    wt = Path(eng.session(sid)["session"]["worktree_path"])
    moved = f"worktree `{wt}`(브랜치 `moonlet/{sid}`)에서 시작해요"  # 새 대화에서 고른 worktree(DV-608) — '옮겨'가 아니다(#385)
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "notice" and "worktree" in e["data"]] == [moved]
    info = eng.get(f"/v1/sessions/{sid}/worktree")
    assert info == {"path": str(wt), "branch": f"moonlet/{sid}", "changes": ["?? note.txt"], "changes_count": 1, "ahead": 0}

    # 변경이 있으면 지우기를 골라도 남기고 보관만 한다
    assert eng.post(f"/v1/sessions/{sid}/close", {"worktree": "remove"}) == {"ok": True, "worktree_removed": False}
    s = eng.session(sid)["session"]
    assert s["status"] == "closed" and s["worktree_path"] == str(wt) and wt.is_dir()
    assert any(e["kind"] == "notice" and "커밋하지 않은 변경 1개" in e["data"]["text"] for e in eng.events(sid))
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "x"}).status_code == 409  # 보관 중엔 못 보낸다

    # 커밋해서 깨끗해지면 지운다 — 브랜치와 커밋은 남는다
    _git(wt, "add", ".")
    _git(wt, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "메모 더하기")
    assert eng.get(f"/v1/sessions/{sid}/worktree")["ahead"] == 1
    eng.post(f"/v1/sessions/{sid}/reopen")
    assert eng.post(f"/v1/sessions/{sid}/close", {"worktree": "remove"})["worktree_removed"] is True
    s = eng.session(sid)["session"]
    assert not wt.exists() and s["worktree_path"] is None and s["workspace"] == "none" and s["branch"] == f"moonlet/{sid}"
    assert _git(repo["path"], "log", "-1", "--format=%s", f"moonlet/{sid}") == "메모 더하기"
    assert eng.get(f"/v1/sessions/{sid}/worktree")["path"] is None
    assert eng.http.post(f"/v1/sessions/{sid}/reopen").status_code == 200
    assert eng.http.post(f"/v1/sessions/{sid}/reopen").status_code == 409  # 이미 열림

    # 다시 시작: 레포 폴더에서 같은 세션을 --resume(첫 턴에 안내), strict 레포의 첫 쓰기 → 남긴 브랜치로 다시
    _git(repo["path"], "config", "ikran.policy", "strict")
    n = len(fake_calls(tmp_path))
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#write 다시"})
    first = eng.wait(lambda: fake_calls(tmp_path)[n:], what="다시 연 첫 실행")[0]
    assert first["cwd"] == repo["path"] and first["argv"][first["argv"].index("--resume") + 1] == f"moonlet-{sid}"
    assert first["prompt"].startswith(f"(Moonlet 안내) 집주인이 보관했던 이 대화를 다시 열었다. 작업 폴더: {repo['path']}")
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert s["worktree_path"] == str(wt) and _git(wt, "rev-parse", "--abbrev-ref", "HEAD") == f"moonlet/{sid}"
    assert _git(wt, "log", "-1", "--format=%s") == "메모 더하기"
    assert fake_calls(tmp_path)[-1]["cwd"] == str(wt)
    notices = [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "notice"]
    assert any("worktree를 지운 세션이라 레포 폴더에서 이어 가요" in t for t in notices)
    assert notices[-1] == f"worktree `{wt}`(브랜치 `moonlet/{sid}`)를 다시 붙여 이어서 해요"
    assert eng.session(sid)["session"]["status"] == "idle"


def test_reopen_empty_resume_carries_history(eng, repo, tmp_path, monkeypatch):
    """다시 연 세션의 --resume이 빈손이면 지난 대화를 맥락으로 붙여 새 대화로 이어 간다(DV-437)."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#tool README 읽어 줘"})["session"]["id"]
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/close")
    eng.post(f"/v1/sessions/{sid}/reopen")
    monkeypatch.setenv("MOONLET_FAKE_CC_EMPTY_RESUME", "1")
    n = len(fake_calls(tmp_path))
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "그다음 할 일"})
    eng.wait_idle(sid)
    calls = fake_calls(tmp_path)[n:]
    assert len(calls) == 2 and "--resume" in calls[0]["argv"] and "--name" in calls[1]["argv"]
    prompt = calls[1]["prompt"]
    assert prompt.startswith(HISTORY_NOTE) and "[집주인] #tool README 읽어 줘" in prompt
    assert prompt.index("</지난 대화>") < prompt.index("그다음 할 일") and prompt.count("그다음 할 일") == 1
    assert any("지난 대화를 맥락으로 붙였어요" in e["data"].get("text", "") for e in eng.events(sid) if e["kind"] == "notice")


def test_gate_writes_on_current_branch_without_asking(eng, repo):
    """첫 쓰기 때 묻지 않는다(LEADER-604): strict가 아니면 레포 폴더의 지금 브랜치에서 그대로."""
    _git(repo["path"], "switch", "-qc", "feature/x")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write"})["session"]["id"]
    eng.wait_idle(sid)
    assert (Path(repo["path"]) / "note.txt").read_text() == "hello"
    assert eng.session(sid)["session"]["workspace"] == "main" and _git(repo["path"], "branch", "--show-current") == "feature/x"
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]


def test_folder_session_writes_in_place(eng, tmp_path):
    """git이 아닌 폴더(LEADER-559): worktree·main을 묻지 않고 폴더에 바로 쓴다 · 브랜치·PR 안내 대신 폴더 안내 ·
    보관 때 worktree 화면 없음(path None), 지우기를 골라도 아무것도 안 지운다."""
    folder = tmp_path / "work/notes"
    folder.mkdir(parents=True)
    rid = eng.post("/v1/repos", {"path": str(folder)})["id"]
    sid = eng.post("/v1/sessions", {"repo_id": rid, "text": "#write"})["session"]["id"]
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert s["workspace"] == "folder" and s["worktree_path"] is None and s["branch"] is None
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]
    assert (folder / "note.txt").read_text() == "hello"
    call = fake_calls(tmp_path)[-1]
    assert call["cwd"] == str(folder)
    prompt = call["argv"][call["argv"].index("--append-system-prompt") + 1]
    assert "git 레포의 맨 위 폴더가 아니다" in prompt
    assert eng.get(f"/v1/sessions/{sid}/worktree")["path"] is None
    assert eng.post(f"/v1/sessions/{sid}/close", {"worktree": "remove"}) == {"ok": True, "worktree_removed": False}
    eng.post(f"/v1/sessions/{sid}/reopen")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#write 또"})
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["workspace"] == "folder" and fake_calls(tmp_path)[-1]["cwd"] == str(folder)


def test_git_session_has_no_folder_note(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "hi"})["session"]["id"]
    eng.wait_idle(sid)
    call = fake_calls(tmp_path)[-1]
    assert "git 레포의 맨 위 폴더가 아니다" not in call["argv"][call["argv"].index("--append-system-prompt") + 1]
    assert eng.session(sid)["session"]["workspace"] == "none"


def test_gate_strict(eng, repo):
    subprocess.run(["git", "-C", repo["path"], "config", "ikran.policy", "strict"], check=True)
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write"})["session"]["id"]
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert s["workspace"] == "worktree"
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]


def test_branch_chip_git_state_and_switch(eng, repo):
    """입력창 브랜치 칩(DV-608): git 상태 · 로컬 브랜치 전환 · 커밋 안 한 변경이 있으면 바꾸지 않음(옮기거나 지우지 않음)."""
    path = Path(repo["path"])
    _git(path, "branch", "feature/a")
    g = eng.get(f"/v1/repos/{repo['id']}/git")
    assert g["git"] and g["top"] and g["where"] == "repo" and g["changes"] == 0 and not g["strict"] and not g["busy"]
    assert set(g["branches"]) == {g["branch"], "feature/a"} and g["default"] == g["branch"]
    main = g["branch"]
    (path / "README.md").write_text("바꿈\n")
    r = eng.http.post(f"/v1/repos/{repo['id']}/switch", json={"branch": "feature/a"})
    assert r.status_code == 409 and r.json()["error"] == "dirty" and "1개" in r.json()["detail"]
    assert _git(path, "branch", "--show-current") == main and (path / "README.md").read_text() == "바꿈\n"
    _git(path, "checkout", "--", "README.md")
    assert eng.post(f"/v1/repos/{repo['id']}/switch", {"branch": "feature/a"})["branch"] == "feature/a"
    for bad, err in (("feature/a", "same_branch"), ("없는것", "bad_branch")):
        assert eng.http.post(f"/v1/repos/{repo['id']}/switch", json={"branch": bad}).json()["error"] == err
    # 세션 화면: 대화가 끝난 뒤에만 · 바꾸면 대화에 알림 줄 + 다음 턴 앞에 Claude에게 알림
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "hi"})["session"]["id"]
    eng.wait_idle(sid)
    sg = eng.get(f"/v1/sessions/{sid}/git")
    assert sg["branch"] == "feature/a" and sg["where"] == "repo" and sg["can_worktree"] and sg["repo_id"] == repo["id"]
    eng.post(f"/v1/sessions/{sid}/git", {"op": "switch", "branch": main})
    assert _git(path, "branch", "--show-current") == main
    assert any(e["kind"] == "notice" and f"`{main}`(으)로 바꿨어요" in e["data"]["text"] for e in eng.events(sid))
    assert eng.engine.bg_notes[sid] and "브랜치를 `feature/a`에서" in eng.engine.bg_notes[sid][-1]
    assert eng.http.post(f"/v1/sessions/{sid}/git", json={"op": "nope"}).json()["error"] == "bad_op"


def test_branch_chip_new_worktree_and_strict(eng, repo):
    """[새 worktree 만들기] → `moonlet/<세션 번호>` · strict(LEADER-605): 저장소는 git config ikran.policy 하나 —
    켜면 레포 폴더 전환과 기본 브랜치로의 전환을 막는다. 셸에서 바꾼 값도 그대로 보인다."""
    path = Path(repo["path"])
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "hi"})["session"]["id"]
    eng.wait_idle(sid)
    main = _git(path, "branch", "--show-current")
    s = eng.post(f"/v1/sessions/{sid}/git", {"op": "worktree"})["session"]
    assert s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}" and Path(s["worktree_path"]).is_dir()
    assert eng.http.post(f"/v1/sessions/{sid}/git", json={"op": "worktree"}).json()["error"] == "exists"
    sg = eng.get(f"/v1/sessions/{sid}/git")
    assert sg["where"] == "worktree" and sg["branch"] == f"moonlet/{sid}" and not sg["can_worktree"]
    # strict 켜기 → 레포의 git config에 바로
    assert eng.http.put(f"/v1/repos/{repo['id']}/strict", json={"on": True}).json()["strict"] is True
    assert _git(path, "config", "--get", "ikran.policy") == "strict"
    r = eng.http.post(f"/v1/sessions/{sid}/git", json={"op": "switch", "branch": main})  # worktree도 기본 브랜치로는 안 간다
    assert r.status_code == 409 and r.json()["error"] == "strict" and "기본 브랜치" in r.json()["detail"]
    _git(path, "branch", "feature/b")
    r = eng.http.post(f"/v1/repos/{repo['id']}/switch", json={"branch": "feature/b"})  # 레포 폴더는 바꾸지 않는다
    assert r.status_code == 409 and r.json()["error"] == "strict"
    assert eng.post(f"/v1/sessions/{sid}/git", {"op": "switch", "branch": "feature/b"})["session"]["branch"] == "feature/b"
    # 끄기(줄을 지움 · 이미 꺼져 있어도 됨) · 셸에서 켠 값도 앱에 보인다
    for _ in range(2):
        assert eng.http.put(f"/v1/repos/{repo['id']}/strict", json={"on": False}).json()["strict"] is False
    subprocess.run(["git", "-C", str(path), "config", "ikran.policy", "strict"], check=True)
    assert eng.get(f"/v1/repos/{repo['id']}/git")["strict"] is True


def test_branch_chip_blocked_while_running(eng, repo):
    """응답을 만드는 중에는 작업 폴더를 바꾸지 않는다 — 그 세션도, 같은 레포 폴더의 새 대화 전환도."""
    _git(repo["path"], "branch", "feature/c")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="실행 중")
    assert eng.get(f"/v1/sessions/{sid}/git")["busy"] is True
    for op in ({"op": "worktree"}, {"op": "switch", "branch": "feature/c"}):
        r = eng.http.post(f"/v1/sessions/{sid}/git", json=op)
        assert r.status_code == 409 and r.json()["error"] == "busy"
    assert eng.get(f"/v1/repos/{repo['id']}/git")["busy"] is True
    assert eng.http.post(f"/v1/repos/{repo['id']}/switch", json={"branch": "feature/c"}).json()["error"] == "busy"
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid)


def _last_text(eng, sid) -> str:
    return [e for e in eng.events(sid) if e["kind"] == "text"][-1]["data"]["text"]


def _answer_permission(eng, sid, choice):
    ask = _wait_ask(eng, sid)
    assert ask["kind"] == "permission" and ask["payload"]["choices"] == ["allow", "deny", "always"]
    assert ask["payload"]["tool"] == "Write" and ".claude/settings.json" in ask["payload"]["summary"]
    eng.post(f"/v1/asks/{ask['id']}", {"choice": choice})
    eng.wait_idle(sid)
    return _last_text(eng, sid)


def test_permission_ask_allow(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    assert _answer_permission(eng, sid, "allow") == "승인 결과: allow "
    assert eng.session(sid)["session"]["status"] == "idle"


def test_permission_ask_deny(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    out = _answer_permission(eng, sid, "deny")
    assert out.startswith("승인 결과: deny") and "집주인이 거부했다" in out


def test_permission_ask_always(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    assert _answer_permission(eng, sid, "always") == "승인 결과: allow "
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#protected 또"})  # 같은 도구·같은 경로는 다시 묻지 않는다
    eng.wait_idle(sid)
    assert _last_text(eng, sid) == "승인 결과: allow "
    assert len([e for e in eng.events(sid) if e["kind"] == "ask"]) == 1
    # 다른 세션에는 넘어가지 않는다
    other = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    assert _answer_permission(eng, other, "deny").startswith("승인 결과: deny")


def test_permission_ask_timeout_denies(cfg, tmp_path):
    cfg.ask_timeout = 0.5
    eng = EngineRunner(cfg)
    try:
        rid = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo"))})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "text": "#protected"})["session"]["id"]
        eng.wait_idle(sid)
        assert _last_text(eng, sid).startswith("승인 결과: deny")  # 10분 무응답 → 거부(fail-closed)
        assert any(e["kind"] == "notice" and "답이 없어 거부" in e["data"]["text"] for e in eng.events(sid))
        assert not eng.session(sid)["asks"]
    finally:
        eng.stop()


def test_choice_answer_and_free_text(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#choice"})["session"]["id"]
    ask = _wait_ask(eng, sid)
    assert ask["kind"] == "choice" and ask["payload"]["choices"] == ["사과", "배"]
    assert ask["payload"]["question"] == "무엇을 고를까요?"
    eng.post(f"/v1/asks/{ask['id']}", {"choice": "배"})
    eng.wait_idle(sid)
    assert _last_text(eng, sid) == "선택 결과: 배"
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#choice 다시"})
    eng.post(f"/v1/asks/{_wait_ask(eng, sid)['id']}", {"choice": "둘 다 싫어요, 귤로"})  # 직접 쓰기
    eng.wait_idle(sid)
    assert _last_text(eng, sid) == "선택 결과: 둘 다 싫어요, 귤로"


def test_dismiss_closes_ask_like_no_answer(eng, repo):
    """[X] 답하지 않음(issue #621): 선택지는 10분 무응답과 같은 결과, 허락은 거부 — 기다리지 않고 바로, 만료 알림 없이."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#choice"})["session"]["id"]
    ask = _wait_ask(eng, sid)
    assert eng.post(f"/v1/asks/{ask['id']}/dismiss")["status"] == "dismissed"
    eng.wait_idle(sid)
    assert "답하지 않았다" in _last_text(eng, sid)
    ev = [e for e in eng.events(sid) if e["kind"] == "answer"][-1]["data"]
    assert ev == {"ask": ask["id"], "choice": None, "dismissed": True}
    assert not any(e["kind"] == "notice" and "답이 없어" in e["data"]["text"] for e in eng.events(sid))
    r = eng.http.post(f"/v1/asks/{ask['id']}/dismiss")  # 이미 닫힘
    assert r.status_code == 409 and r.json()["error"] == "closed"
    assert eng.http.post("/v1/asks/9999/dismiss").status_code == 404
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#protected"})
    ask = _wait_ask(eng, sid)
    eng.post(f"/v1/asks/{ask['id']}/dismiss")
    eng.wait_idle(sid)
    assert _last_text(eng, sid).startswith("승인 결과: deny")


def test_choice_spec_error(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#badchoice"})["session"]["id"]
    eng.wait_idle(sid)
    out = _last_text(eng, sid)
    assert out.startswith("선택 결과: 오류 선택지 스펙 오류:") and "10개" in out  # 묻지 않고 워커에 돌려준다
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]


def test_set_options_next_turn(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 하나"})["session"]["id"]
    eng.wait_idle(sid)
    assert "--model" not in fake_calls(tmp_path)[-1]["argv"]
    # 기본으로 돈 턴의 init 줄 model(가짜 claude는 --model이 없으면 fake-model) = 이 세션의 실제 모델 · 엔진이 배운 기본(LEADER-702)
    claude_row = lambda: next(b for b in eng.get("/v1/backends") if b["name"] == "claude")  # noqa: E731
    assert eng.session(sid)["session"]["model_used"] == "fake-model" and claude_row()["default_model"] == "fake-model"
    r = eng.http.patch(f"/v1/sessions/{sid}", json={"model": "sonnet", "effort": "high"})
    assert r.status_code == 200 and r.json()["session"]["model"] == "sonnet"
    assert r.json()["session"]["model_used"] is None  # 바꾼 뒤 아직 안 돌아 실제 모델을 모른다
    assert eng.http.patch(f"/v1/sessions/{sid}", json={"effort": "turbo"}).status_code == 400
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 둘"})
    eng.wait_idle(sid)
    argv = fake_calls(tmp_path)[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "sonnet" and argv[argv.index("--effort") + 1] == "high"
    assert any(e["kind"] == "notice" and "다음 턴부터" in e["data"]["text"] for e in eng.events(sid))
    assert eng.session(sid)["session"]["model_used"] == "sonnet" and claude_row()["default_model"] == "fake-model"  # sonnet 턴은 기본이 아니다
    eng.http.patch(f"/v1/sessions/{sid}", json={"model": "", "effort": ""})  # 빈 글 = 기본값
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 셋"})
    eng.wait_idle(sid)
    argv = fake_calls(tmp_path)[-1]["argv"]
    # 이어 가는 대화의 기본은 default로 넘긴다 — 안 넘기면 CLI가 앞 턴 모델(sonnet)을 지킨다(DV-22220)
    assert argv[argv.index("--model") + 1] == "default" and "--resume" in argv and "--effort" not in argv
    assert eng.session(sid)["session"]["model_used"] == "fake-model" and claude_row()["default_model"] == "fake-model"


def test_default_effort_learned_from_hook(eng, repo):
    """기본 effort가 풀린 실제 단계(LEADER-705): init 줄에는 없어 훅 입력 effort.level에서 배운다. 턴마다 한 번만 남긴다."""
    claude_row = lambda: next(b for b in eng.get("/v1/backends") if b["name"] == "claude")  # noqa: E731
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 쓰기 없음"})["session"]["id"]
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["effort_used"] is None and claude_row()["default_effort"] is None  # 쓰기 도구가 없으면 아직 모름
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#write 하나"})
    eng.wait_idle(sid)
    assert [e["data"] for e in eng.events(sid) if e["kind"] == "effort"] == [{"level": "fake-effort", "asked": "", "model": ""}]
    assert eng.session(sid)["session"]["effort_used"] == "fake-effort" and claude_row()["default_effort"] == "fake-effort"
    eng.http.patch(f"/v1/sessions/{sid}", json={"effort": "high"})
    assert eng.session(sid)["session"]["effort_used"] is None  # 바꾼 뒤 아직 안 돌아 모른다
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#write 둘"})
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["effort_used"] == "high" and claude_row()["default_effort"] == "fake-effort"  # high 턴은 기본이 아니다


def test_default_effort_learned_from_stop_hook_without_tools(eng, repo):
    """도구를 안 쓴 턴도 턴 끝 Stop 훅으로 실제 effort를 배운다(LEADER-708 — 쓰기 도구 훅만으로는 집주인 화면이 '기본'에 머물렀다).
    Stop 훅은 아무것도 찍지 않는다(찍으면 claude가 멈춤을 막는 지시로 읽을 수 있다). 모델을 바꾸면 그 모델 몫은 따로다."""
    claude_row = lambda: next(b for b in eng.get("/v1/backends") if b["name"] == "claude")  # noqa: E731
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#stop 도구 없음"})["session"]["id"]
    eng.wait_idle(sid)
    texts = [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"]
    assert not any("Stop 훅이" in t for t in texts)
    assert [e["data"] for e in eng.events(sid) if e["kind"] == "effort"] == [{"level": "fake-effort", "asked": "", "model": ""}]
    assert eng.session(sid)["session"]["effort_used"] == "fake-effort" and claude_row()["default_effort"] == "fake-effort"
    eng.http.patch(f"/v1/sessions/{sid}", json={"model": "haiku"})
    assert eng.session(sid)["session"]["effort_used"] is None  # 모델을 바꾸면 그 모델의 기본 노력은 아직 모른다
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#stop 둘"})
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["effort_used"] == "fake-effort"
    assert [e["data"]["model"] for e in eng.events(sid) if e["kind"] == "effort"] == ["", "haiku"]
    # 끝난 턴에 늦게 닿아도 그 턴 몫으로 한 번만
    last = [e for e in eng.events(sid) if e["kind"] == "effort"][-1]
    r = eng.http.post("/v1/hook/stop", json={"session": sid, "turn": last["turn"], "effort": "fake-effort"},
                      headers={"Authorization": f"Bearer {HOOK}"})
    assert r.status_code == 200
    assert len([e for e in eng.events(sid) if e["kind"] == "effort"]) == 2


def test_secret_path_denied_by_hook(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#secret"})["session"]["id"]
    eng.wait_idle(sid)
    assert [e for e in eng.events(sid) if e["kind"] == "text"][-1]["data"]["text"] == "훅: deny"


# ── 이벤트 스트림 ──

def test_event_stream_hello_and_reset(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    with eng.http.stream("GET", "/v1/events", params={"since": 0}) as r:
        lines = r.iter_lines()
        hello = json.loads(next(lines))
        assert hello["type"] == "hello" and hello["seq"] > 0
        got = [json.loads(next(lines)) for _ in range(hello["seq"])]
        assert [g["seq"] for g in got] == list(range(1, hello["seq"] + 1))
        eng.post(f"/v1/sessions/{sid}/messages", {"text": "또"})
        nxt = json.loads(next(lines))
        while nxt["type"] in ("ping", "live"):
            nxt = json.loads(next(lines))
        assert nxt["type"] == "event" and nxt["seq"] == hello["seq"] + 1 and nxt["kind"] == "user"
    eng.wait_idle(sid)
    with eng.http.stream("GET", "/v1/events", params={"since": 10**6}) as r:
        lines = r.iter_lines()
        assert json.loads(next(lines))["type"] == "hello"
        assert json.loads(next(lines))["type"] == "reset"


# ── 그리핀 실행 환경: Ikran과 같아야 하는 것(DV-436) ──

def _bare_engine(cfg):
    from moonlet_server.ccengine.runner import Engine
    from moonlet_server.ccengine.store import Store
    return Engine(cfg, Store(cfg.data_dir / "engine.db"), HOOK)


def _sess(**kw):
    return {"id": 1, "model": None, "effort": None, "claude_name": "moonlet-1", **kw}


TOOLS = ("mcp__moonlet__ask_choice,mcp__moonlet_tf__send,mcp__moonlet_tf__show,mcp__moonlet_tf__inbox,mcp__moonlet_tf__answer,mcp__moonlet_tf__cancel,"
         "mcp__moonlet_ui__check_ui,mcp__moonlet_preview__open,mcp__moonlet_preview__close,mcp__moonlet_preview__list")


def _all(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def test_argv_default_order_and_context(cfg, monkeypatch):
    """사용자 폴더가 없으면 패키지 플러그인·moonlet MCP 하나·패키지 context. 순서는 Ikran build_argv와 같다."""
    from moonlet_server.ccengine import worker
    monkeypatch.delenv("MOONLET_CC_MCP_CONFIG", raising=False)
    e = _bare_engine(cfg)
    argv = e._argv(_sess(), resume=False)
    assert _all(argv, "--plugin-dir") == [str(worker.PACKAGE_DIR)]
    # 승인 서버와 tf 창구는 따로(LEADER-484), 답 꾸미기 검사도 따로(LEADER-1014)
    assert _all(argv, "--mcp-config") == [str(e.mcp_file), str(e.tf_mcp_file), str(e.ui_mcp_file), str(e.preview_mcp_file)]
    assert "--strict-mcp-config" not in argv  # 레포 .mcp.json도 함께 붙는다
    assert _all(argv, "--allowedTools") == [TOOLS] and "--effort" not in argv
    pos = [argv.index(f) for f in ("--settings", "--plugin-dir", "--mcp-config", "--permission-prompt-tool",
                                   "--append-system-prompt", "--name")]
    assert pos == sorted(pos)  # 승인 도구는 그 서버를 등록한 뒤에 지정한다
    ctx = _all(argv, "--append-system-prompt")[0]
    assert "그리핀" in ctx and "mcp__moonlet__ask_choice" in ctx and "moonlet-files" in ctx  # CHOICE_NOTE가 옮겨 옴
    assert (worker.PACKAGE_DIR / ".claude-plugin/plugin.json").is_file()
    skills = sorted(p.parent.name for p in (worker.PACKAGE_DIR / "skills").glob("*/SKILL.md"))
    assert skills == ["griffin-tf", "moonlet-files", "moonlet-image", "moonlet-notify", "moonlet-rename", "moonlet-schedule", "moonlet-screen",
                      "moonlet-sessions", "moonlet-spawn", "moonlet-ui"]
    assert "mcp__moonlet_tf__" in ctx and "taskforce" in ctx  # 셸 대신 tf 도구(AR-32)
    assert _all(e._argv(_sess(), resume=True), "--resume") == ["moonlet-1"]


def test_argv_user_overlay_merges_and_hot_reloads(cfg, monkeypatch):
    """사용자 context는 패키지 뒤에, skills/는 플러그인 하나(manifest 자동), plugins/*는 manifest 있는 것만,
    mcp/*.json 이름순 → 환경 변수 경로. 무엇도 가리지 않고 덧붙는다. 매 턴 다시 읽는다."""
    import os
    from moonlet_server.ccengine import worker
    w = cfg.worker
    (w / "skills/my-skill").mkdir(parents=True)
    (w / "skills/my-skill/SKILL.md").write_text("---\nname: my-skill\n---\n")
    for name, manifest in (("b-plugin", True), ("a-broken", False)):
        (w / "plugins" / name).mkdir(parents=True)
        if manifest:
            (w / "plugins" / name / ".claude-plugin").mkdir()
            (w / "plugins" / name / ".claude-plugin/plugin.json").write_text('{"name": "b"}')
    (w / "mcp").mkdir()
    for f in ("b.json", "a.json", "note.txt"):
        (w / "mcp" / f).write_text('{"mcpServers": {}}')
    (w / "context.md").write_text("사용자 규칙 하나")
    monkeypatch.setenv("MOONLET_CC_MCP_CONFIG", os.pathsep.join(["/x/one.json", "/x/two.json"]))
    e = _bare_engine(cfg)
    argv = e._argv(_sess(), resume=False)
    assert _all(argv, "--plugin-dir") == [str(worker.PACKAGE_DIR), str(w), str(w / "plugins/b-plugin")]
    assert (w / ".claude-plugin/plugin.json").is_file()
    assert _all(argv, "--mcp-config") == [str(e.mcp_file), str(e.tf_mcp_file), str(e.ui_mcp_file), str(e.preview_mcp_file), str(w / "mcp/a.json"), str(w / "mcp/b.json"), "/x/one.json", "/x/two.json"]
    ctx = _all(argv, "--append-system-prompt")[0]
    # 공통 층(에이전트 프로필, LEADER-935) → 패키지 → 사용자
    assert (worker.PACKAGE_DIR / "context.md").read_text().strip() + "\n\n사용자 규칙 하나" in ctx and ctx.endswith("\n\n사용자 규칙 하나")
    (w / "context.md").write_text("고친 규칙")
    assert _all(e._argv(_sess(), resume=True), "--append-system-prompt")[0].endswith("\n\n고친 규칙")  # 재시작 없이


def test_argv_ultracode_allows_workflow(cfg):
    e = _bare_engine(cfg)
    argv = e._argv(_sess(effort="ultracode"), resume=False)
    assert _all(argv, "--effort") == ["ultracode"]
    assert _all(argv, "--allowedTools") == [TOOLS + ",Workflow"]
    assert _all(e._argv(_sess(effort="max"), resume=False), "--allowedTools") == [TOOLS]


def test_ultracode_option_and_workflow_drain(eng, repo, tmp_path):
    """ultracode를 고를 수 있고, 백그라운드 워크플로가 끝나 두 번째 result가 올 때까지 턴이 기다린다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)
    assert eng.http.patch(f"/v1/sessions/{sid}", json={"effort": "ultracode"}).status_code == 200
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#workflow 조사해 줘"})
    eng.wait_idle(sid)
    texts = [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"]
    assert texts[-2:] == ["워크플로를 백그라운드로 띄웠어요", "워크플로 결과: 3건"]
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert ends[-1]["data"]["result"] == "워크플로 결과: 3건" and len(ends) == 2  # 턴 하나에 끝 줄 하나
    assert not [e for e in eng.events(sid) if e["kind"] == "task"]  # 저장하지 않는다


def _cc(eng, sid, args: str) -> tuple[int, dict]:
    eng.post(f"/v1/sessions/{sid}/messages", {"text": f"#cc {args}"})
    eng.wait_idle(sid)
    out = [e for e in eng.events(sid) if e["kind"] == "text"][-1]["data"]["text"]
    code, _, body = out.removeprefix("도구: ").partition(" ")
    return int(code), json.loads(body)


def test_skill_send_file(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    src = tmp_path / "밖/보고서.html"
    src.parent.mkdir()
    src.write_text("<h1>결과</h1>")
    code, out = _cc(eng, sid, f"send-file {src}")
    assert code == 0 and out["ok"] and out["name"] == "보고서.html"
    src.unlink()  # 복사본을 보내므로 원본을 지워도 받을 수 있다
    ev = [e for e in eng.events(sid) if e["kind"] == "file"][-1]["data"]
    assert ev == {"name": "보고서.html", "path": out["path"]}
    assert eng.http.get(f"/v1/sessions/{sid}/file", params={"path": out["path"]}).content == "<h1>결과</h1>".encode()
    code, out = _cc(eng, sid, f"send-file {repo['path']}/.git/config")
    assert code == 1 and out["error"] == "forbidden"
    code, out = _cc(eng, sid, "send-file 없는파일.txt")
    assert code == 1 and out["error"] == "not_found"
    # 서버 토큰으로는 스킬 API를 못 부른다(세션 밖에서 흉내 못 냄)
    assert eng.http.post("/v1/hook/file", json={"session": sid, "turn": 1, "path": "/etc/hosts"}).status_code == 403


def test_skill_spawn_and_read_sessions(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작", "model": "sonnet", "effort": "high"})["session"]["id"]
    eng.wait_idle(sid)
    code, out = _cc(eng, sid, "spawn --title 곁가지 --prompt '#text 곁가지 일'")
    assert code == 0 and out["session"]["title"] == "곁가지"
    new = out["session"]["id"]
    eng.wait_idle(new)
    s = eng.session(new)["session"]
    assert (s["repo_id"], s["model"], s["effort"]) == (repo["id"], "sonnet", "high")  # 같은 레포·옵션을 이어받는다
    assert any(e["kind"] == "notice" and e["data"].get("spawned") == new for e in eng.events(sid))
    code, out = _cc(eng, sid, "sessions list")
    assert code == 0 and {x["id"] for x in out["sessions"]} >= {sid, new}
    code, out = _cc(eng, sid, f"sessions read {new} --limit 5")
    # spawn이 연 세션의 첫 글은 집주인 말이 아니다(#820)
    assert [m["who"] for m in out["messages"]] == ["새 세션 요청(Claude)", "Claude"] and out["messages"][1]["text"] == "받은 글: #text 곁가지 일"
    eng.engine._spawned.extend([time.monotonic()] * 10)
    code, out = _cc(eng, sid, "spawn --prompt 또")
    assert code == 1 and out["error"] == "rate_limited"


def test_rename_and_unread(eng, repo, tmp_path):
    """LEADER-581: 앱(PUT title)과 세션 워커(moonlet-rename)가 같은 rename을 쓴다. 턴이 잘 끝나면 안 읽음, 열면(seen) 지워지고,
    에러로 끝난 턴은 안 읽음이 아니라 failed. 제목만 바꾸면 목록 순서(updated_at)가 그대로다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert s["unread"] is True and s["failed"] is False
    assert eng.post(f"/v1/sessions/{sid}/seen") == {"changed": True}
    assert eng.post(f"/v1/sessions/{sid}/seen") == {"changed": False}
    assert eng.session(sid)["session"]["unread"] is False
    code, out = _cc(eng, sid, "rename '이슈 #42 고치기'")
    assert code == 0 and out["session"] == {"id": sid, "title": "이슈 #42 고치기"}
    assert any(e["data"].get("text") == "Claude가 제목을 '이슈 #42 고치기'(으)로 바꿨어요" for e in eng.events(sid))
    eng.post(f"/v1/sessions/{sid}/seen")
    before = eng.session(sid)["session"]["updated_at"]
    r = eng.http.put(f"/v1/sessions/{sid}/title", json={"title": "  로그인   오류 고치기 "})
    assert r.status_code == 200 and r.json()["session"]["title"] == "로그인 오류 고치기"
    assert eng.session(sid)["session"]["updated_at"] == before
    assert eng.events(sid)[-1]["data"]["text"] == "집주인이 제목을 '로그인 오류 고치기'(으)로 바꿨어요"
    assert eng.http.put(f"/v1/sessions/{sid}/title", json={"title": "   "}).json()["error"] == "empty"
    # 집주인이 정한 제목은 워커가 덮어쓰지 않는다(LEADER-774)
    code, out = _cc(eng, sid, "rename '다른 제목'")
    assert code == 1 and out["error"] == "owner_title" and eng.session(sid)["session"]["title"] == "로그인 오류 고치기"
    # 훅 토큰은 지금 도는 턴에서만 — 끝난 턴 번호로는 못 바꾼다(서버 토큰으로는 훅 API 자체가 막힘)
    assert eng.http.post("/v1/hook/rename", json={"session": sid, "turn": 1, "title": "x"}).status_code == 403
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#error"})
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/seen")
    s = eng.session(sid)["session"]
    assert s["failed"] is True and s["unread"] is False
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 다시"})
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert s["failed"] is False and s["unread"] is True


def test_title_check_turns():
    """LEADER-774: 제목 점검은 첫 턴과 5의 배수 턴(1, 5, 10, 15…)."""
    assert [n for n in range(1, 21) if title_check_turn(n)] == [1, 5, 10, 15, 20]


def _say(r, sid, texts):
    for t in texts:
        r.post(f"/v1/sessions/{sid}/messages", {"text": t})
        r.wait_idle(sid)


def test_title_check_note(eng, repo, tmp_path, monkeypatch):
    """점검 턴에만 글 뒤에 안내가 붙고(대화 화면의 내 말에는 안 보임), 그 밖의 턴은 글 그대로다.
    집주인이 앱에서 제목을 고치면 그 뒤로는 점검 턴에도 붙지 않는다."""
    monkeypatch.setattr(runner, "title_check_turn", title_check_turn)
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "README 읽어 줘"})["session"]["id"]
    eng.wait_idle(sid)
    _say(eng, sid, [f"{i}번째" for i in range(2, 7)])
    prompts = [c["prompt"] for c in fake_calls(tmp_path)]
    note = TITLE_NOTE.format(title="README 읽어 줘")
    assert prompts[0] == "README 읽어 줘\n\n" + note and prompts[4] == "5번째\n\n" + note
    assert [p for i, p in enumerate(prompts) if i not in (0, 4)] == ["2번째", "3번째", "4번째", "6번째"]
    assert not [e for e in eng.events(sid) if e["kind"] == "user" and "제목 점검" in e["data"]["text"]]
    eng.http.put(f"/v1/sessions/{sid}/title", json={"title": "README 보기"})
    _say(eng, sid, [f"{i}번째" for i in range(7, 11)])
    assert fake_calls(tmp_path)[-1]["prompt"] == "10번째"  # 10번째 턴이지만 집주인이 정한 제목이라 안 붙음


def test_title_check_counts_across_restart(cfg, tmp_path, monkeypatch):
    """턴 수는 DB의 끝난 턴 수로 센다 — 엔진이 다시 켜져도(=서버 재시작·재개) 세션 단위로 이어 센다."""
    monkeypatch.setattr(runner, "title_check_turn", title_check_turn)
    first = EngineRunner(cfg)
    rid = first.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo"))})["id"]
    sid = first.post("/v1/sessions", {"repo_id": rid, "text": "시작"})["session"]["id"]
    first.wait_idle(sid)
    _say(first, sid, ["2번째", "3번째"])
    first.stop()
    second = EngineRunner(cfg)
    try:
        _say(second, sid, ["4번째", "5번째"])
        assert ["제목 점검" in c["prompt"] for c in fake_calls(tmp_path)] == [True, False, False, False, True]
    finally:
        second.stop()


def _on_loop(eng, fn, *args):
    import asyncio

    async def call():
        return fn(*args)
    return asyncio.run_coroutine_threadsafe(call(), eng.engine.loop).result(10)


def test_skill_schedule_add_run_remove(eng, repo, tmp_path):
    from datetime import datetime
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작", "effort": "ultracode"})["session"]["id"]
    eng.wait_idle(sid)
    code, out = _cc(eng, sid, "schedule add --cron '0 9 * * 1' --name 아침 --prompt '#text 아침 보고'")
    assert code == 0 and out["schedule"]["when"] == "매주 월요일 09:00" and out["schedule"]["next_run"].endswith("09:00")
    sc = out["schedule"]["id"]
    assert _cc(eng, sid, "schedule add --cron '0 9 * *' --name x --prompt y")[1]["error"] == "bad_cron"
    assert [x["id"] for x in _cc(eng, sid, "schedule list")[1]["schedules"]] == [sc]
    monday9 = datetime(2026, 11, 9, 9, 0, 30)
    assert _on_loop(eng, eng.engine.run_due, datetime(2026, 11, 9, 9, 1)) == []  # 맞지 않는 분
    opened = _on_loop(eng, eng.engine.run_due, monday9)
    assert len(opened) == 1 and _on_loop(eng, eng.engine.run_due, monday9) == []  # 같은 분에 두 번 안 돈다
    eng.wait_idle(opened[0])
    s = eng.session(opened[0])["session"]
    assert s["title"] == "⏰ 아침" and s["effort"] == "ultracode" and s["last_line"] == "받은 글: #text 아침 보고"
    assert _cc(eng, sid, f"schedule remove {sc}")[1]["ok"]
    assert _cc(eng, sid, "schedule list")[1]["schedules"] == []
    assert _cc(eng, sid, f"schedule remove {sc}")[1]["error"] == "not_found"


def test_skill_schedule_once_runs_exactly_once(eng, repo, tmp_path):
    """DV-697: `--in`·`--at` 한 번짜리는 그 시각이 지난 첫 분에 한 번만 돈다 — 같은 분·다음 분·엔진을 새로 켠 뒤에도 다시 안 돈다."""
    from datetime import datetime, timedelta

    from moonlet_server.ccengine.store import Store
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)
    code, out = _cc(eng, sid, "schedule add --in 1분 --name 농담 --prompt '#text 농담 하나'")
    sc = out["schedule"]
    assert code == 0 and sc["cron"] == "" and sc["when"].startswith("한 번 · ") and sc["next_run"] and sc["once_at"]
    at = datetime.fromtimestamp(sc["once_at"])
    assert timedelta(seconds=50) < at - datetime.now() <= timedelta(minutes=1)
    assert any(e["data"].get("text", "").startswith(f"예약 #{sc['id']} 등록: 농담 · 한 번") for e in eng.events(sid))
    from moonlet_server.ccengine.worker import moonlet_cc
    with pytest.raises(SystemExit) as e:  # CLI: --cron·--in·--at 중 하나만
        moonlet_cc.main(["schedule", "add", "--in", "1분", "--cron", "* * * * *", "--name", "x", "--prompt", "y"])
    assert e.value.code == 2
    assert _cc(eng, sid, "schedule add --in 사흘 --name x --prompt y")[1]["error"] == "bad_cron"
    assert _cc(eng, sid, "schedule add --at '2020-01-01 09:00' --name x --prompt y")[1]["error"] == "bad_cron"
    assert _on_loop(eng, eng.engine.run_due, at - timedelta(seconds=30)) == []  # 아직
    # 같은 분에 두 번 불러도 한 번만(늦게 켜진 엔진처럼 한참 지난 시각이어도 한 번은 돈다)
    late = at + timedelta(minutes=5)
    opened = _on_loop(eng, eng.engine.run_due, late)
    assert len(opened) == 1 and _on_loop(eng, eng.engine.run_due, late) == []
    assert _on_loop(eng, eng.engine.run_due, late + timedelta(minutes=1)) == []
    eng.wait_idle(opened[0])
    s = eng.session(opened[0])["session"]
    assert (s["title"], s["schedule_id"], s["last_line"]) == ("⏰ 농담", sc["id"], "받은 글: #text 농담 하나")
    listed = _cc(eng, sid, "schedule list")[1]["schedules"]
    assert listed[0]["when"].endswith("· 끝남") and listed[0]["next_run"] is None
    # 앱: 한 번짜리는 주기를 못 바꾼다(이름은 된다), 지금 한 번은 된다
    assert eng.http.patch(f"/v1/schedules/{sc['id']}", json={"cron": "0 9 * * *"}).json()["error"] == "once"
    assert eng.http.patch(f"/v1/schedules/{sc['id']}", json={"name": "농담2"}).json()["name"] == "농담2"
    # 엔진을 새로 켜도(같은 DB) 다시 돌지 않는다 — 돈 기록이 DB에 있다
    store = Store(eng.engine.cfg.data_dir / "engine.db")
    assert store.claim_once(sc["id"], late.timestamp()) is False
    store.close()
    assert _cc(eng, sid, f"schedule remove {sc['id']}")[1]["ok"]
    assert eng.engine.store._q("SELECT COUNT(*) FROM cc_schedule_once").fetchone()[0] == 0


def test_parse_once_times():
    from datetime import datetime

    from moonlet_server.ccengine import cron
    now = datetime(2026, 11, 10, 14, 3, 40)
    assert cron.parse_once("", "1분", now) == datetime(2026, 11, 10, 14, 4, 40)
    assert cron.parse_once("", "1분 뒤", now) == datetime(2026, 11, 10, 14, 4, 40)
    assert cron.parse_once("", "1h30m", now) == datetime(2026, 11, 10, 15, 33, 40)
    assert cron.parse_once("", "1시간 30분", now) == datetime(2026, 11, 10, 15, 33, 40)
    assert cron.parse_once("", "1일", now) == datetime(2026, 11, 11, 14, 3, 40)
    assert cron.parse_once("14:05", "", now) == datetime(2026, 11, 10, 14, 5)
    assert cron.parse_once("09:00", "", now) == datetime(2026, 11, 11, 9, 0)  # 지난 시각이면 다음 날
    assert cron.parse_once("2026-11-10 18:00", "", now) == datetime(2026, 11, 10, 18, 0)
    assert cron.parse_once("2026-12-01T07:30", "", now) == datetime(2026, 12, 1, 7, 30)
    for at, after in [("", ""), ("14:05", "1분"), ("", "1분x"), ("", "0분"), ("2026-11-10 14:00", ""), ("", "400일"), ("내일", "")]:
        with pytest.raises(cron.CronError):
            cron.parse_once(at, after, now)


def test_skill_notify_owner(eng, repo, tmp_path):
    """DV-697: moonlet-notify는 대화에 안내 줄(notice + push)을 남긴다 — 서버가 그 줄을 집주인 기기에 보낸다(test_cc)."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)
    code, out = _cc(eng, sid, "notify '버그가 무서워서요.' --title '농담 하나'")
    assert code == 0 and out == {"ok": True, "to": "집주인 안드로이드 기기", "opens": f"이 세션(#{sid})"}
    ev = [e for e in eng.events(sid) if e["kind"] == "notice" and e["data"].get("push")][-1]
    assert ev["data"] == {"text": "집주인 앱에 알림을 보냈어요: 농담 하나 — 버그가 무서워서요.",
                          "push": {"title": "농담 하나", "body": "버그가 무서워서요."}}
    assert ev["turn"] is not None
    assert _cc(eng, sid, "notify '  '")[1]["error"] == "empty"
    assert eng.http.post("/v1/hook/notify", json={"session": sid, "turn": 1, "text": "x"}).status_code == 403  # 서버 토큰으로는 못 부름


def test_app_schedules_share_table_with_skill(eng, repo, tmp_path):
    """DV-544: 앱 API(서버 토큰)와 스킬(훅 토큰)이 같은 예약을 본다. 일시정지는 정해진 실행만 막고, 지금 한 번은 돈다.
    그리핀 대화에서 Claude가 만든 예약은 앱 API가 생기기 전과 똑같이 돈다(UP-64)."""
    from datetime import datetime
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작", "model": "sonnet"})["session"]["id"]
    eng.wait_idle(sid)
    code, out = _cc(eng, sid, "schedule add --cron '20 8 * * 1-5' --name 출근 --prompt '#text 출근 보고'")
    by_claude = out["schedule"]["id"]
    assert code == 0 and out["schedule"]["when"] == "평일 08:20" and out["schedule"]["paused"] is False
    mine = eng.post("/v1/schedules", {"repo_id": repo["id"], "name": "점검", "cron": "*/15 * * * *", "prompt": "#text 점검",
                                      "effort": "high"})
    assert (mine["when"], mine["model"], mine["effort"], mine["runs"]) == ("15분마다", None, "high", [])
    listed = eng.get("/v1/schedules", params={"repo_id": repo["id"]})
    assert [x["name"] for x in listed] == ["출근", "점검"] and listed[0]["repo_name"] == "demo" and listed[0]["model"] == "sonnet"
    assert {x["id"] for x in _cc(eng, sid, "schedule list")[1]["schedules"]} == {by_claude, mine["id"]}  # Claude도 앱 것을 본다
    assert eng.http.post("/v1/schedules", json={"repo_id": repo["id"], "name": "x", "cron": "0 9 * *", "prompt": "y"}).json()["error"] == "bad_cron"
    assert eng.http.post("/v1/schedules", json={"repo_id": 999, "name": "x", "cron": "0 9 * * *", "prompt": "y"}).status_code == 404
    # 미리보기: 사람이 읽는 주기 · 다음 실행 · 30분보다 잦으면 경고
    p = eng.get("/v1/cron/preview", params={"expr": "*/15 * * * *", "n": 3})
    assert p["when"] == "15분마다" and len(p["next"]) == 3 and p["min_gap"] == 15 and p["frequent"] is True
    assert eng.get("/v1/cron/preview", params={"expr": "0 9 * * *"})["frequent"] is False
    assert eng.http.get("/v1/cron/preview", params={"expr": "61 * * * *"}).json()["error"] == "bad_cron"
    # 고치기·일시정지: 온 칸만 바뀐다
    got = eng.http.patch(f"/v1/schedules/{by_claude}", json={"paused": True}).json()
    assert got["paused"] is True and got["cron"] == "20 8 * * 1-5" and got["prompt"] == "#text 출근 보고"
    got = eng.http.patch(f"/v1/schedules/{mine['id']}", json={"cron": "0 9 * * 1,3,5", "name": "주 3회"}).json()
    assert (got["name"], got["when"], got["effort"]) == ("주 3회", "매주 월·수·금 09:00", "high")
    monday = datetime(2026, 11, 9, 8, 20, 30)
    assert _on_loop(eng, eng.engine.run_due, monday) == []  # 출근은 멈춤
    eng.http.patch(f"/v1/schedules/{by_claude}", json={"paused": False})
    opened = _on_loop(eng, eng.engine.run_due, monday)
    assert len(opened) == 1
    eng.wait_idle(opened[0])
    s = eng.session(opened[0])["session"]
    assert (s["title"], s["model"], s["schedule_id"]) == ("⏰ 출근", "sonnet", by_claude)  # Claude가 만든 예약 그대로(모델 이어받음)
    # 지금 한 번: 멈춰 있어도 돌고, 실행 기록에 남는다(최근 것부터)
    eng.http.patch(f"/v1/schedules/{mine['id']}", json={"paused": True})
    now = eng.post(f"/v1/schedules/{mine['id']}/run")["session"]
    eng.wait_idle(now["id"])
    assert now["schedule_id"] == mine["id"] and now["effort"] == "high" and now["title"] == "⏰ 주 3회"
    runs = eng.get(f"/v1/schedules/{mine['id']}")["runs"]
    assert [(r["session_id"], r["manual"]) for r in runs] == [(now["id"], 1)]
    assert eng.get(f"/v1/schedules/{by_claude}")["runs"][0]["session_id"] == opened[0]
    assert eng.session(sid)["session"]["schedule_id"] is None  # 사람이 연 세션
    # 지우기: 앱에서 지운 것은 Claude의 list에서도 빠진다
    assert eng.http.delete(f"/v1/schedules/{mine['id']}").status_code == 204
    assert [x["id"] for x in _cc(eng, sid, "schedule list")[1]["schedules"]] == [by_claude]
    assert eng.http.delete(f"/v1/schedules/{mine['id']}").status_code == 404


def test_schedule_tables_are_new_and_old_sessions_link_by_title(tmp_path):
    """표 5는 새 빈 표만 만든다(UP-76) — 전에 있던 예약·세션 줄은 그대로고, 그때 연 `⏰` 세션은 제목으로 예약을 찾는다."""
    import sqlite3

    from moonlet_server.ccengine.store import _MIGRATIONS, Store
    path = tmp_path / "engine.db"
    db = sqlite3.connect(path)
    for i, sql in enumerate(_MIGRATIONS[:4], start=1):
        db.executescript(f"BEGIN; {sql} PRAGMA user_version = {i}; COMMIT;")
    db.execute("INSERT INTO cc_repos(name, path, created_at) VALUES ('demo', '/x', 0)")
    db.execute("INSERT INTO cc_schedules(repo_id, name, cron, prompt, created_by, last_run, created_at) "
               "VALUES (1, '아침', '0 9 * * *', 'p', 3, 100, 0)")
    db.execute("INSERT INTO cc_sessions(repo_id, title, created_at, updated_at) VALUES (1, '⏰ 아침', 0, 0)")
    db.execute("INSERT INTO cc_sessions(repo_id, title, created_at, updated_at) VALUES (1, '아침', 0, 0)")
    db.commit()
    before = db.execute("SELECT * FROM cc_schedules").fetchall()
    db.close()
    store = Store(path)
    assert [tuple(r) for r in store._q("SELECT * FROM cc_schedules").fetchall()] == before
    assert store.schedule(1)["paused"] == 0 and store.schedule_runs(1, 5) == []
    assert store.schedule(1)["backend"] == "claude"  # 표 8(#464) 전의 예약은 claude로 연다
    assert (store.schedule_of_session(1), store.schedule_of_session(2)) == (1, None)
    store.close()


def test_cron_describes_app_presets():
    from moonlet_server.ccengine import cron
    cases = {"0 9 * * *": "매일 09:00", "20 8 * * 1-5": "평일 08:20", "0 9 * * 1": "매주 월요일 09:00",
             "0 9 * * 1,3,5": "매주 월·수·금 09:00", "0 10 * * 6,0": "주말 10:00", "0 10 * * 0,6": "주말 10:00",
             "30 7 * * 0": "매주 일요일 07:30", "0 0 1 * *": "매월 1일 00:00", "0 */2 * * *": "2시간마다 정각",
             "15 */3 * * *": "3시간마다 15분", "*/15 * * * *": "15분마다", "5 * * * *": "매시 05분", "5 4 * * */2": "5 4 * * */2"}
    assert {e: cron.describe(e) for e in cases} == cases


def test_cron_rules_match_ikran():
    from datetime import datetime

    from moonlet_server.ccengine import cron
    assert cron.parse("*/15 * * * *").next_after(datetime(2026, 11, 6, 10, 7)) == datetime(2026, 11, 6, 10, 15)
    assert cron.parse("0 9 * * 7").next_after(datetime(2026, 11, 6, 10, 0)) == datetime(2026, 11, 8, 9, 0)  # 7 = 일요일
    both = cron.parse("0 0 1 * 1")  # 일·요일이 둘 다 정해지면 둘 중 하나
    assert both.matches(datetime(2026, 11, 1)) and both.matches(datetime(2026, 11, 2)) and not both.matches(datetime(2026, 11, 3))
    assert cron.parse("0 0 30 2 *").next_after(datetime(2026, 1, 1)) is None
    assert cron.parse("10-20/5 * * * *").fields[0] == {10, 15, 20}
    for bad in ("* * * *", "60 * * * *", "*/0 * * * *", "a * * * *"):
        with pytest.raises(cron.CronError):
            cron.parse(bad)
    assert [cron.describe(x) for x in ("*/30 * * * *", "5 * * * *", "0 9 * * *", "0 0 1 * *")] == \
        ["30분마다", "매시 05분", "매일 09:00", "매월 1일 00:00"]


def test_parser_task_lines():
    lines = [({"subtype": "task_started"}, False), ({"subtype": "task_progress"}, False),
             ({"subtype": "task_updated", "patch": {"status": "running"}}, False),
             ({"subtype": "task_updated", "patch": {"status": "completed"}}, True), ({"subtype": "task_notification"}, True)]
    for extra, done in lines:
        [(kind, data)] = parser.parse_line(json.dumps({"type": "system", "task_id": "t1", **extra}))
        assert (kind, data["id"], data["done"]) == ("task", "t1", done)
    assert parser.parse_line(json.dumps({"type": "system", "subtype": "task_started"})) == []  # id 없으면 버린다


def test_ui_file_event_and_ultracode_chip():
    from moonlet_server.ui.screens import cc as screen
    assert ("ultracode", "ultracode") in screen.EFFORTS
    node = screen.event_node({"kind": "file", "data": {"name": "보고서.html", "path": "/o/1-보고서.html"}}, link=lambda p: {"open": p})
    dumped = json.dumps(node, ensure_ascii=False)
    assert "📎 보고서.html" in dumped and "받기" in dumped
    assert screen.SPEAKERS["file"] == "Claude"
