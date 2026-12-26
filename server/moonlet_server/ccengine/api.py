"""엔진 HTTP API(설계 5절). 127.0.0.1에만 묶는다.

토큰 두 개: 서버 토큰(`/v1/*`, 훅 제외) · 훅 토큰(`/v1/hook/*`만, 엔진이 켤 때마다 새로 만들어 자식 env로만 넘긴다).
훅 토큰을 따로 두는 까닭: 세션 안의 Claude가 자기 질문에 스스로 답하는 API를 못 부르게.
실패는 `{"error": 코드, "detail": 한국어 한 줄}`.
"""

import asyncio
import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import VERSION, calcdesk, cookingdesk, filesdesk, menus, newsconf, peopledesk, rpdesk, rpsave, stockdesk
from . import files as filestore
from .backends import BACKENDS
from .backends import view as backends_view
from .config import EngineConfig
from .runner import Engine, EngineError, cron_preview
from .workspace import is_git_top
from .store import GRIFFIN, Store

MAX_FILES = 20  # 한 메시지에 붙이는 파일(DV-432 — 앱이 하나씩 맡기고 id만 보낸다)


def ensure_token(path: Path) -> str:
    """토큰 파일을 읽는다. 없으면 무작위 값으로 만든다(0600). 내용은 로그·응답에 쓰지 않는다(rc_local.ensure_token과 같은 규칙)."""
    path = path.expanduser()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
    token = path.read_text().strip()
    if len(token) < 16:
        raise RuntimeError(f"세션 엔진 토큰이 너무 짧습니다: {path}")
    return token


class RepoIn(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    name: str = Field(default="", max_length=60)


class SenderIn(BaseModel):
    """가족 대화(기사 토론 노바, LEADER-1177)의 사람 — 서버가 싣는다. tf 티켓 경유·스레드 노트에 남기고, tf 도구·깨우기 글을 가족용으로."""
    id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=60)
    menu: str = Field(min_length=1, max_length=30)


class HarnessIn(BaseModel):
    """griffin 밖 소속 세션의 읽기 전용 하네스(#571 3단계, docs/chat-core.md "하네스 계약"). 서버 플러그인이 턴마다 다시 만들어 싣는다.
    엔진은 이 값으로 argv를 만들되 권한은 늘 읽기 전용으로 고정한다(runner.READ_TOOLS 밖 도구는 거절)."""
    prompt: str = Field(max_length=400_000)  # CLI 기본 시스템 프롬프트 뒤에 덧붙일 글(모듈 프롬프트 전문)
    model: str | None = Field(default=None, max_length=100)
    cwd: str = Field(min_length=1, max_length=1000)
    # 개수는 크기 막이일 뿐 — 실을 수 있는 도구는 소속·대상마다 profile.limit이 정한다. 주식 노바 = 팩 10 + tf 5(DV-3745, test_nova가 모든 팩을 맞댄다)
    tools: list[str] = Field(default_factory=list, max_length=40)
    sender: SenderIn | None = None  # 집주인 대화면 없음


class SessionIn(BaseModel):
    repo_id: int = 0  # backend가 레포를 고르는 것(pick == "repo")일 때만
    text: str = Field(default="", max_length=20000)  # 맡긴 파일만으로 시작할 때는 비어도 된다(DV-432)
    files: list[str] = Field(default_factory=list, max_length=MAX_FILES)
    model: str | None = Field(default=None, max_length=100)
    effort: str | None = Field(default=None, max_length=20)
    tf_root: str | None = Field(default=None, max_length=40)  # tf 티켓에서 이어 얘기하기(AR-32 4.6)
    title: str = Field(default="", max_length=200)  # 비면 첫 메시지로(이어 얘기하기는 첫 메시지가 링크뿐이라 따로 준다, LEADER-618)
    backend: str = Field(default="claude", max_length=20)
    system_prompt: str | None = Field(default=None, max_length=20000)
    worktree: bool = False  # 새 대화 화면 브랜치 칩의 [새 worktree에서 시작](DV-608) — 에이전트 세션(LEADER-623)
    cid: str | None = Field(default=None, max_length=120)  # 요청 ID(서버: `<사용자>:<앱 cid>`) — 같은 ID는 세션 하나(#590)
    # 소속(#571 3단계): griffin 밖 소속은 하네스를 함께 받는다 — 소속만 붙이고 그리핀 하네스로 도는 세션이 생기지 않게
    scope: str = Field(default=GRIFFIN, max_length=40)
    target: str = Field(default="", max_length=200)
    harness: HarnessIn | None = None
    context: str = Field(default="", max_length=100_000)  # 첫 질문 앞에 붙일 맥락(대화 줄에는 안 보임)
    # "auto" = 첫 메시지를 앱이 대신 보냈다(파일 노바 주간 정리안, LEADER-1362 3번) — 집주인 원문(owner_said)으로 치지 않는다(#820과 같은 표시)
    origin: Literal["", "auto"] = ""

    def command(self) -> tuple[str, str] | None:
        """(요청 ID, 나머지 몸통의 해시) — 같은 ID에 다른 내용이 오면 엔진이 충돌로 거절한다."""
        if not self.cid:
            return None
        raw = json.dumps(self.model_dump(exclude={"cid"}), sort_keys=True, ensure_ascii=False)
        return self.cid, hashlib.sha256(raw.encode()).hexdigest()


