#!/bin/sh
# Moonlet VPN 노드 설치(Ubuntu 22.04+/Debian 12+, root). 여러 번 실행해도 안전하다(키는 유지).
#   MOONLET_URL=https://moonlet.stella-forge.com NODE_TOKEN=... [WG_PORT=51820] [ENDPOINT_HOST=...] ./install.sh
# 클라우드 방화벽(보안 그룹)에서 WG_PORT/udp 인바운드를 따로 열어야 한다.
set -eu

: "${MOONLET_URL:?MOONLET_URL이 필요합니다}"
: "${NODE_TOKEN:?NODE_TOKEN이 필요합니다(vpn_cli add로 발급)}"
WG_PORT="${WG_PORT:-51820}"
ENDPOINT_HOST="${ENDPOINT_HOST:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"

[ "$(id -u)" -eq 0 ] || { echo "root로 실행하세요" >&2; exit 1; }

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
cat > /etc/moonlet-vpn/agent.env <<EOF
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
