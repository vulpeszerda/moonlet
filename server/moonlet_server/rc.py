"""원격 조종: 맥미니의 AI(CLI moonlet-rc)가 Windows PC의 Moonlet 데스크톱 앱을 웹소켓으로 조종한다.

  기기 → 서버: {"type":"rc_state","enabled","until","host","screen":{w,h,…},"rc_version","ops":[…]}  (ready 뒤, 바뀔 때마다)
               ops는 rc_version 2부터 — 기기가 아는 명령. 없으면 1차 명령(V1_OPS)만 안다.
               {"type":"rc_result","id","ok","data"|"error":{"code","message"}}
  서버 → 기기: {"type":"rc","id","op","args","timeout_ms"}
               {"type":"rc_off","reason"}  (기기가 허용 스위치를 끈다)
명령은 줄 세우지 않고(기기가 꺼져 있으면 바로 실패), 결과가 안 오면 다시 보내지 않고 "모름"으로 돌려준다.
batch(여러 명령 + wait)는 서버가 풀어 하나씩 보낸다 — 기기는 batch를 모른다. 단계마다 기록한다.
powershell(사람 결정 UP-94 — UP-68을 뒤집음)은 기기가 명령 문자열을 PowerShell로 돌려 종료 코드·출력을 돌려준다.
  기록에는 명령 원문·종료 코드와 출력 앞부분만 남긴다. 명령마다 휴대폰 승인은 없다 — 허용 스위치·'조종 중' 띠·기록이 지킨다.
조종 API는 rc_local.py의 로컬 포트에만 있다. 모든 명령은 Record `rc_log`에 남긴다(비밀 입력은 가림).
"""

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from .config import Settings
from .db import Database
from . import wake
from .models import Device, FileDeviceName, FileDeviceWake, Record, User
from .realtime import Connection, ConnectionHub
from .ui import store

log = logging.getLogger(__name__)

LOG_COLLECTION = "rc_log"
LOG_KEEP = 5000
TYPE_MAX = 2000
TYPE_LOG_CHARS = 200
# 스크린샷 프레임 한도. 기기는 PNG가 1.5MB를 넘으면 JPEG로 바꿔 보낸다(uvicorn 웹소켓 기본 한도 16MB 아래).
RESULT_MAX_BYTES = 4 * 1024 * 1024

V1_OPS = ("shot", "move", "click", "scroll", "type", "key")
# 기기로 가는 명령. drag부터는 rc_version 2 앱만 안다.
DEVICE_OPS = (*V1_OPS, "drag", "info", "windows", "focus", "copy", "powershell")
OPS = (*DEVICE_OPS, "batch")
# 파일 탐색기(files, 설계 AR-51 3절)의 기기 명령 — rc_version 4 앱만 안다. 파일 화면(files_remote.py)만 rc.call로 부른다.
# OPS에 넣지 않아 AI 로컬 창구(rc_local /rc/do → run → validate)는 bad_op로 거절한다. 기록은 rc_log가 아니라 files_log.
# fs_search(모든 기기에서 찾기, UX-434 4번)는 그 뒤 앱만 안다 — 옛 앱은 needs_update로 돌아온다.
# fs_move(같은 기기 안 다른 폴더로)는 파일 노바 쓰기(LEADER-1361 3번)부터 — 모르는 옛 앱은 needs_update
# fs_read(바이트 범위 읽기 — 파일 노바가 파일·zip 속을 읽는다, LEADER-1360)도 그 뒤 앱만 안다
# fs_usage·fs_scan(저장 공간 분석, 파일 메뉴 개선 10번)도 그 뒤 앱만 안다 — 옛 앱은 needs_update
# fs_restore(휴지통에서 원래 자리로, LEADER-1361 9번)도 그 뒤 앱만 — 그 앱의 fs_trash는 items(휴지통 안 경로)를 함께 돌려준다
FS_OPS = ("fs_roots", "fs_list", "fs_stat", "fs_preview", "fs_mkdir", "fs_rename", "fs_trash", "fs_send", "fs_recv", "fs_search", "fs_move",
          "fs_read", "fs_usage", "fs_scan", "fs_restore")
