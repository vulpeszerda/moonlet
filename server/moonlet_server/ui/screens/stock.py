"""주식(집주인 지시 LEADER-1081, 화면 UX-314 · 설계 AR-56·57). 전부 SDUI — 앱 배포 없이 서버만.

  stock             홈 — 확인 필요 · 확인을 기다리는 주문(UP-318 B · UP-320 A) · 요약 카드 · 지수 칸 · 보유(비중) · 보유 비중 도넛 · 진행 중 주문
                    (메뉴 개편 LEADER-1142·UX-335, 결정 UP-345 A·UP-346 (가)·UP-347 모두·UP-348 (가))
  stock/find        종목 찾기(받아 둔 목록에서만 — 토스를 부르지 않는다)
  stock/item        종목(symbol) — 시세 · 유의사항 · 가격 차트(기간 칩) · [매도][매수] · 내 보유 · 호가·체결 · 투자자 동향 · 종목 정보·뉴스·공시
  stock/order       주문 입력(symbol, side) · 예상 수수료. 수량·가격은 params로 받지 않고 서버가 사람·종목·방향마다 마지막 것을 메모리에 든다(보냈거나 버리면 지운다)
                    · modify=<토스 주문 번호>면 가격 정정 모드(가격 칸만, [정정 확인] → draft_modify → stock/confirm — LEADER-1354 6번, UP-401 안 A)
  stock/alerts · stock/schedule   가격 알림 · 보유 종목 일정(stock_alerts.py · stock_schedule.py, LEADER-1354 8·10번)
  stock/market · stock/sector · stock/history   시장 · 섹터 · 거래내역(stock_market.py)
  stock/pnl         올해 손익 — 실현손익·해외주식 양도세 추정(stock_pnl.py, LEADER-1354 5번·UX-430)
  stock/mandate     노바 전략 위임장(id) — 서명 대기·진행 중·끝남(stock_mandate.py, LEADER-1141·UX-334 2단계)
  stock/confirm     주문 확인(id) — 얼린 초안을 그대로 그린다. 상태에 따라 같은 화면이 바뀐다. 다시 보내는 단추는 어디에도 없다
  stock/orders      주문 내역, stock/orders/one 주문 하나(id = 토스 주문 번호 — 화면에 보이지 않는다)
  stock/unknown     확인 필요 풀기(id)
  stock/key         증권 키, stock/key/edit 등록·교체
  stock/device      주문용 휴대폰 등록·시험·해제

- 적기는 어느 기기에서나, 확인(지문)은 등록한 Android 휴대폰에서만(UP-318 B). PC·웹·iOS의 stock/confirm은 휴대폰을 기다린다 — 보내는 단추가 없다.
- 화면 함수는 부작용이 없다(DB를 바꾸지 않고 토스에는 조회만). 종목 목록 받기(refresh_listings)는 액션 뒤 배경에서만 부른다.
- 명령 stock_key는 여기서만 만들고 **액션 결과로만** 내려간다(AR-57 8절). 앱은 지문을 받은 뒤 그 명령의 next 액션을
  args = carry + {"ok"} 또는 {"error"}로 부른다.
- 갱신 알림은 본인 기기에만 보낸다(_tell) — ctx.invalidate는 메뉴 권한이 있는 모두에게 가 주문 시각이 샌다.
- 막힘·실패 글은 stock/errors.py의 글 그대로다. 사람·기기마다 마지막 하나를 메모리에 10분 들어 카드 한 자리에 보인다(_NOTICES).
"""

from __future__ import annotations

import asyncio
import functools
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from anyio import from_thread

from ...stock import ApprovalError, Order, Origin, StockError
from ...stock import errors as stock_errors
from ...stock import checks
from ...stock import pnl as gains
from ...stock.approvers import KEY_LOST, Once, app_error
from ...stock.calc import dec, previous_close, profit_rate, unfilled
from ...stock.toss import as_dict
from ...nova_packs import NOVA, STOCK
from ..compat import GLYPH_RENDERER, STOCK_KEY_RENDERER, line_color
from ..nodes import (
    FORM_WIDTH, Command, Node, back, button, call, card, chart, checkbox, chips, column, copy, divider, empty_state, icon, icon_button, icon_item,
    list_item, navigate, open_url, progress, reload, row, screen, section, sheet, status, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import stock_text as t

log = logging.getLogger(__name__)

HOME, ITEM, ORDER, CONFIRM = "stock", "stock/item", "stock/order", "stock/confirm"
ORDERS, ONE, UNKNOWN = "stock/orders", "stock/orders/one", "stock/unknown"
KEY, KEY_EDIT, DEVICE, FIND = "stock/key", "stock/key/edit", "stock/device", "stock/find"
MARKET, SECTOR, HISTORY = "stock/market", "stock/sector", "stock/history"  # stock_market.py
PNL = "stock/pnl"  # 올해 손익(stock_pnl.py)
ALERTS, SCHEDULE = "stock/alerts", "stock/schedule"  # 가격 알림(stock_alerts.py) · 일정(stock_schedule.py)
BG = "bg_grouped"
PERIODS = (("1d", "1일"), ("1mo", "1개월"), ("3mo", "3개월"), ("1y", "1년"))  # 종목 차트 기간(UX-335 2-5 — 1주는 뺌)
DAILY_COUNT = {"1mo": 22, "3mo": 66, "1y": 200}
CHART_POINTS = 60  # figure.MAX_POINTS["line"]
_MAX_SLICES = 6  # 앱 Figures.MAX_SLICES — 도넛이 이보다 많으면 큰 다섯 + '기타'
# 요약 카드 환차손익 줄 — 360dp 카드 안쪽(약 296dp)에 body_small 한 줄로 드는 너비(한글 1칸, 숫자·기호·빈칸 반 칸, UX-430 1-2 "약 28자").
# 명세 예시 "환차손익 ▲ +412,000 · 매입 환율 평균 1,382원"은 33글자·23칸이라 든다. 넘으면 "· 매입 환율 평균 …"을 뺀다
FX_LINE_MAX = 25
VIA = "input"  # stock/confirm의 params via — 입력·주문 화면에서 왔다(← 가 그리로 간다)

# 지문 창의 제목과 글. 글은 해시로 서명에 들어간다 — 등록 글은 앱과 함께 쓰는 고정 예시(stock-approval-v1.json)와 같다
ENROLL_TITLE, ENROLL_TEXT = "이 휴대폰 등록", "주문용 휴대폰으로 등록해요"
TEST_TITLE, TEST_TEXT = "지문 시험", "주문은 보내지 않아요"

NOTICE_SECONDS = 600
AGAIN_MS = 10 * 60_000  # 이 안에 같은 종목·방향을 보냈으면 알린다
REPEAT_STATUS = ("accepted", "unknown")
# 검산에서 걸린 이유 — 값을 고쳐야 하므로 보내기 단추를 흐리게 둔다. 그 밖(연결 실패 등)은 다시 누를 수 있다
BLOCKING = {"power", "sellable", "limit", "currency", "no_amount", "high_value", "no_stock", "bad_price", "pending", "key_changed", "not_open"}
# 카드가 아니라 오류로 답하는 이유(화면이 이미 그 상태를 보이거나, 화면이 낡았다)
HARD = {"platform", "update", "remote_control", "no_phone", "no_order", "changed"}
NO_PHONE_HOW = "Android 휴대폰의 Moonlet › 주식 › ⋮ › 주문용 휴대폰"
NEED_ENROLL = {"changed", "missing", "not_enrolled"}
NO_RETRY = {"os_old", "no_hardware", "device", "dev"}  # 다시 눌러도 달라지지 않는 이유 — 단추를 빼 둔다


class _Memo:
    """사람마다 잠깐 드는 값(입력·고른 것·막힌 이유). 서버를 다시 켜면 빈다."""

    def __init__(self, cap: int = 300):
        self._cap, self._d, self._lock = cap, {}, threading.Lock()

    def get(self, key: tuple, default: Any = None) -> Any:
        with self._lock:
            return self._d.get(key, default)

    def put(self, key: tuple, value: Any) -> None:
        with self._lock:
            self._d.pop(key, None)
            self._d[key] = value
            while len(self._d) > self._cap:
                del self._d[next(iter(self._d))]

    def drop(self, key: tuple) -> None:
        with self._lock:
            self._d.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


_FORMS = _Memo()  # (사람, 종목, 방향) → {"type", "qty", "price", "high_for"}
_FINDS = _Memo()  # (사람,) → 마지막 찾는 글
_HELD = _Memo()  # (사람,) → 홈이 마지막으로 본 보유 [(코드, 이름, 나라)] — 종목 찾기가 토스를 부르지 않고 보인다
_PICKS = _Memo()  # (사람, 주문) → 고른 토스 주문 번호
_NOTICES = _Memo()  # (사람, "confirm", 주문) 또는 (사람, "device", 기기) → (코드, 글, 시각)
_NEXT = _Memo()  # (사람, 주문) → (이어진 새 주문, "moved" | "again") — 같은 화면이 새 확인으로 바뀐다
_PERIODS = _Memo()  # (사람, 종목) → 고른 차트 기간(PERIODS) — 다시 그려도(갱신 알림) 남게
_MODS = _Memo()  # (사람, "modify", 토스 주문) → {"price", "high_for"} — 주문 입력 화면 정정 모드(UP-401 안 A)
# 저장된 값을 고치는 화면(가격 정정 · 알림 고치기)의 params 표시: 이 화면에서 적던 중이다. 앱은 액션이 돌려준 화면의 params로 그 화면을 다시 받으니
# (탭·배경에서 돌아옴, 재연결) 적던 값이 남고, 새로 연 화면엔 이 표시가 없어 저장된 값으로 시작한다(LEADER-1562).
DRAFT = "draft"
PICKED_ON = "picked_on"  # 화면 params: 날·달·해를 사람이 고른 날짜(keep_pick·read_pick)
_TASKS: set[asyncio.Task] = set()


# ---- 공통 ------------------------------------------------------------------


def _stock(ctx: UiContext):
    return ctx.app.state.stock


def _now(ctx: UiContext) -> datetime:
    return t.at_ms(_stock(ctx).now_ms())


def keep_pick(ctx: UiContext, **values: str | None) -> None:
    """사람이 고른 날·달·해를 화면 params에 싣는다(None이면 그 값을 뺀다). 앱은 받은 화면의 params로 다시 부르므로 갱신 알림으로 다시 그려도
    고른 것이 남고, 메뉴로 새로 열면 params가 없어 기본값이다. 고른 날짜(PICKED_ON)도 함께 — 날이 바뀌면 read_pick이 버린다(LEADER-1588)."""
    for k, v in ({PICKED_ON: _now(ctx).date().isoformat()} | values).items():
        if v is None:
            ctx.params.pop(k, None)
        else:
            ctx.params[k] = v


def read_pick(ctx: UiContext, *keys: str) -> None:
    """앞선 날에 고른 것이면 params에서 버린다. 링크가 준 값(PICKED_ON 없음 — 알림·목록 줄)은 날이 바뀌어도 그대로."""
    if ctx.params.get(PICKED_ON, today := _now(ctx).date().isoformat()) != today:
        for k in (PICKED_ON, *keys):
            ctx.params.pop(k, None)


def _origin(ctx: UiContext) -> Origin:
    return Origin(ctx.user.id, ctx.device_platform or "", ctx.device_id or "", ctx.app.state.hub)


def blocked(ctx: UiContext) -> str | None:
    """이 기기에서 등록·주문 확인을 할 수 없는 까닭(errors.APPROVAL_MESSAGES의 코드). 할 수 있으면 None."""
    if ctx.device_platform != "android" or not ctx.device_id:
        return "platform"
    if ctx.client_version < STOCK_KEY_RENDERER:
        return "update"
    return "remote_control" if _origin(ctx).rc_on else None


def device_state(ctx: UiContext) -> str:
    """화면이 주문 자리에 무엇을 그릴지: blocked()의 코드 · not_enrolled(이 휴대폰 미등록) · ready."""
    if code := blocked(ctx):
        return code
    return "ready" if any(p.here for p in _stock(ctx).phones.phones(ctx.user.id, ctx.device_id)) else "not_enrolled"


def _away(ctx: UiContext) -> bool:
    """데스크톱·웹·iOS — 적을 수는 있고 확인은 휴대폰에서 한다."""
    return ctx.device_platform != "android"


def _has_phone(ctx: UiContext) -> bool:
    return bool(_stock(ctx).phones.phones(ctx.user.id))


def _no_draft(ctx: UiContext) -> str | None:
    """이 기기에서 초안을 만들 수 없는 까닭. 만들 수 있으면 None."""
    if _away(ctx):
        return None if _has_phone(ctx) else "no_phone"
    return None if (state := device_state(ctx)) == "ready" else state


def _no_again(ctx: UiContext) -> str | None:
    return _no_draft(ctx) if _away(ctx) else blocked(ctx)


def _place(ctx: UiContext) -> tuple:
    return (ctx.user.id, "device", ctx.device_id or "")


def _notice(key: tuple) -> tuple[str, str] | None:
    kept = _NOTICES.get(key)
    return (kept[0], kept[1]) if kept and time.monotonic() - kept[2] < NOTICE_SECONDS else None  # kept[2] = 든 때


def _guarded(fn=None, refuse=blocked):
    """막힌 기기(refuse)를 거절하고, 주식 오류는 그 화면의 카드로(HARD는 오류로) 보인다."""
    if fn is None:
        return functools.partial(_guarded, refuse=refuse)

    @functools.wraps(fn)
    def run(ctx: UiContext):
        key = (ctx.user.id, "confirm", str(ctx.arg("id"))) if ctx.route == CONFIRM else _place(ctx)
        try:
            if code := refuse(ctx):
                raise ApprovalError(code)
            out = fn(ctx)
        except StockError as e:
            if isinstance(e, ApprovalError):
                log.info("stock approval refused action=%s code=%s", fn.__name__, e.code)
            if e.code in HARD and not (isinstance(e, ApprovalError) and e.code == "changed"):
                raise UiError(e.message) from None
            _NOTICES.put(key, (e.code, e.message, time.monotonic()))
            _tell(ctx)
            return [reload()]
        _NOTICES.drop(key)
        return out

    return run


def _plain(fn):
    """주식 오류를 사람에게 보일 한 줄로(화면·지문이 없는 액션)."""

    @functools.wraps(fn)
    def run(ctx: UiContext):
        try:
            return fn(ctx)
        except StockError as e:
            raise UiError(e.message) from None

    return run


def _teller(ctx: UiContext, topic: str):
    hub, user_id = ctx.app.state.hub, ctx.user.id

    async def job() -> None:
        try:  # 알림이 실패해도 액션 결과(주문이 나갔나)는 그대로 돌려준다
            await hub.broadcast({"type": "ui", "topics": [topic]}, user_ids={user_id})
        except Exception as e:
            log.warning("stock: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    return job


def _tell(ctx: UiContext, draft: Order | None = None) -> None:
    """본인의 다른 화면·기기만 다시 받게 한다. 새 초안(draft)이면 2분이 끝나는 때에도 한 번 — 지난 줄이 홈에 남지 않게."""
    tell = _teller(ctx, HOME)
    ctx.after.append(tell)
    if draft is None or draft.status != "waiting":
        return
    end = _end_teller(_stock(ctx), ctx.user.id, draft, tell)

    async def job() -> None:
        task = asyncio.create_task(end())
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)

    ctx.after.append(job)


def _end_teller(stock, user_id: int, draft: Order, tell):
    """기한이 지날 때까지 기다렸다 그대로 남아 있으면 알린다. 그 사이 보냈거나 버렸으면 조용하다.
    앱의 refresh만으로는 모자란다 — 다른 알림이 오면 처음부터 다시 재고, 링크로 바로 연 화면에서는 안 잴 수 있다."""

    async def end() -> None:
        await asyncio.sleep(max(0, draft.expires_ms - stock.now_ms()) / 1000 + 0.3)
        try:
            over = (await asyncio.to_thread(stock.orders_desk.get, user_id, draft.id)).status == "expired"
        except Exception as e:  # 그 사이 지워진 주문·사람
            log.info("stock: 기한 알림을 건너뜀 %s", type(e).__name__)
            return
        if over:
            await tell()

    return end


def _tell_sending(ctx: UiContext):
    """보내기 직전에 액션 스레드에서 부를 것(기다리지 않는다). 확인 화면에만 알린다 — 곧 결과 알림이 또 가므로
    홈까지 알리면 1초 안에 토스 계좌 조회가 두 번 나가 막힐 수 있다."""
    try:
        loop = from_thread.run_sync(asyncio.get_running_loop)
    except RuntimeError:  # 이벤트 루프가 부른 스레드가 아니다 — 알림 없이 보낸다(화면은 10초마다 다시 본다)
        return None
    job = _teller(ctx, CONFIRM)
    return lambda: asyncio.run_coroutine_threadsafe(job(), loop)


def _refresh_listings(ctx: UiContext) -> None:
    """종목 목록을 응답 뒤 배경에서 받는다(하루 한 번, 몇 초). 이미 받았거나 남이 받는 중이면 아무 일도 없다."""
    stock, user_id = _stock(ctx), ctx.user.id

    def run() -> None:
        try:
            stock.refresh_listings(user_id)
        except StockError as e:
            log.info("stock listings: 받지 못함 code=%s", e.code)
        except Exception as e:
            log.warning("stock listings: 받다 멈춤 %s", type(e).__name__)

    async def job() -> None:
        task = asyncio.create_task(asyncio.to_thread(run))
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)

    ctx.after.append(job)


