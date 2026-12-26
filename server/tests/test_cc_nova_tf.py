"""노바 그리핀 팩의 tf 보내기·읽기와 모델·노력 고르기(집주인 지시 LEADER-934, 설계 UX-251) — 엔진 쪽 권한 경계.

- 하네스: tf 도구(TF_TOOLS)는 소속 nova면 대상 무관(LEADER-1176). tf 모듈 대화·모르는 소속이 실으면 bad_harness.
- 턴: tf 도구를 실은 노바 턴만 `moonlet_tf` MCP 파일·tf 규칙 맥락·창구 env 넷(MCP_ENV)을 받는다. 물려받은 TF_*·나머지 MOONLET_CC_*는 없다.
  격리(--strict-mcp-config·--setting-sources ""·--restricted·--tools 읽기만)는 그대로.
- 모델·노력: 세션에 고른 값으로 돈다 — 메시지마다 실리는 하네스 기본 모델이 덮지 않는다. tf 모듈 대화는 모델을 못 바꾼다.
- `/v1/hook/tf`: 그리핀 세션·노바 세션만. 노바는 경유 `노바 대화 N`, 파일을 붙이지 않는다.
"""

import asyncio
import os
from types import SimpleNamespace

import pytest

from moonlet_server.ccengine import profile, runner
from moonlet_server.ccengine.errors import EngineError
from test_ccengine import EngineRunner, cfg, eng, fake_calls, repo  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine

NOVA_TF = ("Read", *runner.NOVA_TOOLS, *runner.TF_TOOLS)
UI = profile.UI_TOOLS  # 답 꾸미기 검사 — 엔진이 모든 하네스 턴에 더한다(LEADER-1014)


def _h(home, tools, model="claude-sonnet-5"):
    return {"prompt": "너는 노바다.", "model": model, "cwd": str(home), "tools": list(tools)}


