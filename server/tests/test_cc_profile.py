"""에이전트 프로필(집주인 지시 LEADER-935)로 옮겨도 그리핀·노바·tf 모듈 대화가 받는 실행 꼴이 그대로인지 고정한다(UP-64 — 그리핀 회귀 금지).

`profile_before.json`은 프로필로 옮기기 **전** 코드(origin/main 9ba6c2a)로 이 시험을 처음 돌려 기록한 값이다.
argv(플래그·순서·MCP 설정·허용 도구·모델·노력·이어 가기)·하네스 검사 결과·턴 env 이름을 그대로 맞댄다.
뒤에 일부러 바꾼 것: 모델을 안 고른 그리핀의 이어 가기·갈라 내기에 `--model default`(DV-22220).
맥락 글(--append-system-prompt·백엔드 rules)만 `<맥락>`으로 바꿔 두고 따로 본다 — 공통 맥락 층을 새로 쌓아서 글이 달라지는 것이 의도다.
"""

import json
import os
import sys
from pathlib import Path

import pytest

from moonlet_server.ccengine import runner, worker
from moonlet_server.ccengine.backends import BACKENDS
from moonlet_server.ccengine.errors import EngineError
from test_ccengine import EngineRunner, cfg, eng, fake_calls, git_repo, repo  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine, _sess

BEFORE = Path(__file__).with_name("profile_before.json")
CTX = "<맥락>"


def _norm(v, tmp: Path, contexts: list[str]):
    """경로·파이썬 위치를 이름표로, 맥락 글을 <맥락>으로."""
    if isinstance(v, dict):
        return {k: _norm(x, tmp, contexts) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_norm(x, tmp, contexts) for x in v]
    if isinstance(v, str):
        for c in sorted((c for c in contexts if c), key=len, reverse=True):
            v = v.replace(c, CTX).replace(json.dumps(c, ensure_ascii=False)[1:-1], CTX)  # Codex는 -c 값 안에 따옴표로 싣는다
        return (v.replace(str(tmp), "<tmp>").replace(str(worker.PACKAGE_DIR), "<pkg>").replace(str(runner.SERVER_DIR), "<server>")
                .replace(sys.executable, "<py>"))
    return v


def _ctx_of(argv: list[str]) -> str:
    return argv[argv.index("--append-system-prompt") + 1]


def _harness(home: Path, tools, model="opus", prompt="DV 플레이북"):
    return {"prompt": prompt, "model": model, "cwd": str(home), "tools": list(tools)}


