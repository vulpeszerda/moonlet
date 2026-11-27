"""차트(chart)·좌표 그림(canvas) 노드 — 검사·한도·대체 글·바탕 규칙(집주인 지시 LEADER-1092, UX-317, 결정 UP-322~325)."""

import json
import time
from pathlib import Path

import pytest

from moonlet_server.ui import chat_ui, compat, figure, markdown
from moonlet_server.ui.nodes import button, canvas, card, chart, column, disclosure, render, screen, sheet, text

from test_chat_ui import block
from test_ui import walk
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

LINE = {"kind": "line", "title": "우리집 에너지", "unit": "kWh", "labels": ["6월", "7월", "8월"],
        "series": [{"name": "전기", "values": [260, 330, 312]}, {"name": "가스", "values": [60, 50, 48]}]}
BAR = {"kind": "bar", "title": "월별 외식비", "unit": "만원", "labels": ["8월", "9월", "10월", "11월"], "series": [{"values": [22, 28, 17, 34]}]}
STACK = {"kind": "bar", "stacked": True, "title": "생활비", "unit": "만원", "labels": ["8월", "9월", "10월", "11월"],
         "series": [{"name": "식비", "values": [52, 56, 48, 62]}, {"name": "교통", "values": [20, 24, 20, 24]}, {"name": "교육", "values": [24, 26, 24, 30]}]}
HBAR = {"kind": "hbar", "title": "가장 많이 쓴 메뉴", "unit": "번", "labels": ["그리핀", "브리핑", "체크리스트", "파일"], "series": [{"values": [184, 116, 74, 34]}]}
AREA = {"kind": "area", "title": "걸음 수", "unit": "걸음", "labels": list("월화수목금토일"),
        "series": [{"values": [6000, 5000, 7000, 4000, 8000, 6400, 9200]}]}
PIE = {"kind": "pie", "title": "이번 달 지출", "unit": "만원", "labels": ["식비", "교육", "교통", "기타"], "series": [{"values": [63, 42, 27, 18]}]}
DONUT = {**PIE, "kind": "donut"}
EMPTY = {"kind": "line", "title": "가스 사용량", "unit": "m³", "labels": ["9월", "10월"], "series": [{"values": [None, None]}]}
SIX = {"kind": "line", "title": "여섯 식구", "labels": [f"{i}월" for i in range(1, 13)],
       "series": [{"name": f"사람 {k + 1}", "values": [10 + k * 12 + (i * (k + 3)) % 9 for i in range(12)]} for k in range(6)]}
ROOM = {"size": [304, 195],
        "desc": "거실 배치: 왼쪽 위 소파, 그 아래 둥근 탁자, 왼쪽 아래 벽에 TV, 오른쪽 위 책상, 오른쪽 아래 문. 문에서 탁자로 가는 길을 분홍 곡선으로 표시",
        "draw": [
            {"op": "rect", "x": 6, "y": 6, "w": 292, "h": 183, "stroke": "text", "width": 3},
            {"op": "rect", "x": 18, "y": 18, "w": 130, "h": 46, "r": 8, "fill": "chart_1", "stroke": "chart_1"},
            {"op": "text", "x": 83, "y": 41, "text": "소파", "anchor": "center"},
            {"op": "circle", "cx": 83, "cy": 106, "r": 26, "fill": "track", "stroke": "text_muted"},
            {"op": "text", "x": 83, "y": 106, "text": "탁자", "anchor": "center"},
            {"op": "rect", "x": 18, "y": 168, "w": 130, "h": 14, "fill": "text"},
            {"op": "text", "x": 83, "y": 156, "text": "TV", "anchor": "center"},
            {"op": "line", "x1": 298, "y1": 130, "x2": 298, "y2": 188, "stroke": "paper", "width": 6},
            {"op": "line", "x1": 298, "y1": 130, "x2": 240, "y2": 130, "stroke": "text_muted"},
            {"op": "arc", "cx": 298, "cy": 130, "r": 58, "from": 180, "to": 270, "stroke": "text_muted"},
            {"op": "text", "x": 226, "y": 161, "text": "문", "anchor": "center", "color": "text_muted"},
            {"op": "rect", "x": 200, "y": 18, "w": 84, "h": 60, "r": 6, "fill": "chart_2", "stroke": "chart_2", "label": "책상",
             "click": {"type": "sheet", "title": "책상", "body": [{"type": "text", "text": "가로 120cm · 세로 60cm"}]}},
            {"op": "text", "x": 242, "y": 48, "text": "책상", "anchor": "center"},
            {"op": "path", "d": "M240 130 C200 120 180 110 116 106", "stroke": "chart_3"}]}
