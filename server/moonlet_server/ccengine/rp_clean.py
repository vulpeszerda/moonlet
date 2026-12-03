"""롤플레이 답에 섞인 영어 작업 메모 걷어 내기(집주인 지시 LEADER-1234, DV-5928).

grok(노력 low)은 디렉터 지시('피할 것'·길이)를 답 안에서 영어로 점검하고, 고쳐 쓴 판을 이어 붙이곤 한다
(세션 345 턴 20: 초안 → "Wait I used banned words…" 점검 → "Full text:" → 고친 판 → 글자 수 계산).
답 글 하나를 받아, 영어 메모 줄이 있으면 그 줄들로 나뉜 한국어 덩어리 가운데 고친 판(긴 덩어리 중 마지막)만 남긴다.

영어가 정상인 글은 건드리지 않는다:
- 한 줄 전체가 대사(`"…"`)이거나 행동(`*…*`)인 줄 — 영어 대사·영어 낱말이 섞인 묘사.
- 한국어 줄 속 영어 낱말·고유명사(Latin 글자가 한글보다 적다).
- 걷어 낼 덩어리가 짧으면(남는 한국어가 너무 적으면) 원문 그대로 — 잘못 잘라 답을 잃지 않는다.
롤플레이 메뉴 세션(menus.ROLEPLAY)의 grok 답에만 쓴다 — 그리핀 개발 대화는 영어 코드·로그가 정상이다.
"""

import re

LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
LATIN = re.compile(r"[A-Za-z]")
HANGUL = re.compile(r"[가-힣]")
WHOLE_LINE = re.compile(r'^\s*(?:"[^"]*"|“[^”]*”|\*[^*]*\*)\s*$')  # 줄 하나가 통째로 대사 또는 행동
KEEP_MIN = 200  # 남길 덩어리의 한글 글자 수 하한 — 못 미치면 원문 그대로
LATER_OK = 0.7  # 가장 긴 덩어리의 이만큼 넘는 덩어리 중 마지막(고쳐 쓴 판)을 남긴다


def meta_line(line: str) -> bool:
    """영어 작업 메모 줄인가: 영어 낱말이 둘 넘고 Latin 글자가 한글보다 많거나(점검 줄), 한글 없이 영어 낱말 둘 이상("Full text:")."""
    s = line.strip()
    if not s or WHOLE_LINE.match(s):
        return False
    words = len(LATIN_WORD.findall(s))
    latin, hangul = len(LATIN.findall(s)), len(HANGUL.findall(s))
    return (words >= 3 and latin > hangul) or (hangul == 0 and words >= 2)


def strip_meta(text: str) -> tuple[str, int]:
    """(남길 글, 걷어 낸 글자 수). 메모 줄이 없거나 남길 덩어리가 짧으면 (원문, 0)."""
    lines = text.split("\n")
    if not any(meta_line(x) for x in lines):
        return text, 0
    blocks, cur = [], []
    for x in lines:
        if meta_line(x):
            blocks.append(cur)
            cur = []
        else:
            cur.append(x)
    blocks.append(cur)
    chunks = ["\n".join(b).strip() for b in blocks]
    sizes = [len(HANGUL.findall(c)) for c in chunks]
    top = max(sizes)
    if top < KEEP_MIN:
        return text, 0
    keep = chunks[max(i for i, n in enumerate(sizes) if n >= top * LATER_OK)]
    return keep, len(text) - len(keep)
