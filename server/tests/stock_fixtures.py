"""주식 화면 시험·스냅샷용 가짜 토스 — 종목·숫자·시각은 모두 시안(UX-314)의 가짜 값이다. 진짜 토스에 닿지 않는다."""

import io
import json
import math
import zipfile
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import httpx
from sqlalchemy import insert, update

from moonlet_server.stock import StockService
from moonlet_server.stock.errors import APPROVAL_MESSAGES
from moonlet_server.stock.models import StockApprover, StockListing, StockMandate, StockOrder
from moonlet_server.ui.screens import stock as stock_ui
from moonlet_server.ui.screens import stock_alerts, stock_market

from test_stock import ID, KEK, SECRET
from test_stock_orders import FakeBroker, error, result, session

NOW = int(datetime(2026, 11, 25, 5, 31, tzinfo=UTC).timestamp() * 1000)  # 한국 오후 2:31
PHONE = "phone-0001"


def holding(symbol, name, country, qty, avg, last, amount, pnl, rate, daily=("0", "0")):
    """daily = 오늘 손익 (금액, 등락률). None이면 dailyProfitLoss를 빼서 '값 없음'을 흉내 낸다(#963)."""
    cur = "KRW" if country == "KR" else "USD"
    return {"symbol": symbol, "name": name, "marketCountry": country, "currency": cur, "quantity": qty, "averagePurchasePrice": avg, "lastPrice": last,
            "marketValue": {"purchaseAmount": "0", "amount": amount, "amountAfterCost": amount},
            "profitLoss": {"amount": pnl, "amountAfterCost": pnl, "rate": rate, "rateAfterCost": rate}} | (
        {} if daily is None else {"dailyProfitLoss": {"amount": daily[0], "rate": daily[1]}})


def overview(items, krw=("0", "0", "0", "0"), usd=(None, None, None, None)):
    """krw·usd = (원금, 평가, 손익, 오늘)."""
    p = lambda i: {"krw": krw[i], "usd": usd[i]}  # noqa: E731
    return {"totalPurchaseAmount": p(0), "marketValue": {"amount": p(1), "amountAfterCost": p(1)},
            "profitLoss": {"amount": p(2), "amountAfterCost": p(2), "rate": "0.5", "rateAfterCost": "0.5"},
            "dailyProfitLoss": {"amount": p(3), "rate": "0.5"}, "items": items}


HOLDINGS = overview([  # 오늘 등락(#963): 오름 · 내림 · 값 없음 · 나머지는 0
    holding("000001", "가나전자", "KR", "12", "71200", "78500", "942000", "87600", "0.1025", ("14400", "0.0156")),
    holding("000002", "다라바이오", "KR", "5", "120000", "112400", "562000", "-38000", "-0.0633", ("-7500", "-0.0132")),
    holding("000004", "마바금융", "KR", "30", "41000", "41850", "1255500", "25500", "0.0207", None),
    holding("ALFA", "알파", "US", "3", "182.4", "190.1", "570.3", "23.1", "0.0422"),
    holding("BETA", "베타", "US", "0.3527", "410", "402.1", "141.82", "-2.79", "-0.0193"),
], ("2684400", "2759500", "75100", "12300"), ("691.81", "712.12", "20.31", "-1.42"))
BIG = overview([holding("000009", "사아중공업", "KR", "6000", "193500", "214125", "1284750000", "123456700", "0.1063")],
               ("1161293300", "1284750000", "123456700", "-2140000"))
EMPTY = overview([])
MILLIONS = overview([holding("000001", "가나전자", "KR", "1200", "68211.935", "78500", "94200000", "12345678", "0.1508")],
                    ("81854322", "94200000", "12345678", "1440000"))  # 손익 8자리(#890)
SIX = overview([holding("000001", "가나전자", "KR", "12", "68212", "78500", "942000", "123456", "0.1508")],
               ("818544", "942000", "123456", "14400"))  # 손익 6자리 — 홈 세 칸이 버티는지 잰다(#890)
LONG = overview([  # 긴 종목 이름 — 비중 도넛 목록 이름 칸이 버티는지 본다(#941)
    holding("000002", "삼성바이오로직스", "KR", "2", "790000", "812000", "1624000", "44000", "0.0278"),
    holding("000001", "가나전자", "KR", "12", "71200", "78500", "942000", "87600", "0.1025"),
    holding("000004", "에스케이하이닉스", "KR", "3", "180000", "176500", "529500", "-10500", "-0.0194"),
    holding("000009", "사아중공업", "KR", "1", "4000", "4300", "4300", "300", "0.075"),  # 5천 원 아래도 조각이 남는다
], ("3071200", "3099800", "121400", "8000"))


