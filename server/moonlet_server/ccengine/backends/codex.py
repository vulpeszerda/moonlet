"""codex backend: OpenAI `codex exec --json` 한 턴을 헤드리스로 돈다(DV-471, UP-198 A·UP-199 A). 턴 흐름은 grok backend를 이어 쓴다.

- 띄우기: `codex exec [resume] --json --skip-git-repo-check --ignore-user-config -c … [<thread id>] -- <글>`.
  사람의 `~/.codex/config.toml`(MCP 서버·모델)은 읽지 않는다. 로그인은 이 맥 사용자 `~/.codex`(ChatGPT 로그인)를 쓴다.
- 샌드박스: Codex 자체 샌드박스(workspace-write)는 끈다 — `.git`을 늘 읽기 전용으로 둬 worktree에서 커밋을 못 한다(2026-11-06 실측).
  바깥 `sandbox-exec`로 감싸면 Codex 안 도구가 `sandbox_apply: Operation not permitted`로 죽는다. 그래서 grok과 같은 뒤 그물(`gate.grok_cut`)만.
- 이어 하기: `thread.started`의 thread_id를 `claude_session_id` 칸에 적고 다음 턴부터 `exec resume <id>`.
  stderr에 `no rollout found`가 있을 때만 기록이 사라진 것으로 본다.
- 와이어(`thread.started`·`item.*`·`turn.*`)를 claude stream-json 꼴로 바꿔 `parser.parse_line`에 넣는다.
  글은 메시지 단위로만 온다(글자 조각이 없다). 할 일 목록 도구는 exec에 없다.
- 워커 안내는 `developer_instructions`로(grok `--rules`와 같은 글). 셸 env의 TOKEN 이름 거르기는 꺼서 스킬이 훅 API에 닿게 한다.
- claude 세션과 같은 MCP·스킬(DV-618): 엔진 MCP 서버 둘은 `-c mcp_servers.<이름>.…`로(훅 API 값은 `env_vars`로 이름만 넘긴다 —
  Codex는 MCP 자식에 env를 다 물려주지 않는다). 스킬은 작업 폴더 `.agents/skills/`에 symlink(Codex가 스스로 찾는 자리, 커밋에서 감춤).
"""

import contextlib
import json
import re
import shlex
from pathlib import Path

from .grok import MCP_TOOL_TIMEOUT, GrokBackend

LOST = "no rollout found"
CODEX_NOTE = """## Codex 세션에서 다른 점
- 이 세션은 Claude Code가 아니라 OpenAI Codex로 돈다. 위에 나온 `mcp__<서버>__<도구>` 도구(선택지·tf 창구)는
  MCP 서버 `moonlet`·`moonlet_tf`의 같은 이름 도구다.
- 그리핀 스킬은 Codex 스킬로 들어 있다(`.agents/skills/`, 엔진이 매 턴 둔다 — 고치거나 커밋하지 마라).
- 이 대화는 처음 뜬 작업 폴더(레포 폴더의 지금 브랜치, 또는 집주인이 고른 worktree)에 묶여 있다. 작업 폴더를 옮기지 마라.
- 엔진이 도구 호출을 지켜본다. 비밀 폴더 `~/srv/moonlet/secrets`를 건드리거나, tf 상태 폴더(`.taskforce`)에 쓰거나,
  셸로 `taskforce`·`tf`를 부르면 그 턴을 바로 끊는다. tf 일은 tf 창구 도구로 한다."""
# 노바 턴(#733): 셸(shell_tool·unified_exec)과 파일·밖을 보는 기능을 끄고, 샌드박스는 read-only(apply_patch 쓰기도 실행 전 거절),
# 사람 설정·규칙·AGENTS.md는 안 읽는다. 엔진 MCP 도구는 묻지 않고 허락(approval_policy never에서도 MCP는 따로 승인이 필요하다).
# 2026-11-19 실측(codex-cli, bin/dvops_novaprobe.py): 셸 없음 · 쓰기 거절 · 밖 파일 못 읽음 · MCP ping 됨 · TF_* 없음.
# 남는 것: CLI 시스템 스킬·플러그인 스킬 이름 목록은 보인다(읽을 도구가 없어 쓰지는 못한다 — docs/chat-core.md 노바 백엔드 표).
NOVA_OFF = ("shell_tool", "unified_exec", "view_image", "browser_use", "browser_use_external", "computer_use", "image_generation",
            "apps", "plugins", "multi_agent", "hooks", "in_app_browser", "goals", "memories", "skill_search", "tool_suggest")
