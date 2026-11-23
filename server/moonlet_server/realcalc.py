"""부동산계산기 API 서버 프록시(LEADER-1031 1단계, DV-1669).

`부동산계산기.com` 공식 API(`https://calcapi.fran.kr/v1/<slug>`)를 Moonlet 서버가 키를 붙여 대신 부른다.
화면 코드는 `await realcalc.calculate(slug, params)` 한 번으로 쓴다 — 예외를 던지지 않고 늘 `Result`를 돌린다.

- 키: Settings `realcalc_api_key`(비밀 저장소 `MOONLET_REALCALC_API_KEY`). 응답·로그·예외·화면 어디에도 내보내지 않는다.
- 입력: 앱은 금액을 모두 만원으로 준다. 원 단위 칸(`realcalc_spec.SPEC`의 won)만 ×10,000 해서 보낸다.
  true/false → "Y"/"N", 빈 칸은 안 보냄, 반복 입력은 JSON 배열 그대로, 날짜는 8자리 숫자인지 본다.
- 결과: 표 목록 `[{title, rows:[{label, value, note, strong}], columns, cells}]`. 행 키가 적요/값/비고가 아닌 표
  (상환표 등)는 rows 대신 columns(열 이름)·cells(줄마다 열 값)에 담는다. label·note·basis는 HTML이 섞인 원문이라
  화면은 `html_spans`·`html_text`로 다듬어 그린다.
- 한도(1시간 500회·하루 3,000회)를 넘으면 안내 글을 돌린다. 같은 입력 캐시는 아직 두지 않는다(티켓 판단).
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from .realcalc_spec import SPEC

log = logging.getLogger(__name__)

API_BASE = "https://calcapi.fran.kr/v1"
TIMEOUT_SECONDS = 10.0
WON_PER_MANWON = 10_000

MSG_RATE_LIMITED = "계산 한도(1시간 500회)를 넘었어요. 잠시 뒤 다시 해 주세요"
MSG_UNAVAILABLE = "계산 서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요"
MSG_UNKNOWN_CALC = "없는 계산기예요"

_STANDARD_ROW_KEYS = {"적요", "값", "비고", "옵션"}


@dataclass
class Result:
    """계산 결과. ok=False면 message(사용자에게 보일 한 줄, toast)만 쓴다."""

    ok: bool
    tables: list[dict] = field(default_factory=list)
    basis: str | None = None
    message: str | None = None


def calculator_slugs() -> list[str]:
    return list(SPEC)


# ---- 입력 다듬기 ----------------------------------------------------------


def _josa(word: str, with_final: str, without: str) -> str:
    """받침이 있으면 with_final(을·은), 없으면 without(를·는). 한글로 안 끝나면 '을(를)'처럼 둘 다."""
    w = re.sub(r"\([^)]*\)$", "", word.strip()).rstrip()
    if w and "가" <= w[-1] <= "힣":
        return with_final if (ord(w[-1]) - 0xAC00) % 28 else without
    return f"{with_final}({without})"


def _need(label: str) -> str:
    return f"{label}{_josa(label, '을', '를')} 적어 주세요"


def _topic(label: str) -> str:
    return f"{label}{_josa(label, '은', '는')}"


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, dict)) and not v)


class _InputError(Exception):
    """부르기 전에 걸린 입력 — message를 그대로 사용자에게 보인다."""


def _number(v: Any, label: str) -> int | float:
    if isinstance(v, bool):
        raise _InputError(f"{_topic(label)} 숫자로 적어 주세요")
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip().replace(",", "")
    try:
        n = float(s)
    except ValueError:
        raise _InputError(f"{_topic(label)} 숫자로 적어 주세요") from None
    return int(n) if n.is_integer() else n


def _scalar(f: dict, v: Any) -> Any:
    """칸 하나를 API가 받는 값으로. 빈 값은 호출 쪽에서 이미 걸렀다."""
    if isinstance(v, bool):
        return "Y" if v else "N"
    if f["date"]:
        s = str(v).strip()
        if not re.fullmatch(r"\d{8}", s):
            raise _InputError(f"{_topic(f['label'])} 20250115처럼 8자리 숫자로 적어 주세요")
        return int(s) if f["type"] == "number" else s
    if f["type"] == "number":
        n = _number(v, f["label"])
        if f["won"]:
            return round(n * WON_PER_MANWON)
        return n
    return v.strip() if isinstance(v, str) else v


def _item(fields: list[dict], raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise _InputError(f"{fields[0]['label']} 입력 형식이 맞지 않아요")
    out = {}
    for f in fields:
        v = raw.get(f["name"])
        if _empty(v):
            if f["required"]:
                raise _InputError(_need(f["label"]))
            continue
        out[f["name"]] = _scalar(f, v)
    return out


def _param(p: dict, v: Any) -> Any:
    kind = p.get("kind")
    if kind is None:
        return _scalar(p, v)
    if not isinstance(v, list):
        raise _InputError(f"{p['label'] or p['fields'][0]['label']} 입력 형식이 맞지 않아요")
    if kind == "items":
        items = [_item(p["fields"], x) for x in v if not _empty(x)]
        return [x for x in items if x]
    if kind == "list":
        return [_scalar(p, x) for x in v if not _empty(x)]
    # list2: 건물마다 층 면적 목록
    rows = []
    for row in v:
        if not isinstance(row, list):
            raise _InputError(f"{p['label']} 입력 형식이 맞지 않아요")
        vals = [_scalar(p, x) for x in row if not _empty(x)]
        if vals:
            rows.append(vals)
    return rows


def prepare(slug: str, params: dict) -> dict:
    """앱 입력(만원 단위) → API 본문. 목록에 없는 칸은 버린다. 입력이 잘못되면 _InputError."""
    out = {}
    for p in SPEC[slug]["params"]:
        v = params.get(p["name"])
        if not _empty(v):
            v = _param(p, v)
        if _empty(v):
            if p["required"]:
                first = p["label"] or next(f["label"] for f in p["fields"] if f["required"])
                raise _InputError(_need(first))
            continue
        out[p["name"]] = v
    return out


# ---- 응답 다듬기 ----------------------------------------------------------


def _strong(option: Any) -> bool:
    s = str(option or "").replace(" ", "").lower()
    return "font-weight:bold" in s or bool(re.search(r"(^|;)color:", s))


def _text(v: Any) -> str:
    return "" if v is None else str(v)


def _table(title: Any, rows: list) -> dict:
    rows = [r for r in rows if isinstance(r, dict)]
    if all(set(r) <= _STANDARD_ROW_KEYS for r in rows):
        return {"title": title or None, "columns": None, "cells": [],
                "rows": [{"label": _text(r.get("적요")), "value": _text(r.get("값")),
                          "note": _text(r.get("비고")), "strong": _strong(r.get("옵션"))} for r in rows]}
    columns: list[str] = []
    for r in rows:
        columns += [k for k in r if k != "옵션" and k not in columns]
    return {"title": title or None, "rows": [], "columns": columns,
            "cells": [[_text(r.get(c)) for c in columns] for r in rows]}


def normalize(body: dict) -> list[dict]:
    """API 응답 data → 표 목록. 표 하나짜리는 title=None인 표 하나, 여러 표(title·data 꼴)는 표마다 하나."""
    data = body.get("data")
    if not isinstance(data, list) or not data:
        return []
    if all(isinstance(t, dict) and "title" in t and isinstance(t.get("data"), list) for t in data):
        return [_table(t.get("title"), t["data"]) for t in data]
    return [_table(None, data)]


# ---- HTML 다듬기(화면에서 쓴다) --------------------------------------------

_TAG = re.compile(r"<\s*(/?)\s*([a-zA-Z0-9]+)[^>]*?(/?)\s*>")


def html_spans(s: str | None) -> list[tuple[str, bool]]:
    """HTML 조각 → (글, 굵게) 구간들. <br>은 줄바꿈, <b>·<strong>은 굵게, 다른 태그는 떼고 글만, 엔티티는 푼다."""
    spans: list[tuple[str, bool]] = []
    bold = 0
    pos = 0
    src = s or ""

    def add(t: str) -> None:
        t = html.unescape(t).replace("\xa0", " ")
        if not t:
            return
        b = bold > 0
        if spans and spans[-1][1] == b:
            spans[-1] = (spans[-1][0] + t, b)
        else:
            spans.append((t, b))

    for m in _TAG.finditer(src):
        add(src[pos:m.start()])
        pos = m.end()
        closing, name = m.group(1) == "/", m.group(2).lower()
        if name == "br":
            add("\n")
        elif name in ("b", "strong"):
            bold = max(0, bold - 1) if closing else bold + 1
    add(src[pos:])
    return spans


def html_text(s: str | None) -> str:
    return "".join(t for t, _ in html_spans(s))


# ---- 부르기 ---------------------------------------------------------------


def _scrub(text: str, key: str) -> str:
    return text.replace(key, "") if key else text


async def calculate(slug: str, params: dict | None, *, api_key: str | None = None,
                    transport: httpx.AsyncBaseTransport | None = None) -> Result:
    """계산기 slug를 params(만원 단위)로 부른다. 예외 없이 Result를 돌린다(시험은 transport로 가짜 응답)."""
    if slug not in SPEC:
        return Result(ok=False, message=MSG_UNKNOWN_CALC)
    try:
        body = prepare(slug, params or {})
    except _InputError as e:
        return Result(ok=False, message=str(e))
    if api_key is None:
        from .config import get_settings

        api_key = get_settings().realcalc_api_key
    if not api_key:
        log.warning("realcalc %s: API 키 없음(MOONLET_REALCALC_API_KEY)", slug)
        return Result(ok=False, message=MSG_UNAVAILABLE)
    try:
        async with httpx.AsyncClient(transport=transport, timeout=TIMEOUT_SECONDS) as client:
            r = await client.post(f"{API_BASE}/{slug}", json=body,
                                  headers={"Authorization": f"Bearer {api_key}", "User-Agent": "MoonletServer/1.0"})
    except httpx.HTTPError as e:
        log.warning("realcalc %s: 연결 실패 %s", slug, type(e).__name__)
        return Result(ok=False, message=MSG_UNAVAILABLE)
    try:
        j = r.json()
    except ValueError:
        j = None
    if not isinstance(j, dict):
        log.warning("realcalc %s: HTTP %s JSON 아님", slug, r.status_code)
        return Result(ok=False, message=MSG_UNAVAILABLE)
    msg = html_text(_scrub(_text(j.get("msg")), api_key)).strip()
    if r.status_code == 429:
        log.warning("realcalc %s: 한도 넘음(%s)", slug, j.get("code"))
        return Result(ok=False, message=MSG_RATE_LIMITED)
    if r.status_code == 401 or r.status_code >= 500 or (r.status_code != 200 and not msg):
        log.warning("realcalc %s: HTTP %s code=%s", slug, r.status_code, j.get("code"))
        return Result(ok=False, message=MSG_UNAVAILABLE)
    tables = normalize(j) if r.status_code == 200 and j.get("success") is not False else []
    if not tables:
        if r.status_code != 200:
            log.info("realcalc %s: HTTP %s code=%s", slug, r.status_code, j.get("code"))
        return Result(ok=False, message=msg or MSG_UNAVAILABLE)
    basis = j.get("basis")
    return Result(ok=True, tables=tables, basis=_scrub(basis, api_key) if isinstance(basis, str) else None)
