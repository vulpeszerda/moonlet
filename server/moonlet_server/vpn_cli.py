"""VPN 노드 관리 CLI. 노드 토큰은 등록할 때 한 번만 보여 주고 서버에는 해시만 남긴다.

uv run python -m moonlet_server.vpn_cli add tokyo-1 --name 도쿄 --country JP
uv run python -m moonlet_server.vpn_cli list
uv run python -m moonlet_server.vpn_cli rotate-token tokyo-1
uv run python -m moonlet_server.vpn_cli disable|enable|remove tokyo-1
"""

import argparse
import re
import sys

from sqlalchemy import select

from . import vpn
from .config import get_settings
from .db import Database
from .models import VpnNode, utcnow

def _print_token(node: VpnNode, token: str, url: str) -> None:
    print(f"노드 토큰(다시 볼 수 없으니 지금 복사하세요): {token}")
    print()
    print("노드(Ubuntu/Debian VPS)에 ops/vpn-node/를 복사한 뒤 root로 실행하고, 토큰을 물으면 위 값을 붙여 넣으세요:")
    # 토큰을 명령줄에 넣으면 셸 기록에 남으므로 명령에는 쓰지 않는다(#833).
    print(f"  MOONLET_URL={url} WG_PORT={node.endpoint_port} ./install.sh")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Moonlet VPN 노드 관리")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="노드 등록(토큰 발급)")
    add.add_argument("node_id")
    add.add_argument("--name", required=True, help="앱에 보일 위치 이름(예: 도쿄)")
    add.add_argument("--country", required=True, help="국가 코드 두 글자(예: JP)")
    add.add_argument("--port", type=int, default=51820, help="WireGuard UDP 포트")
    add.add_argument("--url", default="https://moonlet.stella-forge.com", help="노드가 접속할 Moonlet 서버 주소")

    sub.add_parser("list", help="노드 목록")
    for name in ("rotate-token", "enable", "disable", "remove"):
        p = sub.add_parser(name)
        p.add_argument("node_id")
        if name == "rotate-token":
            p.add_argument("--url", default="https://moonlet.stella-forge.com")

    args = parser.parse_args(argv)
    settings = get_settings()
    db = Database(settings.database_url)
    db.create_all()

    with db.open() as session:
        if args.command == "add":
            if not re.fullmatch(r"[a-z][a-z0-9-]{1,31}", args.node_id):
                raise SystemExit("노드 ID는 영소문자·숫자·하이픈 2~32자입니다(예: tokyo-1)")
            if not re.fullmatch(r"[A-Za-z]{2}", args.country):
                raise SystemExit("국가 코드는 두 글자입니다(예: JP)")
            if session.get(VpnNode, args.node_id):
                raise SystemExit(f"이미 있는 노드입니다: {args.node_id}")
            token = vpn.new_node_token()
            node = VpnNode(
                id=args.node_id,
                name=args.name,
                country=args.country.upper(),
                token_hash=vpn.hash_token(token),
                endpoint_port=args.port,
            )
            session.add(node)
            session.commit()
            print(f"등록 완료: {node.id} ({node.name}, {node.country})")
            _print_token(node, token, args.url)
            return 0

        if args.command == "list":
            nodes = session.scalars(select(VpnNode).order_by(VpnNode.id)).all()
            if not nodes:
                print("등록된 노드가 없습니다")
            now = utcnow()
            for n in nodes:
                state = "온라인" if vpn.is_online(n, now, settings.vpn_node_online_seconds) else "오프라인"
                if not n.enabled:
                    state = "꺼짐"
                print(f"{n.id:<16} {n.name:<10} {n.country}  {state:<5} {vpn.endpoint(n) or '-'}  last_seen={n.last_seen_at}")
            return 0

        node = session.get(VpnNode, args.node_id)
        if node is None:
            raise SystemExit(f"없는 노드입니다: {args.node_id}")
        if args.command == "rotate-token":
            token = vpn.new_node_token()
            node.token_hash = vpn.hash_token(token)
            session.commit()
            print("토큰을 바꿨습니다. 노드의 /etc/moonlet-vpn/agent.env NODE_TOKEN 줄을 고친 뒤 에이전트를 재시작하세요(systemctl restart moonlet-vpn-agent).")
            _print_token(node, token, args.url)
        elif args.command in ("enable", "disable"):
            node.enabled = args.command == "enable"
            session.commit()
            print(f"{node.id}: {'켬' if node.enabled else '끔'}")
        elif args.command == "remove":
            session.delete(node)
            session.commit()
            print(f"{node.id}: 삭제했습니다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
