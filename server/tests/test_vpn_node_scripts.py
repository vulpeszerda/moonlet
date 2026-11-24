"""VPN 노드 스크립트(ops/vpn-node) 시험 — 내부망·IMDS 차단 규칙 순서, 설치 입력값 검사, 에이전트 https (#833).

iptables를 실제로 돌리지 않고, wg0.conf의 PostUp/PostDown을 -I/-A/-D 그대로 흉내 내 최종 체인 순서를 본다.
"""

import importlib.util
import ipaddress
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from moonlet_server import vpn_cli

NODE_DIR = Path(__file__).resolve().parents[2] / "ops" / "vpn-node"
IFACE = "wg0"


def render(port: str = "51820") -> list[tuple[str, str]]:
    out = subprocess.run(
        ["sh", str(NODE_DIR / "render-wg-conf.sh"), "/etc/moonlet-vpn/private.key", port],
        env={**os.environ, "OUT_IF": "eth0"},
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    hooks = []
    for line in out.splitlines():
        key, sep, value = line.partition(" = ")
        if sep and key in ("PostUp", "PostDown"):
            hooks.append((key, value.removesuffix(" || true").replace("%i", IFACE)))
    return hooks


def apply(chains: dict, command: str) -> None:
    args = shlex.split(command)
    if args[0] not in ("iptables", "ip6tables"):
        return
    tool, rest = args[0], args[1:]
    table = "filter"
    if rest[0] == "-t":
        table, rest = rest[1], rest[2:]
    op, chain, spec = rest[0], rest[1], tuple(rest[2:])
    rules = chains.setdefault((tool, table, chain), [])
    if op == "-I":
        rules.insert(0, spec)
    elif op == "-A":
        rules.append(spec)
    elif op == "-D":
        assert spec in rules, f"PostDown이 없는 규칙을 지움: {command}"
        rules.remove(spec)


def chains_after(hooks, kinds=("PostUp",)) -> dict:
    chains: dict = {}
    for kind, command in hooks:
        if kind in kinds:
            apply(chains, command)
    return chains


def first_match(rules, *, iface_in=None, iface_out=None, dst=None, proto=None, established=False) -> str:
    """패킷에 처음 맞는 규칙의 -j 값. 쓰이는 조건(-i·-o·-d·-p·conntrack)만 본다."""
    for spec in rules:
        opts = dict(zip(spec[::2], spec[1::2]))
        if "-i" in opts and opts["-i"] != iface_in:
            continue
        if "-o" in opts and opts["-o"] != iface_out:
            continue
        if "-d" in opts and ipaddress.ip_address(dst) not in ipaddress.ip_network(opts["-d"]):
            continue
        if "-p" in opts and opts["-p"] != proto:
            continue
        if "--ctstate" in opts and not established:
            continue
        return opts["-j"]
    return "(정책)"


def test_forward_blocks_internal_networks_before_accept():
    rules = chains_after(render())[("iptables", "filter", "FORWARD")]
    for dst in ("169.254.169.254", "10.0.0.5", "172.31.0.2", "192.168.1.1", "100.100.100.100"):
        assert first_match(rules, iface_in=IFACE, iface_out="eth0", dst=dst, proto="tcp") == "DROP", dst
    for dst in ("1.1.1.1", "8.8.8.8", "142.250.196.110"):
        assert first_match(rules, iface_in=IFACE, iface_out="eth0", dst=dst, proto="udp") == "ACCEPT", dst
    # 기기끼리는 그대로 막히고, 인터넷의 응답은 기기로 돌아간다.
    assert first_match(rules, iface_in=IFACE, iface_out=IFACE, dst="10.66.0.3", proto="tcp") == "DROP"
    assert first_match(rules, iface_in="eth0", iface_out=IFACE, dst="10.66.0.3", proto="tcp", established=True) == "ACCEPT"


def test_forward_v6_blocks_link_local_and_ula():
    rules = chains_after(render())[("ip6tables", "filter", "FORWARD")]
    for dst in ("fe80::1", "fd00:ec2::254", "fd66:6d6f:6f6e::3"):
        assert first_match(rules, iface_in=IFACE, iface_out="eth0", dst=dst, proto="tcp") == "DROP", dst
    assert first_match(rules, iface_in=IFACE, iface_out="eth0", dst="2606:4700:4700::1111", proto="udp") == "ACCEPT"


def test_input_from_tunnel_only_icmp_and_replies():
    chains = chains_after(render())
    for tool, icmp in (("iptables", "icmp"), ("ip6tables", "ipv6-icmp")):
        rules = chains[(tool, "filter", "INPUT")]
        assert first_match(rules, iface_in=IFACE, dst="10.66.0.1" if tool == "iptables" else "fd66:6d6f:6f6e::1", proto="tcp") == "DROP"
        assert first_match(rules, iface_in=IFACE, proto=icmp) == "ACCEPT"
        assert first_match(rules, iface_in=IFACE, proto="tcp", established=True) == "ACCEPT"
    # WireGuard 포트는 바깥 인터페이스로 계속 받는다(핸드셰이크).
    v4 = chains[("iptables", "filter", "INPUT")]
    assert ("-p", "udp", "--dport", "51820", "-j", "ACCEPT") in v4
    assert first_match(v4, iface_in="eth0", proto="udp") == "ACCEPT"


def test_post_down_removes_every_rule():
    chains = chains_after(render(), kinds=("PostUp", "PostDown"))
    assert {key: rules for key, rules in chains.items() if rules} == {}


def test_render_rejects_non_numeric_port():
    result = subprocess.run(
        ["sh", str(NODE_DIR / "render-wg-conf.sh"), "/k", "51820; reboot"],
        env={**os.environ, "OUT_IF": "eth0"},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0


def run_install(**env) -> subprocess.CompletedProcess:
    base = {"PATH": os.environ["PATH"], "MOONLET_URL": "https://moonlet.example.com", "NODE_TOKEN": "abc_DEF-123"}
    return subprocess.run(
        ["sh", str(NODE_DIR / "install.sh")], env={**base, **env}, capture_output=True, text=True, stdin=subprocess.DEVNULL
    )


@pytest.mark.skipif(os.geteuid() == 0, reason="root면 검사를 통과한 뒤 실제 설치를 시작한다")
@pytest.mark.parametrize(
    "env, message",
    [
        ({"MOONLET_URL": "http://moonlet.example.com"}, "https://"),
        ({"MOONLET_URL": "https://x.example.com\nNODE_TOKEN=evil"}, "쓸 수 없는 글자"),
        ({"WG_PORT": "51820; reboot"}, "WG_PORT"),
        ({"WG_PORT": "70000"}, "WG_PORT"),
        ({"ENDPOINT_HOST": "1.2.3.4$(id)"}, "ENDPOINT_HOST"),
    ],
)
def test_install_rejects_bad_input(env, message):
    result = run_install(**env)
    assert result.returncode == 1
    assert message in result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root면 실제 설치를 시작한다")
def test_install_accepts_valid_input_until_root_check():
    result = run_install(WG_PORT="51821", ENDPOINT_HOST="vpn.example.com")
    assert result.returncode == 1
    assert "root로 실행하세요" in result.stderr


def load_agent():
    spec = importlib.util.spec_from_file_location("moonlet_vpn_agent", NODE_DIR / "agent.py")
    module = importlib.util.module_from_spec(spec)
    # ops/vpn-node에 __pycache__를 남기지 않는다.
    monkey = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = monkey
    return module


def test_agent_requires_https_unless_local_exception():
    agent = load_agent()
    assert agent.url_allowed("https://moonlet.stella-forge.com", allow_http=False)
    assert not agent.url_allowed("http://moonlet.stella-forge.com", allow_http=False)
    assert agent.url_allowed("http://host.docker.internal:8791", allow_http=True)
    assert not agent.url_allowed("ftp://x", allow_http=True)


def test_agent_exits_on_http_url():
    result = subprocess.run(
        ["python3", str(NODE_DIR / "agent.py")],
        env={"PATH": os.environ["PATH"], "MOONLET_URL": "http://example.com", "NODE_TOKEN": "t"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "https" in result.stderr


def test_service_unit_is_sandboxed():
    unit = (NODE_DIR / "moonlet-vpn-agent.service").read_text()
    for line in ("NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=yes", "CapabilityBoundingSet=CAP_NET_ADMIN"):
        assert line in unit


def test_cli_does_not_put_token_on_command_line(capsys):
    node = vpn_cli.VpnNode(id="tokyo-1", name="도쿄", country="JP", token_hash="h", endpoint_port=51820)
    vpn_cli._print_token(node, "SECRET_TOKEN_VALUE", "https://moonlet.example.com")
    lines = capsys.readouterr().out.splitlines()
    command = [line for line in lines if "install.sh" in line]
    assert command and all("SECRET_TOKEN_VALUE" not in line for line in command)
    assert any("SECRET_TOKEN_VALUE" in line for line in lines)  # 한 번은 보여 줘야 복사할 수 있다
