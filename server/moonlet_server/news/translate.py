"""해외 기사 한국어 번역 읽기 화면(집주인 지시 LEADER-1033 "외국 뉴스의 경우 번역된 html로 보여주도록해", 결정 UP-300 가, UX-298 4절).

회차가 끝난 뒤(피드는 먼저 보인다) 피드에 오른 해외 기사(원제에 한글이 없음)의 대표 기사를 Claude 구독으로 번역해
news_translation에 남긴다. 기사마다 한 번만 한다 — 이미 있으면(실패 기록 포함) 다시 하지 않는다.

- 원문 페이지를 다시 받아 덩어리(소제목·문단·목록·인용·사진·사진 설명·표)로 나눈다. 못 받으면 저장된 본문(문단만)으로.
- AI에는 글 조각만 번호로 보내고 번역을 번호로 받는다. HTML은 서버가 이스케이프해 직접 만든다(AI가 쓴 HTML을 그대로 싣지 않는다).
  사진은 원문 `img` 주소(http·https만) 그대로.
- 조각마다 원문 해시와 번역의 짝도 남긴다(news_translation_pairs, segments.py) — 앱이 원문 페이지 자리에 번역을 끼운다(LEADER-1101).
- 읽기 화면(`GET /api/news/article/<기사>/ko?t=…`)은 화면 틀(DS 토큰 글자·여백·다크 모드)을 읽을 때 씌운다 — 틀을 고쳐도 다시 번역하지 않는다.
  웹뷰·브라우저는 앱 로그인 머리글을 못 보내므로, 앱이 받은 기사 값(article_data)에 그 사람·그 기사 전용 서명(t, 7일)을 붙인다.
  서명은 세션 토큰과 다른 열쇠로 만들어 API 로그인에는 못 쓴다.
"""

import html
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin

import jwt
from sqlalchemy import select

from . import segments
from .ai import AiError
from .models import NewsArticle, NewsTranslation, NewsTranslationPairs

log = logging.getLogger(__name__)

MAX_PER_RUN = 12  # 회차 하나에서 새로 번역하는 기사 수(피드 위쪽부터) — 넘친 것은 다음 회차가
MAX_CHARS = 12000  # 한 기사에서 번역에 넣는 글자 수(넘으면 뒤는 원문에서)
TABLE_ROWS, TABLE_COLS = 30, 8
LINK_DAYS = 7
SYSTEM = ("너는 한국 가족이 읽는 뉴스를 옮기는 번역가다. 받은 JSON의 task대로 번역하고, 설명 없이 reply_shape와 같은 모양의 JSON 하나만 답한다.")

_SKIP = {"script", "style", "noscript", "nav", "footer", "aside", "form", "header", "svg", "button", "iframe"}
_HEAD = {"h2": "h2", "h3": "h3", "h4": "h3"}


def foreign(title: str | None) -> bool:
    """해외 기사 — 원제에 한글이 하나도 없다(ui/screens/news.py _foreign과 같은 기준)."""
    return bool(title) and not any("가" <= ch <= "힣" for ch in title)


# ---- 원문 → 덩어리 ----

