from moonlet_server.ui import links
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


def test_app_screen_links():
    """moonlet:// = 앱 안 화면 링크(DV-437 → 경로형 LEADER-661). 맨 주소·[글](주소) 모두 링크가 되고,
    옛 앱용 링크 버튼은 open_url이 아니라 navigate — 링크 여는 법을 모르는 앱에서도 그 화면이 열린다. 옛 주소도 같다."""
    value = "참고: moonlet://griffin/12 · [그 대화](moonlet://admin.cc/session?s=3) · moonlet://tf/tftf.UP-10"
    assert md.links(value) == [("그 대화", "moonlet://admin.cc/session?s=3"), ("그리핀 대화 #12", "moonlet://griffin/12"),
                               ("tftf.UP-10", "moonlet://tf/tftf.UP-10")]
    buttons = md.link_buttons(value)["children"]
    assert buttons[0]["action"] == {"type": "navigate", "route": "admin.cc/session", "params": {"s": "3"}}
    assert buttons[1]["action"] == {"type": "navigate", "route": "admin.cc/session", "params": {"s": "12"}}
    assert buttons[2]["action"] == {"type": "navigate", "route": "tf/ticket", "params": {"t": "UP-10", "node": "tftf:/"}}
    assert md.link_command("https://x.y/z") == {"type": "open_url", "url": "https://x.y/z"}
    # 글 안 맨 주소는 이름으로 보인다(LEADER-661) — 누르면 그 주소
    assert [p for p in md.runs(value) if p.get("url")] == [
        {"text": "그리핀 대화 #12", "url": "moonlet://griffin/12"},
        {"text": "그 대화", "url": "moonlet://admin.cc/session?s=3"},
        {"text": "tftf.UP-10", "url": "moonlet://tf/tftf.UP-10"}]
    assert md.runs("옛 주소 moonlet://admin.cc/session?s=7.")[1] == {"text": "그리핀 대화 #7", "url": "moonlet://admin.cc/session?s=7"}
    assert md.runs("https://x.y/z")[0] == {"text": "https://x.y/z", "url": "https://x.y/z"}
    assert md.inline_links("붙여 넣음 moonlet://admin.cc/session?s=7") == [
        {"text": "moonlet://admin.cc/session?s=7", "url": "moonlet://admin.cc/session?s=7"}]
    # 내 말풍선(렌더러 10 links): 맨 앱 안 주소는 글에서도 이름으로 — 끝 문장부호·비슷한 주소·바깥 주소는 그대로
    assert md.named_links("봐 moonlet://griffin/30, moonlet://griffin/3. https://x.y/z") == (
        "봐 그리핀 대화 #30, 그리핀 대화 #3. https://x.y/z",
        [{"text": "그리핀 대화 #30", "url": "moonlet://griffin/30"}, {"text": "그리핀 대화 #3", "url": "moonlet://griffin/3"},
         {"text": "https://x.y/z", "url": "https://x.y/z"}])


def test_path_links_resolve():
    """경로형 주소(LEADER-661) → 서버 화면. 옛 앱은 경로를 route로 보내므로 서버가 푼다(routers/ui.py). 티켓 접두어
    전(`LEADER-646`)·후(`moonlet.LEADER-646`, taskforce-engine#326) 모두 열리고, 옛 주소·다른 화면은 그대로."""
    r = lambda route, params=None: links.resolve(route, params or {}, "moonlet:/")  # noqa: E731
    assert r("griffin/12") == ("admin.cc/session", {"s": "12"})
    assert r("tf/moonlet.LEADER-646") == ("tf/ticket", {"t": "LEADER-646", "node": "moonlet:/"})
    assert r("tf/tftf.UP-10") == ("tf/ticket", {"t": "UP-10", "node": "tftf:/"})
    assert r("tf/LEADER-646") == ("tf/ticket", {"t": "LEADER-646", "node": "moonlet:/"})
    assert r("tf/ticket", {"node": "tftf:/", "t": "UP-10"}) == ("tf/ticket", {"node": "tftf:/", "t": "UP-10"})
    assert r("tf/ticket", {"t": "tftf.UP-10"}) == ("tf/ticket", {"t": "UP-10", "node": "tftf:/"})
    assert r("admin.cc/session", {"s": "3"}) == ("admin.cc/session", {"s": "3"})
    for other in ("tf", "tf/node", "griffin", "griffin/x", "tf/leader-1"):
        assert r(other) == (other, {})
    assert links.griffin(12) == "moonlet://griffin/12"
    assert links.tf_ticket("moonlet:/", "LEADER-646") == "moonlet://tf/moonlet.LEADER-646"
    assert links.tf_ticket("moonlet:/", "tftf.UP-1") == "moonlet://tf/tftf.UP-1"  # 접두어가 이미 있으면 그대로
    assert links.label("moonlet://tf/ticket?node=moonlet:/&t=LEADER-646") == "moonlet.LEADER-646"
    assert links.label("moonlet://tf/LEADER-646") == "LEADER-646"
    assert links.label("moonlet://tf") is None and links.label("https://x") is None