KR_EXTRA = {"000005": ("사자화학", "52300"), "000006": ("아차소재", "18950"), "000007": ("카타소프트", "134500"), "000008": ("파하자동차", "231000"),
            "000010": ("가가식품", "9870"), "000011": ("나나에너지", "64200"), "000012": ("다다통신", "38100")}
PREV = {"BETA": "405.2", "ALFA": "188.3", "000002": "113900", "000004": "41500", "000009": "211500", "000005": "50100", "000006": "19800",
        "000007": "127900", "000008": "229000", "000010": "9500", "000011": "66000", "000012": "37800"}  # 11-24 종가(없으면 77300)
KST_ = timezone(timedelta(hours=9))


def _minutes(last: float, before: float, start: datetime, n: int, wave: float = 0.004) -> list[tuple[datetime, float]]:
    """start부터 n분 — 어제 종가(before)에서 시작해 last로 끝나는 물결 모양(가짜)."""
    out = []
    for i in range(n):
        f = i / max(1, n - 1)
        out.append((start + timedelta(minutes=i + 1), before + (last - before) * f + before * wave * math.sin(f * 9) * (1 - f)))
    out[-1] = (out[-1][0], last)
    return out


def _page(rows: list[dict], params) -> dict:
    """최신이 먼저인 봉 목록을 count·before로 자른다(토스와 같은 쪽 넘김)."""
    before = params.get("before")
    if before:
        rows = [r for r in rows if r["timestamp"] <= before]
    count = int(params.get("count") or 100)
    page, rest = rows[:count], rows[count:]
    return {"candles": page, "nextBefore": rest[0]["timestamp"] if rest else None}


def _rss(name: str) -> bytes:
    items = [("2026-11-25T04:50:00", f"{name}, 4분기 수주 늘어 주가 반등", "가나일보"), ("2026-11-25T02:10:00", f"외국인 사흘째 {name} 순매수", "다라경제"),
             ("2026-11-24T23:30:00", f"{name} 신제품 공개…증권가 목표가 올려", "마바뉴스")]
    body = "".join(f"<item><title>{t} - {p}</title><link>https://news.example.com/{i}</link>"
                   f"<pubDate>{datetime.fromisoformat(d).replace(tzinfo=UTC).strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate></item>"
                   for i, (d, t, p) in enumerate(items))
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


def _corp_zip() -> bytes:
    xml = "<result>" + "".join(f"<list><corp_code>{c}</corp_code><corp_name>{n}</corp_name><stock_code>{s}</stock_code></list>"
                               for s, c, n in (("000001", "00000001", "가나전자"), ("000002", "00000002", "다라바이오"))) + "</result>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", xml)
    return buf.getvalue()


