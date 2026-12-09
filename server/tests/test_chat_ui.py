"""대화 답 안 UI 블록(```moonlet-ui) — 검사기·템플릿 다섯 개·doc()/blocks()·옛 앱 대체 글·이용 기록(UX-286, 집주인 결정 UP-292·293)."""

import json
from pathlib import Path

from moonlet_server.ui import chat_ui, compat, markdown
from moonlet_server.ui.nodes import NODE_TYPES, screen

from test_ui import walk
from ui_fixtures import env  # noqa: F401  (fixture 재사용)


def block(value) -> str:
    return "```moonlet-ui\n" + (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)) + "\n```"


def types(node) -> list[str]:
    return [n["type"] for n in walk(node) if "type" in n]


# 상한 길이 그대로의 글을 하나씩 섞는다(issue #797 — label·note 10자, caption 16자가 304dp 본문 한 칸에 보이는지 스냅샷으로 본다)
LONG_LABEL = "이번 달 남은 예산"  # 10자
LONG_NOTE = "내일 오전 중 1건"  # 10자
LONG_CAPTION = "바닷가 산책길에서 본 저녁노을"  # 16자
STATS = {"template": "stats", "title": None, "data": {"title": "이번 주", "items": [
    {"label": "방문", "value": "12", "unit": "회"}, {"label": "사진", "value": "48", "tone": "success"},
    {"label": "일정", "value": "3", "note": LONG_NOTE}, {"label": LONG_LABEL, "value": "2", "unit": "만원", "tone": "warning"}]}}
STEPS = {"template": "steps", "data": {"title": "이사 준비", "items": [
    {"title": "짐 싸기", "state": "done"}, {"title": "트럭 부르기", "detail": "오전 9시", "state": "now"}, {"title": "청소", "state": "todo"}]}}
GALLERY = {"template": "gallery", "data": {"title": "주말", "images": [
    {"url": f"https://example.com/{i}.jpg", "caption": LONG_CAPTION if i == 1 else f"사진 {i}" if i % 2 else None} for i in range(8)]}}
CARD = {"template": "card", "data": {"title": "택배 도착", "body": "**현관** 앞에 있어요", "icon": "info", "tone": "info",
                                     "link": {"label": "조회", "url": "https://example.com/t"}}}
ACTIONS = {"template": "actions", "data": {"items": [
    {"label": "지도 열기", "icon": "open_in_new", "do": {"type": "open_url", "url": "https://maps.example.com"}},
    {"label": "주소 복사", "do": {"type": "copy", "text": "서울시 어딘가 1"}},
    {"label": "대화 #12", "do": {"type": "navigate", "route": "griffin/12"}}]}}


# ── 템플릿 다섯 개 펼침 ──

def test_five_templates_expand_to_existing_nodes_only():
    for value in (CARD, STATS, STEPS, ACTIONS, GALLERY):
        value = {k: v for k, v in value.items() if v is not None}
        r = chat_ui.check(json.dumps(value, ensure_ascii=False))
        assert r.node is not None, (value["template"], r.errors)
        assert r.errors == [], (value["template"], r.errors)
        assert set(types(r.node)) <= NODE_TYPES | {"open_url", "copy", "navigate"}, value["template"]
        assert r.shape == value["template"] and r.summary == ""
        assert r.runs and all(p["text"] for p in r.runs)


def grid_rows(node) -> list[dict]:
    """템플릿 맨 위 column의 가로 줄들(제목 글 다음)."""
    return [c for c in node["children"] if c["type"] == "row"]


def test_stats_two_cells_per_line_share_width():
    """칸 폭을 고정하지 않고 줄마다 2칸이 남는 폭을 반씩 나눈다 — 304dp tf 본문에서도 2×2(issue #797)."""
    r = chat_ui.check(json.dumps({"template": "stats", "data": STATS["data"]}, ensure_ascii=False))
    rows = grid_rows(r.node)
    assert len(rows) == 2 and all(not x.get("wrap") and x["width"] == "fill" and x["spacing"] == "sm" for x in rows)
    cells = [c for x in rows for c in x["children"]]
    assert len(cells) == 4 and all(c["type"] == "card" and c["variant"] == "tinted" and c["weight"] == 1 and "width" not in c
                                   for c in cells)
    value = next(n for n in walk(cells[1]) if n.get("style") == "headline_small")
    assert value["text"] == "48" and value["font_weight"] == "bold" and value["color"] == "success"
    alt = "".join(p["text"] for p in r.runs)
    assert alt.split("\n")[:4] == ["이번 주", "방문", "12 회", "사진"]  # 옛 앱 대체 글: 칸마다 줄(두 칸을 한 줄로 잇지 않는다)


