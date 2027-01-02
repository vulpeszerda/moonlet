"""주식 개선 2차(집주인 지시 LEADER-1354, 설계 UX-430): 미체결 주문 가격 정정 입구(6번, UP-401 안 A) · 가격 알림(8번, UP-402 안 C) ·
보유 종목 일정 달력과 하루 전 알림(10번, UP-403 모양 B + 알림 P). 가짜 토스·가짜 Nasdaq으로만 돈다 — 실주문 없음."""

from datetime import UTC, date, datetime

import httpx
import pytest
from test_messaging import auth, client, push  # noqa: F401
from test_stock import me  # noqa: F401
from test_stock_screens import _fresh, clock, desk, page, phone, rendered, shown, svc, tap, toss  # noqa: F401
from test_ui import walk

from moonlet_server.stock import StockError, errors
from moonlet_server.stock import schedule as sch
from moonlet_server.stock.alerts import CHECK_SECONDS
from moonlet_server.stock.alert_watch import AlertWatch as StockWatch
from moonlet_server.stock.alert_watch import set_remind
from moonlet_server.ui.compat import CALENDAR_RENDERER
from moonlet_server.ui.screens import stock_nova

KST_8PM_1216 = int(datetime(2026, 12, 16, 11, 5, tzinfo=UTC).timestamp() * 1000)  # 한국 12-16 20:05
KST_8PM_1224 = int(datetime(2026, 12, 24, 11, 0, tzinfo=UTC).timestamp() * 1000)  # 한국 12-24 20:00
KST_7PM_1216 = int(datetime(2026, 12, 16, 10, 59, tzinfo=UTC).timestamp() * 1000)  # 한국 12-16 19:59


class Messenger:
    def __init__(self):
        self.sent = []

    def send(self, user_id, title, body, kind="message", link=None, **kw):
        self.sent.append((user_id, title, body, link))


@pytest.fixture
def kr_days(svc):
    """국내 공휴일 — 공공데이터 대신(이름은 특일정보가 주는 그대로)."""
    svc.schedule._kr = lambda y, m: {date(2026, 12, 25): "성탄절"} if m == 12 else {}


def buttons(p):
    return [n["label"] for n in walk(p["body"]) if n.get("type") == "button"]


# ---- 6번: 가격 정정 입구 ----


