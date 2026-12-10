"""노바 파일 보내기 `moonlet_share`(집주인 지시 LEADER-1304): 노바가 만든 HTML 보고서를 대화의 📎 줄로 보내 집주인이 [받기]로 바로 연다.

길: 노바 save_file → share_mcp → 엔진 /v1/hook/share(Engine.share_file) → 그 대화 outbox에 쓰고 `file` 이벤트
→ 대화 화면이 그릴 때마다 집주인 앞으로 서명한 /api/cc/file 링크 → HTML inline(sandbox).
"""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from moonlet_server import cc, cc_view, nova_packs
from moonlet_server.ccengine import profile, share_mcp
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.models import User
from moonlet_server.routers import cc as cc_router

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine

REPORT = ('<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1">'
          "<style>body{font:16px sans-serif}</style></head><body><h1>결론: 금 강세</h1><p>근거 1</p></body></html>")


def test_tool_names_match_between_server_and_engine():
    assert nova_packs.SHARE_TOOLS == share_mcp.TOOLS == profile.SHARE_TOOLS


def test_every_owner_pack_carries_share_tool():
    """노바 공통 도구 — 그리핀·브리핑·기사 토론·계산기·주식·롤플레이·파일·서재 모두(가족 대화는 nova.resolve가 뺀다, test_nova_guest)."""
    packs = [*nova_packs.PACKS.values(), nova_packs.pack("rp")]
    assert packs and all(p.tools[-1:] == nova_packs.SHARE_TOOLS for p in packs)


def _h(home, tools, **kw):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools), **kw}


def test_engine_allows_share_tool_for_any_nova_target_only(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    for target in ("admin.cc", "stock", "stock:005930", "calc", "news", "news.article:3:u1", "rp", "rp:12", "files"):
        assert e._check_harness(_h(home, profile.SHARE_TOOLS), "nova", target)["tools"] == list(profile.SHARE_TOOLS), target
    with pytest.raises(EngineError):
        e._check_harness(_h(home, profile.SHARE_TOOLS), "tf_module", "DV")
    # 실은 턴은 moonlet_share 서버와 창구 env(훅 API에 닿는 값)를 받는다
    p = profile.of("nova").with_harness(e._check_harness(_h(home, profile.SHARE_TOOLS), "nova", "stock"), {})
    assert p.servers() == ("moonlet_share", "moonlet_ui") and p.env == profile.MCP_ENV
    assert e.engine_servers(("moonlet_share",))["moonlet_share"]["args"] == ["-m", "moonlet_server.ccengine.share_mcp"]
    # 안 실은 턴은 서버도 env도 없다
    p = profile.of("nova").with_harness(e._check_harness(_h(home, ()), "nova", "files"), {})
    assert "moonlet_share" not in p.servers() and p.env == ()


def _nova(e, home, target="stock", tools=profile.SHARE_TOOLS, **kw):
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target=target)["id"]
    e.harnesses[sid] = _h(home, tools, **kw)
    return sid


