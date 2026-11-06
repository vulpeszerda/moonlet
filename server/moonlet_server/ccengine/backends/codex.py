"""codex backend: OpenAI `codex exec --json` 한 턴을 헤드리스로 돈다(DV-471, UP-198 A·UP-199 A). 턴 흐름은 grok backend를 이어 쓴다.

- 띄우기: `codex exec [resume] --json --skip-git-repo-check --ignore-user-config -c … [<thread id>] -- <글>`.
  사람의 `~/.codex/config.toml`(MCP 서버·모델)은 읽지 않는다. 로그인은 이 맥 사용자 `~/.codex`(ChatGPT 로그인)를 쓴다.
- 샌드박스: Codex 자체 샌드박스(workspace-write)는 끈다 — `.git`을 늘 읽기 전용으로 둬 worktree에서 커밋을 못 한다(2026-11-06 실측).
  바깥 `sandbox-exec`로 감싸면 Codex 안 도구가 `sandbox_apply: Operation not permitted`로 죽는다. 그래서 grok과 같은 뒤 그물(`gate.grok_cut`)만.
- 이어 하기: `thread.started`의 thread_id를 `claude_session_id` 칸에 적고 다음 턴부터 `exec resume <id>`.
  stderr에 `no rollout found`가 있을 때만 기록이 사라진 것으로 본다.
- 와이어(`thread.started`·`item.*`·`turn.*`)를 claude stream-json 꼴로 바꿔 `parser.parse_line`에 넣는다.
  글은 메시지 단위로만 온다(글자 조각이 없다). 할 일 목록 도구는 exec에 없다.
- 워커 안내·스킬 목록은 `developer_instructions`로(grok `--rules`와 같은 글). 셸 env의 TOKEN 이름 거르기는 꺼서 스킬이 훅 API에 닿게 한다.
"""

import json
import re
import shlex

from .grok import GrokBackend

LOST = "no rollout found"
CODEX_NOTE = """## Codex 세션에서 다른 점
- 이 세션은 Claude Code가 아니라 OpenAI Codex로 돈다. 위에 나온 `mcp__…` 도구(선택지·tf)는 없다.
  집주인에게 고를 것을 낼 때는 번호 목록 글로 쓰고 답을 기다려라.
- tf에 일을 맡기거나 답하는 일은 이 세션에서 하지 않는다. 필요하면 집주인에게 Claude Code 세션에서 하라고 알려라.
- 이 세션은 처음부터 전용 worktree(브랜치 `moonlet/<세션 번호>`)에서 돈다. 작업 폴더를 옮기지 마라.
- 엔진이 도구 호출을 지켜본다. 비밀 폴더 `~/srv/moonlet/secrets`를 건드리거나, tf 상태 폴더(`.taskforce`)에 쓰거나,
  셸로 `taskforce`·`tf`를 부르면 그 턴을 바로 끊는다."""
_SHELL_WRAP = re.compile(r"^(/bin/)?(zsh|bash|sh) -l?c ")
FILE_KINDS = {"add": "Write", "update": "Edit"}  # 지움(delete)은 받을 파일이 없어 [받기]가 붙지 않는 이름으로


def build_argv(codex_bin: str, prompt: str, rules: str, resume_id: str | None) -> list[str]:
    argv = [*shlex.split(codex_bin), "exec"]
    if resume_id:
        argv.append("resume")
    argv += ["--json", "--skip-git-repo-check", "--ignore-user-config",
             "-c", 'sandbox_mode="danger-full-access"', "-c", 'approval_policy="never"',
             "-c", "shell_environment_policy.ignore_default_excludes=true"]
    if rules:
        argv += ["-c", f"developer_instructions={json.dumps(rules, ensure_ascii=False)}"]  # JSON 글은 TOML 글로도 읽힌다
    argv.append("--")  # `-`로 시작하는 글도 옵션으로 오인되지 않게
    if resume_id:
        argv.append(resume_id)
    return [*argv, prompt]


def unwrap(command: str) -> str:
    """`/bin/zsh -lc "<명령>"` → `<명령>`(그물 `tf_command`와 도구 줄 요약이 안쪽을 보게)."""
    if not _SHELL_WRAP.match(command or ""):
        return command
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    return words[2] if len(words) == 3 else command


def _use(tid, name, inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def _result(tid, ok, text):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "is_error": not ok, "content": text}]}}


