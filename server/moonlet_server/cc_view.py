"""공통 대화 화면 데이터(그리핀·tf 모듈 대화·노바) — 네이티브 앱 화면용(집주인 지시 LEADER-704, DV-753).
그리핀만 쓰는 데이터(레포 목록 home·레포 관리·예약·새 세션 레포 줄)도 여기 있다. 파일 이름의 `cc`는 엔진(ccengine) 이름을 따른 것이다(docs/chat-core.md "이름").

SDUI 대화 화면(`ui/screens/cc.py`의 `admin.cc/session`)과 같은 엔진 값·같은 규칙으로, 노드가 아니라 **데이터**를 준다.
앱(`shared/ui/.../griffin/`)이 이 데이터를 제 컴포넌트로 그린다. 세션 로직(엔진 호출·검사·갱신 주제)은 SDUI 쪽 함수를 그대로 쓴다:
  - 화면 데이터 `view()` — 엔진 session·events + tf 상태(tf_states)·진행 띠(tf_session_links)·입력창 칩(모델·브랜치)
  - 동작 `run_op()` — SDUI 액션 함수(send·stop·answer …)를 같은 UiContext로 부르고, 돌아온 명령에서 알림·되돌리기만 데이터로 옮긴다
옛 앱은 지금처럼 SDUI 화면을 받는다(앱이 네이티브 화면을 고른다 — 서버는 버전으로 가르지 않는다).

데이터 안의 "누르면 할 일"(do)은 셋 중 하나다: {"route","params"}(앱 안 화면을 연다) · {"op","args","confirm"?}(run_op) ·
{"copy","message"}(클립보드). 글 꾸밈은 markdown.doc() 블록, 링크는 조각(runs)의 url.
"""

import contextlib
import logging
import time
from datetime import datetime
from pathlib import PurePath
from typing import Any

from . import chat_plugins, nova_packs
from . import tf as tfcore
from .cc import (ROLEPLAY_MENU, ROLEPLAY_TOPIC, EngineError, EngineOff, file_link, preview_notice, session_summary, session_topic,
                 shown_events)
from .ui import delta as fingerprint
from .ui import links as app_links
from .ui.compat import QUEUE_RENDERER
from .ui.markdown import doc, named_links, plain
from .ui.registry import ACTIONS, UiContext, UiError
from .ui.screens import cc as ui
from .ui.screens import cc_schedule as sched
from .ui.screens import tf as tf_ui

log = logging.getLogger(__name__)

ROUTE = "admin.cc/session"
# 네이티브 화면이 데이터를 쓰는 판(앱이 모르는 판이면 SDUI로 돌아갈 수 있게 응답에 싣는다)
VIEW_VERSION = 1


def context(user, session, app, sid: int, params: dict[str, str] | None = None, args: dict | None = None,
            form: dict | None = None) -> UiContext:
    """SDUI 대화 화면과 같은 UiContext — 같은 도우미(tf 링크·카드)가 가장 새 앱 기준으로 돈다."""
    return UiContext(user=user, session=session, route=ROUTE, params={**(params or {}), "s": str(sid)},
                     client_version=QUEUE_RENDERER, app=app, args=args or {}, form=form or {})


# ── 누르면 할 일 ──

def go(route: str, **params: Any) -> dict:
    return {"route": route, "params": {k: str(v) for k, v in params.items() if v is not None}}


def op(name: str, confirm: str | None = None, **args: Any) -> dict:
    return {"op": name, "args": args, **({"confirm": confirm} if confirm else {})}


def from_command(cmd: dict | None) -> dict | None:
    """SDUI 명령 하나 → do. 대화 화면이 쓰는 것(navigate·open_menu·open_url·call·copy)만."""
    if not cmd:
        return None
    t = cmd.get("type")
    if t in ("navigate", "open_menu") and cmd.get("route"):
        return {"route": cmd["route"], "params": dict(cmd.get("params") or {})}
    if t == "open_url":
        return {"url": cmd["url"]}
    if t == "call":
        return op(cmd["name"], cmd.get("confirm"), **(cmd.get("args") or {}))
    if t == "copy":
        return {"copy": cmd["text"], "message": cmd.get("message")}
    return None


def tf_ticket_do(node_id: str, tid: str, tf_info: dict | None = None) -> dict | None:
    """누르면 tf 티켓. 그 tf의 티켓을 열 수 없는 사람(가족, tf_info["locked"])에게는 None — 눌림 없음(UX-354, 전에는 403)."""
    if tf_info and node_id in tf_info.get("locked", ()):
        return None
    return go("tf/ticket", node=node_id, t=tid)


# ── 글 ──

def linked(blocks: list[dict], tf_info: dict | None) -> list[dict]:
    """블록 글 조각 안의 tf 티켓 번호를 링크로(SDUI link_tickets와 같은 규칙, DV-752)."""
    if not (tf_info and tf_info.get("pattern")):
        return blocks
    for b in blocks:
        if "runs" in b:
            b["runs"] = ui.ticket_runs(b["runs"], tf_info)
        for cells in [b.get("head") or [], *(b.get("rows") or [])]:
            for i, cell in enumerate(cells):
                cells[i] = ui.ticket_runs(cell, tf_info)
    return blocks


def answer_doc(value: str, tf_info: dict | None = None, live: bool = False) -> list[dict]:
    """live: 지금 흘러오는 답 — 안 닫힌 ```moonlet-ui 블록은 ui_wait(그리는 중)로(UX-286)."""
    return linked(doc(value or "", live=live), tf_info)


# ── 대화 줄 ──

def _file(f: dict, url) -> dict:
    name = f.get("name", "")
    kind = name.rsplit(".", 1)[-1].upper() if "." in name else "파일"
    return {"name": name, "kind": kind, "image": name.lower().endswith(ui.IMAGE_EXT), "url": url(f["path"]) if url else None}


def user_item(d: dict, url) -> dict:
    body = d.get("text")
    shown, found = named_links(body) if body else (body or "", [])
    # 첨부 id = 세션 업로드 폴더의 파일 이름 — [✎ 수정](LEADER-1228)이 그 파일을 다시 붙여 보낸다
    out = {"type": "user", "text": shown or "", "links": found,
           "files": [{**_file(f, url), "id": PurePath(f["path"]).name} for f in d.get("files") or [] if f.get("path")]}
    if body and shown != body:  # 링크를 칩으로 뺀 글 — [✎ 수정]은 집주인이 쓴 원문 그대로를 입력창에 채운다
        out["src"] = body
    if d.get("cid"):  # 앱이 보낸 말풍선 id — 앱이 이 줄을 보면 그 말풍선을 걷는다(LEADER-775)
        out["cid"] = d["cid"]
    if d.get("ooc"):  # 롤플레이 OOC 지시(UX-371) — 앱이 대사 말풍선 위 점선 블록으로 그린다
        out["ooc"] = d["ooc"]
    return out


def todos(items: list[dict]) -> list[dict]:
    return [{"text": i.get("text", ""), "status": i.get("status") or "pending"} for i in items]


def tool_line(ev: dict, url) -> dict | None:
    """접힌 도구 줄 안의 한 줄(SDUI event_node의 tool·tool_result와 같은 글)."""
    kind, d = ev.get("kind"), ev.get("data") or {}
    if kind == "tool":
        line = f"▸ {d.get('name', '')} {d.get('summary', '')}".rstrip()
        return {"text": line, "tone": "muted", "url": url(d["path"]) if d.get("path") and url else None}
    if kind == "tool_result" and not d.get("ok", True):
        return {"text": f"  ✕ {d.get('summary', '')}", "tone": "danger"}
    return None


def tf_ticket_item(d: dict, tf_info: dict) -> dict:
    """티켓 카드(SDUI tf_ticket_card와 같은 값): 윗줄 · 제목 · 상태 점과 지금 담당 · 누르면 tf 티켓."""
    tid, node_id = str(d.get("ticket") or ""), str(d.get("node") or "")
    state = tf_info["tickets"].get(tid)
    if state is None and node_id in tf_info["read"]:
        state = ("gone", "")
    dot = None
    if state:
        label, tone = {"gone": ("끝남", "done"), "human": (ui.human_turn(tf_info.get("owner", True)), "human")}.get(
            state[0], (tf_ui.STATUS_LABELS.get(state[0], state[0]), tf_ui.STATUS_TONES.get(state[0], "idle")))
        dot = {"label": label, "tone": tone}
    owner = state and state[0] in ("todo", "doing", "blocked") and state[1]
    return {"type": "tf_ticket", "head": f"tf에 맡김 · {tid}",
            "title": d.get("title") or tid, "state": dot, "owner": owner or None, "do": tf_ticket_do(node_id, tid, tf_info)}


def tf_ask_item(d: dict, tf_info: dict) -> dict:
    """결정 카드(SDUI tf_ask_card와 같은 값). answered가 있으면 끝난 결정(가벼운 블록)."""
    tid, node_id = str(d.get("ticket") or ""), str(d.get("node") or "")
    word = ui.TF_KIND.get(d.get("kind"), "결정 요청")
    choices = [str(c) for c in d.get("choices") or []] or ["확인"]
    needs = [c for c in choices if c in tf_ui.NEEDS_COMMENT]
    free = tfcore.free_choice(choices)
    # 새 앱(LEADER-920 안 B): 대화 안 카드는 버튼 없는 기록, 답은 맨 아래 답하기 입력창 — label·chips·free·max_files로 그린다.
    # choices·needs는 옛 앱(카드 안 버튼)용으로 그대로 둔다
    return {"type": "tf_ask", "head": f"{word} · {tid}", "ticket": tid, "node": node_id, "title": d.get("title") or tid,
            "question": ui.inline(d["question"]) if d.get("question") else None,
            "choices": choices, "answered": tf_info["answered"].get(tid),
            "needs": f"{'·'.join(needs)}{tf_ui._josa(needs[-1], '은')} 코멘트를 적어야 해요" if needs else None,
            "label": f"{tid.split('.', 1)[-1]}에 답하기", "chips": tfcore.answer_chips(choices, free), "free": free,
            "max_files": tfcore.ANSWER_MAX_FILES, "chunk": tfcore.ANSWER_CHUNK,
            "do": tf_ticket_do(node_id, tid, tf_info)}


def line_item(ev: dict, url, tf_info: dict | None) -> dict | None:
    """대화 흐름의 나머지 줄(SDUI chat()이 event_node로 그리는 것) — 같은 글·같은 색."""
    kind, d = ev.get("kind"), ev.get("data") or {}
    if kind == "file" and d.get("path"):
        return {"type": "file", "name": d.get("name", ""), "url": url(d["path"]) if url else None}
    if kind == "todos":
        return {"type": "todos", "items": todos(d.get("items") or [])}
    if kind == "turn_end":
        if d.get("status") == "error":  # chat()은 이걸 error로 따로 다룬다 — 여기 오지 않는다
            return None
        left = ui.context_left(d)
        bits = [f"{(d.get('duration_ms') or 0) / 1000:.0f}초" if d.get("duration_ms") else "",
                f"컨텍스트 {left}% 남음" if left is not None else ""]
        if isinstance(d.get("usage"), dict):
            u = d["usage"]
            bits += [f"입력 {u.get('prompt_tokens') or 0:,} · 출력 {u.get('completion_tokens') or 0:,} 토큰", ui.money(d.get("cost_usd")) or ""]
        bits = [b for b in bits if b]
        if not bits:  # 보일 값이 없으면 줄을 내지 않는다(#594)
            return None
        return {"type": "line", "text": " · ".join(bits),
                "tone": "warning" if left is not None and left <= ui.LOW_CONTEXT else "muted"}
    if kind == "notice":
        if d.get("preview_state") == "open" and preview_notice(ev):  # 미리보기 열림 → 카드(UX 명세 DV-22131 7절) — 답 안 UI 블록으로 실어
            # 지금 앱(렌더러 35 대화 UI 블록)이 그대로 그린다. [열기]는 navigate → 앱 안 링크 moonlet://preview?id=…
            from .ui.screens.preview import chat_card
            alt = f"미리보기 {'닫힘' if d.get('closed') else '열림'} — {d.get('title') or ''}"
            return {"type": "answer", "doc": [{"t": "ui", "node": chat_card(d), "runs": [{"text": alt}], "gap": "none"}]}
        return {"type": "line", "text": ui.inline(d.get("text", "")), "tone": "muted"}
    if kind == "answer":
        return {"type": "line", "text": NO_ANSWER if d.get("dismissed") else f"답: {d.get('choice', '')}", "tone": "muted"}
    if kind == "tf_ticket" and tf_info is not None:
        return tf_ticket_item(d, tf_info)
    if kind == "tf_ask" and tf_info is not None:
        return tf_ask_item(d, tf_info) if tf_info["last_ask"].get(d.get("ticket")) == ev.get("seq") else None
    if kind in ("tf_notice", "tf_unwoken"):
        summarize = tf_info is not None and kind == "tf_unwoken" and d.get("reason") == "limit"
        tickets = "·".join(str(i.get("ticket", "")) for i in d.get("items") or [])
        return {"type": "tf_notice", "text": ui.inline(ui.tf_line(kind, d)),
                "do": op("tf_summarize", tickets=tickets) if summarize else None}
    if kind in ui.TF_LINES:
        return {"type": "line", "text": ui.inline(ui.tf_line(kind, d)), "tone": "muted"}
    return None


NO_ANSWER = "답하지 않음"
ANSWER_KINDS = ("choice", "permission")  # 앱이 맨 아래 답하기 입력창에서 답받는 질문(issue #621)
# 허락·작업 위치 질문의 답 값 → 버튼 글(선택지 질문은 고른 글 그대로)
ASK_WORDS = {"allow": "한 번 허용", "always": "항상 허용", "deny": "거부", "worktree": "worktree에서", "main": "main에서"}


def ask_question(kind: str, p: dict) -> str:
    """질문 글 — 앱이 답하기 입력창 머리·대화 안 기록 카드에 쓰는 것과 같은 글."""
    if kind == "permission":
        return f"{p.get('tool') or '도구'} 작업을 허용할까요?"
    if kind == "workspace":
        return "첫 파일 쓰기예요. 어디서 작업할까요?"
    return p.get("question") or "골라 주세요"


def ask_record(d: dict, answer: dict | None, waiting: bool) -> dict:
    """닫힌 질문의 대화 안 기록 카드(issue #621) — 버튼·입력 칸 없이 질문 글 + 고른 답 또는 "답하지 않음".
    열린 질문은 여기 오지 않는다(앱이 asks로 "아래 입력창에서 답해요" 카드를 그린다). [waiting]: 열렸는지 모를 때(다시 연결 중)."""
    kind = d.get("kind") or ""
    choice = (answer or {}).get("choice")
    if choice is not None:
        note = f"답: {choice if kind == 'choice' else ASK_WORDS.get(choice, choice)}"
    else:
        note = "답을 기다려요" if waiting and answer is None else NO_ANSWER
    return {"type": "ask", "question": ask_question(kind, d), "text": note, "tone": "muted"}


REF_LABEL_MAX = 12


def ref_label(answer: str) -> str:
    """답 참조 칩 라벨(LEADER-754): 꾸밈을 뗀 맨글의 띄어쓰기·줄바꿈을 한 칸으로 줄여 앞 12글자 + `…`.
    마크다운 링크 글 안에 들어가므로 대괄호는 뺀다."""
    text = " ".join(plain(answer).replace("[", "").replace("]", "").split())
    return text if len(text) <= REF_LABEL_MAX else text[:REF_LABEL_MAX] + "…"


