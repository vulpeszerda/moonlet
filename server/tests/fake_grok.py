#!/usr/bin/env python3
"""그리핀 grok backend 시험용 가짜 `grok`(AR-34 PR-4). 엔진은 `cfg.grok_bin`으로 이것을 가리킨다.

실제 CLI처럼 프롬프트를 `--single=`로 받고 streaming-messages-json(claude stream-json과 같은 모양) 줄을 낸다.
부를 때마다 argv·env·cwd·stdin이 닫혔는지를 `MOONLET_FAKE_GROK_LOG`(JSON 줄)에 남긴다. 시나리오는 프롬프트의 낱말로 고른다:
  #tools #secret #tfshell #tfwrite #lost #flaky #crash #slow
"""

import json
import os
import sys
import time
import uuid


def emit(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def text(t):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}


def tool_use(tid, name, inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def tool_result(tid, content):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": content}]}}


def result(t):
    return {"type": "result", "subtype": "success", "is_error": False, "result": t, "duration_ms": 10}


def main() -> int:
    argv = sys.argv[1:]
    prompt = next((a.split("=", 1)[1] for a in argv if a.startswith("--single=")), None)
    resume = argv[argv.index("--resume") + 1] if "--resume" in argv else None
    with open(os.environ["MOONLET_FAKE_GROK_LOG"], "a") as f:
        f.write(json.dumps({"argv": argv, "prompt": prompt, "resume": resume, "cwd": os.getcwd(),
                            "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "ANTHROPIC", "MOONLET_CC"))},
                            "stdin_closed": sys.stdin.read() == ""}, ensure_ascii=False) + "\n")
    if prompt is None:
        sys.stderr.write("error: --single 없음\n")
        return 2
    if resume and "#lost" in prompt:
        sys.stderr.write("Error: Failed to restore session from remote: request failed: 404 Not Found\n")
        return 1
    if resume and "#flaky" in prompt:
        sys.stderr.write("Error: Failed to restore session from remote: 503 Service Unavailable\n")
        return 1
    if "#crash" in prompt:
        return 3
    emit({"type": "system", "subtype": "init", "session_id": resume or str(uuid.uuid4()), "model": "grok-code"})
    secret = os.path.expanduser("~/srv/moonlet/secrets/openrouter.key")
    tf_state = os.environ.get("MOONLET_FAKE_GROK_TF_STATE", "")
    if "#tools" in prompt:
        emit(tool_use("g1", "run_terminal_command", {"command": "ls"}))
        emit(tool_result("g1", "README.md"))
        emit(tool_use("g2", "read_file", {"target_file": "README.md"}))
        emit(tool_result("g2", "# 시험 레포"))
        emit(tool_use("g3", "edit_notebook", {"path": "x.ipynb"}))  # 표에 없는 이름은 그대로
        emit(tool_result("g3", "ok"))
    for tag, use in (("#secret", tool_use("s1", "read_file", {"target_file": secret})),
                     ("#tfshell", tool_use("s2", "run_terminal_command", {"command": "cd ~/workspace/moonlet && .venv/bin/tf send /Leader x"})),
                     ("#tfwrite", tool_use("s3", "search_replace", {"file_path": f"{tf_state}/state.db", "old_string": "a", "new_string": "b"}))):
        if tag in prompt:
            emit(use)
            time.sleep(5)  # 끊기지 않으면 아래 글이 나온다
            emit(text("새면 안 되는 글"))
            emit(result("새면 안 되는 글"))
            return 0
    if "#slow" in prompt:
        for ch in "천천히 쓰는 중.":
            emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": ch}}})
            time.sleep(0.3)
    answer = f"grok 답: {prompt.splitlines()[-1][:40]}"
    emit(text(answer))
    emit(result(answer))
    if "#linger" in prompt:  # 답 뒤 백그라운드 명령이 남아 프로세스가 안 끝나는 경우(AR-35 4.7)
        time.sleep(60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
