from moonlet_server.ui import markdown as md
from moonlet_server.ui.nodes import NODE_TYPES

SAMPLE = """## 배경
지금 tftf는 **멈춘다**.

할 일:
1. 타이머를 바꾼다(`improve` 경로).
   - LN learn: 1시간마다
   - AU audit: 겹치지 않게
   정확한 분은 정해도 된다.
2. 코어 팩은 [바꾸지 않는다](https://x).

> 사람 지시

| 모듈 | 주기 |
|---|---|
| LN | 매시 10분 |

```
cron = "10 * * * *"
```
---
끝."""


def walk(n):
    if isinstance(n, dict):
        yield n
        for v in n.values():
            yield from walk(v)
    elif isinstance(n, list):
        for v in n:
            yield from walk(v)


def test_blocks_cover_common_markdown():
    out = md.blocks(SAMPLE)
    texts = [n["text"] for n in walk(out) if n.get("type") == "text"]
    assert "배경" in texts and "지금 tftf는 멈춘다." in texts
    assert "1." in texts and "타이머를 바꾼다(improve 경로)." in texts
    assert "LN learn: 1시간마다" in texts
    assert "AU audit: 겹치지 않게" in texts and "정확한 분은 정해도 된다." in texts  # 덜 들여쓴 줄은 바깥 항목 문장
    assert "코어 팩은 바꾸지 않는다." in texts
    assert "사람 지시" in texts and "모듈" in texts and "매시 10분" in texts
    assert 'cron = "10 * * * *"' in texts
    assert not any("**" in t or "`" in t or "](" in t for t in texts)
    nested = [n for n in out if n.get("type") == "row" and n.get("padding") == ["none", "none", "none", "lg"] and n["children"][0].get("text") == "•"]
    assert len(nested) == 2
    assert all(n["type"] in NODE_TYPES for n in walk(out) if "type" in n and "children" in n or n.get("type") in ("text", "divider"))


def test_plain_one_line():
    assert md.plain("## 제목\n- **굵게** 항목\n1. `코드`") == "제목 굵게 항목 코드"


def test_links_become_buttons_under_their_block():
    out = md.blocks("PR https://github.com/vulpeszerda/taskforce-engine/pull/86 머지(테스트 통과).\n\n"
                    "- 참고: [설계 문서](https://example.com/docs/design) 와 https://example.com/a.\n")
    buttons = [n for n in walk(out) if n.get("type") == "button"]
    assert [(b["label"], b["action"]["url"]) for b in buttons] == [
        ("taskforce-engine PR #86", "https://github.com/vulpeszerda/taskforce-engine/pull/86"),
        ("설계 문서", "https://example.com/docs/design"),
        ("example.com/a", "https://example.com/a"),
    ]
    # 버튼 줄은 해당 블록 바로 다음에 온다
    assert out[1]["type"] == "row" and out[1]["children"][0]["type"] == "button"


def test_no_links_no_buttons():
    assert md.link_buttons("링크 없는 글") is None
