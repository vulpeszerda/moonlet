"""파일 노바 주간 정리안(집주인 지시 LEADER-1362 3번, 명세 UX-435 · 결정 LEADER-1372: 알림 + 파일 첫 화면 줄, 일요일 10시).

생일·기념일 예약(people/scheduler.py)·아침 알림(morning.py)과 같은 꼴로 서버와 함께 돈다(lifespan에서 시작·끝).
- 정한 요일·시각(기본 일요일 10:00 KST)이 지나면 그날 한 번: 맥미니와 켜진 연결 PC(집주인 기기만)의 다운로드·데스크톱
  바로 아래 항목을 본다(하위 폴더는 폴더 하나로). 서버가 그 시각에 꺼져 있었으면 그날 안에 켜질 때 한 번 돈다.
- AI 한 번: 파일 **이름·크기·날짜·종류만** 보낸다(내용은 읽지 않는다) → 정리안 JSON. 기기·경로는 본 목록에 있는 것만 남긴다. 100건까지.
- 정리할 것이 없으면 정리안도 알림도 없다. 새 정리안이 생기면 앞의 open은 dismissed.
- 집주인 Android에 알림 한 통(누르면 파일 노바 새 대화 + 앱이 "이번 주 정리안 보여 줘"를 대신 보냄 — 엔진은 그 말을 확인 말로 치지 않는다).
실행은 여기서 하지 않는다 — 노바가 정리안을 보이고, 집주인이 직접 친 확인 말(owner_said)로 기존 쓰기 도구(move·trash·mkdir·rename)를 부른다.

이 휴대폰 Download(DV-14463, 명세 UX-435 3번): 예약 때는 서버가 휴대폰을 볼 수 없다. 그래서 Android 앱에서 정리안 대화를 열고
노바가 tidy_plan을 부를 때 한 번, 그 대화를 열어 둔 앱(files_bridge, DV-14047)으로 Download 목록을 받아 AI 한 번 → 같은 정리안에 더한다.
휴대폰에는 휴지통이 없어(앱 AndroidFilesHost no_trash) 휴대폰 줄은 옮기기·새 폴더·이름 바꾸기만. 100건 한도는 정리안 전체에 같이 센다.
휴대폰 줄의 실행은 files_nova가 열린 정리안에 있는 줄과 맞을 때만 앱에 넘긴다(local_planned).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .files import ERRORS, FilesError, check_name, check_path
from .models import FilesTidy, Record, User, UserStatus

log = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")  # 다른 예약(생일·아침 알림)과 같은 시간대
TICK = 120.0
MENU = KIND = "files"
TOPIC = "files"  # 앱 파일 화면이 다시 읽는 ui 주제(files_nova.TOPIC과 같다)
CONF = "files_tidy_conf"  # Record 한 줄 {weekday, hour, last} — 새 설정 화면 없음(노바 도구 tidy_schedule로만 바꾼다)
WEEKDAY, HOUR = 6, 10  # 일요일 오전 10시(UP-419). weekday는 파이썬 꼴(월 0 … 일 6)
DAYS = "월화수목금토일"
ITEMS_MAX = 100
ENTRIES_MAX = 300  # 한 폴더에서 AI에 보내는 항목 수(넘으면 more)
FOLDERS = (("Downloads", "다운로드"), ("Desktop", "데스크톱"))
ACTIONS = ("move", "trash", "mkdir", "rename")
SERVER, SERVER_LABEL = "server", "맥미니"
AUTO_TEXT = "이번 주 정리안 보여 줘"  # 앱이 대신 보내는 첫 말(대화 줄에 보인다 — 확인 말로는 안 친다)
TITLE = "이번 주 정리안"
OFFLINE = "꺼져 있어 이번 주는 못 봤어요"
NEEDS_UPDATE = "그 PC의 Moonlet을 업데이트해야 해요"
LOCAL, PHONE = "local", "이 휴대폰"
PHONE_FOLDER = ("Download", "다운로드")
PHONE_ACTIONS = ("move", "mkdir", "rename")  # 휴대폰에는 휴지통이 없다
PHONE_RULE = "\n- 이 기기(이 휴대폰)에는 휴지통이 없다 — trash는 쓰지 않는다(옮기기·새 폴더·이름 바꾸기만)."

Ask = Callable[[str, str], Any]

SYSTEM = """너는 Moonlet 앱 파일 메뉴의 정리 도우미다. 집주인 기기의 다운로드·데스크톱 폴더 목록을 보고 이번 주 정리안을 만든다.
목록에는 이름·크기·날짜·종류만 있다(파일 내용은 없다). JSON 하나만 답한다(다른 말 없이):
{"items": [{"device": "<목록의 device 그대로>", "path": "<목록의 path 그대로>", "action": "move|trash|mkdir|rename", "to": "…", "reason": "까닭 한 줄"}]}

