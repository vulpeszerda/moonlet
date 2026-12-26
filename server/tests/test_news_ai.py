"""브리핑 기사 모음 AI(LEADER-1101 6, UX-322) — 값(ai.json)·호출 클래스·실패 글·화면. 진짜 CLI·키는 부르지 않는다(가짜 명령).
도구 막기의 진짜 확인은 DV 홈 `dvops.py news-ai lock`(docs/chat-core.md "브리핑 기사 모음 백엔드")."""

import json
import stat
import threading
import time
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from moonlet_server.cc import EngineOff
from moonlet_server.ccengine.backends.codex import NOVA_OFF
from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.config import Settings
from moonlet_server.news import ai as news_ai
from moonlet_server.news import ai_choice
from moonlet_server.news import feed as news_feed
from moonlet_server.news.ai import AiError, ClaudeCli, CodexCli, GrokCli, KimiCli, NewsAi, OpenRouter, Tally, cause
from moonlet_server.news.config import DEFAULT_CONFIG, load_config, save_config
from moonlet_server.news.models import NewsRun, NewsTranslation
from moonlet_server.news.pipeline import Pipeline, _unwrap
from moonlet_server.news.scheduler import NewsScheduler
from moonlet_server.ui.screens import news_ai as screen_ai

from cc_fixtures import FakeEngine
from test_api import OWNER, login
from test_news import T0, FakeAI, FakeFetcher, SOURCES, cfg_with, db, site  # noqa: F401  (fixture 재사용)
from test_news_ui import _act, _screen, _setup, _texts
from test_ui import walk
from test_ui_design_tokens import _violations
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

FAMILY = "family@example.com"
MODELS = DEFAULT_CONFIG["models"]


