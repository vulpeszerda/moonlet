"""그리핀 OpenRouter 채팅 backend(AR-33·AR-34 PR-2): 이크란과 같아야 하는 동작(AR-33 7절)과 Moonlet에서 새로 생긴 동작.

네트워크 없이 가짜 OpenRouter(httpx.MockTransport)로 돈다. 엔진은 test_ccengine과 같이 진짜 uvicorn으로 띄운다.
`pytest -m live`면 진짜 OpenRouter로 한 번 불러 스트림 끝 usage 모양을 찍는다(키 값은 찍지 않는다).
"""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from moonlet_server.ccengine.backends import BACKENDS
from moonlet_server.ccengine.backends import openrouter as orb
from moonlet_server.ccengine.config import EngineConfig

from test_ccengine import EngineRunner, cfg, git_repo  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다
KEY = "sk-or-test-key-0123456789"
CATALOG = {"data": [
    {"id": "deepseek/deepseek-chat", "name": "DeepSeek V3", "context_length": 64000, "architecture": {"input_modalities": ["text"]}},
    {"id": "openai/gpt-4o", "name": "GPT-4o", "context_length": 128000, "architecture": {"input_modalities": ["text", "image"]}},
    {"id": "tiny/small", "name": "Small", "context_length": 2000, "architecture": {"input_modalities": ["text"]}},
    {"name": "id 없음"},
]}


def _sse(*objs, done=True, extra=b"") -> bytes:
    out = b": OPENROUTER PROCESSING\n\n" + extra
    for o in objs:
        out += b"data: " + json.dumps(o, ensure_ascii=False).encode() + b"\n\n"
    if done:
        out += b"data: [DONE]\n\n"
    return out


def _delta(t):
    return {"choices": [{"delta": {"content": t}}]}


USAGE = {"prompt_tokens": 120, "completion_tokens": 34, "total_tokens": 154, "cost": 0.0008}


class FakeOR:
    """가짜 OpenRouter. 요청을 모아 두고, 마지막 user 글의 머리말로 답을 고른다."""

    def __init__(self):
        self.calls: list[dict] = []
        self.catalog = CATALOG
        self.gate = None  # #slow가 기다리는 asyncio.Event를 만들 루프 쪽 표시
        self.fail_next = 0  # 이만큼 다음 대화 요청을 429로(글과 상관없이 — 같은 질문을 다시 보내는 [다시 받기] 시험, LEADER-657)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json=self.catalog)
        body = json.loads(request.content)
        self.calls.append({"body": body, "auth": request.headers.get("authorization")})
        msgs = body["messages"]
        if msgs[0]["content"] == orb._SUMMARIZER_SYSTEM:
            return httpx.Response(200, content=_sse(_delta("요약: 앞에서 고양이 얘기를 했다"), {"usage": {"cost": 0.0001, "total_tokens": 10}}))
        last = msgs[-1]["content"]
        text = last if isinstance(last, str) else last[0]["text"]
        if self.fail_next:
            self.fail_next -= 1
            return httpx.Response(429, text="rate limited")
        if text.startswith("#http"):
            return httpx.Response(429, text="rate limited " + "x" * 600)
        if text.startswith("#streamerr"):
            return httpx.Response(200, content=_sse(_delta("잘린"), {"error": {"message": "provider down"}}))
        if text.startswith("#empty"):
            return httpx.Response(200, content=_sse())
        if text.startswith("#slow"):
            async def slow():
                yield b"data: " + json.dumps(_delta("받은 데까지")).encode() + b"\n\n"
                await asyncio.sleep(30)
                yield b"data: " + json.dumps(_delta(" 안 옴")).encode() + b"\n\n"
            return httpx.Response(200, content=slow())
        # 정상: 조각 둘 + 끝 usage. [DONE] 뒤 줄은 무시돼야 한다
        return httpx.Response(200, content=_sse(_delta("안녕"), _delta("하세요"), {"choices": [], "usage": USAGE},
                                                extra=b"event: ignored\n\n") + b"data: " + json.dumps(_delta("DONE 뒤")).encode() + b"\n\n")


