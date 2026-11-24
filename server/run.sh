#!/usr/bin/env bash
# 개발 서버 실행: ./run.sh  (기본 포트 8790, 외부 노출은 cloudflared가 담당)
cd "$(dirname "$0")"
# 서버가 새로 만드는 DB·로그·임시 파일은 주인만 읽게(0600/0700, issue #832).
umask 077
# --frozen: uv.lock에 적힌 버전 그대로 띄운다(뜰 때 lock을 다시 풀어 새 버전을 받지 않게, #827).
exec uv run --frozen uvicorn moonlet_server.main:app --host 127.0.0.1 --port "${PORT:-8790}" "$@"