def chat(events: list[dict], url=None, now: float | None = None, tf_info: dict | None = None, regen: bool = False,
         sid: int | None = None, open_asks: set[int] | None = None) -> list[dict]:
    """지난 대화(옛것 위) → 줄 데이터. SDUI chat()과 같은 묶음·같은 key(ev:<seq> · tools:<첫 seq> · time:<seq> · copy:<seq> · model:<seq>).
    [sid]가 있으면 답 복사 줄에 [인용]이 넣을 참조(url = `moonlet://griffin/<sid>?m=<seq>`, label = [ref_label])를 싣는다(LEADER-754).
    닫힌 질문은 ask 기록 카드 하나로(그 답 줄은 카드에 든다, issue #621). [open_asks](열린 질문 id, None = 모름)는 빼고 — 앱이 asks로 그린다."""
    out: list[dict] = []
    pending: list[dict] = []
    answer: list[str] = []
    last: list = []
    last_at = None
    limited = None  # 마지막 턴이 사용 한도 오류면 풀리는 시각 — 그 전에는 [다시 받기]를 주지 않는다(issue #1135, SDUI chat()과 같게)
    now = time.time() if now is None else now
    answers ={(e.get("data") or {}).get("ask"): e.get("data") or {} for e in events if e.get("kind") == "answer"}
    drawn: set = set()

    def add(item: dict, key: str):
        out.append({"key": key, **item})

    def ref(joined: str, seq) -> dict:
        return {"url": app_links.answer(sid, seq), "label": ref_label(joined)} if sid is not None and seq is not None else {}

    def flush_tools():
        if pending:
            tools = [e.get("data") or {} for e in pending if e.get("kind") == "tool"]
            failed = sum(1 for e in pending if e.get("kind") == "tool_result" and not (e.get("data") or {}).get("ok", True))
            lines = [x for x in (tool_line(e, url) for e in pending) if x]
            add({"type": "tools", "title": ui.tools_title(tools, failed), "lines": lines}, f"tools:{pending[0].get('seq')}")
            pending.clear()

    def flush_answer(seq=None, show: bool = True):
        if answer and show:
            joined = "\n\n".join(answer)
            copyable = not ui.only_copyable_code(joined)
            last[:] = [len(out), joined, seq, copyable]
            if copyable:
                add({"type": "copy", "text": joined, "regen": False, **ref(joined, seq)}, f"copy:{seq}")
        answer.clear()

    for ev in events:
        kind, d, at, seq = ev.get("kind"), ev.get("data") or {}, ev.get("at"), ev.get("seq")
        if kind in ("tool", "tool_result"):
            pending.append(ev)
            continue
        if kind == "ask" or (kind == "answer" and d.get("ask") in drawn):
            if kind == "ask" and d.get("ask") not in (open_asks or ()):
                flush_tools()
                drawn.add(d.get("ask"))
                add(ask_record(d, answers.get(d.get("ask")), open_asks is None), f"ev:{seq}")
            if at:
                last_at = at
            continue
        item = None
        if kind not in ui.OWN_ROWS and not (item := line_item(ev, url, tf_info)):
            if at:  # 그리지 않는 이벤트(state·effort 등)는 도구 묶음을 끊지 않는다(LEADER-777) — SDUI chat()과 같게
                last_at = at
            continue
        flush_tools()
        if kind == "user":
            flush_answer(show=False)
            last.clear()
            limited = None
            if at and (last_at is None or at - last_at > ui.GAP_SECONDS
                       or datetime.fromtimestamp(at).date() != datetime.fromtimestamp(last_at).date()):
                add({"type": "time", "label": ui.time_label(at, now)}, f"time:{seq}")
            add(user_item(d, url), f"ev:{seq}")
        elif kind == "text":
            if d.get("model") and not answer:
                add({"type": "model", "name": ui.short_model(d["model"])}, f"model:{seq}")
            add({"type": "answer", "doc": answer_doc(d.get("text", ""), tf_info)}, f"ev:{seq}")
            if d.get("text", "").strip():
                answer.append(d["text"].strip())
        elif kind == "shell":  # `! 명령` 결과(LEADER-740): 출력 코드 블록(없으면 뺌) → 작은 상태 줄. [복사]·모델 줄 없음
            label, tone = ui.shell_status(d)
            if d.get("output"):
                add({"type": "answer", "doc": answer_doc(d["output"])}, f"ev:{seq}")
            add({"type": "line", "text": label, "tone": tone}, f"shell:{seq}" if d.get("output") else f"ev:{seq}")
        elif kind == "turn_end" and d.get("status") == "error":
            had_answer = bool(answer)
            flush_answer(seq)
            message, limited = ui.turn_error(d, at, now)
            add({"type": "error", "text": ui.inline(message)}, f"ev:{seq}")
            if not had_answer:
                last[:] = [len(out), "", seq, False]
        else:
            if kind == "turn_end":
                limited = None
                flush_answer(seq)
                item = line_item(ev, url, tf_info)
            if item:
                add(item, f"ev:{seq}")
        if at:
            last_at = at
    flush_tools()
    flush_answer(show=False)
    if regen and last and not (limited and now < limited):
        at, joined, seq, copyable = last
        item ={"key": f"copy:{seq}", "type": "copy", "text": joined if copyable else None, "regen": True, **(ref(joined, seq) if copyable else {})}
        out[at:at + copyable] = [item]
    return out


def last_at(events: list[dict]) -> float | None:
    """다음 내 말 앞에 시간 구분선을 넣을지 [chat]이 견주는 "앞 이벤트 시각"(도구 이벤트는 빼고, 그리지 않는 이벤트는 넣는다).
    앱이 보내자마자 띄우는 말풍선 위에 같은 조건으로 구분선을 미리 그린다 — 서버 줄이 와도 내 말이 밀리지 않게(LEADER-780)."""
    return next((e["at"] for e in reversed(events) if e.get("kind") not in ("tool", "tool_result") and e.get("at")), None)


SAME = "same"
# 이벤트가 새로 오지 않아도 바뀌는 줄 — 받은 줄만 보낼 때도 늘 다시 보낸다(tf 카드 상태·답함 · 시각 글 "오늘 …")
LIVE_TYPES = {"tf_ticket", "tf_ask", "time"}


def changed_only(items: list[dict], events: list[dict], since: int, more: bool,
                 have: frozenset[str] = frozenset()) -> list[dict] | None:
    """앱이 since(받은 마지막 이벤트 seq)까지 받았을 때 보낼 줄(DV-782). 순서는 지금 줄 그대로, 앱이 가진 줄과 같은 것은
    {"key", "same": true}만 — 앱은 제 줄을 그 key로 꺼내 쓰고, 없는 key가 있으면 전체를 다시 받는다.
    다시 보내는 것: since에 걸친 마지막 턴(내 말부터 — 도구 묶음·답 복사·[다시 받기]가 그 턴 안에서 바뀐다)과 LIVE_TYPES.
    그중에도 지문 h가 [have](앱이 가진 줄의 h)에 있는 줄은 내용이 같으니 same(SDUI 지문 방식 AR-41, LEADER-880).
    빠진 줄(결정 카드가 새 카드로 바뀜 등)은 목록에 없어서 앱에서도 빠진다. 다 맞출 수 없으면 None(전체를 보낸다)."""
    seqs = [e.get("seq") or 0 for e in events]
    if seqs and (since > max(seqs) or (more and since < seqs[0])):
        return None  # 엔진 DB가 바뀌었거나, 앱이 받은 곳이 지금 받은 범위 앞이다
    if any(s > since for s in seqs):
        start = next((e.get("seq") for e in reversed(events) if e.get("kind") == "user" and (e.get("seq") or 0) <= since), None)
        if start is None:
            return None
        cut = next((i for i, it in enumerate(items) if it["key"] in (f"time:{start}", f"ev:{start}")), None)
        if cut is None:
            return None
    else:
        cut = len(items)
    return [it if (i >= cut or it["type"] in LIVE_TYPES) and it.get("h") not in have else {"key": it["key"], SAME: True}
            for i, it in enumerate(items)]


# ── 지금 턴 · 질문 · 대기 ──

ELAPSED_SLOT = "{t}"  # 엔진 status_tpl과 같은 자리 표시(ccengine.runner.ELAPSED_SLOT)


def _tick(tpl: str | None, sec) -> dict:
    """앱이 1초마다 경과를 다시 그릴 재료(DV-1706): 자리 표시가 든 글 · 이 데이터를 만든 때의 경과 초.
    앱은 받은 때부터 제 시계로 초를 더해 tpl의 {t}를 채운다. 옛 엔진(값 없음)이면 비운다 — 앱은 text를 그대로 그린다."""
    if not tpl or ELAPSED_SLOT not in tpl or not isinstance(sec, int):
        return {}
    return {"tpl": tpl, "elapsed": sec}


def live_data(live: dict | None, tf_info: dict | None = None) -> dict | None:
    """지금 턴(SDUI live_now와 같은 값): 답 글 · 작업 목록 · 상태(움직이는 점 = working) · 답 끝이면 작업 줄."""
    if not live:
        return None
    if live.get("offline"):
        st = {"text": live["status"], "tone": "idle", "working": False}
    elif live.get("answered"):
        st = {"text": live.get("status") or "답 끝", "tone": "idle", "working": False}
    else:
        st = {"text": live.get("status") or "생각하는 중…", "tone": "live", "working": True,
              **_tick(live.get("status_tpl"), live.get("elapsed_s"))}

    def job(j: dict) -> dict:
        head = f"⚙ {j.get('label', '')} · {ui.JOB_WORDS.get(j.get('kind'), '작업')} · "
        return {"id": j["id"], "label": head + j.get("elapsed", ""), **_tick(head + ELAPSED_SLOT, j.get("elapsed_s"))}
    jobs = [job(j) for j in live.get("jobs") or [] if j.get("id")] if live.get("answered") else []
    return {"doc": answer_doc(live["text"], tf_info, live=not live.get("answered")) if live.get("text") else [], "todos": todos(live.get("todos") or []),
            "status": st, "jobs": jobs}


def ask_data(ask: dict) -> dict:
    """답을 기다리는 질문(앱의 답하기 입력창 재료, issue #621). 버튼 글은 앱이 종류마다 그린다.
    question은 종류마다 지은 질문 글(허락은 "<도구> 작업을 허용할까요?") · free: 직접 쓴 답을 받는 질문."""
    p = ask.get("payload") or {}
    kind = ask.get("kind") or ""
    return {"id": ask["id"], "kind": kind, "tool": p.get("tool") or "", "summary": p.get("summary") or "",
            "note": p.get("note") or "", "question": ask_question(kind, p), "choices": [str(c) for c in p.get("choices") or []],
            "free": bool(p.get("free"))}


def waiting_data(waiting: dict | None) -> dict | None:
    items = (waiting or {}).get("items") or []
    if not items:
        return None
    out = {"items": [{"id": w["id"], "text": w.get("text") or "", "files": list(w.get("files") or []), **({"cid": w["cid"]} if w.get("cid") else {}),
                      **({"ooc": w["ooc"]} if w.get("ooc") else {})}
                     for w in items],
           "now": bool(waiting.get("now"))}
    if waiting.get("now_note"):  # [지금 보내기] 옆 글 — 멈추고 보내는 엔진(#595, UX-190)
        out["now_note"] = str(waiting["now_note"])
    return out


# ── tf 진행 띠 · 칩 ──

def band_data(summary: dict | None, board: dict | None, sid: int, locked: bool = False) -> dict | None:
    """입력창 위 진행 띠(SDUI tf_band와 같은 줄·같은 접는 기준). 접음·펼침은 앱이 기기에 기억한다.
    행: id = 지시 번호, who = 지금 담당 모듈 이름 → 앱이 `번호 · 담당` / 제목 두 줄로 그린다(LEADER-797).
    line(진행 한 줄)은 그리지 않지만 옛 앱이 읽어 남긴다.
    locked: 티켓을 열 수 없는 사람(가족, UX-354) — 행 do·all 없음, 답할 수 없는 "내 답"(ask·asks)을 세지 않는다."""
    entries = (summary or {}).get("band") or []
    if not entries:
        return None
    node_id = summary["node"]
    names = {m["address"]: tf_ui._module_name(m, (board or {}).get("leader", "")) for m in (board or {}).get("modules") or []}
    asks = 0 if locked else sum(1 for e in entries if e["ask"])
    rows = []
    for e in sorted(entries, key=lambda e: not e["ask"]):
        _, tone = ui.band_stage(e)
        root, ask = e["root"], e["ask"]
        rows.append({"ask": bool(ask) and not locked, "tone": tone, "id": root["id"], "who": ui.band_who(e, names),
                     "title": e["title"], "line": ui.band_line(e, names),
                     "do": None if locked else tf_ticket_do(node_id, ask["id"] if ask else ui.band_own(e)["id"])})
    return {"rows": rows, "fold": len(entries) > ui.BAND_FOLD_OVER, "count": len(entries), "asks": asks,
            "summary": " · ".join(x for x in (f"tf 진행 중 {len(entries)}", asks and f"내 답 {asks}") if x),
            "all": None if locked else go("admin.cc/session/tickets", s=sid)}


def chips_data(s: dict) -> list[dict]:
    """대화 맨 위 칩: 예약이 연 세션의 [원래 예약 보기]만. tf 칩은 없앴다 — [모두 보기]는 좌상단 배지 메뉴에(LEADER-796)."""
    out = []
    if s.get("schedule_id"):
        out.append({"label": "원래 예약 보기", "icon": "schedule", "do": go("admin.cc/schedule", id=s["schedule_id"])})
    return out


# ── 채울 칸(#571 2단계, docs/chat-core.md "capability 계약") ──

def slots(s: dict) -> frozenset[str]:
    """이 세션의 화면 데이터가 채울 칸 = 소속 플러그인이 선언한 칸 ∩ 그 backend가 값을 가진 칸.
    backend 이름으로 칸을 빼는 곳은 여기 하나다 — 화면 데이터는 칸 이름만 본다. 칸 안의 값(글·고르는 화면)이 backend마다 다른 것은 그 칸 함수가 정한다.
    모르는 소속이면 칸이 하나도 없다."""
    p = chat_plugins.plugin(chat_plugins.scope_of(s))
    if p is None:
        return frozenset()
    drop = set()
    if ui.is_chat(s):  # 레포 없이 모델과 대화 — git·worktree가 없다
        drop.add("input.branch")
    if ui.is_shell(s):  # 한 메시지 = 명령 하나, 파일을 받지 않는다(AR-34 4.9)
        drop |= {"input.attach", "input.bang"}
    if not ui.is_agent(s):  # tf 연결·진행 띠는 에이전트 세션만(DV-618)
        drop.add("session.band")
    if not (ui.is_claude(s) or ui.is_chat(s) or ui.is_opencode(s)):  # [+] 아래 줄(작업 위치·시스템 프롬프트·엔진)이 없다
        drop.add("input.plus")
    if is_roleplay(s):  # 롤플레이 메뉴 세션(UX 명세 DV-5532 4절) — 상황극에 쓸 일 없는 칸
        drop |= ROLEPLAY_DROP
    return (p.capabilities | _extra_slots(s)) - drop


def _extra_slots(s: dict) -> frozenset[str]:
    """소속 선언 밖에서 대상 하나에만 더하는 칸: tf 메뉴 노바(`tf`·`tf:<인스턴스>`)의 사진·파일 붙이기(LEADER-1478, UX-484 —
    옛 tf/send 화면의 첨부를 이 대화로 옮겼다). 엔진도 같은 대상만 받는다(ccengine profile.nova_attach_allowed)."""
    if chat_plugins.scope_of(s) == chat_plugins.NOVA and nova_packs.pack(s.get("scope_target") or s.get("target")) is nova_packs.PACKS[nova_packs.TF]:
        return frozenset({"input.attach"})
    return frozenset()


# 롤플레이 대화에서 빼는 칸(UX 명세 DV-5532 4절): 브랜치(롤플레이 레포가 흐트러짐)·[+] 작업 위치·`!` 셸·tf 띠·예약·
# 맥락 글(backend·레포·worktree — 상태 글만 남는다). 모델·노력·중지·대기열·다시 받기·[⋮](제목·대화 링크·보관)·첨부는 그리핀 그대로.
# 대화 링크는 집주인 지시로 다시 둔다(LEADER-1230 — 그리핀 대화 화면을 쓰는 모든 대화의 [⋮]에 링크 줄, UX 명세 DV-5907).
ROLEPLAY_DROP = frozenset({"input.branch", "input.plus", "input.bang", "session.band", "session.chips", "list.schedules",
                           "session.place"})

# 링크를 앱 밖에서 열 때 고를 메뉴(DV-5907): 노바 대상 → 메뉴 키. 표에 없으면 팩의 menu가 곧 메뉴 키다.
NOVA_HOME = {nova_packs.ARTICLE: nova_packs.NEWS, nova_packs.RP: ROLEPLAY_MENU}
GRIFFIN_MENU = "admin.cc"
TF_MENU = "tf"


def home_menu(s: dict) -> str:
    """세션이 사는 메뉴(DV-5907) — 대화 링크(moonlet://griffin/<번호>)를 앱 밖에서 열 때 그 메뉴 탭에서 연다.
    그리핀(롤플레이 세션은 롤플레이) · tf 모듈 대화는 tf · 노바는 그 노바가 붙은 메뉴(대상의 팩). 모르는 노바 대상은 그리핀."""
    scope = chat_plugins.scope_of(s)
    if scope == chat_plugins.TF_MODULE:
        return TF_MENU
    if scope == nova_packs.NOVA:
        p = nova_packs.pack(s.get("scope_target") or s.get("target"))
        return NOVA_HOME.get(p.menu, p.menu) if p else GRIFFIN_MENU
    return ROLEPLAY_MENU if is_roleplay(s) else GRIFFIN_MENU