def _grab(**jobs) -> dict[str, Any]:
    """조회를 한꺼번에. 실패한 것은 그 StockError가 값이다 — 못 받은 칸만 비운다."""

    def one(fn):
        try:
            return fn()
        except StockError as e:
            return e

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        out = dict(zip(jobs, pool.map(one, jobs.values())))
    return out | out.pop("in_turn", {})


def _in_turn(**jobs) -> Any:
    """_grab의 in_turn 칸: 이 조회들은 차례로 부른다(값은 _grab 결과에 펼쳐진다).
    장 운영 구간·환율은 토스 한도가 문서에 없고 나란히 부르면 429가 잦았다(issue #949)."""

    def run() -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, fn in jobs.items():
            try:
                out[name] = fn()
            except StockError as e:
                out[name] = e
        return out

    return run


def _ok(value: Any, default: Any = None) -> Any:
    return default if isinstance(value, StockError) else value


def _int_param(ctx: UiContext, name: str) -> int:
    try:
        return int(ctx.params[name])
    except (KeyError, TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None


def _muted(value: str, style: str = "body_medium", **kw: Any) -> Node:
    return text(value, style=style, color="text_muted", **kw)


def _tone_card(lines: list[str | None], mark: str, color: str, bg: str) -> Node | None:
    shown = [x for x in lines if x]
    return card(*[text(f"{mark} {x}".strip(), style="body_medium", color=color) for x in shown], color=bg, spacing="xs") if shown else None


def _stop(*lines: str | None) -> Node | None:
    """막음 카드. 단추는 안에 두지 않고 카드 아래에 둔다(accent 글자가 이 바탕에서 4.5:1에 못 미친다, #890)."""
    return _tone_card(list(lines), "■", "danger", "status_blocked_bg")


def _warn(*lines: str | None) -> Node | None:
    return _tone_card(list(lines), "▲", "warning", "warning_bg")


def _human(title: str, *lines: str, click: Command | None = None) -> Node:
    return card(text(title, style="title_small", font_weight="bold", color="status_human_text"),
                *[text(x, style="body_medium", color="status_human_text") for x in lines], color="status_human_bg", spacing="xs", click=click)


def _tint(title: str, *lines: str, more: Node | None = None) -> Node:
    return card(text(title, style="title_small", font_weight="bold", color="on_accent_soft"),
                *[text(x, style="body_medium", color="on_accent_soft") for x in lines], more, variant="tinted")


def _enroll_card(action: Command) -> Node:
    return _tint("주문하려면 이 휴대폰을 등록해 주세요", "처음 한 번만 해요. 구글 계정 고르기 + 지문.", more=button("등록하기", action))


def _no_phone_card() -> Node:
    return _tint(stock_errors.APPROVAL_MESSAGES["no_phone"], NO_PHONE_HOW)


def _no_phone_line() -> Node:
    return _muted(f"{stock_errors.APPROVAL_MESSAGES['no_phone']} · {NO_PHONE_HOW}")


def _rows(*pairs: tuple[str, str]) -> Node:
    return card(*[list_item(name, trailing=text(v, style="body_large", font_weight="semibold", color="text", align="end"))
                  for name, v in pairs], padding="none", spacing="none")


def _chevron() -> Node:
    return icon("chevron_right", color="text_muted")


def _no_key(title: str) -> dict:
    return screen(title, empty_state("key", "내 토스증권 키를 등록하면 보유 종목을 보고 주문할 수 있어요. 다른 사람은 내 계좌를 볼 수 없어요.",
                                     button=button("키 등록하기", navigate(KEY_EDIT))), bg=BG)


def _with_key(title: str):
    """키가 있어야 그리는 화면. 주식 오류(잘못된 종목 등)는 화면 오류 한 줄로."""

    def deco(fn):
        @functools.wraps(fn)
        def run(ctx: UiContext) -> dict:
            if _stock(ctx).registered_at(ctx.user.id) is None:
                return _no_key(title)
            try:
                return fn(ctx)
            except StockError as e:
                raise UiError(e.message) from None

        return run

    return deco


def _failed(ctx: UiContext, e: StockError) -> Node:
    """토스를 아예 못 볼 때 — 이유와 할 수 있는 일."""
    action = None
    if e.code == "access_denied":
        return column(empty_state("warning", e.message, variant="error", button=button("다시 보기", reload(), variant="outlined")),
                      card(_ip_card(ctx)), spacing="md", width="fill")
    if e.message in (stock_errors.MSG_BAD_KEY, stock_errors.MSG_REREGISTER):
        action = button("새 키로 바꾸기", navigate(KEY_EDIT))
    elif e.code == "network":
        action = button("다시 보기", reload(), variant="outlined")
    return empty_state("warning", e.message, variant="error", button=action)


def _ip_card(ctx: UiContext) -> Node:
    ip = _stock(ctx).public_ip()
    if ip is None:
        return _muted("집주인에게 서버 주소를 물어봐 주세요.")
    return list_item(ip, supporting="서버 주소", trailing=button("복사", copy(ip), variant="text"))


# ---- 홈 --------------------------------------------------------------------


def _nova_button(ctx: UiContext, target: str = STOCK) -> list[Node]:
    """앱 바 [노바](LEADER-1141, UX-334 — calc._nova_button과 같은 꼴) — 늘 새 대화. 홈은 `stock`, 종목은 `stock:<코드>`.
    집주인만(노바 주식 대화는 집주인 계좌를 본다), 노바 문양을 그리는 렌더러 34 이상만. 그 밖의 주식 화면(입력·확인 중)엔 달지 않는다."""
    if not ctx.user.is_owner or ctx.client_version < GLYPH_RENDERER:
        return []
    return [icon_button("chat", navigate("chat/new", scope=NOVA, target=target), description="노바에게 묻기", glyph="nova")]


def _menu() -> list[Node]:
    return [icon_button("more_vert", sheet("주식", card(
        icon_item("시장", "trending_up", action=navigate(MARKET), more=True),  # UP-348 (가): 시장은 홈 지수 칸과 여기서
        icon_item("거래내역", "description", action=navigate(HISTORY), more=True),
        icon_item("올해 손익", "calculate", action=navigate(PNL), more=True),  # LEADER-1354 5번 · 입구 UP-400 안 A
        icon_item("주문 내역", "history", action=navigate(ORDERS), more=True),
        icon_item("가격 알림", "notifications", action=navigate(ALERTS), more=True),  # LEADER-1354 8번 · UP-402 안 C
        icon_item("일정", "calendar", action=navigate(SCHEDULE), more=True),  # LEADER-1354 10번 · UP-403 모양 B
        icon_item("주문용 휴대폰", "person", action=navigate(DEVICE), more=True),
        icon_item("증권 키", "key", action=navigate(KEY), more=True),
        icon_item("AI 리포트", "auto_awesome", action=navigate("stock/report"), more=True),  # 찬반 토론·아침 정리(LEADER-1356, UP-405 A — 맨 아래)
        padding="none", spacing="none")), description="주식 메뉴")]


def _amount(h: Any, path: str, currency: str) -> Decimal | None:
    v: Any = _ok(h, {})
    for k in (*path.split("."), currency.lower()):
        v = as_dict(v).get(k)
    return dec(v)


def _cells(*cells: tuple[str, str, str, str]) -> Node:
    """(이름, 값, 색, %) 세 칸. 가장 긴 값이 10~11자면 글 폭만큼 쓰고 모자라면 칸째 다음 줄(#920), 11자를 넘으면 이름 왼쪽·값 오른쪽 세 줄. %는 늘 둘째 줄."""
    longest = max(len(v) for _, v, _, _ in cells)
    wide = longest > 11

    def value(v: str, color: str, pct: str) -> list[Node]:
        kw = {"align": "end"} if wide else {}
        return [text(v, style="body_medium", color=color, **kw), *([text(pct, style="body_medium", color=color, **kw)] if pct else [])]

    if wide:
        return column(*[row(text(name, style="label_medium", color="text_muted", weight=1), column(*value(v, c, pct), spacing="none", align="end"),
                            align="top", width="fill") for name, v, c, pct in cells], spacing="xs", width="fill")
    wrap = longest > 9
    return row(*[column(text(name, style="label_medium", color="text_muted"), *value(v, c, pct), spacing="none", weight=None if wrap else 1)
                 for name, v, c, pct in cells],
               **({"spacing": "md", "wrap": True} if wrap else {"spacing": "sm", "align": "top"}), width="fill")


def _unknown_card(orders: list[Order]) -> Node | None:
    if not orders:
        return None
    lines = []
    for o in orders:
        tail = {"cancel": " 취소", "modify": " 가격 정정"}.get(o.kind, "")
        head = f"{o.view.get('name')} {t.side(o.side)}{tail} {_order_count(o)} · {t.clock(t.at_ms(o.sent_ms or o.created_ms))}."
        rest = {"buy": " 풀 때까지 이 종목 매수를 새로 낼 수 없어요(매도는 될 수 있어요).",
                "sell": " 풀 때까지 이 종목 매도를 새로 낼 수 없어요(매수는 될 수 있어요).",
                "modify": " 풀 때까지 이 종목 가격 정정을 새로 낼 수 없어요."}.get(o.kind, " 풀 때까지 이 주문을 다시 취소할 수 없어요.")
        lines.append(head + rest)
    to = navigate(UNKNOWN, id=orders[0].id) if len(orders) == 1 else navigate(ORDERS)
    return _human(f"확인 필요 {len(orders)}건 ›", *lines, click=to)


def _waiting_row(o: Order) -> Node:
    amount = None
    if o.kind == "modify":
        amount = _modify_line(o)
    elif o.kind != "cancel":
        money = t.money(o.view.get("amount"), str(o.view.get("currency") or ""))
        amount = f"예상 약 {money}" if o.order_type == "MARKET" else money
    second = " · ".join(x for x in (amount, t.made_on(o.view.get("made_on"))) if x)
    until = f"{t.clock(t.at_ms(o.expires_ms))}까지"
    return list_item(_order_title(o, True), supporting=f"{second}\n{until}" if second else until, trailing=_chevron(), action=navigate(CONFIRM, id=o.id))


def _waiting_block(ctx: UiContext) -> tuple[list[Node], dict[str, int]]:
    """확인을 기다리는 주문 묶음과 화면 칸 refresh(먼저 끝나는 것이 빠질 때 한 번 다시 받는다). DB만 읽는다.
    서명 대기 노바 위임장도 같은 줄에 한 줄씩(UX-334 2단계, UP-344 안 A) — 위임장은 24시간이라 refresh에 넣지 않는다."""
    from .stock_mandate import draft_rows
    orders = sorted(_stock(ctx).orders_desk.waiting(ctx.user.id), key=lambda o: (o.expires_ms, o.id))
    mandates = draft_rows(ctx)
    if not orders and not mandates:
        return [], {}
    n = len(orders) + len(mandates)
    title = "확인을 기다리는 주문" + (f" {n}건" if n > 1 else "")
    props = {"refresh": max(0, math.ceil((orders[0].expires_ms - _stock(ctx).now_ms()) / 1000)) + 1} if orders else {}
    return [section(title), card(*mandates, *[_waiting_row(o) for o in orders], padding="none", spacing="none")], props


def _toss_row(o: dict[str, Any], name: str, now: datetime, short: bool = False) -> Node:
    """진행 중 토스 주문 한 줄."""
    at = t.at_text(o.get("orderedAt"))
    head = f"{t.side(o.get('side'))} {t.count(o.get('quantity'))}"
    return list_item(head if short else f"{name} {head}", supporting=f"{_price_short(o)} · {t.when(at, now).removeprefix('오늘 ')} · {t.order_state(o)}",
                     trailing=_chevron(), action=navigate(ONE, id=o.get("orderId") or ""))


def _price_short(o: dict[str, Any]) -> str:
    return "시장가" if o.get("orderType") == "MARKET" else t.money(o.get("price"), str(o.get("currency") or ""))


def _held_row(x: dict[str, Any], share: str | None = None) -> Node:
    cur, pnl = str(x.get("currency") or ""), as_dict(x.get("profitLoss"))
    amount = as_dict(x.get("marketValue")).get("amount")
    # '비중'과 숫자 사이는 줄이 안 갈리는 띄어쓰기(U+00A0) — 넘치면 '비중 53%'가 통째로 다음 줄로(#953)
    weight = f" · 비중 {share}" if share is not None else ""
    weight = weight.replace("% 미만", "% 미만")  # '1% 미만'도 통째로 넘어가게(#953 360dp 스냅샷에서 '1%' / '미만'으로 갈림)
    return list_item(str(x.get("name") or x.get("symbol")), supporting=f"{t.count(x.get('quantity'))} · 평균 {t.number(x.get('averagePurchasePrice'), cur)}{weight}",
                     trailing=column(text(t.money(amount, cur), style="body_large", font_weight="semibold", color="text", align="end"),
                                     text(t.with_percent(pnl.get("amount"), pnl.get("rate"), cur), style="body_medium", color=t.tint(pnl.get("amount")),
                                          align="end"), _today_line(x), spacing="none", align="end"),
                     action=navigate(ITEM, symbol=x.get("symbol") or ""))


def _today_line(x: dict[str, Any]) -> Node | None:
    """보유 줄 오른쪽 셋째 줄 '오늘 ▲ +1.6%'(#963). 이미 받은 dailyProfitLoss만 쓴다 — rate를 못 읽으면 줄을 넣지 않는다."""
    daily = as_dict(x.get("dailyProfitLoss"))
    rate, pct = dec(daily.get("rate")), t.percent(daily.get("rate"))
    if rate is None or not pct:
        return None
    arrow = "▲ " if rate > 0 else "▼ " if rate < 0 else ""
    return text(f"오늘 {arrow}{pct}", style="body_small", color=t.tint(daily.get("amount")), align="end")


@ui_screen(HOME)
@_with_key("주식")
def home(ctx: UiContext) -> dict:
    stock, me = _stock(ctx), ctx.user.id
    now = _now(ctx)
    got = _grab(h=lambda: stock.holdings(me), krw=lambda: stock.buying_power(me, "KRW"), usd=lambda: stock.buying_power(me, "USD"),
                open=lambda: stock.orders(me, "OPEN")["orders"], idx=lambda: stock.indices(me),
                in_turn=_in_turn(kr=lambda: checks.session_now(stock, me, "KRW", now), us=lambda: checks.session_now(stock, me, "USD", now),
                                 fx=lambda: stock.exchange_rate(me), fx_ago=lambda: stock.exchange_rate(me, now - timedelta(days=1))))
    unknown = _unknown_card(stock.orders_desk.recent(me, 100, "unknown"))
    waiting, props = _waiting_block(ctx)
    h = got["h"]
    if all(isinstance(got[k], StockError) for k in ("h", "krw", "usd")):
        from .stock_mandate import active_block  # 토스를 못 봐도 위임 철회 길은 남긴다
        return screen("주식", unknown, *waiting, *active_block(ctx), _failed(ctx, h), actions=_home_actions(ctx), bg=BG, **props)
    items = [x for x in _ok(h, {"items": []})["items"] if x.get("symbol")]
    if not isinstance(h, StockError):
        _HELD.put((me,), [(x["symbol"], str(x.get("name") or x["symbol"]), x.get("marketCountry")) for x in items])
    rate = _fx(got["fx"])
    usd_room = dec(_ok(got["usd"], {}).get("cashBuyingPower"))
    show_usd = isinstance(h, StockError) or bool(_amount(h, "marketValue.amount", "USD")) or usd_room is None or usd_room > 0
    # 순서(UX-335 1절): 확인 필요 · 기다리는 주문 · 노바 위임(UX-334 2단계, 진행 중이 있을 때만) · 요약 · 지수 · 보유 · 비중 · 진행 중 주문 · 기준 시각
    from .stock_mandate import active_block
    body: list[Node | None] = [unknown, *waiting, *active_block(ctx), _summary_card(h, got["krw"], got["usd"], rate, show_usd, _fx_gain(stock, me, h, items, rate)),
                               _index_card(got["idx"], rate, _fx(got["fx_ago"]), _ok(got["kr"]), _ok(got["us"]))]
    shares = _shares(items, rate)
    if isinstance(h, StockError):
        body += [section("보유"), _muted(t.NOT_GOT)]
    elif not items:
        body.append(_muted("가진 주식이 없어요."))
    for title, pick in (("국내", lambda c: c == "KR"), ("미국", lambda c: c == "US"), ("그 밖", lambda c: c not in ("KR", "US"))):
        if rows := [_held_row(x, shares.get(x["symbol"])) for x in items if pick(x.get("marketCountry"))]:
            body += [section(f"{title} {len(rows)}종목"), card(*rows, padding="none", spacing="none")]
    body.append(_share_card(items, rate) if shares else None)
    opened = _ok(got["open"], [])
    if opened:
        names = {x["symbol"]: str(x.get("name") or x["symbol"]) for x in items}
        names |= stock.names(me, {o.get("symbol") for o in opened} - set(names))
        body += [section("진행 중 주문"), card(*[_toss_row(o, names.get(o.get("symbol"), str(o.get("symbol"))), now) for o in opened],
                                          padding="none", spacing="none")]
    elif isinstance(got["open"], StockError):
        body += [section("진행 중 주문"), _muted(t.NOT_GOT)]
    body.append(_muted(f"{t.clock(now)} 기준", "body_small"))
    _refresh_sectors(ctx)
    return screen("주식", *body, actions=_home_actions(ctx), bg=BG, **props)


def _home_actions(ctx: UiContext) -> list[Node]:
    """앱 바: 돋보기(종목 찾기 — 본문 단추를 옮김) · 노바 · ⋮(UX-335 1절)."""
    return [icon_button("search", call("open_find"), description="종목 찾기"), *_nova_button(ctx), *_menu()]


def _fx(got: Any) -> Decimal | None:
    """1달러의 원화 — 매매기준율, 없으면 매수 환율. 못 받으면 None."""
    r = _ok(got, {})
    return dec(r.get("midRate")) or dec(r.get("rate")) or None


def _krw_value(x: dict[str, Any], rate: Decimal | None) -> Decimal | None:
    """보유 한 줄의 원화 환산 평가액. 달러인데 환율이 없거나 모르는 통화면 None."""
    amount = dec(as_dict(x.get("marketValue")).get("amount"))
    cur = x.get("currency")
    if amount is None or cur not in ("KRW", "USD") or cur == "USD" and not rate:
        return None
    return amount if cur == "KRW" else amount * rate


def _man(v: Decimal) -> float:
    """도넛에 넘기는 값: 만원·소수 한 자리(#941). 줄 비중도 이 값으로 세야 도넛 %와 한 자리도 안 어긋난다(#953)."""
    return float((Decimal(v) / 10000).quantize(Decimal("0.1"), ROUND_HALF_UP))


def _percent_ints(values: list[float], budget: int = 100) -> list[int]:
    """최대 나머지 방식(앱 ChartMath.chartPercents와 같음, LEADER-1161): 0보다 큰 값마다 내림한 %를 주고,
    남은 %를 소수 나머지가 큰 값부터 1씩(같으면 앞 값 먼저). 합이 늘 budget."""
    total = sum(v for v in values if v > 0)
    if total <= 0:
        return [0] * len(values)
    exact = [v / total * budget if v > 0 else 0.0 for v in values]
    whole = [math.floor(e + 1e-9) for e in exact]
    left = budget - sum(whole)
    for i in sorted((i for i in range(len(exact)) if exact[i] > 0), key=lambda i: -(exact[i] - whole[i]))[:max(left, 0)]:
        whole[i] += 1
    return whole


def _percent_text(value: float, whole: int) -> str:
    return "1% 미만" if value > 0 and whole == 0 else f"{whole}%"


def _shares(items: list[dict[str, Any]], rate: Decimal | None) -> dict[str, str]:
    """종목 → 비중 글("53%"·"1% 미만"). 도넛(_share_card)과 같은 값·순서·규칙이라 같은 화면에서 숫자가 같다(#953).
    도넛이 여섯을 넘어 '기타'로 합치면 큰 다섯은 도넛 조각 %를, 나머지는 '기타' %를 그 안에서 같은 방식으로 나눈다.
    하나라도 환산할 수 없으면 빈 것 — 틀린 비중을 보이지 않는다."""
    values = {x["symbol"]: _krw_value(x, rate) for x in items}
    if not items or None in values.values() or sum(values.values(), Decimal(0)) <= 0:
        return {}
    order = [(s, _man(v)) for s, v in sorted(values.items(), key=lambda p: -p[1])]  # 도넛과 같은 순(원화 평가액 큰 순, 같으면 앞 종목)
    nums = [v for _, v in order]
    if sum(1 for v in values.values() if v > 0) <= _MAX_SLICES:  # 도넛 조각 수(원화 평가액 > 0)
        got = _percent_ints(nums)
    else:  # 앱 Figures.slices: 큰 다섯 + '기타'
        head, tail = nums[:_MAX_SLICES - 1], nums[_MAX_SLICES - 1:]
        *top, rest = _percent_ints(head + [sum(tail)])
        got = top + _percent_ints(tail, rest)
    return {s: _percent_text(v, p) for (s, v), p in zip(order, got)}


def krw_total(h: Any, path: str, rate: Decimal | None) -> Decimal:
    """보유 요약의 원화 + 달러×환율(환율이 없으면 원화만) — 요약 카드 총자산과 노바 holdings의 total_krw가 같은 함수로 센다."""
    won, dollar = _amount(h, path, "KRW") or Decimal(0), _amount(h, path, "USD") or Decimal(0)
    return won + dollar * rate if rate is not None and dollar else won


def _fx_gain(stock: Any, me: int, h: Any, items: list[dict[str, Any]], rate: Decimal | None) -> gains.FxGain | None:
    """요약 카드 환차손익 줄의 값(LEADER-1354 4번, UX-430 1-2). 달러 평가액이 있고 환율이 있을 때만 센다(거래내역을 받으니 그때만)."""
    if isinstance(h, StockError) or rate is None or not _amount(h, "marketValue.amount", "USD"):
        return None
    try:
        return gains.fx_gain(stock, me, items, rate)
    except StockError:
        return None


def _fx_line(fx: gains.FxGain | None) -> Node | None:
    """"환차손익 ▲ +412,000 · 매입 환율 평균 1,382원" — 360dp 한 줄(약 28자)을 넘으면 값만. 못 셌으면 줄 없음."""
    if fx is None or fx.amount is None or fx.avg_rate is None:
        return None
    value = t.signed(fx.amount, "KRW")
    full = f"환차손익 {value} · 매입 환율 평균 {t.money(fx.avg_rate, 'KRW')}"
    width = sum(1 if "가" <= c <= "힣" else 0.5 for c in full)
    return text(full if width <= FX_LINE_MAX else f"환차손익 {value}", style="body_small", color=t.tint(fx.amount))


def _summary_card(h: Any, krw_power: Any, usd_power: Any, rate: Decimal | None, show_usd: bool, fx: gains.FxGain | None = None) -> Node:
    """요약 카드(UX-335 1-4): 총자산(원화 + 달러×환율) · 오늘 · 총 손익 · (달러가 있으면) 환차손익 · 원화·달러 줄. 환율이 없으면 원화만."""
    lines: list[Node | None] = []
    if isinstance(h, StockError):
        lines += [_muted("총자산", "label_medium"), text(t.NOT_GOT, style="headline_small", font_weight="bold")]
    else:
        usd = _amount(h, "marketValue.amount", "USD")
        both = bool(usd) and rate is not None
        value, today, pnl, cost = (krw_total(h, p, rate if both else None)
                                   for p in ("marketValue.amount", "dailyProfitLoss.amount", "profitLoss.amount", "totalPurchaseAmount"))
        before = value - today
        day_pct = t.percent(today / before, 2) if before and today else ""
        lines += [_muted("총자산 · 원화로 환산" if both else "원화" if usd else "총자산", "label_medium"),
                  text(t.money(value, "KRW"), style="headline_small", font_weight="bold"),
                  text(f"{t.signed(today, 'KRW')} 오늘" + (f" ({day_pct})" if day_pct else ""), style="body_medium", color=t.tint(today)),
                  text(f"총 손익 {t.with_percent(pnl, pnl / cost if cost else None, 'KRW')}", style="body_small", color=t.tint(pnl)),
                  _fx_line(fx) if both else None]
    lines.append(divider())
    lines.append(_money_line(h, krw_power, "KRW"))
    if show_usd:
        lines.append(_money_line(h, usd_power, "USD"))
    return card(*lines, spacing="xs")


def _money_line(h: Any, power: Any, currency: str) -> Node:
    value = _amount(h, "marketValue.amount", currency)
    if value is None and not isinstance(h, StockError):
        value = Decimal(0)
    room = dec(_ok(power, {}).get("cashBuyingPower"))
    word = {"KRW": "원화", "USD": "달러"}[currency]
    return text(f"{word} {t.money(value, currency)} · 살 수 있는 돈 {t.number(room, currency)}", style="body_medium", color="text")


def _change(last: Decimal | None, before: Decimal | None) -> Decimal | None:
    return (last - before) / before if last is not None and before else None


def _index_card(indices: Any, fx: Decimal | None, fx_ago: Decimal | None, kr: Any, us: Any) -> Node:
    """지수 칸(UX-335 1-5): 코스피 · 코스닥 · 원/달러 세 칸 + 장 상태 한 줄 · "시장 ›". 누르면 시장 화면."""
    cells = [(x["name"], x.get("last"), _change(x.get("last"), x.get("previous"))) for x in _ok(indices, [])] or \
        [("코스피", None, None), ("코스닥", None, None)]
    cells.append(("원/달러", fx, _change(fx, fx_ago)))
    row_ = row(*[column(text(name, style="label_medium", color="text_muted"), text(t.plain(v), style="body_large", font_weight="semibold", color="text"),
                        text(t.arrow_percent(r) if r is not None else " ", style="body_medium", color=t.tint(r)), spacing="none", weight=1)
                 for name, v, r in cells], spacing="sm", align="top", width="fill")
    foot = row(text(f"{t.market(kr, 'KRW', short=True)} · {t.market(us, 'USD', short=True)}", style="body_small", color="text_muted", weight=1),
               text("시장 ›", style="body_small", color="accent"), spacing="sm", align="center", width="fill")
    return card(row_, foot, spacing="sm", click=navigate(MARKET))


def _share_card(items: list[dict[str, Any]], rate: Decimal | None) -> Node | None:
    """보유 비중 도넛(UX-335 1-7) — 원화 환산 평가액 큰 순, 여섯을 넘으면 '기타'(figure가 합친다). 1종목 이하면 없음."""
    vals = sorted(((str(x.get("name") or x["symbol"]), v) for x in items if (v := _krw_value(x, rate)) is not None and v > 0), key=lambda p: -p[1])
    if len(vals) < 2:
        return None
    return card(text("보유 비중", style="title_medium"),
                # 만원·소수 한 자리(#941): 값 글이 짧아 이름 칸이 넓어진다. 5천 원 아래도 0이 되지 않는다
                chart("donut", [n for n, _ in vals], [{"name": "평가액", "values": [_man(v) for _, v in vals]}], unit="만원"))


def _refresh_sectors(ctx: UiContext) -> None:
    """종목 → 섹터 표를 응답 뒤 배경에서 받는다(하루 한 번 — 종목 화면 첫 줄의 섹터 이름). 이미 받았으면 아무 일도 없다."""
    stock, user_id = _stock(ctx), ctx.user.id

    def run() -> None:
        try:
            stock.refresh_sector_map(user_id)
        except StockError as e:
            log.info("stock sectors: 받지 못함 code=%s", e.code)
        except Exception as e:
            log.warning("stock sectors: 받다 멈춤 %s", type(e).__name__)

    async def job() -> None:
        task = asyncio.create_task(asyncio.to_thread(run))
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)

    ctx.after.append(job)


