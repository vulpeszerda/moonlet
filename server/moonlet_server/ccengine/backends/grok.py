"""grok backend: `grok` CLI(xAI Grok Build) 한 턴을 헤드리스로 돈다(이크란 `core/grok_runner.py`·`grok_context.py`, AR-34 4.3).

- 띄우기: `grok --single=<글> --output-format streaming-messages-json --always-approve [--rules R] [--resume <UUID>]`.
  프롬프트는 argv로만(stdin 입력이 없다 — 닫는다). `=`를 붙여 `-`로 시작하는 글도 옵션으로 오인되지 않는다.
- 이어 하기: 첫 턴은 UUID 없이. `system/init`의 session_id를 `claude_session_id` 칸에 적고 다음 턴부터 `--resume <UUID>`.
  stderr에 `Failed to restore session`과 (`404`|`Not Found`)가 함께 있을 때만 기록이 사라진 것으로 보고 id를 비워 한 번 새로 돈다.
- 와이어는 claude `stream-json`과 같은 모양이라 `parser.parse_line`을 그대로 쓴다. 넘기기 전 도구 이름·입력 키를 claude 이름으로 바꾼다.
- 작업 폴더는 claude처럼 레포 폴더의 지금 브랜치다(LEADER-623). worktree는 집주인이 브랜치 칩에서 고를 때만 —
  grok 대화는 처음 태어난 폴더에 묶이므로 대화가 생기기 전(새 대화)에만 고를 수 있다. 첫 쓰기 게이트를 걸 훅이 없어
  strict 레포는 새 대화의 첫 턴 전에 worktree로 옮기고(못 만들면 멈춘다), worktree에서 태어난 세션은 폴더가 지워져도 그 브랜치로 다시 붙인다.
- 샌드박스는 쓰지 않는다(UP-193 B). 대신 도구 줄을 보고 비밀 폴더·tf 상태 폴더 쓰기·셸 tf 지시면 그 턴을 끊는다(`gate.grok_cut`).
  끊기는 도구가 이미 돈 뒤일 수 있다 — 집주인이 알고 고른 한계다.
- claude 세션과 같은 MCP·스킬을 준다(DV-618, 집주인 지시 LEADER-614 — "모든 agent는 접근 가능해야 한다"):
  매 턴 작업 폴더의 `.grok/config.toml`에 엔진 MCP 서버 둘(`[mcp_servers]` — 훅 API 값은 `${…}`로 env 이름만)을 쓰고,
  `.grok/skills/`에 그리핀 스킬을 symlink로 둔다. 둘 다 레포 `info/exclude`로 커밋에서 감춘다. 프로젝트 설정은 폴더 신뢰가 있어야
  읽혀서 `--trust`로 띄운다(claude가 레포 `.mcp.json`을 읽는 것과 같은 수준).
  `GROK_CONFIG`로는 못 넣는다(MCP가 허용 키에 없다). MCP 도구는 `use_tool`로 불리고, 넘기기 전 claude 이름(`mcp__서버__도구`)으로 바꾼다.
- 워커 안내는 `--rules`로.
- 레포 단위 설정(DV-5461, 집주인 지시 LEADER-1210 — 롤플레이 레포를 `--reasoning-effort low`로): 레포의 `git config`
  `ikran.grokModel`(→ `--model`)·`ikran.grokEffort`(→ `--reasoning-effort`)·`ikran.grokMemory=false`(→ `--no-memory`).
  `ikran.policy`(LEADER-605)처럼 레포에만 붙어 운영 DB를 바꾸지 않는다. 없으면 지금 그대로(CLI 기본).
  이 값으로 돈 턴의 model·effort 이벤트에는 `repo` 칸을 달아, "기본"이 풀린 실제 값을 배울 때 빼게 한다(store.default_model·default_effort).
- 모델·노력 칩(DV-5464, LEADER-1210): 세션 model·effort를 `--model`·`--reasoning-effort`로. 칩 값이 레포 값보다 앞선다 —
  세션에 그 칸이 있으면 레포의 같은 칸은 빼고(같은 플래그를 두 번 넘기지 않는다), `repo` 칸도 실제로 레포 값을 쓴 칸에만 단다.
- 롤플레이 메뉴 세션(LEADER-1234): 답의 영어 작업 메모를 걷어 내고(`rp_clean`), grok이면 마지막 답을 빠른 모델로 문체만 다듬어
  내보낸다(`rp_refine`, UP-373 가). 다듬는 동안 글 조각은 흘려보내지 않는다 — 다듬은 글만 화면·대화 기록에 남는다.
"""

import asyncio
import contextlib
import json
import logging
import os
import re
import shlex
import time
from pathlib import Path

