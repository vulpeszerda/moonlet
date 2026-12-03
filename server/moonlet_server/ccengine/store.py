"""엔진 전용 DB(`<data>/engine.db`, SQLite). Moonlet 운영 DB와 따로다.

표 바꾸기는 `PRAGMA user_version`으로 한 단계씩 올린다(엔진 전용이라 Alembic 없이). 지우지 않는다.
"""

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_MIGRATIONS = [
    """
    CREATE TABLE cc_repos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        path TEXT NOT NULL UNIQUE,
        created_at REAL NOT NULL
    );
    CREATE TABLE cc_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        repo_id INTEGER NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        claude_name TEXT NOT NULL DEFAULT '',
        claude_session_id TEXT,
        started INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'idle',
        workspace TEXT NOT NULL DEFAULT 'none',
        worktree_path TEXT,
        branch TEXT,
        model TEXT,
        effort TEXT,
        always_rules TEXT NOT NULL DEFAULT '[]',
        recover_pending INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE cc_turns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        started_at REAL NOT NULL,
        ended_at REAL,
        status TEXT NOT NULL DEFAULT 'running',
        cost_usd REAL,
        duration_ms INTEGER,
        abandoned INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE cc_events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        turn_id INTEGER,
        at REAL NOT NULL,
        kind TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX cc_events_session ON cc_events(session_id, seq);
    CREATE TABLE cc_asks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        turn_id INTEGER,
        kind TEXT NOT NULL,
        payload TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'open',
        answer TEXT,
        created_at REAL NOT NULL,
        answered_at REAL
    );
    """,
    # 2: 예약(moonlet-schedule, DV-436). 새 빈 표만 만든다.
    """
    CREATE TABLE cc_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        repo_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        cron TEXT NOT NULL,
        prompt TEXT NOT NULL,
        model TEXT,
        effort TEXT,
        created_by INTEGER,
        last_run REAL,
        created_at REAL NOT NULL
    );
    """,
    # 3: 그리핀 세션 ↔ tf 지시(뿌리 티켓) 연결(AR-32 4.1). 새 빈 표만 만든다.
    """
    CREATE TABLE cc_tf_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        node TEXT NOT NULL,
        root TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        origin TEXT NOT NULL DEFAULT 'send',
        created_at REAL NOT NULL
    );
    CREATE INDEX cc_tf_links_root ON cc_tf_links(node, root);
    """,
    # 4: 세션의 backend·시스템 프롬프트(AR-34 4.7). 새 빈 표만 — 줄이 없는 세션은 claude.
    """
    CREATE TABLE cc_session_backends (
        session_id INTEGER PRIMARY KEY,
        backend TEXT NOT NULL,
        system_prompt TEXT,
        created_at REAL
    );
    """,
    # 5: 예약 일시정지·실행 기록(DV-544 — 앱 예약 화면). 새 빈 표만 — cc_schedules는 그대로 둔다.
    # 줄이 없는 예약은 켜져 있고, 실행 기록이 없는 세션은 예약이 연 것이 아니다(이 표 전의 `⏰` 세션은 제목으로 찾는다).
    """
    CREATE TABLE cc_schedule_state (
        schedule_id INTEGER PRIMARY KEY,
        paused INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL
    );
    CREATE TABLE cc_schedule_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        schedule_id INTEGER NOT NULL,
        session_id INTEGER NOT NULL,
        manual INTEGER NOT NULL DEFAULT 0,
        at REAL NOT NULL
    );
    CREATE INDEX cc_schedule_runs_schedule ON cc_schedule_runs(schedule_id, id);
    CREATE INDEX cc_schedule_runs_session ON cc_schedule_runs(session_id);
    """,
    # 6: 끝났는데 집주인이 아직 안 본 세션(LEADER-581 — 세션 목록 아이콘). 새 빈 표만 — 줄이 없으면 본 것(옛 세션도).
    """
    CREATE TABLE cc_session_unread (
        session_id INTEGER PRIMARY KEY,
        at REAL NOT NULL
    );
    """,
    # 7: 한 번짜리 예약(DV-697). 새 빈 표만 — 줄이 있는 예약은 cron("") 대신 run_at에 한 번 돌고, 돈 뒤(last_run)는 다시 안 돈다.
    """
    CREATE TABLE cc_schedule_once (
        schedule_id INTEGER PRIMARY KEY,
        run_at REAL NOT NULL
    );
    """,
    # 8: 예약을 만든 세션의 backend(#464). 새 빈 표만 — 줄이 없는 예약(앱에서 만든 것·이 표 전의 것)은 claude로 연다.
    """
    CREATE TABLE cc_schedule_backends (
        schedule_id INTEGER PRIMARY KEY,
        backend TEXT NOT NULL
    );
    """,
    # 9: 세션 소속(#571 1단계 — 공통 채팅 기반, docs/chat-core.md). 새 빈 표만 — 줄이 없는 세션(지금 세션 모두)은 griffin.
    # target은 그 소속 안의 대상(예: tf_module이면 `<노드>:<모듈 주소>`), griffin은 빈 글.
    """
    CREATE TABLE cc_session_scopes (
        session_id INTEGER PRIMARY KEY,
        scope TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE INDEX cc_session_scopes_scope ON cc_session_scopes(scope, target);
    """,
    # 10: 명령 요청 ID(#590). 새 빈 표만 — 줄은 그 명령이 연 세션과 한 트랜잭션에 생긴다(줄이 있으면 세션도 있다).
    # key는 부른 쪽이 정한 요청 ID(서버: `<사용자>:<cid>`), hash는 요청 내용 — 같은 key에 다른 내용이면 충돌로 거절한다.
    """
    CREATE TABLE cc_commands (
        key TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        hash TEXT NOT NULL,
        session_id INTEGER NOT NULL,
        created_at REAL NOT NULL
    );
    CREATE INDEX cc_commands_created ON cc_commands(created_at);
    """,
]

