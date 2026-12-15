"""주식 오류. 글은 여기 적힌 것만 쓴다 — 토스가 보낸 글·종목·금액·계좌·키를 담지 않는다."""

from __future__ import annotations

import re

MSG_NO_KEK = "서버에 증권 키를 잠글 열쇠가 없어 쓸 수 없어요. 집주인에게 알려 주세요"
MSG_NOT_REGISTERED = "증권 키를 등록해 주세요"
MSG_REREGISTER = "저장된 증권 키를 풀 수 없어요. 증권 키를 다시 등록해 주세요"
MSG_BAD_KEY = "증권 키를 확인해 주세요"
MSG_IP = "토스증권이 이 서버의 IP를 막았어요. 토스증권 WTS 설정 > Open API > 허용 IP 관리에 등록해 주세요"
MSG_RATE = "요청이 많아요. 잠시 뒤 다시 해 주세요"
MSG_MAINTENANCE = "토스증권이 점검 중이에요"
MSG_UNAVAILABLE = "토스증권에 연결하지 못했어요. 잠시 뒤 다시 해 주세요"
MSG_REFUSED = "토스증권이 요청을 거절했어요"
MSG_NO_ACCOUNT = "쓸 수 있는 토스증권 종합매매 계좌가 없어요"
MSG_ACCOUNT_GONE = "고른 계좌를 찾지 못했어요. 다시 골라 주세요"
MSG_CHANGED = "증권 키가 바뀌었어요. 다시 해 주세요"
MSG_USER = "쓸 수 없는 계정이에요"
MSG_INPUT = "입력을 확인해 주세요"

# 주문(AR-56 6·8절)
MSG_NO_ORDER = "없는 주문이에요"
MSG_ORDER_CHANGED = "주문 내용이 바뀌었어요. 다시 확인해 주세요"
MSG_BUSY = "지금은 처리하지 못했어요. 주문은 보내지 않았어요. 다시 해 주세요"
MSG_QUANTITY = "1주 단위로만 주문할 수 있어요"
MSG_PRICE = "가격을 확인해 주세요"
MSG_NO_STOCK = "종목을 찾지 못했어요"
MSG_CURRENCY = "이 종목의 통화를 알 수 없어 주문할 수 없어요"
MSG_LIMIT = "가격이 오늘의 상한가·하한가를 벗어났어요"
MSG_POWER = "주문 가능 금액이 부족해요"
MSG_SELLABLE = "팔 수 있는 수량이 부족해요"
MSG_HIGH_VALUE = "1억원 이상 주문이에요. 금액을 확인했다고 표시해 주세요"
MSG_NO_AMOUNT = "주문 금액을 계산하지 못해 보낼 수 없어요. 잠시 뒤 다시 해 주세요"
MSG_PENDING = "같은 종목의 앞선 주문 결과를 먼저 확인해 주세요"
MSG_NOT_OPEN = "취소할 수 없는 주문이에요"
MSG_CANCEL_PENDING = "이 주문의 앞선 취소가 아직 끝나지 않았어요"
# 가격 정정(LEADER-1354 6번 — 가격만)
MSG_MODIFY_NOT_OPEN = "정정할 수 없는 주문이에요(이미 끝났어요)"
MSG_MODIFY_LIMIT_ONLY ="지정가 주문만 가격을 정정할 수 있어요"
MSG_MODIFY_SAME = "지금 주문 가격과 같아요. 다른 가격을 적어 주세요"
MSG_MODIFY_HIGH = "1억원 이상이 되는 정정은 노바가 만들 수 없어요. 토스 앱에서 정정해 주세요"
MSG_SENDING = "보내는 중인 주문이 있어요. 잠시 뒤 다시 해 주세요"
MSG_UNKNOWN_LEFT = "결과를 확인하지 못한 주문이 남아 있어요. 키를 바꾸면 대조할 수 없게 돼요"
MSG_NOT_UNKNOWN = "확인이 필요한 주문이 아니에요"
MSG_NOT_CANDIDATE = "고른 주문을 찾지 못했어요. 다시 골라 주세요"
MSG_UNKNOWN = "토스증권이 받았는지 확인하지 못했어요. 다시 보내지 않았어요. 주문 목록을 확인해 주세요"
MSG_NOT_SENT = "토스증권에 보내지 못했어요. 주문은 나가지 않았어요"
MSG_ORDER_REFUSED = "토스증권이 주문을 거절했어요"
MSG_APPROVAL = "본인 확인을 하지 못해 보내지 않았어요"

