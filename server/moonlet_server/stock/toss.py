"""토스증권 공식 Open API에 보내는 자리 — 토큰 발급, GET 조회, 주문·취소·가격 정정 발송(_order_post 한 곳)뿐이다.

`toss-invest`의 toss.py에서 조회만 옮겼다. 바꾼 것: 토큰을 밖(tokens.py)에서 받는다, 실행 환경의 프록시·netrc를 읽지 않는다,
리다이렉트를 따라가지 않는다, 자동으로 다시 보내지 않는다, 오류는 코드만 담은 StockError로 바꾼다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from .errors import MSG_UNAVAILABLE, StockError, toss_code, toss_error

log = logging.getLogger(__name__)

BASE_URL = "https://openapi.tossinvest.com"
TIMEOUT_SECONDS = 15.0
_TOKEN_PATH = "/oauth2/token"
_TOKEN_TTL_SECONDS = 3600.0  # 응답에 유효 시간이 없을 때만
_HEADER_VALUE = re.compile(r"[\x21-\x7e]+")
_TOSS_ID = re.compile(r"[\x21-\x7e]{1,200}")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{5,18}(Z|[+-][0-9]{2}:[0-9]{2})")
_NUMBER = re.compile(r"[0-9]{1,15}(\.[0-9]{1,6})?")
_REFUSED = {400, 401, 403, 404, 422, 429}
# 409는 코드로 나눈다(LEADER-1081 문서 대조): 이 둘만 확인 필요, 나머지 코드는 거절. 코드를 읽지 못한 409도 확인 필요로 둔다.
_UNSURE_409 = {"request-in-progress", "already-processing", "unknown"}


@dataclass(frozen=True)
class Sent:
    """보낸 결과. outcome: accepted(토스 주문 번호 있음) · rejected(거절) · not_sent(안 나감) · unknown(나갔는지 모름)"""

    outcome: str
    code: str | None = None
    status: int | None = None
    order_id: str | None = None
    detail: dict[str, Any] | None = None


class TossApi:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS, trust_env=False,
                                    follow_redirects=False, transport=transport)

    def close(self) -> None:
        self._client.close()

    def issue_token(self, client_id: str, client_secret: str) -> tuple[str, float]:
        """(토큰, 유효 초). 새로 받으면 그 키의 앞 토큰이 바로 끊긴다."""
        body = self._send("POST", _TOKEN_PATH, data={
            "grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret})
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not _HEADER_VALUE.fullmatch(token):
            raise StockError("bad_response", MSG_UNAVAILABLE)
        ttl = body.get("expires_in")
        ok = isinstance(ttl, (int, float)) and not isinstance(ttl, bool) and ttl > 0
        return token, float(ttl) if ok else _TOKEN_TTL_SECONDS

    def get(self, path: str, token: str, params: dict[str, Any] | None = None, account_seq: int | None = None) -> Any:
        """조회 하나. 응답의 result를 돌린다(봉투가 없으면 본문 그대로)."""
        headers = {"Authorization": f"Bearer {token}"}
        if account_seq is not None:
            headers["X-Tossinvest-Account"] = str(account_seq)
        body = self._send("GET", path, params={k: v for k, v in (params or {}).items() if v is not None}, headers=headers)
        return body["result"] if isinstance(body, dict) and "result" in body else body

    # ---- 주문 — 한 번 부르면 한 번만 보낸다. 예외를 던지지 않고 나간 결과를 넷으로 나눠 돌린다 ----

    def order(self, token: str, account_seq: int, body: str, client_order_id: str) -> Sent:
        return self._order_post("/api/v1/orders", token, account_seq, body, client_order_id)

    def cancel(self, token: str, account_seq: int, body: str, order_id: str) -> Sent:
        return self._order_post(f"/api/v1/orders/{order_id}/cancel", token, account_seq, body, None)

    def modify(self, token: str, account_seq: int, body: str, order_id: str) -> Sent:
        """가격 정정(LEADER-1354 6번 — 집주인이 승인해 AR-56의 매수·매도·취소에 더함). 접수되면 새 주문 번호가 온다."""
        return self._order_post(f"/api/v1/orders/{order_id}/modify", token, account_seq, body, None)

    def _order_post(self, path: str, token: str, account_seq: int, body: str, client_order_id: str | None) -> Sent:
        try:
            r = self._client.request("POST", path, content=body.encode(), headers={
                "Authorization": f"Bearer {token}", "X-Tossinvest-Account": str(account_seq), "Content-Type": "application/json"})
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:  # 연결이 맺어지지 않아 아무것도 나가지 않았다
            log.warning("stock order: 연결 안 됨 %s", type(e).__name__)
            return Sent("not_sent", "network")
        except Exception as e:  # 나갔는지 모른다
            log.warning("stock order: 응답 모름 %s", type(e).__name__)
            return Sent("unknown", "no_answer")
        try:
            answer = r.json()
        except ValueError:
            answer = None
        if r.is_success:
            result = answer["result"] if isinstance(answer, dict) and "result" in answer else answer
            result = as_dict(result)
            order_id, echo = result.get("orderId"), result.get("clientOrderId")
            if isinstance(order_id, str) and _TOSS_ID.fullmatch(order_id) and (echo is None or echo == client_order_id):
                return Sent("accepted", None, r.status_code, order_id)
            log.warning("stock order: HTTP %s 응답을 읽지 못함", r.status_code)
            return Sent("unknown", "bad_response", r.status_code)
        code = toss_code(answer)
        log.warning("stock order: HTTP %s code=%s", r.status_code, code)
        refused = r.status_code in _REFUSED or (r.status_code == 409 and code not in _UNSURE_409)
        return Sent("rejected" if refused else "unknown", code, r.status_code, None, _detail(answer))

    def _send(self, method: str, path: str, **kw: Any) -> Any:
        # httpx의 예외 글에는 주소(종목)·헤더 값이 들어갈 수 있어 코드만 남기고 끊는다(from None)
        try:
            r = self._client.request(method, path, **kw)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            path = _label(path)
            log.warning("stock %s: 연결 실패 %s", path, type(e).__name__)
            raise StockError("network", MSG_UNAVAILABLE) from None
        path = _label(path)
        try:
            body = r.json()
        except ValueError:
            body = None
        if not r.is_success:
            code = toss_code(body)
            log.warning("stock %s: HTTP %s code=%s", path, r.status_code, code)
            raise toss_error(r.status_code, code)
        if body is None:
            log.warning("stock %s: HTTP %s JSON 아님", path, r.status_code)
            raise StockError("bad_response", MSG_UNAVAILABLE, r.status_code)
        return body


def _label(path: str) -> str:
    """로그에 남길 경로 — 주문 번호는 뺀다."""
    return "/api/v1/orders/{id}" if path.startswith("/api/v1/orders/") else path


def _detail(answer: Any) -> dict[str, Any] | None:
    """거절에 딸린 값 중 사람에게 보일 것만. 꼴이 맞는 것만 받는다."""
    err = as_dict(answer).get("error", answer)
    data = as_dict(as_dict(err).get("data"))
    out: dict[str, Any] = {}
    at, tick, near = data.get("retryAfterAt"), data.get("tickSize"), data.get("nearestPrices")
    if isinstance(at, str) and _TIME.fullmatch(at):
        out["retryAfterAt"] = at
    if isinstance(tick, str) and _NUMBER.fullmatch(tick):
        out["tickSize"] = tick
    if isinstance(near, list) and (prices := [p for p in near if isinstance(p, str) and _NUMBER.fullmatch(p)][:5]):
        out["nearestPrices"] = prices
    return out or None


def as_dict(v: Any) -> dict[str, Any]:
    return dict(v) if isinstance(v, dict) else {}


def as_list(v: Any) -> list[dict[str, Any]]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
