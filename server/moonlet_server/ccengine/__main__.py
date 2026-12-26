"""세션 엔진 실행: `python -m moonlet_server.ccengine` (launchd `com.stellaforge.moonlet.ccengine`, `server/run-ccengine.sh`).

같은 프로세스에서 미리보기 관문(preview.py, LEADER-1472)도 `preview_port`(127.0.0.1)에 띄운다 — 엔진 메모리의 미리보기 목록을 함께 본다.
관문 포트를 못 열면 엔진은 그대로 돌고 미리보기만 안 된다(로그 한 줄).
"""

import asyncio
import contextlib
import logging
import socket
import sys

import uvicorn

from ..harden import private_log_fds
from . import preview
from .api import create_engine_app, ensure_token
from .config import EngineConfig


class _Gateway(uvicorn.Server):
    """관문 서버 — 신호는 엔진 API 서버가 받고, 그것이 끝나면 함께 끝낸다(한 프로세스에 신호 처리기는 하나)."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def _bind(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))  # 127.0.0.1에만 묶는다(밖에서 닿지 않게)
    return sock


async def _serve(app, sock: socket.socket, gw_sock: socket.socket | None) -> None:
    api = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, timeout_graceful_shutdown=10))
    gw = gw_task = None
    if gw_sock is not None:
        gw_app = preview.gateway_app(lambda: getattr(getattr(app.state, "engine", None), "previews", None))
        gw = _Gateway(uvicorn.Config(gw_app, log_config=None, access_log=False, timeout_graceful_shutdown=5))
        gw_task = asyncio.create_task(gw.serve(sockets=[gw_sock]))
    try:
        await api.serve(sockets=[sock])
    finally:
        if gw is not None:
            gw.should_exit = True
            await gw_task


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    private_log_fds()  # launchd 로그 파일(moonlet-ccengine.log)을 주인만 읽게(issue #832)
    cfg = EngineConfig.from_env()
    token = ensure_token(cfg.token_file)
    try:
        sock = _bind(cfg.port)
    except OSError as e:
        logging.error("세션 엔진 포트 %s를 못 열었습니다: %s", cfg.port, e)
        return 1
    gw_sock = None
    if cfg.preview_port:
        try:
            gw_sock = _bind(cfg.preview_port)
        except OSError as e:
            logging.error("미리보기 관문 포트 %s를 못 열어 미리보기 없이 돕니다: %s", cfg.preview_port, e)
    asyncio.run(_serve(create_engine_app(cfg, token), sock, gw_sock))
    return 0


if __name__ == "__main__":
    sys.exit(main())
