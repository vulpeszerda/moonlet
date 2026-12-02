"""'AI 사용량' [업데이트]의 대기 요청(집주인 지시 LEADER-912, 명세 UX-238 — 구현 DV-1173).

그 에이전트로 도는 그리핀 턴(그리핀 대화·tf 모듈 대화, running+queued)이 있으면 바로 돌리지 않고 대기 요청으로 받아,
TICK초마다 턴 수를 보고 0이 되면 agent_usage.update로 돌린다(한 번에 하나 — au.Busy 잠금 그대로). WAIT초 안에 0이 안 되면 '기한 지남'.

- 기다리는 에이전트(WAIT_FOR): 업데이트가 도는 프로세스가 쓰는 파일을 지우는 것.
  npm 전역(Codex·Kimi·OpenCode)은 `npm install -g`가 패키지 폴더를 통째로 바꾼다(Kimi는 dist 조각을 나중에 읽는다).
  Claude Code(brew cask)는 새 버전 폴더를 깔고 옛 버전 폴더를 지운다(Caskroom에 버전 폴더가 하나만 남는다).
  grok은 `~/.grok/downloads`에 새 파일을 받고 링크만 바꾼다(옛 버전 파일이 남는다) — 기다리지 않고 지금처럼 바로 돈다.
- 저장: 에이전트마다 한 줄을 JSON 파일 하나에(운영 `~/srv/moonlet/data/agent-updates.json`). 서버를 다시 켜도 남은 기한으로 이어 기다린다.
  돌리던 중(running)에 꺼졌으면 결과를 모르니 '끊김'(cut)으로 바꾼다.
- 끝(done·failed·expired·cut)은 다음 요청 때까지 또는 KEEP초 동안 카드에 한 줄로 남는다.
- 대기로 돈 업데이트가 성공·실패·기한 지남으로 끝나면 집주인 안드로이드 기기에 알림 한 번(누르면 'AI 사용량').
"""

import asyncio
import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from . import agent_usage as au
from .cc import EngineError, EngineOff
from .chat_plugins import GRIFFIN, NOVA, TF_MODULE
from .claude_quota import KST
from .models import Device, User

log = logging.getLogger(__name__)

WAIT_FOR = frozenset({"claude", "codex", "kimi", "opencode"})
WAIT = 30 * 60
TICK = 30.0
KEEP = 24 * 3600
WAITING, RUNNING, DONE, FAILED, EXPIRED, CUT = "waiting", "running", "done", "failed", "expired", "cut"
MENU = "admin.usage"


def hhmm(at: float) -> str:
    return f"{datetime.fromtimestamp(at, KST):%H:%M}"


def expired_text() -> str:
    return "30분 동안 대화가 끝나지 않아 업데이트하지 않았어요 — 다시 눌러 주세요"


def done_text(rec: dict) -> str:
    return f"{hhmm(rec['at'])} 자동 업데이트함" + (f" (새 버전 {rec['new']})" if rec.get("new") else "")


def failed_text(rec: dict) -> str:
    return f"{hhmm(rec['at'])} 자동 업데이트 실패" + (f"\n{rec['tail']}" if rec.get("tail") else "")