def home_data(ctx: UiContext, sid: int) -> dict:
    """대화 링크를 열 메뉴(DV-5907, 앱 `GET /api/cc/sessions/{sid}/home`) → {"menu": 메뉴 키}.
    엔진이 재시작되는 사이에는 대화 화면이 기억한 세션 값으로 본다. 둘 다 없으면 EngineOff."""
    try:
        s = ui._engine(ctx).session(sid)["session"]
    except EngineOff:
        s = ((ui._recall(ctx, sid) or {}).get("info") or {}).get("session")
        if s is None:
            raise
    from . import nova_guest
    nova_guest.not_others(ctx, s)  # 남의 기사 토론 대화는 "없는 대화"(LEADER-1177) — 대화 화면과 같다
    return {"menu": home_menu(s)}


OOC_TOOL = {"type": "ooc", "label": "OOC"}  # 롤플레이 입력창 OOC 칩(UX-371) — 옛 앱은 모르는 type이라 action 없는 칩으로 그린다


def is_roleplay(s: dict) -> bool:
    """롤플레이 메뉴 세션인가 — 엔진이 롤플레이 레포(ikran.nova = rp) 세션 요약에 싣는 menu(AR-64)."""
    return s.get("menu") == ROLEPLAY_MENU


def only_griffin(scope: str | None) -> None:
    """그리핀 목록·새 세션 길(이 파일)은 griffin 소속만. tf_module은 라우터가 먼저 tf_chat으로 보낸다(#571 3단계).
    그 밖의 소속은 거절한다 — 소속만 붙이고 그리핀 하네스로 도는 세션이 생기면 화면 권한과 실행 권한이 어긋난다(docs/chat-core.md "세션 소속")."""
    if scope and scope != chat_plugins.GRIFFIN:
        raise UiError("아직 열 수 없는 대화 묶음이에요")


# ── 입력창 ──

def model_tool(ctx: UiContext, s: dict) -> dict | None:
    """모델(·노력) 칩. Claude Code·Codex·Kimi는 바텀시트 재료(choices), OpenRouter·OpenCode는 찾기가 있는 고르기 화면."""
    if ui.is_chat(s) or ui.is_opencode(s):
        return {"type": "model", "label": s.get("model_name") or ui.short_model(s.get("model")),
                "do": go("admin.cc/models", b=ui.backend_of(s), s=s["id"])}
    b = next((x for x in ui._backends(ctx) if x["name"] == ui.backend_of(s)), {"name": ui.backend_of(s)})
    if chat_plugins.scope_of(s) == nova_packs.NOVA:  # 노바: Claude의 "기본" 줄이 노바 기본 모델(LEADER-934)
        return model_sheet_data(s, nova_packs.choices(ui.model_choices(b), ui.backend_of(s)))
    return model_sheet_data(s, ui.model_choices(b))


def model_sheet_data(s: dict, choices: list[dict] | None, note: str = "고르면 다음 턴부터 바뀌어요. 지금 도는 턴은 그대로예요.",
                     act: str | None = None) -> dict | None:
    """모델 칩 + 바텀시트 재료(SDUI model_sheet와 같은 값). s는 세션, 또는 새 대화에서 고른 것(draft — model·effort).
    act: 고른 값을 받을 동작(없으면 대화의 options, 새 대화 = draft — DV-608)."""
    if not choices:
        return None
    now = s.get("model") or ""
    choices = [dict(c) for c in choices]
    if now and now not in {c["id"] for c in choices}:
        choices.append({"id": now, "name": now, "note": None, "efforts": [""]})
    effort = s.get("effort") or ""
    # 기본 effort가 풀린 실제 단계(LEADER-705) — SDUI model_sheet와 같은 글: 노력 줄 "기본 · 높음", 노력 시트 "기본" 줄 "지금 high · …"
    learned = ui.effort_default({**s, "effort": ""}, choices)
    if all(c.get("fixed") for c in choices):  # SDUI model_sheet와 같은 안내 — 고정 모델(fixed)은 앱이 못 누르게 그린다
        note = "이 에이전트는 CLI 기본 모델·노력으로만 돌아요."
    cur = next((c for c in choices if c["id"] == now), {"efforts": [""]})
    shown = ui.EFFORT_LABELS.get(effort, effort) if effort or not learned else f"기본 · {ui.EFFORT_LABELS.get(learned, learned)}"
    # 노력을 고를 수는 없어도 무엇으로 도는지 보이는 줄(SDUI model_sheet — Kimi Code·grok, LEADER-708)
    locked = None
    if len(cur["efforts"]) <= 1 and (learned or ui.no_effort(s, choices)):
        locked = shown if learned else "노력 없음"
    return {"type": "model", "label": ui.model_chip_label(s, choices, short=True), "model": now, "effort": effort,
            "choices": choices, "efforts": {e: ui.EFFORT_LABELS.get(e, e) for c in choices for e in c["efforts"]},
            "effort_shown": shown, "effort_locked": locked,
            "effort_base": f"지금 {learned} · 모델마다 정해진 기본값" if learned else "모델마다 정해진 기본값",
            "note": note, **({"op": act} if act else {})}


def branch_tool(ctx: UiContext, s: dict) -> dict | None:
    """브랜치 칩(SDUI session_branch_chip·branch_sheet와 같은 값). git 레포가 아니면 없음. 칩을 둘지는 slots의 input.branch."""
    try:
        g = ui._engine(ctx).session_git(s["id"])
    except (EngineOff, EngineError):
        return None
    if not g.get("git"):
        return None
    worktree = None
    if g.get("can_worktree"):
        worktree = {"icon": "add", "title": "새 worktree 만들기", "note": f"브랜치 moonlet/{s['id']} · 다음 턴부터 그 폴더에서 해요",
                    "do": None if g.get("busy") else op("git", op="worktree")}
    elif g.get("where") == "repo" and g.get("bound") and ui.is_agent(s):
        worktree = {"icon": "account_tree", "title": "새 worktree 만들기",
                    "note": "이 대화는 레포 폴더에서 시작해 그 폴더에 묶여 있어요 · 새 worktree는 새 대화에서 골라요", "do": None}
    return branch_sheet_data(g, worktree, g.get("repo_id"), ui.branch_chip_label(g))


def branch_sheet_data(g: dict, worktree: dict | None, rid: int | None, label: str, act: str = "git") -> dict:
    """브랜치 칩 + 바텀시트 재료(SDUI branch_sheet와 같은 값). act: 브랜치 전환 동작(대화 = git, 새 대화 = switch_repo)."""
    blocked = ui.switch_block(g)
    current = g.get("branch")
    strict_main = lambda b: g.get("strict") and b == g.get("default")  # noqa: E731
    where = "worktree" if g.get("where") == "worktree" else "레포 폴더"
    changes = g.get("changes")
    strict = g.get("strict")
    return {
        "type": "branch", "label": label,
        "now": f"{where} · {current or 'HEAD ' + (g.get('head') or '')}" + (f" · 커밋 안 한 변경 {changes}개" if changes else ""),
        "worktree": worktree, "blocked": blocked,
        "branches": [{"name": b, "current": b == current,
                      "note": "지금 브랜치" if b == current else
                      "항상 worktree(strict) 레포라 기본 브랜치로는 바로 전환하지 않아요" if strict_main(b) else None,
                      "do": None if blocked or b == current or strict_main(b) else op(act, op="switch", branch=b)}
                     for b in g.get("branches") or []],
        "strict": rid is not None and {
            "on": bool(strict),
            "do": op("strict", "이 레포를 항상 worktree에서 작업하게 할까요?" if not strict else "이 레포의 항상 worktree(strict)를 끌까요?",
                     r=rid, on="0" if strict else "1")} or None,
    }


def plus_items(s: dict) -> list[dict]:
    """[+] 바텀시트 아래 목록(SDUI plus_menu와 같은 줄). 줄이 있는지는 slots의 input.plus — 여기는 backend마다 다른 줄 글."""
    if ui.is_chat(s):
        return [{"icon": "edit", "title": "시스템 프롬프트", "note": (s.get("system_prompt") or "기본").split("\n", 1)[0][:60],
                 "do": go("admin.cc/options", s=s["id"])}]
    if ui.is_opencode(s):
        where = {"worktree": f"worktree · {s.get('branch') or ''}", "folder": ui.FOLDER_WHERE}.get(
            s.get("workspace"), "레포 폴더 지금 브랜치 — 입력창 브랜치 칩")
        return [{"icon": "computer", "title": "엔진", "note": ui.AUTO_APPROVE["opencode"]},
                {"icon": "account_tree", "title": "작업 위치", "note": where}]
    where = {"worktree": f"worktree · {s.get('branch') or ''}", "main": "main(레포 폴더)", "folder": ui.FOLDER_WHERE}.get(
        s.get("workspace"), "레포 폴더 지금 브랜치(strict 레포는 첫 쓰기 때 worktree로) — 입력창 브랜치 칩")
    return [{"icon": "account_tree", "title": "작업 위치", "note": where}]


def rp_menu_rows(s: dict) -> list[dict]:
    """롤플레이 대화 [⋮]의 디렉터·세이브 두 줄(AR-67 단계 ④, UX 명세 DV-14883 1절 — 집주인 결정 UP-429 안 A).
    롤플레이 세션이고 열려 있을 때만(보관된 것은 다시 시작한 뒤). 목록 줄 [⋮]에는 넣지 않는다 — 대화 안에서만."""
    if not is_roleplay(s) or s["status"] == "closed":
        return []
    return [{"icon": "tune", "title": "디렉터", "note": "묘사·적극성·사건 빈도, 기능 켜고 끄기", "do": go(RP_DIRECTOR, s=s["id"])},
            {"icon": "history", "title": "세이브·불러오기", "note": "지금 장면을 저장하고, 새 롤플레이로 불러와요",
             "do": go(RP_SAVES, s=s["id"])}]


RP_DIRECTOR = "admin.cc/rp/director"  # SDUI 화면(roleplay.py)
RP_SAVES = "admin.cc/rp/saves"


def menu_items(s: dict, in_chat: bool = True) -> list[dict]:
    """[⋮] 세션 메뉴(SDUI session_menu_items와 같은 줄). 링크 줄은 slots의 session.link가 있을 때만.
    in_chat: 대화 안 [⋮]인가(목록 줄 [⋮]이면 False — 롤플레이 디렉터·세이브 줄을 뺀다)."""
    closed = s["status"] == "closed"
    archive = (go("admin.cc/close", s=s["id"], **{"from": "session"}) if s.get("worktree_path") else
               op("archive", "이 세션을 보관할까요? 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요."))
    link = app_links.copy_row(s["id"]) if "session.link" in slots(s) else None
    return [x for x in (
        {"icon": "edit", "title": "제목 바꾸기", "note": "목록에 보이는 이름을 고쳐요", "do": go("admin.cc/rename", s=s["id"])},
        link,
        *(rp_menu_rows(s) if in_chat else []),
        {"icon": "unarchive", "title": "다시 시작", "note": "보관함에서 꺼내 이 대화를 이어 가요", "do": op("reopen")} if closed else
        {"icon": "archive", "title": "보관하기", "note": "턴을 멈추고 보관함으로 옮겨요. 대화는 남아요", "do": archive},
    ) if x]


# ── 화면 ──

def view(ctx: UiContext, sid: int, pages: int = 1, since: int | None = None, have: frozenset[str] = frozenset()) -> dict:
    """대화 화면 데이터 하나. 엔진이 재시작되는 사이에는 SDUI 화면처럼 마지막 대화를 offline으로 준다(LEADER-636).
    엔진이 꺼져 있고 기억도 없으면 {"off": true}.
    seq는 받은 마지막 이벤트 번호다. 앱이 그것을 since로 다시 물으면 items는 바뀐 줄만 싣고 나머지는 {"key","same"}이며
    "delta": true가 붙는다(changed_only). 줄마다 SDUI와 같은 지문 h가 붙고, 앱이 since와 함께 가진 줄의 h를 have로 주면
    지금 턴 줄도 같은 것은 same이다(LEADER-880). 나머지 칸(지금 턴 live·질문·입력창 …)은 늘 전체다."""
    pages = max(1, min(pages, ui.MAX_PAGES))
    topics = [session_topic(sid)]
    offline = False
    engine = ui._engine(ctx)
    try:
        info = engine.session(sid)
        events = engine.events(sid, ui.PAGE * pages + 1)
        ui._remember(ctx, sid, seen := {"info": info, "events": events})
    except EngineOff:
        if (seen := ui._recall(ctx, sid)) is None:
            return {"v": VIEW_VERSION, "id": sid, "off": True, "topics": topics, "refresh": ui.RECONNECT_REFRESH}
        info, events, offline = seen["info"], seen["events"], True
    s, live, asks = info["session"], info.get("live"), info.get("asks") or []
    from . import nova, nova_guest
    nova_guest.not_others(ctx, s)  # 남의 기사 토론 대화는 집주인에게도 "없는 대화"(LEADER-1177)
    s = nova.placed(ctx, s)  # 롤플레이 노바 대화: 앱 바 아래 줄 `롤플레이 · <그 세션 제목>`(UX-366)
    if offline:
        live, asks = ui.offline_live(live), []
    with contextlib.suppress(EngineOff, EngineError):
        if not offline and s.get("unread") and engine.seen(sid):
            ctx.invalidate(ui.TOPIC)
    closed = s["status"] == "closed"
    stoppable = not offline and s["status"] in ("running", "queued")
    secret = ctx.app.state.settings.jwt_secret
    url = lambda path: file_link(secret, ctx.user.id, sid, path)  # noqa: E731
    events, more = ui.page_of(events, pages)
    seq = max((e.get("seq") or 0 for e in events), default=0)
    raw = events
    events = shown_events(events)
    c = slots(s)
    tf_on = "session.band" in c  # tf 연결(진행 띠·글 속 티켓 번호 링크)
    tf_info = ui.tf_states(ctx, events, links=tf_on)
    if not offline:
        seen["tf_sum"] = ui.tf_session_links(ctx, sid) if tf_on else None
    tf_sum = seen.get("tf_sum")
    band = band_data(tf_sum, ui.tf_board(ctx, tf_sum["node"]) if tf_sum else None, sid,
                     locked=bool(tf_sum) and not ui.tf_openable(ctx, tf_sum["node"]))
    topics += ui.band_topics(tf_sum)
    can_regen = bool(s.get("regen") and "session.regen" in c and not closed and not offline and not stoppable and not live)
    items = chat(events, url, tf_info=tf_info, regen=can_regen, sid=sid, open_asks=None if offline else {a["id"] for a in asks})
    items = fingerprint.mark({"body": items})["body"]
    delta = None if since is None or offline else changed_only(items, raw, since, more, have)
    last_user = next((e for e in reversed(events) if e.get("kind") == "user"), None)
    if not offline:
        seen["native_tools"] = None if closed else native_tools(ctx, s, c)
    top = head_data(s, live, asks, info.get("waiting"), offline, tf_info, seen.get("native_tools"))
    place = place_of(s, c)[0]
    return {
        "v": VIEW_VERSION,
        "id": sid,
        **top,
        "offline": offline,
        "reconnecting": ui.RECONNECTING if offline else None,
        "chips": chips_data(s) if "session.chips" in c else [],
        # 내 말풍선을 누르면 [✎ 수정](LEADER-1228·UX-374) — 그리핀 세션(다시 받기 칸이 있는 소속)·되감는 backend·열린 세션.
        # 답 만드는 중이면 앱이 흐리게 그린다(stoppable·live·waiting)
        **({"edit": True} if s.get("edit") and "session.regen" in c and not closed and not offline else {}),
        # 그 왼쪽 [⑂ 여기서 갈라 내기](AR-67 단계 ④, UX 명세 DV-14883 4절) — 롤플레이 세션만(엔진이 branch를 싣는다). 옛 앱은 모르는 칸이라 무시
        **({"branch": True} if s.get("rp_branch") and is_roleplay(s) and "session.regen" in c and not closed and not offline else {}),
        "more": more,
        "pages": pages,
        "seq": seq,
        **({"delta": True} if delta is not None else {}),
        "items": items if delta is None else delta,
        "band": band,
        "pin": f"ev:{last_user.get('seq')}" if last_user else None,
        "last_at": last_at(events),
        "empty": None if items or live else {"title": ui.SHELL_HINT if ui.is_shell(s) else "무엇을 할까요?", "note": place or None},
        "topics": topics,
    }