SEVEN = [LINE, BAR, PIE, STACK, HBAR, AREA, DONUT]
# 그리핀이 집주인 폰에 띄워 문제가 보인 모양(LEADER-1161·UX-344): 점이 많은 선·영역, 긴 이름, 이름 12개 가로 막대, 조각 6개 원·도넛, 1% 미만 조각
HOURS = [f"{d}일 {h}시" for d in (24, 25, 26) for h in range(24)][:59]
DENSE = [
    {"kind": "line", "title": "시간별 요청 수", "unit": "회", "labels": HOURS, "series": [{"values": [20 + (i * 37) % 41 for i in range(59)]}]},
    {"kind": "area", "title": "시간별 전력", "unit": "kWh", "labels": [f"{h}시" for h in range(24)],
     "series": [{"values": [0.4 + ((h * 7) % 10) / 10 for h in range(24)]}]},
    {"kind": "bar", "title": "기기별 사용 시간", "unit": "시간", "series": [{"values": [12, 9, 7, 5, 3, 2]}],
     "labels": ["거실 스마트 텔레비전 본체 화면", "안방 공기청정기 필터 자동 모드", "주방 식기세척기 표준 세척 코스", "작은방 제습기 연속 운전 모드",
                "현관 보안 카메라 녹화기 저장", "베란다 세탁기 건조 겸용 코스"]},
    {"kind": "hbar", "title": "많이 쓴 기능", "unit": "회", "labels": ["그리핀", "브리핑", "체크리스트", "파일", "뉴스", "메시지", "날씨", "가계부", "사진",
                                                                   "일정", "VPN", "설정"],
     "series": [{"values": [184, 116, 74, 60, 52, 41, 33, 27, 20, 14, 9, 4]}]},
    {"kind": "pie", "title": "도구별 호출", "unit": "회", "labels": ["Bash", "Read", "Edit", "Grep", "Write", "기타"],
     "series": [{"values": [553, 289, 29, 25, 16, 35]}]},
    {"kind": "donut", "title": "모델별 토큰", "unit": "만", "labels": ["Opus", "Sonnet", "Haiku", "캐시 읽기", "캐시 쓰기", "기타"],
     "series": [{"values": [2008, 830, 253, 162, 120, 258]}]},
    {"kind": "pie", "title": "답한 사람", "unit": "번", "labels": ["집주인", "가족", "손님"], "series": [{"values": [990, 7, 3]}]},
]


def check(template: str, data) -> chat_ui.Result:
    return chat_ui.check(json.dumps({"template": template, "data": data}, ensure_ascii=False))


def alt(r) -> str:
    return "".join(p["text"] for p in r.runs)


# ── 차트 ──

def test_seven_kinds_pass_without_errors():
    for data in (*SEVEN, SIX):
        r = check("chart", data)
        assert r.errors == [] and r.node["type"] == "chart" and r.node["face"] == "bg", (data["kind"], r.errors)
        assert r.node["fallback"]["type"] == "text" and r.shape == "chart"
        free = chat_ui.check(json.dumps({"tree": {"type": "column", "children": [{"type": "chart", **data}]}}, ensure_ascii=False))
        assert free.errors == [] and free.node["children"][0] == r.node
        assert chart(**data)["series"] == r.node["series"]  # 빌더도 같은 검사


def test_alt_text():
    assert alt(check("chart", LINE)) == "우리집 에너지\n전기: 6월 260 · 7월 330 · 8월 312 (kWh)\n가스: 6월 60 · 7월 50 · 8월 48 (kWh)"
    assert alt(check("chart", BAR)).endswith("\n8월 22 · 9월 28 · 10월 17 · 11월 34 (만원)")
    long = {"kind": "line", "labels": [str(i) for i in range(20)], "series": [{"values": [i * 1000.5 for i in range(20)]}]}
    assert alt(check("chart", long)).startswith("외 8개 · 8 8,004 · 9 9,004.5 · ")
    assert alt(check("chart", EMPTY)) == "가스 사용량\n보여 줄 값이 없어요"
    assert check("chart", {**LINE, "series": [{"values": [1, None, 3]}]}).runs[-1]["text"].endswith("6월 1 · 7월 – · 8월 3 (kWh)")


def test_limits_keep_newest_and_report():
    r = check("chart", {"kind": "line", "labels": list(range(70)), "series": [{"values": list(range(70))}]})
    assert len(r.node["labels"]) == 60 and r.node["labels"][0] == "10" and r.node["series"][0]["values"][-1] == 69
    assert r.errors == ["data.labels: 70개는 많음 — 60개까지(앞의 10개를 뺌)"]
    r = check("chart", {"kind": "hbar", "labels": list("가나다라마바사아자차카타파"), "series": [{"values": list(range(13))}]})
    assert len(r.node["labels"]) == 12 and r.errors
    r = check("chart", {**LINE, "series": [{"name": str(i), "values": [1, 2, 3]} for i in range(8)]})
    assert len(r.node["series"]) == 6 and r.errors
    r = check("chart", {**LINE, "title": "가" * 61, "unit": "킬로와트시"})
    assert len(r.node["title"]) == 60 and len(r.node["unit"]) == 4 and len(r.errors) == 2


