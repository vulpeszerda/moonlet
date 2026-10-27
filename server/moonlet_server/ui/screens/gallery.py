"""SDUI 컴포넌트 갤러리(더미 메뉴 alpha 자리). 렌더러가 그리는 노드·명령을 한 화면에서 확인한다."""

from ..nodes import (
    badge, box, button, call, card, checkbox, chips, divider, icon, icon_button, image, list_item, navigate,
    open_url, progress, reload, row, screen, spacer, switch, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

COLORS = ["primary", "secondary", "tertiary", "error", "#7E57C2"]


def _section(title: str) -> dict:
    return text(title, style="label_large", color="primary", padding=[12, 0, 0, 0])


@ui_screen("alpha")
def gallery(ctx: UiContext) -> dict:
    return screen(
        "UI 갤러리",
        text("이 화면은 서버(Python)가 내려준 JSON을 앱이 Compose로 그린 것이에요. "
             "server/moonlet_server/ui/screens/ 를 고치고 서버만 재시작하면 앱 배포 없이 바뀝니다.",
             style="body_medium", color="on_surface_variant"),
        _section("텍스트"),
        card(
            text("Headline", style="headline_small"),
            text("Title medium · bold", style="title_medium", font_weight="bold"),
            text("Body — 긴 문장은 max_lines로 자를 수 있어요. " * 3, style="body_medium", max_lines=2),
            text("취소선 · 가운데 정렬", decoration="line_through", align="center", width="fill"),
            spacing=6,
        ),
        _section("색 · 아이콘 · 배지"),
        row(*[box(icon("star", color="on_primary"), bg=c, radius=12, padding=8) for c in COLORS], spacing=8, wrap=True),
        row(badge("기본"), badge("완료", color="tertiary_container"), badge("주의", color="error_container"), spacing=8),
        _section("버튼"),
        row(
            button("Filled", toast("filled")),
            button("Tonal", toast("tonal"), variant="tonal"),
            button("Outlined", toast("outlined"), variant="outlined"),
            button("Text", toast("text"), variant="text"),
            button("Danger", toast("danger"), variant="danger", icon="delete"),
            button("Disabled", toast("x"), enabled=False),
            spacing=8,
            wrap=True,
        ),
        row(
            icon_button("favorite", toast("좋아요"), color="error"),
            icon_button("open_in_new", open_url("https://github.com/cashapp/redwood"), description="링크 열기"),
            icon_button("refresh", reload()),
            spacing=4,
        ),
        _section("입력 → 서버 액션"),
        card(
            text_field("name", label="이름", value=ctx.user_label),
            text_field("count", label="숫자", value="3", keyboard="number"),
            switch("loud", False, label="크게 말하기"),
            checkbox("polite", True, label="존댓말"),
            chips("mood", [("happy", "좋음"), ("soso", "그럭저럭"), ("tired", "피곤")], "happy"),
            chips("tags", [("a", "A"), ("b", "B"), ("c", "C")], ["a"], multi=True),
            button("서버로 보내기", call("echo"), icon="check"),
            spacing=8,
        ),
        _section("목록 · 이동"),
        card(
            list_item("하위 화면으로 이동", supporting="navigate 명령 · 뒤로 가기 가능", leading=icon("chevron_right"), action=navigate("alpha/detail", n=1)),
            divider(),
            list_item("확인 창 띄우기", supporting="call + confirm", leading=icon("warning", color="error"), action=call("boom", confirm="정말 실행할까요?")),
            variant="outlined",
            padding=0,
        ),
        _section("진행 · 이미지"),
        progress(0.62),
        row(progress(variant="circular"), progress(0.3, variant="circular", color="tertiary"), spacing=16),
        row(
            image(ctx.user.picture_url or "https://picsum.photos/seed/moonlet/200", shape="circle", width=56, height=56),
            image("https://picsum.photos/seed/moonlet-wide/600/300", shape="rounded", aspect=2.0, weight=1),
            spacing=12,
            align="center",
        ),
        spacer(24),
    )


@ui_action("alpha", "echo")
def echo(ctx: UiContext) -> list:
    name = ctx.text("name") or "이름 없음"
    try:
        count = max(1, min(int(ctx.text("count") or "1"), 5))
    except ValueError:
        raise UiError("숫자 칸에는 숫자만 넣어 주세요") from None
    hello = "안녕하세요" if ctx.form.get("polite") else "안녕"
    if ctx.form.get("loud"):
        hello += "!!!"
    tags = ",".join(ctx.form.get("tags") or []) or "없음"
    return [toast(f"{hello} {name} ×{count} · 기분 {ctx.form.get('mood')} · 태그 {tags}")]


@ui_action("alpha", "boom")
def boom(ctx: UiContext) -> list:
    return [toast("확인을 눌렀어요")]


@ui_screen("alpha/detail")
def detail(ctx: UiContext) -> dict:
    n = int(ctx.params.get("n", "1"))
    return screen(
        f"하위 화면 {n}",
        text(f"뒤로 가기 스택 깊이 {n}. 앱의 뒤로 가기(또는 왼쪽 위 화살표)로 돌아가요.", style="body_medium"),
        button("한 단계 더", navigate("alpha/detail", n=n + 1), variant="tonal"),
    )
