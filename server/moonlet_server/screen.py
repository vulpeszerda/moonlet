"""그리핀 화면 보기(LEADER-1029): 집주인 기기가 보고 있는 Moonlet 화면의 사진과 화면 정보를 그리핀(세션 엔진)에게 건넨다.

집주인이 그리핀에게 화면을 보여 줄 때마다 캡처해 올리던 수고를 없앤다. 찍는 때는 둘이다.
  (A) 앱이 다른 화면에서 그리핀으로 넘어가기 직전 화면을 찍어 올려 둔다(screen_snap).
  (B) 그리핀이 스킬을 부른 순간 서버가 기기에 찍어 달라고 하고 답을 기다린다(screen_req → screen_result).

웹소켓 프레임(routers/ws.py). 집주인 계정 연결에서 온 것만 받고, 다른 계정 것은 버린다.
  기기 → 서버
    {"type":"screen_hello","version":1,"live":true}
        ready 뒤 한 번. live = (B) 요청에 답할 수 있다.
    {"type":"screen_state","screen":{화면 정보}}
        보이는 화면이 바뀌거나 앱이 앞으로 올 때(사진 없음). 서버는 이것으로 '가장 최근에 쓴 기기'와 지금 화면을 안다.
    {"type":"screen_snap","reason":"griffin","mime":"image/png","w":1080,"h":2400,"image_b64":"…","screen":{화면 정보}}
        (A). 사진은 SNAP_MAX_BYTES까지.
    {"type":"screen_result","id":"…","ok":true,"data":{"mime","w","h","image_b64","screen":{화면 정보}}}
    {"type":"screen_result","id":"…","ok":false,"error":{"code":"…","message":"…"}}
        (B)의 답.
  서버 → 기기
    {"type":"screen_req","id":"…","timeout_ms":15000}
  화면 정보: platform · app_version · ui_version(렌더러 버전) · menu(지금 메뉴 키) · kind("sdui"|"native") · route · params · title
             · stacks({메뉴 키: [{kind, route, params, title}, …]} 아래→위) · griffin_full(지금 보이는 것이 그리핀 대화뿐인가)
             · window({w, h, density}) · tree(선택 — 네이티브 화면의 Compose semantics 트리, 2단계).
             kind가 sdui이고 tree가 없으면 서버가 route·params로 그 화면을 다시 만들어 tree로 붙인다(routers/ui.render_for).

사진은 서버 메모리에만, SNAP_TTL 동안만 둔다(재시작하면 사라진다). 파일로 쓰지 않는다 — 엔진이 받아 짧게 둔다(ccengine/screen.py).
그리핀 쪽 창구는 rc_local.py의 /screen/*(로컬 토큰), 그 앞은 세션 엔진 훅 /v1/hook/screen과 스킬 moonlet-screen.
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from .db import Database
from .models import User
from .realtime import Connection, ConnectionHub
from .rc import RcError

log = logging.getLogger(__name__)

SNAP_TTL = 10 * 60  # (A) 사진을 두는 시간(초)
SNAP_MAX_BYTES = 4 * 1024 * 1024  # 프레임 하나(base64 포함) 한도 — rc 결과와 같다
SCREEN_MAX_BYTES = 256 * 1024  # 사진 없는 화면 정보 프레임 한도
LIVE_TIMEOUT = 15.0
MODES = ("auto", "live", "last")
NO_DOWNGRADE = 10**6  # 앱이 ui_version을 안 보냈을 때 — 낮추지 않는다


@dataclass
class Shot:
    at: float  # time.time()
    mime: str
    w: int | None
    h: int | None
    image_b64: str
    screen: dict[str, Any]
    reason: str


def _iso(at: float | None) -> str | None:
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds") if at else None


def _shot(frame: dict[str, Any], reason: str) -> Shot | None:
    image = frame.get("image_b64")
    if not isinstance(image, str) or not image:
        return None
    mime = frame.get("mime") if frame.get("mime") in ("image/png", "image/jpeg", "image/webp") else "image/png"
    screen = frame.get("screen") if isinstance(frame.get("screen"), dict) else {}
    size = [v if isinstance(v, int) and not isinstance(v, bool) else None for v in (frame.get("w"), frame.get("h"))]
    return Shot(time.time(), mime, size[0], size[1], image, screen, reason)


class ScreenView:
    def __init__(self, db: Database, hub: ConnectionHub, app: Any = None):
        self.db = db
        self.hub = hub
        self.app = app  # SDUI 트리를 다시 만들 때(routers/ui.render_for)
        self.live_timeout = LIVE_TIMEOUT
        self._hello: dict[str, dict[str, Any]] = {}  # device_id → hello (연결이 끊기면 지운다)
        self._state: dict[str, tuple[float, dict[str, Any]]] = {}  # device_id → (받은 때, 화면 정보)
        self._snap: dict[str, Shot] = {}  # device_id → (A) 마지막 사진
        self._platform: dict[str, str] = {}
        self._pending: dict[str, tuple[Connection, asyncio.Future[dict[str, Any]]]] = {}

    # ---- 웹소켓 쪽 ----

    def _owner(self, connection: Connection) -> bool:
        with self.db.open() as session:
            user = session.get(User, connection.user_id)
            return bool(user and user.is_owner)

    def on_frame(self, connection: Connection, frame: dict[str, Any], size: int) -> None:
        kind = frame.get("type")
        if kind == "screen_result":
            self._on_result(connection, frame, size)
            return
        limit = SNAP_MAX_BYTES if kind == "screen_snap" else SCREEN_MAX_BYTES
        if size > limit or not self._owner(connection):
            return  # 큰 프레임·집주인 아닌 계정은 버린다
        device = connection.device_id
        self._platform[device] = connection.platform
        if kind == "screen_hello":
            self._hello[device] = {"version": frame.get("version"), "live": frame.get("live") is True}
        elif kind == "screen_state" and isinstance(frame.get("screen"), dict):
            self._state[device] = (time.time(), frame["screen"])
        elif kind == "screen_snap" and (shot := _shot(frame, str(frame.get("reason") or "griffin")[:32])):
            self._snap[device] = shot
            self._state[device] = (shot.at, shot.screen)
            log.info("화면 보관 device=%s %s바이트", device, len(shot.image_b64) * 3 // 4)

    def _on_result(self, connection: Connection, frame: dict[str, Any], size: int) -> None:
        entry = self._pending.get(str(frame.get("id")))
        if entry is None or entry[0] is not connection or entry[1].done():
            return  # 늦게 온 답은 버린다
        if size > SNAP_MAX_BYTES:
            frame = {"ok": False, "error": {"code": "too_large", "message": f"사진이 너무 큽니다({size}바이트)"}}
        entry[1].set_result(frame)

    def on_disconnect(self, connection: Connection) -> None:
        if self.hub.get(connection.device_id) is None:
            self._hello.pop(connection.device_id, None)
        for conn, future in list(self._pending.values()):
            if conn is connection and not future.done():
                future.set_exception(RcError(502, "disconnected", "찍는 도중 기기 연결이 끊겼습니다"))

    # ---- 기기 ----

    def _prune(self) -> None:
        old = time.time() - SNAP_TTL
        for device, shot in list(self._snap.items()):
            if shot.at < old:
                del self._snap[device]

    def devices(self) -> list[dict[str, Any]]:
        """화면을 볼 수 있는 집주인 기기. 가장 최근에 쓴 것(화면 정보·사진을 마지막으로 받은 때)부터."""
        self._prune()
        with self.db.open() as session:
            owners = set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
        online = {c.device_id: c for c in self.hub.connections() if c.user_id in owners}
        out = []
        for device in set(self._state) | set(self._snap) | {d for d in online if d in self._hello}:
            connection = online.get(device)
            state_at, screen = self._state.get(device, (None, {}))
            snap = self._snap.get(device)
            live = connection is not None and self._hello.get(device, {}).get("live") is True
            out.append({
                "id": device,
                "platform": connection.platform if connection else self._platform.get(device, ""),
                "host": self._host(device),
                "online": connection is not None,
                "live": live,
                "last_active": _iso(state_at),
                "screen": {k: screen.get(k) for k in ("menu", "kind", "route", "title", "griffin_full") if k in screen},
                "snap_at": _iso(snap.at) if snap else None,
                "_at": state_at or 0,
            })
        out.sort(key=lambda d: d.pop("_at"), reverse=True)
        return out

    def _host(self, device: str) -> str:
        rc = getattr(self.app.state, "rc", None) if self.app is not None else None
        return rc.host(device) if rc is not None else ""

    def find(self, ref: str) -> dict[str, Any]:
        """빈 값이면 가장 최근에 쓴 기기. 아니면 기기 id · id 앞부분(4자 이상) · 호스트 이름 · 플랫폼(android 등, 하나뿐일 때)."""
        devices = self.devices()
        if not devices:
            raise RcError(409, "no_device", "화면을 받을 집주인 기기가 없습니다 — 앱이 켜져 있고 업데이트됐는지 보세요")
        if not ref:
            return devices[0]
        low = ref.lower()
        for match in (
            [d for d in devices if d["id"] == ref],
            [d for d in devices if len(ref) >= 4 and d["id"].startswith(ref)],
            [d for d in devices if d["host"] and d["host"].lower() == low],
            [d for d in devices if d["platform"] == low],
        ):
            if len(match) == 1:
                return match[0]
            if len(match) > 1:
                raise RcError(409, "ambiguous", f"'{ref}'에 맞는 기기가 여럿입니다 — 기기 id로 고르세요")
        raise RcError(404, "not_found", f"'{ref}' 기기가 없습니다")

    # ---- 화면 받기 ----

    async def get(self, ref: str = "", mode: str = "auto") -> dict[str, Any]:
        """사진 + 화면 정보. mode: auto(아래) · live(지금 찍기) · last(그리핀으로 넘어오기 직전에 보관한 것).
        auto: 기기가 지금 그리핀 대화만 보이고 있지 않으면 지금 찍고, 그리핀만 보이면(휴대폰) 보관한 것. 둘 중 없는 것은 다른 쪽."""
        if mode not in MODES:
            raise RcError(400, "bad_args", f"mode는 {'|'.join(MODES)}입니다")
        device = self.find(ref)
        snap = self._snap.get(device["id"])
        griffin_full = device["screen"].get("griffin_full") is True
        if mode == "auto":
            mode = "live" if device["live"] and (not griffin_full or snap is None) else "last"
        if mode == "last":
            if snap is None:
                why = "보관한 화면이 없습니다(그리핀으로 넘어온 지 10분이 지났거나 앱이 아직 올리지 않음)"
                raise RcError(409, "no_snap", why + (" — --live로 지금 찍어 보세요" if device["live"] else ""))
            shot = snap
        else:
            if not device["online"]:
                raise RcError(409, "offline", "기기가 꺼져 있습니다(웹소켓 연결 없음)")
            if not device["live"]:
                raise RcError(409, "needs_update", "기기의 Moonlet 앱이 지금 화면 찍기를 모릅니다 — 앱 업데이트 필요")
            shot = await self._live(device["id"])
        tree, tree_error = shot.screen.get("tree"), None
        if tree is None and shot.screen.get("kind") == "sdui" and shot.screen.get("route"):
            tree, tree_error = await self._sdui_tree(shot.screen, device["platform"])
        return {
            "device": {k: device[k] for k in ("id", "platform", "host")},
            "source": "live" if shot is not snap else "snap",
            "reason": shot.reason,
            "at": _iso(shot.at),
            "age_s": int(time.time() - shot.at),
            "mime": shot.mime, "w": shot.w, "h": shot.h, "image_b64": shot.image_b64,
            "screen": {k: v for k, v in shot.screen.items() if k != "tree"},
            "tree": tree,
            "tree_source": "app" if "tree" in shot.screen else "server" if tree is not None else None,
            "tree_error": tree_error,
        }

    async def _live(self, device: str) -> Shot:
        connection = self.hub.get(device)
        if connection is None:
            raise RcError(409, "offline", "기기가 꺼져 있습니다(웹소켓 연결 없음)")
        request_id = str(uuid.uuid4())
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (connection, future)
        try:
            try:
                await connection.send({"type": "screen_req", "id": request_id, "timeout_ms": int(self.live_timeout * 1000)})
            except Exception:
                raise RcError(502, "disconnected", "보내는 중 기기 연결이 끊겼습니다") from None
            try:
                result = await asyncio.wait_for(future, self.live_timeout)
            except TimeoutError:
                raise RcError(504, "timeout", f"{int(self.live_timeout)}초 안에 기기가 답하지 않았습니다") from None
        finally:
            self._pending.pop(request_id, None)
        if result.get("ok") is not True:
            error = result.get("error") or {}
            raise RcError(409, str(error.get("code") or "failed"), str(error.get("message") or "기기에서 찍지 못했습니다"))
        shot = _shot(result.get("data") or {}, "live")
        if shot is None:
            raise RcError(502, "bad_result", "기기가 사진 없이 답했습니다")
        self._state[device] = (shot.at, shot.screen)
        return shot

    async def _sdui_tree(self, screen: dict[str, Any], platform: str) -> tuple[dict[str, Any] | None, str | None]:
        """앱이 보고한 SDUI 화면을 집주인 권한으로 다시 만든다. 앱이 그린 뒤 바뀐 내용은 다를 수 있다."""
        if self.app is None:
            return None, "서버 앱 없음"
        from .routers.ui import render_for  # 순환 import를 피한다

        params = screen.get("params") if isinstance(screen.get("params"), dict) else {}
        version = screen.get("ui_version") if isinstance(screen.get("ui_version"), int) else NO_DOWNGRADE

        def build() -> dict[str, Any]:
            with self.db.open() as session:
                owner = session.scalars(select(User).where(User.is_owner.is_(True))).first()
                if owner is None:
                    raise RcError(409, "no_owner", "집주인 계정이 없습니다")
                return render_for(self.app, owner, session, str(screen["route"]), {str(k): str(v) for k, v in params.items()},
                                  version, platform or None)

        try:
            return await asyncio.to_thread(build), None
        except Exception as e:  # 트리는 덤 — 못 만들어도 사진·화면 정보는 준다
            detail = getattr(e, "detail", None) or str(e) or type(e).__name__
            log.info("화면 트리 못 만듦 route=%s: %s", screen.get("route"), detail)
            return None, str(detail)[:200]
