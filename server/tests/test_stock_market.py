"""주식 메뉴 개편(LEADER-1142, 화면 UX-335, 결정 UP-345 A·UP-346 (가)·UP-347 모두·UP-348 (가)). 가짜 토스·가짜 바깥 자료원으로만 돈다."""

from datetime import UTC, datetime

import httpx
from test_messaging import auth, client, push  # noqa: F401
from test_stock import me  # noqa: F401
from test_stock_screens import _fresh, clock, desk, page, rendered, shown, svc, tap, toss  # noqa: F401
from test_ui import walk

from moonlet_server import secret_store as store
from moonlet_server.ui import chat_ui, compat, figure
from moonlet_server.ui.nodes import chart


def nodes(p, kind):
    return [n for n in walk(p["body"]) if n.get("type") == kind]


def section_titles(p):
    return [n["title"] for n in p["body"] if n.get("type") == "section"]


# ---- 차트 색(UP-346 (가)) ----


def test_info_line_is_for_screens_only():
    """화면 차트(nodes.chart)는 info(파랑)를 받고, 대화 블록 차트 색은 그대로(UP-324). 렌더러 40 이하 앱에는 chart_1."""
    assert chart("line", ["a", "b"], [{"values": [2, 1], "color": "info"}])["series"][0]["color"] == "info"
    errs = []
    out = figure.check_chart({"kind": "line", "labels": ["a"], "series": [{"values": [1], "color": "info"}]}, "c", lambda *a: errs.append(a))
    assert "color" not in out["series"][0] and errs  # 대화 쪽은 뺀다
    assert "info" not in figure.SERIES_COLORS and chat_ui.figure.check_chart is figure.check_chart
    assert (compat.line_color("info", 41), compat.line_color("info", 40), compat.line_color("danger", 40)) == ("info", "chart_1", "danger")


# ---- 종목 ----


def test_item_layout_order(svc, toss, page):
    """UX-335 2절: 유의(있을 때) · 차트 · 칩 · 매도/매수 · 내 보유 · 호가·체결 · 투자자 · 종목 정보 · 뉴스 · 안내."""
    p = page("stock/item", symbol="000002", version=41)
    text_ = shown(p)
    order = ["000002 · 국내 · 원화", "112,400원", "▲ 투자경고 종목이에요", "1일", "1년", "매도", "매수", "내 보유", "호가 · 최근 체결", "현재가", "최근 체결  ",
             "누가 사고팔았나 · 최근 5일 순매수(주)", "종목 정보", "하한가 · 상한가", "뉴스", "토스 앱과 조금 다를 수 있어요"]
    assert [text_.index(x) for x in order] == sorted(text_.index(x) for x in order)
    [line, bars] = nodes(p, "chart")
    assert line["kind"] == "line" and line["series"][0]["color"] == "info"  # 어제 113,900 → 112,400 내림 = 파랑
    assert len(line["labels"]) == 60 and line["labels"][0] == "9:01" and line["labels"][-1] == "14:31"  # 1분봉 331개를 60점으로(끝 점은 남김)
    assert line["series"][0]["values"][-1] == 112400.0
    assert "전 거래일 종가 113,900" in text_ and "\n오늘 오후 2:31 기준\n" in text_
    [chip] = nodes(p, "chips")
    assert [o["label"] for o in chip["options"]] == ["1일", "1개월", "3개월", "1년"] and chip["value"] == "1d" and chip["action"]["name"] == "period"
    assert bars["kind"] == "bar" and bars["labels"] == ["11/19", "11/20", "11/21", "11/24", "오늘*"]  # 오래된 날부터, 오늘은 잠정
    assert [s["name"] for s in bars["series"]] == ["개인", "외국인", "기관"] and [s["color"] for s in bars["series"]] == ["chart_1", "chart_2", "chart_3"]
    assert bars["series"][0]["values"][-1] is None and "* 장중 잠정치" in text_
    assert colors_of(p, "▲ 투자경고 종목이에요") == {"warning"}


def colors_of(p, value):
    return {n.get("color") for n in walk(p["body"]) if n.get("type") == "text" and n.get("text") == value}


