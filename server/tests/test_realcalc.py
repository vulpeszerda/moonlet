"""부동산계산기 API 프록시(realcalc.py, LEADER-1031·DV-1669) — 실제 API를 부르지 않고 가짜 응답으로 본다.

응답 고정값은 DV-1666이 문서 예시로 실제 호출해 받은 응답(capacity·saving·loan)을 줄여 옮긴 것이다."""

import asyncio
import json
import logging

import httpx

from moonlet_server import realcalc
from moonlet_server.realcalc_spec import SPEC

KEY = "fake-key-for-tests-0123456789"  # 가짜 — 이 글이 로그·결과에 안 나오는지 본다

CAPACITY = {  # 실제 응답(줄임): 값이 정수로 온다, 옵션에 굵게
    "data": [
        {"적요": "대지면적", "값": 500, "비고": "입력값"},
        {"적요": "건폐율", "값": "60%", "비고": "건물 바닥면적 / 대지 면적 * 100", "옵션": "font-weight:bold"},
        {"적요": "연면적", "값": 750, "비고": "모든 층의 면적 합계"},
    ],
    "revision": 1, "success": True, "notice": "본 계산 결과는 참고용", "basis": "<b>건폐율</b><br>바닥면적&nbsp;/ 대지",
}

SAVING = {  # 실제 응답(줄임): 여러 표, 둘째 표는 회차 열
    "success": True,
    "data": [
        {"title": "계산서", "option": "", "data": [
            {"적요": "예금액", "값": "10,000,000", "비고": "입력값"},
            {"적요": "세후 이자", "값": "392,333", "비고": "실제 입금액", "옵션": "color:#d33"},
        ]},
        {"title": "적금 테이블", "option": "noIndex", "data": [
            {"회차": "1회차", "월 적금액": "500,000", "총 예금액": "10,500,000", "이자액": "30,625"},
            {"회차": "2회차", "월 적금액": "500,000", "총 예금액": "11,000,000", "이자액": "32,083"},
        ]},
    ],
}


class Fake:
    """httpx.MockTransport로 받은 요청을 모으고 정해 둔 응답을 돌린다."""

    def __init__(self, status=200, body=None, exc=None):
        self.status, self.body, self.exc, self.requests = status, body, exc, []

    def __call__(self, request):
        self.requests.append(request)
        if self.exc:
            raise self.exc
        return httpx.Response(self.status, json=self.body)

    @property
    def transport(self):
        return httpx.MockTransport(self)

    def sent(self):
        return json.loads(self.requests[-1].content)


def run(slug, params, fake, key=KEY):
    return asyncio.run(realcalc.calculate(slug, params, api_key=key, transport=fake.transport))


def test_spec_has_41_calculators_and_only_three_won_fields():
    assert len(SPEC) == 41
    won = sorted(f"{s}.{f['name']}" for s, e in SPEC.items() for p in e["params"]
                 for f in (p.get("fields") or [p]) if f["won"])
    assert won == ["buildingProperty.landPrice", "income.monthPaymentAmt", "landHolding.price"]
    arrays = sorted(s for s, e in SPEC.items() if any(p.get("kind") for p in e["params"]))
    assert len(arrays) == 9


def test_single_table_int_value_and_strong():
    fake = Fake(body=CAPACITY)
    r = run("capacity", {"ground": 500, "buildings": [[200, 250, 250], [50]]}, fake)
    assert r.ok and r.message is None
    assert len(r.tables) == 1 and r.tables[0]["title"] is None and r.tables[0]["columns"] is None
    rows = r.tables[0]["rows"]
    assert rows[0] == {"label": "대지면적", "value": "500", "note": "입력값", "strong": False}
    assert rows[1]["strong"] is True and rows[2]["value"] == "750"
    assert r.basis.startswith("<b>건폐율</b>")
    req = fake.requests[0]
    assert str(req.url) == "https://calcapi.fran.kr/v1/capacity"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert fake.sent() == {"ground": 500, "buildings": [[200, 250, 250], [50]]}


def test_multi_tables_and_column_table():
    r = run("saving", {"deposit": 1000, "saving": 50, "period": 12, "rate": 3.5}, Fake(body=SAVING))
    assert r.ok and [t["title"] for t in r.tables] == ["계산서", "적금 테이블"]
    assert r.tables[0]["rows"][1]["strong"] is True  # 색 지정
    t = r.tables[1]
    assert t["rows"] == [] and t["columns"] == ["회차", "월 적금액", "총 예금액", "이자액"]
    assert t["cells"][1] == ["2회차", "500,000", "11,000,000", "32,083"]


