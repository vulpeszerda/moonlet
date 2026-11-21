"""브리핑 1·4단계의 바깥 접속 — 피드 받기·읽기, 원문 페이지의 og:image·본문 뽑기(설계 2·6절).

- 사이트(호스트)마다 1초에 한 번 넘지 않는다. 피드는 조건부 요청(ETag·Last-Modified) — 안 바뀌었으면 304로 끝난다.
- 피드는 RSS 2.0과 Atom을 읽는다. Anthropic은 피드가 없어 뉴스 목록 페이지의 `/news/<글>` 링크를 읽는다.
- 본문은 `<article>` 안(없으면 페이지 전체)의 `<p>` 글을 모은다 — 최대 2만 자.
"""

import html
import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx

USER_AGENT = "MoonletBriefing/1.0 (family news reader)"  # 브라우저 흉내를 내면 HN이 419로 막는다(실측 2026-11-22)
BODY_MAX = 20000
HOST_GAP_SECONDS = 1.0
AI_WORDS = re.compile(
    r"\b(AI|A\.I\.|LLMs?|GPT[-\w.]*|ChatGPT|OpenAI|Anthropic|Claude|Gemini|DeepMind|Llama|Mistral|Copilot|"
    r"machine learning|neural|transformer|diffusion|agents?|agentic|inference|Nvidia|chatbot)\b", re.I)
_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|ref$|cmpid$|mod$)", re.I)


@dataclass
class Response:
    status: int
    content: bytes
    headers: dict
    url: str


@dataclass
class FeedItem:
    url: str
    title: str
    summary: str = ""
    published: datetime | None = None
    image: str | None = None


def naive_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(UTC).replace(tzinfo=None)


def clean_url(url: str) -> str:
    """같은 기사가 추적 꼬리(utm_ 등)·#조각만 달라 두 번 들어오지 않게."""
    parts = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)])
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, query, ""))


class HttpFetcher:
    """httpx로 받는다. 호스트마다 간격을 지키고, 피드 ETag를 파일에 기억한다."""

    def __init__(self, etag_file: Path | None = None, timeout: float = 15.0):
        self.client = httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        self.etag_file = etag_file
        self.etags: dict = {}
        if etag_file and etag_file.exists():
            try:
                self.etags = json.loads(etag_file.read_text())
            except (OSError, ValueError):
                self.etags = {}
        self._hosts: dict[str, float] = {}
        self._host_locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def _wait_host(self, url: str) -> threading.Lock:
        host = urlsplit(url).netloc
        with self._lock:
            lock = self._host_locks.setdefault(host, threading.Lock())
        lock.acquire()
        gap = HOST_GAP_SECONDS - (time.monotonic() - self._hosts.get(host, 0.0))
        if gap > 0:
            time.sleep(gap)
        return lock

    def get(self, url: str, conditional: bool = False) -> Response:
        host = urlsplit(url).netloc
        headers = {}
        if conditional and (memo := self.etags.get(url)):
            if memo.get("etag"):
                headers["If-None-Match"] = memo["etag"]
            if memo.get("last_modified"):
                headers["If-Modified-Since"] = memo["last_modified"]
        lock = self._wait_host(url)
        try:
            r = self.client.get(url, headers=headers)
        finally:
            self._hosts[host] = time.monotonic()
            lock.release()
        if conditional and r.status_code == 200:
            with self._lock:
                self.etags[url] = {"etag": r.headers.get("etag"), "last_modified": r.headers.get("last-modified")}
        return Response(r.status_code, r.content, dict(r.headers), str(r.url))

    def save(self) -> None:
        if self.etag_file:
            self.etag_file.parent.mkdir(parents=True, exist_ok=True)
            self.etag_file.write_text(json.dumps(self.etags))

    def close(self) -> None:
        self.client.close()


# ---- 피드 읽기 ----

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(el, *names):
    """names 순서대로 먼저 맞는 자식(앞 이름이 우선). media:content 같은 그림 칸은 글로 보지 않는다."""
    for name in names:
        for c in el:
            if _local(c.tag) == name and "mrss" not in c.tag:
                return c
    return None


def _text(el) -> str:
    if el is None:
        return ""
    return "".join(el.itertext()).strip()