# 나머지 10초. fs_search는 기기가 10초까지 찾고 답할 여유를 더한다. fs_scan은 기기가 60초까지 훑는다.
FS_TIMEOUTS = {"fs_list": 15.0, "fs_preview": 15.0, "fs_trash": 30.0, "fs_search": 15.0, "fs_read": 20.0, "fs_scan": 70.0}
FS_SCAN_MS = 60_000
FS_PATHS_MAX = 100
FS_READ_MAX = 1024 * 1024  # fs_read 한 번에 받는 양(base64로 1.4MB — 결과 한도 4MB 아래)
# 기록에 남길 요청 출처(#834). 부른 쪽(scripts/moonlet-rc)이 자기 env·PID에서 채운다 — actor(표시 이름)와 따로.
# 그리핀 턴이면 세션 엔진이 넣어 준 MOONLET_CC_SESSION·MOONLET_CC_TURN이 들어온다. 정한 칸만, 짧게 남긴다.
ORIGIN_KEYS = ("cc_session", "cc_turn", "pid", "ppid", "cwd")
ORIGIN_VALUE_MAX = 200


def clean_origin(origin: Any) -> dict[str, str]:
    if not isinstance(origin, dict):
        return {}
    return {k: str(origin[k])[:ORIGIN_VALUE_MAX] for k in ORIGIN_KEYS if origin.get(k) not in (None, "")}


BUTTONS = ("left", "right", "middle")
MODS = ("ctrl", "shift", "alt", "win")
BATCH_MAX = 50
WAIT_MAX_MS = 10_000
BATCH_WAIT_MAX_MS = 30_000
PS_COMMAND_MAX = 8000
PS_TIMEOUT_DEFAULT = 60
PS_TIMEOUT_MAX = 600
PS_LOG_CHARS = 300