GRIFFIN = "griffin"  # 소속 줄이 없는 세션의 소속
COMMAND_TTL = 7 * 86400  # 명령 요청 ID를 기억하는 기간(#590) — 지나면 같은 ID도 새 명령으로 받는다
ONCE_RETRY_SECONDS = 86400  # 한 번짜리 예약이 세션을 못 열었을 때 다시 여는 기간(claim_once)
# `FROM cc_events` 줄이 [다시 받기]·[✎ 수정]의 `regen` 표지로 가려지지 않았나(regen.shown과 같은 규칙: 표지 after < seq < 표지 seq면 가림).
# 목록 미리보기(마지막 답)·찾기가 지운 대화를 보이지 않게(LEADER-1228)
SHOWN = ("NOT EXISTS (SELECT 1 FROM cc_events m WHERE m.session_id = cc_events.session_id AND m.kind = 'regen' "
         "AND json_extract(m.data, '$.after') < cc_events.seq AND cc_events.seq < m.seq)")

# 세션 줄에 backend·system_prompt·안 읽음(표 6)·소속(표 9)을 붙여 읽는다(backend 줄이 없으면 claude, 소속 줄이 없으면 griffin).
_SESSION_SELECT = ("SELECT s.*, COALESCE(b.backend, 'claude') AS backend, b.system_prompt AS system_prompt, u.at AS unread_at, "
                   f"COALESCE(sc.scope, '{GRIFFIN}') AS scope, COALESCE(sc.target, '') AS scope_target "
                   "FROM cc_sessions s LEFT JOIN cc_session_backends b ON b.session_id = s.id "
                   "LEFT JOIN cc_session_unread u ON u.session_id = s.id "
                   "LEFT JOIN cc_session_scopes sc ON sc.session_id = s.id")

# 예약 줄에 일시정지(표 5)·한 번짜리 시각(표 7)·backend(표 8)를 붙여 읽는다(줄이 없으면 켜짐 · cron 예약 · claude).
_SCHEDULE_SELECT = ("SELECT c.*, COALESCE(t.paused, 0) AS paused, o.run_at AS once_at, COALESCE(sb.backend, 'claude') AS backend "
                    "FROM cc_schedules c LEFT JOIN cc_schedule_state t ON t.schedule_id = c.id "
                    "LEFT JOIN cc_schedule_once o ON o.schedule_id = c.id LEFT JOIN cc_schedule_backends sb ON sb.schedule_id = c.id")

SESSION_STATUSES =("idle", "running", "queued", "interrupted", "closed")