def test_runs_mark_bold_italic_code_links():
    """DV-411: 렌더러 11은 기호를 걷지 않고 꾸밈 조각으로 싣는다. 이어 붙인 글은 inline()과 같다."""
    # 실제 Claude 답 첫 줄(집주인 기기 화면에서 굵게가 안 나온 줄)
    assert md.runs("**1. 제 글 자체가 빽빽해요**") == [{"text": "1. 제 글 자체가 빽빽해요", "bold": True}]
    line = "`/mcp`나 `IME inset` 같은 *기울임*, **굵게 `코드` 안** 그리고 _밑줄 기울임_"
    assert md.runs(line) == [
        {"text": "/mcp", "code": True}, {"text": "나 "}, {"text": "IME inset", "code": True}, {"text": " 같은 "},
        {"text": "기울임", "italic": True}, {"text": ", "}, {"text": "굵게 ", "bold": True},
        {"text": "코드", "bold": True, "code": True}, {"text": " 안", "bold": True}, {"text": " 그리고 "},
        {"text": "밑줄 기울임", "italic": True},
    ]
    head = line.split(" 그리고")[0]  # inline()은 _기울임_을 모른다
    assert "".join(r["text"] for r in md.runs(head)) == md.inline(head)
    # 링크: [글](주소)는 그 글, 맨 주소는 주소 그대로 — 끝 문장부호·닫는 괄호는 주소에서 뺀다
    assert md.runs("[CLAUDE.md](https://x.com/a)를 보고 (https://ex.com/p). 끝") == [
        {"text": "CLAUDE.md", "url": "https://x.com/a"}, {"text": "를 보고 ("},
        {"text": "https://ex.com/p", "url": "https://ex.com/p"}, {"text": "). 끝"},
    ]
    # 꾸밈 아닌 *·_·코드 안 기호는 그대로
    assert md.runs("snake_case_name 과 2*3*4") == [{"text": "snake_case_name 과 2*3*4"}]
    assert md.runs("`a **b** c`") == [{"text": "a **b** c", "code": True}]


def test_rich_blocks_carry_runs_and_spacing():
    """DV-411: rich는 text에 runs, 블록 간격은 padding 위(제목 위 넓게·제목 아래와 목록 사이 좁게·문단 사이 중간)."""
    out = md.blocks(SAMPLE, rich=True)
    texts = [n for n in walk(out) if n.get("type") == "text"]
    para = next(n for n in texts if n["text"] == "지금 tftf는 멈춘다.")
    assert para["runs"] == [{"text": "지금 tftf는 "}, {"text": "멈춘다", "bold": True}, {"text": "."}]
    assert para["style"] == "body_large"
    assert next(n for n in texts if n["text"] == "배경")["style"] == "title_large"  # 본문(body_large)보다 크게
    plain = next(n for n in texts if n["text"] == "할 일:")
    assert "runs" not in plain  # 꾸밈이 없으면 싣지 않는다
    assert not any("links" in n for n in texts)  # 링크는 runs url
    tops = [n["padding"][0] for n in out]
    # 배경(제목) · 문단 · 할 일 · 1. · LN · AU · 딸린 문장 · 2. · 인용 · 표 · 코드 · 구분선 · 끝.
    # 제목 아래 sm, 목록 사이 md(DV-430 sm → DV-455 Claude 앱처럼 반 줄쯤)
    assert tops == ["none", "sm", "md", "md", "md", "md", "md", "md", "md", "md", "md", "md", "md"]
    # 면 있는 블록(인용·표·코드)은 바깥 column이 띄운다 — 면 안쪽 여백은 그대로
    code = out[10]["children"][0]
    assert code["bg"] == "surface_container_highest" and code["padding"] == "md" and code["border"] == "line"
    assert next(n for n in walk([code]) if n.get("type") == "text")["style"] == "body_medium"  # 인라인 코드와 비슷한 크기(DV-430)
    marker = out[3]["children"][0]  # "1." 표시: 본문보다 옅은 색(DV-430)
    assert marker["color"] == "on_surface_variant" and marker["style"] == "body_large"
    assert md.blocks("# 큰 제목\n본문", rich=True)[0]["style"] == "headline_small"
    assert md.blocks("문단\n\n## 소제목", rich=True)[1]["padding"][0] == "xl"
    assert md.blocks("### 3. 조건부 확률", rich=True)[0]["font_weight"] == "bold"  # 굵기 대비(DV-455)


