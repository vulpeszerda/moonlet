"""미리보기 관문·moonlet_preview(집주인 지시 LEADER-1472, 설계 AR-69 PR-1).

길: 그리핀 moonlet_preview open(port) → preview_mcp → 엔진 /v1/hook/preview(Engine.preview_tool) → Previews.open(cwd·막은 포트 확인)
→ 서버가 /v1/previews/{id}/ticket으로 60초 한 번 쓰는 표 → 관문 /__moonlet/open?t= → `__Host-mlpv` 쿠키 → 개발 서버로 넘김(HTTP·WebSocket).
개발 서버는 진짜 uvicorn(가짜 앱), 관문도 진짜 uvicorn으로 띄워 소켓으로 부른다.
"""

import asyncio
import contextlib
import os
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route, WebSocketRoute
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import InvalidStatus

from moonlet_server.ccengine import gate, preview, preview_mcp, profile, runner
from moonlet_server.ccengine.preview import COOKIE, Previews

from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine

DOMAIN = "stella-forge.com"


def _sock() -> socket.socket:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    return s


class _Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        yield


@contextlib.asynccontextmanager
async def _serve(app):
    """app을 진짜 uvicorn으로 127.0.0.1 빈 포트에 띄우고 포트를 준다."""
    s = _sock()
    srv = _Quiet(uvicorn.Config(app, log_config=None, access_log=False, lifespan="off"))
    task = asyncio.create_task(srv.serve(sockets=[s]))
    while not srv.started:
        await asyncio.sleep(0.01)
    try:
        yield s.getsockname()[1]
    finally:
        srv.should_exit = True
        await task


def _dev_app(port_box: dict):
    """가짜 개발 서버: 받은 머리글을 돌려주고 · 오래 캐시하라고 하고 · localhost로 리다이렉트하고 · WebSocket 되울림(vite-hmr 하위 프로토콜)."""
    async def echo(request):
        return JSONResponse({"headers": dict(request.headers), "path": request.url.path, "query": request.url.query,
                             "body": (await request.body()).decode()}, headers={"cache-control": "public, max-age=3600"})

    async def redir(request):
        return RedirectResponse(f"http://localhost:{port_box['port']}/echo?x=1", status_code=302)

    async def ws(websocket):
        await websocket.accept(subprotocol="vite-hmr" if "vite-hmr" in websocket.scope.get("subprotocols", []) else None)
        await websocket.send_text("connected")
        while True:
            try:
                msg = await websocket.receive_text()
            except Exception:  # noqa: BLE001
                return
            await websocket.send_text(f"echo:{msg}")

    return Starlette(routes=[Route("/echo", echo, methods=["GET", "POST"]), Route("/redir", redir), WebSocketRoute("/ws", ws)])


def _pv(tmp_path, **kw) -> Previews:
    """lsof 대신 '그 포트 주인 = 이 프로세스, 작업 폴더 = tmp_path/repo'."""
    return Previews(DOMAIN, {8793, 8794}, listeners=lambda port: [os.getpid()], cwd_of=lambda pid: str(tmp_path / "repo"), **kw)