def script(path, body: str):
    path.write_text("#!/usr/bin/env python3\nimport json, os, sys, time\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def recorder(tmp_path, body: str):
    """받은 argv·표준 입력·환경을 남기고 body를 도는 가짜 CLI → (명령, 남긴 것을 읽는 함수)."""
    log = tmp_path / "seen.json"
    cmd = script(tmp_path / "cli", f"stdin = sys.stdin.read()\njson.dump({{'argv': sys.argv[1:], 'stdin': stdin, 'env': dict(os.environ), 'cwd': os.getcwd(),"
                 f" 'files': os.listdir('.')}}, open({str(log)!r}, 'w'))\n{body}\n")
    return cmd, lambda: json.loads(log.read_text())


# ---- 값 ----


def test_no_file_means_exactly_the_old_calls(tmp_path):
    """ai.json이 없으면 호출 인자가 지금(고르기 전)과 글자까지 같다 — 단계마다 구성 파일의 모델, --effort 없음."""
    path = tmp_path / "ai.json"
    got = ai_choice.resolve_all(ai_choice.load(path), MODELS)
    assert {k: (v["agent"], v["model"], v["effort"]) for k, v in got.items()} == {
        "cluster": ("claude", "haiku", ""), "rank": ("claude", "sonnet", ""), "write": ("claude", "sonnet", ""), "translate": ("claude", "sonnet", "")}
    assert not path.exists()
    assert ClaudeCli("claude").argv("haiku", "시스템") == [
        "claude", "-p", "--output-format", "json", "--model", "haiku", "--system-prompt", "시스템", "--tools", "", "--setting-sources", "",
        "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
    assert ai_choice.resolve_all(ai_choice.load(path), {**MODELS, "translate": "opus"})["translate"]["model"] == "opus"


def test_values_stage_over_all(tmp_path):
    path = tmp_path / "news" / "ai.json"
    ai_choice.update(path, None, {"agent": "claude", "model": "", "effort": "low"})  # Claude 기본 모델에 노력만
    got = ai_choice.resolve_all(ai_choice.load(path), MODELS)
    assert got["cluster"] == {"agent": "claude", "model": "haiku", "effort": "low"} and got["write"]["model"] == "sonnet"
    ai_choice.update(path, "translate", {"agent": "codex", "model": "gpt-6-luna", "effort": "high"})
    ai_choice.update(path, None, ai_choice.fresh("kimi"))
    got = ai_choice.resolve_all(ai_choice.load(path), MODELS)
    assert got["translate"] == {"agent": "codex", "model": "gpt-6-luna", "effort": "high"}  # 따로 정한 단계는 전체를 따라가지 않는다
    assert got["rank"] == {"agent": "kimi", "model": "", "effort": ""}
    assert ai_choice.in_use(ai_choice.load(path)) == {"kimi": ["cluster", "rank", "write"], "codex": ["translate"]}
    ai_choice.update(path, "translate", None)
    assert ai_choice.load(path) == {"all": ai_choice.fresh("kimi"), "stages": {}}
    assert [p.name for p in path.parent.iterdir()] == ["ai.json"]  # 임시 파일이 남지 않는다


@pytest.mark.parametrize("text", ["{깨짐", "[]", '"글"', '{"all": 3}', '{"all": {"agent": "gemini"}}', '{"all": {"agent": "claude", "model": ["x"]}}',
                                  '{"stages": {"rank": {"agent": "모름"}}}', '{"all": {"agent": "claude", "model": "--tools", "effort": "$(x)"}}'])
def test_broken_file_runs_on_default(tmp_path, caplog, text):
    path = tmp_path / "ai.json"
    path.write_text(text)
    assert all(v == {"agent": "claude", "model": m, "effort": ""} for v, m in zip(
        ai_choice.resolve_all(ai_choice.load(path), MODELS).values(), ("haiku", "sonnet", "sonnet", "sonnet")))
    assert path.read_text() == text and caplog.records  # 고쳐 쓰지 않고 경고만


def test_grok_is_never_run_on_its_slow_default(tmp_path):
    path = tmp_path / "ai.json"
    path.write_text('{"all": {"agent": "grok", "model": "", "effort": "high"}}')
    assert ai_choice.load(path)["all"]["effort"] == "low" and ai_choice.fresh("grok")["effort"] == "low"


def test_nova_config_and_ai_choice_do_not_overwrite_each_other(tmp_path):
    """노바의 구성 쓰기(config.json)와 나란히 써도 둘 다 남는다 — 파일이 다르다."""
    path, cfg_path = tmp_path / "ai.json", tmp_path / "config.json"
    save_config(cfg_path, DEFAULT_CONFIG)

    def nova():
        for n in range(30):
            save_config(cfg_path, {**load_config(cfg_path), "total": 40 + n})

    def owner():
        for stage in list(ai_choice.STAGES) * 8:
            ai_choice.update(path, stage, ai_choice.fresh("codex"))
    threads = [threading.Thread(target=f) for f in (nova, owner, owner)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert load_config(cfg_path)["total"] == 69 and set(ai_choice.load(path)["stages"]) == set(ai_choice.STAGES)


def test_paths_and_defaults_match_the_engine(monkeypatch):
    """서버는 엔진을 import하지 않아 기본값을 따로 적는다 — 같은 값인지."""
    for name in ("CODEX_BIN", "KIMI_BIN", "KIMI_CONFIG", "KIMI_SESSIONS", "GROK_BIN", "GROK_SESSIONS", "OPENROUTER_KEY_FILE", "OPENROUTER_URL"):
        monkeypatch.delenv(f"MOONLET_NEWS_{name}")
    s, e = Settings(_env_file=None), EngineConfig()
    assert (s.news_codex_bin, s.news_kimi_bin, s.news_grok_bin) == (e.codex_bin, e.kimi_bin, e.grok_bin)
    assert (s.news_kimi_config, s.news_grok_sessions) == (str(e.kimi_config), str(e.grok_sessions))
    assert (s.news_openrouter_key_file, s.news_openrouter_url, s.news_openrouter_model) == (
        str(e.openrouter_key_file), e.openrouter_url, e.openrouter_default_model)
    assert set(NOVA_OFF) <= set(news_ai.CODEX_OFF)  # 노바 잠금과 같거나 더 세게


# ---- 호출 ----


def test_child_env_is_only_what_is_needed(tmp_path, monkeypatch):
    for k in ("TF_HOME", "MOONLET_JWT_SECRET", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY", "CLAUDECODE"):
        monkeypatch.setenv(k, "새면 안 됨")
    cmd, seen = recorder(tmp_path, "print(json.dumps({'result': '{\"ok\": 1}', 'usage': {}, 'modelUsage': {'claude-haiku-5-5': {}}}))")
    cli = ClaudeCli(cmd, "/cfg")
    cli.tally.use("cluster", "claude", "haiku", "low")
    assert cli.ask("cluster", "haiku", "시스템", "글", "low") == {"ok": 1}
    got = seen()
    assert "새면 안 됨" not in got["env"].values() and got["env"]["CLAUDE_CONFIG_DIR"] == "/cfg" and got["env"].get("HOME")
    assert got["argv"][-2:] == ["--effort", "low"] and got["stdin"] == "글" and got["files"] == []
    assert cli.tally.used["cluster"]["model"] == "claude-haiku-5-5"


def test_claude_gets_auto_token_from_file_only(tmp_path, monkeypatch):
    """UP-379 가: 자동 실행용 1년 토큰은 파일에 있을 때만 claude 자식에 넣는다. 환경에 떠도는 같은 이름 값은 여전히 빠진다."""
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "환경 값은 새면 안 됨")
    cmd, seen = recorder(tmp_path, "print(json.dumps({'result': '{\"ok\": 1}', 'usage': {}}))")
    token = tmp_path / "token"
    ClaudeCli(cmd, token_file=str(token)).ask("cluster", "haiku", "s", "p")
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in seen()["env"]  # 파일 없음 → 지금처럼 키체인 사본
    token.write_text("sk-ant-oat01-시험\n")
    ClaudeCli(cmd, token_file=str(token)).ask("cluster", "haiku", "s", "p")
    assert seen()["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-시험"
    token.write_text("  \n")  # 빈 파일도 없음과 같다
    ClaudeCli(cmd, token_file=str(token)).ask("cluster", "haiku", "s", "p")
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in seen()["env"]


def test_codex_call(tmp_path):
    cmd, seen = recorder(tmp_path, "print(json.dumps({'type': 'item.completed', 'item': {'type': 'error', 'message': '개발 중 기능'}}))\n"
                         "print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '{\"ok\": 1}'}}))\n"
                         "print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 100, 'cached_input_tokens': 40, 'output_tokens': 7}}))")
    cli = CodexCli(cmd)
    assert cli.ask("rank", "gpt-6-sol", "시스템 \"글\"", "기사", "low") == {"ok": 1}
    argv, got = seen()["argv"], seen()
    assert argv[0] == "exec" and argv[-1] == "-" and got["stdin"] == "기사"
    for x in ("--ephemeral", "--ignore-user-config", "--ignore-rules", 'sandbox_mode="read-only"', 'approval_policy="never"', 'web_search="disabled"',
              'model="gpt-6-sol"', 'model_reasoning_effort="low"'):
        assert x in argv
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--disable"] == list(news_ai.CODEX_OFF)
    assert cli.tally.as_dict()["rank"] | {"ms": 0} == {"calls": 1, "input_tokens": 60, "output_tokens": 7, "cache_read": 40, "cache_write": 0, "ms": 0}
    CodexCli(cmd).ask("rank", "", "s", "p")
    assert not [a for a in seen()["argv"] if a.startswith(("model=", "model_reasoning_effort="))]  # 기본이면 안 준다


def test_grok_call_has_no_tools_and_leaves_no_record(tmp_path):
    sessions = tmp_path / "sessions"
    cmd, seen = recorder(tmp_path, f"import urllib.parse\nd = os.path.join({str(sessions)!r}, urllib.parse.quote(os.path.realpath('.'), safe=''), 'id')\n"
                         "os.makedirs(d); open(d + '/chat_history.jsonl', 'w').write('기사')\n"
                         "print(json.dumps({'type': 'system', 'subtype': 'init', 'model': 'grok-4.7', 'tools': []}))\n"
                         "print(json.dumps({'type': 'result', 'result': '{\"ok\": 1}', 'usage': {'input_tokens': 5, 'output_tokens': 2}}))")
    (sessions / "다른 대화").mkdir(parents=True)
    cli = GrokCli(cmd, sessions)
    cli.tally.use("write", "grok", "", "low")
    assert cli.ask("write", "", "시스템", "기사", "low") == {"ok": 1}
    argv, env = seen()["argv"], seen()["env"]

    def after(flag):
        return [argv[i + 1] for i, a in enumerate(argv) if a == flag]
    assert after("--tools") == ["use_tool,search_tool"] and after("--disallowed-tools") == ["use_tool,search_tool,Agent"]  # 허락한 것을 다시 뺀다 = 0개
    assert "MCPTool" in after("--deny") and after("--permission-mode") == ["dontAsk"] and after("--reasoning-effort") == ["low"]
    for x in ("--disable-web-search", "--no-subagents", "--no-plan", "--no-memory", "--verbatim"):
        assert x in argv
    assert "--trust" not in argv and env["GROK_CLAUDE_MCPS_ENABLED"] == env["GROK_CURSOR_HOOKS_ENABLED"] == "false"
    assert [p.name for p in sessions.iterdir()] == ["다른 대화"] and cli.tally.used["write"]["model"] == "grok-4.7"


KIMI_WIRE = ("d = os.path.join({root!r}, 'wd_' + os.path.basename(os.getcwd()) + '_0123456789ab', 'session_x', 'agents', 'main')\nos.makedirs(d)\n"
             "open(d + '/wire.jsonl', 'w').write('\\n'.join(json.dumps(x) for x in {rows!r}))\n")


def test_kimi_call(tmp_path):
    root = tmp_path / "sessions"
    rows = [{"type": "llm.request", "modelAlias": "kimi-code/k3"},
            {"type": "usage.record", "usage": {"inputOther": 10, "inputCacheRead": 3, "inputCacheCreation": 2, "output": 4}}]
    cmd, seen = recorder(tmp_path, KIMI_WIRE.format(root=str(root), rows=rows) + "print(json.dumps({'role': 'assistant', 'content': '{\"ok\": 1}'}))")
    (root / "wd_moonlet_aaaaaaaaaaaa").mkdir(parents=True)
    cli = KimiCli(cmd, root)
    cli.tally.use("translate", "kimi", "", "low")
    assert cli.ask("translate", "kimi-code/k3", "시스템", "기사", "low") == {"ok": 1}
    got = seen()
    assert got["env"]["KIMI_MODEL_THINKING_EFFORT"] == "low" and "--prompt=기사" in got["argv"] and got["argv"][-2:] == ["-m", "kimi-code/k3"]
    assert cli.tally.as_dict()["translate"] | {"ms": 0} == {"calls": 1, "input_tokens": 10, "output_tokens": 4, "cache_read": 3, "cache_write": 2, "ms": 0}
    assert cli.tally.used["translate"]["model"] == "kimi-code/k3"
    assert [p.name for p in root.iterdir()] == ["wd_moonlet_aaaaaaaaaaaa"]  # 이 호출의 기록만 지운다
    cli.ask("translate", "", "s", "p")
    assert "KIMI_MODEL_THINKING_EFFORT" not in seen()["env"] and "-m" not in seen()["argv"]


def test_kimi_agent_file_has_no_tools(tmp_path):
    cli = KimiCli("kimi", tmp_path)
    argv, text, _ = cli.command(tmp_path / "cwd", tmp_path, "", "시스템", "글", "")
    body = open(argv[argv.index("--agent-file") + 1], encoding="utf-8").read()
    assert "\ntools: []\n" in body and body.endswith("시스템\n") and text is None


def test_kimi_failure_reason_is_read_from_its_record(tmp_path):
    rows = [{"type": "turn.ended", "reason": "failed", "error": {"code": "provider.auth_error", "message":
             "Your current subscription does not have access to kimi-for-coding-highspeed. Upgrade to higher-tier Kimi Code plans."}}]
    cmd, _ = recorder(tmp_path, KIMI_WIRE.format(root=str(tmp_path / "s"), rows=rows)
                      + "print('failed to run prompt: Prompt turn ended with reason: failed', file=sys.stderr); sys.exit(1)")
    with pytest.raises(AiError) as e:
        KimiCli(cmd, tmp_path / "s").ask("cluster", "x", "s", "p")
    assert (e.value.agent, e.value.why, e.value.kind) == ("kimi", "model", "ai") and not list((tmp_path / "s").iterdir())


def test_timeout_kills_children(tmp_path):
    mark = tmp_path / "late"
    cmd = script(tmp_path / "slow", f"import subprocess\nsubprocess.Popen(['/bin/sh', '-c', 'sleep 2; touch {mark}'])\ntime.sleep(30)")
    t0 = time.monotonic()
    with pytest.raises(AiError) as e:
        GrokCli(cmd, tmp_path / "s", timeout=1.0).ask("write", "", "s", "p")
    assert (e.value.agent, e.value.why) == ("grok", "timeout") and time.monotonic() - t0 < 10
    time.sleep(2.5)
    assert not mark.exists()


def openrouter(tmp_path, handler, key="sk-or-비밀값".encode()):
    f = tmp_path / "key"
    if key is not None:
        f.write_bytes(key)
    return OpenRouter(f, "https://or.test/v1", "deepseek/deepseek-chat", transport=httpx.MockTransport(handler))


def test_openrouter_call(tmp_path):
    seen = {}

    def ok(request):
        seen.update(json.loads(request.content), auth=request.headers["authorization"], url=str(request.url))
        return httpx.Response(200, json={"model": "deepseek/deepseek-chat-v3", "choices": [{"message": {"content": '{"ok": 1}'}}],
                                         "usage": {"prompt_tokens": 50, "completion_tokens": 6, "cost": 0.002, "prompt_tokens_details": {"cached_tokens": 20}}})
    c = openrouter(tmp_path, ok, b"sk-or-key\n")
    c.tally.use("rank", "openrouter", "", "")
    assert c.ask("rank", "", "시스템", "기사") == {"ok": 1} and c.ask("rank", "a/b", "시스템", "기사") == {"ok": 1}
    assert seen["auth"] == "Bearer sk-or-key" and seen["url"].endswith("/chat/completions") and seen["model"] == "a/b"
    assert not {"tools", "tool_choice", "plugins"} & set(seen)
    assert c.tally.cost_usd == pytest.approx(0.004) and c.tally.as_dict()["rank"]["cache_read"] == 40
    assert c.tally.stats() == {"ai": {"rank": {"agent": "openrouter", "model": "deepseek/deepseek-chat-v3", "effort": ""}}, "ai_cost_usd": 0.004}


@pytest.mark.parametrize("status,body,why", [
    (402, {"error": {"code": 402, "message": "Insufficient credits"}}, "credit"), (401, {"error": {"message": "No auth"}}, "login"),
    (400, {"error": {"code": 400, "message": "a/b is not a valid model ID"}}, "model"), (429, {"error": {"message": "slow down"}}, "limit"),
    (200, {"error": {"code": 402, "message": "x"}}, "credit"), (200, {"choices": [{"error": {"code": 502, "message": "Provider sk-or-key"}}]}, "error"),
    (500, "깨진 글", "error")])
def test_openrouter_failures(tmp_path, status, body, why):
    c = openrouter(tmp_path, lambda r: httpx.Response(status, text=body) if isinstance(body, str) else httpx.Response(status, json=body), b"sk-or-key")
    with pytest.raises(AiError) as e:
        c.ask("rank", "a/b", "s", "p")
    assert (e.value.agent, e.value.why) == ("openrouter", why) and "sk-or-key" not in str(e.value)


def test_openrouter_without_key_or_answer(tmp_path):
    def slow(request):
        raise httpx.ReadTimeout("늦음", request=request)
    for handler, key, why in ((slow, None, "login"), (slow, b"  \n", "login"), (slow, b"k", "timeout")):
        with pytest.raises(AiError) as e:
            openrouter(tmp_path, handler, key).ask("rank", "", "s", "p")
        assert e.value.why == why
        (tmp_path / "key").unlink(missing_ok=True)


@pytest.mark.parametrize("text,why", [
    ("You've hit your 5-hour limit · resets 6:30pm (Asia/Seoul) · out of usage credits", "limit"), ("You've hit your usage limit.", "limit"),
    ("There's an issue with the selected model (x). It may not exist or you may not have access to it.", "model"),
    ("The 'gpt-nope' model is not supported when using Codex with a ChatGPT account.", "model"),
    ("Couldn't set model 'grok-nope': Invalid params: \"unknown model id\".", "model"), ('Model "nope-model" is not configured in config.toml.', "model"),
    ("provider.auth_error: token", "login"), ("Not logged in · Please run /login", "login"), ("API Error: 401", "login"), ("이상한 오류", "error"), ("", "error")])
def test_cause(text, why):
    assert cause(text) == why


def test_error_goes_through_grok_errors_and_claude_only_reads_reset(tmp_path):
    cmd, _ = recorder(tmp_path, "print(json.dumps({'type': 'result', 'subtype': 'error_during_execution', 'is_error': True, 'errors': ['unknown model id']}))\nsys.exit(1)")
    with pytest.raises(AiError) as e:
        GrokCli(cmd, tmp_path / "s").ask("rank", "x", "s", "p")
    assert e.value.why == "model"
    cmd, _ = recorder(tmp_path, "print(json.dumps({'type': 'turn.failed', 'error': {'message': \"You've hit your 5-hour limit · resets 6:30pm (Asia/Seoul)\"}}))\nsys.exit(1)")
    with pytest.raises(AiError) as e:
        CodexCli(cmd).ask("rank", "", "s", "p")
    assert (e.value.kind, e.value.why, e.value.resets_at) == ("limit", "limit", None)


class Agents:
    """에이전트마다 같은 꼴의 가짜 — FakeAI로 답하고 부른 것을 적는다."""

    def __init__(self, fail=None):
        self.calls, self.tally, self.fake, self.fail = [], Tally(), FakeAI(), fail or {}

    def ai(self, choices):
        outer = self

        class One:
            def __init__(self, agent):
                self.agent = agent

            def ask(self, stage, model, system, prompt, effort=""):
                outer.calls.append((stage, self.agent, model, effort))
                if (stage, self.agent) in outer.fail:
                    raise outer.fail[stage, self.agent]
                return outer.fake.ask(stage, system, prompt)
        return NewsAi({a: One(a) for a in ai_choice.AGENTS}, choices, self.tally)


def test_round_keeps_the_values_it_started_with_and_translates_with_another_agent(db, tmp_path):  # noqa: F811
    """회차 도중 바꿔도 그 회차는 번역까지 시작할 때 값으로, 다음 회차부터 새 값으로. 번역만 다른 에이전트."""
    path = tmp_path / "ai.json"
    ai_choice.update(path, "translate", {"agent": "kimi", "model": "kimi-code/k3", "effort": "low"})
    a = Agents()
    ai = a.ai(ai_choice.resolve_all(ai_choice.load(path), MODELS))
    real = ai.ask

    def ask(stage, system, prompt):
        if stage == "rank":
            ai_choice.update(path, None, ai_choice.fresh("codex"))
            ai_choice.update(path, "translate", None)
        return real(stage, system, prompt)
    ai.ask = ask
    run = Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), ai, now=T0).run(T0 + timedelta(minutes=10))
    assert run.status == "ok", run.error
    assert {(s, g, m, e) for s, g, m, e in a.calls} == {("cluster", "claude", "haiku", ""), ("rank", "claude", "sonnet", ""),
                                                        ("write", "claude", "sonnet", ""), ("translate", "kimi", "kimi-code/k3", "low")}
    assert run.stats["ai"] == {"cluster": {"agent": "claude", "model": "haiku", "effort": ""}, "rank": {"agent": "claude", "model": "sonnet", "effort": ""},
                               "write": {"agent": "claude", "model": "sonnet", "effort": ""},
                               "translate": {"agent": "kimi", "model": "kimi-code/k3", "effort": "low"}}
    assert "ai_cost_usd" not in run.stats and "fail" not in run.stats
    assert {v["agent"] for v in ai_choice.resolve_all(ai_choice.load(path), MODELS).values()} == {"codex"}  # 다음 회차


def test_scheduler_reads_choice_when_the_round_starts(db):  # noqa: F811
    sched = NewsScheduler(db.settings, db)
    path = ai_choice.ai_path(db.settings)
    assert path.parent == sched.path.parent and path.name == "ai.json"
    assert {v["agent"] for v in sched._pipeline(cfg_with(SOURCES)).ai.choices.values()} == {"claude"} and not path.exists()
    ai_choice.update(path, "rank", ai_choice.fresh("grok"))
    assert sched._pipeline(cfg_with(SOURCES)).ai.choices["rank"] == {"agent": "grok", "model": "", "effort": "low"}


def test_failed_round_keeps_agent_and_cause(db):  # noqa: F811
    a = Agents({("rank", "codex"): AiError("rank: You've hit your usage limit", why="limit", agent="codex")})
    choices = ai_choice.resolve_all({"all": ai_choice.fresh("codex"), "stages": {}}, MODELS)
    run = Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), a.ai(choices), now=T0).run(T0 + timedelta(minutes=10))
    assert (run.status, run.error_kind) == ("failed", "limit") and run.stats["fail"] == {"agent": "codex", "why": "limit"}
    assert run.stats["ai"]["cluster"]["agent"] == "codex" and "resets_at" not in run.stats  # 풀리는 시각은 Claude만 — 다시 만들지 않는다
    assert news_feed.fail_text(run) == "Codex 한도로 못 만들었어요"


