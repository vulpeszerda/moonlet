"""그리핀 ↔ moonlet tf 창구(설계 AR-32). 엔진이 tf CLI(`taskforce ticket …`)를 부르고, 소식이 오면 Claude를 깨운다.

- 도구 5개(`tf_mcp.py`의 mcp__moonlet_tf__send·show·inbox·answer·cancel)가 `/v1/hook/tf`로 여기를 부른다.
  - send: 확인 카드([보내기]/[고쳐 쓰기]) → 집주인이 [보내기]를 골라야만 `ticket send --via="그리핀 세션 N"`(집주인 지시 LEADER-753 —
    LEADER-557의 "바로 보내기"를 되돌림). 고쳐 쓰라거나 답이 없으면 보내지 않는다. 보내면 연결 표 + `tf_ticket` 이벤트.
  - show·inbox: 읽기만. answer: 답을 고르지 않고 결정 카드(`tf_ask` 이벤트)만 띄운다 — 고르는 것은 집주인(서버 액션).
- 연결: 보낸 지시의 ID가 tf trace의 뿌리다(`/:LEADER-N`). Moonlet 서버의 tf watch가 같은 뿌리의 사람 앞 티켓을 찾아
  `POST /v1/sessions/{sid}/tf`로 넘기면 `notify()`가 알림 줄(`tf_notice`)을 남기고 깨우기 규칙(4.3)을 적용한다.
- 깨우기: 첫 소식 뒤 2분, 직전 깨우기 뒤 10분까지 모아 한 턴. 세션당 하루 6번·전체 하루 20번. 깨우기 턴은 한 번에 하나.
  끝난 세션은 깨우지 않는다. 넘으면 `tf_unwoken`(서버가 푸시). 횟수는 `tf_wake` 이벤트를 센다(표를 더 두지 않는다).
tf 엔진은 바꾸지 않는다. 표준 라이브러리만 쓴다.
"""

import asyncio
import json
import logging
import re
import time
import tomllib
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

TICKET = re.compile(r"^(?:[a-z0-9][a-z0-9_-]*\.)?[A-Z][A-Z0-9_]*-\d+$")  # 인스턴스 접두어 허용(tf #326, links.py와 같은 꼴)
PRIORITIES = ("P0", "P1", "P2", "P3")
SEND_CHOICES = ("보내기", "고쳐 쓰기")
MAX_FILES = 10
SHOW_TEXT = 4000
REBATCH_SECONDS = 60 * 60  # 엔진이 켜질 때 이만큼 안의 못 깨운 소식을 다시 묶는다
WAKE_RETRY = 15.0  # 다른 깨우기 턴이 도는 중이면 이만큼 뒤 다시 본다


class TfCallError(Exception):
    """tf CLI 실패 — 도구 결과로 Claude에게 그대로 돌려줄 글."""


def wake_prompt(items: list[dict]) -> str:
    lines = [f"- {i['ticket']} {KIND_LABEL.get(i.get('kind'), '소식')} '{i.get('title', '')}'" for i in items]
    return "\n".join([
        "(Moonlet 안내) 이 대화에서 tf에 맡긴 일에 소식이 왔다:", *lines,
        "mcp__moonlet_tf__show로 읽고 3줄 안으로 요약하고 짚을 점을 말해라. "
        "결정 요청이면 mcp__moonlet_tf__answer로 카드를 띄워라(답은 집주인이 고른다).",
    ])


KIND_LABEL = {"report": "보고", "decision": "결정 요청", "done": "끝남"}


def _day_start(now: float) -> float:
    return datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _instance(n: dict) -> str:
    return str(n["id"]).split(":", 1)[0]


def _within(path: str, root: str) -> bool:
    p, r = Path(path).expanduser().resolve(), Path(root).expanduser().resolve()
    return p == r or r in p.parents


def _body_of(t: dict) -> str:
    b = t.get("body")
    if isinstance(b, dict):
        return "\n".join(f"{k}: {v}" for k, v in b.items() if v)
    return str(b or "")