def test_open_limit_order_shows_modify_above_cancel(svc, toss, phone, page):
    toss.add_mock()  # 가나전자 매수 지정가 77,000원 2주, 안 채워짐
    p = page("stock/orders/one", id="TOSS-OPEN")
    assert buttons(p)[:2] == ["가격 정정", "주문 취소"]
    [b] = [n for n in walk(p["body"]) if n.get("label") == "가격 정정"]
    assert b["variant"] == "outlined" and b["width"] == "fill"
    assert b["action"] == {"type": "navigate", "route": "stock/order", "params": {"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}}


@pytest.mark.parametrize("kw", [{"orderType": "MARKET", "price": None}, {"status": "FILLED", "execution": {"filledQuantity": "2"}},
                                {"status": "PENDING_CANCEL"}])
def test_no_modify_for_market_or_ended(svc, toss, phone, page, kw):
    toss.add_mock(**kw)
    assert "가격 정정" not in buttons(page("stock/orders/one", id="TOSS-OPEN"))


def test_modify_mode_only_price_is_editable(svc, toss, phone, page):
    toss.add_mock(execution={"filledQuantity": "1"})
    p = page("stock/order", symbol="000001", side="buy", modify="TOSS-OPEN")
    assert p["title"] == "가나전자 매수 가격 정정"
    fields = [n for n in walk(p["body"]) if n.get("type") in ("text_field", "chips")]
    assert [(n["type"], n["id"], n.get("value")) for n in fields] == [("text_field", "price", "77000")]  # 처음 값 = 지금 주문 가격
    text_ = shown(p)
    for x in ("가나전자", "매수", "1주", "지금 주문 가격 77,000원"):  # 종목·방향·안 채워진 수량은 글로만
        assert x in text_, x
    assert "정정 확인" in buttons(p)


def test_same_price_is_refused_and_nothing_is_drafted(svc, toss, phone, tap, desk, me):  # noqa: F811
    toss.add_mock()
    out = tap("stock/order", "draft_modify", params={"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}, form={"price": "77000"})
    assert errors.MSG_MODIFY_SAME in shown(rendered(out))
    assert desk.waiting(me) == []


def test_modify_makes_a_draft_and_goes_to_confirm_without_sending(svc, toss, phone, tap, desk, me):  # noqa: F811
    toss.add_mock()
    posts = [r for r in toss.seen if r.method != "GET"]
    out = tap("stock/order", "draft_modify", params={"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}, form={"price": "76,500"})
    [nav] = [e for e in out if e["type"] == "navigate"]
    assert nav["route"] == "stock/confirm"
    o = desk.get(me, int(nav["params"]["id"]))
    assert (o.kind, o.status, o.orig_order_id, o.price) == ("modify", "waiting", "TOSS-OPEN", "76500")
    assert [r for r in toss.seen if r.method != "GET"] == posts  # 지문 전엔 토스에 아무것도 안 나간다


# ---- 8번: 가격 알림 ----


def test_menu_and_empty_list(svc, page):
    p = page("stock/alerts")
    assert "걸어 둔 알림이 없어요. ＋로 만들거나 노바에게 말해 보세요." in shown(p)
    [add] = p["actions"]
    assert add["action"] == {"type": "navigate", "route": "stock/find", "params": {"pick": "alert"}}


def test_find_with_pick_goes_to_alert_edit(client, svc, page, tap):  # noqa: F811
    from stock_fixtures import add_listings
    add_listings(client.app)
    p = rendered(tap("stock/find", "find", params={"pick": "alert"}, form={"q": "가나"}))
    targets = [n["action"] for n in walk(p["body"]) if n.get("type") == "list_item" and n.get("action")]
    assert targets and all(a["route"] == "stock/alerts/edit" for a in targets)


def test_make_list_toggle_and_delete_on_screens(svc, page, tap, me):  # noqa: F811
    p = page("stock/alerts/edit", symbol="000001")
    assert [o["label"] for n in walk(p["body"]) if n.get("type") == "chips" for o in n["options"]] == ["목표가 이상", "손절가 이하", "하루 등락률"]
    assert "지금 78,500원" in shown(p)
    assert "알림 지우기" not in buttons(p)  # 새로 만들 때는 지울 것이 없다
    out = tap("stock/alerts/edit", "save", params={"symbol": "000001"}, form={"kind": "above", "value": "80,000"})
    assert [e["type"] for e in out] == ["toast", "back", "back"]
    [a] = svc.alerts.list(me)
    assert (a.kind, str(a.value), a.enabled, a.name) == ("above", "80000", True, "가나전자")
    lst = page("stock/alerts")
    assert "가나전자 80,000원 이상" in shown(lst) and "지금 78,500 · 1.9% 남음" in shown(lst)
    tap("stock/alerts", "toggle", form={f"on_{a.id}": False}, id=a.id)
    assert not svc.alerts.get(me, a.id).enabled
    [b] = [n for n in walk(page("stock/alerts/edit", id=a.id)["body"]) if n.get("label") == "알림 지우기"]
    assert (b["variant"], b["width"]) == ("danger", "fill")
    assert (b["action"]["name"], b["action"]["confirm"], b["action"]["confirm_label"]) == ("delete", "이 알림을 지울까요?", "지우기")  # 지우기 전에 한 번 묻는다(#1218)
    tap("stock/alerts/edit", "delete", params={"id": str(a.id)})
    assert svc.alerts.list(me) == []


def supportings(p):
    return [n["supporting"] for n in walk(p["body"]) if n.get("type") == "list_item"]


def test_list_does_not_say_passed_when_price_is_unknown(svc, toss, page, me):  # noqa: F811
    svc.alerts.make(me, "000001", "above", "80000")
    svc.alerts.make(me, "000001", "below", "70000")
    svc.alerts._fire(me, svc.alerts.make(me, "000001", "above", "78000"), 1)
    toss.override["/api/v1/prices"] = lambda r: httpx.Response(500, json={})
    assert sorted(supportings(page("stock/alerts"))) == sorted(["지금 못 받음", "손절가 · 지금 못 받음", "지금 못 받음 · 울려서 꺼졌어요"])


def test_stop_loss_line_shows_what_is_left(svc, page, me):  # noqa: F811
    svc.alerts.make(me, "000001", "below", "70000")  # 지금 78,500
    svc.alerts.make(me, "000001", "below", "78500")  # 같으면 닿은 것
    svc.alerts._fire(me, svc.alerts.make(me, "000001", "below", "79000"), 1)
    assert sorted(supportings(page("stock/alerts"))) == sorted(
        ["손절가 · 지금 78,500 · 10.8% 남음", "손절가 · 지금 78,500 · 아래예요", "손절가 · 지금 78,500 · 울려서 꺼졌어요"])


def test_day_move_line_says_the_real_date(svc, toss, page, clock, me):  # noqa: F811
    """하루 등락은 시세 날짜(한국)를 적는다 — 쉬는 날 지난 거래일 등락을 '오늘'이라고 하지 않는다(issue #1235)."""
    svc.alerts.make(me, "000001", "day_move", "5")
    svc.alerts._fire(me, off := svc.alerts.make(me, "000001", "day_move", "3"), 1)
    svc.alerts.switch(me, off.id, False)

    def lines(*want):
        svc._memo.clear()
        assert sorted(supportings(page("stock/alerts"))) == sorted([*want, *(f"{x} · 울려서 꺼졌어요" for x in want)])

    lines("오늘 +1.6%")  # 시세 2026-11-25, 지금도 그날
    today = clock[0]
    for now, want in ((datetime(2026, 11, 28, 1, 0, tzinfo=UTC), "11월 25일 +1.6%"), (datetime(2027, 1, 2, 1, 0, tzinfo=UTC), "2026. 11. 25 +1.6%")):
        clock[0] = int(now.timestamp() * 1000)
        lines(want)
    clock[0] = today
    toss.override["/api/v1/prices"] = lambda r: httpx.Response(200, json={"result": [{"symbol": "000001", "lastPrice": "78500", "currency": "KRW"}]})
    lines("+1.6%")  # 시세 시각을 못 받음
    toss.override["/api/v1/candles"] = lambda r: httpx.Response(500, json={})
    lines("오늘 못 받음")  # 전 거래일 종가를 못 받음


def test_value_that_would_fire_now_is_told_not_blocked(svc, tap, me):  # noqa: F811
    p = rendered(tap("stock/alerts/edit", "preview", params={"symbol": "000001"}, form={"kind": "above", "value": "70000"}))
    assert "목표가가 지금 가격보다 낮아요" in shown(p)
    tap("stock/alerts/edit", "save", params={"symbol": "000001"}, form={"kind": "above", "value": "70000"})
    assert len(svc.alerts.list(me)) == 1


def inputs(p):
    return {n["id"]: n["value"] for n in walk(p["body"]) if n.get("type") in ("text_field", "chips")}


def test_edit_opens_with_saved_values_but_keeps_what_is_being_typed(svc, page, tap, me):  # noqa: F811
    """저장 안 한 입력이 다음에 열 때 저장된 값처럼 보이지 않는다(LEADER-1562). 연 채로 다시 받으면(앱으로 돌아옴) 적던 값 그대로."""
    a = svc.alerts.make(me, "000001", "above", "80000")
    b = svc.alerts.make(me, "000001", "day_move", "5")
    for alert, saved, typed in ((a, {"kind": "above", "value": "80000"}, {"kind": "below", "value": "70000"}),
                                (b, {"kind": "day_move", "value": "5"}, {"kind": "above", "value": "90000"})):
        opened = page("stock/alerts/edit", id=alert.id)
        assert inputs(opened) == saved
        p = rendered(tap("stock/alerts/edit", "preview", params=opened["params"], form=typed))
        assert inputs(p) == typed
        assert inputs(page("stock/alerts/edit", **p["params"])) == typed  # 연 채로 다시 받음 — 앱은 받은 화면의 params로 부른다
        assert inputs(page("stock/alerts/edit", id=alert.id)) == saved  # 나갔다 새로 엶


def test_refused_save_keeps_what_was_typed(svc, page, tap, me):  # noqa: F811
    a = svc.alerts.make(me, "000001", "above", "80000")
    typed = {"kind": "day_move", "value": "31"}
    p = rendered(tap("stock/alerts/edit", "save", params={"id": str(a.id)}, form=typed))
    assert inputs(p) == typed
    assert inputs(page("stock/alerts/edit", **p["params"])) == typed
    assert inputs(page("stock/alerts/edit", id=a.id)) == {"kind": "above", "value": "80000"}


def test_refused_modify_price_does_not_come_back_as_order_price(svc, toss, phone, page, tap):
    """주문 가격 정정도 같다 — 거절된 새 가격은 그 화면에만 남고, 새로 열면 지금 주문 가격."""
    toss.add_mock()
    at = {"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}
    p = rendered(tap("stock/order", "draft_modify", params=at, form={"price": "abc"}))
    assert inputs(p) == {"price": "abc"}
    assert inputs(page("stock/order", **p["params"])) == {"price": "abc"}
    assert inputs(page("stock/order", **at)) == {"price": "77000"}


def test_high_value_modify_passes_after_check_and_price_stays_on_back(svc, toss, phone, page, tap):
    toss.add_mock(quantity="2000")
    at = {"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}
    p = rendered(tap("stock/order", "draft_modify", params=at, form={"price": "76500"}))
    assert "1억원 이상 주문이에요." in shown(p)
    out = tap("stock/order", "draft_modify", params=p["params"], form={"price": "76500", "high": True})
    assert [e["route"] for e in out if e["type"] == "navigate"] == ["stock/confirm"]
    assert inputs(page("stock/order", **p["params"])) == {"price": "76500"}  # 확인 화면에서 ←
    assert inputs(page("stock/order", **at)) == {"price": "77000"}  # 새로 엶


@pytest.mark.parametrize("kind,value", [("above", "abc"), ("day_move", "31"), ("above", "78000.5"), ("nope", "1")])
def test_bad_values_are_refused(svc, me, kind, value):  # noqa: F811
    with pytest.raises(StockError):
        svc.alerts.make(me, "000001", kind, value)


def test_watch_fires_once_only_to_its_owner_in_regular_hours(client, svc, me):  # noqa: F811
    up = svc.alerts.make(me, "000001", "above", "78000")  # 지금 78,500 → 울림
    stop = svc.alerts.make(me, "000001", "below", "70000")  # 안 울림
    usd = svc.alerts.make(me, "ALFA", "above", "1")  # 미국은 데이마켓(정규장 아님) — 보지 않는다
    move = svc.alerts.make(me, "000001", "day_move", "1")  # 어제 77,300 → +1.6%
    watch = StockWatch(svc, client.app.state.db)
    done = watch.tick(mono=1000.0)
    got = {t.title: t for t in done.tells}
    assert set(got) == {"가나전자 78,000원 넘었어요 (지금 78,500원)", "가나전자 오늘 +1.6%"}
    assert all(t.user_id == me and t.route == "stock/item" and t.params == {"symbol": "000001"} for t in done.tells)
    assert not svc.alerts.get(me, up.id).enabled  # 목표가는 한 번 울리면 꺼짐
    assert svc.alerts.get(me, move.id).enabled  # 등락률은 켜진 채
    assert svc.alerts.get(me, stop.id).enabled and svc.alerts.get(me, usd.id).fired_ms is None
    assert watch.tick(mono=1000.0 + CHECK_SECONDS + 1).tells == []  # 같은 거래일엔 다시 안 울림


def test_alerts_are_per_person(svc, me):  # noqa: F811
    a = svc.alerts.make(me, "000001", "above", "80000")
    assert svc.alerts.list(me + 1000) == []
    with pytest.raises(StockError):
        svc.alerts.get(me + 1000, a.id)


def test_nova_alert_tools(svc, me):  # noqa: F811
    out = stock_nova.run(svc, me, "draft_alert", {"symbol": "000001", "kind": "below", "value": "70000"})
    assert out["alert"]["kind"] == "below" and "자동으로 사고팔지 않는다" in out["note"]
    assert [a["value"] for a in stock_nova.run(svc, me, "list_alerts", {})["alerts"]] == ["70000"]
    assert stock_nova.run(svc, me, "draft_alert", {"symbol": "000001", "kind": "sell", "value": "1"})["ok"] is False


def test_nova_prompt_says_stop_loss_is_only_an_alert():
    from moonlet_server.nova_packs import STOCK_PROMPT
    assert "손절가는 알림일 뿐 자동 매도가 아니다" in STOCK_PROMPT


# ---- 10번: 일정 ----


def test_weekdays_come_from_the_calendar():
    # 시안의 요일이 하루씩 어긋나 있었다(DV-13960) — 2026-12-01은 화요일
    assert [sch.day_label(date(2026, 12, d)) for d in (1, 18, 25, 26)] == ["12월 1일 (화)", "12월 18일 (금)", "12월 25일 (금)", "12월 26일 (토)"]


def test_us_market_holidays_2026():
    us = sch.us_holidays(2026)
    assert us[date(2026, 4, 3)] == "성금요일" and us[date(2026, 7, 3)] == "독립기념일"  # 7-4가 토요일 → 금요일
    assert us[date(2026, 11, 26)] == "추수감사절" and us[date(2026, 12, 25)] == "성탄절"
    assert all(d.weekday() < 5 for d in us)


def test_month_events_from_holdings(svc, kr_days, me):  # noqa: F811
    m = svc.schedule.month_events(me, 2026, 12)
    assert [(e.day.isoformat(), e.text) for e in m.events] == [
        ("2026-12-17", "알파 실적 발표 (장 마감 뒤)"), ("2026-12-21", "베타 배당락"),
        ("2026-12-25", "국내·미국 휴장 (성탄절)"), ("2026-12-25", "베타 배당 지급"), ("2026-12-31", "국내 휴장 (연말 휴장)")]
    assert m.held_kr and m.failed == []


# 국내 일정(DV-14189) — DART 거래소 공시 목록·원문(document.xml) 가짜. 원문은 거래소 공시 서식의 표를 줄인 꼴(날짜는 지어낸 것)
_DART_DOCS = {
    "20261201000111": '<DOCUMENT><TABLE><TR><TD>1. 일시</TD><TD>2026-12-22</TD><TD>16:00</TD></TR>'
                      '<TR><TD>2. 개최목적</TD><TD>2026년 4분기 경영실적 발표</TD></TR></TABLE></DOCUMENT>',
    "20261120000222": '<DOCUMENT><TABLE><TR><TD>1. 일시</TD><TD>2026년 12월 03일</TD></TR>'
                      '<TR><TD>2. 개최목적</TD><TD>해외 투자자 대상 회사 소개</TD></TR></TABLE></DOCUMENT>',  # 실적 아님 — 뺀다
    "20261210000333": '<DOCUMENT><TABLE><TR><TD>5. 시가배당율(%)</TD><TD>1.2</TD></TR><TR><TD>6. 배당기준일</TD><TD>2026-12-31</TD></TR>'
                      '<TR><TD>7. 배당금지급 예정일자</TD><TD>-</TD></TR><TR><TD>8. 주주총회 개최여부</TD><TD>개최</TD></TR></TABLE></DOCUMENT>',
    "20261020000444": '<DOCUMENT><TABLE><TR><TD>6. 배당기준일</TD><TD>2026-09-30</TD></TR>'
                      '<TR><TD>7. 배당금지급 예정일자</TD><TD>2026-12-18</TD></TR></TABLE></DOCUMENT>',
}


def _dart_schedule(svc, toss, docs=_DART_DOCS):
    import io
    import zipfile

    import httpx

    seen = []

    def listing(r):
        seen.append(dict(r.url.params))
        return httpx.Response(200, json={"status": "000", "list": [
            {"rcept_no": "20261210000333", "report_nm": "현금ㆍ현물배당결정", "rcept_dt": "20261210"},
            {"rcept_no": "20261201000111", "report_nm": "기업설명회(IR)개최(안내공시)", "rcept_dt": "20261201"},
            {"rcept_no": "20261120000222", "report_nm": "기업설명회(IR)개최(안내공시)", "rcept_dt": "20261120"},
            {"rcept_no": "20261115000999", "report_nm": "단일판매ㆍ공급계약체결", "rcept_dt": "20261115"},
            {"rcept_no": "20261020000444", "report_nm": "[기재정정]현금ㆍ현물배당결정", "rcept_dt": "20261020"}]})

    def document(r):
        body = docs.get(r.url.params["rcept_no"])
        if body is None:
            return httpx.Response(200, content=b'<?xml version="1.0"?><result><status>014</status></result>')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(r.url.params["rcept_no"] + ".xml", body.encode("utf-8"))
        return httpx.Response(200, content=buf.getvalue())

    toss.override["/api/list.json"] = listing
    toss.override["/api/document.xml"] = document
    svc.info._settings = svc.info._settings.model_copy(update={"dart_api_key": "fake-dart-0000"})
    return seen


def test_kr_schedule_from_dart_notices(svc, toss, kr_days, me):  # noqa: F811
    seen = _dart_schedule(svc, toss)
    m = svc.schedule.month_events(me, 2026, 12)
    kr = [(e.day.isoformat(), e.kind, e.text, e.symbol) for e in m.events if e.symbol == "000001"]
    assert kr == [("2026-12-18", "dividend", "가나전자 배당 지급", "000001"),
                  ("2026-12-22", "earnings", "가나전자 실적 발표 (기업설명회)", "000001"),
                  ("2026-12-31", "dividend", "가나전자 배당 기준일", "000001")]  # 실적 아닌 설명회·정해지지 않은 지급일(-)은 빠진다
    assert m.kr_dart and m.failed == []
    assert seen and all(p["pblntf_ty"] == "I" and p["last_reprt_at"] == "Y" for p in seen)  # 거래소 공시 · 정정은 최종본만


def test_kr_schedule_screen_and_nova(svc, toss, kr_days, page, me):  # noqa: F811
    _dart_schedule(svc, toss)
    p = page("stock/schedule", version=CALENDAR_RENDERER, view="calendar", month="2026-12")
    [cal] = [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
    assert cal["marks"]["2026-12-22"] == ["accent"] and "success" in cal["marks"]["2026-12-31"]
    assert "국내 실적 발표일은 아직 못 받아요" not in shown(p)  # 받았으니 안내 줄은 없다
    out = stock_nova.run(svc, me, "schedule", {"month": "2026-12"})
    assert "가나전자 실적 발표 (기업설명회)" in [e["text"] for e in out["events"]] and "공시를 안 낸 회사는 비어 있다" in out["kr_note"]


def test_kr_schedule_document_fails_names_the_stock(svc, toss, kr_days, me):  # noqa: F811
    _dart_schedule(svc, toss, docs={})
    m = svc.schedule.month_events(me, 2026, 12)
    assert "가나전자" in m.failed and not [e for e in m.events if e.symbol == "000001"]


def test_kr_reminder_the_day_before(client, svc, toss, kr_days, clock, me):  # noqa: F811
    _dart_schedule(svc, toss)
    watch = StockWatch(svc, client.app.state.db)
    clock[0] = int(datetime(2026, 12, 21, 11, 5, tzinfo=UTC).timestamp() * 1000)  # 한국 12-21 20:05
    [t] = watch.tick(mono=10.0).tells  # 가짜 목록은 회사마다 같아 국내 보유 둘이 같은 날
    assert t.params == {"day": "2026-12-22"} and "가나전자 실적 발표 (기업설명회)" in t.body


def test_without_public_holiday_key_fixed_days_and_a_note(svc, me):  # noqa: F811
    svc.schedule._kr = lambda y, m: (_ for _ in ()).throw(LookupError("no_key"))
    m = svc.schedule.month_events(me, 2026, 12)
    assert "국내·미국 휴장 (성탄절)" in [e.text for e in m.events] and m.notes


def test_calendar_screen(svc, kr_days, page):
    p = page("stock/schedule", version=CALENDAR_RENDERER, view="calendar", month="2026-12")
    assert p["title"] == "일정 달력"
    [cal] = [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
    assert (cal["month"], cal["lead"], cal["days"]) == ("2026-12", 2, 31)  # 1일 앞 빈칸 2개(일·월) = 화요일
    assert cal["marks"]["2026-12-25"] == ["danger", "success"] and cal["marks"]["2026-12-17"] == ["accent"]
    assert "2026-12-25" in cal["red_days"]
    legend = [x["color"] for x in cal["legend"]]
    assert legend == ["accent", "danger", "success"] and {c for v in cal["marks"].values() for c in v} <= set(legend)  # 범례 점 = 달력 점 토큰
    assert [x["label"] for x in cal["legend"]] == ["실적", "휴장", "배당"]
    assert (cal["on_select"]["type"], cal["on_select"]["name"]) == ("call", "day")
    assert cal["on_prev"]["args"] == {"to": "2026-11"} and cal["on_next"]["args"] == {"to": "2027-01"}
    assert "12월 1일 (화)" in shown(p) and "날을 누르면 그날 일정이 아래에 나와요." in shown(p)
    assert "국내 실적 발표일은 아직 못 받아요" in shown(p)


def test_pick_a_day_on_the_calendar(svc, kr_days, page, tap):
    cal = {"view": "calendar", "month": "2026-12"}
    p = rendered(tap("stock/schedule", "day", params=cal, form={"day": "2026-12-25"}, version=CALENDAR_RENDERER))
    assert p["title"] == "일정 달력" and [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
    assert "12월 25일 (금)" in shown(p) and "국내·미국 휴장 (성탄절)" in shown(p)
    p = rendered(tap("stock/schedule", "month", params=cal, to="2027-01", version=CALENDAR_RENDERER))
    [c] = [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
    assert c["month"] == "2027-01"


def test_calendar_pick_stays_on_redraw_but_not_the_next_day(svc, kr_days, page, tap, clock):  # noqa: F811
    """고른 날·달은 같은 날 다시 그리면 남고, 새로 열거나 날이 바뀌면 오늘(LEADER-1588)."""
    def at(p):
        [c] = [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
        return c["month"], c.get("selected")

    def go(**params):
        return at(page("stock/schedule", version=CALENDAR_RENDERER, **params))

    cal = {"view": "calendar"}
    opened = page("stock/schedule", version=CALENDAR_RENDERER, **cal)
    moved = rendered(tap("stock/schedule", "month", params=opened["params"], to="2026-12", version=CALENDAR_RENDERER))
    day = rendered(tap("stock/schedule", "day", params=moved["params"], form={"day": "2026-12-25"}, version=CALENDAR_RENDERER))
    again = rendered(tap("stock/schedule", "month", params=day["params"], to="2027-01", version=CALENDAR_RENDERER))
    want = [("2026-11", "2026-11-25"), ("2026-12", "2026-12-01"), ("2026-12", "2026-12-25"), ("2027-01", "2027-01-01")]
    pages = [opened, moved, day, again]
    assert [at(p) for p in pages] == want and [go(**p["params"]) for p in pages] == want
    assert go(**cal) == want[0]
    clock[0] += 86_400_000
    assert {go(**p["params"]) for p in pages} == {("2026-11", "2026-11-26")}


def test_old_renderer_calendar_gets_a_dated_list(svc, kr_days, page):
    p = page("stock/schedule", version=CALENDAR_RENDERER - 1, view="calendar", month="2026-12")
    assert p["title"] == "일정 달력" and not [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
    text_ = shown(p)
    assert "12월 1일" not in text_ and "2026년 12월" in text_ and buttons(p) == ["‹ 11월", "1월 ›"]
    assert [text_.index(x) for x in ("12월 17일 (목)", "12월 21일 (월)", "12월 25일 (금)", "12월 31일 (목)")] == sorted(
        text_.index(x) for x in ("12월 17일 (목)", "12월 21일 (월)", "12월 25일 (금)", "12월 31일 (목)"))


# ---- 타임라인(집주인 지시 LEADER-1432, 설계 UX-460 · 결정 LEADER-1433 안 나) ----


def days(p):
    return [n["title"] for n in walk(p["body"]) if n.get("type") == "section"]


def test_timeline_from_today_to_the_end_of_two_months_later(svc, kr_days, page, me):  # noqa: F811
    p = page("stock/schedule", version=CALENDAR_RENDERER)  # 오늘 = 2026-11-25(수)
    assert p["title"] == "일정" and not [n for n in walk(p["body"]) if n.get("type") == "month_calendar"]
    assert not buttons(p)  # 달 이동 단추 없음
    want = sorted({e.day for m in [(2026, 11), (2026, 12), (2027, 1)] for e in svc.schedule.month_events(me, *m).events
                   if date(2026, 11, 25) <= e.day <= date(2027, 1, 31)})
    assert days(p) == [sch.day_label(d) for d in want] and len(want) >= 5
    assert days(p)[0] == "11월 26일 (목)"  # 지난 날(11-25 전)은 빠지고, 오늘 뒤 첫 일정 날이 맨 위
    assert "1월 1일 (금)" in days(p) and not [d for d in want if d.month == 2]
    text_ = shown(p)
    assert "오늘부터 1월 말까지(이번 달 + 두 달)의 일정이에요." in text_ and "날을 누르면" not in text_
    [row] = [n for n in walk(p["body"]) if n.get("type") == "list_item" and n["headline"] == "알파 실적 발표 (장 마감 뒤)"]
    assert row["action"] == {"type": "navigate", "route": "stock/item", "params": {"symbol": "ALFA"}} and row["trailing"]
    assert text_.count("국내 실적 발표일은 아직 못 받아요") == 1  # 세 달 것을 합쳐 한 번


def test_timeline_is_the_same_for_every_renderer(svc, kr_days, page):
    assert page("stock/schedule", version=CALENDAR_RENDERER - 1)["body"] == page("stock/schedule", version=CALENDAR_RENDERER)["body"]


def test_push_link_day_starts_the_timeline_even_in_the_past(svc, kr_days, page):
    p = page("stock/schedule", version=CALENDAR_RENDERER, day="2026-12-17")
    assert days(p)[0] == "12월 17일 (목)" and "12월 15일" not in shown(p)
    assert "오늘부터 2월 말까지(이번 달 + 두 달)의 일정이에요." in shown(p)
    p = page("stock/schedule", version=CALENDAR_RENDERER, day="2026-11-10")  # 지난 날이어도 그날부터(11-26 추수감사절 포함)
    assert days(p)[0] == "11월 26일 (목)" and "오늘부터 1월 말까지" in shown(p)
    assert days(page("stock/schedule", version=CALENDAR_RENDERER, day="엉뚱"))[0] == "11월 26일 (목)"  # 꼴이 틀리면 오늘부터


def test_timeline_empty(svc, kr_days, page, toss, monkeypatch):
    monkeypatch.setattr(svc.schedule, "month_events", lambda user_id, y, m, held=None: sch.Month(y, m))
    p = page("stock/schedule", version=CALENDAR_RENDERER)
    assert "앞으로 석 달 동안 일정이 없어요" in shown(p) and not days(p)


def test_timeline_reads_holdings_once(svc, kr_days, page, monkeypatch):
    calls, real = [], svc.holdings
    monkeypatch.setattr(svc, "holdings", lambda user_id: calls.append(user_id) or real(user_id))
    page("stock/schedule", version=CALENDAR_RENDERER)
    assert len(calls) == 1


def test_menu_opens_the_calendar(svc, kr_days, page):
    [more] = page("stock/schedule", version=CALENDAR_RENDERER)["actions"]
    items = [n for n in walk(more["action"]["body"]) if n.get("type") == "list_item"]
    assert [n["headline"] for n in items] == ["달력으로 보기", "하루 전 알림 끄기"]
    assert [n["name"] for n in walk(items[0]) if n.get("type") == "icon"] == ["calendar_month"]
    assert items[0]["action"] == {"type": "navigate", "route": "stock/schedule", "params": {"view": "calendar"}}
    [more] = page("stock/schedule", version=CALENDAR_RENDERER, view="calendar")["actions"]
    assert [n["headline"] for n in walk(more["action"]["body"]) if n.get("type") == "list_item"] == ["하루 전 알림 끄기"]


def test_nova_schedule_is_the_same_list(svc, kr_days, me):  # noqa: F811
    out = stock_nova.run(svc, me, "schedule", {"month": "2026-12"})
    assert [e["text"] for e in out["events"]] == [e.text for e in svc.schedule.month_events(me, 2026, 12).events]
    assert out["events"][0]["weekday"] == "목" and "kr_note" in out


# ---- 하루 전 알림(P) ----


def test_reminder_at_8pm_the_day_before_once(client, svc, kr_days, clock, me):  # noqa: F811
    watch = StockWatch(svc, client.app.state.db)
    clock[0] = KST_7PM_1216
    assert watch.tick(mono=10.0).tells == []  # 20시 전엔 없음
    clock[0] = KST_8PM_1216
    [t] = watch.tick(mono=20.0).tells
    assert (t.user_id, t.title, t.route, t.params) == (me, "내일 알파 실적 발표 (장 마감 뒤)", "stock/schedule", {"day": "2026-12-17"})
    assert watch.tick(mono=30.0).tells == []  # 하루 한 번
    clock[0] = KST_8PM_1224
    [t] = watch.tick(mono=40.0).tells
    assert (t.title, t.body) == ("내일 일정 2개", "국내·미국 휴장 (성탄절) · 베타 배당 지급")


def test_reminder_can_be_turned_off(client, svc, kr_days, clock, page, tap, me):  # noqa: F811
    p = page("stock/schedule", version=CALENDAR_RENDERER)
    [more] = p["actions"]
    assert "하루 전 알림 끄기" in shown({"body": more["action"]["body"]})
    tap("stock/schedule", "remind", on=False)
    clock[0] = KST_8PM_1216
    assert StockWatch(svc, client.app.state.db).tick(mono=1.0).tells == []
    set_remind(client.app.state.db, me, True)
    assert len(StockWatch(svc, client.app.state.db).tick(mono=1.0).tells) == 1


@pytest.mark.live
def test_live_nasdaq_answers_the_server_client():
    """진짜 Nasdaq을 서버와 같은 httpx 클라이언트로(`pytest -m live`일 때만) — 실적 발표 예정일·배당 줄이 읽히나."""
    s = sch.Schedule(stock=None)
    try:
        got = s.us_earnings("MU")
        divs = s.us_dividends("QQQM")
    finally:
        s.close()
    print("MU", got, "QQQM", divs[:4])
    assert got is not None and divs


def test_month_param_is_checked():
    today = date(2026, 12, 15)
    assert sch.month_of("", today) == (2026, 12) and sch.month_of("2027-1", today) == (2027, 1)
    for bad in ("2026-13", "12-2026", "2028-12"):
        with pytest.raises(ValueError):
            sch.month_of(bad, today)