def test_open_checks_port_owner_folder_and_blocked(tmp_path):
    (tmp_path / "repo/sub").mkdir(parents=True)
    notes = []
    pv = _pv(tmp_path, emit=lambda sid, text, data: notes.append((sid, text, data)))
    roots = [str(tmp_path / "repo")]

    async def go():
        async with _serve(_dev_app({})) as port:
            for bad in ("5173", 5173.0, True, 80, 70000, None):
                assert (await pv.open(1, bad, "", roots))["ok"] is False, bad
            for blocked in (8790, 8792, 8793, 8794, 8443, 20000):
                out = await pv.open(1, blocked, "", roots)
                assert out["ok"] is False and "막아 둔" in out["error"], blocked
            assert "밖" in (await pv.open(1, port, "", [str(tmp_path / "other")]))["error"]  # 세션 폴더 밖 프로세스
            out = await pv.open(1, port, "  가계부   새 화면 ", roots)
            assert out["ok"] and out["port"] == port and out["title"] == "가계부 새 화면"
            assert out["url"] == f"https://pv-{out['id']}.{DOMAIN}" and preview.ID_RE.match(out["id"])
            again = await pv.open(1, port, "", roots)  # 같은 세션 같은 포트는 하나
            assert again["already"] and again["id"] == out["id"] and len(pv.items) == 1
            return out

    out = asyncio.run(go())
    assert notes == [(1, f"🌐 미리보기 열림 — 가계부 새 화면(포트 {out['port']}). 앱의 미리보기 화면에서 열어요",
                      {"preview": out["id"], "preview_state": "open", "title": "가계부 새 화면", "port": out["port"]})]
    assert "public_url" not in out  # 그리핀 도구 답(view)에는 공개 링크 칸이 없다(UP-445 A) — 서버 목록 API에만
    # 듣는 프로세스가 없거나 작업 폴더를 못 읽으면 거절
    none = Previews(DOMAIN, listeners=lambda port: [], cwd_of=lambda pid: "/")
    assert "없다" in asyncio.run(none.open(1, 5555, "", roots))["error"]
    blind = Previews(DOMAIN, listeners=lambda port: [1], cwd_of=lambda pid: None)
    assert "읽지 못해" in asyncio.run(blind.open(1, 5555, "", roots))["error"]
    # 루프백에서 안 받는 포트(듣는 프로세스는 있다고 해도)는 거절
    free = _sock()
    dead = free.getsockname()[1]
    free.close()
    assert "연결을 받지" in asyncio.run(_pv(tmp_path).open(1, dead, "", roots))["error"]


def test_real_lsof_reads_owner_and_cwd(tmp_path):
    """설계 12절 '엔진에서 lsof로 포트 주인 cwd를 읽을 수 있나' — 진짜 lsof로 띄운 서버의 pid·작업 폴더를 읽는다."""
    if not os.path.exists(preview.LSOF):
        pytest.skip("lsof 없음")
    s = _sock()
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=tmp_path,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 10
        while time.time() < end and not preview.lsof_listeners(port):
            time.sleep(0.1)
        assert preview.lsof_listeners(port) == [proc.pid]
        assert os.path.realpath(preview.lsof_cwd(proc.pid)) == os.path.realpath(tmp_path)
        assert preview.inside(preview.lsof_cwd(proc.pid), [str(tmp_path)])
        assert not preview.inside(preview.lsof_cwd(proc.pid), [str(tmp_path / "x")])
    finally:
        proc.terminate()
        proc.wait()


def test_ticket_is_one_time_short_lived_and_per_preview(tmp_path):
    pv = _pv(tmp_path)
    a = preview.Preview("aaaaaaaa", 1, 5000, "a", (1,), "127.0.0.1")
    b = preview.Preview("bbbbbbbb", 1, 5001, "b", (1,), "127.0.0.1")
    pv.items.update({a.id: a, b.id: b})
    t = pv.ticket(a.id)
    assert t["expires_in"] == 60 and t["url"] == f"https://pv-aaaaaaaa.{DOMAIN}/__moonlet/open?t={t['ticket']}"
    assert pv.redeem(b, t["ticket"]) is None  # 다른 미리보기에서는 안 통하고, 써 버린다
    assert pv.redeem(a, t["ticket"]) is None
    t2 = pv.ticket(a.id)["ticket"]
    c = pv.redeem(a, t2)
    assert c and pv.has_cookie(a, c) and not pv.has_cookie(b, c)
    assert pv.redeem(a, t2) is None  # 한 번만
    t3 = pv.ticket(a.id)["ticket"]
    pv.tickets[t3] = (a.id, time.time() - 1)  # 지난 표
    assert pv.redeem(a, t3) is None
    assert pv.ticket("zzzzzzzz") is None
    t4 = pv.ticket(a.id)["ticket"]
    pv.close(a.id, "x")  # 닫으면 표도 무효
    assert t4 not in pv.tickets


