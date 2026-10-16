#!/bin/sh
# WireGuard 서버 인터페이스 설정(/etc/wireguard/wg0.conf)을 만든다. peer는 넣지 않는다 — 에이전트가 채운다.
# 주소 대역은 서버 moonlet_server/vpn.py(SUBNET_V4/V6)와 같아야 한다.
#   render-wg-conf.sh <private-key-file> <listen-port> > /etc/wireguard/wg0.conf
set -eu

KEY_FILE="$1"
PORT="$2"
# NAT로 내보낼 바깥 인터페이스(기본 경로가 걸린 곳)
OUT_IF="${OUT_IF:-$(ip -4 route show default | awk '{for (i = 1; i <= NF; i++) if ($i == "dev") { print $(i + 1); exit }}')}"
V4=10.66.0.0/16
V6=fd66:6d6f:6f6e::/64

cat <<EOF
[Interface]
Address = 10.66.0.1/16, fd66:6d6f:6f6e::1/64
ListenPort = ${PORT}
PostUp = wg set %i private-key ${KEY_FILE}
# 규칙은 -A(맨 뒤)가 아니라 -I(맨 앞)로 넣는다. Oracle Cloud 등의 Ubuntu 이미지는 INPUT·FORWARD 끝에 REJECT가 있어
# 뒤에 붙이면 WireGuard 포트와 터널 트래픽이 막힌다. -I는 나중에 넣은 규칙이 위로 가므로 DROP을 ACCEPT보다 늦게 넣는다.
PostUp = iptables -I INPUT -p udp --dport ${PORT} -j ACCEPT
# 기기 → 인터넷만 허용하고 기기끼리는 막는다. TCP MSS를 터널 MTU에 맞춰 큰 패킷이 막히지 않게 한다.
PostUp = iptables -t nat -A POSTROUTING -s ${V4} -o ${OUT_IF} -j MASQUERADE
PostUp = iptables -I FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
PostUp = iptables -I FORWARD -i %i -j ACCEPT
PostUp = iptables -I FORWARD -i %i -o %i -j DROP
PostUp = iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
# 노드에 IPv6가 없으면 실패해도 무시한다(그 경우 기기의 IPv6는 터널 안에서 막혀 IPv4로 넘어간다 — 누출 없음).
PostUp = ip6tables -t nat -A POSTROUTING -s ${V6} -o ${OUT_IF} -j MASQUERADE || true
PostUp = ip6tables -I FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostUp = ip6tables -I FORWARD -i %i -j ACCEPT || true
PostUp = ip6tables -I FORWARD -i %i -o %i -j DROP || true
PostDown = iptables -D INPUT -p udp --dport ${PORT} -j ACCEPT || true
PostDown = iptables -t nat -D POSTROUTING -s ${V4} -o ${OUT_IF} -j MASQUERADE || true
PostDown = iptables -D FORWARD -i %i -o %i -j DROP || true
PostDown = iptables -D FORWARD -i %i -j ACCEPT || true
PostDown = iptables -D FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
PostDown = iptables -t mangle -D FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu || true
PostDown = ip6tables -t nat -D POSTROUTING -s ${V6} -o ${OUT_IF} -j MASQUERADE || true
PostDown = ip6tables -D FORWARD -i %i -o %i -j DROP || true
PostDown = ip6tables -D FORWARD -i %i -j ACCEPT || true
PostDown = ip6tables -D FORWARD -o %i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT || true
EOF