def test_share_file_writes_outbox_and_emits_file_line(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    home = tmp_path / "home"
    home.mkdir()
    sid = _nova(e, home)
    out = asyncio.run(e.share_file(sid, 1, "save_file", {"name": "금은 시나리오.html", "content": REPORT}))
    assert out["ok"] and out["name"] == "금은 시나리오.html" and "[받기]" in out["note"]
    ev = [x for x in e.store.events_of(sid, ("file",))][-1]["data"]
    assert ev["name"] == "금은 시나리오.html" and e.file_path(sid, ev["path"]).read_text() == REPORT  # 엔진 받기 길이 내준다
    # 같은 이름은 덮지 않고 새 번호 · 확장자가 없거나 낯설면 .html
    again = asyncio.run(e.share_file(sid, 1, "save_file", {"name": "금은 시나리오.html", "content": "<p>2</p>"}))
    assert again["ok"] and e.file_path(sid, e.store.events_of(sid, ("file",))[-1]["data"]["path"]).read_text() == "<p>2</p>"
    assert asyncio.run(e.share_file(sid, 1, "save_file", {"name": "보고서", "content": "x"}))["name"] == "보고서.html"
    assert asyncio.run(e.share_file(sid, 1, "save_file", {"name": "../../a.sh", "content": "x"}))["name"] == "a.sh.html"
    assert asyncio.run(e.share_file(sid, 1, "save_file", {"name": "표.csv", "content": "a,b"}))["name"] == "표.csv"
    # 빈 내용·너무 큼은 거절(쓰지 않는다)
    n = len(e.store.events_of(sid, ("file",)))
    assert asyncio.run(e.share_file(sid, 1, "save_file", {"name": "a.html", "content": " "}))["ok"] is False
    big = "가" * (share_mcp.CONTENT_MAX // 3 + 1)
    assert asyncio.run(e.share_file(sid, 1, "save_file", {"name": "a.html", "content": big}))["ok"] is False
    assert len(e.store.events_of(sid, ("file",))) == n


def test_share_file_refuses_guest_griffin_and_unloaded(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    home = tmp_path / "home"
    home.mkdir()
    guest = _nova(e, home, "news.article:3:u2", sender={"id": 2, "name": "가족", "menu": "기사 토론"})  # 가족 대화
    unloaded = _nova(e, home, "stock", tools=profile.TF_TOOLS)  # 이번 턴에 안 실음
    griffin = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude")["id"]
    for sid in (guest, unloaded, griffin):
        got = asyncio.run(e.share_file(sid, 1, "save_file", {"name": "a.html", "content": REPORT}))
        assert got == {"ok": False, "error": "이 대화는 파일을 보낼 수 없다"}, sid
        assert not e.store.events_of(sid, ("file",))
    assert not (cfg.data_dir / "outbox").exists() or not any((cfg.data_dir / "outbox").rglob("*.html"))


def test_chat_shows_file_line_with_fresh_owner_link():
    """대화 화면은 그릴 때마다 링크를 새로 서명한다 — 대화를 나중에 다시 열어도 [받기]가 열린다(10분 링크가 답 글에 박히지 않음)."""
    secret = "s" * 32
    path = "/data/cc/outbox/7/1-금은.html"
    item = cc_view.line_item({"kind": "file", "data": {"name": "금은.html", "path": path}},
                             lambda p: cc.file_link(secret, 1, 7, p), None)
    assert item["type"] == "file" and item["name"] == "금은.html" and item["url"].startswith("/api/cc/file?")
    q = httpx.URL(item["url"]).params
    assert cc.check_link(secret, 1, 7, path, int(q["exp"]), q["sig"])


def test_owner_link_opens_html_inline_sandboxed(client, monkeypatch):  # noqa: F811
    """서명 링크 → 200 · text/html inline · 스크립트 sandbox(#823). 가족 계정 앞 링크는 403."""
    login(client, OWNER)
    with client.app.state.db.open() as s:
        owner = s.scalars(select(User).where(User.email == OWNER)).one().id
    seen = []

    def engine(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.url.params["path"]))
        body = REPORT.encode()
        return httpx.Response(200, stream=httpx.ByteStream(body), headers={"content-length": str(len(body))})

    real = httpx.AsyncClient
    monkeypatch.setattr(cc_router.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(engine), **kw))
    monkeypatch.setattr(cc_router.cc, "engine_token", lambda f: "t")
    path = "/x/outbox/7/1-금은 시나리오.html"
    r = client.get(cc.file_link(client.app.state.settings.jwt_secret, owner, 7, path))
    assert r.status_code == 200 and r.text == REPORT
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert r.headers["content-disposition"].startswith("inline;")
    assert r.headers["content-security-policy"] == "sandbox"
    assert seen == [("/v1/sessions/7/file", path)]
    assert client.get(cc.file_link(client.app.state.settings.jwt_secret, owner + 99, 7, path)).status_code == 403


def test_mcp_server_relays_save_file(monkeypatch):
    sent = []
    monkeypatch.setattr(share_mcp, "_post", lambda path, body, env: sent.append((path, body)) or {"ok": True, "name": "a.html"})
    listed = share_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert [t["name"] for t in listed] == ["save_file"]
    out = share_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "save_file", "arguments": {"name": "a", "content": "x"}}}, {})
    assert sent == [("/v1/hook/share", {"op": "save_file", "args": {"name": "a", "content": "x"}})] and "isError" not in out["result"]
    monkeypatch.setattr(share_mcp, "_post", lambda *a: {"ok": False, "error": "이 대화는 파일을 보낼 수 없다"})
    assert share_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "save_file", "arguments": {}}}, {})["result"]["isError"]
    assert share_mcp.handle({"id": 4, "method": "tools/call", "params": {"name": "rm"}}, {})["error"]["code"] == -32602