def test_item_line_colors_follow_the_period_and_renderer(svc, toss, page):
    up = nodes(page("stock/item", symbol="000001", version=41), "chart")[0]
    assert up["series"][0]["color"] == "danger"  # 77,300 → 78,500 오름 = 빨강
    old = nodes(page("stock/item", symbol="000002", version=40), "chart")[0]
    assert old["series"][0]["color"] == "chart_1"  # 렌더러 40 앱은 info를 몰라 보라(UX-335 6절)


def test_period_chip_redraws_and_is_kept(svc, toss, page, tap):
    p = rendered(tap("stock/item", "period", {"symbol": "000001"}, {"period": "1y"}))
    line = nodes(p, "chart")[0]
    assert nodes(p, "chips")[0]["value"] == "1y" and len(line["labels"]) == 60 and "최근 200거래일" in shown(p) and "전 거래일 종가 77,300" not in shown(p)
    assert [r.url.params["count"] for r in toss.gets("/api/v1/candles") if r.url.params["interval"] == "1d"][-1] == "200"
    assert nodes(page("stock/item", symbol="000001"), "chips")[0]["value"] == "1y"  # 다시 그려도(갱신 알림) 남는다
    month = rendered(tap("stock/item", "period", {"symbol": "000001"}, {"period": "1mo"}))
    assert len(nodes(month, "chart")[0]["labels"]) == 22
    assert nodes(page("stock/item", symbol="000002"), "chips")[0]["value"] == "1d"  # 종목마다 따로


def period_row(p, label):
    """칩 아래 캡션 줄 — [등락 글, 라벨 글]을 든 row(issue #1130)."""
    rows = [n for n in walk(p["body"]) if n.get("type") == "row" and any(c.get("text") == label for c in n.get("children", []))]
    assert len(rows) == 1, label
    return rows[0]


def test_period_caption_shows_change_over_the_period(svc, toss, page, tap):
    """1개월·3개월·1년: 칩 아래에 그 기간 차트 첫 점 → 지금 가격 등락을 '오늘' 줄과 같은 꼴·색으로(issue #1130, UP-314)."""
    from decimal import Decimal

    from moonlet_server.ui.screens import stock_text as t

    for symbol, last in (("000001", Decimal("78500")), ("000002", Decimal("112400"))):
        for period, label in (("1mo", "1개월 동안"), ("3mo", "3개월 동안"), ("1y", "최근 200거래일")):
            p = rendered(tap("stock/item", "period", {"symbol": symbol}, {"period": period}))
            first = Decimal(str(nodes(p, "chart")[0]["series"][0]["values"][0]))
            diff = last - first
            r = period_row(p, label)
            [change, note] = r["children"]
            assert r["wrap"] is True and change["style"] == note["style"] == "body_small" and note["color"] == "text_muted"
            assert change["text"] == t.with_percent(diff, diff / first, "KRW") and change["color"] == t.tint(diff)
            assert change["text"].startswith("▲" if diff > 0 else "▼") and "전 거래일 종가 " not in shown(p)
    day = rendered(tap("stock/item", "period", {"symbol": "000001"}, {"period": "1d"}))
    assert "전 거래일 종가 77,300" in shown(day) and "동안" not in shown(day)  # 1일은 그대로


def test_period_caption_up_down_and_edges(svc, toss, page):
    """오름 빨강 · 내림 파랑 · 첫 값 0이면 등락 없이 원래 캡션 · 지금 가격이 없으면 차트 끝 값."""
    from decimal import Decimal

    from moonlet_server.ui.screens.stock import _chart_card

    class Ctx:
        client_version = 41

    def card_of(points, period, last):
        return [c for c in walk(_chart_card(Ctx(), points, period, None, "KRW", last)) if c.get("type") == "text" and c.get("style") == "body_small"]

    up = card_of([("10/1", 70000.0), ("11/1", 72000.0)], "1mo", Decimal("74200"))
    assert [(c["text"], c["color"]) for c in up] == [("▲ +4,200 (+6.0%)", "danger"), ("1개월 동안", "text_muted")]
    down = card_of([("1/2", 80000.0), ("11/1", 60000.0)], "1y", None)  # 지금 가격 없음 → 끝 점
    assert [(c["text"], c["color"]) for c in down] == [("▼ −20,000 (−25.0%)", "info"), ("최근 200거래일", "text_muted")]
    assert [c["text"] for c in card_of([("1/2", 0.0), ("11/1", 5.0)], "1y", Decimal(5))] == ["최근 200거래일"]
    assert card_of([("1/2", 0.0), ("11/1", 5.0)], "3mo", Decimal(5)) == []