지킬 것:
- move: to = 옮길 폴더의 전체 경로(같은 기기 홈 아래, 그 기기의 구분자 그대로). home_folders에 있는 흔한 폴더(문서·사진·음악 등)를 먼저 쓴다.
  없는 폴더로 옮기면 그 앞에 mkdir 줄을 둔다(path = 만들 폴더의 전체 경로, 부모 폴더는 있어야 한다).
- trash: 지워도 될 것 같은 것만(설치 파일 · "(1)" 같은 사본 · 오래된 임시 파일). 진짜로 지우지 않고 휴지통으로 간다.
- rename: to = 새 이름만(경로 아님). 이름이 뜻을 알 수 없을 때만.
- 확실하지 않으면 넣지 않는다. 7일 안에 바뀐 것은 건드리지 않는다. 폴더(kind dir)는 통째로만 다룬다(안은 모른다).
- reason은 20자 안팎 한국어(예: "설치 파일", "같은 파일 사본", "회사 문서").
- 100건까지. 정리할 것이 없으면 {"items": []}."""


# ── 설정(요일·시각) ──

def _conf_row(s) -> Record:
    row = s.scalar(select(Record).where(Record.collection == CONF).order_by(Record.id).limit(1))
    if row is None:
        row = Record(collection=CONF, data={"weekday": WEEKDAY, "hour": HOUR, "last": ""})
        s.add(row)
        s.flush()
    return row


def conf(db) -> dict[str, Any]:
    with db.open() as s:
        d = dict(_conf_row(s).data or {})
        s.commit()
    return {"weekday": int(d.get("weekday", WEEKDAY)), "hour": int(d.get("hour", HOUR)), "last": str(d.get("last") or "")}


def _set_conf(db, **changes) -> dict[str, Any]:
    with db.open() as s:
        row = _conf_row(s)
        row.data = {**(row.data or {}), **changes}  # 새 dict를 넣어야 변경이 잡힌다
        s.commit()
        return dict(row.data)


def when_text(weekday: int, hour: int) -> str:
    half = "오전" if hour < 12 else "오후"
    h = hour if hour <= 12 else hour - 12
    return f"매주 {DAYS[weekday]}요일 {half} {h or 12}시"


# ── 살피기(이름·크기·날짜·종류만) ──

def _child(home: str, name: str, sep: str) -> str:
    return home.rstrip(sep) + sep + name


def _day(mtime: Any) -> str | None:
    return datetime.fromtimestamp(mtime / 1000, KST).date().isoformat() if isinstance(mtime, (int, float)) and mtime > 0 else None


def _hidden(e: dict) -> bool:
    from .files_nova import _never_shown
    name = str(e.get("name") or "")
    return bool(e.get("hidden")) or name.startswith(".") or name in ("desktop.ini", "Thumbs.db") or _never_shown(str(e.get("path") or ""))


def owner_targets(app) -> tuple[list[tuple[str, str]], list[str]]:
    """살필 기기 [(target, 이름)]와 못 본 기기 한 줄들. 집주인 기기만(가족 기기 not_owner는 아예 안 본다)."""
    targets, notes = [(SERVER, SERVER_LABEL)], []
    for d in app.state.rc.devices():
        if d["reason"] == "not_owner":
            continue
        name = d.get("alias") or d.get("host") or f"기기 {d['id'][:8]}"
        reason = None if d["reason"] == "files_only" else d["reason"]
        if not d.get("online") or reason == "offline":
            notes.append(f"{name} — {OFFLINE}")
        elif reason is None and "fs_move" not in (d.get("ops") or ()):
            notes.append(f"{name} — {NEEDS_UPDATE}")
        elif reason in ("needs_update", "unsupported"):
            notes.append(f"{name} — {NEEDS_UPDATE}")
        elif reason is not None:
            notes.append(f"{name} — {ERRORS.get(reason, (0, '준비되지 않았어요'))[1]}")
        else:
            targets.append((d["id"], name))
    return targets, notes


async def scan(app, user_id: int) -> tuple[list[dict], list[str]]:
    """→ (기기마다 {device, target, home, sep, home_folders, folders: [{folder, path, entries, more}]}, 못 본 것 한 줄들).
    파일 화면과 같은 길(routers/files.perform — files_log 한 줄, by tidy)로 목록만 읽는다."""
    from .routers.files import perform
    targets, notes = owner_targets(app)
    by = {"by": "tidy"}
    out: list[dict] = []
    for target, name in targets:
        try:
            roots = await perform(app, user_id, target, "roots", dict(by), lambda f: f.roots(), lambda f, d: f.roots(d))
            home, sep = str(roots.get("home") or ""), str(roots.get("sep") or "/")
            if not home:
                continue
            listed = await perform(app, user_id, target, "list", {"path": home, **by},
                                   lambda f: f.list(home), lambda f, d: f.list(d, home))
        except FilesError as e:
            notes.append(f"{name} — {NEEDS_UPDATE if e.code in ('needs_update', 'unsupported') else OFFLINE if e.code == 'offline' else e.detail}")
            continue
        home_dirs = [e for e in listed.get("entries") or [] if e.get("kind") == "dir" and not _hidden(e)]
        dev = {"device": name, "target": target, "home": home, "sep": sep, "home_folders": [str(e.get("name")) for e in home_dirs][:100],
               "folders": []}
        names = {str(e.get("name")) for e in home_dirs}
        for dir_name, label in FOLDERS:
            if dir_name not in names:
                continue
            path = _child(home, dir_name, sep)
            try:
                r = await perform(app, user_id, target, "list", {"path": path, **by}, lambda f, p=path: f.list(p), lambda f, d, p=path: f.list(d, p))
            except FilesError as e:
                notes.append(f"{name} · {label} — {e.detail}")
                continue
            entries = [e for e in r.get("entries") or [] if not _hidden(e) and e.get("path")]
            dev["folders"].append({"folder": label, "path": path, "more": max(0, len(entries) - ENTRIES_MAX),
                                   "entries": [{"name": e.get("name"), "path": e.get("path"), "kind": e.get("kind"),
                                                "size": e.get("size") if e.get("kind") != "dir" else None, "modified": _day(e.get("mtime"))}
                                               for e in entries[:ENTRIES_MAX]]})
        if dev["folders"]:
            out.append(dev)
    return out, notes


def prompt(scanned: list[dict], now: datetime) -> str:
    """AI에 가는 글 — 이름·크기·날짜·종류만(target·내용 없음)."""
    devices = [{"device": d["device"], "home": d["home"], "sep": d["sep"], "home_folders": d["home_folders"],
                "folders": [{"folder": f["folder"], "path": f["path"], "entries": f["entries"], **({"more": f["more"]} if f["more"] else {})}
                            for f in d["folders"]]} for d in scanned]
    return json.dumps({"today": now.date().isoformat(), "devices": devices}, ensure_ascii=False)


def _under(path: str, home: str, sep: str) -> bool:
    return path.startswith(home.rstrip(sep) + sep)


def parse(answer: Any, scanned: list[dict]) -> tuple[list[dict], int]:
    """AI 답 → 검사한 줄(본 목록에 있는 기기·경로만, 한 경로에 한 줄, 새 폴더 줄 먼저)과 100건을 넘어 뺀 수."""
    raw = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(raw, list):
        raise ValueError("AI 답의 꼴이 틀림")
    by_name = {d["device"]: d for d in scanned}
    seen = {d["device"]: {e["path"] for f in d["folders"] for e in f["entries"]} for d in scanned}
    used: set[tuple[str, str]] = set()
    made: list[dict] = []
    rest: list[dict] = []
    for it in raw:
        if not isinstance(it, dict):
            continue
        dev = by_name.get(str(it.get("device") or ""))
        action, path, to = it.get("action"), it.get("path"), it.get("to")
        if dev is None or action not in ACTIONS or not isinstance(path, str):
            continue
        sep, home = dev["sep"], dev["home"]
        try:
            check_path(path)
            if action == "mkdir":
                if not _under(path, home, sep) or path in seen[dev["device"]]:
                    continue
                to = None
            else:
                if path not in seen[dev["device"]]:
                    continue
                if action == "move":
                    if not isinstance(to, str) or not _under(check_path(to), home, sep) or to.rstrip(sep) == path.rsplit(sep, 1)[0]:
                        continue
                elif action == "rename":
                    to = check_name(to)
                else:
                    to = None
        except FilesError:
            continue
        if (dev["device"], path) in used:
            continue
        used.add((dev["device"], path))
        row = {"device": dev["device"], "target": dev["target"], "path": path, "action": action,
               **({"to": to} if to else {}), "reason": " ".join(str(it.get("reason") or "").split())[:80]}
        (made if action == "mkdir" else rest).append(row)
    items = made + rest
    return items[:ITEMS_MAX], max(0, len(items) - ITEMS_MAX)


def _leaf(path: str) -> str:
    return re.split(r"[\\/]", path.rstrip("/\\"))[-1] or path


def _ro(word: str) -> str:
    """'문서로' · '사진으로' — 받침(ㄹ 빼고)이 있으면 '으로'."""
    last = word[-1:] if word else ""
    if "가" <= last <= "힣":
        jong = (ord(last) - 0xAC00) % 28
        return word + ("으로" if jong not in (0, 8) else "로")
    return word + "로"


# 홈 아래 흔한 폴더의 보이는 이름(맥 Finder·Windows 탐색기가 한국어로 보이는 것과 같게 — 명세 예 "문서로 옮기기")
KNOWN_FOLDERS = {"documents": "문서", "pictures": "사진", "music": "음악", "movies": "동영상", "videos": "동영상",
                 "desktop": "데스크톱", "downloads": "다운로드"}


def folder_name(path: str) -> str:
    leaf = _leaf(path)
    return KNOWN_FOLDERS.get(leaf.lower(), leaf)


def group_label(item: dict) -> str:
    a = item["action"]
    if a == "move":
        return f"{_ro(folder_name(item['to']))} 옮기기"
    return {"trash": "휴지통", "rename": "이름 바꾸기", "mkdir": "새 폴더"}[a]


def summary(items: list[dict]) -> str:
    """'23건 — 문서로 옮기기 18 · 휴지통 5'(새 폴더 줄은 세지 않는다 — 옮기기의 준비라서)."""
    real = [i for i in items if i["action"] != "mkdir"]
    groups = Counter(group_label(i) for i in real)
    text = f"{len(real)}건 — " + " · ".join(f"{k} {n}" for k, n in groups.most_common())
    return text[:200]


def link_params(tidy_id: int) -> dict[str, str]:
    """알림·첫 화면 줄이 여는 곳 = 파일 메뉴 스택의 노바 새 대화(앱 novaParams + 숨은 꼬리표 ctx + 앱이 대신 보낼 말 auto).
    앱 files/FilesTidy.kt tidyNovaParams와 같은 꼴이다."""
    return {"scope": "nova", "target": MENU, "ctx": tag(tidy_id), "auto": AUTO_TEXT}


def tag(tidy_id: int) -> str:
    return f"정리안 id: {tidy_id}"


# ── 저장 ──

def save(db, user_id: int, items: list[dict], notes: list[str], more: int) -> FilesTidy:
    with db.open() as s:
        for old in s.scalars(select(FilesTidy).where(FilesTidy.user_id == user_id, FilesTidy.state == "open")):
            old.state = "dismissed"
        row = FilesTidy(user_id=user_id, items_json={"items": items, "notes": notes, "more": more}, summary=summary(items), state="open")
        s.add(row)
        s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def open_brief(db, user_id: int) -> dict | None:
    """파일 첫 화면 줄: 열린 정리안 {id, count, summary} 또는 None."""
    with db.open() as s:
        row = s.scalar(select(FilesTidy).where(FilesTidy.user_id == user_id, FilesTidy.state == "open").order_by(FilesTidy.id.desc()).limit(1))
        if row is None:
            return None
        items = (row.items_json or {}).get("items") or []
        return {"id": row.id, "count": sum(1 for i in items if i.get("action") != "mkdir"), "summary": row.summary}


# ── 노바 도구(files_nova.run이 넘긴다 — 엔진이 대상·확인 말을 봤다) ──

TOOL_OPS = ("tidy_plan", "tidy_close", "tidy_schedule")


def _plan(row: FilesTidy) -> dict:
    data = row.items_json or {}
    items = [{"n": n, **i, "name": _leaf(i["path"]), "group": group_label(i)} for n, i in enumerate(data.get("items") or [], 1)]
    made = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)  # SQLite는 시간대 없이(UTC) 돌려준다
    out = {"ok": True, "id": row.id, "state": row.state, "made": made.astimezone(KST).date().isoformat(), "summary": row.summary,
           "items": items, "notes": data.get("notes") or []}
    if data.get("more"):
        out["more"] = f"나머지 {data['more']}건은 다음 주에"
    if row.state != "open":
        out["note"] = "이미 끝난 정리안이다(" + ("실행함" if row.state == "done" else "넘김") + ") — 그렇게 말하고 실행하지 마라"
    return out


def tool(db, user_id: int, op: str, args: dict[str, Any]) -> dict:
    if op == "tidy_plan":
        with db.open() as s:
            q = select(FilesTidy).where(FilesTidy.user_id == user_id)
            tid = args.get("id")
            if tid not in (None, ""):
                try:
                    q = q.where(FilesTidy.id == int(tid))
                except (TypeError, ValueError):
                    return {"ok": False, "error": "id는 정리안 번호다"}
            else:
                q = q.where(FilesTidy.state == "open")
            row = s.scalar(q.order_by(FilesTidy.id.desc()).limit(1))
            if row is None:
                return {"ok": True, "none": True, "message": "열린 정리안이 없어요"}
            return _plan(row)
    if op == "tidy_close":
        state = args.get("state")
        if state not in ("done", "dismissed"):
            return {"ok": False, "error": "state는 done(실행함) · dismissed(이번 주는 됐어)다"}
        with db.open() as s:
            try:
                row = s.get(FilesTidy, int(args.get("id")))
            except (TypeError, ValueError):
                row = None
            if row is None or row.user_id != user_id:
                return {"ok": False, "error": "그런 정리안이 없다"}
            row.state = state
            s.commit()
            return {"ok": True, "id": row.id, "state": state}
    if op == "tidy_schedule":
        try:
            weekday, hour = int(args.get("weekday")), int(args.get("hour"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "weekday(0 월 … 6 일)·hour(0~23)는 숫자다"}
        if not (0 <= weekday <= 6 and 0 <= hour <= 23):
            return {"ok": False, "error": "weekday는 0(월)~6(일), hour는 0~23이다"}
        _set_conf(db, weekday=weekday, hour=hour)
        return {"ok": True, "weekday": weekday, "hour": hour, "when": when_text(weekday, hour)}
    return {"ok": False, "error": "모르는 op"}


# ── 이 휴대폰 Download(정리안 대화를 연 Android 앱이 읽어 넘긴다) ──

async def phone_scan(app, user_id: int, session: int | None) -> dict | None:
    """그 대화를 연 휴대폰의 Download 목록(scan의 기기 한 줄 꼴). Download가 없거나 비었으면 None. 읽기 실패는 FilesError."""
    from .files_nova import _local_logged
    bridge = app.state.files_bridge
    by = {"by": "tidy"}
    roots = await _local_logged(app, user_id, "roots", {"path": "", **by}, lambda: bridge.call(session, "roots", {}))
    home, sep = str(roots.get("home") or ""), str(roots.get("sep") or "/")
    if not home:
        return None
    listed = await _local_logged(app, user_id, "list", {"path": home, **by}, lambda: bridge.call(session, "list", {"path": home}))
    home_dirs = [e for e in listed.get("entries") or [] if e.get("kind") == "dir" and not _hidden(e)]
    if PHONE_FOLDER[0] not in {str(e.get("name")) for e in home_dirs}:
        return None
    path = _child(home, PHONE_FOLDER[0], sep)
    r = await _local_logged(app, user_id, "list", {"path": path, **by}, lambda: bridge.call(session, "list", {"path": path}))
    entries = [e for e in r.get("entries") or [] if not _hidden(e) and e.get("path")]
    if not entries:
        return None
    return {"device": PHONE, "target": LOCAL, "home": home, "sep": sep, "home_folders": [str(e.get("name")) for e in home_dirs][:100],
            "folders": [{"folder": PHONE_FOLDER[1], "path": path, "more": max(0, len(entries) - ENTRIES_MAX),
                         "entries": [{"name": e.get("name"), "path": e.get("path"), "kind": e.get("kind"),
                                      "size": e.get("size") if e.get("kind") != "dir" else None, "modified": _day(e.get("mtime"))}
                                     for e in entries[:ENTRIES_MAX]]}]}


def _add_phone(db, tidy_id: int, items: list[dict], more: int) -> None:
    """휴대폰 줄을 정리안에 더한다(100건 한도는 전체에 같이 — 넘친 것은 more). 한 정리안에 한 번만."""
    with db.open() as s:
        row = s.get(FilesTidy, tidy_id)
        data = dict(row.items_json or {})
        have = list(data.get("items") or [])
        room = max(0, ITEMS_MAX - len(have))
        data["items"] = have + items[:room]
        data["more"] = int(data.get("more") or 0) + more + max(0, len(items) - room)
        data["phone"] = True
        row.items_json = data
        row.summary = summary(data["items"])
        s.commit()


async def add_phone(app, user_id: int, tidy_id: int, session: int | None, now: datetime | None = None) -> str | None:
    """열린 정리안에 이 휴대폰 Download 줄을 한 번 더한다. 이번에는 못 본 까닭 한 줄(저장하지 않고 이번 답에만) 또는 None."""
    with app.state.db.open() as s:
        row = s.get(FilesTidy, tidy_id)
        if row is None or row.state != "open" or (row.items_json or {}).get("phone"):
            return None
    conn = app.state.files_bridge.device_for(session)
    # 이 대화를 열어 둔 Android 앱이 없으면 말없이 넘긴다(표시하지 않아 다음 tidy_plan 때 다시 본다).
    # iOS·웹은 이 기기 파일 길이 없어 알리지 않고, 데스크톱(이 PC)은 연결 PC로 이미 본다 — 거기에 "휴대폰을 열어 두라"고 하면 틀린 말이다
    if conn is None or getattr(conn, "platform", "") != "android":
        return None
    try:
        dev = await phone_scan(app, user_id, session)
    except FilesError as e:
        return f"{PHONE} · {PHONE_FOLDER[1]} — {e.detail}"
    items, more = [], 0
    if dev is not None:
        now = (now or datetime.now(KST)).astimezone(KST)
        try:
            answer = await asyncio.to_thread(app.state.files_tidy.ask(), SYSTEM + PHONE_RULE, prompt([dev], now))
            items, more = parse(answer, [dev])
        except Exception as e:  # 한도·시간 초과·꼴 — 이번 답에만 말하고 다음에 다시
            log.warning("정리안 휴대폰: AI가 만들지 못함 %s: %s", type(e).__name__, str(e)[:200])
            return f"{PHONE} · {PHONE_FOLDER[1]} — 정리안을 만들지 못했어요"
        items = [i for i in items if i["action"] in PHONE_ACTIONS]
    await asyncio.to_thread(_add_phone, app.state.db, tidy_id, items, more)
    return None


async def plan(app, user_id: int, args: dict[str, Any], session: int | None) -> dict:
    """노바 도구 tidy_plan — 열린 정리안이면 이 휴대폰 Download를 (한 번) 더해 보인다."""
    got = await asyncio.to_thread(tool, app.state.db, user_id, "tidy_plan", args)
    if not got.get("ok") or got.get("none") or got.get("state") != "open":
        return got
    note = await add_phone(app, user_id, got["id"], session)
    got = await asyncio.to_thread(tool, app.state.db, user_id, "tidy_plan", {"id": got["id"]})
    if note:
        got["notes"] = [*got["notes"], note]
    return got


def local_planned(db, user_id: int, op: str, args: dict[str, Any]) -> bool:
    """이 휴대폰(local) 쓰기가 열린 정리안의 휴대폰 줄 그대로인가(그 밖의 local 쓰기는 여전히 안 된다)."""
    with db.open() as s:
        row = s.scalar(select(FilesTidy).where(FilesTidy.user_id == user_id, FilesTidy.state == "open").order_by(FilesTidy.id.desc()).limit(1))
        rows = [i for i in ((row.items_json or {}).get("items") or []) if i.get("target") == LOCAL] if row else []
    planned = {(i["action"], i["path"], i.get("to")) for i in rows}
    if op == "mkdir":
        return ("mkdir", args.get("path"), None) in planned
    if op == "rename":
        return ("rename", args.get("path"), args.get("name")) in planned
    if op == "move":
        paths = args.get("paths")
        to = str(args.get("to_dir") or "")
        return isinstance(paths, list) and bool(paths) and all(
            any(a == "move" and p == q and str(t or "").rstrip("/") == to.rstrip("/") for a, q, t in planned) for p in paths)
    return False


# ── 예약 ──

def default_ask(settings) -> Ask:
    """노바 기본 백엔드(claude, nova_packs.MODEL)로 도구 없는 한 번 — 생일·주식 위임과 같은 호출."""
    from .nova_packs import MODEL
    from .stock.mandate_runner import claude_ask
    return claude_ask(settings, MODEL)


class TidyScheduler:
    """서버와 함께 도는 주간 정리안. 살피기는 이벤트 루프(perform이 async), AI는 스레드에서."""

    def __init__(self, app, db, messenger, ask: Ask | None = None, settings=None):
        self.app, self.db, self.messenger, self._ask, self.settings = app, db, messenger, ask, settings
        self._task: asyncio.Task | None = None

    def ask(self) -> Ask:
        if self._ask is None:
            self._ask = default_ask(self.settings)
        return self._ask

    def owner(self) -> int | None:
        with self.db.open() as s:
            return s.scalar(select(User.id).where(User.is_owner.is_(True), User.status == UserStatus.ACTIVE).order_by(User.id).limit(1))

    async def tick(self, now: datetime | None = None) -> int | None:
        """정한 요일 정한 시각이 지났고 그날 아직 안 돌았으면 한 번. 돌기 전에 그날을 적는다 — 실패해도 그날은 다시 안 돈다."""
        now = (now or datetime.now(KST)).astimezone(KST)
        c = conf(self.db)
        if now.weekday() != c["weekday"] or now.hour < c["hour"] or c["last"] == now.date().isoformat():
            return None
        owner = self.owner()
        if owner is None:
            return None
        _set_conf(self.db, last=now.date().isoformat())
        return await self.run(owner, now)

    async def run(self, user_id: int, now: datetime | None = None, notify: bool = True) -> int | None:
        """정리안 하나를 만든다(손으로 돌릴 때도 이것). → 정리안 id, 정리할 것이 없거나 AI가 실패하면 None(알림 없음)."""
        now = (now or datetime.now(KST)).astimezone(KST)
        scanned, notes = await scan(self.app, user_id)
        if not scanned:
            log.info("정리안: 살필 폴더가 없음(못 본 기기 %d)", len(notes))
            return None
        try:
            answer = await asyncio.to_thread(self.ask(), SYSTEM, prompt(scanned, now))
            items, more = parse(answer, scanned)
        except Exception as e:  # 한도·시간 초과·꼴
            log.warning("정리안: AI가 만들지 못함 %s: %s", type(e).__name__, str(e)[:200])
            return None
        if not any(i["action"] != "mkdir" for i in items):
            log.info("정리안: 정리할 것이 없음(폴더 %d)", sum(len(d["folders"]) for d in scanned))
            return None
        row = save(self.db, user_id, items, notes, more)
        log.info("정리안 %s: %d줄(넘친 %d) · 못 본 기기 %d", row.id, len(items), more, len(notes))
        if notify and self.messenger is not None:
            try:
                self.messenger.send(user_id, TITLE, row.summary, kind=KIND, platforms={"android"},
                                    link={"menu": MENU, "route": "chat/new", "params": json.dumps(link_params(row.id), ensure_ascii=False)})
            except Exception:
                log.exception("정리안: 알림을 보내지 못함")
        hub = getattr(getattr(self.app, "state", None), "hub", None)
        if hub is not None:
            try:
                await hub.broadcast({"type": "ui", "topics": [TOPIC]}, user_ids={user_id})
            except Exception as e:
                log.warning("정리안: 갱신 알림을 보내지 못함 %s", type(e).__name__)
        return row.id

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("정리안: 예약 한 바퀴가 멈춤")
            await asyncio.sleep(TICK)