class GitOpIn(BaseModel):
    op: str = Field(max_length=20)  # worktree | switch
    branch: str = Field(default="", max_length=200)


class SwitchIn(BaseModel):
    branch: str = Field(min_length=1, max_length=200)


class StrictIn(BaseModel):
    on: bool


class TfItem(BaseModel):
    ticket: str = Field(max_length=40)
    kind: str = Field(default="report", max_length=20)  # report · decision · done(뿌리 지시가 끝남)
    title: str = Field(default="", max_length=300)
    choices: list[str] = Field(default_factory=list, max_length=10)
    question: str = Field(default="", max_length=2000)
    node: str = Field(default="", max_length=80)  # 소식이 나온 tf 노드 — 결정 카드의 답이 그리로 간다(LEADER-688)


class SearchIn(BaseModel):
    """세션 목록 찾기(DV-577): 낱말(띄어 쓴 것 모두)과 그 화면의 세션 번호."""
    q: str = Field(max_length=200)
    sessions: list[int] = Field(max_length=500)


class TfNotifyIn(BaseModel):
    """서버 tf watch가 연결된 지시의 소식을 넘긴다(AR-32 4.2)."""
    items: list[TfItem] = Field(min_length=1, max_length=20)


class TfHookIn(BaseModel):
    session: int
    turn: int
    op: str = Field(max_length=20)
    args: dict = {}


class MessageIn(BaseModel):
    text: str = Field(default="", max_length=20000)  # 파일만 보낼 때는 비어도 된다
    files: list[str] = Field(default_factory=list, max_length=MAX_FILES)
    cid: str | None = Field(default=None, max_length=64)  # 앱이 만든 메시지 id — 같은 id는 한 번만 받는다(LEADER-775)
    harness: HarnessIn | None = None  # griffin 밖 소속: 이번 턴의 하네스(턴마다 다시 — 모듈 설정이 바뀌면 다음 질문부터)
    context: str = Field(default="", max_length=100_000)  # 이 질문 앞에 붙일 맥락(대화 줄에는 안 보임)
    ooc: str = Field(default="", max_length=4000)  # 롤플레이 OOC 지시(UX-371) — 대사와 따로 남기고 모델에는 머리를 붙여 넘긴다


class EditIn(BaseModel):
    """내 말 [✎ 수정](LEADER-1228): 고른 내 말 seq와 고친 글(보내기와 같은 칸)."""
    seq: int
    text: str = Field(default="", max_length=20000)
    files: list[str] = Field(default_factory=list, max_length=MAX_FILES)
    cid: str | None = Field(default=None, max_length=64)
    ooc: str = Field(default="", max_length=4000)


class UploadIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    mime: str = Field(default="", max_length=200)
    data: str  # base64
    size: int | None = None  # 나눠 올릴 때 앱이 아는 전체 크기(LEADER-549)


class AppendIn(BaseModel):
    data: str  # base64 — 맡긴 파일 뒤에 붙일 다음 조각


class AnswerIn(BaseModel):
    choice: str = Field(min_length=1, max_length=2000)  # 선택지 질문은 직접 쓴 글로도 답한다


class OptionsIn(BaseModel):
    model: str | None = Field(default=None, max_length=100)
    effort: str | None = Field(default=None, max_length=20)
    system_prompt: str | None = Field(default=None, max_length=20000)  # openrouter만


class TitleIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)  # 엔진이 공백을 줄이고 40자로 자른다


class CloseIn(BaseModel):
    worktree: str = Field(default="keep", pattern="^(keep|remove)$")  # 보관 때 worktree를 남길지 지울지(DV-437)


class PublicIn(BaseModel):
    """미리보기 공개 링크 만료(시간). 엔진은 1~24 정수만 받는다 — 고르는 값(1·6·24)은 서버·앱이 정한다(UP-445 A)."""
    hours: Any = None


class BranchIn(BaseModel):
    """롤플레이 내 말풍선 [⑂ 여기서 갈라 내기](DV-14883): 고른 내 말 seq."""
    seq: int


class DirectorIn(BaseModel):
    """롤플레이 디렉터 패널(DV-14883): 바꿀 칸 {이름: 값 글} — 이름·값 검사는 롤플레이 도구(rp director)가 한다."""
    sets: dict[str, str] = Field(default_factory=dict, max_length=12)


class ChoiceIn(BaseModel):
    session: int
    turn: int
    question: Any = None  # 검사는 엔진이 해서 틀린 이유를 Claude에게 돌려준다(설계 7.5)
    options: Any = None


