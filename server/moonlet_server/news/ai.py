"""브리핑 회차의 AI 호출 — 집주인이 브리핑 ⋮ "기사 모음 AI"에서 고른 에이전트·모델·노력으로(LEADER-1101 6, 결정 UP-340·341·342).
고르지 않았으면 집주인 Claude 구독(UP-284 B: Anthropic API 키·SDK를 두지 않는다). 값은 news/ai_choice.py가 읽는다.

에이전트마다 호출 클래스가 하나다(`ask(stage, model, system, prompt, effort)`). CLI 넷은 답 하나를 받고 끝나는 헤드리스 호출,
OpenRouter는 채팅 완성 API다(쓴 만큼 요금). `NewsAi`가 단계마다 골라 부른다 — 회차가 시작할 때 값을 한 번 받아 번역까지 그대로 쓴다.
세션 엔진(ccengine)을 거치지 않는 까닭: 엔진은 사람이 보는 대화(세션·스트리밍·권한 카드)를 위한 것이고,
회차 호출은 도구 없이 글 하나를 넣고 JSON 하나를 받는 일이라 세션·기록이 필요 없다.

- 기사 글은 바깥에서 온 글이라 "이 파일을 읽어라" 같은 말이 섞일 수 있다. 에이전트마다 도구를 모두 막고(아래 클래스),
  시키는 문장을 넣은 글로 실행되지 않음을 확인한 것만 고를 수 있다(docs/chat-core.md "브리핑 기사 모음 백엔드").
- 자식 환경은 ENV_KEEP만 넘긴다(TF_*·MOONLET_*·ANTHROPIC_*·비밀 값 없음 — 키가 있으면 구독 대신 키로 과금되기도 한다).
  예외는 Claude의 자동 실행용 1년 토큰 하나 — 파일에 있으면 claude 자식에만 넣는다(claude_token.py, UP-379 가).
  빈 임시 폴더에서 돌고, 시간을 넘기면 자식까지 끊고, 세션 기록을 남기지 않는다(옵션이 없는 grok·Kimi는 이 호출의 기록 폴더를 지운다).
- 쓴 토큰·호출 수·요금·실제 쓴 모델은 `Tally`에 단계별로 모아 회차 기록(`news_runs`)에 남긴다.
- 실패는 `AiError(agent, why)` — 까닭(WHY)이 피드의 실패 줄이 된다(feed.fail_text). 오류 원문은 회차 기록·로그에만 남긴다.
  구독 한도(kind="limit")에 걸리면 회차는 실패로 남고, 풀리는 시각(`resets_at`)을 알면 스케줄러가 한 번 다시 만든다(LEADER-1101).
  그 시각은 Claude 글에서만 읽는다. 못 읽으면 None — 다시 만들지 않는다.
"""

import contextlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from .. import claude_token