def native_tools(ctx: UiContext, s: dict, c: frozenset[str]) -> list[dict] | None:
    """입력창 아랫줄 칩(OOC·모델·브랜치). 브랜치는 git 명령을 부르니 칩을 바꾸는 동작 뒤에만 다시 만든다(head).
    OOC: 롤플레이 세션만 — 앱이 켜고 끄는 칩(지시 칸으로 커서 이동), 서버 동작 없음(UX-371). 자리는 [+] 바로 오른쪽 = 맨 앞."""
    tools = (OOC_TOOL if is_roleplay(s) else None,
             model_tool(ctx, s) if "input.model" in c else None, branch_tool(ctx, s) if "input.branch" in c else None)
    return [t for t in tools if t] or None


def place_of(s: dict, c: frozenset[str]) -> tuple[str, str]:
    """(빈 대화 안내 아래 글, 앱 바 아래 줄의 맥락 글) — backend·레포·작업 위치(OpenRouter는 쓴 양). 맥락 글 칸이 없는 소속은 플러그인 글(없으면 상태만)."""
    plugin = chat_plugins.plugin(chat_plugins.scope_of(s))
    where = {"worktree": f"worktree {s.get('branch') or ''}", "main": "main", "folder": "폴더"}.get(s.get("workspace"), "")
    who = None if ui.is_claude(s) else ui.AUTO_APPROVE.get(ui.backend_of(s), ui.backend_of(s))
    place = " · ".join(x for x in (who, s.get("repo_name"), where) if x)
    chat_s = ui.is_chat(s)
    if chat_s:
        place = f"{s.get('model_name') or ui.short_model(s.get('model'))} · {ui.chat_usage(s)}"
    if "session.place" not in c:
        return "", plugin.place(s) if plugin and plugin.place else ""
    return place, ui.chat_usage(s) if chat_s else place


def suggestion_of(s: dict, asks: list[dict], offline: bool) -> str | None:
    """입력창 흐린 글로 보일 추천(LEADER-973): Claude 세션 · 턴이 끝났고 새 턴·대기열이 없음 · 질문 없음 · 보관 아님일 때만.
    추천은 엔진이 마지막 턴 뒤 받은 것(새 턴·보내기에 지움). 셸(bash) 세션은 Claude가 아니라 저절로 빠진다.
    입력창이 비었나·붙인 파일이 없나는 앱이 본다."""
    text = s.get("suggestion")
    if not text or offline or asks or not ui.is_claude(s) or s["status"] in ("running", "queued", "closed") or s.get("pending"):
        return None
    return text


NOVA_KEY = "ikran.nova"  # 레포 git config — 값이 노바 팩 이름이면 그 레포 세션 앱 바에 [노바](LEADER-1210, UX-366). 엔진 rpdesk와 같은 키
_REPO_NOVA: dict[str, tuple[float, str]] = {}  # 레포 경로 → (읽은 때, ikran.nova 값) — 화면마다 git을 띄우지 않게
_REPO_NOVA_TTL = 60.0


def repo_nova(path: str | None) -> str:
    """레포의 `git config ikran.nova` 값(없거나 못 읽으면 ""). 레포 표시라 레포 번호를 코드에 박지 않는다(UX-366)."""
    import subprocess
    path = str(path or "")
    if not path:
        return ""
    hit = _REPO_NOVA.get(path)
    if hit and time.time() - hit[0] < _REPO_NOVA_TTL:
        return hit[1]
    try:
        r = subprocess.run(["git", "-C", path, "config", "--get", NOVA_KEY], capture_output=True, text=True, timeout=5)
        value = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        value = ""
    _REPO_NOVA[path] = (time.time(), value)
    return value


def nova_of(s: dict) -> str | None:
    """세션 앱 바 [노바]의 대상(UX-366): 롤플레이 레포(ikran.nova = rp)의 보관 안 된 그리핀 세션이면 `rp:<세션 번호>`.
    노바 대화·tf 모듈 대화(그리핀 밖 소속)·다른 레포 세션은 None — 앱이 버튼을 그리지 않는다."""
    if chat_plugins.scope_of(s) != chat_plugins.GRIFFIN or s.get("status") == "closed":
        return None
    if repo_nova(s.get("repo_path")) != nova_packs.RP:
        return None
    return f"{nova_packs.RP}:{s['id']}"


def head_data(s: dict, live: dict | None, asks: list[dict], waiting: dict | None, offline: bool, tf_info: dict | None,
              tools: list[dict] | None) -> dict:
    """대화 화면 데이터 중 대화 줄 밖의 칸 — 상단 바(제목·부제·상태) · 지금 턴 · 질문 · 대기열 · 입력창 · [⋮] · refresh.
    대화 화면 데이터(view)와 동작 뒤 바뀐 상태(head, DV-1080)가 같은 함수로 만든다."""
    label, tone = ("다시 연결 중", "idle") if offline else ui.state_of({**s, "asks": len(asks)})
    plugin = chat_plugins.plugin(chat_plugins.scope_of(s))
    if plugin and not offline and not asks and not s.get("answered") and s["status"] in plugin.status_words:
        label = plugin.status_words[s["status"]]  # 소속 플러그인의 상태 글(tf 모듈 대화: 답하는 중·답 끝)
    closed = s["status"] == "closed"
    stoppable = not offline and s["status"] in ("running", "queued")
    c = slots(s)
    shell_s = ui.is_shell(s)
    context_line = place_of(s, c)[1]
    queues = stoppable and "input.queues" in c and not (ui.is_claude(s) and live and live.get("answered"))
    refresh = None
    if live and not live.get("answered"):
        refresh = ui.LIVE_REFRESH
    if offline:
        refresh = ui.RECONNECT_REFRESH
    return {
        "title": s.get("title") or f"세션 {s['id']}",
        "subtitle": " · ".join(x for x in (label, context_line) if x) or None,
        "status": {"label": label, "tone": tone},
        "closed": closed,
        "stoppable": stoppable,
        "live": live_data(live, tf_info),
        "asks": [ask_data(a) for a in asks],
        "waiting": None if offline else waiting_data(waiting),
        "composer": {
            "placeholder": "메시지를 대기열에 추가…" if queues else ui.SHELL_HINT if shell_s else "메시지를 적어요",
            # 선택지·허락 질문은 앱이 입력창을 답하기 모양으로 바꿔 머리 줄이 대신한다(issue #621). 그 밖(옛 작업 위치 질문)만 카드에서 답한다
            "hint": ui.ARCHIVED_HINT if closed else ui.ASK_HINT if any(a.get("kind") not in ANSWER_KINDS for a in asks) else None,
            "disabled": closed,
            "attach": None if closed or "input.attach" not in c else {"max": ui.MAX_FILES, "chunk": ui.CHUNK_BYTES},
            "tools": tools,
            "plus": plus_items(s) if "input.plus" in c else [],
            "stop": stoppable and "input.stop" in c,
            # 보낸 글이 대기열로 간다 — 알파가 보내자마자 띄우는 말풍선을 대화가 아니라 대기열에 둔다(LEADER-730)
            "queues": bool(queues),
            # `!`로 시작하는 글은 셸 명령으로 바로 돈다(LEADER-740) — 입력창 아래 안내 줄을 바꿔 보인다. bash 세션은 글 자체가 명령이라 없다
            "bang": not closed and "input.bang" in c,
            # 입력어 추천(LEADER-973·UX-267 A안): 빈 입력창의 흐린 글 — 이 글로 바로 보낼 수 있다
            "suggestion": suggestion_of(s, asks, offline),
        },
        # 소속 플러그인이 [⋮] 줄을 정하면 그것(노바: 이전 대화·새 대화), 아니면 그리핀 세션 메뉴
        "menu": ((plugin.menu if plugin and plugin.menu else menu_items)(s)) if "session.menu" in c else [],
        # 앱 바 제목 앞 문양(노바, UX-232) — 앱이 모르는 이름이면 그리지 않는다
        **({"glyph": plugin.glyph} if plugin and plugin.glyph else {}),
        # 앱 바 [노바](UX-366): 이 세션 전용 노바 대상 — 있을 때만 앱이 [⋮] 왼쪽에 NovaButton을 그린다(롤플레이 세션)
        **({"nova": nova} if (nova := nova_of(s)) else {}),
        "refresh": refresh,
    }


def head(ctx: UiContext, sid: int, tools: bool = False) -> dict | None:
    """동작 뒤 바뀐 상태(DV-1080, LEADER-799 4단계): 엔진 세션 하나만 다시 보고 대화 줄 밖의 칸(head_data)을 준다.
    앱은 이것으로 상단 바·지금 턴·질문·입력창을 맞추고 화면 전체를 다시 받지 않는다 — 대화 줄은 세션 주제 알림 → since로 바뀐 줄만.
    tools면 입력창 칩도 다시 만든다(모델·브랜치·strict를 바꾼 동작), 아니면 마지막 화면의 칩. 엔진에 못 닿으면 None(앱은 먼저 바꾼 그대로)."""
    try:
        info = ui._engine(ctx).session(sid)
    except (EngineOff, EngineError):
        return None
    # 마지막 화면의 기억(엔진 재시작 사이 offline 화면 재료)에 새 세션 값을 얹는다. 기억이 없으면 대화 줄 없이 이번만 쓴다
    seen = ui._recall(ctx, sid) or {"events": []}
    seen["info"] = info
    s, live, asks = info["session"], info.get("live"), info.get("asks") or []
    from . import nova
    s = nova.placed(ctx, s)
    c = slots(s)
    if tools or "native_tools" not in seen:
        seen["native_tools"] = None if s["status"] == "closed" else native_tools(ctx, s, c)
    tf_info = ui.tf_states(ctx, shown_events(seen.get("events") or []), links="session.band" in c)
    return head_data(s, live, asks, info.get("waiting"), False, tf_info, seen["native_tools"])


# ── 목록(LEADER-724 4) ──
# 넓은 화면 두 칸(왼쪽 세션 목록 · 오른쪽 대화)을 위해 알파의 레포·세션 목록도 데이터로 준다. 엔진 값·줄 글·상태는 SDUI 목록
# (ui/screens/cc.py의 repos_home·repo_sessions·archive)와 같은 함수다. 그 밖의 화면은 do route로 열고, 앱이 고른다(DV-804).

LIST_ROUTE = "admin.cc"
ARCHIVE_ROUTE = "admin.cc/archive"


def list_context(user, session, app, params: dict[str, str], archive: bool = False) -> UiContext:
    route = ARCHIVE_ROUTE if archive else "admin.cc/repo" if params else LIST_ROUTE
    return UiContext(user=user, session=session, route=route, params=params, client_version=QUEUE_RENDERER, app=app)


def list_menu(s: dict) -> list[dict]:
    """목록 줄 [⋮](SDUI session_menu_items(sid_arg=True)와 같은 줄). op는 그 줄 세션의 동작이다.
    보관함의 [다시 시작]은 SDUI 보관함처럼 꺼낸 뒤 그 대화를 연다(from=archive → run_op가 open을 싣는다)."""
    if s["status"] == "closed":
        return [{**item, "do": op("reopen", **{"from": "archive"})} if item["icon"] == "unarchive" else item
                for item in menu_items(s, in_chat=False)]
    archive = (go("admin.cc/close", s=s["id"], **{"from": "list"}) if s.get("worktree_path") else
               op("archive", "이 세션을 보관할까요? 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요."))
    return [item for item in menu_items(s, in_chat=False) if item["icon"] != "archive"] + [
        {"icon": "archive", "title": "보관하기", "note": "턴을 멈추고 보관함으로 옮겨요. 대화는 남아요", "do": archive}]


def list_swipe(s: dict) -> dict | None:
    """줄을 왼쪽으로 밀면 할 일(SDUI swipe_archive와 같은 규칙 — 보관함·답을 만드는 중인 세션은 없음, DV-877).
    확인 없이 바로 보관하고, 알림의 [되돌리기]로 되돌린다."""
    swipe = ui.swipe_archive(s)
    return swipe and {"icon": swipe["icon"]["name"], "label": swipe["label"], "do": op("archive")}


def row_detail(s: dict) -> str:
    """맥락 글 칸이 없는 소속의 목록 줄 아래 줄: (소속 플러그인의 상태 글) · 마지막 활동(UX-184 — '답하는 중 · 방금')."""
    p = chat_plugins.plugin(chat_plugins.scope_of(s))
    word = p.row_words.get(ui.list_state(s)) if p else None
    return " · ".join(x for x in (word, ui.elapsed_label(s.get("updated_at"))) if x)


def session_item(s: dict) -> dict:
    c = slots(s)
    return {
        "id": s["id"],
        "title": s.get("title") or f"세션 {s['id']}",
        # 아래 줄의 예약·backend·worktree(OpenRouter는 비용)는 맥락 글 칸 — 없는 소속은 (상태 글) 마지막 활동만
        "detail": ui.session_detail(s) if "session.place" in c else row_detail(s),
        "state": ui.list_state(s),
        "filter": ui.session_filter(s),
        "menu": list_menu(s) if "row.menu" in c else [],
        "swipe": list_swipe(s) if "row.swipe" in c else None,
        "do": go(ROUTE, s=s["id"]),
    }


# 홈 상단 바를 [⋮] 하나로 모은 앱(LEADER-755)이 목록을 물을 때 싣는 v. 그 전 앱은 v 없이 묻고 상단 바 입구(actions)만 읽는다.
HOME_MENU_VERSION = 2
# 홈을 [최근 대화 | 레포] 두 탭으로 그리는 앱(LEADER-776, UX-154). 이 v부터 '답을 기다려요'(waiting) 대신 최근 대화(sessions)를 준다.
HOME_RECENT_VERSION = 3
# 레포 관리 화면을 걷은 앱(LEADER-791, UX-162). 이 v부터 최근 대화 탭 [+ 새 대화](recent_fab)·레포 줄 [⋮](menu)를 주고, [⋮] 시트에서 '레포 관리'를 뺀다.
# 레포 추가는 이 앱이 admin.cc/repos?add=1을 가로채 바텀시트로 연다 — 옛 앱은 같은 do로 레포 관리 화면을 연다.
HOME_REPO_SHEET_VERSION = 4
# 최근 대화 탭 끝 [더 보기]로 7일보다 오래된 열린 세션을 LIST_PAGE개씩 이어 받는 앱(LEADER-1474, UX-482).
# 이 v부터 pages를 읽고, 남은 오래된 열린 세션이 있으면 recent_more를 준다. 옛 앱은 지금처럼 7일 줄만.
HOME_MORE_VERSION = 5
# 최근 대화에 드는 기간 — 열린 세션 중 마지막 활동(updated_at)이 이 안인 것(UX-154: 7일)
RECENT_DAYS = 7
# [더 보기] 쪽수 상한 — 끝까지 닿게 넉넉히(50 × 1000 = 5만 세션). ARCHIVE_LIMIT(200)에 묶지 않는다(LEADER-1474)
RECENT_MAX_PAGES = 1000


def recent_rows(engine, first: list[dict], first_limit: int, since: float, extra: int) -> tuple[list[dict], bool]:
    """최근 대화 탭 줄: 7일 안 열린 세션 전부 + 그보다 오래된 열린 세션 extra개(최근 활동 순), 그리고 더 남았는지.
    first는 이미 받은 열린 세션(first_limit개까지 물은 것) — 모자라면 남았는지 볼 +1개까지 다시 받는다(200에 묶이지 않게)."""
    rows, want = first, first_limit
    while True:
        rows = sorted(rows, key=lambda s: (-(s.get("updated_at") or 0), -s["id"]))
        n7 = sum(1 for s in rows if (s.get("updated_at") or 0) >= since)
        need = n7 + extra + 1
        if len(rows) < want or need <= len(rows):
            return rows[:n7 + extra], len(rows) > n7 + extra
        want = need
        rows = engine.sessions("open", want)
# 홈 [⋮] 시트 '관리' 카드 끝의 통합 보관함 입구(LEADER-885) — r·b 없이 열면 모든 레포의 보관 세션이 최근 대화 줄 모양으로 온다
ARCHIVE_ALL_ITEM = {"icon": "archive", "title": "보관함", "note": "모든 레포에서 보관한 대화를 봐요", "do": go("admin.cc/archive")}
# 홈 [⋮] 시트 '관리' 카드의 미리보기 입구(UX 명세 DV-22131 6절, 결정 UP-447 B) — 예약 작업·(레포 관리) 다음, 보관함 앞.
# 그리핀 탭 안에 목록을 쌓는다(go — 메뉴를 옮기는 open_menu가 아니다). 앱(GriffinRows.griffinHome)은 상태의 preview 수로 같은 줄을 만든다
PREVIEW_IDLE_NOTE = "그리핀이 띄운 개발 서버를 열어 봐요"