def test_public_link_expiry_required_revoke_and_replace(tmp_path):
    pv = _pv(tmp_path)
    a = preview.Preview("aaaaaaaa", 1, 5000, "a", (1,), "127.0.0.1")
    pv.items[a.id] = a
    for bad in (None, 0, 25, 1.5, "1", True, -1):  # 만료 없음·24시간 초과·정수 아님은 거절
        with pytest.raises(ValueError):
            pv.make_public(a.id, bad)
    assert pv.make_public("zzzzzzzz", 1) is None
    link = pv.make_public(a.id, 1)
    k = link["url"].split("k=", 1)[1]
    assert link["url"].startswith(f"https://pv-aaaaaaaa.{DOMAIN}/__moonlet/share?k=") and len(k) >= 40  # 128비트 넘게
    assert abs(link["expires_at"] - (time.time() + 3600)) < 5 and pv.view(a)["public_expires_at"] == link["expires_at"]
    c1, age = pv.redeem_public(a, k)
    c2, _ = pv.redeem_public(a, k)  # 같은 링크를 여러 사람이 연다
    assert pv.has_cookie(a, c1) and pv.has_cookie(a, c2) and 3590 <= age <= 3600
    assert pv.redeem_public(a, "wrong") is None
    new = pv.make_public(a.id, 6)  # 다시 만들면 옛 링크·쿠키는 끊긴다
    assert pv.redeem_public(a, k) is None and not pv.has_cookie(a, c1)
    k2 = new["url"].split("k=", 1)[1]
    c3, _ = pv.redeem_public(a, k2)
    a.public = (k2, time.time() - 1)  # 만료되면 쿠키도 무효
    assert not pv.has_cookie(a, c3) and a.public is None and pv.view(a)["public_expires_at"] is None
    pv.make_public(a.id, 24)
    c4, _ = pv.redeem_public(a, a.public[0])
    assert pv.revoke_public(a.id) and not pv.has_cookie(a, c4) and a.public is None
    assert pv.revoke_public("zzzzzzzz") is False


def test_host_must_be_pv_id_under_domain(tmp_path):
    pv = _pv(tmp_path)
    a = preview.Preview("abcd1234", 1, 5000, "a", (1,), "127.0.0.1")
    pv.items[a.id] = a
    assert pv.by_host(f"pv-abcd1234.{DOMAIN}") is a
    assert pv.by_host(f"PV-ABCD1234.{DOMAIN}:443") is a
    for bad in (f"abcd1234.{DOMAIN}", f"pv-abcd1234.evil.com", f"pv-abcd1234.x.{DOMAIN}", f"pv-ffff0000.{DOMAIN}",
                f"moonlet.{DOMAIN}", f"pv-../.{DOMAIN}", "", f"pv-abcd1234.{DOMAIN}.evil.com"):
        assert pv.by_host(bad) is None, bad


