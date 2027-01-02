"""모든 서버 정의 화면(SDUI)을 실제와 비슷한 시험 데이터로 그린다.

MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/json/<이름>.json에 응답을 그대로 쓴다.
앱 쪽 ScreenSnapshotTest가 이 JSON으로 폰 화면 그림을 만든다(scripts/ui-snapshot.sh).
"""

import contextlib
import json
import os
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from moonlet_server.ui.nodes import (
    avatar, button, card, checkbox, chips, column, count, empty_state, list_group, list_item, navigate, row, screen, section, sheet,
    status, text,
)
import httpx
from sqlalchemy import select

from moonlet_server import agent_usage, cc_view, claude_quota, claude_token, secret_store, tools
from moonlet_server import tf as tf_mod
from moonlet_server.claude_login import ClaudeLoginManager, ClaudeStatus
from moonlet_server.models import StudioSet, User
from moonlet_server.release_queue import Change, Queue, ReleaseQueue
from moonlet_server.releases import ReleaseStore
from moonlet_server.ui.compat import downgrade
from moonlet_server.ui.registry import SCREENS
from moonlet_server.ui.screens import cc as cc_screen

import cc_fixtures as cc_fx
from cc_fixtures import TF_CHATS, TF_MODULE_TARGET, FakeEngine, previews_fixture
from cooking_fixtures import fill_cooking
from news_fixtures import fill_history, fill_news
from novel_fixtures import fill_novels
from stock_fixtures import BIG, CONFIRM_SCENES, EMPTY, HOLDINGS, LONG, MILLIONS, PHONE_HEADERS, PNL_TRADES, PREV, SIX, fill_stock
from studio_fixtures import make_character_set, make_set, make_shorts_set, make_video_set
from test_api import OWNER, login
from test_stock_orders import result
from test_ui import action, walk
from ui_fixtures import BOARD, SHOW, env  # noqa: F401  (fixture 재사용)

# 앱이 지금 보내는 렌더러 버전(client/shared/core …/ServerUi.kt UI_RENDERER_VERSION)
UI = {"X-Moonlet-UI": "46"}

ITEM = "{item}"  # 체크리스트 첫 항목 id로 바뀐다
LONG_MODEL = "nousresearch/hermes-4-llama-3.1-405b-instruct-extended-preview"
# 장면 → (ai.json, 마지막 실패 회차의 까닭). 장면이 끝나면 되돌린다
NEWS_AI = {
    "news-pick-mix": ({"all": {"agent": "codex", "model": "gpt-6.1-sol", "effort": ""}, "stages": {
        "cluster": {"agent": "claude", "model": "", "effort": "low"}, "write": {"agent": "openrouter", "model": LONG_MODEL, "effort": ""},
        "translate": {"agent": "kimi", "model": "kimi-code/kimi-for-coding-highspeed", "effort": ""}}}, {"agent": "grok", "why": "timeout"}),
    "news-pick-off": ({"all": {"agent": "codex", "model": "gpt-6-luna", "effort": "low"}, "stages": {}}, None),
    "news-pick-models": ({"all": {"agent": "openrouter", "model": "", "effort": ""}, "stages": {}}, None),
    "news-pick-fail": ({"all": {"agent": "openrouter", "model": LONG_MODEL, "effort": ""}, "stages": {
        "rank": {"agent": "grok", "model": "", "effort": "low"}}}, {"agent": "kimi", "why": "model"}),
}


@contextlib.contextmanager
def news_ai_scene(client, scene, run_id):
    """기사 모음 AI 장면: ai.json을 쓰고 마지막 실패 회차의 까닭을 바꿨다가 되돌린다."""
    if scene is None:
        yield
        return
    from moonlet_server.news import ai_choice
    from moonlet_server.news.models import NewsRun
    conf, fail = scene
    path = ai_choice.ai_path(client.app.state.settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(conf))

    def put(stats):
        with client.app.state.db.open() as s:
            s.get(NewsRun, run_id).stats = stats
            s.commit()
    put({"fail": fail} if fail else None)
    yield
    put(None)
    path.unlink()


ENGINE_OFF = {"news-pick-off", "admin-cc-reconnecting"}  # 세션 엔진만 꺼진 채 그리는 장면
DEVICE = {"deploy.family": {"X-Moonlet-Client": "android/36/snapshot", "X-Moonlet-Release": "android"},  # 그 화면을 연 기기
          "deploy": {"X-Moonlet-Client": "desktop/38/snapshot", "X-Moonlet-Release": "desktop"}}
STOCK_OTHER = {"X-Moonlet-Client": "android/117/phone-0009"}  # 아직 등록하지 않은 휴대폰
STOCK_PC = {"X-Moonlet-Client": "desktop/38/desktop-0001"}
STOCK_HELD = {"stock-big": BIG, "stock-empty": EMPTY, "stock-six": SIX, "stock-long": LONG, "stock-item-big": MILLIONS, "stock-item-six": SIX}  # 이 장면만 다른 보유
STOCK_POWER = {"stock-power": "28400000"}  # 이 장면만 다른 살 수 있는 돈(원) — 10자 값(#920)
# 올해 손익 장면의 거래내역 — newyear는 작년 매도만(올해 매도 없음, #1139)
PNL_TRADES_BY_SCENE = {"stock-pnl": PNL_TRADES, "stock-pnl-lastyear": PNL_TRADES,
                       "stock-pnl-newyear": [x for x in PNL_TRADES if x["settlementDate"].startswith("2025")]}
# 홈의 기다리는 줄. wait1·wait3-pc에는 노바가 적은 초안(두 번째 줄 "노바가 적음", UX-334)
STOCK_WAITING = {"stock-wait1": ("nova",), "stock-wait3": ("pc", "alfa", "pccancel"), "stock-wait3-pc": ("pc", "nova", "pccancel"),
                 "stock-mandate-home-both": ("nova",), "stock-wait-modify": ("modify",)}  # 노바 가격 정정 초안 줄(LEADER-1354)
# 홈·주문 내역에 보일 노바 위임장(UX-334 2단계). 그 밖의 장면엔 없다 — 앞선 주식 장면 그림이 그대로다
STOCK_MANDATES = {"stock-mandate-home-draft": ("m-draft",), "stock-mandate-home-active": ("m-active",),
                  "stock-mandate-home-both": ("m-draft", "m-active"), "stock-mandate-orders": ("m-done",)}
OLD_UI = {"stock-r33": {"X-Moonlet-UI": "33"},  # 노바 문양을 못 그리는 옛 앱 — 주식 홈 앱 바에 노바가 없다(⋮만)
          "stock-item-r40": {"X-Moonlet-UI": "40"}}  # info(파랑) 선을 모르는 앱 — 내린 선이 chart_1(UP-346 (가) compat)


# 집주인 홈 평일 아침(LEADER-1342, UX-423 안 A): 그날 기록(morning.json)과 버스·기온은 가짜. AI 줄은 보유 종목·브리핑·tf로 이어지는 것 하나씩
MORNING_BUS = "343 4분 · 3420 9분 · 345 13분 뒤(송례초앞)"
MORNING_LINES = [{"kind": "weather", "text": "오후 3시부터 눈 60% — 우산 챙기세요"},
                 {"kind": "stock", "text": "삼성전자 장 시작 전 −3.2% — 오늘 사기로 한 주문 확인"},
                 {"kind": "news", "text": "미 연준 금리 동결, 오늘 밤 기자회견 — 브리핑에 정리"},
                 {"kind": "tf", "text": "tf 결정 2건이 답을 기다려요 — 앱 배포 승인 포함"}]


@contextlib.contextmanager
def morning_scene(settings, on: bool):
    """home.morning 장면만: 오늘 기록을 쓰고, 평일·9시 전·공공데이터 값(버스·−6°C)을 흉내 낸다.
    card_lines·lines는 진짜로 돈다 — 시험 시각(주말·9시 뒤)과 상관없이 줄이 모두 나온다."""
    if not on:
        yield
        return
    from moonlet_server import morning
    store = morning.store_for(settings)
    store.save({"day": datetime.now(morning.KST).date().isoformat(), "lines": MORNING_LINES, "ai": True, "temp": -6.0})
    with mock.patch.object(morning, "datago_key", lambda: "fake"), \
            mock.patch.object(morning, "is_workday", lambda *a, **kw: True), \
            mock.patch.object(morning, "BUS_UNTIL", 24), \
            mock.patch.object(morning, "live", lambda key, now, bus: (MORNING_BUS if bus else None, -6.0)):
        yield
    store.path.unlink()


STOCK_CLOSED = ("stock-market-closed", "stock-item-closed", "stock-alerts-closed")  # 이 장면만 지금이 2027-01-02(쉬는 날) — 값은 2026-11-25 것이라 날짜 글이 가장 길다(#1233·#1235)
STOCK_CLOSED_NOW = int(datetime(2027, 1, 2, 1, 0, tzinfo=UTC).timestamp() * 1000)
FALLING = {"stock-item-down-1y": "000002"}  # 이 장면만 일봉이 내린다 — 기간 캡션 ▼ 파랑(issue #1130). 다른 장면 그림은 그대로


@contextlib.contextmanager
def falling_scene(app, broker, name: str):
    """그 종목 일봉의 앞(11-24 전) 값을 어제 종가 위로 뒤집는다 — 1년 전이 지금보다 높아 기간 등락이 내림이 된다."""
    sym = FALLING.get(name)
    if sym is None:
        yield
        return
    real, before = broker.candles, float(PREV[sym])

    def candles(r):
        out = real(r)
        if r.url.params["symbol"] != sym or r.url.params.get("interval") == "1m":
            return out
        body = json.loads(out.content)
        for row in body["result"]["candles"]:
            if row["timestamp"] < "2026-11-24":
                row["closePrice"] = f"{2 * before - float(row['closePrice']):.2f}"
        return result(body["result"])

    def forget():  # 든 봉(CHART_SECONDS)을 지워 앞뒤 장면이 서로의 봉을 쓰지 않게
        for k in [k for k in app.state.stock._memo if k[:2] == ("candles", sym)]:
            app.state.stock._memo.pop(k, None)
    forget()
    with mock.patch.dict(broker.override, {"/api/v1/candles": candles}):
        yield
    forget()


def stock_scene(app, name: str, ids: dict[str, str]):
    """주식 홈에 보일 기다리는 주문만 골라 준다(다른 확인 장면의 초안이 섞이지 않게)."""
    desk = app.state.stock.orders_desk
    real = desk.waiting
    want = {int(ids[f"{{stock-{x}}}"]) for x in STOCK_WAITING.get(name, ())}
    md = app.state.stock.mandates
    mine, kept = md.mine, {int(ids[f"{{stock-{x}}}"]) for x in STOCK_MANDATES.get(name, ())}
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(desk, "waiting", lambda user_id: [o for o in real(user_id) if o.id in want]))
    stack.enter_context(mock.patch.object(md, "mine", lambda user_id, *a, **kw: [m for m in mine(user_id, *a, **kw) if m.id in kept]))
    return stack


# 주식 AI 리포트 장면(LEADER-1356, UX-431): 장면 → 넣을 것("full" 리포트 · 관심 종목 수). 장면이 끝나면 지운다 — 다른 주식 장면 그림은 그대로
STOCK_AI = {"stock-report": "full", "stock-report-no-us": "no-us", "stock-report-empty": 0, "stock-report-one": "full", "stock-item-debate": "full",
            "stock-watch-0": 0, "stock-watch-4": 4, "stock-watch-10": 10}
_WATCH = ("000009", "000005", "000006", "000007", "000008", "000010", "000011", "000012", "005930", "AAPL")
_NEWS = "https://news.example.com/"


def _debate(name: str, verdict: str, line: str, changed: list[str]) -> dict:
    """실제 크기 글(긴 근거·출처 링크·날짜 모름)로 — 360dp에서 줄바꿈이 버티는지 본다."""
    return {"name": name, "verdict": verdict, "line": line, "changed": changed, "buy": [
        {"text": f"{name} 4분기 수주가 지난해 같은 때보다 크게 늘었다는 기사가 사흘 사이 세 건 나왔고, 외국인이 사흘째 순매수했어요",
         "source_url": _NEWS + "0", "date": "2026-11-25"},
        {"text": "최근 1년 주가는 바닥에서 21% 올랐지만 52주 최고가보다는 아직 9% 낮아요(토스 일봉, 계산값)", "source_url": None, "date": None}], "sell": [
        {"text": "3분기 영업이익이 1년 전보다 줄었고(DART 분기 실적), 증권가 목표가가 지금 값과 크게 다르지 않아요", "source_url": _NEWS + "2",
         "date": "2026-11-24"}]}


@contextlib.contextmanager
def stock_ai_scene(app, name: str, user_id: int):
    """그 장면만 AI 리포트(아침 정리 · 국장 결론 셋 다 + 못 한 종목 · 미장)와 관심 종목을 넣는다."""
    from moonlet_server.stock import ai_agent as ai
    from moonlet_server.stock.models import StockReport, StockWatch
    want = STOCK_AI.get(name)
    if want is None:
        yield
        return
    db, stock, day = app.state.db, app.state.stock, "2026-11-25"
    for s in _WATCH[:want if isinstance(want, int) else 4]:
        ai.watch_add(stock, user_id, s, "screen")
    if want in ("full", "no-us"):  # no-us = 미장 토론이 아직 없는 낮(#1224 — 아침 정리가 맨 위)
        ai.put(db, user_id, "debate", "KR", "", "2026-11-24", {"state": "done", "symbols": [["000001", "가나전자"]]})
        ai.put(db, user_id, "debate", "KR", "000001", "2026-11-24", _debate("가나전자", "sell", "어제는 실적이 약해 팔자 쪽이 앞섰어요", ["첫 토론이에요"]))
        ai.put(db, user_id, "brief", "", "", "2026-11-23", {"state": "skipped"})
        ai.put(db, user_id, "brief", "", "", day, {
            "state": "sent", "ai": True, "title": "보유 종목 아침 정리 · 평가금 ▲ +0.4%",
            "value_line": "평가금 원화 2,759,500원(▲ +12,300) · 달러 $712.12(▼ −1.42) · 환율 1,398.20 → 1,402.50",
            "items": [{"name": "가나전자", "move": "▲ +1.6%", "rate": "0.0156", "points": [
                "4분기 수주가 늘었다는 기사가 사흘 사이 세 건 나왔어요", "외국인이 사흘째 순매수했어요", "새 공시는 없어요"]},
                      {"name": "다라바이오", "move": "▼ −1.3%", "rate": "-0.0132", "points": [
                          "임상 2상 결과 발표가 다음 달로 미뤄졌다는 공시가 있어요", "기관이 이틀째 팔았어요", "업종 전체가 약했어요"]},
                      {"name": "알파", "move": "▲ +0.8%", "rate": "0.008", "points": ["밤사이 실적 발표 뒤 시간외에서 올랐어요"]}],
            "kr": ["가나전자 사자 우세 — 수주가 늘고 외국인이 사서 사자 쪽 근거가 앞서요", "다라바이오 팔자 우세 — 임상 발표가 미뤄져 팔자 쪽이 앞서요",
                   "마바금융 지켜보기 — 양쪽 근거가 비슷해요"]})
        heads = {"KR": [["000001", "가나전자"], ["000002", "다라바이오"], ["000004", "마바금융"], ["000009", "사아중공업"]],
                 "US": [["ALFA", "알파"], ["BETA", "베타"]]}
        if want == "no-us":
            del heads["US"]
        for market, symbols in heads.items():
            ai.put(db, user_id, "debate", market, "", day, {"state": "done", "symbols": symbols, "pushed": True})
        ai.put(db, user_id, "debate", "KR", "000001", day, _debate("가나전자", "buy", "수주가 늘고 외국인이 사서 사자 쪽 근거가 앞서요",
                                                                  ["어제 팔자 → 오늘 사자: 수주 기사가 새로 나왔어요", "외국인 순매수가 사흘째로 늘었어요"]))
        ai.put(db, user_id, "debate", "KR", "000002", day, _debate("다라바이오", "sell", "임상 발표가 미뤄져 팔자 쪽이 앞서요", ["첫 토론이에요"]))
        ai.put(db, user_id, "debate", "KR", "000004", day, _debate("마바금융", "hold", "양쪽 근거가 비슷해요", ["첫 토론이에요"]))
        ai.put(db, user_id, "debate", "KR", "000009", day, {"name": "사아중공업", "error": "AI 사용량 한도"})
        if want == "full":
            ai.put(db, user_id, "debate", "US", "ALFA", day, _debate("알파", "buy", "실적이 예상보다 좋아 사자 쪽이 앞서요", ["첫 토론이에요"]))
            ai.put(db, user_id, "debate", "US", "BETA", day, _debate("베타", "hold", "가이던스가 최신 자료가 아니라 지켜봐요", ["첫 토론이에요"]))
    try:
        yield
    finally:
        with db.open() as s:
            s.query(StockReport).delete()
            s.query(StockWatch).delete()
            s.commit()


def stock_device(name: str) -> dict:
    """주식 장면을 연 기기: 등록한 휴대폰이 기본."""
    return STOCK_PC if name.endswith("-pc") else STOCK_OTHER if name.endswith(("-enroll", "-none")) else PHONE_HEADERS


class WaitingQueue(ReleaseQueue):
    """배포 상태 화면의 '배포를 기다리는 변경' — 시험은 git 대신 고정 목록(실제 운영 커밋 제목 모양)."""

    def __init__(self):
        super().__init__("snapshot")

    def pending(self, wait=False):
        now = time.time()
        return Queue([
            Change("a" * 40, "client: 그리핀 입력창 테두리를 옅게, 화면(세션) 전환에 짧은 페이드·밀기 (LEADER-532, DV-509) (#337)",
                   now - 12 * 60, ("desktop", "windows")),
            Change("b" * 40, "client: 집 Wi-Fi에서 맥미니에 바로 붙는 주소 고르기(ServerRoute) 추가 (AR-36) (#335)",
                   now - 95 * 60, ("windows",)),
        ])

    def past(self, platform):  # 지난 버전 다시 계산 없음 — 게시 기록이 없는 버전은 '기록 없음'(LEADER-970)
        return {}

