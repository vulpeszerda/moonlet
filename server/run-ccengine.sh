#!/usr/bin/env bash
# Claude Code 세션 엔진 실행(설계 AR-30): ./run-ccengine.sh  (127.0.0.1:8793, launchd com.stellaforge.moonlet.ccengine)
# 운영 서버(run.sh)와 따로 돈다 — 서버 재시작이 실행 중인 턴을 끊지 않게.
cd "$(dirname "$0")"
# --frozen: uv.lock에 적힌 버전 그대로 띄운다(뜰 때 lock을 다시 풀어 새 버전을 받지 않게, #827).
exec uv run --frozen python -m moonlet_server.ccengine "$@"