NOVA_CODEX_NOTE = """## Codex에서 도는 노바
- 위 도구(`mcp__<서버>__<도구>`)는 MCP 서버 `<서버>`의 같은 이름 도구다.
- 셸·파일 쓰기·파일 읽기 도구는 없다. 그런 부탁은 할 수 없다고 말해라."""
_SHELL_WRAP = re.compile(r"^(/bin/)?(zsh|bash|sh) -l?c ")
FILE_KINDS = {"add": "Write", "update": "Edit"}  # 지움(delete)은 받을 파일이 없어 [받기]가 붙지 않는 이름으로


def mcp_args(servers: dict[str, dict], pass_env: tuple[str, ...]) -> list[str]:
    """엔진 MCP 서버 → `-c mcp_servers.<이름>.<키>=<TOML 값>` 줄들(JSON 값은 TOML 값으로도 읽힌다)."""
    out = []
    for name, spec in servers.items():
        for key, value in (("command", spec["command"]), ("args", spec["args"]), ("env", None),
                           ("env_vars", list(pass_env)), ("tool_timeout_sec", MCP_TOOL_TIMEOUT)):
            if key == "env":
                value = "{" + ", ".join(f"{k} = {json.dumps(v)}" for k, v in spec.get("env", {}).items()) + "}"
            else:
                value = json.dumps(value)
            out += ["-c", f"mcp_servers.{name}.{key}={value}"]
    return out


