from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import vpn
from ..deps import SessionDep, SettingsDep, require_permission
from ..models import Device, User, VpnNode, VpnPeer, utcnow

router = APIRouter(prefix="/api/vpn", tags=["vpn"])

VpnUser = Annotated[User, Depends(require_permission(vpn.PERMISSION))]


# ---- 기기(앱) ----


class LocationOut(BaseModel):
    id: str
    name: str
    country: str
    online: bool


class NodeOut(LocationOut):
    endpoint: str | None
    public_key: str | None


class ProfileOut(BaseModel):
    """기기가 터널을 구성하는 데 필요한 값. 개인키는 기기에만 있으므로 여기에 없다."""

    address_v4: str
    address_v6: str
    dns: list[str]
    mtu: int
    nodes: list[NodeOut]


class PeerRequest(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    platform: Literal["android", "ios", "desktop", "web"]
    public_key: str


def _nodes(session) -> list[VpnNode]:
    return list(session.scalars(select(VpnNode).where(VpnNode.enabled.is_(True)).order_by(VpnNode.name)))


def _node_out(node: VpnNode, settings) -> NodeOut:
    return NodeOut(
        id=node.id,
        name=node.name,
        country=node.country,
        online=vpn.is_online(node, utcnow(), settings.vpn_node_online_seconds),
        endpoint=vpn.endpoint(node),
        public_key=node.public_key,
    )


@router.get("/locations")
def list_locations(_: VpnUser, session: SessionDep, settings: SettingsDep) -> list[LocationOut]:
    return [LocationOut(**_node_out(n, settings).model_dump()) for n in _nodes(session)]


@router.put("/peer")
def register_peer(body: PeerRequest, user: VpnUser, session: SessionDep, settings: SettingsDep) -> ProfileOut:
    """기기 공개키를 등록(또는 교체)하고 터널 프로필을 돌려준다. 연결할 때마다 불러도 된다(멱등)."""
    if not vpn.is_valid_public_key(body.public_key):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "올바른 WireGuard 공개키가 아닙니다")

    device = session.get(Device, body.device_id)
    if device is None:
        # 로그인 직후 기기 등록(/api/devices)보다 먼저 올 수 있다. 푸시 토큰은 그쪽에서 채운다.
        device = Device(id=body.device_id, user_id=user.id, platform=body.platform)
        session.add(device)
    elif device.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "다른 구성원의 기기입니다")

    owner = session.scalar(select(VpnPeer).where(VpnPeer.public_key == body.public_key))
    if owner is not None and owner.device_id != body.device_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 다른 기기에 등록된 키입니다")

    peer = session.get(VpnPeer, body.device_id)
    if peer is None:
        peer = VpnPeer(device_id=body.device_id, public_key=body.public_key, address_index=vpn.allocate_index(session))
        session.add(peer)
    elif peer.public_key != body.public_key:
        peer.public_key = body.public_key
        peer.updated_at = utcnow()
    session.commit()

    address_v4, address_v6 = vpn.device_addresses(peer.address_index)
    return ProfileOut(
        address_v4=address_v4,
        address_v6=address_v6,
        dns=settings.vpn_dns_list,
        mtu=settings.vpn_mtu,
        nodes=[_node_out(n, settings) for n in _nodes(session)],
    )


@router.delete("/peer/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_peer(device_id: str, user: VpnUser, session: SessionDep) -> Response:
    peer = session.get(VpnPeer, device_id)
    if peer is not None and peer.device.user_id == user.id:
        session.delete(peer)
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- 노드 에이전트 ----

_agent_bearer = HTTPBearer(auto_error=False)


def _agent_node(
    session: SessionDep, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_agent_bearer)]
) -> VpnNode:
    node = vpn.find_node_by_token(session, credentials.credentials) if credentials else None
    if node is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "등록되지 않은 노드입니다")
    return node


AgentNode = Annotated[VpnNode, Depends(_agent_node)]


class HelloRequest(BaseModel):
    public_key: str
    # 비우면 서버가 본 접속 주소(Cloudflare가 넘겨준 원래 IP)를 쓴다.
    endpoint_host: str | None = Field(default=None, max_length=255)
    endpoint_port: int = Field(default=51820, ge=1, le=65535)


class PeersOut(BaseModel):
    revision: str
    peers: list[dict]


@router.post("/agent/hello", status_code=status.HTTP_204_NO_CONTENT)
def agent_hello(body: HelloRequest, node: AgentNode, request: Request, session: SessionDep) -> Response:
    """에이전트가 시작할 때 노드 공개키와 접속 주소를 알린다."""
    if not vpn.is_valid_public_key(body.public_key):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "올바른 WireGuard 공개키가 아닙니다")
    host = body.endpoint_host or request.headers.get("cf-connecting-ip") or (request.client and request.client.host)
    node.public_key = body.public_key
    node.endpoint_host = host
    node.endpoint_port = body.endpoint_port
    node.last_seen_at = utcnow()
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/agent/peers")
def agent_peers(node: AgentNode, session: SessionDep) -> PeersOut:
    """노드에 있어야 할 peer 전체. 에이전트는 이 목록과 실제 WireGuard 설정의 차이만 반영한다."""
    now = utcnow()
    last_seen = node.last_seen_at
    # 5초마다 오는 폴링마다 쓰지 않도록 10초 넘게 지났을 때만 기록한다.
    if last_seen is None or (now - last_seen.replace(tzinfo=now.tzinfo)).total_seconds() > 10:
        node.last_seen_at = now
        session.commit()
    entries = vpn.peer_entries(vpn.authorized_peers(session))
    return PeersOut(revision=vpn.revision(entries), peers=entries)