@pytest.mark.parametrize("answer, got", [
    ({"groups": [{"lead": 1}]}, [{"lead": 1}]),
    ({"answer": {"groups": [{"lead": 1}]}}, [{"lead": 1}]),
    ([{"lead": 1}, {"lead": 2}], [{"lead": 1}, {"lead": 2}]),  # OpenRouter deepseek 실측: 감싸지 않은 목록
    ([{"lead": 1}], [{"lead": 1}]),
    ([{"groups": [{"lead": 1}]}], [{"lead": 1}]),
    ({"reply_shape": [{"lead": 1}]}, [{"lead": 1}]),
    ({"groups": None}, []), ("글", []), (None, []),
])
def test_answer_shapes(answer, got):
    assert _unwrap(answer, "groups") == got


def test_answer_that_is_not_json_names_the_agent():
    class Bad:
        def ask(self, *a):
            raise AiError("AI 답이 JSON이 아닙니다: …")
    with pytest.raises(AiError) as e:
        NewsAi({"kimi": Bad()}, {"rank": ai_choice.fresh("kimi")}, Tally()).ask("rank", "s", "p")
    assert (e.value.agent, e.value.why) == ("kimi", "error")


@pytest.mark.parametrize("why,deferred", [("limit", True), ("model", True), ("credit", True), ("login", True), ("timeout", False), ("error", False)])
def test_translation_failure_not_the_articles_fault_is_deferred(db, why, deferred):  # noqa: F811
    a = Agents({("translate", "claude"): AiError("x", why=why, agent="claude")})
    run = Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), a.ai(ai_choice.resolve_all({"all": ai_choice.DEFAULT, "stages": {}}, MODELS)),
                   now=T0).run(T0 + timedelta(minutes=10))
    with db.open() as s:
        rows = list(s.scalars(select(NewsTranslation)))
    assert run.status == "ok" and bool(run.stats["translate"].get("deferred")) is deferred and bool(rows) is not deferred


