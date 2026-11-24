"""토스 토큰 — 메모리에만, 키마다 하나(AR-56 9절). 새로 받으면 앞 토큰이 끊기므로 동시 요청도 하나를 함께 쓴다."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from .errors import MSG_CHANGED, MSG_RATE, StockError

MARGIN_SECONDS = 60.0  # 만료 직전 여유
MAX_ISSUES = 3  # 맥의 다른 도구와 서로 끊는 싸움이 되풀이되지 않게 사람마다 1분에 3번까지만 새로 받는다
ISSUE_WINDOW_SECONDS = 60.0


@dataclass
class _Entry:
    ver: int
    token: str | None = field(default=None, repr=False)
    expires: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


class Tokens:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[int, _Entry] = {}
        self._issues: dict[int, deque[float]] = {}

    def _entry(self, user_id: int, ver: int) -> _Entry:
        with self._lock:
            entry = self._entries.get(user_id)
            if entry is None or entry.ver < ver:
                entry = self._entries[user_id] = _Entry(ver)
            elif entry.ver > ver:  # 그 사이 키를 바꿨다 — 옛 키로 토큰을 받지 않는다
                raise StockError("key_changed", MSG_CHANGED)
            return entry

    def allow(self, user_id: int) -> None:
        """토큰을 새로 받기 직전에 부른다(등록 검증도 센다)."""
        now = self._clock()
        with self._lock:
            times = self._issues.setdefault(user_id, deque())
            while times and now - times[0] >= ISSUE_WINDOW_SECONDS:
                times.popleft()
            if len(times) >= MAX_ISSUES:
                raise StockError("token_limit", MSG_RATE)
            times.append(now)

    def get(self, user_id: int, ver: int, issue: Callable[[], tuple[str, float]]) -> str:
        entry = self._entry(user_id, ver)
        with entry.lock:
            if entry.token is not None and self._clock() < entry.expires:
                return entry.token
            self.allow(user_id)
            token, ttl = issue()
            entry.token, entry.expires = token, self._clock() + ttl - MARGIN_SECONDS
            return token

    def put(self, user_id: int, ver: int, token: str, ttl: float) -> None:
        """등록 검증에 쓴 토큰을 이어 쓴다."""
        entry = self._entry(user_id, ver)
        with entry.lock:
            entry.token, entry.expires = token, self._clock() + ttl - MARGIN_SECONDS

    def drop(self, user_id: int, ver: int, token: str) -> None:
        """방금 쓴 토큰이 캐시의 것과 같을 때만 버린다 — 다른 요청이 이미 새로 받았으면 그것을 쓴다."""
        with self._lock:
            entry = self._entries.get(user_id)
        if entry is None or entry.ver != ver:
            return
        with entry.lock:
            if entry.token == token:
                entry.token = None

    def forget(self, user_id: int, issues: bool = True) -> None:
        """그 사람의 토큰을 메모리에서 없앤다. issues=False(키 교체·삭제)면 새로 받은 횟수는 남긴다."""
        with self._lock:
            self._entries.pop(user_id, None)
            if issues:
                self._issues.pop(user_id, None)

    def known(self, user_id: int) -> bool:
        with self._lock:
            return user_id in self._entries or user_id in self._issues