def _all(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def test_tf_tools_for_every_nova_target_only(cfg, tmp_path):  # noqa: F811
    """노바면 대상과 상관없이 tf 창구를 싣는다(LEADER-1176) — `:`가 붙은 대상도. tf 모듈 대화·모르는 소속은 그대로 거절."""
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    assert e._check_harness(_h(home, NOVA_TF), "nova", "admin.cc")["tools"] == list(NOVA_TF)
    for target in ("news", "news.article:1:u1", "calc", "calc:loan", "stock", "stock:005930", "home.photos"):
        assert e._check_harness(_h(home, ("Read", *runner.TF_TOOLS)), "nova", target)["tools"] == ["Read", *runner.TF_TOOLS], target
    for scope, target in (("tf_module", "moonlet:/DV"), ("tf_module", "admin.cc"), ("모름", "admin.cc")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, ("Read", runner.TF_TOOLS[0])), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    # 노바 그리핀 팩도 셸·쓰기 도구는 못 싣는다
    for bad in ("Bash", "Write", "Edit", "mcp__moonlet__ask_choice"):
        with pytest.raises(EngineError):
            e._check_harness(_h(home, (*NOVA_TF, bad)), "nova", "admin.cc")


def test_nova_tf_turn_argv_keeps_isolation_and_adds_tf_server(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    e.cfg.data_dir.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "home"
    home.mkdir()
    h = e._check_harness(_h(home, NOVA_TF), "nova", "admin.cc")
    s = {"claude_name": "moonlet-9", "scope": "nova", "model": "opus", "effort": "high"}
    argv = e._read_argv(s, h, False)
    assert _all(argv, "--mcp-config") == [str(e.nova_mcp_file), str(e.tf_mcp_file), str(e.ui_mcp_file)]
    for flag in ("--strict-mcp-config", "--restricted", "--disable-slash-commands"):
        assert flag in argv
    assert _all(argv, "--setting-sources") == [""] and _all(argv, "--permission-mode") == ["dontAsk"]
    assert _all(argv, "--tools") == ["Read"]  # 보이는 CLI 도구는 읽기만 — 셸·쓰기는 실행 전에 없다
    assert _all(argv, "--allowedTools") == [",".join(NOVA_TF + UI)]
    assert (_all(argv, "--model"), _all(argv, "--effort")) == (["opus"], ["high"])  # 세션에 고른 값
    ctx = argv[argv.index("--append-system-prompt") + 1]
    assert "너는 노바다." in ctx and "owner_said" in ctx and 'instance="tftf"' in ctx  # tf 규칙 층
    assert "--settings" not in argv and "--plugin-dir" not in argv and "--permission-prompt-tool" not in argv
    # 모델을 안 골랐으면 하네스 기본 모델, 노력 없음
    plain = e._read_argv({**s, "model": None, "effort": None}, h, False)
    assert (_all(plain, "--model"), _all(plain, "--effort")) == (["claude-sonnet-5"], [])
    # tf 도구를 안 실은 노바 턴은 전과 같다(tf 서버·규칙 없음)
    read = e._read_argv(s, e._check_harness(_h(home, ("Read", *runner.NOVA_TOOLS)), "nova", "admin.cc"), False)
    assert _all(read, "--mcp-config") == [str(e.nova_mcp_file), str(e.ui_mcp_file)]
    assert "owner_said" not in read[read.index("--append-system-prompt") + 1]


def test_nova_turn_env_only_mcp_env_when_tf(eng, tmp_path, monkeypatch):  # noqa: F811
    for k in [k for k in os.environ if k.startswith(("MOONLET_CC_", "TF_"))]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("TF_TICKET", "DV-1")
    monkeypatch.setenv("MOONLET_CC_PROTECTED", "/leak")
    home = tmp_path / "home"
    home.mkdir()
    sid = eng.post("/v1/sessions", {"text": "안녕", "scope": "nova", "target": "admin.cc", "model": "opus", "effort": "low",
                                    "harness": _h(home, NOVA_TF)})["session"]["id"]
    eng.wait_idle(sid)
    rid = eng.post("/v1/sessions", {"text": "안녕", "scope": "nova", "target": "admin.cc",
                                    "harness": _h(home, ("Read", *runner.NOVA_TOOLS))})["session"]["id"]
    eng.wait_idle(rid)
    tf, read = fake_calls(tmp_path)
    pick = lambda env: sorted(k for k in env if k.startswith(("MOONLET_CC_", "TF_")))  # noqa: E731
    assert pick(tf["env"]) == sorted(runner.MCP_ENV)
    assert tf["env"]["MOONLET_CC_SESSION"] == str(sid)
    assert pick(read["env"]) == []
    s = eng.session(sid)["session"]
    assert (s["model"], s["effort"]) == ("opus", "low")  # 새 대화에서 고른 값이 세션 열에


def test_nova_model_survives_next_message_and_tf_module_cannot_switch(eng, tmp_path):  # noqa: F811
    home = tmp_path / "home"
    home.mkdir()
    sid = eng.post("/v1/sessions", {"text": "안녕", "scope": "nova", "target": "admin.cc", "harness": _h(home, NOVA_TF)})["session"]["id"]
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["model"] == "claude-sonnet-5"  # 고르지 않으면 하네스 기본
    r = eng.http.patch(f"/v1/sessions/{sid}", json={"model": "haiku", "effort": "max"})
    assert r.status_code == 200, r.text
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "다음", "harness": _h(home, NOVA_TF)})  # 하네스는 늘 sonnet 5를 싣는다
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert (s["model"], s["effort"]) == ("haiku", "max")
    last = fake_calls(tmp_path)[-1]["argv"]
    assert (_all(last, "--model"), _all(last, "--effort")) == (["haiku"], ["max"])
    tid = eng.post("/v1/sessions", {"text": "안녕", "scope": "tf_module", "target": "moonlet:/DV",
                                    "harness": _h(home, ("Read",), model="opus")})["session"]["id"]
    eng.wait_idle(tid)
    r = eng.http.patch(f"/v1/sessions/{tid}", json={"model": "haiku"})
    assert r.status_code == 400 and "모델" in r.text
    for b in ("openrouter", "bash"):  # 노바 백엔드는 도구 제한을 실행 전에 지키는 것만(#733 — 도구를 못 부르거나 셸뿐인 것은 없다)
        r = eng.http.post("/v1/sessions", json={"text": "x", "scope": "nova", "target": "admin.cc", "backend": b,
                                                "harness": _h(home, NOVA_TF)})
        assert r.status_code == 400 and "Codex" in r.text, b


def test_nova_without_tools_opens_and_loads_no_tool(eng, tmp_path):  # noqa: F811
    """도구 없는 노바 팩(브리핑 `news`·`news.article`, AR-52 4절)은 `tools: []`로 온다 — 대화가 열리고(#772 전엔 bad_harness 400),
    CLI에는 내장 도구가 하나도 실리지 않는다(`--tools ""` = 내장 도구 모두 끔). MCP는 엔진이 더하는 답 꾸미기 검사(읽기만)뿐. 한도 밖 도구는 여전히 거절."""
    home = tmp_path / "home"
    home.mkdir()
    for target in ("news", "news.article"):
        sid = eng.post("/v1/sessions", {"text": "이 기사 어때?", "scope": "nova", "target": target, "harness": _h(home, ())})["session"]["id"]
        eng.wait_idle(sid)
        assert eng.session(sid)["session"]["status"] != "closed"
        argv = fake_calls(tmp_path)[-1]["argv"]
        assert _all(argv, "--tools") == [""], target
        assert _all(argv, "--mcp-config") == [str(eng.cfg.data_dir / "ui_mcp.json")] and _all(argv, "--allowedTools") == list(UI), target
        assert "--restricted" in argv and "--strict-mcp-config" in argv and _all(argv, "--permission-mode") == ["dontAsk"]
    r = eng.http.post("/v1/sessions", json={"text": "x", "scope": "nova", "target": "news", "harness": _h(home, ("Bash",))})
    assert r.status_code == 400 and "bad_harness" in r.text