def preview_count(engine) -> int:
    """열린 미리보기 수(관리 카드 '미리보기' 줄 부제). 미리보기 API가 없거나 실패하면 0 — 줄은 그대로 두고 부제만 '없음' 글."""
    try:
        return len(engine.previews())
    except EngineError:
        return 0


def preview_item(n: int) -> dict:
    return {"icon": "language", "title": "미리보기", "note": f"열린 개발 서버 {n}개" if n else PREVIEW_IDLE_NOTE, "do": go("preview")}


def recent_item(s: dict, where: str) -> dict:
    """최근 대화 한 줄 = 세션 목록 줄 + 아래 줄 앞에 레포 이름(레포 없는 대화는 엔진 이름) + 질문 수(UX-154)."""
    item = session_item(s)
    return {**item, "detail": " · ".join(x for x in (where, item["detail"]) if x), "asks": s.get("asks") or 0}


def repo_add() -> dict:
    """레포 추가를 여는 do(LEADER-791). 새 앱은 이 route를 가로채 바텀시트로, 옛 앱은 레포 관리 화면('레포 추가' 칸에 바로 쓰게)."""
    return go("admin.cc/repos", add="1")


def by_recent(repos: list[dict], open_: list[dict]) -> list[dict]:
    """레포를 최근에 일한 것이 위로(열린 세션의 마지막 활동 순) — 홈 레포 탭과 새 세션 레포 시트가 같은 순서다."""
    last = {r["id"]: max((s.get("updated_at") or 0 for s in open_ if s["repo_id"] == r["id"]), default=0) for r in repos}
    return sorted(repos, key=lambda r: -last[r["id"]])


def repo_menu(r: dict) -> list[dict]:
    """레포 줄 [⋮] 시트(LEADER-791): 목록에서 빼기 — 레포 관리의 빼기와 같은 SDUI 액션(admin.cc/repos delete)·같은 확인 글."""
    return [{"icon": "delete", "title": "목록에서 빼기", "note": f"그리핀 목록에서만 빼요. 폴더 {r['path']}는 그대로예요",
             "do": op("delete", f"‘{r['name']}’ 레포를 목록에서 뺄까요? 폴더는 그대로예요.", id=r["id"])}]


def home(ctx: UiContext, menu: bool = False, recent_tab: bool = False, repo_sheet: bool = False, q: str = "",
         more: bool = False, pages: int = 1) -> dict:
    """레포 목록(SDUI repos_home): 답을 기다리는 세션 → 레포(최근에 일한 것이 위).
    [menu]면(새 앱) 상단 바 [⋮] 시트의 카드(대화 · 관리 — 알파 모드 카드는 기기 설정이라 앱이 더한다)와 [+ 레포 추가] fab,
    아니면(옛 앱) 상단 바 입구 actions와 빈 목록 [레포 추가] 버튼(LEADER-755).
    [recent_tab]이면(두 탭 앱) '답을 기다려요' 대신 최근 대화 탭 줄(sessions — 세션 목록과 같은 줄이라 밀어서 보관·먼저 반영이 같다)과
    그 빈 안내(recent_empty)를 준다(LEADER-776).
    [repo_sheet]면(LEADER-791) 최근 대화 탭 [+ 새 대화](recent_fab)와 레포 줄 [⋮](menu)를 더하고 [⋮] 시트의 '레포 관리'를 뺀다.
    [recent_tab]이고 q가 있으면 최근 대화 탭 줄 안에서 찾은 맞은 글 조각(hits)도 싣는다(LEADER-860, sessions()와 같은 꼴).
    [more]면(LEADER-1474) 7일보다 오래된 열린 세션을 LIST_PAGE × (pages − 1)개 더 붙이고, 남았으면 recent_more(다음 pages)를 준다.
    그때 7일 줄이 없어도 recent_more가 있으면 빈 안내를 주지 않는다(앱이 [더 보기]를 바로 받는다). 찾기 범위는 불러온 줄까지."""
    ui._owner_only(ctx)
    topics = [ui.TOPIC]
    engine = ui._engine(ctx)
    try:
        repos = engine.repos()
        open_ = engine.sessions("open", ui.ARCHIVE_LIMIT)
        closed = engine.sessions("closed", ui.ARCHIVE_LIMIT)
        backends = ui._backends(ctx)
        chats = [b for b in backends if b["pick"] != "repo"]
        scheduled = ui._schedules(ctx) if repos else None
        previews = preview_count(engine) if menu and repo_sheet else 0
    except EngineOff:
        return {"v": VIEW_VERSION, "off": True, "topics": topics, "refresh": ui.RECONNECT_REFRESH}
    except EngineError as e:
        raise UiError(e.detail) from None
    by_repo ={r["id"]: [s for s in open_ if s["repo_id"] == r["id"]] for r in repos}
    closed_by = {r["id"]: sum(1 for s in closed if s["repo_id"] == r["id"]) for r in repos}
    repos = by_recent(repos, open_)
    recent = sorted(open_, key=lambda s: -(s.get("updated_at") or 0))
    waiting = [{"id": s["id"], "title": s.get("title") or f"세션 {s['id']}", "overline": "그리핀 질문" if s.get("asks") else "새 답",
                "detail": s.get("repo_name") or None, "asks": s.get("asks") or 0, "do": go(ROUTE, s=s["id"])}
               for s in [*(s for s in recent if s.get("asks")), *(s for s in recent if s.get("unread") and not s.get("asks"))]]
    tab = {}
    if recent_tab:
        since = time.time() - RECENT_DAYS * 86400
        names = {r["id"]: r["name"] for r in repos}
        labels = {b["name"]: b["label"] for b in backends}
        left = False
        if more:
            pages = max(1, min(pages, RECENT_MAX_PAGES))
            try:
                shown, left = recent_rows(engine, open_, ui.ARCHIVE_LIMIT, since, ui.LIST_PAGE * (pages - 1))
            except EngineOff:
                return {"v": VIEW_VERSION, "off": True, "topics": topics, "refresh": ui.RECONNECT_REFRESH}
            except EngineError as e:
                raise UiError(e.detail) from None
        else:
            shown = [s for s in recent if (s.get("updated_at") or 0) >= since]
        tab = {"sessions": [recent_item(s, names.get(s["repo_id"]) or labels.get(ui.backend_of(s), "")) for s in shown]}
        if left:
            tab["recent_more"] = {"pages": str(pages + 1), "label": "더 보기"}
        else:
            tab["recent_empty"] = {"title": "최근 7일 동안 새 대화가 없어요. 레포 탭에서 세션을 열어요", "icon": "chat"}
        waiting = []
        # 최근 대화 탭의 거르기 칸이 묻는 대화 내용 찾기(LEADER-860) — 대상은 그 탭 줄만(세션 목록의 sessions()와 같은 꼴)
        q = q.strip()[:200]
        if q:
            ids = [s["id"] for s in tab["sessions"]]
            try:
                hits = (engine.search(q, ids) or {}) if ids else {}
            except EngineOff:
                return {"v": VIEW_VERSION, "off": True, "topics": topics, "refresh": ui.RECONNECT_REFRESH}
            except EngineError as e:
                raise UiError(e.detail) from None
            tab |= {"q": q, "hits": {str(k): v for k, v in hits.items()}}
    rows = []
    for r in repos:
        detail, running, asking = ui.repo_counts(by_repo[r["id"]], closed_by[r["id"]])
        rows.append({"id": r["id"], "name": r["name"], "detail": detail, "active": bool(by_repo[r["id"]]),
                     "running": running, "asking": asking, "do": go("admin.cc/repo", r=r["id"]),
                     **({"menu": repo_menu(r)} if repo_sheet else {})})
    empty = None if repos else {"title": "세션을 열 레포를 먼저 등록해 주세요", "icon": "folder"}
    if menu:
        # 카드: ① 자주 쓰는 대화 열기(엔진이 없으면 통째로 뺀다) ② 가끔 쓰는 관리 화면(UX-149)
        talk = [{"icon": "chat", "title": b["label"], "note": "레포 없이 바로 대화해요", "do": go("admin.cc/repo", b=b["name"])} for b in chats]
        manage = [{"icon": "schedule", "title": "예약 작업", "note": "정해 둔 시각에 세션을 돌려요", "do": go("admin.cc/schedules")}] \
            if scheduled is not None else []
        if not repo_sheet:  # 새 앱은 레포 빼기가 레포 줄 [⋮], 추가가 [+ 레포 추가] 시트라 입구를 걷는다(LEADER-791)
            manage.append({"icon": "folder", "title": "레포 관리", "note": "등록한 레포를 보고 빼요", "do": go("admin.cc/repos")})
        else:  # 지구본 아이콘·미리보기 줄은 v4 앱(레포 줄 [⋮])부터 — 그 앱은 보통 상태(state_data preview)로 같은 줄을 만든다
            manage.append(preview_item(previews))
        manage.append(ARCHIVE_ALL_ITEM)  # 통합 보관함 — 레포·예약 작업과 상관없이 늘(LEADER-885, UX-228)
        # 레포 추가 칸에 바로 쓰게 한다(add=1). 빈 목록 버튼은 같은 일이라 두지 않는다(DV-570과 같다)
        extra = {"menu": [card for card in (talk, manage) if card], "fab": {"icon": "add", "label": "레포 추가", "do": repo_add()}}
        if repo_sheet:  # 최근 대화 탭 [+ 새 대화] — 레포는 새 세션 화면이 최근에 일한 것으로 고른다(UX-162)
            extra["recent_fab"] = {"icon": "add", "label": "새 대화", "do": go(NEW_ROUTE)}
    else:
        actions = [{"icon": "chat", "label": b["label"], "do": go("admin.cc/repo", b=b["name"])} for b in chats]
        if scheduled is not None:
            actions.append({"icon": "schedule", "label": "예약 작업", "do": go("admin.cc/schedules")})
        actions.append({"icon": "add", "label": "레포 추가·관리", "do": go("admin.cc/repos")})
        extra = {"actions": actions}
        if empty:
            empty["button"] = {"label": "레포 추가", "icon": "add", "do": go("admin.cc/repos")}
    return {
        "v": VIEW_VERSION,
        "title": ui.MENU_TITLE,
        "waiting": waiting,
        "repos": rows,
        **tab,
        "empty": empty,
        "note": "레포를 누르면 그 레포의 세션이 보여요. 도구는 자동으로 허용되고, 작업 브랜치·worktree는 입력창 브랜치 칩에서 정해요.",
        **extra,
        "topics": topics,
    }


def sessions(ctx: UiContext, rid: int | None, b: str | None, q: str = "") -> dict:
    """한 레포(rid) 또는 레포 없는 backend(b)의 열린 세션(SDUI repo_sessions·chat_sessions). 200개까지 한 번에.
    q가 있으면 대화 내용에 그 낱말이 있는 세션의 맞은 글 조각(hits: 세션 번호 → 조각)도 싣는다(SDUI search_sessions와 같은 엔진 찾기)."""
    ui._owner_only(ctx)
    topics = [ui.TOPIC]
    engine = ui._engine(ctx)
    try:
        if b:
            meta = next((x for x in ui._backends(ctx) if x["name"] == b), None)
            open_ = [s for s in engine.sessions("open", ui.ARCHIVE_LIMIT, backend=b) if ui.backend_of(s) == b]
            repo, scheduled = None, None
        else:
            meta = None
            repo = next((r for r in engine.repos() if r["id"] == rid), None)
            open_ = [s for s in engine.sessions("open", ui.ARCHIVE_LIMIT, repo_id=rid) if s["repo_id"] == rid]
            scheduled = ui._schedules(ctx, rid) if repo else None
        q = q.strip()[:200]
        hits = (engine.search(q, [s["id"] for s in open_]) or {}) if q and open_ else {}
    except EngineOff:
        return {"v": VIEW_VERSION, "off": True, "topics": topics, "refresh": ui.RECONNECT_REFRESH}
    except EngineError as e:
        raise UiError(e.detail) from None
    if (b and meta is None) or (not b and repo is None):
        return {"v": VIEW_VERSION, "title": "대화" if b else "레포", "sessions": [],
                "empty": {"title": "세션 엔진에 없는 종류예요" if b else "목록에서 뺀 레포예요", "icon": "chat" if b else "folder"},
                "actions": [], "topics": topics}
    where = {"b": b} if b else {"r": rid}
    actions = []
    if scheduled is not None and chat_plugins.plugin(chat_plugins.GRIFFIN).allows("list.schedules"):  # 앱 바 '예약 작업' 칸(소속은 아직 griffin만 — only_griffin)
        actions.append({"icon": "schedule", "label": "예약 작업", "do": go("admin.cc/schedules", **where)})
    actions.append({"icon": "archive", "label": "보관함", "do": go("admin.cc/archive", **where)})
    return {
        "v": VIEW_VERSION,
        "title": meta["label"] if b else repo["name"],
        "subtitle": None if b else repo["path"],
        "sessions": [session_item(s) for s in open_],
        "empty": None if open_ else {"title": "열린 대화가 없어요" if b else "열린 세션이 없어요", "icon": "chat" if b else "terminal"},
        "actions": actions,
        "fab": {"label": "새 대화" if b else "새 세션", "icon": "add", "do": go("admin.cc/new", **where)},
        **({"q": q, "hits": {str(k): v for k, v in hits.items()}} if q else {}),
        "topics": topics,
    }


def archived(ctx: UiContext, rid: int | None, b: str | None, q: str = "") -> dict:
    """보관함(SDUI archive): 위 안내 글 + 보관한 세션(r·b로 거름, 없으면 모두). 찾기(q)는 세션 목록과 같다. 입구·[+]는 없다."""
    ui._owner_only(ctx)
    topics = [ui.TOPIC]
    engine = ui._engine(ctx)
    try:
        closed = [s for s in engine.sessions("closed", ui.ARCHIVE_LIMIT, repo_id=rid if not b else None, backend=b)
                  if ui.in_list(s, rid, b)]
        everywhere = rid is None and not b
        if everywhere:  # 통합 보관함(LEADER-885): 최근 대화 줄과 같은 꼴 — 아래 줄 앞에 레포 이름(없으면 엔진 이름), 최근 갱신이 위
            names = {r["id"]: r["name"] for r in engine.repos()}
            labels = {x["name"]: x["label"] for x in ui._backends(ctx)}
            closed.sort(key=lambda s: -(s.get("updated_at") or 0))
        q = q.strip()[:200]
        hits = (engine.search(q, [s["id"] for s in closed]) or {}) if q and closed else {}
    except EngineOff:
        return {"v": VIEW_VERSION, "off": True, "topics": topics, "refresh": ui.RECONNECT_REFRESH}
    except EngineError as e:
        raise UiError(e.detail) from None
    return {
        "v": VIEW_VERSION,
        "title": "보관함",
        "intro": "보관한 세션의 대화는 그대로 남아 있어요. 열어서 보거나 [다시 시작]으로 이어 가요.",
        # summary: [다시 시작]을 누르면 새 앱이 응답 전에 이 요약을 저장소 열린 목록에 얹는다(DV-928)
        "sessions": [{**(recent_item(s, names.get(s["repo_id"]) or labels.get(ui.backend_of(s), "")) if everywhere else session_item(s)),
                      "summary": session_summary(s)} for s in closed],
        "empty": None if closed else {"title": "보관한 세션이 없어요", "icon": "archive"},
        "actions": [],
        **({"q": q, "hits": {str(k): v for k, v in hits.items()}} if q else {}),
        "topics": topics,
    }


# ── 새 세션(DV-804) ──
# 새 세션·새 대화 화면(admin.cc/new)도 데이터로 준다. 엔진 값·글은 SDUI new_session·new_chat·new_tools와 같다.
# 동작(start·draft·switch_repo·strict·upload·to_schedule)은 새 길이 없다 — 앱이 SDUI 액션(/api/ui/action, route admin.cc/new)을
# 그대로 부르고, 돌아온 명령(back·navigate·toast·reload)을 화면 스택이 실행한다. 글은 form text, 파일은 form files, 고른 칩은 repo·backend.

NEW_ROUTE = "admin.cc/new"