class ScreenBroker(FakeBroker):
    def __init__(self):
        super().__init__()
        self.held = HOLDINGS
        self.last |= {"000001": "78500", "000002": "112400", "000004": "41850", "000009": "214000", "ALFA": "190.1", "BETA": "402.1"}
        self.last |= {s: v for s, (_, v) in KR_EXTRA.items()}
        for s in ("000001", "000002", "000004", "000009", *KR_EXTRA):
            self.currency[s], self.market[s] = "KRW", "KOSPI"
        for s in ("ALFA", "BETA"):
            self.currency[s], self.market[s] = "USD", "NASDAQ"
        self.names = {"000001": "가나전자", "000002": "다라바이오", "000004": "마바금융", "000009": "사아중공업", "ALFA": "알파", "BETA": "베타"}
        self.names |= {s: n for s, (n, _) in KR_EXTRA.items()}
        self.market_fakes()
        self.limits = {"upperLimitPrice": "101400", "lowerLimitPrice": "54600", "currency": "KRW"}
        self.power = {"KRW": "1240000", "USD": "356.2"}
        self.sellable = "12"
        self.us = {"today": {"date": "2026-11-25", "dayMarket": session("25T09:00:00", "25T16:50:00")}}
        # 보유 달러 주식(알파 3주·베타 0.3527주)을 산 기록 — 홈 요약 카드 환차손익 줄(LEADER-1354 4번). 환율은 지어낸 값
        self.trades = [
            {"transactionType": "BUY", "symbol": "ALFA", "assetClass": "STOCK", "quantity": "3", "currency": "USD", "netAmount": "547.20", "commission": "0.55",
             "tax": "0", "exchangeRate": "1372.50", "settled": True, "settlementDate": "2026-10-02", "transactionTime": "2026-10-02T06:30:00+09:00"},
            {"transactionType": "BUY", "symbol": "BETA", "assetClass": "STOCK", "quantity": "0.3527", "currency": "USD", "netAmount": "144.61",
             "commission": "0.14", "tax": "0", "exchangeRate": "1395.00", "settled": True, "settlementDate": "2026-11-03",
             "transactionTime": "2026-11-03T06:30:00+09:00"}]
        p = "/api/v1/"
        self.override[p + "holdings"] = lambda r: result(self.held)
        self.override[p + "candles"] = self.candles
        self.override[p + "prices"] = lambda r: result([{"symbol": s, "lastPrice": self.last[s], "currency": self.currency[s],
                                                         "timestamp": "2026-11-25T14:31:00+09:00"} for s in r.url.params["symbols"].split(",") if s in self.last])
        self.override[p + "orders"] = self.order_list

    def candles(self, r):
        """일봉: 11-25 = 지금 값, 11-24 = PREV(없으면 77300), 그 앞은 가짜 물결. 1분봉: 오늘 9:00 ~ 2:31(한국)."""
        sym, params = r.url.params["symbol"], r.url.params
        last, before = float(self.last.get(sym, 0) or 0), float(PREV.get(sym, "77300"))
        if params.get("interval") == "1m":
            rows = [{"timestamp": at.isoformat(), "closePrice": f"{v:.2f}"} for at, v in
                    _minutes(last, before, datetime(2026, 11, 25, 9, 0, tzinfo=KST_), 331)]
            rows += [{"timestamp": "2026-11-24T15:30:00+09:00", "closePrice": f"{before:.2f}"}]  # 어제 끝 봉 — 빈틈에서 끊겨야 한다
            return result(_page(list(reversed(rows[:-1])) + rows[-1:], params))
        days = [{"timestamp": "2026-11-25T00:00:00+09:00", "closePrice": self.last.get(sym)},
                {"timestamp": "2026-11-24T00:00:00+09:00", "closePrice": PREV.get(sym, "77300")}]
        for i in range(2, 200):
            d = datetime(2026, 11, 24) - timedelta(days=i - 1)
            days.append({"timestamp": f"{d.date().isoformat()}T00:00:00+09:00",
                         "closePrice": f"{before * (1 - 0.0012 * (i - 1) + 0.03 * math.sin(i / 7)):.2f}"})
        return result(_page(days, params))

    def market_fakes(self):
        """시장·종목 정보 화면용 가짜(UX-335 시안의 숫자). 이름·숫자는 모두 지어낸 것이다."""
        p = "/api/v1/"
        idx = {"KOSPI": ("2612.34", "2600.58"), "KOSDAQ": ("743.21", "746.90")}
        self.override[p + "market-indicators/prices"] = lambda r: result([{"symbol": s, "lastPrice": idx[s][0], "timestamp": "2026-11-25T14:31:00+09:00"}
                                                                          for s in r.url.params["symbols"].split(",") if s in idx])
        for s, (now_, was) in idx.items():
            def ind(r, now_=float(now_), was=float(was)):
                if r.url.params.get("interval") == "1m":
                    rows = [{"timestamp": at.isoformat(), "closePrice": f"{v:.2f}"} for at, v in
                            _minutes(now_, was, datetime(2026, 11, 25, 9, 0, tzinfo=KST_), 331, 0.003)]
                    return result(_page(list(reversed(rows)), r.url.params))
                return result({"candles": [{"timestamp": "2026-11-25T00:00:00+09:00", "closePrice": f"{now_:.2f}"},
                                           {"timestamp": "2026-11-24T00:00:00+09:00", "closePrice": f"{was:.2f}"}], "nextBefore": None})
            self.override[p + f"market-indicators/{s}/candles"] = ind
            self.override[p + f"market-indicators/{s}/investor-trading"] = lambda r: result({"records": [{
                "date": "2026-11-25", "updatedAt": "2026-11-25T14:30:00+09:00",
                "individual": {"buyAmount": "5000000000000", "sellAmount": "5124000000000"},
                "foreigner": {"buyAmount": "3098000000000", "sellAmount": "3000000000000"},
                "institution": {"buyAmount": "2026000000000", "sellAmount": "2000000000000"}}], "nextUntil": None})
        self.override[p + "orderbook"] = self.book
        self.override[p + "trades"] = lambda r: result([{"price": self.last.get(r.url.params["symbol"]), "volume": v, "timestamp": f"2026-11-25T14:31:0{i}+09:00"}
                                                        for i, v in ((5, "12"), (3, "3"), (1, "40"))][: int(r.url.params.get("count", 10))])
        for s in self.last:
            self.override[p + f"stocks/{s}/warnings"] = (lambda r: result([{"warningType": "INVESTMENT_WARNING", "exchange": "KRX", "startDate": "2026-11-24",
                                                                             "endDate": None}])) if s == "000002" else (lambda r: result([]))
            self.override[p + f"stocks/{s}/investor-trading"] = self.trend if self.currency.get(s) == "KRW" else \
                (lambda r: error(400, "unsupported-market"))
        self.override[p + "rankings"] = self.ranks
        self.override[p + "rankings/investor-trading"] = lambda r: result({
            who: {"rankedAt": "2026-11-25T14:30:00+09:00", "netBuyRankings": [{"rank": i + 1, "symbol": s, "currency": "KRW", "netBuyAmount": a}
                                                                               for i, (s, a) in enumerate(rows)], "netSellRankings": []}
            for who, rows in (("foreigner", (("000001", "98000000000"), ("000007", "41200000000"), ("000005", "18300000000"))),
                              ("institution", (("000008", "52100000000"), ("000001", "26000000000"), ("000011", "9800000000"))),
                              ("individual", (("000002", "12000000000"),)))})
        sectors = [("10", "전기·전자"), ("20", "금융"), ("30", "바이오"), ("40", "화학"), ("50", "자동차")]
        members = {"10": ("000001", "000007", "000012"), "20": ("000004",), "30": ("000002", "000006"), "40": ("000005", "000011"), "50": ("000008", "000009")}
        self.override[p + "sectors"] = lambda r: result({"sectors": [{"sectorId": i, "name": n, "depth": 0, "parentSectorId": None} for i, n in sectors]})
        self.override[p + "sectors/rankings"] = lambda r: result({"rankings": [
            {"rank": k + 1, "sectorId": i, "name": n, "changeRate": c, "currency": "KRW"}
            for k, ((i, n), c) in enumerate(zip(sectors, ("0.0312", "0.0188", "0.0094", "-0.0041", "-0.0122")))]})
        for i, _ in sectors:
            self.override[p + f"sectors/{i}/stocks"] = lambda r, i=i: result({"stocks": [
                {"symbol": s, "name": self.names[s], "currency": "KRW", "marketCapitalization": "1000000000000"} for s in members[i]]
                if r.url.params.get("marketCountry") == "KR" else []})
        self.override[p + "transactions"] = self.history
        self.override[p + "commissions"] = lambda r: result([{"marketCountry": "KR", "commissionRate": "0.00015"},
                                                             {"marketCountry": "US", "commissionRate": "0.001"}])
        # 토스 밖(stock/info.py) — 구글 뉴스 RSS · DART · SEC
        self.override["/rss/search"] = lambda r: httpx.Response(200, content=_rss(r.url.params["q"].split('"')[1]))
        self.override["/api/corpCode.xml"] = lambda r: httpx.Response(200, content=_corp_zip())
        self.override["/api/list.json"] = lambda r: httpx.Response(200, json={"status": "000", "list": [
            {"rcept_no": "20261114000123", "report_nm": "분기보고서 (2026.09)", "rcept_dt": "20261114"},
            {"rcept_no": "20261030000456", "report_nm": "[기재정정]단일판매ㆍ공급계약체결", "rcept_dt": "20261030"},
            {"rcept_no": "20261021000789", "report_nm": "기업설명회(IR)개최(안내공시)", "rcept_dt": "20261021"}]})
        self.override["/api/fnlttSinglAcnt.json"] = lambda r: httpx.Response(200, json={"status": "000", "list": [
            {"fs_div": "CFS", "sj_div": "IS", "account_nm": n, "thstrm_amount": a, "frmtrm_amount": b}
            for n, a, b in (("매출액", "312,400,000,000", "287,100,000,000"), ("영업이익", "28,700,000,000", "31,200,000,000"),
                            ("당기순이익", "21,300,000,000", "19,800,000,000"))]}
            if (r.url.params["bsns_year"], r.url.params["reprt_code"]) == ("2026", "11014") else {"status": "013"})
        self.override["/files/company_tickers.json"] = lambda r: httpx.Response(200, json={"0": {"cik_str": 1111, "ticker": "ALFA", "title": "Alfa"}})
        # SEC XBRL 3개월 값 — 기간(start~end)으로 달력 분기를 정한다(issue #996)
        q26, q25 = ("2026-06-28", "2026-09-26", "2026-10-30", "CY2026Q3"), ("2025-06-29", "2025-09-27", "2025-10-31", "CY2025Q3")
        for tag, rows in (("RevenueFromContractWithCustomerExcludingAssessedTax", ((q26, 9420000000), (q25, 8800000000))),
                          ("OperatingIncomeLoss", ((q26, 2210000000), (q25, 2350000000))),
                          ("NetIncomeLoss", ((q26, 1830000000), (q25, 1700000000)))):
            self.override[f"/api/xbrl/companyconcept/CIK0000001111/us-gaap/{tag}.json"] = lambda r, rows=rows: httpx.Response(
                200, json={"units": {"USD": [{"start": s, "end": e, "filed": f, "frame": fr, "form": "10-Q", "val": v} for (s, e, f, fr), v in rows]}})
        # SEC 공시 목록(노바 filings, LEADER-1284) — 4는 걸러질 종류(4 = 내부자 거래), 맨 끝은 1년보다 오래됨
        sub = (("8-K", "2026-11-20", "0001111000-26-000031", "alfa-8k.htm", "8-K"), ("4", "2026-11-18", "0001111000-26-000030", "f4.xml", ""),
               ("10-Q", "2026-10-30", "0001111000-26-000029", "alfa-10q.htm", "Quarterly report"),
               ("10-K", "2026-02-20", "0001111000-26-000010", "", "Annual report"), ("10-K", "2025-02-21", "0001111000-25-000010", "a.htm", ""))
        self.override["/submissions/CIK0000001111.json"] = lambda r: httpx.Response(200, json={"filings": {"recent": {
            k: [row[i] for row in sub] for i, k in enumerate(("form", "filingDate", "accessionNumber", "primaryDocument", "primaryDocDescription"))}}})
        # Nasdaq 공개 API(stock/schedule.py, LEADER-1354 10번) — 실적 발표 예정일·배당(실측 꼴 2026-12-15). 날짜는 지어낸 것
        self.override["/api/analyst/ALFA/earnings-date"] = lambda r: httpx.Response(200, json={"data": {
            "reportText": "Alfa Inc. is expected* to report earnings on  12/17/2026 after market close.  The report will be for the fiscal Quarter ending Nov 2026."},
            "status": {"rCode": 200}})
        self.override["/api/analyst/BETA/earnings-date"] = lambda r: httpx.Response(200, json={"data": {"reportText": ""}, "status": {"rCode": 200}})
        self.override["/api/quote/ALFA/dividends"] = lambda r: httpx.Response(200, json={"data": {"dividends": {"rows": []}}})
        self.override["/api/quote/BETA/dividends"] = lambda r: httpx.Response(200, json={"data": {"dividends": {"rows": [
            {"exOrEffDate": "12/21/2026", "type": "Cash", "amount": "$0.31", "paymentDate": "12/25/2026"},
            {"exOrEffDate": "09/21/2026", "type": "Cash", "amount": "$0.31", "paymentDate": "09/25/2026"}]}}})

    def book(self, r):
        last = float(self.last.get(r.url.params["symbol"], 0) or 0)
        tick = 100 if last >= 50000 else 0.05 if last < 1000 else 10
        vols = ("1204", "860", "2310", "540", "1780")
        return result({"currency": self.currency.get(r.url.params["symbol"], "KRW"), "timestamp": "2026-11-25T14:31:05+09:00",
                       "asks": [{"price": f"{last + tick * (i + 1):g}", "volume": v} for i, v in enumerate(vols)],
                       "bids": [{"price": f"{last - tick * i:g}", "volume": v} for i, v in enumerate(reversed(vols))]})

    def trend(self, r):
        days = ("2026-11-25", "2026-11-24", "2026-11-21", "2026-11-20", "2026-11-19")
        net = ((None, "42100", "-38900"), ("-120500", "88200", "31400"), ("35200", "-61800", "24100"), ("-8100", "15300", "-9600"), ("51000", "-47200", "-2300"))
        return result({"records": [{"date": d, "updatedAt": f"{d}T14:30:00+09:00", "individual": {"netBuyVolume": a} if a else None,
                                    "foreigner": {"netBuyVolume": b}, "institution": {"netBuyVolume": c}} for d, (a, b, c) in zip(days, net)],
                       "nextUntil": None})

    def ranks(self, r):
        kr = r.url.params["marketCountry"] == "KR"
        pool = [s for s in self.last if (self.currency.get(s) == "KRW") == kr]
        kind = r.url.params["type"]

        def rate(s):
            was = float(PREV.get(s, "77300"))
            return (float(self.last[s]) - was) / was

        pool.sort(key=lambda s: -rate(s) if kind == "TOP_GAINERS" else rate(s) if kind == "TOP_LOSERS" else -float(self.last[s]))
        return result({"rankedAt": "2026-11-25T14:30:00+09:00", "rankings": [
            {"rank": i + 1, "symbol": s, "currency": self.currency[s], "price": {"lastPrice": self.last[s], "basePrice": "0", "changeRate": f"{rate(s):.4f}"}}
            for i, s in enumerate(pool[: int(r.url.params.get("count", 100))])]})

    def history(self, r):
        if r.url.params.get("transactionTypes"):  # 매매·입출고만 처음부터(실현손익·환차손익, LEADER-1354) — 거래내역 화면 줄과 따로 둔다
            return result({"transactions": self.trades, "nextCursor": None, "hasNext": False})
        rows = [{"transactionType": "BUY", "symbol": "000001", "quantity": "2", "currency": "KRW", "netAmount": "157023", "commission": "23", "tax": "0",
                 "settled": False, "settlementDate": "2026-11-27", "transactionTime": None},
                {"transactionType": "DIVIDEND", "symbol": "000004", "currency": "KRW", "netAmount": "12690", "commission": "0", "tax": "2310",
                 "settled": True, "settlementDate": "2026-11-25", "transactionTime": "2026-11-25T13:15:00+09:00"},
                {"transactionType": "SELL", "symbol": "000002", "quantity": "1", "currency": "KRW", "netAmount": "112383", "commission": "17", "tax": "0",
                 "settled": True, "settlementDate": "2026-11-24", "transactionTime": "2026-11-24T10:02:00+09:00"},
                {"transactionType": "DEPOSIT", "currency": "KRW", "netAmount": "500000", "commission": "0", "tax": "0", "settled": True,
                 "settlementDate": "2026-11-24", "transactionTime": "2026-11-24T09:01:00+09:00"},
                {"transactionType": "EXCHANGE_IN", "currency": "USD", "netAmount": "200", "commission": "0", "tax": "0", "settled": True,
                 "settlementDate": "2026-11-21", "transactionTime": "2026-11-21T16:40:00+09:00"}]
        first = r.url.params.get("cursor") is None
        return result({"transactions": rows[:3] if first else rows[3:], "nextCursor": "PAGE-2" if first else None, "hasNext": first})

    def order_list(self, r):
        if r.method == "POST":
            return self.answer(r)
        done = r.url.params["status"] == "CLOSED"
        want = r.url.params.get("symbol")
        return result({"orders": [o for o in self.orders.values() if (o["status"] not in ("PENDING", "PENDING_CANCEL", "PARTIAL")) == done
                                  and want in (None, o["symbol"])], "hasNext": False})

    def info(self, s):
        return super().info(s) | ({"name": self.names[s]} if s in self.names else {})

    def add_mock(self, oid="TOSS-OPEN", **kw):
        self.add(oid, **({"symbol": "000001", "price": "77000", "quantity": "2", "orderedAt": "2026-11-25T13:12:00+09:00",
                          "execution": {"filledQuantity": "0"}} | kw))


