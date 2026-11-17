"""FCM 오류 나누기·재시도·보내기 전 검사(issue #586). 실제 FCM 대신 가짜 HTTP 응답을 쓴다."""

import asyncio
import json

import httpx
import pytest

from moonlet_server import push as push_mod
from moonlet_server.push import MAX_DATA_BYTES, FcmPushSender, PushResult, check_data, classify, fit_data

FCM_ERROR = "type.googleapis.com/google.firebase.fcm.v1.FcmError"
BAD_REQUEST = "type.googleapis.com/google.rpc.BadRequest"


def error(code: int, status: str, fcm_code: str | None = None, fields=(), message="") -> str:
    details = []
    if fcm_code:
        details.append({"@type": FCM_ERROR, "errorCode": fcm_code})
    if fields:
        details.append({"@type": BAD_REQUEST, "fieldViolations": [{"field": f, "description": "x"} for f in fields]})
    return json.dumps({"error": {"code": code, "message": message, "status": status, "details": details}})


@pytest.mark.parametrize(
    "status,text,expected",
    [
        # 토큰은 정상 — 지우면 안 된다
        (400, error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", ["message.data[0].key"]), PushResult.REQUEST_ERROR),
        (400, error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", ["message"], "Message is too big"), PushResult.REQUEST_ERROR),
        (400, error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", ["message.android.ttl"]), PushResult.REQUEST_ERROR),
        (400, error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", ["message.token", "message.data"]), PushResult.REQUEST_ERROR),
        (400, "not json", PushResult.REQUEST_ERROR),
        (404, "Not Found", PushResult.FAILED),  # 일반 404만으로 토큰을 단정하지 않는다
        (401, error(401, "UNAUTHENTICATED"), PushResult.AUTH_ERROR),
        (403, error(403, "PERMISSION_DENIED", "SENDER_ID_MISMATCH"), PushResult.AUTH_ERROR),
        (401, error(401, "UNAUTHENTICATED", "THIRD_PARTY_AUTH_ERROR"), PushResult.AUTH_ERROR),
        # 다시 보낼 것
        (429, error(429, "RESOURCE_EXHAUSTED", "QUOTA_EXCEEDED"), PushResult.RETRYING),
        (503, error(503, "UNAVAILABLE", "UNAVAILABLE"), PushResult.RETRYING),
        (500, "", PushResult.RETRYING),
        # 토큰이 죽었다 — 지운다
        (404, error(404, "NOT_FOUND", "UNREGISTERED"), PushResult.INVALID_TOKEN),
        (400, error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", ["message.token"]), PushResult.INVALID_TOKEN),
        (400, error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT",
                    message="The registration token is not a valid FCM registration token"), PushResult.INVALID_TOKEN),
    ],
)
def test_classify(status, text, expected):
    assert classify(status, text) == expected


def test_check_data():
    assert check_data({"id": "1", "body": "안녕"}) is None
    assert "문자열" in check_data({"id": 1})
    assert "키" in check_data({"from": "x"})
    assert "키" in check_data({"google.x": "x"})
    assert "크기" in check_data({"body": "가" * 2000})  # 6000바이트


def test_fit_data_cuts_long_body_on_utf8_boundary():
    data = {"id": "m1", "title": "t", "body": "가" * 4000}
    fitted = fit_data(data)
    assert check_data(fitted) is None
    assert fitted["body"].endswith("…") and fitted["body"][:-1] == "가" * len(fitted["body"][:-1])
    assert sum(len(k.encode()) + len(v.encode()) for k, v in fitted.items()) <= MAX_DATA_BYTES
    assert fit_data({"id": "m1", "body": "짧음"}) == {"id": "m1", "body": "짧음"}


class Creds:
    valid = True
    token = "access"


@pytest.fixture
def make_sender(tmp_path, monkeypatch):
    monkeypatch.setattr(push_mod.service_account.Credentials, "from_service_account_info", lambda *a, **k: Creds())
    creds = tmp_path / "sa.json"
    creds.write_text(json.dumps({"project_id": "p"}))

    def make(responses):
        calls = []

        def handler(request):
            calls.append(json.loads(request.content))
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        sender = FcmPushSender(creds, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        waits = []

        async def no_sleep(seconds):
            waits.append(seconds)

        sender._sleep = no_sleep
        return sender, calls, waits

    return make


def run(coro):
    return asyncio.run(coro)


def test_policy_by_kind():
    """종류별 우선순위·TTL(issue #592): 보이는 알림만 high, 지우기는 normal, 만들기 알림은 expires까지만."""
    now = 1_000_000.0
    message = push_mod.policy({"id": "m1", "title": "t"}, now)
    assert (message.category, message.high, message.ttl_seconds) == ("message", True, push_mod.MESSAGE_TTL_SECONDS)
    for kind in ("notice_clear", "tf_ask_clear"):
        clear = push_mod.policy({"type": kind, "tag": "x"}, now)
        assert (clear.category, clear.high, clear.ttl_seconds) == ("clear", False, push_mod.CLEAR_TTL_SECONDS)
    soon = push_mod.policy({"type": "tf_ask", "expires": str(int((now + 600) * 1000))}, now)
    assert (soon.category, soon.high, soon.ttl_seconds) == ("notice", True, 600)
    far = push_mod.policy({"type": "notice", "expires": str(int((now + 30 * 86400) * 1000))}, now)
    assert far.ttl_seconds == push_mod.NOTICE_TTL_SECONDS
    assert push_mod.policy({"type": "notice"}, now).ttl_seconds == push_mod.NOTICE_TTL_SECONDS
    assert push_mod.policy({"type": "notice", "expires": str(int((now - 5) * 1000))}, now).ttl_seconds == 0


def test_request_carries_policy(make_sender):
    sender, calls, _ = make_sender([httpx.Response(200, json={"name": "x"}), httpx.Response(200, json={"name": "y"})])
    assert run(sender.send("tok", {"id": "1", "title": "t"})) == PushResult.SENT
    assert run(sender.send("tok", {"type": "notice_clear", "tag": "a"})) == PushResult.SENT
    shown, clear = calls[0]["message"], calls[1]["message"]
    assert shown["android"] == {"priority": "high", "ttl": f"{push_mod.MESSAGE_TTL_SECONDS}s"}
    assert shown["apns"]["headers"]["apns-priority"] == "10"
    assert clear["android"] == {"priority": "normal", "ttl": f"{push_mod.CLEAR_TTL_SECONDS}s"}
    assert clear["apns"]["headers"]["apns-priority"] == "5"
    assert clear["apns"]["headers"]["apns-push-type"] == "background"
    assert "collapse_key" not in shown["android"] and "collapse_key" not in clear["android"]
    assert sender.stats["message_high"] == 1 and sender.stats["clear_normal"] == 1


def test_expired_notice_is_not_sent(make_sender):
    sender, calls, _ = make_sender([])
    assert run(sender.send("tok", {"type": "notice", "expires": "1000"})) == PushResult.SENT
    assert calls == [] and sender.stats["expired"] == 1


def test_bad_request_keeps_token_and_does_not_retry(make_sender):
    sender, calls, _ = make_sender([httpx.Response(400, text=error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", ["message.data"]))])
    assert run(sender.send("tok", {"id": "1"})) == PushResult.REQUEST_ERROR
    assert len(calls) == 1
    assert sender.stats["request_error"] == 1


def test_invalid_payload_is_not_sent(make_sender):
    sender, calls, _ = make_sender([])
    assert run(sender.send("tok", {"from": "x"})) == PushResult.REQUEST_ERROR
    assert calls == []


def test_long_body_is_sent_shortened(make_sender):
    sender, calls, _ = make_sender([httpx.Response(200, json={"name": "x"})])
    assert run(sender.send("tok", {"id": "1", "body": "가" * 4000})) == PushResult.SENT
    assert check_data(calls[0]["message"]["data"]) is None


def test_retry_after_then_success(make_sender):
    """429(Retry-After 7초) → 503 → 네트워크 실패 → 성공. 첫 결과는 바로 RETRYING, 최종은 on_result."""
    sender, calls, waits = make_sender([
        httpx.Response(429, headers={"Retry-After": "7"}, text=error(429, "RESOURCE_EXHAUSTED", "QUOTA_EXCEEDED")),
        httpx.Response(503, text=error(503, "UNAVAILABLE", "UNAVAILABLE")),
        httpx.ConnectError("down"),
        httpx.Response(200, json={"name": "x"}),
    ])
    results = []

    async def go():
        first = await sender.send("tok", {"id": "1"}, on_result=results.append)
        await sender.drain()
        return first

    assert run(go()) == PushResult.RETRYING
    assert results == [PushResult.SENT]
    assert len(calls) == 4
    assert waits[0] >= 7  # Retry-After보다 일찍 보내지 않는다
    assert all(w <= push_mod.RETRY_MAX_DELAY_SECONDS for w in waits[1:])
    assert sender.stats["retry"] == 3 and sender.stats["sent"] == 1


def test_retry_gives_up_after_max_attempts(make_sender):
    sender, calls, _ = make_sender([httpx.Response(503) for _ in range(push_mod.RETRY_MAX_ATTEMPTS)])
    results = []

    async def go():
        await sender.send("tok", {"id": "1"}, on_result=results.append)
        await sender.drain()

    run(go())
    assert results == [PushResult.FAILED]
    assert len(calls) == push_mod.RETRY_MAX_ATTEMPTS


def test_retry_gives_up_when_retry_after_passes_window(make_sender):
    """Retry-After가 재시도 기한을 넘기면 기다리지 않고 그만둔다(만료)."""
    sender, calls, waits = make_sender([httpx.Response(429, headers={"Retry-After": "3600"})])
    results = []

    async def go():
        await sender.send("tok", {"id": "1"}, on_result=results.append)
        await sender.drain()

    run(go())
    assert results == [PushResult.FAILED]
    assert len(calls) == 1 and waits == []


def test_retry_can_end_in_invalid_token(make_sender):
    sender, _, _ = make_sender([httpx.Response(503), httpx.Response(404, text=error(404, "NOT_FOUND", "UNREGISTERED"))])
    results = []

    async def go():
        await sender.send("tok", {"id": "1"}, on_result=results.append)
        await sender.drain()

    run(go())
    assert results == [PushResult.INVALID_TOKEN]


def test_send_does_not_wait_for_retries(make_sender):
    """재시도 기다림은 부르는 쪽(화면 갱신 등)을 막지 않는다."""
    sender, _, _ = make_sender([httpx.Response(503), httpx.Response(200, json={})])
    gate = asyncio.Event

    async def go():
        stop = gate()

        async def slow_sleep(seconds):
            await stop.wait()

        sender._sleep = slow_sleep
        first = await asyncio.wait_for(sender.send("tok", {"id": "1"}), timeout=1)
        assert sender._tasks  # 뒤에서 기다리는 중
        stop.set()
        await sender.drain()
        return first

    assert run(go()) == PushResult.RETRYING
    assert sender.stats["sent"] == 1
