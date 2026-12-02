"""kimi backend: Moonshot Kimi Code CLI `kimi -p` 한 턴을 헤드리스로 돈다(DV-654, 집주인 지시 LEADER-644). 턴 흐름은 grok backend를 이어 쓴다.

- 띄우기: `kimi --prompt=<글> --output-format stream-json [-m <모델 별칭>] [-S <세션 id>]`. `--prompt=`로 붙여 `-`로 시작하는 글도
  옵션으로 오인되지 않는다. print 모드는 늘 "Never Ask"(자동 승인)라 `--auto`를 주지 않는다(주면 CLI가 거절한다, 2.5.2 실측 코드).
  로그인·모델 별칭은 이 맥 사용자 `~/.kimi-code`(`kimi login`)를 쓴다.
- 와이어(2.5.2 `PromptJsonWriter`): 줄마다 OpenAI 채팅 꼴 메시지 — `{role: "assistant", content, tool_calls: [{id, function: {name, arguments(JSON 글)}}]}`
  · `{role: "tool", tool_call_id, content}` · `{role: "meta", type: …}`. 글은 메시지 단위(글자 조각 없음)이고, 도구 부르기 줄은 그 결과 바로 앞에 온다.
  토큰·비용 줄은 없다. 세션 id는 턴이 끝난 뒤 `{role: "meta", type: "session.resume_hint", session_id}`로만 온다 —
  그래서 턴 시작(turn_start)과 대화 id 적기를 그 줄에서 한다. 첫 턴을 중간에 멈추면 id를 못 받아 다음 메시지는 새 kimi 대화로 시작한다.
- 이어 하기: `-S <id>`. 없는 id면 stderr `Session "<id>" not found.`(→ id를 비우고 한 번 새로). 대화는 처음 뜬 폴더에 묶인다(다른 폴더면 CLI가 거절).
- 샌드박스는 없다. grok과 같은 뒤 그물(`gate.grok_cut`)만.
- claude 세션과 같은 MCP·스킬(DV-618): 엔진 MCP 서버 둘은 작업 폴더 `.kimi-code/mcp.json`(`mcpServers` — claude `.mcp.json`과 같은 꼴)에,
  스킬은 `.kimi-code/skills/`에 symlink(둘 다 kimi가 스스로 찾는 자리, 커밋에서 감춤). 프로젝트 MCP는 폴더 신뢰가 있어야 읽혀서
  env `KIMI_CODE_TRUST_WORKSPACE=1`로 띄운다(grok `--trust`와 같은 수준). MCP 자식은 kimi env를 물려받아 훅 API 값이 그대로 닿는다.
- 워커 안내를 넣을 칸이 없다(`--agent-file`은 기본 프롬프트를 통째로 바꾼다) — 새 대화 첫 턴의 글 앞에 붙인다. 그래서 context.md를 고치면 새 대화부터 바뀐다.
- 컨텍스트·토큰(DV-661, 집주인 지시 LEADER-654): 와이어에는 없고 kimi가 대화마다 쓰는 기록 `~/.kimi-code/sessions/*/<세션 id>/agents/main/wire.jsonl`에 있다.
  kimi 프로세스가 끝난 뒤(끝날 때 마저 쓴다) 그 파일의 마지막 `turn.prompt` 뒤 줄에서 `token_counting.turn_recorded`(지금 컨텍스트)·`usage.record`(호출마다 사용량)를
  한 번 읽고, 창 크기는 쓴 모델의 `max_context_size`(config.toml). 파일이 없거나 꼴이 다르면 표시만 빠진다. 구독 요금이라 비용(돈) 칸은 없다.
  이 파일 꼴은 공식이 아니다(LEADER-655). 와이어에 공식 사용량 줄 `{role: "meta", type: "turn.usage", usage: {inputTokens, outputTokens,
  cacheReadTokens, cacheCreationTokens}}`(MoonshotAI/kimi-code#3080 제안 꼴, 2.5.2에는 없음)이 오면 토큰은 그 값을 먼저 쓴다. 컨텍스트는 그 줄에 없어 파일에서.
"""

import json
import re
import shlex
import tomllib
from pathlib import Path

from .grok import MCP_TOOL_TIMEOUT, GrokBackend, write_owned

