"""모든 서버 정의 화면(SDUI)을 실제와 비슷한 시험 데이터로 그린다.

MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/json/<이름>.json에 응답을 그대로 쓴다.
앱 쪽 ScreenSnapshotTest가 이 JSON으로 폰 화면 그림을 만든다(scripts/ui-snapshot.sh).
"""

import json
import os
from pathlib import Path

from moonlet_server.ui.nodes import (
    avatar, button, card, checkbox, chips, count, empty_state, list_item, navigate, row, screen, section, status, text,
)
from moonlet_server.ui.registry import SCREENS

from test_api import OWNER, login
from test_ui import action, walk
from ui_fixtures import BOARD, SHOW, env  # noqa: F401  (fixture 재사용)

# 앱이 지금 보내는 렌더러 버전(client/shared/core …/ServerUi.kt UI_RENDERER_VERSION)
UI = {"X-Moonlet-UI": "3"}

ITEM = "{item}"  # 체크리스트 첫 항목 id로 바뀐다
FAMILY = "family@example.com"  # crew(가족) 계정 — '전체' 화면에 메뉴가 알림·할 일 둘뿐이다
SNAPSHOTS = [
    ("home", "home", {}),
    ("home.family", "home", {}),  # 이름이 .family로 끝나면 가족 계정으로 그린다
    ("all", "home/all", {}),
    ("all.family", "home/all", {}),
    ("checklist", "checklist", {}),
    ("checklist-item", "checklist/item", {"id": ITEM}),
    ("checklist-add", "checklist/add", {}),
    ("tf", "tf", {}),
    ("tf-node", "tf/node", {"node": "tftf:/"}),
    ("tf-module", "tf/module", {"node": "tftf:/", "addr": "/DV"}),
    ("tf-ticket", "tf/ticket", {"node": "tftf:/", "t": "UP-10"}),
    ("tf-log", "tf/log", {"node": "tftf:/", "run": "R-12"}),
    ("tf-send", "tf/send", {"node": "tftf:/"}),
    ("tf-access", "tf/access", {}),
    ("admin-remote", "admin.remote", {}),
]

CHECKLIST = [
    "우유", "계란 한 판",
    "주말에 할머니 댁 가기 전에 꽃집에 들러서 카네이션 화분 두 개 사고 포장해 달라고 하기",
    "휴지", "세제", "건전지(AA)",
]


def _ticket(tid, to, title, status="doing", progress=None, blocked_by=()):
    return {"id": tid, "from": "/Leader", "to": to, "kind": "moonlet-fix", "priority": "P2", "status": status,
            "title": title, "progress": progress, "progress_at": 0, "blocked_by": list(blocked_by), "result": None,
            "created_at": 0, "updated_at": 0}


def _module(addr, summary, paused=False, doing=(), todo=(), blocked=()):
    return {"address": addr, "summary": summary, "paused": paused,
            "doing": list(doing), "todo": list(todo), "blocked": list(blocked), "closed": []}


def _inbox(tid, kind, title, choices, priority="P2"):
    return {"id": tid, "from": "/Leader", "to": "@up", "kind": kind, "priority": priority, "status": "todo",
            "title": title, "created_at": 0, "body": {}, "choices": choices, "via": "/Leader"}


# tf 모듈 6개(하나는 멈춤), 처리 중·대기·막힌 티켓, 사람 대기 4건
BOARD_FULL = {
    **BOARD,
    "modules": [
        _module("/Leader", "창구", doing=[_ticket("LEADER-120", "/Leader", "하루 보고 정리", progress="보고 3건 모으는 중")]),
        _module("/AR", "설계", todo=[_ticket("AR-7", "/AR", "알림 화면 설계안", status="todo")]),
        _module("/AU", "감사", paused={"by": "@up", "reason": "점검 기간이라 잠시 멈춤", "at": "x"}),
        _module("/DV", "구축", doing=[
            _ticket("DV-77", "/DV", "화면 스냅샷 스크립트", progress="Gradle 테스트 실행 중"),
            _ticket("DV-78", "/DV", "체크리스트 정렬 고치기", progress="서버 테스트 통과, PR 여는 중"),
        ], blocked=[_ticket("DV-70", "/DV", "알림 권한 안내", status="todo", blocked_by=["UP-12"])]),
        _module("/IssueWatcher", "issue 감시"),
        _module("/UX", "화면 점검", doing=[_ticket("UX-9", "/UX", "tf 화면 배치 점검", progress="화면 10개 중 4개 봄")]),
    ],
    "inbox": [
        _inbox("UP-10", "decision", "알림 화면을 새로 만들까요?", ["A: 작게 (추천)", "B: 크게", "기각", "보류"], "P1"),
        _inbox("UP-11", "report", "Android 0.1.7 배포를 마쳤어요", ["확인"]),
        _inbox("UP-12", "decision", "알림 권한을 처음 켤 때 안내를 띄울까요?", ["채택", "기각", "보류"]),
        _inbox("UP-13", "report", "서버 반영을 마쳤어요(체크리스트 정렬)", ["확인"]),
    ],
}
SHOW_FULL = {
    **SHOW,
    "title": "알림 화면을 새로 만들까요?",
    "body": "## 배경\n가족이 체크리스트가 바뀐 걸 늦게 알아요.\n\n## 선택지\n- A: 바뀐 항목만 알림\n- B: 알림 설정 화면까지",
    "data": {"options": [{"id": "A", "label": "작게", "effect": "이번 주 안", "recommended": True},
                         {"id": "B", "label": "크게", "effect": "2주"}]},
    "from_addr": "@outer", "status": "doing",
    # 블로커는 진행 스레드에 걸린 시각으로 끼고(UX-19는 엔진 기록 자리에, DV-9는 기록이 없어 맨 끝), 취소·로그는 맨 아래
    "blockers": [{"blocker_id": "UX-19", "resolved_at": 1793326011.5, "outcome": "done"},
                 {"blocker_id": "DV-9", "resolved_at": None, "outcome": None}],
    "thread": [{"seq": 1, "at": 1793325600.0, "author": "/Leader", "type": "note", "text": "UX 점검에서 나온 제안이에요."},
               {"seq": 2, "at": 1793325623.2, "author": "@engine", "type": "system",
                "text": "블로커 UX-19가 걸려 내려놓음(doing → todo) — 그 티켓이 끝나면 다시 와요"},
               {"seq": 3, "at": 1793326100.0, "author": "@engine", "type": "error", "text": "실행 실패"}],
}