# ---- 실패 글 ----


@pytest.mark.parametrize("stats,kind,text", [
    ({"fail": {"agent": "codex", "why": "limit"}}, "limit", "Codex 한도로 못 만들었어요"),
    ({"fail": {"agent": "grok", "why": "timeout"}}, "ai", "grok 시간 초과로 못 만들었어요"),
    ({"fail": {"agent": "kimi", "why": "model"}}, "ai", "Kimi Code에서 못 쓰는 모델이라 못 만들었어요"),
    ({"fail": {"agent": "openrouter", "why": "credit"}}, "ai", "OpenRouter 잔액이 모자라 못 만들었어요"),
    ({"fail": {"agent": "codex", "why": "login"}}, "ai", "Codex 로그인이 안 돼 못 만들었어요"),
    ({"fail": {"agent": "codex", "why": "error"}}, "ai", "Codex 오류로 못 만들었어요"),
    ({"fail": {"agent": "claude", "why": "limit"}}, "limit", "Claude 한도로 못 만들었어요"),
    ({}, "limit", "Claude 한도로 못 만들었어요"), (None, "limit", "Claude 한도로 못 만들었어요"),  # 안 적은 옛 회차
    ({}, "bug", "못 만들었어요"), ({}, "restart", "못 만들었어요"), (None, "ai", "못 만들었어요"), ({"fail": {"agent": "모름", "why": "x"}}, "ai", "못 만들었어요")])