class RemoteFake:
    """원격 조종 화면(admin.remote)의 기기·기록 — rc.devices()·rc.recent()가 내는 꼴 그대로(#745).
    조종 가능한 Windows · 조종 상태를 안 보내는 기기(Mac 앱 — host 없음 → '기기 1a2b3c4d') · 꺼진 기기."""

    def __init__(self, real):
        self.real = real

    def __getattr__(self, name):  # turn_off_all 등은 진짜로
        return getattr(self.real, name)

    @staticmethod
    def devices():
        base = {"supported": True, "enabled": False, "until": None, "screen": None, "monitors": None, "rc_version": 3,
                "last_seen": "2026-11-19T12:04:00+00:00"}
        return [
            base | {"id": "0f9e8d7c-pc", "host": "STELLA-PC", "online": True, "enabled": True,
                    "until": "2026-11-20T13:30:00+00:00", "screen": {"w": 1568, "h": 882}, "controllable": True, "reason": None},
            base | {"id": "1a2b3c4d5e6f-mac", "host": "", "online": True, "supported": False, "rc_version": None,
                    "controllable": False, "reason": "unsupported"},
            base | {"id": "9a8b7c6d-laptop", "host": "STELLA-LAPTOP", "online": False, "supported": None,
                    "controllable": False, "reason": "offline"},
        ]

    @staticmethod
    def recent(limit=50):
        command = "Get-ChildItem -Path C:\\Users\\stella\\Downloads -Recurse -Filter *.log | Sort-Object LastWriteTime -Descending | Select-Object -First 20"
        return [
            {"at": "2026-11-20T11:02:05+00:00", "op": "powershell", "args": {"command": command}, "exit_code": 0,
             "host": "STELLA-PC", "actor": "claude", "ok": True, "ms": 1840},
            {"at": "2026-11-20T11:01:40+00:00", "op": "click", "args": {"x": 812, "y": 455}, "host": "STELLA-PC",
             "actor": "claude", "ok": False, "error": "timeout", "ms": 500},
            {"at": "2026-11-20T11:01:12+00:00", "op": "shot", "args": {}, "host": "STELLA-PC", "actor": "claude", "ok": True, "ms": 320},
        ] + [  # AI가 화면을 볼 때마다 한 줄씩 쌓여 운영에서는 50줄(LOG_ROWS)이 금방 찬다 — 그래도 파일 기록 줄이 첫 화면에(#767)
            {"at": f"2026-11-20T10:{59 - i % 60:02d}:00+00:00", "op": "shot", "args": {}, "host": "STELLA-PC", "actor": "claude",
             "ok": True, "ms": 300}
            for i in range(min(limit, 50) - 3)
        ]


class FilesFake:
    """원격 조종 화면의 파일 기록 — files.recent()가 내는 꼴 그대로(최신순, #767)."""

    def __init__(self, real):
        self.real = real

    def __getattr__(self, name):
        return getattr(self.real, name)

    @staticmethod
    def recent(limit=50):
        return [
            {"at": "2026-11-22T01:01:00+00:00", "op": "trash", "count": 2, "host": "STELLA-PC", "ok": True, "ms": 210},
            {"at": "2026-11-22T00:58:30+00:00", "op": "download", "path": "C:\\Users\\stella\\Downloads\\report.pdf",
             "bytes": 1_843_200, "host": "STELLA-PC", "ok": True, "ms": 1320},
        ]