class SkillIn(BaseModel):
    """그리핀 스킬(moonlet_cc.py) 요청. 어느 세션·턴에서 불렀는지는 claude가 물려준 env로 안다(DV-436)."""
    session: int
    turn: int
    op: str = Field(default="", max_length=20)
    path: str = Field(default="", max_length=4000)
    name: str = Field(default="", max_length=200)
    prompt: str = Field(default="", max_length=20000)
    title: str = Field(default="", max_length=200)
    cron: str = Field(default="", max_length=100)
    at: str = Field(default="", max_length=40)  # 한 번짜리 예약(DV-697): 시각
    after: str = Field(default="", max_length=40)  # 한 번짜리 예약: 지금부터 얼마 뒤
    backend: str = Field(default="", max_length=20)  # 예약을 다른 에이전트로(LEADER-701) — 비우면 이 세션의 backend
    model: str = Field(default="", max_length=100)  # 예약의 모델(backend를 줬을 때만 — 안 주면 이 세션의 모델)
    text: str = Field(default="", max_length=4000)  # 알림 내용(moonlet-notify)
    id: int | None = None
    limit: int = 20
    answer: int | None = None  # moonlet-sessions read: 인용한 답 하나(m, LEADER-762)
    device: str = Field(default="", max_length=128)  # moonlet-screen: 기기(비우면 가장 최근에 쓴 기기, LEADER-1029)
    mode: str = Field(default="auto", max_length=8)  # moonlet-screen: auto | live | last


class ScheduleIn(BaseModel):
    """앱 예약 화면(DV-544). PATCH는 온 칸만 바꾼다(paused = 일시정지·재개)."""
    repo_id: int = 0
    name: str = Field(default="", max_length=200)
    cron: str = Field(default="", max_length=100)
    prompt: str = Field(default="", max_length=20000)
    model: str | None = Field(default=None, max_length=100)
    effort: str | None = Field(default=None, max_length=20)
    backend: str | None = Field(default=None, max_length=20)  # 예약이 열 세션의 에이전트(LEADER-701). 안 주면 claude(만들기)·그대로(고치기)
    paused: bool | None = None


class HookIn(BaseModel):
    session: int
    turn: int
    tool_name: str
    tool_input: dict = {}
    effort: str | None = Field(default=None, max_length=20)  # 이 턴의 실제 effort 단계(훅 입력, LEADER-705)


class StopIn(BaseModel):  # Stop 훅(턴 끝마다, LEADER-708)
    session: int
    turn: int
    effort: str | None = Field(default=None, max_length=20)


def _b64(data: str) -> bytes:
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise EngineError("bad_data", "파일 내용을 읽지 못했어요", 400) from None


