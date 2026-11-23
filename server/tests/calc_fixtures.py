"""부동산 계산기 시험용 가짜 API — 실제 응답(DV-1666이 문서 예시로 받은 것, realcalc_resp/<slug>.json)을 돌려준다.

진짜 realcalc.calculate를 그대로 돌리되 전송만 가짜(httpx.MockTransport)로 바꾼다 — 입력 다듬기·응답 다듬기·키 숨기기까지
운영과 같은 길로 시험한다. 응답 파일이 없는 계산기는 공통 표 한 줄을 돌려준다.
"""

import contextlib
import json
from pathlib import Path
from unittest import mock

import httpx

from moonlet_server import realcalc

KEY = "rc-test-key-0123456789abcdef"  # 가짜 키 — 화면 JSON에 나오면 안 된다
RESP = Path(__file__).parent / "realcalc_resp"


def body_for(slug: str) -> dict:
    p = RESP / f"{slug}.json"
    if p.exists():
        return json.loads(p.read_text())
    return {"success": True, "data": [{"적요": "결과", "값": "1", "비고": "시험"}], "basis": ""}


@contextlib.contextmanager
def fake_realcalc(fail: str | None = None):
    """with fake_realcalc() as sent: … — sent는 [(slug, API로 간 본문)]. fail이면 그 글로 안내만(HTTP 200 msg)."""
    sent: list[tuple[str, dict]] = []
    real = realcalc.calculate

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {KEY}"
        slug = request.url.path.rsplit("/", 1)[-1]
        sent.append((slug, json.loads(request.content)))
        if fail:
            return httpx.Response(200, json={"success": False, "msg": fail})
        return httpx.Response(200, json=body_for(slug))

    async def calculate(slug, params, **_):
        return await real(slug, params, api_key=KEY, transport=httpx.MockTransport(handler))

    with mock.patch.object(realcalc, "calculate", calculate):
        yield sent