from .. import menus, rp_refine
from ..gate import grok_cut
from ..parser import _short, parse_line
from ..rp_clean import strip_meta

log = logging.getLogger(__name__)

TOOL_ALIASES = {  # grok 도구 이름 → claude 이름(이크란 _TOOL_ALIASES 그대로)
    "run_terminal_command": "Bash",
    "read_file": "Read",
    "search_replace": "Edit",
    "grep": "Grep",
    "list_dir": "Glob",
    "web_search": "WebSearch",
    "web_fetch": "WebFetch",
    "spawn_subagent": "Task",
}
INPUT_ALIASES = {"read_file": {"target_file": "file_path"}}
RESUME_LOST = "Failed to restore session"
RESUME_LOST_HINTS = ("404", "Not Found")
GROK_NOTE = """## grok 세션에서 다른 점
- 이 세션은 Claude Code가 아니라 grok으로 돈다. 위에 나온 `mcp__<서버>__<도구>` 도구(선택지·tf 창구)는 `use_tool`로 부른다 —
  tool_name은 `<서버>__<도구>`다(예: `moonlet__ask_choice`, `moonlet_tf__send`). 못 찾으면 `search_tool`로 찾아라.
- 그리핀 스킬은 grok 스킬로 들어 있다(`.grok/skills/`, 엔진이 매 턴 둔다 — 고치거나 커밋하지 마라).
- 이 대화는 처음 뜬 작업 폴더(레포 폴더의 지금 브랜치, 또는 집주인이 고른 worktree)에 묶여 있다. 작업 폴더를 옮기지 마라.
- 엔진이 도구 호출을 지켜본다. 비밀 폴더 `~/srv/moonlet/secrets`를 건드리거나, tf 상태 폴더(`.taskforce`)에 쓰거나,
  셸로 `taskforce`·`tf`를 부르면 그 턴을 바로 끊는다. tf 일은 tf 창구 도구로 한다."""
CONFIG_HEAD = "# Moonlet 세션 엔진이 매 턴 다시 쓴다(DV-618). 고치지 말고 커밋하지 마라.\n"
# 노바 턴(#733): 내장 도구는 MCP 부르기 둘만 싣고, 묻는 권한은 모두 거절(dontAsk) + 허락 목록(--allow)은 하네스의 MCP 도구만 —
# 다른 MCP 서버(사람 ~/.grok 설정 것 포함) 도구는 실행 전에 거절된다(2026-11-19 실측 grok 1.0.89: 거절되면 그 턴은 취소로 끝난다).
NOVA_BUILTIN = "use_tool,search_tool"
NOVA_GROK_NOTE = """## grok에서 도는 노바
- 위 도구(`mcp__<서버>__<도구>`)는 `use_tool`로 부른다 — tool_name은 `<서버>__<도구>`다(예: `moonlet_nova__find_sessions`). 못 찾으면 `search_tool`로.
- 그 밖의 도구(셸·파일·다른 MCP 서버)는 막혀 있다. 부르면 이 답이 끊긴다."""
MCP_TOOL_TIMEOUT = 700  # 선택지 카드는 집주인 답을 10분(ask_timeout)까지 기다린다
_STDOUT_LIMIT = 10 * 1024 * 1024
EXIT_GRACE = 5.0  # result 뒤 이만큼 안에 끝나면 보통 턴 — 답 끝 상태·푸시를 내지 않는다


def normalize(msg: dict) -> list[tuple[str, dict]]:
    """assistant 줄의 tool_use 이름·입력 키를 claude 것으로 바꾼다(제자리). 바꾼 (이름, 입력) 목록 — 하위 작업 안 것도."""
    if msg.get("type") != "assistant":
        return []
    uses = []
    for c in (msg.get("message") or {}).get("content") or []:
        if not isinstance(c, dict) or c.get("type") != "tool_use":
            continue
        raw = str(c.get("name") or "")
        inp = c.get("input") if isinstance(c.get("input"), dict) else {}
        if raw == "use_tool" and "__" in str(inp.get("tool_name") or ""):  # MCP 도구 `서버__도구` → claude 이름
            raw = f"mcp__{inp['tool_name']}"
            inp = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
        keys = INPUT_ALIASES.get(raw)
        if keys:
            inp = {keys.get(k, k): v for k, v in inp.items()}
        c["name"], c["input"] = TOOL_ALIASES.get(raw, raw), inp
        uses.append((c["name"], inp))
    return uses