TIMEOUT = 420.0  # 호출 하나(초) — 넘으면 그 회차를 못 만든다. 노력 시트의 "7분"
LIMIT_WORDS = re.compile(r"usage limit|rate limit|limit reached|out of extra usage|hit your (?:[\w-]+ )?limit|5-hour limit|overloaded", re.I)
# 실제 글(운영 2026-11-24·25): "You've hit your 5-hour limit · resets 1:30pm (Asia/Seoul) · out of usage credits"
# 주간 한도는 날짜가 붙는다(2026-10-31): "You've hit your weekly limit · resets Nov 2 at 7pm (Asia/Seoul)"
RESETS = re.compile(r"resets (?:(?P<mon>[A-Z][a-z]{2}) (?P<day>\d{1,2}) at )?(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?(?P<half>am|pm) \((?P<zone>[\w/+-]+)\)")
# 나머지 까닭 — 앞에서부터 맞는 것. 실측 글: Kimi "Your current subscription does not have access to …"(코드는 auth_error라 모델이 먼저),
# Kimi "Model … is not configured", Claude "It may not exist or you may not have access to it", grok "unknown model".
CAUSES = (
    ("limit", re.compile(LIMIT_WORDS.pattern + r"|\b429\b|too many requests|quota exceeded|insufficient_quota|rate_limit", re.I)),
    ("credit", re.compile(r"\b402\b|insufficient credits|payment required", re.I)),
    ("model", re.compile(r"does not have access to|not have access to it|may not exist|model_not_found|(?:unknown|invalid|unsupported) model|"
                         r"model[^.\n]{0,80}(?:not found|does not exist|not supported|is not available|not configured|not a valid)|"
                         r"not a valid model|no endpoints found", re.I)),
    ("login", re.compile(r"\b40[13]\b|unauthorized|not logged in|not authenticated|log ?in again|run /login|sign in|"
                         r"invalid (?:api key|authentication)|token (?:has )?expired|auth_error|auth(?:entication)? (?:failed|required)", re.I)),
)
WHY = ("limit", "timeout", "model", "credit", "login", "error")
# 다른 기사도 똑같이 실패할 까닭 — 번역은 기사 탓으로 적지 않고 다음 회차로 미룬다(translate.py)
NOT_THE_ARTICLE = ("limit", "model", "credit", "login")


class AiError(Exception):
    """kind: limit(구독 한도) · ai. why: 까닭(WHY), agent: 부른 에이전트(news/ai_choice.AGENTS). resets_at = 한도가 풀리는 시각(시간대 없는 UTC)."""

    def __init__(self, message: str, kind: str = "ai", resets_at: datetime | None = None, why: str | None = None, agent: str | None = None):
        super().__init__(message)
        self.kind = "limit" if why == "limit" else kind
        self.why = why or ("limit" if kind == "limit" else "error")
        self.resets_at = resets_at
        self.agent = agent


def cause(text: str) -> str:
    """오류 글의 까닭(WHY). 모르는 꼴이면 error."""
    return next((why for why, pattern in CAUSES if pattern.search(text or "")), "error")


def parse_json_answer(text: str):
    """답 글에서 JSON 하나를 꺼낸다(```json 울타리·앞뒤 말이 붙어도)."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            pass
    raise AiError(f"AI 답이 JSON이 아닙니다: {text[:200]}")


class Tally:
    """단계별 호출 수·토큰 합 + 단계마다 쓴 에이전트·모델·노력(used) + 요금 합(여러 스레드에서 더한다)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.stages: dict[str, dict] = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                                                            "cache_read": 0, "cache_write": 0, "ms": 0})
        self.used: dict[str, dict] = {}  # 단계 → {agent, model, effort} (실제 모델을 알면 그것)
        self.cost_usd = 0.0  # OpenRouter가 알려 준 요금

    def add(self, stage: str, usage: dict, ms: int, cost: float = 0.0) -> None:
        with self._lock:
            s = self.stages[stage]
            s["calls"] += 1
            s["input_tokens"] += int(usage.get("input_tokens") or 0)
            s["output_tokens"] += int(usage.get("output_tokens") or 0)
            s["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
            s["cache_write"] += int(usage.get("cache_creation_input_tokens") or 0)
            s["ms"] += ms
            self.cost_usd += cost

    def use(self, stage: str, agent: str, model: str, effort: str) -> None:
        with self._lock:
            self.used.setdefault(stage, {"agent": agent, "model": model, "effort": effort})

    def learned(self, stage: str, model: str | None) -> None:
        """실제로 쓴 모델을 알게 됐다."""
        with self._lock:
            if model and stage in self.used:
                self.used[stage]["model"] = model

    @property
    def calls(self) -> int:
        return sum(s["calls"] for s in self.stages.values())

    @property
    def input_tokens(self) -> int:
        return sum(s["input_tokens"] + s["cache_read"] + s["cache_write"] for s in self.stages.values())

    @property
    def output_tokens(self) -> int:
        return sum(s["output_tokens"] for s in self.stages.values())

    def as_dict(self) -> dict:
        return {k: dict(v) for k, v in self.stages.items()}

    def stats(self) -> dict:
        """회차 기록 stats에 남길 칸(안 썼으면 빈 dict)."""
        return {**({"ai": {k: dict(v) for k, v in self.used.items()}} if self.used else {}),
                **({"ai_cost_usd": round(self.cost_usd, 6)} if self.cost_usd else {})}


# ── CLI를 한 번 띄우기 ──

# 자식에게 넘길 환경 — 로그인(HOME·USER의 키체인과 설정 폴더)·실행 길·글자·바깥 접속에 필요한 것만
ENV_KEEP = ("HOME", "USER", "LOGNAME", "PATH", "SHELL", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "CLAUDE_CONFIG_DIR",
            "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS")


def child_env(**extra: str) -> dict:
    return {**{k: os.environ[k] for k in ENV_KEEP if k in os.environ}, **extra}


@contextlib.contextmanager
def scratch():
    """(빈 실행 폴더, 그 밖의 호출 파일을 둘 폴더). 실행 폴더 이름이 호출마다 달라 CLI가 남긴 기록 폴더를 정확히 짚는다."""
    with tempfile.TemporaryDirectory(prefix="moonlet-news-") as base:
        cwd = Path(base).resolve() / f"moonlet-news-{secrets.token_hex(6)}"
        cwd.mkdir()
        yield cwd, Path(base).resolve()


def spawn(argv: list[str], text: str | None, cwd, env: dict, timeout: float) -> tuple[int, str, str]:
    """(종료 코드, 출력, 오류 출력). 새 세션으로 띄워 시간을 넘기면 자식까지 끊는다(subprocess.TimeoutExpired)."""
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                         stdin=subprocess.DEVNULL if text is None else subprocess.PIPE)
    try:
        out, err = p.communicate(None if text is None else text.encode(), timeout=timeout)
    except BaseException:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        raise
    return p.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def json_lines(text: str):
    for line in text.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict):
            yield m