def test_stats_odd_last_line_keeps_same_width():
    r = chat_ui.check(json.dumps({"template": "stats", "data": {"items": STATS["data"]["items"][:3]}}, ensure_ascii=False))
    last = grid_rows(r.node)[-1]["children"]
    assert [c["type"] for c in last] == ["card", "spacer"] and last[1]["weight"] == 1 and last[1]["size"] == "none"


def test_gallery_three_per_line_square_tiles():
    """8장 → 3·3·2, 사진(또는 사진+설명 column)마다 weight=1, 모자란 자리는 빈 칸. 정사각 유지(issue #797)."""
    r = chat_ui.check(json.dumps(GALLERY, ensure_ascii=False))
    rows = grid_rows(r.node)
    assert [len([c for c in x["children"] if c["type"] != "spacer"]) for x in rows] == [3, 3, 2]
    assert all(len(x["children"]) == 3 and all(c["weight"] == 1 for c in x["children"]) for x in rows)
    with_caption = rows[0]["children"][1]
    assert with_caption["type"] == "column" and with_caption["children"][0]["width"] == "fill"
    cap = with_caption["children"][1]
    assert cap["text"] == LONG_CAPTION and cap["max_lines"] == 2


def test_text_limits_match_visible_length():
    """상한 = 좁은 본문 한 칸에 보이는 길이. 넘으면 경로·고칠 값과 함께 오류(모델이 check_ui로 보고 줄인다)."""
    items = [{"label": LONG_LABEL + "요", "value": "123456789", "unit": "12345", "note": LONG_NOTE + "요"},
             {"label": LONG_LABEL, "value": "12345678", "unit": "1234", "note": LONG_NOTE}]
    r = chat_ui.check(json.dumps({"template": "stats", "data": {"items": items}}, ensure_ascii=False))
    assert r.errors == ["data.items[0].label: 11자는 너무 김 — 10자까지(뒤를 자름)",
                        "data.items[0].value: 9자는 너무 김 — 8자까지(뒤를 자름)",
                        "data.items[0].unit: 5자는 너무 김 — 4자까지(뒤를 자름)",
                        "data.items[0].note: 11자는 너무 김 — 10자까지(뒤를 자름)"]
    g = chat_ui.check(json.dumps({"template": "gallery", "data": {"images": [
        {"url": "https://a.b/1.jpg", "caption": LONG_CAPTION + "요"}, {"url": "https://a.b/2.jpg", "caption": LONG_CAPTION}]}},
        ensure_ascii=False))
    assert g.errors == ["data.images[0].caption: 17자는 너무 김 — 16자까지(뒤를 자름)"]


def test_steps_draw_like_tf_vertical_steps():
    r = chat_ui.check(json.dumps(STEPS, ensure_ascii=False))
    dots = [n for n in walk(r.node) if n.get("type") == "status"]
    assert [d["tone"] for d in dots] == ["done", "live"]  # todo는 빈 원(box)
    now = next(n for n in walk(r.node) if n.get("text") == "트럭 부르기")
    assert now["font_weight"] == "bold"
    lines = [n for n in walk(r.node) if n.get("bg") == "line_strong"]
    assert len(lines) == 2  # 끝 단계는 선 없음


def test_actions_first_tonal_rest_outlined():
    r = chat_ui.check(json.dumps(ACTIONS, ensure_ascii=False))
    buttons = [n for n in walk(r.node) if n.get("type") == "button"]
    assert [b["variant"] for b in buttons] == ["tonal", "outlined", "outlined"]
    assert buttons[2]["action"] == {"type": "navigate", "route": "griffin/12", "params": {}}
    assert {"text": "지도 열기", "url": "https://maps.example.com"} in r.runs


def test_gallery_eight_square_tiles_open_original():
    r = chat_ui.check(json.dumps(GALLERY, ensure_ascii=False))
    imgs = [n for n in walk(r.node) if n.get("type") == "image"]
    assert len(imgs) == 8 and all(i["aspect"] == 1 and i["click"]["type"] == "open_url" for i in imgs)