def new_context(user, session, app, params: dict[str, str]) -> UiContext:
    return UiContext(user=user, session=session, route=NEW_ROUTE, params=params, client_version=QUEUE_RENDERER, app=app)


def _choices(pairs) -> list[dict]:
    return [{"id": str(k), "label": v} for k, v in pairs]


def new_tools_data(ctx: UiContext, repo: dict, d: dict, in_repo: list[dict]) -> list[dict] | None:
    """입력창 아랫줄 칩 — SDUI new_tools와 같은 값(DV-608). 고른 것은 draft에 두었다가 첫 메시지에 싣는다."""
    b = next((x for x in in_repo if x["name"] == d["b"]), {"name": d["b"]})
    if d["b"] == "opencode":  # OpenRouter 모델은 수백 개라 찾기가 있는 고르기 화면으로(DV-614)
        model = {"type": "model", "label": ui.short_model(d["model"]) if d["model"] else "기본 모델",
                 "do": go("admin.cc/models", b="opencode", r=repo["id"], **({"m": d["model"]} if d["model"] else {}))}
    else:
        model = model_sheet_data(d, ui.model_choices(b), note="첫 메시지부터 이 모델로 해요.", act="draft")
    branch = None
    with contextlib.suppress(EngineOff, EngineError):
        g = ui._engine(ctx).repo_git(repo["id"])
        if g.get("git"):
            wt = None
            if g.get("top") and ui.is_agent({"backend": d["b"]}):  # 에이전트 모두 같은 선택 — 기본은 레포 폴더 지금 브랜치(LEADER-623)
                wt = {"icon": "account_tree" if d["wt"] else "add",
                      "title": "레포 폴더에서 시작" if d["wt"] else "새 worktree에서 시작",
                      "note": f"지금 브랜치 {g.get('branch') or g.get('head')}에서 그대로" if d["wt"] else "브랜치 moonlet/<세션 번호> · 첫 메시지 전에 만들어요",
                      "do": op("draft", wt="0" if d["wt"] else "1")}
            branch = branch_sheet_data(g, wt, repo["id"], ui.branch_chip_label(g, d["wt"]), act="switch_repo")
    return [t for t in (model, branch) if t] or None


def new_chat_view(ctx: UiContext, b: dict) -> dict:
    """레포 없이 모델을 고르는 새 대화(openrouter) — SDUI new_chat과 같은 값. m = 모델 고르기 화면에서 고른 id."""
    try:
        default = ui._engine(ctx).models("", 1)["default"]
    except EngineOff:
        return {"v": VIEW_VERSION, "off": True, "title": "새 대화", "topics": [ui.TOPIC]}
    except EngineError as e:
        raise UiError(e.detail) from None
    m = ctx.params.get("m") or default["id"]
    return {
        "v": VIEW_VERSION,
        "title": f"새 {b['label']}",
        "model": {"name": default["name"] if m == default["id"] else ui.short_model(m), "id": m,
                  "do": go("admin.cc/models", b=b["name"], m=m)},
        "greeting": {"title": "무엇을 물어볼까요?", "note": "첫 메시지를 보내면 대화가 열려요. 사진은 이미지를 보는 모델만 받아요.", "icon": "chat"},
        "composer": {"placeholder": "무엇을 물어볼까요?", "attach": {"max": ui.MAX_FILES, "chunk": ui.CHUNK_BYTES}},
        "start": {"b": b["name"], "m": m},
        "topics": [ui.TOPIC],
    }


# 새 세션 화면을 레포 줄 → 레포 고르기 시트로 그리는 앱(LEADER-791, UX-162). 이 v부터 레포 칩(repos) 대신 레포 줄(repo_line)을 주고,
# r이 없으면 최근에 일한 레포로 연다(draft·아랫줄 칩까지). 레포가 없으면 [레포 추가] 시트.
NEW_REPO_LINE_VERSION = 2


def new_view(ctx: UiContext, repo_line: bool = False) -> dict:
    """새 세션 화면 데이터(SDUI new_session과 같은 갈래): 엔진 꺼짐 → off · 레포 없는 backend(b) → 새 대화 · 레포가 없음 → need_repo ·
    그 밖에는 에이전트 칩(agents — 둘 이상일 때) · 인사 · 입력창(칩·[+] 예약으로). r 없는 옛 링크는 레포도 칩으로 고른다(repos).
    [repo_line]이면(새 앱, LEADER-791) 레포 칩 대신 레포 줄(지금 레포 + 시트에 띄울 레포들, 최근에 일한 것이 위)이고, r이 없으면 최근 레포로 연다.
    [그리핀에서 이어 얘기하기](LEADER-618)는 p(입력창에 채울 링크)·tf·title — 보낼 때 start 인자로 함께 싣는다."""
    ui._owner_only(ctx)
    clock = Clock()
    try:
        items = ui._engine(ctx).repos()
        clock.lap("repos")
        backends = ui._backends(ctx)
        clock.lap("backends")
        if repo_line and items:
            items = by_recent(items, ui._engine(ctx).sessions("open", ui.ARCHIVE_LIMIT))
            clock.lap("sessions")
    except EngineOff:
        return {"v": VIEW_VERSION, "off": True, "title": "새 세션", "topics": [ui.TOPIC]}
    except EngineError as e:  # 엔진 오류는 500이 아니라 이유를 보인다(새 대화·목록과 같다, LEADER-843)
        raise UiError(e.detail) from None
    chosen = next((b for b in backends if b["name"] == ctx.params.get("b") and b["pick"] != "repo"), None)
    if chosen:
        return new_chat_view(ctx, chosen)
    if not items:
        need = {"title": "먼저 세션을 열 레포를 등록해 주세요", "label": "레포 추가", "do": repo_add()} if repo_line else \
            {"title": "먼저 세션을 열 레포를 등록해 주세요", "label": "레포 관리", "do": go("admin.cc/repos")}
        return {"v": VIEW_VERSION, "title": "새 세션", "topics": [ui.TOPIC], "need_repo": need}
    repo = next((r for r in items if r["id"] == ui._rid(ctx)), None)
    if repo is None and repo_line:  # 최근 대화 [+ 새 대화](r 없음) — 홈 레포 탭 맨 위 레포. r을 붙인 것처럼 draft·칩까지 준다
        repo = items[0]
        ctx.params = {**ctx.params, "r": str(repo["id"])}
    cont = {k: str(ctx.params[k]) for k in ("tf", "title") if repo and ctx.params.get(k)}
    in_repo = [b for b in backends if b["pick"] == "repo"]
    d = ui._draft(ctx, repo, in_repo) if repo else {}
    rid = {"r": repo["id"]} if repo else {}
    tools = new_tools_data(ctx, repo, d, in_repo) if d else None
    clock.lap("tools")  # 모델 칩 + 브랜치 칩(엔진 repo_git — git 명령 여럿)
    clock.log("new")
    return {
        "v": VIEW_VERSION,
        "title": "새 세션",
        # 새 앱은 레포 줄에 이름이 있어 부제를 두 번 쓰지 않는다(UX-162)
        "subtitle": None if repo_line else repo and repo["name"],
        # 레포 목록에서 들어오면(r) 레포는 정해져 있다. 옛 링크(r 없음)는 레포를 고른다 — 보낼 때 form repo
        "repos": None if repo else _choices((r["id"], r["name"]) for r in items),
        "repo": None if repo else str(items[0]["id"]),
        # 새 앱의 레포 줄(→ 레포 고르기 시트). 고르면 앱이 r을 바꿔 다시 받는다 — 그 레포 세션 목록의 [+ 새 세션]과 같아진다
        **({"repo_line": {"id": str(repo["id"]), "name": repo["name"], "path": repo["path"],
                          "items": [{"id": str(r["id"]), "name": r["name"], "path": r["path"]} for r in items]}} if repo_line else {}),
        # 에이전트가 둘 이상이면 고르는 칩(form backend). draft면 고를 때 draft를 불러 아랫줄 칩을 그 에이전트 것으로(DV-608)
        "agents": _choices((b["name"], b["label"]) for b in in_repo) if len(in_repo) > 1 else [],
        "agent": d.get("b") or (in_repo[0]["name"] if in_repo else None),
        "draft": bool(d),
        "greeting": {"title": "무엇을 할까요?", "icon": "terminal",
                     "note": f"{cont['tf']} 이야기를 이어요. 보내면 세션이 열리고, 이 일의 보고·결정이 이 대화로 와요." if cont.get("tf")
                     else "첫 메시지를 보내면 세션이 열려요. 파일만 붙여 보내도 돼요."},
        "composer": {
            "placeholder": "무엇을 할까요?",
            # 링크 뒤 빈칸 하나(LEADER-664) — 바로 친 글자가 URL에 붙지 않게
            "value": f"{ctx.params['p']} " if ctx.params.get("p") else "",
            "attach": {"max": ui.MAX_FILES, "chunk": ui.CHUNK_BYTES},
            "tools": tools,
            # [+] 바텀시트의 "이 프롬프트를 예약으로"(DV-544)
            "plus": [{"icon": "schedule", "title": "이 프롬프트를 예약으로", "note": "지금 말고 정해진 때마다 새 세션에서 돌려요",
                      "do": op("to_schedule", **rid)}],
        },
        "start": {**rid, **cont},
        "topics": [ui.TOPIC],
    }


class Clock:
    """화면·데이터를 만드는 단계별 시간(DV-924) — 끝에 로그 한 줄(`cc 시간 new repos=12 backends=3 …`, ms)."""

    def __init__(self) -> None:
        self.at, self.parts = time.monotonic(), []

    def lap(self, name: str) -> None:
        now = time.monotonic()
        self.parts.append(f"{name}={round((now - self.at) * 1000)}")
        self.at = now

    def log(self, what: str) -> None:
        log.info("cc 시간 %s %s", what, " ".join(self.parts))


# ── 그리핀 도메인 데이터(DV-922 1단계, DV-924) ──
# 새 앱은 화면 모양 대신 이 데이터를 받아 상태를 제가 든다: 레포·에이전트·모델·노력·worktree는 앱이 고르고, 보낼 때 POST /api/cc/sessions에 싣는다.
# 브랜치 칩만 git을 돌려야 해서 따로(GET /api/cc/repos/{id}/git) — 늦게 와도 화면은 먼저 뜬다. 옛 길(GET /api/cc/new·SDUI admin.cc/new)은 그대로 둔다.

STATE_VERSION = 1
NEW_MODEL_NOTE = "첫 메시지부터 이 모델로 해요."


def backend_data(b: dict) -> dict:
    """에이전트 하나: 이름·글·고르는 곳(pick — repo면 레포에서 돈다) · 에이전트인가(새 worktree를 고를 수 있다) ·
    모델 칩 재료(model — 기본 모델·기본 노력으로 고른 상태. 앱이 고른 모델·노력으로 글을 바꾼다). OpenCode는 고르기 화면으로(route)."""
    out = {"name": b["name"], "label": b.get("label") or b["name"], "pick": b.get("pick") or "repo", "agent": ui.is_agent({"backend": b["name"]})}
    if out["pick"] != "repo":
        return out
    if b["name"] == "opencode":  # OpenRouter 모델은 수백 개라 찾기가 있는 고르기 화면(DV-614) — 앱이 r·m을 붙인다
        out["model"] = {"type": "model", "label": "기본 모델", "do": go("admin.cc/models", b="opencode")}
    elif tool := model_sheet_data({"model": "", "effort": ""}, ui.model_choices(b), note=NEW_MODEL_NOTE, act="draft"):
        out["model"] = tool
    return out


def state_data(ctx: UiContext, open_limit: int = 0) -> dict:
    """GET /api/cc/state: 레포(최근에 일한 것이 위 — 홈 레포 탭·새 세션 레포 시트와 같은 순서, 레포별 보관 수 closed) · 에이전트(backends) ·
    열린 세션 요약(sessions, 엔진 순서 — DV-922 2단계: 홈·세션 목록 줄은 앱이 이것으로 만든다) · 예약 API가 있나(schedules) ·
    열린 미리보기 수(preview — [⋮] 관리 카드 '미리보기' 줄 부제, UX 명세 DV-22131 6절) ·
    이 데이터를 만들기 시작할 때의 cc 이벤트 번호(seq — 앱이 이보다 새 이벤트로 고친 세션은 이 데이터로 덮지 않는다). 엔진이 꺼져 있으면 off.
    열린 세션은 open_limit개까지(0이면 ARCHIVE_LIMIT). 더 남았으면 open_more — 앱 최근 대화 [더 보기]가 open_limit을 키워 다시 받는다(LEADER-1474)."""
    ui._owner_only(ctx)
    limit = max(ui.ARCHIVE_LIMIT, min(open_limit, ui.LIST_PAGE * RECENT_MAX_PAGES))
    watcher = getattr(ctx.app.state, "cc_watcher", None) if ctx.app is not None else None
    seq = watcher.seq if watcher is not None else 0
    clock = Clock()
    try:
        repos = ui._engine(ctx).repos()
        clock.lap("repos")
        backends = ui._backends(ctx)
        clock.lap("backends")
        open_ = ui._engine(ctx).sessions("open", limit + 1)
        closed = ui._engine(ctx).sessions("closed", ui.ARCHIVE_LIMIT) if repos else []
        clock.lap("sessions")
        schedules = ui._schedules(ctx) is not None
        clock.lap("schedules")
        previews = preview_count(ui._engine(ctx))
        clock.lap("previews")
    except EngineOff:
        return {"v": STATE_VERSION, "off": True, "repos": [], "backends": [], "sessions": []}
    except EngineError as e:
        raise UiError(e.detail) from None
    more = len(open_) > limit
    open_ = open_[:limit]
    repos = by_recent(repos, open_)
    clock.log("state")
    return {"v": STATE_VERSION, "seq": seq, **({"open_more": True} if more else {}),
            "repos": [{"id": str(r["id"]), "name": r["name"], "path": r["path"], "closed": sum(1 for s in closed if s["repo_id"] == r["id"])}
                      for r in repos],
            "backends": [backend_data(b) for b in backends], "sessions": [session_summary(s) for s in open_], "schedules": schedules,
            "preview": previews}


def repo_git_data(ctx: UiContext, rid: int) -> dict:
    """GET /api/cc/repos/{id}/git: 새 세션 브랜치 칩 재료(SDUI new_tools·cc_view.new_tools_data와 같은 값). git 레포가 아니면 {"git": false}.
    worktree 줄(새 worktree에서 시작 ↔ 레포 폴더에서 시작)은 앱이 고른 에이전트·worktree로 붙인다 — 재료는 top·here·new_label."""
    ui._owner_only(ctx)
    clock = Clock()
    g = ui._call(ui._engine(ctx).repo_git, rid)
    clock.lap("git")
    clock.log(f"git r={rid}")
    if not g.get("git"):
        return {"git": False}
    return {"git": True, "top": bool(g.get("top")), "here": f"지금 브랜치 {g.get('branch') or g.get('head')}에서 그대로",
            "new_label": ui.branch_chip_label(g, True),
            "tool": branch_sheet_data(g, None, rid, ui.branch_chip_label(g), act="switch_repo")}


class CommandError(UiError):
    """명령 API 거절에 HTTP 상태를 붙인다 — 앱·도구가 다시 보낼지 가를 수 있게(#590).
    400 몸통이 틀림(다시 보내도 같음) · 404 그 요청 번호로 연 것 없음(같은 cid로 다시 보내도 됨) ·
    409 같은 요청 번호에 다른 내용 · 503 엔진에 못 닿음(열렸는지 모름 — 같은 cid로 다시 보내면 겹치지 않는다)."""

    def __init__(self, detail: str, status: int):
        super().__init__(detail)
        self.status = status


def _command_key(ctx: UiContext, cid: str) -> str:
    """엔진에 넘기는 요청 ID — 사용자마다 따로(#590)."""
    return f"{ctx.user.id}:{cid[:80]}"


