"""우리 집 부동산 2단계 — 노바 기사 해설(집주인 지시 LEADER-1434, 설계 UX-462 → DV-16924).

[노바에게 기사 붙이기] 버튼 자리 · 새 대화 입력창 안내 · 링크 읽기 도구(브리핑 extract_page 재사용, 원문을 DB·대화 기록에 남기지 않음,
집 안 주소 거절) · 엔진 훅 연결 · 지시문(답 꼴·대장 맥락). 페이지 받기는 가짜 fetcher — 응답 HTML은 기사 꼴을 줄인 것.
"""

import asyncio
import json

import pytest
from sqlalchemy import inspect, text

from moonlet_server import nova_packs
from moonlet_server.ccengine import calc_mcp, calcdesk, parser, profile
from moonlet_server.home_re import article
from moonlet_server.news import fetch as news_fetch
from moonlet_server.news.fetch import Response

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine
from test_home_re import _local, fake_api, save, screen
from test_nova import engine

# 기사 원문에만 있는 문장 — DB·대화 기록에서 이 글이 보이면 원문을 저장한 것
SECRET = "정부는 2027년부터 1세대 1주택자의 종합부동산세 기본공제를 12억 원에서 14억 원으로 올리기로 했다고 밝혔다"
PAGE = f"""<html><head><title>종부세 공제 14억으로 | 어느신문</title>
<meta property="og:title" content="1주택 종부세 공제 14억으로 상향">
<meta property="og:image" content="/img/a.jpg"></head><body>
<nav><p>메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴</p></nav>
<article>
<p>{SECRET}.</p>
<p>기획재정부는 19일 발표한 세법 개정안에서 고령자·장기보유 세액공제 한도는 그대로 80%로 유지한다고 설명했다.</p>
<p>개정안은 국회 통과를 거쳐 2027년 과세분부터 적용되며, 공시가격 현실화율은 올해 수준으로 동결한다.</p>
<p>업계에서는 서울 강남권 1주택자의 세 부담이 평균 20% 안팎 줄어들 것으로 보고 있다는 분석이 나온다.</p>
<p>다만 다주택자에 대한 중과세율과 조정대상지역 지정은 이번 개정안에 포함되지 않아 시장 영향은 제한적일 것이라는 의견도 많다.</p>
<p>정부는 내년 상반기 중 부동산 보유세 전반에 대한 중장기 개편 방안을 따로 내놓겠다고 덧붙였으며, 지방세인 재산세 공정시장가액비율도 함께 검토한다.</p>
<p>전문가들은 개정안이 확정되기 전까지는 매도 시점을 서두르기보다 과세기준일인 6월 1일 전후의 보유 상황을 따져 보라고 조언했다.</p>
</article><footer><p>저작권자 어느신문 무단 전재 재배포 금지 무단 전재 재배포 금지</p></footer></body></html>""".encode()


class FakeFetcher:
    def __init__(self, status=200, content=PAGE, final=None):
        self.status, self.content, self.final, self.got, self.closed = status, content, final, [], False

    def get(self, url, conditional=False):
        self.got.append(url)
        return Response(self.status, self.content, {}, self.final or url)

    def close(self):
        self.closed = True


URL = "https://news.example.com/article/123?utm_source=x"


def test_read_reuses_briefing_extractor_and_puts_body_last():
    f = FakeFetcher()
    out = article.read(URL, fetcher=f)
    assert f.got == [URL]
    assert out["ok"] and out["title"] == "1주택 종부세 공제 14억으로 상향" and out["url"] == "https://news.example.com/article/123"
    assert SECRET in out["body"] and "메뉴 메뉴" not in out["body"] and "무단 전재" not in out["body"]  # <article> 안 <p>만(extract_page)
    assert out["body"] == news_fetch.extract_page(PAGE, URL)[1] and len(out["body"]) >= article.BODY_MIN and "note" not in out
    assert list(out)[0] == "ok" and list(out)[1] == "rule" and list(out)[-1] == "body"