def _tool(e, sid, op, args):
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    return asyncio.run(e.tf.tool(sid, 1, op, args))


def test_hook_tf_only_griffin_and_nova(cfg):  # noqa: F811
    e = _bare_engine(cfg)
    st = e.store
    nova = st.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="admin.cc")["id"]
    module = st.add_session(0, "DV와 대화", "opus", None, "claude", scope="tf_module", target="moonlet:/DV")["id"]
    assert _tool(e, module, "show", {"ticket": "LEADER-1"}) == {"ok": False, "error": "이 대화는 tf 창구를 쓸 수 없다"}
    # 모든 노바 대상(`:` 붙은 것 포함, LEADER-1176)이 문을 지난다(티켓 번호 검사까지 간다) · 같은 확인 규칙
    for target in ("admin.cc", "news", "news.article:1:u1", "calc", "calc:loan", "stock", "stock:005930"):
        sid = nova if target == "admin.cc" else st.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target=target)["id"]
        assert _tool(e, sid, "show", {"ticket": "모름"})["error"].startswith("ticket은"), target
        # 파일은 붙이지 못한다 — 엔진에서 거절
        got = _tool(e, sid, "send", {"title": "t", "body": "b", "owner_said": "ㅇㅇ 보내", "files": ["a.png"]})
        assert got["ok"] is False and "파일" in got["error"], target
        # 확인 말(owner_said)이 없으면 보내지 않는다 — 그리핀과 같은 규칙
        got = _tool(e, sid, "send", {"title": "t", "body": "b"})
        assert got["ok"] is False and "owner_said" in got["error"], target
    assert (e.tf._via(nova), e.tf._via(module)) == (f"노바 대화 {nova}", f"그리핀 세션 {module}")


def _sending(e, monkeypatch):
    """tf send를 실제 tf 없이: 확인 말 검사는 통과, 노드는 moonlet, 명령은 받아 적기만. 받아 적은 명령 목록을 돌려준다."""
    from moonlet_server.ccengine import tflink
    sent: list[tuple] = []

    async def run(n, *args, via=""):
        sent.append(args)
        return {"id": "LEADER-5"}
    monkeypatch.setattr(tflink, "_owner_said", lambda store, sid, args: "ㅇㅇ 보내")
    monkeypatch.setattr(e.tf, "node", lambda sid=None, instance="": {"id": "moonlet:/", "path": "/x", "state": "running"})
    monkeypatch.setattr(e.tf, "run", run)
    return sent


def test_nova_tf_send_takes_this_chat_uploads_only(cfg, monkeypatch):  # noqa: F811
    """노바 tf send의 files(LEADER-1478, UX-484 5절): 집주인 대화는 이 대화에 올린 업로드 file_id만 붙는다.
    경로(`/`)·없는 id·남의 대화 업로드는 거절, 가족 대화(sender)는 files를 아예 거절. answer도 같은 문을 지난다."""
    e = _bare_engine(cfg)
    sent = _sending(e, monkeypatch)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="tf")["id"]
    other = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="tf:tftf")["id"]
    up = e.uploads_dir(sid)
    up.mkdir(parents=True)
    (up / "1-cap.png").write_bytes(b"png")
    e.uploads_dir(other).mkdir(parents=True)
    (e.uploads_dir(other) / "1-남의.png").write_bytes(b"x")
    base = {"title": "버튼 색", "body": "바꿔 줘", "owner_said": "ㅇㅇ 보내"}

    got = _tool(e, sid, "send", {**base, "files": ["1-cap.png"]})
    assert got["ok"] is True and got["ticket"] == "LEADER-5", got
    assert f"--attach={up / '1-cap.png'}" in sent[0]  # 업로드 파일이 tf 첨부로
    for bad in (str(up / "1-cap.png"), "server/a.png", "1-남의.png", "없는.png", ".."):
        got = _tool(e, sid, "send", {**base, "files": [bad]})
        assert got["ok"] is False and "file_id" in got["error"], bad
    assert len([a for a in sent if a[0] == "send"]) == 1  # 거절한 것은 tf에 가지 않는다
    # 가족 대화: 업로드가 있어도 files는 거절
    e.harnesses[sid] = {"tools": ["mcp__moonlet_tf__send", "mcp__moonlet_tf__show"], "sender": {"id": 2, "name": "아이", "menu": "기사 토론"}}
    got = _tool(e, sid, "send", {**base, "files": ["1-cap.png"]})
    assert got["ok"] is False and "가족" in got["error"]


