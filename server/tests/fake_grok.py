#!/usr/bin/env python3
"""그리핀 grok backend 시험용 가짜 `grok`(AR-34 PR-4). 엔진은 `cfg.grok_bin`으로 이것을 가리킨다.

실제 CLI처럼 프롬프트를 `--single=`로 받고 streaming-messages-json(claude stream-json과 같은 모양) 줄을 낸다.
부를 때마다 argv·env·cwd·stdin이 닫혔는지를 `MOONLET_FAKE_GROK_LOG`(JSON 줄)에 남긴다. 시나리오는 프롬프트의 낱말로 고른다:
  #tools #secret #tfshell #tfwrite #lost #flaky #crash #slow #rp #rppre
  `--tools ""`로 불리면 롤플레이 문체 다듬기 호출(rp_refine) — env MOONLET_FAKE_REFINE로 결과를 고른다.
  #mcp <서버__도구> <JSON 인자> — 진짜 grok처럼 cwd의 `.grok/config.toml`에서 그 MCP 서버를 띄워(`${이름}`은 제 env로 채움)
                                 `use_tool`로 부르고, 결과 글을 "mcp: …"로 답한다(DV-618).
"""

import json
import os
import re
import subprocess
import sys
import time
import tomllib
import uuid


def call_mcp(qualified: str, arguments: dict) -> str:
    server, tool = qualified.split("__", 1)
    conf = tomllib.loads(open(".grok/config.toml").read())["mcp_servers"][server]
    env = {**os.environ, **{k: re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), ""), v) for k, v in conf.get("env", {}).items()}}
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
    ]
    out = subprocess.run([conf["command"], *conf["args"]], input="".join(json.dumps(r) + "\n" for r in reqs),
                         capture_output=True, text=True, env=env, timeout=60)
    res = [json.loads(ln) for ln in out.stdout.splitlines() if ln.strip()][-1]["result"]
    return ("오류 " if res.get("isError") else "") + res["content"][0]["text"]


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


RP_ANSWER = ('*서하는 식탁 앞에 앉아 숟가락을 내려놓았다.*\n\n덧붙인 말이 조금 시큰했다. "밥은 먹었어? 국 데워 줄게."\n\n'
             '마지막 말이 또 미안 쪽에 붙어 버렸다. "괜찮아, 천천히 먹어."')


def refine(original: str, mode: str) -> int:
    """다듬기 호출 흉내 — env MOONLET_FAKE_REFINE: ok(추상명사 주어를 사람 주어로) · quote(대사도 바꿈) · slow · fail · chatty(설명을 덧붙임)."""
    if mode == "fail":
        sys.stderr.write("error: 다듬기 실패\n")
        return 1
    if mode == "slow":
        time.sleep(30)
    out = original.replace("덧붙인 말이 조금 시큰했다", "서하는 덧붙이면서 코끝이 조금 시큰했다").replace(
        "마지막 말이 또 미안 쪽에 붙어 버렸다", "서하는 마지막 말을 또 미안 쪽에 붙여 버렸다").replace("비를", "빗줄기를")
    if mode == "quote":
        out = out.replace("국 데워 줄게", "국 데워 줄까")
    if mode == "chatty":
        out = "다듬은 글입니다:\n\n" + out
    emit(text(out))
    emit({**result(out), "total_cost_usd": 0.04, "duration_ms": 20000})
    return 0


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
    if "--tools" in argv and argv[argv.index("--tools") + 1] == "":  # 롤플레이 문체 다듬기 호출(rp_refine, LEADER-1234)
        return refine(prompt.split("[원문]\n", 1)[1], os.environ.get("MOONLET_FAKE_REFINE", "ok"))
    if resume and "#lost" in prompt:
        sys.stderr.write("Error: Failed to restore session from remote: request failed: 404 Not Found\n")
        return 1
    if resume and "#flaky" in prompt:
        sys.stderr.write("Error: Failed to restore session from remote: 503 Service Unavailable\n")
        return 1
    if "#crash" in prompt:
        return 3
    gid = resume or str(uuid.uuid4())
    emit({"type": "system", "subtype": "init", "session_id": gid, "model": "grok-code"})
    if os.environ.get("MOONLET_FAKE_GROK_SESSIONS"):  # 진짜처럼 대화 기록 summary.json(실제 모델·노력, 2026-11-11 실측 꼴, LEADER-708)
        d = os.path.join(os.environ["MOONLET_FAKE_GROK_SESSIONS"], os.getcwd().replace("/", "%2F"), gid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "summary.json"), "w") as f:
            json.dump({"info": {"id": gid}, "current_model_id": "grok-code", "session_kind": "headless", "reasoning_effort": "high"}, f)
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
    if prompt.startswith("#mcp "):
        _, qualified, raw = prompt.split(" ", 2)
        emit(tool_use("m1", "use_tool", {"tool_name": qualified, "tool_input": json.loads(raw)}))
        out = call_mcp(qualified, json.loads(raw))
        emit(tool_result("m1", out))
        emit(text(f"mcp: {out}"))
        emit(result(out))
        return 0
    if "#slow" in prompt:
        for ch in "천천히 쓰는 중.":
            emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": ch}}})
            time.sleep(0.3)
    answer = f"grok 답: {prompt.splitlines()[-1][:40]}"
    if "#meta" in prompt:  # 롤플레이 답에 영어 점검 메모가 섞인 꼴(LEADER-1234, 세션 345 턴 20)
        draft = "*서하는 창가에 서서 비를 오래 바라보았다.* " * 12
        answer = (f"{draft}\n\nWait I used banned words. Let me check the list again.\n\nFull text:\n\n"
                  f"{draft}마지막 판.\n\nThat's about 900 chars. Good enough.")
    if "#rp" in prompt:  # 번역투가 든 롤플레이 답(LEADER-1234 다듬기) — 글 조각도 흘려보낸다
        answer = RP_ANSWER
        if "#rppre" in prompt:  # 도구 앞 안내 글 → 도구 → 답
            emit(text("장면 확인할게요."))
            emit(tool_use("r1", "run_terminal_command", {"command": "tools/rp turn"}))
            emit(tool_result("r1", "디렉터 지시"))
        for ch in answer[:12]:
            emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": ch}}})
    emit(text(answer))
    emit({**result(answer), **({"total_cost_usd": 0.025} if "#rp" in prompt else {})})
    if "#linger" in prompt:  # 답 뒤 백그라운드 명령이 남아 프로세스가 안 끝나는 경우(AR-35 4.7)
        time.sleep(60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
