import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from .agent_updates import AgentUpdates
from .bootstrap import seed
from .cc import CcWatcher, EngineClient
from .claude_login import ClaudeLoginManager
from .config import Settings, check_startup, get_settings
from .crash_report import init_sentry
from .compute import ComputeQueue
from .db import Database
from .files import FilesError, Transfers, tmp_dir_for
from .files_bridge import LocalBridge
from .files_local import LocalFiles
from .files_remote import RemoteFiles
from .gpu_watch import GpuWatch
from .morning import MorningBrief
from .harden import SecurityHeaders, private_log_fds, private_paths, sqlite_dir
from .messaging import Messenger
from .news.scheduler import NewsScheduler
from .notices import NoticeBoard
from .people import gifts as people_gifts
from .people.scheduler import PeopleScheduler
from .push import FcmPushSender, NullPushSender, PushLane, PushSender
from .rc import RemoteControl
from .rc_local import LocalRcServer, ensure_token
from .screen import ScreenView
from .realtime import ConnectionHub
from .release_queue import ReleaseQueue
from .routers import admin, app_updates, auth, cc as cc_router, claude, compute as compute_router, cooking as cooking_router, features, files as files_router, me, messages, news as news_router, novel as novel_router, studio, tf as tf_router, ui, usage, vpn, ws
from .security import GoogleIdTokenVerifier, GoogleVerifier, LoginRateLimiter
from . import nova_packs
from .stock import StockService
from .stock.ai_agent import StockAi
from .stock.ai_agent import claude_ask as stock_ai_ask
from .stock.mandate_runner import MandateRunner, claude_ask
from .stock.alert_watch import AlertWatch
from .tf import TfCli, TfWatcher
from .tools import StudioWatcher, ToolCli
from .ui import chat_ui
from .usage import UsageMiddleware, UsageRecorder
from .usage_rollup import UsageRollup

log = logging.getLogger(__name__)
# uvicorn은 자기 로거만 설정하므로 앱 로거(전달 경로 등)도 보이게 한다.
logging.getLogger("moonlet_server").setLevel(logging.INFO)
if not logging.getLogger().handlers:
    # 시각을 앞에 붙인다 — 없으면 앱 이벤트·엔진 로그와 맞춰 볼 수 없다(DV-480)
    logging.basicConfig(format="%(asctime)s %(levelname)s:     %(name)s %(message)s")


