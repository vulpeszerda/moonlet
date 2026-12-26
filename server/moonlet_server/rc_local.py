"""원격 조종 로컬 창구: 같은 프로세스 안에서 127.0.0.1:<rc_local_port>에 따로 여는 작은 앱.

공개 앱(8790, Cloudflare Tunnel)에는 /rc/*가 없다. 연결 목록(ConnectionHub)이 메모리에 있어 같은 프로세스여야 한다.
  GET  /rc/devices                → [기기…]
  POST /rc/devices/{ref}/do       {"op","args","secret","actor","origin"} → {"ok":true,"data":{…}}
  GET  /rc/log?n=20               → [기록…] (최근 것부터)
  GET  /compute/workers           → [계산 작업자로 알린 기기의 스위치·멈춤·아는 종류…] (compute.py workers())
  GET  /screen/devices            → [화면을 볼 수 있는 집주인 기기…] (최근에 쓴 것부터, screen.py)
  POST /screen/get                {"device","mode"} → {"ok":true,"data":{사진 base64 + 화면 정보}}
실패는 {"error": 코드, "detail": 한국어 한 줄}. 인증은 토큰 파일 값을 `Authorization: Bearer`로.
"""

import asyncio
import contextlib
import hmac
import logging
import os
import secrets
import socket
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .rc import RcError

log = logging.getLogger(__name__)


def ensure_token(path: str) -> str:
    """토큰 파일을 읽는다. 없으면 무작위 값으로 만든다(0600). 내용은 로그·응답에 쓰지 않는다."""
    file = Path(path).expanduser()
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
        log.warning("원격 조종 로컬 토큰을 새로 만들었습니다: %s", file)
    token = file.read_text().strip()
    if len(token) < 16:
        raise RuntimeError(f"원격 조종 토큰이 너무 짧습니다: {file}")
    return token


class DoRequest(BaseModel):
    op: str = Field(min_length=1, max_length=16)
    args: dict[str, Any] = {}
    secret: bool = False
    actor: str = Field(default="ai", max_length=64)  # 표시 이름일 뿐(부른 쪽이 고름)
    origin: dict[str, Any] = Field(default_factory=dict, max_length=8)  # 요청 출처 — rc.clean_origin이 정한 칸만 남김(#834)


class ScreenGetRequest(BaseModel):
    device: str = Field(default="", max_length=128)  # 비우면 가장 최근에 쓴 기기
    mode: str = Field(default="auto", max_length=8)  # auto | live | last


