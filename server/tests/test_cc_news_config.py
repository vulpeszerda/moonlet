"""브리핑 ③ PR-6(집주인 지시 LEADER-987, 설계 AR-52 4절): 노바 브리핑 홈의 구성 쓰기 도구 — 엔진 쪽 권한 경계.

- 하네스: 구성 쓰기(NEWS_TOOLS)는 소속 nova + 대상 정확히 `news`만. 그리핀 팩·기사 토론(`news.article:…`)·tf 모듈 대화가 실으면 bad_harness.
- 턴: 브리핑 홈 턴은 `moonlet_tf`·`moonlet_news` MCP 파일과 창구 env를 받는다. 격리는 그대로.
- `/v1/hook/news`: ① 세션이 (nova, news)인가 ② owner_said가 최근 집주인 메시지 3개 안에 있나 ③ 칸·값 범위.
  통과하면 config.json 원자적 쓰기 + config-log.jsonl 한 줄. 하나라도 틀리면 파일을 안 건드린다.
"""

import json
from types import SimpleNamespace

import httpx
import pytest

from moonlet_server.ccengine import news_mcp, newsconf, profile, runner
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.news import config as server_config
from test_ccengine import HOOK, EngineRunner, cfg, eng, fake_calls, repo  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine

NEWS_PACK = (*profile.NEWS_TOOLS, *profile.TF_TOOLS)  # 서버 news 팩이 싣는 도구(test_news_nova가 서버 쪽을 맞댄다)


