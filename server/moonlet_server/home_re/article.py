"""우리 집 부동산 2단계 — 노바 '기사 해설'의 링크 읽기(집주인 지시 LEADER-1434, 설계 UX-462 → DV-16924).

브리핑 뉴스 수집의 페이지 받기(news/fetch.HttpFetcher + extract_page)를 그대로 쓴다 — 새 수집기를 만들지 않는다.
원문은 어디에도 저장하지 않는다(저작권): DB에 쓰지 않고, 노바에게 한 번 돌려줄 뿐이다.
엔진은 도구 결과의 앞 300자(ccengine/parser.SUMMARY_RESULT)를 대화 기록 DB에 남기므로, 돌려주는 꼴의 맨 앞은 늘 고정 안내(RULE)이고
본문(body)은 맨 끝에 둔다 — 그 300자에 기사 글이 들어가지 않는다(test_home_re_article가 맞댄다).
"""

from __future__ import annotations

import html
import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from ..news.fetch import HttpFetcher, clean_url, extract_page

TIMEOUT = 10.0  # 엔진이 서버 로컬 창구를 기다리는 30초 안에
BODY_FOR_NOVA = 8000  # 노바에게 줄 본문 한도(요약에 충분)
# 이보다 짧으면 본문을 못 읽은 것(유료·로그인·스크립트로 그리는 페이지). 브리핑 BODY_OK(200)보다 높다 — 실측(DV-16924) 한국경제 기사는
# 본문 대신 안내 문구만 207자가 뽑혔다. 해설은 그 글을 요약하면 안 되니 노바에게 못 읽었다고 알린다
BODY_MIN = 400

# 맨 앞 고정 안내 — 대화 기록에 남는 앞 300자를 이 글이 다 채운다(원문이 기록에 들어가지 않게). 노바에게도 쓸모 있는 지시다.
RULE = ("이 본문은 답을 쓰는 데만 쓰고 그대로 옮기지 마라. 저작권 때문에 원문은 저장하지 않는다 — 대화에는 너의 요약과 기사 링크만 남긴다. "
        "답은 지시문의 '기사 해설' 꼴(3줄 요약 · 우리 집 해당 여부 · 관련 계산 · 끝에 기사 링크와 계산 출처)로 쓴다. "
        "인용은 한 문장을 넘기지 마라. 기사에 없는 숫자·정책 내용을 지어내지 마라. 본문이 잘렸거나 비었으면 그렇다고 밝히고 제목으로 아는 데까지만 말한다. "
        "세금·대출·취득과 닿으면 우리 집 대장 값으로 계산기를 한 번만 돌린다.")

_TITLE_META = re.compile(r'<meta\s[^>]*(?:property|name)\s*=\s*["\'](?:og:title|twitter:title)["\'][^>]*>', re.I)
_CONTENT = re.compile(r'content\s*=\s*["\']([^"\']+)["\']', re.I)
_TITLE_TAG = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def _title(content: bytes) -> str:
    text = content[:200_000].decode("utf-8", errors="replace")
    m = _TITLE_META.search(text)
    c = m and _CONTENT.search(m.group(0))
    raw = c.group(1) if c else ((t := _TITLE_TAG.search(text)) and t.group(1)) or ""
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()[:200]


def _bad_host(host: str) -> bool:
    """서버 자신·집 안 기기로 가는 주소는 읽지 않는다(링크에 숨은 지시로 내부 창구를 찌르지 않게)."""
    h = host.lower().rstrip(".")
    if not h or h == "localhost" or h.endswith(".localhost") or h.endswith(".local") or h.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(h.strip("[]"))
    except ValueError:
        return False
    return not ip.is_global


def check_url(url: Any) -> str:
    """http(s) 바깥 주소만. 아니면 ValueError(노바에게 그대로 줄 글)."""
    u = str(url or "").strip()
    parts = urlsplit(u)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("기사 링크는 http:// 또는 https://로 시작하는 주소여야 한다")
    if _bad_host(parts.hostname):
        raise ValueError("집 안·서버 자신의 주소는 읽지 않는다")
    return u


def read(url: Any, fetcher=None) -> dict[str, Any]:
    """기사 링크 하나를 읽어 {ok, rule, url, title, body…}로. 저장하지 않는다. fetcher는 시험용(get(url) → news.fetch.Response)."""
    try:
        u = check_url(url)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    own = fetcher is None
    f = fetcher or HttpFetcher(timeout=TIMEOUT)
    try:
        r = f.get(u)
    except Exception:  # 연결 실패·시간 초과 — 원인 글에 주소 외 내용이 없어 뭉뚱그린다
        return {"ok": False, "error": "기사 페이지에 닿지 못했다. 집주인에게 링크를 다시 확인해 달라고 하거나 기사 내용을 붙여 달라고 한다"}
    finally:
        if own:
            f.close()
    final = str(r.url or u)
    if _bad_host(urlsplit(final).hostname or ""):  # 넘겨주기(redirect) 끝이 집 안이면 버린다
        return {"ok": False, "error": "집 안·서버 자신의 주소는 읽지 않는다"}
    if r.status >= 400:
        return {"ok": False, "error": f"기사 페이지가 열리지 않았다(HTTP {r.status}). 유료·삭제된 기사일 수 있다"}
    _, body = extract_page(r.content, final)
    out: dict[str, Any] = {"ok": True, "rule": RULE, "url": clean_url(final), "title": _title(r.content)}
    if len(body) < BODY_MIN:
        out["note"] = ("본문을 거의 읽지 못했다(유료·로그인 기사이거나 이 사이트 본문 꼴을 못 읽음). body는 안내 문구일 수 있으니 요약하지 마라 — "
                       "제목으로 아는 데까지만 말하고, 기사 본문을 대화에 붙여 주면 같은 꼴로 해설한다고 말한다")
    out["body"] = body[:BODY_FOR_NOVA]  # 늘 맨 끝(위 모듈 설명)
    return out