def test_fail_words(env, stats, kind, text):  # noqa: F811
    run = NewsRun(error_kind=kind, stats=stats, error="비밀 원문 /Users/x sk-123")
    assert news_feed.fail_text(run) == text
    client, owner, db_, uid, data = _setup(env)
    with db_.open() as s:
        r = s.get(NewsRun, data["failed"])
        r.error_kind, r.stats, r.error = kind, stats, run.error
        s.commit()
    page = _screen(client, owner)
    notice = next(t for n in page["body"] for t in _texts(n) if " 회차를 " in t)
    assert notice.split(" 회차를 ", 1)[1] == f"{text} · 지난 회차를 보여 드려요"
    sheet_rows = [n.get("supporting") for n in walk(page["body"][0]["click"]) if n.get("type") == "list_item"]
    assert text in sheet_rows
    ai = _screen(client, owner, "news/ai")
    assert any(t.endswith(f"회차: {text}") for n in ai["body"] for t in _texts(n))
    assert "sk-123" not in json.dumps([page, ai])


# ---- 화면 ----


def _ai_env(env):  # noqa: F811
    client, owner, db_, uid, data = _setup(env)
    client.app.state.cc = FakeEngine()
    return client, owner, ai_choice.ai_path(client.app.state.settings), db_, data


def _rows(page):
    """전체 카드의 세 줄(에이전트·모델·노력) — 시트 안 줄은 빼고."""
    return page["body"][1]["children"]


def _sheets(node):
    return [c for n in walk(node) for c in (n.get("action"), n.get("click")) if isinstance(c, dict) and c.get("type") == "sheet"]


def _sheet(page, title, n=0):
    return [s for s in _sheets(page["body"]) if s["title"] == title][n]


def _calls(sheet_):
    return [n["action"] for n in walk(sheet_["body"]) if n.get("type") == "list_item" and (n.get("action") or {}).get("type") == "call"]


def _menu(client, headers):
    sheet_ = _screen(client, headers)["actions"][-1]["action"]
    return [n for n in sheet_["body"][0]["children"]]


