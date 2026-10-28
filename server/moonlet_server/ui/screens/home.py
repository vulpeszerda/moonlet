"""홈. 인사와 체크리스트 요약, 내가 쓸 수 있는 메뉴 바로가기."""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select

from ...catalog import FEATURES
from ...models import Message
from ..nodes import (
    card, column, icon, list_item, open_menu, progress, row, screen, text,
)
from ..registry import UiContext, ui_screen
from . import checklist

KST = timezone(timedelta(hours=9))
MENU_ICONS = {"messages": "mail", "checklist": "check_circle", "vpn": "open_in_new", "admin.members": "person"}


def _greeting(now: datetime) -> str:
    hour = now.hour
    if 5 <= hour < 11:
        return "좋은 아침이에요"
    if 11 <= hour < 17:
        return "좋은 오후예요"
    if 17 <= hour < 22:
        return "좋은 저녁이에요"
    return "늦은 시간이네요"


@ui_screen("home")
def home(ctx: UiContext) -> dict:
    now = datetime.now(KST)
    weekday = "월화수목금토일"[now.weekday()]

    summary = None
    if ctx.can("checklist"):
        items = checklist.store.records(ctx.session, checklist.COLLECTION)
        done = sum(1 for r in items if r.data.get("done"))
        left = [r.data.get("text", "") for r in items if not r.data.get("done")]
        summary = card(
            row(
                icon("check_circle", color="primary"),
                text("체크리스트", style="title_medium", weight=1),
                left and text(f"{len(left)}개 남음", style="label_large", color="primary"),
                spacing=8,
                align="center",
            ),
            items and progress(done / len(items)),
            text(
                ", ".join(left[:5]) + (" …" if len(left) > 5 else "") if left else "모두 끝냈어요" if items else "아직 항목이 없어요",
                style="body_medium",
                color="on_surface_variant",
                max_lines=2,
            ),
            spacing=10,
            click=open_menu("checklist"),
        )

    recent = None
    if ctx.can("messages"):
        since = datetime.now(UTC) - timedelta(days=1)
        count = ctx.session.scalar(
            select(func.count()).select_from(Message).where(Message.user_id == ctx.user.id, Message.created_at >= since)
        )
        recent = card(
            list_item(
                "메시지",
                supporting=f"최근 하루 동안 {count}개 받았어요" if count else "최근 하루 동안 받은 메시지가 없어요",
                leading=icon("mail", color="primary"),
                trailing=icon("chevron_right", color="on_surface_variant"),
                action=open_menu("messages"),
            ),
            padding=0,
        )

    granted = ctx.user.role.permission_keys
    shortcuts = [
        list_item(
            f.title,
            leading=icon(MENU_ICONS.get(f.key, "star"), color="secondary"),
            trailing=icon("chevron_right", color="on_surface_variant"),
            action=open_menu(f.key),
        )
        for f in sorted(FEATURES, key=lambda f: f.order)
        if f.key in granted and f.key not in {"home", "messages", "checklist"}
    ]

    return screen(
        "홈",
        column(
            text(f"{now.month}월 {now.day}일 {weekday}요일", style="label_large", color="primary"),
            text(f"{_greeting(now)}, {ctx.user_label}님", style="headline_small"),
            spacing=4,
            padding=[0, 0, 8, 0],
        ),
        summary,
        recent,
        shortcuts and text("바로가기", style="label_large", color="on_surface_variant", padding=[8, 0, 0, 0]),
        shortcuts and card(*shortcuts, padding=0, spacing=0),
        topics=["home", "checklist"],
    )
