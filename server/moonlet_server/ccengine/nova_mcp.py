"""노바 그리핀 팩의 읽기 도구 MCP 서버 `moonlet_nova`(집주인 지시 LEADER-889, 1차 — 읽기 전용).

노바(Moonlet 메뉴마다 붙는 AI 도우미)의 그리핀 대화가 쓰는 도구 네 개: 세션 찾기 · 세션 읽기 · 세션 상태 보기 · 예약 목록 보기.
- 엔진 DB(`engine.db`)를 SQLite 읽기 전용(mode=ro)으로 연다 — 세션을 열거나 보관하거나 예약을 바꾸는 길이 없다(쓰기는 2차).
- 대상은 늘 griffin 소속 세션이다. 노바 대화·tf 모듈 대화(다른 소속)는 결과에 나오지 않는다.
- 엔진 창구(훅 토큰)·tf env를 쓰지 않는다. DB 경로만 엔진이 `MOONLET_NOVA_DB`로 준다(runner.Engine.start가 쓰는 설정 파일).
- 누가 쓸 수 있나는 서버가 막는다: 이 도구를 실은 하네스는 그리핀을 볼 수 있는 사람(집주인)의 노바 대화에만 실린다(server nova.py).
"""

import json
import os
import sys
import time
from pathlib import Path

from . import menus, regen
from .permission_mcp import _text
from .store import GRIFFIN, Store

SERVER_NAME = "moonlet_nova"
FIND_LIMIT = 20  # 찾기 결과 세션 수
READ_LIMIT = 40  # 한 번에 읽는 대화 줄 수
TEXT_MAX = 2000  # 대화 줄 하나의 글 길이
SCAN = 1000  # 찾기·상태가 훑는 세션 수(최근 활동 순)

_TOOLS = [
    {
        "name": "find_sessions",
        "description": "그리핀 세션(레포별 AI 코딩 대화)을 낱말로 찾는다. 제목·레포·브랜치와 대화 글(집주인 말·답)에 낱말이 모두 든 세션을 "
                       "최근 활동 순으로 준다(보관한 세션 포함). 결과의 link(moonlet://griffin/<번호>)를 답에 그대로 쓰면 집주인이 눌러 연다.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "찾을 낱말(띄어 쓰면 모두 든 것)"},
            "include_archived": {"type": "boolean", "description": "보관한 세션도 찾나(기본 참)"},
        }, "required": ["query"]},
    },
    {
        "name": "read_session",
        "description": "그리핀 세션 하나의 대화(집주인 말·답)를 읽는다. 기본은 마지막 줄들이고, query를 주면 그 낱말이 든 줄만 준다.",
        "inputSchema": {"type": "object", "properties": {
            "session": {"type": "integer", "description": "세션 번호"},
            "query": {"type": "string", "description": "이 낱말이 든 줄만(없으면 마지막 줄들)"},
            "limit": {"type": "integer", "description": f"줄 수(기본·최대 {READ_LIMIT})"},
        }, "required": ["session"]},
    },
    {
        "name": "session_status",
        "description": "지금 그리핀 세션 상태: 답하는 중·줄 선 세션, 집주인 답(질문 카드)을 기다리는 세션, 끝났는데 아직 안 본 세션.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_schedules",
        "description": "그리핀 예약 작업 목록(이름·레포·반복 cron 또는 한 번 시각·켜짐/멈춤·마지막 실행). 읽기만 한다.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]
OPS = {t["name"] for t in _TOOLS}
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t['name']}" for t in _TOOLS)  # 엔진 하네스 검사(runner.NOVA_TOOLS)가 쓰는 이름


def _when(at: float | None) -> str | None:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else None


def link(sid: int) -> str:
    return f"moonlet://griffin/{sid}"