def test_day_minutes_stop_at_the_overnight_gap(svc, toss, me):  # noqa: F811
    rows = svc.day_minutes(me, "000001")
    assert len(rows) == 331 and rows[0]["timestamp"].startswith("2026-11-25T14:31") and rows[-1]["timestamp"].startswith("2026-11-25T09:01")
    assert len([r for r in toss.gets("/api/v1/candles") if r.url.params["interval"] == "1m"]) == 2  # 200개씩 두 번(국내 정규장)


def test_orderbook_ten_levels_and_trades(svc, toss, page):
    p = page("stock/item", symbol="000001")
    bars = nodes(p, "progress")
    assert len(bars) == 10 and max(b["value"] for b in bars) == 1.0 and all(b["variant"] == "linear" for b in bars)
    assert [b["color"] for b in bars] == ["info"] * 5 + ["danger"] * 5  # 매도 위(파랑) · 매수 아래(빨강)
    text_ = shown(p)
    assert text_.index("79,000") < text_.index("현재가") < text_.index("78,100")  # 매도 5단(높은 가격이 위) → 현재가 → 매수 5단
    assert "최근 체결  2:31:05 78,500 · 12주 / 2:31:03 78,500 · 3주 / 2:31:01 78,500 · 40주" in text_
    toss.kr = {"today": {"date": "2026-11-25", "integrated": {}}}
    svc._memo.clear()  # 장 운영 구간은 화면에서 든다(issue #949)
    closed = page("stock/item", symbol="000001")
    assert "장이 닫혀 호가가 없어요" in shown(closed) and not nodes(closed, "progress")


def test_us_item_has_no_investor_section(svc, toss, page):
    toss.seen.clear()
    p = page("stock/item", symbol="ALFA")
    assert "누가 사고팔았나" not in shown(p) and not toss.gets("/api/v1/stocks/ALFA/investor-trading")
    assert "하한가" not in shown(p)  # 미국은 상·하한가 없음
    # SEC 분기 실적(달러) — 1년 전 같은 분기 대비 빨강·파랑
    assert "2026년 3분기 실적 · 괄호는 1년 전 같은 때보다" in shown(p)
    assert colors_of(p, "매출 94억 달러 (+7.0%)") == {"danger"} and colors_of(p, "영업이익 22억 달러 (−6.0%)") == {"info"}


def test_info_card_without_dart_key_hides_filings_only(svc, toss, page):
    """DART 키가 없으면 공시·국내 실적 줄만 없고 나머지는 그대로(UX-335 5절, 키는 UP-351)."""
    p = page("stock/item", symbol="000001")
    assert "공시" not in section_titles(p) and "실적" not in shown(p) and not toss.gets("/api/corpCode.xml")
    news = [n for n in walk(p["body"]) if n.get("type") == "list_item" and n.get("action", {}).get("type") == "open_url"]
    assert [n["headline"] for n in news] == ["가나전자, 4분기 수주 늘어 주가 반등", "외국인 사흘째 가나전자 순매수", "가나전자 신제품 공개…증권가 목표가 올려"]
    assert news[0]["supporting"] == "가나일보 · 41분 전" and news[0]["action"]["url"] == "https://news.example.com/0"
    assert "뉴스" in section_titles(p) and "하한가 · 상한가" in shown(p)