def test_tool_summary_kept_by_engine_has_no_article_text():
    """엔진은 도구 결과 앞 300자를 대화 기록 DB에 남긴다(parser.SUMMARY_RESULT) — 그 글에 원문이 들어가지 않는다.
    calc_mcp가 돌려주는 글(json.dumps)을 엔진 parser가 줄이는 그대로 맞댄다. 긴 주소·제목이어도."""
    long = "https://news.example.com/" + "a" * 400
    page = PAGE.replace("1주택 종부세 공제 14억으로 상향".encode(), ("가" * 300).encode())  # 긴 제목
    for url, content in ((URL, PAGE), (long, page)):
        out = article.read(url, fetcher=FakeFetcher(content=content))
        tool_text = json.dumps(out, ensure_ascii=False)  # calc_mcp.call과 같은 꼴
        summary = parser._short(parser._result_text(tool_text), parser.SUMMARY_RESULT)
        assert "정부는 2027년부터" not in summary and "기획재정부" not in summary
        assert summary.startswith('{"ok": true, "rule": "이 본문은')


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.com/a", "http://localhost:8790/health", "http://127.0.0.1:8790/health",
                                 "http://192.168.0.10/", "http://10.0.0.1/a", "http://[::1]/", "http://moonlet.local/", "", None, "그냥 글"])
def test_rejects_non_web_and_home_addresses(url):
    f = FakeFetcher()
    out = article.read(url, fetcher=f)
    assert out["ok"] is False and out["error"] and f.got == []


def test_redirect_into_home_network_and_errors():
    assert article.read(URL, fetcher=FakeFetcher(final="http://127.0.0.1/secret"))["ok"] is False
    assert "HTTP 404" in article.read(URL, fetcher=FakeFetcher(status=404))["error"]
    thin = article.read(URL, fetcher=FakeFetcher(content=b"<html><title>\xec\xa0\x9c\xeb\xaa\xa9</title><p>short</p></html>"))
    assert thin["ok"] and thin["title"] == "제목" and "본문을 거의 읽지 못했다" in thin["note"] and list(thin)[-1] == "body"

    class Boom(FakeFetcher):
        def get(self, url, conditional=False):
            raise OSError("down")
    assert "닿지 못했다" in article.read(URL, fetcher=Boom())["error"]


def _all_rows(client) -> str:  # noqa: F811
    with client.app.state.db.open() as s:
        conn = s.connection()
        out = []
        for t in inspect(conn).get_table_names():
            out += [repr(tuple(r)) for r in conn.execute(text(f'SELECT * FROM "{t}"'))]
    return "\n".join(out)


def test_local_window_reads_owner_article_without_storing_it(client, monkeypatch):  # noqa: F811
    login(client, OWNER)
    made = []

    def fetcher(timeout=None, **_):
        f = FakeFetcher()
        made.append((timeout, f))
        return f

    monkeypatch.setattr(article, "HttpFetcher", fetcher)
    got = _local(client, "home_article", {"url": URL})
    assert got["ok"] and SECRET in got["body"] and got["title"] == "1주택 종부세 공제 14억으로 상향"
    assert made[0][0] == article.TIMEOUT and made[0][1].closed
    assert SECRET not in _all_rows(client) and "기획재정부" not in _all_rows(client)  # DB 어디에도 원문이 없다
    assert _local(client, "home_article", {"url": "http://127.0.0.1:8790/"})["ok"] is False


def test_hook_read_article_only_for_home_re_sessions(cfg, monkeypatch):  # noqa: F811
    assert "mcp__moonlet_calc__read_article" in nova_packs.HOME_RE_TOOLS == profile.HOME_RE_TOOLS == calc_mcp.HOME_TOOLS
    assert "read_article" in calc_mcp.OPS
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: type("T", (), {"session_id": s, "id": t})()
    calls = []

    def request(url, token_file, method, path, body=None):
        calls.append((path, body))
        return {"ok": True, "data": {"ok": True, "rule": "r", "body": "b"}}

    monkeypatch.setattr(calcdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="home_re")["id"]
    assert asyncio.run(calcdesk.call(e, sid, 1, "read_article", {"url": URL}))["ok"]
    assert calls == [("/calc/home_article", {"args": {"url": URL}})]
    other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope="nova", target="calc")["id"]
    assert asyncio.run(calcdesk.call(e, other, 1, "read_article", {"url": URL}))["ok"] is False and len(calls) == 1