class TfDesk:
    def __init__(self, engine):
        self.e = engine
        self.cfg = engine.cfg
        self.buf: dict[int, list[dict]] = {}  # 세션마다 모으는 중인 소식
        self.timers: dict[int, asyncio.Task] = {}
        self.waking: set[int] = set()  # 깨우기 턴을 넣은 세션(그 턴이 끝날 때까지)

    # ── tf CLI ──
    def _nodes(self) -> list[dict]:
        try:
            raw = tomllib.loads(Path(self.cfg.tf_nodes_file).read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            raise TfCallError("tf 노드 목록을 읽지 못했다(tf가 꺼져 있을 수 있다)") from None
        return [n for n in raw.get("nodes", []) if n.get("id") and n.get("path") and n.get("cli")]

    def node(self, sid: int | None = None, instance: str = "") -> dict:
        """부를 tf 노드. 사람 창구는 루트 층에 있어 루트만 고른다(LEADER-688). 고르는 순서:
        instance(도구 인자·티켓 번호 접두어) → 세션 레포를 품은 인스턴스(가장 깊은 것) → 기본(moonlet tf)."""
        nodes = self._nodes()
        roots = [n for n in nodes if not n.get("parent")]
        if instance:
            n = next((n for n in roots if _instance(n) == instance), None)
            if n is None:
                have = ", ".join(sorted(_instance(x) for x in roots))
                raise TfCallError(f"tf 인스턴스 {instance}를 찾지 못했다(있는 것: {have})")
            return n
        path = self.repo_path(sid) if sid is not None else ""
        hits = [n for n in roots if path and _within(path, str(n["path"]))]
        if hits:
            return max(hits, key=lambda n: len(str(n["path"])))
        n = next((n for n in nodes if n["id"] == self.cfg.tf_node), None)
        if n is None:
            raise TfCallError(f"tf 노드 {self.cfg.tf_node}를 찾지 못했다")
        return n

    def repo_path(self, sid: int) -> str:
        """세션의 등록 레포 폴더(worktree는 엔진 worktrees 폴더에 있어 인스턴스 폴더 밖이다)."""
        s = self.e.store.session(sid)
        return str((self.e.store.repo(s["repo_id"]) or {}).get("path") or "") if s else ""

    def node_id(self, sid: int) -> str:
        """세션이 잇는 tf 노드 이름(연결 표에 남긴다). 노드 목록을 못 읽으면 기본."""
        try:
            return str(self.node(sid)["id"])
        except TfCallError:
            return self.cfg.tf_node

    def _pick(self, sid: int, tid: str = "", instance: str = "") -> dict:
        """티켓 번호에 인스턴스 접두어(`tftf.LEADER-1`)가 있으면 그 인스턴스, 아니면 instance 인자·세션 레포."""
        if not TICKET.match(tid):
            raise TfCallError("ticket은 LEADER-12 같은 tf 티켓 ID다")
        prefix = tid.split(".", 1)[0] if "." in tid else ""
        return self.node(sid, instance or prefix)

    async def run(self, n: dict, action: str, *args: str, via: str | None = None) -> dict:
        """`ticket <action> [옵션] -- <path> <위치 인자>`(taskforce-engine#384). args에서 `--` 앞은 옵션, 뒤는 위치 인자."""
        opts, pos = (args[:args.index("--")], args[args.index("--") + 1:]) if "--" in args else (args, ())
        cmd = [n["cli"], "ticket", action, *([f"--via={via}"] if via else []), *opts, "--", n["path"], *pos]
        try:
            proc = await asyncio.create_subprocess_exec(*cmd, cwd=n["path"], stdout=asyncio.subprocess.PIPE,
                                                        stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(proc.communicate(), self.cfg.tf_timeout)
        except TimeoutError:
            raise TfCallError("tf가 제때 답하지 않았다") from None
        except OSError as e:
            raise TfCallError(f"tf를 실행하지 못했다: {e}") from None
        if proc.returncode:
            text = err.decode("utf-8", "replace").strip()
            try:
                text = json.loads(text).get("error") or text
            except (ValueError, AttributeError):
                pass
            raise TfCallError(f"tf 명령이 실패했다: {text[-300:]}")
        try:
            return json.loads(out)
        except ValueError:
            raise TfCallError("tf 응답을 읽지 못했다") from None

    # ── 도구 (훅 토큰으로 tf_mcp.py가 부른다) ──
    async def tool(self, sid: int, turn_id: int, op: str, args: dict) -> dict:
        turn = self.e._live_turn(sid, turn_id)
        if not self.e.backend(sid).agent:  # 에이전트 세션(claude·grok·Codex·OpenCode)은 모두 쓴다(DV-618, 집주인 지시 LEADER-614)
            return {"ok": False, "error": "tf 창구는 에이전트 세션에서만 쓸 수 있다"}
        tid, instance = str(args.get("ticket") or ""), str(args.get("instance") or "")
        try:
            if op == "send":
                return await self.send(turn, args)
            if op == "cancel":
                return await self.cancel(turn, tid, str(args.get("reason") or ""))
            if op == "show":
                return await self.show(self._pick(sid, tid, instance), tid)
            if op == "inbox":
                return await self.inbox(self.node(sid, instance))
            if op == "answer":
                return await self.answer_card(turn, tid, instance)
        except TfCallError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": False, "error": "op는 send·show·inbox·answer·cancel 중 하나다"}

    def _files(self, sid: int, files) -> list[Path]:
        """업로드 file_id 또는 세션 레포·worktree 안 경로 → 절대 경로(엔진의 기존 검사 그대로)."""
        if not isinstance(files, list) or len(files) > MAX_FILES:
            raise TfCallError(f"files는 {MAX_FILES}개까지의 목록이다")
        out = []
        for f in files:
            f = str(f)
            try:
                out.append(self.e._upload_path(sid, f) if "/" not in f and (self.e.uploads_dir(sid) / f).is_file()
                           else self.e.file_path(sid, f))
            except Exception as ex:  # EngineError
                raise TfCallError(f"붙일 파일 {f}: {getattr(ex, 'detail', ex)}") from None
        return out

    async def send(self, turn, args: dict) -> dict:
        sid = turn.session_id
        title = " ".join(str(args.get("title") or "").split())[:80]
        body = str(args.get("body") or "").strip()
        if not title or not body:
            raise TfCallError("title(한 줄 요약)과 body(본문)를 모두 줘라")
        priority = str(args.get("priority") or "")
        if priority and priority not in PRIORITIES:
            raise TfCallError(f"priority는 {'·'.join(PRIORITIES)} 중 하나다")
        refs = [str(r) for r in args.get("refs") or []]
        if any(not TICKET.match(r) for r in refs):
            raise TfCallError("refs는 LEADER-12 같은 tf 티켓 ID 목록이다")
        paths = self._files(sid, args.get("files") or [])
        n = self.node(sid, str(args.get("instance") or ""))
        preview = "\n".join([ln for ln in body.splitlines() if ln.strip()][:3])
        choice = await self.e._ask(turn, "tf_send", {
            "title": title, "preview": preview, "files": [p.name for p in paths], "priority": priority,
            "choices": list(SEND_CHOICES), "free": True,
        }, "답이 없어 tf에 보내지 않았어요")
        if choice is None:
            return {"ok": False, "sent": False, "error": "집주인이 답하지 않아 보내지 않았다. 다시 보내지 말고 기다려라."}
        if choice != "보내기":
            note = "" if choice == "고쳐 쓰기" else f" 집주인 말(원문): {choice}"
            return {"ok": True, "sent": False, "message": f"집주인이 보내지 말고 고쳐 쓰라고 했다.{note} "
                    "무엇을 고칠지 물어 고친 초안을 대화에 다시 보여 준 뒤 send하라."}
        cmd = ["send", *([f"--priority={priority}"] if priority else []), *([f"--refs={','.join(refs)}"] if refs else []),
               *[f"--attach={p}" for p in paths], "--", f"{title}\n\n{body}"]
        res = await self.run(n, *cmd, via=f"그리핀 세션 {sid}")
        tid = str(res.get("id") or "")
        if not TICKET.match(tid):
            raise TfCallError("tf가 티켓 번호를 돌려주지 않았다")
        self.e.store.add_tf_link(sid, n["id"], tid, title, "send")
        self.e.emit(sid, turn.id, "tf_ticket", {"ticket": tid, "title": title, "node": n["id"]})
        return {"ok": True, "sent": True, "ticket": tid, "instance": _instance(n),
                "message": f"{_instance(n)} tf에 {tid}로 보냈다(집주인이 확인 카드에서 승인함). "
                           "보고·결정이 오면 이 대화로 알려 준다 — 기다리며 확인하지 마라."}

    async def cancel(self, turn, tid: str, reason: str) -> dict:
        if not TICKET.fullmatch(tid):
            raise TfCallError("ticket은 LEADER-12 같은 tf 티켓 ID다")
        res = await self.run(self._pick(turn.session_id, tid), "cancel", "--", tid, reason, via=f"그리핀 세션 {turn.session_id}")
        status = res.get("status")
        if status not in ("cancelled", "doing"):
            raise TfCallError(f"tf 취소 결과를 확인하지 못했다: {status}")
        requested = status == "doing"
        return {"ok": True, "ticket": tid, "status": status, "cancel_requested": requested,
                "message": "실행 중이라 취소 요청을 기록했다. 아직 취소 완료는 아니다." if requested else "티켓을 취소했다."}

    async def show(self, n: dict, tid: str) -> dict:
        if not TICKET.match(tid):
            raise TfCallError("ticket은 LEADER-12 같은 tf 티켓 ID다")
        t = await self.run(n, "show", "--", tid)
        files = []
        for a in (t.get("attachments") or [])[:MAX_FILES]:
            ref = a.get("hash") or a.get("ref")
            try:
                files.append({"name": a.get("name"), "path": (await self.run(n, "attachment", "--", ref)).get("path")})
            except TfCallError:
                files.append({"name": a.get("name"), "path": None})
        thread = [{"author": x.get("author"), "type": x.get("type"), "text": str(x.get("text") or "")[:800]}
                  for x in (t.get("thread") or [])[-8:]]
        return {"ok": True, "ticket": {
            "id": t.get("id"), "title": t.get("title"), "kind": t.get("kind"), "status": t.get("status"),
            "from": t.get("from_addr"), "to": t.get("to_addr"), "progress": t.get("progress"),
            "body": _body_of(t)[:SHOW_TEXT], "result": str(t.get("result") or "")[:SHOW_TEXT] or None,
            "trace": t.get("trace"), "attachments": files, "thread": thread,
        }}

    async def inbox(self, n: dict) -> dict:
        board = await self.run(n, "board")
        items = [{"id": i.get("id"), "kind": i.get("kind"), "title": i.get("title"), "from": i.get("from"),
                  "choices": i.get("choices") or [], "summary": _body_of(i)[:300]} for i in board.get("inbox") or []]
        return {"ok": True, "instance": _instance(n), "inbox": items}

    async def answer_card(self, turn, tid: str, instance: str = "") -> dict:
        if not TICKET.match(tid):
            raise TfCallError("ticket은 LEADER-12 같은 tf 티켓 ID다")
        n = self._pick(turn.session_id, tid, instance)
        item = next((i for i in (await self.run(n, "board")).get("inbox") or [] if i.get("id") == tid), None)
        if item is None:
            raise TfCallError(f"{tid}는 {_instance(n)} tf에서 집주인 답을 기다리는 티켓이 아니다(이미 답했거나 사람 앞 티켓이 아님)")
        self.ask_card(turn.session_id, turn.id, item, n["id"])
        return {"ok": True, "message": "결정 카드를 띄웠다. 답은 집주인이 카드에서 고른다 — 대신 고르거나 기다리지 마라."}

    def ask_card(self, sid: int, turn_id: int | None, item: dict, node: str = "") -> None:
        self.e.emit(sid, turn_id, "tf_ask", {
            "ticket": item.get("id") or item.get("ticket"), "title": item.get("title", ""), "kind": item.get("kind"),
            "choices": item.get("choices") or [], "question": _body_of(item)[:600] or item.get("question", ""),
            "node": node or item.get("node") or self.cfg.tf_node,
        })

    # ── 소식 받기·깨우기 (서버 tf watch가 부른다, 4.3·4.4) ──
    def notify(self, sid: int, items: list[dict]) -> dict:
        s = self.e._session(sid)
        items = [i for i in items if TICKET.match(str(i.get("ticket") or ""))]
        if not items:
            return {"ok": True, "wake": "none"}
        for i in items:
            if i.get("kind") == "decision":  # 결정 카드는 깨우기와 상관없이 바로(4.5)
                self.ask_card(sid, None, i)
        closed = s["status"] == "closed"
        wake = "closed" if closed else "pending"
        self.e.emit(sid, None, "tf_notice", {"items": items, "wake": wake})
        if not closed:
            self._collect(sid, items)
        return {"ok": True, "wake": wake}

    def _collect(self, sid: int, items: list[dict]) -> None:
        self.buf.setdefault(sid, []).extend(items)
        if sid in self.timers and not self.timers[sid].done():
            return
        now = time.time()
        last = self.e.store.last_event(sid, "tf_wake")
        due = max(now + self.cfg.wake_batch, (last["at"] + self.cfg.wake_gap) if last else 0)
        self.timers[sid] = self.e.loop.create_task(self._fire_at(sid, due))

    async def _fire_at(self, sid: int, due: float) -> None:
        try:
            await asyncio.sleep(max(0.0, due - time.time()))
            while self._other_waking(sid):
                await asyncio.sleep(WAKE_RETRY)
            self.timers.pop(sid, None)
            self.fire(sid)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("세션 %s 깨우기 실패", sid)
            self.timers.pop(sid, None)

    def _other_waking(self, sid: int) -> bool:
        self.waking = {x for x in self.waking if x in self.e.tasks and not self.e.tasks[x].done()}
        # 답 끝으로 백그라운드 작업만 남은 세션은 깨우기를 붙잡지 않는다(AR-35 4.4)
        return any(x != sid and self.e.busy(x) for x in self.waking)

    def fire(self, sid: int) -> str:
        items = self.buf.pop(sid, [])
        if not items:
            return "none"
        s = self.e.store.session(sid)
        now = time.time()
        day = _day_start(now)
        why = None
        if s is None or s["status"] == "closed":
            why = "closed"
        elif self.e.store.count_events("tf_wake", day, sid) >= self.cfg.wake_per_session \
                or self.e.store.count_events("tf_wake", day) >= self.cfg.wake_total:
            why = "limit"
        if why:
            text = "끝난 대화예요 — 알림만 남겼어요" if why == "closed" else "자동 요약 한도를 넘어 알림만 남겼어요"
            if s is not None:
                self.e.emit(sid, None, "tf_unwoken", {"items": items, "reason": why, "text": text})
            return why
        self.e.emit(sid, None, "tf_wake", {"items": items})
        self.waking.add(sid)
        self.e.enqueue(sid, wake_prompt(items))
        return "woken"

    def rebatch(self) -> int:
        """켤 때: 열린 세션마다 마지막 깨우기·못 깨움 뒤에 온 '깨울' 소식(1시간 안)을 다시 묶는다."""
        since = time.time() - REBATCH_SECONDS
        n = 0
        for s in self.e.store.sessions("open", 500):
            evs = self.e.store.events_of(s["id"], ("tf_notice", "tf_wake", "tf_unwoken"))
            last = max((e["seq"] for e in evs if e["kind"] != "tf_notice"), default=0)
            items = [i for e in evs if e["kind"] == "tf_notice" and e["seq"] > last and e["at"] >= since
                     and e["data"].get("wake") == "pending" for i in e["data"].get("items") or []]
            if items:
                self._collect(s["id"], items)
                n += 1
        return n

    def shutdown(self) -> None:
        for t in self.timers.values():
            t.cancel()
