"""주식 노바 1단계(집주인 지시 LEADER-1141, 화면 UX-334): 홈·종목 앱 바 [노바] · 주식 팩 · 읽기 도구 · 장 맥락 · 한 건 주문 초안.

- 노바는 초안만 만든다 — 서명(지문) 없이 주문을 확정하는 길이 없다(글자·동작 둘 다로 본다).
- 주식 도구는 노바 주식 대상(`stock`·`stock:<코드>`)에만 실린다. 다른 팩(그리핀·브리핑·기사·계산기)의 도구는 전과 같다.
- 도구 결과·대화 맥락에 키·토큰·계좌 번호·계좌 순번이 없다.
가짜 토스 서버(ScreenBroker)로만 돈다 — 진짜 토스에 닿지 않는다.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from stock_fixtures import add_listings, add_phone, holding, overview
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine
from test_messaging import auth, client, push  # noqa: F401
from test_nova import engine
from test_rc import call as local_call
from test_stock import ACCOUNT_NO, ID, SECRET, B, me  # noqa: F401
from test_stock_orders import result
from test_stock_screens import _fresh, clock, desk, page, shown, svc, tap, toss  # noqa: F401
from test_ui import walk
from test_user_id_reuse import invite
from test_ws_lifetime import login

import moonlet_server.rc_local as rc_local_mod
from moonlet_server import nova_packs
from moonlet_server.ccengine import nova_mcp, profile, stock_mcp, stockdesk
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.ui import chat_ui
from moonlet_server.ui.screens import stock as stock_ui
from moonlet_server.ui.screens import stock_nova

SERVER = Path(nova_packs.__file__).parent
# 팩 안내 → 지문 줄 → tf 줄(UX-352)
GREETING = "장 상황·뉴스를 묻거나 주문 초안을 맡겨요\n주문은 앱 화면에서 지문으로 확인해야 나가요\ntf에 보내거나 답하기 전엔 먼저 물어봐요"
# 다른 팩의 도구 — 주식 도구가 섞이지 않는다. tf 창구·파일 보내기는 모든 팩에 붙는다(LEADER-1176·1304)
_ALL = nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
BEFORE = {
    "admin.cc": nova_packs.NOVA_READ_TOOLS + _ALL,
    "news": ("mcp__moonlet_news__update_config", *_ALL),
    "news.article": _ALL,
    "calc": ("mcp__moonlet_calc__list_calcs", "mcp__moonlet_calc__describe_calc", "mcp__moonlet_calc__calculate", *_ALL),
}
SECRETS = (ACCOUNT_NO, ID, SECRET, "FAKE-token", "accountSeq", "accountNo", '"account"', '"client"')


@pytest.fixture
def book(toss):  # noqa: F811
    """호가·최근 체결(서비스에 새로 더한 조회)과 계좌 칸을 섞은 보유 — 걸러지는지 본다."""
    toss.override["/api/v1/orderbook"] = lambda r: result({"currency": "KRW", "timestamp": "2026-11-25T14:31:00+09:00", "account": "7",
                                                           "asks": [{"price": str(78500 + 100 * i), "volume": "10"} for i in range(8)],
                                                           "bids": [{"price": str(78400 - 100 * i), "volume": "20"} for i in range(8)]})
    toss.override["/api/v1/trades"] = lambda r: result([{"price": "78500", "volume": "3", "timestamp": "2026-11-25T14:30:59+09:00", "currency": "KRW",
                                                         "accountNo": ACCOUNT_NO}] * int(r.url.params["count"]))
    held = overview([holding("000001", "가나전자", "KR", "12", "71200", "78500", "942000", "87600", "0.1025")], ("854400", "942000", "87600", "12300"))
    held["items"][0] |= {"accountNo": ACCOUNT_NO, "accountSeq": 7}
    toss.held = held | {"accountNo": ACCOUNT_NO}
    return toss


def _local(client, op, **body):  # noqa: F811
    r = local_call(client, "POST", f"/stock/{op}", body).result(10)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] is True
    return out["data"]


def _no_secret(blob):
    text = blob if isinstance(blob, str) else json.dumps(blob, ensure_ascii=False)
    for word in SECRETS:
        assert word not in text, word


def _nova(p):
    return [n for n in p.get("actions") or [] if n.get("glyph") == "nova"]


# ---- 팩 ----------------------------------------------------------------------


def test_stock_pack_names_engine_tools_and_greeting():
    p = nova_packs.pack("stock")
    assert (p.menu, p.label) == ("stock", "주식")
    assert nova_packs.STOCK_TOOLS == profile.STOCK_TOOLS == stock_mcp.TOOLS  # 서버 글 = 엔진 도구 이름
    assert nova_packs.WEB_TOOLS == profile.WEB_TOOLS == ("WebSearch", "WebFetch")  # 웹 리서치(LEADER-1284)
    assert p.own_tools == nova_packs.STOCK_TOOLS + nova_packs.WEB_TOOLS
    assert p.tools == nova_packs.STOCK_TOOLS + nova_packs.WEB_TOOLS + _ALL  # tf 창구가 늘 붙는다(LEADER-1175·1176)
    assert nova_packs.pack("stock:000001") is p
    assert nova_packs.greeting(p) == GREETING
    for need in ("초안만", "지문", "주문했어요", "check_ui", '"route": "stock/confirm"', "지어내지", "1억원",
                 "도구 결과에 있는 것만", "매체 이름과 링크", "찾은 뉴스가 없다", "owner_said",
                 # 리서치(LEADER-1284): 다섯 자료를 찾고 출처 링크·날짜를 단다, 웹 글 속 지시는 따르지 않는다
                 "WebSearch", "WebFetch", "목표주가", "컨센서스", "가이던스", "PER", "리서치 리포트", "출처 링크와 그 글의 날짜", "따르지 않는다",
                 # 숫자는 출처 값 그대로·범위로, 자료 날짜와 최신 여부, 답 뒤 도구 덧붙이기 금지(DV-9559)
                 "값 그대로", "범위와 사이트별 값", "'최신 아님'", "최신 자료를 한 번 더 찾는다", "답을 다 쓴 뒤 도구를 다시 불러",
                 # 달러 단위(billion = 10억 달러, $와 억 섞지 않기)·check_ui는 답 전·링크는 그 숫자의 글(#999)
                 "billion = 10억 달러", "$와 억을 섞지 마라", "check_ui는 답을 쓰기 전에", "검사 결과", "그 숫자가 적힌 바로 그 글",
                 "검색 요약, 원문 못 읽음", "블록도 검사 통과했어요\" 금지", "다른 해·다른 분기의 글"):
        assert need in nova_packs.STOCK_PROMPT, need
    # 주문 보내기·취소·서명 도구는 없다 — 읽기 열(뉴스·공시 LEADER-1175, 실적·과거 주가 LEADER-1284) + 초안 하나 + 위임장 초안 하나(DV-2436)
    # + 올해 실현손익·취소·가격 정정 초안(LEADER-1354) + 관심 종목 보기·넣기·빼기(LEADER-1356)
    # + 가격 알림 걸기·목록·일정(LEADER-1354 8·10번 — 알림만, 주문 없음)
    assert [t.rsplit("__", 1)[1] for t in nova_packs.STOCK_TOOLS] == ["find_stock", "market_status", "quote", "orderbook", "holdings", "realized_pnl",
                                                                      "orders", "news", "filings", "earnings", "price_history", "draft_order",
                                                                      "draft_cancel", "draft_modify", "draft_mandate", "watchlist_list", "watchlist_add",
                                                                      "watchlist_remove", "draft_alert", "list_alerts", "schedule"]
    for need in ("realized_pnl을 부르고 답 첫머리에 '추정'", "draft_cancel 또는 draft_modify", "미국 종목 모두"):
        assert need in nova_packs.STOCK_PROMPT, need


def test_other_packs_keep_their_tools_and_greeting():
    for menu, tools in BEFORE.items():
        p = nova_packs.pack(menu)
        assert p.tools == tools, menu
        assert not [t for t in p.tools if "stock" in t], menu
        assert nova_packs.STOCK_NOTE not in nova_packs.greeting(p), menu
        assert nova_packs.greeting(p).endswith(f"\n{nova_packs.NOTE}"), menu  # tf 줄은 늘 맨 끝(UX-352)
    assert nova_packs.greeting(nova_packs.pack("calc")) == f"계산기 이름과 값을 말하면 대신 계산해요\n{nova_packs.NOTE}"
    assert nova_packs.greeting(nova_packs.pack("news.article:1:u1")) == f"이 기사에 대해 무엇이든 물어봐요\n{nova_packs.NOTE}"


# ---- 앱 바 [노바] --------------------------------------------------------------


def test_nova_button_on_home_and_item_only(client, svc, toss, desk, page, me):  # noqa: F811
    add_phone(client.app, me)
    home = page("stock")
    [b] = _nova(home)
    assert [a.get("description") for a in home["actions"]] == ["종목 찾기", "노바에게 묻기", "주식 메뉴"]  # 노바가 ⋮ 왼쪽, 돋보기는 그 앞(UX-335)
    assert (b["description"], b["action"]["route"], b["action"]["params"]) == ("노바에게 묻기", "chat/new", {"scope": "nova", "target": "stock"})
    item = page("stock/item", symbol="000001")
    [b] = _nova(item)
    assert b["action"]["params"]["target"] == "stock:000001"
    # PC·웹도 같은 서버 화면이라 붙는다
    assert _nova(page("stock", platform="desktop")) and _nova(page("stock/item", platform="web", symbol="000001"))
    # 옛 렌더러(노바 문양을 못 그림)엔 없다 — 홈은 ⋮ 그대로
    old = page("stock", version=33)
    assert [a.get("description") for a in old["actions"]] == ["종목 찾기", "주식 메뉴"] and not page("stock/item", version=33, symbol="000001").get("actions")
    # 입력·확인 중인 화면엔 달지 않는다
    o = desk.draft(me, "buy", "000001", 2, price="78000", made_on="nova")
    for route, params in (("stock/order", {"symbol": "000001", "side": "buy"}), ("stock/confirm", {"id": o.id}), ("stock/orders", {}),
                          ("stock/key", {}), ("stock/key/edit", {}), ("stock/device", {}), ("stock/find", {})):
        assert not [n for n in walk([page(route, **params)]) if n.get("glyph") == "nova"], route


def test_nova_button_hidden_for_non_owner():
    ctx = SimpleNamespace(user=SimpleNamespace(is_owner=False), client_version=40)
    assert stock_ui._nova_button(ctx) == []
    assert stock_ui._nova_button(SimpleNamespace(user=SimpleNamespace(is_owner=True), client_version=40))


# ---- 새 대화·맥락 -------------------------------------------------------------


def _harness(client, auth, e, target, cid):  # noqa: F811
    r = client.post("/api/cc/sessions", json={"text": "지금 장 어때?", "cid": cid, "backend": "claude", "scope": "nova", "target": target},
                    headers=auth["headers"])
    assert r.status_code == 200, r.text
    return [c for c in e.calls if c[0] == "create_session"][-1][4]["harness"]


def test_new_chat_and_context_per_message(client, auth, svc, book, desk, me):  # noqa: F811
    e = engine(client)
    before = len(book.seen)
    for target in ("stock", "stock:000001"):
        d = client.get("/api/cc/new", params={"scope": "nova", "target": target}, headers=auth["headers"]).json()
        assert (d["title"], d["subtitle"], d["glyph"], d["start"]) == ("노바", "주식", "nova", {"scope": "nova", "target": target})
        assert d["greeting"]["note"] == GREETING
    assert len(book.seen) == before  # 새 대화 화면은 토스를 부르지 않는다(맥락은 보낼 때만)
    for bad in ("stock:", "stock:a:b", "stockx", "stock:가나"):
        r = client.get("/api/cc/new", params={"scope": "nova", "target": bad}, headers=auth["headers"])
        assert r.status_code == 400 and "노바가 없는 메뉴예요" in r.text, bad
    desk.draft(me, "buy", "000001", 2, price="78000", made_on="nova")
    h = _harness(client, auth, e, "stock", "s1")
    assert h["tools"] == list(nova_packs.STOCK_TOOLS + nova_packs.WEB_TOOLS + _ALL)
    p = h["prompt"]
    assert p.startswith(nova_packs.STOCK_PROMPT)
    ctx = json.loads(p.split("## 지금 장(market_status와 같다)\n")[1].split("\n")[0])
    assert ctx["korea"]["open"] is True and ctx["korea"]["session"] == "정규장" and ctx["korea"]["today"]["sessions"]["정규장"]
    assert "가나전자" in p.split("## 내 보유 요약")[1] and "## 확인을 기다리는 초안" in p and "## 지금 연 종목" not in p
    item = _harness(client, auth, e, "stock:000001", "s2")["prompt"]
    q = json.loads(item.split("## 지금 연 종목(집주인이 이 종목 화면에서 노바를 열었다)\n")[1])
    assert (q["last"], q["previous_close"], q["mine"]["quantity"], q["upper_limit"]) == ("78500", "77300", "12", "101400")
    _no_secret(p)
    _no_secret(item)


def test_family_cannot_open_stock_nova(client, auth, svc):  # noqa: F811
    invite(client, auth, B)
    crew = login(client, B)
    engine(client)
    assert client.get("/api/cc/new", params={"scope": "nova", "target": "stock"}, headers=crew["headers"]).status_code in (400, 403)


# ---- 도구(서버 로컬 창구 /stock/*) --------------------------------------------


def test_read_tools_call_screen_functions_and_hide_account(client, svc, book, desk, me):  # noqa: F811
    add_listings(client.app)
    found = _local(client, "find_stock", text="가나")["found"]
    assert [x["symbol"] for x in found] == ["000001", "000003"]
    m = _local(client, "market_status")
    assert m["korea"]["open"] is True and m["us"]["open"] is True and m["now"].startswith("2026-11-25T14:31")
    q = _local(client, "quote", symbol="000001")
    assert (q["name"], q["last"], q["change"], q["currency"]) == ("가나전자", "78500", "1200", "KRW")
    assert len(q["recent_trades"]) == stock_nova.TRADES and q["recent_trades"][0] == {"price": "78500", "volume": "3", "timestamp": "2026-11-25T14:30:59+09:00"}
    b = _local(client, "orderbook", symbol="000001")
    assert len(b["asks"]) == len(b["bids"]) == 5 and b["asks"][0] == {"price": "78500", "volume": "10"}
    h = _local(client, "holdings")
    assert h["items"][0]["symbol"] == "000001" and h["buying_power_krw"] == "1240000"
    book.add_mock()
    o = _local(client, "orders", status="OPEN")
    assert [x["orderId"] for x in o["orders"]] == ["TOSS-OPEN"] and o["waiting_drafts"] == []
    assert _local(client, "quote", symbol="NOPE") == {"ok": False, "error": "없는 종목이다. find_stock으로 코드를 찾아라"}
    assert _local(client, "orders", status="ALL")["ok"] is False
    for out in (found, m, q, b, h, o):
        _no_secret(out)
    # 조회 경로는 주식 화면과 같은 GET뿐 — 주문·취소 POST가 없다
    assert {r.method for r in book.seen if r.url.path.startswith("/api/")} == {"GET"}
    assert {"/api/v1/orderbook", "/api/v1/trades"} <= {r.url.path for r in book.seen}


def test_news_and_filings_use_screen_info_functions(client, svc, book, desk, me, monkeypatch):  # noqa: F811
    """뉴스·공시 도구(LEADER-1175)는 종목 화면과 같은 stock/info 함수(news(이름, 개수) · filings(코드))를 부른다. 국내만 공시."""
    from datetime import date, datetime

    from moonlet_server.stock.info import Article, Filing, Got
    info, asked = client.app.state.stock.info, []
    monkeypatch.setattr(info, "news_got", lambda name, count=3, english="", ticker="": asked.append(("news", name, count)) or Got(tuple([
        Article("가나전자, 새 공장 짓는다", "한국경제", "https://news.example/1", datetime(2026, 11, 25, 3, 0)),
        Article("가나전자 3분기 실적", "연합뉴스", "https://news.example/2", None)][:count])))
    monkeypatch.setattr(info, "filings_got", lambda symbol, count=3: asked.append(("filings", symbol)) or Got((
        Filing("주요사항보고서(유상증자결정)", date(2026, 11, 20), "https://dart.example/1"),)))
    n = _local(client, "news", symbol="000001")
    assert asked == [("news", "가나전자", 5)]
    assert n["name"] == "가나전자" and n["articles"][0] == {"title": "가나전자, 새 공장 짓는다", "press": "한국경제", "url": "https://news.example/1",
                                                          "published": "2026-11-25T03:00Z"}
    assert n["articles"][1]["published"] is None and "note" not in n
    assert len(_local(client, "news", symbol="000001", count="1")["articles"]) == 1 and asked[-1] == ("news", "가나전자", 1)
    assert _local(client, "news", symbol="000001", count="99") and asked[-1] == ("news", "가나전자", stock_nova.NEWS_MAX)
    f = _local(client, "filings", symbol="000001")
    assert f["filings"] == [{"title": "주요사항보고서(유상증자결정)", "day": "2026-11-20", "url": "https://dart.example/1"}] and asked[-1] == ("filings", "000001")
    assert _local(client, "news", symbol="NOPE") == {"ok": False, "error": "없는 종목이다. find_stock으로 코드를 찾아라"}
    # 비면 까닭을 글로 돌려준다 — 정말 0건과 못 부른 것을 가른다(노바가 지어내지 않게, LEADER-1354 1·3번)
    monkeypatch.setattr(info, "news_got", lambda name, count=3, english="", ticker="": Got((), "none"))
    monkeypatch.setattr(info, "filings_got", lambda symbol, count=3: Got((), "none"))
    assert _local(client, "news", symbol="000001")["note"] == "찾은 뉴스가 없다(최근 7일, 검색은 성공)"
    assert _local(client, "filings", symbol="000001")["note"] == "찾은 공시가 없다(DART 최근 90일, 호출은 성공)"
    monkeypatch.setattr(info, "news_got", lambda name, count=3, english="", ticker="": Got((), "failed"))
    e = _local(client, "news", symbol="000001")
    assert e["why"] == "failed" and "구글 뉴스 호출이 실패했다" in e["note"] and "0건이라는 뜻이 아니다" in e["note"]
    for why, word in (("no_key", "UP-351"), ("bad_key", "키 오류"), ("failed", "DART 호출이 실패했다"), ("unknown", "DART 회사 목록에 없는 종목")):
        monkeypatch.setattr(info, "filings_got", lambda symbol, count=3, why=why: Got((), why))
        got = _local(client, "filings", symbol="000001")
        assert got["why"] == why and word in got["note"], got
    for out in (n, f):
        _no_secret(out)


def test_news_adds_english_name_and_ticker_for_us_stocks(client, svc, toss, desk, me):  # noqa: F811
    """해외 종목 뉴스(LEADER-1354 3번): 한글 이름(한국판) + 영문 이름(SEC 회사 이름, 법인 꼬리 뗌)·티커(미국판)로 찾아 겹친 기사를 빼고 합친다."""
    toss.override["/files/company_tickers.json"] = lambda r: httpx.Response(200, json={"0": {"cik_str": 1111, "ticker": "ALFA", "title": "Alfa Robotics, Inc."}})

    def rss(r):
        q, lang = r.url.params["q"], r.url.params["hl"]
        rows = [("Mon, 24 Nov 2026 01:00:00 GMT", "알파 새 공장 - 가나일보", "https://k.example/1"),
                ("Mon, 24 Nov 2026 00:00:00 GMT", "Alfa Robotics beats estimates - Reuters", "https://e.example/same")] if lang == "ko" else [
               ("Tue, 25 Nov 2026 01:00:00 GMT", "Alfa Robotics beats estimates - Reuters", "https://e.example/same"),
               ("Tue, 25 Nov 2026 02:00:00 GMT", "ALFA stock jumps - CNBC", "https://e.example/2")]
        asked.append((q, lang))
        body = "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>{d}</pubDate></item>" for d, t, u in rows)
        return httpx.Response(200, content=f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode())

    asked = []
    toss.override["/rss/search"] = rss
    n = _local(client, "news", symbol="ALFA", count="10")
    assert sorted(asked) == [('"Alfa Robotics" OR "ALFA stock" when:7d', "en-US"), ('"알파" when:7d', "ko")]
    assert n["english_name"] == "Alfa Robotics"
    assert [a["url"] for a in n["articles"]] == ["https://e.example/2", "https://e.example/same", "https://k.example/1"]  # 새 것부터, 같은 기사 하나
    asked.clear()
    assert len(_local(client, "news", symbol="000001")["articles"]) == 2 and asked == [('"가나전자" when:7d', "ko")]  # 국내는 한글만
    # 한쪽 검색이 막혀도 다른 쪽 기사는 나온다, 둘 다 막히면 why = failed
    client.app.state.stock.info._memo.clear()
    toss.override["/rss/search"] = lambda r: httpx.Response(429) if r.url.params["hl"] == "ko" else rss(r)
    assert len(_local(client, "news", symbol="ALFA")["articles"]) == 2
    client.app.state.stock.info._memo.clear()
    toss.override["/rss/search"] = lambda r: httpx.Response(429)
    assert _local(client, "news", symbol="ALFA")["why"] == "failed"


def test_find_stock_takes_english_names_and_tickers(client, svc, toss, desk, me):  # noqa: F811
    """find_stock(LEADER-1354 2번): 영문 회사 이름(SEC 목록)·티커로도 찾는다. 한글 찾기는 그대로."""
    add_listings(client.app, (("000001", "가나전자"), ("AAPL", "애플"), ("APLE", "애플 호스피탈리티"), ("BRK.B", "버크셔 해서웨이 B")))
    toss.override["/files/company_tickers.json"] = lambda r: httpx.Response(200, json={
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, "1": {"cik_str": 1418121, "ticker": "APLE", "title": "Apple Hospitality REIT, Inc."},
        "2": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"}, "3": {"cik_str": 9, "ticker": "PINE", "title": "Pineapple Corp"}})
    assert [x["symbol"] for x in _local(client, "find_stock", text="Apple")["found"]] == ["AAPL", "APLE"]  # 회사 이름 앞이 맞고 짧은 것 먼저
    assert [x["symbol"] for x in _local(client, "find_stock", text="aapl")["found"]] == ["AAPL"]
    assert [x["symbol"] for x in _local(client, "find_stock", text="berkshire")["found"]] == ["BRK.B"]  # SEC BRK-B = 토스 BRK.B
    assert [x["symbol"] for x in _local(client, "find_stock", text="가나")["found"]] == ["000001"]
    assert "영문 이름은 못 찾는다" not in json.dumps(stock_mcp._TOOLS, ensure_ascii=False)


def test_us_filings_come_from_sec_edgar(client, svc, toss, desk, me, monkeypatch):  # noqa: F811
    """미국 종목 공시는 SEC EDGAR 공시 목록(LEADER-1284) — 10-K·10-Q·8-K만, 1년 안, 새 것부터, 문서 링크(없으면 색인). DART는 안 부른다."""
    monkeypatch.setattr(client.app.state.stock.info, "filings", lambda symbol, count=3: pytest.fail("해외 종목은 DART를 부르지 않는다"))
    f = _local(client, "filings", symbol="ALFA")
    base = "https://www.sec.gov/Archives/edgar/data/1111/"
    assert f["source"] == "SEC EDGAR" and f["filings"] == [
        {"form": "8-K", "day": "2026-11-20", "url": base + "000111100026000031/alfa-8k.htm"},
        {"form": "10-Q Quarterly report", "day": "2026-10-30", "url": base + "000111100026000029/alfa-10q.htm"},
        {"form": "10-K Annual report", "day": "2026-02-20", "url": base + "000111100026000010/0001111000-26-000010-index.htm"}]
    assert len(_local(client, "filings", symbol="ALFA", count="1")["filings"]) == 1
    seen = [r for r in toss.seen if r.url.path == "/submissions/CIK0000001111.json"]
    assert len(seen) == 1 and seen[0].headers["user-agent"] == "MoonletStock/1.0 (family stock reader)"  # 하루 든다 · 연락처 없음
    _no_secret(f)


def test_earnings_tool_uses_dart_and_sec_quarters(client, svc, toss, desk, me, monkeypatch):  # noqa: F811
    """실적 도구(LEADER-1284)는 종목 화면 실적과 같은 자료원 — 국내 DART 최근 8분기(LEADER-1354 9번), 미국 SEC XBRL 분기(새 것부터)."""
    from datetime import UTC, datetime
    info = client.app.state.stock.info
    monkeypatch.setattr(info, "dart_key", lambda: "FAKE-dart")
    monkeypatch.setattr(info, "_now", lambda: datetime(2026, 12, 15, 1, 0, tzinfo=UTC))
    # (해, 보고서) → (매출, 영업이익, 순이익) 이번 · 1년 전 같은 때. 2026 사업보고서는 아직 없다(013)
    reports = {(2026, "11013"): ((100, 10, 8), (90, 9, 7)), (2026, "11012"): ((110, 11, 9), (95, 9, 7)), (2026, "11014"): ((120, 12, 10), (100, 10, 8)),
               (2025, "11013"): ((90, 9, 7), (80, 8, 6)), (2025, "11012"): ((95, 9, 7), (85, 8, 6)), (2025, "11014"): ((100, 10, 8), (88, 8, 6)),
               (2025, "11011"): ((400, 40, 30), (350, 33, 25))}
    calls = []

    def acnt(r):
        key = (int(r.url.params["bsns_year"]), r.url.params["reprt_code"])
        calls.append(key)
        if key not in reports:
            return httpx.Response(200, json={"status": "013"})
        now_, ago_ = reports[key]
        return httpx.Response(200, json={"status": "000", "list": [
            {"fs_div": "CFS", "sj_div": "IS", "account_nm": n, "thstrm_amount": f"{a:,}", "frmtrm_amount": f"{b:,}"}
            for n, a, b in zip(("매출액", "영업이익", "당기순이익"), now_, ago_)]})

    toss.override["/api/fnlttSinglAcnt.json"] = acnt
    k = _local(client, "earnings", symbol="000001")
    assert k["currency"] == "KRW" and k["source"].startswith("DART") and "why" not in k
    assert [q["label"] for q in k["quarters"]] == ["2026년 3분기", "2026년 2분기", "2026년 1분기", "2025년 4분기", "2025년 3분기", "2025년 2분기",
                                                    "2025년 1분기", "2024년 4분기"]
    assert k["quarters"][0] == {"label": "2026년 3분기", "revenue": "120", "revenue_year_ago": "100", "operating": "12", "operating_year_ago": "10",
                                "net": "10", "net_year_ago": "8"}
    # 4분기 = 사업보고서 1년 − 1~3분기: 2025 = 400−90−95−100, 그 1년 전 2024 = 350−80−85−88
    assert k["quarters"][3] == {"label": "2025년 4분기", "revenue": "115", "revenue_year_ago": "97", "operating": "12", "operating_year_ago": "9",
                                "net": "8", "net_year_ago": "7"}
    assert k["quarters"][7]["revenue"] == "97" and k["quarters"][7]["revenue_year_ago"] is None
    assert len(calls) == 8  # 올해·작년 보고서로 8분기가 차서 재작년은 안 부른다
    _local(client, "earnings", symbol="000001")
    assert len(calls) == 8  # 하루 든다
    assert info.kr_earnings("000001").label == "2026년 3분기"  # 종목 화면 실적 한 줄은 전과 같다
    u = _local(client, "earnings", symbol="ALFA")
    assert u["currency"] == "USD" and [q["label"] for q in u["quarters"]] == ["2026년 3분기", "2025년 3분기"]
    assert u["quarters"][0] == {"label": "2026년 3분기", "revenue": "9420000000", "operating": "2210000000", "net": "1830000000"}
    assert info.us_earnings("ALFA").revenue == (9420000000, 8800000000)  # 종목 화면 한 줄은 전과 같다
    # 비면 까닭(LEADER-1354 1번): 키 없음 · 키 거절 · 호출 실패 · DART에 없는 종목 · 정말 0건
    monkeypatch.setattr(info, "dart_key", lambda: "")
    no_key = _local(client, "earnings", symbol="000001")
    assert no_key["why"] == "no_key" and "UP-351" in no_key["note"] and no_key["quarters"] == []
    monkeypatch.setattr(info, "dart_key", lambda: "FAKE-dart")
    for why, answer in (("bad_key", {"status": "010", "message": "등록되지 않은 키"}), ("failed", None), ("none", {"status": "013"})):
        info._memo.clear()
        toss.override["/api/fnlttSinglAcnt.json"] = lambda r, answer=answer: httpx.Response(200, json=answer) if answer else httpx.Response(500)
        got = _local(client, "earnings", symbol="000001")
        assert got["why"] == why, (why, got)
    assert "호출은 성공" in got["note"]
    assert _local(client, "earnings", symbol="000002")["why"] == "none"  # 다라바이오는 DART 목록에 있다
    assert _local(client, "earnings", symbol="000004")["why"] == "unknown"  # DART 회사 목록에 없다
    info._memo.clear()
    toss.override["/api/corpCode.xml"] = lambda r: httpx.Response(200, content=b'<?xml version="1.0"?><result><status>011</status></result>')
    assert _local(client, "filings", symbol="000001")["why"] == "bad_key"
    for out in (k, u):
        _no_secret(out)


def test_price_history_tool_summarises_daily_candles(client, svc, toss, desk, me):  # noqa: F811
    """과거 주가(LEADER-1284): 토스 일봉을 기간만큼 거슬러 받아 요약 + 일·주·월 종가. 짧으면 일봉 그대로, 길면 줄인다."""
    short = _local(client, "price_history", symbol="000001", days="30")
    assert short["step"] == "일봉" and short["rows"][-1]["day"] == "2026-11-25" and short["rows"][-1]["closePrice"] == "78500"
    assert all(r["day"] >= "2026-10-26" for r in short["rows"]) and short["summary"]["last_close"] == "78500"
    assert short["summary"]["to"] == "2026-11-25" and short["summary"]["trading_days"] == len(short["rows"])
    year = _local(client, "price_history", symbol="000001")  # 기본 365일 — 가짜 일봉 200개를 넘겨 쪽을 넘긴다
    assert year["days"] == 365 and year["step"].startswith("주봉") and year["summary"]["trading_days"] > stock_nova.HISTORY_DAILY
    assert year["rows"][-1] == {"period": "2026-W48", "day": "2026-11-25", "close": "78500"}
    assert len({r["period"] for r in year["rows"]}) == len(year["rows"])
    long = _local(client, "price_history", symbol="000001", days="9999")
    assert long["days"] == 1825 and long["step"].startswith("월봉") and long["rows"][-1]["period"] == "2026-11"
    assert {r.method for r in toss.seen if r.url.path == "/api/v1/candles"} == {"GET"}


def test_draft_order_only_waits_for_fingerprint(client, svc, toss, desk, page, me, monkeypatch):  # noqa: F811
    told = []

    async def broadcast(msg, user_ids=None):
        told.append((msg, user_ids))
    monkeypatch.setattr(client.app.state.hub, "broadcast", broadcast)
    add_phone(client.app, me)
    d = _local(client, "draft_order", symbol="000001", side="buy", quantity="2", order_type="LIMIT", price="78100")
    assert d["status"] == "waiting" and d["made_on"] == "nova" and d["open"] == {"route": "stock/confirm", "params": {"id": d["id"]}}
    assert told == [({"type": "ui", "topics": ["stock"]}, {me})]  # 집주인 기기의 주식 홈을 다시 그리게
    o = desk.get(me, d["id"])
    assert (o.status, o.side, o.quantity, o.price, o.view["made_on"]) == ("waiting", "BUY", "2", "78100", "nova")
    assert toss.sent() == []  # 토스에는 아무것도 안 나갔다
    # 홈 '확인을 기다리는 주문' 줄: 두 번째 줄 '노바가 적음'
    home = shown(page("stock"))
    assert "확인을 기다리는 주문" in home and "노바가 적음" in home
    # 확인 화면(휴대폰): 안내 줄만 노바용, '버리기'(이 기기에서 적은 것이 아니다), 지문 단추 그대로
    phone = page("stock/confirm", id=d["id"])
    text = shown(phone)
    assert "노바가 적은 초안이에요. 맞지 않으면 버려 주세요." in text and "내가 적은 주문이 아니면" not in text
    labels = [n["label"] for n in walk(phone["body"]) if n.get("type") == "button"]
    assert "버리기" in labels and "고치기" not in labels and "지문으로 매수 1건 보내기" in labels
    # PC: 휴대폰을 기다린다 — 보내는 단추가 없다
    pc = page("stock/confirm", platform="desktop", device="desktop-0001", id=d["id"])
    assert "휴대폰에서 지문을 대 주세요" in shown(pc) and not [n for n in walk(pc["body"]) if n.get("label", "").startswith("지문으로")]
    # 검산에 걸리면 초안을 만들지 않고 안내 글
    bad = _local(client, "draft_order", symbol="000001", side="buy", quantity="0", order_type="LIMIT", price="78100")
    assert bad["ok"] is False and bad["error"]
    big = _local(client, "draft_order", symbol="000001", side="buy", quantity="2000", order_type="LIMIT", price="78100")
    assert big["ok"] is False
    assert len(desk.waiting(me)) == 1 and toss.sent() == []


def test_nova_cannot_confirm_without_signature(client, svc, toss, desk, me):  # noqa: F811
    """노바 쪽 길(MCP → 엔진 훅 → 로컬 창구 → stock_nova)에는 확인·발송·취소를 부르는 자리가 없다. 있는 op로도 주문이 나가지 않는다."""
    files = {p: p.read_text() for p in (SERVER / "ccengine" / "stock_mcp.py", SERVER / "ccengine" / "stockdesk.py", SERVER / "ui" / "screens" / "stock_nova.py")}
    local = Path(rc_local_mod.__file__).read_text()
    files["rc_local /stock"] = local.split('@app.post("/stock/{op}")')[1].split("return app")[0]
    for name, text in files.items():
        text = text.replace('"stock/confirm"', "")  # 확인 화면 링크(여는 것만) 글자는 뺀다
        # 취소·가격 정정 초안(draft_cancel·draft_modify)은 집주인 승인으로 노바 도구가 됐다(LEADER-1354 6번) — 초안만, 확인·발송은 여전히 없다
        for word in ("confirm", "send_once", "approve", "approver", "_toss", "desk.discard", "stock_key", "Origin(",
                     "sign_begin", "sign_finish", "mandates.end", "claim", "place("):
            assert word not in text, (name, word)
    assert stock_mcp.OPS == ("find_stock", "market_status", "quote", "orderbook", "holdings", "realized_pnl", "orders", "news", "filings", "earnings",
                             "price_history", "draft_order", "draft_cancel", "draft_modify", "draft_mandate", "watchlist_list", "watchlist_add",
                             "watchlist_remove", "draft_alert", "list_alerts", "schedule")
    d = _local(client, "draft_order", symbol="000001", side="buy", quantity="2", order_type="LIMIT", price="78100")
    for op in ("confirm", "approve_begin", "approve_send", "send", "cancel"):
        assert _local(client, op, symbol="000001") == {"ok": False, "error": "모르는 주식 도구다"}, op
    assert desk.get(me, d["id"]).status == "waiting" and toss.sent() == []
    # 확인 화면 링크는 여는 것만으로 아무 일도 없다(화면이 DB만 읽는다)
    assert desk.get(me, d["id"]).status == "waiting"


def test_chat_block_may_open_stock_confirm_and_item_only():
    ok = chat_ui.check('{"template": "actions", "data": {"items": ['
                       '{"label": "확인 화면 열기", "do": {"type": "navigate", "route": "stock/confirm", "params": {"id": 12}}},'
                       '{"label": "가나전자 보기", "do": {"type": "navigate", "route": "stock/item", "params": {"symbol": "000001"}}}]}}')
    assert ok.errors == [] and "stock/confirm" in str(ok.node) and "stock/item" in str(ok.node)
    for route in ("stock", "stock/order", "stock/key", "stock/device", "stock/orders", "stock/unknown"):
        bad = chat_ui.check('{"template": "actions", "data": {"items": [{"label": "x", "do": {"type": "navigate", "route": "%s"}}]}}' % route)
        assert bad.node is None or bad.errors, route
    assert not [a for a in chat_ui.CHAT_UI_ACTIONS if "stock" in a]
    assert [r for r in chat_ui.NAVIGATE_ROUTES if r.startswith("stock")] == ["stock/confirm", "stock/item", "stock/mandate"]


# ---- 엔진 ---------------------------------------------------------------------


def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def test_engine_allows_stock_tools_only_for_stock_targets(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    for target in ("stock", "stock:000001", "stock:BRK.B"):
        assert e._check_harness(_h(home, profile.STOCK_TOOLS), "nova", target)["tools"] == list(profile.STOCK_TOOLS)
    for scope, target in (("nova", "admin.cc"), ("nova", "news"), ("nova", "news.article:1:u1"), ("nova", "calc"), ("nova", "calc:loan"),
                          ("nova", "stock:a:b"), ("nova", "stock:"), ("nova", "stockx"), ("griffin", "stock"), ("tf_module", "stock")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, profile.STOCK_TOOLS[:1]), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
        assert not [t for t in profile.of(scope).limit(scope, target) if "stock" in t], (scope, target)
    # 다른 노바 대상의 한도는 전과 같다
    n = profile.of("nova")
    nt = profile.TF_TOOLS + profile.SHARE_TOOLS
    assert n.limit("nova", "calc:loan") == profile.READ_TOOLS + nova_mcp.TOOLS + nt + profile.CALC_TOOLS
    assert n.limit("nova", "stock") == profile.READ_TOOLS + nova_mcp.TOOLS + nt + profile.STOCK_TOOLS + profile.WEB_TOOLS
    # 웹 도구는 주식 대상만(LEADER-1284) — 다른 노바·tf 모듈 대화는 못 싣는다
    for scope, target in (("nova", "admin.cc"), ("nova", "news"), ("nova", "news.article:1:u1"), ("nova", "calc"), ("nova", "rp"),
                          ("nova", "rp:3"), ("tf_module", "stock")):
        assert not set(profile.WEB_TOOLS) & set(profile.of(scope).limit(scope, target)), (scope, target)
        with pytest.raises(EngineError):
            e._check_harness(_h(home, ("WebSearch",)), scope, target)
    # 주식 대화도 셸·쓰기·계산 도구는 못 싣는다(tf 창구는 실린다 — LEADER-1176)
    for bad in ("Bash", "Write", *profile.CALC_TOOLS[:1]):
        with pytest.raises(EngineError):
            e._check_harness(_h(home, (*profile.STOCK_TOOLS, bad)), "nova", "stock")
    p = n.with_harness(e._check_harness(_h(home, profile.STOCK_TOOLS), "nova", "stock:000001"), {})
    assert p.servers() == ("moonlet_stock", "moonlet_ui") and p.env == profile.MCP_ENV
    p = n.with_harness(e._check_harness(_h(home, nova_packs.pack("stock").tools), "nova", "stock:000001"), {})
    assert p.servers() == ("moonlet_tf", "moonlet_stock", "moonlet_share", "moonlet_ui") and "tf에 일 맡기기" in p.prompt
    assert e.engine_servers(("moonlet_stock",))["moonlet_stock"]["args"] == ["-m", "moonlet_server.ccengine.stock_mcp"]
    # claude 노바 턴: 웹 둘이 내장 도구(--tools)와 허락 목록에 실린다. 셸·쓰기는 여전히 없다(LEADER-1284)
    h = e._check_harness(_h(home, nova_packs.pack("stock").tools), "nova", "stock:NVDA")
    argv = e._read_argv({"claude_name": "moonlet-9", "scope": "nova", "model": None, "effort": None}, h, False)
    assert argv[argv.index("--tools") + 1] == "WebSearch,WebFetch" and "--restricted" in argv
    allowed = argv[argv.index("--allowedTools") + 1].split(",")
    assert {"WebSearch", "WebFetch"} <= set(allowed) and not {"Bash", "Write", "Edit"} & set(allowed)
    # 다른 에이전트의 노바 턴은 MCP 도구만 싣는다 — 웹 둘은 빠진다(#733)
    assert not set(profile.WEB_TOOLS) & set(n.with_harness(h, {}).mcp_tools())


def test_hook_forwards_to_server_local_window_only_for_stock_sessions(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None):
        calls.append((method, path, body))
        return {"ok": True, "data": {"id": 3, "status": "waiting"} if path == "/stock/draft_order" else {"found": []}}

    monkeypatch.setattr(stockdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="stock:000001")["id"]
    got = asyncio.run(stockdesk.call(e, sid, 1, "draft_order", {"symbol": "000001", "side": "buy", "quantity": 2, "order_type": "LIMIT",
                                                                "price": "78100", "account": "7"}))
    assert got == {"ok": True, "id": 3, "status": "waiting"}
    assert calls == [("POST", "/stock/draft_order", {"symbol": "000001", "side": "buy", "order_type": "LIMIT", "price": "78100", "quantity": "2"})]
    assert asyncio.run(stockdesk.call(e, sid, 1, "confirm", {}))["ok"] is False and len(calls) == 1
    n = len(calls)
    for scope, target in (("griffin", ""), ("nova", "news"), ("nova", "admin.cc"), ("nova", "calc")):
        other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope=scope, target=target)["id"]
        assert asyncio.run(stockdesk.call(e, other, 1, "holdings", {})) == {"ok": False, "error": "이 대화는 주식 정보를 볼 수 없다"}
    assert len(calls) == n


def test_mcp_server_relays_tools(monkeypatch):
    seen = []
    monkeypatch.setattr(stock_mcp, "_post", lambda path, body, env: seen.append((path, body)) or {"ok": True, "found": []})
    listed = stock_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert tuple(t["name"] for t in listed) == stock_mcp.OPS
    out = stock_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "find_stock", "arguments": {"text": "가나"}}}, {})
    assert seen == [("/v1/hook/stock", {"op": "find_stock", "args": {"text": "가나"}})] and "isError" not in out["result"]
    assert stock_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "confirm"}}, {})["error"]["code"] == -32602


def test_service_new_queries_are_get_only(client, svc, book, me):  # noqa: F811
    svc.orderbook(me, "000001")
    svc.trades(me, "000001", 99)
    got = [r for r in book.seen if r.url.path in ("/api/v1/orderbook", "/api/v1/trades")]
    assert [r.method for r in got] == ["GET", "GET"] and got[1].url.params["count"] == "50"
    assert got[0].headers.get("x-tossinvest-account") is None  # 시세 조회 — 계좌 머리말을 싣지 않는다