def build_argv(grok_bin: str, prompt: str, rules: str, resume_id: str | None, model: str | None = None,
               effort: str | None = None) -> list[str]:
    argv = [*shlex.split(grok_bin), f"--single={prompt}", "--output-format", "streaming-messages-json", "--always-approve", "--trust"]
    if model:
        argv += ["--model", model]
    if effort:
        argv += ["--reasoning-effort", effort]
    if rules:
        argv += ["--rules", rules]
    if resume_id:
        argv += ["--resume", resume_id]
    return argv


# 모델 칩 목록(DV-5464, 집주인 지시 LEADER-1210). `grok models`(grok CLI 1.0.92)는 글로만 내고 노력을 알려 주지 않아 상수로 둔다.
# 2026-12-02 실측(`dvops.py grok-effort`): 네 모델 모두 low·medium·high를 받아 summary.json에 그대로 남는다. `none`은 grok이 받지 않는다.
EFFORTS = ["low", "medium", "high"]
MODELS = [  # default_effort: 노력을 안 줬을 때 쓰는 단계 — 잰 것만(grok-4.7 · high, 2026-11-11 실측 LEADER-708)
    {"id": "grok-4.7", "name": "grok-4.7", "note": "grok CLI 기본 모델", "default_effort": "high"},
    {"id": "grok-4.7-build-fast", "name": "grok-4.7-build-fast", "note": None, "default_effort": None},
    {"id": "grok-4.6", "name": "grok-4.6", "note": None, "default_effort": None},
    {"id": "grok-4.5", "name": "grok-4.5", "note": None, "default_effort": None},
]

REPO_KEYS = (("ikran.grokModel", "model", "--model"), ("ikran.grokEffort", "effort", "--reasoning-effort"))
REPO_VALUE = re.compile(r"\w[\w.:/-]{0,79}")  # `-`로 시작하는 값(다른 옵션)·공백은 받지 않는다


async def repo_opts(path: str) -> dict:
    """레포 git config의 grok 설정 → {"model", "effort", "memory": False} 중 있는 것(DV-5461). 틀린 값은 빼고 남긴다."""
    from ..workspace import _git_out
    if not path or not Path(path).is_dir():
        return {}
    out: dict = {}
    for key, name, _ in REPO_KEYS:
        v = await _git_out(path, "config", "--get", key)
        if v and REPO_VALUE.fullmatch(v):
            out[name] = v
        elif v:
            log.warning("레포 %s의 %s 값이 틀려 뺌: %r", path, key, v[:80])
    if await _git_out(path, "config", "--get", "--type=bool", "ikran.grokMemory") == "false":
        out["memory"] = False
    return out


def repo_argv(opts: dict) -> list[str]:
    argv = [a for _, name, flag in REPO_KEYS if opts.get(name) for a in (flag, opts[name])]
    return argv + (["--no-memory"] if opts.get("memory") is False else [])


def resume_lost(stderr: str) -> bool:
    return RESUME_LOST in stderr and any(h in stderr for h in RESUME_LOST_HINTS)


def mcp_toml(servers: dict[str, dict], pass_env: tuple[str, ...]) -> str:
    """엔진 MCP 서버 → grok `[mcp_servers.<이름>]` TOML. pass_env는 값 대신 `${이름}`으로(grok이 띄울 때 제 env에서 채운다).
    글은 JSON 문자열로 쓴다(TOML 기본 문자열과 같은 꼴)."""
    out = [CONFIG_HEAD]
    for name, spec in servers.items():
        env = {**spec.get("env", {}), **{k: "${" + k + "}" for k in pass_env}}
        out += [f"[mcp_servers.{name}]", f"command = {json.dumps(spec['command'])}", f"args = {json.dumps(spec['args'])}",
                f"tool_timeout_sec = {MCP_TOOL_TIMEOUT}",
                "env = { " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in env.items()) + " }", ""]
    return "\n".join(out)


def write_owned(path: Path, text: str, head: str = CONFIG_HEAD) -> bool:
    """엔진 머리말(head)로 시작하는 파일만 엔진 것으로 보고 새 글로 맞춘다. 없으면 만든다.
    같은 이름의 레포·사람 파일은 건드리지 않고 False(그 파일은 감추지도 않는다)."""
    try:
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old is not None and not old.startswith(head):
            log.warning("엔진 것이 아닌 %s가 있어 그대로 둠", path)
            return False
        if old != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return True
    except OSError as e:
        log.warning("엔진 설정을 못 씀(%s): %s", path, e)
        return False


