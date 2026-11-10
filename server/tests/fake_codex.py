#!/usr/bin/env python3
"""그리핀 Codex backend 시험용 가짜 `codex`(DV-471). 엔진은 `cfg.codex_bin`으로 이것을 가리킨다.

실제 CLI처럼 `exec [resume] … -- [<thread id>] <글>`을 받고 `--json` 줄(2026-11-06 codex-cli 0.166.0 실측 꼴)을 낸다.
부를 때마다 argv·env·cwd·stdin이 닫혔는지를 `MOONLET_FAKE_CODEX_LOG`(JSON 줄)에 남긴다. 시나리오는 프롬프트의 낱말로 고른다:
  #tools #secret #tfshell #lost #fail #crash
"""

import json
import os
import sys
import time
import uuid


def emit(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def item(ev, it):
    emit({"type": f"item.{ev}", "item": it})


def cmd(iid, command, out, code=0):
    base = {"id": iid, "type": "command_execution", "command": f"/bin/zsh -lc {json.dumps(command)}"}
    item("started", {**base, "aggregated_output": "", "exit_code": None, "status": "in_progress"})
    item("completed", {**base, "aggregated_output": out, "exit_code": code, "status": "completed" if code == 0 else "failed"})


def main() -> int:
    argv = sys.argv[1:]
    rest = argv[argv.index("--") + 1:] if "--" in argv else []
    resume = rest[0] if argv[:2] == ["exec", "resume"] and len(rest) == 2 else None
    prompt = rest[-1] if rest else None
    with open(os.environ["MOONLET_FAKE_CODEX_LOG"], "a") as f:
        f.write(json.dumps({"argv": argv, "prompt": prompt, "resume": resume, "cwd": os.getcwd(),
                            "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "ANTHROPIC", "MOONLET_CC"))},
                            "stdin_closed": sys.stdin.read() == ""}, ensure_ascii=False) + "\n")
    if prompt is None:
        sys.stderr.write("error: 글 없음\n")
        return 2
    if resume and "#lost" in prompt:
        sys.stderr.write(f"Error: thread/resume: thread/resume failed: no rollout found for thread id {resume} (code -32600)\n")
        return 1
    if "#crash" in prompt:
        return 3
    tid = resume or str(uuid.uuid4())
    emit({"type": "thread.started", "thread_id": tid})
    emit({"type": "turn.started"})
    if os.environ.get("MOONLET_FAKE_CODEX_SESSIONS"):  # 진짜처럼 대화 기록에 turn_context(실제 모델·노력, 2026-11-11 실측 꼴, LEADER-708)
        conf = dict(a.split("=", 1) for a in argv if "=" in a and not a.startswith("-"))
        day = os.path.join(os.environ["MOONLET_FAKE_CODEX_SESSIONS"], "2026", "11", "11")
        os.makedirs(day, exist_ok=True)
        with open(os.path.join(day, f"rollout-2026-11-11T08-09-10-{tid}.jsonl"), "a") as f:
            model = json.loads(conf["model"]) if "model" in conf else "gpt-6.1-sol"
            effort = json.loads(conf["model_reasoning_effort"]) if "model_reasoning_effort" in conf else None
            f.write(json.dumps({"type": "turn_context", "payload": {"model": model, "summary": "none", "collaboration_mode": {
                "mode": "default", "settings": {"model": model, "reasoning_effort": effort, "developer_instructions": None}}}}) + "\n")
    if "#fail" in prompt:
        emit({"type": "turn.failed", "error": {"message": "usage limit reached"}})
        return 1
    if "#tools" in prompt:
        item("completed", {"id": "item_0", "type": "agent_message", "text": "파일을 만들고 확인할게요.\n"})
        item("completed", {"id": "item_r", "type": "reasoning", "text": "생각 중"})
        path = os.path.join(os.getcwd(), "notes.md")
        fc = {"id": "item_1", "type": "file_change", "changes": [{"path": path, "kind": "add"}]}
        item("started", {**fc, "status": "in_progress"})
        with open(path, "w") as f:
            f.write("메모\n")
        item("completed", {**fc, "status": "completed"})
        cmd("item_2", "ls -l notes.md", "-rw-r--r-- 1 stella staff 7 notes.md\n")
        cmd("item_3", "false", "", code=1)
    secret = os.path.expanduser("~/srv/moonlet/secrets")
    for tag, c in (("#secret", f"ls {secret}"), ("#tfshell", "cd ~/workspace/moonlet && .venv/bin/tf send /Leader x")):
        if tag in prompt:
            item("started", {"id": "item_9", "type": "command_execution", "command": f"/bin/zsh -lc {json.dumps(c)}",
                             "aggregated_output": "", "exit_code": None, "status": "in_progress"})
            time.sleep(5)  # 끊기지 않으면 아래 글이 나온다
            item("completed", {"id": "item_10", "type": "agent_message", "text": "새면 안 되는 글"})
            emit({"type": "turn.completed", "usage": {}})
            return 0
    item("completed", {"id": "item_8", "type": "agent_message", "text": f"Codex 답: {prompt.splitlines()[-1][:40]}"})
    emit({"type": "turn.completed", "usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 5}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