@pytest.fixture
def fake():
    b = BACKENDS["openrouter"]
    f = FakeOR()
    b.transport, b.models, b.fetched_at, b._refreshing = httpx.MockTransport(f), [], 0.0, None
    yield f
    b.transport, b.models, b.fetched_at, b._refreshing = None, [], 0.0, None


@pytest.fixture
def eng(cfg, tmp_path, fake):
    key = tmp_path / "secrets/openrouter.key"
    key.parent.mkdir(parents=True)
    key.write_text(f"  {KEY}\n")
    cfg.openrouter_key_file = key
    cfg.openrouter_url = "https://openrouter.test/api/v1"
    r = EngineRunner(cfg)
    yield r
    r.stop()


def _new(eng, text="안녕?", **kw) -> int:
    return eng.post("/v1/sessions", {"backend": "openrouter", "text": text, **kw})["session"]["id"]


def _ends(eng, sid):
    return [e["data"] for e in eng.events(sid) if e["kind"] == "turn_end"]


def _hist(eng, sid):
    p = eng.cfg.data_dir / "openrouter" / f"{sid}.json"
    return json.loads(p.read_text()) if p.exists() else None


# ── 순수 함수(AR-33 7절 1·6·7·8·9·10) ──

def test_parse_sse_data():
    assert orb.parse_sse_data(json.dumps(_delta("가"))) == (["가"], None)
    assert orb.parse_sse_data(json.dumps({"choices": [], "usage": USAGE})) == ([], USAGE)
    assert orb.parse_sse_data("not json") == ([], None)
    assert orb.parse_sse_data("[1,2]") == ([], None)
    assert orb.parse_sse_data(json.dumps({"choices": [{"delta": {}}]})) == ([], None)
    with pytest.raises(orb.StreamError, match="provider down"):
        orb.parse_sse_data(json.dumps({"error": {"message": "provider down"}}))
    with pytest.raises(orb.StreamError, match="boom"):
        orb.parse_sse_data(json.dumps({"error": "boom"}))


def test_estimate_tokens_like_ikran():
    assert orb.estimate_tokens("") == 1
    assert orb.estimate_tokens("가나다") == 3 + 0 + 1
    assert orb.estimate_tokens("abcdefgh") == 0 + 2 + 1
    assert orb.estimate_tokens("漢字かな") == 4 + 1
    assert orb.total_tokens("sys", [{"role": "user", "content": "abcd"}], "가") == (0 + 1) + (1 + 1 + 4) + (1 + 1) + 8