@ui_action(HOME, "open_find")
def open_find(ctx: UiContext) -> list[Command]:
    _refresh_listings(ctx)
    return [navigate(FIND)]


# ---- 종목 찾기 ----------------------------------------------------------------


def _country(market: Any) -> str:
    return "국내" if market in ("KOSPI", "KOSDAQ", "KR_ETC", "KR") else "미국"


def _find_screen(ctx: UiContext, q: str) -> dict:
    stock, me = _stock(ctx), ctx.user.id
    # pick=watch(관심 종목 › ＋ 종목 찾아 넣기, LEADER-1356 UP-406 A): 같은 화면이고 줄을 누르면 종목 화면 대신 관심 종목에 넣는다
    # pick=alert(가격 알림 › ＋, LEADER-1354 8번 UP-402 안 C): 줄을 누르면 그 종목으로 알림 만들기
    pick = ctx.params.get("pick")

    def open_(symbol: str) -> Command:
        if pick == "watch":
            return call("watch_add", symbol=symbol)
        return navigate(ALERTS + "/edit", symbol=symbol) if pick == "alert" else navigate(ITEM, symbol=symbol)

    body: list[Node | None] = [text_field("q", label="이름 또는 코드", value=q, submit=call("find")), button("찾기", call("find"), width="fill")]
    if q:
        found = stock.search(me, q)
        if found:
            body += [section(f"찾은 종목 {len(found)}개"), card(*[list_item(x["name"], supporting=f"{x['symbol']} · {_country(x['market'])}", trailing=_chevron(),
                                                              action=open_(x["symbol"])) for x in found], padding="none", spacing="none")]
        elif not stock.has_listings():
            body.append(_muted("종목 목록을 받는 중이에요. 잠시 뒤 다시 찾아 주세요"))
        else:
            body.append(empty_state("search", "찾은 종목이 없어요. 한글·영문 이름이나 코드(예: 000001, ALFA)로 찾아 주세요."))
    if held := _HELD.get((me,)):
        body += [section("가진 종목"), card(*[list_item(name, supporting=f"{symbol} · {_country(country)}", trailing=_chevron(),
                                                  action=open_(symbol)) for symbol, name, country in held], padding="none", spacing="none")]
    return screen("종목 찾기", *body, bg=BG, max_width=FORM_WIDTH)


