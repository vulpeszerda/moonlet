"""홈('섞은 A'). '오늘' 카드 → 탭에 없는 메뉴가 있으면 메뉴 목록, 없으면 오늘 할 일·최근 메시지 카드 → 가족 줄.

계정 종류가 아니라 권한으로 가른다: 하단 탭(홈·대화·할 일·나)에 없는 메뉴(VPN·TF·관리)가 하나라도 있으면 메뉴 목록이다.
"""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select

from ...catalog import FEATURES, OWNER_FEATURES, TF_FEATURE
from ...models import Message, User, UserStatus
from ...views import granted_keys
from ..nodes import (
    avatar, button, call, card, checkbox, column, count, icon, list_item, navigate, open_menu, progress, row, screen,
    section, text, toast,
)
from ..registry import UiContext, ui_action, ui_screen
from . import checklist
from . import tf as tf_screen

KST = timezone(timedelta(hours=9))
TAB_KEYS = {"home", "messages", "checklist"}  # 하단 탭에 있는 메뉴('나'는 메뉴가 아니다)
MENU_ICONS = {
    "messages": "mail", "checklist": "check_circle", "vpn": "open_in_new", "tf": "account_tree",
    "admin.members": "person", "admin.roles": "star", "admin.claude": "info",
}
ALL_FEATURES = sorted(FEATURES + OWNER_FEATURES + (TF_FEATURE,), key=lambda f: f.order)
TODO_LIMIT = 5
RECENT_LIMIT = 3


def _greeting(now: datetime) -> str:
    hour = now.hour
    if 5 <= hour < 11:
        return "좋은 아침이에요"
    if 11 <= hour < 17:
        return "좋은 오후예요"
    if 17 <= hour < 22:
        return "좋은 저녁이에요"
    return "늦은 시간이네요"


def _admin_features(granted: set[str]):
    return [f for f in ALL_FEATURES if f.group == "admin" and f.key in granted]


def _chevron():
    return icon("chevron_right", size="m", color="text_muted")


def _menu_row(key: str, title: str, supporting: str | None = None, trailing=None, action=None):
    return list_item(
        title,
        supporting=supporting,
        leading=icon(MENU_ICONS.get(key, "star"), color="accent"),
        trailing=row(trailing, _chevron(), spacing="sm", align="center") if trailing else _chevron(),
        action=action or open_menu(key),
    )


def _today(ctx: UiContext, now: datetime, items) -> dict:
    weekday = "월화수목금토일"[now.weekday()]
    summary = None
    if items is not None:
        done = sum(1 for r in items if r.data.get("done"))
        left = len(items) - done
        summary = column(
            text(
                f"오늘 할 일 {left}개 남음 · {done}/{len(items)} 끝냄" if items else "오늘 할 일이 아직 없어요",
                style="body_medium", color="on_accent_soft",
            ),
            items and progress(done / len(items)),
            spacing="sm",
        )
    return card(
        text(f"{now.month}월 {now.day}일 {weekday}요일", style="label_large", color="accent"),
        text(f"{_greeting(now)}, {ctx.user_label}님", style="headline_small", color="on_accent_soft"),
        summary,
        variant="tinted",
        spacing="xs",
        click=open_menu("checklist") if items is not None else None,
    )


def _recent_count(ctx: UiContext) -> int:
    since = datetime.now(UTC) - timedelta(days=1)
    return ctx.session.scalar(
        select(func.count()).select_from(Message).where(Message.user_id == ctx.user.id, Message.created_at >= since)
    )


def _menu_list(ctx: UiContext, granted: set[str], items) -> list:
    rows = []
    if items is not None:
        left = sum(1 for r in items if not r.data.get("done"))
        rows.append(_menu_row("checklist", "체크리스트", trailing=left and count(left)))
    if "messages" in granted:
        n = _recent_count(ctx)
        rows.append(_menu_row("messages", "메시지", supporting=f"최근 하루 {n}개" if n else "최근 하루 동안 없어요"))
    if TF_FEATURE.key in granted:
        turns = tf_screen.human_turns(ctx)
        rows.append(_menu_row("tf", "TF", supporting="사람 차례" if turns else None, trailing=turns and count(turns, tone="human")))
    if "vpn" in granted:
        rows.append(_menu_row("vpn", "VPN"))
    admin = _admin_features(granted)
    if admin:
        rows.append(_menu_row("admin", "관리", supporting=f"{len(admin)}개", action=navigate("home/admin")))
    return [section("메뉴"), card(*rows, padding="none", spacing="none")]