def _snapshot(cfg, tmp: Path, monkeypatch) -> tuple[dict, list[str]]:  # noqa: F811
    monkeypatch.delenv("MOONLET_CC_MCP_CONFIG", raising=False)
    e = _bare_engine(cfg)
    e.cfg.data_dir.mkdir(parents=True, exist_ok=True)
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    out: dict = {}
    contexts: list[str] = []

    def griffin(name, s, resume=False, fork=None):
        argv = e._argv(s, resume, fork)
        contexts.append(_ctx_of(argv))
        out[name] = argv

    griffin("griffin_default", _sess())
    griffin("griffin_resume", _sess(), resume=True)
    griffin("griffin_model_effort", _sess(model="claude-opus-5", effort="high"))
    griffin("griffin_ultracode", _sess(effort="ultracode"))
    griffin("griffin_folder", _sess(workspace="folder"))
    griffin("griffin_fork", _sess(), fork=("cid-1", "uuid-1"))
    e.uploads_dir(1).mkdir(parents=True, exist_ok=True)
    griffin("griffin_uploads", _sess())

    # 하네스 소속: 검사 결과와 argv
    nova_tools = ("Read", *runner.NOVA_TOOLS)
    for name, scope, tools in (("tf_module", "tf_module", ("Read", "Glob", "Grep")), ("nova", "nova", nova_tools)):
        h = e._check_harness(_harness(home, tools), scope)
        out[f"{name}_harness"] = h
        contexts.append(h["prompt"])  # 하네스 프롬프트도 맥락 글이다(앞 코드에선 그대로 argv 맥락이었다)
        for resume in (False, True):
            argv = e._read_argv({"claude_name": "moonlet-9", "scope": scope}, h, resume)
            contexts.append(_ctx_of(argv))
            out[f"{name}_argv_{'resume' if resume else 'new'}"] = argv
        out[f"{name}_no_model"] = e._read_argv({"claude_name": "moonlet-9", "scope": scope}, {**h, "model": None}, False)

    refused = {}
    for name, scope, tools in (("tf_bash", "tf_module", ("Read", "Bash")), ("tf_nova_tool", "tf_module", nova_tools),
                               ("tf_tf_tool", "tf_module", ("Read", runner.TF_TOOLS[0])),
                               ("nova_tf_tool", "nova", ("Read", runner.TF_TOOLS[0]))):
        # 빈 도구(nova_empty)는 #772부터 받는다 — test_cc_nova_tf.py의 도구 없는 하네스 시험이 본다.
        # nova_tf_tool은 LEADER-1176부터 받는다(노바면 대상 무관 tf) — 기준 파일의 그 칸을 null로 고쳤다
        try:
            e._check_harness(_harness(home, tools), scope)
            refused[name] = None
        except EngineError as err:
            refused[name] = [err.code, err.detail]
    out["harness_refused"] = refused

    # 사용자 덮어쓰기(context·skills·plugins·mcp·env)
    w = cfg.worker
    (w / "skills/my-skill").mkdir(parents=True)
    (w / "skills/my-skill/SKILL.md").write_text("---\nname: my-skill\n---\n")
    (w / "plugins/b-plugin/.claude-plugin").mkdir(parents=True)
    (w / "plugins/b-plugin/.claude-plugin/plugin.json").write_text('{"name": "b"}')
    (w / "mcp").mkdir()
    (w / "mcp/a.json").write_text('{"mcpServers": {}}')
    (w / "context.md").write_text("사용자 규칙 하나")
    monkeypatch.setenv("MOONLET_CC_MCP_CONFIG", os.pathsep.join(["/x/one.json"]))
    griffin("griffin_overlay", _sess())
    # 하네스 소속은 사용자 덮어쓰기를 받지 않는다(격리)
    h = e._check_harness(_harness(home, nova_tools), "nova")
    argv = e._read_argv({"claude_name": "moonlet-9", "scope": "nova"}, h, False)
    contexts.append(_ctx_of(argv))
    out["nova_with_user_overlay"] = argv

    # 그리핀의 다른 백엔드: 같은 맥락·MCP·스킬을 받는다(DV-618)
    for name in ("codex", "grok", "kimi", "opencode"):
        contexts.append(BACKENDS[name].rules(e))
    codex = BACKENDS["codex"].argv(e, "p", None, {"model": "gpt-5", "effort": "high"})
    out["codex_argv"] = codex[codex.index("exec"):]  # 앞은 이 맥의 codex 실행 파일 위치
    out["grok_files"] = BACKENDS["grok"].files(e)
    out["kimi_files"] = BACKENDS["kimi"].files(e)
    out["mcp_servers"] = runner.mcp_servers()
    return out, contexts


def test_profile_keeps_run_shape(cfg, tmp_path, monkeypatch):  # noqa: F811
    snap, contexts = _snapshot(cfg, tmp_path, monkeypatch)
    got = _norm(snap, tmp_path, contexts)
    if not BEFORE.exists():  # 프로필로 옮기기 전 코드에서 한 번만 기록한다
        BEFORE.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n")
        pytest.skip("기준을 기록했어요 — 프로필 코드에서 다시 돌려요")
    want = json.loads(BEFORE.read_text())
    assert sorted(got) == sorted(want)
    for k in want:
        assert got[k] == want[k], k


def test_context_layers(cfg, tmp_path):  # noqa: F811
    """맥락 층: 공통 → 프로필 → 사용자. 그리핀(모든 백엔드)은 셋 다, 하네스 소속은 공통 + 하네스 프롬프트(사용자 층 없음)."""
    from moonlet_server.ccengine import profile
    e = _bare_engine(cfg)
    common = profile.common(profile.PROFILES["griffin"])  # 그리핀: 답 꾸미기는 스킬 안내 한 줄(LEADER-1364)
    harness = profile.common(profile.PROFILES["nova"])  # 스킬 없는 소속: 답 꾸미기 규격 전문
    package = (worker.PACKAGE_DIR / "context.md").read_text().strip()
    assert common and "Moonlet" in common and "마크다운" in common
    assert harness == profile.common(profile.PROFILES["tf_module"]) == f"{profile.COMMON.read_text().strip()}\n\n{profile.ui_spec()}"
    (cfg.worker).mkdir(parents=True, exist_ok=True)
    (cfg.worker / "context.md").write_text("사용자 규칙 하나\n")
    griffin = f"{common}\n\n{package}\n\n사용자 규칙 하나"
    assert _ctx_of(e._argv(_sess(), False)) == griffin
    assert _ctx_of(e._argv(_sess(workspace="folder"), False)) == f"{griffin}\n\n{runner.FOLDER_NOTE}"
    for name in ("codex", "grok", "kimi", "opencode"):  # 그리핀의 다른 백엔드도 같은 층 + 그 백엔드 안내
        assert BACKENDS[name].rules(e).startswith(griffin + "\n\n"), name
    home = tmp_path / "home"
    home.mkdir()
    for scope, tools in (("tf_module", ("Read",)), ("nova", ("Read", *runner.NOVA_TOOLS))):
        h = e._check_harness(_harness(home, tools, prompt="DV 플레이북\n"), scope)
        assert _ctx_of(e._read_argv({"claude_name": "m", "scope": scope}, h, False)) == f"{harness}\n\nDV 플레이북", scope
    # 그리핀 안내는 공통 층과 겹치지 않는다(옮긴 문장이 두 번 들어가지 않게)
    assert "마크다운" not in package and "그리핀" in package