LOST = "not found."
KIMI_NOTE = """## Kimi Code 세션에서 다른 점
- 이 세션은 Claude Code가 아니라 Moonshot Kimi Code로 돈다. 위에 나온 `mcp__<서버>__<도구>` 도구(선택지·tf 창구)는 같은 이름이다.
- 그리핀 스킬은 Kimi Code 스킬로 들어 있다(`.kimi-code/skills/`, 엔진이 매 턴 둔다 — 고치거나 커밋하지 마라).
- 이 대화는 처음 뜬 작업 폴더(레포 폴더의 지금 브랜치, 또는 집주인이 고른 worktree)에 묶여 있다. 작업 폴더를 옮기지 마라.
- 엔진이 도구 호출을 지켜본다. 비밀 폴더 `~/srv/moonlet/secrets`를 건드리거나, tf 상태 폴더(`.taskforce`)에 쓰거나,
  셸로 `taskforce`·`tf`를 부르면 그 턴을 바로 끊는다. tf 일은 tf 창구 도구로 한다."""
JSON_HEAD = '{\n  "//": "Moonlet 세션 엔진이 매 턴 다시 쓴다(DV-654). 고치지 말고 커밋하지 마라.",\n'
TOOL_ALIASES = {"Agent": "Task", "FetchURL": "WebFetch", "TodoList": "TodoWrite"}  # 나머지(Bash·Read·Edit…)는 claude와 같은 이름
PATH_TOOLS = ("Read", "Write", "Edit")  # 경로가 `path` 칸으로 온다 → claude `file_path`


def mcp_json(servers: dict[str, dict]) -> str:
    """엔진 MCP 서버 → `.kimi-code/mcp.json` 글. 엔진 머리말(JSON_HEAD)로 시작해야 엔진 것으로 보고 다시 쓴다."""
    body = {name: {"command": spec["command"], "args": spec["args"], "env": spec.get("env", {}),
                   "toolTimeoutMs": MCP_TOOL_TIMEOUT * 1000}  # 선택지 카드가 집주인 답을 10분까지 기다린다
            for name, spec in servers.items()}
    return JSON_HEAD + '  "mcpServers": ' + json.dumps(body, ensure_ascii=False, indent=2).replace("\n", "\n  ") + "\n}\n"


def load_models(path: Path) -> list[dict]:
    """`~/.kimi-code/config.toml`의 `[models.<별칭>]`(로그인하면 CLI가 채운다) → 모델 칩 줄. 기본 모델(default_model)이 맨 앞.
    별칭이 `-m`에 들어간다. 고를 노력(efforts)은 kimi -p에 칸이 없어 비우고, 그 모델이 늘 쓰는 노력(default_effort — 설정에
    support_efforts가 없는 모델은 None = 노력 없음)만 싣는다(LEADER-708). 파일이 없거나 깨졌으면 빈 목록(칩은 기본 모델만)."""
    raw = _config(path)
    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    default = raw.get("default_model")
    out = [{"id": alias, "name": m.get("display_name") or m.get("model") or alias, "note": "기본 모델" if alias == default else "",
            "efforts": [], "default_effort": m.get("default_effort") if m.get("support_efforts") else None,
            "no_effort": not m.get("support_efforts")}
           for alias, m in models.items() if isinstance(m, dict)]
    return sorted(out, key=lambda m: m["id"] != default)


def _config(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def wire_resolved(config: Path, session_id: str | None) -> dict:
    """끝난 턴이 실제로 쓴 {model(별칭), effort}: 대화 기록 wire.jsonl의 마지막 llm.request(modelAlias·thinkingEffort,
    2026-11-11 실측 kimi-code/kimi-for-coding · max). 못 읽으면 {}."""
    if not isinstance(session_id, str) or not re.fullmatch(r"[\w.-]+", session_id):
        return {}
    try:
        wire = next((config.parent / "sessions").glob(f"*/{session_id}/agents/main/wire.jsonl"), None)
        lines = wire.read_text(errors="replace").splitlines() if wire else []
    except OSError:
        return {}
    out: dict = {}
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("type") == "llm.request":
            out = {"model": rec.get("modelAlias"), "effort": rec.get("thinkingEffort")}
    return {k: v for k, v in out.items() if isinstance(v, str) and v}


def wire_usage(config: Path, session_id: str | None) -> dict:
    """끝난 턴의 컨텍스트·토큰 → turn_end에 덧붙일 칸(`context_tokens`·`context_window`·`usage` — OpenCode 턴과 같은 꼴). 못 읽으면 {}."""
    if not isinstance(session_id, str) or not re.fullmatch(r"[\w.-]+", session_id):
        return {}
    try:
        wire = next((config.parent / "sessions").glob(f"*/{session_id}/agents/main/wire.jsonl"), None)
        lines = wire.read_text(errors="replace").splitlines() if wire else []
    except OSError:
        return {}
    turn: list[dict] = []
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict):
            if rec.get("type") == "turn.prompt":
                turn = []
            else:
                turn.append(rec)
    context, model = None, None
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for rec in turn:
        t = rec.get("type")
        if t in ("token_counting.measured", "token_counting.turn_recorded") and isinstance(rec.get("tokens"), int):
            context = rec["tokens"]
        elif t == "usage.record" and isinstance(rec.get("usage"), dict):
            u = rec["usage"]
            sent = sum(int(u.get(k) or 0) for k in ("inputOther", "inputCacheRead", "inputCacheCreation"))
            usage["prompt_tokens"] += sent
            usage["completion_tokens"] += int(u.get("output") or 0)
            usage["total_tokens"] += sent + int(u.get("output") or 0)
            model = rec.get("model") or model
    if context is None:
        return {}
    try:
        models = tomllib.loads(config.read_text()).get("models")
    except (OSError, ValueError):
        models = None
    m = models.get(model) if isinstance(models, dict) and isinstance(models.get(model), dict) else {}
    size = m.get("max_context_size")
    return {"context_tokens": context, "context_window": size if isinstance(size, int) and size > 0 else None, "usage": usage}