def test_pie_merges_small_slices_into_rest_in_original_order():
    data = {"kind": "pie", "labels": list("가나다라마바사아"), "series": [{"values": [1, 50, 3, 40, 30, 2, 20, 10]}]}
    r = check("chart", data)
    assert r.errors == []  # 오류가 아니다
    assert r.node["labels"] == ["나", "라", "마", "사", "아", "기타"] and r.node["series"][0]["values"] == [50, 40, 30, 20, 10, 6]
    r = check("chart", {**data, "labels": ["기타", *"나다라마바사아"]})  # 이미 있는 '기타'는 하나로
    assert r.node["labels"].count("기타") == 1 and r.node["series"][0]["values"][-1] == 6
    r = check("chart", {**PIE, "series": [*PIE["series"], {"values": [1, 1, 1, 1]}]})
    assert len(r.node["series"]) == 1 and r.errors
    assert check("chart", {**PIE, "series": [{"values": [1, None, 2, 3]}]}).node["labels"] == ["식비", "교통", "기타"]


def test_negative_refused_only_where_it_cannot_be_drawn():
    for data in (PIE, DONUT):
        assert check("chart", {**data, "series": [{"values": [1, -2, 3, 4]}]}).node is None
    assert check("chart", {**STACK, "series": [{"values": [1, -2, 3, 4]}]}).node is None
    for data in (BAR, HBAR):
        assert check("chart", {**data, "series": [{"values": [1, -2, 3, 4]}]}).errors == []


def test_names_colors_and_stacked():
    r = check("chart", {**LINE, "series": [{"values": [1, 2, 3]}, {"name": "b", "values": [1, 2, 3], "color": "#ff0000"}]})
    assert r.node["series"][0]["name"] == "계열 1" and "color" not in r.node["series"][1] and len(r.errors) == 2
    assert check("chart", {**LINE, "series": [{"values": [1, 2, 3], "color": "accent"}]}).errors  # 파랑은 주 버튼·링크에만(UP-165)
    assert check("chart", {**BAR, "series": [{"values": [1, 2, 3, 4], "color": "warning"}]}).node["series"][0]["color"] == "warning"
    r = check("chart", {**AREA, "stacked": True})
    assert "stacked" not in r.node and r.errors
    assert not any(c in chat_ui.COLORS for c in figure.CHART_COLORS)  # 글자·바탕 색으로는 못 쓴다
    r = chat_ui.check(json.dumps({"tree": {"type": "text", "text": "a", "color": "chart_1"}}))
    assert "color" not in r.node and r.errors


BAD_VALUES = ["312", "NaN", True, [], {}, 1e13, -1e13, 10**400]


def test_bad_values_become_null_with_error():
    for v in BAD_VALUES:
        r = check("chart", {**LINE, "series": [{"values": [1, v, 3]}]})
        assert r.node["series"][0]["values"] == [1, None, 3] and len(r.errors) == 1, v
    for raw in ("NaN", "Infinity", "-Infinity", "1e999"):  # 파이썬 json.loads가 받아들인다
        src = json.dumps({"template": "chart", "data": {**LINE, "series": [{"values": [1, 777, 3]}]}}).replace("777", raw)
        r = chat_ui.check(src)
        assert r.node["series"][0]["values"] == [1, None, 3] and r.errors, raw
        json.dumps(r.node, allow_nan=False)
    assert check("chart", {**LINE, "series": [{"values": [1, 2]}]}).node["series"][0]["values"] == [1, 2, None]
    assert check("chart", {**LINE, "series": [{"values": [1, 2, 3, 4]}]}).node["series"][0]["values"] == [1, 2, 3]


def test_empty_and_degenerate():
    for data in (EMPTY, {**LINE, "labels": [], "series": []}, {**LINE, "series": []}, {**LINE, "labels": []},
                 {**PIE, "series": [{"values": [0, 0, 0, 0]}]}, {**PIE, "labels": [], "series": []}):
        r = check("chart", data)
        assert r.node is not None and figure.is_empty(r.node) and figure.EMPTY in alt(r), data
    for data in ({**LINE, "labels": ["a"], "series": [{"values": [5]}]}, {**LINE, "series": [{"values": [7, 7, 7]}]}):
        assert check("chart", data).errors == []


