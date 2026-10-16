#!/bin/sh
set -eu
WG_PORT="${WG_PORT:-51820}"
install -d -m 700 /etc/moonlet-vpn /etc/wireguard
[ -s /etc/moonlet-vpn/private.key ] || (umask 077 && wg genkey > /etc/moonlet-vpn/private.key)
sh /opt/moonlet-vpn/render-wg-conf.sh /etc/moonlet-vpn/private.key "$WG_PORT" > /etc/wireguard/wg0.conf
wg-quick up wg0
trap 'wg-quick down wg0' TERM INT
python3 /opt/moonlet-vpn/agent.py &
wait $!
