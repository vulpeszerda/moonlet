"""디자인 시스템 지키기(docs/design-system.md).

1. 서버 화면은 토큰 이름만 쓴다 — 렌더러 3 기준 화면 JSON에 #hex 색이나 숫자 간격·모서리·크기가 있으면 실패.
2. nodes.NODE_TYPES의 모든 노드가 디자인 시스템 컴포넌트 표에 있다.
3. 렌더러 2 앱에는 compat.py가 낮춘 화면(옛 노드·Material 이름·숫자)만 간다.
"""

import re
from pathlib import Path

from moonlet_server.ui import compat
from moonlet_server.ui.nodes import (
    COMMAND_TYPES, NODE_TYPES, avatar, button, card, count, empty_state, navigate, screen, section, spacer, status, text, toast,
)

from test_ui import walk
from test_ui_snapshot import SNAPSHOTS, render_snapshots
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

V3 = {"X-Moonlet-UI": "3"}
DOC = Path(__file__).resolve().parents[2] / "docs" / "design-system.md"
HINT = "토큰 이름을 쓰세요. 없는 값이면 docs/design-system.md에 먼저 추가하세요"

# 아직 새 토큰으로 옮기지 않은 화면(스냅샷 이름). 모두 옮겼으니 비어 있다 — 새 화면도 이 시험을 통과해야 한다.
NOT_MIGRATED: set[str] = set()


def _violations(screen_json) -> list[str]:
    bad = []
    for node in walk(screen_json):
        for key in ("color", "bg", "border"):
            if isinstance(node.get(key), str) and node[key].startswith("#"):
                bad.append(f"{node.get('type')}.{key}={node[key]}")
        for key in ("padding", "spacing", "radius", "size"):
            value = node.get(key)
            values = value if isinstance(value, list) else [value]
            if any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
                bad.append(f"{node.get('type')}.{key}={value}")
    return bad


def test_screens_use_only_token_names(env):
    for name, r in render_snapshots(env, V3):
        assert r.status_code == 200, (name, r.text)
        if name in NOT_MIGRATED:
            continue
        bad = _violations(r.json())
        assert not bad, f"{name}: {HINT} — {bad[:5]}"


def test_card_screens_use_grouped_background(env):
    # 카드·묶음을 쓰는 화면만 회색 바탕 + 흰 카드(moonlet #181). 목록만 있는 화면은 흰 바탕(bg) 그대로
    grouped = {"home", "home.family", "home.morning", "home.birthday", "all", "all.family", "releases.family", "releases-version", "releases-version.family", "releases-version-none.family", "deploy.family", "deploy", "tf", "tf-node", "tf-paused", "tf-node-paused", "tf-node-login-out", "tf-node-limit", "tf-resume-failed", "tf-resuming", "tf-module", "tf-module-info", "tf-module-info-viewonly", "tf-settings", "tf-module-doc", "tf-module-chat-old-app", "tf-ticket", "tf-ticket-chat", "tf-ticket-thread", "tf-ticket-waiting", "tf-ticket-waiting-progress",
                   "tf-ticket-await", "tf-ticket-two-blockers", "tf-ticket-long-chain", "tf-ticket-idle", "tf-ticket-doing", "tf-ticket-done", "tf-past", "tf-access", "tf-access-instance",
               "admin-secrets", "admin-secrets-add", "admin-secrets-edit", "admin-usage", "admin-usage-logout", "admin-usage-token-none", "admin-usage-token-wait",
               "news", "news-ai", "news-saved", "news-article", "news-pick", "news-pick-mix", "news-pick-off", "news-pick-fail"}
    grouped |= {name for name, route, _ in SNAPSHOTS if route.split("/")[0] in ("stock", "people")}  # 생일·기념일(UX-424 — 회색 바탕 + 흰 카드)
    # 우리 집 부동산(UX-462 → DV-16923 — 회색 바탕 + 흰 카드). 세금 줄 결과(home_re-result)는 계산기 결과 화면 그대로라 흰 바탕
    grouped |= {"home_re", "home_re-empty", "home_re-bigtax","home_re-asset", "home_re-asset-new",
                "home_re-watch-new", "home_re-brief",  # 관심 단지 넣기·브리핑(DV-16926)
                "home_re-policies"}  # 바뀐 정책 모두 보기(DV-16925)
    grouped |= {"preview", "preview-empty", "preview-share"}  # 미리보기(UX 명세 DV-22131 — 회색 바탕 + 흰 카드)
    grouped |= {name for name, route, _ in SNAPSHOTS if route.split("/")[0] == "novel"}  # 소설(LEADER-1507 안 A — 회색 바탕 + 흰 카드)
    grouped |= {"rp-director", "rp-director-dim", "rp-saves", "rp-saves-empty"}  # 롤플레이 디렉터·세이브(UX 명세 DV-14883 2·3절 — 회색 바탕 + 흰 카드)
    bgs = {name: r.json().get("bg") for name, r in render_snapshots(env, V3)}
    assert {name for name, bg in bgs.items() if bg == "bg_grouped"} == grouped
    assert {bg for name, bg in bgs.items() if name not in grouped} == {None}


