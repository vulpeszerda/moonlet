"""홈 화면과 '전체' 화면(메뉴 3안 AR-13·UP-63).

- 홈(home): 내 이름 줄 → 오늘 한 줄 → 가족 줄. 폰에서는 하단 막대 맨 왼쪽 칸이고, 앱을 열면 처음 보인다.
- 전체(home/all): 내 이름 줄 → 묶음별 모든 메뉴. 폰 하단 막대 맨 끝 '전체' 칸이 연다. 권한은 home으로 검사한다.
  메뉴는 권한 있는 것을 모두 싣는다(막대에 있는 것도). 새 메뉴는 catalog에 넣으면 여기에 바로 나온다.
  맨 아래 '앱' 묶음은 메뉴가 아니라 home 안의 화면(배포 상태 home/deploy·업데이트 기록 home/releases)으로 간다.
"""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select

from ... import morning
from ...catalog import ALL_FEATURES, GROUPS
from ...messaging import IS_NOTICE
from ...news import feed as news_feed
from ...models import Message, User, UserStatus
from ...views import granted_keys, shown_keys
from ..compat import NEW_MARK_RENDERER
from ..nodes import avatar, button, card, column, count, icon, list_item, navigate, open_menu, row, screen, section, text
from ..registry import UiContext, ui_screen
from . import cc, checklist
from . import tf as tf_screen

KST = timezone(timedelta(hours=9))
ME = "me"  # 앱 화면 '나'(모양·글자 크기·로그아웃). 서버 메뉴가 아니어도 open_menu로 연다.


def _chevron():
    return icon("chevron_right", size="m", color="text_muted")


def _me_row(ctx: UiContext) -> dict:
    return list_item(
        ctx.user_label,
        supporting="나 · 글자 크기·모양·로그아웃",
        leading=avatar(ctx.user_label, ctx.user.id, size="m"),
        trailing=_chevron(),
        action=open_menu(ME),
    )


def _today(now: datetime, items, people: dict | None = None) -> dict:
    """가족 '오늘' 카드: 날짜 + 할 일 줄, 누르면 할 일(집주인은 _owner_today — 개인 줄은 가족 응답에 넣지 않는다).
    그 가족에게 생일·기념일 메뉴가 켜져 있으면 자기 목록의 7일 안 날 줄(people, LEADER-1344 8절)을 끝에 단다."""
    if items is None:
        line = None
    elif items:
        done = sum(1 for r in items if r.data.get("done"))
        line = f"오늘 할 일 {len(items) - done}개 남음 · {done}/{len(items)} 끝냄"
    else:
        line = "오늘 할 일이 아직 없어요"
    return card(
        _date_line(now),
        line and text(line, style="body_medium", color="on_accent_soft"),
        people,
        variant="tinted",
        spacing="xs",
        click=open_menu("checklist") if items is not None else None,
    )


def _date_line(now: datetime) -> dict:
    return text(f"{now.month}월 {now.day}일 {'월화수목금토일'[now.weekday()]}요일 · 오늘", style="label_large", color="accent")


def _owner_today(ctx: UiContext, now: datetime) -> dict:
    """집주인 '오늘' 카드(결정 UP-396 ①②⑤, UX-423 안 A): 평일은 "오늘 꼭 알 것" 줄 — 9시 전 버스 맨 위 + 아침에 AI가 고른 1~2줄
    (기온은 열 때마다 새 값). 줄마다 따로 누르므로 카드 전체 click은 없다. 주말·공휴일은 날짜 + 기온 한 줄. 할 일 수는 하단 막대 숫자에만."""
    workday, rows = morning.card_lines(ctx.app.state.settings, now)
    people = _people_row(ctx, now)
    if not workday:
        return card(_date_line(now), *[text(t, style="body_medium", color="on_accent_soft") for _, t in rows], people,
                    variant="tinted", spacing="xs")
    # 생일·기념일 줄(LEADER-1344 명세 8절): 버스 줄 다음, AI 줄 앞. 있으면 AI 줄은 1개까지(카드 2~3줄 유지)
    bus, picked = [r for r in rows if r[0] == "bus"], [r for r in rows if r[0] != "bus"]
    granted = granted_keys(ctx.user)  # ctx.can은 역할 권한만 — 사람마다 주는 tf 메뉴는 여기서만 보인다(DV-13643)
    return card(
        _date_line(now),
        *[_morning_row(granted, kind, t) for kind, t in bus],
        people,
        *[_morning_row(granted, kind, t) for kind, t in (picked[:1] if people else picked)],
        variant="tinted",
        spacing="xs",
    )