@ui_screen(FIND)
@_with_key("종목 찾기")
def find_screen(ctx: UiContext) -> dict:
    return _find_screen(ctx, _FINDS.get((ctx.user.id,), ""))


@ui_action(FIND, "find")
@_plain
def find(ctx: UiContext) -> dict:
    q = ctx.text("q")[:50]
    _FINDS.put((ctx.user.id,), q)
    _refresh_listings(ctx)
    return _find_screen(ctx, q)


# ---- 종목 --------------------------------------------------------------------


def _trade_date(at: datetime, currency: str):
    return at.astimezone(ZoneInfo("America/New_York") if currency == "USD" else checks.KST).date()


@ui_screen(ITEM)
@_with_key("종목")
def item_screen(ctx: UiContext) -> dict:
    stock, me, symbol = _stock(ctx), ctx.user.id, ctx.params.get("symbol", "")
    now = _now(ctx)
    period = _period(ctx, symbol)
    got = _grab(info=lambda: stock.stocks(me, [symbol]), price=lambda: stock.prices(me, [symbol]), candles=lambda: stock.daily_candles(me, symbol, 5),
                limits=lambda: stock.price_limits(me, symbol), h=lambda: stock.holdings(me), open=lambda: stock.orders(me, "OPEN", symbol)["orders"],
                warn=lambda: stock.warnings(me, symbol), book=lambda: stock.orderbook(me, symbol), trades=lambda: stock.trades(me, symbol, 3),
                in_turn=_in_turn(kr=lambda: checks.session_now(stock, me, "KRW", now), us=lambda: checks.session_now(stock, me, "USD", now)))
    if isinstance(got["info"], StockError):
        if got["info"].code == "bad_symbol":
            raise got["info"]
        return screen("종목", _failed(ctx, got["info"]), bg=BG)
    info = next((x for x in got["info"] if x.get("symbol") == symbol), None)
    if info is None:
        return screen("종목", empty_state("search", stock_errors.MSG_NO_STOCK), bg=BG)
    cur, name = str(info.get("currency") or ""), str(info.get("name") or symbol)
    korean = _country(info.get("market")) == "국내"
    more = _grab(chart=lambda: _chart_points(stock, me, symbol, period, cur),  # 통화를 알아야 날짜(시각대)를 센다 — 둘째 묶음
                 investors=lambda: stock.investor_trading(me, symbol, 5) if korean else [],
                 extra=lambda: _extra_info(stock, symbol, name, korean))
    price = next((p for p in _ok(got["price"], []) if p.get("symbol") == symbol), {})
    last, at = dec(price.get("lastPrice")), t.at_text(price.get("timestamp"))
    sector = stock.sector_of(symbol)
    head = f"{symbol} · {_country(info.get('market'))} · {'달러' if cur == 'USD' else '원화'}" + (f" · {sector[1]}" if sector else "")
    body: list[Node | None] = [_muted(head), text(t.money(last, cur), style="headline_small", font_weight="bold")]
    was = previous_close(_ok(got["candles"], []), _trade_date(at or now, cur))
    if last is not None:
        diff = last - was if was else None
        body.append(row(text(t.with_percent(diff, diff / was if was else None, cur), style="body_medium", color=t.tint(diff)),
                        _muted(f"{t.when(at or now, now)} 기준"), spacing="sm", wrap=True))
    body.append(_warn(*dict.fromkeys(t.warning(w.get("warningType")) for w in _ok(got["warn"], []))))
    body.append(_chart_card(ctx, more["chart"], period, was, cur, last))
    mine = next((x for x in _ok(got["h"], {"items": []})["items"] if x.get("symbol") == symbol), None)
    qty = dec(mine.get("quantity")) if mine else None
    unsure = isinstance(got["h"], StockError)
    can_sell = unsure or (qty is not None and qty >= 1)
    body.append(row(button("매도", navigate(ORDER, symbol=symbol, side="sell"), variant="outlined", enabled=None if can_sell else False, weight=1),
                    button("매수", navigate(ORDER, symbol=symbol, side="buy"), weight=1), spacing="sm", width="fill"))
    if not can_sell:
        body.append(_muted("앱에서는 1주 단위만 사고팔 수 있어요. 소수점 주식은 토스증권 앱에서 팔아 주세요." if qty else "가진 주식이 없어 팔 수 없어요."))
    if mine:
        pnl = as_dict(mine.get("profitLoss"))
        body.append(card(text("내 보유", style="title_medium"), _cells(
            ("수량", t.count(qty), "text", ""), ("평균", t.number(mine.get("averagePurchasePrice"), cur), "text", ""),
            ("손익", t.signed(pnl.get("amount"), cur), t.tint(pnl.get("amount")), t.percent(pnl.get("rate"))))))
    elif unsure:
        body.append(card(text("내 보유", style="title_medium"), _muted(t.NOT_GOT)))
    from .stock_ai import item_card  # 토론 대상 종목이면 '내 보유' 아래·진행 중 주문 위에 찬반 토론 카드(LEADER-1356)
    body.append(item_card(ctx, symbol, mine is not None))
    if opened := _ok(got["open"], []):
        body += [section("진행 중 주문"), card(*[_toss_row(o, name, now, short=True) for o in opened], padding="none", spacing="none")]
    body += _book_section(got["book"], got["trades"], got["kr" if cur == "KRW" else "us"], last, was, cur)
    if korean:
        body += _investor_section(more["investors"], now)
    body += _info_sections(symbol, cur, sector, _ok(got["limits"], {}), _ok(more["extra"], {}), now, was)
    _refresh_sectors(ctx)
    return screen(name, *body, bg=BG, actions=_nova_button(ctx, f"{STOCK}:{symbol}") or None)


@ui_action(ITEM, "period")
@_plain
def pick_period(ctx: UiContext) -> dict:
    """기간 칩 — 고른 기간을 들고 같은 화면을 다시 그린다(본문과 함께 스크롤, UX-335 2-5)."""
    symbol = ctx.params.get("symbol", "")
    if (p := ctx.form.get("period")) in dict(PERIODS):
        _PERIODS.put((ctx.user.id, symbol), p)
    return item_screen(ctx)


def _period(ctx: UiContext, symbol: str) -> str:
    p = ctx.params.get("period") or _PERIODS.get((ctx.user.id, symbol), "1d")
    return p if p in dict(PERIODS) else "1d"


def _thin(rows: list, most: int = CHART_POINTS) -> list:
    """점이 많으면 고르게 줄인다 — 처음과 마지막 점은 꼭 남긴다."""
    if len(rows) <= most:
        return rows
    step = (len(rows) - 1) / (most - 1)
    return [rows[round(i * step)] for i in range(most)]


def _chart_points(stock, me: int, symbol: str, period: str, currency: str, indicator: bool = False) -> list[tuple[str, float]]:
    """(이름, 종가) 오래된 것부터. 1일 = 마지막 거래일 1분봉, 나머지 = 일봉(1개월 22 · 3개월 66 · 1년 200개)."""
    if period == "1d":
        rows = stock.day_minutes(me, symbol, indicator=indicator)
    else:
        rows = (stock.indicator_candles if indicator else stock.candles)(me, symbol, "1d", DAILY_COUNT[period])["candles"]
    out = []
    for c in reversed(rows):
        v, at = dec(c.get("closePrice")), t.at_text(c.get("timestamp"))  # at_text = 한국 시각
        if v is None or at is None:
            continue
        day = str(c.get("timestamp"))[:10]  # 일봉 날짜는 봉에 적힌 날짜 그대로(calc.previous_close와 같게)
        out.append((f"{at.hour}:{at.minute:02d}" if period == "1d" else f"{int(day[5:7])}/{int(day[8:10])}", float(v)))
    return _thin(out)


def _line(ctx: UiContext, points: list[tuple[str, float]], title: str | None = None) -> Node:
    """한 선 차트 — 처음보다 끝이 오르면 빨강(danger), 내리면 파랑(info, 렌더러 41 — 옛 앱은 chart_1), 같으면 순서 색(UP-346 (가))."""
    first, last = points[0][1], points[-1][1]
    color = "danger" if last > first else line_color("info", ctx.client_version) if last < first else None
    return chart("line", [n for n, _ in points], [{"name": title or "가격", "values": [v for _, v in points], **({"color": color} if color else {})}])


PERIOD_NOTE = {"1mo": "1개월 동안", "3mo": "3개월 동안", "1y": "최근 200거래일"}  # 기간 등락 옆 글(issue #1130)


def _chart_card(ctx: UiContext, points: Any, period: str, was: Decimal | None, currency: str, last: Decimal | None = None) -> Node:
    """가격 차트 카드(UX-335 2-5): 선 · 기간 칩 1일·1개월·3개월·1년 · 캡션.
    캡션: 1일은 전 거래일 종가. 1개월·3개월·1년은 그 기간 등락(차트 첫 점 → 지금 가격)을 맨 위 등락 줄과 같은 꼴·색으로(issue #1130)."""
    chip = chips("period", list(PERIODS), period, action=call("period"), style="segmented")
    if isinstance(points, StockError) or not points:
        return card(_muted(t.NOT_GOT if isinstance(points, StockError) else "차트에 보일 값이 아직 없어요"), chip, spacing="sm")
    if period == "1d":
        note = _muted(f"전 거래일 종가 {t.number(was, currency)}", "body_small") if was else None
        return card(_line(ctx, points), chip, note, spacing="sm")
    label = PERIOD_NOTE.get(period)
    first = Decimal(str(points[0][1]))
    if not first:  # 첫 값이 0이면 등락 없이 지금 캡션만(1년 '최근 200거래일')
        note = _muted(label, "body_small") if period == "1y" else None
    else:
        end = last if last is not None else Decimal(str(points[-1][1]))
        diff = end - first
        note = row(text(t.with_percent(diff, diff / first, currency), style="body_small", color=t.tint(diff)),
                   _muted(label, "body_small"), spacing="sm", wrap=True)
    return card(_line(ctx, points), chip, note, spacing="sm")


def _book_rows(rows: list[dict[str, Any]], color: str, top: Decimal, currency: str) -> list[Node]:
    out = []
    for r in rows:
        vol = dec(r.get("volume")) or Decimal(0)
        out.append(row(text(t.number(r.get("price"), currency), style="body_medium", color=color, width=96),
                       progress(float(vol / top) if top else 0.0, variant="linear", color=color, weight=1),
                       text(f"{vol.normalize():,f}", style="body_small", color="text_muted", align="end", width=72),
                       spacing="sm", align="center", width="fill"))
    return out


def _book_section(book: Any, trades: Any, session: Any, last: Decimal | None, was: Decimal | None, currency: str) -> list[Node | None]:
    """호가 · 최근 체결(UX-335 2-9): 매도 5단(위, 파랑) · 현재가 줄 · 매수 5단(아래, 빨강) · 잔량 막대 · 최근 체결 3건. 장이 닫혔으면 한 줄."""
    out: list[Node | None] = [section("호가 · 최근 체결")]
    b = _ok(book, {})
    asks, bids = list(b.get("asks") or [])[:5], list(b.get("bids") or [])[:5]
    if session is False or (not isinstance(book, StockError) and not asks and not bids):
        return [*out, card(_muted("장이 닫혀 호가가 없어요"))]
    if isinstance(book, StockError):
        return [*out, card(_muted(t.NOT_GOT))]
    top = max((dec(r.get("volume")) or Decimal(0) for r in asks + bids), default=Decimal(0))
    diff = last - was if last is not None and was else None
    now_row = row(text("현재가", style="label_medium", color="text_muted", width=96), text(t.number(last, currency), style="body_medium", font_weight="semibold",
                                                                                       color=t.tint(diff), weight=1),
                  spacing="sm", align="center", width="fill", bg="track", radius="sm", padding="xs")
    lines = [*_book_rows(list(reversed(asks)), "info", top, currency), now_row, *_book_rows(bids, "danger", top, currency)]
    done = [f"{t.seconds(at)} {t.number(x.get('price'), currency)} · {t.count(x.get('volume'))}" for x in _ok(trades, [])[:3]
            if (at := t.at_text(x.get("timestamp")))]
    return [*out, card(*lines, _muted("최근 체결  " + " / ".join(done), "body_small") if done else None, spacing="xs")]