def clear_memory():
    for memo in (stock_ui._FORMS, stock_ui._FINDS, stock_ui._HELD, stock_ui._PICKS, stock_ui._NOTICES, stock_ui._NEXT, stock_ui._PERIODS,
                 stock_market._PICKS, stock_market._PAGES, stock_ui._MODS, stock_alerts._FORMS):
        memo.clear()


def make_stock(app, broker, clock, **kw):
    """도는 앱에 가짜 토스를 끼운다."""
    settings = app.state.settings.model_copy(update={"stock_key": KEK, "dev_auth": False})
    app.state.stock = StockService(settings, app.state.db, broker.transport, now_ms=lambda: clock[0], sleep=lambda s: None, **kw)
    app.state.stock.info._now = lambda: datetime.fromtimestamp(clock[0] / 1000, UTC)  # 실적의 '올해'가 시험을 돌린 날에 기대지 않게(issue #1229)
    return app.state.stock


def add_phone(app, user_id, device=PHONE, label="가짜폰 A1", used_ms=NOW + 120_000):
    """등록된 휴대폰 한 줄(화면만 본다 — 서명은 test_stock_phone.py)."""
    phones = app.state.stock.phones
    with app.state.db.open() as s:
        row = StockApprover(user_id=user_id, device_id=device, label=label, public_key=b"x", mac=b"", created_ms=NOW - 86_400_000, used_ms=used_ms)
        s.add(row)
        s.flush()
        row.mac = phones.approver.mac(row)
        s.commit()
        return row.id