class _Blocks(HTMLParser):
    """덩어리 목록: (종류, 값). 종류 h2·h3·p·li·q(인용)·cap(사진 설명)은 글, img는 주소, table은 [[칸 글]]."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.skip = 0
        self.article = 0
        self.quote = 0
        self.cur: str | None = None  # 지금 모으는 글 덩어리의 태그
        self.kind = ""
        self.depth = 0  # cur와 같은 태그가 안에 또 열린 수
        self.buf: list[str] = []
        self.table: list[list[str]] | None = None
        self.table_depth = 0
        self.cell: list[str] | None = None
        self.in_article: list[tuple[str, object]] = []
        self.everywhere: list[tuple[str, object]] = []

    def _add(self, kind: str, value) -> None:
        self.everywhere.append((kind, value))
        if self.article:
            self.in_article.append((kind, value))

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        a = dict(attrs)
        if tag == "article":
            self.article += 1
        elif tag == "blockquote":
            self.quote += 1
        elif tag == "table":
            self.table_depth += 1
            if self.table_depth == 1:
                self.table = []
        elif self.table is not None:
            if tag == "tr":
                self.table.append([])
            elif tag in ("td", "th"):
                self.cell = []
        elif tag == "img" and self.cur is None:
            src = a.get("src") or a.get("data-src") or ""
            width = a.get("width") or ""
            if src and not src.startswith("data:") and not (width.isdigit() and int(width) < 120):
                url = urljoin(self.base, html.unescape(src))
                if url.startswith(("http://", "https://")):
                    self._add("img", url)
        elif tag in ("p", "li", "figcaption", *_HEAD):
            if self.cur is None:
                self.cur, self.depth, self.buf = tag, 0, []
                self.kind = ("q" if self.quote and tag == "p" else "cap" if tag == "figcaption" else _HEAD.get(tag, tag))
            elif tag == self.cur:
                self.depth += 1
        elif tag == "br" and self.cur is not None:
            self.buf.append(" ")

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "article":
            self.article = max(0, self.article - 1)
        elif tag == "blockquote":
            self.quote = max(0, self.quote - 1)
        elif tag == "table" and self.table_depth:
            self.table_depth -= 1
            if self.table_depth == 0 and self.table is not None:
                rows = [r[:TABLE_COLS] for r in self.table if any(r)][:TABLE_ROWS]
                if rows:
                    self._add("table", rows)
                self.table, self.cell = None, None
        elif self.table is not None:
            if tag in ("td", "th") and self.cell is not None:
                if self.table:
                    self.table[-1].append(_squash("".join(self.cell)))
                self.cell = None
        elif tag == self.cur:
            if self.depth:
                self.depth -= 1
                return
            text = _squash("".join(self.buf))
            kind, self.cur = self.kind, None
            if len(text) >= (20 if kind in ("p", "q") else 2):
                self._add(kind, text)

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif self.cur is not None:
            self.buf.append(data)


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def page_blocks(content: bytes, url: str) -> list[tuple[str, object]]:
    """원문 페이지 → 덩어리. <article> 안 글이 300자 이상이면 그 안만, 아니면 페이지 전체의 문단·소제목만(목록·사진·표는 메뉴·광고가 섞여 뺀다)."""
    parser = _Blocks(url)
    try:
        parser.feed(content.decode("utf-8", errors="replace"))
    except Exception:  # 깨진 HTML — 모은 데까지
        pass
    inside = parser.in_article
    if sum(len(v) for k, v in inside if isinstance(v, str) and k not in ("img",)) >= 300:
        return _dedupe(inside)
    return _dedupe([(k, v) for k, v in parser.everywhere if k in ("p", "q", "h2", "h3")])


def body_blocks(body: str) -> list[tuple[str, object]]:
    """저장된 본문(문단을 줄로 이은 글) → 문단 덩어리."""
    return [("p", line.strip()) for line in (body or "").split("\n") if line.strip()]


def _dedupe(blocks):
    out, seen = [], set()
    for k, v in blocks:
        key = (k, v if isinstance(v, str) else repr(v))
        if key in seen:
            continue
        seen.add(key)
        out.append((k, v))
    return out


# ---- 번역 ----

def _segments(blocks) -> tuple[dict[str, str], list, bool]:
    """번역할 글 조각(번호 → 글)과, 조각 번호를 단 덩어리. MAX_CHARS를 넘으면 그 뒤 덩어리는 버리고 cut=True."""
    segs, shaped, used, cut = {}, [], 0, False
    for kind, value in blocks:
        if kind == "img":
            shaped.append((kind, value))
            continue
        texts = [value] if isinstance(value, str) else [c for row in value for c in row]
        size = sum(len(t) for t in texts)
        if used + size > MAX_CHARS and segs:
            cut = True
            break
        used += size
        if isinstance(value, str):
            n = str(len(segs) + 1)
            segs[n] = value
            shaped.append((kind, n))
        else:
            rows = []
            for row in value:
                ids = []
                for cell in row:
                    if cell:
                        n = str(len(segs) + 1)
                        segs[n] = cell
                        ids.append(n)
                    else:
                        ids.append(None)
                rows.append(ids)
            shaped.append((kind, rows))
    return segs, shaped, cut


def _prompt(title: str, segs: dict[str, str]) -> str:
    import json
    return json.dumps({
        "task": ("외국어 뉴스 기사를 자연스러운 한국어로 번역하라. title은 기사 제목, segments는 본문 조각(번호 → 원문)이다. "
                 "조각마다 같은 번호로 번역을 돌려준다. 빠뜨리거나 줄이거나 덧붙이지 말고, 숫자·이름·날짜·단위는 정확히 옮긴다. "
                 "사람·회사 이름은 한국 언론이 쓰는 표기로, 처음 나올 때만 괄호에 원어를 적어도 된다. 표의 칸은 짧게."),
        "title": title, "segments": segs,
        "reply_shape": {"title": "번역한 제목", "segments": {"번호": "번역"}},
    }, ensure_ascii=False)


def render(title: str, blocks, segs_ko: dict[str, str], segs: dict[str, str], hero: str | None, cut: bool) -> str:
    """번역 결과 → 본문 조각 HTML(모든 글은 이스케이프, 사진은 http·https 주소만)."""
    esc = html.escape
    ko = lambda n: esc(segs_ko.get(n) or segs.get(n) or "")  # noqa: E731 — 빠진 조각은 원문 그대로
    out = [f"<h1>{esc(title)}</h1>"]
    images = [v for k, v in blocks if k == "img"]
    if hero and hero.startswith(("http://", "https://")) and hero not in images:
        out.append(f'<figure><img src="{esc(hero, quote=True)}" alt="" loading="lazy"></figure>')
    open_list = False
    for kind, value in blocks:
        if kind != "li" and open_list:
            out.append("</ul>")
            open_list = False
        if kind == "img":
            out.append(f'<figure><img src="{esc(value, quote=True)}" alt="" loading="lazy"></figure>')
        elif kind == "table":
            rows = "".join("<tr>" + "".join(f"<td>{ko(n) if n else ''}</td>" for n in row) + "</tr>" for row in value)
            out.append(f'<div class="table"><table>{rows}</table></div>')
        elif kind == "li":
            if not open_list:
                out.append("<ul>")
                open_list = True
            out.append(f"<li>{ko(value)}</li>")
        elif kind in ("h2", "h3"):
            out.append(f"<{kind}>{ko(value)}</{kind}>")
        elif kind == "q":
            out.append(f"<blockquote>{ko(value)}</blockquote>")
        elif kind == "cap":
            out.append(f'<p class="cap">{ko(value)}</p>')
        else:
            out.append(f"<p>{ko(value)}</p>")
    if open_list:
        out.append("</ul>")
    if cut:
        out.append('<p class="cap">기사가 길어 앞부분만 옮겼어요. 나머지는 원문에서 볼 수 있어요.</p>')
    return "\n".join(out)


def translate_one(ai, model: str, article: NewsArticle, content: bytes | None) -> tuple[str, list[dict]]:
    """기사 하나를 번역해 본문 조각 HTML과 원문 자리에 끼울 짝(segments.pairs)을 돌려준다. 옮길 글이 없거나 답이 비면 AiError."""
    blocks = page_blocks(content, article.url) if content else []
    if sum(len(v) for k, v in blocks if isinstance(v, str) and k != "img") < 300:
        blocks = body_blocks(article.body or "")
    segs, shaped, cut = _segments(blocks)
    if not segs:
        raise AiError("번역할 본문이 없음")
    answer = ai.ask("translate", model, SYSTEM, _prompt(article.title, segs))
    if isinstance(answer, dict) and "segments" not in answer and len(answer) == 1 and isinstance(next(iter(answer.values())), dict):
        answer = next(iter(answer.values()))  # 지시 칸 이름으로 한 겹 감싸 와도(pipeline._unwrap과 같은 실측)
    got = answer.get("segments") if isinstance(answer, dict) else None
    if isinstance(got, list):  # 번호 없이 목록으로 와도 차례로 받는다
        got = {str(i): v for i, v in enumerate(got, 1)}
    got = {str(k): str(v) for k, v in (got or {}).items() if isinstance(v, (str, int, float)) and str(v).strip()}
    if len([n for n in segs if n in got]) < max(1, len(segs) // 2):
        raise AiError(f"번역 답이 모자람({len(got)}/{len(segs)})")
    title = str((answer or {}).get("title") or "").strip() or article.title
    return (render(title, shaped, got, segs, article.image_url, cut),
            segments.pairs(article.title, segments.page_title(content), title, shaped, segs, got))


def run_translations(db, ai, cfg: dict, fetcher, articles: list[int], now: datetime) -> dict:
    """[articles](대표 기사 id, 피드 위쪽부터) 중 번역본이 없는 해외 기사를 MAX_PER_RUN개까지 번역해 저장한다. 회차 기록에 남길 값을 돌려준다.
    구독 한도에 걸리면 남은 것은 다음 회차로 미룬다(기록하지 않는다). 다른 실패는 ok=False로 남겨 다시 하지 않는다."""
    t0 = time.monotonic()
    model = (cfg.get("models") or {}).get("translate") or (cfg.get("models") or {}).get("write") or "sonnet"
    with db.open() as s:
        done = set(s.scalars(select(NewsTranslation.article_id).where(NewsTranslation.article_id.in_(articles)))) if articles else set()
        fresh = [a for a in (s.get(NewsArticle, i) for i in articles if i not in done) if a is not None and foreign(a.title)]
        todo = [a for a in fresh if len(a.body or "") >= 200][:MAX_PER_RUN]
        no_body = sorted({a.source for a in fresh if len(a.body or "") < 200})  # 유료벽 등 본문을 못 가져온 출처 — 원문 그대로 연다
        for a in todo:
            s.expunge(a)

    def fetch(a: NewsArticle):
        try:
            r = fetcher.get(a.url)
            return r.content if r.status < 400 else None
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        pages = list(pool.map(fetch, todo))
    limited = False

    def work(pair):
        a, content = pair
        try:
            return a, translate_one(ai, model, a, content), None
        except AiError as e:
            return a, None, e

    stats = {"tried": len(todo), "ok": 0, "failed": 0, "limit": 0, "no_page": sum(1 for p in pages if p is None),
             "no_body_sources": no_body}
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(work, zip(todo, pages)))
    with db.open() as s:
        for a, made, err in results:
            body, pairs = made or (None, [])
            if err is not None and err.kind == "limit":
                limited = True
                stats["limit"] += 1
                continue
            if err is not None:
                log.warning("브리핑 번역 실패(기사 %s): %s", a.id, err)
            s.merge(NewsTranslation(article_id=a.id, html=body, ok=body is not None, created_at=now))
            if pairs:
                s.merge(NewsTranslationPairs(article_id=a.id, pairs=pairs, created_at=now))
            stats["ok" if body is not None else "failed"] += 1
        s.commit()
    stats["seconds"] = round(time.monotonic() - t0, 1)
    if limited:
        stats["deferred"] = True
    return stats


def translation(db, article_id: int) -> str | None:
    """저장된 번역 본문 조각(없거나 실패면 None)."""
    with db.open() as s:
        row = s.get(NewsTranslation, article_id)
        return row.html if row is not None and row.ok and row.html else None


def translated_pairs(db, article_id: int) -> list[dict]:
    """원문 자리에 끼울 짝(이 표가 생기기 전에 번역한 기사는 빈 목록)."""
    with db.open() as s:
        row = s.get(NewsTranslationPairs, article_id)
        return list(row.pairs or []) if row is not None else []


# ---- 읽기 화면 주소 ----

def _key(secret: str) -> str:
    return f"{secret}:news-ko"  # 세션 토큰과 다른 열쇠 — 이 서명으로는 API에 로그인할 수 없다


def link_token(secret: str, user_id: int, article_id: int, now: datetime | None = None) -> str:
    at = now or datetime.now(UTC)
    return jwt.encode({"u": user_id, "a": article_id, "exp": at + timedelta(days=LINK_DAYS)}, _key(secret), algorithm="HS256")


def read_link(secret: str, token: str, article_id: int) -> int | None:
    """서명이 맞고 이 기사 것이면 그 사람 id, 아니면 None."""
    try:
        claims = jwt.decode(token, _key(secret), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return int(claims["u"]) if claims.get("a") == article_id and isinstance(claims.get("u"), int) else None


def reader_path(article_id: int, token: str) -> str:
    return f"/api/news/article/{article_id}/ko?t={token}"


# 화면 틀: DS 토큰(Theme.kt) — 본문 16px · 줄 간격 1.6 · 좌우 16px, 다크 모드는 기기 설정 또는 앱이 준 theme.
_LIGHT = {"bg": "#FFFFFF", "text": "#1F2328", "muted": "#59636E", "line": "#D8DEE4", "accent": "#0969DA", "soft": "#DDF4FF",
          "on_soft": "#0550AE"}
_DARK = {"bg": "#0B0F14", "text": "#E6EDF3", "muted": "#9198A1", "line": "#262C36", "accent": "#4493F8", "soft": "#172A45",
         "on_soft": "#CAE8FF"}


def _vars(c: dict) -> str:
    return ";".join(f"--{k}:{v}" for k, v in c.items())


def page(body: str, theme: str | None) -> str:
    light, dark = _vars(_LIGHT), _vars(_DARK)
    scheme = (f":root{{{dark};color-scheme:dark}}" if theme == "dark" else f":root{{{light};color-scheme:light}}" if theme == "light"
              else f":root{{{light};color-scheme:light dark}}@media (prefers-color-scheme: dark){{:root{{{dark}}}}}")
    style = (scheme + "html{-webkit-text-size-adjust:100%}"
             "body{margin:0;background:var(--bg);color:var(--text);font:16px/1.6 -apple-system,'Apple SD Gothic Neo','Noto Sans KR',"
             "'Malgun Gothic',sans-serif;word-break:keep-all;overflow-wrap:anywhere}"
             "main{max-width:720px;margin:0 auto;padding:12px 16px 120px}"
             ".note{display:inline-block;margin:4px 0 8px;padding:2px 10px;border-radius:999px;background:var(--soft);color:var(--on_soft);"
             "font-size:12px;line-height:1.6}"
             "h1{font-size:22px;line-height:1.4;margin:8px 0 16px}h2{font-size:19px;line-height:1.4;margin:28px 0 8px}"
             "h3{font-size:17px;line-height:1.4;margin:24px 0 8px}p{margin:0 0 16px}ul{margin:0 0 16px;padding-left:22px}"
             "li{margin:0 0 6px}blockquote{margin:0 0 16px;padding:2px 0 2px 14px;border-left:3px solid var(--line);color:var(--muted)}"
             "figure{margin:0 0 16px}img{max-width:100%;height:auto;border-radius:8px;display:block}"
             ".cap{font-size:13px;color:var(--muted)}.table{overflow-x:auto;margin:0 0 16px}"
             "table{border-collapse:collapse;font-size:14px}td{border:1px solid var(--line);padding:4px 8px;vertical-align:top}")
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><meta name=\"referrer\" content=\"no-referrer\">"
            f"<title>번역본</title><style>{style}</style></head><body><main>"
            "<div class=\"note\">Claude가 번역했어요 · 원문은 ⋮에서</div>\n"
            f"{body}</main></body></html>")