def test_owner_common_layer(cfg, tmp_path):  # noqa: F811
    """집주인 공통 층(`<worker>/common.md`, LEADER-949): 패키지 공통 층 바로 뒤에 모든 프로필·모든 백엔드에 붙는다.
    없거나 비면 건너뛰고, 고치면 다음 턴부터 바뀐다(매 턴 새로 읽음)."""
    from moonlet_server.ccengine import profile
    e = _bare_engine(cfg)
    gcommon = profile.common(profile.PROFILES["griffin"])
    hcommon = profile.common(profile.PROFILES["nova"])

    def common_of(k: str) -> str:  # 그리핀(다섯 백엔드)은 스킬 안내, 하네스 소속은 규격 전문(LEADER-1364)
        return gcommon if k.startswith("griffin") else hcommon
    package = (worker.PACKAGE_DIR / "context.md").read_text().strip()
    cfg.worker.mkdir(parents=True, exist_ok=True)
    (cfg.worker / "context.md").write_text("사용자 규칙 하나\n")
    home = tmp_path / "home"
    home.mkdir()
    owner = cfg.worker / "common.md"
    nova_tools = ("Read", *runner.NOVA_TOOLS)

    def contexts() -> dict[str, str]:
        out = {"griffin": _ctx_of(e._argv(_sess(), False))}
        for name in ("codex", "grok", "kimi", "opencode"):
            out[f"griffin_{name}"] = BACKENDS[name].rules(e)
        for scope, tools in (("tf_module", ("Read",)), ("nova", nova_tools)):
            h = e._check_harness(_harness(home, tools, prompt="DV 플레이북\n"), scope)
            out[scope] = _ctx_of(e._read_argv({"claude_name": "m", "scope": scope}, h, False))
        h = e._check_harness(_harness(home, nova_tools, prompt="DV 플레이북\n"), "nova")
        p = profile.of("nova").with_harness(h, {})
        for name in ("codex", "grok", "kimi", "opencode"):  # 노바의 다른 백엔드
            out[f"nova_{name}"] = BACKENDS[name].nova_rules(e, p)
        return out

    without = contexts()  # 파일 없음 → 층 없음
    assert without["griffin"] == f"{gcommon}\n\n{package}\n\n사용자 규칙 하나"
    assert without["tf_module"] == without["nova"] == f"{hcommon}\n\nDV 플레이북"
    owner.write_text("  \n")  # 비어 있음 → 층 없음
    assert contexts() == without
    owner.write_text("존댓말로 답한다.\n")
    with_owner = contexts()
    for k, ctx in with_owner.items():  # 모든 프로필·백엔드: 패키지 공통 층 바로 뒤
        c = common_of(k)
        assert ctx.startswith(f"{c}\n\n존댓말로 답한다.\n\n"), k
        assert ctx == without[k].replace(f"{c}\n\n", f"{c}\n\n존댓말로 답한다.\n\n", 1), k
    owner.write_text("반말로 답한다.\n")  # 고치면 다음 턴부터
    assert all(c.startswith(f"{common_of(k)}\n\n반말로 답한다.\n\n") and "존댓말" not in c for k, c in contexts().items())
    owner.unlink()
    assert contexts() == without