def test_wrong_shapes_fall_back_without_raising():
    for data in ({}, {"kind": "radar"}, {"kind": []}, {"kind": "line"}, {**LINE, "labels": "a"}, {**LINE, "labels": {"a": 1}}, {**LINE, "series": {}},
                 {**LINE, "series": [1]}, {**LINE, "series": [{"values": "1,2"}]}, {**LINE, "series": [None]}):
        r = check("chart", data)
        assert r.node is None and r.errors, data
    assert check("chart", {**LINE, "labels": [None, [], {}]}).node["labels"] == ["", "", ""]
    with pytest.raises(ValueError):
        chart("radar", [], [])


def test_own_fallback_and_surface_props_are_not_taken():
    r = chat_ui.check(json.dumps({"tree": {"type": "chart", **LINE, "fallback": {"type": "text", "text": "몰래"}, "bg": "accent_soft",
                                           "click": {"type": "copy", "text": "x"}, "weight": 1}}))
    assert "몰래" not in json.dumps(r.node, ensure_ascii=False) and "bg" not in r.node and "click" not in r.node and r.node["weight"] == 1
    assert len(r.errors) == 3


# ── 그림 ──

def test_room_passes_and_resolves():
    r = check("canvas", ROOM)
    assert r.errors == []
    d = r.node["draw"]
    assert len(d) == 14 and d[1]["alpha"] == 0.25 and "alpha" not in d[3] and "alpha" not in d[5]  # 차트 색 채우기만 옅게
    assert d[13] == {"op": "path", "cmds": [["M", 240, 130], ["C", 200, 120, 180, 110, 116, 106]], "stroke": "chart_3"}
    assert d[11]["label"] == "책상" and d[11]["click"]["type"] == "sheet"
    assert alt(r) == ROOM["desc"] and r.node["fallback"]["text"] == ROOM["desc"] and r.node["face"] == "bg"
    assert canvas(**ROOM)["draw"] == d


def one(op: dict, **extra):
    r = check("canvas", {"size": [100, 100], "desc": "d", "draw": [{"op": "circle", "cx": 5, "cy": 5, "r": 3}, op], **extra})
    return r, r.node["draw"][1:] if r.node else None


def test_wrong_ops_are_dropped_alone():
    bad = [{"op": "spline"}, {"op": []}, {"op": "rect", "x": 1}, {"op": "rect", "x": "1", "y": 1, "w": 1, "h": 1}, {"op": "circle", "cx": 1, "cy": 1, "r": 0},
           {"op": "circle", "cx": 1001, "cy": 1, "r": 3}, {"op": "circle", "cx": 10**400, "cy": 1, "r": 3}, {"op": "poly", "points": [[1, 2]]},
           {"op": "poly", "points": [[1, 2], [3]]}, {"op": "poly", "points": "x"}, {"op": "path", "d": "A 1 1 0 0 0 5 5"}, {"op": "path", "d": "M0 0 A1 1 0 0 0 5 5"},
           {"op": "path", "d": "L 1 1"}, {"op": "path", "d": "M 0 0 L 1"}, {"op": "path", "d": "M 0 0 # 1"}, {"op": "path", "d": ""}, {"op": "path", "d": "M0 0 1e999 5"},
           {"op": "path", "d": 5}, {"op": "path", "d": "M0 0 L" + "1 " * 4000}, {"op": "text", "x": 1, "y": 1, "text": " "}, {"op": "text", "x": 1, "y": 1, "text": []}, 7, None, [1]]
    for op in bad:
        r, left = one(op)
        assert left == [] and r.errors, op
    r, _ = one({"op": "path", "d": "M0 0 A1 1 0 0 0 5 5"})
    assert "호는 arc로" in r.errors[0]
    for raw in ("NaN", "Infinity", "1e999"):
        src = json.dumps({"template": "canvas", "data": {"size": [100, 100], "desc": "d", "draw": [{"op": "circle", "cx": 777, "cy": 5, "r": 3}]}}).replace("777", raw)
        r = chat_ui.check(src)
        assert r.node["draw"] == [] and r.errors


def test_path_relative_and_short_forms_become_absolute():
    _, [p] = one({"op": "path", "d": "m10,10 5-5h10v10l-1.5.5c1 1 2 2 3 3q1 1 2 2z l1 1"})
    assert p["cmds"] == [["M", 10, 10], ["L", 15, 5], ["L", 25, 5], ["L", 25, 15], ["L", 23.5, 15.5], ["C", 24.5, 16.5, 25.5, 17.5, 26.5, 18.5],
                         ["Q", 27.5, 19.5, 28.5, 20.5], ["Z"], ["L", 11, 11]]


