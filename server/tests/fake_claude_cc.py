#!/usr/bin/env python3
"""세션 엔진 시험용 가짜 `claude`(설계 15.1). 엔진은 `MOONLET_CC_CLAUDE_BIN`으로 이것을 가리킨다.

실제 CLI처럼 stdin의 stream-json 한 줄을 읽고 stream-json 줄을 내보낸다. 부를 때마다 argv·env·cwd를
`MOONLET_FAKE_CC_LOG`(JSON 줄)에 남긴다. 시나리오는 메시지 글의 낱말로 고른다:
  #text #tool #write #slow #subagent #unknown #protected #choice #badchoice #error #compact #workflow #bg:<종류> #cc #tf
`--resume`으로 불렸고 `MOONLET_FAKE_CC_EMPTY_RESUME`가 있으면 빈 대화에 붙은 것처럼 빈 result만 낸다.
"""

import json
import os
import select
import shlex
import subprocess
import sys
import time


def emit(obj) -> None:
    sys.stdout.write((obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)) + "\n")
    sys.stdout.flush()


def arg(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


SESSION = "x"  # 지금 대화 ID(init에서 정한다) — 답 줄에 실어 [다시 받기]가 갈라 낼 자리를 남긴다(LEADER-641)
_UUIDS = iter(range(1, 10**6))


def text(t, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent, "uuid": f"msg-{os.getpid()}-{next(_UUIDS)}", "session_id": SESSION,
            "message": {"content": [{"type": "text", "text": t}]}}


def tool_use(tid, name, inp, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def tool_result(tid, content, error=False):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": content, "is_error": error}]}}


def result(t="", error=False):
    return {"type": "result", "subtype": "error_during_execution" if error else "success", "is_error": error,
            "total_cost_usd": 0.01, "duration_ms": 1200, "num_turns": 1, "result": t}


def run_hook(argv, tool_name, tool_input) -> dict:
    settings = json.load(open(arg(argv, "--settings")))
    cmd = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    # 진짜 claude처럼 이 턴의 실제 effort 단계를 싣는다(--effort가 없으면 가짜 기본 fake-effort, LEADER-705)
    payload = {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input,
               "effort": {"level": arg(argv, "--effort") or "fake-effort"}}
    out = subprocess.run(cmd, shell=True, input=json.dumps(payload), capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout)["hookSpecificOutput"]


def call_mcp_tool(argv, name, arguments) -> dict:
    """`--mcp-config`들에서 그 서버(`moonlet` 또는 `moonlet_tf:<도구>`)를 실제 claude처럼 띄워(env 물려줌) 도구 하나를 부르고 result를 돌려준다."""
    server, _, tool = name.rpartition(":")
    server = server or "moonlet"
    confs = {}
    for i, a in enumerate(argv):
        if a == "--mcp-config":
            confs.update(json.load(open(argv[i + 1])).get("mcpServers", {}))
    conf, name = confs[server], tool
    env = {**os.environ, **conf.get("env", {})}
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
    ]
    out = subprocess.run([conf["command"], *conf["args"]], input="".join(json.dumps(r) + "\n" for r in reqs),
                         capture_output=True, text=True, env=env, timeout=60)
    lines = [json.loads(ln) for ln in out.stdout.splitlines() if ln.strip()]
    return lines[-1]["result"]


def call_mcp(argv, tool_name, tool_input) -> dict:
    res = call_mcp_tool(argv, "approve", {"tool_name": tool_name, "input": tool_input})
    return json.loads(res["content"][0]["text"])


def stdin_lines(timeout: float):
    """stdin 한 줄씩(버퍼 없이 fd로 — select가 남은 줄을 놓치지 않게). 줄이 없으면 None, 닫히면 ""."""
    buf = b""
    while True:
        while b"\n" not in buf:
            ready, _, _ = select.select([0], [], [], timeout)
            if not ready:
                yield None
                continue
            chunk = os.read(0, 65536)
            if not chunk:
                yield ""
                return
            buf += chunk
        line, buf = buf.split(b"\n", 1)
        yield line.decode()


def background_jobs(prompt: str) -> int:
    """답 뒤 남는 작업(AR-35). `#bg:bash`(끝나지 않는 `find /`) · `#bg:workflow` · `#bg:none`(task_type 없음)을 띄우고 답한다.
    stdin으로 온 줄은 `<LOG>.stdin`에 남긴다. stop_task: MOONLET_FAKE_CC_STOP = ok(멈추고 killed) · ignore · error.
    답 뒤 user 줄은 되울리고(MOONLET_FAKE_CC_NO_ECHO면 안 되울림) 남은 작업을 끝낸 뒤 result를 낸다.
    bash가 아닌 작업은 MOONLET_FAKE_CC_JOB_DONE초 뒤 끝나고 두 번째 result를 낸다."""
    jobs = {}
    for i, typ in enumerate(prompt.split("#bg:")[1:], 1):
        typ = typ.split()[0] if typ.split() else "bash"
        jid, tid = f"bg{i}", f"b{i}"
        if typ == "bash":
            emit(tool_use(tid, "Bash", {"command": "find / -name codex", "run_in_background": True}))
            emit(tool_result(tid, f"Command running in background with ID: {jid}"))
        else:
            emit(tool_use(tid, "Workflow" if typ == "workflow" else "Task", {"description": f"{typ} 조사"}))
        line = {"type": "system", "subtype": "task_started", "task_id": jid, "tool_use_id": tid, "description": f"{typ} 조사"}
        if typ != "none":
            line["task_type"] = f"local_{typ}"
        emit(line)
        jobs[jid] = typ
    emit(text("찾는 중이에요"))
    emit(result("찾는 중이에요"))
    done_at = time.time() + float(os.environ.get("MOONLET_FAKE_CC_JOB_DONE") or 3600)
    log = os.environ.get("MOONLET_FAKE_CC_LOG")
    for raw in stdin_lines(0.1):
        if time.time() >= done_at:
            for jid in [j for j, t in jobs.items() if t != "bash"]:
                emit({"type": "system", "subtype": "task_notification", "task_id": jid, "status": "completed"})
                jobs.pop(jid)
            done_at = float("inf")
            if not jobs:
                emit(text("작업이 끝났어요"))
                emit(result("작업이 끝났어요"))
        if raw is None:
            continue
        if raw == "":
            return 0
        if log:
            with open(log + ".stdin", "a") as f:
                f.write(raw + "\n")
        msg = json.loads(raw)
        req = msg.get("request") or {}
        if msg.get("type") == "user":  # 답 끝에 바로 넣은 메시지(AR-35 4.4): 되울리고, 남은 작업을 끝내고 답한다
            if not os.environ.get("MOONLET_FAKE_CC_NO_ECHO"):
                emit({**msg, "isReplay": True})
            for jid in [j for j, t in jobs.items() if t != "bash"]:
                emit({"type": "system", "subtype": "task_notification", "task_id": jid, "status": "completed"})
                jobs.pop(jid)
            emit(text("이어서 답했어요"))
            emit(result("이어서 답했어요"))
            continue
        if msg.get("type") == "control_request" and req.get("subtype") == "stop_task":
            mode = os.environ.get("MOONLET_FAKE_CC_STOP") or "ok"
            if mode == "ignore":
                continue
            if mode == "error":
                emit({"type": "control_response", "response": {"subtype": "error", "request_id": msg["request_id"],
                                                                "error": "stop_task is not supported in this context"}})
                continue
            emit({"type": "control_response", "response": {"subtype": "success", "request_id": msg["request_id"]}})
            # 끝 줄이 둘 온다 — task_updated(끝 상태) 뒤 task_notification. 둘째가 첫째의 표시를 지우면 안 된다
            emit({"type": "system", "subtype": "task_updated", "task_id": req["task_id"], "patch": {"status": "killed"}})
            emit({"type": "system", "subtype": "task_notification", "task_id": req["task_id"], "status": "killed"})
            jobs.pop(req["task_id"], None)
            # 진짜 claude는 멈춘 작업 뒤 새 result를 내지 않는다(DV-466 T0 실측) — stdin이 닫히길 기다린다
    return 0


def suggestion(argv, prompt: str) -> int:
    """입력어 추천(`--prompt-suggestions`, LEADER-973): 실제 CLI 2.1.331처럼(#895 실측) result 0.7초 뒤 한 줄, stdin이 먼저 닫히면
    추천 없이 끝난다. 추천을 낸 뒤에도 stdin이 닫힐 때까지 남는다. `#suggest:none`은 추천을 안 내고, `#suggest:error`는 에러 result,
    `#suggest:job`은 추천 전에 작업을 띄워 1초 뒤 끝낸다. 되울린 user 줄에는 추천 없이 답한다. 답 앞에 MOONLET_FAKE_CC_SUGGEST_AFTER초를 쉰다."""
    time.sleep(float(os.environ.get("MOONLET_FAKE_CC_SUGGEST_AFTER") or 0))
    emit(text("다 했어요"))
    emit(result("다 했어요", error="#suggest:error" in prompt))
    end = time.time()
    due = end + 0.7 if "--prompt-suggestions" in argv and "#suggest:" not in prompt else float("inf")
    job_start, job_end = (end + 0.2, end + 1.2) if "#suggest:job" in prompt else (float("inf"), float("inf"))
    for raw in stdin_lines(0.05):
        if raw == "":
            return 0
        if raw is not None and json.loads(raw).get("type") == "user":
            due = float("inf")
            emit({**json.loads(raw), "isReplay": True})
            time.sleep(1.5)  # 앞 답 몫의 닫기(시험에서 1초)보다 오래 걸리는 답
            ready, _, _ = select.select([0], [], [], 0)
            said = "이어서 답했어요" if not ready else "stdin이 먼저 닫혔어요"
            emit(text(said))
            emit(result(said))
        if time.time() >= due:
            due = float("inf")
            emit({"type": "prompt_suggestion", "suggestion": "  시험도 돌려 줘 ", "uuid": "sug-1", "session_id": SESSION})
        if time.time() >= job_start:
            job_start = float("inf")
            emit({"type": "system", "subtype": "task_started", "task_id": "late1", "description": "늦은 작업", "task_type": "local_workflow"})
        if time.time() >= job_end:
            job_end = float("inf")
            emit({"type": "system", "subtype": "task_notification", "task_id": "late1", "status": "completed"})
            emit(text("늦은 작업이 끝났어요"))
            emit(result("늦은 작업이 끝났어요"))
    return 0


def main() -> int:
    argv = sys.argv[1:]
    line = sys.stdin.readline()
    prompt = json.loads(line)["message"]["content"][0]["text"] if line.strip() else ""
    log = os.environ.get("MOONLET_FAKE_CC_LOG")
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "prompt": prompt,
                                "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "ANTHROPIC", "MOONLET_CC_", "TF_"))}})
                    + "\n")
    global SESSION
    resume = "--resume" in argv
    # --fork-session은 실제 CLI처럼 새 대화 ID를 받는다
    SESSION = ("fork-" + str(os.getpid()) if "--fork-session" in argv
               else "uuid-" + (arg(argv, "--resume") or arg(argv, "--name") or "x"))
    emit({"type": "system", "subtype": "init", "session_id": SESSION, "model": arg(argv, "--model") or "fake-model"})
    if "--replay-user-messages" in argv and line.strip() and not prompt.lstrip().startswith("/"):
        emit({**json.loads(line), "isReplay": True})  # 실제 CLI처럼 집어 든 메시지를 되울린다(AR-35 4.4)
    if resume and os.environ.get("MOONLET_FAKE_CC_EMPTY_RESUME"):
        emit(result(""))
        return 0

    once = os.environ.get("MOONLET_FAKE_CC_FAIL_ONCE")  # 이 파일이 있으면 지우고 한 번 실패(같은 질문을 다시 보내는 [다시 받기] 시험)
    if "#error" in prompt or (once and os.path.exists(once) and not os.remove(once)):
        sys.stderr.write("boom: fake failure\n")
        return 1
    if "#slow" in prompt:
        emit(text("천천히 하는 중"))
        for _ in range(int(float(os.environ.get("MOONLET_FAKE_CC_SLOW") or 60) * 10)):
            time.sleep(0.1)
            emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "."}}})
        emit(result("slow done"))
        return 0
    if "#steer" in prompt:  # 답하는 중에 stdin으로 온 메시지를 그 턴 안에서 집어 든다([지금 보내기], LEADER-656)
        emit(text("천천히 하는 중"))
        end = time.time() + 20
        for raw in stdin_lines(0.1):
            if raw == "" or time.time() > end:
                break
            if raw is None:
                emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "."}}})
                continue
            msg = json.loads(raw)
            if msg.get("type") == "user":
                emit({**msg, "isReplay": True})
                emit(text(f"끼어든 말 받음: {msg['message']['content'][0]['text']}"))
                break
        emit(result("steer done"))
        return 0
    if "#tool" in prompt:
        emit(tool_use("t1", "Read", {"file_path": "README.md"}))
        emit(tool_result("t1", "README 첫 줄"))
        emit(tool_use("t2", "TodoWrite", {"todos": [{"content": "읽기", "status": "completed"}, {"content": "쓰기", "status": "in_progress"}]}))
        emit(text("README를 읽었어요"))
        emit(result("README를 읽었어요"))
        return 0
    if "#subagent" in prompt:
        emit(tool_use("t1", "Task", {"description": "찾기"}))
        emit(tool_use("s1", "Grep", {"pattern": "x"}, parent="t1"))
        emit(text("하위 작업 안쪽 글", parent="t1"))
        emit(text("하위 작업이 끝났어요"))
        emit(result("하위 작업이 끝났어요"))
        return 0
    if "#unknown" in prompt:
        emit("not json at all")
        emit({"type": "mystery", "foo": 1})
        emit({"type": "assistant", "message": {"content": [{"type": "weird_block"}, "str", {"type": "text", "text": "아는 줄"}]}})
        emit(result("아는 줄"))
        return 0
    if "#protected" in prompt:
        decision = call_mcp(argv, "Write", {"file_path": ".claude/settings.json", "content": "{}"})
        emit(text(f"승인 결과: {decision['behavior']} {decision.get('message', '')}"))
        emit(result("protected"))
        return 0
    if "#badchoice" in prompt or "#choice" in prompt:
        options = [str(i) for i in range(11)] if "#badchoice" in prompt else ["사과", "배"]
        res = call_mcp_tool(argv, "ask_choice", {"question": "무엇을 고를까요?", "options": options})
        emit(text(f"선택 결과: {'오류 ' if res.get('isError') else ''}{res['content'][0]['text']}"))
        emit(result("choice"))
        return 0
    if "#write" in prompt:
        target = os.path.join(os.getcwd(), "note.txt")
        inp = {"file_path": target, "content": "hello"}
        emit(tool_use("w1", "Write", inp))
        hook = run_hook(argv, "Write", inp)
        if hook["permissionDecision"] == "allow":
            with open(target, "w") as f:
                f.write("hello")
            emit(tool_result("w1", f"wrote {target}"))
        else:
            emit(tool_result("w1", hook["permissionDecisionReason"], error=True))
            # 실제 claude라면 거절 이유를 읽고 다음 행동을 고른다. 엔진이 곧 프로세스를 끝낸다.
            time.sleep(30)
        emit(text(f"썼어요: {target}"))
        emit(result("write done"))
        return 0
    if "#attach" in prompt:  # 올린 파일(프롬프트 끝 "- <절대 경로>")을 읽어 대문자로 out.txt에 쓴다(P3)
        src = [ln[2:] for ln in prompt.splitlines() if ln.startswith("- /")]
        body = "".join(open(p).read() for p in src).upper()
        target = os.path.join(os.getcwd(), "out.txt")
        emit(tool_use("a1", "Write", {"file_path": target, "content": body}))
        with open(target, "w") as f:
            f.write(body)
        emit(tool_result("a1", f"wrote {target}"))
        emit(text(f"올린 파일 {len(src)}개를 읽고 out.txt를 만들었어요"))
        emit(result("attach done"))
        return 0
    if "#compact" in prompt:  # 턴 중 자동 압축: 앞 호출 150k → 압축 → 뒤 호출 30k. 하위 작업 usage는 세지 않는다(DV-429)
        def step(t, inp, cache_read, parent=None):
            m = text(t, parent)
            m["message"]["usage"] = {"input_tokens": inp, "cache_read_input_tokens": cache_read,
                                     "cache_creation_input_tokens": 1000, "output_tokens": 500}
            return m
        emit(step("길게 읽는 중", 2000, 147000))
        emit({"type": "system", "subtype": "compact_boundary", "compact_metadata": {"trigger": "auto", "pre_tokens": 150000}})
        emit(step("압축 뒤 이어서", 3000, 26000))
        emit(step("하위 작업 안쪽", 0, 190000, parent="t9"))
        res = result("compact done")
        res["modelUsage"] = {"claude-haiku-4-5": {"contextWindow": 200000}, "claude-opus-5-5": {"contextWindow": 200000}}
        emit(res)
        return 0
    if "#workflow" in prompt:  # ultracode 백그라운드 워크플로(DV-436). 실제 claude처럼 stdin이 닫혀 있으면 첫 result 뒤에 끝난다
        emit({"type": "system", "subtype": "task_started", "task_id": "wf1", "description": "워크플로"})
        emit(text("워크플로를 백그라운드로 띄웠어요"))
        emit(result("launched in background"))
        ready, _, _ = select.select([sys.stdin], [], [], 0.5)
        if ready and sys.stdin.readline() == "":
            return 0  # 엔진이 stdin을 닫았다 → 워크플로도 끊김
        emit({"type": "system", "subtype": "task_progress", "task_id": "wf1", "description": "워크플로"})
        emit({"type": "system", "subtype": "task_updated", "task_id": "wf1", "patch": {"status": "completed"}})
        emit(text("워크플로 결과: 3건"))
        emit(result("워크플로 결과: 3건"))
        sys.stdin.readline()  # 실제 claude처럼 stdin이 닫힐 때까지 기다린다
        return 0
    if "#bg:" in prompt:
        return background_jobs(prompt)
    if "#cc " in prompt:  # 그리핀 스킬 CLI를 실제 세션 env로 부른다: "#cc <인자들>"(DV-436)
        args = shlex.split(prompt.split("#cc ", 1)[1].splitlines()[0])
        out = subprocess.run([sys.executable, os.environ["MOONLET_CC_TOOL"], *args], capture_output=True, text=True, timeout=60)
        emit(text(f"도구: {out.returncode} {out.stdout.strip()}"))
        emit(result("cc"))
        return 0
    if "#tf " in prompt:  # tf 창구 도구를 부른다: "#tf <도구> <JSON 인자>"(AR-32)
        tool, _, raw = prompt.split("#tf ", 1)[1].splitlines()[0].partition(" ")
        res = call_mcp_tool(argv, f"moonlet_tf:{tool}", json.loads(raw or "{}"))
        emit(text(f"tf: {'오류 ' if res.get('isError') else ''}{res['content'][0]['text']}"))
        emit(result("tf"))
        return 0
    if "#suggest" in prompt:
        return suggestion(argv, prompt)
    if "#secret" in prompt:
        hook = run_hook(argv, "Bash", {"command": "cat ~/srv/moonlet/secrets/cc-engine.token"})
        emit(text(f"훅: {hook['permissionDecision']}"))
        emit(result("secret"))
        return 0

    for piece in ("안녕", "하세요"):
        emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": piece}}})
    emit(text(f"받은 글: {prompt}"))
    if "#stop" in prompt:  # 진짜 claude처럼 턴 끝 Stop 훅(도구 없이도 effort.level이 온다, LEADER-708) — 출력이 없어야 한다
        settings = json.load(open(arg(argv, "--settings")))
        out = subprocess.run(settings["hooks"]["Stop"][0]["hooks"][0]["command"], shell=True, capture_output=True, text=True, timeout=60,
                             input=json.dumps({"hook_event_name": "Stop", "effort": {"level": arg(argv, "--effort") or "fake-effort"}}))
        if out.stdout.strip():
            emit(text(f"Stop 훅이 무언가 찍음: {out.stdout.strip()}"))
    emit(result(f"받은 글: {prompt}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