def add_listings(app, rows=(("000001", "가나전자"), ("000003", "가나전자우"))):
    with app.state.db.open() as s:
        s.execute(insert(StockListing), [{"market": "KOSPI", "symbol": a, "name": b, "security_type": "STOCK", "fetched_at": datetime(2026, 11, 25)} for a, b in rows])
        s.commit()


def set_order(app, order_id, **kw):
    with app.state.db.open() as s:
        s.execute(update(StockOrder).where(StockOrder.id == order_id).values(**kw))
        s.commit()


# 스냅샷 장면: 이름 → (누르기 전에 바꿀 것, route, params). 주문 확인은 status 표의 줄마다 하나
def trade(kind, symbol, qty, net, day, rate=None, currency="USD"):
    return {"transactionType": kind, "symbol": symbol, "assetClass": "STOCK", "quantity": qty, "currency": currency, "netAmount": net,
            "exchangeRate": rate, "settled": True, "settlementDate": day, "transactionTime": f"{day}T06:30:00+09:00"}


# '올해 손익' 화면(LEADER-1354 5번)에 더하는 매매 — 해외 이익(공제 넘음)·해외 손실·국내·원가 모름(산 기록 없는 매도)·작년 매도. 지어낸 값
PNL_TRADES = [
    trade("BUY", "ALFA", "10", "1000", "2026-02-02", "1300"), trade("SELL", "ALFA", "10", "4000", "2026-09-01", "1450"),  # +4,500,000
    trade("BUY", "BETA", "5", "2000", "2026-03-03", "1350"), trade("SELL", "BETA", "5", "1200", "2026-07-01", "1400"),  # −1,020,000
    trade("BUY", "000001", "10", "700000", "2026-05-06", currency="KRW"), trade("SELL", "000001", "5", "400000", "2026-08-06", currency="KRW"),  # +50,000
    trade("SELL", "000002", "1", "112383", "2026-11-24", currency="KRW"),  # 원가 모름
    trade("BUY", "000004", "2", "80000", "2025-03-03", currency="KRW"), trade("SELL", "000004", "2", "90000", "2025-12-30", currency="KRW"),  # 작년 +10,000
]