def _copied(value: str) -> list[str]:
    """rich 코드 블록 복사 버튼이 실은 글들(나온 차례)."""
    return [n["click"]["text"] for n in walk(md.blocks(value, rich=True))
            if n.get("type") == "icon" and (n.get("click") or {}).get("type") == "copy"]


def test_code_block_copy_button():
    """LEADER-561: 펜스 코드 블록 오른쪽 위에 복사 아이콘 — 누르면 블록 글 전체가 클립보드로."""
    assert _copied(SAMPLE) == ['cron = "10 * * * *"']
    assert _copied("```python\nimport os\n\nprint(os.getcwd())\n```") == ["import os\n\nprint(os.getcwd())"]
    # 셸: $ 줄만 프롬프트를 떼고(출력 줄은 뺀다). $가 없는 셸 블록은 그대로
    assert _copied("```console\n$ cd client\n$ ./gradlew build\nBUILD SUCCESSFUL\n```") == ["cd client\n./gradlew build"]
    assert _copied("```bash\nuv run pytest\n```") == ["uv run pytest"]
    assert _copied("```\n$ ls\n```") == ["$ ls"]  # 태그 없는 블록은 셸인지 모르니 그대로
    # 숨김: 트리 그림·빈 블록
    assert _copied("```\nserver/\n├── app\n└── tests\n```") == []
    assert _copied("```\n\n```") == []
    # 옛 앱(rich 아님)에는 붙이지 않는다
    assert not [n for n in walk(md.blocks("```\nls\n```")) if n.get("type") == "icon"]


def test_code_block_copy_on_real_answers():
    """실제 그리핀 답 모양(화면 스냅샷 세션 6 답)에서: 일반·셸 블록엔 버튼, 트리 그림엔 없음."""
    from cc_fixtures import MD_ANSWER
    assert _copied(MD_ANSWER) == ["cd server && uv run pytest", "cd client\n./gradlew :shared:ui:jvmTest"]


def test_rich_table_looks_like_claude_app():
    """DV-455: rich 표는 Claude 앱처럼 — 머리 칸 바탕 없이 굵게, 칸 글 body_medium, 줄 사이 선, 바깥 테두리."""
    table = md.blocks("| 시나리오 | 확률 |\n|---|---|\n| 국지 도발 | **약 25%** |\n| 전면전 | 약 1% |", rich=True)[0]["children"][0]
    assert table["border"] == "line"
    head, line1, row1, line2, row2 = table["children"]
    assert "bg" not in head and all(c["font_weight"] == "bold" for c in head["children"])
    assert line1["type"] == line2["type"] == "divider"
    assert [c["text"] for c in row2["children"]] == ["전면전", "약 1%"]
    assert row1["children"][1]["runs"] == [{"text": "약 25%", "bold": True}] and row1["children"][1]["style"] == "body_medium"
    # 옛 앱(rich 아님) 표는 그대로
    assert md.blocks("| a | b |\n|---|---|\n| 1 | 2 |")[0]["children"][0]["bg"] == "surface_container_high"