def _err(code: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


def validate_repo(cfg: EngineConfig, raw: str) -> Path:
    """절대 경로(~/는 홈으로 풂) · 있는 폴더 · repo_root 아래 · forbidden_roots(~/srv) 밖.
    git 레포가 아니어도 된다(LEADER-559) — 그 폴더 세션은 worktree 없이 폴더에 바로 쓴다(runner.is_git_top).
    git 레포 안의 하위 폴더도 그런 폴더로 본다(worktree는 레포 맨 위에서만 만든다)."""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise EngineError("bad_path", "/나 ~/로 시작하는 경로로 적어 주세요")
    real = p.resolve()
    if not real.is_dir():
        raise EngineError("bad_path", "그런 폴더가 없어요")
    root = cfg.repo_root.resolve()
    if root not in real.parents and real != root:
        raise EngineError("forbidden", f"{cfg.repo_root} 아래 폴더만 등록할 수 있어요")
    # 홈(repo_root) 자체·~/srv 아래·비밀 폴더는 거부(#825) — 홈을 레포로 두면 vault·ssh 키가 [받기]·tf 첨부로 나갈 수 있다
    why = filestore.repo_refusal(real, cfg.repo_root, cfg.forbidden_roots, cfg.protected_dirs)
    if why:
        raise EngineError("forbidden", why)
    return real


def create_engine_app(cfg: EngineConfig, server_token: str, hook_token: str | None = None) -> FastAPI:
    hook_token = hook_token or secrets.token_urlsafe(32)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(cfg.data_dir / "engine.db")
        engine = Engine(cfg, store, hook_token)
        engine.start()
        app.state.engine = engine
        try:
            yield
        finally:
            await engine.shutdown()
            store.close()

    app = FastAPI(title="Moonlet 세션 엔진", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        given = request.headers.get("authorization", "").encode()
        is_hook = request.url.path.startswith("/v1/hook/")
        if hmac.compare_digest(given, f"Bearer {server_token}".encode()):
            if is_hook:
                return _err("forbidden", "훅 API는 훅 토큰으로만 불러요", 403)
            return await call_next(request)
        if hmac.compare_digest(given, f"Bearer {hook_token}".encode()):
            if not is_hook:
                return _err("forbidden", "훅 토큰으로는 이 API를 못 불러요", 403)
            return await call_next(request)
        return _err("unauthorized", "엔진 토큰이 없거나 틀립니다", 401)

    @app.exception_handler(EngineError)
    async def engine_error(request: Request, e: EngineError):
        return _err(e.code, e.detail, e.status)

    def eng(request: Request) -> Engine:
        return request.app.state.engine

    # 실행 상태(턴·대기열·Future·Task·구독자, runner 머리말)를 읽거나 바꾸는 endpoint는 `async def` — 이벤트 루프에서 돈다.
    # `def` endpoint는 FastAPI가 worker 스레드에서 돌리므로 DB·파일만 다룬다(#574 4단계, test_ccengine_ownership이 지킨다).
    @app.get("/v1/health")
    async def health(request: Request):
        return {"ok": True, "version": VERSION, **eng(request).health()}

    # ── 레포 ──
    @app.get("/v1/repos")
    def repos(request: Request, git: bool = False, menu: str = menus.GRIFFIN_MENU):
        """git=true면 레포마다 git 맨 위 폴더인가(git 칸)를 붙인다 — 레포마다 git을 띄워서, 레포 관리 화면만 청한다
        (#684: 그리핀 홈·새 세션의 /api/cc/state가 쓰지 않는 칸에 레포 수만큼 git을 띄워 느렸다).
        menu: 기본 griffin은 롤플레이 레포를 빼고, roleplay면 그것만, all이면 모두(menus.py, AR-64)."""
        if menu not in menus.MENUS:
            raise EngineError("bad_menu", f"menu는 {'·'.join(menus.MENUS)} 중 하나예요", 400)
        rows = menus.filter_repos(eng(request).store.repos(), menu)
        return [{**r, "git": is_git_top(r["path"])} for r in rows] if git else rows

    @app.post("/v1/repos")
    def add_repo(request: Request, body: RepoIn):
        store = eng(request).store
        path = validate_repo(cfg, body.path)
        if store.repo_by_path(str(path)):
            raise EngineError("exists", "이미 등록한 레포예요", 409)
        return store.add_repo(body.name.strip() or path.name, str(path))

    @app.delete("/v1/repos/{repo_id}")
    def delete_repo(request: Request, repo_id: int):
        store = eng(request).store
        if store.repo(repo_id) is None:
            raise EngineError("not_found", "그런 레포가 없어요", 404)
        if store.open_sessions_of_repo(repo_id):
            raise EngineError("in_use", "이 레포에 열린 세션이 있어요. 세션을 먼저 끝내 주세요", 409)
        store.delete_repo(repo_id)
        return Response(status_code=204)

    # ── 입력창 브랜치 칩(DV-608) ──
    @app.get("/v1/repos/{repo_id}/git")
    async def repo_git(request: Request, repo_id: int):
        return await eng(request).repo_git(repo_id)

    @app.post("/v1/repos/{repo_id}/switch")
    async def repo_switch(request: Request, repo_id: int, body: SwitchIn):
        return await eng(request).repo_switch(repo_id, body.branch)

    @app.put("/v1/repos/{repo_id}/strict")
    async def repo_strict(request: Request, repo_id: int, body: StrictIn):
        """항상 worktree(strict)를 켜고 끈다 — 값은 레포의 `git config ikran.policy` 하나뿐(LEADER-605)."""
        return await eng(request).set_strict(repo_id, body.on)

    @app.get("/v1/sessions/{sid}/git")
    async def session_git(request: Request, sid: int):
        return await eng(request).session_git(sid)

    @app.post("/v1/sessions/{sid}/git")
    async def session_git_op(request: Request, sid: int, body: GitOpIn):
        return {"session": await eng(request).git_op(sid, body.op, body.branch)}

    # ── 세션 ──
    @app.get("/v1/backends")
    def backends(request: Request):
        return [backends_view(b, eng(request)) for b in BACKENDS.values()]

    @app.get("/v1/openrouter/models")
    async def openrouter_models(request: Request, q: str = "", limit: int = 30):
        b = BACKENDS["openrouter"]
        await b.catalog(eng(request))
        return b.search(eng(request), q, max(1, min(limit, 100)))

    @app.get("/v1/sessions")
    async def sessions(request: Request, status: str | None = None, limit: int = 50, backend: str | None = None, offset: int = 0,
                       repo_id: int | None = None, scope: str = GRIFFIN, target: str | None = None,
                       menu: str = menus.GRIFFIN_MENU):
        """최근 것부터. offset만큼 건너뛰고 limit(200까지)개 — 200개 너머는 offset으로 이어 받는다(AR-41 A). repo_id로 그 레포만.
        scope·target: 그 소속(기본 griffin)·대상의 세션만(#571, docs/chat-core.md).
        menu: griffin 소속 목록을 보일 메뉴로 거른다 — 기본 griffin은 롤플레이 레포 세션을 빼고, roleplay면 그것만(menus.py, AR-64).
        DB 읽기는 worker에서, 도는 턴·대기열을 붙이는 것은 루프에서(#574 4단계)."""
        e = eng(request)

        def read():
            where = e.menu_filter(menu, scope)  # 레포 git 설정 읽기(60초 기억)도 worker에서
            rows = e.store.sessions(status, max(1, min(limit, 200)), backend, max(0, offset), repo_id, scope=scope, target=target,
                                    **where)
            return rows, e.summary_facts(rows)
        rows, facts = await asyncio.to_thread(read)
        return e.summaries(rows, facts)

    @app.post("/v1/search")
    def search(request: Request, body: SearchIn):
        words = body.q.lower().split()[:10]
        return {"hits": {str(k): v for k, v in eng(request).store.search_sessions(words, body.sessions).items()}}

    @app.post("/v1/sessions")
    async def create_session(request: Request, body: SessionIn):
        return {"session": await eng(request).open_session(body.repo_id, body.text, body.model, body.effort, body.title,
                                                           files=body.files, tf_root=body.tf_root, backend=body.backend,
                                                           system_prompt=body.system_prompt, worktree=body.worktree,
                                                           command=body.command(), scope=body.scope, target=body.target,
                                                           harness=body.harness and body.harness.model_dump(),
                                                           context=body.context, origin=body.origin)}

    @app.get("/v1/commands")
    def command(request: Request, key: str):
        """요청 ID로 결과 보기(#590) → {kind, session: {id}, at}. 404면 그 ID로는 아무것도 안 열었다 — 같은 ID로 다시 보내도 된다."""
        c = eng(request).store.command(key)
        if c is None:
            raise EngineError("not_found", "그 요청 번호로 연 것이 없어요", 404)
        return {"kind": c["kind"], "session": {"id": c["session_id"]}, "at": c["created_at"]}

    @app.get("/v1/sessions/{sid}")
    async def session(request: Request, sid: int):
        e = eng(request)
        s = e._session(sid)
        e.live_trace.get(sid, e.turns.get(sid))  # 답 흘림 디버그 기록(LEADER-878)
        # regen: 마지막 답에 [다시 받기]를 붙일 수 있나(LEADER-641) — 대화 하나를 열 때만 센다(목록에는 없음)
        # waiting: 답하는 중에 보낸 대기 메시지와 [지금 보내기]가 되나(LEADER-656)
        # edit: 내 말에 [✎ 수정]을 띄우나(LEADER-1228) — 답 만드는 중이어도 true(앱이 흐리게)
        # rp_branch: 롤플레이 내 말에 [⑂ 여기서 갈라 내기]를 띄우나(DV-14883) — [✎ 수정]이 되는 롤플레이 세션
        # (요약의 branch는 git 브랜치 이름이라 다른 이름)
        edit = e.can_edit(sid)
        return {"session": {**e.summary(s), "regen": e.can_regenerate(sid), "edit": edit,
                            "rp_branch": edit and rpsave.is_play(e, sid)},
                "live": e.live_frame(sid), "asks": e.store.open_asks(sid),
                "waiting": e.waiting_of(sid)}

    @app.get("/v1/sessions/{sid}/events")
    def session_events(request: Request, sid: int, before: int | None = None, limit: int = 30):
        e = eng(request)
        e._session(sid)
        return e.store.session_events(sid, before, max(1, min(limit, 200)))

    @app.patch("/v1/sessions/{sid}")
    async def set_options(request: Request, sid: int, body: OptionsIn):
        return {"session": eng(request).set_options(sid, body.model_dump(exclude_unset=True))}

    @app.put("/v1/sessions/{sid}/title")
    async def set_title(request: Request, sid: int, body: TitleIn):
        """앱 [⋮] '제목 바꾸기'(LEADER-581). 세션 워커는 같은 rename을 /v1/hook/rename으로."""
        return {"session": eng(request).rename(sid, body.title, "집주인이")}

    @app.post("/v1/sessions/{sid}/seen")
    def seen(request: Request, sid: int):
        """집주인이 대화를 열었다 → 안 읽음을 지운다(LEADER-581). changed: 안 읽음이었나."""
        eng(request)._session(sid)
        return {"changed": eng(request).store.clear_unread(sid)}

    @app.post("/v1/sessions/{sid}/messages")
    async def message(request: Request, sid: int, body: MessageIn):
        return {"queued": eng(request).send_message(sid, body.text, body.files, cid=body.cid,
                                                    harness=body.harness and body.harness.model_dump(), context=body.context,
                                                    ooc=body.ooc)}

    @app.post("/v1/sessions/{sid}/waiting/now")
    async def send_now(request: Request, sid: int):  # 엔진 루프에서 — 도는 턴(claude stdin·bash 명령 입력)에 쓴다
        """대기 메시지 [지금 보내기](LEADER-656·739): 도는 턴에 바로 넣는다. 못 넣으면 409 not_now(턴이 끝나면 저절로 간다).
        바로 넣을 길이 없는 backend는 지금 답을 멈추고 이어 보낸다(#595) — 멈추지 못하면 500 stop_failed(메시지는 그대로)."""
        await eng(request).send_now(sid)
        return {"ok": True}

    @app.delete("/v1/sessions/{sid}/waiting/{wid}")
    async def cancel_waiting(request: Request, sid: int, wid: int):
        """대기 메시지 [취소](LEADER-700): 그 하나를 보내지 않고 뺀다 → {item: {id, text, files}}(앱이 입력창에 되돌린다). 없으면 404."""
        return {"item": eng(request).cancel_waiting(sid, wid)}

    # ── 파일 (P3) ──
    @app.post("/v1/sessions/{sid}/files")
    def upload(request: Request, sid: int, body: UploadIn):
        return eng(request).upload(sid, body.name, _b64(body.data))

    @app.post("/v1/uploads")
    def stage(request: Request, body: UploadIn):
        """세션 없이 한 파일 맡기기(DV-432) → {file_id, name}. 메시지·새 세션의 files로 넘기면 그 세션 폴더로 옮긴다."""
        return eng(request).stage(body.name, _b64(body.data), body.size)

    @app.post("/v1/uploads/{file_id}/append")
    def append(request: Request, file_id: str, body: AppendIn):
        """맡긴 파일 뒤에 다음 조각을 붙인다(LEADER-549 — 큰 동영상은 앱이 조각으로 나눠 올린다) → {file_id, name}."""
        return eng(request).append(file_id, _b64(body.data))

    @app.get("/v1/sessions/{sid}/file")
    def read_file(request: Request, sid: int, path: str):
        real = eng(request).file_path(sid, path)
        return FileResponse(real, filename=real.name, media_type="application/octet-stream")

    @app.post("/v1/sessions/{sid}/stop")
    async def stop(request: Request, sid: int):
        await eng(request).stop(sid)
        return {"ok": True}

    @app.post("/v1/sessions/{sid}/regenerate")
    async def regenerate(request: Request, sid: int):
        """마지막 답 [다시 받기](LEADER-641) → {ok, fork}. fork = 앞 답에서 갈라 냄, 아니면 첫 턴이라 새 대화."""
        return eng(request).regenerate(sid)

    @app.post("/v1/sessions/{sid}/edit")
    async def edit(request: Request, sid: int, body: EditIn):
        """내 말 [✎ 수정](LEADER-1228) → {ok, fork}: 그 말부터 뒤 대화를 가리고 고친 말로 새로 잇는다. 답 만드는 중이면 409."""
        return eng(request).edit(sid, body.seq, body.text, body.files, ooc=body.ooc, cid=body.cid)

    # ── 롤플레이 평행세계·디렉터 패널(AR-67 단계 ④, DV-14883 — rpsave.py). 롤플레이 도구를 부르니 루프 밖(def)에서 ──
    @app.post("/v1/sessions/{sid}/rp/branch")
    def rp_branch(request: Request, sid: int, body: BranchIn):
        """내 말 그 seq 직전 턴까지로 새 롤플레이 → {session, turn}. 원본은 그대로. 답 만드는 중이면 409."""
        return rpsave.branch(eng(request), sid, body.seq)

    @app.get("/v1/sessions/{sid}/rp/saves")
    def rp_saves(request: Request, sid: int):
        return rpsave.saves(eng(request), sid)

    @app.post("/v1/sessions/{sid}/rp/saves")
    def rp_save(request: Request, sid: int):
        return rpsave.save(eng(request), sid)

    @app.post("/v1/sessions/{sid}/rp/saves/{save_id}/delete")
    def rp_unsave(request: Request, sid: int, save_id: str, undo: bool = False):
        return rpsave.unsave(eng(request), sid, save_id, undo)

    @app.post("/v1/sessions/{sid}/rp/saves/{save_id}/load")
    def rp_load(request: Request, sid: int, save_id: str):
        """세이브한 장면에서 새 롤플레이 → {session, turn}. 원본은 그대로."""
        return rpsave.load(eng(request), sid, save_id)

    @app.get("/v1/sessions/{sid}/rp/director")
    def rp_director(request: Request, sid: int):
        return rpsave.director(eng(request), sid)

    @app.post("/v1/sessions/{sid}/rp/director")
    def rp_director_set(request: Request, sid: int, body: DirectorIn):
        return rpsave.director(eng(request), sid, body.sets)

    @app.post("/v1/sessions/{sid}/jobs/{job_id}/stop")
    async def stop_job(request: Request, sid: int, job_id: str):
        return eng(request).stop_job(sid, job_id)

    @app.post("/v1/sessions/{sid}/close")
    async def close(request: Request, sid: int, body: CloseIn | None = None):
        return {"ok": True, **await eng(request).close(sid, remove_worktree=bool(body and body.worktree == "remove"))}

    @app.get("/v1/sessions/{sid}/worktree")
    def worktree(request: Request, sid: int):
        return eng(request).worktree_info(sid)

    @app.post("/v1/sessions/{sid}/reopen")
    async def reopen(request: Request, sid: int):
        return {"session": eng(request).reopen(sid)}

    # ── 예약 (DV-544 앱 화면 — 스킬 /v1/hook/schedule과 같은 표) ──
    @app.get("/v1/schedules")
    def schedules(request: Request, repo_id: int | None = None):
        e = eng(request)
        return [e.schedule_detail(sc) for sc in e.store.schedules(repo_id)]

    @app.post("/v1/schedules")
    def add_schedule(request: Request, body: ScheduleIn):
        return eng(request).add_schedule_app(body.repo_id, body.model_dump())

    @app.get("/v1/schedules/{schedule_id}")
    def schedule(request: Request, schedule_id: int, runs: int = 5):
        e = eng(request)
        return e.schedule_detail(e._schedule(schedule_id), max(1, min(runs, 50)))

    @app.patch("/v1/schedules/{schedule_id}")
    def update_schedule(request: Request, schedule_id: int, body: ScheduleIn):
        return eng(request).update_schedule_app(schedule_id, body.model_dump(exclude_unset=True, exclude={"repo_id"}))

    @app.delete("/v1/schedules/{schedule_id}")
    def delete_schedule(request: Request, schedule_id: int):
        e = eng(request)
        e._schedule(schedule_id)
        e.store.delete_schedule(schedule_id)
        return Response(status_code=204)

    @app.post("/v1/schedules/{schedule_id}/run")
    async def run_schedule(request: Request, schedule_id: int):  # 세션을 여는 것은 엔진 이벤트 루프에서(create_session과 같게)
        return await eng(request).run_schedule(schedule_id)

    @app.get("/v1/cron/preview")
    def preview(request: Request, expr: str, n: int = 5):
        return cron_preview(expr, n)

    # ── tf 창구 (AR-32) ──
    @app.get("/v1/tf/links")
    def tf_links(request: Request, session: int | None = None):
        return eng(request).store.tf_links(session)

    @app.post("/v1/sessions/{sid}/tf")
    async def tf_notify(request: Request, sid: int, body: TfNotifyIn):  # 깨우기 타이머(Task)를 루프에서 만든다
        return eng(request).tf.notify(sid, [i.model_dump() for i in body.items])

    @app.post("/v1/asks/{ask_id}")
    async def answer(request: Request, ask_id: int, body: AnswerIn):  # 기다리는 Future를 루프에서 푼다
        return eng(request).answer(ask_id, body.choice)

    @app.post("/v1/asks/{ask_id}/dismiss")
    async def dismiss(request: Request, ask_id: int):  # [X] 답하지 않음(issue #621)
        return eng(request).dismiss(ask_id)

    # ── 이벤트 스트림 (설계 5.2) ──
    @app.get("/v1/events")
    async def events(request: Request, since: int = 0):
        e = eng(request)
        q: asyncio.Queue = asyncio.Queue()
        e.subscribers.add(q)  # 지난 것을 읽기 전에 붙어야 사이에 생긴 줄을 놓치지 않는다
        lo, hi = e.store.seq_bounds()

        async def gen():
            try:
                yield json.dumps({"type": "hello", "seq": hi}) + "\n"
                last = since
                if since > hi or (lo and since < lo - 1):
                    yield json.dumps({"type": "reset"}) + "\n"
                    last = hi
                else:
                    for ev in e.store.events_after(since, limit=5000):
                        last = ev["seq"]
                        yield json.dumps(e.event_line(ev), ensure_ascii=False) + "\n"
                while True:
                    try:
                        line = await asyncio.wait_for(q.get(), cfg.ping_seconds)
                    except TimeoutError:
                        yield '{"type":"ping"}\n'
                        continue
                    if line.get("type") == "event":
                        if line["seq"] <= last:
                            continue
                        last = line["seq"]
                    yield json.dumps(line, ensure_ascii=False) + "\n"
            finally:
                e.subscribers.discard(q)

        return StreamingResponse(gen(), media_type="application/x-ndjson")

    # ── 훅 (훅 토큰) ──
    @app.post("/v1/hook/pretooluse")
    async def hook_pretooluse(request: Request, body: HookIn):
        decision, reason = await eng(request).gate(body.session, body.turn, body.tool_name, body.tool_input, body.effort)
        return {"decision": decision, "reason": reason}

    @app.post("/v1/hook/stop")
    async def hook_stop(request: Request, body: StopIn):
        eng(request).learn_effort(body.session, body.turn, body.effort)  # 턴 끝 실제 effort 단계(LEADER-708)
        return {"ok": True}

    @app.post("/v1/hook/permission")
    async def hook_permission(request: Request, body: HookIn):
        return await eng(request).permission(body.session, body.turn, body.tool_name, body.tool_input)

    @app.post("/v1/hook/choice")
    async def hook_choice(request: Request, body: ChoiceIn):
        return await eng(request).choice(body.session, body.turn, body.question, body.options)

    @app.post("/v1/hook/tf")
    async def hook_tf(request: Request, body: TfHookIn):
        return await eng(request).tf.tool(body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/news")
    async def hook_news(request: Request, body: TfHookIn):
        """브리핑 구성 쓰기(news_mcp.py → newsconf.py, 설계 AR-52 4절) — 노바 브리핑 홈 대화만."""
        return newsconf.update(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/calc")
    async def hook_calc(request: Request, body: TfHookIn):
        """부동산 계산기 도구(calc_mcp.py → calcdesk.py → 서버 로컬 창구 /calc/*, LEADER-1047) — 노바 계산기 대화만."""
        return await calcdesk.call(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/stock")
    async def hook_stock(request: Request, body: TfHookIn):
        """주식 도구(stock_mcp.py → stockdesk.py → 서버 로컬 창구 /stock/*, LEADER-1141) — 노바 주식 대화만. 주문을 보내는 op는 없다."""
        return await stockdesk.call(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/rp")
    async def hook_rp(request: Request, body: TfHookIn):
        """롤플레이 도구(rp_mcp.py → rpdesk.py, LEADER-1210) — 노바 롤플레이 대화(`rp:<세션 번호>`)만, 그 세션 plays/<번호>/ 안만."""
        return await rpdesk.call(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/people")
    async def hook_people(request: Request, body: TfHookIn):
        """생일·기념일 도구(people_mcp.py → peopledesk.py → 서버 로컬 창구 /people/*, LEADER-1344) — 노바 생일·기념일 대화만, 쓰기는 owner_said."""
        return await peopledesk.call(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/cooking")
    async def hook_cooking(request: Request, body: TfHookIn):
        """요리 도구(cooking_mcp.py → cookingdesk.py → 서버 로컬 창구 /cooking/*, LEADER-1358) — 노바 요리 대화만, 장보기 넣기는 owner_said."""
        return await cookingdesk.call(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/files")
    async def hook_files(request: Request, body: TfHookIn):
        """파일 노바 도구(files_mcp.py → filesdesk.py → 서버 로컬 창구 /files/*, LEADER-1361) — 노바 파일 대화만, 쓰기는 최근 owner_said."""
        return await filesdesk.call(eng(request), body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/share")
    async def hook_share(request: Request, body: TfHookIn):
        """노바 파일 보내기(share_mcp.py → Engine.share_file, LEADER-1304) — 집주인 노바 대화만, 그 대화 보낸 파일 폴더에만."""
        return await eng(request).share_file(body.session, body.turn, body.op, body.args)

    @app.post("/v1/hook/preview")
    async def hook_preview(request: Request, body: TfHookIn):
        """그리핀 미리보기 등록(preview_mcp.py → Engine.preview_tool, LEADER-1472) — 그리핀 세션만, 포트 숫자만."""
        return await eng(request).preview_tool(body.session, body.turn, body.op, body.args)

    # ── 미리보기 (서버 토큰, 설계 AR-69 — 서버가 권한 `preview`를 확인한 뒤 부른다, UP-444 C) ──
    @app.get("/v1/previews")
    async def previews(request: Request):
        """열린 미리보기(최근에 연 것 먼저). 세션 제목·레포 이름을 붙인다(세션·레포가 없어졌으면 null)."""
        e = eng(request)
        out = []
        for p in sorted(e.previews.items.values(), key=lambda x: x.created, reverse=True):
            s = e.store.session(p.sid) or {}
            repo = e.store.repo(s["repo_id"]) if s.get("repo_id") else None
            out.append({**e.previews.view(p), "session_title": s.get("title"), "repo": (repo or {}).get("name"),
                        "public_url": e.previews.public_url(p)})  # 서버 토큰만 받는 길 — [공개 링크 다시 공유](PR-2)
        return out

    @app.post("/v1/previews/{pid}/ticket")
    async def preview_ticket(request: Request, pid: str):
        """한 번 쓰는 60초 표 — 앱은 돌려준 url(`/__moonlet/open?t=…`)을 연다. 관문이 표를 쿠키로 바꾼다."""
        t = eng(request).previews.ticket(pid)
        if t is None:
            raise EngineError("not_found", "그런 미리보기가 없어요. 닫혔을 수 있어요", 404)
        return t

    @app.post("/v1/previews/{pid}/public")
    async def preview_public(request: Request, pid: str, body: PublicIn):
        """공개 링크 만들기(로그인 없이 열림, UP-445 A) — 서버가 집주인인지 본 뒤 부른다. 있으면 새 링크로 바꾸고 옛 링크는 끊는다."""
        try:
            out = eng(request).previews.make_public(pid, body.hours)
        except ValueError as e:
            raise EngineError("bad_hours", str(e), 400) from None
        if out is None:
            raise EngineError("not_found", "그런 미리보기가 없어요. 닫혔을 수 있어요", 404)
        return out

    @app.delete("/v1/previews/{pid}/public")
    async def preview_unpublic(request: Request, pid: str):
        if not eng(request).previews.revoke_public(pid):
            raise EngineError("not_found", "그런 미리보기가 없어요. 닫혔을 수 있어요", 404)
        return Response(status_code=204)

    @app.delete("/v1/previews/{pid}")
    async def preview_close(request: Request, pid: str):
        if eng(request).previews.close(pid, "앱에서 닫았어요") is None:
            raise EngineError("not_found", "그런 미리보기가 없어요. 이미 닫혔을 수 있어요", 404)
        return Response(status_code=204)

    # ── 그리핀 스킬 (훅 토큰, DV-436) ──
    @app.post("/v1/hook/file")
    async def hook_file(request: Request, body: SkillIn):
        return await eng(request).send_file(body.session, body.turn, body.path, body.name)

    @app.post("/v1/hook/spawn")
    async def hook_spawn(request: Request, body: SkillIn):
        return await eng(request).spawn(body.session, body.turn, body.prompt, body.title)

    @app.post("/v1/hook/rename")
    async def hook_rename(request: Request, body: SkillIn):
        return eng(request).rename_self(body.session, body.turn, body.title)

    @app.post("/v1/hook/schedule")
    async def hook_schedule(request: Request, body: SkillIn):
        return eng(request).schedule_op(body.session, body.turn, body.op, body.model_dump())

    @app.post("/v1/hook/notify")
    async def hook_notify(request: Request, body: SkillIn):
        return eng(request).notify_owner(body.session, body.turn, body.title, body.text)

    @app.post("/v1/hook/sessions")
    async def hook_sessions(request: Request, body: SkillIn):
        return eng(request).peers(body.session, body.turn, body.op, body.id, body.limit, body.answer)

    @app.post("/v1/hook/screen")
    async def hook_screen(request: Request, body: SkillIn):
        return await eng(request).screen(body.session, body.turn, body.op, body.device, body.mode)

    return app