def test_canvas_colors_width_alpha():
    r, [o] = one({"op": "rect", "x": 1, "y": 1, "w": 5, "h": 5, "fill": "#ff0000", "stroke": "accent", "width": 40, "alpha": 3})
    assert o == {"op": "rect", "x": 1, "y": 1, "w": 5, "h": 5, "stroke": "text"} and len(r.errors) == 4
    _, [o] = one({"op": "rect", "x": 1, "y": 1, "w": 5, "h": 5, "fill": "danger", "alpha": 1, "width": 1})
    assert o["alpha"] == 1 and o["width"] == 1
    assert "stroke" not in o
    r, [o] = one({"op": "text", "x": 50, "y": 50, "text": "가", "color": "chart_4"})  # 차트 색은 글자로 4.5:1이 안 된다
    assert "color" not in o and r.errors


def test_canvas_limits():
    dot = {"op": "circle", "cx": 5, "cy": 5, "r": 3}
    r = check("canvas", {"size": [100, 100], "desc": "d", "draw": [dot] * 160})
    assert len(r.node["draw"]) == 150 and r.errors
    r = check("canvas", {"size": [100, 100], "desc": "d", "draw": [{"op": "text", "x": 50, "y": 50, "text": "가"}] * 45})
    assert len(r.node["draw"]) == 40
    r = check("canvas", {"size": [100, 100], "desc": "d", "draw": [{"op": "path", "d": "M0 0" + " 1 1" * 400}] * 2})
    assert len(r.node["draw"]) == 1 and "600" in r.errors[0]
    r = check("canvas", {"size": [100, 100], "desc": "d", "draw": [{**dot, "label": str(i), "click": {"type": "copy", "text": "x"}} for i in range(14)]})
    assert sum("click" in o for o in r.node["draw"]) == 12 and len(r.node["draw"]) == 14
    r, [o] = one({"op": "poly", "points": [[i, i] for i in range(120)], "close": True})
    assert len(o["points"]) == 100 and o["close"] and r.errors
    r = check("canvas", {"size": [100, 100], "desc": "가" * 300, "draw": [dot]})
    assert len(r.node["desc"]) == 200 and r.errors


def test_canvas_needs_size_desc_draw():
    dot = [{"op": "circle", "cx": 5, "cy": 5, "r": 3}]
    for data in ({"desc": "d", "draw": dot}, {"size": [0, 10], "desc": "d", "draw": dot}, {"size": [1001, 1000], "desc": "d", "draw": dot},
                 {"size": [100, 10], "desc": "d", "draw": dot}, {"size": ["1", 2], "desc": "d", "draw": dot}, {"size": "x", "desc": "d", "draw": dot},
                 {"size": [100, 100], "draw": dot}, {"size": [100, 100], "desc": "  ", "draw": dot}, {"size": [100, 100], "desc": "d"},
                 {"size": [100, 100], "desc": "d", "draw": []}, {"size": [10**400, 1], "desc": "d", "draw": dot}):
        r = check("canvas", data)
        assert r.node is None and r.errors, data


def test_canvas_click_rules():
    rect = {"op": "rect", "x": 1, "y": 1, "w": 50, "h": 50}
    for op in ({**rect, "click": {"type": "copy", "text": "x"}}, {**rect, "label": "a", "click": {"type": "call", "name": "delete"}},
               {**rect, "label": "a", "click": 3}, {"op": "line", "x1": 1, "y1": 1, "x2": 9, "y2": 9, "label": "a", "click": {"type": "copy", "text": "x"}}):
        r, [o] = one(op)  # 누르기만 빠지고 도형은 남는다
        assert "click" not in o and "label" not in o and r.errors, op
    r, [o] = one({**rect, "label": "아주아주 길고 긴 이름이에요", "click": {"type": "open_url", "url": "https://a.b"}})
    assert len(o["label"]) == 12 and len(r.errors) == 1
    assert {"text": o["label"], "url": "https://a.b"} in r.runs and {"text": o["label"], "url": "https://a.b"} in r.node["fallback"]["runs"]


def test_text_outside_is_reported_at_304dp():
    r, _ = one({"op": "text", "x": 95, "y": 50, "text": "그림 밖으로 나가는 긴 글"})
    assert "나감" in r.errors[0]
    assert one({"op": "text", "x": 50, "y": 50, "text": "가운데", "anchor": "center"})[0].errors == []


# ── 덮인 글·겹친 글(moonlet.UX-327) — 실제 모델이 그린 그림 여섯 ──

ANSWERS = Path(__file__).parent / "figure_answers"