# 거절 이유 묶음(AR-57 13절) — 어느 검사에서 걸렸는지 자세한 것은 로그에 단계 이름으로만 남는다
APPROVAL_MESSAGES = {
    "not_configured": "아직 주문을 보낼 수 없어요. 본인 확인 기능이 준비되지 않았어요",
    "remote_control": "원격 조종이 켜진 기기에서는 주문할 수 없어요.",
    "platform": "주문은 등록한 Android 휴대폰에서 할 수 있어요.",
    "update": "주문하려면 앱을 업데이트해 주세요.",
    "no_phone": "주문하려면 휴대폰을 먼저 등록해 주세요",
    "not_enrolled": "이 휴대폰은 주문용으로 등록돼 있지 않아요",
    "signature": "지문 서명이 맞지 않아 보내지 않았어요. 다시 해 주세요",
    "expired": "시간이 지났어요. 다시 해 주세요",
    "google": "구글 계정을 확인하지 못했어요. Moonlet에 로그인한 계정을 골라 주세요.",
    "google_account": "Moonlet에 로그인한 구글 계정과 달라요. 같은 계정을 골라 주세요.",
    "device": "이 휴대폰을 확인하지 못해 등록할 수 없어요. 개조한 휴대폰에서는 주문할 수 없어요.",
    "dev": "개발용 로그인이 켜진 서버에서는 등록할 수 없어요",
    # 앱이 알려 준 이유(stock_key의 error)
    "none_enrolled": "이 휴대폰에 지문이 없어요. 휴대폰 설정 › 보안에서 지문을 더한 뒤 다시 눌러 주세요.",
    "no_hardware": "이 휴대폰에는 주문에 쓸 수 있는 지문 센서가 없어요.",
    "os_old": "이 휴대폰의 Android 버전에서는 주문할 수 없어요(Android 11부터). 보기는 다 돼요.",
    "locked": "여러 번 틀려 잠겼어요. 휴대폰을 잠금 번호로 한 번 연 뒤 다시 해 주세요. 주문은 나가지 않았어요.",
    "changed": "휴대폰에 지문이 더해져 등록이 풀렸어요. 다시 등록해 주세요.",
    "missing": "이 휴대폰의 등록이 해제됐어요. 다시 등록해 주세요.",
    "unavailable": "지금은 확인하지 못했어요. 잠시 뒤 다시 해 주세요.",
    # 위임장 검사기(stock/mandates.py, LEADER-1141) — 노바가 낸 주문이 서명한 위임장 밖이다
    "mandate": "위임장을 확인하지 못해 보내지 않았어요",
    "mandate_key": "위임장에 서명한 휴대폰 등록이 풀려 보내지 않았어요. 새 위임장에 다시 서명해 주세요",
    "mandate_signature": "위임장 서명이 글과 맞지 않아 보내지 않았어요",
    "mandate_ended": "끝난 위임장이라 보내지 않았어요",
    "mandate_order": "이 위임장으로 낸 주문이 아니라 취소하지 않았어요",
    "mandate_side": "위임장에 없는 방향이라 보내지 않았어요",
    "mandate_symbol": "위임장에 없는 종목이라 보내지 않았어요",
    "mandate_price": "위임장의 가격 범위 밖이라 보내지 않았어요",
    "mandate_quantity": "위임장의 합계 수량을 넘어 보내지 않았어요",
    "mandate_day_count": "오늘 낼 수 있는 건수를 다 써서 보내지 않았어요",
    "mandate_day_amount": "오늘 낼 수 있는 금액을 넘어 보내지 않았어요",
}

