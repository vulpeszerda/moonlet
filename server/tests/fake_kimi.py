#!/usr/bin/env python3
"""그리핀 kimi backend 시험용 가짜 `kimi`(DV-654). 엔진은 `cfg.kimi_bin`으로 이것을 가리킨다.

진짜 2.5.2 `kimi -p … --output-format stream-json`처럼 줄마다 OpenAI 채팅 꼴 메시지를 낸다(`PromptJsonWriter` 코드에서 옮김):
첫 줄 `system.version` → 도구 부르기 줄(`assistant` + tool_calls) 바로 뒤 그 결과(`tool`) → 마지막 글 → 끝나면 `session.resume_hint`.
부를 때마다 argv·env·cwd·stdin이 닫혔는지를 `MOONLET_FAKE_KIMI_LOG`(JSON 줄)에 남긴다. 시나리오는 프롬프트 낱말로:
  #tools #secret #tfshell #lost #crash #occupied #slow #nowire #badwire
  #usage — 끝 줄 앞에 공식 사용량 줄 `turn.usage`(MoonshotAI/kimi-code#3080 제안 꼴, LEADER-655)를 낸다
대화 기록(DV-661): `MOONLET_FAKE_KIMI_HOME/sessions/wd_fake/<세션 id>/agents/main/wire.jsonl`에 턴마다 진짜 2.5.2 꼴 줄을 덧붙인다
(`turn.prompt` → 호출마다 `usage.record` + `token_counting.measured` → `token_counting.turn_recorded`). 컨텍스트는 턴마다 1000씩 는다.
  #mcp <서버__도구> <JSON 인자> — 진짜 kimi처럼 cwd의 `.kimi-code/mcp.json`에서 그 MCP 서버를 띄워(env는 제 것을 물려줌) 부르고 "mcp: …"로 답한다.
"""

import json
import os
import subprocess
import sys
import time
import uuid


def emit(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def call(cid, name, args, output) -> None:
    emit({"role": "assistant", "tool_calls": [{"type": "function", "id": cid, "function": {"name": name, "arguments": json.dumps(args)}}]})
    emit({"role": "tool", "tool_call_id": cid, "content": output})


def call_mcp(qualified: str, arguments: dict) -> str:
    server, tool = qualified.split("__", 1)
    conf = json.loads(open(".kimi-code/mcp.json").read())["mcpServers"][server]
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
    ]
    out = subprocess.run([conf["command"], *conf["args"]], input="".join(json.dumps(r) + "\n" for r in reqs),
                         capture_output=True, text=True, env={**os.environ, **conf.get("env", {})}, timeout=700)
    res = [json.loads(ln) for ln in out.stdout.splitlines() if ln.strip()][-1]["result"]
    return ("오류 " if res.get("isError") else "") + res["content"][0]["text"]


def record_wire(sid: str, model: str | None, last: str) -> None:
    if "#nowire" in last or not os.environ.get("MOONLET_FAKE_KIMI_HOME"):
        return
    d = os.path.join(os.environ["MOONLET_FAKE_KIMI_HOME"], "sessions", "wd_fake", sid, "agents", "main")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "wire.jsonl")
    if "#badwire" in last:
        with open(path, "a") as f:
            f.write('{"type":"turn.prompt"}\n깨진 줄\n{"type":"token_counting.turn_recorded","tokens":"많이"}\n')
        return
    turns = sum(1 for ln in open(path) if '"turn.prompt"' in ln) if os.path.exists(path) else 0
    tokens = 14000 + 1000 * turns
    model = model or "kimi-code/kimi-for-coding"
    effort = None if model == "kimi-code/kimi-k3-turbo" else "high"  # 설정에 support_efforts가 없는 모델은 노력 없음
    rows = [{"type": "turn.prompt", "agentId": "main"},
            # 실제로 쓴 별칭·노력(2026-11-11 실측 꼴, LEADER-708)
            {"type": "llm.request", "agentId": "main", "kind": "loop", "provider": "openai", "model": model.split("/")[-1],
             "modelAlias": model, **({"thinkingEffort": effort} if effort else {})},
            {"type": "usage.record", "agentId": "main", "model": model, "usageScope": "turn",
             "usage": {"inputOther": 1500, "output": 20, "inputCacheRead": 12000, "inputCacheCreation": 0}},
            {"type": "token_counting.measured", "agentId": "main", "tokens": tokens - 500},
            {"type": "usage.record", "agentId": "main", "model": model, "usageScope": "turn",
             "usage": {"inputOther": 400, "output": 28, "inputCacheRead": 13000, "inputCacheCreation": 100}},
            {"type": "token_counting.measured", "agentId": "main", "tokens": tokens},
            {"type": "turn.ended", "agentId": "main"},
            {"type": "token_counting.turn_recorded", "agentId": "main", "turnId": turns, "tokens": tokens}]
    with open(path, "a") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))