class AgentUpdates:
    def __init__(self, path: Path, engine, db=None, push=None, notices=None, clock=time.time):
        self.path, self.engine, self.db, self.push, self.notices, self.clock = Path(path), engine, db, push, notices, clock
        self._lock = threading.Lock()
        self._task: asyncio.Task | None = None
        self._recs: dict[str, dict] = self._load()

    # ---- 저장 ----

    def _load(self) -> dict[str, dict]:
        try:
            raw = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            log.warning("업데이트 대기 파일을 읽지 못함: %s", type(e).__name__)
            return {}
        recs = {k: v for k, v in raw.items() if k in au.CLI_BY_KEY and isinstance(v, dict) and v.get("state")} \
            if isinstance(raw, dict) else {}
        cut = [k for k, v in recs.items() if v["state"] == RUNNING]
        for k in cut:  # 돌리던 중에 서버가 꺼졌다 — 결과를 모른다
            recs[k] = {"state": CUT, "at": self.clock()}
        if cut:
            log.warning("업데이트가 돌던 중 서버가 다시 켜짐: %s", ", ".join(cut))
            self._save(recs)
        return recs

    def _save(self, recs: dict[str, dict] | None = None) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(recs if recs is not None else self._recs, ensure_ascii=False))
            tmp.replace(self.path)
        except OSError as e:
            log.warning("업데이트 대기 파일을 쓰지 못함: %s", type(e).__name__)

    def _set(self, key: str, rec: dict | None) -> None:
        with self._lock:
            if rec is None:
                if self._recs.pop(key, None) is None:
                    return
            else:
                self._recs[key] = rec
            self._save()

    # ---- 화면·동작 ----

    def get(self, key: str) -> dict | None:
        """지금 그 에이전트의 줄. 끝난 줄은 KEEP초가 지나면 없다."""
        rec = self._recs.get(key)
        if rec and rec["state"] not in (WAITING, RUNNING) and self.clock() - rec.get("at", 0) > KEEP:
            return None
        return rec

    def turns(self, key: str) -> int:
        """그 backend로 도는 턴 수(그리핀 대화·롤플레이·tf 모듈 대화·노바 대화, running+queued). 엔진이 꺼져 있으면 0. 묻지 못하면 EngineError.
        롤플레이(griffin 소속, 엔진 목록 기본에서 빠짐 — AR-64)도 센다: 빼면 롤플레이 턴이 도는 중에 CLI를 업데이트해 끊는다."""
        lists = [(GRIFFIN, None), (GRIFFIN, "roleplay"), (TF_MODULE, None), (NOVA, None)]
        try:
            return sum(len(self.engine.sessions(status=s, limit=50, backend=key, scope=scope, **({"menu": menu} if menu else {})))
                       for s in ("running", "queued") for scope, menu in lists)
        except EngineOff:
            return 0

    def ask(self, key: str) -> None:
        self._set(key, {"state": WAITING, "until": self.clock() + WAIT})

    def cancel(self, key: str) -> bool:
        """대기 중이었으면 지우고 True. 이미 돌기 시작했거나 끝났으면 False."""
        with self._lock:
            if (self._recs.get(key) or {}).get("state") != WAITING:
                return False
        self._set(key, None)
        return True

    def clear(self, key: str) -> None:
        """새 요청(바로 돌리기)이 오면 지난 결과 줄을 지운다."""
        self._set(key, None)

    # ---- 주기 확인 ----

    def tick(self) -> list[tuple[str, dict]]:
        """대기 요청을 차례로 본다. 턴이 0이면 돌리고, 기한이 지났으면 끝낸다. 대기로 끝난 것 [(key, 줄)]을 돌려준다(알림용)."""
        finished = []
        for key in [k for k, v in list(self._recs.items()) if v["state"] == WAITING]:
            rec = self._recs.get(key)
            if not rec or rec["state"] != WAITING:  # 그 사이 취소됨
                continue
            try:
                busy = self.turns(key)
            except EngineError:
                busy = None  # 이번엔 모른다 — 기한만 본다
            if busy == 0:
                if (out := self._run(key, rec)) is not None:
                    finished.append((key, out))
                continue
            if self.clock() >= rec["until"]:
                out = {"state": EXPIRED, "at": self.clock()}
                self._set(key, out)
                finished.append((key, out))
        return finished

    def _run(self, key: str, rec: dict) -> dict | None:
        with self._lock:
            if self._recs.get(key) is not rec:  # 그 사이 취소·바뀜
                return None
            self._recs[key] = {"state": RUNNING, "until": rec["until"]}
            self._save()
        c = au.CLI_BY_KEY[key]
        try:
            ok, out = au.update(c)
        except au.Busy:  # 다른 업데이트(집주인이 바로 누른 것)가 돈다 — 다음 확인 때 다시
            self._set(key, rec)
            return None
        except Exception as e:  # noqa: BLE001 — 대기 줄이 '업데이트 중'에 멈춰 있지 않게
            log.exception("%s 자동 업데이트 오류", key)
            ok, out = False, f"오류: {type(e).__name__}"
        res = {"state": DONE, "at": self.clock(), "new": out} if ok else {"state": FAILED, "at": self.clock(), "tail": out}
        if not ok:
            au._failed.pop(key, None)  # 실패 출력은 이 줄이 "자동 업데이트 실패"와 함께 보인다
        self._set(key, res)
        log.info("%s 자동 업데이트 %s", key, "성공" if ok else "실패")
        return res

    # ---- 알림 ----

    async def _notify(self, finished: list[tuple[str, dict]]) -> None:
        if not finished or self.db is None or self.push is None:
            return
        with self.db.open() as session:
            owners = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
            tokens = list(session.scalars(select(Device.push_token).where(
                Device.user_id.in_(owners), Device.platform == "android", Device.push_token.is_not(None))))
        for key, rec in finished:
            payload = notice_payload(key, rec)
            if self.notices is not None:
                payload = self.notices.record(payload, owners)
            for token in tokens:
                self.push.submit(token, payload, label=f"자동 업데이트 알림 {key}")

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            if not any(v["state"] == WAITING for v in self._recs.values()):
                continue
            try:
                await self._notify(await asyncio.to_thread(self.tick))
            except Exception:
                log.exception("업데이트 대기 확인에 실패했습니다")


def notice_payload(key: str, rec: dict) -> dict[str, str]:
    """대기로 돈 업데이트가 끝났다는 범용 알림(type=notice). 누르면 'AI 사용량' 메뉴. 글은 카드 줄과 같다."""
    name = au.CLI_BY_KEY[key].name
    if rec["state"] == DONE:
        title, body = f"{name} {done_text(rec)}", ""
    elif rec["state"] == FAILED:
        title, body = f"{name} {hhmm(rec['at'])} 자동 업데이트 실패", rec.get("tail") or ""
    else:
        title, body = f"{name} 업데이트 안 함", expired_text()
    return {"type": "notice", "title": title, "body": body, "menu": MENU, "tag": f"agent-update:{key}"}
