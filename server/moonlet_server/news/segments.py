"""번역 조각의 짝 — 앱이 원문 페이지의 글 자리에 저장된 번역을 끼울 때 쓴다(집주인 지시 LEADER-1101, UX-321, 결정 UP-337).

짝에는 원문 글을 남기지 않는다(원문 본문은 14일 뒤 지운다, UP-331): 고르게 다듬은 원문의 해시와 번역만 남긴다.
앱(ArticleInject.js)이 같은 방법으로 페이지 글을 다듬고 해시해 맞춘다 — 여기의 key·digest를 바꾸면 앱도 같이 바꿔야 한다
(두 쪽 시험이 같은 값을 본다: tests/test_news_segments.py · client ArticleInjectTest).
"""

import re
import unicodedata
from html.parser import HTMLParser

SHORT = 40  # 이보다 짧은 조각은 제목·소제목만 짝으로 남긴다(사이트 메뉴의 "News" 같은 글이 바뀌지 않게)
HEADS = ("h2", "h3")


def key(text: str) -> str:
    """글자·숫자만 남기고 소문자로 — 띄어쓰기·따옴표·줄표가 달라도 같은 글로 본다."""
    return "".join(ch for ch in unicodedata.normalize("NFC", text) if unicodedata.category(ch)[0] in "LN").lower()


def digest(text: str) -> str:
    """key의 53비트 해시(cyrb53, UTF-16 단위) — 웹뷰 자바스크립트에서 같은 값을 바로 낼 수 있는 것(crypto.subtle은 비동기·https 전용)."""
    h1, h2, mask = 0xDEADBEEF, 0x41C6CE57, 0xFFFFFFFF
    raw = key(text).encode("utf-16-le")
    for i in range(0, len(raw), 2):
        ch = raw[i] | raw[i + 1] << 8
        h1 = (h1 ^ ch) * 2654435761 & mask
        h2 = (h2 ^ ch) * 1597334677 & mask
    h1, h2 = _mix(h1, h2, mask), _mix(h2, h1, mask)
    return f"{(h2 & 0x1FFFFF) * 0x100000000 + h1:x}"


def _mix(a: int, b: int, mask: int) -> int:
    return ((a ^ a >> 16) * 2246822507 & mask) ^ ((b ^ b >> 13) * 3266489909 & mask)


class _H1(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.buf, self.found = 0, [], []

    def handle_starttag(self, tag, attrs):
        if tag == "h1":
            self.open += 1
            self.buf = []

    def handle_endtag(self, tag):
        if tag == "h1" and self.open:
            self.open -= 1
            if not self.open:
                self.found.append(re.sub(r"\s+", " ", "".join(self.buf)).strip())

    def handle_data(self, data):
        if self.open:
            self.buf.append(data)


def page_title(content: bytes | None) -> str | None:
    """원문 페이지의 기사 제목(h1). 하나뿐이고 짧은 낱말(사이트 이름)이 아닐 때만 — 피드 원제와 글이 다른 사이트가 있다."""
    if not content:
        return None
    parser = _H1()
    try:
        parser.feed(content.decode("utf-8", errors="replace"))
    except Exception:  # 깨진 HTML — 모은 데까지
        pass
    found = {t for t in parser.found if len(t) > 15}
    return found.pop() if len(found) == 1 else None


def pairs(title: str, page_h1: str | None, title_ko: str, shaped, segs: dict[str, str], ko: dict[str, str]) -> list[dict]:
    """[{h: 원문 해시, ko: 번역, head: 제목·소제목만}] — 번역이 온 조각만. 표 칸·목록처럼 짧은 글은 뺀다."""
    out: dict[str, dict] = {}

    def add(source: str, text: str, head: bool) -> None:
        if len(key(source)) < 2 or not text.strip() or (len(source) < SHORT and not head):
            return
        h = digest(source)
        if h not in out:
            out[h] = {"h": h, "ko": text, **({"head": True} if len(source) < SHORT else {})}

    for t in (page_h1, title):
        if t and title_ko and title_ko != t:
            add(t, title_ko, True)
    for kind, value in shaped:
        if kind == "img":
            continue
        for n in ([value] if isinstance(value, str) else [c for row in value for c in row if c]):
            if n in ko:
                add(segs[n], ko[n], kind in HEADS)
    return list(out.values())
