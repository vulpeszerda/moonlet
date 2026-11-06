#!/usr/bin/env python3
"""그리핀 opencode backend 시험용 가짜 `opencode`(DV-470). 엔진은 `cfg.opencode_bin`으로 이것을 가리킨다.

진짜 1.19.5 `opencode run --format json`처럼 줄마다 `{type, sessionID, part}`를 낸다(step_start·text·tool_use·step_finish·error).
부를 때마다 argv·env·cwd·stdin이 닫혔는지·설정 글을 `MOONLET_FAKE_OPENCODE_LOG`(JSON 줄)에 남긴다. 시나리오는 프롬프트 낱말로:
  #tools #secret #tfshell #lost #crash #apierr #slow
"""

import json
import os
import sys
import time
import uuid

SID = None


def emit(t, part=None, **extra) -> None:
    sys.stdout.write(json.dumps({"type": t, "timestamp": int(time.time() * 1000), "sessionID": SID, "part": part or {}, **extra},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


def tool(call, name, inp, output="ok", status="completed"):
    state = {"status": status, "input": inp, **({"output": output} if status == "completed" else {"error": output})}
    emit("tool_use", {"type": "tool", "tool": name, "callID": call, "state": state})


def finish(total=100, inp=90, cost=0.001, reason="stop"):
    emit("step_finish", {"type": "step-finish", "reason": reason, "cost": cost,
                         "tokens": {"total": total, "input": inp, "output": total - inp, "reasoning": 0, "cache": {"write": 0, "read": 5}}})


def main() -> int:
    global SID
    argv = sys.argv[1:]
    resume = argv[argv.index("--session") + 1] if "--session" in argv else None
    prompt = argv[argv.index("--") + 1] if "--" in argv else None
    with open(os.environ["MOONLET_FAKE_OPENCODE_LOG"], "a") as f:
        f.write(json.dumps({"argv": argv, "prompt": prompt, "resume": resume, "cwd": os.getcwd(), "pwd": os.environ.get("PWD"),
                            "config": json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT") or "{}"),
                            "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "ANTHROPIC", "MOONLET_CC", "XDG_"))},
                            "stdin_closed": sys.stdin.read() == ""}, ensure_ascii=False) + "\n")
    if prompt is None:
        return 2
    if resume and "#lost" in prompt:
        sys.stderr.write("\x1b[91m\x1b[1mError: \x1b[0mSession not found\n")
        return 1
    if "#crash" in prompt:
        return 3
    SID = resume or f"ses_{uuid.uuid4().hex[:20]}"
    if "#apierr" in prompt:
        emit("error", error={"name": "UnknownError", "data": {"message": "Unexpected server error."}})
        return 1
    emit("step_start", {"type": "step-start"})
    secret = os.path.expanduser("~/srv/moonlet/secrets/openrouter.key")
    if "#tools" in prompt:
        tool("c1", "bash", {"command": "ls"}, "README.md\n")
        tool("c2", "read", {"filePath": "README.md"}, "# 시험 레포")
        tool("c3", "write", {"filePath": f"{os.environ.get('PWD')}/out.txt", "content": "hi"}, "Wrote file successfully.")
        tool("c4", "read", {"filePath": "/etc/hosts"}, "The user rejected permission to use this specific tool call.", "error")
        tool("c5", "todowrite", {"todos": [{"content": "할 일", "status": "in_progress", "priority": "high", "id": "1"}]})
        finish(reason="tool-calls")
        emit("step_start", {"type": "step-start"})
    for tag, (name, inp) in (("#secret", ("read", {"filePath": secret})),
                             ("#tfshell", ("bash", {"command": "cd ~/workspace/moonlet && .venv/bin/tf send /Leader x"}))):
        if tag in prompt:
            tool("s1", name, inp, "x")
            time.sleep(5)  # 끊기지 않으면 아래 글이 나온다
            emit("text", {"type": "text", "text": "새면 안 되는 글"})
            finish()
            return 0
    if "#slow" in prompt:
        time.sleep(5)
    emit("text", {"type": "text", "text": "\n"})  # 진짜도 빈 조각을 낸다
    emit("text", {"type": "text", "text": f"opencode 답: {prompt.splitlines()[-1][:40]}"})
    finish()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
