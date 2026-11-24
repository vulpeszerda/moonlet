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