FAMILY = "family@example.com"  # crew(가족) 계정 — '전체' 화면에 메뉴가 알림·할 일 둘뿐이다
SNAPSHOTS = [
    ("home", "home", {}),
    ("home.family", "home", {}),  # 이름이 .family로 끝나면 가족 계정으로 그린다
    ("home.morning", "home", {}),  # 집주인 평일 아침 '오늘' 카드 — 버스·날씨·AI 줄(LEADER-1342, morning_scene)
    # 같은 아침 카드에 7일 안 생일 줄(LEADER-1344 8절): 버스 줄 다음 cake 줄, AI 줄은 1개까지(PEOPLE_SOON, DV-13663)
    ("home.birthday", "home", {}),
    ("all", "home/all", {}),
    ("all.family", "home/all", {}),
    ("releases.family", "home/releases", {}),  # 업데이트 기록(LEADER-418): 게시 서버 기록 + 옛 기록
    ("deploy.family", "home/deploy", {}),  # 배포 상태(LEADER-533): 한 버전 뒤 Android 기기에서 연 모습(DEVICE)
    ("deploy", "home/deploy", {}),  # 집주인: 배포를 기다리는 변경(WAITING) + '지금 배포'
    # 버전 상세(LEADER-752): 긴 문구 전문 + 같은 날 함께 낸 데스크톱 버전
    ("releases-version.family", "home/releases/version", {"platform": "android", "version": "0.1.36"}),
    # 집주인: 들어간 변경(머지 제목) 묶음 + 함께 낸 다른 버전 줄 누르기(UX-494)
    ("releases-version", "home/releases/version", {"platform": "android", "version": "0.1.36"}),
    ("releases-version-none.family", "home/releases/version", {"platform": "desktop", "version": "1.0.37"}),  # 들어간 변경 기록 없음
    ("checklist", "checklist", {}),
    ("checklist-item", "checklist/item", {"id": ITEM}),
    # 브리핑(LEADER-987 PR-2 · LEADER-1101 UX-320): 피드 홈(실패 줄·큰 카드 5·작은 카드·지난 묶음·이어 보기) · AI 칩 · 저장한 기사
    ("news", "news", {}),
    ("news-ai", "news", {"p": "ai"}),
    ("news-saved", "news/saved", {}),
    # 기사 모음 AI(LEADER-1101 6, UX-322): 모두 기본(지난 회차는 Claude 한도 실패) · 전체 Codex + 단계마다 다르게(긴 모델 이름) ·
    # 엔진 꺼짐 · OpenRouter 모델 고르기 · 긴 까닭의 실패 줄. 값·실패 까닭은 NEWS_AI
    ("news-pick", "news/ai", {}),
    ("news-pick-mix", "news/ai", {}),
    ("news-pick-off", "news/ai", {}),
    ("news-pick-models", "news/ai/models", {}),
    ("news-pick-fail", "news", {}),
    # 기사 상세(② PR-3·4): 렌더러 33 앱은 앱 화면으로 그린다 — 이 SDUI 화면은 그것을 모르는 앱·되살리기 확인용(제목·요약·[원문 열기])
    ("news-article", "news/article", {"id": "news-issue"}),
    ("checklist-add", "checklist/add", {}),
    # 부동산 계산기(LEADER-1031, UX-297 · 결정 LEADER-1032): 목록 · 계산 화면(문서 예시 값을 넣고 계산한 뒤 ←) · 결과(공통 표 /
    # 여러 표 — 상환표는 접힘, 펼친 모습은 <이름>-open). 결과는 API 실제 응답(calc_fixtures, API를 부르지 않음)
    ("roleplay-empty", "roleplay", {}),  # 롤플레이 메뉴 첫 화면 SDUI 판(옛 앱) — 빈 목록 안내(UX 명세 DV-5532). 줄이 있는 앱 화면은 아래 natives
    ("calc", "calc", {}),
    ("calc-form-acquisition", "calc/form", {"slug": "acquisition"}),
    ("calc-form-holding", "calc/form", {"slug": "holding"}),
    ("calc-result-acquisition", "calc/result", {"slug": "acquisition"}),
    ("calc-result-loan", "calc/result", {"slug": "loan"}),
    # 우리 집 부동산 1단계(LEADER-1434·1435, UX-462 시안 2절 → DV-16923): 빈 상태 · 첫 화면(세금 넷 — 보유세 둘·임대·양도) ·
    # 부동산 고치기 · 새로 적기 · 세금 줄을 누른 결과(계산기 결과 화면 그대로). 세금은 가짜 API(test_home_re.fake_api)
    ("home_re-empty", "home_re", {}),
    ("home_re", "home_re", {}),
    ("home_re-bigtax", "home_re", {}),  # 양도세 1억 2,500만원 — 1억 넘는 세금도 만원까지(issue #1128)
    ("home_re-asset", "home_re/asset", {"id": "{home_re-officetel}"}),
    ("home_re-asset-new", "home_re/asset", {}),
    ("home_re-result", "home_re/result", {"key": "holding"}),
    # 4단계 관심 단지(DV-16926): 첫 화면 '관심 단지' 칸은 위 home_re 장면에 함께. 단지 넣기 · 브리핑(최근 주, 지난 브리핑 둘)
    ("home_re-watch-new", "home_re/watch", {}),
    ("home_re-brief", "home_re/brief", {"id": "{home_re-watch}"}),
    ("home_re-policies", "home_re/policies", {}),  # '바뀐 정책' 모두 보기(3단계 DV-16925)
    # 요리(LEADER-1343, UX-422 안 A): A1 첫 화면(이번 주 · 레시피북 · 실패 줄, [＋ 넣기] → -fabsheet A2) · A3 넣기 · A4 장조림(#401 재료 둘 맞춤 띠,
    # ⋮ -menusheet · 재료 줄 -havesheet A5 · [이번 주에 해 먹기] -buysheet A6) · 옮긴 바질페스토 · A7 입력 · 결과. AI는 가짜(cooking_fixtures)
    ("cooking", "cooking", {}),
    ("cooking-add", "cooking/add", {}),
    ("cooking-recipe", "cooking/recipe", {"id": "cooking-jangjorim"}),
    ("cooking-pesto", "cooking/recipe", {"id": "cooking-pesto"}),
    ("cooking-edit", "cooking/edit", {"id": "cooking-pesto"}),
    ("cooking-fridge-new", "cooking/fridge/new", {}),
    ("cooking-fridge", "cooking/fridge", {"j": "cooking-fridge-job"}),
    # 주식(LEADER-1081, UX-314): 홈(보통 · 큰 금액 · 보유 없음 · 키 없음) · 찾기 · 종목(보통 · 1주 미만) · 입력(보통 · 등록 전 · PC) · 확인은 상태마다 · 내역 ·
    # 확인 필요 · 증권 키 · 주문용 휴대폰(등록됨 · 등록 전 · PC). 값은 모두 가짜(stock_fixtures)
    ("stock", "stock", {}),
    ("stock-r33", "stock", {}),
    ("stock-big", "stock", {}),
    ("stock-six", "stock", {}),
    ("stock-long", "stock", {}),
    ("stock-power", "stock", {}),
    ("stock-empty", "stock", {}),
    ("stock-nokey", "stock", {}),
    ("stock-find", "stock/find", {}),
    ("stock-item", "stock/item", {"symbol": "000001"}),
    ("stock-item-big", "stock/item", {"symbol": "000001"}),
    ("stock-item-six", "stock/item", {"symbol": "000001"}),
    ("stock-item-fraction", "stock/item", {"symbol": "BETA"}),
    # 메뉴 개편(LEADER-1142·UX-335): 내린 종목(파랑 선·유의 카드) · 옛 앱(렌더러 40 — 파랑 대신 chart_1) · 미국(투자자 칸 없음·SEC 실적) · 1년 · PC
    ("stock-item-down", "stock/item", {"symbol": "000002"}),
    ("stock-item-r40", "stock/item", {"symbol": "000002"}),
    ("stock-item-us", "stock/item", {"symbol": "ALFA"}),
    ("stock-item-1y", "stock/item", {"symbol": "000001", "period": "1y"}),
    # 기간 등락 캡션(issue #1130): 1개월 · 3개월 · 내린 종목 1년
    ("stock-item-1mo", "stock/item", {"symbol": "000001", "period": "1mo"}),
    ("stock-item-3mo", "stock/item", {"symbol": "000001", "period": "3mo"}),
    ("stock-item-down-1y", "stock/item", {"symbol": "000002", "period": "1y"}),
    ("stock-item-pc", "stock/item", {"symbol": "000001"}),
    ("stock-home-pc", "stock", {}),
    ("stock-market", "stock/market", {}),
    ("stock-market-pc", "stock/market", {}),
    ("stock-market-closed", "stock/market", {}),  # 쉬는 날 — 지난 거래일 날짜(#1233)
    ("stock-item-closed", "stock/item", {"symbol": "000001"}),
    ("stock-sector", "stock/sector", {"id": "10", "country": "KR", "name": "전기·전자"}),
    ("stock-history", "stock/history", {}),
    ("stock-pnl", "stock/pnl", {}),  # 올해 손익(LEADER-1354 5번) — 매도 있음(PNL_TRADES)
    ("stock-pnl-empty", "stock/pnl", {}),  # 매도 없는 해
    ("stock-pnl-lastyear", "stock/pnl", {"year": "2025"}),  # '작년' 칩을 고름 — 제목 "작년 손익"(#1139)
    ("stock-pnl-newyear", "stock/pnl", {}),  # 올해 매도 없음 + 작년 매도 있음 — 처음 열면 '작년'이 골라짐(#1139)
    # 주식 AI 리포트(LEADER-1356, UX-431 — UP-405 A · UP-406 A · UP-407 나): 리포트(날짜 칩 · 아침 정리 · 국장 결론 셋 다 + 못 한 종목 · 미장 · 관심 줄) ·
    # 리포트 없음 · 토론 상세 · 관심 종목 0·4·10개 · 종목 화면 찬반 토론 카드. 데이터는 STOCK_AI(stock_ai_scene)
    ("stock-report", "stock/report", {}),
    ("stock-report-no-us", "stock/report", {}),
    ("stock-report-empty", "stock/report", {}),
    ("stock-report-one", "stock/report/one", {"symbol": "000001", "day": "2026-11-25"}),
    ("stock-watch-0", "stock/watch", {}),
    ("stock-watch-4", "stock/watch", {}),
    ("stock-watch-10", "stock/watch", {}),
    ("stock-item-debate", "stock/item", {"symbol": "000001"}),
    # 주식 2차(LEADER-1354 6·8·10번, UX-430): 정정 모드 · 가격 알림 목록·만들기·고치기 · 일정(그달 · 알림이 연 날)
    ("stock-order-modify", "stock/order", {"symbol": "000001", "side": "buy", "modify": "TOSS-OPEN"}),
    ("stock-alerts", "stock/alerts", {}),
    ("stock-alerts-noprice", "stock/alerts", {}),  # 시세를 못 받은 목록(#1205)
    ("stock-alerts-closed", "stock/alerts", {}),  # 쉬는 날 — 하루 등락에 지난 거래일 날짜(#1235)
    ("stock-alerts-new", "stock/alerts/edit", {"symbol": "000001"}),
    ("stock-alerts-edit", "stock/alerts/edit", {"id": "{stock-alert}"}),
    # 일정 타임라인(LEADER-1432, UX-460): 오늘부터 · 알림이 연 날부터 · ⋮ "달력으로 보기"가 여는 달력
    ("stock-schedule", "stock/schedule", {}),
    ("stock-schedule-day", "stock/schedule", {"day": "2026-12-25"}),
    ("stock-schedule-calendar", "stock/schedule", {"view": "calendar", "month": "2026-12"}),
    ("stock-order", "stock/order", {"symbol": "000001", "side": "sell"}),
    ("stock-order-enroll", "stock/order", {"symbol": "000002", "side": "buy"}),
    ("stock-order-pending", "stock/order", {"symbol": "000001", "side": "buy"}),
    # PC에서 적고 휴대폰에서 확인(DV-1824): 홈의 기다리는 줄 1·3건 · PC 입력(등록한 휴대폰 있음·없음) · PC 기다림·결과 · 휴대폰에서 본 PC 주문
    ("stock-wait1", "stock", {}),
    ("stock-wait3", "stock", {}),
    ("stock-wait3-pc", "stock", {}),
    ("stock-order-pc", "stock/order", {"symbol": "000004", "side": "buy"}),
    ("stock-order-nophone-pc", "stock/order", {"symbol": "000004", "side": "buy"}),
    ("stock-orders-one-pc", "stock/orders/one", {"id": "TOSS-OPEN"}),
    *((f"stock-confirm-{s}-pc", "stock/confirm", {"id": f"{{stock-{s}}}"}) for s in ("pc", "pccancel", "pchigh", "market", "moved", "expired", "sending", "accepted")),
    # 노바 전략 위임장(UX-334 2단계): 홈(서명 대기 / 진행 중 / 둘 다) · 위임장 세 상태 · PC 서명 대기 · 주문 내역의 끝난 위임장
    ("stock-mandate-home-draft", "stock", {}),
    ("stock-mandate-home-active", "stock", {}),
    ("stock-mandate-home-both", "stock", {}),
    ("stock-mandate-draft", "stock/mandate", {"id": "{stock-m-draft}"}),
    ("stock-mandate-draft-pc", "stock/mandate", {"id": "{stock-m-draft}"}),
    ("stock-mandate-active", "stock/mandate", {"id": "{stock-m-active}"}),
    ("stock-mandate-active-pc", "stock/mandate", {"id": "{stock-m-active}"}),
    ("stock-mandate-done", "stock/mandate", {"id": "{stock-m-done}"}),
    ("stock-mandate-us", "stock/mandate", {"id": "{stock-m-us}"}),  # 미국 종목 위임장 — 달러 한도·미국 장 안내(LEADER-1354)
    ("stock-wait-modify", "stock", {}),  # 홈 기다리는 줄의 가격 정정 초안(LEADER-1354)
    ("stock-mandate-orders", "stock/orders", {}),
    ("stock-confirm-nova", "stock/confirm", {"id": "{stock-nova}"}),  # 노바가 적은 초안(UX-334) — 휴대폰·PC
    ("stock-confirm-nova-pc", "stock/confirm", {"id": "{stock-nova}"}),
    ("stock-confirm-frompc", "stock/confirm", {"id": "{stock-pc}"}),
    ("stock-confirm-frompc-none", "stock/confirm", {"id": "{stock-pc}"}),
    ("stock-confirm-frompchigh", "stock/confirm", {"id": "{stock-pchigh}"}),
    *((f"stock-confirm-{s}", "stock/confirm", {"id": f"{{stock-{s}}}"}) for s in CONFIRM_SCENES),
    ("stock-confirm-lostkey-enroll", "stock/confirm", {"id": "{stock-lostkey}"}),
    ("stock-orders", "stock/orders", {}),
    ("stock-orders-one", "stock/orders/one", {"id": "TOSS-OPEN"}),
    ("stock-unknown", "stock/unknown", {"id": "{stock-unknown}"}),
    ("stock-key", "stock/key", {}),
    ("stock-key-edit", "stock/key/edit", {}),
    ("stock-device", "stock/device", {}),
    ("stock-device-none", "stock/device", {}),
    ("stock-device-pc", "stock/device", {}),
    # 생일·기념일(LEADER-1344, UX-424 안 A1~A3): 빈 목록 · 목록(다가오는 날 D-칩 · 사람 4명) · 카드(초안·선물 있음 = 알림을 누른 화면) ·
    # 먼 날 카드(만들기 전). 오늘은 PEOPLE_TODAY로 고정(people_scene) — 음력 날 D가 날마다 바뀌지 않게
    ("people-empty", "people", {}),
    ("people", "people", {}),
    ("people-item", "people/item", {"id": "{people-father}"}),
    ("people-item-far", "people/item", {"id": "{people-minsu}"}),
    # 소설(LEADER-1507, 안 A): 빈 화면 · 작품 목록(읽는 중 · 새 화 · 끝까지 · 안 읽음) · 화 목록(읽는 중 / 안 읽음 / 끝까지) · 옛 앱 안내
    ("novel-empty", "novel", {}),
    ("novel", "novel", {}),
    ("novel-work", "novel/work", {"work": "{novel-reading}"}),
    ("novel-work-unread", "novel/work", {"work": "{novel-unread}"}),
    ("novel-work-done", "novel/work", {"work": "{novel-done}"}),
    ("novel-read", "novel/read", {"work": "{novel-reading}"}),
    ("tf", "tf", {}),
    ("tf-node","tf/node", {"node": "tftf:/"}),
    # 인스턴스 멈춤(UX-243, NODE_SCENES): 멈춘 카드 · 멈춘 tf 화면 · 다시 켜기 실패 · 켜는 중(밀린 tf 업데이트)
    ("tf-paused", "tf", {}),
    ("tf-node-paused", "tf/node", {"node": "tftf:/"}),
    ("tf-resume-failed", "tf", {}),
    ("tf-resuming", "tf", {}),
    # 흐름 멈춤 이유 줄 견주기(LEADER-1253, PR #989): Claude 로그인 끊김 알림을 보낸 노드(tf.LOGIN_OUT) · 사용량 한도(LIMIT_BOARD)
    ("tf-node-login-out", "tf/node", {"node": "tftf:/"}),
    ("tf-node-limit", "tf/node", {"node": "tftf:/"}),
    ("tf-module","tf/module", {"node": "tftf:/", "addr": "/DV"}),
    # 모듈 상세(LEADER-733): 설정·프롬프트 · 글 하나(플레이북) · 대화(처음 연 모습 / 답 둘 + 셋째 질문을 기다리는 중)
    # 에이전트 줄 → 바텀시트(-agentsheet, 쓸 수 있는 칩만 · 못 쓰는 것은 회색 줄로 한 번 — issue #705) · 모델 · 노력 줄 → 바텀시트(-modelsheet, 종류별 모델 안내 포함)
    ("tf-module-info", "tf/module/info", {"node": "tftf:/", "addr": "/DV"}),
    ("tf-module-info-viewonly", "tf/module/info", {"node": "tftf:/", "addr": "/AR"}),  # 옛 엔진이 목록을 안 줌 → 보기만
    ("tf-settings", "tf/settings", {"node": "tftf:/"}),  # 전체 설정(UX-227 3번): 엔진 dry-run 미리보기 · -modelsheet
    ("tf-module-doc", "tf/module/doc", {"node": "tftf:/", "addr": "/DV", "doc": "playbook"}),
    ("tf-module-chat-old-app", "tf/module/chat", {"node": "tftf:/", "addr": "/DV"}),  # 옛 앱: 업데이트 안내(#571 3단계)
    ("tf-ticket", "tf/ticket", {"node": "tftf:/", "t": "UP-10"}),
    ("tf-ticket-chat", "tf/ticket", {"node": "tftf:/", "t": "LEADER-470"}),  # 대화창 스레드 + PDF 첨부(LEADER-469)
    ("tf-ticket-thread", "tf/ticket", {"node": "tftf:/", "t": "LEADER-120"}),  # 엔진 줄·기다리는 티켓·리더 글·동작 링크(LEADER-492)
    ("tf-ticket-waiting", "tf/ticket", {"node": "tftf:/", "t": "LEADER-578"}),  # board에 없는 티켓 → [이 티켓, 블로커] 두 단계(LEADER-902)
    ("tf-ticket-waiting-progress", "tf/ticket", {"node": "tftf:/", "t": "LEADER-580"}),  # progress 있음 → '이 티켓' 단계의 메모(LEADER-902)
    # 상태 카드 단계(LEADER-894·902): 자동 대기까지 세 단계 · 갈래 둘 · 5단계(가운데 접힘) · 블로커 없는 대기 · 처리 중 · 끝남(결과)
    ("tf-ticket-await", "tf/ticket", {"node": "tftf:/", "t": "LEADER-849"}),
    ("tf-ticket-two-blockers", "tf/ticket", {"node": "tftf:/", "t": "LEADER-850"}),
    ("tf-ticket-long-chain", "tf/ticket", {"node": "tftf:/", "t": "LEADER-852"}),
    ("tf-ticket-idle", "tf/ticket", {"node": "tftf:/", "t": "LEADER-853"}),
    ("tf-ticket-doing", "tf/ticket", {"node": "tftf:/", "t": "UX-234"}),
    ("tf-ticket-done", "tf/ticket", {"node": "tftf:/", "t": "LEADER-851"}),
    ("tf-past", "tf/past", {"node": "tftf:/"}),
    ("tf-flows", "tf/flows", {"node": "tftf:/"}),
    ("tf-log", "tf/log", {"node": "tftf:/", "run": "R-12"}),
    ("tf-access", "tf/access", {}),
    ("tf-access-instance", "tf/access", {"instance": "tftf"}),  # tf 화면 상단 바에서 들어온 그 tf 체크만(LEADER-662)
    ("admin-remote", "admin.remote", {}),
    # AI 사용량(UX-236 안 A): 지시 LEADER-895·897에 적힌 이 맥의 값 — Kimi 토큰 만료 · 로그인이 풀린 Claude(카드 큰 버튼, UP-261) + grok 업데이트 실패
    ("admin-usage", "admin.usage", {}),
    ("admin-usage-logout", "admin.usage", {}),
    ("admin-usage-token-none", "admin.usage", {}),  # 자동 실행 토큰 없음 → 줄 아래 [자동 실행 토큰 만들기](UX-387)
    ("admin-usage-token-wait", "admin.usage", {}),  # 토큰 만들기 승인 대기 → 인증 코드 칸·버튼 셋(UX-387)
    # 비밀 토큰(AR-38, DV-535): 목록 · 추가 · 서버가 쓰는 값 수정(경고). 렌더러 12 앱은 추가·수정을 같은 내용의 바텀시트로 연다
    ("admin-secrets", "admin.secrets", {}),
    ("admin-secrets-add", "admin.secrets/edit", {}),
    ("admin-secrets-edit", "admin.secrets/edit", {"n": "MOONLET_JWT_SECRET"}),
    # Claude Code 세션(설계 AR-30): 가짜 엔진(cc_fixtures) — 목록·레포·새 세션·실행 중 세션·질문을 기다리는 세션
    ("admin-cc", "admin.cc", {}),
    ("admin-cc-repos", "admin.cc/repos", {}),
    ("admin-cc-repo", "admin.cc/repo", {"r": "1"}),  # 2단계 세션 목록(DV-432)
    ("admin-cc-new", "admin.cc/new", {"r": "1"}),
    ("admin-cc-new-codex", "admin.cc/new", {"r": "2", "b": "codex"}),  # 첫 메시지 전 Codex 칩 · strict 레포 브랜치 칩(DV-608)
    ("admin-cc-new-kimi", "admin.cc/new", {"r": "1", "b": "kimi"}),  # 첫 메시지 전 Kimi Code 칩 — 기본 모델·노력(LEADER-708)
    # tf 티켓 [그리핀에서 이어 얘기하기]: 입력창에 티켓 링크만 채운 새 대화(LEADER-618)
    ("admin-cc-new-continue", "admin.cc/new", {"r": "1", "tf": "LEADER-618", "title": "LEADER-618 이어 얘기하기: 자동 요약 턴 없애기",
                                               "p": "moonlet://tf/ticket?node=moonlet:/&t=LEADER-618"}),
    ("admin-cc-session", "admin.cc/session", {"s": "3"}),
    ("admin-cc-reconnecting", "admin.cc/session", {"s": "3"}),  # 바로 위 대화를 그린 뒤 엔진만 꺼짐(LEADER-636, ENGINE_OFF)
    ("admin-cc-model-after", "admin.cc/session", {"s": "12"}),  # 입력창 칩으로 모델을 바꾼 뒤(DV-432)
    ("admin-cc-effort-xhigh", "admin.cc/session", {"s": "14"}),  # 긴 모델 칩(moonlet #295)
    ("admin-cc-ask", "admin.cc/session", {"s": "2"}),
    ("admin-cc-permission", "admin.cc/session", {"s": "4"}),
    ("admin-cc-ask-done", "admin.cc/session", {"s": "26"}),  # 닫힌 질문 기록 + 직접 답 없는 선택지(issue #621)
    ("admin-cc-queued", "admin.cc/session", {"s": "5"}),
    ("admin-cc-closed", "admin.cc/session", {"s": "1"}),
    ("admin-cc-markdown", "admin.cc/session", {"s": "6"}),  # 긴 마크다운 답(DV-411)
    ("admin-cc-tf", "admin.cc/session", {"s": "8"}),  # tf 보내기 확인 카드·tf 소식 줄(AR-32)
    ("admin-cc-tf-cards", "admin.cc/session", {"s": "11"}),  # 티켓 카드: 진행 중·끝남(AR-32 1단계)
    ("admin-cc-tf-decision", "admin.cc/session", {"s": "13"}),  # 결정 카드: 답함·답 기다림, 번호 링크(AR-32 2단계)
    ("admin-cc-tf-tickets", "admin.cc/session/tickets", {"s": "8"}),  # 좌상단 메뉴 [모두 보기]를 누르면: 이 대화의 tf 지시(AR-32 3단계)
    ("admin-cc-tf-tickets-continued", "admin.cc/session/tickets", {"s": "11"}),  # 이어 받은 티켓도 맡긴 지시 한 섹션에(LEADER-797)
    ("admin-cc-tf-band", "admin.cc/session", {"s": "20"}),  # 입력창 위 진행 띠: 하위 일(DV-581) 진행 중(LEADER-582)
    ("admin-cc-tf-band-ask", "admin.cc/session", {"s": "21"}),  # 진행 띠: 내 답 기다림(UP-14) + 대화의 결정 카드
    ("admin-cc-options", "admin.cc/options", {"s": "3"}),
    # 보관(DV-437): 보관함 · 항목 메뉴(열린 / 보관한) · worktree 보관(변경 있음 = 지우기 막힘 / 깨끗함) · 링크가 든 대화
    ("admin-cc-archive", "admin.cc/archive", {}),
    ("admin-cc-menu", "admin.cc/menu", {"s": "2"}),
    ("admin-cc-menu-closed", "admin.cc/menu", {"s": "1"}),
    ("admin-cc-rename", "admin.cc/rename", {"s": "2"}),
    # 롤플레이 디렉터·세이브(AR-67 단계 ④, UX 명세 DV-14883 2·3절): 패널(조절 셋 + 기능 8줄) · 세이브 없음 · 세이브 한 줄
    ("rp-director", "admin.cc/rp/director", {"s": "350"}),
    ("rp-director-dim", "admin.cc/rp/director", {"s": "352"}),  # 자율·기억 끔: 적극성 부제 = 흐린 이유(issue #1103)
    ("rp-saves-empty", "admin.cc/rp/saves", {"s": "350"}),
    ("rp-saves", "admin.cc/rp/saves", {"s": "352"}),
    ("admin-cc-repo-2", "admin.cc/repo", {"r": "2"}),  # 끊긴 세션(에러 아이콘) · 대기 중(진행 중 아이콘), LEADER-581
    ("admin-cc-close-dirty", "admin.cc/close", {"s": "3"}),
    ("admin-cc-close-clean", "admin.cc/close", {"s": "7"}),
    ("admin-cc-link", "admin.cc/session", {"s": "7"}),
    # OpenRouter 채팅(AR-33·34, DV-443): 대화 목록 · 새 대화 · 모델 고르기 · 대화(답마다 모델 이름·턴 비용) · 옵션
    ("admin-cc-chats", "admin.cc/repo", {"b": "openrouter"}),
    ("admin-cc-chat-new", "admin.cc/new", {"b": "openrouter"}),
    ("admin-cc-chat-models", "admin.cc/models", {"b": "openrouter", "m": "deepseek/deepseek-chat"}),
    ("admin-cc-chat-models-q", "admin.cc/models", {"b": "openrouter", "s": "10", "q": "gemini"}),
    ("admin-cc-chat", "admin.cc/session", {"s": "10"}),
    ("admin-cc-chat-options", "admin.cc/options", {"s": "10"}),
    # bash 세션(AR-34 PR-3): 명령 · 코드 블록 출력 · 실패한 명령. 모델 칩·첨부 없음
    ("admin-cc-bash", "admin.cc/session", {"s": "15"}),
    # 에이전트 세션의 `! 명령`(LEADER-740): 출력 코드 블록 + 상태 줄(성공·출력 없음 실패·중지) → 다음 답
    ("admin-cc-shell", "admin.cc/session", {"s": "25"}),
    ("admin-cc-answered", "admin.cc/session", {"s": "18"}),  # 답 끝 · 백그라운드 명령 줄 [멈추기](AR-35)
    # grok 세션(AR-34 PR-4): 머리 'grok · 자동 승인' · 도구 줄 · 뒤 그물이 끊은 턴
    ("admin-cc-grok", "admin.cc/session", {"s": "16"}),
    # OpenCode 세션(DV-470): 머리 'OpenCode · 자동 승인' · 입력창 칩 = OpenRouter 모델 · 도구 줄 · [받기]
    ("admin-cc-opencode", "admin.cc/session", {"s": "17"}),
    # Codex 세션: 긴 모델 칩 + 브랜치 칩 — 칩 줄을 밀어 보는 모습(LEADER-625)
    ("admin-cc-codex", "admin.cc/session", {"s": "23"}),
    # [다시 받기]가 실패해 오류만 남은 Codex 대화: 오류 줄 아래에 [다시 받기](LEADER-657)
    ("admin-cc-regen-failed", "admin.cc/session", {"s": "24"}),
    # 사용 한도 오류(issue #1135): 실제 Codex 영어 원문 → 'Codex 사용 한도에 걸렸어요 · 오후 h:mm에 풀려요', 풀리기 전이라 [다시 받기] 없음
    ("admin-cc-limit-wait", "admin.cc/session", {"s": "27"}),
    # 미리보기(UX 명세 DV-22131 ②③): 목록(공개 알약 있는 줄 · 레포 없는 줄) · 빈 화면 · 공개 링크 만들기. 엔진 목록은 cc_fixtures.previews_fixture
    ("preview", "preview", {}),
    ("preview-empty", "preview", {}),
    ("preview-share", "preview/share", {"id": "77c0de55"}),
    # 예약 작업(DV-544): 목록(레포별) · 한 레포 · 한 예약 · 일시정지한 예약 · 만들기(빈 칸) · 고치기 · 예약이 연 세션([원래 예약 보기])
    ("admin-cc-schedules", "admin.cc/schedules", {}),
    ("admin-cc-schedules-repo", "admin.cc/schedules", {"r": "1"}),
    ("admin-cc-schedules-empty", "admin.cc/schedules", {"r": "99"}),  # 예약이 없는 레포 — 빈 상태 + [예약 만들기]
    ("admin-cc-schedule", "admin.cc/schedule", {"id": "1"}),
    ("admin-cc-schedule-paused", "admin.cc/schedule", {"id": "2"}),
    ("admin-cc-schedule-new", "admin.cc/schedule/edit", {"r": "1"}),
    ("admin-cc-schedule-edit", "admin.cc/schedule/edit", {"id": "1"}),
    ("admin-cc-schedule-edit-frequent", "admin.cc/schedule/edit", {"id": "3"}),
    ("admin-cc-scheduled-session", "admin.cc/session", {"s": "19"}),
    # 미디어 스튜디오(설계 AR-19): 가족 메뉴는 가족 계정으로, 비공개 메뉴는 집주인으로
    ("studio.family", "studio", {}),
    ("studio-image.family", "studio/image", {}),
    ("studio-confirm.family", "studio/image/confirm", {}),
    ("studio-history.family", "studio/history", {}),
    ("studio-set.family", "studio/set", {"s": "{set}"}),
    ("studio-item.family", "studio/item", {"s": "{set}", "i": "p1_s101"}),
    # 2단계 영상(설계 AR-20): 장 → 영상 폼·확인, 영상 세트·영상 상세(video 노드)
    ("studio-video.family", "studio/video", {"s": "{set}", "i": "p1_s101"}),
    ("studio-video-confirm.family", "studio/video/confirm", {}),
    ("studio-vset.family", "studio/set", {"s": "{vset}"}),
    ("studio-vitem.family", "studio/item", {"s": "{vset}", "i": "v1_s1"}),
    ("studio-private", "studio.private", {}),
    ("studio-private-image", "studio.private/image", {}),
    ("studio-private-confirm", "studio.private/image/confirm", {}),
    ("studio-private-history", "studio.private/history", {}),
    ("studio-private-set", "studio.private/set", {"s": "{pset}"}),
    ("studio-private-item", "studio.private/item", {"s": "{pset}", "i": "p1_s101"}),
    ("studio-private-video", "studio.private/video", {"s": "{pset}", "i": "p1_s101"}),
    ("studio-private-video-confirm", "studio.private/video/confirm", {}),
    # 3단계 쇼츠(설계 AR-23): 목록·대본·프로젝트(키프레임 단계 / 완성)·씬
    ("studio-shorts.family", "studio/shorts", {}),
    ("studio-shorts-script.family", "studio/shorts/script", {}),
    ("studio-shorts-project.family", "studio/shorts/project", {"s": "{short}"}),
    ("studio-shorts-done.family", "studio/shorts/project", {"s": "{shortdone}"}),
    ("studio-shorts-scene.family", "studio/shorts/scene", {"s": "{short}", "scene": "2"}),
    ("studio-private-shorts", "studio.private/shorts", {}),
    ("studio-private-shorts-script", "studio.private/shorts/script", {}),
    ("studio-private-shorts-project", "studio.private/shorts/project", {"s": "{pshort}"}),
    ("studio-private-shorts-scene", "studio.private/shorts/scene", {"s": "{pshort}", "scene": "1"}),
    # 3단계 캐릭터(AR-23): 비공개 메뉴에만 — 목록·캐릭터 하나·새 캐릭터(재료 3장 담음)
    ("studio-private-characters", "studio.private/characters", {}),
    ("studio-private-character", "studio.private/character", {"s": "{char}"}),
    # moonlet #973: 참고 이미지 20장 · LoRA 학습 중 — [이 캐릭터로 이미지 만들기]가 첫 화면 안에 있나
    ("studio-private-character-20", "studio.private/character", {"s": "{char20}"}),
    ("studio-private-character-job", "studio.private/character", {"s": "{charjob}"}),
    ("studio-private-character-new", "studio.private/character/new", {}),
]