def test_gallery_accepts_moonlet_file_address_but_not_http():
    r = chat_ui.check(json.dumps({"template": "gallery", "data": {"images": [
        {"url": "/api/cc/file?s=1&n=a.png"}, {"url": "http://x.com/a.jpg"}, {"url": "https://x.com/b.jpg"}]}}))
    imgs = [i for i in walk(r.node) if i.get("type") == "image"]
    assert [i["url"] for i in imgs] == ["/api/cc/file?s=1&n=a.png", "https://x.com/b.jpg"]
    assert "click" not in imgs[0] and imgs[1]["click"]["type"] == "open_url"  # 파일 주소는 로그인이 있어야 열려 누름 없음
    assert any("images[1].url" in e for e in r.errors)


# ── 자유형 · 거부 · 부분 대체 ──

def test_free_tree_with_template_inside():
    tree = {"tree": {"type": "column", "spacing": "sm", "children": [
        {"type": "text", "text": "요약", "style": "title_small"},
        {"type": "template", "template": "steps", "data": STEPS["data"]}]}}
    r = chat_ui.check(json.dumps(tree, ensure_ascii=False))
    assert r.errors == [] and r.shape == "free" and r.summary.startswith("column,text,column")
    assert "요약" in r.runs[0]["text"]


def test_hex_color_is_dropped_with_path_and_fix():
    tree = {"tree": {"type": "column", "children": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"},
                                                     {"type": "text", "text": "c", "color": "#ff0000"}]}}
    r = chat_ui.check(json.dumps(tree))
    assert r.errors == ['tree.children[2].color: "#ff0000"은 색 이름이 아님 — accent·danger·text_muted 등 색 이름']
    assert "color" not in r.node["children"][2] and r.node["children"][2]["text"] == "c"


def test_bad_tokens_are_dropped():
    tree = {"tree": {"type": "card", "padding": 12, "radius": "huge", "spacing": "md", "children": [
        {"type": "text", "text": "x", "style": "display_large", "width": 999},
        {"type": "icon", "name": "check", "size": "m"}]}}
    r = chat_ui.check(json.dumps(tree))
    assert r.node["spacing"] == "md" and "padding" not in r.node and "radius" not in r.node
    t = r.node["children"][0]
    assert "style" not in t and "width" not in t
    assert any("display_*" in e for e in r.errors)
    assert r.node["children"][1]["path"]  # 아이콘 이름 → 경로


def test_blocked_node_and_command_fall_back_only_that_branch():
    tree = {"tree": {"type": "column", "children": [
        {"type": "text", "text": "남는 글"},
        {"type": "text_field", "id": "x"},
        {"type": "button", "label": "지우기", "action": {"type": "call", "name": "delete"}},
        {"type": "button", "label": "뒤로", "action": {"type": "back"}},
        {"type": "nope"}]}}
    r = chat_ui.check(json.dumps(tree))
    kids = r.node["children"]
    assert kids[0] == {"type": "text", "text": "남는 글"}
    for k in kids[1:]:  # 틀린 가지는 원문 글
        assert k["type"] == "text" and k["font"] == "mono" and k["text"].startswith("{")
    assert len(r.errors) == 4
    assert any("text_field" in e for e in r.errors) and any("등록되지 않은" in e for e in r.errors)


def test_commands_allowed_and_conditions():
    def btn(cmd):
        return chat_ui.check(json.dumps({"tree": {"type": "button", "label": "b", "action": cmd}}))

    assert btn({"type": "open_url", "url": "https://a.b"}).node["type"] == "button"
    assert btn({"type": "open_url", "url": "moonlet://griffin/3"}).node["type"] == "button"
    assert btn({"type": "open_url", "url": "javascript:alert(1)"}).node is None  # 맨 위 노드가 틀리면 블록 전체가 원문
    assert btn({"type": "copy", "text": "x" * 2001}).node is None
    assert btn({"type": "navigate", "route": "tf/moonlet.LEADER-1"}).node is not None
    assert btn({"type": "navigate", "route": "admin.members"}).node is None
    sheet = btn({"type": "sheet", "title": "자세히", "body": [{"type": "text", "text": "안", "color": "#000"}]})
    assert sheet.node["action"]["body"][0] == {"type": "text", "text": "안"} and sheet.errors
    for t in ("back", "reload", "toast", "render", "share", "open_menu", "stock_key"):  # stock_key: 주문 서명은 주식 화면의 액션 응답으로만(AR-57)
        assert btn({"type": t}).node is None, t


