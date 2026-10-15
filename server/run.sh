#!/usr/bin/env bash
# 개발 서버 실행: ./run.sh  (기본 포트 8790, 외부 노출은 cloudflared가 담당)
cd "$(dirname "$0")"
exec uv run uvicorn moonlet_server.main:app --host 127.0.0.1 --port "${PORT:-8790}" "$@"
