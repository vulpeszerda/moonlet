"""tf(taskforce) 인스턴스 연동 — 이 맥에서 도는 tf를 moonlet `tf` 메뉴에서 보고 처리한다.

tf를 import하지 않는다. 인스턴스마다 tf 버전이 다를 수 있으므로 노드 목록(`~/.config/taskforce/nodes.toml`, 엔진이 스스로
등록)에 적힌 그 인스턴스의 `cli`(taskforce 실행 파일)를 subprocess로 불러 JSON을 받는다(tf issue #78·#79).
  - 읽기: `ticket board|show|list -- <path> …`, `module show -- <path> <모듈>`, `logs <path> <run>`
  - 처리: `ticket apply|send|cancel|note --via=moonlet --user=<이메일> -- <path> …`, `module pause|resume -- <path> <모듈>`,
    `instance pause|resume -- <path>`(인스턴스 전체 멈춤, taskforce-engine#448 — 읽기는 노드 목록 state와 `ticket summary`)
  - 첨부: `ticket send --attach=<파일>`, `ticket attachment -- <path> <sha256:…>`(tf #143)
  명령은 "대상 → 동작 → 인스턴스" 순서다(taskforce-engine#384 둘째 단계, PR #389 — 옛 `human <path> …`·`tickets`·`pause`는 별칭).
  - 실시간: 노드마다 `watch <path> --since-seq N`을 띄워 두고, 사건을 SDUI 주제 갱신(`tf`, `tf:<노드>`, `tf:<노드>:<티켓>`)으로 넘긴다.

접근 권한은 역할이 아니라 사람마다 준다: 집주인은 전부, 다른 사람은 집주인이 준 인스턴스(그 아래 하위 노드 포함)만.
하위 노드(부모가 있는 노드)는 보기만 한다 — 사람 판단이 필요한 일은 이미 루트 inbox로 올라온다.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from .cc import EngineError, EngineOff
from .messaging import record_notice
from .models import Device, Record, User
from .notices import NOTICE, RESOLVED, TF_ASK
from .push import PushLane, PushSender

log = logging.getLogger(__name__)

ACCESS_COLLECTION = "tf_access"
NOTIFIED_COLLECTION = "tf_notified"  # 노드마다 의견 요청 알림을 보낸 티켓(#55)
NOTICE_KIND = "tf"  # 앱 안 알림 목록(messages 표)에 남기는 의견 요청의 kind
# 로그인 끊김 알림(UP-378 B): 노드마다 "보냄" 한 줄 — 서버를 다시 켜도 같은 끊김에 두 번 울리지 않게
LOGIN_COLLECTION = "tf_login_alert"
LOGIN_ATTEMPT = 6  # 쉼 1·2·4·8·16·30분 — 끊김 약 31분째(맥 알림 훅 backoff-alert.py와 같은 값, DV-6912)
LOGIN_STALL = "Claude 로그인이 끊겨 못 해요 · 맥에서 다시 로그인해 주세요"
# 모듈 오래 쉼 알림(집주인 지시 LEADER-1257): 노드·모듈마다 "보냄" 한 줄 — 한 멈춤에 한 번
BACKOFF_COLLECTION = "tf_backoff_alert"
BACKOFF_ATTEMPT = 8  # 쉼 1·2·4·8·16·30·30분 뒤 8번째 — 약 1.5시간째
# 실행 요약의 failure(tf SDK claude.FAILURE_KINDS) → 알림 글. "…로 오래 쉬고 있음"에 맞게 받침 없는(또는 ㄹ) 말로 끝낸다.
# busy(실행 자리가 다 차 30초씩 기다림)는 고장이 아니고 8번이어도 몇 분이라 알리지 않는다.
BACKOFF_FAILURES = {
    "auth": "로그인 만료",
    "quota": "사용량 한도",
    "network": "네트워크 오류",
    "stall": "응답 시간 초과",
    "crash": "실행 오류",
    "other": "기타 오류",
}
DEFAULT_NODES_FILE = Path.home() / ".config" / "taskforce" / "nodes.toml"
TICKET_ID = re.compile(r"^(?:[a-z0-9][a-z0-9_-]*\.)?[A-Z][A-Z0-9_]*-\d+$")  # 인스턴스 접두어 허용(tf #326, links.py와 같은 꼴)
MODULE_ADDR = re.compile(r"^/?[A-Za-z0-9_-]{1,32}$")
RUN_ID = re.compile(r"^R-\d+$")
ATTACH_REF = re.compile(r"^sha256:[0-9a-f]{64}$")
HUMAN_ADDRS = ("@up", "@up:AU")  # 사람 앞 티켓 주소(감사 직통 포함)
LINK_HOURS = 2  # 첨부 링크 유효 시간(시 단위로 끊어 같은 화면이면 같은 주소 — 이미지 캐시가 맞게)
SEND_DEDUPE_SECONDS = 10  # 같은 사람의 같은 지시가 이 안에 또 오면 tf에 다시 보내지 않는다(moonlet tf DV-151)


class TfError(Exception):
    """tf 명령 실패 — 사용자에게 그대로 보여 줄 문구."""


@dataclass(frozen=True)
class Node:
    id: str  # "<인스턴스>:<층 경로>" 예 "tftf:/", "tftf:/DV"
    path: str
    parent: str
    cli: str
    pid: int
    state: str
    alive_at: float
    beat: float

    @property
    def instance(self) -> str:
        return self.id.split(":", 1)[0]

    @property
    def layer(self) -> str:
        return self.id.split(":", 1)[1] if ":" in self.id else "/"

    @property
    def is_root(self) -> bool:
        return not self.parent

    @property
    def up(self) -> bool:
        """엔진 프로세스가 떠 있다 — 최근 하트비트 3번 안 + pid 살아 있음(state는 안 본다)."""
        if self.state not in ("running", "paused") or time.time() - self.alive_at > self.beat * 3:
            return False
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True

    @property
    def alive(self) -> bool:
        """일하는 중: running 표시 + 엔진이 떠 있음. 인스턴스 멈춤(paused)은 엔진이 떠 있어도 거짓이다
        (홈 배지·Claude 사용량은 멈춘 tf를 세지 않는다 — UX-243)."""
        return self.state == "running" and self.up

    @property
    def paused(self) -> bool:
        """인스턴스 전체 멈춤(taskforce-engine#448) — 엔진은 떠 있고 새 실행·정기점검·자동 업데이트만 쉰다."""
        return self.state == "paused" and self.up

    @property
    def resuming(self) -> bool:
        """다시 켠 뒤 엔진이 밀린 tf 업데이트를 한 번 하는 중(그동안 새 실행도 쉰다). 엔진은 이 값을 노드 목록에 싣지 않아
        다시 켜기 응답·watch 사건(instance.resumed → instance.resume_upgraded)으로 서버가 기억한다."""
        at = RESUMING.get(self.id)
        if at is not None and time.time() - at > RESUMING_MAX_SECONDS:
            RESUMING.pop(self.id, None)  # 사건을 놓쳤으면(서버 재시작 등) 오래 붙들지 않는다
            at = None
        return at is not None and self.alive


# 인스턴스 멈춤·다시 켜기 상태 중 엔진이 노드 목록에 싣지 않는 것(노드 id → 값, 서버 메모리 — 재시작하면 잊어도 된다)
RESUMING: dict[str, float] = {}  # 다시 켠 시각
RESUME_FAILED: dict[str, str] = {}  # 다시 켜기 실패 이유(다음 멈춤·다시 켜기 성공 때 지운다)
ROLLED_BACK: dict[str, float] = {}  # 다시 켤 때 tf 업데이트가 실패해 이전 버전으로 되돌린 시각
RESUMING_MAX_SECONDS = 1800
ROLLED_BACK_SHOW_SECONDS = 86400


def instance_event(node_id: str, event: dict) -> bool:
    """watch 사건 하나로 위 상태를 고친다. 인스턴스 멈춤과 관련된 사건이면 참."""
    typ = str(event.get("type") or "")
    if typ == "instance.paused":
        RESUMING.pop(node_id, None)
        RESUME_FAILED.pop(node_id, None)
        ROLLED_BACK.pop(node_id, None)
    elif typ == "instance.resumed":
        RESUMING[node_id] = time.time()
        RESUME_FAILED.pop(node_id, None)
        ROLLED_BACK.pop(node_id, None)
    elif typ == "instance.resume_upgraded":
        RESUMING.pop(node_id, None)
    elif typ == "engine.upgrade_failed" and node_id in RESUMING and event.get("rolled_back"):
        ROLLED_BACK[node_id] = time.time()
    else:
        return False
    return True


def rolled_back(node_id: str) -> bool:
    return time.time() - ROLLED_BACK.get(node_id, 0) < ROLLED_BACK_SHOW_SECONDS


def iso_ts(value) -> float | None:
    """엔진이 주는 ISO 시각(멈춘 시각 등) → epoch. 못 읽으면 None."""
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def nodes_file(settings) -> Path:
    return Path(settings.tf_nodes_file).expanduser() if settings.tf_nodes_file else DEFAULT_NODES_FILE


def load_nodes(settings) -> list[Node]:
    try:
        raw = tomllib.loads(nodes_file(settings).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        if not isinstance(e, FileNotFoundError):
            log.warning("tf 노드 목록을 읽지 못했습니다: %s", e)
        return []
    out = []
    for n in raw.get("nodes", []):
        if not n.get("id") or not n.get("path") or not n.get("cli"):
            continue  # cli 경로가 없는 옛 tf(#79 이전)는 부를 방법이 없다
        out.append(
            Node(
                id=str(n["id"]), path=str(n["path"]), parent=str(n.get("parent") or ""), cli=str(n["cli"]),
                pid=int(n.get("pid") or 0), state=str(n.get("state") or ""),
                alive_at=float(n.get("alive_at") or 0), beat=float(n.get("beat") or 30),
            )
        )
    return out


# ---- 접근 권한 ----


def access_record(session: Session, user_id: int) -> Record | None:
    for r in session.scalars(select(Record).where(Record.collection == ACCESS_COLLECTION)):
        if r.data.get("user_id") == user_id:
            return r
    return None


def granted_instances(session: Session, user: User) -> set[str] | None:
    """볼 수 있는 인스턴스 이름. None이면 전부(집주인)."""
    if user.is_owner:
        return None
    record = access_record(session, user.id)
    return set(record.data.get("instances", [])) if record else set()


def has_access(session: Session, user: User) -> bool:
    granted = granted_instances(session, user)
    return granted is None or bool(granted)


def set_instances(session: Session, user_id: int, instances: set[str]) -> None:
    record = access_record(session, user_id)
    data = {"user_id": user_id, "instances": sorted(instances)}
    if record is None:
        session.add(Record(collection=ACCESS_COLLECTION, data=data))
    else:
        record.data = data
    session.commit()


def drop_access(session: Session, user_id: int) -> None:
    """구성원을 지울 때 그 사람의 tf 권한 줄도 지운다(issue #817). commit은 부르는 쪽이 한다."""
    for r in session.scalars(select(Record).where(Record.collection == ACCESS_COLLECTION)):
        if r.data.get("user_id") == user_id:
            session.delete(r)


def users_for_instance(session: Session, instance: str) -> set[int]:
    """그 인스턴스 갱신을 받을 사용자(집주인 + 받은 사람)."""
    ids = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
    for r in session.scalars(select(Record).where(Record.collection == ACCESS_COLLECTION)):
        if instance in r.data.get("instances", []):
            ids.add(r.data["user_id"])
    return ids


# ---- 첨부 링크 ----
# 앱의 이미지 노드·브라우저는 로그인 헤더를 못 실으므로, 화면을 그릴 때 사람·노드·첨부를 묶어 서명한 짧은 링크를 준다.
# 받을 때 그 사람의 노드 접근 권한을 다시 확인한다(routers/tf.py).


def ref_of(attachment: dict) -> str:
    h = str(attachment.get("hash") or "")
    return h if h.startswith("sha256:") else "sha256:" + h


def attachment_link(secret: str, user_id: int, node_id: str, ref: str, now: float | None = None) -> str:
    exp = (int(now or time.time()) // 3600 + LINK_HOURS) * 3600
    query = urlencode({"u": user_id, "node": node_id, "ref": ref, "exp": exp, "sig": _sign(secret, user_id, node_id, ref, exp)})
    return f"/api/tf/attachment?{query}"


def check_link(secret: str, user_id: int, node_id: str, ref: str, exp: int, sig: str) -> bool:
    return exp > time.time() and hmac.compare_digest(sig, _sign(secret, user_id, node_id, ref, exp))


def _sign(secret: str, user_id: int, node_id: str, ref: str, exp: int) -> str:
    msg = f"tf-attachment\n{user_id}\n{node_id}\n{ref}\n{exp}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


# ---- 명령 실행 ----


class TfCli:
    def __init__(self, settings):
        self.settings = settings
        # 보내기를 두 번 누르면 요청이 겹쳐 와 Leader 티켓이 둘 생겼다(DV-151). 지시 내용으로 묶어 한 번만 보낸다.
        self._send_lock = threading.Lock()
        self._recent_sends: dict[str, tuple[float, dict]] = {}

    def run(self, node: Node, *args: str, stdin: str | None = None, parse: bool = True) -> Any:
        """그 노드의 taskforce를 부른다. 위치 인자는 호출하는 쪽이 `--` 뒤에 둬서 '-'로 시작하는 글이 옵션으로 읽히지 않게 한다."""
        cmd = [node.cli, *args]
        try:
            p = subprocess.run(
                cmd, input=stdin, capture_output=True, text=True, timeout=self.settings.tf_cli_timeout_seconds,
                cwd=node.path,
            )
        except subprocess.TimeoutExpired:
            raise TfError("tf가 제때 응답하지 않았어요") from None
        except OSError as e:
            raise TfError(f"tf를 실행하지 못했어요: {e.strerror or e}") from None
        if p.returncode != 0:
            raise TfError(_error_text(p.stderr) or f"tf 명령이 실패했어요(종료 코드 {p.returncode})")
        if not parse:
            return p.stdout
        try:
            return json.loads(p.stdout)
        except json.JSONDecodeError:
            raise TfError("tf 응답을 읽지 못했어요") from None

    def ticket(self, node: Node, action: str, *args: str, user: User | None = None, stdin: str | None = None,
               group: str = "ticket") -> Any:
        """`<group> <action> [옵션] -- <path> <위치 인자>`. args에서 `--` 앞은 옵션, 뒤는 위치 인자(없으면 전부 옵션)."""
        opts, pos = (args[:args.index("--")], args[args.index("--") + 1:]) if "--" in args else (args, ())
        via = ["--via=moonlet", f"--user={user.email}"] if user is not None else []
        return self.run(node, group, action, *via, *opts, "--", node.path, *pos, stdin=stdin)

    # 읽기
    def board(self, node: Node) -> dict:
        return self.ticket(node, "board")

    def show(self, node: Node, tid: str) -> dict:
        return self.ticket(node, "show", "--", _ticket(tid))

    def tickets(self, node: Node, to: str, status: str, limit: int, before: str | None = None) -> dict:
        """티켓 목록 한 페이지(tf #87). {"tickets": [...], "next": 커서|None}. 옛 tf에는 이 명령이 없어 TfError.
        to는 모듈 주소나 사람 주소(@up·@up:AU — 지난 보고, moonlet #152)."""
        if not (MODULE_ADDR.match(to) or to in HUMAN_ADDRS) or status not in ("open", "closed"):
            raise TfError("잘못된 요청이에요")
        args = [f"--to={to}", f"--status={status}", f"--limit={limit}"] + ([f"--before={before}"] if before else [])
        return self.ticket(node, "list", *args)

    def rules(self, node: Node, module: str) -> str:
        """그 모듈 앞에 엔진이 쌓아 넣는 규칙 전문(층 규칙 → R&R 등록본 → RULES.md → GOALS.md). 엔진 명령 `rules`(읽기만)."""
        if not MODULE_ADDR.match(module):
            raise TfError("잘못된 모듈이에요")
        return self.run(node, "rules", "--", node.path, module.lstrip("/"), parse=False)

    def module(self, node: Node, module: str) -> dict:
        """모듈 하나의 홈·실행 설정·agent.toml·실행 때 시스템 프롬프트 전문(taskforce-engine#383). 옛 엔진에는 없어 TfError."""
        if not MODULE_ADDR.match(module):
            raise TfError("잘못된 모듈이에요")
        return self.ticket(node, "show", "--", module.lstrip("/"), group="module")

    def set_model(self, node: Node, user: User, module: str, model: str | None = None,
                  backend: str | None = None, effort: str | None = None) -> dict:
        """agent.toml 맨 위 backend·model·effort 바꾸기(None = 그대로, ""면 기본) — 다음 실행부터, 엔진 재시작 없음
        (taskforce-engine#391·#432). backend를 바꾸면 주지 않은 model·effort는 그 backend 기본으로 돌아간다.
        → {"before", "after", "changed", "model", "applies", "kept_by_kind"}."""
        if not MODULE_ADDR.match(module):
            raise TfError("잘못된 모듈이에요")
        opts = [f"--{k}={v}" for k, v in (("backend", backend), ("effort", effort)) if v is not None]
        pos = [module.lstrip("/")] + ([model] if model is not None else [])
        return self.ticket(node, "set-model", *opts, "--", *pos, user=user, group="module")

    def set_all(self, node: Node, user: User, backend: str, model: str, effort: str, dry_run: bool) -> dict:
        """층의 SDK 에이전트 모듈 전부를 같은 backend·model·effort로(""면 기본, taskforce-engine#432). 하나라도 거절되면 아무것도 안 바꾼다.
        dry_run이면 바꾸지 않고 결과만 → {"changed": [{module, before, after, kept_by_kind}], "unchanged", "skipped", "kept_by_kind"}."""
        opts = [f"--backend={backend}", f"--model={model}", f"--effort={effort}"] + (["--dry-run"] if dry_run else [])
        return self.ticket(node, "set-all", *opts, user=user, group="module")

    def logs(self, node: Node, run_id: str, stream: str) -> str:
        if not RUN_ID.match(run_id) or stream not in ("out", "err"):
            raise TfError("잘못된 요청이에요")
        return self.run(node, "logs", f"--stream={stream}", "--", node.path, run_id, parse=False)

    # 처리
    def answer(self, node: Node, user: User, answers: list[tuple[str, str, str]], attach: list[Path] = ()) -> list[dict]:
        """(티켓, 선택, 코멘트)들. `apply`를 쓰는 이유: 보류는 코멘트만 남기고, 보고 코멘트는 Leader 피드백으로 가는 tf 규칙을 그대로 탄다.
        attach: 답 하나(answers가 한 건)에 붙일 파일 — [answer_steps] 길로(apply는 첨부를 못 받는다)."""
        if attach:
            if len(answers) != 1:
                raise TfError("첨부는 답 하나에만 붙일 수 있어요")
            tid, choice, note = answers[0]
            out: list[dict] = []
            for action, args, stdin in answer_steps(tid, self.show(node, tid).get("kind") or "", choice, note, attach):
                r = self.ticket(node, action, *args, user=user, stdin=stdin)
                out = r if isinstance(r, list) else out or [{"id": tid, "choice": choice, "result": "처리"}]
            return out
        lines = ["결정 보드 답변"]
        for tid, choice, note in answers:
            lines.append(_apply_line(tid, choice, note))
        return self.ticket(node, "apply", "--", "-", user=user, stdin="\n".join(lines) + "\n")

    def send(self, node: Node, user: User, text: str, priority: str, refs: list[str], attach: list[Path] = ()) -> dict:
        """attach: 붙일 파일 경로(tf가 읽어 내용 해시로 저장한다 — tf #143).
        같은 지시가 [SEND_DEDUPE_SECONDS] 안에 또 오면(겹쳐 온 것도 앞 것이 끝나길 기다려) 처음 결과를 그대로 돌려준다."""
        args = [f"--priority={priority}"] if priority else []
        if refs:
            args.append("--refs=" + ",".join(_ticket(r) for r in refs))
        # 사진은 매번 다른 임시 경로에 쓰이니 경로가 아니라 내용으로 묶는다
        key = hashlib.sha256("\0".join([node.id, user.email, text, *args]).encode())
        for p in attach:
            key.update(hashlib.sha256(Path(p).read_bytes()).digest())
        args += [f"--attach={p}" for p in attach]
        with self._send_lock:
            now = time.monotonic()
            self._recent_sends = {k: v for k, v in self._recent_sends.items() if now - v[0] < SEND_DEDUPE_SECONDS}
            if (hit := self._recent_sends.get(key.hexdigest())) is not None:
                log.info("같은 지시가 겹쳐 와 tf에 다시 보내지 않음 user=%s node=%s → %s", user.email, node.id, hit[1].get("id"))
                return hit[1]
            result = self.ticket(node, "send", *args, "--", text, user=user)
            self._recent_sends[key.hexdigest()] = (time.monotonic(), result)
            return result

    def attachment(self, node: Node, ref: str) -> dict:
        """첨부의 name·size·mime·path(읽기 전용 원본) — tf #143."""
        if not ATTACH_REF.match(ref or ""):
            raise TfError("잘못된 첨부예요")
        return self.ticket(node, "attachment", "--", ref)

    def cancel(self, node: Node, user: User, tid: str, reason: str) -> dict:
        return self.ticket(node, "cancel", "--", _ticket(tid), reason, user=user)

    def note(self, node: Node, user: User, tid: str, text: str) -> dict:
        return self.ticket(node, "note", "--", _ticket(tid), text, user=user)

    def pause(self, node: Node, user: User, module: str, reason: str, resume: bool = False) -> Any:
        if not MODULE_ADDR.match(module):
            raise TfError("잘못된 모듈이에요")
        # 옛 pause/resume에는 경유 기록 옵션이 없어서 이유 앞에 누가 했는지 붙여 왔다(보드에 보이는 글이라 그대로 둔다).
        why = f"[moonlet · {user.email}] {reason}".strip()
        return self.run(node, "module", "resume" if resume else "pause", f"--reason={why}", "--", node.path, module.lstrip("/"),
                        parse=False)

    def summary(self, node: Node) -> dict:
        """허브 카드용 요약 — 인스턴스가 멈춰 있으면 paused = {"by","reason","at"(ISO)}, 아니면 None(taskforce-engine#448)."""
        return self.ticket(node, "summary")

    def instance(self, node: Node, user: User, resume: bool = False, reason: str = "") -> Any:
        """인스턴스 전체 멈추기·다시 켜기(`instance pause|resume -- <path>`, taskforce-engine#448). 엔진 프로세스는 멈춘 동안에도
        떠 있고, 이 명령은 엔진 DB에 바로 쓰므로 moonlet 노드 자신이 멈춰 있어도 서버가 다시 켤 수 있다.
        엔진 거절(이미 멈춤 등)은 TfError."""
        why = f"[moonlet · {user.email}] {reason}".strip()
        return self.run(node, "instance", "resume" if resume else "pause", f"--reason={why}", "--", node.path, parse=False)


# 선택지는 tf가 inbox 항목마다 주는 choices를 그대로 쓴다(tf #131). 아래는 choices가 없는 옛 tf용 대체 목록.
DECISION_CHOICES = ("채택", "수정 채택", "기각", "보류")


def item_choices(item: dict) -> list[str]:
    if isinstance(item.get("choices"), list) and item["choices"]:
        return [str(c) for c in item["choices"]]
    return list(DECISION_CHOICES) if item.get("kind") == "decision" else ["확인"]


RECOMMENDED = " (추천)"  # tf choices에서 추천 안 끝에 붙는 표시(tf humanboard._option_choice)
# 칩 없이 글·첨부만 보낸 답이 고르는 선택지(LEADER-920 안 B "칩을 누르지 않고 ↑ = 다른 방향"). 앞에 있는 것부터, choices에 있는 것만.
# 안이 있는 결정 = 다른 방향 · 사람 작업 = 결과 붙임 · 보고 = 후속 지시 · 안 없는 옛 결정 = 수정 채택
FREE_CHOICES = ("다른 방향", "결과 붙임", "후속 지시", "수정 채택")
NOTE_FIRST = ("보류",)  # 엔진 규칙상 티켓이 열린 채 남는 답 — 첨부는 결과가 아니라 스레드 note로


def free_choice(choices: list[str]) -> str | None:
    return next((c for c in FREE_CHOICES if c in choices), None)


def answer_chips(choices: list[str], free: str | None = None) -> list[dict]:
    """답하기 입력창의 칩(LEADER-920): 선택지 하나마다 {label, choice, recommended}. 글로 답하는 선택지([free_choice])는 칩이 아니라 ↑다."""
    out = []
    for c in choices:
        if c == free:
            continue
        rec = c.endswith(RECOMMENDED)
        out.append({"label": c[:-len(RECOMMENDED)] if rec else c, "choice": c, "recommended": rec})
    return out


def answer_steps(tid: str, kind: str, choice: str, note: str, attach: list[Path]) -> list[tuple[str, list[str], str | None]]:
    """첨부가 붙은 사람 답 하나 → tf 명령들 [(동작, 인자, stdin)]. `apply`는 첨부를 못 받아서(taskforce-engine 이슈로 요청) 둘로 나눈다:
    - 결정의 답(보류 말고): `answer <티켓> "<선택> — <코멘트>" --attach=…` — 엔진 humanboard.answer의 done과 같은 결과 글에 첨부가 붙는다
      (담당 모듈은 블로커 결과의 attachments 해시로 `tf fetch`). 선택은 "B: 라벨 (추천)"이면 "(추천)"을 뗀다(humanboard.resolve와 같다).
    - 보류(열린 채 남음)·보고(코멘트가 Leader 피드백으로 감): 엔진 규칙을 그대로 타게 `note --attach`로 스레드에 붙이고 `apply`."""
    tid, choice, note = _ticket(tid), _one_line(choice), _one_line(note)
    refs = [f"--attach={p}" for p in attach]
    if kind == "decision" and choice not in NOTE_FIRST:
        picked = choice[:-len(RECOMMENDED)] if choice.endswith(RECOMMENDED) else choice
        return [("answer", [*refs, "--", tid, f"{picked} — {note}" if note else picked], None)]
    return [("note", [*refs, "--", tid, f"[{choice}] 답에 붙인 파일" + (f" — {note}" if note else "")], None),
            ("apply", ["--", "-"], f"결정 보드 답변\n{_apply_line(tid, choice, note)}\n")]


# ---- 답에 붙일 파일 맡기기(LEADER-920) ----
# 앱은 고르는 즉시 한 파일씩(큰 동영상은 조각으로) 맡기고, 답할 때 받은 id만 보낸다 — 한 요청에 base64로 다 실으면
# Cloudflare 요청 한도(100MB)에 걸린다. tf가 답할 때 파일을 읽어 자기 저장소에 넣으므로, 여기는 잠깐 두는 자리다.
ANSWER_MAX_FILES = 5
ANSWER_FILE_MAX = 100 * 1024 * 1024  # 파일 하나(동영상 100MB, LEADER-920)
ANSWER_CHUNK = 8 * 1024 * 1024  # 앱이 나눠 올리는 조각 하나
STAGE_TTL = 24 * 3600
FILE_ID = re.compile(r"^ta_[0-9a-f]{16}$")  # 맡긴 파일 하나 = 이 이름의 폴더 안에 원래 이름 그대로(tf가 그 이름으로 저장한다)


def stage_dir() -> Path:
    import tempfile

    return Path(os.environ.get("MOONLET_TF_STAGE") or Path(tempfile.gettempdir()) / "moonlet-tf-answer")


def stage(name: str, data: bytes, size: int | None = None) -> dict:
    """답에 붙일 파일(또는 첫 조각)을 맡긴다 → {file_id, name}. 하루 지난 맡긴 파일은 지운다."""
    import shutil

    if not data:
        raise TfError("빈 파일이에요")
    if len(data) > ANSWER_FILE_MAX or (size or 0) > ANSWER_FILE_MAX:
        raise TfError(f"파일 하나는 {ANSWER_FILE_MAX // 1024 // 1024}MB까지 붙일 수 있어요")
    d = stage_dir()
    d.mkdir(parents=True, exist_ok=True)
    old = time.time() - STAGE_TTL
    for p in d.iterdir():
        try:
            if p.stat().st_mtime < old:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass
    safe = re.sub(r"[^\w.\- ]+", "_", Path(name).name).strip(" .")[:80] or "file"
    file_id = f"ta_{os.urandom(8).hex()}"
    (d / file_id).mkdir()
    (d / file_id / safe).write_bytes(data)
    return {"file_id": file_id, "name": safe}


def stage_append(file_id: str, data: bytes) -> dict:
    path = staged(file_id)
    if path.stat().st_size + len(data) > ANSWER_FILE_MAX:
        path.unlink(missing_ok=True)
        raise TfError(f"파일 하나는 {ANSWER_FILE_MAX // 1024 // 1024}MB까지 붙일 수 있어요")
    with path.open("ab") as f:
        f.write(data)
    return {"file_id": file_id, "name": path.name}


def staged(file_id: str) -> Path:
    d = stage_dir() / str(file_id or "")
    files = [p for p in d.iterdir() if p.is_file()] if FILE_ID.match(str(file_id or "")) and d.is_dir() else []
    if len(files) != 1:
        raise TfError("올린 파일을 찾지 못했어요. 다시 붙여 주세요")
    return files[0]


def staged_files(value) -> list[Path]:
    """답하기 입력창 첨부 값 [{file_id, name, uploading?}] → 맡긴 파일 경로. 아직 올리는 중인 것이 있으면 거절."""
    if not value:
        return []
    if not isinstance(value, list) or len(value) > ANSWER_MAX_FILES:
        raise TfError(f"파일은 한 번에 {ANSWER_MAX_FILES}개까지 붙일 수 있어요")
    if any(not isinstance(x, dict) or not x.get("file_id") for x in value):
        raise TfError("파일을 올리는 중이에요. 다 올라간 뒤 보내 주세요")
    return [staged(str(x["file_id"])) for x in value]


def stage_item(item) -> dict:
    """앱이 맡기는 파일 한 개(또는 조각): 첫 조각 {name, mime, size, data} · 다음 조각 {file_id, data}(data는 base64) → {file_id, name}."""
    import base64
    import binascii

    if not isinstance(item, dict) or not item.get("data"):
        raise TfError("파일을 읽지 못했어요")
    if len(str(item["data"])) * 3 // 4 > ANSWER_CHUNK * 2:
        raise TfError("한 번에 너무 큰 조각이에요 — 앱을 업데이트해 주세요")
    try:
        data = base64.b64decode(str(item["data"]), validate=True)
    except (binascii.Error, ValueError):
        raise TfError("파일을 읽지 못했어요") from None
    if isinstance(item.get("file_id"), str) and item["file_id"]:
        return stage_append(item["file_id"], data)
    size = item.get("size") if isinstance(item.get("size"), int) else None
    return stage(str(item.get("name") or "file")[:200], data, size)


def is_report(item: dict) -> bool:
    """확인만 하면 되는 보고 — 종류가 report이거나 고를 답이 "확인" 하나뿐(#54).
    tf는 보고마다 "확인 / 다시 해 줘 / 후속 지시"를 붙여 주므로(tf #131) 선택지가 있어도 report는 보고다(#137).
    노드 화면의 "보고" 구역·"모두 확인"(ack_all)과 의견 요청 알림(#55)이 같은 기준을 쓴다."""
    return item.get("kind") == "report" or item_choices(item) == ["확인"]


def _ticket(tid: str) -> str:
    if not TICKET_ID.match(tid or ""):
        raise TfError("잘못된 티켓 번호예요")
    return tid


def _one_line(value: str) -> str:
    # str.split()은 엔진 apply가 줄로 나누는 문자(\n·\r· ·\x1c 등, str.splitlines)를 모두 공백으로 본다
    return " ".join((value or "").split())


_OPTION_ID = re.compile(r"^([A-Za-z0-9]+): ")


def _apply_line(tid: str, choice: str, note: str) -> str:
    """apply 답 줄 `- <티켓> | <선택> | <코멘트>`(#834). 엔진(humanboard._LINE)은 코멘트 칸을 줄 끝까지 받아 `|`가 그대로 가지만,
    선택 칸은 `|`를 못 받는다(줄이 말없이 버려진다). 안 라벨에 `|`가 있으면 엔진이 함께 받는 안 id("B")만 보낸다."""
    choice = _one_line(choice)
    if "|" in choice:
        m = _OPTION_ID.match(choice)
        if not m:
            raise TfError("선택지에 '|'가 있어 보낼 수 없어요")
        choice = m.group(1)
    return f"- {_ticket(tid)} | {choice} | {_one_line(note)}"


def _error_text(stderr: str) -> str:
    for line in reversed(stderr.strip().splitlines()):
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("error"):
            return str(data["error"])
    return stderr.strip().splitlines()[-1][:300] if stderr.strip() else ""


# ---- 실시간: watch → SDUI 주제 갱신 ----


class TfWatcher:
    """살아 있는 노드마다 `watch`를 하나씩 띄워 두고, 사건을 모아 SDUI 주제 갱신으로 보낸다.

    진행 한 줄(ticket.progress)은 자주 오므로 주제를 잠깐 모았다가 한 번에 보낸다. 끊기면 마지막 seq부터 이어 받는다.
    루트 노드에 티켓 사건이 오면 inbox를 읽어, 새로 온 의견 요청을 안드로이드 기기에 푸시로 알린다(#55).
    그리핀(cc)이 있으면 그리핀이 보낸 지시(trace 뿌리)의 사람 앞 티켓·뿌리 끝남을 그 대화로 넘기고, 그 티켓의 의견 요청 푸시는
    보내지 않는다 — 그리핀 쪽 푸시 하나만 간다(AR-32 4.2).
    """

    def __init__(self, settings, db, hub, push: PushSender | None = None, cc=None, notices=None):
        self.settings = settings
        self.db = db
        self.hub = hub
        self.push = PushLane.wrap(push)  # 알림 푸시 줄 — 화면 갱신 묶음이 FCM을 기다리지 않게(#587)
        self.notices = notices  # notices.NoticeBoard — 해결된 알림 지우기
        self.cc = cc  # cc.EngineClient(그리핀 세션 엔진). None이면 그리핀 연결을 하지 않는다
        self.cli = TfCli(settings)
        self.tasks: dict[str, asyncio.Task] = {}
        self.seq: dict[str, int] = {}
        self.pending: dict[str, set[str]] = {}  # 인스턴스 → 주제
        self.inbox_changed: dict[str, Node] = {}  # 노드 → inbox를 다시 볼 루트 노드
        # 루트 노드마다(그리핀은 세션 레포의 tf로 보낸다, LEADER-688)
        self.griffin_new: dict[str, dict[str, tuple[str, str]]] = {}  # 새 사람 앞 티켓 → (trace, 종류)
        self.griffin_done: dict[str, set[str]] = {}  # 끝난 티켓(연결된 뿌리면 '지시가 끝남')
        self.login_events: dict[str, tuple[Node, list[dict]]] = {}  # 노드 → 쉼·정상 종료 사건(로그인 끊김 알림)
        self._main: asyncio.Task | None = None
        self.backoff_out: set[tuple[str, str]] = set()  # 오래 쉼 알림을 보낸 (노드, 모듈) — DB BACKOFF_COLLECTION의 거울
        if db is None:
            return
        with db.open() as session:  # 다시 켜도 "보냄" 상태를 이어 간다 — 화면의 멈춤 이유 줄도 이것을 본다
            LOGIN_OUT.clear()
            LOGIN_OUT.update({r.data["node"]: r.data for r in session.scalars(
                select(Record).where(Record.collection == LOGIN_COLLECTION)) if r.data.get("node")})
            self.backoff_out = {(r.data["node"], r.data["module"]) for r in session.scalars(
                select(Record).where(Record.collection == BACKOFF_COLLECTION)) if r.data.get("node") and r.data.get("module")}

    def start(self) -> None:
        self._main = asyncio.create_task(self._loop())

    async def close(self) -> None:
        for t in [self._main, *self.tasks.values()]:
            if t:
                t.cancel()
        await asyncio.gather(*[t for t in [self._main, *self.tasks.values()] if t], return_exceptions=True)

    async def _loop(self) -> None:
        last_flush = 0.0
        last_scan = 0.0
        while True:
            now = time.monotonic()
            if now - last_scan >= self.settings.tf_scan_seconds:
                last_scan = now
                self._sync(load_nodes(self.settings))
            if self.pending and now - last_flush >= self.settings.tf_flush_seconds:
                last_flush = now
                await self._flush()
            await asyncio.sleep(0.5)

    def _sync(self, nodes: list[Node]) -> None:
        alive = {n.id: n for n in nodes if n.up}  # 멈춘 tf도 본다 — 다시 켜기·업데이트 사건을 받아야 한다
        for node_id in list(self.tasks):
            if node_id not in alive or self.tasks[node_id].done():
                self.tasks.pop(node_id).cancel()
        for node_id, node in alive.items():
            if node_id not in self.tasks:
                self.tasks[node_id] = asyncio.create_task(self._watch(node))

    async def _watch(self, node: Node) -> None:
        # 처음 붙을 때는 지금부터 받는다(지난 사건은 화면을 새로 불러오면 그만). 다시 붙을 때만 이어 받는다.
        args = [node.cli, "watch", node.path]
        if node.id in self.seq:
            args.append(f"--since-seq={self.seq[node.id]}")
        try:
            proc = await asyncio.create_subprocess_exec(
                *args, cwd=node.path, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=1 << 20
            )
        except OSError as e:
            log.warning("tf watch 실행 실패 %s: %s", node.id, e)
            return
        try:
            assert proc.stdout is not None
            async for line in proc.stdout:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event.get("seq"), int):
                    self.seq[node.id] = event["seq"]
                self._collect(node, event)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    def _collect(self, node: Node, event: dict) -> None:
        CHANGED_AT[node.id] = time.time()
        topics = self.pending.setdefault(node.instance, set())
        topics.add(f"tf:{node.id}")
        if event.get("ticket"):
            topics.add(f"tf:{node.id}:{event['ticket']}")
        if instance_event(node.id, event) or str(event.get("type", "")).startswith(("ticket.", "engine.", "module.")):
            topics.add("tf")
        if node.is_root and str(event.get("type", "")).startswith("ticket."):
            self.inbox_changed[node.id] = node
        if self.cc is not None and node.is_root:
            self._collect_griffin(node, event)
        if is_login_event(event):
            self.login_events.setdefault(node.id, (node, []))[1].append(event)

    def _collect_griffin(self, node: Node, event: dict) -> None:
        """그리핀으로 돌려보낼 후보(AR-32 4.2-1): 사람 앞 새 티켓, 끝난 티켓(집주인이 직접 끝낸 것은 빼고 — 4.3).
        사람 앞 티켓은 trace가 없어도 모은다 — 어느 지시 것인지는 flush 때 board의 블로커로 가린다(linked_root)."""
        tid, typ = str(event.get("ticket") or ""), event.get("type")
        if typ == "ticket.created" and event.get("to") in HUMAN_ADDRS:
            self.griffin_new.setdefault(node.id, {})[tid] = (str(event.get("trace") or ""), str(event.get("kind") or ""))
        elif typ == "ticket.transition" and event.get("to") in CLOSED_STATUSES \
                and not str(event.get("by") or "").startswith(("@up", "@outer")):
            self.griffin_done.setdefault(node.id, set()).add(tid)

    async def _flush(self) -> None:
        pending, self.pending = self.pending, {}
        for instance, topics in pending.items():
            with self.db.open() as session:
                user_ids = users_for_instance(session, instance)
            await self.hub.broadcast({"type": "ui", "topics": sorted(topics)}, user_ids=user_ids)
        changed, self.inbox_changed = self.inbox_changed, {}
        for node in changed.values():
            board, linked = await self.notify_griffin(node)
            await self.notify_asks(node, board, skip=linked)
        login, self.login_events = self.login_events, {}
        for node, events in login.values():
            await self.notify_login(node, events)
            await self.notify_backoff(node, events)

    async def notify_backoff(self, node: Node, events: list[dict]) -> None:
        """tf 모듈이 오래 쉬면(module.backoff의 attempt ≥ 8) 그 노드·모듈에 대해 집주인 안드로이드 기기에 한 번 알린다(LEADER-1257).
        로그인 끊김 알림(노드 단위, 6번째)과 따로 간다 — 집주인 지시 "둘 다".
        다시 보내도 되는 때는 그 모듈이 실제로 되살아났을 때다: claude가 돌아 정상으로 끝난 실행(run.ended), 또는 쉼 횟수가
        처음부터 다시 센 쉼(attempt < 8). module.backoff_ended는 쉼 한 번(최대 30분)이 끝날 때마다 오는 재시도 신호라
        여기서 풀면 30분마다 다시 울린다 — 풀지 않는다. 풀 때 기기 알림도 지운다."""
        for event in events:
            module = str(event.get("module") or "")
            if not module:
                continue
            key = (node.id, module)
            if event.get("type") == "run.ended" or (event.get("type") == "module.backoff"
                                                     and int(event.get("attempt") or 0) < BACKOFF_ATTEMPT):
                if key in self.backoff_out:
                    await self._backoff_back(node, module)
                continue
            if key in self.backoff_out or int(event.get("attempt") or 0) < BACKOFF_ATTEMPT or event.get("failure") == "busy":
                continue
            await self._backoff_out(node, module, event.get("failure"))

    async def _backoff_out(self, node: Node, module: str, failure) -> None:
        payload = backoff_payload(node, module, failure)
        with self.db.open() as session:
            owners = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
            session.add(Record(collection=BACKOFF_COLLECTION,
                               data={"node": node.id, "module": module, "failure": failure, "at": time.time()}))
            link = {k: payload[k] for k in ("menu", "route", "params")}
            record_notice(session, owners, NOTICE_KIND, payload["title"], payload["body"], link)  # 앱 안 알림 목록
            session.commit()
            tokens = list(session.scalars(select(Device.push_token).where(
                Device.user_id.in_(owners), Device.platform == "android", Device.push_token.is_not(None))))
        self.backoff_out.add((node.id, module))
        log.info("tf %s /%s 오래 쉼 알림(%s)", node.id, module, failure)
        if self.push is None:
            return
        if self.notices is not None:
            payload = self.notices.record(payload, owners)
        for token in tokens:
            self.push.submit(token, payload, label=f"tf 오래 쉼 알림 {node.id} /{module}")

    async def _backoff_back(self, node: Node, module: str) -> None:
        with self.db.open() as session:
            for r in session.scalars(select(Record).where(Record.collection == BACKOFF_COLLECTION)):
                if r.data.get("node") == node.id and r.data.get("module") == module:
                    session.delete(r)
            session.commit()
        self.backoff_out.discard((node.id, module))
        log.info("tf %s /%s 다시 돎 — 오래 쉼 알림을 지워요", node.id, module)
        if self.notices is not None:
            await self.notices._clear(self.notices.settle(NOTICE, [backoff_tag(node, module)], RESOLVED))

    async def notify_login(self, node: Node, events: list[dict]) -> None:
        """Claude 로그인 끊김을 집주인 안드로이드 기기에 한 끊김에 한 번 알린다(UP-378 B).
        claude 모듈들은 한 로그인을 같이 쓰니 거의 같은 때 6번째 쉼에 닿는다 — 노드마다 "보냄" 상태를 두고, 서 있으면 더 보내지 않는다.
        claude 실행이 정상으로 끝나면(로그인 복구) 상태를 풀고 기기의 알림을 지운다. 사용량 한도로 쉬는 것은 로그인 끊김이 아니라 빼고,
        보낸 것으로 치지 않는다(화면 _stall과 같은 판단)."""
        for event in events:
            out = node.id in LOGIN_OUT
            if event.get("type") == "run.ended":
                if out:
                    await self._login_back(node)
                continue
            if out or event.get("attempt") != LOGIN_ATTEMPT:
                continue
            try:
                board = await asyncio.to_thread(self.cli.board, node)
            except TfError as e:  # 한도인지 못 가리면 보내지 않는다 — 다른 모듈의 6번째 쉼에서 다시 본다
                log.warning("로그인 끊김 확인용 tf board를 읽지 못했습니다 %s: %s", node.id, e)
                continue
            if ((board.get("claude_quota") or {}).get("limited_until") or 0) > time.time():
                log.info("tf %s 6번째 쉼 — Claude 사용량 한도라 로그인 끊김 알림을 보내지 않아요", node.id)
                continue
            await self._login_out(node, str(event.get("module") or ""))

    async def _login_out(self, node: Node, module: str) -> None:
        payload = login_payload(node)
        with self.db.open() as session:
            owners = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
            data = {"node": node.id, "module": module, "at": time.time()}
            session.add(Record(collection=LOGIN_COLLECTION, data=data))
            link = {k: payload[k] for k in ("menu", "route", "params")}
            record_notice(session, owners, NOTICE_KIND, payload["title"], payload["body"], link)  # 앱 안 알림 목록
            session.commit()
            tokens = list(session.scalars(select(Device.push_token).where(
                Device.user_id.in_(owners), Device.platform == "android", Device.push_token.is_not(None))))
        LOGIN_OUT[node.id] = data
        log.info("tf %s Claude 로그인 끊김 알림(%s 6번째 쉼)", node.id, module)
        if self.notices is not None:
            payload = self.notices.record(payload, owners)
        for token in tokens:
            self.push.submit(token, payload, label=f"tf 로그인 끊김 알림 {node.id}")

    async def _login_back(self, node: Node) -> None:
        with self.db.open() as session:
            for r in session.scalars(select(Record).where(Record.collection == LOGIN_COLLECTION)):
                if r.data.get("node") == node.id:
                    session.delete(r)
            session.commit()
        LOGIN_OUT.pop(node.id, None)
        log.info("tf %s Claude 로그인 복구 — 끊김 알림을 지워요", node.id)
        if self.notices is not None:
            await self.notices._clear(self.notices.settle(NOTICE, [login_tag(node)], RESOLVED))

    async def notify_griffin(self, node: Node) -> tuple[dict | None, set[str]]:
        """모은 후보 중 그리핀이 맡긴 지시(linked_root)에서 나온 것을 그 대화로 넘긴다. → (읽은 board, 그리핀이 맡은 티켓).
        같은 뿌리가 여러 세션에 이어져 있으면 가장 최근의 열린 세션(없으면 가장 최근 세션 — 엔진이 '알림만'으로 둔다, 4.4)."""
        new, done = self.griffin_new.pop(node.id, {}), self.griffin_done.pop(node.id, set())
        if self.cc is None or not (new or done):
            return None, set()
        try:
            links = [x for x in await asyncio.to_thread(self.cc.tf_links) if x.get("node") == node.id]
        except (EngineOff, EngineError) as e:
            log.info("그리핀 연결을 읽지 못해 tf 알림으로 둡니다: %s", e)
            return None, set()
        roots = pick_sessions(links)
        board = None
        by_sid: dict[int, list[dict]] = {}
        if new and roots:
            try:
                board = await asyncio.to_thread(self.cli.board, node)
            except TfError as e:
                log.warning("tf board를 읽지 못했습니다 %s: %s", node.id, e)
            inbox = {i.get("id"): i for i in (board or {}).get("inbox", [])}
            for tid, (trace, kind) in new.items():
                if root := linked_root(board, tid, trace, roots):
                    by_sid.setdefault(roots[root]["session_id"], []).append(
                        {**griffin_item(tid, kind, inbox.get(tid)), "node": node.id})
        for tid in sorted(done):
            if tid in roots:
                by_sid.setdefault(roots[tid]["session_id"], []).append(
                    {"ticket": tid, "kind": "done", "title": str(roots[tid].get("title") or "")[:300], "node": node.id})
        linked: set[str] = set()
        guests = self._guest_sessions(links)
        for sid, items in by_sid.items():
            try:
                await asyncio.to_thread(self.cc.tf_notify, sid, items)
            except (EngineOff, EngineError) as e:
                log.warning("그리핀 세션 %s에 tf 소식을 넘기지 못해 tf 알림으로 둡니다: %s", sid, e)
                continue
            # 가족 대화(기사 토론 노바, LEADER-1177)로 넘긴 결정은 가족이 답할 수 없다 — 집주인 푸시에서 빼지 않는다(대화엔 알림 줄만)
            linked.update(i["ticket"] for i in items if not (sid in guests and i["kind"] == "decision"))
            if self.notices is not None:  # 결정 요청이 답해지면 그 대화의 알림도 지운다(LEADER-512)
                self.notices.link_tickets([i["ticket"] for i in items if i["kind"] == "decision"], f"cc:{sid}")
            log.info("그리핀 세션 %s ← tf %s", sid, ", ".join(i["ticket"] for i in items))
        return board, linked

    def _guest_sessions(self, links: list[dict]) -> set[int]:
        """연결 줄 중 가족 대화(기사 토론 노바, 대상의 사람이 집주인이 아님)의 세션 번호."""
        from . import nova_guest  # 그리핀 쪽 모듈 — 부를 때만
        if not links:
            return set()
        with self.db.open() as session:
            owners = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
        return {int(x["session_id"]) for x in links if nova_guest.guest_link(x, owners) is not None}

    async def notify_asks(self, node: Node, board: dict | None = None, skip: set[str] = frozenset()) -> None:
        """inbox의 의견 요청 중 아직 알리지 않은 것을 그 인스턴스를 볼 수 있는 사람의 안드로이드 기기로 보내고,
        그 사람들의 앱 안 알림 목록에도 남긴다(모든 기기에서 보인다).

        보낸 티켓은 DB에 남겨 watch 재연결·서버 재시작 뒤에도 다시 보내지 않는다. 노드를 처음 볼 때는 지금 inbox를
        기록만 한다(이 기능을 켠 날 쌓여 있던 요청이 한꺼번에 울리지 않게).
        board: 방금 읽은 것이 있으면 다시 읽지 않는다. skip: 그리핀 대화로 넘긴 티켓 — 목록에는 남기고 푸시만 뺀다(AR-32 4.2-4).
        """
        if self.push is None:
            return
        if board is None:
            try:
                board = await asyncio.to_thread(self.cli.board, node)
            except TfError as e:
                log.warning("tf 의견 요청 확인 실패 %s: %s", node.id, e)
                return
        asks = [i for i in board.get("inbox", []) if i.get("id") and not is_report(i)]
        with self.db.open() as session:
            record = next(
                (r for r in session.scalars(select(Record).where(Record.collection == NOTIFIED_COLLECTION))
                 if r.data.get("node") == node.id),
                None,
            )
            before = set() if record is None else set(record.data.get("tickets", []))
            fresh = [] if record is None else [i for i in asks if i["id"] not in before]
            # inbox에서 빠진 요청(답함·취소·drop·대체) — 기기에 남은 알림을 지우게 한다.
            gone = sorted(before - {i["id"] for i in asks})
            # 지금 inbox에 남은 것만 기억한다(답한 티켓은 다시 오지 않는다).
            data = {"node": node.id, "tickets": sorted(i["id"] for i in asks)}
            if record is None:
                session.add(Record(collection=NOTIFIED_COLLECTION, data=data))
            else:
                record.data = data
            user_ids = users_for_instance(session, node.instance)
            # 앱 안 알림 목록에도 남긴다(kind=tf, UP-90). 푸시는 아래에서 지금처럼 따로 보낸다.
            for item in fresh:
                payload = ask_payload(node, item)
                # 목록에서 눌러도 푸시처럼 그 티켓 화면을 연다(issue #158).
                link = {k: payload[k] for k in ("menu", "route", "params")}
                record_notice(session, user_ids, NOTICE_KIND, payload["title"], payload["body"], link)
            session.commit()
            if not fresh and not gone:
                return
            tokens = list(session.scalars(
                select(Device.push_token).where(
                    Device.user_id.in_(user_ids), Device.platform == "android", Device.push_token.is_not(None)
                )
            ))
        for item in fresh:
            if item["id"] in skip:
                log.info("tf 의견 요청 %s %s는 그리핀 대화로 알림", node.id, item["id"])
                continue
            payload = ask_payload(node, item)
            if self.notices is not None:  # 남기고 순서 표지(rev)를 붙인다(#589)
                payload = self.notices.record(payload, user_ids, kind=TF_ASK)
            for token in tokens:
                self.push.submit(token, payload, label=f"tf 의견 요청 알림 {node.id} {item['id']}")
        # 표지가 없는 것(기능을 켜기 전·#589 전에 보낸 요청)은 표지 없이 지운다 — 앱은 그대로 지운다
        settled = self.notices.settle(TF_ASK, gone, RESOLVED) if self.notices is not None else {}
        for ticket in gone:
            payload = clear_payload(ticket, settled[ticket][1] if ticket in settled else None)
            for token in tokens:
                self.push.submit(token, payload, label=f"tf 의견 요청 알림 지우기 {node.id} {ticket}")
        if self.notices is not None:
            await self.notices.resolve_tickets(gone)


CLOSED_STATUSES = ("done", "dropped", "cancelled")
OPEN_COLUMNS = ("todo", "doing", "blocked")
# 노드마다 tf 사건을 마지막으로 받은 시각 — 화면이 기억한 board가 이보다 오래면 다시 읽는다(진행 띠가 늦지 않게, LEADER-582)
CHANGED_AT: dict[str, float] = {}
# 노드마다 Claude 로그인 끊김 알림을 보낸 상태(DB LOGIN_COLLECTION의 거울) — 화면이 멈춤 이유 줄을 그린다(UP-378 B)
LOGIN_OUT: dict[str, dict] = {}


def is_login_event(event: dict) -> bool:
    """로그인 끊김 알림이 볼 사건: 쉼(module.backoff), claude가 실제로 돌아 정상으로 끝난 실행.
    쉬는 중 사전 확인([gates])만 돈 실행·할 일 없음 실행도 0으로 끝나지만 claude를 안 띄워(summary에 backend 없음) 복구가 아니다."""
    typ = event.get("type")
    if typ == "module.backoff":
        return True
    summary = event.get("summary")
    return typ == "run.ended" and event.get("exit_code") == 0 and isinstance(summary, dict) \
        and summary.get("backend") == "claude"


def login_tag(node: "Node") -> str:
    return f"tf-login:{node.id}"


def login_payload(node: "Node") -> dict[str, str]:
    """로그인 끊김 범용 알림(type=notice — 앱이 이미 그린다). 누르면 그 tf 화면(tf/node)."""
    return {
        "type": "notice",
        "title": f"Claude 로그인이 끊겼어요 · {node.instance}",
        "body": "30분 넘게 tf가 일을 못 하고 있어요. 맥에서 Claude에 다시 로그인해 주세요.",
        "menu": "tf",
        "route": "tf/node",
        "params": json.dumps({"node": node.id}),
        "tag": login_tag(node),
    }


def backoff_tag(node: "Node", module: str) -> str:
    return f"tf-backoff:{node.id}:{module}"


def backoff_payload(node: "Node", module: str, failure) -> dict[str, str]:
    """모듈 오래 쉼 범용 알림(type=notice — 앱이 이미 그린다). 누르면 그 tf 화면(tf/node).
    글 꼴은 지시 원문: "<인스턴스> /<모듈>이 <failure>로 오래 쉬고 있음"."""
    if not failure:
        why = "알 수 없는 이유"
    else:
        why = BACKOFF_FAILURES.get(str(failure), f"'{failure}' 오류")
    return {
        "type": "notice",
        "title": f"{node.instance} /{module}이 {why}로 오래 쉬고 있음",
        "body": "1시간 반 넘게 이 모듈이 일을 못 하고 있어요. 다시 돌면 이 알림은 저절로 지워져요.",
        "menu": "tf",
        "route": "tf/node",
        "params": json.dumps({"node": node.id}),
        "tag": backoff_tag(node, module),
    }


def trace_root(trace) -> str | None:
    """tf trace(`<층>:<뿌리 티켓>`, 예 `/:LEADER-479`)의 뿌리 티켓."""
    root = str(trace or "").rsplit(":", 1)[-1]
    return root if TICKET_ID.match(root) else None


def open_rows(board: dict | None) -> dict[str, dict]:
    """board의 열린 모듈 티켓: 번호 → 행(+ column: todo·doing·blocked). 행에는 progress·blocked_by·trace가 있다."""
    return {x["id"]: {**x, "column": k} for m in (board or {}).get("modules") or [] for k in OPEN_COLUMNS
            for x in m.get(k) or [] if x.get("id")}


def linked_root(board: dict | None, tid: str, trace, roots) -> str | None:
    """티켓 tid가 어느 그리핀 지시(roots — 연결 표의 뿌리)에서 나왔나. 없으면 None.
    1) 블로커를 거꾸로 올라가 연결된 지시를 만나면 그것 — 그 지시가 이 티켓을 기다린다(하위 모듈 질문도 Leader를 거쳐 이어진다).
    2) 아니면 trace 뿌리. refs로 앞 지시의 trace를 이은 지시(LEADER-582 → `/:LEADER-581`)는 trace 뿌리가 자기 번호가 아니라서,
       연결된 지시의 trace 뿌리도 그 지시로 본다."""
    rows = open_rows(board)
    parents: dict[str, list[str]] = {}
    for r in rows.values():
        for b in r.get("blocked_by") or []:
            parents.setdefault(b, []).append(r["id"])
    seen, todo = set(), [tid]
    while todo:
        cur = todo.pop(0)
        if cur in roots:
            return cur
        if cur not in seen:
            seen.add(cur)
            todo.extend(parents.get(cur, []))
    root = trace_root(trace)
    if root in roots:
        return root
    return next((r for r in roots if r in rows and trace_root(rows[r].get("trace")) == root), None) if root else None


def pick_sessions(links: list[dict]) -> dict[str, dict]:
    """연결 표 → 뿌리마다 소식을 받을 연결 하나: 열린 세션 중 가장 최근, 없으면 가장 최근(AR-32 4.4)."""
    out: dict[str, dict] = {}
    for link in links:
        key = (link.get("session_status") != "closed", link.get("session_updated_at") or 0, link.get("id") or 0)
        cur = out.get(link["root"])
        if cur is None or key > (cur.get("session_status") != "closed", cur.get("session_updated_at") or 0, cur.get("id") or 0):
            out[link["root"]] = link
    return out


def body_text(item: dict) -> str:
    b = item.get("body")
    if isinstance(b, dict):
        return "\n".join(f"{k}: {v}" for k, v in b.items() if v)
    return str(b or "")


def griffin_item(tid: str, kind: str, item: dict | None) -> dict:
    """그리핀 엔진에 넘길 소식 한 건(엔진 TfItem). inbox에 없으면(이미 답함 등) 사건의 종류·번호만."""
    if item is None:
        return {"ticket": tid, "kind": "report" if kind == "report" else "decision", "title": tid}
    report = is_report(item)
    return {"ticket": tid, "kind": "report" if report else "decision", "title": str(item.get("title") or tid)[:300],
            "choices": [] if report else item_choices(item)[:10], "question": body_text(item)[:2000]}


def clear_payload(ticket: str, mark: dict[str, str] | None = None) -> dict[str, str]:
    """더는 답을 기다리지 않는 의견 요청의 알림을 지우라는 조용한 푸시. 새 알림은 띄우지 않는다.
    `id`가 없어 옛 앱은 무시한다. mark(rev·expires, notices.py)가 있으면 앱이 그보다 늦은 만들기를 지우지 않는다."""
    return {"type": "tf_ask_clear", "ticket": ticket, **(mark or {})}


def ask_payload(node: Node, item: dict) -> dict[str, str]:
    """의견 요청 푸시(FCM data — 값은 모두 문자열). 메시지와 달리 `id`를 넣지 않는다:
    옛 앱은 `id`가 없는 푸시를 무시하므로 메시지로 잘못 보이지 않는다."""
    return {
        "type": "tf_ask",
        "title": f"의견이 필요해요 · {node.instance}",
        "body": str(item.get("title") or item["id"]),
        "ticket": item["id"],
        # 알림을 누르면 열 화면: tf 메뉴에서 tf/ticket(node, t)
        "menu": "tf",
        "route": "tf/ticket",
        "params": json.dumps({"node": node.id, "t": item["id"]}),
    }