def _strip_sender(title: str, name: str | None) -> str:
    # 사람이 보낸 메시지 제목은 "이름: 제목"으로 저장된다. 이름은 따로 보이니 뺀다.
    prefix = f"{name}: " if name else None
    return title[len(prefix):] if prefix and title.startswith(prefix) else title


def _family_cards(ctx: UiContext, items) -> list:
    out = []
    if items is not None:
        left = [r for r in items if not r.data.get("done")]
        out.append(card(
            text("오늘 할 일", style="title_medium"),
            *[checkbox(f"todo:{r.id}", False, label=r.data.get("text", ""), action=call("toggle_todo", id=r.id)) for r in left[:TODO_LIMIT]],
            not left and text("모두 끝냈어요" if items else "아직 할 일이 없어요", style="body_medium", color="text_muted"),
            button("모두 보기", open_menu("checklist"), variant="text"),
            spacing="xs",
        ))
    if ctx.can("messages"):
        recent = list(ctx.session.scalars(
            select(Message).where(Message.user_id == ctx.user.id).order_by(Message.created_at.desc()).limit(RECENT_LIMIT)
        ))
        rows = []
        for m in recent:
            name = (m.sender.display_name or m.sender.email) if m.sender else None
            rows.append(list_item(
                _strip_sender(m.title, name),
                overline=name or "Moonlet",
                leading=avatar(name or "Moonlet", m.sender_id or 0, size="m"),
                action=open_menu("messages"),
            ))
        out.append(card(
            text("최근 메시지", style="title_medium", padding=["lg", "lg", "none", "lg"]),
            *rows,
            not rows and text("받은 메시지가 없어요", style="body_medium", color="text_muted", padding=["none", "lg", "lg", "lg"]),
            padding="none",
            spacing="none",
            click=open_menu("messages"),
        ))
    return out


def _family_row(ctx: UiContext, granted: set[str]) -> list:
    members = list(ctx.session.scalars(select(User).where(User.status == UserStatus.ACTIVE).order_by(User.created_at)))
    return [
        section("가족"),
        row(
            *[column(avatar(u.display_name or u.email, u.id, size="l"),
                     text(u.display_name or u.email.split("@")[0], style="label_small", color="text_muted", max_lines=1),
                     align="center", spacing="xs") for u in members],
            "admin.members" in granted and button("초대", open_menu("admin.members"), variant="text", icon="add"),
            spacing="md",
            wrap=True,
            align="center",
        ),
    ]


@ui_screen("home")
def home(ctx: UiContext) -> dict:
    now = datetime.now(KST)
    granted = granted_keys(ctx.user)
    items = checklist.store.records(ctx.session, checklist.COLLECTION) if ctx.can("checklist") else None
    has_menus = any(f.key in granted and f.key not in TAB_KEYS for f in ALL_FEATURES)
    return screen(
        "홈",
        _today(ctx, now, items),
        *(_menu_list(ctx, granted, items) if has_menus else _family_cards(ctx, items)),
        *_family_row(ctx, granted),
        topics=["home", "checklist"],
    )


@ui_screen("home/admin")
def admin(ctx: UiContext) -> dict:
    features = _admin_features(granted_keys(ctx.user))
    return screen(
        "관리",
        card(*[_menu_row(f.key, f.title) for f in features], padding="none", spacing="none"),
        not features and text("관리할 메뉴가 없어요", style="body_medium", color="text_muted"),
    )


@ui_action("home", "toggle_todo")
def toggle_todo(ctx: UiContext) -> list:
    record = checklist.store.get(ctx.session, checklist.COLLECTION, ctx.int_arg("id"))
    if record is None or not ctx.can("checklist"):
        return [toast("이미 지워진 항목이에요")]
    checklist.store.update(ctx.session, record, done=True)
    ctx.invalidate("home", "checklist")
    return [toast("완료했어요")]