def _investor_section(records: Any, now: datetime) -> list[Node | None]:
    """누가 사고팔았나(UX-335 2-10, 국내만): 최근 5일 개인·외국인·기관 순매수(주) 막대. 오늘 잠정치면 '오늘*'."""
    out: list[Node | None] = [section("누가 사고팔았나 · 최근 5일 순매수(주)")]
    rows = list(reversed(_ok(records, [])[:5]))
    if not rows:
        return [*out, card(_muted(t.NOT_GOT if isinstance(records, StockError) else "아직 기록이 없어요"))]
    today = now.astimezone(checks.KST).date().isoformat()
    labels, guessed = [], False
    for r in rows:
        day = str(r.get("date") or "")[:10]
        rough = day == today and as_dict(r.get("individual")).get("netBuyVolume") is None
        guessed = guessed or rough
        labels.append(("오늘*" if rough else "오늘") if day == today else f"{int(day[5:7])}/{int(day[8:10])}" if len(day) == 10 else day)

    def vals(who: str) -> list[int | None]:
        return [int(v) if (v := dec(as_dict(r.get(who)).get("netBuyVolume"))) is not None else None for r in rows]

    bars = chart("bar", labels, [{"name": "개인", "values": vals("individual"), "color": "chart_1"},
                                 {"name": "외국인", "values": vals("foreigner"), "color": "chart_2"},
                                 {"name": "기관", "values": vals("institution"), "color": "chart_3"}], unit="주")
    return [*out, card(bars, _muted("* 장중 잠정치 — 개인은 저녁에 채워져요", "body_small") if guessed else None, spacing="sm")]


def _extra_info(stock, symbol: str, name: str, korean: bool) -> dict[str, Any]:
    """토스 밖 보충 자료(UP-347) — 뉴스 · (국내) DART 공시·실적 · (미국) SEC 실적. 셋을 나란히, 실패한 것은 빈 값."""
    info = stock.info

    def safe(fn):
        try:
            return fn()
        except Exception as e:  # 바깥 자료원 하나가 화면을 막지 않게
            log.warning("stock info: %s", type(e).__name__)
            return None

    jobs = {"news": lambda: info.news(name), "filings": (lambda: info.filings(symbol)) if korean else (lambda: []),
            "earnings": (lambda: info.kr_earnings(symbol)) if korean else (lambda: info.us_earnings(symbol))}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(jobs, pool.map(lambda f: safe(f), jobs.values())))


def _earnings_lines(e) -> list[Node]:
    """분기 실적 한 줄(UX-335 5절) — "3분기 실적 · 1년 전 같은 때보다" + 매출·영업이익·순이익(오르면 빨강·내리면 파랑)."""
    parts = []
    for word, (now_, ago_) in (("매출", e.revenue), ("영업이익", e.operating), ("순이익", e.net)):
        if now_ is None:
            continue
        pct = t.percent((now_ - ago_) / abs(ago_)) if ago_ else ""
        parts.append(text(f"{word} {t.big(now_, e.currency)}" + (f" ({pct})" if pct else ""), style="body_medium",
                          color=t.tint(now_ - ago_) if ago_ is not None else "text"))
    return [_muted(f"{e.label} 실적 · 괄호는 1년 전 같은 때보다", "body_small"), row(*parts, spacing="md", wrap=True, width="fill")] if parts else []


def _info_sections(symbol: str, cur: str, sector: tuple[str, str] | None, limits: dict, extra: dict, now: datetime,
                   was: Decimal | None) -> list[Node | None]:
    """종목 정보(UX-335 2-11): 섹터 · 하한가·상한가 · 분기 실적 · 뉴스 3건 · 공시 3건 · 전 거래일 종가 안내. 없는 줄은 숨긴다."""
    rows: list[Node | None] = []
    if sector:
        rows.append(list_item("섹터", trailing=row(text(sector[1], style="body_large", color="text"), _chevron(), spacing="xs", align="center"),
                              action=navigate(SECTOR, id=sector[0], country="US" if cur == "USD" else "KR", name=sector[1])))
    low, high = dec(limits.get("lowerLimitPrice")), dec(limits.get("upperLimitPrice"))
    if cur == "KRW" and (low is not None or high is not None):
        rows.append(list_item("하한가 · 상한가", trailing=text(f"{t.number(low, cur)} · {t.number(high, cur)}", style="body_large", color="text", align="end")))
    if extra.get("earnings") and (lines := _earnings_lines(extra["earnings"])):
        rows.append(column(*lines, spacing="xs", padding="md", width="fill"))
    out: list[Node | None] = [section("종목 정보"), card(*rows, padding="none", spacing="none")] if rows else []
    now_utc = now.astimezone(UTC).replace(tzinfo=None)
    if news := (extra.get("news") or [])[:3]:
        out += [section("뉴스"), card(*[list_item(a.title, supporting=" · ".join(x for x in (a.press, t.ago(a.published, now_utc)) if x) or None,
                                                  trailing=icon("open_in_new", color="text_muted"), action=open_url(a.url)) for a in news],
                                       padding="none", spacing="none")]
    if filings := (extra.get("filings") or [])[:3]:
        out += [section("공시"), card(*[list_item(f.title, supporting=f"{f.day.month}월 {f.day.day}일", trailing=icon("open_in_new", color="text_muted"),
                                                  action=open_url(f.url)) for f in filings], padding="none", spacing="none")]
    if was:
        out.append(_muted("등락은 전 거래일 종가로 계산해 토스 앱과 조금 다를 수 있어요.", "body_small"))
    return out


# ---- 주문 입력 -----------------------------------------------------------------


def _order_at(ctx: UiContext) -> tuple[str, str]:
    symbol, side = ctx.params.get("symbol", ""), ctx.params.get("side", "")
    if side not in ("buy", "sell") or not symbol:
        raise UiError("잘못된 요청입니다")
    return symbol, side


def _clean_number(value: Any) -> str:
    return str(value or "").replace(",", "").replace(" ", "")[:20]


def _order_form(ctx: UiContext) -> dict[str, Any]:
    """받은 폼 또는 든 마지막 입력. 폼을 받았으면 든다(← 로 와도 남게)."""
    key = (ctx.user.id, *_order_at(ctx))
    kept = _FORMS.get(key) or {"type": "LIMIT", "qty": "", "price": "", "high_for": None}
    if ctx.form:
        kept = {"type": "MARKET" if ctx.form.get("type") == "MARKET" else "LIMIT", "qty": _clean_number(ctx.form.get("qty")),
                "price": _clean_number(ctx.form.get("price", kept["price"])), "high_for": kept["high_for"]}
        _FORMS.put(key, kept)
    return kept


def _forget(ctx: UiContext, o: Order) -> None:
    """끝난 매수·매도의 값을 다음 주문의 칸에 남기지 않는다. 그 사이 다른 값을 적기 시작했으면 그 값은 둔다."""
    key = (ctx.user.id, o.symbol, o.kind)
    kept = _FORMS.get(key)
    if kept and kept["type"] == o.order_type and dec(kept["qty"]) == dec(o.quantity) and (o.order_type == "MARKET" or dec(kept["price"]) == dec(o.price)):
        _FORMS.drop(key)


def _plain_price(value: Any) -> str:
    d = dec(value)
    return "" if d is None else format(d.normalize(), "f")


def modifiable(o: dict[str, Any]) -> bool:
    """가격 정정 입구를 보일 주문(UX-430 1절 · UP-401 안 A): 진행 중 · 지정가 · 안 채워진 수량이 남음."""
    left = unfilled(o)
    return (o.get("status") in ("PENDING", "PARTIAL_FILLED") and o.get("orderType") == "LIMIT" and dec(o.get("price")) is not None
            and left is not None and left > 0)


def _modify_form(ctx: UiContext) -> dict[str, Any]:
    """정정 모드의 새 가격 — 받은 폼 또는 적던 화면(DRAFT)에 든 마지막 입력(없으면 None = 지금 주문 가격)."""
    key = (ctx.user.id, "modify", str(ctx.params.get("modify") or ""))
    kept = (_MODS.get(key) if ctx.params.get(DRAFT) else None) or {"price": None, "high_for": None}
    if ctx.form:
        ctx.params[DRAFT] = "1"
        kept = {"price": _clean_number(ctx.form.get("price")), "high_for": kept["high_for"]}
        _MODS.put(key, kept)
    return kept


def _modify_screen(ctx: UiContext, error: str | None = None) -> dict:
    """주문 입력 화면의 정정 모드(LEADER-1354 6번, UP-401 안 A) — 종목·방향·수량은 글로만, 가격 칸 하나. [정정 확인] → draft_modify → 확인 화면 → 지문."""
    stock, me = _stock(ctx), ctx.user.id
    symbol, side = _order_at(ctx)
    word = "매수" if side == "buy" else "매도"
    state, away = device_state(ctx), _away(ctx)
    has_phone = away and _has_phone(ctx)
    name = stock.names(me, [symbol]).get(symbol, symbol)
    title = f"{name} {word} 가격 정정"
    if state == "platform" and not away:
        return screen(title, empty_state("info", stock_errors.APPROVAL_MESSAGES["platform"],
                                         button=button("등록된 휴대폰 보기", navigate(DEVICE), variant="outlined")), bg=BG, max_width=FORM_WIDTH)
    o = stock.orders_desk.look(me, str(ctx.params.get("modify") or ""))
    if o.get("symbol") != symbol or str(o.get("side") or "").lower() != side:
        raise UiError("잘못된 요청입니다")
    if not modifiable(o):
        why = stock_errors.MSG_MODIFY_LIMIT_ONLY if o.get("orderType") != "LIMIT" else stock_errors.MSG_MODIFY_NOT_OPEN
        return screen(title, empty_state("info", why), bg=BG, max_width=FORM_WIDTH)
    cur, was = str(o.get("currency") or ""), dec(o.get("price"))
    st = _modify_form(ctx)
    asked = st["price"] if st["price"] is not None else _plain_price(was)
    price = next((p for p in _ok(_grab(price=lambda: stock.prices(me, [symbol]))["price"], []) if p.get("symbol") == symbol), {})
    body: list[Node | None] = []
    if away and not has_phone:
        body.append(_no_phone_card())
    if state == "not_enrolled":
        body.append(_enroll_card(navigate(DEVICE)))
    body += [_rows(("종목", name), ("방향", word), ("안 채워진 수량", t.count(unfilled(o)))),
             _muted(f"지금 {t.money(price.get('lastPrice'), cur)} · 지금 주문 가격 {t.money(was, cur)}"),
             text_field("price", label=f"새 가격 ({'달러' if cur == 'USD' else '원'})", value=asked, keyboard="number"),
             _muted("종목·방향·수량은 그대로예요. 가격만 고쳐요.", "body_small")]
    if st["high_for"] == asked:  # 1억원 이상 — 이 값 그대로일 때만(주문 입력과 같다)
        body += [_warn("1억원 이상 주문이에요."), checkbox("high", False, label="1억원 이상 정정이 맞아요")]
    body.append(_stop(error))
    if state == "update":
        body.append(_muted(stock_errors.APPROVAL_MESSAGES["update"]))
    else:
        ready = has_phone if away else state == "ready"
        body.append(button("정정 확인", call("draft_modify"), enabled=None if ready else False, width="fill"))
        if state == "remote_control":
            body.append(_muted(stock_errors.APPROVAL_MESSAGES["remote_control"]))
    body.append(_muted("휴대폰에서 지문을 대야 정정이 나가요." if away else "여기서는 정정이 나가지 않아요."))
    return screen(title, *body, bg=BG, max_width=FORM_WIDTH)


def _order_screen(ctx: UiContext, error: str | None = None) -> dict:
    if ctx.params.get("modify"):
        return _modify_screen(ctx, error)
    stock, me = _stock(ctx), ctx.user.id
    symbol, side = _order_at(ctx)
    word = "매수" if side == "buy" else "매도"
    state, away = device_state(ctx), _away(ctx)
    has_phone = away and _has_phone(ctx)
    name = stock.names(me, [symbol]).get(symbol, symbol)
    title = f"{name} {word}"
    if state == "platform" and not away:  # 앱 설치 번호를 보내지 않는 휴대폰
        return screen(title, empty_state("info", stock_errors.APPROVAL_MESSAGES["platform"],
                                         button=button("등록된 휴대폰 보기", navigate(DEVICE), variant="outlined")), bg=BG, max_width=FORM_WIDTH)
    st = _order_form(ctx)
    got = _grab(price=lambda: stock.prices(me, [symbol]), h=lambda: stock.sellable_quantity(me, symbol) if side == "sell" else None,
                fee=lambda: stock.commission_rates(me))
    price = next((p for p in _ok(got["price"], []) if p.get("symbol") == symbol), {})
    cur, last = str(price.get("currency") or ""), dec(price.get("lastPrice"))
    if side == "buy":
        power = _grab(p=lambda: stock.buying_power(me, cur))["p"] if cur in ("KRW", "USD") else None
        room = f"살 수 있는 돈 {t.money(_ok(power, {}).get('cashBuyingPower') if power is not None else None, cur)}"
    else:
        sellable = dec(_ok(got["h"], {}).get("sellableQuantity"))
        whole = sellable.to_integral_value("ROUND_DOWN") if sellable is not None else None
        rest = sellable - whole if sellable is not None else None
        room = f"앱에서 팔 수 있는 수량 {t.count(whole)}" + (f"(소수점 {t.count(rest)}는 토스 앱에서)" if rest else "")
    market = st["type"] == "MARKET"
    pending = next((o for o in stock.orders_desk.recent(me, 100, "unknown") if o.kind == side and o.symbol == symbol), None)
    body: list[Node | None] = []
    if away and not has_phone:
        body.append(_no_phone_card())
    if state == "not_enrolled":
        body.append(_enroll_card(call("to_device")))
    body += [_muted(f"지금 {t.money(last, cur)} · {room}"),
             chips("type", [("LIMIT", "지정가"), ("MARKET", "시장가")], st["type"], action=call("preview"), style="segmented"),
             text_field("qty", label="수량 (주)", value=st["qty"], keyboard="number")]
    if not market:
        body.append(text_field("price", label=f"가격 ({'달러' if cur == 'USD' else '원'})", value=st["price"], keyboard="number"))
    body.append(_muted("1주 단위로만 적을 수 있어요.", "body_small"))
    n, p = dec(st["qty"]), last if market else dec(st["price"])
    body += _cost_card(n * p if n is not None and p is not None and n > 0 and p > 0 else None, cur, side, _ok(got["fee"], {}), market)
    asked = (st["type"], st["qty"], "" if market else st["price"])
    if st["high_for"] == asked:  # 1억원 이상 — 이 값 그대로일 때만. 값을 바꾸면 다시 묻는다
        n, p = dec(st["qty"]), last if market else dec(st["price"])
        amount = f"{'약 ' if market else ''}{t.money(n * p, cur)} 주문이 맞아요" if n is not None and p is not None else "1억원 이상 주문이 맞아요"
        body += [_warn("1억원 이상 주문이에요."), checkbox("high", False, label=amount)]
    if pending:
        body += [_stop(stock_errors.MSG_PENDING), button("확인하러 가기", navigate(UNKNOWN, id=pending.id), variant="outlined", width="fill")]
    body.append(_stop(error))
    if state == "update":
        body.append(_muted(stock_errors.APPROVAL_MESSAGES["update"]))
    else:
        ready = (has_phone if away else state == "ready") and pending is None
        body.append(button("휴대폰에서 확인하기" if away else "확인 화면 보기", call("draft"), enabled=None if ready else False, width="fill"))
        if state == "remote_control":
            body.append(_muted(stock_errors.APPROVAL_MESSAGES["remote_control"]))
    body.append(_muted("휴대폰에서 지문을 대야 주문이 나가요." if away else "여기서는 주문이 나가지 않아요."))
    return screen(title, *body, bg=BG, max_width=FORM_WIDTH)