def test_dart_key_from_the_vault_shows_filings_and_earnings(svc, toss, page):
    store.put("DART_API_KEY", "fake-dart-key-0123456789", "DART", "mac-cli")  # Leader가 정한 이름(UP-351)
    p = page("stock/item", symbol="000001")
    assert "공시" in section_titles(p)
    filings = [n for n in walk(p["body"]) if n.get("type") == "list_item" and "dart.fss.or.kr" in str(n.get("action"))]
    assert [(n["headline"], n["supporting"]) for n in filings] == [("분기보고서 (2026.09)", "11월 14일"), ("[기재정정]단일판매ㆍ공급계약체결", "10월 30일"),
                                                                    ("기업설명회(IR)개최(안내공시)", "10월 21일")]
    assert "2026년 3분기 실적" in shown(p) and colors_of(p, "매출 3,124억 (+8.8%)") == {"danger"} and colors_of(p, "영업이익 287억 (−8.0%)") == {"info"}
    key_seen = [r for r in toss.seen if r.url.host == "opendart.fss.or.kr"]
    assert key_seen and all(r.url.params["crtfc_key"] == "fake-dart-key-0123456789" for r in key_seen)
    assert all("fake-dart" not in str(r.url) for r in toss.seen if r.url.host != "opendart.fss.or.kr")  # 키는 DART에만


def test_kr_earnings_in_january_come_from_last_years_third_quarter(svc, toss, page):
    """연초에는 올해 보고서도 작년 사업보고서도 없다 — 이미 나온 작년 3분기 실적을 보인다(issue #1229)."""
    store.put("DART_API_KEY", "fake-dart-key-0123456789", "DART", "mac-cli")
    svc.info._now = lambda: datetime(2027, 1, 2, 1, 0, tzinfo=UTC)
    p = page("stock/item", symbol="000001")
    assert "2026년 3분기 실적" in shown(p) and "매출 3,124억 (+8.8%)" in shown(p)
    asked = [(r.url.params["bsns_year"], r.url.params["reprt_code"]) for r in toss.seen if r.url.path == "/api/fnlttSinglAcnt.json"]
    assert asked == [("2027", "11014"), ("2027", "11012"), ("2027", "11013"), ("2026", "11011"), ("2026", "11014")]


def test_outside_sources_send_no_personal_header(svc, toss, page):
    page("stock/item", symbol="ALFA")
    outside = [r for r in toss.seen if r.url.host in ("news.google.com", "www.sec.gov", "data.sec.gov")]
    assert outside and {r.headers["user-agent"] for r in outside} == {"MoonletStock/1.0 (family stock reader)"}
    assert all("authorization" not in r.headers for r in outside)


def test_sector_name_after_the_background_map(svc, toss, page, me, monkeypatch):  # noqa: F811
    from moonlet_server.ui.screens import stock as stock_ui
    monkeypatch.setattr(stock_ui, "_refresh_sectors", lambda ctx: None)  # 배경 작업 대신 시험이 부른다
    assert "전기·전자" not in shown(page("stock/item", symbol="000001"))  # 표를 받기 전엔 지금 그대로
    assert svc.refresh_sector_map(me) and not svc.refresh_sector_map(me)  # 하루 한 번
    p = page("stock/item", symbol="000001")
    assert "000001 · 국내 · 원화 · 전기·전자" in shown(p)
    row_ = next(n for n in walk(p["body"]) if n.get("type") == "list_item" and n["headline"] == "섹터")
    assert row_["action"] == {"type": "navigate", "route": "stock/sector", "params": {"id": "10", "country": "KR", "name": "전기·전자"}}


# ---- 시장 · 섹터 · 거래내역 ----


