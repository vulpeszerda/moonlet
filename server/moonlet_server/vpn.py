"""해외 경유 VPN(WireGuard).

구조: 기기 ─WireGuard(UDP)→ 해외 노드 ─NAT→ 인터넷. Moonlet 서버는 패킷을 만지지 않고 키·주소만 관리한다.
- 기기는 키쌍을 스스로 만들고 공개키만 등록한다. 주소는 서버가 기기마다 하나 정해 모든 노드에서 같이 쓴다.
- 노드 에이전트는 서버로 나가는 HTTPS 폴링만 한다(노드에 관리 포트를 열지 않는다). 권한이 빠진 기기는
  다음 폴링 때 노드에서 지워진다.
"""

import base64
import binascii
import hashlib
import ipaddress
import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Device, RolePermission, User, UserStatus, VpnNode, VpnPeer

PERMISSION = "vpn"

# 노드는 .1(::1)을 쓰고 기기는 2번부터 받는다. 노드 설치 스크립트(ops/vpn-node)와 값을 맞춰야 한다.
SUBNET_V4 = ipaddress.IPv4Network("10.66.0.0/16")
SUBNET_V6 = ipaddress.IPv6Network("fd66:6d6f:6f6e::/64")  # 6d6f:6f6e = "moon"
FIRST_DEVICE_INDEX = 2
LAST_DEVICE_INDEX = SUBNET_V4.num_addresses - 2  # 브로드캐스트 주소는 피한다


def device_addresses(index: int) -> tuple[str, str]:
    """터널 주소 번호 → (IPv4/32, IPv6/128)."""
    return f"{SUBNET_V4[index]}/32", f"{SUBNET_V6[index]}/128"


def allocate_index(session: Session) -> int:
    used = set(session.scalars(select(VpnPeer.address_index)))
    for index in range(FIRST_DEVICE_INDEX, LAST_DEVICE_INDEX + 1):
        if index not in used:
            return index
    raise RuntimeError("VPN 주소가 모두 찼습니다")


def is_valid_public_key(key: str) -> bool:
    """WireGuard 공개키는 32바이트 Curve25519 값의 base64(44자)다."""
    try:
        return len(key) == 44 and len(base64.b64decode(key, validate=True)) == 32
    except (binascii.Error, ValueError):
        return False


def new_node_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def find_node_by_token(session: Session, token: str) -> VpnNode | None:
    return session.scalar(select(VpnNode).where(VpnNode.token_hash == hash_token(token)))


def is_online(node: VpnNode, now: datetime, window_seconds: float) -> bool:
    if not node.enabled or node.public_key is None or node.endpoint_host is None or node.last_seen_at is None:
        return False
    # SQLite에서 읽으면 tzinfo가 빠지므로 UTC로 간주한다.
    last_seen = node.last_seen_at if node.last_seen_at.tzinfo else node.last_seen_at.replace(tzinfo=UTC)
    return (now - last_seen).total_seconds() <= window_seconds


def endpoint(node: VpnNode) -> str | None:
    if node.endpoint_host is None:
        return None
    host = f"[{node.endpoint_host}]" if ":" in node.endpoint_host else node.endpoint_host
    return f"{host}:{node.endpoint_port}"


def authorized_peers(session: Session) -> list[VpnPeer]:
    """지금 VPN을 쓸 수 있는 기기들. 계정이 활성이고 역할에 vpn 권한이 있어야 한다."""
    query = (
        select(VpnPeer)
        .join(Device, VpnPeer.device_id == Device.id)
        .join(User, Device.user_id == User.id)
        .join(
            RolePermission,
            (RolePermission.role_key == User.role_key) & (RolePermission.permission_key == PERMISSION),
        )
        .where(User.status == UserStatus.ACTIVE)
        .order_by(VpnPeer.address_index)
    )
    return list(session.scalars(query))


def peer_entries(peers: list[VpnPeer]) -> list[dict]:
    return [{"public_key": p.public_key, "allowed_ips": list(device_addresses(p.address_index))} for p in peers]


def revision(entries: list[dict]) -> str:
    """peer 목록의 지문. 에이전트는 이 값이 바뀔 때만 WireGuard 설정을 다시 맞춘다."""
    digest = hashlib.sha256()
    for e in entries:
        digest.update(f"{e['public_key']}={','.join(e['allowed_ips'])};".encode())
    return digest.hexdigest()[:16]