# ---- 화면 · 새 대화 ----


def test_button_under_tax_card_opens_home_re_nova(client):  # noqa: F811
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
    page = screen(client, owner, "home_re")
    body = page["body"]
    kinds = [(n["type"], n.get("title") or n.get("text") or n.get("label")) for n in body]
    i = kinds.index(("button", "노바에게 기사 붙이기"))
    assert kinds[i - 1] == ("text", "출처: 부동산계산기.com") and kinds[i + 1] == ("section", "내 부동산")  # 세금 카드(+출처) 바로 아래
    btn = body[i]
    assert btn["variant"] == "tonal"  # 보조 모양(filled 아님)
    assert btn["action"] == {"type": "navigate", "route": "chat/new", "params": {"scope": "nova", "target": "home_re", "hint": "article"}}
    bar = page["actions"][0]["action"]  # 앱 바 노바와 같은 대화(대상) — 입력창 안내만 다르다
    assert bar["route"] == "chat/new" and bar["params"] == {"scope": "nova", "target": "home_re"}
    assert [n.get("label") for n in body if n["type"] == "button"] == ["노바에게 기사 붙이기"]
    old = screen(client, owner, "home_re", ui={"X-Moonlet-UI": "30"})  # 앱 바 노바가 없는 옛 앱엔 버튼도 없다
    assert "노바에게 기사 붙이기" not in json.dumps(old, ensure_ascii=False)


def test_empty_ledger_has_no_article_button(client):  # noqa: F811
    owner = login(client, OWNER)
    assert "노바에게 기사 붙이기" not in json.dumps(screen(client, owner, "home_re"), ensure_ascii=False)


def test_sdui_new_chat_hint_only_from_article_button(client):  # noqa: F811
    """앱에 이 메뉴의 노바 앱 화면이 없어 SDUI 새 대화(cc.nova_new)로 열린다 — 버튼(hint=article)만 안내가 바뀌고 앱 바 노바는 그대로."""
    owner = login(client, OWNER)
    engine(client)
    for route in ("chat/new", "admin.cc/new"):
        art = screen(client, owner, route, scope="nova", target="home_re", hint="article")
        assert art["composer"]["placeholder"] == "기사 링크를 붙여 주세요" and art["subtitle"] == "우리 집 부동산"
        assert art["composer"]["send"]["args"] == {"scope": "nova", "target": "home_re"}
        assert screen(client, owner, route, scope="nova", target="home_re")["composer"]["placeholder"] == "메시지를 적어요"
        assert screen(client, owner, route, scope="nova", target="calc", hint="article")["composer"]["placeholder"] == "메시지를 적어요"


def test_prompt_has_article_shape_and_ledger_context(client):  # noqa: F811
    owner = login(client, OWNER)
    e = engine(client)
    with fake_api():
        save(client, owner)
    r = client.post("/api/cc/sessions", json={"text": URL, "cid": "a1", "backend": "claude", "scope": "nova", "target": "home_re"},
                    headers=owner)
    assert r.status_code == 200, r.text
    h = [c for c in e.calls if c[0] == "create_session"][-1][4]["harness"]
    p = h["prompt"]
    for part in ("기사 해설", "3줄 요약", "우리 집 해당 여부", "관련 계산", "calc/result", "부동산계산기.com", "read_article"):
        assert part in p, part
    assert "## 지금 대장" in p and "반포 ○○아파트" in p and "## 마지막 세금 결과" in p  # 대장 맥락이 함께 간다
    assert "mcp__moonlet_calc__read_article" in h["tools"] and "mcp__moonlet_calc__calculate" in h["tools"]
