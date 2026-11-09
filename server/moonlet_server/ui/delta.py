"""SDUI 부분 갱신(설계 AR-41 4.2): 노드 key · 내용 지문 h · 요청 have → 응답 same.

화면(ui/screens/)은 노드에 `key`(화면 하나 안에서 겹치지 않는, 데이터에서 나온 이름)만 단다. 나머지는 여기 한 곳에서 한다.
  dedupe(screen)       key가 겹치면 뒤의 것에서 key를 지우고 로그(Compose LazyColumn은 key가 겹치면 앱이 죽는다). 모든 화면에 돈다.
  mark(screen)         key가 있는 노드마다 지문 h(정렬한 JSON의 blake2b 6바이트). 자식 지문이 부모 지문에 들어가 자식이 바뀌면 부모도 바뀐다.
  shrink(screen, have) have의 지문과 같은 노드를 {"type":"same","key":…}로. 지문이 다른 노드는 그 children으로 들어가 같은 자식만 바꾼다.
key를 보는 자리는 화면 body의 노드와 그 아래 children 안뿐이다 — fallback·명령(sheet 등) 안은 보지 않는다(disclosure는 children을
fallback에 한 번 더 싣는다). key가 없는 노드는 지금처럼 통째로 온다. same은 요청에 have가 있을 때만(렌더러 21 앱만 보낸다) 쓴다.
"""

import hashlib
import json
import logging
from typing import Any

log = logging.getLogger(__name__)

KEY_MAX = 64
HAVE_MAX = 2000


def _walk(nodes: list):
    """body·children 안의 노드(dict)를 앞에서부터, 부모 먼저."""
    for n in nodes:
        if isinstance(n, dict):
            yield n
            kids = n.get("children")
            if isinstance(kids, list):
                yield from _walk(kids)


def dedupe(screen: dict[str, Any], route: str = "") -> dict[str, Any]:
    """겹치거나 규칙에 맞지 않는 key(# 시작·64자 넘음·글자 아님)를 지운다. 제자리에서 고친다."""
    seen: set[str] = set()
    for n in _walk(screen.get("body") or []):
        if "key" not in n:
            continue
        k = n["key"]
        if not isinstance(k, str) or not k or k.startswith("#") or len(k) > KEY_MAX or k in seen:
            log.warning("ui key 지움 route=%s key=%r (%s)", route, k, "겹침" if k in seen else "규칙 밖")
            del n["key"]
            continue
        seen.add(k)
    return screen


def _digest(node: dict[str, Any]) -> str:
    raw = json.dumps(node, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.blake2b(raw.encode(), digest_size=6).hexdigest()


def _mark(node: Any) -> Any:
    if not isinstance(node, dict):
        return node
    kids = node.get("children")
    if isinstance(kids, list):
        node = {**node, "children": [_mark(c) for c in kids]}
    if "key" in node:
        node = {k: v for k, v in node.items() if k != "h"}
        node["h"] = _digest(node)
    return node


def mark(screen: dict[str, Any]) -> dict[str, Any]:
    """key가 있는 노드마다 h를 붙인 새 화면(자식부터). 노드를 고치지 않고 새로 만든다 —
    disclosure의 fallback처럼 같은 노드를 두 자리에서 쓰는 곳에 h가 새지 않게."""
    return {**screen, "body": [_mark(n) for n in screen.get("body") or []]}


def _shrink(node: Any, have: dict[str, str], count: list[int]) -> Any:
    if not isinstance(node, dict):
        return node
    k = node.get("key")
    if k is not None and node.get("h") is not None and have.get(k) == node["h"]:
        count[0] += 1
        return {"type": "same", "key": k}
    kids = node.get("children")
    if isinstance(kids, list) and any(isinstance(c, dict) and c.get("key") in have for c in _walk(kids)):
        return {**node, "children": [_shrink(c, have, count) for c in kids]}
    return node


def shrink(screen: dict[str, Any], have: dict[str, str]) -> tuple[dict[str, Any], int]:
    """have(앱이 가진 key → h)와 같은 노드를 same으로 바꾼 새 화면과 바꾼 수. have가 비면 그대로."""
    if not have:
        return screen, 0
    count = [0]
    body = [_shrink(n, have, count) for n in screen.get("body") or []]
    return {**screen, "body": body}, count[0]


def size(obj: Any) -> int:
    """응답 JSON 바이트(압축 전). 크기 로그용 — FastAPI 기본 직렬화와 같은 꼴(ensure_ascii=False, 공백 없음)."""
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str).encode())