PHONE_HEADERS = {"X-Moonlet-Client": f"android/117/{PHONE}"}
CONFIRM_SCENES = ("waiting", "warned", "stopped", "market", "cancel", "modify", "expired", "sending", "accepted", "rejected", "notsent", "unknown", "closed", "moved",
                  "discarded")


def fill_stock(app, user_id):
    """모든 주식 장면의 상태를 만들고 {자리표: 값}을 돌린다."""
    clear_memory()
    clock, broker = [NOW], ScreenBroker()
    stock = make_stock(app, broker, clock)
    stock.info._settings = stock.info._settings.model_copy(update={"dart_api_key": "fake-dart-0000"})  # 공시·국내 실적 줄이 보이는 모습(가짜 DART)
    stock.register(user_id, ID, SECRET)
    stock.refresh_sector_map(user_id)  # 종목 첫 줄·종목 정보의 섹터(배경 작업을 미리)
    add_listings(app)
    add_phone(app, user_id)
    add_phone(app, user_id, "phone-0002", "가짜폰 B2", NOW - 26 * 86_400_000)
    broker.add_mock()
    broker.add_mock("TOSS-DONE", status="FILLED", quantity="3", price="78000", orderedAt="2026-11-25T14:33:00+09:00", execution={"filledQuantity": "3"})
    broker.add_mock("TOSS-CUT", symbol="000004", status="CANCELED", quantity="5", price="41000", orderedAt="2026-11-24T10:05:00+09:00",
                    execution={"filledQuantity": "2"})
    desk = stock.orders_desk
    buy = lambda **kw: desk.draft(user_id, kw.pop("kind", "buy"), kw.pop("symbol", "000001"), kw.pop("quantity", 3),  # noqa: E731
                                  **({"price": "78000"} | kw))
    ids = {"waiting": buy(made_on="android").id, "stopped": buy(quantity=15, made_on="android").id,
           "market": buy(kind="sell", order_type="MARKET", price=None, made_on="android").id,
           "cancel": desk.draft_cancel(user_id, "TOSS-OPEN", made_on="android").id,
           "modify": desk.draft_modify(user_id, "TOSS-OPEN", "76500", made_on="nova").id,  # 노바 가격 정정 초안(LEADER-1354 6번, UX-430 3절)
           # PC에서 적은 것(DV-1824)
           "pc": buy(made_on="desktop").id, "nova": buy(quantity=2, price="78100", made_on="nova").id,  # 노바가 적은 초안(LEADER-1141)
           "alfa": buy(kind="sell", symbol="ALFA", quantity=1, order_type="MARKET", price=None, made_on="android").id}
    broker.add_mock("TOSS-BANK", symbol="000004", price="41000")
    ids["pccancel"] = desk.draft_cancel(user_id, "TOSS-BANK", made_on="desktop").id
    del broker.orders["TOSS-BANK"]
    stock_ui._NOTICES.put((user_id, "confirm", str(ids["stopped"])), ("power", "주문 가능 금액이 부족해요", float("inf")))
    broker.power["KRW"] = "900000000"
    broker.us = {"today": {"date": "2026-11-25"}}
    ids["warned"] = buy(symbol="ALFA", quantity=1, price="190", made_on="android").id
    ids["pchigh"] = buy(symbol="000001", quantity=1100, price="100000", high_value_ok=True, made_on="desktop").id
    sent = {"sent_ms": NOW + 120_000}
    for name, kw in {
        "expired": {"status": "expired"}, "sending": {"status": "sending", **sent}, "accepted": {"status": "accepted", **sent},
        "rejected": {"status": "rejected", "code": "order-hours-closed", "http_status": 422, **sent,
                     "detail": json.dumps({"retryAfterAt": "2026-11-26T09:00:00+09:00", "nearestPrices": ["78000", "78100"]})},
        "notsent": {"status": "not_sent", "code": "network", **sent}, "closed": {"status": "closed", **sent},
        "moved": {"status": "canceled", "code": "price_moved"}, "discarded": {"status": "canceled", "code": "discarded"},
    }.items():
        ids[name] = buy(kind="sell" if name == "moved" else "buy", symbol="000002" if name == "moved" else "000004", quantity=4 if name == "moved" else 2, price="78000").id
        set_order(app, ids[name], **kw)
    buy(kind="sell", symbol="000002", quantity=4, made_on="desktop", moved_from=ids["moved"])
    ids["lostkey"] = buy(made_on="android").id  # 기다리는 새 등록이 풀림(#890)
    set_order(app, ids["lostkey"], status="expired")
    stock_ui._NOTICES.put((user_id, "confirm", str(ids["lostkey"])), ("changed", APPROVAL_MESSAGES["changed"], float("inf")))
    ids["unknown"] = buy().id
    set_order(app, ids["unknown"], status="unknown", code="no_answer", **sent)
    broker.add_mock("TOSS-LIKE", quantity="3", price="78000", status="PENDING", orderedAt="2026-11-25T14:33:08+09:00")
    broker.power["KRW"] = "1240000"
    broker.us = {"today": {"date": "2026-11-25", "dayMarket": session("25T09:00:00", "25T16:50:00")}}
    broker.override["/cdn-cgi/trace"] = lambda r: httpx.Response(200, text="ip=203.0.113.10\n")
    stock_ui._FINDS.put((user_id,), "가나")
    stock_ui._FORMS.put((user_id, "000001", "buy"), {"type": "LIMIT", "qty": "3", "price": "78000", "high_for": None})
    stock_ui._FORMS.put((user_id, "000004", "buy"), {"type": "LIMIT", "qty": "3", "price": "41000", "high_for": None})
    ids |= add_mandates(app, user_id, stock)
    # 가격 알림(LEADER-1354 8번, UP-402 안 C): 목표가 · 손절가 · 하루 등락률(미국) · 울려서 꺼진 것
    ids["alert"] = stock.alerts.make(user_id, "000001", "above", "80000").id
    stock.alerts.make(user_id, "000001", "below", "70000")
    stock.alerts.make(user_id, "ALFA", "day_move", "5")
    fired = stock.alerts.make(user_id, "000002", "above", "110000")
    stock.alerts._fire(user_id, fired, NOW)
    stock.alerts.make(user_id, "000004", "below", "42000")  # 손절가에 닿은 줄(지금 41,850, #1205)
    return {f"{{stock-{k}}}": str(v) for k, v in ids.items()}, broker