def test_broken_json_or_top_level_shape_returns_none():
    assert chat_ui.check("{not json").node is None
    assert "JSON이 깨짐" in chat_ui.check("{not json").errors[0]
    assert chat_ui.check("[1, 2]").node is None
    assert chat_ui.check('{"template": "graph", "data": {}}').node is None


def test_missing_closing_braces_are_filled():
    """issue #1002 — 주식 노바 실측 답(TSMC 턴)처럼 맨 끝 }만 빠진 블록은 채워 그리고, check_ui에는 고칠 것으로 알린다."""
    nova = ('{"template":"stats","data":{"title":"TSMC 3Q26 실적(10/15 발표)","items":[{"label":"매출","value":"$46.72B"},'
            '{"label":"순이익률","value":"51.1%"}]}')
    r = chat_ui.check(nova)
    assert r.node is not None and r.shape == "stats"
    assert "순이익률" in json.dumps(r.node, ensure_ascii=False)
    assert len(r.errors) == 1 and "끝 괄호가 모자람" in r.errors[0] and "}를" in r.errors[0]
    # 여러 개·줄바꿈 뒤에 모자라도
    r = chat_ui.check('{"template": "steps", "data": {"items": [{"title": "a"}, {"title": "b"}\n')
    assert r.node is not None and "]}}" in r.errors[0]
    # 따옴표 안 괄호는 세지 않는다
    r = chat_ui.check('{"template":"stats","data":{"items":[{"label":"{a","value":"[1"}]}')
    assert r.node is not None and "끝 괄호가 모자람" in r.errors[0]
    # 다른 데가 깨진 글은 지금처럼 원문 코드 블록
    for bad in ('{"template": "card", ', '{"template": "stats", "data": {"items": [}}', '{"template": "stats", "data": {"title": "a',
                '{"template":"stats","data":{"items":[]}}}'):
        r = chat_ui.check(bad)
        assert r.node is None and "JSON이 깨짐" in r.errors[0], bad
    # 그릴 때(markdown)도 그래프로
    assert [b["t"] for b in markdown.doc(f"요점\n\n```moonlet-ui\n{nova}\n```\n")] == ["p", "ui"]


def test_limits():
    assert chat_ui.check(json.dumps({"tree": {"type": "text", "text": "x" * 17000}})).node is None  # 16KB
    deep = {"type": "text", "text": "끝"}
    for _ in range(9):
        deep = {"type": "column", "children": [deep]}
    r = chat_ui.check(json.dumps({"tree": deep}))
    assert any("깊이" in e for e in r.errors)
    many = {"tree": {"type": "column", "children": [{"type": "divider"}] * 250}}
    r = chat_ui.check(json.dumps(many))
    assert len(r.node["children"]) == 199 and any("200개" in e for e in r.errors)
    imgs = {"tree": {"type": "row", "children": [{"type": "image", "url": f"https://a.b/{i}"} for i in range(10)]}}
    r = chat_ui.check(json.dumps(imgs))
    assert sum(1 for n in r.node["children"] if n["type"] == "image") == 8
    btns = {"tree": {"type": "row", "children": [{"type": "button", "label": "b", "action": {"type": "copy", "text": "c"}}] * 8}}
    r = chat_ui.check(json.dumps(btns))
    assert sum(1 for n in r.node["children"] if n["type"] == "button") == 6
    r = chat_ui.check(json.dumps({"tree": {"type": "text", "text": "가" * 2500}}))
    assert len(r.node["text"]) == 2000 and r.errors


# ── doc() · blocks() ──

def test_doc_ui_block_and_private_fields_not_sent():
    out = markdown.doc("요점 한 줄\n\n" + block(STEPS) + "\n\n끝")
    assert [b["t"] for b in out] == ["p", "ui", "p"]
    assert out[1]["gap"] == "md" and out[1]["node"]["type"] == "column" and out[1]["runs"]
    assert not any(k in b for b in out for k in markdown._PRIVATE)


def test_doc_broken_block_stays_code_and_sixth_block_is_code():
    out = markdown.doc(block("{oops"))
    assert out[0]["t"] == "code" and out[0]["text"] == "{oops"
    many = "\n\n".join(block(CARD) for _ in range(6))
    assert [b["t"] for b in markdown.doc(many)] == ["ui"] * 5 + ["ui", "code"]  # 6번째 위 안내(DV-1662) + 원문