def start_session(ctx: UiContext, body: dict) -> dict:
    """POST /api/cc/sessions: 세션을 연다(SDUI admin.cc/new start와 같은 검사·같은 엔진 호출). 고른 값은 몸통에 실려 온다 — 서버 draft를 읽지 않는다.
    몸통: repo_id(레포 없는 대화는 없음 + model) · backend · model · effort · worktree · text · files(맡긴 파일 id) · tf·title · cid ·
    scope·target(소속 — 여기는 griffin만, only_griffin. tf_module은 라우터가 tf_chat.start로)."""
    ui._owner_only(ctx)
    only_griffin(body.get("scope"))
    text = str(body.get("text") or "").strip()
    files = [f for f in body.get("files") or [] if isinstance(f, str) and f]
    if len(files) > ui.MAX_FILES:
        raise UiError(f"파일은 {ui.MAX_FILES}개까지 붙일 수 있어요")
    if not text and not files:
        raise UiError("첫 메시지를 적거나 파일을 붙여 주세요")
    backend = str(body.get("backend") or "claude")
    extra: dict[str, Any] = {} if backend == "claude" else {"backend": backend}
    repo_id = body.get("repo_id")
    if repo_id is None:  # 레포 없는 대화(openrouter): 레포 대신 모델
        if not body.get("model"):
            raise UiError("레포를 골라 주세요")
        repo_id = 0
    elif not isinstance(repo_id, int) or isinstance(repo_id, bool) or repo_id <= 0:
        raise UiError("레포를 골라 주세요")
    extra.update({k: str(body[k]) for k in ("model", "effort") if body.get(k)})
    if body.get("worktree") and repo_id:
        extra["worktree"] = True
    if body.get("tf") and repo_id:  # [그리핀에서 이어 얘기하기](LEADER-618) — 첫 메시지가 링크뿐이라 제목도 따로
        extra.update(tf_root=str(body["tf"]), title=str(body.get("title") or ""))
    # 같은 cid로 다시 온 열기(응답을 잃고 앱이 다시 보냄)는 처음 연 세션을 돌려준다. 기록은 엔진 DB에 세션과 한 트랜잭션으로
    # 남아(#590) 서버·엔진을 다시 켜도, 엔진이 열고 응답만 잃었어도 겹치지 않는다. 보관 기간은 엔진 store.COMMAND_TTL.
    if cid := str(body.get("cid") or ""):
        extra["cid"] = _command_key(ctx, cid)
    try:
        s = ui._engine(ctx).create_session(repo_id, text, files, **extra)
    except EngineOff:
        raise CommandError("세션 엔진이 꺼져 있어요", 503) from None
    except EngineError as e:
        raise CommandError(e.detail, 409 if e.code == "command_conflict" else 400) from None
    ui._DRAFTS.pop((ctx.user.id, repo_id), None)  # 옛 길에서 고른 것이 남아 있으면 지운다(SDUI start와 같다)
    ctx.invalidate(ui.TOPIC)
    return {"session": {"id": s["id"]}, **({"again": True} if s.get("again") else {})}


def command_data(ctx: UiContext, cid: str) -> dict:
    """GET /api/cc/commands/{cid}: 그 요청 번호로 연 세션(#590) → {state: "done", session: {id}}.
    없으면 404 — 아직 아무것도 안 열었으니 같은 cid로 다시 보내도 세션은 하나다.
    요청 번호는 사람마다 따로라(_command_key) 가족은 자기가 연 것만 본다 — 그래도 그 대화가 자기 기사 토론인지 다시 본다(LEADER-1177)."""
    from . import nova_guest
    try:
        c = ui._engine(ctx).command(_command_key(ctx, cid))
    except EngineOff:
        raise CommandError("세션 엔진이 꺼져 있어요", 503) from None
    except EngineError as e:
        raise CommandError(e.detail, e.status if e.status == 404 else 400) from None
    nova_guest.admit(ctx, sid=c["session"]["id"])
    return {"state": "done", "session": {"id": c["session"]["id"]}}


def switch_branch(ctx: UiContext, rid: int, branch: str) -> dict:
    """POST /api/cc/repos/{id}/switch: 레포 폴더를 그 브랜치로(SDUI admin.cc/new switch_repo와 같다 — 커밋 안 한 변경·strict·도는 세션은 엔진이 막는다)."""
    ui._owner_only(ctx)
    if not branch:
        raise UiError("브랜치를 골라 주세요")
    ui._call(ui._engine(ctx).repo_switch, rid, branch)
    ctx.invalidate(ui.TOPIC)
    return {"toast": f"레포 폴더를 {branch} 브랜치로 바꿨어요"}


REPOS_ROUTE = "admin.cc/repos"


def add_repo(ctx: UiContext, path: str, name: str) -> dict:
    """POST /api/cc/repos: 레포 등록(SDUI admin.cc/repos add와 같은 검사·같은 엔진 호출 — 홈 폴더 아래인지 등은 엔진이 본다).
    받은 레포는 /api/cc/state 레포 한 줄과 같은 모양이다."""
    ui._owner_only(ctx)
    path = path.strip()
    if not path:
        raise UiError("폴더 경로를 적어 주세요")
    repo = ui._call(ui._engine(ctx).add_repo, path, name.strip())
    ctx.invalidate(ui.TOPIC)
    return {"repo": {"id": str(repo["id"]), "name": repo["name"], "path": repo["path"], "closed": 0},
            "toast": f"‘{repo['name']}’를 등록했어요"}


def delete_repo(ctx: UiContext, rid: int) -> dict:
    """DELETE /api/cc/repos/{id}: 그리핀 목록에서만 뺀다(SDUI admin.cc/repos delete와 같다)."""
    ui._owner_only(ctx)
    ui._call(ui._engine(ctx).delete_repo, rid)
    ctx.invalidate(ui.TOPIC)
    return {}


# ── 작은 화면들(DV-804) ──
# 제목 바꾸기·세션 보관·레포 관리·세션 메뉴도 데이터로 준다(GET /api/cc/page?route=…). 글·엔진 값은 SDUI 화면(ui/screens/cc.py)과 같다.
# 동작은 새 세션처럼 새 길이 없다 — 앱이 그 route의 SDUI 액션(rename·archive·add·delete·reopen)을 부르고 돌아온 명령을 스택이 실행한다.

def page_context(user, session, app, route: str, params: dict[str, str]) -> UiContext:
    return UiContext(user=user, session=session, route=route, params=params, client_version=QUEUE_RENDERER, app=app)


def _off(title: str, topics: list[str]) -> dict:
    return {"v": VIEW_VERSION, "off": True, "title": title, "topics": topics}


def rename_page(ctx: UiContext) -> dict:
    """제목 바꾸기(SDUI rename_screen): 제목 칸(form title) + [저장] = 액션 rename."""
    sid = ui._sid(ctx)
    try:
        s = ui._summary(ctx, sid)
    except EngineOff:
        return _off("제목 바꾸기", [session_topic(sid)])
    return {"v": VIEW_VERSION, "title": "제목 바꾸기", "topics": [session_topic(sid)],
            "rename": {"value": s.get("title") or "", "note": "40자까지예요. 이 세션의 Claude도 일의 내용에 맞게 제목을 고칠 수 있어요."}}


def close_page(ctx: UiContext) -> dict:
    """worktree가 있는 세션 보관(SDUI close_screen): 남기기 / 지우기. 커밋 안 한 변경이 있거나 확인을 못 하면 지우기를 막는다."""
    sid = ui._sid(ctx)
    try:
        s = ui._summary(ctx, sid)
    except EngineOff:
        return _off("세션 보관", [session_topic(sid)])
    try:
        wt = ui._engine(ctx).worktree(sid)
    except (EngineOff, EngineError):
        wt = {"path": s.get("worktree_path"), "branch": s.get("branch"), "changes": [], "changes_count": None, "ahead": None}
    keep = op("archive", worktree="keep")
    base = {"v": VIEW_VERSION, "title": "세션 보관", "topics": [session_topic(sid)]}
    if not wt.get("path"):
        return {**base, "close": {"intro": "돌던 턴은 멈추고, 대화는 보관함에 남아요.", "keep": keep}}
    dirty = wt.get("changes_count")
    block = ("변경이 있는지 확인하지 못해 지울 수 없어요." if dirty is None else
             f"커밋하지 않은 변경 {dirty}개가 있어 지울 수 없어요. 커밋하거나 남겨 두고 보관해 주세요." if dirty else None)
    ahead = wt.get("ahead")
    return {**base, "close": {
        "intro": "보관하면 돌던 턴은 멈추고, 대화는 보관함에 남아 언제든 다시 시작할 수 있어요. 이 세션의 worktree는 어떻게 할까요?",
        "worktree": {
            "path": wt["path"], "branch": f"브랜치 {wt.get('branch') or '-'}",
            "changes": f"커밋하지 않은 변경 {dirty}개" if dirty else "커밋하지 않은 변경 없음" if dirty == 0 else "변경 확인 못 함",
            "warn": bool(dirty or dirty is None),
            "files": (wt.get("changes") or [])[:5],
            "ahead": f"레포 main에 없는 커밋 {ahead}개 — 지워도 브랜치에 남아요" if ahead else None,
        },
        "keep": keep,
        "remove": op("archive", worktree="remove") if not block else None,
        "note": block or "지워도 브랜치와 커밋은 남아요. 다시 시작하면 레포 폴더에서 이어 가고, 첫 파일 쓰기 때 그 브랜치로 worktree를 다시 만들 수 있어요.",
        "warn": bool(block),
    }}


def repos_page(ctx: UiContext) -> dict:
    """레포 관리(SDUI repos): 안내 · 등록한 레포(빼기) · 추가 폼(form path·name → 액션 add)."""
    try:
        items = ui._engine(ctx).repos(git=True)
    except EngineOff:
        return _off("레포 관리", [ui.TOPIC])
    return {"v": VIEW_VERSION, "title": "레포 관리", "topics": [ui.TOPIC], "repos": {
        "intro": "세션을 열 폴더를 등록해요. 홈 폴더 아래만 되고 ~/로 시작해 적어도 돼요. ~/srv 아래(운영 배포 클론)는 안 돼요. "
                 "git 레포가 아닌 폴더는 worktree 없이 그 폴더에 바로 써요.",
        "items": [{"id": r["id"], "name": r["name"], "detail": r["path"] if r.get("git", True) else f"{r['path']} · git 없음",
                   "delete": op("delete", f"‘{r['name']}’ 레포를 목록에서 뺄까요? 폴더는 그대로예요.", id=r["id"])} for r in items],
        "empty": None if items else "등록한 레포가 없어요",
    }}


def menu_page(ctx: UiContext) -> dict:
    """옛 앱용 세션 메뉴 화면(SDUI session_menu) — 알파는 시트로 열지만 링크로 오면 이 화면. 줄은 대화 화면 [⋮]과 같다."""
    try:
        s = ui._summary(ctx, ui._sid(ctx))
    except EngineOff:
        return _off("세션 메뉴", [ui.TOPIC])
    return {"v": VIEW_VERSION, "title": s.get("title") or f"세션 {s['id']}", "topics": [ui.TOPIC, session_topic(s["id"])],
            "menu": menu_items(s)}


def options_page(ctx: UiContext) -> dict:
    """모델·effort(SDUI options_screen): 칩을 고르면 액션 options(form model·effort). OpenRouter 세션은 모델 줄 + 시스템 프롬프트(액션 prompt)."""
    sid = ui._sid(ctx)
    try:
        s = ui._engine(ctx).session(sid)["session"]
    except EngineOff:
        return _off("모델·effort", [session_topic(sid)])
    except EngineError as e:
        raise UiError(e.detail) from None
    base = {"v": VIEW_VERSION, "topics": [session_topic(sid)]}
    if ui.is_chat(s):
        return {**base, "title": "모델·시스템 프롬프트", "prompt": {
            "model": {"name": s.get("model_name") or ui.short_model(s.get("model")), "id": s.get("model") or "기본 모델",
                      "do": go("admin.cc/models", b=ui.backend_of(s), s=sid)},
            "value": s.get("system_prompt") or "", "placeholder": "비우면 기본(한국어로, 마크다운으로 답하기)",
            "note": f"고르면 다음 턴부터 바뀌어요. {ui.chat_usage(s)}",
        }}
    choices = ui.model_choices(next((b for b in ui._backends(ctx) if b["name"] == "claude"), ui.CLAUDE_BACKEND))
    models = [(c["id"], f"기본 · {c['resolved']}" if c.get("resolved") else c["name"]) for c in choices]
    if s.get("model") and s["model"] not in dict(models):
        models.append((s["model"], s["model"]))
    learned = ui.effort_default({**s, "effort": ""}, choices)
    efforts = [(v, f"기본 · {learned}" if not v and learned else label) for v, label in ui.EFFORTS]
    return {**base, "title": "모델·effort", "options": {
        "note": "고르면 다음 턴부터 바뀌어요. 지금 도는 턴은 그대로예요.",
        "models": _choices(models), "model": s.get("model") or "",
        "efforts": _choices(efforts), "effort": s.get("effort") or "",
    }}


def models_page(ctx: UiContext) -> dict:
    """모델 고르기(SDUI models_screen): 찾기 칸(form q → 액션 search) · 기본 · 최근 쓴 모델 · 찾은 것. 줄을 누르면 액션 pick."""
    q = ctx.params.get("q", "")
    try:
        sid = int(ctx.params["s"]) if ctx.params.get("s") else None
        data = ui._engine(ctx).models(q, ui.MODEL_LIMIT)
        current = (ui._summary(ctx, sid).get("model") if sid else ctx.params.get("m")) or data["default"]["id"]
    except EngineOff:
        return _off("모델 고르기", [ui.TOPIC])
    except (EngineError, ValueError):
        raise UiError("모델 목록을 받지 못했어요") from None

    def item(m: dict) -> dict:
        ctx_len = m.get("context_length")
        detail = [m["id"], ctx_len and f"{ctx_len // 1000}K", m.get("vision") and "이미지"]
        return {"name": m["name"], "detail": " · ".join(d for d in detail if d), "current": m["id"] == current,
                "do": op("pick", model=m["id"])}

    found = data.get("models") or []
    groups = [{"title": "기본", "items": [item(data["default"])]}]
    if data.get("recent"):
        groups.append({"title": "최근 쓴 모델", "items": [item(m) for m in data["recent"]]})
    groups.append({"title": f"‘{q}’ 찾은 모델" if q else "모든 모델", "items": [item(m) for m in found]})
    return {"v": VIEW_VERSION, "title": "모델 고르기", "topics": [ui.TOPIC], "models": {
        "q": q, "placeholder": "이름이나 id로 찾기(예: gpt, claude, llama)", "groups": groups,
        "empty": None if found else "찾은 모델이 없어요" if data.get("catalog") else "모델 목록을 아직 받지 못했어요",
        "limit": f"앞 {ui.MODEL_LIMIT}개만 보여요 · 더 좁혀 찾아 주세요" if len(found) >= ui.MODEL_LIMIT else None,
        "note": "‘이미지’가 붙은 모델만 사진을 봐요. " + ("고르면 첫 메시지부터 이 모델로 해요." if ctx.params.get("r") else "고르면 다음 턴부터 바뀌어요."),
    }}


def schedules_page(ctx: UiContext) -> dict:
    """예약 목록(SDUI cc_schedule.schedules): 안내 · 레포별 묶음(r가 있으면 한 묶음, 머리 없이) · 빈 상태. [+]는 상단 바."""
    try:
        rid = int(ctx.params["r"]) if ctx.params.get("r") else None
    except ValueError:
        rid = None
    try:
        items = sched._load(ui._engine(ctx).schedules, rid)
        repos = sched._load(ui._engine(ctx).repos)
    except EngineOff:
        return _off("예약 작업", [ui.TOPIC])
    repo = next((r for r in repos if r["id"] == rid), None)
    new = go("admin.cc/schedule/edit", r=rid)
    names = {r["id"]: r["name"] for r in repos}
    groups: dict[int, list[dict]] = {}
    for sc in items:
        groups.setdefault(sc["repo_id"], []).append(sc)

    def item(sc: dict) -> dict:
        paused = bool(sc.get("paused"))
        timing = "일시정지" if paused else f"다음 {sched.when_label(sc.get('next_at'))}" if sc.get("next_at") else "다음 실행 없음"
        _, last = sched._last_run(sc)
        agent = sched.agent_of(sc) != "claude" and sched.agent_label(sched.agent_of(sc))
        return {"name": sc["name"], "detail": f"{sc['when']} · {timing}\n" + " · ".join(x for x in (agent, sched.preview_line(sc["prompt"], 40)) if x),
                "paused": paused, "last": go(ROUTE, s=last["session_id"]) if last else None, "do": go("admin.cc/schedule", id=sc["id"])}
    empty = None if items else {
        "title": "예약 작업이 없어요" if repos else "예약을 붙일 레포를 먼저 등록해 주세요", "icon": "schedule",
        "button": {"icon": "add", "label": "예약 만들기", "do": new} if repos else {"icon": "add", "label": "레포 추가", "do": repo_add()}}
    return {"v": VIEW_VERSION, "title": "예약 작업", "subtitle": repo and repo["name"] or None, "topics": [ui.TOPIC],
            "actions": [{"icon": "add", "label": "예약 만들기", "do": new}] if repos else [], "empty": empty,
            "schedules": {
                "intro": "정해진 때마다 새 세션을 열어 프롬프트를 돌려요. 그리핀 대화에서 Claude에게 말로 만든 예약도 여기 보여요.",
                "groups": [{"title": None if rid is not None else names.get(repo_id) or f"레포 {repo_id}", "items": [item(sc) for sc in scs]}
                           for repo_id, scs in sorted(groups.items(), key=lambda g: names.get(g[0], ""))],
            }}


