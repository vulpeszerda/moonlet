"""opencode backend: OpenCode CLI(오픈소스 코딩 에이전트)를 OpenRouter 모델로 한 턴씩 헤드리스로 돈다(UP-197, DV-470).

grok backend와 같은 틀이라 그것을 물려받는다(한 턴 흐름·작업 폴더 정하기·이어 하기·뒤 그물). 다른 것만 여기 둔다.
- 띄우기: `opencode run --format json -m openrouter/<모델> [--session <ses_…>] <글>`. stdin은 닫는다.
  opencode는 cwd가 아니라 `PWD`를 작업 폴더로 본다 — env `PWD`를 worktree로 맞춘다(DV-470 실측: 안 맞추면 엔진 폴더에 쓴다).
- 설정은 env `OPENCODE_CONFIG_CONTENT` 하나로 준다. 키는 `{file:<openrouter_key_file>}`로 경로만 가리킨다(엔진은 키를 읽지 않는다).
  데이터·캐시는 `<data_dir>/opencode/` 아래(XDG_*) — 사람의 `~/.local/share/opencode`와 섞이지 않는다.
- 권한: 파일 고치기·셸은 묻지 않고 허용(UP-199 A — grok처럼 자동 승인). 레포 밖 폴더는 업로드·보낸 파일·스킬 폴더만 허용하고
  나머지와 비밀 폴더는 `deny`. `ask`로 두면 헤드리스가 거절하면서 턴까지 답 없이 끝낸다(`deny`는 도구 실패로만 돌아와
  모델이 이어서 답한다 — #915 실측 1.19.5). 승인 카드 도구(`moonlet_approve`)는 눌러도 OpenCode 권한이 안 바뀌어 감춘다. 그 위에 grok과 같은 "지켜보다 끊기"(`gate.grok_cut`)를 건다.
- 와이어(실측 1.19.5): 줄마다 JSON `{type, sessionID, part}` — `step_start` · `text`(조각이 아니라 한 덩이) · `tool_use`(끝난 뒤 한 번,
  입력·출력·상태가 함께) · `step_finish`(토큰·비용) · `error`. 글자 단위 스트리밍은 없다(메시지 단위).
- 이어 하기: 첫 줄의 sessionID를 `claude_session_id` 칸에 적고 다음 턴 `--session`. 없는 id면 종료 1 + stderr `Session not found`.
- claude 세션과 같은 MCP·스킬(DV-618): 엔진 MCP 서버 둘은 설정 글의 `mcp`로(훅 API 값은 `{env:이름}`). 스킬은 엔진 몫 설정 폴더
  `<data_dir>/opencode/config/opencode/skills/`에 symlink — 레포 밖이라 감출 것이 없다. MCP 도구 이름은 `서버_도구`로 와서 claude 이름으로 바꾼다.
"""

import asyncio
import contextlib
import json
import os
import re
import shlex
import time
from pathlib import Path

from ..gate import grok_cut
from ..parser import FILE_TOOLS, SUMMARY_RESULT, _short, tool_summary
from .grok import MCP_TOOL_TIMEOUT, GrokBackend

TOOL_ALIASES = {  # opencode 도구 이름 → claude 이름(도구 줄 요약·[받기]·뒤 그물이 claude 이름을 본다)
    "bash": "Bash", "read": "Read", "write": "Write", "edit": "Edit", "multiedit": "MultiEdit", "patch": "Edit",
    "apply_patch": "Edit", "glob": "Glob", "grep": "Grep", "list": "LS", "webfetch": "WebFetch", "websearch": "WebSearch",
    "task": "Task", "todowrite": "TodoWrite", "todoread": "TodoRead", "skill": "Skill", "question": "AskUserQuestion",
}
RESUME_LOST = "Session not found"
OPENCODE_NOTE = """## OpenCode 세션에서 다른 점
- 이 세션은 Claude Code가 아니라 OpenCode(OpenRouter 모델)로 돈다. 위에 나온 `mcp__<서버>__<도구>` 도구(선택지·tf 창구)는
  이 세션에서 `<서버>_<도구>` 이름이다(예: `moonlet_ask_choice`, `moonlet_tf_send`).
- 그리핀 스킬은 OpenCode 스킬로 들어 있다(`skill` 도구).
- 이 대화는 처음 뜬 작업 폴더(레포 폴더의 지금 브랜치, 또는 집주인이 고른 worktree)에 묶여 있다. 작업 폴더를 옮기지 마라.
- 레포 밖 폴더는 올린 파일·보낸 파일·스킬 폴더만 열린다. 막힌 파일을 셸·복사로 돌아 읽으려 하지 말고, 보내면 되는 일이면
  moonlet-files로 보내고 아니면 무엇이 막혔는지 글로 답한다. 비밀 폴더 `~/srv/moonlet/secrets`는 막혀 있고,
  건드리거나 tf 상태 폴더(`.taskforce`)에 쓰거나 셸로 `taskforce`·`tf`를 부르면 엔진이 그 턴을 바로 끊는다. tf 일은 tf 창구 도구로 한다."""