def _cost_card(amount: Decimal | None, currency: str, side: str, rates: dict[str, Decimal], rough: bool) -> list[Node | None]:
    """예상 수수료(UX-335 4절): 주문 금액 · 예상 수수료 · 예상 총액(매도는 예상 받는 돈). 수수료율을 못 받았으면 빈 것(지금 그대로)."""
    rate = rates.get("US" if currency == "USD" else "KR")
    if amount is None or rate is None or currency not in ("KRW", "USD"):
        return []
    fee = (amount * rate).quantize(Decimal(1), ROUND_DOWN) if currency == "KRW" else (amount * rate).quantize(Decimal("0.01"), ROUND_HALF_UP)
    total = amount + fee if side == "buy" else amount - fee
    about = "약 " if rough else ""

    def line(name: str, value: str, bold: bool = False) -> Node:
        return list_item(name, trailing=text(value, style="body_large", font_weight="bold" if bold else "semibold", color="text", align="end"))

    rows = card(line("예상 주문 금액" if rough else "주문 금액", about + t.money(amount, currency)), line("예상 수수료", f"약 {t.money(fee, currency)}"),
                divider(), line("예상 총액" if side == "buy" else "예상 받는 돈", about + t.money(total, currency), bold=True), padding="none", spacing="none")
    return [rows, _muted("팔 때 내는 세금은 빼지 않았어요.", "body_small") if side != "buy" else None]


@ui_screen(ORDER)
@_with_key("주문")
def order_screen(ctx: UiContext) -> dict:
    return _order_screen(ctx)


@ui_action(ORDER, "preview")
@_plain
def order_preview(ctx: UiContext) -> dict:
    return _order_screen(ctx)


@ui_action(ORDER, "to_device")
@_plain
def to_device(ctx: UiContext) -> list[Command]:
    _order_form(ctx)
    return [navigate(DEVICE)]


@ui_action(ORDER, "draft")
@_plain
def draft(ctx: UiContext):
    """초안을 만든다(주문은 나가지 않는다). 막히면 같은 화면에 이유를 보이고 쓴 값은 남긴다."""
    symbol, side = _order_at(ctx)
    st = _order_form(ctx)
    if code := _no_draft(ctx):
        raise UiError(stock_errors.APPROVAL_MESSAGES[code])
    market = st["type"] == "MARKET"
    asked = (st["type"], st["qty"], "" if market else st["price"])
    agreed = ctx.form.get("high") is True and st["high_for"] == asked
    key = (ctx.user.id, symbol, side)
    try:
        o = _stock(ctx).orders_desk.draft(ctx.user.id, side, symbol, st["qty"], st["type"], None if market else st["price"], high_value_ok=agreed,
                                          made_on=ctx.device_platform)
    except StockError as e:
        high = e.code == "high_value"
        _FORMS.put(key, st | {"high_for": asked if high else None})
        ctx.form = {}
        return _order_screen(ctx, e.message)
    _FORMS.put(key, st | {"high_for": None})
    _tell(ctx, o)
    return [navigate(CONFIRM, id=o.id, via=VIA)]


@ui_action(ORDER, "draft_modify")
@_plain
def draft_modify(ctx: UiContext):
    """정정 모드 [정정 확인] — 가격 정정 초안(orders_desk.draft_modify, 주문은 나가지 않는다). 막히면 같은 화면에 이유를 보이고 쓴 값은 남긴다."""
    _order_at(ctx)
    order_id = str(ctx.params.get("modify") or "")
    st = _modify_form(ctx)
    if code := _no_draft(ctx):
        raise UiError(stock_errors.APPROVAL_MESSAGES[code])
    agreed = ctx.form.get("high") is True and st["high_for"] == st["price"]
    key = (ctx.user.id, "modify", order_id)
    try:
        o = _stock(ctx).orders_desk.draft_modify(ctx.user.id, order_id, st["price"], made_on=ctx.device_platform, high_value_ok=agreed)
    except StockError as e:
        high = e.code == "high_value"
        _MODS.put(key, st | {"high_for": st["price"] if high else None})
        ctx.form = {}
        return _modify_screen(ctx, None if high else e.message)
    _MODS.put(key, st | {"high_for": None})  # 확인 화면에서 ← 로 와도 적던 화면이면 남게(주문 입력과 같다)
    _tell(ctx, o)
    return [navigate(CONFIRM, id=o.id, via=VIA)]


# ---- 주문 확인 -----------------------------------------------------------------


def _order_count(o: Order) -> str:
    return t.count(o.view.get("unfilled") if o.kind in ("cancel", "modify") else o.quantity)


def _word(o: Order) -> str:
    return {"buy": "매수", "sell": "매도", "modify": "정정"}.get(o.kind, "취소")


def _modify_line(o: Order) -> str:
    """가격 정정 한 줄 "77,000원 → 76,500원 · 2주"(UX-430 3절)."""
    cur = str(o.view.get("currency") or "")
    return f"{t.money(o.view.get('price'), cur)} → {t.money(o.price, cur)} · {_order_count(o)}"


def _order_title(o: Order, full: bool) -> str:
    name = o.view.get("name") or o.symbol
    if o.kind == "modify":  # "<종목> <매수/매도> 가격 정정"(UX-430 3절)
        return f"{name} {t.side(o.side)} 가격 정정"
    if o.kind == "cancel":
        return f"{name} {t.side(o.side)} {_order_count(o)}{' 취소' if full else ''}"
    return f"{name} {_word(o) + ' ' if full else ''}{_order_count(o)}"


def _as_of(o: Order) -> str:
    """얼린 "11-25 14:31" → "오후 2:31"."""
    at = t.at_text(f"2000-{o.view.get('as_of')}:00+09:00".replace(" ", "T"))
    return t.clock(at) if at else ""


def _order_card(o: Order, badge: str, tone: str, full: bool, sent: bool, made: str = "") -> Node:
    cur = str(o.view.get("currency") or "")
    cells: list[tuple[str, str]] = []
    base = None
    if o.kind == "modify":
        price = _modify_line(o)
    elif o.order_type == "MARKET":
        price = "시장가 — 체결 가격이 정해지지 않아요"
    else:
        price = f"지정가 {t.money(o.price, cur)}"
    if o.kind != "cancel":
        amount = t.money(o.view.get("amount"), cur)
        if o.order_type == "MARKET":
            cells.append(("예상 금액", f"약 {amount}"))
            base = _muted(" · ".join(x for x in (f"기준 {t.money(o.view.get('last'), cur)}", _as_of(o)) if x))
        else:
            cells.append(("주문 금액", amount))
    cells.append(("계좌", t.account(o.view.get("account"))))
    extra = None
    if o.kind == "cancel" and not full:
        extra = _muted(f"안 채워진 {_order_count(o)}를 취소해요")
    if sent and o.sent_ms:
        extra = _muted(f"{t.clock(t.at_ms(o.sent_ms))}에 보냄")
    pill = row(status(badge, tone), status(made, "idle"), spacing="sm", wrap=True) if made else status(badge, tone)
    return card(pill, text(_order_title(o, full), style="headline_small", font_weight="bold"), _muted(price), base, extra,
                row(*[column(text(n, style="label_medium", color="text_muted"), text(v, style="title_medium"),
                             spacing="none", weight=1) for n, v in cells], spacing="sm", align="top", width="fill"))


def _order_rows(o: Order, now: datetime) -> Node:
    cur, view = str(o.view.get("currency") or ""), o.view
    pairs: list[tuple[str, str]] = [("장", t.market(view.get("session"), cur, short=True))]
    if o.kind == "buy":
        pairs.append(("살 수 있는 돈", t.money(view.get("room"), cur)))
    elif o.kind == "sell":
        pairs.append(("팔 수 있는 수량", t.count(view.get("room"))))
    else:
        pairs += [("안 채워진 수량", _order_count(o)), ("낸 시각", t.when(t.at_text(view.get("ordered_at")), now))]
    return _rows(*pairs)


def _repeat(ctx: UiContext, o: Order) -> str | None:
    """10분 안에 같은 종목·같은 방향을 보낸 적이 있으면 알린다."""
    if o.kind not in ("buy", "sell"):
        return None
    since = _stock(ctx).now_ms() - AGAIN_MS
    prev = next((x for x in _stock(ctx).orders_desk.recent(ctx.user.id, 100) if x.id != o.id and x.kind == o.kind and x.symbol == o.symbol
                 and x.status in REPEAT_STATUS and (x.sent_ms or 0) >= since), None)
    return f"10분 안에 같은 종목 {_word(o)}를 한 번 보냈어요({t.clock(t.at_ms(prev.sent_ms))}, {_order_count(prev)})." if prev else None


def _detail_lines(ctx: UiContext, o: Order) -> list[str]:
    """거절에 딸린 값 — 다시 열리는 때·가까운 가격."""
    cur, out = str(o.view.get("currency") or ""), []
    if at := t.at_text(o.detail.get("retryAfterAt")):
        out.append(f"{t.when(at, _now(ctx)).removeprefix('오늘 ')}부터 낼 수 있어요.")
    if near := [p for p in o.detail.get("nearestPrices") or [] if dec(p) is not None]:
        out.append(f"가까운 가격: {' · '.join(t.money(p, cur) for p in near)}")
    return out


def _notice_card(note: tuple[str, str] | None, enroll: bool = True) -> list[Node | None]:
    """막힘·실패 카드와 (등록이 풀렸으면) 그 아래 등록 단추."""
    if note is None:
        return []
    more = button("이 휴대폰 등록하기", navigate(DEVICE), variant="outlined", width="fill") if enroll and note[0] in NEED_ENROLL else None
    return [_stop(note[1]), more]


def _follow(ctx: UiContext, order_id: int) -> tuple[Order, str | None]:
    """이 화면이 보일 주문 — 시장가가 움직였거나 다시 만들었으면 이어진 새 확인(번호는 늘 커진다)."""
    desk, me, why = _stock(ctx).orders_desk, ctx.user.id, None
    while True:
        o = desk.get(me, order_id)
        if nxt := _NEXT.get((me, order_id)):
            order_id, why = nxt
        elif o.code == "price_moved" and (new := desk.moved_to(me, order_id)):
            order_id, why = new.id, "moved"
        else:
            return o, why


def _retry(ctx: UiContext, o: Order) -> Command:
    """다시 입력하러 가는 길. 입력 화면에서 온 것이 아니면(홈의 기다리는 줄) 입력 화면을 연다."""
    if ctx.route == UNKNOWN or ctx.params.get("via") == VIA:
        return back()
    return navigate(ONE, id=o.orig_order_id or "") if o.kind in ("cancel", "modify") else navigate(ORDER, symbol=o.symbol, side=o.kind)


def _made_here(ctx: UiContext, o: Order) -> bool:
    return bool(o.view.get("made_on")) and o.view["made_on"] == ctx.device_platform


def _making(ctx: UiContext, o: Order) -> bool:
    """시장가가 움직여 버려진 확인의 새 확인이 아직 생길 수 있나(_follow가 못 찾은 뒤에 본다)."""
    return o.code == "price_moved" and o.expires_ms > _stock(ctx).now_ms()


def _waiting_body(ctx: UiContext, o: Order, why: str | None, note: tuple[str, str] | None) -> list[Node | None]:
    """확인을 기다리는 주문. 보내는 단추는 Android 휴대폰에만 있다."""
    state, away, here, cancel_kind = device_state(ctx), _away(ctx), _made_here(ctx, o), o.kind in ("cancel", "modify")
    until = t.clock(t.at_ms(o.expires_ms))
    top = None
    if state == "not_enrolled":
        top = _enroll_card(navigate(DEVICE))
    elif not away and state != "ready":
        top = _tint(stock_errors.APPROVAL_MESSAGES[state])
    if note and (note[0] == state or away and note[0] in stock_errors.APPROVAL_MESSAGES):
        note = None  # 위 카드와 같은 말이거나, 그 휴대폰에서만 뜻이 있는 말
    body: list[Node | None] = [
        _warn("가격이 2% 넘게 움직여 새 확인을 만들었어요. 앞 확인은 나가지 않았어요") if why == "moved" else None, top,
        _order_card(o, _word(o), "idle", False, False, t.made_on(o.view.get("made_on"))), _order_rows(o, _now(ctx)),
        # 예상 수수료(UX-335 4절) — 확인 화면은 DB만 읽으므로 입력 화면이 받아 둔 수수료율만 쓴다(없으면 줄 없음)
        *(_cost_card(dec(o.view.get("amount")), str(o.view.get("currency") or ""), o.kind, _stock(ctx).commission_rates(ctx.user.id, cached_only=True),
                     o.order_type == "MARKET") if o.kind in ("buy", "sell") else []),
        _warn("1억원 이상 주문이에요 · 금액 확인함" if o.view.get("high") else None, *o.warnings, _repeat(ctx, o)),
        *_notice_card(note, enroll=top is None)]
    if not away:
        body += [_muted(f"{until}까지 보낼 수 있어요. 지문을 대면 1건만 나가요."),
                 _muted({"cancel": "취소하면 토스에 새 주문으로 남아요.", "modify": "정정하면 토스에 새 주문 번호로 남아요."}[o.kind]) if cancel_kind else None,
                 None if here else _muted("노바가 적은 초안이에요. 맞지 않으면 버려 주세요." if o.view.get("made_on") == "nova"
                                          else "내가 적은 주문이 아니면 버려 주세요."),
                 _send_button(o, state == "ready" and not (note and note[0] in BLOCKING))]
    elif not _has_phone(ctx):
        body.append(_no_phone_card())
    elif why == "moved":
        body.append(_tint("휴대폰에서 지문을 다시 대 주세요", f"{until}까지"))
    else:
        body.append(_tint("휴대폰에서 지문을 대 주세요", "Moonlet › 주식 › 확인을 기다리는 주문", f"{until}까지 보낼 수 있어요. 그 뒤에는 나가지 않아요."))
    return [*body, button("고치기" if here and not cancel_kind else "버리기", call("discard", id=o.id), variant="text", width="fill")]