def test_history_atomic_and_tolerant(tmp_path):
    h = orb.History(tmp_path / "or")
    assert h.load(1) == []
    h.append(1, {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"})
    assert h.load(1) == [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    assert not list((tmp_path / "or").glob("*.tmp"))
    (tmp_path / "or/2.json").write_text("{깨짐")
    assert h.load(2) == []
    (tmp_path / "or/3.json").write_text(json.dumps([{"role": "user"}, {"role": "user", "content": "ok"}, "x"]))
    assert h.load(3) == [{"role": "user", "content": "ok"}]
    h.replace(1, [{"role": "system", "content": "요약"}])
    assert h.load(1) == [{"role": "system", "content": "요약"}]


def _run(coro):
    return asyncio.run(coro)


def test_compaction_rules():
    msgs = [{"role": "user" if i % 2 == 0 else "assistant", "content": "가" * 100} for i in range(10)]  # 각 105토큰

    async def ok(m):
        assert m[0]["content"] == orb._SUMMARIZER_SYSTEM and m[1]["content"].endswith(orb._SUMMARIZE_INSTRUCTION)
        return " 요약본 "

    async def boom(m):
        raise RuntimeError("x")

    async def empty(m):
        return "  "

    # 0.7 아래면 안 접는다
    assert _run(orb.compact_if_needed(ok, msgs, "s", "p", 10000)) == (msgs, False)
    # limit 1000: 총 1050+ > 700 → 접음. 최근 몫 = 570 - 2 → 105토큰 5개(525)
    out, done = _run(orb.compact_if_needed(ok, msgs, "s", "p", 1000))
    assert done and out[0] == {"role": "system", "content": orb.SUMMARY_PREFIX + "요약본"} and out[1:] == msgs[-5:]
    # 최근 몫이 0 이하면 안 접는다
    assert _run(orb.compact_if_needed(ok, msgs, "가" * 600, "p", 1000)) == (msgs, False)
    # 최근 최소 1개(몫보다 커도)
    big = [{"role": "user", "content": "가" * 900}, {"role": "assistant", "content": "가" * 900}]
    out, done = _run(orb.compact_if_needed(ok, big, "s", "p", 1000))
    assert done and out[1:] == big[-1:]
    # 요약 실패·빈 요약이면 안 접는다
    assert _run(orb.compact_if_needed(boom, msgs, "s", "p", 1000)) == (msgs, False)
    assert _run(orb.compact_if_needed(empty, msgs, "s", "p", 1000)) == (msgs, False)


def test_catalog_parse_and_keep_cache_on_empty(cfg):
    parsed = orb.parse_models(CATALOG)
    assert [m["id"] for m in parsed] == ["deepseek/deepseek-chat", "openai/gpt-4o", "tiny/small"]
    assert parsed[1]["vision"] and not parsed[0]["vision"] and parsed[0]["context_length"] == 64000
    assert orb.parse_models({"data": [{"id": "B/x"}, {"id": "a/y"}]})[0]["id"] == "a/y"
    assert orb.parse_models({"data": [{"id": "x/y"}]})[0]["name"] == "x/y"
    assert orb.parse_models([]) == []

    b = orb.OpenRouterBackend()
    f = FakeOR()
    b.transport = httpx.MockTransport(f)
    eng = type("E", (), {"cfg": cfg})()
    _run(b.refresh(eng))
    assert len(b.models) == 3
    f.catalog = {"data": []}
    _run(b.refresh(eng))
    assert len(b.models) == 3  # 빈 결과면 앞 캐시 유지
    b.transport = httpx.MockTransport(lambda r: httpx.Response(500))
    _run(b.refresh(eng))
    assert len(b.models) == 3


def test_resolve_model_and_key(tmp_path):
    assert orb.resolve_model("opus", "deepseek/deepseek-chat") == "deepseek/deepseek-chat"
    assert orb.resolve_model(None, "d/x") == "d/x"
    assert orb.resolve_model("openai/gpt-4o", "d/x") == "openai/gpt-4o"
    k = tmp_path / "k"
    with pytest.raises(orb.StreamError, match="없어요") as e:
        orb.read_key(k)
    assert str(k) in str(e.value)
    k.write_text("  \n")
    with pytest.raises(orb.StreamError, match="비었어요"):
        orb.read_key(k)
    k.write_text("  abc \n")
    assert orb.read_key(k) == "abc"


# ── 엔진 끝에서 끝까지 ──

def test_full_turn_usage_history_and_no_key_leak(eng, fake):
    names = [b["name"] for b in eng.get("/v1/backends")]
    assert names == ["claude", "grok", "codex", "opencode", "kimi", "openrouter", "bash"]
    sid = _new(eng, system_prompt="해적처럼 말해")
    eng.wait_idle(sid)
    ev = eng.events(sid)
    text = next(e for e in ev if e["kind"] == "text")["data"]
    assert text == {"text": "안녕하세요", "model": "deepseek/deepseek-chat"}  # [DONE] 뒤 줄은 안 붙음
    end = _ends(eng, sid)[-1]
    assert end["status"] == "ok" and end["result"] == "안녕하세요" and end["usage"] == USAGE and end["cost_usd"] == 0.0008
    s = eng.session(sid)["session"]
    assert s["backend"] == "openrouter" and s["repo_id"] == 0 and s["system_prompt"] == "해적처럼 말해"
    assert s["cost_usd"] == 0.0008 and s["tokens"] == 154 and s["model_name"] == "deepseek-chat"
    body = fake.calls[-1]["body"]
    assert body["stream"] is True and body["usage"] == {"include": True} and body["model"] == "deepseek/deepseek-chat"
    assert body["messages"][0] == {"role": "system", "content": "해적처럼 말해"}
    assert fake.calls[-1]["auth"] == f"Bearer {KEY}"  # 앞뒤 공백 턴 키
    assert _hist(eng, sid) == [{"role": "user", "content": "안녕?"}, {"role": "assistant", "content": "안녕하세요"}]
    # 다음 턴: 기록이 이어 가고, 키 파일을 바꾸면 바로 반영(매 호출 읽기)
    eng.cfg.openrouter_key_file.write_text("sk-or-new-key-0000000000\n")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "또"})
    eng.wait_idle(sid)
    assert fake.calls[-1]["auth"] == "Bearer sk-or-new-key-0000000000"
    assert [m["content"] for m in fake.calls[-1]["body"]["messages"][1:]] == ["안녕?", "안녕하세요", "또"]
    assert eng.session(sid)["session"]["cost_usd"] == 0.0016
    dump = json.dumps(eng.events(sid), ensure_ascii=False)
    assert KEY not in dump and "sk-or-new" not in dump
    assert eng.engine.store._q("SELECT cost_usd FROM cc_turns WHERE session_id=?", (sid,)).fetchall()[0][0] == 0.0008


def test_regenerate_rewinds_history_one_pair(eng, fake):
    """[다시 받기](LEADER-642): 기록 파일이 엔진 것이라 끝 질문·답 한 쌍을 빼고 같은 질문을 다시 보낸다(새 대화·맥락 글 없이)."""
    sid = _new(eng, text="첫")
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘째"})
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["regen"] is True
    assert eng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": False}
    eng.wait(lambda: len(_ends(eng, sid)) >= 3, what="턴 끝 3개")
    eng.wait_idle(sid)
    assert [m["content"] for m in fake.calls[-1]["body"]["messages"][1:]] == ["첫", "안녕하세요", "둘째"]
    assert [m["content"] for m in _hist(eng, sid)] == ["첫", "안녕하세요", "둘째", "안녕하세요"]  # 옛 쌍 대신 새 쌍


def test_edit_rewinds_history_to_before_the_message(eng, fake):
    """내 말 [✎ 수정](LEADER-1228): 고른 말부터 뒤의 질문·답 쌍을 모두 빼고 고친 말을 그 앞 대화 위에 보낸다."""
    sid = _new(eng, text="첫")
    eng.wait_idle(sid)
    for t in ("이름은 토리야", "셋째"):
        eng.post(f"/v1/sessions/{sid}/messages", {"text": t})
        eng.wait_idle(sid)
    seq = [e for e in eng.events(sid) if e["kind"] == "user"][1]["seq"]
    assert eng.post(f"/v1/sessions/{sid}/edit", {"seq": seq, "text": "이름은 비밀이야"}) == {"ok": True, "fork": False}
    eng.wait(lambda: len(_ends(eng, sid)) >= 4, what="턴 끝 4개")
    eng.wait_idle(sid)
    assert [m["content"] for m in fake.calls[-1]["body"]["messages"][1:]] == ["첫", "안녕하세요", "이름은 비밀이야"]
    assert [m["content"] for m in _hist(eng, sid)] == ["첫", "안녕하세요", "이름은 비밀이야", "안녕하세요"]


def test_edit_with_folded_history_starts_over_with_earlier_talk(eng, fake):
    """기록이 화면과 맞지 않으면(긴 대화 요약으로 접힘 등) 기록을 비우고 고른 말 앞 대화를 글로 붙인다 — 지운 대화가 남지 않게."""
    sid = _new(eng, text="첫")
    eng.wait_idle(sid)
    for t in ("이름은 토리야", "셋째"):
        eng.post(f"/v1/sessions/{sid}/messages", {"text": t})
        eng.wait_idle(sid)
    orb.History(eng.cfg.data_dir / "openrouter").replace(sid, [{"role": "user", "content": "요약: 토리 얘기"},
                                                             {"role": "assistant", "content": "알겠어요"}])
    seq = [e for e in eng.events(sid) if e["kind"] == "user"][1]["seq"]
    eng.post(f"/v1/sessions/{sid}/edit", {"seq": seq, "text": "이름은 비밀이야"})
    eng.wait(lambda: len(_ends(eng, sid)) >= 4, what="턴 끝 4개")
    eng.wait_idle(sid)
    sent = fake.calls[-1]["body"]["messages"][1:]
    assert len(sent) == 1 and "토리" not in sent[0]["content"] and sent[0]["content"].endswith("이름은 비밀이야")
    assert "[집주인] 첫" in sent[0]["content"]


def test_regenerate_after_failure_does_not_rewind_twice(eng, fake):
    """[다시 받기]가 실패하면(LEADER-657) 기록에 쌍이 붙지 않는다 — 또 누를 때 앞 턴 쌍을 지우지 않고 같은 자리에서 다시 보낸다.
    보통 턴이 답 없이 실패한 것도 같은 길로 다시 받는다."""
    sid = _new(eng, text="첫")
    eng.wait_idle(sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘째"})
    eng.wait_idle(sid)
    fake.fail_next = 1
    eng.post(f"/v1/sessions/{sid}/regenerate")
    eng.wait(lambda: len(_ends(eng, sid)) >= 3, what="턴 끝 3개")
    eng.wait_idle(sid)
    assert _ends(eng, sid)[-1]["status"] == "error" and [m["content"] for m in _hist(eng, sid)] == ["첫", "안녕하세요"]
    assert eng.session(sid)["session"]["regen"] is True  # 실패해도 다시 누를 수 있다
    eng.post(f"/v1/sessions/{sid}/regenerate")
    eng.wait(lambda: len(_ends(eng, sid)) >= 4, what="턴 끝 4개")
    eng.wait_idle(sid)
    assert [m["content"] for m in fake.calls[-1]["body"]["messages"][1:]] == ["첫", "안녕하세요", "둘째"]
    assert [m["content"] for m in _hist(eng, sid)] == ["첫", "안녕하세요", "둘째", "안녕하세요"]
    # 보통 턴이 실패한 것
    fake.fail_next = 1
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "셋째"})
    eng.wait_idle(sid)
    assert _ends(eng, sid)[-1]["status"] == "error" and eng.session(sid)["session"]["regen"] is True
    eng.post(f"/v1/sessions/{sid}/regenerate")
    eng.wait(lambda: len(_ends(eng, sid)) >= 6, what="턴 끝 6개")
    eng.wait_idle(sid)
    assert [m["content"] for m in _hist(eng, sid)] == ["첫", "안녕하세요", "둘째", "안녕하세요", "셋째", "안녕하세요"]