CHECKLIST = [
    "우유", "계란 한 판",
    "주말에 할머니 댁 가기 전에 꽃집에 들러서 카네이션 화분 두 개 사고 포장해 달라고 하기",
    "휴지", "세제", "건전지(AA)",
    # 띄어쓰기 없이 한 줄(360dp)보다 긴 한 단어 — 글자 단위로 끊겨 넘치지 않는지 본다(issue #151)
    "띄어쓰기없이길게이어붙인한글할일이름이한줄보다길어도화면밖으로넘치지않는지보기",
]


def _ticket(tid, to, title, status="doing", progress=None, blocked_by=()):
    return {"id": tid, "from": "/Leader", "to": to, "kind": "moonlet-fix", "priority": "P2", "status": status,
            "title": title, "progress": progress, "progress_at": 0, "blocked_by": list(blocked_by), "result": None,
            "created_at": 0, "updated_at": 0}


def _module(addr, summary, paused=False, doing=(), todo=(), blocked=()):
    return {"address": addr, "summary": summary, "paused": paused,
            "doing": list(doing), "todo": list(todo), "blocked": list(blocked), "closed": []}


def _inbox(tid, kind, title, choices, priority="P2"):
    return {"id": tid, "from": "/Leader", "to": "@up", "kind": kind, "priority": priority, "status": "todo",
            "title": title, "created_at": 0, "body": {}, "choices": choices, "via": "/Leader"}


# tf 모듈 6개(하나는 멈춤), 처리 중·대기·막힌 티켓, 사람 대기 4건
BOARD_FULL = {
    **BOARD,
    "modules": [
        _module("/Leader", "창구", doing=[_ticket("LEADER-120", "/Leader", "하루 보고 정리", progress="보고 3건 모으는 중")],
                # 진행 띠(LEADER-582): 하위 일(DV-581)을 기다리는 지시 — refs로 앞 지시의 trace를 이었다 · 내 답(UP-14)을 기다리는 지시
                blocked=[{**_ticket("LEADER-582", "/Leader", "입력창 위 tf 진행 띠", status="todo", blocked_by=["DV-581"]),
                          "trace": "/:LEADER-581"},
                         {**_ticket("LEADER-583", "/Leader", "세션 목록 검색 넓히기", status="todo", blocked_by=["UP-14"]),
                          "trace": "/:LEADER-583"},
                         # 진행 띠 실제 모양(LEADER-587): DV-585가 다른 지시(LEADER-578)의 DV-577 머지를 기다림 · DV-586 처리 중
                         {**_ticket("LEADER-585", "/Leader", "공통 목록·여백 체계 바로잡기", status="todo", blocked_by=["DV-585"]),
                          "trace": "/:LEADER-583"},
                         {**_ticket("LEADER-586", "/Leader", "세션 목록 '진행 중' 아이콘을 돌아가는 원형 스피너로 바꾸기",
                                    status="todo", blocked_by=["DV-586"]), "trace": "/:LEADER-583"}]),
        _module("/AR", "설계", todo=[_ticket("AR-7", "/AR", "알림 화면 설계안", status="todo")]),
        _module("/AU", "감사", paused={"by": "@up", "reason": "점검 기간이라 잠시 멈춤", "at": "x"}),
        _module("/DV", "구축", doing=[
            _ticket("DV-77", "/DV", "화면 스냅샷 스크립트", progress="Gradle 테스트 실행 중"),
            _ticket("DV-78", "/DV", "체크리스트 정렬 고치기", progress="서버 테스트 통과, PR 여는 중"),
            {**_ticket("DV-581", "/DV", "그리핀 입력창 위 진행 띠", progress="서버 테스트 통과, 화면 스냅샷 찍는 중"),
             "trace": "/:LEADER-581"},
            {**_ticket("DV-577", "/DV", "그리핀 세션 목록 찾기가 대화 내용까지", progress="PR #364 rebase 뒤 시험 다시 돌리는 중"),
             "trace": "/:LEADER-578"},
            {**_ticket("DV-586", "/DV", "세션 목록 스피너", progress="작업본 준비·세션 목록 상태 아이콘 찾는 중"),
             "trace": "/:LEADER-583"},
        ], blocked=[_ticket("DV-70", "/DV", "알림 권한 안내", status="todo", blocked_by=["UP-12"]),
                    {**_ticket("DV-585", "/DV", "공통 목록 줄 부품·여백 토큰", status="todo", blocked_by=["DV-577"],
                               progress="PR #364(공통 목록 부품을 고치는 중) 머지 대기 후 시작"), "trace": "/:LEADER-583"}]),
        _module("/IssueWatcher", "issue 감시"),
        _module("/UX", "화면 점검", doing=[_ticket("UX-9", "/UX", "tf 화면 배치 점검", progress="화면 10개 중 4개 봄")]),
    ],
    "inbox": [
        _inbox("UP-10", "decision", "알림 화면을 새로 만들까요?",
               ["A: 작게 (추천)", "B: 크게", "C: 지금대로", "기각", "보류", "다른 방향"], "P1"),
        _inbox("UP-11", "report", "Android 0.1.7 배포를 마쳤어요", ["확인"]),
        _inbox("UP-12", "decision", "알림 권한을 처음 켤 때 안내를 띄울까요?", ["채택", "기각", "보류"]),
        _inbox("UP-13", "report", "서버 반영을 마쳤어요(체크리스트 정렬)", ["확인"]),
        {**_inbox("UP-14", "decision", "머지 요청: PR #371 — 검색 색인 표를 새로 만들어요", ["채택", "기각", "보류"]),
         "trace": "/:LEADER-583"},
    ],
    # 내 지시 진행(issue #139): 블로커가 일하는 중 · 내 답 기다림 · 3시간째 그대로 · 끝남
    "mine": [
        {**_ticket("LEADER-131", "/Leader", "체크리스트 정렬을 고쳐 줘", status="todo", blocked_by=["DV-78"]),
         "from": "@outer", "created_at": time.time() - 900, "updated_at": time.time() - 300},
        {**_ticket("LEADER-130", "/Leader", "알림 권한 안내를 넣어 줘", status="todo", blocked_by=["DV-70"]),
         "from": "@outer", "created_at": time.time() - 3600, "updated_at": time.time() - 1800},
        {**_ticket("LEADER-128", "/Leader", "사진 올리기가 느려", status="todo"),
         "from": "@outer", "created_at": time.time() - 4 * 3600, "updated_at": time.time() - 3 * 3600},
        {**_ticket("LEADER-125", "/Leader", "Android 앱 배포해 줘", status="done"),
         "from": "@outer", "created_at": time.time() - 86400, "updated_at": time.time() - 80000},
    ],
    # Claude 사용량 두 줄(LEADER-402, 쓴 % — LEADER-916): 5시간 세션 주의(66% 사용) · 이번 주 여유(30% 사용)
    "claude_quota": {"windows": [
        {"type": "five_hour", "status": "allowed", "utilization": 0.66, "resets_at": time.time() + 2 * 3600, "at": time.time() - 120},
        {"type": "seven_day", "status": "allowed", "utilization": 0.3, "resets_at": time.time() + 4 * 86400, "at": time.time() - 120},
    ], "limited_until": None},
}
SHOW_FULL = {
    **SHOW,
    "title": "알림 화면을 새로 만들까요?",
    # 실제 집주인 결정 모양(moonlet #220): 본문 8블록 넘게 + data.options 3개 + 첨부 3개
    "body": ("체크리스트가 바뀐 걸 알리는 화면을 새로 만들지 정해 주세요.\n\n## 배경\n가족이 체크리스트가 바뀐 걸 늦게 알아요.\n\n"
             "## 지금\n- 바뀌어도 알림이 없어요\n- 앱을 열어야 알아요\n\n## 선택지\n"
             "| 선택지 | 무엇이 달라지나 |\n|---|---|\n| A | 바뀐 항목만 알림 |\n| B | 알림 설정 화면까지 |\n| C | 그대로 |\n\n"
             "## 추천\nA — 가장 작게 지금 문제를 풀어요.\n\n## 영향\n- 서버만 바뀌어요\n\n## 확인\n- 이용 기록 10-28~11-03"),
    "data": {"options": [{"id": "A", "label": "작게", "effect": "바뀐 항목만 알림 · 이번 주 안", "recommended": True},
                         {"id": "B", "label": "크게", "effect": "알림 설정 화면까지 · 2주"},
                         {"id": "C", "label": "지금대로", "effect": "바뀌는 것 없음"}]},
    "attachments": [{"hash": "sha256:" + c * 64, "name": n, "size": 4096, "mime": "text/html"}
                    for c, n in (("c", "UX-65-tf-ticket-1.html"), ("d", "UX-65-tf-ticket-2.html"), ("e", "근거-표.html"))],
    "from_addr": "@outer", "status": "doing",
    # 블로커는 진행 스레드에 걸린 시각으로 끼고(UX-19는 엔진 기록 자리에, DV-9는 기록이 없어 맨 끝), 취소·로그는 맨 아래
    "blockers": [{"blocker_id": "UX-19", "resolved_at": 1793326011.5, "outcome": "done"},
                 {"blocker_id": "DV-9", "resolved_at": None, "outcome": None}],
    "thread": [{"seq": 1, "at": 1793325600.0, "author": "/Leader", "type": "note", "text": "UX 점검에서 나온 제안이에요."},
               {"seq": 2, "at": 1793325623.2, "author": "@engine", "type": "system",
                "text": "블로커 UX-19가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"},
               {"seq": 3, "at": 1793326100.0, "author": "@engine", "type": "error", "text": "실행 실패"}],
}


# 사람이 PDF를 붙여 보낸 지시와 그 스레드(LEADER-469): 엔진 기록 · 모듈 진행·노트 · 사람 글 · 여러 줄 노트
_NOW = time.time()
SHOW_CHAT = {
    "id": "LEADER-470", "from_addr": "@outer", "to_addr": "/Leader", "kind": "directive", "priority": "P2", "status": "doing",
    "title": "11월 견적서 PDF 보고 체크리스트에 할 일로 넣어 줘",
    "body": "11월 견적서 PDF 보고 체크리스트에 할 일로 넣어 줘", "data": {}, "result": None, "run_id": "R-4080",
    "progress": "견적서 항목 정리 중", "progress_at": _NOW - 60, "created_at": _NOW - 1800, "blockers": [],
    "attachments": [{"hash": "sha256:" + "9" * 64, "name": "견적서 11월.pdf", "size": 245_760, "mime": "application/pdf"},
                    {"hash": "sha256:" + "8" * 64, "name": "현장 사진.zip", "size": 3_407_872, "mime": "application/zip"}],
    "thread": [
        {"seq": 1, "at": _NOW - 1790, "author": "@engine", "type": "system", "text": "/Leader가 꺼냄(todo → doing) — 실행 R-4080 시작"},
        {"seq": 2, "at": _NOW - 1700, "author": "/Leader", "type": "progress", "text": "PDF 읽는 중"},
        {"seq": 3, "at": _NOW - 1500, "author": "/Leader", "type": "note",
         "text": "견적서에 항목이 12개 있어요.\n\n- 자재 7개\n- 인건비 3개\n- 기타 2개\n\n체크리스트에는 자재만 넣을까요?"},
        {"seq": 4, "at": _NOW - 1200, "author": "@outer", "via": "moonlet", "type": "note", "text": "응 자재만 넣어 줘"},
        {"seq": 5, "at": _NOW - 900, "author": "/Leader", "type": "note", "text": "알겠어요. 자재 7개를 할 일로 넣을게요."},
        {"seq": 6, "at": _NOW - 60, "author": "@outer", "via": "moonlet", "type": "note", "text": "고마워"},
    ],
}

# 사람이 "스레드 정렬 이상해"라고 보낸 화면(LEADER-492, LEADER-491 모양): 엔진 줄 둘 · 기다리는 티켓 · 리더 글,
# 위에 동작 링크 넷(이 지시를 낸 대화 — TF_LINKS의 LEADER-120 · 그리핀에서 이어 얘기하기 · 로그 · 지시 취소)
SHOW_THREAD = {
    "id": "LEADER-120", "from_addr": "@outer", "to_addr": "/Leader", "kind": "directive", "priority": "P2", "status": "todo",
    "title": "그리핀 대화 화면을 Claude 앱 수준으로 다듬어 줘", "body": "그리핀 대화 화면을 Claude 앱 수준으로 다듬어 줘",
    "data": {}, "result": None, "run_id": "R-4244", "created_at": _NOW - 700, "attachments": [],
    "blockers": [{"blocker_id": "DV-9", "resolved_at": None, "outcome": None}],
    "thread": [
        {"seq": 1, "at": _NOW - 690, "author": "@engine", "type": "system", "text": "사람(사람)이 그리핀 세션 21 경유로 처리: send"},
        {"seq": 2, "at": _NOW - 680, "author": "@engine", "type": "system", "text": "/Leader가 꺼냄(todo → doing) — 실행 R-4244 시작"},
        {"seq": 3, "at": _NOW - 620, "author": "@engine", "type": "system",
         "text": "블로커 DV-9가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"},
        {"seq": 4, "at": _NOW - 600, "author": "/Leader", "type": "note",
         "text": "DV-9(build)로 그대로 넘김. 결과가 곧 답이에요. 배포는 층 규칙 2절 상시 승인이라 따로 묻지 않아요."},
    ],
}


# 하위 티켓을 기다리는 지시(LEADER-583): LEADER-578은 progress 없이 note만 남겨 '지금 하는 일' 카드가 자동 문구로,
# LEADER-580은 리더가 progress를 남겨 그 글로. 첫 화면에 카드가 보이게 스레드는 짧게
SHOW_WAITING = {
    "id": "LEADER-578", "from_addr": "/AU", "to_addr": "/Leader", "kind": "directive", "priority": "P2", "status": "todo",
    "title": "검색 버튼을 눌러 검색창이 펼쳐지고 키보드가 올라올 때 애니메이션 넣기",
    "body": "검색 버튼을 눌러 검색창이 펼쳐지고 키보드가 올라올 때 애니메이션 넣기",
    "data": {}, "result": None, "run_id": None, "progress": None, "progress_at": None, "created_at": _NOW - 900, "attachments": [],
    "blockers": [{"blocker_id": "DV-9", "resolved_at": None, "outcome": None}],
    "thread": [{"seq": 1, "at": _NOW - 600, "author": "/Leader", "type": "note", "text": "DV-9로 넘겼어요. 결과가 오면 알려 드릴게요."}],
}
SHOW_WAITING_PROGRESS = {**SHOW_WAITING, "id": "LEADER-580", "title": "그리핀 세션 목록 검색이 대화 내용까지 찾게 하기",
                         "body": "그리핀 세션 목록 검색이 대화 내용까지 찾게 하기",
                         "progress": "DV-9 결과 기다리는 중", "progress_at": _NOW - 300}

# 집주인이 리디자인을 요청한 화면(LEADER-894·902) 실제 모양: LEADER-849가 DV-1036을 기다리고, DV-1036은 자동 대기
# AW-181(`await: bash …`)을 기다린다 → 상태 카드에 이 티켓 → DV-1036 → 지금 여기(AW-181) 세 단계. 이 장면들만 쓰는 board(AWAIT_BOARD)
SHOW_AWAIT = {
    "id": "LEADER-849", "from_addr": "/DV", "to_addr": "/Leader", "kind": "report", "priority": "P2", "status": "todo",
    "title": "#592 남은 일: 실제 기기에서 푸시 도착·표시·깨움 횟수 확인 못 함",
    "body": "#592(푸시 묶기)를 머지·배포했지만 실제 기기에서 푸시가 오는지·보이는지·몇 번 깨우는지는 확인하지 못했어요.\n\n"
            "## 남은 일\n- 배포 뒤 서버 기록으로 종류별 도착(ack 비율·지연)을 전후 비교",
    "data": {}, "result": None, "run_id": None, "progress": None, "progress_at": None, "created_at": _NOW - 23 * 3600,
    "attachments": [], "blockers": [{"blocker_id": "DV-1036", "resolved_at": None, "outcome": None}],
    "thread": [
        {"seq": 1, "at": _NOW - 22 * 3600, "author": "@engine", "type": "system", "text": "/Leader가 꺼냄(todo → doing) — 실행 R-9300 시작"},
        {"seq": 2, "at": _NOW - 22 * 3600 + 60, "author": "/Leader", "type": "note", "text": "DV-1036으로 배포 뒤 서버 기록 비교를 맡겼어요."},
        {"seq": 3, "at": _NOW - 22 * 3600 + 90, "author": "@engine", "type": "system",
         "text": "블로커 DV-1036가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"},
    ],
}
SHOW_DV1036 = {**SHOW_AWAIT, "id": "DV-1036", "from_addr": "/Leader", "to_addr": "/DV", "kind": "ops",
               "title": "PR #661이 실린 Android 배포 뒤, 푸시 종류별 도착(ack 비율·지연)을 서버 기록으로 전후 비교",
               "blockers": [{"blocker_id": "AW-181", "resolved_at": None, "outcome": None}]}