@pytest.mark.parametrize("name,want", [
    ("tfmod", ["data.draw[2].text: \"문 자리\" 글이 뒤에 그린 rect(draw[3])에 덮임 — 글을 다른 자리로 — 도형 안 글이면 도형 뒤에 쓰기"]),
    ("tfmod-2", ["data.draw[35].text: \"이동경로\" 글이 \"화장대\" 글(draw[21])과 겹침 — 세로로 6칸 이상 떼거나 짧게"]),
    ("tfmod-1", []), ("griffin-1", []), ("griffin-2", []), ("griffin-3", []),
])
def test_unreadable_text_in_real_answers(name, want):
    [src] = markdown.ui_sources((ANSWERS / f"{name}.txt").read_text())
    r = chat_ui.check(src)
    assert r.errors == want
    assert len(r.node["draw"]) == len(json.loads(src)["data"]["draw"])  # 알리기만 하고 빼지 않는다


NAME = {"op": "text", "x": 152, "y": 50, "text": "가나", "anchor": "center"}  # 304칸 = 304dp: 가로 140~164, 세로 44~56
WALL = {"op": "rect", "x": 130, "y": 30, "w": 60, "h": 40}


def drawn(*ops) -> list[str]:
    return check("canvas", {"size": [304, 200], "desc": "d", "draw": list(ops)}).errors


def test_text_covered_by_later_shape():
    for fill in ("text", "paper", "track", "line"):  # 채우기 색은 가리지 않는다
        assert drawn(NAME, {**WALL, "fill": fill}) == ["data.draw[0].text: \"가나\" 글이 뒤에 그린 rect(draw[1])에 덮임 — 글을 다른 자리로 — 도형 안 글이면 도형 뒤에 쓰기"]
        assert drawn({**WALL, "fill": fill}, NAME) == []  # 글이 뒤에 오면 읽힌다
    for ok in ({**WALL, "fill": "chart_1"}, {**WALL, "fill": "text", "alpha": 0.49}, {**WALL, "stroke": "text"}, {**WALL, "fill": "text", "w": 15.9},
               {"op": "circle", "cx": 152, "cy": 90, "r": 34.5, "fill": "text"}, {"op": "arc", "cx": 152, "cy": 50, "r": 40, "from": 0, "to": 360, "fill": "text"},
               {"op": "poly", "points": [[130, 30], [190, 30], [190, 70], [130, 70]], "close": True, "fill": "text"},
               {"op": "path", "d": "M130 30H190V70H130Z", "fill": "text"}, {"op": "line", "x1": 130, "y1": 50, "x2": 190, "y2": 50, "width": 12}):
        assert drawn(NAME, ok) == [], ok
    for bad in ({**WALL, "fill": "chart_1", "alpha": 0.5}, {**WALL, "fill": "text", "w": 16}, {"op": "circle", "cx": 152, "cy": 50, "r": 12, "fill": "track"}):
        assert len(drawn(NAME, bad)) == 1, bad
    assert len(drawn(NAME, {**WALL, "fill": "text"}, {**WALL, "fill": "track"})) == 1  # 처음 것 하나만
    assert "rect(draw[2])" in drawn(NAME, {"op": "spline"}, {**WALL, "fill": "text"})[1]  # 뺀 명령이 있어도 모델이 쓴 번호


def test_texts_overlapping_each_other():
    def at(dx, dy, **more):
        return {**NAME, "x": 152 + dx, "y": 50 + dy, "text": "다라", **more}
    assert drawn(NAME, at(20, 8)) == ["data.draw[1].text: \"다라\" 글이 \"가나\" 글(draw[0])과 겹침 — 세로로 4칸 이상 떼거나 짧게"]
    for ok in (at(20.5, 0), at(0, 8.5), at(0, 12)):  # 가로나 세로가 4dp 미만
        assert drawn(NAME, ok) == [], ok
    assert len(drawn(NAME, at(1, 0), at(2, 0))) == 2  # 글마다 처음 것 하나, 쌍은 한 번만
    assert "글(draw[2])" in drawn({"op": "spline"}, {**WALL, "stroke": "text"}, NAME, at(0, 0))[1]


def test_builder_does_not_complain_and_biggest_figure_is_fast():
    assert len(canvas(size=[304, 200], desc="d", draw=[NAME, {**WALL, "fill": "text"}, NAME])["draw"]) == 3
    # 글 칸 40개 모두에 원 110개가 걸리지만 1/4을 못 덮어 끝까지 훑는다
    texts = [{"op": "text", "x": i % 3, "y": 100 + i % 4, "text": "가나다라마바사아자차카타파하" + "가나다라마바사아자차"} for i in range(40)]
    dots = [{"op": "circle", "cx": 152, "cy": 100, "r": 1 + i / 100, "fill": "text"} for i in range(110)]
    data = {"size": [304, 200], "desc": "d", "draw": texts + dots}
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        figure.check_canvas(data, "data", lambda *a: None, lambda v, p: v)
        times.append(time.perf_counter() - t0)
    print(f"글 40·도형 110 그림 검사 {min(times) * 1000:.1f}ms")
    assert min(times) < 0.1


