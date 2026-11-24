# 로컬 검증용 노드(실제 운영은 VPS에서 install.sh). 커널 WireGuard 모듈이 있는 호스트(Colima VM 등)에서:
#   docker build -t moonlet-vpn-node ops/vpn-node
#   docker run -d --name moonlet-vpn-node --cap-add NET_ADMIN -p 51820:51820/udp \
#     --sysctl net.ipv4.ip_forward=1 --sysctl net.ipv6.conf.all.forwarding=1 --sysctl net.ipv6.conf.all.disable_ipv6=0 \
#     -e MOONLET_URL=http://host.docker.internal:8791 -e MOONLET_ALLOW_HTTP=1 -e NODE_TOKEN=... -e ENDPOINT_HOST=10.0.2.2 moonlet-vpn-node
# 내부망 차단 확인(#833): 붙은 기기에서 `curl -m 5 http://169.254.169.254/`는 실패하고 일반 웹·DNS는 되어야 한다.
FROM debian:trixie-slim
RUN apt-get update -q && apt-get install -y -q --no-install-recommends \
        wireguard-tools iptables iproute2 python3 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY agent.py render-wg-conf.sh docker-entrypoint.sh /opt/moonlet-vpn/
ENTRYPOINT ["sh", "/opt/moonlet-vpn/docker-entrypoint.sh"]