def test_gateway_http_auth_headers_cache_and_redirect(tmp_path):
    (tmp_path / "repo").mkdir()
    pv = _pv(tmp_path)
    box: dict = {}

    async def go():
        async with _serve(_dev_app(box)) as dev, _serve(preview.gateway_app(lambda: pv)) as gw:
            box["port"] = dev
            out = await pv.open(1, dev, "t", [str(tmp_path / "repo")])
            host = f"pv-{out['id']}.{DOMAIN}"
            base = f"http://127.0.0.1:{gw}"
            async with httpx.AsyncClient(base_url=base, headers={"host": host}) as c:
                assert (await c.get("/echo", headers={"host": f"pv-00000000.{DOMAIN}"})).status_code == 404
                assert (await c.get("/echo", headers={"host": f"moonlet.{DOMAIN}"})).status_code == 404
                r = await c.get("/echo")  # 쿠키 없음
                assert r.status_code == 401 and r.headers["cache-control"] == "private, no-store"
                assert (await c.get("/__moonlet/open?t=nope")).status_code == 403
                t = pv.ticket(out["id"])["ticket"]
                r = await c.get(f"/__moonlet/open?t={t}")
                assert r.status_code == 302 and r.headers["location"] == "/"
                sc = r.headers["set-cookie"]
                assert sc.startswith(f"{COOKIE}=") and "Domain" not in sc
                assert all(x in sc for x in ("Path=/", "Secure", "HttpOnly", "SameSite=Lax", "Max-Age="))
                cookie = sc.split(";", 1)[0].split("=", 1)[1]
                assert (await c.get(f"/__moonlet/open?t={t}")).status_code == 403  # 표는 한 번만
                hdr = {"cookie": f"theme=dark; {COOKIE}={cookie}", "authorization": "Bearer moonlet-login",
                       "cf-access-jwt-assertion": "x", "x-keep": "1"}
                r = await c.get("/echo?q=1", headers=hdr)
                assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
                seen = r.json()
                h = seen["headers"]
                assert seen["path"] == "/echo" and seen["query"] == "q=1"
                assert h["host"] == f"localhost:{dev}" and h["x-forwarded-host"] == host and h["x-forwarded-proto"] == "https"
                assert h["cookie"] == "theme=dark" and "authorization" not in h and "cf-access-jwt-assertion" not in h
                assert h["x-keep"] == "1"
                r = await c.post("/echo", headers=hdr, content=b"hello")
                assert r.json()["body"] == "hello"
                r = await c.get("/redir", headers=hdr)  # 개발 서버의 localhost 리다이렉트 → 미리보기 주소
                assert r.status_code == 302 and r.headers["location"] == f"https://{host}/echo?x=1"
                # 공개 링크: 로그인 없이 열리고, 끊으면 그 쿠키도 막힌다
                link = pv.make_public(out["id"], 1)
                async with httpx.AsyncClient(base_url=base, headers={"host": host}) as guest:
                    r = await guest.get(link["url"].split(host, 1)[1])
                    assert r.status_code == 302 and r.headers["location"] == "/"
                    gc = r.headers["set-cookie"].split(";", 1)[0]
                    assert "Max-Age=" in r.headers["set-cookie"] and "Domain" not in r.headers["set-cookie"]
                    assert (await guest.get("/echo", headers={"cookie": gc})).status_code == 200
                    pv.revoke_public(out["id"])
                    assert (await guest.get("/echo", headers={"cookie": gc})).status_code == 401
                    r = await guest.get(link["url"].split(host, 1)[1])
                    assert r.status_code == 403 and "링크가 끊겼어요" in r.text
                # 안내 페이지는 Moonlet 빈 화면 꼴(아이콘 · 굵은 한 줄 · 회색 설명, UX 명세 4절)
                r = await c.get("/", headers={"host": f"pv-00000000.{DOMAIN}"})
                assert "<svg" in r.text and "class=t>미리보기가 닫혔어요</p>" in r.text and "class=d>" in r.text
                # 다른 미리보기의 쿠키는 안 통한다
                pv.items["ffffffff"] = preview.Preview("ffffffff", 2, dev, "o", (1,), "127.0.0.1")
                r = await c.get("/echo", headers={"host": f"pv-ffffffff.{DOMAIN}", "cookie": f"{COOKIE}={cookie}"})
                assert r.status_code == 401
                # 개발 서버가 꺼지면 '서버가 꺼져 있어요'
                p = pv.items[out["id"]]
                p.port = _closed_port()
                r = await c.get("/echo", headers=hdr)
                assert r.status_code == 502 and p.down_since is not None and "개발 서버가 꺼져 있어요" in r.text

    asyncio.run(go())


def _closed_port() -> int:
    s = _sock()
    port = s.getsockname()[1]
    s.close()
    return port