ENGINE_SERVERS = ("moonlet_cooking", "moonlet_people", "moonlet_files", "moonlet_nova", "moonlet_news", "moonlet_calc", "moonlet_stock", "moonlet_rp", "moonlet_tf", "moonlet")  # 긴 이름 먼저 — `moonlet_tf_send`가 `moonlet` + `tf_send`로 읽히지 않게
NOVA_OPENCODE_NOTE = """## OpenCode에서 도는 노바
- 위 도구(`mcp__<서버>__<도구>`)는 이 대화에서 `<서버>_<도구>` 이름이다(예: `moonlet_nova_find_sessions`, `moonlet_tf_send`).
- 그 밖의 도구(셸·파일·웹)는 꺼져 있다."""


def nova_config(key_file: Path, rules_file: Path, mcp: dict) -> dict:
    """노바 턴 설정(#733): 도구는 붙인 엔진 MCP 서버(mcp — 하네스가 도구를 실은 서버만) 것만 켜고 나머지(`*`)는 끈다.
    권한도 그 서버 것만 allow, 나머지 deny(묻지 않고 거절). 맥락은 rules_file 하나(instructions).
    2026-11-19 실측(opencode, bin/dvops_novaprobe.py — 같은 `<서버>_*` 꼴): 보이는 도구 = moonlet_nova_ping 하나 · 셸·쓰기·밖 읽기 못 함.
    사람 설정은 XDG_*를 엔진 몫으로 돌리고, 프로젝트 설정·Claude Code 파일 읽기를 env로 끈다(OpenCodeBackend.nova_env)."""
    return {
        "$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled", "instructions": [str(rules_file)],
        "provider": {"openrouter": {"options": {"apiKey": "{file:" + str(key_file) + "}"}}},
        "tools": {"*": False, **{f"{n}_*": True for n in mcp}},
        "permission": {"*": "deny", **{f"{n}_*": "allow" for n in mcp}},
        "mcp": mcp,
    }
_STDOUT_LIMIT = 10 * 1024 * 1024