class Reader:
    """griffin 소속 세션만 읽는다. 함수마다 결과 dict(JSON으로 돌려줄 것)."""

    def __init__(self, store: Store):
        self.store = store

    def _repos(self) -> dict[int, str]:
        return {r["id"]: r["name"] for r in self.store.repos()}

    def _griffin(self, status: str | None) -> list[dict]:
        """그리핀 메뉴 세션만 — 롤플레이 레포 세션은 뺀다(롤플레이 메뉴 것, AR-64)."""
        return self.store.sessions(status, SCAN, scope=GRIFFIN, repos_out=menus.rp_repos(self.store))

    def _row(self, s: dict, repos: dict[int, str]) -> dict:
        return {"session": s["id"], "title": s["title"] or f"세션 {s['id']}", "repo": repos.get(s["repo_id"]),
                "backend": s["backend"], "status": s["status"], "updated": _when(s["updated_at"]), "link": link(s["id"])}

    def find_sessions(self, query: str, include_archived: bool = True) -> dict:
        words = [w for w in str(query or "").lower().split() if w][:8]
        if not words:
            return {"error": "찾을 낱말을 주세요"}
        rows = self._griffin(None if include_archived else "open")
        hits = self.store.search_sessions(words, [s["id"] for s in rows])
        repos = self._repos()
        out = []
        for s in rows:  # 최근 활동 순 그대로
            meta = " ".join(x or "" for x in (s["title"], s["branch"], repos.get(s["repo_id"]))).lower()
            if s["id"] in hits or all(w in meta for w in words):
                out.append({**self._row(s, repos), "match": hits.get(s["id"]) or "제목·레포에서 맞음"})
            if len(out) >= FIND_LIMIT:
                break
        return {"query": " ".join(words), "found": len(out), "sessions": out}

    def read_session(self, session: int, query: str = "", limit: int = READ_LIMIT) -> dict:
        try:
            sid = int(session)
        except (TypeError, ValueError):
            return {"error": "세션 번호를 주세요"}
        s = self.store.session(sid)
        if s is None or (s["scope"] or GRIFFIN) != GRIFFIN or s["repo_id"] in menus.rp_repos(self.store):
            return {"error": f"그리핀 세션 {sid}이 없어요"}
        limit = max(1, min(int(limit or READ_LIMIT), READ_LIMIT))
        word = str(query or "").strip().lower()
        said = [e for e in regen.shown(self.store.events_of(sid, ("user", "text", "regen")))  # 지운 대화는 빼고(LEADER-1228)
                if e["kind"] in ("user", "text") and isinstance(e["data"].get("text"), str)]
        if word:
            said = [e for e in said if word in e["data"]["text"].lower()]
        said = said[-limit:]
        lines = [{"who": "집주인" if e["kind"] == "user" else "답", "at": _when(e["at"]), "seq": e["seq"],
                  "text": e["data"]["text"][:TEXT_MAX] + ("…" if len(e["data"]["text"]) > TEXT_MAX else "")} for e in said]
        return {**self._row(s, self._repos()), "lines": lines}

    def session_status(self) -> dict:
        rows = self._griffin("open")
        repos = self._repos()
        asks = {r[0]: r[1] for r in self.store._q(
            "SELECT session_id, COUNT(*) FROM cc_asks WHERE status='open' GROUP BY session_id").fetchall()}
        pick = lambda f: [self._row(s, repos) for s in rows if f(s)]  # noqa: E731
        return {
            "running": pick(lambda s: s["status"] == "running"),
            "queued": pick(lambda s: s["status"] == "queued"),
            "waiting_owner": [{**self._row(s, repos), "questions": asks[s["id"]]} for s in rows if asks.get(s["id"])],
            "unread": pick(lambda s: s.get("unread_at") and not asks.get(s["id"])),
        }

    def list_schedules(self) -> dict:
        repos = self._repos()
        return {"schedules": [{
            "name": sc["name"], "repo": repos.get(sc["repo_id"]), "backend": sc["backend"],
            "when": f"한 번 {_when(sc['once_at'])}" if sc["once_at"] else f"cron {sc['cron']}",
            "paused": bool(sc["paused"]), "last_run": _when(sc["last_run"]),
        } for sc in self.store.schedules()]}


ARGS = {t["name"]: set(t["inputSchema"]["properties"]) for t in _TOOLS}


def call(reader: Reader, op: str, args: dict) -> tuple[str, bool]:
    try:
        out = getattr(reader, op)(**{k: v for k, v in args.items() if k in ARGS[op]})
    except Exception as e:  # noqa: BLE001 — 도구 오류로 돌려 노바가 집주인에게 알리게 한다
        return f"그리핀 세션을 읽지 못했다: {e}", True
    return json.dumps(out, ensure_ascii=False), "error" in out


def handle(req: dict, reader: Reader | None) -> dict | None:
    if "id" not in req:
        return None
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") not in OPS:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
        if reader is None:
            result = _text("그리핀 세션 DB를 찾지 못했다(MOONLET_NOVA_DB). 집주인에게 그대로 알려라.", True)
        else:
            result = _text(*call(reader, params["name"], params.get("arguments") or {}))
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def open_reader(env: dict) -> Reader | None:
    path = env.get("MOONLET_NOVA_DB")
    if not path or not Path(path).is_file():
        return None
    return Reader(Store.read_only(Path(path)))


def main() -> None:
    reader = open_reader(dict(os.environ))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        resp = handle(req, reader) if isinstance(req, dict) else None
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