def _post(client, headers, route, params, ui=UI):
    return client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | ui)


def render_snapshots(env, ui=UI):
    """시험 데이터를 채우고 SNAPSHOTS의 화면을 차례로 그린다 → (이름, 응답) 목록. test_ui_design_tokens.py도 쓴다."""
    client, bin_dir = env
    (bin_dir / "data.json").write_text(json.dumps({"board": BOARD_FULL, "show": SHOW_FULL}, ensure_ascii=False))
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    for text in CHECKLIST:
        action(client, owner, "checklist", "add", form={"text": text})
    family_id = next(u["id"] for u in client.get("/api/admin/members", headers=owner).json() if u["email"] == FAMILY)
    async def notify(title):  # 앱 안 알림(앱 소식 — 사람끼리 보내기는 없다, UP-90)
        client.app.state.messenger.send(family_id, title=title, body="내용", kind="app_update")

    for title in ("Moonlet 업데이트", "새 버전이 있어요"):
        client.portal.call(notify, title)
    page = _post(client, owner, "checklist", {}).json()
    item = next(n["action"]["params"]["id"] for n in walk(page) if n.get("type") == "list_item")

    out = []
    for name, route, params in SNAPSHOTS:
        params = {k: item if v == ITEM else v for k, v in params.items()}
        out.append((name, _post(client, family if name.endswith(".family") else owner, route, params, ui)))
    return out


def test_every_screen_has_a_snapshot():
    # 새 화면을 만들면 여기에 시험 데이터도 같이 넣는다.
    assert set(SCREENS) - {route for _, route, _ in SNAPSHOTS} == set()


def test_snapshot_screens_render(env):
    out = os.environ.get("MOONLET_UI_SNAPSHOT_DIR")
    if out:
        (Path(out) / "json").mkdir(parents=True, exist_ok=True)
    for name, r in render_snapshots(env):
        assert r.status_code == 200, (name, r.text)
        if out:
            (Path(out) / "json" / f"{name}.json").write_text(json.dumps(r.json(), ensure_ascii=False, indent=1))
    if out:
        # 렌더러 3 견본: 새 노드·속성을 한 화면에(fab은 그림, toast action은 JSON으로만 — 시험이 따로 본다)
        sample = {**renderer3_sample(), "route": "sample", "params": {}, "actions": [], "topics": []}
        (Path(out) / "json" / "renderer3-sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1))
        # 폰 하단 막대 그림(앱 ShellSnapshotTest)용: 집주인·가족의 /api/me(메뉴의 icon·pin)와 /api/ui/badges(숫자 뱃지)
        (Path(out) / "me").mkdir(exist_ok=True)
        client = env[0]
        for who, email in (("owner", OWNER), ("family", FAMILY)):
            headers = login(client, email)
            for suffix, path in (("", "/api/me"), (".badges", "/api/ui/badges")):
                body = client.get(path, headers=headers).json()
                (Path(out) / "me" / f"{who}{suffix}.json").write_text(json.dumps(body, ensure_ascii=False, indent=1))


def renderer3_sample() -> dict:
    return screen(
        "렌더러 3 견본",
        section("상태 표시"),
        row(*(status(label, tone) for label, tone in [("처리 중", "live"), ("사람 차례", "human"), ("막힘", "blocked"),
                                                      ("쉼", "idle"), ("끝남", "done")]), spacing="sm", wrap=True),
        row(status("실행 중", "live", style="dot_text"), count(3), count(12, tone="human"), spacing="md", align="center"),
        section("가족"),
        row(*(avatar(n, i, size=s) for i, (n, s) in enumerate([("엄마", "l"), ("아빠", "m"), ("하늘", "s"), ("스텔라", "m")])),
            spacing="md", align="center"),
        card(text("오늘", style="label_large", color="accent"), text("체크리스트 2개 남음", color="on_accent_soft"), variant="tinted"),
        chips("filter", [("open", "남은 것"), ("done", "완료"), ("all", "전체")], "open", style="segmented"),
        card(
            list_item("우유 사기", supporting="엄마 · 오늘", size="large",
                      leading=checkbox("done:1", False, shape="circle"), action=navigate("x")),
            list_item("계란 한 판", supporting="아빠 · 어제", size="large",
                      leading=checkbox("done:2", True, shape="circle"), action=navigate("x")),
            padding="none", spacing="none",
        ),
        row(button("저장", navigate("x")), button("삭제", navigate("x"), variant="danger"), spacing="sm"),
        empty_state("check_circle", "남은 항목이 없어요"),
        fab=button("추가하기", navigate("x/add"), icon="add"),
    )
