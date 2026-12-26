"""미리보기(임시 서버 열기, 집주인 지시 LEADER-1472 · 설계 AR-69 PR-1) — 그리핀 세션이 맥미니에서 띄운 개발 서버를 바깥 주소로 잇는 관문.

- 등록: 그리핀 세션의 MCP 도구 `moonlet_preview`(preview_mcp.py → `/v1/hook/preview`)가 포트 숫자만 준다. 엔진은 그 포트를 듣는
  프로세스의 작업 폴더(cwd)가 그 세션의 레포·worktree 안인지, 막아 둔 포트가 아닌지 보고 등록한다. 넘길 곳은 늘 루프백(127.0.0.1, 없으면 ::1).
- 주소: 미리보기마다 `pv-<id>.<preview_domain>`(집주인 결정 UP-443 A). 터널 와일드카드 규칙이 관문 `127.0.0.1:<preview_port>`로 보낸다(별도 ops).
- 인증: 관문은 Moonlet 서버가 권한(`preview`, UP-444 C)을 확인하고 엔진에서 받아 간 60초짜리 한 번 쓰는 표만 믿는다.
  `/__moonlet/open?t=<표>` → 그 주소 전용 쿠키 `__Host-mlpv`(Domain 없음·HttpOnly·Secure·SameSite=Lax) → 그 뒤는 쿠키로.
  Moonlet 로그인 토큰은 미리보기 주소로 가지 않는다. 공개 링크(UP-445 A, `/__moonlet/share?k=`, 만료 1~24시간 필수)는 서버 토큰 API로만
  만든다(서버가 집주인만 허락, PR-2) — 그리핀 도구·훅 토큰으로는 못 만든다. 끊거나 미리보기가 닫히면 그 링크로 받은 쿠키도 무효.
- 넘길 때: `Host`를 `localhost:<포트>`로 바꿔 쓰고(원래 이름은 X-Forwarded-Host), `Authorization`·`Cf-Access-*`·관문 쿠키를 지우고,
  모든 응답에 `Cache-Control: private, no-store`, 개발 서버의 `Location: http://localhost:<포트>/…`는 미리보기 주소로.
- 수명: 30분 미사용(요청·열린 WebSocket 없음) · 등록 12시간 · 세션 닫힘 · 개발 서버 5분 넘게 꺼짐 중 하나면 닫는다. 목록은 메모리에만
  (엔진을 다시 켜면 모두 사라진다 — 임시라는 뜻). 세션을 닫으면 그 미리보기의 개발 서버 프로세스도 끈다: `nohup … &`로 띄운 서버는
  세션을 닫아도 살아남는 것을 실측했다(DV-22114).
"""

import asyncio
import contextlib
import hmac
import html
import logging
import os
import re
import secrets
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs

import httpx

log = logging.getLogger(__name__)

PREFIX = "pv-"
COOKIE = "__Host-mlpv"
OPEN_PATH = "/__moonlet/open"
SHARE_PATH = "/__moonlet/share"
APP_LINK = "moonlet://preview?id={id}"  # 앱의 미리보기 화면(/UX가 route `preview`로 정함, LEADER-1475)
PUBLIC_MAX_HOURS = 24  # 공개 링크 만료 상한(UP-445 A — 기본 1시간·최대 24시간, 고르는 값은 서버·앱이 정한다)
TICKET_TTL = 60.0
IDLE = 30 * 60.0
MAX_AGE = 12 * 60 * 60.0
DOWN_LIMIT = 5 * 60.0
SWEEP_EVERY = 30.0
LSOF = "/usr/sbin/lsof"  # launchd 엔진의 PATH에 /usr/sbin이 없을 수 있어 절대 경로
ID_RE = re.compile(r"^[a-z0-9]{8}$")
TITLE_MAX = 60
# 열 수 없는 포트(설계 6절): ssh · Moonlet 서버 · 원격 조종 로컬 창구 · Caddy · 같은 터널의 다른 서비스 · cloudflared 진단.
# 엔진 포트·관문 포트는 설정값이라 Previews가 더한다
BLOCKED_PORTS = frozenset({22, 8443, 8765, 8780, 8790, 8792, 20000, 20241})
HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
                 "transfer-encoding", "upgrade", "host"})