class Cli:
    """에이전트 CLI 하나. 자식 클래스는 command(명령·표준 입력·환경)와 read(답·토큰·실제 모델·오류)를 채운다."""

    agent = ""

    def __init__(self, bin: str, timeout: float = TIMEOUT, tally: Tally | None = None):
        self.bin = bin
        self.timeout = timeout
        self.tally = tally or Tally()

    def command(self, cwd: Path, base: Path, model: str, system: str, prompt: str, effort: str) -> tuple[list[str], str | None, dict]:
        raise NotImplementedError

    def read(self, code: int, out: str, err: str, cwd: Path) -> dict:
        """{"text", "usage", "model", "error"(글 — 있으면 실패)}"""
        raise NotImplementedError

    def forget(self, cwd: Path) -> None:
        """이 호출이 CLI에 남긴 세션 기록을 지운다(안 남기는 옵션이 없는 CLI만)."""

    def fail(self, message: str, text: str) -> AiError:
        return AiError(message, why=cause(text), agent=self.agent)

    def ask(self, stage: str, model: str, system: str, prompt: str, effort: str = ""):
        t0 = time.monotonic()
        with scratch() as (cwd, base):
            try:
                argv, text, env = self.command(cwd, base, model, system, prompt, effort)
                code, out, err = spawn(argv, text, cwd, env, self.timeout)
                got = self.read(code, out, err, cwd)
            except subprocess.TimeoutExpired:
                raise AiError(f"{stage}: {self.agent}가 {int(self.timeout)}초 안에 답하지 않았습니다", why="timeout", agent=self.agent) from None
            except OSError as e:
                raise AiError(f"{stage}: {self.agent} 실행 실패: {e}", agent=self.agent) from None
            finally:
                with contextlib.suppress(Exception):
                    self.forget(cwd)
        self.tally.add(stage, got.get("usage") or {}, int((time.monotonic() - t0) * 1000))
        self.tally.learned(stage, got.get("model"))
        if got.get("error") is not None or code != 0 or not got.get("text"):
            said = str(got.get("error") or err or out).strip()
            raise self.fail(f"{stage}: {self.agent}(exit {code}): {said[-400:]}", said)
        return parse_json_answer(got["text"])