def _snake(key: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()  # filePath → file_path, oldString → old_string


def tool_call(part: dict) -> tuple[str, dict, dict]:
    """`tool_use` 줄의 part → (claude 이름, 입력(키는 snake_case), 상태)."""
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    inp = state.get("input") if isinstance(state.get("input"), dict) else {}
    raw = str(part.get("tool") or "")
    server = next((sv for sv in ENGINE_SERVERS if raw.startswith(f"{sv}_")), None)
    if server:  # 엔진 MCP 도구 `서버_도구` → claude 이름, 입력 키는 도구 것 그대로
        return f"mcp__{server}__{raw[len(server) + 1:]}", inp, state
    return TOOL_ALIASES.get(raw, raw), {_snake(k): v for k, v in inp.items()}, state


def events(msg: dict) -> list[tuple[str, dict]]:
    """opencode JSON 한 줄 → 엔진 이벤트(parser.parse_line과 같은 kind). turn_start·turn_end는 _drive가 만든다."""
    t, part = msg.get("type"), msg.get("part") if isinstance(msg.get("part"), dict) else {}
    if t == "text":
        text = str(part.get("text") or "")
        return [("text", {"text": text.strip()})] if text.strip() else []
    if t != "tool_use":
        return []
    name, inp, state = tool_call(part)
    if name == "TodoWrite":
        return [("todos", {"items": [{"text": str(i.get("content") or ""), "status": str(i.get("status") or "pending")}
                                     for i in inp.get("todos") or [] if isinstance(i, dict)]})]
    data = {"id": part.get("callID"), "name": name, "summary": tool_summary(name, inp)}
    if name in FILE_TOOLS and isinstance(inp.get("file_path"), str) and inp["file_path"]:
        data["path"] = inp["file_path"]
    ok = state.get("status") == "completed"
    out = state.get("output") if ok else state.get("error")
    return [("tool", data), ("tool_result", {"id": part.get("callID"), "ok": ok, "summary": _short(str(out or ""), SUMMARY_RESULT)})]


def build_argv(bin_: str, prompt: str, model: str, resume_id: str | None) -> list[str]:
    argv = [*shlex.split(bin_), "run", "--format", "json", "-m", f"openrouter/{model}"]
    if resume_id:
        argv += ["--session", resume_id]
    return [*argv, "--", prompt]  # `-`로 시작하는 글도 옵션으로 오인되지 않게


def mcp_config(servers: dict[str, dict], pass_env: tuple[str, ...]) -> dict:
    """엔진 MCP 서버 → OpenCode `mcp` 칸. timeout은 도구 목록 받기·부르기 기한(ms) — 선택지 카드가 10분을 기다린다."""
    return {name: {"type": "local", "command": [spec["command"], *spec["args"]], "enabled": True, "timeout": MCP_TOOL_TIMEOUT * 1000,
                   "environment": {**spec.get("env", {}), **{k: "{env:" + k + "}" for k in pass_env}}}
            for name, spec in servers.items()}


def build_config(key_file: Path, rules_file: Path, open_dirs: list[str], protected: list[str], mcp: dict | None = None) -> dict:
    outside = {"*": "deny", **{f"{d}/**": "allow" for d in open_dirs}}
    for p in protected:
        outside[p] = outside[f"{p}/**"] = "deny"
    return {
        "$schema": "https://opencode.ai/config.json",
        "autoupdate": False,
        "share": "disabled",
        "instructions": [str(rules_file)],
        "provider": {"openrouter": {"options": {"apiKey": "{file:" + str(key_file) + "}"}}},
        "permission": {
            "edit": "allow", "bash": "allow", "webfetch": "allow", "moonlet_approve": "deny",
            "external_directory": outside,
            "read": {"*": "allow", **{k: "deny" for p in protected for k in (p, f"{p}/**")}},
        },
        **({"mcp": mcp} if mcp else {}),
    }


class OpenCodeBackend(GrokBackend):
    name, label, pick, agent = "opencode", "OpenCode", "repo", True
    options = ("model",)
    who = ("OpenCode가", "OpenCode를", "OpenCode는")
    usage = True  # 요약에 비용·토큰 합(summary_facts)

    def _catalog(self):
        from . import BACKENDS
        return BACKENDS["openrouter"]

    def model(self, engine, s: dict) -> str:
        from .openrouter import resolve_model
        return resolve_model(s["model"], engine.cfg.openrouter_default_model)

    def check(self, engine, fields: dict) -> dict:
        return self._catalog().check(engine, fields)  # OpenRouter 채팅과 같은 모델 id·카탈로그

    def summary(self, engine, s: dict, f: dict) -> dict:
        from .openrouter import short_name
        return {"cost_usd": f["cost_usd"], "tokens": f["tokens"], "model_name": short_name(self.model(engine, s))}

    default_model = default_effort = None  # 모델은 엔진이 늘 골라 넘긴다(OpenRouter 기본 모델) — 배울 '기본'이 없다
    model_list = None  # grok 모델 목록을 물려받지 않는다 — OpenRouter 카탈로그 고르기 화면을 쓴다

    def resolved(self, engine, cli_id: str | None, state: dict) -> dict:
        return {}

    def rules(self, engine) -> str:
        from .. import profile
        return "\n\n".join(x for x in (profile.context(profile.PROFILES[profile.GRIFFIN], engine.cfg.worker), OPENCODE_NOTE) if x)

    def home(self, engine) -> Path:
        return engine.cfg.data_dir / "opencode"

    def prepare(self, engine, s: dict) -> None:
        """스킬을 엔진 몫 OpenCode 설정 폴더(XDG_CONFIG_HOME/opencode/skills)에 둔다 — 레포 밖이라 감출 것이 없다(DV-618)."""
        from .. import worker
        worker.link_skills(worker.plugin_dirs(engine.cfg.worker), self.skills_root(engine))

    def skills_root(self, engine) -> Path:
        return self.home(engine) / "config" / "opencode" / "skills"

    def _rules_file(self, engine) -> Path:
        """워커 안내·스킬 목록을 매 턴 새로 쓴다(사용자 context.md를 고치면 다음 턴부터). 세션마다 같은 글이라 한 파일."""
        path = self.home(engine) / "rules.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(self.rules(engine), encoding="utf-8")
        tmp.replace(path)
        return path

    def env(self, engine, turn, s: dict) -> dict:
        from .. import worker
        from ..runner import MCP_ENV, build_env, mcp_servers
        cfg, sid, home = engine.cfg, turn.session_id, self.home(engine)
        open_dirs = [str(engine.uploads_dir(sid)), str(engine.outbox_dir(sid)), str(self.skills_root(engine)), *worker.plugin_dirs(cfg.worker)]
        config = build_config(cfg.openrouter_key_file, self._rules_file(engine), open_dirs, [str(p) for p in cfg.protected_dirs],
                              mcp_config(mcp_servers(), MCP_ENV))
        return build_env(dict(os.environ), {
            "PWD": engine.workdir(s),
            "OPENCODE_CONFIG_CONTENT": json.dumps(config, ensure_ascii=False),
            **{f"XDG_{k.upper()}_HOME": str(home / k) for k in ("data", "config", "cache", "state")},
            # 스킬(moonlet-files 등)이 엔진 훅 API에 닿는 값 — grok과 같다. 보호 경로·tf는 엔진이 막는다
            "MOONLET_CC_URL": f"http://127.0.0.1:{cfg.port}",
            "MOONLET_CC_HOOK_TOKEN": engine.hook_token,
            "MOONLET_CC_SESSION": str(sid),
            "MOONLET_CC_TURN": str(turn.id),
            "MOONLET_CC_TOOL": str(worker.TOOL),
        })

    # ── 노바 턴(#733) ──
    nova_note = NOVA_OPENCODE_NOTE
    # 프로젝트 설정(opencode.json·.opencode/)과 Claude Code 파일(~/.claude/CLAUDE.md·스킬)을 읽지 않는다
    nova_env = {"OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1"}

    def nova_home(self, engine) -> Path:
        return engine.cfg.data_dir / "opencode-nova"  # 그리핀 OpenCode 몫(스킬이 있는 곳)과 따로

    def nova_env_for(self, engine, sid: int, cwd: str, p, env: dict) -> dict:
        """노바 턴 env: 격리 env(_nova) + 설정 글·작업 폴더·엔진 몫 XDG. 맥락은 대화마다 파일 하나(tf 규칙이 대화마다 다를 수 있다)."""
        home = self.nova_home(engine)
        rules = home / "rules" / f"{sid}.md"
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text(self.nova_rules(engine, p), encoding="utf-8")
        config = nova_config(engine.cfg.openrouter_key_file, rules, mcp_config(engine.engine_servers(p.servers()), p.env))
        return {**env, "PWD": cwd, "OPENCODE_CONFIG_CONTENT": json.dumps(config, ensure_ascii=False),
                **{f"XDG_{k.upper()}_HOME": str(home / k) for k in ("data", "config", "cache", "state")}}

    async def _drive(self, engine, turn, s: dict, prompt: str, resume_id: str | None) -> str:
        """"done" | "abandoned" | "lost"(이어 갈 기록이 사라짐 — id가 있을 때만)."""
        from ..runner import _elapsed
        sid, cfg = turn.session_id, engine.cfg
        model = self.model(engine, s)
        with contextlib.suppress(Exception):
            await self._catalog().catalog(engine, wait=3)  # 컨텍스트 창 크기(남은 %)용 — 못 받아도 턴은 돈다
        if engine.scoped(s):  # 노바 턴(#733): 하네스 실행 위치·잠근 설정
            nova = self._nova(engine, turn, s)
            if nova is None:
                return "done"
            p, workdir, env = nova
            env = await asyncio.to_thread(self.nova_env_for, engine, sid, workdir, p, env)
        else:
            workdir = engine.workdir(s)
            await asyncio.to_thread(self.prepare, engine, s)
            env = self.env(engine, turn, s)
        argv = build_argv(cfg.opencode_bin, prompt, model, resume_id)
        if turn.abandoned:  # 띄우기 전에 멈춤(grok `_drive`와 같음)
            if not engine.closing:
                engine.store.end_turn(turn.id, "stopped", abandoned=True)
            return "abandoned"
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=workdir, env=env, start_new_session=True, limit=_STDOUT_LIMIT,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        except OSError as e:
            engine._end(turn, {"status": "error", "error": f"OpenCode를 띄우지 못했어요: {e}", "model": model})
            return "done"
        turn.proc = proc
        stderr = bytearray()

        async def read_err():
            async for chunk in proc.stderr:
                if len(stderr) < 8000:
                    stderr.extend(chunk)

        err_task = asyncio.create_task(read_err())
        cut, error, last = None, None, ""
        cost, context = 0.0, None
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}  # OpenRouter 채팅 턴과 같은 칸(화면 턴 끝 줄)
        protected = [str(p) for p in cfg.protected_dirs]
        repo_path = engine.tf.repo_path(s["id"])  # 셸 tf 그물이 겨눈 인스턴스를 가린다(LEADER-688)

        async def read_out():
            nonlocal cut, error, last, cost, context
            started = False
            async for raw in proc.stdout:
                if turn.abandoned or cut:
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if not started and msg.get("sessionID"):
                    started = True
                    engine.store.update_session(sid, started=1, claude_session_id=str(msg["sessionID"]))
                    engine.emit(sid, turn.id, "turn_start", {"model": model, "claude_session_id": msg["sessionID"]})
                if msg.get("type") == "step_finish":
                    part = msg.get("part") or {}
                    tk = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
                    cache = tk.get("cache") if isinstance(tk.get("cache"), dict) else {}
                    sent = int(tk.get("input") or 0) + int(cache.get("read") or 0) + int(cache.get("write") or 0)
                    cost += float(part.get("cost") or 0)
                    usage["prompt_tokens"] += sent
                    usage["completion_tokens"] += int(tk.get("output") or 0) + int(tk.get("reasoning") or 0)
                    usage["total_tokens"] += int(tk.get("total") or 0)
                    context = sent or context  # 마지막 호출에 올라간 양 = 지금 컨텍스트
                elif msg.get("type") == "error":
                    err = msg.get("error") if isinstance(msg.get("error"), dict) else {}
                    error = str((err.get("data") or {}).get("message") or err.get("name") or "OpenCode 오류")
                for kind, data in events(msg):
                    if kind == "text":
                        last, turn.text = data["text"], ""
                    elif kind == "tool":
                        turn.tool = data["name"]
                    elif kind == "tool_result":
                        turn.tool = None
                    elif kind == "todos":
                        turn.todos = data["items"]
                    engine.emit(sid, turn.id, kind, data)
                if msg.get("type") == "tool_use":  # 뒤 그물(UP-199 A): 도구는 이미 돈 뒤라 다음 걸음을 막는다
                    name, inp, _ = tool_call(msg.get("part") or {})
                    cut = grok_cut(name, inp, protected, str(cfg.tf_state_dir), self.who[0], workdir, repo_path)
                    if cut:
                        await engine._kill(turn)
                        return

        timed_out = False
        remaining = max(1.0, cfg.turn_timeout - (time.time() - turn.started))
        try:
            await asyncio.wait_for(read_out(), remaining)
        except TimeoutError:
            timed_out = True
            await engine._kill(turn)
        code = await proc.wait()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(err_task, 2)
        turn.proc = None
        err = re.sub(r"\x1b\[[0-9;]*m", "", stderr.decode("utf-8", "replace")).strip()

        if turn.abandoned:
            if not engine.closing:
                engine.store.end_turn(turn.id, "stopped", abandoned=True)
            return "abandoned"
        if resume_id and code and RESUME_LOST in err:
            return "lost"
        info = {"cost_usd": round(cost, 6), "usage": usage, "model": model, "duration_ms": int((time.time() - turn.started) * 1000),
                "context_tokens": context, "context_window": (self._catalog().info(model) or {}).get("context_length")}
        if cut:  # 까닭은 턴 끝 오류 줄 하나로 보인다
            engine._end(turn, {"status": "error", "error": cut, **info})
        elif timed_out:
            engine._end(turn, {"status": "error", "error": f"턴이 {_elapsed(cfg.turn_timeout)}를 넘어 멈췄어요", **info})
        elif error or code:
            engine._end(turn, {"status": "error", "error": error or err[-300:] or f"OpenCode가 코드 {code}로 끝났어요", **info})
        else:
            if not last:
                engine.emit(sid, turn.id, "notice", {"text": "OpenCode가 빈 답을 보냈어요"})
            engine._end(turn, {"status": "ok", "result": _short(last, 2000), **info})
        return "done"