def test_cards_on_grouped_background_stay_visible(env):
    # 라이트 테마에서 surface_container = bg_grouped(#F6F8FA)라 그 위 카드가 사라진다(moonlet #189). 카드 면은 surface
    for name, r in render_snapshots(env, V3):
        if r.json().get("bg") != "bg_grouped":
            continue
        same = [n.get("type") for n in walk(r.json().get("body")) if n.get("bg") in ("bg_grouped", "surface_container")]
        assert not same, f"{name}: 바탕과 같은 색 카드 {same}"


def test_every_node_type_is_in_design_system_doc():
    doc = DOC.read_text()
    table = [line for line in doc.splitlines() if line.startswith("|")]
    listed = set(re.findall(r"`([a-z_]+)`", "\n".join(table)))
    assert NODE_TYPES - listed == set(), "docs/design-system.md 컴포넌트 표에 노드를 더하세요"


def _v3_screen():
    return screen(
        "견본",
        section("가족"),
        status("처리 중", "live"),
        status("사람 차례", "human", style="dot_text"),
        count(3, tone="human"),
        avatar("엄마", 7, size="l"),
        empty_state("info", "없어요", button=button("다시", navigate("x"))),
        card(text("안", color="accent", padding=["lg", "sm"]), variant="tinted", spacing="xs", radius="md"),
        spacer("xl"),
        fab=button("추가하기", navigate("x/add"), icon="add"),
    )


def test_compat_lowers_renderer3_screen_to_renderer2():
    low = compat.downgrade(_v3_screen(), 2)
    kinds = {n["type"] for n in walk(low["body"]) if "type" in n}
    old = NODE_TYPES - {"status", "count", "avatar", "section", "empty_state"}
    assert kinds <= old | COMMAND_TYPES
    assert "fab" not in low and low["body"][0]["label"] == "추가하기"  # fab은 본문 맨 위 버튼으로
    for node in walk(low["body"]):
        for key in ("color", "bg", "border"):
            if key in node:
                assert node[key].startswith("#") or node[key] not in compat.COLORS_V2, node
        for key in ("padding", "spacing", "radius", "size"):
            values = node.get(key) if isinstance(node.get(key), list) else [node.get(key)]
            assert all(v is None or isinstance(v, (int, float)) for v in values), node
    tinted = next(n for n in low["body"] if n["type"] == "card")
    assert "variant" not in tinted and tinted["color"] == "primary_container"


def test_renderer3_sample_uses_tokens_and_lowers_cleanly():
    from test_ui_snapshot import renderer3_sample

    sample = renderer3_sample()
    assert not _violations(sample)
    low = compat.downgrade(sample, 2)
    assert {n["type"] for n in walk(low["body"]) if "type" in n} <= NODE_TYPES | COMMAND_TYPES


def test_toast_action_is_kept_for_old_apps():
    # 구버전은 action을 모르는 속성으로 무시하고 글만 보인다 — 낮출 필요가 없다.
    effects = [toast("완료했어요", action={"label": "실행 취소", "command": navigate("x")})]
    assert compat.downgrade_effects(effects, 2) == effects


def test_compat_keeps_renderer3_screen_as_is():
    s = _v3_screen()
    assert compat.downgrade(s, 3) is s