def test_market_screen(svc, toss, page, tap):
    p = page("stock/market", version=41)
    text_ = shown(p)
    assert section_titles(p) == ["순위", "강한 섹터", "외국인·기관이 많이 산 종목"]
    assert [c["value"] for c in nodes(p, "chips")] == ["KOSPI", "KR", "MARKET_TRADING_AMOUNT"]
    for x in ("2,612.34", "▲ +11.76 (+0.45%)", "오늘 오후 2:31 기준", "개인 −1,240억", "외국인 +980억", "기관 +260억", "전기·전자", "▲ 3.12%", "외국인 순매수 +980억"):
        assert x in text_, x
    line = nodes(p, "chart")[0]
    assert line["series"][0]["color"] == "danger" and line["series"][0]["name"] == "코스피"
    ranks = [n for n in walk(p["body"]) if n.get("type") == "list_item" and n.get("leading")]
    assert len(ranks) == 10 and all(r["action"]["route"] == "stock/item" for r in ranks)
    sectors = [n for n in walk(p["body"]) if n.get("type") == "list_item" and n.get("action", {}).get("route") == "stock/sector"]
    assert len(sectors) == 5 and sectors[0]["action"]["params"] == {"id": "10", "country": "KR", "name": "전기·전자"}
    # 칩: 코스닥 · 미국 · 급하락 — 미국은 외국인·기관 칸이 없다(국내만)
    q = rendered(tap("stock/market", "pick", form={"index": "KOSDAQ", "country": "US", "rank": "TOP_LOSERS"}, version=41))
    assert "743.21" in shown(q) and "외국인·기관이 많이 산 종목" not in section_titles(q)
    assert nodes(q, "chart")[0]["series"][0]["color"] == "info"  # 코스닥 내림
    assert toss.gets("/api/v1/rankings")[-1].url.params["type"] == "TOP_LOSERS" and toss.gets("/api/v1/rankings")[-1].url.params["duration"] == "1d"
    assert [c["value"] for c in nodes(page("stock/market"), "chips")] == ["KOSDAQ", "US", "TOP_LOSERS"]  # 고른 것이 남는다


def test_closed_day_shows_the_real_date(svc, toss, page, clock):  # noqa: F811
    """쉬는 날: 지난 거래일(11-25) 값 옆에 '오늘'이 아니라 그 날짜를 적는다. 해가 다르면 연도까지(issue #1233)."""
    for now, want in ((datetime(2026, 11, 28, 1, 0, tzinfo=UTC), "11월 25일 오후 2:31 기준"),
                      (datetime(2027, 1, 2, 1, 0, tzinfo=UTC), "2026. 11. 25 오후 2:31 기준")):
        clock[0] = int(now.timestamp() * 1000)
        for route, change in (("stock/market", "▲ +11.76 (+0.45%)"), ("stock/item", "▲ +1,200 (+1.6%)")):
            p = page(route, symbol="000001")
            [r] = [n for n in walk(p["body"]) if n.get("type") == "row" and [c.get("text") for c in n["children"]] == [change, want]]
            assert r["wrap"] is True  # 좁으면 날짜 글이 통째로 다음 줄로
            assert not any(x.startswith(("오늘 오전", "오늘 오후", "오늘 · ", "오늘 기준", "오늘 강한")) for x in shown(p).splitlines())


def test_index_without_chart_has_no_date(svc, toss, page):
    """차트를 못 받았거나 비면 지수 등락 줄은 날짜 없이 그대로다(issue #1233)."""
    path = "/api/v1/market-indicators/KOSPI/candles"
    real = toss.override[path]
    for minute in (lambda r: httpx.Response(500, json={}), lambda r: httpx.Response(200, json={"result": {"candles": [], "nextBefore": None}})):
        toss.override[path] = lambda r, minute=minute: minute(r) if r.url.params["interval"] == "1m" else real(r)
        svc._memo.clear()
        text_ = shown(page("stock/market"))
        assert "▲ +11.76 (+0.45%)" in text_ and "2:31 기준" not in text_


def test_market_quotes_are_shared_briefly(svc, toss, page):
    """시세성 조회는 짧게 든다 — 홈을 두 번 열어도 지수 현재가는 한 번(토스 한도)."""
    page("stock")
    page("stock")
    assert len(toss.gets("/api/v1/market-indicators/prices")) == 1


def test_sector_screen_sorted_by_change(svc, toss, page):
    p = page("stock/sector", id="10", country="KR", name="전기·전자")
    assert p["title"] == "전기·전자"
    rows = [n for n in walk(p["body"]) if n.get("type") == "list_item"]
    assert [r["headline"] for r in rows] == ["카타소프트", "가나전자", "다다통신"]  # +5.2% · +1.6% · +0.8%
    assert rows[0]["action"] == {"type": "navigate", "route": "stock/item", "params": {"symbol": "000007"}}
    assert "시가총액 상위 3종목 · 등락률 큰 순" in shown(p)
    page("stock/sector", id="../x", code=400)


