#!/usr/bin/env python3
"""Moonlet VPN 노드 에이전트.

Moonlet 서버에서 이 노드에 있어야 할 peer 목록을 5초마다 가져와 WireGuard 인터페이스에 맞춘다.
서버로 나가는 HTTPS만 쓰므로 노드에는 WireGuard UDP 포트 말고 열 포트가 없다.
표준 라이브러리만 쓴다(노드에 pip 설치 불필요).

설정(환경변수, systemd는 /etc/moonlet-vpn/agent.env):
  MOONLET_URL     Moonlet 서버 주소 (예: https://moonlet.stella-forge.com)
  NODE_TOKEN      vpn_cli add로 발급한 노드 토큰
  WG_IFACE        WireGuard 인터페이스 (기본 wg0)
  WG_PORT         WireGuard UDP 포트 (기본 51820, 앱에 알려 줄 값)
  ENDPOINT_HOST   앱이 접속할 이 노드의 주소. 비우면 공인 IPv4를 스스로 알아낸다.
  MOONLET_ALLOW_HTTP  1이면 http:// 서버 주소도 받는다(로컬 Docker 검증용). 운영 노드에는 두지 않는다.
"""

import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

log = logging.getLogger("moonlet-vpn-agent")

URL = os.environ.get("MOONLET_URL", "").rstrip("/")
TOKEN = os.environ.get("NODE_TOKEN", "")
IFACE = os.environ.get("WG_IFACE", "wg0")
PORT = int(os.environ.get("WG_PORT", "51820"))
ENDPOINT_HOST = os.environ.get("ENDPOINT_HOST", "").strip() or None
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "5"))
# 서버 DB가 바뀌었거나 공인 IP가 바뀐 경우를 위해 주기적으로 다시 알린다.
HELLO_EVERY_SECONDS = 600
# Cloudflare가 기본 Python User-Agent를 봇으로 막는 경우가 있어 명시한다.
USER_AGENT = "moonlet-vpn-agent/1"


class Unauthorized(Exception):
    pass


def wg(*args: str) -> str:
    return subprocess.run(["wg", *args], check=True, capture_output=True, text=True).stdout


def api(method: str, path: str, body: dict | None = None) -> dict | None:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        URL + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Unauthorized() from e
        raise
    return json.loads(raw) if raw else None


def detect_public_ipv4() -> str | None:
    """앱은 IPv4만 되는 망에 있을 수 있으므로 접속 주소는 IPv4로 알린다."""
    try:
        request = urllib.request.Request("https://api.ipify.org", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.read().decode().strip() or None
    except OSError:
        return None


def hello() -> None:
    public_key = wg("show", IFACE, "public-key").strip()
    host = ENDPOINT_HOST or detect_public_ipv4()
    api("POST", "/api/vpn/agent/hello", {"public_key": public_key, "endpoint_host": host, "endpoint_port": PORT})
    log.info("서버에 등록: endpoint=%s:%s", host or "(서버가 본 주소)", PORT)


def current_peers() -> dict[str, set[str]]:
    peers: dict[str, set[str]] = {}
    for line in wg("show", IFACE, "allowed-ips").splitlines():
        key, _, ips = line.partition("\t")
        peers[key] = set() if ips.strip() == "(none)" else set(ips.split())
    return peers


def sync(desired: list[dict]) -> None:
    """서버 목록과 실제 인터페이스의 차이만 반영한다. 매번 실제 상태와 비교하므로 인터페이스가
    다시 올라와(peer가 비어) 있어도 다음 폴링에 복구된다."""
    want = {p["public_key"]: set(p["allowed_ips"]) for p in desired}
    have = current_peers()
    for key, ips in want.items():
        if have.get(key) != ips:
            wg("set", IFACE, "peer", key, "allowed-ips", ",".join(sorted(ips)))
            log.info("peer 추가/갱신: %s… %s", key[:8], ",".join(sorted(ips)))
    for key in have.keys() - want.keys():
        wg("set", IFACE, "peer", key, "remove")
        log.info("peer 제거: %s…", key[:8])


def run() -> None:
    last_hello = 0.0
    last_revision = None
    backoff = POLL_SECONDS
    while True:
        try:
            if time.monotonic() - last_hello > HELLO_EVERY_SECONDS:
                hello()
                last_hello = time.monotonic()
            result = api("GET", "/api/vpn/agent/peers")
            sync(result["peers"])
            if result["revision"] != last_revision:
                log.info("peer 목록 revision=%s (%d개)", result["revision"], len(result["peers"]))
                last_revision = result["revision"]
            backoff = POLL_SECONDS
        except Unauthorized:
            log.error("서버가 노드 토큰을 거부했습니다(vpn_cli rotate-token 후 NODE_TOKEN 갱신 필요). 60초 뒤 재시도")
            last_hello = 0.0
            backoff = 60
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
            # 서버·네트워크 장애 중에도 이미 붙어 있는 peer는 그대로 둔다(연결 유지가 우선).
            log.warning("동기화 실패: %s", e)
            backoff = min(backoff * 2, 60)
        time.sleep(backoff)


def url_allowed(url: str, allow_http: bool) -> bool:
    """노드 토큰이 평문으로 나가지 않게 https만 받는다(#833). 로컬 검증만 http 예외."""
    return url.startswith("https://") or (allow_http and url.startswith("http://"))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not URL or not TOKEN:
        log.error("MOONLET_URL과 NODE_TOKEN이 필요합니다")
        return 2
    if not url_allowed(URL, os.environ.get("MOONLET_ALLOW_HTTP") == "1"):
        log.error("MOONLET_URL은 https://여야 합니다(로컬 검증만 MOONLET_ALLOW_HTTP=1)")
        return 2
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