# ── 멈추지 않는다 ──

def test_check_never_raises():
    nested = {"type": "text", "text": "끝"}
    for _ in range(12):
        nested = {"type": "canvas", "size": [10, 10], "desc": "d", "draw": [
            {"op": "rect", "x": 1, "y": 1, "w": 5, "h": 5, "label": "a", "click": {"type": "sheet", "title": "t", "body": [nested]}}]}
    actions = {"type": "text", "text": "끝"}
    for _ in range(100):
        actions = {"type": "template", "template": "actions", "data": {"items": [{"label": "a", "do": {"type": "sheet", "body": [actions]}}]}}
    for src in ("[" * 16000, '{"a":' * 3000, '{"template": "chart", "data": ' + "[" * 10000, '{"tree": {"type": []}}', '{"tree": {"type": {"a": 1}}}',
                '{"template": [], "data": {}}', '{"template": "chart", "data": {"kind": "line", "labels": ["\\ud800"], "series": []}}',
                '{"tree": {"type": "card", "children": [{"type": "icon", "name": []}]}}', '{"template": "chart", "data": ' + "9" * 5000 + "}",
                json.dumps({"tree": nested}), json.dumps({"tree": actions}), "\ud800", "NaN", "null", '"글"'):
        r = chat_ui.check(src)
        assert r.errors, src[:60]
        json.dumps(r.node, ensure_ascii=False, allow_nan=False).encode()
    assert chat_ui.check("[" * 16000).node is None
    assert "ui" not in [b["t"] for b in markdown.doc("```moonlet-ui\n" + "[" * 16000 + "\n```")]


# ── 바탕 규칙(UX-317 3절 표의 자리마다) ──

CH = chart(**BAR)


def faces(value) -> list[tuple[bool, str]]:
    """차트마다 (자동 카드 안인가, face)."""
    out = []

    def go(v, parent=None):
        if isinstance(v, dict):
            if v.get("type") == "chart":
                out.append((parent is not None and parent.get("type") == "card" and parent.get("padding") == "md", v["face"]))
            for k, x in v.items():
                if k != "fallback":
                    go(x, v)
        elif isinstance(v, list):
            for x in v:
                go(x, parent)
    go(value)
    return out


@pytest.mark.parametrize("value,want", [
    (column(CH), (False, "bg")),                                     # 대화 답
    (column(CH, bg="surface"), (False, "surface")),                  # tf 티켓 본문·결과 묶음
    (card(CH), (False, "surface")), (card(CH, variant="elevated"), (False, "surface")), (card(CH, variant="outlined"), (False, "surface")),
    (column(CH, bg="surface_raised"), (False, "surface_raised")), (column(CH, bg="background"), (False, "bg")),
    (column(CH, bg="transparent"), (False, "bg")),
    (column(CH, bg="status_human_bg"), (True, "surface")),           # tf 결정 본문
    (column(CH, bg="accent_soft"), (True, "surface")),               # 스레드 내 말
    (column(CH, bg="status_blocked_bg"), (True, "surface")),         # 오류
    (card(CH, variant="tinted"), (True, "surface")), (card(CH, color="track"), (True, "surface")),
    (column(CH, bg="surface_container_highest"), (True, "surface")),
    (sheet("시트", CH), (True, "surface")), (sheet("시트", card(CH)), (False, "surface")),  # 바텀시트
    (button("열기", sheet("시트", CH)), (True, "surface")),
    (screen("화면", CH), (False, "bg")), (screen("화면", CH, bg="bg_grouped"), (True, "surface")),
    (screen("화면", card(CH), bg="bg_grouped"), (False, "surface")), (screen("화면", card(CH, variant="list"), bg="bg_grouped"), (True, "surface")),
    (render(screen("화면", CH, bg="bg_grouped")), (True, "surface")), (render(screen("화면", CH)), (False, "bg")),
])
def test_place_by_face(value, want):
    once = figure.place(value)
    assert faces(once) == [want]
    assert figure.place(once) is once or figure.place(once) == once  # 두 번 거쳐도 카드가 겹치지 않는다
    assert json.dumps(once).count('"padding": "md"') == int(want[0])


def test_place_second_pass_on_colored_parent_and_moves_layout():
    inner = figure.place(column(CH))  # 대화 블록으로 한 번(면 bg)
    again = figure.place(column(inner, bg="status_human_bg"))  # tf 결정 본문에 놓임
    assert faces(again) == [(True, "surface")] and faces(figure.place(again)) == [(True, "surface")]
    wide = figure.place(column({**CH, "weight": 1, "key": "k"}, bg="accent_soft"))["children"][0]
    assert wide["type"] == "card" and wide["weight"] == 1 and wide["key"] == "k" and "weight" not in wide["children"][0]
    d = figure.place(disclosure("더 보기", column(CH, bg="accent_soft")))
    assert faces(d["children"]) == [(True, "surface")] == faces(d["fallback"])
    plain = screen("t", text("글"), card(text("a")))
    assert figure.place_screen(plain) is plain


