"""Claude Code 세션 엔진의 서버 쪽 창구(설계 AR-30).

엔진(`ccengine`, 따로 도는 launchd, 127.0.0.1:8793)을 HTTP로만 부른다 — **`ccengine`을 import하지 않는다**
(엔진 코드가 바뀌어도 서버만 다시 뜨고, 서버 재시작이 실행 중인 턴을 끊지 않게).
서버는 엔진의 손님일 뿐 아무것도 저장하지 않는다(이벤트 seq도 메모리에만).
  EngineClient — 화면·액션이 쓰는 동기 HTTP 손님(SDUI는 스레드에서 돈다). 엔진이 없거나 토큰 파일이 없으면 EngineOff.
  CcWatcher    — `GET /v1/events` NDJSON을 이어 받아 화면 주제(`admin.cc`, `admin.cc:s:<id>`)를 1초씩 모아 집주인 기기에 갱신.
                 턴 끝·질문은 집주인에게 type=notice 푸시(P3).
  file_link    — 세션 파일을 받는 서명 링크(`/api/cc/file`, routers/cc.py, P3).
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from sqlalchemy import select

from .models import Device, User
from .push import PushLane

log = logging.getLogger(__name__)
TOPIC = "admin.cc"
# 묶음의 화면 갱신이 같은 묶음 알림 푸시(FCM 첫 시도)를 기다리는 최대 시간(#587, LEADER-512 순서)
PUSH_ORDER_GRACE = 2.0
ENGINE_MAX = 200  # 엔진 목록 API(/v1/sessions·/v1/sessions/{id}/events)가 한 번에 주는 최대 개수


def session_topic(sid: int | str) -> str:
    return f"{TOPIC}:s:{sid}"


CHAT_TOPIC = "chat"  # 공통 대화 주제 접두어(LEADER-936) — 그리핀 메뉴 키 admin.cc를 빌리지 않는다


def scope_topic(scope: str) -> str:
    """griffin 밖 소속(#571)의 대화 목록 주제 — 그 소속 세션의 이벤트가 오면 갱신한다(그리핀 목록 주제 admin.cc와 따로).
    화면 데이터는 이 이름만 싣는다. 앱은 받은 topics로 알림을 거르므로 옛 앱도 다음에 화면을 받으면 이 이름을 본다."""
    return f"{CHAT_TOPIC}:scope:{scope}"


# 롤플레이 메뉴(AR-64, UX 명세 DV-5532): 엔진이 롤플레이 레포 세션의 요약·이벤트 줄에 menu를 싣는다.
# 그 세션의 이벤트는 그리핀 목록 주제(admin.cc)·그리핀 알림 대신 이 목록 주제·롤플레이 알림으로 간다.
ROLEPLAY_MENU = "roleplay"
ROLEPLAY_TOPIC = f"{CHAT_TOPIC}:list:{ROLEPLAY_MENU}"
PREVIEW_TOPIC = "preview"  # 미리보기 목록(메뉴 키 그대로, ui/screens/preview.py)


# 앱 그리핀 저장소(GriffinData)가 드는 열린 세션 요약(DV-922 2단계). 목록 줄 글은 앱이 이 값으로 만든다(Kotlin GriffinRows —
# cc_view.session_item·recent_item·ui.repo_counts와 같은 글). GET /api/cc/state와 웹소켓 cc 이벤트가 같은 꼴로 싣는다.
SUMMARY_KEYS = ("id", "title", "repo_id", "repo_name", "backend", "status", "unread", "failed", "asks", "updated_at",
                "worktree_path", "schedule_id", "branch", "model", "model_name", "cost_usd")


def session_summary(s: dict) -> dict:
    return {k: v for k in SUMMARY_KEYS if (v := s.get(k)) is not None}


def touch(app, topics) -> None:
    """서버 동작(보관·제목·읽음·레포 추가 등)이 그리핀 목록 주제를 바꿨다 — 다음 1초 묶음에 바뀐 세션·레포를 cc 이벤트로 보낸다."""
    watcher = getattr(app.state, "cc_watcher", None)
    if watcher is not None and TOPIC in topics:
        watcher.touch()


class EngineOff(Exception):
    """엔진이 꺼져 있거나(연결 안 됨) 아직 설치 전(토큰 파일 없음)."""


class EngineError(Exception):
    def __init__(self, code: str, detail: str, status: int):
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, status


def engine_token(path: str) -> str | None:
    try:
        token = Path(path).expanduser().read_text().strip()
    except OSError:
        return None
    return token or None


class EngineClient:
    def __init__(self, settings, timeout: float = 10.0):
        self.url = settings.cc_engine_url.rstrip("/")
        self.token_file = settings.cc_token_file
        self.timeout = timeout

    def _req(self, method: str, path: str, body: dict | None = None, params: dict | None = None) -> Any:
        token = engine_token(self.token_file)  # 매번 읽는다 — 엔진을 나중에 설치해도 서버 재시작 없이 붙게
        if token is None:
            raise EngineOff("토큰 파일 없음")
        try:
            r = httpx.request(method, self.url + path, json=body, params=params, timeout=self.timeout,
                              headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise EngineOff(str(e)) from None
        if r.status_code >= 400:
            try:
                data = r.json()
            except ValueError:
                data = {}
            raise EngineError(str(data.get("error") or "error"), str(data.get("detail") or f"엔진 오류 {r.status_code}"), r.status_code)
        return r.json() if r.content else None

    def health(self) -> dict:
        return self._req("GET", "/v1/health")

    def repos(self, git: bool = False, menu: str | None = None) -> list[dict]:
        """git=True면 레포마다 git 칸(git 맨 위 폴더인가)도 — 엔진이 레포마다 git을 띄우니 그 칸을 보이는 레포 관리 화면만(#684).
        menu: 없으면 엔진 기본(griffin — 롤플레이 레포를 뺌), roleplay면 롤플레이 레포만(AR-64)."""
        params = {k: v for k, v in (("git", "true" if git else None), ("menu", menu)) if v}
        return self._req("GET", "/v1/repos", params=params or None)

    def add_repo(self, path: str, name: str) -> dict:
        return self._req("POST", "/v1/repos", {"path": path, "name": name})

    def delete_repo(self, repo_id: int) -> None:
        self._req("DELETE", f"/v1/repos/{repo_id}")

    def sessions(self, status: str | None = None, limit: int = 50, repo_id: int | None = None, backend: str | None = None,
                 scope: str | None = None, target: str | None = None, menu: str | None = None) -> list[dict]:
        """최근 것부터 limit개. 엔진은 한 번에 ENGINE_MAX개까지만 주므로 offset으로 나눠 받는다(AR-41 A — 200개 너머).
        repo_id·backend로 엔진이 거른다. 이 인자를 모르는 옛 엔진은 무시하고 처음부터 주니, 겹친 id가 오면 거기서 멈춘다.
        scope·target: 그 소속·대상의 세션(#571). 없으면 엔진 기본 griffin.
        menu: 없으면 엔진 기본(griffin 메뉴 — 롤플레이 세션을 뺌), roleplay면 롤플레이 세션만(AR-64)."""
        out: list[dict] = []
        seen: set[int] = set()
        while len(out) < limit:
            ask = min(ENGINE_MAX, limit - len(out))
            params = {"status": status, "limit": ask, "offset": len(out), "repo_id": repo_id, "backend": backend,
                      "scope": scope, "target": target, "menu": menu}
            chunk = self._req("GET", "/v1/sessions", params={k: v for k, v in params.items() if v})
            fresh = [s for s in chunk if s["id"] not in seen]
            seen.update(s["id"] for s in fresh)
            out += fresh
            if len(chunk) < ask or len(fresh) < len(chunk):
                break
        return out

    def search(self, q: str, sessions: list[int]) -> dict[str, str]:
        """세션 목록 찾기(DV-577): sessions 중 대화에 낱말이 있는 세션 → 맞은 글 한 조각 {"<세션 번호>": 조각}."""
        return self._req("POST", "/v1/search", {"q": q, "sessions": sessions})["hits"]

    def backends(self) -> list[dict]:
        """한 턴을 누가 도나(AR-34): [{name, label, pick("repo"|"model"), agent, options, (Codex) models}]."""
        return self._req("GET", "/v1/backends")

    # 입력창 브랜치 칩(DV-608): git 상태 {git, branch, head, branches, changes, strict, default, top, where, busy, …}
    def repo_git(self, repo_id: int) -> dict:
        return self._req("GET", f"/v1/repos/{repo_id}/git")

    def repo_switch(self, repo_id: int, branch: str) -> dict:
        return self._req("POST", f"/v1/repos/{repo_id}/switch", {"branch": branch})

    def set_strict(self, repo_id: int, on: bool) -> dict:
        """항상 worktree(strict) — 레포의 `git config ikran.policy`(LEADER-605)."""
        return self._req("PUT", f"/v1/repos/{repo_id}/strict", {"on": on})

    def session_git(self, sid: int) -> dict:
        return self._req("GET", f"/v1/sessions/{sid}/git")

    def git_op(self, sid: int, op: str, branch: str = "") -> dict:
        """op: worktree(새 worktree 만들기) | switch(로컬 브랜치로 전환)."""
        return self._req("POST", f"/v1/sessions/{sid}/git", {"op": op, "branch": branch})["session"]

    def models(self, q: str = "", limit: int = 30) -> dict:
        """OpenRouter 모델 카탈로그 검색(AR-33 4.3): {default, recent(5), models, catalog(받은 수)}."""
        return self._req("GET", "/v1/openrouter/models", params={"q": q, "limit": limit})

    def create_session(self, repo_id: int, text: str, files: list[str] | None = None, **extra) -> dict:
        """files: stage()가 돌려준 맡긴 파일 id. 글 없이 파일만으로도 시작한다(DV-432).
        extra: backend·model(AR-34) — openrouter는 repo_id 0. cid: 요청 ID — 같은 ID면 엔진이 앞서 연 세션(again)을 준다(#590)."""
        return self._req("POST", "/v1/sessions", {"repo_id": repo_id, "text": text, "files": files or [], **extra})["session"]

    def command(self, key: str) -> dict:
        """요청 ID로 연 것(#590) → {kind, session: {id}, at}. 없으면 404 EngineError."""
        return self._req("GET", "/v1/commands", params={"key": key})

    def session(self, sid: int) -> dict:
        return self._req("GET", f"/v1/sessions/{sid}")

    def events(self, sid: int, limit: int = 30) -> list[dict]:
        """최근 이벤트 limit개(옛것부터). 엔진은 한 번에 ENGINE_MAX개까지만 주므로 before로 앞쪽을 나눠 받는다(AR-41 — 200개에서 멈추던 것)."""
        out: list[dict] = []
        before = None
        while len(out) < limit:
            ask = min(ENGINE_MAX, limit - len(out))
            params = {"limit": ask, **({"before": before} if before is not None else {})}
            chunk = self._req("GET", f"/v1/sessions/{sid}/events", params=params)
            out = chunk + out
            if len(chunk) < ask:
                break
            before = chunk[0]["seq"]
        return out

    def send(self, sid: int, text: str, files: list[str] | None = None, cid: str | None = None,
             harness: dict | None = None, context: str = "", ooc: str = "") -> dict:
        """harness·context: griffin 밖 소속 세션(#571) — 이번 턴의 하네스와 질문 앞 맥락(대화 줄에는 글만).
        ooc: 롤플레이 OOC 지시(UX-371) — 대사와 따로 엔진에 넘긴다."""
        extra = {**({"cid": cid} if cid else {}), **({"harness": harness, "context": context} if harness else {}),
                 **({"ooc": ooc} if ooc else {})}
        return self._req("POST", f"/v1/sessions/{sid}/messages", {"text": text, "files": files or [], **extra})

    def upload(self, sid: int, name: str, mime: str, data: str) -> dict:
        """data: base64 그대로(image_picker 값). → {file_id, path, name}"""
        return self._req("POST", f"/v1/sessions/{sid}/files", {"name": name, "mime": mime, "data": data})

    def stage(self, name: str, mime: str, data: str, size: int | None = None) -> dict:
        """세션 없이 한 파일 맡기기(DV-432). → {file_id, name}. send·create_session의 files로 넘긴다.
        큰 파일은 첫 조각만 싣고(size = 전체 크기) 나머지는 append로(LEADER-549)."""
        return self._req("POST", "/v1/uploads", {"name": name, "mime": mime, "data": data, "size": size})

    def append(self, file_id: str, data: str) -> dict:
        """맡긴 파일 뒤에 다음 조각(base64)을 붙인다(LEADER-549). → {file_id, name}"""
        return self._req("POST", f"/v1/uploads/{quote(file_id, safe='')}/append", {"data": data})

    def stop(self, sid: int) -> None:
        self._req("POST", f"/v1/sessions/{sid}/stop")

    def send_now(self, sid: int) -> None:
        """답하는 중에 보내 기다리는 메시지를 도는 claude에 바로(LEADER-656). 못 넣으면 EngineError not_now."""
        self._req("POST", f"/v1/sessions/{sid}/waiting/now")

    def cancel_waiting(self, sid: int, wid: int) -> dict:
        """대기 메시지 하나를 보내지 않고 뺀다(LEADER-700) → {id, text, files}. 이미 갔으면 EngineError not_found."""
        return self._req("DELETE", f"/v1/sessions/{sid}/waiting/{wid}")["item"]

    def regenerate(self, sid: int) -> dict:
        """마지막 답 [다시 받기](LEADER-641) → {ok, fork}"""
        return self._req("POST", f"/v1/sessions/{sid}/regenerate")

    def edit(self, sid: int, seq: int, text: str, files: list[str] | None = None, ooc: str = "", cid: str = "") -> dict:
        """내 말 [✎ 수정](LEADER-1228): 그 말(seq)부터 뒤 대화를 지우고 고친 말로 새로 잇는다 → {ok, fork}"""
        body = {"seq": seq, "text": text, "files": files or [], "ooc": ooc, **({"cid": cid} if cid else {})}
        return self._req("POST", f"/v1/sessions/{sid}/edit", body)

    # ── 롤플레이 평행세계·디렉터 패널(AR-67 단계 ④, DV-14883) ──
    def rp_branch(self, sid: int, seq: int) -> dict:
        """내 말풍선 [⑂ 여기서 갈라 내기] → {session, turn}(새 롤플레이)"""
        return self._req("POST", f"/v1/sessions/{sid}/rp/branch", {"seq": seq})

    def rp_saves(self, sid: int) -> dict:
        """세이브 목록 → {saves: [{id, turn, head, at}], turn, busy, title}"""
        return self._req("GET", f"/v1/sessions/{sid}/rp/saves")

    def rp_save(self, sid: int) -> dict:
        return self._req("POST", f"/v1/sessions/{sid}/rp/saves")

    def rp_unsave(self, sid: int, save_id: str, undo: bool = False) -> dict:
        return self._req("POST", f"/v1/sessions/{sid}/rp/saves/{save_id}/delete", params={"undo": "true"} if undo else None)

    def rp_load(self, sid: int, save_id: str) -> dict:
        """[불러오기] → {session, turn}(새 롤플레이)"""
        return self._req("POST", f"/v1/sessions/{sid}/rp/saves/{save_id}/load")

    def rp_director(self, sid: int, sets: dict[str, str] | None = None) -> dict:
        """`## 디렉터` 칸 → {director: {이름: 값}, play, title}. sets가 있으면 그 칸만 바꾼 뒤."""
        if sets:
            return self._req("POST", f"/v1/sessions/{sid}/rp/director", {"sets": sets})
        return self._req("GET", f"/v1/sessions/{sid}/rp/director")

    def stop_job(self, sid: int, job_id: str) -> dict:
        """답 뒤 남은 백그라운드 작업 하나만 멈춘다(AR-35). 엔진은 기다리지 않고 돌려준다 → {ok, label}"""
        return self._req("POST", f"/v1/sessions/{sid}/jobs/{quote(job_id, safe='')}/stop")

    def close(self, sid: int, worktree: str = "keep") -> dict:
        """보관(DV-437). worktree: keep | remove(커밋 안 한 변경이 있으면 엔진이 남긴다). → {worktree_removed}"""
        return self._req("POST", f"/v1/sessions/{sid}/close", {"worktree": worktree})

    def worktree(self, sid: int) -> dict:
        """{path(None = 없음), branch, changes, changes_count(None = 확인 못 함), ahead}"""
        return self._req("GET", f"/v1/sessions/{sid}/worktree")

    def reopen(self, sid: int) -> dict:
        return self._req("POST", f"/v1/sessions/{sid}/reopen")["session"]

    def answer(self, ask_id: int, choice: str) -> dict:
        return self._req("POST", f"/v1/asks/{ask_id}", {"choice": choice})

    def dismiss(self, ask_id: int) -> dict:
        """[X] 답하지 않음(issue #621) — 선택지는 무응답, 허락은 거부."""
        return self._req("POST", f"/v1/asks/{ask_id}/dismiss")

    def set_options(self, sid: int, fields: dict) -> dict:
        """model·effort — 다음 턴부터. 빈 글은 claude 기본값."""
        return self._req("PATCH", f"/v1/sessions/{sid}", fields)["session"]

    def rename(self, sid: int, title: str) -> dict:
        """제목 바꾸기(LEADER-581) — 세션 워커 스킬 moonlet-rename과 같은 엔진 rename."""
        return self._req("PUT", f"/v1/sessions/{sid}/title", {"title": title})["session"]

    def seen(self, sid: int) -> bool:
        """집주인이 대화를 열었다 → 안 읽음을 지운다. 안 읽음이었으면 True."""
        return bool(self._req("POST", f"/v1/sessions/{sid}/seen").get("changed"))

    # 예약(DV-544) — 그리핀 대화의 스킬 moonlet-schedule과 같은 엔진 표
    def schedules(self, repo_id: int | None = None) -> list[dict]:
        """[{id, repo_id, repo_name, name, cron, when, prompt, model, effort, paused, next_at, last_run, runs:[{session_id, at, manual, session_title}]}]"""
        return self._req("GET", "/v1/schedules", params={"repo_id": repo_id} if repo_id else None)

    def schedule(self, schedule_id: int, runs: int = 10) -> dict:
        return self._req("GET", f"/v1/schedules/{schedule_id}", params={"runs": runs})

    def add_schedule(self, repo_id: int, fields: dict) -> dict:
        return self._req("POST", "/v1/schedules", {"repo_id": repo_id, **fields})

    def update_schedule(self, schedule_id: int, fields: dict) -> dict:
        """온 칸만 바꾼다: name·cron·prompt·model·effort·paused."""
        return self._req("PATCH", f"/v1/schedules/{schedule_id}", fields)

    def delete_schedule(self, schedule_id: int) -> None:
        self._req("DELETE", f"/v1/schedules/{schedule_id}")

    def run_schedule(self, schedule_id: int) -> dict:
        """지금 한 번 — 연 세션 요약."""
        return self._req("POST", f"/v1/schedules/{schedule_id}/run")["session"]

    def cron_preview(self, expr: str, n: int = 5) -> dict:
        """{cron, when, next:[epoch], min_gap(분), frequent} — 틀린 cron은 EngineError bad_cron."""
        return self._req("GET", "/v1/cron/preview", params={"expr": expr, "n": n})

    # 미리보기(AR-69 PR-1 — 엔진 api.py, 서버 토큰만 받는다)
    def previews(self) -> list[dict]:
        """열린 미리보기, 최근에 연 것 먼저 — [{id, session, session_title, repo, title, port, url, app_link, created, last_seen,
        expires_at, websockets, down, public_expires_at}](시각은 유닉스 초, 없으면 null)."""
        return self._req("GET", "/v1/previews")

    def preview_ticket(self, pid: str) -> dict:
        """60초 한 번 쓰는 열기 표 → {ticket, expires_in, url(…/__moonlet/open?t=…)}."""
        return self._req("POST", f"/v1/previews/{pid}/ticket")

    def preview_public(self, pid: str, hours: int) -> dict:
        """공개 링크(1~24시간, 있으면 새 링크로 바꾸고 옛 것은 끊음) → {url, expires_at}."""
        return self._req("POST", f"/v1/previews/{pid}/public", {"hours": hours})

    def preview_unshare(self, pid: str) -> None:
        self._req("DELETE", f"/v1/previews/{pid}/public")

    def preview_close(self, pid: str) -> None:
        """등록만 지운다(개발 서버 프로세스는 그대로) — 공개 링크도 함께."""
        self._req("DELETE", f"/v1/previews/{pid}")

    # tf 창구(AR-32)
    def tf_links(self, sid: int | None = None) -> list[dict]:
        """세션 ↔ tf 뿌리 티켓 연결. 행마다 session_status·session_updated_at가 붙는다."""
        return self._req("GET", "/v1/tf/links", params={"session": sid} if sid is not None else None)

    def tf_notify(self, sid: int, items: list[dict]) -> dict:
        """연결된 지시의 소식(items: ticket·kind·title·choices·question)을 넘긴다 → {wake: pending|closed|none}."""
        return self._req("POST", f"/v1/sessions/{sid}/tf", {"items": items})


# ---- 서명 파일 링크(P3) ----
# 앱은 open_url로 브라우저를 열어 받으므로 로그인 헤더가 없다. 화면이 집주인 앞으로 서명한 짧은 링크를 준다(routers/cc.py).
# tools.file_link와 같은 방식이고, 5분 단위로 올려 10분 안에 끝난다(같은 화면을 다시 그려도 링크가 자주 안 바뀌게).
LINK_STEP = 300


def file_link(secret: str, user_id: int, sid: int, path: str, now: float | None = None) -> str:
    exp = (int(now or time.time()) // LINK_STEP + 2) * LINK_STEP
    query = urlencode({"u": user_id, "s": sid, "p": path, "exp": exp, "sig": _sign(secret, user_id, sid, path, exp)})
    return f"/api/cc/file?{query}"


def check_link(secret: str, user_id: int, sid: int, path: str, exp: int, sig: str, now: float | None = None) -> bool:
    now = now or time.time()
    if not now < exp <= now + 2 * LINK_STEP:
        return False
    return hmac.compare_digest(sig, _sign(secret, user_id, sid, path, exp))


def _sign(secret: str, user_id: int, sid: int, path: str, exp: int) -> str:
    msg = f"cc-file\n{user_id}\n{sid}\n{path}\n{exp}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


# ---- 턴 끝·입력 대기 푸시(P3, 설계 14절) ----
ASK_WORDS = {"permission": "도구를 써도 될지 물어요", "choice": "골라 달라고 해요", "workspace": "어디서 작업할지 물어요",
             "tf_send": "tf에 보낼 지시를 확인해 달라고 해요"}  # 옛 카드(LEADER-769부터 새로 뜨지 않음)
TF_WORDS = {"report": "보고", "decision": "결정 요청", "done": "지시가 끝났어요"}


def roleplay_notice(ev: dict) -> dict[str, str] | None:
    """롤플레이 세션의 턴 끝·질문 알림(UX 명세 5절): 앞머리 "롤플레이:", 누르면 롤플레이 메뉴 스택의 그 대화."""
    kind, d, sid = ev.get("kind"), ev.get("data") or {}, ev.get("session")
    if kind == "turn_end":
        if d.get("notify") is False:
            return None
        failed = d.get("status") == "error"
        title = "롤플레이: 답을 못 받았어요" if failed else "롤플레이: 답이 끝났어요"
        body = str((d.get("error") if failed else None) or d.get("result") or "")
    elif kind == "ask":
        title = f"롤플레이: {ASK_WORDS.get(d.get('kind'), '답을 기다려요')}"
        body = str(d.get("question") or d.get("title") or " ".join(x for x in (d.get("tool"), d.get("summary")) if x) or "")
    else:
        return None
    body = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")[:120]
    return {"type": "notice", "title": title, "body": body, "menu": ROLEPLAY_MENU, "route": f"{TOPIC}/session",
            "params": json.dumps({"s": sid}), "tag": f"cc:{sid}"}


def notice_payload(ev: dict) -> dict[str, str] | None:
    """엔진 이벤트 → 집주인에게 보낼 type=notice 푸시(FCM data, 값은 모두 문자열). 턴 끝·질문만, 그 밖은 None.
    누르면 그 세션 화면이 열린다. 같은 세션 알림은 tag로 서로 덮는다. 롤플레이 세션(menu)은 roleplay_notice."""
    if ev.get("menu") == ROLEPLAY_MENU:
        return roleplay_notice(ev)
    kind, d, sid = ev.get("kind"), ev.get("data") or {}, ev.get("session")
    tag = f"cc:{sid}"
    if kind == "notice" and isinstance(d.get("push"), dict):  # 세션이 moonlet-notify로 보낸 알림(DV-697) — 알림마다 따로 뜬다
        title = d["push"].get("title") or "그리핀 알림"
        body, tag = str(d["push"].get("body") or ""), f"cc:{sid}:notify:{ev.get('seq')}"
    elif kind == "turn_end":
        if d.get("notify") is False:  # bash의 짧은 명령(30초 안) — 명령마다 알림이 가지 않게(AR-34 4.5)
            return None
        failed = d.get("status") == "error"
        title = "그리핀: 턴이 실패했어요" if failed else "그리핀: 턴이 끝났어요"
        body = str((d.get("error") if failed else None) or d.get("result") or "")
    elif kind == "answered":  # 답은 끝났고 백그라운드 작업만 남음(AR-35). 나중의 턴 끝 푸시가 같은 tag로 덮는다
        title = f"그리핀: 답이 끝났어요 · 백그라운드 작업 {len(d.get('jobs') or [])}개"
        body = str(d.get("result") or "")
    elif kind == "ask":
        title = f"그리핀: {ASK_WORDS.get(d.get('kind'), '답을 기다려요')}"
        body = str(d.get("question") or d.get("title") or " ".join(x for x in (d.get("tool"), d.get("summary")) if x) or "")
    elif kind == "tf_unwoken" or (kind == "tf_notice" and d.get("wake") == "closed"):
        # tf 소식인데 Claude를 깨우지 않은 때만(끝난 대화·한도). 깨웠으면 그 턴 끝 푸시가 요약을 싣는다(AR-32 4.3).
        items = d.get("items") or []
        title = f"그리핀: tf {TF_WORDS.get(items[0].get('kind'), '소식')}" + (f" 외 {len(items) - 1}건" if len(items) > 1 else "")
        body = " · ".join(f"{i.get('ticket', '')} {i.get('title', '')}".strip() for i in items)
        body = f"{body} — {d.get('text') or '끝난 대화예요 — 알림만 남겼어요'}"
    else:
        return None
    if tag == f"cc:{sid}":  # 턴 끝·질문은 첫 줄만. 보낸 알림은 그 글 전체(줄은 한 칸으로)
        body = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")[:120]
    else:
        body = " ".join(body.split())[:300]
    return {
        "type": "notice", "title": title, "body": body,
        "menu": TOPIC, "route": f"{TOPIC}/session", "params": json.dumps({"s": sid}), "tag": tag,
    }


class CcWatcher:
    """엔진 이벤트를 이어 받아 화면 갱신을 보낸다. 엔진이 꺼져 있으면 조용히 기다렸다 다시 붙는다.

    처음 붙을 때와 엔진이 `reset`을 줄 때는 `admin.cc` 주제 전체를 한 번 갱신한다(놓친 것은 화면이 엔진에서 다시 읽는다).
    턴 끝·질문 이벤트는 집주인 안드로이드 기기에 푸시한다(push가 있을 때, 세션마다 마지막 것 하나).
    목록 주제가 바뀐 묶음에는 바뀐 세션 요약만 cc 이벤트로 함께 보낸다(DV-922 2단계 — 새 앱은 목록을 통째로 다시 받지 않는다).
    """

    def __init__(self, settings, db, hub, push=None, retry_seconds: float = 5.0, flush_seconds: float = 1.0, notices=None, engine=None):
        self.settings, self.db, self.hub = settings, db, hub
        self.push = PushLane.wrap(push)  # 알림 푸시 줄 — 화면 갱신 묶음이 FCM을 기다리지 않게(#587)
        self.board = notices  # notices.NoticeBoard — 해결된 알림 지우기
        self.engine = engine  # 없으면 묶음마다 EngineClient(settings)
        self.retry_seconds, self.flush_seconds = retry_seconds, flush_seconds
        self.last: int | None = None
        self.hello = 0
        self.pending: set[str] = set()
        # cc 이벤트: 지난번에 본 열린 세션 요약·레포 표지(레포 목록 + 레포별 보관 수)와 이벤트 번호.
        # 번호는 밀리초 시각 이상이라 서버를 다시 켜도 줄지 않는다 — 앱이 /api/cc/state의 seq와 견줘 늦게 온 받기가 새 이벤트를 덮지 않게 한다.
        self.seq = 0
        self.seen: dict[int, dict] | None = None
        self.repos_seen: list | None = None
        self.dirty = False  # 서버 동작이 목록을 바꿈(touch) — 레포·보관 수까지 다시 본다
        self.notices: dict[str, dict[str, str]] = {}  # tag → 보낼 알림(같은 tag는 마지막 것만)
        self.notified_turns: set = set()  # moonlet-notify로 알림을 보낸 턴 — 그 턴 끝 알림은 보내지 않는다(DV-697, 알림이 두 개 뜨지 않게)
        self.people: dict[int, int | None] = {}  # 세션 → 가족 대화면 그 사람(None = 집주인 몫) — 갱신 알림을 받을 사람(LEADER-1177)
        self.scoped: set[int] = set()  # 이벤트 줄에 소속(scope)이 실려 온 세션 — 그 사람을 볼 세션
        self._tasks: list[asyncio.Task] = []

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._loop()), asyncio.create_task(self._flusher())]

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            token = engine_token(self.settings.cc_token_file)
            if token is not None:
                try:
                    await self._stream(token)
                except (httpx.HTTPError, OSError) as e:
                    log.debug("세션 엔진 이벤트 끊김: %s", e)
            await asyncio.sleep(self.retry_seconds)

    async def _stream(self, token: str) -> None:
        since = self.last if self.last is not None else 2**53  # 처음엔 일부러 reset을 받아 전체를 한 번 갱신
        url = self.settings.cc_engine_url.rstrip("/") + "/v1/events"
        timeout = httpx.Timeout(10.0, read=60.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("GET", url, params={"since": since}, headers={"Authorization": f"Bearer {token}"}) as r:
                if r.status_code != 200:
                    log.warning("세션 엔진 이벤트 거절: %s", r.status_code)
                    return
                async for line in r.aiter_lines():
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        self.handle(msg)

    def handle(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "hello":
            self.hello = int(msg.get("seq") or 0)
            if self.last is not None and self.last > self.hello:  # 엔진 DB가 바뀜
                self.last = self.hello
        elif kind == "reset":
            self.last = self.hello
            self.pending.add(TOPIC)
            self.pending.add(f"{TOPIC}:*")
        elif kind == "event":
            self.last = max(self.last or 0, int(msg.get("seq") or 0))
            if msg.get("scope"):  # griffin 밖 소속(#571): 그 대화·그 소속 목록만 갱신 — 그리핀 목록·홈·뱃지·그리핀 알림에는 넣지 않는다
                with contextlib.suppress(TypeError, ValueError):
                    self.scoped.add(int(msg.get("session")))
                self.pending.update({session_topic(msg.get("session")), scope_topic(msg["scope"])})
                return
            # 롤플레이 세션(AR-64): 롤플레이 목록만 갱신 — 그리핀 목록·홈 뱃지 주제(admin.cc)에는 넣지 않는다. 알림은 롤플레이 글로
            list_topic = ROLEPLAY_TOPIC if msg.get("menu") == ROLEPLAY_MENU else TOPIC
            self.pending.update({list_topic, session_topic(msg.get("session"))})
            if msg.get("kind") == "notice" and (msg.get("data") or {}).get("preview"):  # 미리보기 열림·닫힘(AR-69) — 목록 화면도
                self.pending.add(PREVIEW_TOPIC)
                self.dirty = True  # 열린 수가 바뀌었다 → changes(full)가 repos로 알려 앱이 상태(preview 수)를 다시 받는다
            if self.push is not None and (payload := notice_payload(msg)):
                turn = msg.get("turn")
                if msg.get("kind") == "notice":
                    self.notified_turns.add(turn)
                elif (msg.get("kind") == "turn_end" and turn in self.notified_turns
                      and (msg.get("data") or {}).get("status") != "error"):
                    self.notified_turns.discard(turn)
                    return
                self.notices[payload["tag"]] = payload
        elif kind == "live":
            self.pending.add(session_topic(msg.get("session")))

    def touch(self) -> None:
        self.dirty = True

    def _engine(self):
        return self.engine or EngineClient(self.settings)

    def next_seq(self) -> int:
        self.seq = max(self.seq + 1, int(time.time() * 1000))
        return self.seq

    def changes(self, full: bool) -> dict | None:
        """지난번과 달라진 열린 세션 요약(sessions)·빠진 세션(gone)·레포가 바뀌었나(repos) → cc 이벤트. 바뀐 것이 없으면 None.
        엔진 이벤트만이면 열린 세션만 본다. [full](서버 동작·엔진 reset·미리보기 열림/닫힘)이면 레포 목록과 레포별 보관 수·열린 미리보기 수도
        — 바뀌면 앱이 /api/cc/state를 다시 받는다.
        처음 한 번은 기준만 잡는다(앱은 웹소켓이 붙을 때 /api/cc/state를 받는다)."""
        engine = self._engine()
        try:
            now = {s["id"]: session_summary(s) for s in engine.sessions("open", ENGINE_MAX)}
            repos = self.repos_seen
            if full or repos is None:
                closed: dict[int, int] = {}
                for s in engine.sessions("closed", ENGINE_MAX):
                    closed[s["repo_id"]] = closed.get(s["repo_id"], 0) + 1
                repos = [(r["id"], r["name"], r["path"], closed.get(r["id"], 0)) for r in engine.repos()]
                # 열린 미리보기 수도 상태(/api/cc/state preview)에 든다 — 바뀌면 같은 repos 알림으로 다시 받게(그리핀 관리 카드 부제)
                with contextlib.suppress(EngineError):
                    repos.append(("preview", len(engine.previews())))
        except (EngineOff, EngineError):
            return None
        before, self.seen = self.seen, now
        repos_before, self.repos_seen = self.repos_seen, repos
        if before is None:
            return None
        changed = [v for k, v in now.items() if before.get(k) != v]
        gone = [k for k in before if k not in now]
        moved = repos_before is not None and repos != repos_before
        if not changed and not gone and not moved:
            return None
        return {"type": "cc", "seq": self.next_seq(), "sessions": changed, "gone": gone, "repos": moved}

    async def _flusher(self) -> None:
        while True:
            await asyncio.sleep(self.flush_seconds)
            if self.pending or self.dirty:
                await self.flush()

    async def flush(self) -> None:
        topics, self.pending = self.pending, set()
        full, self.dirty = self.dirty or f"{TOPIC}:*" in topics, False
        event = None
        if full or TOPIC in topics:
            try:
                event = await asyncio.to_thread(self.changes, full)
            except Exception:  # 엔진이 낯선 꼴을 줘도 아래 ui 알림·푸시는 그대로(이 묶음 도는 일이 멈추지 않게)
                log.exception("그리핀 cc 이벤트를 만들지 못했어요")
        if f"{TOPIC}:*" in topics:  # 전체 갱신: 열린 세션 화면 모두
            topics.discard(f"{TOPIC}:*")
            try:
                sessions = await asyncio.to_thread(self._engine().sessions, None, 200)
                topics.update(session_topic(s["id"]) for s in sessions)
            except (EngineOff, EngineError):
                pass
        notices, self.notices = list(self.notices.values()), {}
        with self.db.open() as session:
            owners = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
            tokens = list(session.scalars(select(Device.push_token).where(
                Device.user_id.in_(owners), Device.platform == "android", Device.push_token.is_not(None)))) if notices else []
        guests = await asyncio.to_thread(self._guest_topics, topics, owners)
        # 푸시를 화면 갱신보다 먼저 보낸다: 그 세션을 보고 있던 기기가 갱신으로 화면을 다시 열면 바로 지워진다(LEADER-512).
        # 다만 FCM이 늦거나 멈춰도 화면 갱신은 PUSH_ORDER_GRACE까지만 기다린다(#587). 지우기는 같은 푸시 줄 뒤에 서서 늦은 알림도 지운다.
        sent = []
        for payload in notices:
            if self.board is not None:  # 남기고 순서 표지(rev)를 붙인다(#589)
                payload = self.board.record(payload, owners)
            for token in tokens:
                sent.append(self.push.submit(token, payload, label=f"그리핀 알림 {payload['tag']}"))
        if sent:
            await asyncio.wait(sent, timeout=PUSH_ORDER_GRACE)
        # 바뀐 세션 줄(새 앱 저장소)을 화면 알림보다 먼저 — 옛 앱은 모르는 type이라 버리고, 아래 ui 알림으로 지금처럼 다시 받는다
        if event is not None:
            await self.hub.broadcast(event, user_ids=owners)
        if topics:
            await self.hub.broadcast({"type": "ui", "topics": sorted(topics)}, user_ids=owners)
        for uid, mine in guests.items():
            await self.hub.broadcast({"type": "ui", "topics": sorted(mine)}, user_ids={uid})

    def _guest_topics(self, topics: set[str], owners: set[int]) -> dict[int, set[str]]:
        """가족 대화(기사 토론 노바, LEADER-1177)의 주제를 topics에서 떼어 그 사람 몫으로 → {사람: 주제}. topics는 집주인 몫만 남는다.
        세션 주제(`admin.cc:s:<번호>`)마다 그 대화의 사람을 엔진에서 한 번 보고 기억한다(대상은 바뀌지 않는다).
        가족 대화가 있으면 노바 목록 주제(scope_topic)도 그 사람에게 — 목록 화면이 다시 받는다. 집주인에게도 그대로 둔다(글 없는 갱신 신호)."""
        from . import nova_guest  # 이 모듈을 import한다 — 부를 때만
        prefix = session_topic("")
        out: dict[int, set[str]] = {}
        for t in [t for t in topics if t.startswith(prefix) and t[len(prefix):].isdigit()]:
            sid = int(t[len(prefix):])
            if sid not in self.scoped:  # griffin 세션(이벤트 줄에 소속이 없던 것)은 엔진을 다시 부르지 않는다
                continue
            if sid not in self.people:
                try:
                    s = self._engine().session(sid)["session"]
                except (EngineOff, EngineError):
                    continue  # 모르면 지금처럼 집주인 몫(다음 묶음에 다시 본다)
                self.people[sid] = nova_guest.person(s, owners)
            if (uid := self.people[sid]) is not None:
                topics.discard(t)
                out.setdefault(uid, set()).update({t, scope_topic(nova_guest.SCOPE)})
        return out


def shown_events(events: list[dict]) -> list[dict]:
    """[다시 받기](LEADER-641)로 바뀐 옛 답과 `regen` 표지를 뺀 이벤트 — 표지의 after < seq < 표지 seq가 옛 답이다.
    엔진의 `ccengine/regen.shown`과 같은 규칙(서버는 엔진 코드를 불러오지 않는다, 설계 4.1). 받은 이벤트는 최근 것이 이어진
    끝 묶음이라 옛 답이 있으면 그 뒤 표지도 함께 있다."""
    events = closed_previews(events)
    cuts = [(e["data"].get("after"), e.get("seq")) for e in events if e.get("kind") == "regen" and e.get("data")]
    if not cuts:
        return events
    return [e for e in events if e.get("kind") != "regen"
            and not any(a is not None and m is not None and a < (e.get("seq") or 0) < m for a, m in cuts)]


def preview_notice(ev: dict) -> dict | None:
    """미리보기 열림·닫힘 알림(엔진 preview.emit, AR-69)이면 그 data — 대화 카드(UX 명세 DV-22131 7절)를 그린다."""
    d = ev.get("data") or {}
    return d if ev.get("kind") == "notice" and d.get("preview") and d.get("preview_state") in ("open", "closed") else None


def closed_previews(events: list[dict]) -> list[dict]:
    """뒤에 닫힘 알림이 온 미리보기의 열림 알림에 closed를 붙인다(카드가 "미리보기 닫힘" · [열기] 꺼짐으로). 닫힘은 열림보다 늘 뒤라
    받은 끝 묶음에 열림이 있으면 닫힘도 함께 있다. 엔진 재시작으로 목록만 사라진 것은 알림이 없어 모른다 — [열기]가 "닫혔어요"로 답한다."""
    closed = {d["preview"] for e in events if (d := preview_notice(e)) and d["preview_state"] == "closed"}
    if not closed:
        return events
    return [{**e, "data": {**e["data"], "closed": True}} if (d := preview_notice(e)) and d["preview_state"] == "open"
            and d["preview"] in closed else e for e in events]


def elapsed_label(at: float | None, now: float | None = None) -> str:
    if not at:
        return ""
    sec = max(0, int((now or time.time()) - at))
    if sec < 60:
        return "방금"
    if sec < 3600:
        return f"{sec // 60}분 전"
    if sec < 86400:
        return f"{sec // 3600}시간 전"
    return f"{sec // 86400}일 전"
