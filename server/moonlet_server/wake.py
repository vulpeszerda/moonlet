"""Wake-on-LAN(네트워크로 기기 켜기, LEADER-1361 2번) — 맥미니가 같은 집 네트워크의 꺼진 PC에 "켜져라" 신호(매직 패킷)를 보낸다.

매직 패킷 = FF 6바이트 + 그 PC MAC 16번. 같은 서브넷 브로드캐스트로만 닿으므로, 깨울 수 있는 기기 = MAC을 알고
마지막 사설 IP가 맥미니와 같은 서브넷(집 공유기의 /24로 본다)인 데스크톱 기기다. PC 쪽 BIOS·네트워크 카드의 "깨우기" 설정이 켜져 있어야 실제로 켜진다.
"""

import ipaddress
import re
import socket
from typing import Any

PORT = 9
_MAC = re.compile(r"^[0-9a-f]{2}([:-]?[0-9a-f]{2}){5}$")


def normal_mac(value: Any) -> str | None:
    """"AA-BB-CC-DD-EE-FF"·"aabbccddeeff" 등 → "aa:bb:cc:dd:ee:ff". 아니거나 0·브로드캐스트면 None."""
    if not isinstance(value, str) or not _MAC.match(value.strip().lower()):
        return None
    hexes = re.sub(r"[:-]", "", value.strip().lower())
    if hexes in ("000000000000", "ffffffffffff"):
        return None
    return ":".join(hexes[i:i + 2] for i in range(0, 12, 2))


def private_ip(value: Any) -> str | None:
    """사설 IPv4만(집 네트워크). 아니면 None."""
    try:
        ip = ipaddress.IPv4Address(str(value).strip())
    except ValueError:
        return None
    return str(ip) if ip.is_private and not ip.is_loopback and not ip.is_link_local else None


def server_ip() -> str | None:
    """맥미니의 집 네트워크 IP(기본 경로의 출발 주소 — 실제로 보내지 않는 UDP connect). 못 찾으면 None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return private_ip(s.getsockname()[0])
    except OSError:
        return None


def same_subnet(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return ipaddress.IPv4Network(f"{a}/24", strict=False) == ipaddress.IPv4Network(f"{b}/24", strict=False)


def wakeable(mac: str | None, ip: str | None, here: str | None) -> bool:
    return bool(mac) and same_subnet(ip, here)


def packet(mac: str) -> bytes:
    return b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16


def send(mac: str, ip: str | None) -> None:
    """매직 패킷을 전체 브로드캐스트와 그 서브넷 브로드캐스트로 보낸다. 실패하면 OSError."""
    data = packet(mac)
    targets = ["255.255.255.255"]
    if ip:
        targets.append(str(ipaddress.IPv4Network(f"{ip}/24", strict=False).broadcast_address))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in targets:
            s.sendto(data, (addr, PORT))
