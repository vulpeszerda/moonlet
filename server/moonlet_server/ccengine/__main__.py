"""세션 엔진 실행: `python -m moonlet_server.ccengine` (launchd `com.stellaforge.moonlet.ccengine`, `server/run-ccengine.sh`)."""

import logging
import socket
import sys

import uvicorn

from ..harden import private_log_fds
from .api import create_engine_app, ensure_token
from .config import EngineConfig


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    private_log_fds()  # launchd 로그 파일(moonlet-ccengine.log)을 주인만 읽게(issue #832)
    cfg = EngineConfig.from_env()
    token = ensure_token(cfg.token_file)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", cfg.port))  # 127.0.0.1에만 묶는다(밖에서 닿지 않게)
    except OSError as e:
        logging.error("세션 엔진 포트 %s를 못 열었습니다: %s", cfg.port, e)
        return 1
    config = uvicorn.Config(create_engine_app(cfg, token), log_config=None, access_log=False, timeout_graceful_shutdown=10)
    uvicorn.Server(config).run(sockets=[sock])
    return 0


if __name__ == "__main__":
    sys.exit(main())