MANDATE_SAID = "12월까지 모두 적절한 시점에 매도해"


def add_mandates(app, user_id, stock) -> dict[str, int]:
    """노바 위임장 장면(UX-334 2단계): 서명 대기 · 진행 중(체결 1건·미체결 1건) · 끝남(다 팖). 서명 값은 화면이 보지 않아 자리만 채운다."""
    md, desk = stock.mandates, stock.orders_desk
    new = lambda qty="10": md.draft(user_id, "000001", "sell", qty, "70000", None, "3", "800000", "2026-12-31", MANDATE_SAID)  # noqa: E731
    draft, active, done = new(), new(), new("4")
    with app.state.db.open() as s:
        s.execute(update(StockMandate).where(StockMandate.id.in_([active.id, done.id]))
                  .values(status="active", approver_id=1, sig="x", signed_ms=NOW - 3_600_000, last_note="오후 2:30 쉼 — 호가가 얇아 다음 칸에 다시 봄"))
        s.commit()
    for mid, qty, price, filled, avg, reason, toss_id in (
            (active.id, 2, "72100", "2", "72100", "", "TOSS-N1"), (active.id, 2, "72500", "0", None, "장 초반 강세에 절반 분할", "TOSS-N2"),
            (done.id, 4, "72800", "4", "72800", "남은 기간이 짧아 한 번에", "TOSS-N3")):
        o = desk.draft(user_id, "sell", "000001", qty, "LIMIT", price, made_on="nova")
        set_order(app, o.id, status="accepted", toss_order_id=toss_id, sent_ms=NOW - 3_600_000)  # 확인 화면의 "10분 안에 같은 종목" 줄에 안 걸리게
        md.link(o.id, mid, "sell", qty, price, reason)
        md.filled(o.id, Decimal(filled), Decimal(avg) if avg else None, filled == str(qty))
    with app.state.db.open() as s:
        s.execute(update(StockMandate).where(StockMandate.id == done.id).values(status="ended", end_reason="done", ended_ms=NOW))
        s.commit()
    # 미국 종목 위임장 서명 대기(LEADER-1354 7번, UX-430 4절) — 한도가 달러, 미국 장 안내 한 줄
    us = md.draft(user_id, "ALFA", "sell", "3", "185.5", None, "2", "1000", "2026-12-31", "알파 185달러 넘으면 3주 나눠 팔아줘")
    return {"m-draft": draft.id, "m-active": active.id, "m-done": done.id, "m-us": us.id}