def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def _all(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def test_news_tool_only_for_nova_news_target(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    assert e._check_harness(_h(home, NEWS_PACK), "nova", "news")["tools"] == list(NEWS_PACK)
    tool = profile.NEWS_TOOLS[0]
    for scope, target in (("nova", "admin.cc"), ("nova", "news.article:12:u1"), ("nova", "news:x"), ("nova", "newsx"),
                          ("nova", ""), ("tf_module", "moonlet:/DV"), ("tf_module", "news"), ("모름", "news")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, ("Read", tool)), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    # 그리핀 팩·tf 모듈 대화의 한도는 그대로다
    assert profile.of("nova").limit("nova", "admin.cc") == runner.READ_TOOLS + runner.NOVA_TOOLS + runner.TF_TOOLS + profile.SHARE_TOOLS
    assert profile.of("tf_module").limit("tf_module", "moonlet:/DV") == runner.READ_TOOLS
    # 브리핑 홈도 셸·쓰기 도구는 못 싣는다
    for bad in ("Bash", "Write", "Edit", "mcp__moonlet__ask_choice"):
        with pytest.raises(EngineError):
            e._check_harness(_h(home, (*NEWS_PACK, bad)), "nova", "news")


def test_news_turn_argv_adds_news_server_keeps_isolation(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    e.cfg.data_dir.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "home"
    home.mkdir()
    h = e._check_harness(_h(home, NEWS_PACK), "nova", "news")
    argv = e._read_argv({"claude_name": "moonlet-9", "scope": "nova", "model": None, "effort": None}, h, False)
    assert _all(argv, "--mcp-config") == [str(e.tf_mcp_file), str(e.news_mcp_file), str(e.ui_mcp_file)]
    for flag in ("--strict-mcp-config", "--restricted", "--disable-slash-commands"):
        assert flag in argv
    assert _all(argv, "--tools") == [""] and _all(argv, "--permission-mode") == ["dontAsk"]
    assert _all(argv, "--allowedTools") == [",".join(NEWS_PACK + profile.UI_TOOLS)]
    p = profile.of("nova").with_harness(h, {})
    assert p.env == runner.MCP_ENV  # 창구 env를 받는다(훅 API에 닿아야 한다)
    # 도구 없는 기사 토론 하네스 꼴(읽기만)은 창구 env·창구 서버를 받지 않는다(답 꾸미기 검사만 — 읽기만, LEADER-1014)
    read = profile.of("nova").with_harness(e._check_harness(_h(home, ("Read",)), "nova", "news.article:1:u1"), {})
    assert (read.env, read.servers()) == ((), ("moonlet_ui",))
    servers = e.engine_servers(("moonlet_news",))
    assert servers["moonlet_news"]["args"] == ["-m", "moonlet_server.ccengine.news_mcp"]


def _engine(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    cfg.news_dir.mkdir(parents=True, exist_ok=True)
    server_config.save_config(cfg.news_dir / "config.json", server_config.load_config(cfg.news_dir / "config.json"))
    return e


def _session(e, target="news", scope="nova", said=("브리핑 좀 바꾸자", "AI 탈락선을 6으로 올리는 안 어때?", "좋아 그렇게 해")):
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope=scope, target=target)["id"]
    for t in said:
        e.store.add_event(sid, None, "user", {"text": t})
    return sid


def _cfg(cfg):  # noqa: F811
    return json.loads((cfg.news_dir / "config.json").read_text())


def _log(cfg):  # noqa: F811
    f = cfg.news_dir / "config-log.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def test_hook_writes_config_and_log_when_owner_confirmed(cfg, tmp_path):  # noqa: F811
    e = _engine(cfg, tmp_path)
    sid = _session(e)
    changes = [{"field": "min_score", "value": 6}, {"field": "sources.mt.enabled", "value": False},
               {"field": "perspectives.ai.weight", "value": 1.3}, {"field": "slots", "value": [23, 7, 12]},
               {"field": "excluded_topics", "value": ["연예"]},
               {"field": "sources.theinfo", "value": {"name": "The Information", "perspective": "ai",
                                                      "url": "https://www.theinformation.com/feed", "trust": 0.3}}]
    got = newsconf.update(e, sid, 1, "update_config", {"changes": changes, "owner_said": "좋아  그렇게 해"})
    assert got["ok"] is True, got
    c = _cfg(cfg)
    assert (c["min_score"], c["perspectives"]["ai"]["weight"], c["slots"], c["excluded_topics"]) == (6.0, 1.3, [7, 12, 23], ["연예"])
    assert next(s for s in c["sources"] if s["id"] == "mt")["enabled"] is False
    assert c["sources"][-1] == {"id": "theinfo", "name": "The Information", "perspective": "ai",
                                "url": "https://www.theinformation.com/feed", "kind": "rss", "trust": 0.3, "enabled": True}
    # 그 밖의 칸은 그대로
    assert c["per_perspective"] == server_config.DEFAULT_CONFIG["per_perspective"]
    assert c["perspectives"]["ai"]["anchor"] == server_config.DEFAULT_CONFIG["perspectives"]["ai"]["anchor"]
    # 서버가 다음 회차에 그대로 읽는다
    assert server_config.load_config(cfg.news_dir / "config.json")["min_score"] == 6.0
    (line,) = _log(cfg)
    assert (line["session"], line["turn"], line["owner_said"]) == (sid, 1, "좋아 그렇게 해")
    assert line["changes"][0] == {"field": "min_score", "before": 5.0, "after": 6.0}
    assert line["changes"][1] == {"field": "sources.mt.enabled", "before": True, "after": False}
    assert line["changes"][5]["before"] is None
    assert sorted(p.name for p in cfg.news_dir.iterdir()) == ["config-log.jsonl", "config.json"]  # 임시 파일이 남지 않는다


def test_hook_refuses_made_up_or_old_owner_said(cfg, tmp_path):  # noqa: F811
    e = _engine(cfg, tmp_path)
    before = (cfg.news_dir / "config.json").read_text()
    sid = _session(e, said=("그렇게 해", "아니 잠깐", "다른 얘기 하자", "출처 목록 보여 줘"))
    ch = [{"field": "min_score", "value": 6}]
    for said in ("그렇게 해",  # 4번째 앞 — 최근 3개 밖
                 "응 바꿔",  # 집주인이 한 적 없는 말
                 "", "   ",
                 "아"):  # 한 글자는 메시지 전체일 때만("아니 잠깐" 안의 글자로 확인을 지어내지 못한다)
        got = newsconf.update(e, sid, 1, "update_config", {"changes": ch, "owner_said": said})
        assert got["ok"] is False and "owner_said" in got["error"], said
    assert (cfg.news_dir / "config.json").read_text() == before and _log(cfg) == []
    one = _session(e, said=("응",))
    assert newsconf.update(e, one, 1, "update_config", {"changes": ch, "owner_said": "응"})["ok"] is True


def test_hook_refuses_other_sessions(cfg, tmp_path):  # noqa: F811
    e = _engine(cfg, tmp_path)
    before = (cfg.news_dir / "config.json").read_text()
    args = {"changes": [{"field": "min_score", "value": 6}], "owner_said": "좋아 그렇게 해"}
    for scope, target in (("nova", "admin.cc"), ("nova", "news.article:3:u1"), ("tf_module", "moonlet:/DV"), ("griffin", "")):
        sid = _session(e, target=target, scope=scope)
        assert newsconf.update(e, sid, 1, "update_config", args) == {"ok": False, "error": "이 대화는 브리핑 구성을 바꿀 수 없다"}
    assert (cfg.news_dir / "config.json").read_text() == before and _log(cfg) == []


@pytest.mark.parametrize("change", [
    {"field": "min_score", "value": 11}, {"field": "min_score", "value": "6"}, {"field": "min_score", "value": True},
    {"field": "per_perspective", "value": 2.5}, {"field": "total", "value": 0},
    {"field": "slots", "value": [7, 7]}, {"field": "slots", "value": [24]}, {"field": "slots", "value": []},
    {"field": "perspectives.ai.weight", "value": 5}, {"field": "perspectives.sports.weight", "value": 1},
    {"field": "perspectives.ai.label", "value": "인공지능"},  # 구성 칸 목록에 없는 칸
    {"field": "sources.mt.trust", "value": 0.9}, {"field": "sources.mt.enabled", "value": "false"},
    {"field": "sources.mt.kind", "value": "anthropic"}, {"field": "sources.nope.enabled", "value": True},
    {"field": "sources.mt.url", "value": "file:///etc/passwd"}, {"field": "sources.mt", "value": {"name": "x"}},
    {"field": "sources.New-One", "value": {"name": "x", "perspective": "ai", "url": "https://x.example/rss"}},
    {"field": "sources.newone", "value": {"name": "x", "perspective": "ai", "url": "https://x.example/rss", "kind": "anthropic"}},
    {"field": "models.rank", "value": "opus"}, {"field": "lead_minutes", "value": 0}, {"field": "", "value": 1},
])
def test_hook_refuses_out_of_range_and_changes_nothing(cfg, tmp_path, change):  # noqa: F811
    e = _engine(cfg, tmp_path)
    before = (cfg.news_dir / "config.json").read_text()
    sid = _session(e)
    # 맞는 줄이 앞에 있어도 틀린 줄이 하나 있으면 아무것도 안 바꾼다
    got = newsconf.update(e, sid, 1, "update_config", {"changes": [{"field": "total", "value": 50}, change],
                                                      "owner_said": "좋아 그렇게 해"})
    assert got["ok"] is False and got["error"].startswith("바꾸지 않았다"), got
    assert (cfg.news_dir / "config.json").read_text() == before and _log(cfg) == []


def test_hook_changes_real_estate_on_old_config(cfg, tmp_path):  # noqa: F811
    """LEADER-999: 옛 운영 파일(부동산 없음)도 서버가 한 번 읽은 뒤면 노바가 부동산 weight·출처를 바꿀 수 있다."""
    e = _engine(cfg, tmp_path)
    path = cfg.news_dir / "config.json"
    old = _cfg(cfg)
    del old["perspectives"]["real_estate"]
    old["sources"] = [s for s in old["sources"] if s["perspective"] != "real_estate"]
    path.write_text(json.dumps(old, ensure_ascii=False))
    sid = _session(e, said=("부동산 가중치 1.2로", "땅집고는 꺼 줘", "좋아 그렇게 해"))
    args = {"changes": [{"field": "perspectives.real_estate.weight", "value": 1.2}], "owner_said": "좋아 그렇게 해"}
    assert "없는 관점" in newsconf.update(e, sid, 1, "update_config", args)["error"]  # 서버가 읽기 전
    server_config.load_config(path)  # 서버 회차·화면이 읽으면 빠진 기본 관점·출처를 덧붙여 둔다
    args["changes"].append({"field": "sources.gn_ddangzipgo.enabled", "value": False})
    assert newsconf.update(e, sid, 2, "update_config", args)["ok"] is True
    c = server_config.load_config(path)
    assert c["perspectives"]["real_estate"]["weight"] == 1.2
    assert next(s for s in c["sources"] if s["id"] == "gn_ddangzipgo")["enabled"] is False


def test_hook_without_config_file_refuses(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    sid = _session(e)
    got = newsconf.update(e, sid, 1, "update_config", {"changes": [{"field": "min_score", "value": 6}], "owner_said": "좋아 그렇게 해"})
    assert got["ok"] is False and "아직 없다" in got["error"] and not cfg.news_dir.exists()


def test_fields_match_server_config():
    """엔진은 서버 코드를 import하지 않는다 — 칸 이름을 서버 기본 구성과 맞댄다."""
    d = server_config.DEFAULT_CONFIG
    assert set(newsconf.TOP) <= set(d) and newsconf.PERSPECTIVES == server_config.PERSPECTIVES == tuple(d["perspectives"])
    assert all(set(newsconf.PERSPECTIVE_FIELDS) <= set(p) for p in d["perspectives"].values())
    assert all(set(newsconf.SOURCE_FIELDS) <= set(s) for s in d["sources"])
    assert all(newsconf.SOURCE_ID.fullmatch(s["id"]) for s in d["sources"])
    assert news_mcp.TOOLS == profile.NEWS_TOOLS


def test_news_mcp_relays_to_hook(monkeypatch):
    sent = []
    monkeypatch.setattr(news_mcp, "_post", lambda path, body, env: sent.append((path, body)) or {"ok": True})
    tools = news_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert [t["name"] for t in tools] == ["update_config"] and tools[0]["inputSchema"]["required"] == ["changes", "owner_said"]
    args = {"changes": [{"field": "min_score", "value": 6}], "owner_said": "그렇게 해"}
    out = news_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "update_config", "arguments": args}}, {})
    assert sent == [("/v1/hook/news", {"op": "update_config", "args": args})] and "isError" not in out["result"]
    assert news_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "send"}}, {})["error"]["code"] == -32602


def test_hook_route_needs_hook_token_and_live_turn(eng, cfg):  # noqa: F811
    url = f"http://127.0.0.1:{cfg.port}/v1/hook/news"
    body = {"session": 1, "turn": 1, "op": "update_config", "args": {}}
    assert httpx.post(url, json=body).status_code == 401
    r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {HOOK}"})
    assert r.status_code == 409 and "도는 턴" in r.text  # 도는 턴이 아니면 엔진이 받지 않는다
    assert (cfg.data_dir / "news_mcp.json").exists()  # 켤 때 news MCP 파일을 쓴다