def _send_button(o: Order, enabled: bool) -> Node:
    return button(f"지문으로 {_word(o)} 1건 보내기", call("approve_begin", id=o.id, digest=o.digest), variant="danger" if o.kind == "cancel" else None,
                  enabled=None if enabled else False, width="fill")


def _confirm_body(ctx: UiContext, o: Order, why: str | None) -> list[Node | None]:
    word, away = _word(o), _away(ctx)
    note = _notice((ctx.user.id, "confirm", str(o.id)))
    again = button("다시 입력하기", _retry(ctx, o), variant="outlined", width="fill")
    history = button("주문 내역 보기", navigate(ORDERS), variant="outlined", width="fill")

    def head(badge: str = word, tone: str = "idle", full: bool = False, sent: bool = False) -> Node:
        return _order_card(o, badge, tone, full, sent)

    if o.status == "waiting":
        return _waiting_body(ctx, o, why, note)
    if o.status == "expired":
        can = not away or _has_phone(ctx)
        return [head(), _stop("2분이 지났어요. 가격이 바뀌었을 수 있어 다시 만들어 주세요. 주문은 나가지 않았어요"),
                *_notice_card(note if note and note[0] != "expired" else None),
                None if away else _send_button(o, False),
                button("다시 확인 만들기", call("again", id=o.id), variant="outlined", enabled=None if can else False, width="fill"),
                None if can else _no_phone_line()]
    if o.status == "sending" and away:
        return [head("보내는 중", "live", full=True), _muted("휴대폰에서 지문을 댔어요. 토스증권의 답을 기다리고 있어요. 주문은 한 번만 나가요")]
    if o.status == "sending":
        return [head("보내는 중", "live", full=True), _muted("토스증권의 답을 기다리고 있어요. 이 화면을 떠나도 주문은 한 번만 나가요")]
    if o.status == "accepted":
        return [head("접수됨", "live", True, True), _muted("접수는 '주문이 들어갔다'는 뜻이에요. 체결은 주문 내역에서 봐요"), history]
    if o.status in ("rejected", "not_sent"):
        lines = [o.message, *_detail_lines(ctx, o), "주문은 들어가지 않았어요"] if o.status == "rejected" else [o.message]
        return [head("접수 안 됨", "blocked", True), *[_muted(x) for x in lines if x], again]
    if o.status == "unknown":
        return [_human("나갔는지 확인이 필요해요", o.message, "다시 보내면 두 번 나갈 수 있어 막아 뒀어요"), head("확인 필요", "human", True, True),
                button("확인하러 가기", navigate(UNKNOWN, id=o.id), width="fill")]
    if o.status == "closed":
        return [head("확인함", "idle", True, True), _muted("본인이 확인한 주문이에요"), history]
    if o.code == "price_moved" and away:
        if _making(ctx, o):
            return [head(), _muted("가격이 2% 넘게 움직여 앞 확인은 나가지 않았어요. 새 확인을 만들고 있어요.")]
        return [head(), _muted("가격이 2% 넘게 움직여 앞 확인은 나가지 않았어요. 다시 적어 주세요."), again]
    if o.code == "price_moved":
        return [head(), _muted("가격이 2% 넘게 움직였어요. 이 확인은 나가지 않았어요"), *_notice_card(note), again]
    gone = "증권 키가 바뀌어 이 확인은 버렸어요. 주문은 나가지 않았어요" if o.code == "withdrawn" else "이 확인은 버렸어요. 주문은 나가지 않았어요"
    return [head(), _muted(gone), again]


@ui_screen(CONFIRM)
def confirm_screen(ctx: UiContext) -> dict:
    """DB만 읽는다(10초마다 다시 그려도 토스를 부르지 않는다)."""
    try:
        o, why = _follow(ctx, _int_param(ctx, "id"))
    except StockError as e:
        raise UiError(e.message) from None
    look_again = o.status in ("waiting", "sending") or _away(ctx) and _making(ctx, o)
    return screen("주문 확인", *_confirm_body(ctx, o, why), topics=[HOME, CONFIRM], bg=BG, max_width=FORM_WIDTH, **({"refresh": 10} if look_again else {}))


@ui_action(CONFIRM, "approve_begin")
@_guarded
def approve_begin(ctx: UiContext) -> list[Command]:
    """서명할 값을 준다. 토스는 부르지 않는다."""
    stock, order_id = _stock(ctx), ctx.int_arg("id")
    order = stock.orders_desk.get(ctx.user.id, order_id)
    if order.digest != ctx.arg("digest"):
        raise StockError("changed", stock_errors.MSG_ORDER_CHANGED)
    if order.status == "expired":
        raise ApprovalError("expired")
    if order.status != "waiting":
        return [reload()]  # 이미 보냈거나 끝났다 — 지금 상태를 보인다
    key_id = stock.phones.key_id(ctx.user.id, ctx.device_id)
    return [_sign("cancel" if order.kind == "cancel" else "order", str(order.id), order.digest, order.expires_ms, key_id,
                  order.title, order.text, "approve_send", {"id": order.id, "digest": order.digest})]


@ui_action(CONFIRM, "approve_send")
@_guarded
def approve_send(ctx: UiContext) -> list[Command]:
    """지문 서명과 함께 확인 → 한 번 발송. 시장가가 움직여 새 초안이 생겼으면 같은 화면이 새 확인으로 바뀐다(지문은 다시)."""
    stock, order_id = _stock(ctx), ctx.int_arg("id")
    order = stock.orders_desk.confirm(ctx.session, ctx.user.id, order_id, ctx.arg("digest"), _answer(ctx), _origin(ctx),
                                      stock.phones.approver, on_sending=_tell_sending(ctx))
    if order.id != order_id:
        _NEXT.put((ctx.user.id, order_id), (order.id, "moved"))
    if order.status in REPEAT_STATUS:
        _forget(ctx, order)
    _tell(ctx, order)
    return [reload()]


@ui_action(CONFIRM, "discard")
@_plain
def discard(ctx: UiContext) -> list[Command]:
    """[고치기](여기서 적은 매수·매도)는 적은 값이 남은 입력으로, [버리기]는 주식 홈으로. 주문은 나가지 않는다."""
    o = _stock(ctx).orders_desk.discard(ctx.user.id, ctx.int_arg("id"))
    _tell(ctx)
    if o.code != "discarded":  # 그 사이 보냈거나 끝났다 — 지금 상태를 보인다
        return [reload()]
    from_input = ctx.params.get("via") == VIA
    if o.kind in ("buy", "sell") and _made_here(ctx, o):
        _FORMS.put((ctx.user.id, o.symbol, o.kind), {"type": o.order_type, "qty": o.quantity, "price": o.price or "", "high_for": None})
        return [back()] if from_input else [back(), navigate(ORDER, symbol=o.symbol, side=o.kind)]
    _forget(ctx, o)
    return [toast("버렸어요. 주문은 나가지 않았어요"), back(), *([navigate(HOME)] if from_input else [])]


@ui_action(CONFIRM, "again")
@_guarded(refuse=_no_again)
def again(ctx: UiContext) -> list[Command]:
    """지난 초안과 같은 값으로 새 초안(새로 검산한다). 같은 화면이 새 확인으로 바뀐다."""
    desk, me, order_id = _stock(ctx).orders_desk, ctx.user.id, ctx.int_arg("id")
    o = desk.get(me, order_id)
    if o.status != "expired" or _NEXT.get((me, order_id)):
        return [reload()]
    if o.kind == "cancel":
        new = desk.draft_cancel(me, o.orig_order_id, made_on=ctx.device_platform)
    elif o.kind == "modify":
        new = desk.draft_modify(me, o.orig_order_id, o.price, made_on=ctx.device_platform, high_value_ok=o.view.get("high") is True)
    else:
        new = desk.draft(me, o.kind, o.symbol, o.quantity, o.order_type, o.price, high_value_ok=o.view.get("high") is True,
                         made_on=ctx.device_platform)
    _NEXT.put((me, order_id), (new.id, "again"))
    _tell(ctx, new)
    return [reload()]


# ---- 주문 내역과 취소 -------------------------------------------------------------


@ui_screen(ORDERS)
@_with_key("주문 내역")
def orders_screen(ctx: UiContext) -> dict:
    stock, me = _stock(ctx), ctx.user.id
    now = _now(ctx)
    got = _grab(open=lambda: stock.orders(me, "OPEN")["orders"], closed=lambda: stock.orders(me, "CLOSED", limit=50)["orders"])
    unknown = stock.orders_desk.recent(me, 100, "unknown")
    body: list[Node | None] = []
    if unknown:
        body += [section("확인 필요"), card(*[list_item(_order_title(o, True), supporting=f"{t.when(t.at_ms(o.sent_ms or o.created_ms), now)}에 보냄",
                                                   trailing=status("확인 필요", "human"), action=navigate(UNKNOWN, id=o.id)) for o in unknown],
                                       padding="none", spacing="none")]
    if isinstance(got["open"], StockError) and isinstance(got["closed"], StockError):
        return screen("주문 내역", *body, _failed(ctx, got["open"]), bg=BG)
    opened, closed = _ok(got["open"], []), _ok(got["closed"], [])
    names = stock.names(me, {o.get("symbol") for o in (*opened, *closed)})
    if opened or isinstance(got["open"], StockError):
        body += [section("진행 중"), card(*[_toss_row(o, names.get(o.get("symbol"), str(o.get("symbol"))), now) for o in opened], padding="none", spacing="none")
                 if opened else _muted(t.NOT_GOT)]
    if closed or isinstance(got["closed"], StockError):
        body += [section("끝난 주문"), card(*[_done_row(o, names, now) for o in closed], padding="none", spacing="none") if closed else _muted(t.NOT_GOT)]
    from .stock_mandate import ended_block  # 끝난 노바 위임장(UX-334 2단계 — "⋮ › 주문 내역에 남아요")
    body += ended_block(ctx)
    if not (opened or closed or unknown) and not any(isinstance(v, StockError) for v in got.values()):
        body.append(empty_state("history", "주문이 아직 없어요."))
    body.append(_muted("토스 앱에서 낸 주문 중 일부는 여기에 나오지 않아요.", "body_small"))
    return screen("주문 내역", *body, bg=BG)


def _done_row(o: dict[str, Any], names: dict[str, str], now: datetime) -> Node:
    label = t.order_state(o)
    pill = {"FILLED": "채워짐", "CANCELED": "취소됨", "REJECTED": "거부됨", "PARTIAL_FILLED": "일부 채워짐"}.get(str(o.get("status")))
    parts = [_price_short(o), t.when(t.at_text(o.get("orderedAt")), now)]
    if label != pill:  # 배지에 다 담기지 않는 상태는 둘째 줄에
        parts.append(label)
    return list_item(f"{names.get(o.get('symbol'), o.get('symbol'))} {t.side(o.get('side'))} {t.count(o.get('quantity'))}", supporting=" · ".join(parts),
                     trailing=status(pill, "idle") if pill else _chevron(), action=navigate(ONE, id=o.get("orderId") or ""))


@ui_screen(ONE)
@_with_key("주문")
def one_screen(ctx: UiContext) -> dict:
    stock, me = _stock(ctx), ctx.user.id
    now = _now(ctx)
    o = stock.orders_desk.look(me, ctx.params.get("id", ""))
    name = stock.names(me, [o.get("symbol")]).get(o.get("symbol"), str(o.get("symbol") or ""))
    body: list[Node | None] = [_rows(("상태", t.order_state(o)), ("주문", f"{t.order_price(o)} · {t.count(o.get('quantity'))}"),
                                     ("채워진 수량", f"{t.count(t.filled(o)).removesuffix('주')} / {t.count(o.get('quantity'))}"),
                                     ("낸 시각", t.when(t.at_text(o.get("orderedAt")), now)))]
    state, can = device_state(ctx), _no_draft(ctx) is None
    ended = o.get("status") in t.ENDED or o.get("status") == "PENDING_CANCEL"
    if state == "not_enrolled" and not ended:
        body.append(_enroll_card(navigate(DEVICE)))
    if modifiable(o):  # [가격 정정](UP-401 안 A) — [주문 취소] 위, 같은 폭. 주문 입력 화면을 정정 모드로 연다
        body.append(button("가격 정정", navigate(ORDER, symbol=o.get("symbol") or "", side=str(o.get("side") or "").lower(), modify=o.get("orderId") or ""),
                           variant="outlined", enabled=None if can else False, width="fill"))
    body.append(button("주문 취소", call("cancel"), variant="danger", enabled=None if can and not ended else False, width="fill"))
    if ended:
        body.append(_muted("이미 끝난 주문이라 취소할 수 없어요." if o.get("status") in t.ENDED else "취소를 기다리는 주문이에요.", "body_small"))
    elif _away(ctx):
        body.append(_muted("휴대폰에서 지문을 대야 취소돼요.", "body_small") if can else _no_phone_line())
    elif state == "ready":
        body.append(_muted("누르면 확인 화면이 열려요. 지문을 대야 취소가 나가요.", "body_small"))
    elif state != "not_enrolled":
        body.append(_muted(stock_errors.APPROVAL_MESSAGES[state]))
    return screen(f"{name} {t.side(o.get('side'))}", *body, bg=BG, max_width=FORM_WIDTH)


@ui_action(ONE, "cancel")
@_plain
def cancel(ctx: UiContext) -> list[Command]:
    """취소 초안을 만든다(취소는 나가지 않는다) → 같은 '주문 확인'과 지문."""
    if code := _no_draft(ctx):
        raise UiError(stock_errors.APPROVAL_MESSAGES[code])
    o = _stock(ctx).orders_desk.draft_cancel(ctx.user.id, ctx.params.get("id", ""), made_on=ctx.device_platform)
    _tell(ctx, o)
    return [navigate(CONFIRM, id=o.id, via=VIA)]