def create_rc_local_app(public_app: FastAPI, token: str) -> FastAPI:
    app = FastAPI(title="Moonlet 원격 조종(로컬)", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        given = request.headers.get("authorization", "")
        if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            return JSONResponse({"error": "unauthorized", "detail": "로컬 토큰이 없거나 틀립니다"}, status_code=401)
        return await call_next(request)

    def rc():
        return public_app.state.rc

    @app.get("/rc/devices")
    def devices() -> list[dict]:
        return rc().devices()

    @app.post("/rc/devices/{ref}/do")
    async def do(ref: str, body: DoRequest):
        try:
            data = await rc().run("" if ref == "-" else ref, body.op, body.args, secret=body.secret, actor=body.actor,
                                   origin=body.origin)
        except RcError as e:
            return JSONResponse({"error": e.code, "detail": e.detail}, status_code=e.status)
        return {"ok": True, "data": data}

    @app.get("/rc/log")
    def recent(n: int = 20) -> list[dict]:
        return rc().recent(n)

    # 계산 작업자 PC의 상태(compute.py, LEADER-1490) — 읽기만, 작업 넣기는 열지 않는다. 큐는 이벤트 루프에서만 만지니 async로 둔다(스레드로 안 보냄)
    @app.get("/compute/workers")
    async def compute_workers() -> list[dict]:
        return public_app.state.compute.workers()

    # 그리핀 화면 보기(screen.py, LEADER-1029) —세션 엔진 훅(ccengine/screen.py)이 부른다
    @app.get("/screen/devices")
    def screen_devices() -> list[dict]:
        return public_app.state.screen.devices()

    @app.post("/screen/get")
    async def screen_get(body: ScreenGetRequest):
        try:
            data = await public_app.state.screen.get(body.device, body.mode)
        except RcError as e:
            return JSONResponse({"error": e.code, "detail": e.detail}, status_code=e.status)
        return {"ok": True, "data": data}

    # 부동산 계산기 노바 도구(LEADER-1047, UX-302) — 엔진 훅 `/v1/hook/calc`(ccengine/calcdesk.py)가 부른다.
    # 손 계산과 같은 길(같은 API 키·한도, 같은 _FORMS·_RESULTS)을 타게 계산은 이 서버 프로세스에서 한다. 노바 계산기 대화는 집주인만이라 집주인 몫으로 든다
    @app.post("/calc/{op}")
    async def calc(op: str, body: CalcRequest):
        from .home_re import store as home_store
        from .ui.registry import UiError
        from .ui.screens import calc as calc_ui
        try:
            if op == "list":
                return {"ok": True, "data": {"calcs": calc_ui.catalog()}}
            if op == "describe":
                return {"ok": True, "data": calc_ui.describe(body.slug)}
            if op == "calculate":
                owner = _owner_id(public_app)
                if owner is None:
                    return JSONResponse({"error": "no_owner", "detail": "집주인 계정이 없어요"}, status_code=409)
                return {"ok": True, "data": await calc_ui.nova_calculate(owner, body.slug, body.values)}
            if op in home_store.OPS:
                # 우리 집 부동산 대장(LEADER-1434, DV-16923) — 엔진이 대상 `home_re`(집주인만 여는 노바)인지 봤다. 집주인 대장을 다룬다.
                # 쓰기는 다시 계산(외부 API, asyncio.run)까지 하니 스레드에서. 쓰면 첫 화면을 연 기기가 다시 받게 알린다
                owner = _owner_id(public_app)
                if owner is None:
                    return JSONResponse({"error": "no_owner", "detail": "집주인 계정이 없어요"}, status_code=409)

                def run() -> dict:
                    from .people.dates import today_kst
                    with public_app.state.db.open() as s:
                        return home_store.nova(s, owner, op, body.args, today_kst())

                data = await asyncio.to_thread(run)
                if data.get("ok") and op in home_store.WRITE_OPS:
                    try:
                        await public_app.state.hub.broadcast({"type": "ui", "topics": ["home_re"]}, user_ids={owner})
                    except Exception:  # 화면 갱신 알림은 덤
                        log.warning("home_re: 갱신 알림을 보내지 못함")
                return {"ok": True, "data": data}
        except UiError as e:
            return {"ok": True, "data": {"ok": False, "error": str(e)}}
        return JSONResponse({"error": "bad_op", "detail": "op는 list·describe·calculate·home_*예요"}, status_code=404)

    # 주식 노바 도구(LEADER-1141, UX-334) — 엔진 훅 `/v1/hook/stock`(ccengine/stockdesk.py)이 부른다. 조회는 주식 화면과 같은 service 함수,
    # 주문은 초안만(ui/screens/stock_nova.py). 노바 주식 대화는 집주인만이라 집주인 몫으로 든다. 토스는 동기라 스레드에서
    @app.post("/stock/{op}")
    async def stock(op: str, body: StockRequest):
        from .ui.screens import stock_nova
        owner = _owner_id(public_app)
        if owner is None:
            return JSONResponse({"error": "no_owner", "detail": "집주인 계정이 없어요"}, status_code=409)
        args = body.model_dump(exclude_none=True)
        data = await asyncio.to_thread(stock_nova.run, public_app.state.stock, owner, op, args)
        if op in ("draft_order", "draft_cancel", "draft_modify") and isinstance(data.get("id"), int):
            await stock_nova.announce(public_app, owner, data["id"])
        if op == "draft_mandate" and isinstance(data.get("id"), int):
            await stock_nova.tell_home(public_app, owner)
        if op in ("watchlist_add", "watchlist_remove") and data.get("ok"):  # 관심 종목 화면을 연 기기가 다시 받게(LEADER-1356)
            await stock_nova.tell_home(public_app, owner, ["stock/watch", "stock/report"])
        if op == "draft_alert" and "alert" in data:  # 가격 알림 목록을 연 기기가 다시 받게(LEADER-1354 8번)
            await stock_nova.tell_home(public_app, owner, ["stock/alerts"])
        return {"ok": True, "data": data}

    # 생일·기념일 노바 도구(LEADER-1344, UP-397) — 엔진 훅 `/v1/hook/people`(ccengine/peopledesk.py)이 부른다. 엔진이 세션 대상
    # (`people:u<사람>[:<카드>]`)을 그대로 넘기고, 여기서 그 사람 목록만 다룬다(그 사람에게 메뉴가 꺼졌으면 거절). 쓰기의 확인 말은 엔진이 봤다
    @app.post("/people/{op}")
    async def people(op: str, body: PeopleRequest):
        from .nova_packs import PEOPLE, parse_people
        from .people import dates as people_dates
        from .people import store as people_store
        from .views import granted_keys
        found = parse_people(body.target)
        if found is None:
            return {"ok": True, "data": {"ok": False, "error": "이 대화는 생일·기념일 목록을 볼 수 없다"}}
        uid = found[0]

        def run() -> dict:
            from .models import User
            with public_app.state.db.open() as s:
                user = s.get(User, uid)
                if user is None or PEOPLE not in granted_keys(user):
                    return {"ok": False, "error": "이 사람에게는 생일·기념일 메뉴가 꺼져 있다 — 그대로 알려라"}
                return people_store.nova(s, uid, op, body.args, people_dates.today_kst())

        data = await asyncio.to_thread(run)
        if data.get("ok") and op in people_store.WRITE_OPS:
            try:
                await public_app.state.hub.broadcast({"type": "ui", "topics": [PEOPLE, "home"]}, user_ids={uid})
            except Exception:  # 화면 갱신 알림은 덤 — 실패해도 도구 결과는 그대로
                log.warning("people: 갱신 알림을 보내지 못함")
        return {"ok": True, "data": data}

    # 요리 노바 도구(LEADER-1358, UX-432) — 엔진 훅 `/v1/hook/cooking`(ccengine/cookingdesk.py)이 부른다. 요리 노바는 집주인만이라
    # 집주인 몫으로 든다. 장보기는 요리 화면 [할 일에 n개 넣기]와 같은 함수(cooking.put_shopping), 갱신 알림도 버튼과 같은 길(audience.announce)
    @app.post("/cooking/{op}")
    async def cooking_op(op: str, body: PeopleRequest):
        from . import cooking
        from .nova_packs import COOKING, parse_cooking
        from .ui import audience
        if parse_cooking(body.target) is False:
            return {"ok": True, "data": {"ok": False, "error": "이 대화는 레시피북을 볼 수 없다"}}
        owner = _owner_id(public_app)
        if owner is None:
            return JSONResponse({"error": "no_owner", "detail": "집주인 계정이 없어요"}, status_code=409)

        def run() -> dict:
            with public_app.state.db.open() as s:
                return cooking.nova(s, owner, op, body.args)

        data = await asyncio.to_thread(run)
        if data.get("ok") and op == "add_shopping":
            try:
                await audience.announce(public_app, {COOKING, "checklist"}, COOKING)
            except Exception:  # 화면 갱신 알림은 덤 — 실패해도 도구 결과는 그대로
                log.warning("cooking: 갱신 알림을 보내지 못함")
        return {"ok": True, "data": data}

    # 파일 노바 도구(LEADER-1361 3번, UX-434) — 엔진 훅 `/v1/hook/files`(ccengine/filesdesk.py)이 부른다. 엔진이 노바 파일 대상과
    # 쓰기의 확인 말(owner_said)을 봤다. 파일 메뉴는 집주인 것이라 집주인 몫으로 파일 화면과 같은 길을 부른다(files_log 한 줄, by nova)
    @app.post("/files/{op}")
    async def files(op: str, body: FilesRequest):
        from . import files_nova
        from .nova_packs import FILES, place_target_ok
        if not (place_target_ok(body.target) and body.target.split(":", 1)[0] == FILES):
            return {"ok": True, "data": {"ok": False, "error": "이 대화는 파일을 다룰 수 없다"}}
        owner = _owner_id(public_app)
        if owner is None:
            return {"ok": True, "data": {"ok": False, "error": "집주인 계정이 없어요"}}
        data = await files_nova.run(public_app, owner, op, body.args, body.session)
        if (op in files_nova.WRITE_OPS or op in ("tidy_close", files_nova.BUNDLE)) and data.get("ok"):  # 정리안을 끝내면 첫 화면 줄도 사라지게
            # 넓은 창에서 옆 칸에 남은 폴더 화면이 다시 읽게(앱 FilesNova.TOPIC). 휴대폰은 폴더로 돌아올 때 다시 읽는다
            try:
                await public_app.state.hub.broadcast({"type": "ui", "topics": [files_nova.TOPIC]}, user_ids={owner})
            except Exception:  # 화면 갱신 알림은 덤 — 실패해도 도구 결과는 그대로
                log.warning("files: 갱신 알림을 보내지 못함")
        return {"ok": True, "data": data}

    # 주간 정리안을 손으로 한 번(명세 UX-435 6절 "운영에서 예약을 한 번 손으로 돌려") — 맥미니 로컬 창구 토큰으로만.
    # notify=false면 정리안만 만들고 알림은 보내지 않는다. → {id | null}(정리할 것이 없으면 null)
    @app.post("/files/tidy/run")
    async def tidy_run(body: TidyRunRequest):
        owner = _owner_id(public_app)
        if owner is None:
            return JSONResponse({"error": "no_owner", "detail": "집주인 계정이 없어요"}, status_code=409)
        tid = await public_app.state.files_tidy.run(owner, notify=body.notify)
        return {"ok": True, "data": {"id": tid}}

    return app


class TidyRunRequest(BaseModel):
    notify: bool = False


class FilesRequest(BaseModel):
    target: str = Field(default="", max_length=200)
    args: dict[str, Any] = {}
    session: int | None = None  # 엔진 대화 번호 — 이 휴대폰 파일 읽기가 그 대화를 연 기기를 찾는다(LEADER-1360)


class PeopleRequest(BaseModel):  # 생일·기념일·요리 노바 도구 — 세션 대상과 도구 인자
    target: str = Field(default="", max_length=60)
    args: dict[str, Any] = {}


class StockRequest(BaseModel):
    text: str | None = Field(default=None, max_length=50)
    symbol: str | None = Field(default=None, max_length=20)
    side: str | None = Field(default=None, max_length=4)
    quantity: str | None = Field(default=None, max_length=12)
    order_type: str | None = Field(default=None, max_length=6)
    price: str | None = Field(default=None, max_length=30)
    status: str | None = Field(default=None, max_length=6)
    # 위임장 초안(draft_mandate)
    sides: str | None = Field(default=None, max_length=4)
    max_quantity: str | None = Field(default=None, max_length=12)
    price_min: str | None = Field(default=None, max_length=30)
    price_max: str | None = Field(default=None, max_length=30)
    day_count: str | None = Field(default=None, max_length=12)
    day_amount: str | None = Field(default=None, max_length=30)
    until: str | None = Field(default=None, max_length=10)
    owner_said: str | None = Field(default=None, max_length=500)
    # 뉴스(news) 기사 수·공시(filings) 수
    count: str | None = Field(default=None, max_length=3)
    # 과거 주가(price_history) 달력 일수
    days: str | None = Field(default=None, max_length=4)
    # 실현손익(realized_pnl) 연도 · 취소·정정 초안(draft_cancel·draft_modify)의 토스 주문 번호(LEADER-1354)
    year: str | None = Field(default=None, max_length=4)
    order_id: str | None = Field(default=None, max_length=200)
    # 가격 알림(draft_alert)의 종류·값 · 일정(schedule)의 달 "2026-12"(LEADER-1354 8·10번)
    kind: str | None = Field(default=None, max_length=8)
    value: str | None = Field(default=None, max_length=30)
    month: str | None = Field(default=None, max_length=7)


class CalcRequest(BaseModel):
    slug: str = Field(default="", max_length=40)
    values: dict[str, Any] = {}
    args: dict[str, Any] = {}  # 우리 집 부동산 대장 도구(home_*)의 인자


def _owner_id(public_app: FastAPI) -> int | None:
    from sqlalchemy import select

    from .models import User
    with public_app.state.db.open() as session:
        return session.scalar(select(User.id).where(User.is_owner.is_(True)).order_by(User.id).limit(1))


class _EmbeddedServer(uvicorn.Server):
    """바깥 uvicorn 안에서 도는 두 번째 서버. 시그널 처리기를 건드리지 않아야 launchd 재시작(SIGTERM)을 바깥 서버가 받는다."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield

    def install_signal_handlers(self) -> None:  # 옛 uvicorn 이름
        pass


class LocalRcServer:
    def __init__(self, public_app: FastAPI, port: int, token: str):
        self.port = port
        # access_log=False를 주지 않는다 — uvicorn이 프로세스 전체가 쓰는 `uvicorn.access` 로거를 비워 바깥 서버의 요청 줄까지 사라진다(#886)
        config = uvicorn.Config(
            create_rc_local_app(public_app, token), host="127.0.0.1", port=port, lifespan="off", log_config=None
        )
        self._server = _EmbeddedServer(config)
        self._task: asyncio.Task | None = None

    def start(self) -> bool:
        """127.0.0.1에만 묶는다. 포트를 못 열면 기능만 꺼지고 본 서버는 그대로 뜬다."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", self.port))
        except OSError as e:
            sock.close()
            log.error("원격 조종 로컬 포트 %s를 못 열었습니다(기능 꺼짐): %s", self.port, e)
            return False
        sock.set_inheritable(True)
        self._task = asyncio.get_running_loop().create_task(self._server.serve(sockets=[sock]))
        log.info("원격 조종 로컬 창구: http://127.0.0.1:%s/rc", self.port)
        return True

    async def stop(self) -> None:
        if self._task is None:
            return
        self._server.should_exit = True
        try:
            await asyncio.wait_for(self._task, 5)
        except Exception as e:
            log.info("원격 조종 로컬 창구 종료: %s", e)
            self._server.force_exit = True