def load_models(path: Path) -> list[dict]:
    """Codex CLI가 받아 둔 모델 목록(`~/.codex/models_cache.json`)에서 목록에 보이는 것(visibility "list")만, 받은 순서대로(DV-608).
    한 줄: id · 이름 · 설명 · 고를 수 있는 노력 단계 · 기본 노력. 파일이 없거나 깨졌으면 빈 목록(모델 칩은 기본 모델만)."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for m in raw.get("models") or [] if isinstance(raw, dict) else []:
        if not isinstance(m, dict) or not m.get("slug") or m.get("visibility") != "list":
            continue
        efforts = [lv["effort"] for lv in m.get("supported_reasoning_levels") or [] if isinstance(lv, dict) and lv.get("effort")]
        out.append({"id": m["slug"], "name": m.get("display_name") or m["slug"], "note": m.get("description") or "",
                    "efforts": efforts, "default_effort": m.get("default_reasoning_level")})
    return out


def build_argv(codex_bin: str, prompt: str, rules: str, resume_id: str | None, mcp: list[str] | None = None,
               model: str | None = None, effort: str | None = None) -> list[str]:
    argv = [*shlex.split(codex_bin), "exec"]
    if resume_id:
        argv.append("resume")
    argv += ["--json", "--skip-git-repo-check", "--ignore-user-config",
             "-c", 'sandbox_mode="danger-full-access"', "-c", 'approval_policy="never"',
             "-c", "shell_environment_policy.ignore_default_excludes=true", *(mcp or [])]
    # 모델·노력은 `-c`로(exec와 exec resume 둘 다 받는다). 없으면 Codex CLI 기본값
    if model:
        argv += ["-c", f"model={json.dumps(model)}"]
    if effort:
        argv += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
    if rules:
        argv += ["-c", f"developer_instructions={json.dumps(rules, ensure_ascii=False)}"]  # JSON 글은 TOML 글로도 읽힌다
    argv.append("--")  # `-`로 시작하는 글도 옵션으로 오인되지 않게
    if resume_id:
        argv.append(resume_id)
    return [*argv, prompt]


def nova_argv(codex_bin: str, prompt: str, rules: str, resume_id: str | None, servers: dict[str, dict], pass_env: tuple[str, ...],
              model: str | None = None, effort: str | None = None) -> list[str]:
    """노바 턴 한 번(#733): 잠근 꼴. `exec`와 `exec resume`가 함께 받는 옵션만(샌드박스는 `-s`가 아니라 `-c sandbox_mode` — resume에 `-s`가 없다)."""
    argv = [*shlex.split(codex_bin), "exec"]
    if resume_id:
        argv.append("resume")
    argv += ["--json", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
             "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"', "-c", 'web_search="disabled"', "-c", "project_doc_max_bytes=0",
             *[x for f in NOVA_OFF for x in ("--disable", f)], "--enable", "skip_host_skill_discovery",
             *mcp_args(servers, pass_env)]
    for name in servers:
        argv += ["-c", f'mcp_servers.{name}.default_tools_approval_mode="approve"']
    if model:
        argv += ["-c", f"model={json.dumps(model)}"]
    if effort:
        argv += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
    if rules:
        argv += ["-c", f"developer_instructions={json.dumps(rules, ensure_ascii=False)}"]
    argv.append("--")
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
    options = ("model", "effort")  # 그리핀 모델 칩(DV-608) — 고를 수 있는 것은 Codex CLI 모델 목록(model_list)
    who = ("Codex가", "Codex를", "Codex는")
    repo_config = False  # 레포 ikran.grok* 는 grok 옵션(DV-5461)

    def model_list(self, engine) -> list[dict]:  # OpenRouter의 async catalog와 이름을 나눈다
        return load_models(engine.cfg.codex_models)

    def default_effort(self, engine) -> str | None:
        """지난 기본 턴에서 배운 단계, 없으면 배운 기본 모델의 목록 기본 노력(default_reasoning_level, LEADER-708)."""
        learned = engine.store.default_effort(self.name)
        model = engine.store.default_model(self.name)
        return learned or next((m["default_effort"] for m in self.model_list(engine) if m["id"] == model), None)

    def resolved(self, engine, cli_id: str | None, state: dict) -> dict:
        """끝난 턴이 실제로 쓴 {model, effort}: Codex 대화 기록(`~/.codex/sessions/<날짜>/rollout-…-<thread id>.jsonl`)의
        마지막 turn_context(model·collaboration_mode.settings.reasoning_effort). 노력을 안 줬으면 null이라 그 모델의
        목록 기본 노력(2026-11-11 실측 gpt-6.1-sol · null → low, LEADER-708)."""
        if not isinstance(cli_id, str) or not re.fullmatch(r"[\w-]+", cli_id):
            return {}
        f = next(Path(engine.cfg.codex_models).parent.glob(f"sessions/*/*/*/rollout-*-{cli_id}.jsonl"), None)
        ctx: dict = {}
        for ln in (f.read_text(errors="replace").splitlines() if f else []):
            with contextlib.suppress(ValueError):
                m = json.loads(ln)
                if isinstance(m, dict) and m.get("type") == "turn_context" and isinstance(m.get("payload"), dict):
                    ctx = m["payload"]
        model = ctx.get("model") if isinstance(ctx.get("model"), str) else None
        settings = (ctx.get("collaboration_mode") or {}).get("settings") or {}
        effort = settings.get("reasoning_effort") or next(
            (m["default_effort"] for m in self.model_list(engine) if model and m["id"] == model), None)
        return {k: v for k, v in (("model", model), ("effort", effort)) if isinstance(v, str) and v}

    def check(self, engine, fields: dict) -> dict:
        """모델은 목록 안의 id만, 노력은 그 모델(모델을 안 바꾸면 목록 전체)이 받는 단계만. 목록을 못 읽으면 고르지 못한다."""
        from ..runner import EngineError
        models = {m["id"]: m for m in self.model_list(engine)}
        model, effort = fields.get("model"), fields.get("effort")
        if model and model not in models:
            raise EngineError("bad_model", f"Codex 모델 목록에 없는 모델이에요: {model}", 400)
        if effort:
            allowed = models[model]["efforts"] if model else sorted({e for m in models.values() for e in m["efforts"]})
            if effort not in allowed:
                raise EngineError("bad_effort", f"노력은 {'·'.join(allowed) or '기본'} 중 하나예요", 400)
        return fields

    skills_dir = ".agents/skills"

    def rules(self, engine) -> str:
        from .. import profile
        return "\n\n".join(x for x in (profile.context(profile.PROFILES[profile.GRIFFIN], engine.cfg.worker), CODEX_NOTE) if x)

    def files(self, engine) -> dict[str, str]:
        return {}  # MCP는 argv로

    def argv(self, engine, prompt: str, resume_id: str | None, s: dict | None = None) -> list[str]:
        from ..runner import MCP_ENV, mcp_servers
        s = s or {}
        return build_argv(engine.cfg.codex_bin, prompt, self.rules(engine), resume_id, mcp_args(mcp_servers(), MCP_ENV),
                          s.get("model"), s.get("effort"))

    nova_note = NOVA_CODEX_NOTE

    def nova_prepare(self, engine, cwd: str, p) -> None:
        pass  # MCP는 argv로 — 실행 위치에 아무것도 쓰지 않는다

    def nova_argv(self, engine, prompt: str, resume_id: str | None, s: dict, p) -> list[str]:
        return nova_argv(engine.cfg.codex_bin, prompt, self.nova_rules(engine, p), resume_id, engine.engine_servers(p.servers()), p.env,
                         p.model, p.effort)

    def translate(self, msg: dict, state: dict) -> list[dict]:
        return translate(msg, state)

    def lost(self, stderr: str) -> bool:
        return LOST in stderr