class ClaudeCli(Cli):
    """Claude Code 구독. 서버가 같은 `claude`(설정 `claude_bin`)로 로그인 상태를 보고 로그인을 대신하므로(claude_login.py) launchd에서도 찾는다.
    도구 없음(`--tools ""`), 사용자 설정·MCP·슬래시 명령을 읽지 않음, 세션을 디스크에 남기지 않음."""

    agent = "claude"

    def __init__(self, claude_bin: str = "claude", config_dir: str = "", timeout: float = TIMEOUT, tally: Tally | None = None,
                 token_file: str = ""):
        super().__init__(claude_bin, timeout, tally)
        self.config_dir = config_dir
        self.token_file = token_file  # 자동 실행용 1년 토큰 파일(claude_token.py, UP-379 가) — 없으면 키체인 사본

    def argv(self, model: str, system: str, effort: str = "") -> list[str]:
        return [*shlex.split(self.bin), "-p", "--output-format", "json", "--model", model,
                "--system-prompt", system, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence", *(["--effort", effort] if effort else [])]

    def env(self) -> dict:
        return child_env(**({"CLAUDE_CONFIG_DIR": self.config_dir} if self.config_dir else {}), **claude_token.env(self.token_file))

    def command(self, cwd, base, model, system, prompt, effort):
        return self.argv(model, system, effort), prompt, self.env()

    @staticmethod
    def resets_at(text: str, now: datetime | None = None) -> datetime | None:
        """오류 글의 풀리는 시각(시간대 없는 UTC). 꼴이 다르면 None."""
        m = RESETS.search(text)
        if m is None:
            return None
        try:
            zone = ZoneInfo(m["zone"])
            here = (now or datetime.now(UTC)).astimezone(zone)
            at = here.replace(hour=int(m["hour"]) % 12 + (12 if m["half"] == "pm" else 0), minute=int(m["min"] or 0), second=0, microsecond=0)
            soon = here - timedelta(minutes=10)  # 막 풀린 시각이 적혀 와도 내일로 보지 않는다
            if m["mon"]:
                at = at.replace(month=datetime.strptime(m["mon"], "%b").month, day=int(m["day"]))
                if at < soon - timedelta(days=180):  # 12월에 적힌 1월
                    at = at.replace(year=at.year + 1)
            elif at < soon:
                at += timedelta(days=1)
        except (ValueError, KeyError, OSError):  # 없는 시간대·날짜
            return None
        return at.astimezone(UTC).replace(tzinfo=None)

    def fail(self, message: str, text: str) -> AiError:
        e = super().fail(message, text)
        e.resets_at = self.resets_at(text) if e.why == "limit" else None
        return e

    def read(self, code, out, err, cwd):
        try:
            d = json.loads(out)
        except ValueError:
            d = None
        if not isinstance(d, dict):
            return {"error": (out or err).strip() or "출력이 없음"}
        text, models = str(d.get("result") or ""), list(d.get("modelUsage") or {})
        got = {"text": text, "usage": d.get("usage") or {}, "model": models[0] if len(models) == 1 else None}
        if code != 0 or d.get("is_error"):
            got["error"] = text or str(d.get("subtype") or "")
        return got


# 셸·파일·바깥을 보는 기능 — 엔진 노바 잠금(NOVA_OFF)에 하위 에이전트·코드 실행·원격 플러그인을 더했다(tests/test_news_ai.py가 맞대 본다)
CODEX_OFF = ("shell_tool", "unified_exec", "view_image", "browser_use", "browser_use_external", "computer_use", "image_generation",
             "apps", "plugins", "multi_agent", "hooks", "in_app_browser", "goals", "memories", "skill_search", "tool_suggest",
             "multi_agent_v2", "code_mode_host", "remote_plugin", "sleep_tool", "shell_snapshot", "workspace_dependencies")


class CodexCli(Cli):
    """Codex 구독. 노바 잠금과 같은 꼴에서 MCP를 뺐다: 셸·브라우저·플러그인 끔, 읽기 전용 샌드박스, 사람 설정·규칙·AGENTS.md 안 읽음, 웹 검색 끔."""

    agent = "codex"

    def command(self, cwd, base, model, system, prompt, effort):
        argv = [*shlex.split(self.bin), "exec", "--json", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules", "--ephemeral",
                "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"', "-c", 'web_search="disabled"', "-c", "project_doc_max_bytes=0",
                *[x for f in CODEX_OFF for x in ("--disable", f)], "--enable", "skip_host_skill_discovery",
                "-c", f"developer_instructions={json.dumps(system, ensure_ascii=False)}", "-C", str(cwd)]
        if model:
            argv += ["-c", f"model={json.dumps(model)}"]
        if effort:
            argv += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        return [*argv, "-"], prompt, child_env()

    def read(self, code, out, err, cwd):
        got: dict = {"text": "", "usage": {}}
        for m in json_lines(out):
            t, item = m.get("type"), m.get("item") or {}
            if t == "item.completed" and item.get("type") == "agent_message":
                got["text"] = item.get("text") or got["text"]
            elif t == "turn.completed":
                u = m.get("usage") or {}
                cached = int(u.get("cached_input_tokens") or 0)
                got["usage"] = {"input_tokens": int(u.get("input_tokens") or 0) - cached, "cache_read_input_tokens": cached,
                                "output_tokens": u.get("output_tokens")}
                got.pop("error", None)  # 도중의 다시 잇기 알림은 끝까지 갔으면 오류가 아니다
            elif t in ("turn.failed", "error"):
                e = m.get("error")
                got["error"] = str((e.get("message") if isinstance(e, dict) else e) or m.get("message") or "Codex 오류")
        return got


class GrokCli(Cli):
    """grok 구독. 내장 도구는 허락 목록에서 MCP 도구 둘만 남기고 그 둘도 뺀다(남는 도구 0개), 묻는 권한은 모두 거절, MCP 거절 규칙,
    웹·하위 작업·계획·기억 끔, 한 차례로 끝. 사람의 Claude·Cursor 설정(MCP·훅·규칙·스킬)도 읽지 않게 끈다."""

    agent = "grok"
    OFF = {f"GROK_{v}_{k}_ENABLED": "false" for v in ("CLAUDE", "CURSOR") for k in ("SKILLS", "RULES", "AGENTS", "MCPS", "HOOKS")}

    def __init__(self, bin: str, sessions: str | Path = "~/.grok/sessions", timeout: float = TIMEOUT, tally: Tally | None = None):
        super().__init__(bin, timeout, tally)
        self.sessions = Path(sessions).expanduser()

    def command(self, cwd, base, model, system, prompt, effort):
        (base / "prompt.txt").write_text(prompt, encoding="utf-8")
        argv = [*shlex.split(self.bin), "--prompt-file", str(base / "prompt.txt"), "--output-format", "streaming-messages-json",
                "--permission-mode", "dontAsk", "--tools", "use_tool,search_tool", "--disallowed-tools", "use_tool,search_tool,Agent",
                "--deny", "MCPTool", "--deny", "Bash", "--deny", "Read", "--deny", "Edit", "--deny", "WebFetch",
                "--disable-web-search", "--no-subagents", "--no-plan", "--no-memory", "--max-turns", "1", "--verbatim",
                "--system-prompt-override", system]
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--reasoning-effort", effort]
        return argv, None, child_env(**self.OFF)

    def read(self, code, out, err, cwd):
        got: dict = {"text": "", "usage": {}}
        for m in json_lines(out):
            t = m.get("type")
            if t == "system" and m.get("subtype") == "init":
                got["model"] = m.get("model")
            elif t == "assistant":
                for c in (m.get("message") or {}).get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "text":
                        got["text"] = c.get("text") or got["text"]
            elif t == "result":
                got["usage"] = m.get("usage") or {}
                got["text"] = m.get("result") or got["text"]
                if m.get("is_error"):  # 실측: 까닭은 errors 목록에("… \"unknown model id\" …")
                    said = " ".join(str(x) for x in m.get("errors") or [])
                    got["error"] = said or str(m.get("result") or m.get("error") or m.get("subtype") or "grok 오류")
            elif t == "error":
                got["error"] = str(m.get("message") or m.get("error") or "grok 오류")
        return got

    def forget(self, cwd):
        shutil.rmtree(self.sessions / quote(str(cwd), safe=""), ignore_errors=True)


class KimiCli(Cli):
    """Kimi Code 구독. agent 파일의 빈 tools가 보이는 도구 목록이다(내장 도구·MCP·스킬이 모두 빠진다). 노력은 옵션이 없어 환경 변수로.
    토큰·실제 모델·실패 까닭은 출력에 없고 대화 기록 wire.jsonl에만 있다 — 읽고 지운다."""

    agent = "kimi"

    def __init__(self, bin: str, sessions: str | Path = "~/.kimi-code/sessions", timeout: float = TIMEOUT, tally: Tally | None = None):
        super().__init__(bin, timeout, tally)
        self.sessions = Path(sessions).expanduser()

    def command(self, cwd, base, model, system, prompt, effort):
        (base / "agent.md").write_text(f"---\nname: moonlet-news\ndescription: 브리핑\ntools: []\n---\n{system}\n", encoding="utf-8")
        argv = [*shlex.split(self.bin), f"--prompt={prompt}", "--output-format", "stream-json", "--agent-file", str(base / "agent.md")]
        return argv + (["-m", model] if model else []), None, child_env(**({"KIMI_MODEL_THINKING_EFFORT": effort} if effort else {}))

    def _records(self, cwd: Path) -> list[Path]:
        return list(self.sessions.glob(f"wd_{cwd.name}_*"))

    def read(self, code, out, err, cwd):
        got: dict = {"text": "", "usage": defaultdict(int)}
        for m in json_lines(out):
            if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
                got["text"] = m["content"]
            elif m.get("type") == "error":
                got["error"] = str(m.get("message") or "Kimi Code 오류")
        for wire in (w for d in self._records(cwd) for w in d.glob("*/agents/main/wire.jsonl")):
            for m in json_lines(wire.read_text(errors="replace")):
                if m.get("type") == "usage.record":
                    u = m.get("usage") or {}
                    for k, name in (("inputOther", "input_tokens"), ("inputCacheRead", "cache_read_input_tokens"),
                                    ("inputCacheCreation", "cache_creation_input_tokens"), ("output", "output_tokens")):
                        got["usage"][name] += int(u.get(k) or 0)
                elif m.get("type") == "llm.request":
                    got["model"] = m.get("modelAlias") or got.get("model")
                elif m.get("type") == "turn.ended" and isinstance(m.get("error"), dict):
                    got["error"] = f"{m['error'].get('code')}: {m['error'].get('message')}"
        return got

    def forget(self, cwd):
        for d in self._records(cwd):
            shutil.rmtree(d, ignore_errors=True)


class OpenRouter:
    """OpenRouter 채팅 완성 API(쓴 만큼 요금). 도구 칸을 보내지 않아 부를 도구가 없다. 키는 부를 때마다 파일에서 읽고 어디에도 적지 않는다."""

    agent = "openrouter"

    def __init__(self, key_file: str | Path, url: str, default_model: str, timeout: float = TIMEOUT, tally: Tally | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.key_file = Path(key_file).expanduser()
        self.url = url
        self.default_model = default_model
        self.timeout = timeout
        self.tally = tally or Tally()
        self.transport = transport  # 시험이 가짜 OpenRouter를 끼운다

    def _post(self, payload: dict, key: str) -> tuple[int, str]:
        """(상태 코드, 본문). 본문이 조금씩 오래 와도 전체 시간을 지킨다."""
        until = time.monotonic() + self.timeout
        body = b""
        with httpx.Client(transport=self.transport, timeout=httpx.Timeout(self.timeout, connect=15)) as c:
            with c.stream("POST", f"{self.url}/chat/completions", json=payload, headers={"Authorization": f"Bearer {key}"}) as r:
                for chunk in r.iter_bytes():
                    body += chunk
                    if time.monotonic() > until:
                        raise httpx.ReadTimeout("전체 시간 초과")
                return r.status_code, body.decode(errors="replace")

    def ask(self, stage: str, model: str, system: str, prompt: str, effort: str = ""):
        t0 = time.monotonic()

        def failed(text: str, why: str | None = None) -> AiError:
            said = text.replace(key, "***") if key else text
            return AiError(f"{stage}: openrouter: {said[:400]}", why=why or cause(text), agent=self.agent)
        key = ""
        try:
            key = self.key_file.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        if not key:
            raise failed("키 파일이 없거나 비었습니다", "login")
        payload = {"model": model or self.default_model, "usage": {"include": True},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        try:
            status, body = self._post(payload, key)
        except httpx.TimeoutException:
            raise failed(f"{int(self.timeout)}초 안에 답하지 않았습니다", "timeout") from None
        except (httpx.HTTPError, ValueError) as e:
            raise failed(f"{type(e).__name__}: {e}", "error") from None
        try:
            d = json.loads(body)
        except ValueError:
            d = {}
        d = d if isinstance(d, dict) else {}
        choices = d.get("choices") or [{}]
        error = d.get("error") or choices[0].get("error")
        if status != 200 or error:
            error = error if isinstance(error, dict) else {"message": error or body}
            raise failed(f"HTTP {error.get('code') or status}: {error.get('message')}")
        u = d.get("usage") or {}
        cached = int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        self.tally.add(stage, {"input_tokens": int(u.get("prompt_tokens") or 0) - cached, "cache_read_input_tokens": cached,
                               "output_tokens": u.get("completion_tokens")},
                       int((time.monotonic() - t0) * 1000), float(u.get("cost") or 0))
        self.tally.learned(stage, d.get("model"))
        text = (choices[0].get("message") or {}).get("content")
        if not text:
            raise failed("빈 답", "error")
        return parse_json_answer(text)


class NewsAi:
    """회차 하나의 AI — `ask(stage, system, prompt)`. 단계마다 고른 에이전트를 부른다(choices: 단계 → {agent, model, effort}).
    choices는 회차가 시작할 때 한 번 푼 값이다(ai_choice.resolve_all) — 도중에 바꿔도 이 회차는 그대로 돈다."""

    def __init__(self, agents: dict, choices: dict[str, dict], tally: Tally):
        self.agents = agents
        self.choices = choices
        self.tally = tally

    @classmethod
    def build(cls, settings, choices: dict[str, dict]) -> "NewsAi":
        t = Tally()
        s = settings
        return cls({
            "claude": ClaudeCli(s.claude_bin, s.claude_config_dir, tally=t, token_file=s.claude_token_file),
            "codex": CodexCli(s.news_codex_bin, tally=t),
            "kimi": KimiCli(s.news_kimi_bin, s.news_kimi_sessions, tally=t),
            "grok": GrokCli(s.news_grok_bin, s.news_grok_sessions, tally=t),
            "openrouter": OpenRouter(s.news_openrouter_key_file, s.news_openrouter_url, s.news_openrouter_model, tally=t),
        }, choices, t)

    def ask(self, stage: str, system: str, prompt: str):
        c = self.choices[stage]
        self.tally.use(stage, c["agent"], c["model"], c["effort"])
        try:
            return self.agents[c["agent"]].ask(stage, c["model"], system, prompt, c["effort"])
        except AiError as e:
            e.agent = e.agent or c["agent"]  # JSON이 아닌 답 등
            raise