def test_errors_do_not_touch_history(eng, fake):
    sid = _new(eng, "첫 말")
    eng.wait_idle(sid)
    base = _hist(eng, sid)
    for msg, needle in (("#http", "OpenRouter HTTP 429: rate limited"), ("#streamerr", "provider down")):
        eng.post(f"/v1/sessions/{sid}/messages", {"text": msg})
        eng.wait_idle(sid)
        end = _ends(eng, sid)[-1]
        assert end["status"] == "error" and needle in end["error"]
        assert _hist(eng, sid) == base
    assert len(_ends(eng, sid)[-2]["error"]) < 600  # 본문 앞 500자만
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#empty"})
    eng.wait_idle(sid)
    assert _ends(eng, sid)[-1]["status"] == "ok" and _hist(eng, sid) == base
    assert any(e["kind"] == "notice" and "빈 답" in e["data"]["text"] for e in eng.events(sid))
    # 키 파일이 없으면 경로만 담은 오류
    eng.cfg.openrouter_key_file.unlink()
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "키 없음"})
    eng.wait_idle(sid)
    assert "키 파일이 없어요" in _ends(eng, sid)[-1]["error"] and str(eng.cfg.openrouter_key_file) in _ends(eng, sid)[-1]["error"]


def test_stop_keeps_what_arrived(eng, fake):
    sid = _new(eng, "#slow 길게")
    eng.wait(lambda: (eng.session(sid)["live"] or {}).get("text") == "받은 데까지", what="첫 조각")
    t0 = time.time()
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid, timeout=5)
    assert time.time() - t0 < 5  # 스트림이 멎어 있어도 바로 닫힌다
    texts = [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"]
    assert texts == ["받은 데까지"]
    assert _hist(eng, sid)[-1] == {"role": "assistant", "content": "받은 데까지"}
    assert eng.engine.store._q("SELECT status, abandoned FROM cc_turns WHERE session_id=?", (sid,)).fetchone()[:] == ("stopped", 1)


def test_no_claude_slot_and_options(eng, fake, tmp_path):
    """OpenRouter 턴은 Claude 동시 자리를 쓰지 않는다 · effort 거절 · /없는 모델은 기본값 · 카탈로그 밖 모델 거절 · 시스템 프롬프트 바꾸기."""
    async def hold():
        for _ in range(eng.cfg.max_running):
            await eng.engine.sem.acquire()
    asyncio.run_coroutine_threadsafe(hold(), eng.engine.loop).result(5)
    try:
        sid = _new(eng, "자리 없이")
        eng.wait_idle(sid)
        assert _ends(eng, sid)[-1]["status"] == "ok"
    finally:
        for _ in range(eng.cfg.max_running):
            eng.engine.loop.call_soon_threadsafe(eng.engine.sem.release)
    r = eng.http.patch(f"/v1/sessions/{sid}", json={"effort": "high"})
    assert r.status_code == 400 and r.json()["error"] == "bad_option"
    r = eng.http.post("/v1/sessions", json={"backend": "openrouter", "text": "x", "effort": "high"})
    assert r.status_code == 400
    r = eng.http.post("/v1/sessions", json={"backend": "openrouter", "text": "x", "tf_root": "LEADER-1"})
    assert r.status_code == 400 and r.json()["error"] == "bad_backend"  # tf 연결은 에이전트 세션만(DV-618)
    eng.get("/v1/openrouter/models")  # 카탈로그 받기
    r = eng.http.patch(f"/v1/sessions/{sid}", json={"model": "nobody/none"})
    assert r.status_code == 400 and r.json()["error"] == "bad_model"
    assert eng.http.patch(f"/v1/sessions/{sid}", json={"model": "opus"}).json()["session"]["model"] is None
    s = eng.http.patch(f"/v1/sessions/{sid}", json={"model": "openai/gpt-4o", "system_prompt": "짧게"}).json()["session"]
    assert s["model"] == "openai/gpt-4o" and s["system_prompt"] == "짧게" and s["model_name"] == "gpt-4o"
    assert "시스템 프롬프트 바꿈" in [e for e in eng.events(sid) if e["kind"] == "notice"][-1]["data"]["text"]
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "다음"})
    eng.wait_idle(sid)
    assert fake.calls[-1]["body"]["model"] == "openai/gpt-4o" and fake.calls[-1]["body"]["messages"][0]["content"] == "짧게"
    assert next(e for e in reversed(eng.events(sid)) if e["kind"] == "text")["data"]["model"] == "openai/gpt-4o"
    assert eng.http.patch(f"/v1/sessions/{sid}", json={"system_prompt": ""}).json()["session"]["system_prompt"] is None
    # claude 세션은 system_prompt를 받지 않는다
    repo = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/r"))})
    c = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text hi"})["session"]["id"]
    eng.wait_idle(c)
    assert eng.http.patch(f"/v1/sessions/{c}", json={"system_prompt": "x"}).status_code == 400