def build_argv(kimi_bin: str, prompt: str, resume_id: str | None, model: str | None = None) -> list[str]:
    argv = [*shlex.split(kimi_bin), f"--prompt={prompt}", "--output-format", "stream-json"]
    if model:
        argv += ["-m", model]
    if resume_id:
        argv += ["-S", resume_id]
    return argv


def _tool(name: str, args) -> tuple[str, dict]:
    try:
        inp = json.loads(args) if isinstance(args, str) else args
    except ValueError:
        inp = {"arguments": args}
    inp = inp if isinstance(inp, dict) else {}
    if name in PATH_TOOLS and "path" in inp:
        inp = {("file_path" if k == "path" else k): v for k, v in inp.items()}
    if name == "TodoList":
        inp = {"todos": [{"content": t.get("title"), "status": t.get("status")} for t in inp.get("todos") or [] if isinstance(t, dict)]}
    return TOOL_ALIASES.get(name, name), inp


def translate(msg: dict, state: dict) -> list[dict]:
    """kimi stream-json 한 줄 → claude stream-json 꼴 줄들. state: 마지막 글(`last`)."""
    role, t = msg.get("role"), msg.get("type")
    if role == "assistant":
        content = []
        if isinstance(msg.get("content"), str) and msg["content"].strip():
            state["last"] = msg["content"].strip()
            content.append({"type": "text", "text": state["last"]})
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") if isinstance(c, dict) and isinstance(c.get("function"), dict) else {}
            name, inp = _tool(str(fn.get("name") or ""), fn.get("arguments"))
            content.append({"type": "tool_use", "id": c.get("id"), "name": name, "input": inp})
        return [{"type": "assistant", "message": {"content": content}}] if content else []
    if role == "tool":
        text = str(msg.get("content") or "")
        ok = not text.lstrip().lower().startswith(("error", "<system>error"))
        return [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": msg.get("tool_call_id"),
                                                          "is_error": not ok, "content": text}]}}]
    if role == "meta" and t == "turn.usage" and isinstance(msg.get("usage"), dict):  # 공식 사용량(LEADER-655) — 파일 값보다 먼저
        u = msg["usage"]
        sent = sum(int(u.get(k) or 0) for k in ("inputTokens", "cacheReadTokens", "cacheCreationTokens"))
        out = int(u.get("outputTokens") or 0)
        state["usage"] = {"prompt_tokens": sent, "completion_tokens": out, "total_tokens": sent + out}
        return []
    if role == "meta" and t == "session.resume_hint":  # 턴이 잘 끝난 뒤에만 온다
        state["session"] = msg.get("session_id")
        return [{"type": "system", "subtype": "init", "session_id": msg.get("session_id"), "model": None},
                {"type": "result", "subtype": "success", "is_error": False, "result": state.get("last", "")}]
    if t == "error":  # 세션이 다른 곳에서 쓰이는 중 등
        return [{"type": "result", "subtype": "error", "is_error": True, "result": str(msg.get("message") or "Kimi Code 오류")}]
    return []