class RcError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def _parse_until(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def state_enabled(state: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """마지막 rc_state가 허용이고 기한이 안 지났나. 기한(until)이 없으면 사람이 끌 때까지."""
    if not state or state.get("enabled") is not True:
        return False
    until = _parse_until(state.get("until"))
    if state.get("until") and until is None:
        return False
    return until is None or until > (now or datetime.now(UTC))


def validate(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """op·args를 확인해 기기에 보낼 형태로. 틀리면 RcError(400)."""

    def need_int(key: str, low: int = -100_000, high: int = 100_000) -> int:
        value = args.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise RcError(400, "bad_args", f"{key}는 정수여야 합니다")
        return value

    match op:
        case "shot":
            out: dict[str, Any] = {}
            if (region := args.get("region")) is not None:
                if not isinstance(region, dict):
                    raise RcError(400, "bad_args", "region은 {x,y,w,h}입니다")
                out["region"] = {k: need_int_in(region, k) for k in ("x", "y", "w", "h")}
                if out["region"]["w"] <= 0 or out["region"]["h"] <= 0:
                    raise RcError(400, "bad_args", "region의 w·h는 1 이상입니다")
            if args.get("cursor"):
                out["cursor"] = True
            return out
        case "move":
            return {"x": need_int("x"), "y": need_int("y")}
        case "click":
            button = args.get("button", "left")
            count = args.get("count", 1)
            if button not in BUTTONS or isinstance(count, bool) or count not in (1, 2, 3):
                raise RcError(400, "bad_args", "button은 left|right|middle, count는 1|2|3입니다")
            out = {"x": need_int("x"), "y": need_int("y"), "button": button, "count": count}
            mods = args.get("mods") or []
            if not isinstance(mods, list) or any(m not in MODS for m in mods) or len(set(mods)) != len(mods):
                raise RcError(400, "bad_args", f"mods는 {'|'.join(MODS)} 목록입니다")
            if mods:
                out["mods"] = mods
            return out
        case "drag":
            button = args.get("button", "left")
            if button not in BUTTONS:
                raise RcError(400, "bad_args", "button은 left|right|middle입니다")
            return {"x": need_int("x"), "y": need_int("y"), "x2": need_int("x2"), "y2": need_int("y2"), "button": button}
        case "scroll":
            out = {"x": need_int("x"), "y": need_int("y"), "dy": need_int("dy", -100, 100) if "dy" in args or "dx" not in args else 0}
            if args.get("dx"):
                out["dx"] = need_int("dx", -100, 100)
            return out
        case "type":
            value = args.get("text")
            if not isinstance(value, str) or not value or len(value) > TYPE_MAX:
                raise RcError(400, "bad_args", f"text는 1~{TYPE_MAX}자입니다")
            return {"text": value}
        case "key":
            combo = args.get("combo")
            if not isinstance(combo, str) or not combo.strip() or len(combo) > 64:
                raise RcError(400, "bad_args", "combo가 필요합니다(예: ctrl+l)")
            out = {"combo": combo.strip().lower()}
            if args.get("hold_ms"):
                out["hold_ms"] = need_int("hold_ms", 0, 5000)
            return out
        case "info" | "windows" | "copy":
            return {}
        case "focus":
            return {"id": need_int("id", 1, 2**63 - 1)}
        case "powershell":
            command = args.get("command")
            if not isinstance(command, str) or not command.strip() or len(command) > PS_COMMAND_MAX:
                raise RcError(400, "bad_args", f"command는 1~{PS_COMMAND_MAX}자입니다")
            timeout_s = need_int("timeout_s", 1, PS_TIMEOUT_MAX) if "timeout_s" in args else PS_TIMEOUT_DEFAULT
            return {"command": command, "timeout_s": timeout_s}
    raise RcError(400, "bad_op", f"모르는 명령입니다: {op} (가능: {', '.join(OPS)})")


def validate_fs(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """파일 명령의 args 확인. 경로는 1~4096자 문자열, paths는 1~100개."""

    def need_path(key: str) -> str:
        value = args.get(key)
        if not isinstance(value, str) or not 1 <= len(value) <= 4096 or "\0" in value:
            raise RcError(400, "bad_args", f"{key}는 1~4096자 경로입니다")
        return value

    def need_str(key: str, high: int = 512) -> str:
        value = args.get(key)
        if not isinstance(value, str) or not 1 <= len(value) <= high:
            raise RcError(400, "bad_args", f"{key}가 필요합니다")
        return value

    match op:
        case "fs_roots":
            return {}
        case "fs_list":
            return {"path": need_path("path"), "max": 5000}
        case "fs_stat" | "fs_mkdir":
            return {"path": need_path("path")}
        case "fs_preview":
            kind = args.get("kind")
            if kind not in ("text", "thumb", "page", "pages"):
                raise RcError(400, "bad_args", "kind는 text|thumb|page|pages입니다")
            if kind == "page":  # PDF n쪽 큰 그림(LEADER-1361 6번)
                n = args.get("n")
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 100_000:
                    raise RcError(400, "bad_args", "n은 1부터의 쪽 번호입니다")
                return {"path": need_path("path"), "kind": kind, "n": n, "max_side": 1600}
            side = args.get("max_side", 320)  # 파일 노바 그림 읽기는 1024(LEADER-1360), 파일 화면은 320
            if isinstance(side, bool) or not isinstance(side, int) or not 16 <= side <= 1024:
                raise RcError(400, "bad_args", "max_side는 16~1024입니다")
            return {"path": need_path("path"), "kind": kind, "max_bytes": 65536, "max_side": side}
        case "fs_read":
            offset, length = args.get("offset"), args.get("length")
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                raise RcError(400, "bad_args", "offset은 0 이상 정수입니다")
            if isinstance(length, bool) or not isinstance(length, int) or not 1 <= length <= FS_READ_MAX:
                raise RcError(400, "bad_args", f"length는 1~{FS_READ_MAX}입니다")
            return {"path": need_path("path"), "offset": offset, "length": length}
        case "fs_rename":
            return {"path": need_path("path"), "name": need_str("name", 255)}
        case "fs_search":
            return {"q": need_str("q", 100), "max": 50, "timeout_ms": 10_000}
        case "fs_move":
            return {"path": need_path("path"), "to_dir": need_path("to_dir")}
        case "fs_usage":
            return {}
        case "fs_scan":
            if args.get("kind") not in ("large", "dup"):
                raise RcError(400, "bad_args", "kind는 large|dup입니다")
            out = {"kind": args["kind"], "timeout_ms": FS_SCAN_MS}
            if args.get("path") is not None:
                out["path"] = need_path("path")
            return out
        case "fs_restore":
            return {"trash_path": need_path("trash_path"), "path": need_path("path")}
        case "fs_trash":
            paths = args.get("paths")
            if not isinstance(paths, list) or not 1 <= len(paths) <= FS_PATHS_MAX \
                    or any(not isinstance(p, str) or not 1 <= len(p) <= 4096 for p in paths):
                raise RcError(400, "bad_args", f"paths는 1~{FS_PATHS_MAX}개 경로입니다")
            return {"paths": paths}
        case "fs_send":
            return {"path": need_path("path"), "xfer": need_str("xfer"), "token": need_str("token"), "url": need_str("url")}
        case "fs_recv":
            size = args.get("size")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise RcError(400, "bad_args", "size는 0 이상 정수입니다")
            if args.get("on_conflict") not in ("fail", "rename", "replace"):
                raise RcError(400, "bad_args", "on_conflict는 fail|rename|replace입니다")
            return {"path": need_path("path"), "xfer": need_str("xfer"), "token": need_str("token"), "url": need_str("url"),
                    "size": size, "on_conflict": args["on_conflict"]}
    raise RcError(400, "bad_op", f"모르는 파일 명령입니다: {op}")


def validate_batch(args: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """batch의 steps를 모두 미리 확인한다. 하나라도 틀리면 아무것도 보내지 않는다. shot·batch는 넣을 수 없다."""
    steps = args.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= BATCH_MAX:
        raise RcError(400, "bad_args", f"steps는 1~{BATCH_MAX}개 목록입니다")
    out: list[tuple[str, dict[str, Any]]] = []
    waited = 0
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("op"), str):
            raise RcError(400, "bad_args", f"{i}번째 단계는 {{op, args}}입니다")
        op, step_args = step["op"], step.get("args") or {}
        if not isinstance(step_args, dict):
            raise RcError(400, "bad_args", f"{i}번째 단계의 args는 객체입니다")
        if op == "wait":
            ms = step_args.get("ms")
            if isinstance(ms, bool) or not isinstance(ms, int) or not 0 <= ms <= WAIT_MAX_MS:
                raise RcError(400, "bad_args", f"{i}번째 wait의 ms는 0~{WAIT_MAX_MS}입니다")
            waited += ms
            out.append((op, {"ms": ms}))
            continue
        if op in ("shot", "batch"):
            raise RcError(400, "bad_args", f"batch에는 {op}를 넣을 수 없습니다 — 끝난 뒤 따로 shot")
        try:
            out.append((op, validate(op, step_args)))
        except RcError as e:
            raise RcError(400, e.code, f"{i}번째 단계: {e.detail}") from None
    if waited > BATCH_WAIT_MAX_MS:
        raise RcError(400, "bad_args", f"wait 합계는 {BATCH_WAIT_MAX_MS}ms 이하입니다")
    return out


def need_int_in(region: dict[str, Any], key: str) -> int:
    value = region.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not -100_000 <= value <= 100_000:
        raise RcError(400, "bad_args", f"region.{key}는 정수여야 합니다")
    return value


def masked_args(op: str, args: dict[str, Any], secret: bool) -> dict[str, Any]:
    """기록용 args. type 글자는 앞 200자만, secret이면 글자 수만."""
    if op != "type":
        return dict(args)
    value = str(args.get("text", ""))
    if secret:
        return {"text": f"(비밀 {len(value)}자)"}
    return {"text": value[:TYPE_LOG_CHARS] + ("…" if len(value) > TYPE_LOG_CHARS else "")}


class RemoteControl:
    def __init__(self, settings: Settings, db: Database, hub: ConnectionHub):
        self.settings = settings
        self.db = db
        self.hub = hub
        # (device_id, 요청 id) → (그 요청을 보낸 연결, 결과 future). 메시지 전달 ack 대기표(hub)와 따로 둔다.
        self._pending: dict[tuple[str, str], tuple[Connection, asyncio.Future[dict[str, Any]]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        # 연결이 끊겨도 목록에 이름을 보이려고 마지막 rc_state를 기억한다(메모리만 — 재시작하면 사라진다).
        self._last_state: dict[str, dict[str, Any]] = {}

    # ---- 웹소켓 쪽(routers/ws.py) ----

    def on_state(self, connection: Connection, frame: dict[str, Any]) -> None:
        # os(macos|windows)는 rc_version 4부터(파일 탐색기가 기기 OS를 보인다). 옛 앱은 없음.
        state = {k: frame.get(k) for k in ("enabled", "until", "host", "screen", "monitors", "rc_version", "ops", "os")}
        state["enabled"] = frame.get("enabled") is True
        connection.rc_state = state
        before = self._last_state.get(connection.device_id) or {}
        self._last_state[connection.device_id] = state
        if (state.get("host"), state.get("os")) != (before.get("host"), before.get("os")):
            self._save_name(connection.device_id, state.get("host"), state.get("os"))
        # 깨우기 정보(LEADER-1361 2번): 데스크톱 앱이 알린 MAC·사설 IP. 바뀌었을 때만 남긴다
        net = (frame.get("mac"), frame.get("ip"))
        if net != (before.get("mac"), before.get("ip")):
            self._save_wake(connection.device_id, *net)
        state["mac"], state["ip"] = net
        log.info("원격 조종 상태 device=%s enabled=%s until=%s", connection.device_id, state["enabled"], state["until"])

    def _save_wake(self, device_id: str, mac: Any, ip: Any) -> None:
        mac = wake.normal_mac(mac)
        if not mac:
            return
        ip = wake.private_ip(ip)
        try:
            with self.db.open() as session:
                row = session.get(FileDeviceWake, device_id) or FileDeviceWake(device_id=device_id, mac=mac)
                row.mac, row.ip, row.updated_at = mac, ip, datetime.now(UTC)
                session.add(row)
                session.commit()
        except Exception:  # 깨우기 정보도 덤 — 상태 처리를 막지 않는다
            log.exception("깨우기 정보 저장 실패 device=%s", device_id)

    def _save_name(self, device_id: str, host: Any, os_name: Any) -> None:
        """기기가 알린 이름·OS를 file_device_names에 남긴다 — 꺼지거나 서버를 다시 켜도 이름으로 보이게(LEADER-1361 1번)."""
        host = str(host).strip()[:255] if host else None
        os_name = str(os_name)[:16] if os_name else None
        if not host and not os_name:
            return
        try:
            with self.db.open() as session:
                row = session.get(FileDeviceName, device_id) or FileDeviceName(device_id=device_id)
                row.host = host or row.host
                row.os = os_name or row.os
                row.updated_at = datetime.now(UTC)
                session.add(row)
                session.commit()
        except Exception:  # 이름 기억은 덤 — 상태 처리를 막지 않는다
            log.exception("기기 이름 저장 실패 device=%s", device_id)

    def forget(self, device_id: str) -> None:
        """기기 주인이 바뀌면 앞 주인 때의 마지막 rc_state를 버린다(issue #821) — 새 주인 연결이 다시 보낸다."""
        self._last_state.pop(device_id, None)

    def on_result(self, connection: Connection, frame: dict[str, Any], size: int) -> None:
        entry = self._pending.get((connection.device_id, str(frame.get("id"))))
        if entry is None or entry[0] is not connection or entry[1].done():
            return  # 늦게 온 결과(이미 시간 초과)는 버린다
        if size > RESULT_MAX_BYTES:
            frame = {"ok": False, "error": {"code": "too_large", "message": f"결과가 너무 큽니다({size}바이트)"}}
        entry[1].set_result(frame)

    def on_disconnect(self, connection: Connection) -> None:
        for key, (conn, future) in list(self._pending.items()):
            if conn is connection and not future.done():
                future.set_exception(RcError(502, "disconnected", "명령 도중 연결이 끊겼습니다 — 결과를 모름, shot으로 다시 확인"))

    # ---- 기기 목록 ----

    def devices(self) -> list[dict[str, Any]]:
        """집주인 계정의 데스크톱 기기 + 지금 연결된 데스크톱 기기."""
        with self.db.open() as session:
            owner_ids = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
            rows = {d.id: d for d in session.scalars(select(Device).where(Device.platform == "desktop"))}
            saved = {n.device_id: n for n in session.scalars(select(FileDeviceName))}
        connected = {c.device_id: c for c in self.hub.connections() if c.platform == "desktop"}
        out = []
        for device_id in sorted(set(connected) | {d for d, row in rows.items() if row.user_id in owner_ids}):
            connection = connected.get(device_id)
            row = rows.get(device_id)
            user_id = connection.user_id if connection else row.user_id if row else None
            state = connection.rc_state if connection else None
            known = state or self._last_state.get(device_id) or {}
            name = saved.get(device_id)
            reason = self._blocker(connection, user_id in owner_ids)
            if reason is None and state and state.get("ops") is not None and "shot" not in state["ops"]:
                reason = "files_only"  # 화면 조종 없이 파일 명령만 아는 기기(macOS 데스크톱, AR-51) — AI가 고르지 않는다
            out.append(
                {
                    "id": device_id,
                    "host": known.get("host") or (name.host if name else None) or "",
                    "online": connection is not None,
                    "supported": state is not None if connection else None,
                    "enabled": state_enabled(state),
                    "until": (state or {}).get("until"),
                    "screen": known.get("screen"),
                    "monitors": known.get("monitors"),
                    "rc_version": known.get("rc_version"),
                    "os": known.get("os") or (name.os if name else None),
                    "alias": name.alias if name else None,  # 파일 화면에서 집주인이 붙인 이름(없으면 None)
                    "ops": (state or {}).get("ops"),
                    "controllable": reason is None,
                    "reason": reason,
                    "last_seen": row.last_seen_at.replace(tzinfo=UTC).isoformat() if row else None,
                }
            )
        return out

    @staticmethod
    def _blocker(connection: Connection | None, is_owner: bool) -> str | None:
        if connection is None:
            return "offline"
        if not is_owner:
            return "not_owner"
        if connection.rc_state is None:
            return "unsupported"
        if not state_enabled(connection.rc_state):
            return "disabled"
        return None

    def find(self, ref: str) -> str:
        """기기 id, 호스트 이름(대소문자 무시), id 앞부분(4자 이상) 중 하나로 찾는다. 빈 값이면 조종 가능한 기기가 하나일 때 그것."""
        devices = self.devices()
        if not ref:
            ready = [d for d in devices if d["controllable"]]
            if len(ready) == 1:
                return ready[0]["id"]
            if not ready:
                raise RcError(409, "no_device", "조종할 수 있는 기기가 없습니다 — devices로 상태를 보세요")
            raise RcError(409, "ambiguous", "조종할 수 있는 기기가 여럿입니다 — -d로 고르세요")
        for match in (
            [d for d in devices if d["id"] == ref],
            [d for d in devices if d["host"] and d["host"].lower() == ref.lower()],
            [d for d in devices if len(ref) >= 4 and d["id"].startswith(ref)],
        ):
            if len(match) == 1:
                return match[0]["id"]
            if len(match) > 1:
                raise RcError(409, "ambiguous", f"'{ref}'에 맞는 기기가 여럿입니다")
        raise RcError(404, "not_found", f"'{ref}' 기기가 없습니다")

    # ---- 명령 ----

    async def run(self, ref: str, op: str, args: dict[str, Any], secret: bool = False, actor: str = "ai",
                  origin: dict[str, str] | None = None) -> dict[str, Any]:
        """명령 하나를 보내고 결과 data를 돌려준다. 실패하면 RcError. 결과와 상관없이 기록한다.
        actor는 부른 쪽이 고른 표시 이름일 뿐이다. 누가 불렀는지는 origin(부른 프로세스의 env·PID — [clean_origin])으로 따로 남긴다(#834)."""
        origin = clean_origin(origin)
        if op == "batch":
            return await self._batch(ref, args, secret, actor, origin)
        started = time.monotonic()
        device_id, host, error, data = ref, "", "error", None
        try:
            device_id = self.find(ref)
            connection = self.hub.get(device_id)
            host = ((connection.rc_state if connection else None) or self._last_state.get(device_id) or {}).get("host") or ""
            payload_args = validate(op, args)
            data = await self._send(device_id, op, payload_args)
            error = None
            return data
        except RcError as e:
            error = e.code
            raise
        finally:
            ms = int((time.monotonic() - started) * 1000)
            entry = {
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "actor": actor[:64],
                "origin": origin,
                "device_id": device_id,
                "host": host,
                "op": op,
                "args": masked_args(op, args, secret) if op in OPS else {},
                "ok": error is None,
                "error": error,
                "ms": ms,
            }
            if op == "shot" and data:
                entry["bytes"] = len(data.get("image_b64") or "") * 3 // 4
            if op == "powershell" and data:
                entry["exit_code"] = data.get("exit_code")
                if data.get("timed_out"):
                    entry["timed_out"] = True
                for key in ("stdout", "stderr"):
                    if text := str(data.get(key) or ""):
                        entry[key] = text[:PS_LOG_CHARS] + ("…" if len(text) > PS_LOG_CHARS else "")
            # 서버 로그 파일에는 args를 쓰지 않는다(입력한 글자가 남지 않게).
            log.info("원격 조종 %s device=%s ok=%s %sms", op, device_id, entry["ok"], ms)
            self._record(entry)

    async def _batch(self, ref: str, args: dict[str, Any], secret: bool, actor: str, origin: dict[str, str]) -> dict[str, Any]:
        """steps를 차례로 run한다(단계마다 기록). 실패하면 거기서 멈추고 그때까지의 결과를 돌려준다 — 뒤 단계는 보내지 않는다."""
        try:
            steps = validate_batch(args)
        except RcError as e:
            self._record({"at": datetime.now(UTC).isoformat(timespec="seconds"), "actor": actor[:64], "origin": origin,
                          "device_id": ref, "host": "",
                          "op": "batch", "args": {"steps": len(args.get("steps") or [])}, "ok": False, "error": e.code, "ms": 0})
            raise
        results: list[dict[str, Any]] = []
        for op, step_args in steps:
            if op == "wait":
                await asyncio.sleep(step_args["ms"] / 1000)
                results.append({"op": op, "ok": True})
                continue
            try:
                results.append({"op": op, "ok": True, "data": await self.run(ref, op, step_args, secret, actor, origin)})
            except RcError as e:
                results.append({"op": op, "ok": False, "error": e.code, "detail": e.detail})
                break
        return {"steps": results, "done": sum(r["ok"] for r in results), "total": len(steps)}

    async def call(self, device_id: str, op: str, args: dict[str, Any]) -> dict[str, Any]:
        """파일 명령 하나(files_remote.py만). run()과 같은 잠금·막힘·needs_update 검사를 거치고, rc_log에는 남기지 않는다
        (기록은 files_log 하나 — 두 곳에 겹쳐 남기지 않는다). 기기 id로만 찾는다."""
        if op not in FS_OPS:
            raise RcError(400, "bad_op", f"파일 명령이 아닙니다: {op}")
        # 기본 rc_timeout_seconds(10초)를 기준으로 op마다 10·15·30초. 설정을 줄이면(시험) 같은 비율로 준다.
        timeout = FS_TIMEOUTS.get(op, 10.0) * self.settings.rc_timeout_seconds / 10.0
        return await self._send(device_id, op, validate_fs(op, args), timeout)

    def host(self, device_id: str) -> str:
        connection = self.hub.get(device_id)
        return ((connection.rc_state if connection else None) or self._last_state.get(device_id) or {}).get("host") or ""

    async def _send(self, device_id: str, op: str, args: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        if timeout is None:
            timeout = self.settings.rc_shot_timeout_seconds if op == "shot" else self.settings.rc_timeout_seconds
        if op == "powershell":
            # 기기가 제한 시간에 명령을 끝내고 결과를 보낼 여유를 더한다.
            timeout += args["timeout_s"]
        lock = self._locks.setdefault(device_id, asyncio.Lock())
        try:
            # 한 기기에 한 번에 한 명령. 앞 명령을 기다리는 시간도 타임아웃에 든다.
            return await asyncio.wait_for(self._send_locked(lock, device_id, op, args, timeout), timeout)
        except TimeoutError:
            raise RcError(504, "timeout", "결과를 모름 — shot으로 화면을 다시 확인") from None

    async def _send_locked(self, lock: asyncio.Lock, device_id: str, op: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
        async with lock:
            connection = self.hub.get(device_id)
            with self.db.open() as session:
                owner = session.get(User, connection.user_id) if connection else None
                is_owner = bool(owner and owner.is_owner)
            reason = self._blocker(connection, is_owner)
            if connection is not None and connection.platform != "desktop":
                reason = "unsupported"
            if reason is not None:
                raise RcError(409, reason, _REASONS[reason])
            if op not in (connection.rc_state.get("ops") or V1_OPS):
                raise RcError(409, "needs_update", f"기기의 Moonlet 앱이 '{op}'를 모릅니다 — 앱 업데이트 필요")
            request_id = str(uuid.uuid4())
            key = (device_id, request_id)
            future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
            self._pending[key] = (connection, future)
            try:
                try:
                    await connection.send({"type": "rc", "id": request_id, "op": op, "args": args, "timeout_ms": int(timeout * 1000)})
                except Exception:
                    raise RcError(502, "disconnected", "보내는 중 연결이 끊겼습니다 — 결과를 모름, shot으로 다시 확인") from None
                result = await future
            finally:
                self._pending.pop(key, None)
        if result.get("ok") is True:
            return result.get("data") or {}
        error = result.get("error") or {}
        code = str(error.get("code") or "failed")
        raise RcError(400 if code == "bad_args" else 409, code, str(error.get("message") or "기기에서 실패했습니다"))

    async def turn_off_all(self, reason: str = "owner") -> int:
        """연결된 모든 기기에 rc_off. 기기가 스위치를 끄고 rc_state를 다시 보낸다. 그 전에 오는 명령도 막는다."""
        count = 0
        for connection in self.hub.connections():
            if connection.rc_state is None:
                continue
            connection.rc_state = {**connection.rc_state, "enabled": False}
            try:
                await connection.send({"type": "rc_off", "reason": reason})
                count += 1
            except Exception as e:
                log.info("rc_off 실패 device=%s: %s", connection.device_id, e)
        self._record({"at": datetime.now(UTC).isoformat(timespec="seconds"), "actor": reason, "device_id": "*", "host": "",
                      "op": "off", "args": {}, "ok": True, "error": None, "ms": 0})
        return count

    # ---- 기록 ----

    def _record(self, entry: dict[str, Any]) -> None:
        try:
            with self.db.open() as session:
                store.add(session, LOG_COLLECTION, entry)
                old = list(
                    session.scalars(
                        select(Record.id).where(Record.collection == LOG_COLLECTION).order_by(Record.id.desc()).offset(LOG_KEEP)
                    )
                )
                if old:
                    for record in session.scalars(select(Record).where(Record.id.in_(old))):
                        session.delete(record)
                    session.commit()
        except Exception:
            log.exception("원격 조종 기록 실패")

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.open() as session:
            rows = session.scalars(
                select(Record).where(Record.collection == LOG_COLLECTION).order_by(Record.id.desc()).limit(max(1, min(limit, 500)))
            )
            return [dict(r.data) for r in rows]


_REASONS = {
    "offline": "기기가 꺼져 있음(웹소켓 연결 없음)",
    "disabled": "기기에서 원격 조종 허용이 꺼져 있음",
    "not_owner": "집주인 계정으로 로그인한 기기가 아님",
    "unsupported": "이 기기의 앱이 원격 조종을 지원하지 않음(Windows 데스크톱 앱을 업데이트하세요)",
}