class GrokBackend:
    name, label, pick, agent = "grok", "grok", "repo", True
    options = ("model", "effort")  # 그리핀 모델 칩(DV-5464) — 고를 수 있는 것은 MODELS
    joiner = "\n\n"
    who = ("grok이", "grok을", "grok은")  # 알림 글의 주어(이·을·은) — Codex backend가 이 클래스를 이어 쓴다

    def message(self, text: str, paths: list[Path]) -> str:
        from .claude import ClaudeBackend
        return ClaudeBackend().message(text, paths)  # 올린 파일은 절대 경로로 알린다(grok도 파일을 읽는다)

    def model_list(self, engine) -> list[dict]:  # 이어 쓰는 backend는 자기 목록으로 바꾸거나 None으로 끈다(OpenCode)
        return [{**m, "efforts": list(EFFORTS)} for m in MODELS]

    def check(self, engine, fields: dict) -> dict:
        """모델은 MODELS 안의 id만, 노력은 low·medium·high만(Codex check와 같은 꼴)."""
        from ..runner import EngineError
        model, effort = fields.get("model"), fields.get("effort")
        if model and model not in {m["id"] for m in MODELS}:
            raise EngineError("bad_model", f"grok 모델 목록에 없는 모델이에요: {model}", 400)
        if effort and effort not in EFFORTS:
            raise EngineError("bad_effort", f"노력은 {'·'.join(EFFORTS)} 중 하나예요", 400)
        return fields

    def summary(self, engine, s: dict, f: dict) -> dict:
        from . import learned
        return learned(s, f)

    def default_model(self, engine) -> str | None:
        """기본(모델 안 줌)이 풀린 실제 모델 — 지난 기본 턴에서 CLI가 알려 준 것(grok은 init 줄, LEADER-708)."""
        return engine.store.default_model(self.name)

    def default_effort(self, engine) -> str | None:
        """기본(노력 안 줌)이 풀린 실제 단계 — 지난 기본 턴의 CLI 기록에서 읽은 것(`resolved`, LEADER-708)."""
        return engine.store.default_effort(self.name)

    def resolved(self, engine, cli_id: str | None, state: dict) -> dict:
        """끝난 턴이 실제로 쓴 {model, effort}(CLI 기록에서, 모르면 칸이 빠진다 — LEADER-708).
        grok: 대화 기록 `~/.grok/sessions/<폴더>/<id>/summary.json`의 current_model_id·reasoning_effort(2026-11-11 실측 grok-4.7·high)."""
        if not isinstance(cli_id, str) or not re.fullmatch(r"[\w.-]+", cli_id):
            return {}
        f = next(Path(engine.cfg.grok_sessions).glob(f"*/{cli_id}/summary.json"), None)
        try:
            d = json.loads(f.read_text()) if f else {}
        except (OSError, ValueError):
            return {}
        out = {"model": d.get("current_model_id"), "effort": d.get("reasoning_effort")}
        return {k: v for k, v in out.items() if isinstance(v, str) and v}

    def regen(self, engine, sid: int, p: dict) -> str:
        """[다시 받기](LEADER-642): 이 CLI들(grok·Codex·Kimi Code·OpenCode)의 헤드리스 이어 하기는 대화 id 하나로만 잇고
        "그 답 시점에서 잇기·갈라 내기"가 없다. 그래서 대화 id를 비워 새 대화로 돌리고, 다시 보낼 질문 앞까지의 대화 글을 맥락으로 붙인다.
        도구 실행 내역은 맥락에 없다(글만). 작업 폴더는 그대로다 — 새 대화도 같은 폴더에서 뜬다."""
        engine.store.update_session(sid, claude_session_id=None, started=0)
        return engine._history(sid, before=p["first"], who=self.label)

    async def interrupt(self, engine, turn) -> None:
        engine._kill_soon(turn)  # 끝나길 기다리지 않고 돌아온다(#1137)

    async def teardown(self, engine, sid: int) -> None:
        pass  # worktree는 claude처럼 남긴다

    def rules(self, engine) -> str:
        from .. import profile
        return "\n\n".join(x for x in (profile.context(profile.PROFILES[profile.GRIFFIN], engine.cfg.worker), GROK_NOTE) if x)

    # ── CLI마다 다른 곳(Codex·OpenCode backend가 바꿔 쓴다) ──
    skills_dir = ".grok/skills"  # 작업 폴더 안, 이 CLI가 스스로 찾는 스킬 자리
    config_head = CONFIG_HEAD  # files()의 글이 시작하는 엔진 머리말(JSON 설정이면 그 꼴의 머리말 — Kimi Code)
    extra_env: dict[str, str] = {}  # 이 CLI에만 주는 env
    repo_config = True  # 레포 git config의 ikran.grok* 를 argv에 붙이나(DV-5461) — grok 옵션이라 Codex·Kimi Code는 끈다

    def files(self, engine) -> dict[str, str]:
        """작업 폴더에 둘 엔진 설정 파일(상대 경로 → 글)."""
        from ..runner import MCP_ENV, mcp_servers
        return {".grok/config.toml": mcp_toml(mcp_servers(), MCP_ENV)}

    def prepare(self, engine, s: dict) -> None:
        """턴 전에 작업 폴더에 MCP 설정·스킬을 두고 커밋에서 감춘다(DV-618)."""
        from .. import worker
        cwd = Path(engine.workdir(s))
        hide = [rel for rel, text in self.files(engine).items() if write_owned(cwd / rel, text, self.config_head)]
        hide += [f"{self.skills_dir}/{n}" for n in worker.link_skills(worker.plugin_dirs(engine.cfg.worker), cwd / self.skills_dir)]
        worker.hide_from_git(str(cwd), hide)

    def argv(self, engine, prompt: str, resume_id: str | None, s: dict | None = None) -> list[str]:
        s = s or {}
        return build_argv(engine.cfg.grok_bin, prompt, self.rules(engine), resume_id, s.get("model"), s.get("effort"))

    # ── 노바 턴(griffin 밖 소속 중 이 백엔드를 고른 대화, #733) — Codex·Kimi Code·OpenCode가 바꿔 쓴다 ──
    nova_env: dict[str, str] = {}  # 노바 턴에만 더하는 env
    nova_note = NOVA_GROK_NOTE

    def nova_rules(self, engine, p) -> str:
        """노바 맥락: 공통 층 + 하네스 프롬프트(+ tf 규칙) + 이 CLI에서 도구 부르는 법. 사용자 context.md·그리핀 스킬 안내는 없다."""
        from .. import profile
        return "\n\n".join(x for x in (profile.context(p, engine.cfg.worker), self.nova_note) if x)

    def nova_prepare(self, engine, cwd: str, p) -> None:
        """턴 전에 실행 위치(서버 nova.workdir — 노바 대화가 함께 쓰는 빈 임시 폴더)에 이 CLI가 읽는 엔진 MCP 설정을 둔다.
        글은 서버 이름·명령뿐이고 세션 값은 env 이름(`${…}`)이라 대화마다 같다."""
        servers = engine.engine_servers(p.servers())
        write_owned(Path(cwd) / ".grok" / "config.toml", mcp_toml(servers, p.env))

    def nova_argv(self, engine, prompt: str, resume_id: str | None, s: dict, p) -> list[str]:
        argv = [*shlex.split(engine.cfg.grok_bin), f"--single={prompt}", "--output-format", "streaming-messages-json", "--trust",
                "--permission-mode", "dontAsk", "--tools", NOVA_BUILTIN, "--disable-web-search", "--no-subagents", "--no-plan"]
        for t in p.mcp_tools():
            argv += ["--allow", t]
        argv += ["--rules", self.nova_rules(engine, p)]
        if p.model:
            argv += ["--model", p.model]
        return argv + (["--resume", resume_id] if resume_id else [])

    def _nova(self, engine, turn, s: dict) -> tuple | None:
        """노바 턴의 (프로필, 실행 위치, env) — 하네스가 없으면(엔진이 다시 켜진 뒤 첫 메시지 전) 턴을 끝내고 None."""
        from .. import profile
        from ..runner import NO_HARNESS
        h = engine.harnesses.get(turn.session_id)
        if h is None:
            engine._end(turn, {"status": "error", "error": NO_HARNESS})
            return None
        p = profile.of(s["scope"]).with_harness(h, s)
        # 격리 프로필 env(물려받은 MOONLET_CC_*·TF_* 뺌, 창구 env는 tf 도구를 실은 턴만) + 이 CLI에만 주는 것
        return p, h["cwd"], {**engine._turn_env(p, turn.session_id, turn.id, {}), **self.nova_env}

    def translate(self, msg: dict, state: dict) -> list[dict]:
        """CLI 출력 한 줄 → claude stream-json 꼴 줄들. grok은 이미 그 꼴이다."""
        return [msg]

    def end_info(self, engine, state: dict) -> dict:
        """턴 끝(turn_end)에 덧붙일 칸(컨텍스트·토큰 — 와이어 밖에서 읽는 CLI만, Kimi Code). 기본은 없음."""
        return {}

    def lost(self, stderr: str) -> bool:
        return resume_lost(stderr)

    # ── 한 턴 ──
    async def _place(self, engine, s: dict) -> str:
        """턴 전에 worktree를 붙여야 하나(LEADER-623). 기본은 claude처럼 레포 폴더의 지금 브랜치 — 붙이지 않는다("").
        - "again": worktree에서 태어난 세션의 폴더가 없어짐(보관 때 지움 등) — 남긴 브랜치로 다시 붙인다(대화가 그 폴더에 묶여 있다).
        - "strict": strict 레포의 새 대화 — 이 CLI에는 첫 쓰기 게이트가 없어, 대화가 태어나기 전에 worktree로."""
        from ..workspace import _git_out
        if s["workspace"] == "folder":
            return ""
        if s["workspace"] == "worktree" and s["worktree_path"] and Path(s["worktree_path"]).is_dir():
            return ""
        if s["branch"]:  # branch 칸은 worktree를 만들 때만 적힌다
            return "again"
        if s["claude_session_id"]:  # 레포 폴더에서 태어난 대화는 그 폴더에서 계속
            return ""
        path = (engine.store.repo(s["repo_id"]) or {}).get("path", "")
        if not path or not Path(path).is_dir():
            return ""
        return "strict" if await _git_out(path, "config", "ikran.policy") == "strict" else ""

    async def run_turn(self, engine, sid: int, prompt: str, files: list[Path]) -> None:
        from ..runner import FOLDER_NOTE, RECOVER_NOTE, REOPEN_NOTE, REOPENED, Turn
        s = engine._session(sid)
        turn = Turn(engine.store.add_turn(sid), sid)
        engine.turns[sid] = turn
        engine._state(sid, "running", turn.id)
        try:
            place = "" if engine.scoped(s) else await self._place(engine, s)  # 노바 턴은 레포·worktree가 없다(#733)
            if place:
                await engine._make_worktree(sid, turn.id, always=self.label if place == "strict" else "")
                s = engine._session(sid)
                if place == "strict" and s["workspace"] != "worktree":  # strict 레포는 레포 폴더에 바로 쓰지 않는다
                    engine._end(turn, {"status": "error", "error": "항상 worktree(strict) 레포인데 worktree를 만들지 못해 멈췄어요"})
                    return
            recover = s["recover_pending"]
            if recover == REOPENED:
                prompt = f"{REOPEN_NOTE.format(cwd=engine.workdir(s))}\n\n{prompt}"
            elif recover:
                prompt = f"{RECOVER_NOTE}\n\n{prompt}"
            if s["workspace"] == "folder" and not s["claude_session_id"]:  # 새 대화 첫 턴: worktree 안내(rules)를 덮는다
                prompt = f"{FOLDER_NOTE}\n\n{prompt}"
            outcome = await self._drive(engine, turn, s, prompt, s["claude_session_id"])
            if outcome == "lost":
                engine.store.update_session(sid, claude_session_id=None, started=0)
                engine.emit(sid, turn.id, "notice", {"text": f"이전 {self.label} 대화를 찾지 못해 새로 시작해요"})
                outcome = await self._drive(engine, turn, engine._session(sid), prompt, None)
            if outcome != "abandoned":
                engine.store.update_session(sid, recover_pending=0)
        finally:
            engine.turns.pop(sid, None)
            if not engine.closing:
                engine._live(sid, force=True)

    async def _after_result(self, engine, turn, proc, result: dict) -> None:
        """result 뒤에도 프로세스가 안 끝나면(grok은 작업 줄을 내지 않아 무엇이 남았는지 모른다) "짧은 작업만 남음"으로 보고
        답 끝으로 둔다 — 엔진 기한 감시가 답 뒤 bg_limit에 프로세스를 끝낸다(답은 저장돼 있다, AR-35 4.7)."""
        from ..runner import Job
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(proc.wait()), EXIT_GRACE)
            return
        if turn.proc is not proc or turn.abandoned:
            return
        turn.jobs.setdefault(self.name, Job(self.name, "other", f"{self.label} 프로세스", long=False))
        engine._answered(turn, result)

    async def _drive(self, engine, turn, s: dict, prompt: str, resume_id: str | None) -> str:
        """"done" | "abandoned" | "lost"(이어 갈 기록이 사라짐 — id가 있을 때만)."""
        from ..runner import _elapsed, build_env
        from .. import worker
        sid, cfg = turn.session_id, engine.cfg
        opts: dict = {}  # 레포 설정 값(DV-5461) — 노바 턴에는 레포가 없다
        if engine.scoped(s):  # 노바 턴(#733): 하네스 실행 위치·격리 env·잠근 argv
            nova = self._nova(engine, turn, s)
            if nova is None:
                return "done"
            p, workdir, env = nova
            await asyncio.to_thread(self.nova_prepare, engine, workdir, p)
            argv = self.nova_argv(engine, prompt, resume_id, s, p)
        else:
            workdir = engine.workdir(s)
            env = build_env(dict(os.environ), {  # 스킬(moonlet-files 등)이 엔진 훅 API에 닿는 값 — 보호 경로·tf는 엔진이 막는다
                "MOONLET_CC_URL": f"http://127.0.0.1:{cfg.port}",
                "MOONLET_CC_HOOK_TOKEN": engine.hook_token,
                "MOONLET_CC_SESSION": str(sid),
                "MOONLET_CC_TURN": str(turn.id),
                "MOONLET_CC_TOOL": str(worker.TOOL),
                **self.extra_env,
            })
            await asyncio.to_thread(self.prepare, engine, s)  # git 한 번(감추기) — 이벤트 루프를 막지 않게
            argv = self.argv(engine, prompt, resume_id, s)
            if self.repo_config:
                opts = await repo_opts((engine.store.repo(s["repo_id"]) or {}).get("path", ""))
                opts = {k: v for k, v in opts.items() if not (k in ("model", "effort") and s.get(k))}  # 칩 값이 레포 값보다 앞선다(DV-5464)
                argv += repo_argv(opts)
        if turn.abandoned:  # 띄우기 전에 멈춤(중지·멈추고 보내기) — 띄우면 멈출 프로세스 없이 답이 끝까지 돈다
            if not engine.closing:
                engine.store.end_turn(turn.id, "stopped", abandoned=True)
            return "abandoned"
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=workdir, env=env, start_new_session=True, limit=_STDOUT_LIMIT,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        except OSError as e:
            engine._end(turn, {"status": "error", "error": f"{self.who[1]} 띄우지 못했어요: {e}"})
            return "done"
        turn.proc = proc
        stderr = bytearray()

        async def read_err():
            async for chunk in proc.stderr:
                if len(stderr) < 8000:
                    stderr.extend(chunk)

        err_task = asyncio.create_task(read_err())
        got_text, result, cut = False, None, None
        protected = [str(p) for p in cfg.protected_dirs]
        repo_path = engine.tf.repo_path(s["id"])  # 셸 tf 그물이 겨눈 인스턴스를 가린다(LEADER-688)
        state: dict = {}  # translate가 한 턴 동안 들고 있는 것
        # 롤플레이 답에 섞인 영어 작업 메모를 걷어 낸다(LEADER-1234, rp_clean) — 롤플레이 메뉴 세션만. 그리핀 대화는 영어가 정상이다
        rp = not engine.scoped(s) and engine.menu_of(sid) == menus.ROLEPLAY
        # 롤플레이 grok 답은 다듬은 뒤 보여 준다(LEADER-1234, UP-373 가 — rp_refine): 글 조각을 흘려보내지 않고 답 글(text)을 쥐고 있다가
        # 턴 끝(result)에 다듬어 내보낸다. 도구가 뒤따르는 글(도구 앞 안내)은 마지막 답이 아니라 그대로 바로 내보낸다.
        # grok만 — 롤플레이에서 다른 backend(Codex·Kimi Code·OpenCode)를 골라도 다듬지 않는다(집주인은 grok 문체를 지적했다).
        refine_on = rp and self.name == "grok"

        def flush():  # 쥐고 있던 글을 그대로 내보낸다
            held = state.pop("rp_hold", None)
            if held is not None:
                engine.emit(sid, turn.id, "text", held)

        async def read_out():
            nonlocal got_text, result, cut
            async for raw in proc.stdout:
                if turn.abandoned or cut:
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                msgs = self.translate(msg, state)
                uses = [u for m in msgs for u in normalize(m)]
                for kind, data in [kd for m in msgs for kd in parse_line(json.dumps(m, ensure_ascii=False))]:
                    if kind == "delta":
                        if not refine_on:  # 다듬기 전 글이 화면에 흘러나왔다가 바뀌지 않게
                            turn.text += data["text"]
                            engine._live(sid)
                    elif kind == "subagent":
                        turn.subagents += 1
                        engine._live(sid)
                    elif kind == "turn_end":
                        if refine_on and state.get("rp_hold") is not None:
                            held = state.pop("rp_hold")
                            new, info = await rp_refine.refine(cfg.grok_bin, held["text"], env, lambda: turn.abandoned)
                            log.info("rp_refine: 세션 %s 턴 %s %s", sid, turn.id, info)
                            engine.emit(sid, turn.id, "text", {**held, "text": new, "refine": info})
                            state["rp_kept"] = new
                            if info.get("cost_usd") is not None:  # 다듬기 비용·시간도 이 턴 몫으로 센다
                                data = {**data, "cost_usd": (data.get("cost_usd") or 0) + info["cost_usd"]}
                            if data.get("duration_ms") is not None:
                                data = {**data, "duration_ms": data["duration_ms"] + info["ms"]}
                        if state.get("rp_kept") is not None:  # 알림 미리보기 등에 쓰이는 답 글도 걷어 낸·다듬은 글로(result는 한 줄로 접혀 온다)
                            data = {**data, "result": _short(state["rp_kept"], 2000)}
                        result = data
                        asyncio.get_running_loop().create_task(self._after_result(engine, turn, proc, data))
                    elif kind not in ("context", "compacted", "task"):
                        if refine_on:
                            flush()  # 뒤에 무엇이 오면 쥔 글은 마지막 답이 아니다
                        if kind == "turn_start":
                            engine.store.update_session(sid, started=1, claude_session_id=data.get("claude_session_id"))
                            if opts.get("model"):
                                data = {**data, "repo": opts["model"]}
                        elif kind == "text":
                            got_text, turn.text = True, ""
                            if rp:
                                kept, cut_n = strip_meta(data["text"])
                                state["rp_kept"] = None  # 턴 끝 result는 마지막 글 몫이다
                                if cut_n:
                                    log.info("rp_clean: 세션 %s 턴 %s 영어 메모 %d자 걷어 냄", sid, turn.id, cut_n)
                                    data = {**data, "text": kept, "meta_cut": cut_n}
                                    state["rp_kept"] = kept
                        elif kind == "tool":
                            turn.tool = data["name"]
                        elif kind == "tool_result":
                            turn.tool = None
                        elif kind == "todos":
                            turn.todos = data["items"]
                        if refine_on and kind == "text":
                            state["rp_hold"] = data
                        else:
                            engine.emit(sid, turn.id, kind, data)
                for name, inp in uses:  # 뒤 그물(UP-193 B): 하위 작업 안 도구도 본다
                    cut = grok_cut(name, inp, protected, str(cfg.tf_state_dir), self.who[0], workdir, repo_path)
                    if cut:
                        await engine._kill(turn)
                        return

        timed_out = False
        remaining = max(1.0, cfg.turn_timeout - (time.time() - turn.started))
        watch = asyncio.create_task(engine._watch_jobs(turn))
        try:
            await asyncio.wait_for(read_out(), remaining)
        except TimeoutError:
            timed_out = True
            await engine._kill(turn)
        finally:
            watch.cancel()
        if refine_on and not engine.closing:  # 턴 끝 줄 없이 끝남(오류·시간 초과·멈춤) — 쥔 글은 원문 그대로 남긴다
            flush()
        code = await proc.wait()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(err_task, 2)
        turn.proc = None
        err = stderr.decode("utf-8", "replace").strip()

        if turn.abandoned:
            if not engine.closing:
                engine.store.end_turn(turn.id, "stopped", abandoned=True)
            return "abandoned"
        if cut:  # 까닭은 턴 끝 오류 줄 하나로 보인다
            engine._end(turn, {"status": "error", "error": cut})
            return "done"
        if timed_out:
            engine._end(turn, {"status": "error", "error": f"턴이 {_elapsed(cfg.turn_timeout)}를 넘어 멈췄어요"})
            return "done"
        if result is None and resume_id and code and self.lost(err):
            return "lost"
        if result is None:
            result = {"status": "error", "error": err[-300:] or f"{self.who[0]} 코드 {code}로 끝났어요"}
        else:
            with contextlib.suppress(Exception):  # 프로세스가 끝난 뒤에 읽는다(kimi는 기록을 끝날 때 마저 쓴다). 못 읽으면 표시만 빠진다(DV-661)
                result = {**result, **await asyncio.to_thread(self.end_info, engine, state)}
            with contextlib.suppress(Exception):  # 이 턴이 실제로 쓴 모델·노력 → 칩의 "기본 · <모델> · <노력>"(LEADER-708)
                used = await asyncio.to_thread(self.resolved, engine, engine._session(sid)["claude_session_id"], state)
                if used.get("model"):
                    engine.emit(sid, turn.id, "model", {"model": used["model"], "asked": s["model"] or "",
                                                        **({"repo": opts["model"]} if opts.get("model") else {})})
                if used.get("effort"):
                    rep = {k: opts[k] for k in ("model", "effort") if opts.get(k)}  # 레포 모델의 기본 노력도 "기본"이 아니다
                    engine.emit(sid, turn.id, "effort", {"level": used["effort"], "asked": s["effort"] or "", "model": s["model"] or "",
                                                         **({"repo": rep} if rep else {})})
            if result.get("status") == "ok" and not got_text and not result.get("result"):
                engine.emit(sid, turn.id, "notice", {"text": f"{self.who[0]} 빈 답을 보냈어요"})
        engine._end(turn, result)
        return "done"