def test_models_api_default_recent_search(eng, fake):
    m = eng.get("/v1/openrouter/models", params={"q": "gpt"})
    assert [x["id"] for x in m["models"]] == ["openai/gpt-4o"] and m["models"][0]["vision"]
    assert m["default"]["id"] == "deepseek/deepseek-chat" and m["catalog"] == 3
    for model in ("tiny/small", "openai/gpt-4o", "tiny/small"):
        sid = _new(eng, "hi", model=model)
        eng.wait_idle(sid)
    assert [x["id"] for x in eng.get("/v1/openrouter/models")["recent"]] == ["tiny/small", "openai/gpt-4o"]
    assert eng.get("/v1/sessions", params={"backend": "openrouter"})[0]["backend"] == "openrouter"


def test_attachments_and_limit(eng, fake, tmp_path):
    def up(sid, name, data: bytes):
        import base64
        return eng.post(f"/v1/sessions/{sid}/files", {"name": name, "data": base64.b64encode(data).decode()})["file_id"]

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
    # 이미지 불가 모델: 이미지는 안내만, 글 파일은 본문, 바이너리는 안내
    sid = _new(eng, "첫")
    eng.wait_idle(sid)
    files = [up(sid, "사진.png", png), up(sid, "메모.txt", "고양이 메모".encode()), up(sid, "a.pdf", b"%PDF\xff\xfe\x00")]
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "봐 줘", "files": files})
    eng.wait_idle(sid)
    sent = fake.calls[-1]["body"]["messages"][-1]["content"]
    assert isinstance(sent, str) and sent.startswith("봐 줘") and "📎 메모.txt\n```\n고양이 메모\n```" in sent
    notes = [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "notice"]
    assert any("이미지를 볼 수 없어" in n for n in notes) and any("글로 읽을 수 없는" in n for n in notes)
    # 이미지 가능 모델: image_url 조각 · 기록엔 자리표시만
    eng.get("/v1/openrouter/models")
    v = _new(eng, "첫", model="openai/gpt-4o")
    eng.wait_idle(v)
    eng.post(f"/v1/sessions/{v}/messages", {"text": "이건?", "files": [up(v, "사진.png", png)]})
    eng.wait_idle(v)
    content = fake.calls[-1]["body"]["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "이건?"} and content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert _hist(eng, v)[-2] == {"role": "user", "content": "이건?\n\n[이미지 첨부: 사진.png]"}
    # 한도 = min(context_length, 60000): tiny(2000)는 500토큰 넘는 파일을 넣지 않는다
    t = _new(eng, "첫", model="tiny/small")
    eng.wait_idle(t)
    eng.post(f"/v1/sessions/{t}/messages", {"text": "길다", "files": [up(t, "긴.txt", ("가" * 600).encode())]})
    eng.wait_idle(t)
    assert "📎" not in fake.calls[-1]["body"]["messages"][-1]["content"]
    assert any("파일이 길어" in e["data"]["text"] for e in eng.events(t) if e["kind"] == "notice")
    assert BACKENDS["openrouter"].limit(eng.engine, "openai/gpt-4o") == 60000
    assert BACKENDS["openrouter"].limit(eng.engine, "tiny/small") == 2000
    # 넣을 것이 하나도 없으면 턴을 돌리지 않는다
    n = len(fake.calls)
    eng.post(f"/v1/sessions/{t}/messages", {"text": "", "files": [up(t, "b.bin", b"\xff\xfe\x00")]})
    eng.wait_idle(t)
    assert len(fake.calls) == n
    assert any("보내지 않았어요" in e["data"]["text"] for e in eng.events(t) if e["kind"] == "notice")


def test_compaction_end_to_end(eng, fake):
    """tiny(한도 2000): 길어지면 앞을 요약해 system 하나로 접고 기록을 바꾼다. 요약 비용은 그 턴에 더한다."""
    eng.get("/v1/openrouter/models")
    sid = _new(eng, "가" * 400, model="tiny/small")
    eng.wait_idle(sid)
    for _ in range(3):
        eng.post(f"/v1/sessions/{sid}/messages", {"text": "가" * 400})
        eng.wait_idle(sid)
    assert any(e["kind"] == "notice" and "요약해 접었어요" in e["data"]["text"] for e in eng.events(sid))
    h = _hist(eng, sid)
    assert h[0]["role"] == "system" and h[0]["content"].startswith(orb.SUMMARY_PREFIX)
    costs = [x["cost_usd"] for x in _ends(eng, sid)]
    assert 0.0009 in costs  # 0.0008 + 요약 0.0001


@pytest.mark.live
def test_live_usage_shape(request):
    """스트림 끝 usage 모양을 실제 응답 한 번으로 본다(PR에 적을 것). 키는 운영 경로에서 읽고 찍지 않는다."""
    if request.config.getoption("-m") != "live":
        pytest.skip("진짜 OpenRouter 확인은 `pytest -m live`일 때만")
    c = EngineConfig()
    b = orb.OpenRouterBackend()
    key = orb.read_key(c.openrouter_key_file)
    eng = type("E", (), {"cfg": c})()
    text, usage = asyncio.run(b._stream(eng, key, c.openrouter_default_model,
                                        [{"role": "user", "content": "한 단어로만 답해: 하늘 색은?"}]))
    print("\nLIVE text:", text)
    print("LIVE usage:", json.dumps(usage, ensure_ascii=False))
    assert text and usage and isinstance(usage.get("cost"), (int, float))
