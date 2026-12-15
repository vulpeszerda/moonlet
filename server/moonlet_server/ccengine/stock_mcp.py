"""주식 MCP 서버 `moonlet_stock`(집주인 지시 LEADER-1141, 화면 UX-334) — 노바 주식 대화의 도구: 읽기 열(뉴스·공시 LEADER-1175,
미국 공시·실적·과거 주가 LEADER-1284) + 주문·위임장 초안.

부동산 계산기(`calc_mcp.py`)와 같은 꼴의 얇은 중계다: 엔진 `/v1/hook/stock`(stockdesk.py)이 세션 대상을 보고
Moonlet 서버 로컬 창구(`rc_local.py`의 `/stock/*`)에 묻는다. 조회는 서버가 주식 화면과 같은 함수(stock/service.py)로 한다.
엔진은 이 도구를 노바 주식 대상(`stock`·`stock:<종목 코드>`)에만 허락한다(profile.stock_allowed).
주문을 보내는 도구는 없다 — draft_order·draft_cancel·draft_modify(LEADER-1354)는 '확인을 기다리는 주문' 초안만 만들고,
나가는 것은 집주인이 앱 확인 화면에서 지문을 댈 때뿐이다.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_stock"
OPS = ("find_stock", "market_status", "quote", "orderbook", "holdings", "realized_pnl", "orders", "news", "filings", "earnings", "price_history",
       "draft_order", "draft_cancel", "draft_modify", "draft_mandate", "watchlist_list", "watchlist_add", "watchlist_remove",
       "draft_alert", "list_alerts", "schedule")
# 관심 종목 넣기·빼기(LEADER-1356)·가격 알림 걸기(LEADER-1354 8번) — owner_said가 이 대화의 사람 메시지에 있어야 넘긴다(people MCP와 같은 꼴, stockdesk.py)
WRITE_OPS = ("watchlist_add", "watchlist_remove", "draft_alert")
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)

_SYMBOL = {"type": "string", "description": "종목 코드(국내 6자리 예 005930, 미국 티커 예 AAPL). 모르면 find_stock"}
_OWNER_SAID = {"type": "string", "description": "이 대화에서 집주인이 넣거나 빼라고 한 말, 원문 그대로 — 엔진이 그 말이 이 대화의 사람 메시지에 "
                                               "있는지 맞대 보고 없으면 거절한다"}
_TOOLS = [
    {"name": "find_stock", "description": "종목 이름·코드 일부로 찾는다(받아 둔 목록에서). 한글 이름·미국 종목 영문 회사 이름(예 Apple)·"
                                         "티커(예 AAPL) 모두 된다. 결과: symbol·name·market.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "market_status", "description": "국내·미국 장이 지금 열렸는지, 오늘 장 운영 구간(휴장이면 휴장), 다음 장. 장 상황을 말하기 전에 본다.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "quote", "description": "종목 하나의 시세: 이름·현재가·어제 종가 대비 등락·상하한가(국내)·통화, 최근 체결(최대 10건), 내 보유(있으면).",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL}, "required": ["symbol"]}},
    {"name": "orderbook", "description": "종목 하나의 호가: 매도(asks, 낮은 가격순)·매수(bids, 높은 가격순) 가격과 잔량 각 5단계.",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL}, "required": ["symbol"]}},
    {"name": "holdings", "description": "내 보유 종목(수량·평균가·평가금·손익)과 살 수 있는 돈(원화·달러). 계좌 번호는 없다. "
                                       "원화 환산(앱 주식 홈 요약 카드와 같은 값): exchange_rate(오늘 1달러 원화) · 종목마다 market_value_krw · "
                                       "total_krw(원화 + 달러×환율 = 홈 총자산) · fx_gain_krw(남은 달러 주식의 환차손익 = 달러 매입원가 × (오늘 환율 − "
                                       "매입 환율 평균 fx_buy_rate_avg), 못 세면 null과 fx_gain_why).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "realized_pnl", "description": "한 해(결제일 기준)의 실현손익과 해외주식 양도세 추정. 추정이며 신고 기준은 다음 해 5월 국세청 신고 — "
                                           "토스 양도세 계산과 다를 수 있다. 결과: domestic(국내 — 양도세 대상 아님)·overseas(해외 — 종목별 매도 수량·매도 금액·"
                                           "취득 금액·실현손익 원화, 합계, deduction_left_krw 남은 기본공제, estimated_tax_krw 추정 세금 22%)·"
                                           "unknown_cost(거래내역에 산 기록이 없어 합계에서 뺀 종목)·basis(취득가 선입선출 등 계산 근거).",
     "inputSchema": {"type": "object", "properties": {"year": {"type": "integer", "description": "연도(기본 올해)"}}}},
    {"name": "orders", "description": "내 토스 주문 내역. status OPEN = 진행 중(미체결), CLOSED = 끝난 주문(체결·취소, 주문 1건 1행 · 평균 체결가). "
                                      "+ 확인을 기다리는 초안(waiting).",
     "inputSchema": {"type": "object", "properties": {"status": {"type": "string", "enum": ["OPEN", "CLOSED"]},
                                                      "symbol": {"type": "string", "description": "이 종목만(선택)"}}, "required": ["status"]}},
    {"name": "news", "description": "종목 하나의 최근 7일 구글 뉴스, 새 것부터. 한글 이름으로 찾고, 미국 종목은 영문 이름·티커로도 찾아 "
                                    "겹친 기사를 빼고 합친다. 결과: articles[title·press(매체)·url·published(UTC)]. "
                                    "비면 why가 까닭이다: none = 정말 0건, failed = 검색이 막힘(0건 아님 — 다시 부르거나 웹에서 찾는다).",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL,
                                                      "count": {"type": "integer", "minimum": 1, "maximum": 10, "description": "기사 수(기본 5)"}},
                     "required": ["symbol"]}},
    {"name": "filings", "description": "공시 목록, 새 것부터. 국내 종목 = DART 최근 90일, 미국 종목 = SEC EDGAR 최근 1년의 10-K(연간)·10-Q(분기)·"
                                       "8-K(수시)·20-F·6-K·40-F. 결과: filings[title(국내)·form(미국)·day·url]. 본문은 url을 WebFetch로 읽는다. "
                                       "국내가 비면 why·note가 까닭이다: no_key = DART 키가 아직 없음(UP-351, 0건 아님), bad_key = 키 오류, "
                                       "failed = 호출 실패(0건 아님), unknown = DART에 없는 종목(ETF 등), none = 정말 0건.",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL,
                                                      "count": {"type": "integer", "minimum": 1, "maximum": 20, "description": "공시 수(기본 5)"}},
                     "required": ["symbol"]}},
    {"name": "earnings", "description": "분기 실적(매출·영업이익·순이익) 최근 8분기, 새 것부터. 미국 = SEC XBRL 달력 분기(달러), 국내 = DART 정기보고서(원, "
                                        "4분기 = 사업보고서 1년 − 1~3분기). 결과: currency·quarters[label·revenue·operating·net] (국내는 1년 전 같은 분기 "
                                        "*_year_ago 칸도). 국내가 비면 why·note가 까닭이다(filings와 같다). "
                                        "가이던스·PER·애널리스트 의견은 여기 없다 — 웹에서 찾는다.",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL}, "required": ["symbol"]}},
    {"name": "price_history", "description": "과거 주가(토스 일봉). days = 오늘부터 거슬러 볼 달력 일수(7~1825, 기본 365). 결과: 요약(처음·끝 종가·"
                                             "기간 등락률·최고·최저와 그 날짜)과 rows — 120 거래일까지는 일봉, 더 길면 주봉, 2년 넘게면 월봉(각 구간 마지막 종가).",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL,
                                                      "days": {"type": "integer", "minimum": 7, "maximum": 1825}},
                     "required": ["symbol"]}},
    {"name": "draft_order", "description": "매수·매도 주문 초안을 만든다(보내지 않는다). 집주인 앱의 '확인을 기다리는 주문'에 2분 동안 뜨고, "
                                           "집주인이 확인 화면에서 지문을 대야 나간다. 검산(살 수 있는 돈·팔 수 있는 수량·호가 단위·상하한가)에 걸리면 ok false와 error. "
                                           "결과: id(초안 번호 — 확인 화면 링크에 쓴다)·요약·만료 시각.",
     "inputSchema": {"type": "object", "properties": {
         "symbol": _SYMBOL,
         "side": {"type": "string", "enum": ["buy", "sell"]},
         "quantity": {"type": "integer", "minimum": 1, "description": "주 수(1주 단위)"},
         "order_type": {"type": "string", "enum": ["LIMIT", "MARKET"], "description": "LIMIT 지정가(price 필수) · MARKET 시장가"},
         "price": {"type": "string", "description": "지정가(주당, 원 또는 달러). 시장가면 비운다"},
     }, "required": ["symbol", "side", "quantity", "order_type"]}},
    {"name": "draft_cancel", "description": "미체결(진행 중) 주문 취소 초안을 만든다(보내지 않는다). order_id는 orders(status OPEN)의 orderId. "
                                            "집주인 앱 '확인을 기다리는 주문'에 2분 동안 뜨고, 확인 화면에서 지문을 대야 나간다. 결과: id(초안 번호)·요약·만료 시각.",
     "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "토스 주문 번호(orders의 orderId)"}},
                     "required": ["order_id"]}},
    {"name": "draft_modify", "description": "미체결 지정가 주문의 가격 정정 초안을 만든다(보내지 않는다). 가격만 바꾼다 — 수량 정정·시장가로 바꾸기는 없다. "
                                            "안 채워진 수량 그대로 새 가격이 된다. 확인 화면 → 지문으로만 나간다(2분). 결과: id·요약·만료 시각.",
     "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "토스 주문 번호(orders의 orderId)"},
                                                      "price": {"type": "string", "description": "새 지정가(주당, 원 또는 달러)"}},
                     "required": ["order_id", "price"]}},
    {"name": "draft_mandate", "description": "전략 위임장 초안을 만든다(서명 대기 — 아직 아무 주문도 나가지 않는다). 집주인이 위임장 화면에서 지문으로 서명해야 "
                                             "진행 중이 되고, 그 뒤 서버가 장중(그 종목 시장의 정규장) 30분마다 너를 깨워 이 한도 안에서만 주문한다. 서명된 위임장은 "
                                             "고치거나 넓힐 수 없다 — 바꾸려면 새 초안. 국내·미국 종목 모두 — 가격·하루 금액은 그 종목 통화(국내 원, 미국 달러). "
                                             "24시간 안에 서명하지 않으면 버려진다. 결과: id(위임장 번호 — stock/mandate 링크에 쓴다)·서명할 글.",
     "inputSchema": {"type": "object", "properties": {
         "symbol": _SYMBOL,
         "sides": {"type": "string", "enum": ["sell", "both"], "description": "sell 매도만 · both 매수·매도"},
         "max_quantity": {"type": "integer", "minimum": 1, "description": "합계 최대 주 수"},
         "price_min": {"type": "string", "description": "주당 하한(국내 원 정수, 미국 달러 소수 둘째 자리까지). 매도·매수매도 모두 필수"},
         "price_max": {"type": "string", "description": "주당 상한(같은 단위). both면 필수, sell이면 선택"},
         "day_count": {"type": "integer", "minimum": 1, "description": "하루 최대 주문 건수"},
         "day_amount": {"type": "string", "description": "하루 최대 주문 금액(국내 원 정수, 미국 달러)"},
         "until": {"type": "string", "description": "만료일 YYYY-MM-DD(국내는 그날 15:30 KST까지, 미국은 그날 밤 미국 장이 끝나는 다음 날 07:00 KST까지, 1년 안)"},
         "owner_said": {"type": "string", "description": "집주인이 맡긴 말 원문 그대로"},
     }, "required": ["symbol", "sides", "max_quantity", "price_min", "day_count", "day_amount", "until", "owner_said"]}},
    {"name": "watchlist_list", "description": "관심 종목 목록(최대 10개)과 보유 종목. 찬반 토론은 매일 보유 + 관심 종목으로 돈다(국장·미장 장 시작 전).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "watchlist_add", "description": "관심 종목 하나 넣기. 10개가 차 있으면 넣지 않고 그 까닭을 돌려준다(자동으로 빼지 않는다). "
                                             "보유 종목은 늘 토론하므로 넣지 않는다.",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL, "owner_said": _OWNER_SAID}, "required": ["symbol", "owner_said"]}},
    {"name": "watchlist_remove", "description": "관심 종목 하나 빼기.",
     "inputSchema": {"type": "object", "properties": {"symbol": _SYMBOL, "owner_said": _OWNER_SAID}, "required": ["symbol", "owner_said"]}},
    {"name": "draft_alert", "description": "가격 알림을 건다(바로 저장, 지문 없음 — 돈이 오가지 않는다). 알림만이다: 손절가 알림도 자동으로 팔지 않는다. "
                                           "kind above = 목표가 이상(value 가격), below = 손절가 이하(value 가격), day_move = 하루 등락률 ±value%. "
                                           "가격은 그 종목 통화(국내 원 정수, 미국 달러). 그 시장 정규장 동안 5분마다 보고, 맞으면 집주인 기기에 푸시한다. "
                                           "above·below는 한 번 울리면 꺼지고 day_move는 하루 한 번. 결과: alert(id·name·kind·value)·open(stock/alerts).",
     "inputSchema": {"type": "object", "properties": {
         "symbol": _SYMBOL,
         "kind": {"type": "string", "enum": ["above", "below", "day_move"]},
         "value": {"type": "string", "description": "가격(주당) 또는 등락률 %(0 초과 30 이하, 예 \"5\")"},
         "owner_said": _OWNER_SAID,
     }, "required": ["symbol", "kind", "value", "owner_said"]}},
    {"name": "list_alerts", "description": "집주인이 걸어 둔 가격 알림 목록(id·종목·kind·value·enabled 켜짐 여부).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "schedule", "description": "한 달 일정: 국내·미국 휴장일 + 보유 미국 종목의 실적 발표 예정일·배당락·배당 지급일(앱 '일정' 화면과 같은 값). "
                                        "미국 날짜는 뉴욕 날짜. 국내 실적 발표 예정일은 받을 곳이 없어 없다(kr_note). failed가 있으면 그 종목 일정은 못 받은 것이다(0건 아님).",
     "inputSchema": {"type": "object", "properties": {"month": {"type": "string", "description": "YYYY-MM(기본 이번 달, 앞뒤 1년 안)"}}}},
]


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/stock", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"주식 도구 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 주식 정보를 볼 수 없다. 집주인에게 그대로 알려라.", True
    return json.dumps(resp, ensure_ascii=False), not resp.get("ok", False)


def handle(req: dict, env: dict | None = None) -> dict | None:
    if "id" not in req:
        return None
    env = dict(os.environ) if env is None else env
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") not in OPS:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
        result = _text(*call(params["name"], params.get("arguments") or {}, env))
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        resp = handle(req) if isinstance(req, dict) else None
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
