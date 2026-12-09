"""미국 종목 분기 실적(SEC XBRL) — 회계연도 4분기를 1년 값에서 채운다(issue #996).

회사는 회계연도 4분기를 10-K에 1년 값으로만 낸다. frame CYyyyyQn만 모으면 그 분기가 빠진다
(애플은 달력 3분기가 해마다 빠졌다). 아래 값은 SEC companyconcept 실제 응답(애플 매출, 2026-12-09 받음)에서 옮겼다.
"""

import httpx

from moonlet_server.stock.info import StockInfo


def _row(start, end, val, form, filed, frame=None):
    r = {"start": start, "end": end, "val": val, "form": form, "filed": filed}
    return r | ({"frame": frame} if frame else {})


# 애플 매출(RevenueFromContractWithCustomerExcludingAssessedTax) — 회계연도는 9월 마지막 토요일에 끝난다.
# 같은 기간이 다음 해 공시에 다시 나오고(비교용), 6·9개월 누계도 섞여 있다.
AAPL_REVENUE = [
    _row("2024-09-29", "2024-12-28", 124300000000, "10-Q", "2025-01-31"),
    _row("2024-09-29", "2024-12-28", 124300000000, "10-Q", "2026-01-30", "CY2024Q4"),
    _row("2024-09-29", "2025-03-29", 219659000000, "10-Q", "2025-05-02"),
    _row("2024-12-29", "2025-03-29", 95359000000, "10-Q", "2026-05-01", "CY2025Q1"),
    _row("2024-09-29", "2025-06-28", 313695000000, "10-Q", "2025-08-01"),
    _row("2025-03-30", "2025-06-28", 94036000000, "10-Q", "2026-07-31", "CY2025Q2"),
    _row("2024-09-29", "2025-09-27", 416161000000, "10-K", "2025-10-31"),
    _row("2024-09-29", "2025-09-27", 416161000000, "10-K", "2026-11-03", "CY2025"),
    _row("2025-09-28", "2025-12-27", 143756000000, "10-Q", "2026-01-30", "CY2025Q4"),
    _row("2025-09-28", "2026-03-28", 254940000000, "10-Q", "2026-05-01"),
    _row("2025-12-28", "2026-03-28", 111184000000, "10-Q", "2026-05-01", "CY2026Q1"),
    _row("2025-09-28", "2026-06-27", 364357000000, "10-Q", "2026-07-31"),
    _row("2026-03-29", "2026-06-27", 109417000000, "10-Q", "2026-07-31", "CY2026Q2"),
    _row("2025-09-28", "2026-09-26", 478834000000, "10-K", "2026-11-03", "CY2026"),
]


def _info(rows_by_tag):
    def answer(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/files/company_tickers.json":
            return httpx.Response(200, json={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}})
        tag = r.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        if tag in rows_by_tag:
            return httpx.Response(200, json={"units": {"USD": rows_by_tag[tag]}})
        return httpx.Response(404)

    return StockInfo(None, transport=httpx.MockTransport(answer))


def test_fiscal_fourth_quarter_comes_from_the_annual_value():
    info = _info({"RevenueFromContractWithCustomerExcludingAssessedTax": AAPL_REVENUE})
    got = info._quarters(320193, "RevenueFromContractWithCustomerExcludingAssessedTax")
    # 애플 회계 4분기(7~9월) = 1년 값 − 세 분기. 애플이 발표한 회계 4분기 매출: 2025년 1,024.66억 · 2026년 1,144.77억 달러
    assert got[(2025, 3)] == 416161000000 - 124300000000 - 95359000000 - 94036000000 == 102466000000
    assert got[(2026, 3)] == 478834000000 - 143756000000 - 111184000000 - 109417000000 == 114477000000
    # 3개월 값은 SEC frame과 같은 달력 분기에 놓인다(6·9개월 누계는 안 섞인다)
    assert got[(2024, 4)] == 124300000000 and got[(2025, 1)] == 95359000000 and got[(2026, 2)] == 109417000000
    assert sorted(got) == [(2024, 4), (2025, 1), (2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)]


def test_eight_quarters_have_no_hole_and_latest_is_the_10k_quarter():
    info = _info({"RevenueFromContractWithCustomerExcludingAssessedTax": AAPL_REVENUE})
    got = info.us_quarters("AAPL", 8)
    assert [q.label for q in got] == ["2026년 3분기", "2026년 2분기", "2026년 1분기", "2025년 4분기", "2025년 3분기", "2025년 2분기",
                                      "2025년 1분기", "2024년 4분기"]
    assert got[0].revenue == (114477000000, 102466000000)  # 가장 최근 분기와 1년 전 같은 분기 — 둘 다 10-K에서 채움
    assert info.us_earnings("AAPL").label == "2026년 3분기"  # 종목 화면 한 줄도 10-K 분기까지 보인다


def test_annual_without_three_quarters_adds_nothing():
    """세 분기가 다 없으면 1년 값으로 채우지 않는다 — 1년 값을 한 분기 값으로 잘못 보이지 않게."""
    rows = [r for r in AAPL_REVENUE if r["start"] != "2025-03-30"]  # 2025년 회계 3분기(4~6월)가 없음
    got = _info({"RevenueFromContractWithCustomerExcludingAssessedTax": rows})._quarters(320193, "RevenueFromContractWithCustomerExcludingAssessedTax")
    assert (2025, 2) not in got and (2025, 3) not in got and got[(2026, 3)] == 114477000000


def test_later_filing_wins_for_the_same_period():
    """같은 기간 값을 고쳐 냈으면(나중 공시) 그 값을 쓴다."""
    rows = [_row("2026-03-29", "2026-06-27", 100, "10-Q", "2026-07-31"), _row("2026-03-29", "2026-06-27", 120, "10-Q/A", "2026-09-01"),
            _row("2026-03-29", "2026-06-27", 110, "10-K", "2026-08-15")]
    assert _info({"NetIncomeLoss": rows})._quarters(320193, "NetIncomeLoss") == {(2026, 2): 120}