def main() -> int:
    argv = sys.argv[1:]
    prompt = next((a.removeprefix("--prompt=") for a in argv if a.startswith("--prompt=")), None)
    resume = argv[argv.index("-S") + 1] if "-S" in argv else None
    with open(os.environ["MOONLET_FAKE_KIMI_LOG"], "a") as f:
        f.write(json.dumps({"argv": argv, "prompt": prompt, "resume": resume, "cwd": os.getcwd(),
                            "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "ANTHROPIC", "MOONLET_CC", "KIMI"))},
                            "stdin_closed": sys.stdin.read() == ""}, ensure_ascii=False) + "\n")
    if prompt is None or "--auto" in argv:
        sys.stderr.write("error: Cannot combine --prompt with --auto.\n")
        return 1
    last = prompt.splitlines()[-1]
    if resume and "#lost" in last:
        sys.stderr.write(f'Error: Session "{resume}" not found.\n')
        return 1
    if "#crash" in last:
        return 3
    emit({"role": "meta", "type": "system.version", "version": "2.5.2"})
    if "#occupied" in last:
        emit({"type": "error", "code": "session.occupied", "message": "Session is busy in another client."})
        return 75
    sid = resume or f"session-{uuid.uuid4().hex[:12]}"
    if "#tools" in last:
        emit({"role": "assistant", "content": "먼저 볼게요."})
        call("Bash:0", "Bash", {"command": "ls"}, "README.md\n")
        call("Read:1", "Read", {"path": "README.md"}, "1\t# 시험 레포")
        call("Write:2", "Write", {"path": f"{os.getcwd()}/out.txt", "content": "hi"}, "Wrote 2 bytes")
        call("Edit:3", "Edit", {"path": "/etc/hosts", "old_string": "a", "new_string": "b"}, "Error: path is outside the workspace")
        call("TodoList:4", "TodoList", {"todos": [{"title": "할 일", "status": "in_progress"}]}, "ok")
    for tag, (name, args) in (("#secret", ("Read", {"path": os.path.expanduser("~/srv/moonlet/secrets/openrouter.key")})),
                              ("#tfshell", ("Bash", {"command": "cd ~/workspace/moonlet && .venv/bin/tf send /Leader x"}))):
        if tag in last:
            call("s:0", name, args, "x")
            time.sleep(5)  # 끊기지 않으면 아래 글이 나온다
            emit({"role": "assistant", "content": "새면 안 되는 글"})
            emit({"role": "meta", "type": "session.resume_hint", "session_id": sid})
            return 0
    if "#slow" in last:
        time.sleep(5)
    if last.startswith("#mcp "):
        _, qualified, raw = last.split(" ", 2)
        call("mcp:0", f"mcp__{qualified}", json.loads(raw), "done")
        emit({"role": "assistant", "content": f"mcp: {call_mcp(qualified, json.loads(raw))}"})
    else:
        emit({"role": "assistant", "content": f"kimi 답: {last[:40]}"})
    record_wire(sid, argv[argv.index("-m") + 1] if "-m" in argv else None, last)
    if "#usage" in last:
        emit({"role": "meta", "type": "turn.usage",
              "usage": {"inputTokens": 700, "outputTokens": 50, "cacheReadTokens": 20000, "cacheCreationTokens": 300}})
    emit({"role": "meta", "type": "session.resume_hint", "session_id": sid, "command": f"kimi -r {sid}",
          "content": f"To resume this session: kimi -r {sid}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