def test_streaming_open_block_waits():
    half = "답\n\n```moonlet-ui\n{\"template\": \"stats\", \"da"
    assert [b["t"] for b in markdown.doc(half, live=True)] == ["p", "ui_wait"]
    assert markdown.doc(half, live=True)[1]["runs"] == [{"text": "그리는 중…"}]
    assert markdown.doc(half)[1]["t"] == "code"  # 끝난 답에서 안 닫힌 블록은 원문
    done = half + "ta\": " + json.dumps(STATS["data"], ensure_ascii=False) + "}\n```"
    assert [b["t"] for b in markdown.doc(done, live=True)] == ["p", "ui"]
    nodes = markdown.blocks(half, rich=True, live=True)
    assert nodes[-1]["text"] == "그리는 중…"


def test_blocks_wrap_ui_with_fallback_and_compat_swaps_for_old_apps():
    for rich in (False, True):
        nodes = markdown.blocks("앞\n\n" + block(CARD), rich=rich)
        wrapper = nodes[-1]
        assert wrapper["children"][0]["type"] == "card" and compat.CHAT_UI_ALT in wrapper
        s = screen("t", *nodes)
        old = compat.downgrade(s, 34)
        assert compat.CHAT_UI_ALT not in json.dumps(old) and '"card"' not in json.dumps(old)
        alt = old["body"][-1]
        assert alt["type"] == "text" and alt["text"].startswith("택배 도착")
        new = compat.downgrade(s, 35)
        assert compat.CHAT_UI_ALT not in json.dumps(new) and new["body"][-1]["children"][0]["type"] == "card"
        if rich:
            assert wrapper["padding"][0] == "md" and alt["padding"][0] == "md"


def _ui_pads(value: str) -> list[list[str]]:
    """rich=False(tf 티켓 글)에서 UI 블록을 싸는 묶음들의 padding [위, 오른쪽, 아래, 왼쪽]."""
    return [n["padding"] for n in markdown.blocks(value) if compat.CHAT_UI_ALT in n]


def test_plain_blocks_space_ui_12dp_above_and_below():
    """바깥 spacing xs(4) + padding sm(8) = 12(UX-326). 이어진 블록 사이는 앞 블록의 아래 padding이 맡는다."""
    chart = block({"template": "chart", "data": {"kind": "line", "title": "기온", "unit": "도", "labels": ["월", "화"],
                                                 "series": [{"values": [1, 2]}]}})
    none, below = ["none"] * 4, ["none", "none", "sm", "none"]
    for ui in (chart, block(CARD), block(STEPS)):
        assert _ui_pads(ui) == [none]
        assert _ui_pads("\n\n".join([ui, ui, ui])) == [below, below, none]
        assert _ui_pads(f"글\n\n{ui}\n\n글") == [["sm", "none", "sm", "none"]]
        for before in ("- 하나", "| a |\n|---|\n| 1 |", "```\nls\n```", "> 인용", "---"):
            assert _ui_pads(f"{before}\n\n{ui}") == [["sm", "none", "none", "none"]], before
        assert _ui_pads(f"## 제목\n\n{ui}") == [["xs", "none", "none", "none"]]
        assert _ui_pads(f"글\n\n## 제목\n\n{ui}\n\n글") == [["xs", "none", "sm", "none"]]
        assert _ui_pads(f"{ui}\n\n## 제목") == [below]
    # 넘침 안내(6번째 위)는 바로 아래 원문과 4 그대로 붙는다
    assert _ui_pads("\n\n".join([chart] * 6)) == [below] * 5 + [none]
    # 노드 수는 그대로(접은 본문이 노드 수로 자른다) · UI 블록이 없는 글에는 빈 padding이 생기지 않는다
    assert len(markdown.blocks(f"글\n\n{chart}\n\n{chart}\n\n글")) == 4
    assert "padding" not in markdown.blocks("글\n\n글")[0]
    # 옛 앱 대체 글에도 같은 padding
    old = compat.downgrade(screen("t", *markdown.blocks(f"글\n\n{chart}\n\n글")), 34)
    assert old["body"][1]["type"] == "text" and old["body"][1]["padding"] == ["sm", "none", "sm", "none"]


def test_compat_effects_sheet_inside_and_unchanged_screen_is_same_object():
    nodes = markdown.blocks(block(ACTIONS))
    effects = [{"type": "sheet", "title": "s", "body": nodes}]
    assert compat.downgrade_effects(effects, 30)[0]["body"][0]["type"] == "text"
    plain = screen("t", *markdown.blocks("그냥 글"))
    assert compat.downgrade(plain, 34) is plain