def _row(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r is not None else None


def snippet(text: str, word: str, before: int = 24, after: int = 56) -> str:
    """맞은 낱말 앞뒤 조금(줄바꿈은 한 칸으로). 잘린 쪽에 …(DV-577 세션 목록 찾기)."""
    flat = " ".join(text.split())
    i = flat.lower().find(word)
    if i < 0:
        return flat[:before + after]
    start, end = max(0, i - before), min(len(flat), i + len(word) + after)
    return ("…" if start else "") + flat[start:end].strip() + ("…" if end < len(flat) else "")


class CommandTaken(Exception):
    """같은 요청 ID의 명령이 이미 세션을 열었다(#590) — 넣으려던 세션은 되돌렸다."""


class _Result:
    """잠금 안에서 다 읽어 둔 쿼리 결과(#574) — 잠금 밖에서 cursor를 읽다 다른 스레드의 쿼리와 섞이지 않게."""

    def __init__(self, cur: sqlite3.Cursor):
        self._rows = cur.fetchall() if cur.description is not None else []
        self.rowcount = cur.rowcount
        self.lastrowid = cur.lastrowid

    def fetchone(self) -> sqlite3.Row | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[sqlite3.Row]:
        return list(self._rows)


class Store:
    """연결 하나를 잠금 하나로 나눠 쓴다(#574 1단계).
    - `_q`는 실행과 결과 읽기를 잠금 안에서 끝낸다.
    - 여러 줄을 쓰는 일은 `transaction()` 안에서 한다 — 트랜잭션 동안 잠금을 쥐어 다른 스레드의 쿼리가 끼어들지 않는다.
      잠금은 재진입(RLock)이라 트랜잭션 안에서 이 클래스의 다른 메서드를 불러도 되고, 그 쓰기는 바깥 트랜잭션에 합쳐진다
      (안쪽 `transaction()`은 새로 열지 않는다 — 실패하면 바깥이 통째로 되돌린다).
    - 트랜잭션 안에서는 await·Git·파일 복사·외부 CLI 실행을 하지 않는다(이벤트 루프 스레드에서 다른 코루틴이 같은 트랜잭션에 끼게 된다)."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.RLock()
        self.lock = self._lock  # 쓰기와 그 이벤트 발행을 한 덩어리로 묶을 때(Engine.emit·_atomic, #574 2단계)
        self._depth = 0  # 잠금을 쥔 스레드의 트랜잭션 깊이
        self._migrate()

    @classmethod
    def read_only(cls, path: Path) -> "Store":
        """읽기만 하는 연결(노바 읽기 도구 `nova_mcp`, LEADER-889). 표를 만들거나 바꾸지 않는다 — 엔진이 이미 연 DB를 SQLite 읽기 전용(mode=ro)으로 연다.
        쓰기 메서드를 부르면 SQLite가 거절한다(attempt to write a readonly database)."""
        self = cls.__new__(cls)
        self._db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self.lock = self._lock
        self._depth = 0
        return self

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(_MIGRATIONS[version:], start=version + 1):
            with self._lock:
                self._db.executescript(f"BEGIN; {sql} PRAGMA user_version = {i}; COMMIT;")

    def close(self) -> None:
        with self._lock:  # 도는 트랜잭션이 끝난 뒤 닫는다
            self._db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """안의 쓰기를 모두 넣거나 하나도 안 넣는다. 이미 트랜잭션 안이면 그 트랜잭션에 합쳐진다."""
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield
                finally:
                    self._depth -= 1
                return
            self._db.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield
            except BaseException:
                self._depth = 0
                self._db.execute("ROLLBACK")
                raise
            self._depth = 0
            self._db.execute("COMMIT")

    def _q(self, sql: str, args: tuple = ()) -> _Result:
        with self._lock:
            return _Result(self._db.execute(sql, args))

    # ── 레포 ──
    def repos(self) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM cc_repos ORDER BY name, id").fetchall()]

    def repo(self, repo_id: int) -> dict | None:
        return _row(self._q("SELECT * FROM cc_repos WHERE id=?", (repo_id,)).fetchone())

    def repo_by_path(self, path: str) -> dict | None:
        return _row(self._q("SELECT * FROM cc_repos WHERE path=?", (path,)).fetchone())

    def add_repo(self, name: str, path: str) -> dict:
        cur = self._q("INSERT INTO cc_repos(name, path, created_at) VALUES (?,?,?)", (name, path, time.time()))
        return self.repo(cur.lastrowid)

    def delete_repo(self, repo_id: int) -> None:
        self._q("DELETE FROM cc_repos WHERE id=?", (repo_id,))

    def open_sessions_of_repo(self, repo_id: int) -> int:
        return self._q("SELECT COUNT(*) FROM cc_sessions WHERE repo_id=? AND status!='closed'", (repo_id,)).fetchone()[0]

    # ── 세션 ──
    def add_session(self, repo_id: int, title: str, model: str | None, effort: str | None,
                    backend: str = "claude", system_prompt: str | None = None, scope: str = GRIFFIN, target: str = "",
                    schedule_run: tuple[int, bool] | None = None, command: tuple[str, str, str] | None = None) -> dict:
        """세션 본체·backend·소속·실행 이름을 한 트랜잭션에 — 반쯤 만든 세션이 claude·griffin으로 읽히지 않게(#574).
        scope: griffin이 아닐 때만 표 9에 줄을 남긴다(#571).
        schedule_run: (예약 번호, 손으로 돌림) — 예약 실행 기록도 같은 트랜잭션에. 세션이 있으면 기록도 있어,
        기록이 없는 한 번짜리 예약은 아직 안 연 것으로 보고 다시 열어도 겹치지 않는다(#574 2단계).
        command: (요청 ID, 종류, 내용 해시) — 명령 기록도 같은 트랜잭션에(#590). 같은 ID가 이미 있으면 세션을 넣지 않고 CommandTaken."""
        now = time.time()
        try:
            with self.transaction():
                cur = self._q(
                    "INSERT INTO cc_sessions(repo_id, title, model, effort, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                    (repo_id, title, model, effort, now, now),
                )
                sid = cur.lastrowid
                self._q("INSERT INTO cc_session_backends(session_id, backend, system_prompt, created_at) VALUES (?,?,?,?)",
                        (sid, backend, system_prompt, now))
                if scope != GRIFFIN:
                    self._q("INSERT INTO cc_session_scopes(session_id, scope, target, created_at) VALUES (?,?,?,?)",
                            (sid, scope, target, now))
                self.update_session(sid, claude_name=f"moonlet-{sid}")
                if schedule_run is not None:
                    self.add_schedule_run(schedule_run[0], sid, schedule_run[1])
                if command is not None:
                    self._q("DELETE FROM cc_commands WHERE created_at < ?", (now - COMMAND_TTL,))
                    self._q("INSERT INTO cc_commands(key, kind, hash, session_id, created_at) VALUES (?,?,?,?,?)",
                            (command[0], command[1], command[2], sid, now))
        except sqlite3.IntegrityError:
            if command is None:
                raise
            raise CommandTaken(command[0]) from None
        return self.session(sid)

    def command(self, key: str) -> dict | None:
        """보관 기간 안의 명령 기록 하나(#590). 없으면 그 ID로는 아무것도 안 한 것 — 다시 보내도 된다."""
        return _row(self._q("SELECT * FROM cc_commands WHERE key=? AND created_at >= ?",
                            (key, time.time() - COMMAND_TTL)).fetchone())

    def session(self, sid: int) -> dict | None:
        return _row(self._q(f"{_SESSION_SELECT} WHERE s.id=?", (sid,)).fetchone())

    def sessions(self, status: str | None, limit: int, backend: str | None = None, offset: int = 0,
                 repo_id: int | None = None, scope: str | None = GRIFFIN, target: str | None = None,
                 repos_in: frozenset[int] | None = None, repos_out: frozenset[int] | None = None) -> list[dict]:
        """scope: 그 소속만(기본 griffin — 그리핀 목록·홈·뱃지가 다른 소속 대화를 세지 않게, #571). None이면 모두.
        target: 그 소속 안의 대상 하나만.
        repos_in·repos_out: 그 레포들의 세션만 / 그 레포들의 세션은 빼고(롤플레이 메뉴, menus.py — AR-64)."""
        conds, args = [], []
        if repos_in is not None:
            conds.append(f"s.repo_id IN ({','.join('?' * len(repos_in)) or 'NULL'})")
            args.extend(sorted(repos_in))
        if repos_out:
            conds.append(f"s.repo_id NOT IN ({','.join('?' * len(repos_out))})")
            args.extend(sorted(repos_out))
        if scope is not None:
            conds.append(f"COALESCE(sc.scope, '{GRIFFIN}')=?")
            args.append(scope)
        if target is not None:
            conds.append("COALESCE(sc.target, '')=?")
            args.append(target)
        if status == "open":
            conds.append("s.status!='closed'")
        elif status is not None:  # 그 상태 하나만(running·queued 등) — 전에는 거르지 않아 모든 세션이 왔다(LEADER-916)
            conds.append("s.status=?")
            args.append(status)
        if backend:
            conds.append("COALESCE(b.backend, 'claude')=?")
            args.append(backend)
        if repo_id is not None:
            conds.append("s.repo_id=?")
            args.append(repo_id)
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        rows = self._q(f"{_SESSION_SELECT} {where} ORDER BY s.updated_at DESC, s.id DESC LIMIT ? OFFSET ?",
                       (*args, limit, offset))
        return [dict(r) for r in rows.fetchall()]

    def summary_facts(self, sids: list[int], usage: list[int]) -> dict[int, dict]:
        """세션 요약(Engine.summaries)이 읽는 DB 값을 세션 수와 상관없이 쿼리 몇 개로(#574 3단계 — 전에는 세션마다 8번).
        세션마다: repo_name·repo_path, 마지막 text·turn_end·effort 이벤트와 마지막 실제 모델 줄(turn_start·model 중 model이
        있는 것, LEADER-708)의 data(없으면 None), 열린 질문 수 asks, 연 예약 schedule_id(schedule_of_session과 같은 규칙).
        usage에 든 세션만 cost_usd·tokens — 비용 합(cc_turns.cost_usd)과 토큰 합(turn_end usage.total_tokens).
        '마지막 그 종류'는 세션마다 색인(session_id, seq)을 뒤에서 훑는 하위 쿼리라 JOIN처럼 행이 늘지 않는다.
        한 잠금 안에서 읽어 쿼리 사이에 다른 스레드의 쓰기가 끼지 않는다."""
        if not sids:
            return {}
        marks = ",".join("?" * len(sids))
        lasts = {"text": f"kind='text' AND {SHOWN}", "turn_end": "kind='turn_end'", "effort": "kind='effort'",
                 "model": "kind IN ('turn_start', 'model') AND json_extract(data, '$.model') IS NOT NULL"}  # last_model과 같은 조건
        cols = "".join(f"(SELECT seq FROM cc_events WHERE session_id=s.id AND {cond} ORDER BY seq DESC LIMIT 1) AS {k}_seq, "
                       for k, cond in lasts.items())
        with self._lock:
            rows = self._q(
                f"SELECT s.id, COALESCE(r.name, '') AS repo_name, COALESCE(r.path, '') AS repo_path, {cols}"
                "(SELECT COUNT(*) FROM cc_asks WHERE session_id=s.id AND status='open') AS asks, "
                "COALESCE((SELECT schedule_id FROM cc_schedule_runs WHERE session_id=s.id ORDER BY id LIMIT 1), "
                "(SELECT c.id FROM cc_schedules c WHERE c.repo_id = s.repo_id AND s.title = '⏰ ' || c.name ORDER BY c.id LIMIT 1)) "
                f"AS schedule_id FROM cc_sessions s LEFT JOIN cc_repos r ON r.id = s.repo_id WHERE s.id IN ({marks})",
                tuple(sids)).fetchall()
            seqs = [r[f"{k}_seq"] for r in rows for k in lasts if r[f"{k}_seq"] is not None]
            data = {r["seq"]: json.loads(r["data"]) for r in self._q(
                f"SELECT seq, data FROM cc_events WHERE seq IN ({','.join('?' * len(seqs))})", tuple(seqs)).fetchall()} if seqs else {}
            cost, tokens = {}, {}
            if usage:
                um = ",".join("?" * len(usage))
                cost = {r[0]: r[1] for r in self._q(f"SELECT session_id, COALESCE(SUM(cost_usd), 0) FROM cc_turns "
                                                    f"WHERE session_id IN ({um}) GROUP BY session_id", tuple(usage)).fetchall()}
                tokens = {r[0]: r[1] for r in self._q(
                    f"SELECT session_id, COALESCE(SUM(json_extract(data, '$.usage.total_tokens')), 0) FROM cc_events "
                    f"WHERE session_id IN ({um}) AND kind='turn_end' GROUP BY session_id", tuple(usage)).fetchall()}
        out, want = {}, set(usage)
        for r in rows:
            f = {"repo_name": r["repo_name"], "repo_path": r["repo_path"], "asks": r["asks"], "schedule_id": r["schedule_id"]}
            for k in lasts:
                f[k] = data.get(r[f"{k}_seq"])
            if r["id"] in want:
                f["cost_usd"], f["tokens"] = round(float(cost.get(r["id"], 0)), 6), int(tokens.get(r["id"], 0))
            out[r["id"]] = f
        return out

    def set_system_prompt(self, sid: int, text: str | None) -> None:
        with self.transaction():
            self._q("UPDATE cc_session_backends SET system_prompt=? WHERE session_id=?", (text, sid))
            self.update_session(sid, updated_at=time.time())

    def recent_models(self, backend: str, n: int) -> list[str]:
        """그 backend 세션에서 쓴 모델, 최근 것부터 중복 없이 n개(따로 저장하지 않고 읽을 때 모은다)."""
        rows = self._q("SELECT s.model FROM cc_sessions s JOIN cc_session_backends b ON b.session_id = s.id "
                       "WHERE b.backend=? AND s.model IS NOT NULL AND s.model != '' ORDER BY s.updated_at DESC, s.id DESC",
                       (backend,)).fetchall()
        return list(dict.fromkeys(r["model"] for r in rows))[:n]

    def default_model(self, backend: str) -> str | None:
        """그 backend가 --model 없이(기본) 돈 마지막 턴의 실제 모델(turn_start의 model, LEADER-702 — init 줄에 모델이 없는
        Codex·Kimi Code는 턴 끝에 CLI 기록에서 읽어 남긴 model 이벤트, LEADER-708). 아직 없으면 None.
        `asked`가 없는 옛 줄은 세션의 지금 모델로 본다."""
        r = self._q("SELECT json_extract(e.data, '$.model') AS model FROM cc_events e JOIN cc_sessions s ON s.id = e.session_id "
                    "LEFT JOIN cc_session_backends b ON b.session_id = s.id WHERE e.kind IN ('turn_start', 'model') "
                    "AND COALESCE(b.backend, 'claude')=? AND COALESCE(json_extract(e.data, '$.asked'), s.model, '')='' "
                    "AND json_extract(e.data, '$.repo') IS NULL "  # 레포 설정으로 고른 모델은 "기본"이 아니다(DV-5461)
                    "AND json_extract(e.data, '$.model') IS NOT NULL ORDER BY e.seq DESC LIMIT 1", (backend,)).fetchone()
        return r["model"] if r else None

    def default_effort(self, backend: str) -> str | None:
        """그 backend가 --effort 없이(기본) 돈 마지막 턴의 실제 effort 단계(훅이 알려 준 effort 이벤트, LEADER-705). 아직 없으면 None."""
        r = self._q("SELECT json_extract(e.data, '$.level') AS level FROM cc_events e "
                    "LEFT JOIN cc_session_backends b ON b.session_id = e.session_id WHERE e.kind='effort' "
                    "AND COALESCE(b.backend, 'claude')=? AND COALESCE(json_extract(e.data, '$.asked'), '')='' "
                    "AND COALESCE(json_extract(e.data, '$.model'), '')='' "  # 기본 모델의 기본 노력(모델마다 다르다, LEADER-708)
                    "AND json_extract(e.data, '$.repo') IS NULL "  # 레포 설정으로 고른 모델·노력은 뺀다(DV-5461)
                    "AND json_extract(e.data, '$.level') IS NOT NULL ORDER BY e.seq DESC LIMIT 1", (backend,)).fetchone()
        return r["level"] if r else None

    def update_session(self, sid: int, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        self._q(f"UPDATE cc_sessions SET {cols} WHERE id=?", (*fields.values(), sid))

    def set_title(self, sid: int, title: str) -> None:
        """제목만 바꾼다 — updated_at을 건드리지 않아 목록 순서가 그대로다(LEADER-581)."""
        self._q("UPDATE cc_sessions SET title=? WHERE id=?", (title, sid))

    def set_unread(self, sid: int) -> None:
        self._q("INSERT OR REPLACE INTO cc_session_unread(session_id, at) VALUES (?,?)", (sid, time.time()))

    def clear_unread(self, sid: int) -> bool:
        """집주인이 봤다. 안 읽음이었으면 True."""
        return self._q("DELETE FROM cc_session_unread WHERE session_id=?", (sid,)).rowcount > 0

    def count_status(self, status: str) -> int:
        return self._q("SELECT COUNT(*) FROM cc_sessions WHERE status=?", (status,)).fetchone()[0]

    # ── 턴 ──
    def add_turn(self, sid: int) -> int:
        return self._q("INSERT INTO cc_turns(session_id, started_at) VALUES (?,?)", (sid, time.time())).lastrowid

    def end_turn(self, turn_id: int, status: str, cost_usd: float | None = None, duration_ms: int | None = None,
                 abandoned: bool = False) -> None:
        self._q(
            "UPDATE cc_turns SET ended_at=?, status=?, cost_usd=?, duration_ms=?, abandoned=? WHERE id=?",
            (time.time(), status, cost_usd, duration_ms, int(abandoned), turn_id),
        )

    # ── 이벤트 ──
    def add_event(self, sid: int, turn_id: int | None, kind: str, data: dict) -> dict:
        at = time.time()
        cur = self._q(
            "INSERT INTO cc_events(session_id, turn_id, at, kind, data) VALUES (?,?,?,?,?)",
            (sid, turn_id, at, kind, json.dumps(data, ensure_ascii=False)),
        )
        return {"seq": cur.lastrowid, "session": sid, "turn": turn_id, "kind": kind, "at": at, "data": data}

    @staticmethod
    def _event(r: sqlite3.Row) -> dict:
        return {"seq": r["seq"], "session": r["session_id"], "turn": r["turn_id"], "kind": r["kind"], "at": r["at"],
                "data": json.loads(r["data"])}

    def events_after(self, seq: int, limit: int = 1000) -> list[dict]:
        rows = self._q("SELECT * FROM cc_events WHERE seq>? ORDER BY seq LIMIT ?", (seq, limit)).fetchall()
        return [self._event(r) for r in rows]

    def session_events(self, sid: int, before: int | None, limit: int) -> list[dict]:
        """`before`(없으면 끝)보다 앞선 이벤트 `limit`개를 오래된 것부터."""
        rows = self._q(
            "SELECT * FROM cc_events WHERE session_id=? AND seq<? ORDER BY seq DESC LIMIT ?",
            (sid, before if before is not None else 2**62, limit),
        ).fetchall()
        return [self._event(r) for r in reversed(rows)]

    def search_sessions(self, words: list[str], sids: list[int]) -> dict[int, str]:
        """세션 목록 찾기(DV-577): `sids` 중 낱말(소문자)이 모두 제목·레포·브랜치·모델 또는 대화(집주인 글 user + 답 text)에 있는 세션 →
        대화에서 맞은 글 한 조각. 도구 출력(tool_result 등)은 찾지 않는다 — 파일·로그 내용이라 흔한 낱말이면 거의 모든 세션이 걸린다.
        낱말이 겉 정보에만 있으면 빠진다(앱이 노드 filter로 이미 거른다). 색인 없이 세션 번호로 좁혀 훑는다."""
        if not words or not sids:
            return {}
        marks = ",".join("?" * len(sids))
        meta = {r["id"]: " ".join(x or "" for x in (r["title"], r["branch"], r["model"], r["name"])).lower()
                for r in self._q(f"SELECT s.id, s.title, s.branch, s.model, r.name FROM cc_sessions s "
                                 f"LEFT JOIN cc_repos r ON r.id = s.repo_id WHERE s.id IN ({marks})", tuple(sids)).fetchall()}
        said_of = f"kind IN ('user', 'text') AND instr(lower(json_extract(data, '$.text')), ?) > 0 AND {SHOWN}"
        said: dict[str, set[int]] = {w: {r[0] for r in self._q(
            f"SELECT DISTINCT session_id FROM cc_events WHERE session_id IN ({marks}) AND {said_of}", (*sids, w)).fetchall()}
            for w in words}
        hits = {}
        for sid, info in meta.items():
            if not all(sid in said[w] or w in info for w in words):
                continue
            w = next((w for w in words if sid in said[w]), None)
            if w is None:
                continue
            r = self._q(f"SELECT json_extract(data, '$.text') FROM cc_events WHERE session_id=? AND {said_of} "
                        "ORDER BY seq DESC LIMIT 1", (sid, w)).fetchone()
            hits[sid] = snippet(r[0], w)
        return hits

    def last_event(self, sid: int, kind: str) -> dict | None:
        r = self._q("SELECT * FROM cc_events WHERE session_id=? AND kind=? ORDER BY seq DESC LIMIT 1", (sid, kind)).fetchone()
        return self._event(r) if r else None

    def seq_bounds(self) -> tuple[int, int]:
        lo, hi = self._q("SELECT MIN(seq), MAX(seq) FROM cc_events").fetchone()
        return (lo or 0, hi or 0)

    # ── 질문 ──
    def add_ask(self, sid: int, turn_id: int | None, kind: str, payload: dict) -> dict:
        cur = self._q(
            "INSERT INTO cc_asks(session_id, turn_id, kind, payload, created_at) VALUES (?,?,?,?,?)",
            (sid, turn_id, kind, json.dumps(payload, ensure_ascii=False), time.time()),
        )
        return self.ask(cur.lastrowid)

    def ask(self, ask_id: int) -> dict | None:
        r = self._q("SELECT * FROM cc_asks WHERE id=?", (ask_id,)).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["payload"] = json.loads(d["payload"])
        return d

    def open_asks(self, sid: int) -> list[dict]:
        rows = self._q("SELECT id FROM cc_asks WHERE session_id=? AND status='open' ORDER BY id", (sid,)).fetchall()
        return [self.ask(r["id"]) for r in rows]

    def close_ask(self, ask_id: int, status: str, answer: str | None) -> None:
        self._q("UPDATE cc_asks SET status=?, answer=?, answered_at=? WHERE id=? AND status='open'",
                (status, answer, time.time(), ask_id))

    # ── 예약 (DV-436) ──
    def add_schedule(self, repo_id: int, name: str, cron: str, prompt: str, model: str | None, effort: str | None,
                     created_by: int, once_at: float | None = None, backend: str = "claude") -> dict:
        """once_at을 주면 한 번짜리(cron은 빈 글) — 줄들을 한 트랜잭션에 넣어 반쯤 만든 예약이 돌지 않게.
        backend: 이 예약이 열 세션의 backend(#464) — claude가 아닐 때만 표 8에 줄을 남긴다."""
        with self.transaction():
            cur = self._q(
                "INSERT INTO cc_schedules(repo_id, name, cron, prompt, model, effort, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (repo_id, name, "" if once_at is not None else cron, prompt, model, effort, created_by, time.time()),
            )
            if once_at is not None:
                self._q("INSERT INTO cc_schedule_once(schedule_id, run_at) VALUES (?,?)", (cur.lastrowid, once_at))
            if backend != "claude":
                self._q("INSERT INTO cc_schedule_backends(schedule_id, backend) VALUES (?,?)", (cur.lastrowid, backend))
        return self.schedule(cur.lastrowid)

    def claim_once(self, schedule_id: int, at: float) -> bool:
        """한 번짜리 예약을 돌릴 차례를 가져간다(at = 이번 분). 예약이 연 세션(손으로 돌린 것 말고)이 없을 때만:
        - 아직 안 가져감(last_run 없음), 또는
        - 하루 안의 앞선 분에 가져갔는데 세션을 못 열었음(실패·그 사이 엔진 꺼짐, #574 2단계) — 다음 분에 다시 연다.
          하루가 넘은 것은 다시 열지 않는다(이 고침 전에 묻힌 오래된 실패가 갑자기 열리지 않게).
        같은 분에 두 번 불리거나 이미 세션을 열었으면 False. 세션과 실행 기록은 한 트랜잭션이라(add_session) 겹쳐 열리지 않는다."""
        return self._q("UPDATE cc_schedules SET last_run=? WHERE id=? AND (last_run IS NULL OR last_run BETWEEN ? AND ?) "
                       "AND NOT EXISTS (SELECT 1 FROM cc_schedule_runs WHERE schedule_id=? AND manual=0)",
                       (at, schedule_id, at - ONCE_RETRY_SECONDS, at - 1, schedule_id)).rowcount == 1

    def schedule(self, schedule_id: int) -> dict | None:
        return _row(self._q(f"{_SCHEDULE_SELECT} WHERE c.id=?", (schedule_id,)).fetchone())

    def schedules(self, repo_id: int | None = None) -> list[dict]:
        if repo_id is None:
            return [dict(r) for r in self._q(f"{_SCHEDULE_SELECT} ORDER BY c.id").fetchall()]
        return [dict(r) for r in self._q(f"{_SCHEDULE_SELECT} WHERE c.repo_id=? ORDER BY c.id", (repo_id,)).fetchall()]

    def schedule_ran(self, schedule_id: int, at: float) -> None:
        self._q("UPDATE cc_schedules SET last_run=? WHERE id=?", (at, schedule_id))

    def update_schedule(self, schedule_id: int, **fields: Any) -> None:
        """앱에서 고치기(DV-544): name·cron·prompt·model·effort, 그리고 backend(표 8 줄 — claude면 줄을 지운다, LEADER-701)."""
        with self.transaction():
            if "backend" in fields:
                self._q("DELETE FROM cc_schedule_backends WHERE schedule_id=?", (schedule_id,))
                if fields["backend"] != "claude":
                    self._q("INSERT INTO cc_schedule_backends(schedule_id, backend) VALUES (?,?)", (schedule_id, fields["backend"]))
            fields = {k: v for k, v in fields.items() if k in ("name", "cron", "prompt", "model", "effort")}
            if fields:
                cols = ", ".join(f"{k}=?" for k in fields)
                self._q(f"UPDATE cc_schedules SET {cols} WHERE id=?", (*fields.values(), schedule_id))

    def set_schedule_paused(self, schedule_id: int, paused: bool) -> None:
        self._q("INSERT INTO cc_schedule_state(schedule_id, paused, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(schedule_id) DO UPDATE SET paused=excluded.paused, updated_at=excluded.updated_at",
                (schedule_id, int(paused), time.time()))

    def add_schedule_run(self, schedule_id: int, sid: int, manual: bool) -> None:
        self._q("INSERT INTO cc_schedule_runs(schedule_id, session_id, manual, at) VALUES (?,?,?,?)",
                (schedule_id, sid, int(manual), time.time()))

    def schedule_runs(self, schedule_id: int, limit: int) -> list[dict]:
        """최근 실행부터 — 연 세션의 제목·상태를 붙인다(세션이 지워졌으면 빠진다)."""
        rows = self._q("SELECT r.*, s.title AS session_title, s.status AS session_status FROM cc_schedule_runs r "
                       "JOIN cc_sessions s ON s.id = r.session_id WHERE r.schedule_id=? ORDER BY r.id DESC LIMIT ?",
                       (schedule_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def schedule_of_session(self, sid: int) -> int | None:
        """이 세션을 연 예약. 실행 기록이 없으면(표 5 전) 같은 레포·제목 `⏰ <이름>`인 예약."""
        r = self._q("SELECT schedule_id FROM cc_schedule_runs WHERE session_id=?", (sid,)).fetchone()
        if r:
            return r["schedule_id"]
        r = self._q("SELECT c.id FROM cc_sessions s JOIN cc_schedules c ON c.repo_id = s.repo_id AND s.title = '⏰ ' || c.name "
                    "WHERE s.id=? ORDER BY c.id LIMIT 1", (sid,)).fetchone()
        return r["id"] if r else None

    def delete_schedule(self, schedule_id: int) -> None:
        with self.transaction():
            self._q("DELETE FROM cc_schedules WHERE id=?", (schedule_id,))
            self._q("DELETE FROM cc_schedule_state WHERE schedule_id=?", (schedule_id,))
            self._q("DELETE FROM cc_schedule_once WHERE schedule_id=?", (schedule_id,))
            self._q("DELETE FROM cc_schedule_backends WHERE schedule_id=?", (schedule_id,))

    # ── tf 연결 (AR-32) ──
    def add_tf_link(self, sid: int, node: str, root: str, title: str, origin: str) -> dict:
        cur = self._q("INSERT INTO cc_tf_links(session_id, node, root, title, origin, created_at) VALUES (?,?,?,?,?,?)",
                      (sid, node, root, title, origin, time.time()))
        return _row(self._q("SELECT * FROM cc_tf_links WHERE id=?", (cur.lastrowid,)).fetchone())

    def tf_links(self, sid: int | None = None) -> list[dict]:
        """연결마다 세션 상태를 붙인다 — 같은 뿌리가 여러 세션에 있으면 서버가 가장 최근의 열린 세션을 고른다(4.4).
        세션 소속·대상(session_scope·session_target)도 — 서버가 가족 대화로 넘긴 결정을 집주인 푸시에서 빼지 않게(LEADER-1177)."""
        sql = ("SELECT l.*, s.status AS session_status, s.updated_at AS session_updated_at, "
               f"COALESCE(sc.scope, '{GRIFFIN}') AS session_scope, COALESCE(sc.target, '') AS session_target FROM cc_tf_links l "
               "JOIN cc_sessions s ON s.id = l.session_id LEFT JOIN cc_session_scopes sc ON sc.session_id = l.session_id")
        if sid is None:
            return [dict(r) for r in self._q(sql + " ORDER BY l.id").fetchall()]
        return [dict(r) for r in self._q(sql + " WHERE l.session_id=? ORDER BY l.id", (sid,)).fetchall()]

    def count_events(self, kind: str, since: float, sid: int | None = None) -> int:
        if sid is None:
            return self._q("SELECT COUNT(*) FROM cc_events WHERE kind=? AND at>=?", (kind, since)).fetchone()[0]
        return self._q("SELECT COUNT(*) FROM cc_events WHERE kind=? AND at>=? AND session_id=?", (kind, since, sid)).fetchone()[0]

    def events_of(self, sid: int, kinds: tuple[str, ...], after_seq: int = 0) -> list[dict]:
        marks = ",".join("?" * len(kinds))
        rows = self._q(f"SELECT * FROM cc_events WHERE session_id=? AND seq>? AND kind IN ({marks}) ORDER BY seq",
                       (sid, after_seq, *kinds)).fetchall()
        return [self._event(r) for r in rows]

    # ── 재시작 복구 (설계 6.3) ──
    def recover(self) -> list[int]:
        """켤 때: 돌던 세션 → interrupted(+ 다음 첫 턴에 안내), 열린 질문 → expired. 끊긴 세션 번호를 돌려준다."""
        with self.transaction():  # 반만 복구하면 다음에 켤 때 그 세션을 못 찾는다(#574)
            rows = self._q("SELECT id FROM cc_sessions WHERE status IN ('running','queued')").fetchall()
            ids = [r["id"] for r in rows]
            for sid in ids:
                self.update_session(sid, status="interrupted", recover_pending=1)
            self._q("UPDATE cc_turns SET status='interrupted', ended_at=? WHERE ended_at IS NULL", (time.time(),))
            self._q("UPDATE cc_asks SET status='expired', answered_at=? WHERE status='open'", (time.time(),))
        return ids