def _morning_row(granted: set[str], kind: str, t: str) -> dict:
    return list_item(t, leading=icon(morning.ICONS[kind], color="accent"),
                     action=open_menu(morning.MENUS[kind]) if morning.MENUS.get(kind) in granted else None)


def _people_row(ctx: UiContext, now: datetime) -> dict | None:
    """'오늘' 카드의 생일·기념일 줄(LEADER-1344 명세 8절, 코드로 — AI가 고르는 줄이 아니다): 그 사람 목록에 7일 안(당일 포함) 날이 있으면.
    메뉴가 꺼진 사람(가족 기본)은 없다. 한 건은 그 카드로, 여럿은 목록으로."""
    if not ctx.can("people"):
        return None
    from ...people import store as people_store
    found = people_store.home_line(ctx.session, ctx.user.id, now.date())
    if found is None:
        return None
    line, where = found
    go = open_menu("people", route=where["route"], id=where["id"]) if "id" in where else open_menu("people")
    return list_item(line, leading=icon("cake", color="accent"), action=go, max_lines=2)


def _recent_count(ctx: UiContext) -> int:
    since = datetime.now(UTC) - timedelta(days=1)
    return ctx.session.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.user_id == ctx.user.id, Message.created_at >= since, IS_NOTICE)
    )


def _checklist_items(ctx: UiContext):
    return checklist.store.records(ctx.session, checklist.COLLECTION) if ctx.can("checklist") else None


def menu_counts(ctx: UiContext, granted: set[str], items=None) -> dict[str, int]:
    """메뉴 키 → 사람이 아직 할 것의 수(0은 뺀다). '전체' 화면 알약과 폰 하단 막대 뱃지(GET /api/ui/badges)가 함께 쓴다.

    할 일 = 끝내지 않은 항목, tf = 사람 차례, 그리핀 = 질문이 걸린 열린 세션(#403). 셀 기준(읽음 표시 등)이 없는 메뉴는 넣지 않는다.
    """
    out = {}
    if "checklist" in granted and (items := items if items is not None else _checklist_items(ctx)) is not None:
        out["checklist"] = sum(1 for r in items if not r.data.get("done"))
    if "tf" in granted:
        out["tf"] = tf_screen.human_turns(ctx) or 0
    if "admin.cc" in granted and ctx.user.is_owner:
        out["admin.cc"] = _cc_asks(ctx) or 0
    return {k: n for k, n in out.items() if n}


def quiet_counts(ctx: UiContext, granted: set[str]) -> dict[str, int]:
    """메뉴 키 → '전체' 화면 줄·데스크톱 사이드바에만 붙이는 수(0은 뺀다). 폰 하단 막대 '전체' 칸에는 더하지 않는다.

    지금 붙이는 메뉴는 없다 — 브리핑(LEADER-1000)은 숫자 대신 "N" 표시로 바뀌어 new_marks로 갔다(LEADER-1033). 옛 앱이 줄지 않는
    옛 숫자를 띄우지 않게 여기서 뺐다. 칸(GET /badges quiet)은 앱이 읽으므로 둔다."""
    return {}


def new_marks(ctx: UiContext, granted: set[str]) -> list[str]:
    """숫자 대신 "N" 표시를 켤 메뉴 키(집주인 지시 LEADER-1033, 결정 UP-299 A). 폰 하단 막대·사이드바·'전체' 화면 줄이 쓴다.

    브리핑 = 마지막 성공 회차에 새 기사가 있고 그 회차 뒤로 브리핑을 아직 안 열었을 때(news_feed.has_unopened)."""
    return ["news"] if "news" in granted and news_feed.has_unopened(ctx.app.state.db, ctx.user.id) else []