SHOW_UX234 = {**SHOW_AWAIT, "id": "UX-234", "from_addr": "/Leader", "to_addr": "/UX", "kind": "ui-design", "status": "doing",
              "title": "tf 티켓 상세 화면을 상태·기다리는 티켓·내용이 한눈에 구분되게 다시 설계", "blockers": []}
# 블로커 둘(DV-1036 대기 · UX-234 처리 중) — 처리 중인 UX-234 길을 잇고 DV-1036은 '다른 갈래'
SHOW_TWO_BLOCKERS = {**SHOW_AWAIT, "id": "LEADER-850",
                     "blockers": [*SHOW_AWAIT["blockers"], {"blocker_id": "UX-234", "resolved_at": None, "outcome": None}]}
# 끝난 티켓: 상태 카드 '완료 · N분 전에 끝났어요' 바로 아래 '결과'
SHOW_DONE = {**SHOW_AWAIT, "id": "LEADER-851", "status": "done", "updated_at": _NOW - 40 * 60,
             "result": "서버 기록으로 전후를 비교했어요.\n\n| 종류 | 전 ack | 뒤 ack |\n|---|---|---|\n| 메시지 | 91% | 97% |\n| 질문 | 88% | 96% |",
             "blockers": [{"blocker_id": "DV-1036", "resolved_at": _NOW - 50 * 60, "outcome": "done"}]}


# 긴 사슬(LEADER-902, 5단계 → 가운데 접힘): LEADER-852 → DV-1040 → AR-30 → DV-1041 → AW-190(자동 대기)
SHOW_LONG = {**SHOW_AWAIT, "id": "LEADER-852", "title": "그리핀 대화 목록을 tf 모듈별로 나눠 보이기",
             "body": "그리핀 대화 목록을 tf 모듈별로 나눠 보이기", "progress": "DV-1040 결과 기다리는 중", "progress_at": _NOW - 3 * 3600,
             "blockers": [{"blocker_id": "DV-1040", "resolved_at": None, "outcome": None}]}
# 블로커 없는 대기: 리더 차례를 기다림
SHOW_IDLE = {**SHOW_AWAIT, "id": "LEADER-853", "title": "주간 사용 기록 요약 보내기", "body": "주간 사용 기록 요약 보내기", "blockers": []}


def _with(modules, addr, col, *tickets):
    if not any(m["address"] == addr for m in modules):  # 모듈이 없는 board(시험 서버 BAND_BOARD)에는 새로
        modules = [*modules, _module(addr, CHAIN_SUMMARIES.get(addr, addr.lstrip("/")))]
    return [{**m, col: [*m[col], *tickets]} if m["address"] == addr else m for m in modules]


def _chain_ticket(tid, to, title, status="todo", blocked_by=(), **extra):
    return {**_ticket(tid, to, title, status=status, blocked_by=blocked_by), "trace": "/:IW-1", **extra}


CHAIN_SUMMARIES = {"/Leader": "창구", "/DV": "구축", "/UX": "화면", "/AR": "설계"}
# (모듈, 열, 티켓) — 상태 카드 사슬 장면들(LEADER-894·902). 시험 서버(scripts/android-shot-server.py)도 같은 것을 쓴다
CHAIN_TICKETS = [
    ("/Leader", "blocked", _chain_ticket("LEADER-849", "/Leader", SHOW_AWAIT["title"], blocked_by=["DV-1036"])),
    ("/Leader", "blocked", _chain_ticket("LEADER-850", "/Leader", SHOW_AWAIT["title"], blocked_by=["DV-1036", "UX-234"])),
    ("/Leader", "blocked", _chain_ticket("LEADER-852", "/Leader", SHOW_LONG["title"], blocked_by=["DV-1040"])),
    ("/Leader", "todo", _chain_ticket("LEADER-853", "/Leader", SHOW_IDLE["title"])),
    ("/DV", "blocked", _chain_ticket("DV-1036", "/DV", SHOW_DV1036["title"], blocked_by=["AW-181"])),
    # 자동 대기 티켓(받는 이 @await)은 실제 board에서 받은 모듈(DV) 열에 함께 온다고 보고, 33분 전에 다시 시작한 모양
    ("/DV", "doing", _chain_ticket("AW-181", "@await", "await: bash work/dv1036-wait.sh 48", status="doing", updated_at=_NOW - 33 * 60)),
    ("/UX", "doing", _chain_ticket("UX-234", "/UX", SHOW_UX234["title"], status="doing", progress="시안 그리는 중",
                                   progress_at=_NOW - 5 * 60)),
    ("/DV", "blocked", _chain_ticket("DV-1040", "/DV", "그리핀 대화 목록 화면에 모듈별 묶음 넣기", blocked_by=["AR-30"])),
    ("/AR", "blocked", _chain_ticket("AR-30", "/AR", "대화 목록을 모듈별로 나누는 서버 자료 설계", blocked_by=["DV-1041"])),
    ("/DV", "blocked", _chain_ticket("DV-1041", "/DV", "엔진 대화 기록에 모듈 주소 칸 더하기 — 시험 끝나길 기다림", blocked_by=["AW-190"])),
    ("/DV", "doing", _chain_ticket("AW-190", "@await", "await: bash work/dv1041-wait.sh", status="doing", updated_at=_NOW - 12 * 60)),
]
CHAIN_SHOWS = {"LEADER-849": SHOW_AWAIT, "LEADER-850": SHOW_TWO_BLOCKERS, "LEADER-851": SHOW_DONE, "LEADER-852": SHOW_LONG,
               "LEADER-853": SHOW_IDLE, "DV-1036": SHOW_DV1036, "UX-234": SHOW_UX234}


def with_chains(modules):
    for addr, col, t in CHAIN_TICKETS:
        modules = _with(modules, addr, col, t)
    return modules


AWAIT_BOARD = {**BOARD_FULL, "modules": with_chains(BOARD_FULL["modules"])}
SCENE_BOARDS = {name: AWAIT_BOARD for name in ("tf-ticket-await", "tf-ticket-two-blockers", "tf-ticket-long-chain", "tf-ticket-idle")}
# 사용량 한도 멈춤(LEADER-879): 차례인 /AR이 일시 실패로 쉬는 중 + 한도가 2시간 뒤 풀림 → AR-7 흐름에 '사용량 한도에 걸려 못 해요' 줄
LIMIT_BOARD = {**BOARD_FULL,
               "modules": [{**m, "backoff_until": "2099-01-01T00:00:00+0900"} if m["address"] == "/AR" else m for m in BOARD_FULL["modules"]],
               "claude_quota": {**BOARD_FULL["claude_quota"], "limited_until": time.time() + 2 * 3600}}
SCENE_BOARDS["tf-node-limit"] = LIMIT_BOARD
# 멈춤 이유 줄 장면마다 그 줄에 나와야 할 글(test_snapshot_screens_render가 본다)
STALL_LINES = {"tf-node-login-out": tf_mod.LOGIN_STALL, "tf-node-limit": "사용량 한도에 걸려 못 해요"}

# 그리핀 대화에서 답한 결정(AR-32 결정 카드의 "답함" 줄)
SHOW_ANSWERED = {**SHOW_FULL, "id": "UP-9", "title": "알림 묶기 방식", "status": "done", "result": "채택 — 같은 종류는 묶어 주세요"}


@contextlib.contextmanager
def usage_fakes(logged_in: bool, token: str | None = None):
    """AI 사용량 장면의 한도·버전(진짜 CLI·토큰 대신). 값은 지시 LEADER-895·897의 이 맥 실제 값(2026-11-18).
    token(UX-387): "none" = 토큰 파일 없음 · "wait" = 없음 + 토큰 만들기 승인 대기 중."""
    now = time.time()
    state = (claude_token.MISSING, None) if token else (claude_token.PRESENT, now - 10 * 86400)
    flow = SimpleNamespace(url="https://claude.ai/oauth/authorize?snapshot", expires_at=now + 600) if token == "wait" else None
    claude_lines = claude_quota.quota_lines([], now=now, usage={
        "five_hour": {"utilization": 0.37, "resets_at": now + 2 * 3600 + 13 * 60 + 30, "at": now},
        "seven_day": {"utilization": 0.50, "resets_at": now + 2 * 86400 + 19 * 3600 + 30, "at": now}})
    versions = {"claude": ("2.1.281", "2.1.326"), "codex": ("0.166.0", "0.169.1"), "kimi": ("2.5.2", "2.6.3"),
                "opencode": ("1.19.5", "1.19.6"), "grok": ("1.0.50", None)}

    def version(c):
        cur, new = versions[c.key]
        state = "unknown" if new is None else "new" if new != cur else "latest"
        failed = None if logged_in or c.key != "grok" else "Checking for updates...\nerror: could not reach update server"
        return {"key": c.key, "name": c.name, "current": cur, "latest": new, "state": state, "failed": failed}
    with mock.patch.object(claude_quota, "read_quota", lambda settings, cli: claude_lines), \
            mock.patch.object(ClaudeLoginManager, "status_now", lambda self: ClaudeStatus(logged_in)), \
            mock.patch.object(agent_usage, "codex", lambda: agent_usage.quota([
                agent_usage.window("5시간 세션", 0, now + 4 * 3600 + 51 * 60 + 30),
                agent_usage.window("이번 주", 64, now + 5 * 86400 + 2 * 3600 + 30)])), \
            mock.patch.object(agent_usage, "kimi", lambda: agent_usage.quota(fail=agent_usage.LOGIN)), \
            mock.patch.object(agent_usage, "version", version), \
            mock.patch.object(claude_token, "file_state", lambda path: state), \
            mock.patch.object(ClaudeLoginManager, "pending_of", lambda self, kind: flow if kind == "setup-token" else None):
        # 자동 실행 토큰은 기본 두 장면에서 '있음'(UX-386) — 로그아웃 장면은 "터미널 로그인 만료" 문구를 보인다
        agent_usage.forget()
        yield


NODE_SCENES = {"tf-paused": "paused", "tf-node-paused": "paused", "tf-resume-failed": "failed", "tf-resuming": "resuming",
               "tf-node-login-out": "login_out"}


@contextlib.contextmanager
def node_scene(bin_dir, kind: str | None):
    """이 장면만 첫 노드(tftf:/)를 멈춤·켜는 중·실패로 — 노드 목록 state(엔진이 쓰는 값)와 서버가 기억하는 값을 바꿨다 되돌린다."""
    if kind is None:
        yield
        return
    nodes = bin_dir.parent / "nodes.toml"
    kept = nodes.read_text()
    first, rest = kept.split("\n\n", 1)  # 첫 블록 = tftf:/ (ui_fixtures.env)
    if kind in ("paused", "failed"):
        nodes.write_text(first.replace('state = "running"', 'state = "paused"') + "\n\n" + rest)
    if kind == "failed":
        tf_mod.RESUME_FAILED["tftf:/"] = "tf가 제때 응답하지 않았어요"
    if kind == "resuming":
        tf_mod.RESUMING["tftf:/"] = time.time()
    if kind == "login_out":  # Claude 로그인 끊김 알림을 보낸 노드(UP-378 B) — 엔진은 그대로 떠 있다
        tf_mod.LOGIN_OUT["tftf:/"] = {"node": "tftf:/"}
    try:
        yield
    finally:
        nodes.write_text(kept)
        tf_mod.RESUME_FAILED.pop("tftf:/", None)
        tf_mod.RESUMING.pop("tftf:/", None)
        tf_mod.LOGIN_OUT.pop("tftf:/", None)


def _post(client, headers, route, params, ui=UI):
    return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | ui)


# 알파가 네이티브 목록으로 그리는 route(앱 chatListParams) — 데이터는 GET /api/cc/list, 앱 ChatSnapshotTest가 griffin/list/에서 그린다
# v는 지금 앱이 싣는 값(Griffin.kt LIST_VERSION·NEW_VERSION)과 같게 — 옛 v면 새 모양(최근 대화 [+ 새 대화]·레포 줄)이 그림에 안 나온다(DV-915)
NATIVE_LISTS = ("admin.cc", "admin.cc/repo", "admin.cc/archive")