def test_profile_table():
    """프로필 칸 값 — 결과·PR의 '누가 무엇을 받나' 표와 같다."""
    from moonlet_server.ccengine import profile
    g, t, n = (profile.PROFILES[k] for k in ("griffin", "tf_module", "nova"))
    assert (g.mcp, g.user_mcp, g.skills, g.permission, g.backends, g.isolated) == (
        ("moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"), True, ("package", "user"), "acceptEdits", None, False)
    assert (t.mcp, t.tool_limit, t.permission, t.backends, t.isolated, t.env) == (
        ("moonlet_ui",), runner.READ_TOOLS, "dontAsk", ("claude",), True, ())  # 답 꾸미기 검사는 엔진이 더한다(LEADER-1014)
    # 노바(LEADER-934): tf 서버·창구 env는 칸에 있되 tf 도구를 실은 턴(그리핀 팩)에만 붙는다. 모델·노력은 대화에서 고른다
    assert (n.mcp, n.tool_limit, n.isolated, n.env, n.switchable, n.backends) == (
        ("moonlet_nova", "moonlet_tf", "moonlet_news", "moonlet_calc", "moonlet_stock", "moonlet_rp", "moonlet_share", "moonlet_people",
         "moonlet_cooking", "moonlet_files", "moonlet_ui"),
        runner.READ_TOOLS + runner.NOVA_TOOLS, True, runner.MCP_ENV, True,
        ("claude", "codex", "grok", "kimi", "opencode"))  # 도구 제한을 실행 전에 지키는 꼴을 잰 것만(#733)
    assert not t.switchable
    assert profile.of("모르는 소속").tool_limit == runner.READ_TOOLS  # 모르는 소속도 읽기 전용
    # tf 도구·파일 보내기 한도: 노바면 대상 무관(LEADER-1176·1304) · tf 모듈 대화·모르는 소속은 안 됨
    nt = runner.TF_TOOLS + profile.SHARE_TOOLS
    assert n.limit("nova", "admin.cc") == runner.READ_TOOLS + runner.NOVA_TOOLS + nt
    assert n.limit("nova", "home.photos") == runner.READ_TOOLS + runner.NOVA_TOOLS + nt
    assert t.limit("tf_module", "admin.cc") == runner.READ_TOOLS
    assert [profile.tf_allowed(*x) for x in (("griffin", ""), (None, None), ("nova", "admin.cc"), ("nova", "home.photos"),
                                             ("nova", "stock:005930"), ("nova", "calc:loan"), ("nova", "news.article:1:u1"),
                                             ("tf_module", "moonlet:/DV"), ("모름", "admin.cc"))] == [True, True, True, True, True, True, True, False, False]
    # 브리핑 ③ PR-6: 브리핑 홈(news)은 tf 창구 + 구성 쓰기, 기사 토론은 tf 창구만(구성 쓰기 없음)
    assert n.limit("nova", "news") == runner.READ_TOOLS + runner.NOVA_TOOLS + nt + profile.NEWS_TOOLS
    assert n.limit("nova", "news.article:1:u1") == runner.READ_TOOLS + runner.NOVA_TOOLS + nt
    assert [profile.news_allowed(*x) for x in (("nova", "news"), ("nova", "news.article:1:u1"), ("nova", "admin.cc"),
                                               ("griffin", "news"), (None, None), ("tf_module", "news"))] == [
        True, False, False, False, False, False]
    # 부동산 계산기(LEADER-1047): `calc`·`calc:<slug>`만 계산 도구
    assert n.limit("nova", "calc:loan") == runner.READ_TOOLS + runner.NOVA_TOOLS + nt + profile.CALC_TOOLS
    assert [profile.calc_allowed(*x) for x in (("nova", "calc"), ("nova", "calc:loan"), ("nova", "calc:a:b"), ("nova", "calc:"),
                                               ("griffin", "calc"), ("nova", "news"))] == [True, True, False, False, False, False]


def test_env_names_per_profile(eng, repo, tmp_path, monkeypatch):  # noqa: F811
    """턴 env: 그리핀은 엔진 창구 7개를 받고 물려받은 TF_*도 그대로, 하네스 소속은 MOONLET_CC_*·TF_*를 하나도 받지 않는다."""
    for k in [k for k in os.environ if k.startswith(("MOONLET_CC_", "TF_"))]:  # 이 시험을 도는 실행이 물려받은 값은 뺀다
        monkeypatch.delenv(k)
    monkeypatch.setenv("TF_TICKET", "DV-1")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    home = tmp_path / "home"
    home.mkdir()
    nid = eng.post("/v1/sessions", {"text": "안녕", "scope": "nova", "target": "admin.cc",
                                    "harness": _harness(home, ("Read", *runner.NOVA_TOOLS))})["session"]["id"]
    eng.wait_idle(nid)
    g, n = fake_calls(tmp_path)
    pick = lambda env: sorted(k for k in env if k.startswith(("MOONLET_CC_", "TF_")))  # noqa: E731
    assert pick(g["env"]) == ["MOONLET_CC_HOOK_TOKEN", "MOONLET_CC_PROTECTED", "MOONLET_CC_SESSION", "MOONLET_CC_TF_GUARD",
                              "MOONLET_CC_TOOL", "MOONLET_CC_TURN", "MOONLET_CC_URL", "TF_TICKET"]
    assert pick(n["env"]) == []