def strip_html(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _date(text: str) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return naive_utc(parsedate_to_datetime(text))
    except (TypeError, ValueError):
        pass
    try:
        return naive_utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError:
        return None


def _image(el) -> str | None:
    for c in el.iter():
        name = _local(c.tag)
        if name in ("content", "thumbnail") and c.get("url") and (c.get("medium") in (None, "image")
                                                                  or "image" in (c.get("type") or "")):
            return c.get("url")
        if name == "enclosure" and "image" in (c.get("type") or "") and c.get("url"):
            return c.get("url")
    return None


def parse_feed(content: bytes, base_url: str = "") -> list[FeedItem]:
    """RSS 2.0(`item`)·Atom(`entry`)을 읽는다. 링크 없는 항목은 버린다."""
    root = ElementTree.fromstring(content)
    out = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        title = strip_html(_text(_child(el, "title")))
        link = ""
        if name == "entry":
            for c in el:
                if _local(c.tag) == "link" and c.get("rel", "alternate") == "alternate" and c.get("href"):
                    link = c.get("href")
                    break
        else:
            link = _text(_child(el, "link"))
            if not link and (g := _child(el, "guid")) is not None and (g.get("isPermaLink") != "false"):
                link = _text(g)
        if not link or not title:
            continue
        summary = strip_html(_text(_child(el, "description", "summary", "content", "encoded")))[:1500]
        published = _date(_text(_child(el, "pubdate", "published", "updated", "date")))
        out.append(FeedItem(urljoin(base_url, link), title, summary, published, _image(el)))
    return out


def parse_anthropic(content: bytes, base_url: str = "https://www.anthropic.com/news") -> list[FeedItem]:
    """Anthropic 뉴스 목록 페이지 — `/news/<글>` 링크와 그 안 글(제목)을 읽는다. 날짜는 모른다(발행 시각 없음)."""
    text = content.decode("utf-8", errors="replace")
    seen, out = set(), []
    for m in re.finditer(r'<a[^>]+href="(/news/[a-z0-9][a-z0-9\-]+)"[^>]*>(.*?)</a>', text, re.S | re.I):
        href, inner = m.group(1), m.group(2)
        heading = re.search(r"<h[1-6][^>]*>(.*?)</h[1-6]>", inner, re.S | re.I)
        title = strip_html(heading.group(1) if heading else inner)
        if href in seen or len(title) < 8:
            continue
        seen.add(href)
        out.append(FeedItem(urljoin(base_url, href), title[:300]))
    return out


def is_ai_related(item: FeedItem) -> bool:
    return bool(AI_WORDS.search(f"{item.title} {item.summary}"))


def google_news_title(title: str) -> tuple[str, str]:
    """구글 뉴스 제목 '제목 - 언론사' → (제목, 언론사)."""
    head, sep, tail = title.rpartition(" - ")
    return (head, tail) if sep and head else (title, "")


# ---- 원문 페이지 ----

class _Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth_skip = 0
        self.in_article = 0
        self.in_p = 0
        self.article_parts: list[str] = []
        self.all_parts: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "nav", "footer", "aside", "form"):
            self.depth_skip += 1
        elif tag == "article":
            self.in_article += 1
        elif tag == "p":
            self.in_p += 1
            self._buf = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "nav", "footer", "aside", "form"):
            self.depth_skip = max(0, self.depth_skip - 1)
        elif tag == "article":
            self.in_article = max(0, self.in_article - 1)
        elif tag == "p" and self.in_p:
            self.in_p -= 1
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if len(text) >= 20:
                self.all_parts.append(text)
                if self.in_article:
                    self.article_parts.append(text)

    def handle_data(self, data):
        if self.in_p and not self.depth_skip:
            self._buf.append(data)


def extract_page(content: bytes, url: str) -> tuple[str | None, str]:
    """(og:image 주소, 본문)."""
    text = content.decode("utf-8", errors="replace")
    image = None
    for m in re.finditer(r"<meta\s[^>]*>", text, re.I):
        tag = m.group(0)
        if re.search(r'(property|name)\s*=\s*["\'](og:image|twitter:image)["\']', tag, re.I):
            c = re.search(r'content\s*=\s*["\']([^"\']+)["\']', tag, re.I)
            if c:
                image = urljoin(url, html.unescape(c.group(1)))
                break
    parser = _Paragraphs()
    try:
        parser.feed(text)
    except Exception:  # 깨진 HTML — 모은 데까지
        pass
    parts = parser.article_parts if sum(map(len, parser.article_parts)) >= 300 else parser.all_parts
    return image, "\n".join(parts)[:BODY_MAX]