def test_blocks_keep_old_shapes_for_plain_markdown():
    value = "# 제목\n\n- 하나 https://a.b\n  - 둘\n\n| a | b |\n|---|---|\n| 1 |\n\n> 인용\n\n---\n\n```sh\n$ ls\n```"
    for rich in (False, True):
        nodes = markdown.blocks(value, rich=rich)
        assert compat.CHAT_UI_ALT not in json.dumps(nodes)
    plain = markdown.blocks(value)
    assert plain[0]["style"] == "title_medium" and plain[0]["text"] == "제목"
    assert any(n.get("type") == "row" and n.get("wrap") for n in plain)  # 링크 버튼 줄(렌더러 10 미만)


def test_tf_ticket_screen_draws_ui_for_renderer35_and_text_for_older(env):
    from test_api import OWNER, login
    from test_tf import _set_show

    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, kind="directive", title="진행 보고", body="요점: 둘째 단계예요\n\n" + block(STEPS), data={})

    def page(v):
        r = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}},
                        headers=owner | {"X-Moonlet-UI": str(v)})
        assert r.status_code == 200, r.text
        return r.json()

    new, old = page(35), page(34)
    assert compat.CHAT_UI_ALT not in json.dumps(new) and compat.CHAT_UI_ALT not in json.dumps(old)
    assert any(n.get("type") == "status" and n.get("tone") == "live" and n.get("style") == "dot" for n in walk(new["body"]))
    alt = [n for n in walk(old["body"]) if n.get("type") == "text" and n.get("text", "").startswith("이사 준비")]
    assert alt and "트럭 부르기" in alt[0]["text"]
    assert "moonlet-ui" not in json.dumps(new, ensure_ascii=False)  # 원문 코드 블록으로 새지 않는다


APP_DOC = Path(__file__).parents[2] / "client/shared/ui/src/jvmTest/resources/griffin/chat-ui-doc.json"
APP_ANSWER = "\n\n".join([
    "이번 주 집안일을 정리했어요. **숫자 먼저** 보세요.",
    block({"template": "stats", "data": STATS["data"]}),
    block(STEPS),
    "자세한 건 아래 카드와 버튼으로요.",
    block(CARD),
    block(ACTIONS),
    block(GALLERY),
])
# 집주인 시험(세션 268)에서 나온 두 모양(DV-1662): (가) 자유형 가로 줄 안 카드 둘 — 한쪽 설명이 두 줄 · (나) 진행 막대 + 퍼센트 글 작은 카드
CARD_ROW = {"tree": {"type": "row", "spacing": "sm", "children": [
    {"type": "card", "variant": "tinted", "weight": 1, "padding": "md", "spacing": "xs", "children": [
        {"type": "text", "text": "세탁기", "style": "title_small", "font_weight": "semibold"},
        {"type": "text", "text": "오늘 저녁", "style": "body_small", "color": "text_muted"}]},
    {"type": "card", "variant": "tinted", "weight": 1, "padding": "md", "spacing": "xs", "children": [
        {"type": "text", "text": "건조기", "style": "title_small", "font_weight": "semibold"},
        {"type": "text", "text": "내일 아침까지 말려서 개어 둬요", "style": "body_small", "color": "text_muted"}]}]}}
PROGRESS_CARD = {"tree": {"type": "card", "variant": "tinted", "padding": "md", "spacing": "sm", "children": [
    {"type": "text", "text": "이사 준비", "style": "label_medium", "color": "text_muted"},
    {"type": "row", "align": "center", "spacing": "sm", "children": [
        {"type": "progress", "value": 0.8, "weight": 1},
        {"type": "text", "text": "80%", "style": "label_medium", "color": "text_muted"}]}]}}
# 블록 6개 — 6번째(actions)는 답 하나 상한(5개)을 넘어 원문 코드 블록으로 보인다
APP_MORE = "\n\n".join([
    "세탁·이사 진행을 보여 드릴게요.",
    block(CARD_ROW),
    block(PROGRESS_CARD),
    block({"template": "stats", "data": STATS["data"]}),
    block(STEPS),
    block(CARD),
    block(ACTIONS),
])


