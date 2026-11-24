#!/bin/sh
# Moonlet VPN 노드 설치(Ubuntu 22.04+/Debian 12+, root). 여러 번 실행해도 안전하다(키는 유지).
#   MOONLET_URL=https://moonlet.stella-forge.com [WG_PORT=51820] [ENDPOINT_HOST=...] ./install.sh
# 노드 토큰은 명령줄에 쓰지 않는다(셸 기록에 남음). 다음 순서로 찾는다:
#   NODE_TOKEN_FILE(토큰이 든 파일) → 화면에서 입력(글자가 보이지 않음) → 비우면 이미 설치된 /etc/moonlet-vpn/agent.env.
#   (예전처럼 NODE_TOKEN 환경 변수도 받는다.)
# 클라우드 방화벽(보안 그룹)에서 WG_PORT/udp 인바운드를 따로 열어야 한다.
set -eu

AGENT_ENV=/etc/moonlet-vpn/agent.env
fail() { echo "$1" >&2; exit 1; }

: "${MOONLET_URL:?MOONLET_URL이 필요합니다}"
WG_PORT="${WG_PORT:-51820}"
ENDPOINT_HOST="${ENDPOINT_HOST:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"

# 입력값은 root로 설정 파일·방화벽 규칙에 들어가므로 쓰기 전에 모양을 확인한다(#833).
case "$MOONLET_URL" in
    https://*) ;;
    *) fail "MOONLET_URL은 https://로 시작해야 합니다" ;;
esac
case "$MOONLET_URL" in *[!A-Za-z0-9.:/_-]*) fail "MOONLET_URL에 쓸 수 없는 글자가 있습니다" ;; esac
case "$WG_PORT" in '' | *[!0-9]*) fail "WG_PORT는 숫자여야 합니다" ;; esac
[ "$WG_PORT" -ge 1 ] && [ "$WG_PORT" -le 65535 ] || fail "WG_PORT는 1~65535입니다"
case "$ENDPOINT_HOST" in *[!A-Za-z0-9.:-]*) fail "ENDPOINT_HOST에 쓸 수 없는 글자가 있습니다(영문·숫자·.:-만)" ;; esac

[ "$(id -u)" -eq 0 ] || fail "root로 실행하세요"

NODE_TOKEN="${NODE_TOKEN:-}"
if [ -z "$NODE_TOKEN" ] && [ -n "${NODE_TOKEN_FILE:-}" ]; then
    NODE_TOKEN="$(tr -d '\r\n' < "$NODE_TOKEN_FILE")"
fi
if [ -z "$NODE_TOKEN" ] && [ -t 0 ]; then
    printf "노드 토큰(vpn_cli가 보여 준 값, 입력은 보이지 않음. 이미 설치된 노드는 엔터만 누르면 그대로 씀): " >&2
    stty -echo
    IFS= read -r NODE_TOKEN || true
    stty echo
    echo >&2
fi
if [ -z "$NODE_TOKEN" ] && [ -s "$AGENT_ENV" ]; then
    NODE_TOKEN="$(sed -n 's/^NODE_TOKEN=//p' "$AGENT_ENV" | head -n 1)"
fi
[ -n "$NODE_TOKEN" ] || fail "노드 토큰이 필요합니다(vpn_cli add로 발급)"
case "$NODE_TOKEN" in *[!A-Za-z0-9_-]*) fail "노드 토큰 모양이 이상합니다" ;; esac

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q wireguard-tools iptables iproute2 python3 ca-certificates

# 패킷 전달
cat > /etc/sysctl.d/99-moonlet-vpn.conf <<EOF
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
EOF
sysctl -q --system

# 노드 키: 처음 한 번만 만들고, 개인키는 이 서버 밖으로 나가지 않는다.
install -d -m 700 /etc/moonlet-vpn /etc/wireguard
[ -s /etc/moonlet-vpn/private.key ] || (umask 077 && wg genkey > /etc/moonlet-vpn/private.key)
sh "$HERE/render-wg-conf.sh" /etc/moonlet-vpn/private.key "$WG_PORT" > /etc/wireguard/wg0.conf
chmod 600 /etc/wireguard/wg0.conf

umask 077
cat > "$AGENT_ENV" <<EOF
MOONLET_URL=${MOONLET_URL}
NODE_TOKEN=${NODE_TOKEN}
WG_IFACE=wg0
WG_PORT=${WG_PORT}
ENDPOINT_HOST=${ENDPOINT_HOST}
EOF
umask 022

install -d /usr/local/lib/moonlet-vpn
install -m 755 "$HERE/agent.py" /usr/local/lib/moonlet-vpn/agent.py
install -m 644 "$HERE/moonlet-vpn-agent.service" /etc/systemd/system/moonlet-vpn-agent.service

# ufw를 쓰는 이미지면 포트와 포워딩을 열어 준다.
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
    ufw allow "${WG_PORT}/udp"
    ufw route allow in on wg0
fi

systemctl daemon-reload
systemctl enable wg-quick@wg0 moonlet-vpn-agent
systemctl restart wg-quick@wg0
systemctl restart moonlet-vpn-agent

echo "설치 완료. 상태: systemctl status moonlet-vpn-agent / wg show"
echo "Moonlet 서버에서 'uv run python -m moonlet_server.vpn_cli list'로 온라인인지 확인하세요."