def test_gateway_websocket_relays_with_subprotocol(tmp_path):
    """HMR처럼 WebSocket이 관문을 지나 되울리고, 하위 프로토콜(vite-hmr)이 이어지고, 쿠키가 없으면 막힌다. 열린 동안은 ws 수를 센다."""
    (tmp_path / "repo").mkdir()
    pv = _pv(tmp_path)

    async def go():
        async with _serve(_dev_app({})) as dev, _serve(preview.gateway_app(lambda: pv)) as gw:
            out = await pv.open(1, dev, "t", [str(tmp_path / "repo")])
            p = pv.items[out["id"]]
            host = f"pv-{out['id']}.{DOMAIN}"
            cookie = pv.redeem(p, pv.ticket(p.id)["ticket"])
            uri = f"ws://{host}:{gw}/ws"  # Host 머리글은 미리보기 이름, 실제 연결은 127.0.0.1(터널이 하는 것과 같음)
            with pytest.raises(InvalidStatus):
                async with ws_connect(uri, host="127.0.0.1", port=gw):
                    pass
            with pytest.raises(InvalidStatus):
                async with ws_connect(uri, host="127.0.0.1", port=gw, additional_headers={"Cookie": f"{COOKIE}=wrong"}):
                    pass
            async with ws_connect(uri, host="127.0.0.1", port=gw, subprotocols=["vite-hmr"],
                                  additional_headers={"Cookie": f"{COOKIE}={cookie}"}) as w:
                assert w.subprotocol == "vite-hmr"
                assert await w.recv() == "connected"
                await w.send("hi")
                assert await w.recv() == "echo:hi"
                assert p.ws == 1
                await pv.sweep(time.time() + pv.idle + 1)  # WebSocket이 열려 있으면 30분이 지나도 안 닫는다
                assert p.id in pv.items
            for _ in range(50):
                if p.ws == 0:
                    break
                await asyncio.sleep(0.05)
            assert p.ws == 0

    asyncio.run(go())


def test_lifetime_idle_max_age_and_down(tmp_path):
    notes = []
    pv = _pv(tmp_path, emit=lambda sid, text, data: notes.append((sid, text, data["preview_state"])))

    async def go():
        async with _serve(_dev_app({})) as dev:
            now = time.time()
            idle = preview.Preview("aaaaaaaa", 1, dev, "idle", (1,), "127.0.0.1", created=now, last_seen=now - pv.idle - 1)
            old = preview.Preview("bbbbbbbb", 1, dev, "old", (1,), "127.0.0.1", created=now - pv.max_age - 1, last_seen=now)
            live = preview.Preview("cccccccc", 1, dev, "live", (1,), "127.0.0.1", created=now, last_seen=now)
            down = preview.Preview("dddddddd", 1, _closed_port(), "down", (1,), "127.0.0.1", created=now, last_seen=now)
            pv.items.update({x.id: x for x in (idle, old, live, down)})
            await pv.sweep(now)
            assert set(pv.items) == {"cccccccc", "dddddddd"} and down.down_since == now  # 꺼짐은 5분을 기다린다
            await pv.sweep(now + 60)
            assert "dddddddd" in pv.items
            await pv.sweep(now + pv.down_limit + 1)
            assert set(pv.items) == {"cccccccc"}

    asyncio.run(go())
    assert [(t.split(" — ")[1].split(":")[0], s) for _, t, s in notes] == [("idle", "closed"), ("old", "closed"), ("down", "closed")]
    assert "30분 동안" in notes[0][1] and "12시간" in notes[1][1] and "5분 넘게" in notes[2][1]


def test_close_session_closes_previews_and_stops_dev_server(tmp_path):
    """세션을 닫으면 그 세션 미리보기를 닫고, 등록 때의 프로세스가 아직 그 포트를 들으면 끈다(nohup 서버는 세션을 닫아도 남는다 — 실측)."""
    port = _closed_port()
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=tmp_path,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pv = Previews(DOMAIN, listeners=lambda p: [proc.pid] if p == port else [], cwd_of=lambda pid: str(tmp_path))
    try:
        async def go():
            for _ in range(100):
                if await preview.reachable(port):
                    break
                await asyncio.sleep(0.05)
            out = await pv.open(7, port, "", [str(tmp_path)])
            other = preview.Preview("eeeeeeee", 8, 1, "남의 세션", (proc.pid,), "127.0.0.1")
            pv.items[other.id] = other
            assert await pv.close_session(7) == 1
            assert out["id"] not in pv.items and other.id in pv.items

        asyncio.run(go())
        proc.wait(timeout=10)
        assert proc.returncode is not None
    finally:
        if proc.poll() is None:
            proc.kill()