def test_app_fixture_doc_with_five_templates():
    """앱 스냅샷·시험(ChatUiTest.kt)이 그리는 답 — 서버 doc()가 실제로 내는 블록이다. 템플릿 모양이 바뀌면 여기서 걸린다:
    고정본을 지우고 이 시험을 다시 돌려 새로 쓰고, 앱 시험도 맞춘다. 흘러오는 중(ui_wait) 한 장면도 함께."""
    streaming = APP_ANSWER[:APP_ANSWER.rindex("```moonlet-ui")] + "```moonlet-ui\n{\"templ"  # 마지막(gallery) 블록이 오는 중
    out = {"done": markdown.doc(APP_ANSWER), "live": markdown.doc(streaming, live=True), "more": markdown.doc(APP_MORE)}
    assert [b["t"] for b in out["done"]] == ["p", "ui", "ui", "p", "ui", "ui", "ui"]
    assert out["live"][-1]["t"] == "ui_wait"
    assert [b["t"] for b in out["more"]] == ["p", "ui", "ui", "ui", "ui", "ui", "ui", "code"]  # 6번째 위 안내 + 원문
    if not APP_DOC.exists():
        APP_DOC.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    assert json.loads(APP_DOC.read_text()) == out


# ── 넘친 블록 안내 · check_ui 답 전체 · 가로 줄 카드 높이 (DV-1662, UX-296) ──

def test_overflow_note_once_above_first_extra_block():
    value = "\n\n".join(block(STEPS) for _ in range(7))
    out = markdown.doc(value)
    assert [b["t"] for b in out] == ["ui"] * 5 + ["ui", "code", "code"]
    note = out[5]
    assert note["node"] == {"type": "text", "text": chat_ui.OVERFLOW_NOTE, "style": "label_medium", "color": "text_muted"}
    assert note["runs"] == [{"text": chat_ui.OVERFLOW_NOTE}] and "5개까지" in chat_ui.OVERFLOW_NOTE
    assert note["gap"] == "md" and out[6]["gap"] == "xs" and out[7]["gap"] == "md"
    assert sum(b["t"] == "ui" and b["runs"][0]["text"] == chat_ui.OVERFLOW_NOTE for b in out) == 1
    # 깨진 블록(상한 안)은 안내 없이 원문만
    broken = markdown.doc(block("{\"template\": "))
    assert [b["t"] for b in broken] == ["code"]


def test_overflow_live_block_has_no_wait():
    five = "\n\n".join(block(STEPS) for _ in range(5))
    sixth = markdown.doc(five + "\n\n```moonlet-ui\n{\"templ", live=True)
    assert [b["t"] for b in sixth][-2:] == ["ui", "code"] and sixth[-2]["runs"][0]["text"] == chat_ui.OVERFLOW_NOTE
    assert all(b["t"] != "ui_wait" for b in sixth)
    fifth = markdown.doc("\n\n".join(block(STEPS) for _ in range(4)) + "\n\n```moonlet-ui\n{\"templ", live=True)
    assert fifth[-1]["t"] == "ui_wait"  # 상한 안의 흘러오는 블록은 그대로 '그리는 중'


def test_overflow_note_in_blocks_and_old_app_text():
    value = "\n\n".join(block(STEPS) for _ in range(6))
    nodes = markdown.blocks(value, rich=True)
    notes = [n for n in walk(nodes) if n.get("type") == "text" and n.get("text") == chat_ui.OVERFLOW_NOTE]
    assert notes and notes[0]["style"] == "label_medium"
    old = compat.downgrade({"type": "column", "children": nodes}, 34)
    assert chat_ui.OVERFLOW_NOTE in json.dumps(old, ensure_ascii=False)


def test_ui_sources_reads_same_fences_as_parse():
    value = "글\n\n```sh\n$ ls\n```\n\n" + block(STEPS) + "\n\n| a |\n|---|\n| 1 |\n\n> 인용\n\n" + block(CARD) + "\n\n```moonlet-ui\n{\"x\""
    got = markdown.ui_sources(value)
    assert [json.loads(s)["template"] for s in got[:2]] == ["steps", "card"] and got[2] == "{\"x\""
    assert sum(b["t"] in ("ui", "code") for b in markdown.doc(value)) == 4  # sh + 3