def _cc_asks(ctx: UiContext) -> int | None:
    """그리핀 목록 '답을 기다려요'의 그리핀 질문 수. tf 결정은 TF 뱃지가 세므로 뺀다. 엔진을 못 읽으면 None(뱃지만 뺀다)."""
    try:
        return sum(1 for s in cc._engine(ctx).sessions("open", cc.ARCHIVE_LIMIT) if s.get("asks"))
    except Exception:  # 꺼짐·거절·시간 초과까지 — 알약만 빼고 홈은 그린다
        return None


def _menu_row(ctx: UiContext, feature, counts: dict[str, int], marks: frozenset[str] = frozenset()) -> dict:
    supporting, badge = None, None
    n = counts.get(feature.key)
    if not n and feature.key in marks:  # 숫자가 있으면 숫자가 먼저(UX-298)
        badge = count(0, tone="accent", label="N")
    if feature.key == "messages":
        n = _recent_count(ctx)
        supporting = f"최근 하루 {n}개" if n else "최근 하루 동안 없어요"
        n = None
    elif feature.key == "tf" and n:
        supporting = "사람 차례"
    elif feature.key == "admin.cc" and n:
        supporting = "답을 기다려요"
    if n:
        badge = count(n, tone="human" if feature.key in ("tf", "admin.cc") else "accent")
    return list_item(
        feature.title,
        supporting=supporting,
        leading=icon(feature.icon, color="accent"),
        trailing=row(badge, _chevron(), spacing="sm", align="center") if badge else _chevron(),
        action=open_menu(feature.key),
    )


def _menus(ctx: UiContext, granted: set[str], items) -> list:
    counts = {**quiet_counts(ctx, granted), **menu_counts(ctx, granted, items)}
    # "N" 알약은 count label을 아는 앱(렌더러 36)에만 — 옛 앱은 label을 몰라 0을 그린다
    marks = frozenset(new_marks(ctx, granted)) if ctx.client_version >= NEW_MARK_RENDERER else frozenset()
    out = []
    for group, title in GROUPS:  # 묶음·순서는 catalog 한 곳(데스크톱 사이드바와 같다). 권한 있는 메뉴가 없는 묶음은 숨긴다
        features = [f for f in ALL_FEATURES if f.group == group and f.key in granted and f.key != "home"]
        if features:
            out += [section(title), card(*[_menu_row(ctx, f, counts, marks) for f in features], padding="none", spacing="none")]
    return out


def _app_rows() -> list:
    """'전체' 맨 아래 '앱' 묶음: 배포 상태(LEADER-533)·업데이트 기록(LEADER-418). 메뉴(권한)가 아니라 home 안의 화면이라 누구에게나 보인다."""
    return [section("앱"), card(list_item("배포 상태", supporting="지금 배포된 버전과 이 기기 버전",
                                         leading=icon("info", color="accent"), trailing=_chevron(),
                                         action=navigate("home/deploy")),
                               list_item("업데이트 기록", supporting="지난 업데이트에서 바뀐 것",
                                         leading=icon("history", color="accent"), trailing=_chevron(),
                                         action=navigate("home/releases")), padding="none", spacing="none")]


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
    granted = granted_keys(ctx.user)
    now = datetime.now(KST)
    return screen(
        "홈",
        _me_row(ctx),
        _owner_today(ctx, now) if ctx.user.is_owner else _today(now, _checklist_items(ctx), _people_row(ctx, now)),
        *_family_row(ctx, granted),
        topics=["home", "checklist"],
        bg="bg_grouped",
    )


@ui_screen("home/all")
def all_menus(ctx: UiContext) -> dict:
    granted = shown_keys(ctx.user, ctx.client_version)  # /me 메뉴 목록과 같다(렌더러 28 앱에는 'Claude'가 없음)
    return screen(
        "전체",
        _me_row(ctx),
        *_menus(ctx, granted, _checklist_items(ctx)),
        *_app_rows(),
        topics=["home", "checklist"],
        bg="bg_grouped",
    )
