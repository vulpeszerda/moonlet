"""그리핀 화면 보기(moonlet-screen 스킬, LEADER-1029) — 엔진 몫.

스킬 CLI(worker/moonlet_cc.py screen)가 훅 토큰으로 `/v1/hook/screen`을 부르면, 엔진이 Moonlet 서버 로컬 창구
(`rc_local.py`의 `/screen/*`, 127.0.0.1 + 로컬 토큰)에 묻고, 받은 사진을 `<data_dir>/screens/<세션>/`에 파일로 둔다.
세션은 비밀 폴더(토큰)를 못 읽으므로 서버에는 엔진이 대신 묻는다. 그리핀 세션만(노바·모듈 대화는 안 된다).

사진·화면 정보 파일은 KEEP초 뒤 지운다(타이머 + 부를 때마다 오래된 것 정리 — 재시작으로 타이머를 놓친 것도).
"""

import asyncio
import base64
import contextlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .errors import EngineError

KEEP = 10 * 60  # 파일을 두는 시간(초)
TIMEOUT = 30.0  # 서버 로컬 창구 기다림(서버가 기기를 기다리는 15초보다 길게)
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def screens_dir(data_dir: Path) -> Path:
    return data_dir / "screens"


def own_shot(root: Path, sid: int, raw: object) -> bool:
    """raw가 이 세션 화면 폴더 안의 파일인가(승인 MCP가 Read를 묻지 않고 허용할 때)."""
    if not isinstance(raw, str) or not raw:
        return False
    try:
        real = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError):
        return False
    return (root / str(sid)).resolve() in real.parents


def _token(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        raise EngineError("no_token", "Moonlet 서버 로컬 창구 토큰을 못 읽어요 — 서버에서 로컬 창구가 꺼져 있을 수 있어요", 503) from None


def request(url: str, token_file: Path, method: str, path: str, body: dict | None = None, timeout: float = TIMEOUT) -> object:
    """서버 로컬 창구 호출(동기 — worker 스레드에서). 서버가 준 실패는 EngineError(코드·한국어 한 줄)."""
    req = urllib.request.Request(url.rstrip("/") + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {_token(token_file)}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read())
        except ValueError:
            payload = {}
        raise EngineError(str(payload.get("error") or f"http_{e.code}"), str(payload.get("detail") or f"서버가 {e.code}로 답했어요"),
                          e.code if 400 <= e.code < 600 else 502) from None
    except (urllib.error.URLError, OSError) as e:
        raise EngineError("server_down", f"Moonlet 서버 로컬 창구에 닿지 않아요: {getattr(e, 'reason', e)}", 503) from None


def prune(root: Path, now: float | None = None) -> None:
    """KEEP보다 오래된 파일과 빈 세션 폴더를 지운다."""
    if not root.is_dir():
        return
    old = (now or time.time()) - KEEP
    for d in root.iterdir():
        if not d.is_dir():
            continue
        for f in d.iterdir():
            with contextlib.suppress(OSError):
                if f.stat().st_mtime < old:
                    f.unlink()
        with contextlib.suppress(OSError):
            d.rmdir()  # 비었을 때만 지워진다


def save(root: Path, sid: int, data: dict) -> dict:
    """받은 data(서버 screen.get 결과)를 사진·화면 정보 두 파일로. 스킬이 찍을 요약을 돌려준다."""
    prune(root)
    d = root / str(sid)
    d.mkdir(parents=True, exist_ok=True)
    device = data.get("device") or {}
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{device.get('platform') or 'device'}"
    image = d / f"{stamp}.{EXT.get(data.get('mime'), 'png')}"
    try:
        image.write_bytes(base64.b64decode(data.get("image_b64") or "", validate=True))
    except ValueError:
        raise EngineError("bad_image", "기기가 보낸 사진을 풀지 못했어요", 502) from None
    info = {k: v for k, v in data.items() if k != "image_b64"}
    info_file = d / f"{stamp}.json"
    info_file.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    screen = data.get("screen") or {}
    return {
        "ok": True,
        "image": str(image),
        "info": str(info_file),
        "device": device,
        "source": data.get("source"),  # live = 지금 찍음, snap = 그리핀으로 넘어오기 직전에 보관한 것
        "at": data.get("at"),
        "age_s": data.get("age_s"),
        "size": [data.get("w"), data.get("h")],
        "screen": {k: screen.get(k) for k in ("menu", "kind", "route", "params", "title", "stacks", "griffin_full") if k in screen},
        "tree": "info 파일의 tree" if data.get("tree") is not None else None,
        "tree_source": data.get("tree_source"),
        "tree_error": data.get("tree_error"),
        "keep_s": KEEP,
    }


def schedule_delete(paths: list[str]) -> None:
    loop = asyncio.get_running_loop()
    for p in paths:
        loop.call_later(KEEP, lambda p=p: Path(p).unlink(missing_ok=True))


def devices(url: str, token_file: Path) -> dict:
    return {"ok": True, "devices": request(url, token_file, "GET", "/screen/devices")}


def fetch(url: str, token_file: Path, root: Path, sid: int, device: str, mode: str) -> dict:
    out = request(url, token_file, "POST", "/screen/get", {"device": device, "mode": mode})
    return save(root, sid, (out or {}).get("data") or {})