# ---- 확인 필요 풀기 ---------------------------------------------------------------


@ui_screen(UNKNOWN)
@_with_key("확인 필요")
def unknown_screen(ctx: UiContext) -> dict:
    stock, me = _stock(ctx), ctx.user.id
    now = _now(ctx)
    o = stock.orders_desk.get(me, _int_param(ctx, "id"))
    if o.status != "unknown":
        return screen("확인 필요", *_confirm_body(ctx, o, None), bg=BG, max_width=FORM_WIDTH)
    body: list[Node | None] = [_order_card(o, "확인 필요", "human", True, True)]
    found = _grab(c=lambda: stock.orders_desk.candidates(me, o.id))["c"]
    picked = _PICKS.get((me, o.id))
    cancel_kind = o.kind in ("cancel", "modify")
    sure = "이 기록을 '확인함'으로 바꿀까요? 주문이 다시 나가지는 않아요."
    if isinstance(found, StockError):
        body.append(_stop(found.message))
        found = []
    elif cancel_kind:
        body += [section("정정하려던 주문의 지금 모습" if o.kind == "modify" else "취소하려던 주문의 지금 모습"), card(*[list_item(f"{t.side(x.get('side'))} {t.count(x.get('quantity'))} · {_price_short(x)}",
                                                       supporting=f"{t.when(t.at_text(x.get('orderedAt')), now)} · {t.order_state(x)}") for x in found],
                                              padding="none", spacing="none")]
    elif found:
        body += [section("토스에 있는 비슷한 주문 — 하나를 골라 주세요"), card(*[_candidate(x, picked) for x in found], padding="none", spacing="none")]
    else:
        body.append(_muted("토스에 비슷한 주문이 없어요."))
    if cancel_kind:
        body.append(button("토스 앱에서 확인했어요", call("close", confirm=sure, id=o.id), variant="outlined", width="fill"))
    else:
        chosen = picked in {x.get("orderId") for x in found}
        body += [button("고른 주문이 맞아요", call("match", confirm="고른 주문이 이 주문이 맞나요? 주문이 다시 나가지는 않아요.", id=o.id, pick=picked or ""),
                        enabled=None if chosen else False, width="fill"),
                 button("없어요 · 토스 앱에서 확인했어요", call("close", confirm=sure, id=o.id), variant="outlined", width="fill")]
    what = {"buy": "막아 둔 매수가", "sell": "막아 둔 매도가", "modify": "막아 둔 정정이"}.get(o.kind, "막아 둔 취소가")
    body.append(_muted(f"누르면 확인 창이 한 번 더 떠요. 이 기록이 '확인함'이 되고 {what} 풀려요. 여기서 주문이 다시 나가지는 않아요."))
    return screen("확인 필요", *body, bg=BG, max_width=FORM_WIDTH)


def _candidate(x: dict[str, Any], picked: str | None) -> Node:
    at = t.at_text(x.get("orderedAt"))
    when = f"{t.clock(at)}:{at.second:02d}" if at else "시각 모름"
    on = picked is not None and x.get("orderId") == picked
    kind = "시장가" if x.get("orderType") == "MARKET" else "지정가"
    return list_item(f"{t.side(x.get('side'))} {t.count(x.get('quantity'))} · {_price_short(x)}", supporting=f"{kind} · {when} · {t.order_state(x)}",
                     leading=icon("dot" if on else "circle", color="accent" if on else "text_muted"), action=call("pick", pick=x.get("orderId")))


@ui_action(UNKNOWN, "pick")
def pick(ctx: UiContext) -> None:
    _PICKS.put((ctx.user.id, _int_param(ctx, "id")), str(ctx.arg("pick") or "")[:200])


def _resolved(ctx: UiContext, toss_order_id: str | None) -> list[Command]:
    order_id = ctx.int_arg("id")
    _stock(ctx).orders_desk.resolve(ctx.user.id, order_id, toss_order_id)
    _PICKS.drop((ctx.user.id, order_id))
    _tell(ctx)
    return [toast("확인했어요"), back()]


@ui_action(UNKNOWN, "match")
@_plain
def match(ctx: UiContext) -> list[Command]:
    return _resolved(ctx, str(ctx.arg("pick") or "-"))


@ui_action(UNKNOWN, "close")
@_plain
def close(ctx: UiContext) -> list[Command]:
    return _resolved(ctx, None)


# ---- 증권 키 -------------------------------------------------------------------


@ui_screen(KEY)
def key_screen(ctx: UiContext) -> dict:
    stock, me = _stock(ctx), ctx.user.id
    at = stock.registered_at(me)
    if at is None:
        return _no_key("증권 키")
    try:
        kind = stock.account_kind(me)
    except StockError:
        kind = ""
    made = t.day(at.replace(tzinfo=UTC).astimezone(checks.KST))
    return screen("증권 키",
                  card(list_item("등록됨", supporting=f"{made} · {t.account(kind)} 계좌 1개" if kind else made, trailing=status("쓰는 중", "live")),
                       padding="none", spacing="none"),
                  button("새 키로 바꾸기", navigate(KEY_EDIT), variant="outlined", width="fill"),
                  button("키 지우기", call("remove", confirm="증권 키를 지울까요? 보유·주문을 볼 수 없게 돼요."), variant="danger", width="fill"),
                  _muted("지우면 보유·주문을 볼 수 없어요. 확인을 기다리던 주문은 취소돼요. 토스증권에서도 키를 폐기해 주세요."), bg=BG, max_width=FORM_WIDTH)


@ui_action(KEY, "remove")
@_plain
def remove(ctx: UiContext) -> list[Command]:
    try:
        _stock(ctx).remove(ctx.user.id, accept_unknown=ctx.arg("accept") == 1)
    except StockError as e:
        if e.code != "order_unknown":
            raise
        return [call("remove", confirm=f"{e.message}. 그래도 지울까요?", accept=1)]
    _HELD.drop((ctx.user.id,))
    _tell(ctx)
    return [toast("키를 지웠어요"), reload()]


def _edit_screen(ctx: UiContext, error: str | None = None, accounts: list[tuple[str, str]] | None = None) -> dict:
    """값은 되채우지 않는다 — 실패해도 빈 칸이다."""
    return screen("증권 키 등록",
                  card(text("먼저 준비할 것", style="title_medium"),
                       _muted("1. 토스증권 웹 거래 화면 › 설정 › Open API에서 키를 만들어요."),
                       _muted("2. 같은 곳의 허용 IP 관리에 아래 서버 주소를 넣어요. 키마다 따로 넣어야 해요."), _ip_card(ctx)),
                  _stop(error),
                  *([section("계좌"), chips("account", accounts, ""), _muted("계좌를 고르고 키를 다시 적어 주세요")] if accounts else []),
                  text_field("client_id", label="Client ID", keyboard="password"), text_field("client_secret", label="Client Secret", keyboard="password"),
                  _muted("이 키는 나만 써요. 저장하면 다시 볼 수 없어요. 이 서버 관리자는 기술적으로 키를 풀 수 있어요.", "body_small"),
                  button("확인하고 등록", call("save"), width="fill"),
                  _muted("누르면 계좌 조회로 키를 확인해요. 틀리면 저장하지 않아요.", "body_small"), bg=BG, max_width=FORM_WIDTH)


@ui_screen(KEY_EDIT)
def key_edit_screen(ctx: UiContext) -> dict:
    return _edit_screen(ctx)


@ui_action(KEY_EDIT, "save")
def save(ctx: UiContext):
    stock, me = _stock(ctx), ctx.user.id
    account = ctx.text("account")
    try:
        done = stock.register(me, ctx.text("client_id"), ctx.text("client_secret"), int(account) if account.isdigit() else None,
                              accept_unknown=ctx.arg("accept") == 1)
    except StockError as e:
        if e.code == "order_unknown":  # 폼은 앱에 그대로 있다 — 확인하면 같은 값으로 다시 온다
            return [call("save", confirm=f"{e.message}. 그래도 바꿀까요?", accept=1)]
        return _edit_screen(ctx, e.message)
    if not done.saved:
        return _edit_screen(ctx, accounts=[(str(a.seq), f"{t.account(a.kind)} · 끝 {a.tail}") for a in done.accounts])
    _HELD.drop((me,))
    _refresh_listings(ctx)
    _tell(ctx)
    return [toast("등록했어요"), back()]


# ---- 주문용 휴대폰 -----------------------------------------------------------------


def _answer(ctx: UiContext) -> dict[str, Any]:
    """앱이 보낸 {"ok"}. {"error"}면 그 이유로 거절하고, 열쇠가 무효라는 이유면 이 기기의 등록을 지운다."""
    ok = ctx.arg("ok")
    if isinstance(ok, dict):
        return ok
    code = app_error(ctx.arg("error"))
    if code in KEY_LOST:
        _stock(ctx).phones.key_lost(ctx.user.id, ctx.device_id)
    raise ApprovalError(code)


def _sign(purpose: str, ref: str, digest: str, expires_ms: int, key_id: int, title: str, body: str, next_: str, carry: dict[str, Any]) -> Command:
    return {"type": "stock_key", "op": "sign", "purpose": purpose, "ref": ref, "digest": digest, "expires_ms": expires_ms, "key_id": key_id,
            "title": title, "text": body, "next": next_, "carry": carry}


def _phone_dates(p, now: datetime) -> str:
    used = f" · 마지막 사용 {t.when(t.at_ms(p.used_ms), now)}" if p.used_ms else ""
    return f"등록 {t.day(t.at_ms(p.created_ms))}{used}"


def _release_button(p, variant: str, **kw: Any) -> Node:
    return button("해제", call("release", confirm=f"{p.label}을(를) 주문용 휴대폰에서 해제할까요?", id=p.id), variant=variant, **kw)


def _phone_list(phones: list, now: datetime) -> Node:
    return card(*[list_item(p.label, supporting=_phone_dates(p, now), trailing=_release_button(p, "danger")) for p in phones], padding="none", spacing="none")


@ui_screen(DEVICE)
def device_screen(ctx: UiContext) -> dict:
    now = _now(ctx)
    state, note = device_state(ctx), _notice(_place(ctx))
    phones = _stock(ctx).phones.phones(ctx.user.id, ctx.device_id)
    if state == "platform":
        body: list[Node | None] = [_muted(stock_errors.APPROVAL_MESSAGES["platform"]), section("등록된 휴대폰"),
                                   _phone_list(phones, now) if phones else _muted("등록된 휴대폰이 없어요.")]
        return screen("주문용 휴대폰", *body, bg=BG, max_width=FORM_WIDTH)
    here, others = next((p for p in phones if p.here), None), [p for p in phones if not p.here]
    if state in ("update", "remote_control"):  # 이 기기에서는 등록도 시험도 할 수 없다
        note = (state, stock_errors.APPROVAL_MESSAGES[state])
    if here:
        mine = card(status("등록됨", "live"), text(f"이 휴대폰 · {here.label}", style="title_medium"), _muted(_phone_dates(here, now)),
                    *_notice_card(note, enroll=False),
                    row(button("지문 시험", call("test_begin"), variant="outlined", enabled=None if state == "ready" else False, weight=1),
                        _release_button(here, "danger", weight=1), spacing="sm", width="fill"))
    else:
        code = note[0] if note else None
        label = "이 휴대폰 등록하기" if code is None or code in NEED_ENROLL or code == "locked" else "다시 해 보기"
        mine = card(status("등록 안 됨", "idle"), text("이 휴대폰", style="title_medium"),
                    _muted("등록하면 이 휴대폰의 지문으로 주문할 수 있어요. 구글 계정을 한 번 고르고 지문을 한 번 대요. 주문은 나가지 않아요."),
                    *_notice_card(note, enroll=False),
                    None if code in NO_RETRY or state != "not_enrolled" else button(label, call("enroll_begin"), width="fill"))
    body = [mine, None if here else _muted("지문은 이 휴대폰 밖으로 나가지 않아요. 휴대폰 잠금 번호로는 주문할 수 없어요.", "body_small")]
    if others:
        body += [section("내 다른 휴대폰"), _phone_list(others, now), _muted("잃어버린 휴대폰은 여기서 해제해 주세요. 지문 없이 돼요.", "body_small")]
    return screen("주문용 휴대폰", *body, bg=BG, max_width=FORM_WIDTH)


@ui_action(DEVICE, "enroll_begin")
@_guarded
def enroll_begin(ctx: UiContext) -> list[Command]:
    once: Once = _stock(ctx).phones.enroll_begin(ctx.user.id, ctx.device_id)
    return [{"type": "stock_key", "op": "enroll", "nonce": once.nonce, "expires_ms": once.expires_ms,
             "title": ENROLL_TITLE, "text": ENROLL_TEXT, "next": "enroll_finish", "carry": {}}]


@ui_action(DEVICE, "enroll_finish")
@_guarded
def enroll_finish(ctx: UiContext) -> list[Command]:
    user_id, device_id, messenger = ctx.user.id, ctx.device_id, ctx.app.state.messenger
    phone = _stock(ctx).phones.enroll_finish(user_id, device_id, _answer(ctx), ENROLL_TEXT, ctx.app.state.google_verifier.claims)

    async def tell_my_other_devices() -> None:
        at = t.clock(_now(ctx))
        try:
            messenger.send(user_id, "주문용 휴대폰이 등록됐어요", f"{phone.label} · 오늘 {at}. 내가 한 게 아니면 눌러서 해제해 주세요.", kind="stock",
                           exclude_device=device_id, link={"menu": "stock", "route": DEVICE, "params": "{}"})
        except Exception:
            log.exception("stock approver: 등록 알림을 보내지 못함")

    ctx.after.append(tell_my_other_devices)
    _tell(ctx)
    return [toast("등록했어요. 이제 이 휴대폰으로 주문할 수 있어요"), reload()]


@ui_action(DEVICE, "test_begin")
@_guarded
def test_begin(ctx: UiContext) -> list[Command]:
    once: Once = _stock(ctx).phones.test_begin(ctx.user.id, ctx.device_id)
    return [_sign("test", once.nonce, "-", once.expires_ms, once.key_id, TEST_TITLE, TEST_TEXT, "test_finish", {})]


@ui_action(DEVICE, "test_finish")
@_guarded
def test_finish(ctx: UiContext) -> list[Command]:
    _stock(ctx).phones.test_finish(ctx.user.id, ctx.device_id, _answer(ctx), TEST_TEXT)
    return [toast("지문 확인이 잘 돼요"), reload()]


@ui_action(DEVICE, "release")
def release(ctx: UiContext) -> list[Command]:
    """해제는 어느 기기에서나 지문 없이 된다 — 휴대폰을 잃어버렸을 때 PC에서 푼다."""
    _stock(ctx).phones.release(ctx.user.id, ctx.int_arg("id"))
    _NOTICES.drop(_place(ctx))
    _tell(ctx)
    return [reload()]