def test_menu_line_owner_only_without_engine(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    client.app.state.cc.off = True  # 엔진이 꺼져도, 엔진에 묻지 않고 그린다
    saved, pick = _menu(client, owner)
    assert pick["headline"] == "기사 모음 AI" and pick["supporting"] == "Claude Code · 노력 기본 · 모델 기본"
    assert pick["action"] == {"type": "navigate", "route": "news/ai", "params": {}}
    assert not path.exists()
    ai_choice.update(path, None, {"agent": "codex", "model": "gpt-6-luna", "effort": "low"})
    ai_choice.update(path, "cluster", ai_choice.fresh("claude"))
    assert _menu(client, owner)[1]["supporting"] == "Codex · 노력 낮음 · 단계 1개 따로 · 모델 gpt-6-luna"
    # 긴 모델 이름은 맨 끝 — 두 줄에서 잘려도 단계는 보인다. OpenRouter엔 노력이 없다(DV-2166)
    ai_choice.update(path, None, {"agent": "openrouter", "model": "nousresearch/hermes-4-llama-3.1-405b-instruct-extended-preview", "effort": ""})
    line = _menu(client, owner)[1]["supporting"]
    assert line.startswith("OpenRouter · 단계 1개 따로 · 모델 hermes-4-llama") and "노력" not in line
    assert client.app.state.cc.calls == [] if hasattr(client.app.state.cc, "calls") else True


def test_family_sees_and_changes_nothing(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    client.patch("/api/admin/roles/crew", json={"permissions": ["home", "messages", "checklist", "news"]}, headers=owner)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    assert [n["headline"] for n in _menu(client, family)] == ["저장한 기사"]
    ui = {"X-Moonlet-UI": "32"}
    for route in ("news/ai", "news/ai/models"):
        assert client.post("/api/ui/screen", json={"route": route, "params": {}}, headers=family | ui).status_code == 400
    for route, name, args in (("news/ai", "agent", {"agent": "codex"}), ("news/ai", "model", {"model": "opus"}), ("news/ai", "effort", {"effort": "low"}),
                              ("news/ai", "same", {"st": "rank"}), ("news/ai/models", "pick", {"model": "a/b"}), ("news/ai/models", "search", {})):
        r = client.post("/api/ui/action", json={"route": route, "params": {}, "action": name, "args": args, "form": {}}, headers=family | ui)
        assert r.status_code == 400 and "집주인" in r.text, (route, name, r.text)
    assert not path.exists()


def test_screen_default(env):  # noqa: F811
    client, owner, path, db_, data = _ai_env(env)
    page = _screen(client, owner, "news/ai")
    assert page["title"] == "기사 모음 AI" and page["bg"] == "bg_grouped" and not _violations(page), _violations(page)
    assert [n["type"] for n in page["body"]] == ["section", "card", "section", "card", "text", "text"]
    agent, model, effort = page["body"][1]["children"]
    assert (agent["headline"], _texts(agent["trailing"])) == ("에이전트", ["Claude Code"])
    assert (model["headline"], model["supporting"]) == ("모델", "기본 · 묶기 haiku · 나머지 sonnet")
    assert (effort["headline"], _texts(effort["trailing"])) == ("노력", ["기본"])
    assert [(r["headline"], r["supporting"]) for r in page["body"][3]["children"]] == [
        (t, "전체와 같이") for t in ("묶기 · 점수", "순위", "카드 글", "번역")]
    assert page["body"][4]["text"].startswith("다음 회차(") and page["body"][4]["text"].endswith(":00)부터 적용돼요.")
    sheet_ = _sheet(page, "에이전트")
    assert [(n["headline"], n["supporting"]) for n in walk(sheet_["body"]) if n.get("type") == "list_item"] == [
        ("Claude Code", "구독"), ("Codex", "구독"), ("Kimi Code", "구독"), ("grok", "구독 · 노력 낮음·중간만"), ("OpenRouter", "쓴 만큼 요금이 따로 나가요")]
    assert [c.get("confirm") for c in _calls(sheet_)] == [None] * 4 + ["OpenRouter는 회차마다 쓴 만큼 요금이 따로 나가요. 기사 모음에 쓸까요?"]
    assert [c["args"]["model"] for c in _calls(_sheet(page, "모델"))] == ["", "fable", "opus", "sonnet", "haiku"]  # fable도(LEADER-1481)
    assert [c["args"]["effort"] for c in _calls(_sheet(page, "노력(생각 깊이)"))] == ["", "low", "medium", "high", "xhigh", "max"]  # ultracode 없음
    assert not path.exists()  # 화면을 열어도 파일을 만들지 않는다


def test_pick_agent_model_effort(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    ai_choice.update(path, None, {"agent": "claude", "model": "opus", "effort": "max"})
    toast, again = _act(client, owner, "agent", "news/ai", agent="codex", st="")
    assert toast["message"].startswith("다음 회차(") and toast["message"].endswith(":00)부터 Codex(으)로 해요") and again["type"] == "reload"
    assert ai_choice.load(path)["all"] == {"agent": "codex", "model": "", "effort": ""}  # 모델·노력은 그 에이전트 기본
    page = _screen(client, owner, "news/ai")
    assert _rows(page)[1]["supporting"] == "기본 · GPT-6.1-Sol"
    efforts = _calls(_sheet(page, "노력(생각 깊이)"))
    assert [c["args"]["effort"] for c in efforts] == ["", "low", "medium", "high", "xhigh", "max", "ultra"]  # 기본이 풀린 모델의 단계
    assert "지금 낮음 · 모델마다 정해진 기본값" in [n.get("supporting") for n in walk(_sheet(page, "노력(생각 깊이)")["body"])]
    _act(client, owner, "effort", "news/ai", effort="ultra", st="")
    _act(client, owner, "model", "news/ai", model="gpt-6-luna", st="")  # luna는 ultra를 안 받는다 → 노력 기본
    assert ai_choice.load(path)["all"] == {"agent": "codex", "model": "gpt-6-luna", "effort": ""}
    _act(client, owner, "effort", "news/ai", effort="medium", st="")
    _act(client, owner, "model", "news/ai", model="gpt-6.1-sol", st="")
    assert ai_choice.load(path)["all"]["effort"] == "medium"  # 받으면 그대로
    _act(client, owner, "agent", "news/ai", agent="codex", st="")  # 같은 것을 다시 골라도 그대로
    assert ai_choice.load(path)["all"]["model"] == "gpt-6.1-sol"
    _act(client, owner, "agent", "news/ai", agent="grok", st="")
    assert ai_choice.load(path)["all"] == {"agent": "grok", "model": "", "effort": "low"}
    page = _screen(client, owner, "news/ai")
    assert [c["args"]["effort"] for c in _calls(_sheet(page, "노력(생각 깊이)"))] == ["low", "medium"]  # 기본 줄 없음
    for name, args in (("agent", {"agent": "gemini"}), ("model", {"model": "nope"}), ("effort", {"effort": "high"}), ("agent", {"agent": "codex", "st": "x"}),
                       ("same", {"st": ""})):
        r = client.post("/api/ui/action", json={"route": "news/ai", "params": {}, "action": name, "args": {"st": "", **args}, "form": {}},
                        headers=owner | {"X-Moonlet-UI": "32"})
        assert r.status_code == 400, (name, args)
    assert ai_choice.load(path)["all"] == {"agent": "grok", "model": "", "effort": "low"}


def test_stage_takes_over_and_goes_back(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    _act(client, owner, "agent", "news/ai", agent="codex", st="")
    _act(client, owner, "model", "news/ai", model="gpt-6-luna", st="")
    _act(client, owner, "effort", "news/ai", effort="low", st="cluster")  # 전체의 지금 세 값을 옮겨 온 뒤 하나를 바꾼다
    assert ai_choice.load(path)["stages"] == {"cluster": {"agent": "codex", "model": "gpt-6-luna", "effort": "low"}}
    _act(client, owner, "agent", "news/ai", agent="kimi", st="")
    page = _screen(client, owner, "news/ai")
    stages = page["body"][3]["children"]
    assert [r["supporting"] for r in stages] == ["Codex · gpt-6-luna · 낮음", "전체와 같이", "전체와 같이", "전체와 같이"]
    sheet_ = stages[0]["action"]
    assert sheet_["title"] == "묶기 · 점수" and sheet_["body"][0]["children"][0]["headline"] == "전체와 같이"
    assert "trailing" not in sheet_["body"][0]["children"][0]  # 따로 정했으니 체크 없음
    assert [r["headline"] for r in sheet_["body"][1]["children"]] == ["에이전트", "모델", "노력"]
    assert stages[1]["action"]["body"][0]["children"][0]["trailing"]["type"] == "icon"  # 전체와 같이에 체크
    assert {c["args"]["st"] for s in _sheets(sheet_["body"]) for c in _calls(s)} == {"cluster"}
    effects = _act(client, owner, "same", "news/ai", st="cluster")
    assert effects[0]["message"].endswith("부터 묶기도 전체와 같이 해요") and ai_choice.load(path)["stages"] == {}


def test_kimi_efforts_come_from_its_config(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    cfg = client.app.state.settings.news_kimi_config
    import pathlib
    pathlib.Path(cfg).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(cfg).write_text('default_model = "kimi-code/kimi-for-coding"\n[providers.x]\napi_key = "비밀"\n[models."kimi-code/kimi-for-coding"]\n'
                                 'support_efforts = ["low", "high", "max"]\n[models."kimi-code/kimi-for-coding-highspeed"]\nmodel = "x"\n')
    _act(client, owner, "agent", "news/ai", agent="kimi", st="")
    page = _screen(client, owner, "news/ai")
    assert [c["args"]["effort"] for c in _calls(_sheet(page, "노력(생각 깊이)"))] == ["", "low", "high", "max"]
    _act(client, owner, "effort", "news/ai", effort="high", st="")
    _act(client, owner, "model", "news/ai", model="kimi-code/kimi-for-coding-highspeed", st="")
    assert ai_choice.load(path)["all"] == {"agent": "kimi", "model": "kimi-code/kimi-for-coding-highspeed", "effort": ""}
    page = _screen(client, owner, "news/ai")
    effort = _rows(page)[2]
    assert effort["supporting"] == "이 에이전트에서는 못 바꿔요" and "action" not in effort and _rows(page)[1]["supporting"] == "K2.7 Code Highspeed"
    assert "비밀" not in json.dumps(page, ensure_ascii=False)


def test_grok_models_from_cli(env, tmp_path):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    client.app.state.settings.news_grok_bin = script(tmp_path / "grok", "print('You are logged in.\\n\\nAvailable models:\\n  * grok-4.7 (default)\\n  - grok-4.5')")
    _act(client, owner, "agent", "news/ai", agent="grok", st="")
    page = _screen(client, owner, "news/ai")
    assert [c["args"]["model"] for c in _calls(_sheet(page, "모델"))] == ["", "grok-4.7", "grok-4.5"]
    _act(client, owner, "model", "news/ai", model="grok-4.5", st="")
    assert ai_choice.load(path)["all"] == {"agent": "grok", "model": "grok-4.5", "effort": "low"}
    screen_ai._grok.clear()
    client.app.state.settings.news_grok_bin = str(tmp_path / "없음")  # 못 받으면 기본만(고른 것은 그대로 보인다)
    assert [c["args"]["model"] for c in _calls(_sheet(_screen(client, owner, "news/ai"), "모델"))] == ["", "grok-4.5"]


def test_engine_off_still_shows_values(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    ai_choice.update(path, None, {"agent": "codex", "model": "gpt-6-luna", "effort": "low"})
    client.app.state.cc.off = True
    page = _screen(client, owner, "news/ai")
    agent, model, effort = _rows(page)[:3]
    assert model["supporting"] == "gpt-6-luna" and "action" not in model and "action" not in effort and _texts(effort["trailing"]) == ["낮음"]
    assert agent["action"]["type"] == "sheet" and page["body"][2]["text"] == "목록을 받지 못했어요. 잠시 뒤 다시 열어 주세요"
    r = client.post("/api/ui/action", json={"route": "news/ai", "params": {}, "action": "model", "args": {"st": "", "model": "gpt-6-luna"}, "form": {}},
                    headers=owner | {"X-Moonlet-UI": "32"})
    assert r.status_code == 400 and "목록을 받지 못했어요" in r.text
    _act(client, owner, "agent", "news/ai", agent="claude", st="")  # Claude는 목록이 화면에 있어 엔진 없이도 고른다
    assert len(_calls(_sheet(_screen(client, owner, "news/ai"), "모델"))) == 5


def test_openrouter_models_screen(env):  # noqa: F811
    client, owner, path, *_ = _ai_env(env)
    assert _texts(_screen(client, owner, "news/ai/models")["body"][0]) == [screen_ai.NOT_OPENROUTER]  # OpenRouter를 고르기 전
    r = client.post("/api/ui/action", json={"route": "news/ai/models", "params": {}, "action": "pick", "args": {"model": "a/b"}, "form": {}},
                    headers=owner | {"X-Moonlet-UI": "32"})
    assert r.status_code == 400 and not path.exists()
    _act(client, owner, "agent", "news/ai", agent="openrouter", st="write")
    page = _screen(client, owner, "news/ai")
    assert page["body"][3]["children"][2]["supporting"] == "OpenRouter · 모델 기본"
    rows = page["body"][3]["children"][2]["action"]["body"][1]["children"]
    assert rows[1]["action"] == {"type": "navigate", "route": "news/ai/models", "params": {"st": "write"}}
    assert rows[1]["supporting"] == "기본 · deepseek-chat" and rows[2]["supporting"] == "이 에이전트에서는 못 바꿔요"
    models = _screen(client, owner, "news/ai/models", st="write")
    texts = [t for n in models["body"] for t in _texts(n)]
    assert models["title"] == "모델 고르기" and texts[-1] == "고르면 다음 회차부터 이 모델로 해요. 쓴 만큼 요금이 나가요."
    assert not any("사진" in t or "턴" in t for t in texts)
    # 그리핀의 그 화면과 같은 그리기
    griffin = _screen(client, owner, "admin.cc/models", b="openrouter")
    assert [n["type"] for n in models["body"][:-1]] == [n["type"] for n in griffin["body"][:-1]]
    back, toast = _act(client, owner, "pick", "news/ai/models", params={"st": "write"}, model="openai/gpt-4o-mini")
    assert back["type"] == "back" and toast["message"].endswith("부터 gpt-4o-mini(으)로 해요")
    assert ai_choice.load(path)["stages"]["write"] == {"agent": "openrouter", "model": "openai/gpt-4o-mini", "effort": ""}
    _act(client, owner, "pick", "news/ai/models", params={"st": "write"}, model="deepseek/deepseek-chat")
    assert ai_choice.load(path)["stages"]["write"]["model"] == ""  # 기본 모델을 고르면 "기본"
    found = _act(client, owner, "search", "news/ai/models", params={"st": "write"}, form={"q": "gpt"})
    assert found == [{"type": "back"}, {"type": "navigate", "route": "news/ai/models", "params": {"st": "write", "q": "gpt"}}]
    client.app.state.cc.off = True
    assert _texts(_screen(client, owner, "news/ai/models", st="write")["body"][0]) == ["목록을 받지 못했어요. 잠시 뒤 다시 열어 주세요"]


def _finish(db_, run_id, **stats):
    with db_.open() as s:
        r = s.get(NewsRun, run_id)
        r.status, r.error, r.error_kind, r.stats = "ok", None, None, stats or None
        s.commit()


@pytest.mark.parametrize("stats,tail", [
    ({"seconds": 129.2, "ai": {"cluster": {"agent": "claude", "model": "claude-haiku-5-5", "effort": ""},
                               "rank": {"agent": "claude", "model": "claude-sonnet-5-5", "effort": ""}, "write": {"agent": "claude", "model": "sonnet", "effort": ""}}},
     "Claude Code · haiku·sonnet · 2분 9초"),
    ({"seconds": 41, "ai_cost_usd": 0.0312, "ai": {"cluster": {"agent": "openrouter", "model": "deepseek/deepseek-chat", "effort": ""},
                                                   "rank": {"agent": "codex", "model": "", "effort": "low"}}},
     "OpenRouter · deepseek-chat, Codex · 기본 · 41초 · 요금 $0.03"),
    ({"seconds": 129.2}, "2분 9초")])  # 값을 안 적은 옛 회차
def test_last_round_line(env, stats, tail):  # noqa: F811
    client, owner, path, db_, data = _ai_env(env)
    _finish(db_, data["failed"], **stats)
    line = _screen(client, owner, "news/ai")["body"][-1]["text"]
    assert line.startswith("지난 ") and line.split(" 회차: ")[1] == tail


def test_next_round_skips_the_one_already_started():
    cfg = {"slots": [7, 11, 15, 19, 23], "lead_minutes": 10}
    kst = screen_ai.KST
    assert screen_ai.next_round(cfg, datetime(2026, 11, 26, 18, 40, tzinfo=kst)) == "19:00"
    assert screen_ai.next_round(cfg, datetime(2026, 11, 26, 18, 55, tzinfo=kst)) == "23:00"  # 19:00 회차는 18:50에 시작했다
    assert screen_ai.next_round(cfg, datetime(2026, 11, 26, 23, 30, tzinfo=kst)) == "07:00"


def test_claude_default_words():
    assert screen_ai.claude_default(MODELS, None) == "묶기 haiku · 나머지 sonnet" and screen_ai.claude_default(MODELS, "cluster") == "haiku"
    assert screen_ai.claude_default({"cluster": "sonnet", "rank": "sonnet", "write": "sonnet"}, None) == "sonnet"
    assert screen_ai.claude_default({**MODELS, "translate": "opus"}, None) == "묶기 haiku · 번역 opus · 나머지 sonnet"


def test_usage_screen_says_who_collects_news(env, monkeypatch):  # noqa: F811
    from moonlet_server import agent_usage
    client, owner, path, *_ = _ai_env(env)
    quota = {k: agent_usage.quota(fail=agent_usage.OTHER) for k in ("claude", "codex", "kimi")}
    versions = {c.key: {"key": c.key, "name": c.name, "current": "1", "latest": "1", "state": "latest", "failed": None} for c in agent_usage.CLIS}
    monkeypatch.setattr(agent_usage, "read_all", lambda *a: {"quota": quota, "versions": versions})

    def lines():
        # 자동 실행 토큰 줄의 설명("브리핑·그리핀은 …", UX-386)은 기사 모음 줄이 아니라 뺀다
        return [[t for t in _texts(c) if "브리핑" in t and "그리핀" not in t]
                for c in _screen(client, owner, "admin.usage")["body"] if c["type"] == "card"]
    assert lines() == [["브리핑 기사 모음에 쓰는 중"], [], [], []]
    ai_choice.update(path, "cluster", ai_choice.fresh("codex"))
    ai_choice.update(path, "write", ai_choice.fresh("openrouter"))
    ai_choice.update(path, "translate", ai_choice.fresh("grok"))
    assert lines() == [["브리핑 기사 모음에 쓰는 중 · 순위"], ["브리핑 기사 모음에 쓰는 중 · 묶기"], [],
                       ["grok · 브리핑 기사 모음에 쓰는 중 · 번역", "OpenRouter · 브리핑 기사 모음에 쓰는 중 · 카드 글"]]


def test_nova_knows_what_ran_and_where_to_change(env):  # noqa: F811
    from moonlet_server import nova_packs
    client, owner, path, db_, data = _ai_env(env)
    used = {"cluster": {"agent": "kimi", "model": "kimi-code/k3", "effort": "low"}}
    _finish(db_, data["failed"], ai=used, ai_cost_usd=0.01)
    runs = news_feed.run_summaries(db_, 3)
    assert runs[0]["ai"] == used and runs[0]["ai_cost_usd"] == 0.01 and runs[1]["ai"] is None
    assert "브리핑 ⋮의 '기사 모음 AI'" in nova_packs.NEWS_PROMPT and nova_packs.NEWS_TOOLS == ("mcp__moonlet_news__update_config",)
