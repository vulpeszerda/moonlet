#!/bin/sh
# WireGuard 서버 인터페이스 설정(/etc/wireguard/wg0.conf)을 만든다. peer는 넣지 않는다 — 에이전트가 채운다.
# 주소 대역은 서버 moonlet_server/vpn.py(SUBNET_V4/V6)와 같아야 한다.
#   render-wg-conf.sh <private-key-file> <listen-port> > /etc/wireguard/wg0.conf
set -eu

KEY_FILE="$1"
PORT="$2"
case "$PORT" in '' | *[!0-9]*) echo "포트는 숫자여야 합니다: $PORT" >&2; exit 1 ;; esac
# NAT로 내보낼 바깥 인터페이스(기본 경로가 걸린 곳)
OUT_IF="${OUT_IF:-$(ip -4 route show default | awk '{for (i = 1; i <= NF; i++) if ($i == "dev") { print $(i + 1); exit }}')}"
V4=10.66.0.0/16
V6=fd66:6d6f:6f6e::/64
# 기기가 터널로 닿으면 안 되는 곳(#833): 링크 로컬(클라우드 메타데이터 169.254.169.254 포함)·사설망·CGNAT.
# 기기는 인터넷으로만 나간다. 노드 자신(INPUT)은 아래에서 따로 막는다.
BLOCK_V4="169.254.0.0/16 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10"
BLOCK_V6="fe80::/10 fc00::/7"

echo "[Interface]"
echo "Address = 10.66.0.1/16, fd66:6d6f:6f6e::1/64"
echo "ListenPort = ${PORT}"
echo "PostUp = wg set %i private-key ${KEY_FILE}"
cat <<EOF
# 규칙은 -A(맨 뒤)가 아니라 -I(맨 앞)로 넣는다. Oracle Cloud 등의 Ubuntu 이미지는 INPUT·FORWARD 끝에 REJECT가 있어
# 뒤에 붙이면 WireGuard 포트와 터널 트래픽이 막힌다. -I는 나중에 넣은 규칙이 위로 가므로 DROP을 ACCEPT보다 늦게 넣는다.
PostUp = iptables -I INPUT -p udp --dport ${PORT} -j ACCEPT
# 터널에서 노드 자신으로 오는 것은 응답·ICMP만 받는다(sshd 등 노드 서비스에 닿지 않게).
PostUp = iptables -I INPUT -i %i -j DROP
PostUp = iptables -I INPUT -i %i -p icmp -j ACCEPT
PostUp = iptables -I INPUT -i %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
# 기기 → 인터넷만 허용하고 기기끼리·내부망은 막는다. TCP MSS를 터널 MTU에 맞춰 큰 패킷이 막히지 않게 한다.
PostUp = iptables -t nat -A POSTROUTING -s ${V4} -o ${OUT_IF} -j MASQUERADE
PostUp = iptables -I FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
PostUp = iptables -I FORWARD -i %i -j ACCEPT
EOF
for net in $BLOCK_V4; do echo "PostUp = iptables -I FORWARD -i %i -d ${net} -j DROP"; done
cat <<EOF
PostUp = iptables -I FORWARD -i %i -o %i -j DROP
PostUp = iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
# 노드에 IPv6가 없으면 실패해도 무시한다(그 경우 기기의 IPv6는 터널 안에서 막혀 IPv4로 넘어간다 — 누출 없음).
PostUp = ip6tables -I INPUT -i %i -j DROP || true
PostUp = ip6tables -I INPUT -i %i -p ipv6-icmp -j ACCEPT || true
PostUp = ip6tables -I INPUT -i %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostUp = ip6tables -t nat -A POSTROUTING -s ${V6} -o ${OUT_IF} -j MASQUERADE || true
PostUp = ip6tables -I FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostUp = ip6tables -I FORWARD -i %i -j ACCEPT || true
EOF
for net in $BLOCK_V6; do echo "PostUp = ip6tables -I FORWARD -i %i -d ${net} -j DROP || true"; done
cat <<EOF
PostUp = ip6tables -I FORWARD -i %i -o %i -j DROP || true
PostDown = iptables -D INPUT -p udp --dport ${PORT} -j ACCEPT || true
PostDown = iptables -D INPUT -i %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostDown = iptables -D INPUT -i %i -p icmp -j ACCEPT || true
PostDown = iptables -D INPUT -i %i -j DROP || true
PostDown = iptables -t nat -D POSTROUTING -s ${V4} -o ${OUT_IF} -j MASQUERADE || true
PostDown = iptables -D FORWARD -i %i -o %i -j DROP || true
EOF
for net in $BLOCK_V4; do echo "PostDown = iptables -D FORWARD -i %i -d ${net} -j DROP || true"; done
cat <<EOF
PostDown = iptables -D FORWARD -i %i -j ACCEPT || true
PostDown = iptables -D FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostDown = iptables -t mangle -D FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu || true
PostDown = ip6tables -D INPUT -i %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostDown = ip6tables -D INPUT -i %i -p ipv6-icmp -j ACCEPT || true
PostDown = ip6tables -D INPUT -i %i -j DROP || true
PostDown = ip6tables -t nat -D POSTROUTING -s ${V6} -o ${OUT_IF} -j MASQUERADE || true
PostDown = ip6tables -D FORWARD -i %i -o %i -j DROP || true
EOF
for net in $BLOCK_V6; do echo "PostDown = ip6tables -D FORWARD -i %i -d ${net} -j DROP || true"; done
cat <<EOF
PostDown = ip6tables -D FORWARD -i %i -j ACCEPT || true
PostDown = ip6tables -D FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
EOF