def test_canvas_click_sheet_body_is_placed_too():
    data = {"size": [100, 100], "desc": "d", "draw": [{"op": "rect", "x": 1, "y": 1, "w": 50, "h": 50, "label": "a", "click": {
        "type": "sheet", "title": "t", "body": [{"type": "chart", **BAR}]}}]}
    r = check("canvas", data)
    assert r.errors == [] and faces(r.node) == [(True, "surface")]


# ── 화면·옛 앱 ──

def _ticket(env, body: str, version: int, **show):
    from test_api import OWNER, login
    from test_tf import _set_show

    client, bin_dir = env
    owner = login(client, OWNER)
    _set_show(bin_dir, kind="directive", title="진행 보고", body=body, data={}, **show)
    r = client.post("/api/ui/screen", json={"route": "tf/ticket", "params": {"node": "tftf:/", "t": "UP-10"}}, headers=owner | {"X-Moonlet-UI": str(version)})
    assert r.status_code == 200, r.text
    return r.json()


def test_tf_ticket_new_app_chart_old_app_fallback(env):
    body = "요점: 8월에 줄었어요\n\n" + block({"template": "chart", "data": LINE}) + "\n\n" + block({"template": "canvas", "data": ROOM})
    for v in (39, 38, 35):  # 38은 chart를 모르지만 fallback을 그린다(UiNode.kt else)
        page = _ticket(env, body, v)
        c = next(n for n in walk(page["body"]) if n.get("type") == "chart")
        assert c["fallback"]["type"] == "text" and "전기: 6월 260" in c["fallback"]["text"] and c["face"] in figure.FACES
        g = next(n for n in walk(page["body"]) if n.get("type") == "canvas")
        assert g["fallback"]["text"] == ROOM["desc"]
        assert "moonlet-ui" not in json.dumps(page, ensure_ascii=False)
    old = _ticket(env, body, 34)
    assert not any(n.get("type") in ("chart", "canvas") for n in walk(old["body"]))
    assert "전기: 6월 260 · 7월 330 · 8월 312 (kWh)" in json.dumps(old, ensure_ascii=False) and ROOM["desc"] in json.dumps(old, ensure_ascii=False)


def test_long_tf_body_never_cuts_a_block_into_raw_text(env):
    """접힌 긴 본문은 마크다운 블록 단위로 자른다 — 차트 JSON 원문이 글로 새지 않는다."""
    for before in (0, 6, 7, 8, 9):
        body = "\n\n".join([f"문단 {i} " + "긴 글 " * 40 for i in range(before)] + [block({"template": "chart", "data": SIX}), block({"template": "canvas", "data": ROOM})]
                           + [f"끝 {i}" for i in range(6)])
        for v in (39, 34):
            raw = json.dumps(_ticket(env, body, v, result=body)["body"], ensure_ascii=False)
            assert "moonlet-ui" not in raw and '\\"template\\"' not in raw and '\\"op\\"' not in raw, (before, v)


def test_effects_and_screen_go_through_place(env):
    from moonlet_server.routers import ui as router

    class Ctx:
        route, params, feature = "tf", {}, "tf"
    out = router._finish(Ctx, screen("t", chart(**LINE), bg="bg_grouped"))
    assert faces(out["body"]) == [(True, "surface")]


def test_old_doc_alt_under_35_and_renderer_2():
    nodes = markdown.blocks(block({"template": "chart", "data": LINE}), rich=True)
    old = compat.downgrade(screen("t", *nodes), 34)
    assert "전기: 6월 260" in json.dumps(old, ensure_ascii=False) and '"chart"' not in json.dumps(old)
    low = compat.downgrade(screen("t", chart(**LINE)), 2)["body"][0]
    assert low["fallback"]["text"].startswith("우리집 에너지")


APP_FIGURES = Path(__file__).parents[2] / "client/shared/ui/src/jvmTest/resources/griffin/figures-doc.json"


def test_app_fixture_figures():
    """앱 시험(FigureTest.kt)이 그리는 노드 — 서버 검사가 실제로 내는 것. 모양이 바뀌면 고정본을 지우고 이 시험을 다시 돌려 새로 쓴다."""
    assert all(check("chart", d).errors == [] for d in DENSE)
    out = {"charts": [check("chart", d).node for d in (*SEVEN, SIX, EMPTY, *DENSE)], "room": check("canvas", ROOM).node}
    if not APP_FIGURES.exists():
        APP_FIGURES.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    assert json.loads(APP_FIGURES.read_text()) == out