def test_tf_nova_takes_uploads_other_scoped_chats_do_not(eng, tmp_path):  # noqa: F811
    """올린 파일은 tf 노바 대화(`tf`·`tf:<인스턴스>`)만 받는다(UX-484 — 옛 tf/send 첨부를 옮김). 대화 폴더로 옮기고,
    모델에는 경로가 아니라 file_id를 알린다. 다른 노바·tf 모듈 대화는 지금처럼 거절."""
    import base64
    home = tmp_path / "home"
    home.mkdir()
    h = _h(home, ("Read", *runner.TF_TOOLS))
    stage = lambda: eng.post("/v1/uploads", {"name": "cap.png", "data": base64.b64encode(b"png").decode()})["file_id"]  # noqa: E731
    sid = eng.post("/v1/sessions", {"text": "이거 고쳐 줘", "scope": "nova", "target": "tf", "harness": h, "files": [stage()]})["session"]["id"]
    eng.wait_idle(sid)
    prompt = fake_calls(tmp_path)[-1]["prompt"]
    moved = sorted(p.name for p in eng.cfg.data_dir.joinpath("uploads", str(sid)).iterdir())
    assert moved == ["1-cap.png"] and "file_id `1-cap.png`" in prompt and str(eng.cfg.data_dir) not in prompt
    user = [ev for ev in eng.events(sid) if ev["kind"] == "user"][-1]["data"]
    assert user["text"] == "이거 고쳐 줘" and [f["name"] for f in user["files"]] == ["cap.png"]  # 확인 말 검사는 글만 본다
    # 대화 안에서 붙여도 된다(tf:<인스턴스>)
    sub = eng.post("/v1/sessions", {"text": "안녕", "scope": "nova", "target": "tf:tftf", "harness": h})["session"]["id"]
    eng.wait_idle(sub)
    eng.post(f"/v1/sessions/{sub}/messages", {"text": "이 사진도", "files": [stage()], "harness": h})
    eng.wait_idle(sub)
    assert "file_id `1-cap.png`" in fake_calls(tmp_path)[-1]["prompt"]
    # 다른 노바·tf 모듈 대화·꼴이 틀린 tf 대상은 거절
    for scope, target in (("nova", "admin.cc"), ("nova", "cooking"), ("nova", "tf:a:b"), ("tf_module", "moonlet:/DV")):
        r = eng.http.post("/v1/sessions", json={"text": "x", "scope": scope, "target": target, "files": [stage()],
                                                "harness": _h(home, ("Read",))})
        assert r.status_code == 400 and "파일" in r.text, (scope, target)
    other = eng.post("/v1/sessions", {"text": "안녕", "scope": "nova", "target": "admin.cc", "harness": h})["session"]["id"]
    eng.wait_idle(other)
    r = eng.http.post(f"/v1/sessions/{other}/messages", json={"text": "x", "files": [stage()], "harness": h})
    assert r.status_code == 400 and "파일" in r.text
    assert profile.nova_attach_allowed("nova", "tf") and profile.nova_attach_allowed("nova", "tf:moonlet")
    assert not any(profile.nova_attach_allowed(s, t) for s, t in (("nova", "tf:"), ("nova", "tfx"), ("griffin", "tf"), ("nova", "admin.cc")))


def test_wake_without_harness_leaves_notice_only(cfg):  # noqa: F811
    """엔진을 다시 켠 뒤 메시지가 없는 노바 대화(하네스 없음)는 깨우지 않고 알림만 — 하네스 없이 도는 턴을 만들지 않는다."""
    e = _bare_engine(cfg)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="admin.cc")["id"]
    e.tf.buf[sid] = [{"ticket": "LEADER-1", "kind": "report", "title": "끝"}]
    assert e.tf.fire(sid) == "no_harness"
    ev = e.store.events_of(sid, ("tf_unwoken",))[-1]
    assert ev["data"]["reason"] == "no_harness" and "메시지를 보내면" in ev["data"]["text"]
    assert profile.tf_allowed("nova", "admin.cc")