DROP_REQ = frozenset({"authorization", "cookie"})  # cookie는 관문 쿠키만 빼고 다시 넣는다


@dataclass
class Preview:
    id: str
    sid: int
    port: int
    title: str
    pids: tuple[int, ...]
    host: str  # 루프백 주소(127.0.0.1 또는 ::1)
    created: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    ws: int = 0
    down_since: float | None = None
    cookies: set = field(default_factory=set)
    # 공개 링크(로그인 없이, UP-445 A — 집주인이 앱에서만, 서버 토큰 API로만): (링크 값, 만료 시각) · 그 링크로 받은 쿠키 → 만료 시각
    public: tuple[str, float] | None = None
    public_cookies: dict = field(default_factory=dict)


def lsof_listeners(port: int) -> list[int]:
    """그 TCP 포트를 듣는(LISTEN) 프로세스 번호. lsof가 없거나 실패하면 빈 목록."""
    try:
        out = subprocess.run([LSOF, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fp"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted({int(ln[1:]) for ln in out.splitlines() if ln.startswith("p") and ln[1:].isdigit()})


def lsof_cwd(pid: int) -> str | None:
    """프로세스의 작업 폴더. 못 읽으면 None."""
    try:
        out = subprocess.run([LSOF, "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return next((ln[1:] for ln in out.splitlines() if ln.startswith("n")), None)


def inside(path: str, roots: list[str]) -> bool:
    real = Path(path).resolve()
    for r in roots:
        root = Path(r).resolve()
        if real == root or root in real.parents:
            return True
    return False


async def reachable(port: int) -> str | None:
    """그 포트에 붙는 루프백 주소(127.0.0.1 먼저, 안 되면 ::1 — Vite 기본 `localhost`는 ::1에만 묶이기도 한다). 둘 다 안 되면 None."""
    for host in ("127.0.0.1", "::1"):
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(host, port), 1.0)
        except (OSError, TimeoutError):
            continue
        w.close()
        with contextlib.suppress(OSError):
            await w.wait_closed()
        return host
    return None


class Previews:
    """미리보기 등록 목록·표·쿠키·수명(메모리만). emit(sid, text, data)는 세션 대화에 알림 줄을 낸다."""

    def __init__(self, domain: str, blocked: set[int] | frozenset = frozenset(), emit=None,
                 listeners=lsof_listeners, cwd_of=lsof_cwd):
        self.domain = domain.lower().strip(".")
        self.blocked = BLOCKED_PORTS | set(blocked)
        self.emit = emit or (lambda sid, text, data: None)
        self.listeners, self.cwd_of = listeners, cwd_of
        self.items: dict[str, Preview] = {}
        self.tickets: dict[str, tuple[str, float]] = {}
        self.idle, self.max_age, self.down_limit = IDLE, MAX_AGE, DOWN_LIMIT

    # ── 주소 ──
    def host_of(self, p: Preview) -> str:
        return f"{PREFIX}{p.id}.{self.domain}"

    def url_of(self, p: Preview) -> str:
        return f"https://{self.host_of(p)}"

    def by_host(self, raw: str) -> Preview | None:
        host = (raw or "").lower().split(":", 1)[0]
        label, dot, rest = host.partition(".")
        if not dot or rest != self.domain or not label.startswith(PREFIX):
            return None
        pid = label[len(PREFIX):]
        return self.items.get(pid) if ID_RE.match(pid) else None

    def view(self, p: Preview) -> dict:
        self._expire_public(p)
        return {"id": p.id, "session": p.sid, "title": p.title, "port": p.port, "url": self.url_of(p),
                "app_link": APP_LINK.format(id=p.id), "created": p.created, "last_seen": p.last_seen,
                "expires_at": p.created + self.max_age, "websockets": p.ws, "down": p.down_since is not None,
                "public_expires_at": p.public[1] if p.public else None}

    # ── 등록 ──
    async def open(self, sid: int, port, title: str, roots: list[str]) -> dict:
        """포트 하나를 미리보기로 등록한다. 거절은 {ok: False, error}(도구가 그대로 전한다)."""
        if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
            return {"ok": False, "error": "port는 1024~65535 사이 숫자 하나다(주소는 받지 않는다 — 늘 이 맥미니의 루프백으로 넘긴다)"}
        if port in self.blocked:
            return {"ok": False, "error": f"포트 {port}는 Moonlet·다른 서비스가 쓰는 막아 둔 포트라 열 수 없다. 개발 서버를 다른 포트로 띄워라"}
        for p in self.items.values():
            if p.sid == sid and p.port == port:
                return {"ok": True, "already": True, **self.view(p)}
        pids = await asyncio.to_thread(self.listeners, port)
        if not pids:
            return {"ok": False, "error": f"포트 {port}를 듣는 프로세스가 없다. 개발 서버를 먼저 띄우고 다시 불러라"}
        for pid in pids:
            cwd = await asyncio.to_thread(self.cwd_of, pid)
            if cwd is None:
                return {"ok": False, "error": f"포트 {port}를 듣는 프로세스(pid {pid})의 작업 폴더를 읽지 못해 열 수 없다"}
            if not inside(cwd, roots):
                return {"ok": False, "error": f"포트 {port}의 프로세스는 이 세션 폴더 밖({cwd})에서 돈다. 이 세션 폴더 안에서 띄운 서버만 열 수 있다"}
        host = await reachable(port)
        if host is None:
            return {"ok": False, "error": f"포트 {port}가 루프백(127.0.0.1·::1)에서 연결을 받지 않는다"}
        pid = secrets.token_hex(4)
        while pid in self.items:
            pid = secrets.token_hex(4)
        name = " ".join(str(title or "").split())[:TITLE_MAX] or f"포트 {port}"
        p = Preview(pid, sid, port, name, tuple(pids), host)
        self.items[pid] = p
        log.info("미리보기 열림 %s 세션 %s 포트 %s", pid, sid, port)
        self.emit(sid, f"🌐 미리보기 열림 — {name}(포트 {port}). 앱의 미리보기 화면에서 열어요",
                  {"preview": pid, "preview_state": "open", "title": name, "port": port})  # title·port: 대화 카드(PR-2)
        return {"ok": True, **self.view(p)}

    def close(self, pid: str, why: str) -> Preview | None:
        p = self.items.pop(pid, None)
        if p is None:
            return None
        self.tickets = {t: v for t, v in self.tickets.items() if v[0] != pid}
        log.info("미리보기 닫힘 %s 세션 %s: %s", pid, p.sid, why)
        self.emit(p.sid, f"🌐 미리보기를 닫았어요 — {p.title}: {why}",
                  {"preview": pid, "preview_state": "closed", "title": p.title, "port": p.port})
        return p

    def of_session(self, sid: int) -> list[Preview]:
        return [p for p in self.items.values() if p.sid == sid]

    async def close_session(self, sid: int, kill: bool = True) -> int:
        """세션을 닫을 때: 그 세션 미리보기를 모두 닫고, 등록 때의 프로세스가 아직 그 포트를 들으면 SIGTERM으로 끈다."""
        n = 0
        for p in self.of_session(sid):
            self.close(p.id, "세션을 닫았어요")
            n += 1
            if not kill:
                continue
            now = await asyncio.to_thread(self.listeners, p.port)
            for pid in set(now) & set(p.pids):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, signal.SIGTERM)
                    log.info("미리보기 %s: 세션 %s를 닫아 개발 서버 pid %s를 끔", p.id, sid, pid)
        return n

    # ── 표·쿠키 ──
    def ticket(self, pid: str) -> dict | None:
        p = self.items.get(pid)
        if p is None:
            return None
        now = time.time()
        self.tickets = {t: v for t, v in self.tickets.items() if v[1] > now}
        t = secrets.token_urlsafe(32)
        self.tickets[t] = (pid, now + TICKET_TTL)
        return {"ticket": t, "expires_in": int(TICKET_TTL), "url": f"{self.url_of(p)}{OPEN_PATH}?t={t}"}

    def redeem(self, p: Preview, t: str) -> str | None:
        """표를 한 번 쓰고 그 미리보기 전용 쿠키 값을 준다. 다른 미리보기의 표·지난 표·쓴 표는 None."""
        hit = self.tickets.pop(t, None) if t else None
        if hit is None or hit[0] != p.id or hit[1] < time.time():
            return None
        c = secrets.token_urlsafe(32)
        p.cookies.add(c)
        return c

    def has_cookie(self, p: Preview, value: str | None) -> bool:
        """로그인 쿠키(표로 받은 것) 또는 아직 살아 있는 공개 링크로 받은 쿠키인가."""
        if not value:
            return False
        if any(hmac.compare_digest(value, c) for c in p.cookies):
            return True
        self._expire_public(p)
        return any(hmac.compare_digest(value, c) for c in p.public_cookies)

    # ── 공개 링크(서버 토큰 API로만 — 그리핀 도구에는 없다, UP-445 A) ──
    def make_public(self, pid: str, hours) -> dict | None:
        """로그인 없이 여는 링크를 만든다(있으면 바꾸고 옛 링크·그 쿠키는 끊는다). 만료는 1~24시간 필수. 없는 미리보기 None, 틀린 값 ValueError."""
        p = self.items.get(pid)
        if p is None:
            return None
        if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= PUBLIC_MAX_HOURS:
            raise ValueError(f"만료는 1~{PUBLIC_MAX_HOURS}시간 사이 정수로 골라야 해요")
        p.public_cookies.clear()
        p.public = (secrets.token_urlsafe(32), time.time() + hours * 3600)
        log.info("미리보기 %s 공개 링크 만듦(%s시간)", pid, hours)
        return {"url": f"{self.url_of(p)}{SHARE_PATH}?k={p.public[0]}", "expires_at": p.public[1]}

    def public_url(self, p: Preview) -> str | None:
        """살아 있는 공개 링크 주소 — 서버 토큰 목록 API(앱의 [공개 링크 다시 공유])에만 싣는다. view()에 넣지 않는다:
        view()는 그리핀 도구(open·list) 답에도 실려, 넣으면 AI가 공개 링크를 받게 된다(UP-445 A)."""
        self._expire_public(p)
        return f"{self.url_of(p)}{SHARE_PATH}?k={p.public[0]}" if p.public else None

    def revoke_public(self, pid: str) -> bool:
        """공개 링크를 끊는다(그 링크로 받은 쿠키도). 없는 미리보기 False."""
        p = self.items.get(pid)
        if p is None:
            return False
        if p.public:
            log.info("미리보기 %s 공개 링크 끊음", pid)
        p.public = None
        p.public_cookies.clear()
        return True

    def redeem_public(self, p: Preview, k: str) -> tuple[str, int] | None:
        """공개 링크 값을 쿠키로(여러 사람이 같은 링크를 연다 — 한 번 쓰는 표와 다름). (쿠키 값, 남은 초) 또는 None."""
        self._expire_public(p)
        if not p.public or not k or not hmac.compare_digest(k, p.public[0]):
            return None
        c = secrets.token_urlsafe(32)
        p.public_cookies[c] = p.public[1]
        return c, max(1, int(p.public[1] - time.time()))

    @staticmethod
    def _expire_public(p: Preview) -> None:
        if p.public and p.public[1] <= time.time():
            p.public = None
            p.public_cookies.clear()

    # ── 수명 ──
    async def sweep(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        for p in list(self.items.values()):
            self._expire_public(p)
            if now - p.created >= self.max_age:
                self.close(p.id, f"연 지 {int(self.max_age // 3600)}시간이 지났어요. 계속 보려면 다시 열어요")
                continue
            if p.ws == 0 and now - p.last_seen >= self.idle:
                self.close(p.id, f"{int(self.idle // 60)}분 동안 아무도 보지 않았어요")
                continue
            if await reachable(p.port) is None:
                p.down_since = p.down_since or now
                if now - p.down_since >= self.down_limit:
                    self.close(p.id, f"개발 서버가 {int(self.down_limit // 60)}분 넘게 꺼져 있어요")
            else:
                p.down_since = None

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_EVERY)
            try:
                await self.sweep()
            except Exception:  # noqa: BLE001 — 수명 감시가 죽으면 미리보기가 영영 안 닫힌다
                log.exception("미리보기 수명 감시 실패")


# ── 관문(ASGI) ──
# 관문 안내 페이지 — Moonlet 빈 화면과 같은 꼴(아이콘 · 굵은 한 줄 · 회색 설명, UX 명세 DV-22131 4절). 아이콘은 Material Symbols `language`
_GLOBE = ("<svg width=48 height=48 viewBox='0 -960 960 960' fill='currentColor' aria-hidden=true><path d='M480-80q-82 0-155-31.5t-127.5-86Q143"
          "-252 111.5-325T80-480q0-83 31.5-155.5t86-127Q252-817 325-848.5T480-880q83 0 155.5 31.5t127 86q54.5 54.5 86 127T880-480q0 82-31.5 "
          "155t-86 127.5q-54.5 54.5-127 86T480-80Zm0-82q26-36 45-75t31-83H404q12 44 31 83t45 75Zm-104-16q-18-33-31.5-68.5T322-320H204q29 50 72.5 "
          "87t99.5 55Zm208 0q56-18 99.5-55t72.5-87H638q-9 38-22.5 73.5T584-178ZM170-400h136q-3-20-4.5-39.5T300-480q0-21 1.5-40.5T306-560H170q-5 "
          "20-7.5 39.5T160-480q0 21 2.5 40.5T170-400Zm216 0h188q3-20 4.5-39.5T580-480q0-21-1.5-40.5T574-560H386q-3 20-4.5 39.5T380-480q0 21 1.5 "
          "40.5T386-400Zm268 0h136q5-20 7.5-39.5T800-480q0-21-2.5-40.5T790-560H654q3 20 4.5 39.5T660-480q0 21-1.5 40.5T654-400Zm-16-240h118q-29-50"
          "-72.5-87T584-782q18 33 31.5 68.5T638-640Zm-234 0h152q-12-44-31-83t-45-75q-26 36-45 75t-31 83Zm-200 0h118q9-38 22.5-73.5T376-782q-56 18"
          "-99.5 55T204-640Z'/></svg>")


def _page(status: int, title: str, text: str) -> tuple[int, list, bytes]:
    body = ("<!doctype html><html lang=ko><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>"
            "body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#fbf8fd;color:#1b1b21;"
            "font-family:-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Noto Sans KR',Roboto,sans-serif}"
            ".e{max-width:320px;padding:24px;text-align:center}.i{color:#5d5e72}.t{font-size:18px;font-weight:700;margin:12px 0 6px}"
            ".d{font-size:14px;line-height:1.5;color:#5d5e72;margin:0}"
            "@media(prefers-color-scheme:dark){body{background:#131318;color:#e4e1e9}.i,.d{color:#c6c5dd}}</style>"
            f"<div class=e><div class=i>{_GLOBE}</div><p class=t>{html.escape(title)}</p><p class=d>{html.escape(text)}</p></div></html>").encode()
    return status, [(b"content-type", b"text/html; charset=utf-8"), (b"cache-control", b"private, no-store")], body


def _cookies(raw: str) -> tuple[str | None, str]:
    """요청 Cookie 머리글에서 관문 쿠키 값을 꺼내고, 나머지(개발 서버 것)를 돌려준다."""
    mine, rest = None, []
    for part in raw.split(";"):
        name, _, value = part.strip().partition("=")
        if not name:
            continue
        if name == COOKIE:
            mine = value
        else:
            rest.append(f"{name}={value}")
    return mine, "; ".join(rest)


def _headers(scope) -> list[tuple[str, str]]:
    return [(k.decode("latin-1").lower(), v.decode("latin-1")) for k, v in scope.get("headers", [])]


def upstream_headers(hdrs: list[tuple[str, str]], p: Preview, public_host: str) -> tuple[list[tuple[str, str]], str | None]:
    """개발 서버로 보낼 머리글과 관문 쿠키 값: hop·Authorization·Cf-Access-*·관문 쿠키를 지우고 Host를 루프백으로 바꿔 쓴다."""
    out, mine = [], None
    for k, v in hdrs:
        if k == "cookie":
            mine, rest = _cookies(v)
            if rest:
                out.append(("cookie", rest))
            continue
        if k in HOP or k in DROP_REQ or k.startswith("cf-access-") or k.startswith("sec-websocket-"):
            continue
        out.append((k, v))
    out += [("host", f"localhost:{p.port}"), ("x-forwarded-host", public_host), ("x-forwarded-proto", "https")]
    return out, mine


def fix_location(value: str, p: Preview, public: str) -> str:
    for base in (f"http://localhost:{p.port}", f"http://127.0.0.1:{p.port}", f"http://[::1]:{p.port}"):
        if value == base or value.startswith(base + "/") or value.startswith(base + "?"):
            return public + value[len(base):]
    return value


def gateway_app(get_previews):
    """관문 ASGI 앱. get_previews()는 엔진의 Previews(엔진이 아직 안 떴으면 None)."""
    client: dict = {}

    def http_client() -> httpx.AsyncClient:
        if "c" not in client:
            client["c"] = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=5.0), follow_redirects=False, trust_env=False)
        return client["c"]

    async def respond(send, page) -> None:
        status, headers, body = page
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    if "c" in client:
                        await client["c"].aclose()
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        hdrs = _headers(scope)
        public_host = next((v for k, v in hdrs if k == "host"), "")
        pv = get_previews()
        p = pv.by_host(public_host) if pv is not None else None
        if scope["type"] == "websocket":
            await websocket(scope, receive, send, pv, p, hdrs, public_host)
            return
        if p is None:
            await respond(send, _page(404, "미리보기가 닫혔어요", "Moonlet 앱의 미리보기 화면에서 다시 열어 주세요."))
            return
        path, query = scope.get("path") or "/", scope.get("query_string", b"").decode("latin-1")
        if path in (OPEN_PATH, SHARE_PATH):
            left = max(1, int(p.created + pv.max_age - time.time()))
            if path == OPEN_PATH:
                c = pv.redeem(p, (parse_qs(query).get("t") or [""])[0])
                age = left
                bad = ("링크가 지났어요", "이 링크는 한 번만, 1분 안에만 열려요. Moonlet 앱에서 다시 열어 주세요.")
            else:
                got = pv.redeem_public(p, (parse_qs(query).get("k") or [""])[0])
                c, age = (got[0], min(left, got[1])) if got else (None, 0)
                bad = ("링크가 끊겼어요", "만료됐거나 끊긴 공개 링크예요. 링크를 보낸 사람에게 다시 받아 주세요.")
            if c is None:
                await respond(send, _page(403, *bad))
                return
            p.last_seen = time.time()
            cookie = f"{COOKIE}={c}; Path=/; Max-Age={age}; Secure; HttpOnly; SameSite=Lax"
            await send({"type": "http.response.start", "status": 302, "headers": [
                (b"location", b"/"), (b"set-cookie", cookie.encode()), (b"cache-control", b"private, no-store")]})
            await send({"type": "http.response.body", "body": b""})
            return
        out, mine = upstream_headers(hdrs, p, public_host)
        if not pv.has_cookie(p, mine):
            await respond(send, _page(401, "로그인이 필요해요", "Moonlet 앱의 미리보기 화면에서 열어 주세요."))
            return
        p.last_seen = time.time()
        await proxy_http(scope, receive, send, p, out, f"https://{public_host}", path, query)

    async def proxy_http(scope, receive, send, p, out, public, path, query):
        async def body():
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                if msg.get("body"):
                    yield msg["body"]
                if not msg.get("more_body"):
                    return

        has_body = any(k in ("content-length", "transfer-encoding") for k, _ in _headers(scope))
        if any(k == "transfer-encoding" for k, _ in _headers(scope)):
            out = [(k, v) for k, v in out if k != "content-length"]
        host = f"[{p.host}]" if ":" in p.host else p.host
        url = f"http://{host}:{p.port}{path}" + (f"?{query}" if query else "")
        c = http_client()
        try:
            req = c.build_request(scope["method"], url, headers=out, content=body() if has_body else None)
            resp = await c.send(req, stream=True)
        except httpx.HTTPError:
            p.down_since = p.down_since or time.time()
            await respond(send, _page(502, "개발 서버가 꺼져 있어요", "그리핀 대화에서 서버를 다시 띄워 달라고 해 주세요. 5분 넘게 꺼져 있으면 미리보기가 닫혀요."))
            return
        p.down_since = None
        try:
            headers = []
            for k, v in resp.headers.raw:
                name = k.decode("latin-1").lower()
                if name in HOP or name == "cache-control":
                    continue
                if name == "location":
                    v = fix_location(v.decode("latin-1"), p, public).encode("latin-1")
                headers.append((k, v))
            headers.append((b"cache-control", b"private, no-store"))
            await send({"type": "http.response.start", "status": resp.status_code, "headers": headers})
            async for chunk in resp.aiter_raw():
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            await resp.aclose()

    async def websocket(scope, receive, send, pv, p, hdrs, public_host):
        from websockets.asyncio.client import connect
        from websockets.exceptions import WebSocketException

        msg = await receive()
        if msg["type"] != "websocket.connect":
            return
        out, mine = upstream_headers(hdrs, p, public_host) if p is not None else ([], None)
        if p is None or not pv.has_cookie(p, mine):
            await send({"type": "websocket.close", "code": 1008})
            return
        origin = next((v for k, v in out if k == "origin"), None)
        extra = [(k, v) for k, v in out if k not in ("host", "origin", "user-agent")]
        host = f"[{p.host}]" if ":" in p.host else p.host
        qs = scope.get("query_string", b"").decode("latin-1")
        url = f"ws://{host}:{p.port}{scope.get('path') or '/'}" + (f"?{qs}" if qs else "")
        try:
            up = await connect(url, additional_headers=extra, origin=origin, subprotocols=scope.get("subprotocols") or None,
                               open_timeout=10, max_size=None, compression=None, user_agent_header=None)
        except (OSError, TimeoutError, WebSocketException):
            await send({"type": "websocket.close", "code": 1011})
            return
        await send({"type": "websocket.accept", "subprotocol": up.subprotocol})
        p.ws += 1
        p.last_seen = time.time()

        async def down_to_up():
            while True:
                m = await receive()
                if m["type"] == "websocket.disconnect":
                    return
                p.last_seen = time.time()
                if m.get("text") is not None:
                    await up.send(m["text"])
                elif m.get("bytes") is not None:
                    await up.send(m["bytes"])

        async def up_to_down():
            async for m in up:
                p.last_seen = time.time()
                await send({"type": "websocket.send", **({"text": m} if isinstance(m, str) else {"bytes": m})})
            with contextlib.suppress(Exception):
                await send({"type": "websocket.close", "code": up.close_code or 1000})

        tasks = [asyncio.ensure_future(down_to_up()), asyncio.ensure_future(up_to_down())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await up.close()
            p.ws = max(0, p.ws - 1)
            p.last_seen = time.time()

    return app