def test_check_ui_answer_counts_and_checks_each_block():
    from moonlet_server.ccengine import ui_mcp

    bad = {"tree": {"type": "row", "children": [{"type": "text", "text": "a", "bg": "#FF0000"}]}}
    answer = "\n\n".join(["요점", block({"template": "stats", "data": STATS["data"]}), block(bad), *(block(STEPS) for _ in range(5))])
    msg, err = ui_mcp.call({"answer": answer})
    lines = msg.split("\n")
    assert err and lines[0].startswith("블록 7개 중 5개만 그려집니다 — 답 하나에 5개까지. 6·7번은 원문 코드 블록으로 보입니다")
    assert lines[1] == "- 1번(템플릿 stats): 통과"
    assert lines[2].startswith("- 2번(자유형): 일부만 그려짐 — tree.children[0].bg: \"#FF0000\"은 색 이름이 아님 — accent·danger·text_muted")
    assert lines[6].startswith("- 6번: 넘친 블록") and lines[7].startswith("- 7번: 넘친 블록")
    ok, err = ui_mcp.call({"answer": "요점\n\n" + block(STEPS)})
    assert not err and "- 1번(템플릿 steps): 통과" in ok
    assert ui_mcp.call({"answer": "블록 없는 답"}) == ("moonlet-ui 블록이 없음", False)
    broken, err = ui_mcp.call({"answer": block("{\"template\": ")})
    assert err and "- 1번: 그려지지 않음(원문 코드 블록) — 블록: JSON이 깨짐" in broken
    # block 하나는 지금처럼
    one, err = ui_mcp.call({"block": json.dumps(STEPS, ensure_ascii=False)})
    assert not err and one.startswith("통과(템플릿 steps)")
    assert ui_mcp.call({})[1] is True
    schema = ui_mcp._TOOLS[0]["inputSchema"]
    assert set(schema["properties"]) == {"block", "answer"} and "required" not in schema
    assert "answer" in ui_mcp._TOOLS[0]["description"]


def card_node(txt: str, **extra) -> dict:
    return {"type": "card", "children": [{"type": "text", "text": txt}], **extra}


def test_cards_in_row_fill_height():
    r = chat_ui.check(json.dumps(CARD_ROW, ensure_ascii=False))
    assert r.errors == [] and [c["height"] for c in r.node["children"]] == ["fill", "fill"]
    # wrap 줄·카드 하나 줄은 안 붙임, 직접 준 height는 그대로
    for tree in ({"type": "row", "wrap": True, "children": [card_node("a"), card_node("b")]},
                 {"type": "row", "children": [card_node("a"), {"type": "text", "text": "b"}]}):
        r = chat_ui.check(json.dumps({"tree": tree}))
        assert all("height" not in c for c in r.node["children"]), tree
    r = chat_ui.check(json.dumps({"tree": {"type": "row", "children": [card_node("a", height=80), card_node("b")]}}))
    assert [c["height"] for c in r.node["children"]] == [80, "fill"]
    # 템플릿 card를 펼친 칸도 카드다
    tpl = {"type": "template", "template": "card", "data": {"title": "t"}}
    r = chat_ui.check(json.dumps({"tree": {"type": "row", "children": [tpl, card_node("b", weight=1)]}}, ensure_ascii=False))
    assert [c["height"] for c in r.node["children"]] == ["fill", "fill"]


def test_stats_cells_fill_height():
    r = chat_ui.check(json.dumps({"template": "stats", "data": STATS["data"]}, ensure_ascii=False))
    cells = [c for x in grid_rows(r.node) for c in x["children"]]
    assert all(c["height"] == "fill" for c in cells)


# ── 이용 기록 ──

class FakeRecorder:
    def __init__(self):
        self.rows = []

    def add(self, **row):
        self.rows.append(row)


def test_usage_one_row_per_block_in_existing_table_columns():
    rec = FakeRecorder()
    chat_ui.set_recorder(rec)
    try:
        value = block(STEPS) + "\n\n" + block({"tree": {"type": "row", "children": [{"type": "text", "text": "a", "color": "#fff"}]}})
        markdown.doc(value)
        markdown.doc(value)  # 다시 그려도 같은 블록은 한 번
        markdown.blocks(value)
    finally:
        chat_ui.set_recorder(None)
    assert rec.rows == [
        {"source": "server", "name": "chat_ui", "target": "steps", "detail": None, "status": 200},
        {"source": "server", "name": "chat_ui", "target": "free", "detail": "row,text", "status": 422},
    ]
    from moonlet_server.models import UsageEvent

    cols = set(UsageEvent.__table__.columns.keys())
    assert all(set(r) <= cols for r in rec.rows)  # 기존 표 그대로(새 칸 없음)