# 위임장 초안(노바 대화 도구 draft_mandate)
MSG_NO_MANDATE = "없는 위임장이에요"
MSG_MANDATE_NOT_DRAFT = "서명을 기다리는 위임장이 아니에요"
MSG_MANDATE_SIDES = "방향은 sell(매도만) 또는 both(매수·매도)예요"
MSG_MANDATE_DAY = "하루 최대 건수·금액을 확인해 주세요(1 이상, 금액은 그 종목 통화 — 국내 원 정수, 미국 달러)"
MSG_MANDATE_PRICE = "가격 범위를 확인해 주세요 — 매도엔 하한, 매수·매도엔 하한과 상한이 있어야 해요(국내 원 정수, 미국 달러 소수 둘째 자리까지, 하한 ≤ 상한)"
MSG_MANDATE_SAID = "집주인이 한 말 원문(owner_said)을 넣어 주세요"
MSG_MANDATE_UNTIL = "만료일을 확인해 주세요(YYYY-MM-DD, 오늘부터 1년 안)"
MSG_MANDATE_CURRENCY = "위임장은 국내(원)·미국(달러) 종목만 돼요"

# 토스가 주문을 거절한 이유(스펙 v1.2.28의 코드). 없는 코드는 MSG_ORDER_REFUSED
ORDER_MESSAGES = {
    "insufficient-buying-power": MSG_POWER,
    "order-hours-closed": "지금은 주문을 받지 않는 시간이에요",
    "stock-restricted": "지금 주문이 제한된 종목이에요",
    "price-out-of-range": "가격이 허용 범위를 벗어났어요",
    "order-type-not-allowed": "지금은 쓸 수 없는 주문 방식이에요",
    "prerequisite-required": "토스증권에서 약관 동의나 교육 같은 사전 절차를 먼저 마쳐 주세요",
    "market-not-supported-for-stock": "이 시장에서 거래할 수 없는 종목이에요",
    "investor-exchange-not-integrated": "토스증권에서 거래소 설정을 통합(SOR)으로 바꿔 주세요",
    "account-restricted": "계좌 상태 때문에 주문할 수 없어요",
    "max-order-amount-exceeded": "한 번에 주문할 수 있는 금액을 넘었어요",
    "opposite-pending-order-exists": "같은 종목에 반대 방향의 주문이 기다리고 있어요",
    "confirm-high-value-required": MSG_HIGH_VALUE,
    "already-filled": "이미 체결된 주문이에요",
    "already-canceled": "이미 취소된 주문이에요",
    "already-modified": "이미 정정된 주문이에요",
    "already-rejected": "이미 거부된 주문이에요",
    "cancel-restricted": MSG_NOT_OPEN,
}

ORDER_WARNINGS = {
    "limits_unknown": "오늘의 상한가·하한가를 확인하지 못했어요",
    "power_short": "주문 가능 금액보다 커서 거절될 수 있어요",
    "market_closed": "지금은 장이 열리지 않은 시간이에요",
    "calendar_unknown": "장이 열려 있는지 확인하지 못했어요",
}


def order_message(status: str, code: str | None, http_status: int | None) -> str:
    """끝난 주문에 보일 한 줄. 보일 것이 없으면 빈 글자."""
    if status == "unknown":
        return MSG_UNKNOWN
    if status == "not_sent":
        return MSG_NOT_SENT
    if status != "rejected":
        return ""
    return ORDER_MESSAGES.get(code or "") or (toss_error(http_status, code or "").message if http_status in (401, 429) or code == "access_denied" else MSG_ORDER_REFUSED)


# 토스 오류 코드는 소문자와 -·_만이다. 숫자·대문자가 섞인 글(키·토큰 꼴)은 코드로 받지 않는다.
_CODE = re.compile(r"[a-z][a-z_-]{1,59}")


class StockError(Exception):
    """사람에게 그대로 보여도 되는 한 줄(message)과 코드. status는 토스가 준 HTTP 상태(없으면 None)."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def toss_code(body: object) -> str:
    """오류 본문에서 코드만. 꼴 셋: {"error": "글자"}(토큰 발급) · {"error": {code}} · 봉투 없는 {code}. 모르면 unknown."""
    if not isinstance(body, dict):
        return "unknown"
    err = body.get("error", body)
    code = err.get("code") if isinstance(err, dict) else err
    return code if isinstance(code, str) and _CODE.fullmatch(code) else "unknown"


def toss_error(status: int, code: str) -> StockError:
    if status == 401 or code in ("invalid_client", "invalid_request", "unauthorized_client"):
        message = MSG_BAD_KEY
    elif code == "access_denied":
        message = MSG_IP
    elif status == 429:
        message = MSG_RATE
    elif code == "maintenance":
        message = MSG_MAINTENANCE
    else:
        message = MSG_UNAVAILABLE if status >= 500 else MSG_REFUSED
    return StockError(code, message, status)
