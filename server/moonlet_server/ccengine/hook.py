"""PreToolUse 훅(설계 7.1). `claude`가 도구를 쓰기 직전마다 띄운다: `python -m moonlet_server.ccengine.hook`.

- 보호 경로(`~/srv/moonlet/secrets`)를 경로로 쓰는 입력은(글 속 단어는 빼고, DV-633) 여기서 바로 거절한다(엔진이 꺼져 있어도).
- 레포 안 쓰기일 수 있는 도구만 엔진 `/v1/hook/pretooluse`에 물어 worktree/main 게이트를 탄다(훅 토큰).
- 나머지는 허용한다 — Ikran auto 모드와 같다(집주인 결정 3). 엔진에 못 닿으면 통과(fail-open).
표준 라이브러리만 쓴다(도구를 쓸 때마다 새로 뜨는 프로세스라 가볍게).
"""

import json
import os
import sys
import urllib.request

from .gate import TF_SHELL_REASON, WRITE_TOOLS, bash_writes, tf_shell_send, tf_targets, touches_protected

PROTECTED = [os.path.expanduser("~/srv/moonlet/secrets")]
TF_GUARD = os.path.expanduser("~/workspace/moonlet")  # 셸 tf 지시를 막는 인스턴스 폴더(엔진이 MOONLET_CC_TF_GUARD로 목록을 준다)


def _emit(decision: str, reason: str = "") -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason,
    }}, ensure_ascii=False))


def effort_level(payload: dict, env: dict) -> str | None:
    """이 턴에 실제로 쓰인 effort 단계(claude 훅 입력 `effort.level`, 없으면 `CLAUDE_EFFORT`). init 줄에는 단계가 없어 여기서 배운다(LEADER-705)."""
    e = payload.get("effort")
    level = e.get("level") if isinstance(e, dict) else None
    return str(level or env.get("CLAUDE_EFFORT") or "")[:20] or None


def decide(payload: dict, env: dict) -> tuple[str, str]:
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    protected = [p for p in (env.get("MOONLET_CC_PROTECTED") or "").split(os.pathsep) if p] or PROTECTED
    hit = touches_protected(tool_input, protected, tool_name)
    if hit:
        return "deny", f"Moonlet 세션에서는 {hit} 를 건드릴 수 없다(비밀 파일 보호)."
    command = str(tool_input.get("command", ""))
    guards = [p for p in (env.get("MOONLET_CC_TF_GUARD") or "").split(os.pathsep) if p] or [TF_GUARD]
    if tool_name == "Bash" and tf_shell_send(command) and tf_targets(command, str(payload.get("cwd") or os.getcwd()), guards):
        return "deny", TF_SHELL_REASON  # moonlet tf를 겨눌 때만 — 다른 인스턴스(tftf 등)는 그 레포의 정식 창구를 쓴다(LEADER-688)
    url = env.get("MOONLET_CC_URL")
    gated = tool_name in WRITE_TOOLS or (tool_name == "Bash" and bash_writes(str(tool_input.get("command", ""))))
    if not url or not gated:
        return "allow", "auto-approve"
    body = json.dumps({
        "session": int(env.get("MOONLET_CC_SESSION") or 0), "turn": int(env.get("MOONLET_CC_TURN") or 0),
        "tool_name": tool_name, "tool_input": tool_input, "effort": effort_level(payload, env),
    }).encode()
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/hook/pretooluse", data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {env.get('MOONLET_CC_HOOK_TOKEN', '')}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=650) as r:
            resp = json.load(r)
        return str(resp.get("decision") or "allow"), str(resp.get("reason") or "")
    except Exception as e:  # 엔진이 꺼졌거나 답이 없으면 쓰기를 막지 않는다(acceptEdits 기본 동작)
        return "allow", f"engine unreachable: {type(e).__name__}"


def stop(payload: dict, env: dict) -> None:
    """Stop 훅(`… hook stop`, 턴 끝마다 — 도구를 안 쓴 턴도): 이 턴의 실제 effort 단계를 엔진에 알린다(LEADER-708).
    아무것도 찍지 않는다(찍으면 claude가 멈춤을 막는 지시로 읽을 수 있다). 엔진에 못 닿으면 그냥 끝(표시만 빠진다)."""
    url, effort = env.get("MOONLET_CC_URL"), effort_level(payload, env)
    if not url or not effort:
        return
    body = json.dumps({"session": int(env.get("MOONLET_CC_SESSION") or 0), "turn": int(env.get("MOONLET_CC_TURN") or 0),
                       "effort": effort}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/hook/stop", data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {env.get('MOONLET_CC_HOOK_TOKEN', '')}"})
    try:
        urllib.request.urlopen(req, timeout=5).close()
    except Exception:  # noqa: BLE001 — 표시용이라 실패해도 턴을 건드리지 않는다
        pass


def main() -> None:
    raw = sys.stdin.read() or "{}"
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if sys.argv[1:] == ["stop"]:
        stop(payload if isinstance(payload, dict) else {}, dict(os.environ))
        return
    if payload is None:
        _emit("deny", "unparseable hook input")
        return
    _emit(*decide(payload if isinstance(payload, dict) else {}, dict(os.environ)))


if __name__ == "__main__":
    main()