def test_history_screen(svc, toss, page, tap):
    p = page("stock/history")
    assert section_titles(p) == ["결제 전", "11월 25일", "11월 24일"]  # 결제 전 매매는 예상 결제일이 아니라 맨 위 한 묶음
    rows = {n["headline"]: n for n in walk(p["body"]) if n.get("type") == "list_item"}
    assert rows["가나전자 매수 체결 2주"]["supporting"] == "수수료 23원"
    assert rows["배당 입금 · 마바금융"]["supporting"] == "오후 1:15"
    assert (rows["배당 입금 · 마바금융"]["trailing"]["text"], rows["배당 입금 · 마바금융"]["trailing"]["color"]) == ("+12,690원", "danger")
    assert (rows["가나전자 매수 체결 2주"]["trailing"]["text"], rows["가나전자 매수 체결 2주"]["trailing"]["color"]) == ("−157,023원", "text")
    more = rendered(tap("stock/history", "more"))
    assert "입금" in [n["headline"] for n in walk(more["body"]) if n.get("type") == "list_item"] and "11월 21일" in section_titles(more)
    assert "더 보기" not in shown(more) and "더 보기" in shown(p)
    assert toss.gets("/api/v1/transactions")[-1].url.params["cursor"] == "PAGE-2"


def test_history_cancellation_flips_the_sign():
    from moonlet_server.ui.screens.stock_market import _history_row
    row_ = _history_row({"transactionType": "BUY", "symbol": "X", "quantity": "1", "currency": "KRW", "netAmount": "1000", "isCancellation": True}, {"X": "엑스"})
    assert row_["headline"] == "엑스 매수 체결 1주 취소" and row_["trailing"]["text"] == "+1,000원"


# ---- 주문 입력 · 예상 수수료 ----


def cost(p):
    card = next((n for n in p["body"] if n.get("type") == "card" and any(c.get("headline") == "예상 수수료" for c in n["children"])), None)
    return [(c["headline"], c["trailing"]["text"]) for c in card["children"] if c.get("type") == "list_item"] if card else None


def test_order_shows_expected_fee(svc, toss, page, tap):
    p = rendered(tap("stock/order", "preview", {"symbol": "000001", "side": "buy"}, {"type": "LIMIT", "qty": "3", "price": "78,000"}))
    assert cost(p) == [("주문 금액", "234,000원"), ("예상 수수료", "약 35원"), ("예상 총액", "234,035원")]  # 0.015% · 원 아래 버림
    s = rendered(tap("stock/order", "preview", {"symbol": "000001", "side": "sell"}, {"type": "MARKET", "qty": "2"}))
    assert cost(s) == [("예상 주문 금액", "약 157,000원"), ("예상 수수료", "약 23원"), ("예상 받는 돈", "약 156,977원")]
    assert "팔 때 내는 세금은 빼지 않았어요." in shown(s)
    assert cost(page("stock/order", symbol="000001", side="buy")) is not None


def test_order_without_commission_is_as_before(svc, toss, page, tap):
    toss.override["/api/v1/commissions"] = lambda r: httpx.Response(500)
    p = rendered(tap("stock/order", "preview", {"symbol": "000001", "side": "buy"}, {"type": "LIMIT", "qty": "3", "price": "78,000"}))
    assert cost(p) is None and "예상" not in shown(p)


def test_confirm_shows_fee_only_from_memory(client, svc, toss, desk, page, me):  # noqa: F811
    o = desk.draft(me, "buy", "000001", 3, price="78000")
    toss.seen.clear()
    assert cost(page("stock/confirm", id=o.id)) is None and toss.seen == []  # 확인 화면은 토스를 부르지 않는다
    page("stock/order", symbol="000001", side="buy")  # 입력 화면이 수수료율을 받아 둔다
    toss.seen.clear()
    assert cost(page("stock/confirm", id=o.id)) == [("주문 금액", "234,000원"), ("예상 수수료", "약 35원"), ("예상 총액", "234,035원")]
    assert toss.seen == []