def schedule_page(ctx: UiContext) -> dict:
    """한 예약(SDUI cc_schedule.schedule_detail): 일시정지 카드 · 프롬프트 · 주기·다음 실행·에이전트 · [지금 한 번]·[일시정지/재개] · 실행 기록 · [지우기].
    [고치기]는 상단 바(한 번짜리 예약은 없음). 동작(run·pause·delete)은 그 route의 SDUI 액션."""
    try:
        sc = ui._engine(ctx).schedule(sched._sc_id(ctx), 10)
    except EngineOff:
        return _off("예약", [ui.TOPIC])
    except EngineError:
        return {"v": VIEW_VERSION, "title": "예약", "topics": [ui.TOPIC], "empty": {"title": "지운 예약이에요", "icon": "schedule"}}
    once = sc.get("once_at") is not None
    paused = bool(sc["paused"])
    if paused or once:
        nxt = [sc["next_at"]] if once and not paused and sc.get("next_at") else []
    else:
        try:
            nxt = ui._engine(ctx).cron_preview(sc["cron"], sched.PREVIEW_N)["next"]
        except (EngineOff, EngineError):
            nxt = []
    runs = sc.get("runs") or []
    return {"v": VIEW_VERSION, "title": sc["name"], "subtitle": sc.get("repo_name") or None, "topics": [ui.TOPIC],
            "actions": [] if once else [{"icon": "edit", "label": "고치기", "do": go("admin.cc/schedule/edit", id=sc["id"])}],
            "schedule": {
                "paused": "정해진 때가 와도 돌지 않아요. [재개]하면 다음 때부터 돌아요." if paused else None,
                "prompt": sc["prompt"],
                "rows": [
                    {"overline": "주기", "title": sc["when"], "icon": "schedule",
                     "detail": None if once or sc["when"] == sc["cron"] else f"cron {sc['cron']}"},
                    {"overline": "다음 실행", "title": sched.when_label(nxt[0]) if nxt else ("일시정지" if paused else "없음"), "icon": "calendar",
                     "detail": "\n".join(f"그다음 {sched.when_label(t)}" for t in nxt[1:]) or None},
                    {"overline": "에이전트 · 모델", "title": sched.model_label(sc), "icon": "chat", "detail": None},
                ],
                "run": op("run", f"‘{sc['name']}’을(를) 지금 새 세션에서 한 번 돌릴까요? 정해진 실행은 그대로예요."),
                "pause": {"label": "재개" if paused else "일시정지", "icon": "play_arrow" if paused else "pause", "do": op("pause", paused=not paused)},
                "runs_title": f"실행 기록 · {len(runs)}" if runs else "실행 기록",
                "runs": [{"title": r.get("session_title") or f"세션 {r['session_id']}",
                          "detail": f"{sched.when_label(r['at'])} · {'지금 한 번' if r.get('manual') else '정해진 시각'}",
                          "do": go(ROUTE, s=r["session_id"])} for r in runs],
                "runs_empty": None if runs else (sched._last_text(sc) + " · 그때 연 세션은 기록 전이라 링크가 없어요" if sc.get("last_run")
                                                 else "아직 돈 적이 없어요"),
                "delete": op("delete", f"‘{sc['name']}’ 예약을 지울까요? 이미 연 세션은 그대로 남아요."),
            }}


def schedule_edit_page(ctx: UiContext) -> dict:
    """예약 만들기·고치기(SDUI cc_schedule.edit_screen): 레포 칩(만들 때만) · 이름 · 프롬프트 · 언제(프리셋 칩 + 고를 것 + 시각 줄 → 시트) ·
    다음 실행 카드 · 누가(에이전트 칩 + 모델·노력 줄 → 시트) · [저장]. form은 칸 값(처음 채울 값) — 칩을 고르면 앱이 form을 실어
    POST /api/cc/page로 다시 받는다(SDUI 액션 preview와 같다, agent=1이면 모델·노력은 그 에이전트 기본으로). [저장]은 SDUI 액션 save."""
    base = {"v": VIEW_VERSION, "topics": [sched.FORM_TOPIC]}
    sc = None
    if ctx.params.get("id"):
        try:
            sc = ui._engine(ctx).schedule(sched._sc_id(ctx), 1)
        except EngineOff:
            return _off("예약 고치기", [sched.FORM_TOPIC])
        except EngineError:
            return {**base, "title": "예약 고치기", "empty": {"title": "지운 예약이에요", "icon": "schedule"}}
    try:
        repos = sched._load(ui._engine(ctx).repos)
        agents = sched.schedule_agents(ctx)
    except EngineOff:
        return _off("예약 만들기", [sched.FORM_TOPIC])
    if not repos:
        return {**base, "title": "예약 만들기",
                "empty": {"title": "예약을 붙일 레포를 먼저 등록해 주세요", "icon": "folder", "button": {"icon": "add", "label": "레포 추가", "do": repo_add()}}}
    f = sched.form_state(ctx, sc)
    pick = not sc and not ctx.params.get("r")
    if pick and not f["repo"]:
        f["repo"] = str(repos[0]["id"])
    repo = next((r for r in repos if str(r["id"]) == f["repo"]), None)
    kind, h = f["kind"], int(f["hour"])
    hours = kind == "hours"
    a = sched.agent_data(f, agents)
    save = "저장" if sc else "예약 만들기"
    return {**base, "title": "예약 고치기" if sc else "예약 만들기",
            "subtitle": (sc and sc.get("repo_name")) or (repo and ctx.params.get("r") and repo["name"]) or None,
            "actions": [{"icon": "check", "label": save, "do": op("save")}],
            "schedule_edit": {
                "form": {**{k: v for k, v in f.items() if k != "days"}, "ampm": "pm" if h >= 12 else "am", "h12": str(h % 12 or 12)},
                "days_value": f["days"],
                "repos": _choices((str(r["id"]), r["name"]) for r in repos) if pick else None,
                "prompt_placeholder": "매번 아무 맥락 없이 새 세션이 받아요. 완결된 지시로 적어 주세요.",
                "name_placeholder": "예: 아침 보고",
                "kinds": _choices(sched.KINDS),
                "days": _choices(sched.WEEK) if kind == "weekly" else None,
                "dom_note": "29~31일은 그 날이 없는 달에는 건너뛰어요." if kind == "monthly" else None,
                "every_h": _choices((v, f"{v}시간") for v in sched.EVERY_H) if hours else None,
                "every_m": _choices((v, f"{v}분") for v in sched.EVERY_M) if kind == "minutes" else None,
                "time": None if kind not in ("daily", "weekdays", "weekly", "monthly", "hours") else {
                    "label": "매시 몇 분에" if hours else "시각", "value": sched.time_label(f),
                    "minutes": _choices(sched._opts(sched.MINUTES, f["minute"], lambda v: f"{int(v):02d}")),
                    "h12s": None if hours else _choices((v, f"{v}시") for v in sched.H12),
                },
                "cron": {"label": "cron(분 시 일 월 요일)", "placeholder": "0 9 * * 1-5",
                         "note": "이 맥의 시각이에요. 요일 0·7 = 일요일. 다 쓰면 [미리보기]나 Enter."} if kind == "cron" else None,
                "preview": sched.preview_data(ctx, sched.to_cron(f)),
                "agents": _choices(a["agents"]) if a["agents"] else None,
                "model": None if a["none"] else {
                    "label": a["label"], "value": a["value"],
                    "models": _choices(a["models"]) if a["models"] is not None else None, "field": a["model_field"],
                    "efforts": _choices(a["efforts"]) if a["efforts"] is not None else None, "effort_note": a["effort_note"],
                },
                "model_none": a["none"],
                "save": save,
            }}


def session_tickets_page(ctx: UiContext) -> dict:
    """이 대화의 tf 지시(SDUI session_tickets): 답을 기다려요(보고·결정 줄) · 맡긴 지시(대화 화면과 같은 티켓 카드).
    이어 받은 티켓도 맡긴 지시에 함께 — taken은 늘 비어 있다(옛 앱이 읽는 키, LEADER-797).
    누르면 tf 티켓 화면(대화 화면 카드와 같은 길)."""
    sid = ui._sid(ctx)
    topics = [session_topic(sid)]
    summary = ui.tf_session_links(ctx, sid)
    if summary is None:
        return {"v": VIEW_VERSION, "title": "이 대화의 tf 지시", "topics": topics,
                "empty": {"title": "이 대화에서 tf에 맡긴 지시가 없어요", "icon": "send"}}
    node_id = summary["node"]
    waiting = [{"overline": f"{ui.TF_KIND.get('report' if tfcore.is_report(i) else 'decision')} · {i['id']}",
                "title": i.get("title") or i["id"], "do": tf_ticket_do(node_id, i["id"])} for i in summary["waiting"] or []]
    events = [{"ticket": x["root"], "title": x.get("title") or x["root"], "node": node_id} for x in reversed(summary["links"])]
    info = ui.tf_states(ctx, [{"kind": "tf_ticket", "data": d} for d in events], links=False)
    return {"v": VIEW_VERSION, "title": "이 대화의 tf 지시", "topics": [*topics, "tf"], "tickets": {
        "waiting": waiting,
        "sent": [tf_ticket_item(d, info) for d in events],
        "taken": [],
    }}


# 앱이 네이티브로 그리는 작은 화면. 여기 없는 route는 404 — 앱은 SDUI로 그린다.
PAGES = {
    "admin.cc/rename": rename_page,
    "admin.cc/close": close_page,
    "admin.cc/repos": repos_page,
    "admin.cc/menu": menu_page,
    "admin.cc/options": options_page,
    "admin.cc/models": models_page,
    "admin.cc/schedules": schedules_page,
    "admin.cc/schedule": schedule_page,
    "admin.cc/schedule/edit": schedule_edit_page,
    "admin.cc/session/tickets": session_tickets_page,
}


def page_view(ctx: UiContext) -> dict:
    ui._member_only(ctx)  # 가족은 라우터가 nova_guest.PAGES·자기 대화만 들인다
    return PAGES[ctx.route](ctx)


# ── 동작 ──

# 네이티브 화면이 부르는 동작 → SDUI 대화 화면의 같은 액션(같은 검사·같은 갱신 주제). 글·첨부·코멘트는 form으로 넘긴다.
OPS = {"send", "edit", "stop", "send_now", "regen", "stop_job", "answer", "tf_answer", "tf_upload", "tf_summarize", "options", "git", "strict",
       "archive", "reopen", "upload", "tf_delegate"}
# 대화 화면 액션이 아닌 세션 동작(DV-957) — run_op가 직접 한다
OWN_OPS = {"rename", "cancel_waiting", "dismiss", "branch"}
# 응답에 바뀐 상태(head — 상단 바·지금 턴·질문·입력창)를 싣는 동작(DV-1080). 앱은 먼저 바꾼 화면을 이것으로 맞추고 전체를 다시 받지 않는다
STATE_OPS = {"stop", "answer", "dismiss", "options", "git", "strict", "stop_job", "send_now", "cancel_waiting"}
# 그중 입력창 칩(모델·브랜치·strict)을 바꾸는 동작 — 칩도 다시 만든다
TOOL_OPS = {"options", "git", "strict"}


def _form(name: str, args: dict) -> dict:
    """SDUI 액션이 form에서 읽는 값을 args에서 옮긴다(입력 칸이 화면 노드가 아니라 앱 상태라서)."""
    if name in ("send", "edit"):  # cid: 앱이 띄운 말풍선 id — 응답을 잃고 다시 보내도 한 번만, 서버 줄과 말풍선을 맞춘다(LEADER-775)
        return {"msg": args.get("text") or "", ui.FILES: args.get("files") or [], "cid": args.get("cid") or "",
                "ooc": args.get("ooc") or ""}
    if name == "upload":
        return {ui.FILES: [args.get("file")]}
    if name == "answer" and args.get("free"):
        return {f"ask_{args.get('ask')}": args.get("text") or ""}
    if name == "tf_answer":  # files: 답하기 입력창에 붙인 그림·동영상(tf_upload로 맡긴 id, LEADER-920)
        return {f"tfnote_{args.get('ticket')}": args.get("note") or "", ui.TF_FILES: args.get("files") or []}
    if name == "tf_upload":
        return {ui.TF_FILES: [args.get("file")]}
    return {}


def effects_data(effects) -> dict:
    """SDUI 액션이 돌려준 명령 → 앱이 할 일(알림·되돌리기·뒤로·맡긴 파일). render·reload는 뺀다 — 앱이 데이터를 다시 받는다."""
    out: dict[str, Any] = {}
    for e in effects if isinstance(effects, list) else []:
        t = e.get("type")
        if t == "toast":
            out["toast"] = e.get("message")
            if (action := e.get("action")) and (undo := from_command(action.get("command"))):
                out["undo"] = {"label": action.get("label") or "되돌리기", "do": undo}
        elif t == "back":
            out["back"] = True
        elif t == "attached":
            out["file"] = {"file_id": e.get("file_id"), "name": e.get("name")}
    return out


def run_op(ctx: UiContext, name: str) -> dict:
    """동작 하나. 거절은 UiError(라우터가 400으로). STATE_OPS면 응답 state에 바뀐 상태(head, DV-1080) — 엔진에 못 닿으면 state 없음."""
    out = _run_op(ctx, name)
    if name in STATE_OPS:
        if (state := head(ctx, ui._sid(ctx), tools=name in TOOL_OPS)) is not None:
            out["state"] = state
    return out


def _run_op(ctx: UiContext, name: str) -> dict:
    """대기 글 [취소]는 거둔 글을 돌려준다 — 입력창에 되돌리는 것은 앱이 한다."""
    if name == "cancel_waiting":
        ui._member_only(ctx)
        try:
            wid = int(ctx.arg("id"))
        except (TypeError, ValueError):
            raise UiError("잘못된 요청입니다") from None
        item = ui._call(ui._engine(ctx).cancel_waiting, ui._sid(ctx), wid) or {}
        return {"text": item.get("text") or ""}
    if name == "dismiss":  # 답하기 입력창 [X](issue #621) — 질문을 "답하지 않음"으로 닫는다. 앱이 데이터를 다시 받는다
        ui._owner_only(ctx)
        try:
            ask_id = int(ctx.arg("ask"))
        except (TypeError, ValueError):
            raise UiError("잘못된 요청입니다") from None
        ui._call(ui._engine(ctx).dismiss, ask_id)
        return {}
    if name == "rename":  # 제목 바꾸기 [저장](DV-957) — 앱이 목록·대화 제목을 먼저 바꾸고, 엔진이 다듬은 제목(session)으로 맞춘다
        ui._member_only(ctx)
        sid = ui._sid(ctx)
        s = ui._call(ui._engine(ctx).rename, sid, str(ctx.args.get("title") or ""))
        ctx.invalidate(ui.TOPIC, session_topic(sid))
        return {"toast": "제목을 바꿨어요", "session": session_summary(s)}
    if name == "branch":  # 롤플레이 내 말풍선 [⑂ 여기서 갈라 내기](DV-14883) — 새 롤플레이를 만들고 그 대화로(입력창 채우기는 앱이)
        ui._owner_only(ctx)
        try:
            seq = int(ctx.arg("seq"))
        except (TypeError, ValueError):
            raise UiError("잘못된 요청입니다") from None
        r = ui._call(ui._engine(ctx).rp_branch, ui._sid(ctx), seq)
        ctx.invalidate(ROLEPLAY_TOPIC, ui.TOPIC)
        return {"open": go(ROUTE, s=r["session"]["id"]), "session": session_summary(r["session"])}
    if name not in OPS:
        raise UiError("없는 동작입니다")
    ctx.form = _form(name, ctx.args)
    out = effects_data(ACTIONS[(ROUTE, name)](ctx))
    if name == "reopen" and ctx.args.get("from") == "archive":  # 보관함 [다시 시작] — SDUI 보관함처럼 알림 뒤 그 대화로
        out.update(toast="다시 열었어요", open=go(ROUTE, s=ui._sid(ctx)))
    return out