def test_engine_tool_griffin_only_and_session_folder(cfg, tmp_path, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    repo = tmp_path / "work/demo"
    repo.mkdir(parents=True)
    rid = e.store.add_repo("demo", str(repo))["id"]
    sid = e.store.add_session(rid, "x", None, None, "claude")["id"]
    nova = e.store.add_session(0, "노바", None, None, "claude", scope="nova", target="stock")["id"]
    seen = []

    async def fake_open(s, port, title, roots):
        seen.append((s, port, title, roots))
        return {"ok": True, "id": "abcd1234"}

    monkeypatch.setattr(e.previews, "open", fake_open)
    out = asyncio.run(e.preview_tool(sid, 1, "open", {"port": 5173, "title": "새 화면"}))
    assert out["ok"] and "미리보기 화면" in out["note"] and seen == [(sid, 5173, "새 화면", [str(repo)])]
    assert asyncio.run(e.preview_tool(nova, 1, "open", {"port": 5173})) == {"ok": False, "error": "이 대화는 미리보기를 열 수 없다"}
    assert asyncio.run(e.preview_tool(sid, 1, "share", {}))["ok"] is False
    # 목록·닫기는 이 세션 것만
    mine = preview.Preview("aaaaaaaa", sid, 5173, "a", (1,), "127.0.0.1")
    theirs = preview.Preview("bbbbbbbb", sid + 99, 5174, "b", (1,), "127.0.0.1")
    e.previews.items.update({mine.id: mine, theirs.id: theirs})
    assert [p["id"] for p in asyncio.run(e.preview_tool(sid, 1, "list", {}))["previews"]] == ["aaaaaaaa"]
    assert asyncio.run(e.preview_tool(sid, 1, "close", {"id": "bbbbbbbb"}))["ok"] is False
    assert asyncio.run(e.preview_tool(sid, 1, "close", {"id": "aaaaaaaa"})) == {"ok": True, "closed": "aaaaaaaa"}
    notes = [x["data"] for x in e.store.events_of(sid, ("notice",))]
    assert notes[-1] == {"text": "🌐 미리보기를 닫았어요 — a: 그리핀이 닫았어요", "preview": "aaaaaaaa", "preview_state": "closed",
                         "title": "a", "port": 5173}
    # 도구 목록 답에도 공개 링크 칸이 없다(UP-445 A)
    assert all("public_url" not in p for p in asyncio.run(e.preview_tool(sid, 1, "list", {}))["previews"])
    # 세션 보관(close)도 그 세션 미리보기를 닫는다
    closed = []
    monkeypatch.setattr(e.previews, "close_session", lambda s, kill=True: closed.append(s) or asyncio.sleep(0, 0))
    asyncio.run(e.close(sid))
    assert closed == [sid]


def test_server_api_lists_tickets_and_closes(cfg):  # noqa: F811
    from fastapi.testclient import TestClient

    from moonlet_server.ccengine.api import create_engine_app

    app = create_engine_app(cfg, "server-token-123456", "hook-token-123456")
    repo = cfg.repo_root / "work/demo"
    repo.mkdir(parents=True)
    with TestClient(app) as c:
        auth = {"authorization": "Bearer server-token-123456"}
        hook = {"authorization": "Bearer hook-token-123456"}
        e = app.state.engine
        sid = e.store.add_session(e.store.add_repo("demo", str(repo))["id"], "가계부 화면", None, None, "claude")["id"]
        pv = e.previews
        pv.items["abcd1234"] = preview.Preview("abcd1234", sid, 5173, "a", (1,), "127.0.0.1", created=time.time() - 60)
        pv.items["eeee0000"] = preview.Preview("eeee0000", 999, 5174, "b", (1,), "127.0.0.1")  # 세션이 없어진 것
        rows = c.get("/v1/previews", headers=auth).json()
        assert [(r["id"], r["session"], r["session_title"], r["repo"], r["port"]) for r in rows] == [
            ("eeee0000", 999, None, None, 5174), ("abcd1234", sid, "가계부 화면", "demo", 5173)]  # 최근에 연 것 먼저
        assert rows[1]["url"] == f"https://pv-abcd1234.{DOMAIN}" and rows[1]["app_link"] == "moonlet://preview?id=abcd1234"
        assert rows[1]["public_expires_at"] is None
        t = c.post("/v1/previews/abcd1234/ticket", headers=auth).json()
        assert t["expires_in"] == 60 and t["ticket"] in pv.tickets
        assert c.post("/v1/previews/zzzz/ticket", headers=auth).status_code == 404
        # 공개 링크: 만료 필수(1~24시간) · 끊기
        for bad in ({}, {"hours": 0}, {"hours": 48}, {"hours": "1"}):
            assert c.post("/v1/previews/abcd1234/public", headers=auth, json=bad).status_code == 400, bad
        link = c.post("/v1/previews/abcd1234/public", headers=auth, json={"hours": 6}).json()
        assert "/__moonlet/share?k=" in link["url"]
        listed = c.get("/v1/previews", headers=auth).json()[1]
        assert listed["public_expires_at"] == link["expires_at"] and listed["public_url"] == link["url"]  # [다시 공유](PR-2)
        assert rows[1]["public_url"] is None
        assert c.post("/v1/previews/zzzz/public", headers=auth, json={"hours": 1}).status_code == 404
        assert c.delete("/v1/previews/abcd1234/public", headers=auth).status_code == 204
        assert c.get("/v1/previews", headers=auth).json()[1]["public_expires_at"] is None
        assert c.get("/v1/previews", headers=auth).json()[1]["public_url"] is None
        # 훅 토큰(세션 안 에이전트)으로는 표·공개 링크를 못 받는다 — 스스로 바깥에 여는 링크를 만들 수 없게
        assert c.post("/v1/previews/abcd1234/ticket", headers=hook).status_code == 403
        assert c.post("/v1/previews/abcd1234/public", headers=hook, json={"hours": 1}).status_code == 403
        assert c.delete("/v1/previews/abcd1234", headers=auth).status_code == 204
        assert c.delete("/v1/previews/abcd1234", headers=auth).status_code == 404


def test_griffin_profile_carries_preview_tools_only():
    g = profile.PROFILES[profile.GRIFFIN]
    assert "moonlet_preview" in g.mcp and set(preview_mcp.TOOLS) <= set(g.tools)
    assert preview_mcp.TOOLS == ("mcp__moonlet_preview__open", "mcp__moonlet_preview__close", "mcp__moonlet_preview__list")
    for name in (profile.NOVA, profile.TF_MODULE):
        p = profile.PROFILES[name]
        assert "moonlet_preview" not in p.mcp and not set(preview_mcp.TOOLS) & set(p.tools + (p.tool_limit or ()))
    assert "moonlet_preview" in runner.mcp_servers()  # 다른 에이전트(codex·grok·kimi·opencode)도 같은 도구
    assert "mcp__moonlet_preview__open".startswith(gate.ENGINE_MCP)


def test_mcp_server_relays_and_has_no_public_link():
    sent = []
    import moonlet_server.ccengine.preview_mcp as m
    real = m._post
    m._post = lambda path, body, env: sent.append((path, body)) or {"ok": True, "id": "abcd1234"}
    try:
        listed = m.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
        assert [t["name"] for t in listed] == ["open", "close", "list"]
        assert listed[0]["inputSchema"]["required"] == ["port"] and set(listed[0]["inputSchema"]["properties"]) == {"port", "title"}
        out = m.handle({"id": 2, "method": "tools/call", "params": {"name": "open", "arguments": {"port": 5173}}}, {})
        assert sent == [("/v1/hook/preview", {"op": "open", "args": {"port": 5173}})] and "isError" not in out["result"]
        assert m.handle({"id": 3, "method": "tools/call", "params": {"name": "share"}}, {})["error"]["code"] == -32602
    finally:
        m._post = real