class _HideQuery(logging.Filter):
    """접근 로그에서 모든 길의 쿼리 문자열을 뺀다 — 파일 탐색기 경로(path=…, AR-51 6절)·첨부 서명 링크(u=…&sig=…, issue #832)가
    로그 파일에 남지 않게. 요청 모양은 UsageMiddleware가 따로 남긴다."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) and "?" in args[2]:
            record.args = (*args[:2], args[2].split("?", 1)[0], *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_HideQuery())


class UiGzip:
    """SDUI 응답(/api/ui/*)만 gzip(AR-41 PR-1). Cloudflare 경로는 이미 br로 압축되지만 집 Wi-Fi 경로(Caddy, AR-36)는 압축하지 않았다.
    다른 경로(앱 설치 파일·세션 파일 받기 등)는 이어 받기(Range)·길이가 그대로여야 해서 건드리지 않는다."""

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/ui/"):
            return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)


def _make_push_sender(settings: Settings) -> PushSender:
    if not settings.fcm_credentials_file:
        log.warning("MOONLET_FCM_CREDENTIALS_FILE 미설정: FCM 폴백 없이 웹소켓만 사용합니다")
        return NullPushSender()
    return FcmPushSender(settings.fcm_credentials_file)


def create_app(
    settings: Settings | None = None,
    google_verifier: GoogleVerifier | None = None,
    push_sender: PushSender | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    check_startup(settings)  # 공개된 서명 키·운영 설정의 개발용 로그인으로는 뜨지 않는다(issue #818)
    init_sentry(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url)
        db.create_all()
        # 운영 DB·엔진 데이터(data/cc)·로그 파일을 주인만 읽게(0700/0600, issue #832). 하위 폴더 안은 건드리지 않는다.
        if data_dir := sqlite_dir(settings.database_url):
            private_paths(data_dir, data_dir / "cc")
        private_log_fds()
        with db.open() as session:
            seed(session, settings.owner_email)
        push = push_sender or _make_push_sender(settings)
        app.state.db = db
        app.state.usage = UsageRecorder(db)
        app.state.usage.start()
        chat_ui.set_recorder(app.state.usage)  # 대화 안 UI 블록 이용 기록(UX-286)
        usage_rollup = UsageRollup(settings, db)
        usage_rollup.start()
        news = NewsScheduler(settings, db) if settings.news_watch else None
        if news:
            news.start()
        app.state.stock = StockService(settings, db)  # 주식(LEADER-1081)
        app.state.stock.orders_desk.recover()  # 보내다 꺼진 주문은 확인 필요로. 다시 보내지 않는다
        app.state.hub = ConnectionHub()
        app.state.messenger = Messenger(db, app.state.hub, push, settings.ws_ack_timeout_seconds)
        # 노바 전략 위임장 실행기(LEADER-1141, UP-352 안 1) — KRX 정규장 30분마다 진행 중 위임장의 노바를 한 턴. 위임장이 없으면 DB만 본다
        mandate_runner = app.state.mandate_runner = MandateRunner(app.state.stock, app.state.hub, app.state.messenger,
                                                                  claude_ask(settings, nova_packs.MODEL))
        mandate_runner.start()
        # 가격 알림(정규장 5분마다)·보유 종목 하루 전 알림(20:00 KST) — LEADER-1354 8·10번. 알림이 없으면 DB만 본다
        stock_watch = AlertWatch(app.state.stock, db, app.state.hub, app.state.messenger) if settings.stock_watch else None
        if stock_watch:
            stock_watch.start()
        # 생일·기념일 예약(LEADER-1344, UP-397): 매일 8:55 선물·초안(AI 한 번), 9:00 집주인 Android 알림. 날이 없으면 DB만 본다
        # 화면 [지금 만들기]·[다시 쓰기]도 같은 호출(app.state.people_ask)
        app.state.people_ask = people_gifts.claude(settings, nova_packs.MODEL)
        people_scheduler = PeopleScheduler(db, app.state.hub, app.state.messenger, app.state.people_ask) if settings.people_watch else None
        if people_scheduler:
            people_scheduler.start()
        # 우리 집 부동산 관심 단지 주간 브리핑(DV-16926): 월요일 7:30부터 단지마다 뉴스 요약(AI 한 번)·매수 총비용 → 집주인 Android.
        # 단지를 넣거나 고칠 때 화면이 home_weekly.kick으로 이번 주 것을 바로 만든다. 끄면 None(화면은 만들지 않고 저장만)
        from .home_re import watch as home_watch
        from .home_re.weekly import HomeWeekly
        home_weekly = app.state.home_weekly = HomeWeekly(db, app.state.hub, app.state.messenger, home_watch.claude(settings)) \
            if settings.home_re_watch else None
        if home_weekly:
            home_weekly.start()
        # 우리 집 부동산 정책 영향 알림(LEADER-1434·1435 → DV-16925): 브리핑 '부동산' 이슈 판정 → 대장 세금 다시 계산 → 바뀌면 집주인 Android
        from .home_re.policy import PolicyWatch
        home_policy = PolicyWatch(db, app.state.hub, app.state.messenger, claude_ask(settings, nova_packs.MODEL)) \
            if settings.home_re_watch else None
        if home_policy:
            home_policy.start()
        # 주식 AI 에이전트(LEADER-1356, 결정 UP-405~408): 국장·미장 장 시작 전 찬반 토론(보유 + 관심 종목), 9:00 보유 종목 아침 정리 → 집주인 Android
        stock_ai = StockAi(app.state.stock, app.state.hub, app.state.messenger, stock_ai_ask(settings, nova_packs.MODEL)) \
            if settings.stock_ai_watch else None
        if stock_ai:
            stock_ai.start()
        app.state.claude_login = ClaudeLoginManager(
            settings.claude_bin, settings.claude_config_dir, settings.claude_login_ttl_seconds
        )
        app.state.tf = TfCli(settings)
        app.state.cc = EngineClient(settings)
        # 그리핀이 보낸 지시의 보고·결정은 그 대화로 돌려보낸다(AR-32) — 그래서 tf watch가 엔진 손님을 쥔다
        # 보낸 notice 알림을 기억했다가 해결되면(화면을 엶·결정에 답함) 모든 기기에서 지운다(LEADER-512)
        # 알림 푸시는 한 줄로 뒤에서 보낸다 — 화면 갱신이 FCM을 기다리지 않고, 만들기·지우기 순서는 줄이 지킨다(#587).
        # 메시지 전달(Messenger)은 기기마다 따로 돌며 FCM 결과로 토큰을 정리하므로 줄을 쓰지 않는다.
        lane = app.state.push_lane = PushLane(push)
        notices = app.state.notices = NoticeBoard(db, lane)
        tf_watcher = TfWatcher(settings, db, app.state.hub, lane, cc=app.state.cc, notices=notices) if settings.tf_watch else None
        if tf_watcher:
            tf_watcher.start()
        app.state.studio = ToolCli(settings)
        studio_watcher = StudioWatcher(settings, db, app.state.hub, lane, notices=notices) if settings.studio_watch else None
        if studio_watcher:
            studio_watcher.start()
        cc_watcher = CcWatcher(settings, db, app.state.hub, lane, notices=notices, engine=app.state.cc) if settings.cc_watch else None
        app.state.cc_watcher = cc_watcher  # 서버 동작이 그리핀 목록을 바꾸면 다음 묶음에 cc 이벤트를(cc.touch, DV-922 2단계)
        if cc_watcher:
            cc_watcher.start()
        app.state.agent_updates = AgentUpdates(
            Path(settings.agent_update_file or Path(settings.releases_dir).parent / "agent-updates.json"),
            app.state.cc, db, lane, notices)
        app.state.agent_updates.start()
        gpu_watch = None
        if settings.gpu_watch:  # GPU 디스패처가 멈추면 집주인에게(DV-1843). 알린 사건은 releases_dir 옆 gpu-watch.json
            gpu_watch = GpuWatch(Path.home() / ".local" / "share" / "media-gpu", Path.home() / ".config" / "media-gpu",
                                 Path(settings.releases_dir).parent / "gpu-watch.json", db, app.state.messenger)
            gpu_watch.start()
        # 평일 아침 출근 알림(LEADER-1342, 결정 UP-396) — 8:05 모으고 AI가 고름 → 8:10 집주인 Android. 그날 줄은 홈 카드도 읽는다
        morning_brief = MorningBrief(settings, db, app.state.messenger, app) if settings.morning_watch else None
        if morning_brief:
            morning_brief.start()
        app.state.release_queue.warm()  # 재시작 뒤 첫 '배포 상태' 열기가 git fetch를 기다리지 않게(issue #708)
        app.state.rc = RemoteControl(settings, db, app.state.hub)
        app.state.screen = ScreenView(db, app.state.hub, app)  # 그리핀 화면 보기(LEADER-1029) — 사진은 메모리에만
        # 파일 탐색기(AR-51): 임시 폴더는 releases_dir 옆 files-tmp/(server.env 새 줄 없음). 시작 때 비운다.
        app.state.files = Transfers(tmp_dir_for(settings.releases_dir), db, settings.jwt_secret)
        app.state.files.start()
        app.state.files_local = LocalFiles(app.state.files)
        app.state.files_remote = RemoteFiles(app.state.rc, app.state.files)
        app.state.files_bridge = LocalBridge(db, app.state.hub)  # 파일 노바가 이 휴대폰 파일을 읽는 길(LEADER-1360)
        # 범용 작업 프로토콜(LEADER-1480): 데스크톱 PC에 계산을 빌려 맡기는 줄. 작업 폴더는 releases_dir 옆 compute-jobs/(server.env 새 줄 없음)
        app.state.compute = ComputeQueue(db, app.state.hub, Path(settings.releases_dir).parent / "compute-jobs")
        app.state.compute.start()
        # 파일 노바 주간 정리안(LEADER-1362 3번, UP-418·419) — 기본 일요일 10:00 다운로드·데스크톱 → AI 한 번 → 집주인 Android + 파일 첫 화면 줄
        from .files_tidy import TidyScheduler
        tidy = app.state.files_tidy = TidyScheduler(app, db, app.state.messenger, settings=settings)
        if settings.files_tidy_watch:
            tidy.start()
        rc_local = None
        if settings.rc_local_port:
            rc_local = LocalRcServer(app, settings.rc_local_port, ensure_token(settings.rc_token_file))
            if not rc_local.start():
                rc_local = None
        yield
        if rc_local:
            await rc_local.stop()
        await tidy.close()
        await app.state.compute.close()
        await mandate_runner.close()
        if stock_watch:
            await stock_watch.close()
        if people_scheduler:
            await people_scheduler.close()
        if home_weekly:
            await home_weekly.close()
        if home_policy:
            await home_policy.close()
        if stock_ai:
            await stock_ai.close()
        await app.state.files.close()
        if tf_watcher:
            await tf_watcher.close()
        if studio_watcher:
            await studio_watcher.close()
        if cc_watcher:
            await cc_watcher.close()
        await app.state.agent_updates.close()
        if gpu_watch:
            await gpu_watch.close()
        if morning_brief:
            await morning_brief.close()
        app.state.claude_login.close()
        await app.state.messenger.drain()
        try:
            await asyncio.wait_for(lane.drain(), 10)  # FCM이 멈춰 있어도 종료를 오래 막지 않게
        except asyncio.TimeoutError:
            log.warning("종료: 푸시 줄에 남은 알림을 보내지 못함")
        if isinstance(push, FcmPushSender):
            await push.aclose()
        await usage_rollup.close()
        if news:
            await news.close()
        app.state.usage.stop()
        app.state.stock.close()
        db.engine.dispose()

    # API 문서(/docs·/redoc·/openapi.json)는 개발 설정(dev_auth)에서만 연다 — 운영에서 인증 없이 API 지도가 보이지 않게(issue #832)
    docs = {} if settings.dev_auth else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="Moonlet", version="0.1.0", lifespan=lifespan, **docs)
    app.state.settings = settings
    app.state.release_queue = ReleaseQueue(settings.release_repo)
    app.state.google_verifier = google_verifier or GoogleIdTokenVerifier(settings.google_client_id_list)
    app.state.login_limiter = LoginRateLimiter()

    # 이용 기록은 CORS 안쪽에 둬서 브라우저 사전 요청(OPTIONS)은 남기지 않는다.
    app.add_middleware(UiGzip)
    app.add_middleware(UsageMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SecurityHeaders)  # 가장 바깥 — CORS 사전 요청 응답에도 붙는다(issue #832)
    for module in (auth, me, features, ui, admin, messages, app_updates, vpn, claude, tf_router, studio, cc_router, usage, files_router, news_router, cooking_router, novel_router, compute_router, ws):
        app.include_router(module.router)
    app.include_router(app_updates.public_router)

    @app.exception_handler(FilesError)
    async def files_error(_request, e: FilesError) -> JSONResponse:
        return JSONResponse(e.body(), status_code=e.status)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    # OAuth 동의 화면(Branding)에 등록한 링크.
    @app.get("/privacy", response_class=HTMLResponse)
    def privacy() -> str:
        return _page(
            "Moonlet 개인정보처리방침",
            "Moonlet은 초대받은 가족 구성원만 쓰는 개인용 앱입니다. 로그인에 쓰는 Google 계정의 이메일·이름·프로필 사진과 "
            "앱 안에서 주고받는 메시지만 집주인의 서버에 저장하며, 제3자에게 제공하지 않습니다. "
            "앱을 더 낫게 고치기 위해 앱 사용 기록(어느 화면·기능을 언제 썼는지, 오류)을 집주인의 서버에 30일 동안 보관하며, "
            "바깥 서비스로 보내지 않습니다. "
            "미디어 스튜디오에서 만든 그림은 집주인의 컴퓨터에 저장되고, 서버에는 그 기록의 소유·공유 상태만 남깁니다. "
            "주식 기능에 본인이 등록한 토스증권 키는 암호화해 집주인의 서버에 저장하고, 본인이 쓰는 주식 기능을 위해서만 토스증권에 보냅니다. "
            "주식 주문을 낼 때마다(확인만 만들고 보내지 않은 것도) 종목·매수/매도/취소·수량·가격(금액)·시각·결과와 주문을 적은 기기의 종류(PC·웹·휴대폰)를 집주인의 서버에 저장하고, "
            "주문은 본인이 쓰는 주식 기능을 위해서만 토스증권에 보냅니다. 주문 기록은 구성원에서 삭제될 때 함께 지워집니다. "
            "주문용으로 등록한 휴대폰은 모델 이름·앱 설치 번호·공개 열쇠와 확인값·등록 시각·마지막 사용 시각을 저장하며, "
            "해제하거나 그 휴대폰에서 로그아웃하면 지워집니다. 지문은 서버에 오지 않습니다. "
            "삭제를 원하면 집주인에게 요청하세요.",
        )

    @app.get("/terms", response_class=HTMLResponse)
    def terms() -> str:
        return _page("Moonlet 이용약관", "Moonlet은 집주인이 초대한 가족만 쓸 수 있는 비공개 서비스입니다.")

    return app


def _page(title: str, body: str) -> str:
    return f"<!doctype html><meta charset=utf-8><title>{title}</title><h1>{title}</h1><p>{body}</p>"


app = create_app()
