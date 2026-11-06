#!/bin/bash
# LAN 프록시(Caddy) 실행 — launchd com.stellaforge.moonlet.lanproxy가 부른다.
# Cloudflare DNS 토큰은 파일(0600, git 밖)에서 읽어 환경 변수로만 넘긴다. 값은 출력하지 않는다.
set -euo pipefail
SRV=/Users/stella/srv/moonlet
TOKEN_FILE="$SRV/secrets/cloudflare-dns.token"
if [[ ! -s "$TOKEN_FILE" ]]; then
  echo "run-caddy: $TOKEN_FILE 없음" >&2
  exit 1
fi
CF_API_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
export CF_API_TOKEN
export XDG_DATA_HOME="$SRV/caddy/data" XDG_CONFIG_HOME="$SRV/caddy/config"
exec "$SRV/caddy/caddy" run --config "$SRV/app/ops/caddy/Caddyfile" --adapter caddyfile