def render_snapshots(env, ui=UI, natives: dict | None = None):
    """시험 데이터를 채우고 SNAPSHOTS의 화면을 차례로 그린다 → (이름, 응답) 목록. test_ui_design_tokens.py도 쓴다.
    natives가 있으면 그리핀 대화 장면마다 같은 순간의 네이티브 화면 데이터(GET /api/cc/sessions/{s}, LEADER-704)도 담는다 —
    앱 시험이 SDUI 그림과 네이티브 그림을 같은 데이터로 나란히 그린다."""
    client, bin_dir = env
    client.app.state.cc = FakeEngine()
    # 대기 중 세션에 쌓인 대기 말풍선 셋 — 짧은 글 · 긴 글 · 첨부(LEADER-689: 겹치지 않고 대화 끝에 다 보이는지)
    client.app.state.cc.waiting[5] = {"items": [
        {"id": 1, "text": "그리고 썸네일은 정사각형으로 잘라 줘", "files": []},
        {"id": 2, "text": "그래서 Leader에게 일반 티켓을 하나 보내 달라는 거야. 그리핀 연동만 Moonlet 전용인 건 이상한데, "
                          "root level의 tf는 어디서든 부를 수 있으니 거기로 보내면 될 것 같아. 안 되면 이유를 알려 줘.", "files": []},
        {"id": 3, "text": "이 사진도 참고해", "files": ["thumb.png"]}], "now": True}
    client.app.state.settings.cc_tf_node = "tftf:/"  # 그리핀이 잇는 tf = 시험 tf(번호 링크·'이 지시를 낸 대화', AR-32)
    fake_tf = {"board": BOARD_FULL, "show": SHOW_FULL, "shows": {
        "LEADER-470": SHOW_CHAT, "LEADER-120": SHOW_THREAD, "UP-9": SHOW_ANSWERED,
        "LEADER-578": SHOW_WAITING, "LEADER-580": SHOW_WAITING_PROGRESS, **CHAIN_SHOWS}, "rules": MODULE_RULES,
        # 인스턴스 멈춤 장면(NODE_SCENES)이 읽는 멈춘 시각 — 엔진 `ticket summary` 꼴(3시간 전, "+0900")
        "summary": {"paused": {"by": "@outer", "reason": "[moonlet · owner] ",
                               "at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - 3 * 3600))}}}
    (bin_dir / "data.json").write_text(json.dumps(fake_tf, ensure_ascii=False))
    owner = login(client, OWNER)
    fill_module(client, owner, bin_dir)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    for text in CHECKLIST:
        action(client, owner, "checklist", "add", form={"text": text})
    family_id = next(u["id"] for u in client.get("/api/admin/members", headers=owner).json() if u["email"] == FAMILY)
    async def notify(title):  # 앱 안 알림(앱 소식 — 사람끼리 보내기는 없다, UP-90)
        client.app.state.messenger.send(family_id, title=title, body="내용", kind="app_update")

    for title in ("Moonlet 업데이트", "새 버전이 있어요"):
        client.portal.call(notify, title)
    page = _post(client, owner, "checklist", {}).json()
    item = next(n["action"]["params"]["id"] for n in walk(page) if n.get("type") == "list_item")
    studio_ids = fill_studio(client, owner, family, family_id)
    news_owner = next(u["id"] for u in client.get("/api/admin/members", headers=owner).json() if u["email"] == OWNER)
    news = fill_news(client.app.state.db, news_owner)
    fill_history(client.app.state.db, news_owner)
    for issue in news["issues"][2:4]:  # 저장한 기사 두 개
        action(client, owner, "news", "like", args={"issue": issue, "liked": True})
    studio_ids["news-issue"] = str(news["issues"][0])  # 기사 상세 장면의 기사(해외 — 원제 있음)
    client.app.state.release_queue = WaitingQueue()
    client.app.state.rc = RemoteFake(client.app.state.rc)  # 원격 조종 기기 3대·기록(#745)
    client.app.state.files = FilesFake(client.app.state.files)  # 파일 기록 2건(#767)
    store =ReleaseStore(client.app.state.settings.releases_dir)
    # 줄에서는 두 줄로 잘리는 긴 문구 — 버전 상세(LEADER-752)에서 전문이 보이는지 본다
    note = ("화면을 벗어나 취소된 요청이 네트워크 오류로 잘못 표시되던 문제를 고쳤어요. 그리핀 대화창에서 긴 답을 내려 읽을 때 "
            "입력창이 답을 가리지 않게 했고, 할 일 목록에서 끝낸 항목을 한 번에 지울 수 있어요. 배포 상태에서 버전 줄을 누르면 "
            "그 버전에서 바뀐 것을 끝까지 읽을 수 있어요.")
    # 0.1.35는 문구 없이 — 업데이트 기록에는 안 나오고 배포 상태의 '이 기기' 이름으로만 쓴다
    for platform, code, name, notes in (("android", 36, "0.1.35", ""), ("android", 37, "0.1.36", note), ("desktop", 38, "1.0.37", note),
                                        ("windows", 38, "1.0.37", note)):
        apk = bin_dir / f"{platform}.bin"
        apk.write_bytes(b"x")
        store.publish(platform, apk, version_code=code, version_name=name, notes=notes)
    # 버전 상세의 들어간 변경(LEADER-970): Android 0.1.36은 게시 때 기록(360dp에서 세 줄 넘는 실제 머지 제목 포함),
    # 데스크톱 1.0.37은 기록 없음
    store.record_changes("android", 37, "0.1.36", "c" * 40, [
        {"sha": "d" * 40, "subject": "새 메뉴 '파일'(파일 탐색기) 클라이언트 — 기기 파일 명령과 파일 화면(AR-51·안 B) (#748)", "merged_at": 300.0},
        {"sha": "e" * 40, "subject": "노바·tf 모듈 대화가 그리핀 경로·주제를 빌리지 않게 서버가 공통 이름 chat/…을 보낸다"
                                     "(옛 이름은 계속 받음, LEADER-936 2단계) (#737)", "merged_at": 200.0},
        {"sha": "f" * 40, "subject": "노바 새 대화 앱 바에 [⋮] '이전 대화'를 둔다 — 보내기 전에도 지난 대화로(LEADER-952 · UX-253) (#740)",
         "merged_at": 100.0}])
    # 배포 상태(LEADER-551): Android는 다 나갔고, Mac은 대기, Windows는 마지막 배포가 실패
    store.set_status("windows", "failed", "1.0.38", "Windows 빌드 실패: https://github.com/vulpeszerda/moonlet/actions/runs/42230183841")
    # 비밀 토큰 저장소(임시 폴더, conftest): 앱에서 넣은 것 · 맥에서 넣은 것 · 짧은 값 · 운영 스크립트가 넣은 서버 값.
    # 긴 이름과 100자 넘는 설명(서버 값)도 하나씩 — 글자를 키워도 이름과 '서버가 씀'이 보이는지 본다(issue #892). 값은 모두 가짜
    for name, value, desc, actor in (("OPENAI_API_KEY", "fake-openai-000000a1b2", "이미지 생성 도구", OWNER),
                                     ("GITHUB_TOKEN", "fake-github-000000c3d4", "issue 감시 스크립트", "mac-cli"),
                                     ("WEATHER_API_KEY", "short", "홈 날씨 카드", OWNER),
                                     ("MOONLET_JWT_SECRET", "fake-jwt-secret-0000000000e5f6", "로그인 서명 키", "dvops:DV-559"),
                                     ("MOONLET_UPDATE_SIGNING_KEY", "fake-update-sign-0000000000a7b8", "데스크톱 업데이트 서명 열쇠", "release-signing"),
                                     ("MOONLET_REALCALC_API_KEY", "fake-realcalc-0000000000c9d0",
                                      "부동산 계산 화면이 공공 데이터 사이트에서 아파트 실거래가를 받아 올 때 쓰는 인증 열쇠. 하루 호출 한도가 있고 2년마다 "
                                      "사이트에서 다시 받아 여기에 넣어야 하며, 값이 틀리면 실거래가 칸만 비고 나머지 계산은 그대로 된다", "mac-cli")):
        secret_store.put(name, value, desc, actor)
    fill_calc(client, owner)
    owner_id = next(u["id"] for u in client.get("/api/admin/members", headers=owner).json() if u["email"] == OWNER)
    stock_ids, broker = fill_stock(client.app, owner_id)
    studio_ids |= stock_ids
    studio_ids |= fill_people(client.app, owner_id)
    studio_ids |= fill_cooking(client, owner, owner_id)
    studio_ids |= fill_home_re(client.app, owner_id)
    novels = bin_dir / "novels"
    studio_ids |= fill_novels(client.app.state.db, owner_id, novels)

    out = []
    previews = previews_fixture()
    for name, route, params in SNAPSHOTS:
        params = {k: item if v == ITEM else studio_ids.get(v, v) for k, v in params.items()}
        user = family if name.endswith(".family") else owner
        client.app.state.cc.off = name in ENGINE_OFF
        client.app.state.settings.novel_dir = str(bin_dir / "no-novels" if name == "novel-empty" else novels)
        client.app.state.cc.previews_ = [] if name == "preview-empty" else previews  # 미리보기 둘(빈 화면 장면만 없음)
        if route == "admin.cc/new" and "b" in params:  # 링크의 b는 첫 열 때만 — 앞 장면이 남긴 그 레포 초안을 지워야 그 에이전트로 그려진다
            cc_screen._DRAFTS.clear()
        if name in SCENE_BOARDS:  # 이 장면만 다른 board — 다른 tf 화면(흐름·모듈 목록)은 그대로 둔다
            kept = (bin_dir / "data.json").read_text()
            (bin_dir / "data.json").write_text(json.dumps({**json.loads(kept), "board": SCENE_BOARDS[name]}, ensure_ascii=False))
        with usage_fakes(logged_in=name != "admin-usage-logout", token={"admin-usage-token-none": "none", "admin-usage-token-wait": "wait"}.get(name)) if route == "admin.usage" else contextlib.nullcontext(), \
                node_scene(bin_dir, NODE_SCENES.get(name)), \
                news_ai_scene(client, NEWS_AI.get(name), news["failed"]), \
                stock_scene(client.app, name, stock_ids), \
                falling_scene(client.app, broker, name), \
                stock_ai_scene(client.app, name, owner_id), \
                people_scene(route, name), \
                home_re_scene(name), \
                morning_scene(client.app.state.settings, name in ("home.morning", "home.birthday")), \
                home_people_scene(name), \
                mock.patch.object(client.app.state.stock.phones, "phones", lambda *a: []) if name == "stock-order-nophone-pc" else contextlib.nullcontext(), \
                mock.patch.object(client.app.state.stock, "now_ms", lambda: STOCK_CLOSED_NOW) if name in STOCK_CLOSED else contextlib.nullcontext(), \
                mock.patch.object(client.app.state.stock, "registered_at", lambda u: None) if name == "stock-nokey" else contextlib.nullcontext(), \
                mock.patch.dict(broker.override, {"/api/v1/prices": lambda r: httpx.Response(500, json={})}) if name == "stock-alerts-noprice" else contextlib.nullcontext(), \
                mock.patch.object(client.app.state.stock, "trade_history", lambda u: (broker.trades + PNL_TRADES_BY_SCENE[name], True)) if name in PNL_TRADES_BY_SCENE else contextlib.nullcontext():
            broker.held = STOCK_HELD.get(name, HOLDINGS)
            broker.power["KRW"] = STOCK_POWER.get(name, "1240000")
            device = stock_device(name) if route.split("/")[0] == "stock" else DEVICE.get(name, {})
            out.append((name, _post(client, user | device, route, params, OLD_UI.get(name, ui))))
        if name in SCENE_BOARDS:
            (bin_dir / "data.json").write_text(kept)
        if natives is not None and route == "admin.cc/session":
            natives[name] = client.get(f"/api/cc/sessions/{params['s']}", headers=owner | ui).json()  # 앱은 모든 요청에 렌더러 번호를 싣는다
        if natives is not None and route in NATIVE_LISTS and (route != "admin.cc/repo" or params):
            where = {k: params[k] for k in ("r", "b") if k in params} | ({"archive": 1} if route == "admin.cc/archive" else {}) | {"v": cc_view.HOME_REPO_SHEET_VERSION}
            natives[f"list/{name}"] = client.get("/api/cc/list", params=where, headers=owner | ui).json()
            if route != "admin.cc/archive":  # 같은 장면을 새 앱 길로(DV-928): 저장소 데이터로 앱이 줄 글을 만든다 — 앱이 griffin/store/에서 같은 그림으로 그린다
                natives[f"store/{name}"] = {"now": time.time(), "params": {k: str(v) for k, v in where.items() if k in ("r", "b")},
                                            "state": client.get("/api/cc/state", headers=owner).json()}
        if natives is not None and route == "admin.cc/new":  # 새 세션(DV-804) — 데이터는 GET /api/cc/new, 앱이 griffin/new/에서 그린다
            natives[f"new/{name}"] = client.get("/api/cc/new", params=params | {"v": cc_view.NEW_REPO_LINE_VERSION}, headers=owner | ui).json()
            if "b" not in params:  # 같은 장면을 새 앱 길로(DV-924): 저장소 데이터 + 고른 레포 브랜치 칩 — 앱이 griffin/app/에서 그린다
                state = client.get("/api/cc/state", headers=owner).json()
                rid = params.get("r") or (state["repos"] or [{"id": None}])[0]["id"]
                natives[f"app/{name}"] = {"params": params, "state": state,
                                          "git": rid and client.get(f"/api/cc/repos/{rid}/git", headers=owner).json()}
        if natives is not None and route in cc_view.PAGES:  # 작은 화면(DV-804) — GET /api/cc/page, 앱이 griffin/page/에서 그린다
            natives[f"page/{name}"] = client.get("/api/cc/page", params={"route": route, **params}, headers=owner | ui).json() | {"route": route}
    client.app.state.cc.off = False
    if natives is not None:  # tf 모듈 대화(#571 3단계, UX-184 A-1·A-2·A-3) — tf 스택의 그리핀 화면: 목록 · 새 대화 · 대화(쉼·답하는 중)
        client.app.state.cc.scoped_ = list(TF_CHATS)
        tfp = {"scope": "tf_module", "target": TF_MODULE_TARGET}
        natives["list/tf-module-chat-list"] = client.get("/api/cc/list", params=tfp | {"v": cc_view.HOME_REPO_SHEET_VERSION}, headers=owner | ui).json()
        natives["new/tf-module-chat-new"] = client.get("/api/cc/new", params=tfp, headers=owner | ui).json()
        natives["tf-module-chat"] = client.get("/api/cc/sessions/32", headers=owner | ui).json()
        natives["tf-module-chat-running"] = client.get("/api/cc/sessions/31", headers=owner | ui).json()
        # 롤플레이 메뉴(UX 명세 DV-5532 8절): 목록 · 보관함 · 새 롤플레이 · 대화(롤플레이 글) — 그리핀 화면을 빌린 앱 화면
        client.app.state.cc.scoped_ = list(cc_fx.RP_CHATS)
        client.app.state.cc.repos_.append(cc_fx.RP_REPO)
        rpp = {"list": "roleplay"}
        natives["list/roleplay-list"] = client.get("/api/cc/list", params=rpp | {"v": cc_view.HOME_REPO_SHEET_VERSION}, headers=owner | ui).json()
        natives["list/roleplay-archive"] = client.get("/api/cc/list", params=rpp | {"archive": 1}, headers=owner | ui).json()
        natives["new/roleplay-new"] = client.get("/api/cc/new", params=rpp, headers=owner | ui).json()
        natives["roleplay-chat"] = client.get(f"/api/cc/sessions/{cc_fx.RP_PLAY['id']}", headers=owner | ui).json()
        client.app.state.cc.repos_.remove(cc_fx.RP_REPO)
        client.app.state.cc.scoped_ = []
    # admin-cc-queued에서 둘째 대기 글 [취소](LEADER-700): 남은 둘은 그대로, 거둔 글은 쓰던 글 뒤에 줄을 바꿔 입력창으로
    r = client.post("/api/ui/action", headers=owner | ui, json={"route": "admin.cc/session", "params": {"s": "5"},
                                                              "action": "cancel_waiting", "args": {"id": 2}, "form": {"msg": "쓰던 글"}})
    out.append(("admin-cc-queued-cancel", _Rendered(r)))
    return out


PEOPLE_TODAY = date(2026, 12, 14)  # 월요일 — 아버지 생신(음력 11.20)이 D-14


def fill_people(app, uid) -> dict[str, int]:
    """생일·기념일 장면 데이터(UX-424 시안 A1~A3의 사람들). 아버지 생신은 선물·초안을 만든 뒤(가짜 AI 답 — 실제 AI를 부르지 않음)."""
    from moonlet_server.people import gifts as people_gifts
    from moonlet_server.people import store as people_store
    people = [
        ("아버지", "아버지", "등산·막걸리", 100000, [("birthday", "생신", "lunar", 11, 20, 1960)]),
        ("아내", "배우자", "", None, [("anniversary", "결혼기념일", "solar", 1, 9, 2017), ("birthday", "생일", "solar", 4, 2, None)]),
        ("민수", "친구", "커피", 30000, [("birthday", "생일", "solar", 2, 3, None)]),
        ("어머니", "어머니", "꽃·정원", 100000, [("birthday", "생신", "lunar", 8, 15, 1963)]),
    ]
    ids = {}
    with app.state.db.open() as s:
        for name, rel, likes, budget, rows in people:
            out = people_store.save_person(s, uid, {
                "name": name, "relation": rel, "likes": likes, "budget_won": budget, "owner_said": "1",
                "dates": [dict(zip(("kind", "label", "calendar", "month", "day", "year"), r)) for r in rows]}, PEOPLE_TODAY)
            ids[name] = out["person"]["dates"][0]["id"]
        for t in ("아빠 생신 축하드려요! 건강하게 오래오래 산에 같이 다녀요 🙂", "엄마 오늘 고마웠어요~ 조심히 들어가세요",
                  "민수야 생일 축하한다 ㅋㅋ 조만간 커피 한잔하자", "여보 오늘 저녁 내가 할게! 일찍 와", "아버지 주말에 등산 가실 때 연락 주세요"):
            people_store.save_tone(s, uid, {"text": t, "owner_said": "1"})
        o = people_store.occ_of_date(s, uid, ids["아버지"], PEOPLE_TODAY)

        def ask(system, prompt):
            return {"gifts": [{"kind": "등산용 경량 패딩 조끼", "price_range": "7~10만원", "why": "주말 등산(취향)"},
                              {"kind": "전통주 선물 세트", "price_range": "5~8만원", "why": "막걸리를 즐기심(취향)"},
                              {"kind": "등산 스틱 한 쌍", "price_range": "4~7만원", "why": "산행 무릎 부담 줄이기(취향)"}],
                    "draft": "아빠, 생신 축하드려요! 올해도 건강하게 산에 같이 다녀요. 주말에 막걸리 한잔하러 갈게요 🙂"}
        people_gifts.make(s, uid, o, ask)
    return {"{people-father}": str(ids["아버지"]), "{people-minsu}": str(ids["민수"])}


@contextlib.contextmanager
def people_scene(route: str, name: str):
    """생일·기념일 장면: 오늘을 PEOPLE_TODAY로, people-empty는 빈 목록으로."""
    if route.split("/")[0] != "people":
        yield
        return
    from moonlet_server.people import store as people_store
    from moonlet_server.ui.screens import people as people_screen
    with mock.patch.object(people_screen, "_today", lambda: PEOPLE_TODAY), \
            (mock.patch.object(people_store, "people", lambda s, uid: []) if name == "people-empty" else contextlib.nullcontext()):
        yield


def fill_home_re(app, uid) -> dict[str, str]:
    """우리 집 부동산 장면(UX-462 시안 첫 화면의 두 곳): 거주 아파트 + 임대 중·팔 계획 있는 오피스텔. 세금은 가짜 API로 계산해 든다."""
    from moonlet_server.home_re import store as home_store
    from moonlet_server.people.dates import today_kst

    from test_home_re import fake_api
    with app.state.db.open() as s, fake_api():
        home_store.save_asset(s, uid, {"name": "반포 ○○아파트", "price": 120000, "acquired": "20180512", "use": "live"})
        office = home_store.save_asset(s, uid, {"name": "마포 ○○오피스텔", "price": 32000, "acquired": "20200310", "use": "rent",
                                                "deposit": 10000, "rent": 100, "sell_date": "20270315", "sell_price": 45000,
                                                "buy_price": 30000})
        home_store.save_household(s, uid, {"one_house": False, "age": 52})
        s.commit()
        home_store.recompute(s, uid, today_kst())
        fill_home_re_policies(s, uid)
        watch_id = fill_home_re_watch(s, uid)
        return {"{home_re-officetel}": str(office.id), "{home_re-watch}": str(watch_id)}


def fill_home_re_policies(s, uid) -> None:
    """3단계 '바뀐 정책'(DV-16925): 우리 집 세금을 바꾼 개정 4건 → 첫 화면은 3건 + '모두 보기', 긴 제목은 한 줄로 잘린다."""
    from moonlet_server.home_re.models import HomePolicy, HomePolicyCheck
    from moonlet_server.models import utcnow
    titles = ["1주택 종부세 기본공제 12억→13억 상향 개정안 국회 본회의 통과, 내년 고지분부터 적용", "다주택 양도세 중과 유예 1년 연장 시행령 공포",
              "생애최초 LTV 80% 유지·스트레스 DSR 3단계 시행", "재산세 공정시장가액비율 45%→43% 인하"]
    now = utcnow()
    for n, (title, after) in enumerate(zip(titles, (9_140_000, 10_010_000, 10_010_000, 9_880_000))):
        p = HomePolicy(issue_id=90_000 + n, change=True, title=title, url=f"https://www.mk.co.kr/news/realestate/{n}",
                       seen_at=now - timedelta(days=n * 3), judged_at=now)
        s.add(p)
        s.flush()
        s.add(HomePolicyCheck(policy_id=p.id, owner_user_id=uid, state="changed", before_won=10_000_000, after_won=after,
                              changed_at=now - timedelta(days=n * 3), checked_at=now))
    s.commit()


def fill_home_re_watch(s, uid) -> int:
    """4단계 관심 단지(DV-16926): 단지 둘, 앞 단지는 브리핑 3주(최근 주는 뉴스 3줄 + 링크 2개). 계산은 실제 API 응답(realcalc_resp), AI는 가짜."""
    from datetime import datetime as dt_, timedelta as td_

    from moonlet_server.home_re import watch as wl
    from moonlet_server.news.models import NewsArticle

    from test_home_re_watch import Asked, Calls
    jamsil = wl.save_watch(s, uid, {"name": "잠실 ○○아파트", "region": "서울 송파구", "area": "84", "price": 205000})
    wl.save_watch(s, uid, {"name": "광교 ○○자이", "region": "경기 수원시 영통구", "area": "59", "price": 98000})
    s.commit()
    mon = dt_(2026, 12, 14, 7, 31)
    for i, title in enumerate(("송파구 토지거래허가구역 1년 더 묶인다…잠실·삼성·대치·청담 재지정",
                               "잠실 ○○아파트 전용 84㎡ 20억3천만원 거래, 직전 최고가와 비슷")):
        s.add(NewsArticle(url=f"https://news.example/home-re/{i}", source="mk_realestate", perspective="real_estate", title=title,
                          summary="", fetched_at=mon - td_(days=1)))
    s.commit()
    ask = Asked({"lines": ["송파구 잠실·삼성·대치·청담 토지거래허가구역이 내년 말까지 1년 더 연장됐다",
                           "잠실 ○○아파트 전용 84㎡가 20억3천만원에 거래돼 직전 최고가와 비슷했다",
                           "송파구 전셋값은 4주째 올라 이번 주 0.12% 상승했다"], "used": [1, 2]})
    for weeks in (2, 1, 0):
        day = mon - td_(days=7 * weeks)
        wl.make(s, uid, jamsil, day, day.date(), ask, Calls())
    return jamsil.id


@contextlib.contextmanager
def home_re_scene(name: str):
    """home_re-empty: 대장을 빈 목록으로(빈 상태 장면).
    home_re-bigtax: 세금 줄을 622만·480만·98만·양도세 1억 2,500만으로(issue #1128 — 합계 '1억 3,700만원')."""
    from moonlet_server.home_re import store as home_store
    if name == "home_re-empty":
        with mock.patch.object(home_store, "assets", lambda s, uid: []):
            yield
        return
    if name != "home_re-bigtax":
        yield
        return
    real = home_store.household
    wons = {"holding": [6_220_000, 4_800_000], "houserent": [980_000], "transfer": [125_000_000]}

    class BigTax:
        def __init__(self, h):
            self._h = h
            lines, left = [], {k: list(v) for k, v in wons.items()}
            for ln in h.taxes["lines"]:
                kind = ln["calc"].split(":")[0]
                lines.append({**ln, "won": left[kind].pop(0)} if left.get(kind) else ln)
            self.taxes = {**h.taxes, "lines": lines}

        def __getattr__(self, key):
            return getattr(self._h, key)

    with mock.patch.object(home_store, "household", lambda s, uid: BigTax(real(s, uid))):
        yield


PEOPLE_SOON = PEOPLE_TODAY + timedelta(days=11)  # 아버지 생신(음력 11.20 → 12.28) D-3 — 홈 '오늘' 카드에 생일 줄이 나온다


@contextlib.contextmanager
def home_people_scene(name: str):
    """홈 생일 줄을 고정한 날로 계산한다(home_line은 진짜로 돈다 — 날만 고정): home.birthday는 PEOPLE_SOON(D-3, 줄이 나온다),
    나머지는 PEOPLE_TODAY(D-14, 줄이 없다). 시험 날이 아버지 생신 7일 안이면 home.morning에 생일 줄이 끼어 AI 줄이 1개로 줄었다(#1131)."""
    from moonlet_server.people import store as people_store
    real, day = people_store.home_line, PEOPLE_SOON if name == "home.birthday" else PEOPLE_TODAY
    with mock.patch.object(people_store, "home_line", lambda s, uid, today: real(s, uid, day)):
        yield


CALC_EXAMPLES = {  # 부동산계산기.com 문서 예시 요청(DV-1666)을 화면 폼 값으로(금액은 만원)
    "acquisition": {"how": "buy", "amount": "85000", "standardPrice": "62000", "own": "one", "realEstateType": "house",
                    "conArea": True, "firstOfLife": True, "areaType": "85"},
    "loan": {"amount": "30000", "rate": "4.2", "repayType": "pSame", "period": "360", "delay": "0", "adjust.0.serial": "24",
             "adjust.0.prerepayType": "part", "adjust.0.repayAmt": "1000", "adjust.0.newRate": "4.7"},
    # 보유세 물건 2개(UX-297 5절 calc-form-holding) — 계산 화면은 마지막 입력으로 채워진다
    "holding": {"property.0.amount": "120000", "property.0.cityArea": True, "property.1.amount": "45000",
                "property.1.cityArea": False, "oneHouse": False, "oldone": True, "age": "62", "longone": False},
}


def fill_calc(client, owner):
    """부동산 계산기 결과 장면: 예시 값으로 [계산하기](가짜 API — 실제 응답 파일)를 눌러 둔다."""
    from calc_fixtures import fake_realcalc

    with fake_realcalc():
        for slug, form in CALC_EXAMPLES.items():
            r = action(client, owner, "calc/form", "calc", params={"slug": slug}, form=form)
            assert r.json()["effects"][0]["type"] == "navigate", r.text


def calc_opened(page: dict) -> dict:
    """결과 화면의 접힌 열 표('360줄 펼쳐 보기')를 펼친 모습 — 펼친 줄 모양을 그림으로 본다."""
    def open_(n):
        if isinstance(n, dict) and n.get("type") == "disclosure" and n["title"].endswith("펼쳐 보기"):
            return n["fallback"]
        return n

    return {**page, "body": [open_(n) for n in page["body"]]}


# 모듈 상세 장면(LEADER-733): 실제 moonlet tf DV 홈의 글을 줄인 것
MODULE_RULES = """# [1] 이 층의 규칙 (rules.md — 이 층의 바깥이 정함)

## 0. 이 층은 무엇인가
- **Moonlet**: 집주인과 가족만 쓰는 개인 앱(서버 FastAPI + 클라이언트 Kotlin Multiplatform).

# [2] /DV의 R&R (CHARTER.md 등록본 — 모듈이 못 고침, 바꾸려면 Leader에 decision)

# DV의 R&R — 구축·운영, 등록 담당
승인된 설계를 모듈로 만들어 등록하고, 운영 이상에 대응한다.

# [3] /DV의 규칙 (RULES.md — 모듈이 직접 고침)

- 엔진이 반영을 거절하면 고쳐서 다시 밀어붙이지 않는다.

# [4] /DV의 목표 (GOALS.md — 모듈이 R&R 범위 안에서 직접 고침)

- 승인된 설치·반영은 받은 날 안에 끝낸다."""
MODULE_PLAYBOOK = """# DV 플레이북

## 나는 누구인가
나는 가족이 매일 쓰는 Moonlet을 고치고 올리는 운영 반장이다. 깨뜨리지 않는 것이 빨리 하는 것보다 먼저다.
- 근거(승인 티켓·상시 승인) 없이는 손대지 않는다. 엔진이 거절하면 우기지 않고 이유와 함께 멈춘다.
- 같은 일을 두 번 하면 스크립트로 만든다(`python3 bin/dvops.py …`).

## 받는 일
| 종류 | 끝 | 스킬 |
|---|---|---|
| moonlet-fix | PR·머지·반영·배포 끝 확인까지 | moonlet-fix |
| ops `release_app` | 바로 배포 | app-release |
"""


def fill_module(client, owner, bin_dir):
    inst = Path(client.app.state.settings.tf_nodes_file).parent / "tftf"
    home = inst / ".taskforce" / "homes" / "DV"
    # 엔진 `module show`(taskforce-engine#391·#432): DV는 모델 미지정 + 에이전트마다 고를 목록(이 층 실제 엔진이 낸 꼴 —
    # allowed_tools가 있어 grok·Codex·Kimi Code는 못 씀), AR은 옛 엔진의 목록 모르는 backend(choices: null — 보기만)
    data = json.loads((bin_dir / "data.json").read_text())
    models = {"engine-issue": "sonnet", "ops": "sonnet", "release-batch": "sonnet"}
    efforts = ["low", "medium", "high", "xhigh", "max"]
    tools_err = "{} 백엔드는 allowed_tools(명령 허용 목록)를 옮길 수 없어요 — agent.toml의 allowed_tools를 빼거나 claude·opencode를 써 주세요"
    backends = {
        "claude": {"models": [{"model": m, "efforts": None if m == "haiku" else efforts} for m in ("", "opus", "sonnet", "haiku")],
                   "efforts": efforts, "error": None},
        "grok": {"models": None, "efforts": None, "error": tools_err.format("grok")},
        "codex": {"models": None, "efforts": ["low", "medium", "high"], "error": tools_err.format("codex")},
        "opencode": {"models": None, "efforts": None, "error": None},
        "kimi": {"models": None, "efforts": None, "error": tools_err.format("kimi")},
    }
    data["modules"] = {
        "DV": {"module": "DV", "home": str(home), "agent": {"allowed_tools": ["Bash(tf:*)", "Read"], "models": models},
               "model_choices": {"backend": "claude", "choices": ["", "opus", "sonnet", "haiku"], "backends": backends}},
        "AR": {"module": "AR", "home": str(home), "agent": {"backend": "codex", "model": "gpt-5.5-codex", "effort": "high"},
               "model_choices": {"backend": "codex", "choices": None}},
    }
    # 전체 설정 미리보기(set-all --dry-run): Claude Code · 기본 · 기본으로 — 모델을 따로 정한 둘이 바뀌고, 스크립트 하나는 빠진다
    kept = [{"module": "DV", "kind": k, "backend": None, "model": "sonnet"} for k in models]
    data["set-all"] = {
        "dry_run": True, "applies": "바꾸지 않음(미리보기)",
        "changed": [{"module": "DV", "before": {"backend": None, "model": "opus", "effort": "high"},
                     "after": {"backend": None, "model": None, "effort": None}, "changed": True, "kept_by_kind": kept},
                    {"module": "AU", "before": {"backend": None, "model": "sonnet", "effort": None},
                     "after": {"backend": None, "model": None, "effort": None}, "changed": True, "kept_by_kind": []}],
        "unchanged": ["Leader", "AR", "UX"], "skipped": ["IssueWatcher"], "kept_by_kind": kept,
    }
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    for skill, desc in (("moonlet-fix", "Moonlet 소스를 고칠 때 — 개발 자리·worktree·테스트·PR·머지"),
                        ("app-release", "개발 티켓 끝내기 직전 '끝 확인', ops release_app")):
        (home / "skills" / skill).mkdir(parents=True)
        (home / "skills" / skill / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: {desc}\n---\n# 스킬 {skill}\n")
    (home / "module.toml").write_text(
        'id = "DV"\nsummary = "구축·운영 — 승인된 모듈을 설치·반영하고, 엔진 문제를 GitHub issue로 올린다"\n'
        '[run]\ncommand = ["python3", "-m", "taskforce.sdk.agent_module"]\nmode = "oneshot"\ntimeout = "2h"\nconcurrency = 7\n'
        + "".join(f'[[accepts]]\nkind = "{k}"\n' for k in ("build", "engine-issue", "ops", "moonlet-fix", "improve"))
        + '[[timers]]\nname = "release-batch"\ncron = "*/30 * * * *"\n[[timers]]\nname = "build-clean"\ncron = "15 * * * *"\n')
    (home / "agent.toml").write_text('allowed_tools = ["Bash(tf:*)", "Read"]\n[models]\nengine-issue = "sonnet"\nops = "sonnet"\n'
                                     'release-batch = "sonnet"\n')
    (home / "MODULE.md").write_text(MODULE_PLAYBOOK)


class _Rendered:
    """액션 결과의 render 화면을 화면 응답처럼(status_code·json) — 장면 목록에 섞는다."""

    def __init__(self, r):
        self.status_code, self.text = r.status_code, r.text
        self._screen = next((e["screen"] for e in r.json().get("effects", []) if e["type"] == "render"), None) if r.status_code == 200 else None

    def json(self):
        return self._screen


def fill_studio(client, owner, family, family_id) -> dict[str, str]:
    """가족이 만든 세트(장면 2개 × 4장, 숨긴 장·지운 장 하나씩, 만드는 중)와 앱 밖 비공개 세트, 입력 중인 폼(확인 화면)."""
    tool = client.studio_tool
    mine = make_set("20261030-210405-비-오는-밤-코기", images=4, scenes=2, track="sfw", requested_by=f"moonlet:{family_id}",
                    title="비 오는 밤 코기", model="photo", recipe="portrait")
    mine["scenes"] = [{"index": 1, "prompt": "a corgi in a yellow raincoat on a rainy night, city lights, photo"},
                      {"index": 2, "prompt": "a corgi jumping in a puddle, splash, golden hour"}]
    mine["images"][2]["hidden"] = {"by": "nudenet", "label": "exposed", "score": 0.91}
    mine["images"][5]["state"] = "missing"
    private = make_set("20261020-162506-lingerie-editorial", images=3, title="lingerie-editorial")
    old = [make_set(f"202610{d:02d}-120000-editorial-{d}", images=2, title=f"editorial-{d}") for d in range(11, 15)]
    tool.state["sets"] = [mine, private, *old]
    tool.state["jobs"] = {"jobs": [{"job": "j_kid0001", "set": mine["set"], "track": "sfw", "kind": "image", "status": "running",
                                    "position": 0, "progress": {"done": 5, "total": 8}, "requested_by": f"moonlet:{family_id}"}]}
    tool.state["translate"] = {"items": [
        {"source": "비 오는 밤 노란 우비를 입은 웰시코기", "english": "a corgi in a yellow raincoat on a rainy night",
         "translated": True, "guard": {"ok": True}},
        {"source": "a corgi on a beach", "english": "a corgi on a beach", "translated": False, "guard": {"ok": True}},
    ]}
    tool.save()
    with client.app.state.db.open() as session:
        tools.reconcile(session, "image-gen", tool.state["sets"])
        rows = {r.set_key: r for r in session.scalars(select(StudioSet))}
        rows[mine["set"]].status = "running"
        session.commit()
    form = {"model": "image-gen:photo", "scenes": "비 오는 밤 노란 우비를 입은 웰시코기\na corgi on a beach", "n": "4", "size": "portrait"}
    for headers, menu in ((family, "studio"), (owner, "studio.private")):
        r = action(client, headers, f"{menu}/image", "preview", form=form)
        assert r.status_code == 200, r.text

    # 영상: 가족이 위 세트 첫 장으로 만든 영상 세트(2개, 하나는 만드는 중) + 입력 중인 영상 폼(확인 화면)
    vtool = client.video_tool
    clips = make_video_set("20261030-213010-비-오는-밤-코기-영상", clips=2, track="sfw", requested_by=f"moonlet:{family_id}",
                           title="비 오는 밤 코기 — 영상", source={"tool": "image-gen", "set": mine["set"], "image": "p1_s101"})
    clips["scenes"] = [{"index": 1, "prompt": "the corgi shakes off the rain, camera slowly pushes in"}]
    vtool.state["sets"] = [clips]
    vtool.state["jobs"] = {"jobs": [{"job": "j_vid0001", "set": clips["set"], "track": "sfw", "kind": "video", "status": "running",
                                     "position": 0, "progress": {"done": 1, "total": 2, "percent": 40},
                                     "requested_by": f"moonlet:{family_id}"}]}
    vtool.state["translate"] = {"items": [
        {"source": "코기가 몸을 털고, 카메라가 천천히 다가가요", "english": "the corgi shakes off the rain, camera slowly pushes in",
         "translated": True, "guard": {"ok": True}}]}
    vtool.state["submit"] = {"job": None, "set": None, "position": 0,
                             "estimate": {"images": 2, "seconds": 140, "pod_boot_seconds": 300, "pod_state": "off"}}
    vtool.save()
    with client.app.state.db.open() as session:
        tools.reconcile(session, "shorts-factory", vtool.state["sets"])
        vset = session.scalars(select(StudioSet).where(StudioSet.set_key == clips["set"])).one()
        vset.status = "running"
        session.commit()
        vset_id = str(vset.id)
    vform = {"prompt": "코기가 몸을 털고, 카메라가 천천히 다가가요", "seconds": "5", "n": "2"}
    for headers, menu, s in ((family, "studio", rows[mine["set"]].id), (owner, "studio.private", rows[private["set"]].id)):
        r = action(client, headers, f"{menu}/video", "preview", params={"s": str(s), "i": "p1_s101"}, form=vform)
        assert r.status_code == 200, r.text

    # 쇼츠(AR-23): 가족이 만든 프로젝트 둘(키프레임 단계 — 씬 2 내레이션이 길어 경고, 완성), 집주인 비공개 하나
    at_clips = {"scenes": {"state": "done"}, "narration": {"state": "done"}, "keyframes": {"state": "done"},
                "clips": {"state": "todo", "scenes": [1, 2, 3, 4]}, "edit": {"state": "blocked"}}
    short = make_shorts_set("20261031-101500-비-오는-밤-골목-카페", scenes=4, steps=at_clips, track="sfw",
                            requested_by=f"moonlet:{family_id}", title="비 오는 밤 골목 카페")
    lines = ["비 오는 밤, 골목 끝 작은 카페.", "노란 우비를 입은 코기가 문을 밀고 들어온다. 종이 딸랑 울리고 따뜻한 불빛이 쏟아진다.",
             "코기는 창가 자리에 앉는다.", "창밖으로 빗방울이 흐른다."]
    for sc, line in zip(short["scenes"], lines):
        sc["narration"] = line
    short["scenes"][1]["warnings"] = ["내레이션이 5초보다 길어 그림이 멈춰 보일 수 있어요 — 씬을 나눠 주세요"]
    short["scenes"][1]["stale"] = ["keyframe", "clip"]
    done = make_shorts_set("20261030-180000-코기의-하루", scenes=3, final=True, track="sfw",
                           requested_by=f"moonlet:{family_id}", title="코기의 하루")
    pshort = make_shorts_set("20261031-120000-night", scenes=3, track="nsfw", requested_by="moonlet:1", style="lustify",
                             title="night")
    # 캐릭터(AR-23): LoRA 있는 12장짜리 하나, 참고 이미지만 있는 5장짜리 하나 + 비공개 장 3장을 바구니에 담음
    mina = make_character_set("mina", refs=12, title="미나")
    mina["character"] |= {"description": "adult woman in her late 20s, long straight black hair, brown eyes",
                          "lora_state": "ready", "trigger": "mina woman"}
    bella = make_character_set("bella", refs=5)
    # moonlet #973: 20장(LoRA 있음) · 9장에 LoRA 학습 중
    yuna = make_character_set("yuna", refs=20, title="유나")
    yuna["character"] |= {"description": "adult woman in her early 30s, short wavy brown hair, green eyes",
                          "lora_state": "ready"}
    hana = make_character_set("hana", refs=9, title="하나")
    hana["character"]["lora_state"] = "training"
    vtool.state["jobs"]["jobs"].append({"job": "j_train01", "set": hana["set"], "track": "nsfw", "kind": "character",
                                        "step": "train", "status": "running", "position": 0,
                                        "progress": {"done": 0, "total": 1}, "requested_by": "moonlet:1"})
    chars = [mina, bella, yuna, hana]
    vtool.state["sets"] += [short, done, pshort, *chars]
    vtool.save()
    with client.app.state.db.open() as session:
        tools.reconcile(session, "shorts-factory", [short, done, pshort, *chars])
        ids = {r.set_key: str(r.id) for r in session.scalars(select(StudioSet).where(StudioSet.kind.in_(("shorts", "character"))))}
    for i in ("p1_s101", "p1_s102", "p1_s103"):
        r = action(client, owner, "studio.private/item", "basket", params={"s": str(rows[private["set"]].id), "i": i})
        assert r.status_code == 200, r.text
    return {"{set}": str(rows[mine["set"]].id), "{pset}": str(rows[private["set"]].id), "{vset}": vset_id,
            "{short}": ids[short["set"]], "{shortdone}": ids[done["set"]], "{pshort}": ids[pshort["set"]],
            "{char}": ids["char.mina"], "{char20}": ids["char.yuna"], "{charjob}": ids["char.hana"]}


def test_every_screen_has_a_snapshot():
    # 새 화면을 만들면 여기에 시험 데이터도 같이 넣는다.
    assert set(SCREENS) - {route for _, route, _ in SNAPSHOTS} == set()


def test_snapshot_uses_app_renderer_version():
    # 스냅샷이 옛 렌더러로 그려지면 지금 앱에만 나오는 것을 디자인 점검이 못 본다(moonlet #156)
    kt = Path(__file__).parents[2] / "client/shared/core/src/commonMain/kotlin/com/stellaforge/moonlet/core/ui/ServerUi.kt"
    assert f"const val UI_RENDERER_VERSION = {UI['X-Moonlet-UI']}\n" in kt.read_text()


def list_cards(value) -> list[dict]:
    """화면 본문에서 list_item 두 줄 이상을 여백 없이 담은 카드(= 카드에 넣은 목록). 명령(바텀시트 등) 안은 보지 않는다."""
    found = []
    if isinstance(value, list):
        for v in value:
            found += list_cards(v)
    elif isinstance(value, dict) and "type" in value:
        kids = value.get("children") or []
        if (value["type"] == "card" and value.get("variant") != "list" and value.get("padding") == "none"
                and sum(1 for k in kids if k.get("type") == "list_item") >= 2):
            found.append(value)
        for key in ("children", "leading", "trailing"):
            found += list_cards(value.get(key))
    return found


def test_list_cards_finds_only_card_lists():
    rows = [list_item("하나"), list_item("둘")]
    assert list_cards([column(card(*rows, padding="none", spacing="none"))])
    assert not list_cards([list_group(*rows), card(*rows), card(rows[0], padding="none")])
    assert not list_cards([button("메뉴", sheet("메뉴", card(*rows, padding="none")))])  # 바텀시트 안 카드는 그대로


MODEL_SHEETS = {"admin-cc-session", "admin-cc-grok", "admin-cc-codex", "admin-cc-new-codex", "admin-cc-new-kimi"}


def model_sheet_screen(j: dict) -> dict:
    """화면의 입력창 첫 칩(모델 칩)이 여는 바텀시트를 같은 route의 화면 한 장으로(제목 = 시트 제목, 본문 = 시트 본문)."""
    s = j["composer"]["tools"][0]["action"]
    assert s["type"] == "sheet", s
    return {k: v for k, v in j.items() if k not in ("composer", "dock", "refresh")} | {"title": s["title"], "body": s["body"]}


MENU_SHEETS = {"stock", "tf-module", "tf-node", "admin-usage", "news", "news-pick-fail", "cooking-recipe"}
FAB_SHEETS = {"cooking"}  # 떠 있는 버튼이 여는 바텀시트(요리 A2 [＋ 넣기])
# 본문 줄을 누르면 여는 바텀시트: 장면 → [(파일 뒤 이름, 시트 제목)]
ROW_SHEETS = {"tf-module-info": [("modelsheet", "모델 · 노력"), ("agentsheet", "에이전트")],
              "tf-settings": [("modelsheet", "모델 · 노력")],
              "news-pick": [("agentsheet", "에이전트"), ("modelsheet", "모델"), ("effortsheet", "노력(생각 깊이)"), ("stagesheet", "순위")],
              "news-pick-mix": [("modelsheet", "모델"), ("effortsheet", "노력(생각 깊이)"), ("stagesheet", "카드 글")],
              "cooking-recipe": [("havesheet", "소고기 (홍두깨) — 가진 양"), ("buysheet", "할 일에 넣을 재료")]}


def row_sheet_screen(j: dict, title: str) -> dict:
    """본문 줄(row·list_item)이 여는 바텀시트 중 제목이 title인 것을 같은 route의 화면 한 장으로."""
    s = next(c for n in walk(j["body"]) for c in (n.get("click"), n.get("action"))
             if isinstance(c, dict) and c.get("type") == "sheet" and c.get("title") == title)
    return {k: v for k, v in j.items() if k not in ("composer", "dock", "refresh", "actions")} | {"title": s["title"], "body": s["body"]}


def fab_sheet_screen(j: dict) -> dict:
    """떠 있는 버튼(fab)이 여는 바텀시트를 같은 route의 화면 한 장으로."""
    s = j["fab"]["action"]
    assert s["type"] == "sheet", s
    return {k: v for k, v in j.items() if k not in ("composer", "dock", "refresh", "actions", "fab")} | {"title": s["title"], "body": s["body"]}


def menu_sheet_screen(j: dict) -> dict:
    """앱 바 마지막 버튼(⋮)이 여는 바텀시트를 같은 route의 화면 한 장으로."""
    s = j["actions"][-1]["action"]
    assert s["type"] == "sheet", s
    return {k: v for k, v in j.items() if k not in ("composer", "dock", "refresh", "actions")} | {"title": s["title"], "body": s["body"]}


INPUTS = {"text_field", "switch", "checkbox", "chips", "image_picker"}  # 앱 ServerScreen INPUT_TYPES


def shared_inputs(value, place: str = "화면", found: dict | None = None) -> set[str]:
    """화면 JSON에서 둘 이상의 자리(화면 본문·서로 다른 시트)에 같은 id로 있는 입력 칸. 앱은 시트 안 칸까지 화면 폼 하나에 id로 모은다."""
    found = {} if found is None else found
    if isinstance(value, list):
        for v in value:
            shared_inputs(v, place, found)
    elif isinstance(value, dict):
        if value.get("type") == "sheet":
            place = f"{place} > {value['title']}"
        if value.get("type") in INPUTS:
            found.setdefault(value["id"], set()).add(place)
        for k, v in value.items():
            if k != "fallback":  # 옛 앱용 펼친 사본
                shared_inputs(v, place, found)
    return {i for i, places in found.items() if len(places) > 1}


def test_snapshot_screens_render(env):
    out = os.environ.get("MOONLET_UI_SNAPSHOT_DIR")
    if out:
        (Path(out) / "json").mkdir(parents=True, exist_ok=True)
    natives: dict = {}
    blocked = 0
    for name, r in render_snapshots(env, natives=natives):
        assert r.status_code == 200, (name, r.text)
        # composer(렌더러 8)를 쓰지 않는 화면은 렌더러 7 앱에도 그대로 간다 — compat 낮추기가 다른 화면을 바꾸지 않는다(설계 12절)
        if "composer" not in r.json():
            assert downgrade(r.json(), 7) == r.json(), name
        # 목록만 있는 흰 바탕 화면의 목록은 카드가 아니라 전폭 목록 list_group(LEADER-585). 카드 목록은 묶음 바탕(UP-166)·바텀시트만.
        if r.json().get("bg") != "bg_grouped":
            assert not list_cards(r.json()["body"]), (name, "목록은 nodes.list_group으로")
        assert not shared_inputs(r.json()), (name, "시트마다 입력 칸 id를 다르게 — 같으면 다른 시트에 적은 값이 섞인다(DV-1833)")
        if r.json()["route"].split("/")[0] == "stock":  # 막음 카드 바탕에서 단추 글자(accent)는 4.5:1에 못 미친다(#890)
            stops = [n for n in walk(r.json()["body"]) if n.get("color") == "status_blocked_bg"]
            assert not [x for x in walk(stops) if x.get("type") == "button"], (name, "단추는 막음 카드 아래에")
            blocked += len(stops)
        for _, title in ROW_SHEETS.get(name, ()):
            assert row_sheet_screen(r.json(), title)["body"], (name, title)  # 그 줄이 시트를 연다
        if name in STALL_LINES:  # 멈춤 이유 줄이 기존 멈춤 줄 색(status_blocked_text)으로 나온다(LEADER-1253)
            assert [n for n in walk(r.json()["body"]) if n.get("type") == "text" and n.get("text", "").startswith(STALL_LINES[name])
                    and n.get("color") == "status_blocked_text"], name
        if name == "home.morning":  # 버스·날씨·AI 줄이 모두 그림에 나온다 — 비면 묶음 검증이 날짜 한 줄만 본다(DV-13643)
            rows = [n for n in walk(r.json()["body"]) if n.get("type") == "list_item" and n.get("leading", {}).get("type") == "icon"]
            menus = [(n.get("action") or {}).get("key") for n in rows]
            assert len(rows) == 1 + len(MORNING_LINES), (name, menus)
            assert {"stock", "news", "tf"} <= set(menus), (name, menus)
        if name == "home.birthday":  # 버스 → 생일(cake, 아버지 카드로) → AI 1줄(LEADER-1344 8절) — 묶음 검증이 생일 줄을 본다(DV-13663)
            rows = [n for n in walk(r.json()["body"]) if n.get("type") == "list_item" and n.get("leading", {}).get("type") == "icon"]
            icons = [n["leading"]["name"] for n in rows]
            assert len(rows) == 3 and icons[1] == "cake", (name, icons)
            assert rows[1]["headline"].startswith("3일 뒤 아버지 생신"), rows[1]
            act = rows[1]["action"]
            assert (act["type"], act["key"], act["route"]) == ("open_menu", "people", "people/item"), act
        if name == "home_re-bigtax":  # 그림에 issue #1128의 예가 그대로 나온다(합계 = 해마다 + 팔 때)
            shown = [n.get("text") for n in walk(r.json()["body"]) if n.get("type") == "text"]
            head = shown.index("1억 3,700만원") if "1억 3,700만원" in shown else -1
            assert head >= 0 and shown[head + 1] == "해마다 1,200만원 + 팔 때 1억 2,500만원(예상)", shown[:6]
            assert "1억 2,500만원" in shown[head + 2:], shown
        if name in FALLING:  # 내린 기간 캡션(▼ 파랑)이 그림에 나온다 — 묶음 검증이 파랑 캡션을 본다(issue #1130)
            texts = [n for n in walk(r.json()["body"]) if n.get("type") == "text"]
            at = [i for i, n in enumerate(texts) if n.get("text") == "최근 200거래일"]  # 기간 캡션은 [등락, 기간] 두 글(오늘 등락 ▼와 다르다)
            assert at and at[0] > 0, (name, [n.get("text") for n in texts][:20])
            move = texts[at[0] - 1]
            assert move["text"].startswith("▼ ") and move.get("color") == "info", (name, move)
        if out:
            (Path(out) / "json" / f"{name}.json").write_text(json.dumps(r.json(), ensure_ascii=False, indent=1))
            if name == "calc-result-loan":  # 상환표 펼친 모습(UX-297 5절)
                (Path(out) / "json" / f"{name}-open.json").write_text(json.dumps(calc_opened(r.json()), ensure_ascii=False, indent=1))
            if r.json().get("dock", {}).get("type") == "disclosure":  # 접힌 진행 띠(LEADER-590): 누른 뒤 모습
                (Path(out) / "json" / f"{name}-open.json").write_text(json.dumps(dock_opened(r.json()), ensure_ascii=False, indent=1))
            if name in MODEL_SHEETS:  # 입력창 모델 칩을 누른 바텀시트(LEADER-708 — 기본 줄·노력 줄)를 화면 한 장으로
                (Path(out) / "json" / f"{name}-modelsheet.json").write_text(json.dumps(model_sheet_screen(r.json()), ensure_ascii=False, indent=1))
            if name in MENU_SHEETS:  # 앱 바 ⋮를 누른 바텀시트(UP-236 — 모듈 메뉴)를 화면 한 장으로
                (Path(out) / "json" / f"{name}-menusheet.json").write_text(json.dumps(menu_sheet_screen(r.json()), ensure_ascii=False, indent=1))
            if name in FAB_SHEETS:
                (Path(out) / "json" / f"{name}-fabsheet.json").write_text(json.dumps(fab_sheet_screen(r.json()), ensure_ascii=False, indent=1))
            for suffix, title in ROW_SHEETS.get(name, ()):  # 본문 줄을 누른 바텀시트(LEADER-733·883 — 고르기)를 화면 한 장으로
                (Path(out) / "json" / f"{name}-{suffix}.json").write_text(
                    json.dumps(row_sheet_screen(r.json(), title), ensure_ascii=False, indent=1))
    assert blocked >= 4
    assert natives and all("items" in v or v.get("off") for k, v in natives.items() if not k.startswith(("list/", "new/", "page/", "app/", "store/")))
    assert natives["store/admin-cc"]["state"]["sessions"]
    assert natives["app/admin-cc-new"]["state"]["repos"] and natives["app/admin-cc-new"]["git"]["git"]
    assert "list/admin-cc-archive" in natives and natives["list/admin-cc-archive"]["sessions"]
    assert natives["new/admin-cc-new"]["agents"] and natives["new/admin-cc-chat-new"]["model"]
    assert natives["page/admin-cc-close-dirty"]["close"]["worktree"] and natives["page/admin-cc-repos"]["repos"]["items"]
    if out:
        # 네이티브 그리핀 대화·목록·새 세션 데이터(앱 ChatSnapshotTest가 <이름>.native.phone.png로 그린다, LEADER-704·DV-804)
        (Path(out) / "griffin" / "list").mkdir(parents=True, exist_ok=True)
        (Path(out) / "griffin" / "new").mkdir(parents=True, exist_ok=True)
        (Path(out) / "griffin" / "page").mkdir(parents=True, exist_ok=True)
        (Path(out) / "griffin" / "app").mkdir(parents=True, exist_ok=True)
        (Path(out) / "griffin" / "store").mkdir(parents=True, exist_ok=True)
        for name, data in natives.items():
            (Path(out) / "griffin" / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
        # 렌더러 3 견본: 새 노드·속성을 한 화면에(fab은 그림, toast action은 JSON으로만 — 시험이 따로 본다)
        sample = {**renderer3_sample(), "route": "sample", "params": {}, "actions": [], "topics": []}
        (Path(out) / "json" / "renderer3-sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1))
        # 폰 하단 막대 그림(앱 ShellSnapshotTest)용: 집주인·가족의 /api/me(메뉴의 icon·pin)와 /api/ui/badges(숫자 뱃지)
        (Path(out) / "me").mkdir(exist_ok=True)
        client = env[0]
        # 브리핑 "N"(LEADER-1033)이 막대에 보이게: 위 장면들이 브리핑을 열어 꺼진 표시를 되돌린다(아직 안 연 모습)
        from moonlet_server.news.models import NewsUserOpen
        with client.app.state.db.open() as s:
            s.query(NewsUserOpen).delete()
            s.commit()
        for who, email in (("owner", OWNER), ("family", FAMILY)):
            headers = login(client, email)
            for suffix, path in (("", "/api/me"), (".badges", "/api/ui/badges")):
                body = client.get(path, headers=headers).json()
                (Path(out) / "me" / f"{who}{suffix}.json").write_text(json.dumps(body, ensure_ascii=False, indent=1))


def dock_opened(page: dict) -> dict:
    """접힌 dock 띠를 펼친 화면 — 사람이 누른 뒤 모습(LEADER-590: 한 번 펼치면 모든 행이 진행 한 줄까지)."""
    return {**page, "dock": {**page["dock"], "open": True}}


def renderer3_sample() -> dict:
    return screen(
        "렌더러 3 견본",
        section("상태 표시"),
        row(*(status(label, tone) for label, tone in [("처리 중", "live"), ("사람 차례", "human"), ("막힘", "blocked"),
                                                      ("쉼", "idle"), ("끝남", "done")]), spacing="sm", wrap=True),
        row(status("실행 중", "live", style="dot_text"), count(3), count(12, tone="human"), spacing="md", align="center"),
        section("가족"),
        row(*(avatar(n, i, size=s) for i, (n, s) in enumerate([("엄마", "l"), ("아빠", "m"), ("하늘", "s"), ("스텔라", "m")])),
            spacing="md", align="center"),
        card(text("오늘", style="label_large", color="accent"), text("체크리스트 2개 남음", color="on_accent_soft"), variant="tinted"),
        chips("filter", [("open", "남은 것"), ("done", "완료"), ("all", "전체")], "open", style="segmented"),
        card(
            list_item("우유 사기", supporting="엄마 · 오늘", size="large",
                      leading=checkbox("done:1", False, shape="circle"), action=navigate("x")),
            list_item("계란 한 판", supporting="아빠 · 어제", size="large",
                      leading=checkbox("done:2", True, shape="circle"), action=navigate("x")),
            padding="none", spacing="none",
        ),
        row(button("저장", navigate("x")), button("삭제", navigate("x"), variant="danger"), spacing="sm"),
        empty_state("check_circle", "남은 항목이 없어요"),
        fab=button("추가하기", navigate("x/add"), icon="add"),
    )