class KimiBackend(GrokBackend):
    name, label, pick, agent = "kimi", "Kimi Code", "repo", True
    options = ("model",)  # 모델 칩 — 고를 수 있는 것은 kimi 설정의 모델 별칭(model_list)
    who = ("Kimi Code가", "Kimi Code를", "Kimi Code는")
    repo_config = False  # 레포 ikran.grok* 는 grok 옵션(DV-5461)
    skills_dir = ".kimi-code/skills"
    config_head = JSON_HEAD
    extra_env = {"KIMI_CODE_TRUST_WORKSPACE": "1"}  # 작업 폴더의 엔진 MCP 설정을 읽게

    def model_list(self, engine) -> list[dict]:
        return load_models(engine.cfg.kimi_config)

    def default_model(self, engine) -> str | None:
        """기본(-m 없음)이 쓰는 별칭: kimi 설정의 default_model(CLI가 정한 값, 턴 전에도 안다 — LEADER-708). 없으면 지난 기본 턴에서 배운 것."""
        default = _config(engine.cfg.kimi_config).get("default_model")
        return default if isinstance(default, str) and default else engine.store.default_model(self.name)

    def default_effort(self, engine) -> str | None:
        """기본 모델이 늘 쓰는 노력: 설정의 그 모델 default_effort(노력이 없는 모델이면 None, LEADER-708)."""
        model = self.default_model(engine)
        return next((m["default_effort"] for m in self.model_list(engine) if m["id"] == model), None)

    def resolved(self, engine, cli_id: str | None, state: dict) -> dict:
        return wire_resolved(engine.cfg.kimi_config, state.get("session") or cli_id)

    def check(self, engine, fields: dict) -> dict:
        """모델은 설정의 별칭만(못 읽으면 고르지 못한다). 노력은 받지 않는다."""
        from ..runner import EngineError
        if fields.get("effort"):
            raise EngineError("bad_option", "Kimi Code 세션은 effort를 받지 않아요", 400)
        model = fields.get("model")
        if model and model not in {m["id"] for m in self.model_list(engine)}:
            raise EngineError("bad_model", f"Kimi Code 모델 목록에 없는 모델이에요: {model}", 400)
        return fields

    def rules(self, engine) -> str:
        from .. import profile
        return "\n\n".join(x for x in (profile.context(profile.PROFILES[profile.GRIFFIN], engine.cfg.worker), KIMI_NOTE) if x)

    def files(self, engine) -> dict[str, str]:
        from ..runner import mcp_servers
        return {".kimi-code/mcp.json": mcp_json(mcp_servers())}

    def argv(self, engine, prompt: str, resume_id: str | None, s: dict | None = None) -> list[str]:
        if not resume_id:  # 안내를 넣을 칸이 없어 새 대화 첫 글 앞에
            prompt = f"{self.rules(engine)}\n\n---\n\n{prompt}"
        return build_argv(engine.cfg.kimi_bin, prompt, resume_id, (s or {}).get("model"))

    # ── 노바 턴(#733) ──
    # agent 파일(`--agent-file`)의 tools가 보이는·쓸 수 있는 도구 허락 목록이다(내장 셸·파일 도구, 다른 MCP 서버 도구, 스킬이 빠진다).
    # 본문이 시스템 프롬프트를 통째로 바꾼다. 대화를 만들 때 묶이고, 이어 하기(-S)는 묶인 것을 그대로 쓴다(그때 --agent-file을 주면 CLI가 거절).
    # 2026-11-19 실측(kimi-code 2.6.3, bin/dvops_novaprobe.py): 보이는 도구 = mcp__moonlet_nova__ping 하나 · 스킬 없음 · 셸·쓰기·밖 읽기 못 함.
    nova_note = ""  # 도구 이름이 claude와 같다(mcp__서버__도구)
    nova_env = {"KIMI_CODE_TRUST_WORKSPACE": "1"}  # 실행 위치의 엔진 MCP 설정을 읽게

    def nova_prepare(self, engine, cwd: str, p) -> None:
        write_owned(Path(cwd) / ".kimi-code" / "mcp.json", mcp_json(engine.engine_servers(p.servers())), JSON_HEAD)

    def nova_agent_file(self, engine, sid: int, p) -> Path:
        """그 대화의 agent 파일(엔진 데이터 폴더) — 새 대화 첫 턴마다 다시 쓴다."""
        path = engine.cfg.data_dir / "kimi-nova" / f"{sid}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = self.nova_rules(engine, p) or "너는 노바다."
        path.write_text(f"---\nname: moonlet-nova\ndescription: Moonlet 노바\ntools: {', '.join(p.mcp_tools())}\n---\n{body}\n",
                        encoding="utf-8")
        return path

    def nova_argv(self, engine, prompt: str, resume_id: str | None, s: dict, p) -> list[str]:
        argv = build_argv(engine.cfg.kimi_bin, prompt, resume_id, p.model)
        return argv if resume_id else [*argv, "--agent-file", str(self.nova_agent_file(engine, s["id"], p))]

    def translate(self, msg: dict, state: dict) -> list[dict]:
        return translate(msg, state)

    def end_info(self, engine, state: dict) -> dict:
        info = wire_usage(engine.cfg.kimi_config, state.get("session"))
        return {**info, "usage": state["usage"]} if state.get("usage") else info

    def lost(self, stderr: str) -> bool:
        return "Session \"" in stderr and LOST in stderr and "different directory" not in stderr