def translate(msg: dict, state: dict) -> list[dict]:
    """codex exec JSON 한 줄 → claude stream-json 꼴 줄들. state: 이미 낸 도구 id(`seen`)·마지막 글(`last`)."""
    t = msg.get("type")
    seen = state.setdefault("seen", set())
    if t == "thread.started":
        return [{"type": "system", "subtype": "init", "session_id": msg.get("thread_id"), "model": None}]
    if t == "turn.completed":
        return [{"type": "result", "subtype": "success", "is_error": False, "result": state.get("last", "")}]
    if t == "turn.failed":
        err = (msg.get("error") or {}).get("message") or "Codex 턴이 실패했어요"
        return [{"type": "result", "subtype": "error", "is_error": True, "result": err}]
    if t not in ("item.started", "item.completed"):
        return []
    item = msg.get("item") or {}
    kind, iid, done = item.get("type"), str(item.get("id") or ""), t == "item.completed"
    if kind == "agent_message":
        if not done or not item.get("text"):
            return []
        state["last"] = item["text"]
        return [{"type": "assistant", "message": {"content": [{"type": "text", "text": item["text"]}]}}]
    if kind in ("reasoning", "todo_list", "error") or not iid:
        return []
    if kind == "file_change":
        uses = [(f"{iid}:{n}", FILE_KINDS.get(c.get("kind"), "Delete"), {"file_path": c.get("path")})
                for n, c in enumerate(item.get("changes") or []) if isinstance(c, dict)]
        ok, text = item.get("status") == "completed", ", ".join(f"{c.get('kind')} {c.get('path')}" for c in item.get("changes") or [])
    elif kind == "command_execution":
        uses = [(iid, "Bash", {"command": unwrap(str(item.get("command") or ""))})]
        ok, text = item.get("exit_code") == 0, str(item.get("aggregated_output") or "")
    else:  # mcp_tool_call·web_search 등 — 이름은 종류, 입력은 나머지 칸 그대로(그물은 입력 글 전체를 본다)
        name = f"mcp__{item.get('server')}__{item.get('tool')}" if kind == "mcp_tool_call" else str(kind)
        inp = item.get("arguments") if isinstance(item.get("arguments"), dict) else {
            k: v for k, v in item.items() if k not in ("id", "type", "status", "result", "error")}
        uses = [(iid, name, inp)]
        ok, text = item.get("status") != "failed" and not item.get("error"), json.dumps(item.get("result") or item.get("error") or "", ensure_ascii=False)
    out = [_use(u, n, i) for u, n, i in uses if u not in seen]  # 끝 줄만 오는 도구도 있다
    seen.update(u for u, _, _ in uses)
    if done:
        out += [_result(u, ok, text) for u, _, _ in uses]
    return out


class CodexBackend(GrokBackend):
    name, label, pick, agent = "codex", "Codex", "repo", True
    note = ("OpenAI Codex 코딩 에이전트 · 묻지 않고 바로 실행해요(자동 승인) · 항상 새 worktree에서 해요 · "
            "선택지 카드·tf 도구가 없어요 · 글은 메시지 단위로 와요 · "
            "비밀 폴더·tf를 건드리면 턴을 끊지만 이미 읽은 뒤일 수 있어요 · 레포 내용이 OpenAI로 가요")
    who = ("Codex가", "Codex를", "Codex는")

    def check(self, engine, fields: dict) -> dict:
        from ..runner import EngineError
        if fields.get("model"):  # 처음에는 Codex CLI 기본 모델만(grok과 같음)
            raise EngineError("bad_option", "Codex 세션은 model을 받지 않아요", 400)
        return fields

    def rules(self, engine) -> str:
        from .. import worker
        from .grok import SKIP_SKILLS
        w = engine.cfg.worker
        return "\n\n".join(x for x in (worker.base_context(w), CODEX_NOTE, worker.skill_catalog(worker.plugin_dirs(w), SKIP_SKILLS)) if x)

    def argv(self, engine, prompt: str, resume_id: str | None) -> list[str]:
        return build_argv(engine.cfg.codex_bin, prompt, self.rules(engine), resume_id)

    def translate(self, msg: dict, state: dict) -> list[dict]:
        return translate(msg, state)

    def lost(self, stderr: str) -> bool:
        return LOST in stderr