def test_won_fields_times_10000_and_manwon_fields_as_is():
    fake = Fake(body=CAPACITY)
    run("landHolding", {"land": [{"price": 100, "area": 1000, "cityArea": True}, {}]}, fake)
    assert fake.sent() == {"land": [{"price": 1_000_000, "area": 1000, "cityArea": "Y"}]}
    run("income", {"incomeType": "admit", "monthPaymentAmt": "20.5"}, fake)
    assert fake.sent()["monthPaymentAmt"] == 205_000
    run("buildingProperty", {"price": 50000, "landPrice": 1000, "withLand": "Y", "sepArea": 30}, fake)
    assert fake.sent()["landPrice"] == 10_000_000 and fake.sent()["price"] == 50000
    run("acquisition", {"amount": "85,000", "standardPrice": 62000}, fake)  # 취득세는 만원 그대로(실제 응답으로 확인)
    assert fake.sent()["amount"] == 85000 and fake.sent()["standardPrice"] == 62000


def test_yn_empty_unknown_and_arrays():
    fake = Fake(body=CAPACITY)
    run("transfer", {"buyAmt": 70000, "sellAmt": 95000, "buyDate": "20200115", "sellDate": 20260628,
                     "conArea": True, "baseDeduct": False, "cost": "", "jointRate": None,
                     "api_key": "x", "bogus": 1}, fake)
    assert fake.sent() == {"buyAmt": 70000, "sellAmt": 95000, "buyDate": "20200115", "sellDate": "20260628",
                           "baseDeduct": "N", "conArea": "Y"}
    run("deemedrent", {"deposit": [50000, "", 30000], "startDate": ["20250101"], "rate": 3.1}, fake)
    assert fake.sent() == {"deposit": [50000, 30000], "startDate": ["20250101"], "rate": 3.1}


def test_unknown_slug_not_called():
    fake = Fake(body=CAPACITY)
    for slug in ("account", "key", "../account", "nope"):
        r = run(slug, {}, fake)
        assert not r.ok and r.message
    assert fake.requests == []


def test_bad_date_and_missing_required_not_called():
    fake = Fake(body=CAPACITY)
    r = run("transfer", {"buyAmt": 1, "sellAmt": 2, "buyDate": "2020-01-15", "sellDate": "20260628"}, fake)
    assert r.message == "취득일자는 20250115처럼 8자리 숫자로 적어 주세요"
    assert run("transfer", {"sellAmt": 2}, fake).message == "취득가액을 적어 주세요"
    assert run("holding", {"property": [{}]}, fake).message == "물건 공시가격을 적어 주세요"
    assert run("saving", {"period": 12}, fake).message == "이자율을 적어 주세요"
    assert run("loan", {"amount": "많이"}, fake).message == "대출금액은 숫자로 적어 주세요"
    assert fake.requests == []


def test_msg_only_is_shown():
    r = run("acquisition", {"amount": 1}, Fake(body={"msg": "건물 구조를<br>선택해주세요!&nbsp;"}))
    assert not r.ok and r.message == "건물 구조를\n선택해주세요!"


def test_failures_messages_and_key_never_leaks(caplog):
    caplog.set_level(logging.DEBUG)
    cases = [
        (Fake(429, {"success": False, "msg": "rate", "code": "rate_limited"}), realcalc.MSG_RATE_LIMITED),
        (Fake(401, {"success": False, "msg": f"invalid {KEY}", "code": "invalid_api_key"}), realcalc.MSG_UNAVAILABLE),
        (Fake(502, {"error": KEY}), realcalc.MSG_UNAVAILABLE),
        (Fake(exc=httpx.ReadTimeout(f"timed out {KEY}")), realcalc.MSG_UNAVAILABLE),
        (Fake(exc=httpx.ConnectError("boom")), realcalc.MSG_UNAVAILABLE),
        (Fake(200, {"success": True, "msg": f"키 {KEY} 확인"}), "키  확인"),
    ]
    for fake, want in cases:
        r = run("loan", {"amount": 30000, "rate": 4.2, "repayType": "pSame", "period": 360}, fake)
        assert not r.ok and r.message == want
        assert KEY not in repr(r)
    assert KEY not in caplog.text and "ReadTimeout" in caplog.text


def test_no_key_not_called(monkeypatch):
    fake = Fake(body=CAPACITY)
    r = run("capacity", {"ground": 500, "buildings": [[1]]}, fake, key="")
    assert r.message == realcalc.MSG_UNAVAILABLE and fake.requests == []

    class S:
        realcalc_api_key = ""

    monkeypatch.setattr("moonlet_server.config.get_settings", lambda: S())
    r = asyncio.run(realcalc.calculate("capacity", {"ground": 500, "buildings": [[1]]}, transport=fake.transport))
    assert r.message == realcalc.MSG_UNAVAILABLE and fake.requests == []


def test_html_spans():
    assert realcalc.html_spans("과세표준 <b>3억</b><br>× <i>1%</i> &amp; <strong>끝</strong>") == [
        ("과세표준 ", False), ("3억", True), ("\n× 1% & ", False), ("끝", True)]
    assert realcalc.html_text("a<br/>b&nbsp;c<span style='x'>d</span>") == "a\nb cd"
    assert realcalc.html_spans(None) == []
