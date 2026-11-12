"""가족 공용 체크리스트(장보기·할 일). 누가 고치면 열어 둔 다른 기기도 바로 갱신된다."""

from datetime import UTC, datetime, timedelta, timezone

from ..nodes import (
    FORM_WIDTH, back, button, call, card, checkbox, chips, empty_state, icon, list_group, list_item, navigate, reload, row, screen, spacer, text,
    text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .. import store

COLLECTION = "checklist"
KST = timezone(timedelta(hours=9))
FILTERS = [("open", "남은 것"), ("done", "완료"), ("all", "전체")]
MAX_TEXT = 200


def _kst(value: datetime) -> str:
    # SQLite는 tzinfo를 잃으므로 UTC로 간주한다.
    return value.replace(tzinfo=UTC).astimezone(KST).strftime("%m/%d %H:%M")


def _item_or_error(ctx: UiContext, record_id: int):
    record = store.get(ctx.session, COLLECTION, record_id)
    if record is None:
        raise UiError("이미 지워진 항목입니다")
    return record


@ui_screen("checklist")
def checklist(ctx: UiContext) -> dict:
    current = ctx.params.get("filter", "open")
    items = store.records(ctx.session, COLLECTION)
    done_count = sum(1 for r in items if r.data.get("done"))
    shown = [r for r in items if current == "all" or bool(r.data.get("done")) == (current == "done")]

    rows = []
    for r in shown:
        done = bool(r.data.get("done"))
        who = r.created_by.display_name or r.created_by.email if r.created_by else "알 수 없음"
        memo = r.data.get("memo")
        # 큰 할 일 행: 둥근 체크 + 두 줄 글(최소 68dp)
        rows.append(
            list_item(
                r.data.get("text", ""),
                supporting=f"{memo} · {who}" if memo else f"{who} · {_kst(r.created_at)}",
                leading=checkbox(f"done:{r.id}", done, action=call("toggle", id=r.id), shape="circle"),
                trailing=icon("chevron_right", size="m", color="text_faint"),
                action=navigate("checklist/item", id=r.id),
                size="large",
                color="text_muted" if done else None,
                decoration="line_through" if done else None,
                key=f"i:{r.id}",  # 전폭 목록 줄 key(UX-161) — 항목을 더하고 지울 때 그 줄만 움직인다
            )
        )

    return screen(
        "체크리스트",
        row(
            chips("filter", FILTERS, current, action=call("filter"), style="segmented", weight=1),
            text(f"{done_count}/{len(items)} 완료", style="label_medium", color="text_muted"),
            spacing="md",
            align="center",
            width="fill",
        ),
        rows and list_group(*rows),
        not rows and empty_state("check_circle", "남은 항목이 없어요" if current == "open" else "항목이 없어요"),
        # 조건부 버튼은 늘 같은 자리에, 지울 게 없으면 흐리게(design-system.md 배치 규칙)
        button(
            f"완료 항목 {done_count}개 지우기" if done_count else "완료 항목 지우기",
            call("clear_done", confirm="완료한 항목을 모두 지울까요?"),
            variant="danger",
            enabled=done_count > 0,
        ),
        # 렌더러 2 앱은 compat.py가 이 버튼을 본문 맨 위에 둔다.
        fab=button("추가하기", navigate("checklist/add"), icon="add"),
    )


@ui_action("checklist", "filter")
def set_filter(ctx: UiContext) -> None:
    value = ctx.text("filter", "open")
    ctx.params["filter"] = value if value in dict(FILTERS) else "open"


def _add(ctx: UiContext) -> None:
    value = ctx.text("text")
    if not value:
        raise UiError("내용을 입력하세요")
    data = {"text": value[:MAX_TEXT], "done": False}
    if memo := ctx.text("memo")[:1000]:
        data["memo"] = memo
    store.add(ctx.session, COLLECTION, data, created_by_id=ctx.user.id)
    ctx.invalidate("checklist")


@ui_action("checklist", "add")
def add(ctx: UiContext) -> None:
    """목록 화면에서 바로 추가(옛 입력 칸 — 이 액션을 부르는 구버전 화면이 남아 있을 수 있어 둔다)."""
    _add(ctx)


@ui_action("checklist", "toggle")
def toggle(ctx: UiContext) -> list | None:
    record_id = ctx.int_arg("id")
    record = _item_or_error(ctx, record_id)
    # 실행 취소는 args.done(False)으로 오고, 체크박스는 바꾼 값을 form에 싣는다(다른 기기와 동시에 눌러도 마지막 값으로).
    done = ctx.arg("done")
    if done is None:
        done = ctx.form.get(f"done:{record_id}", not record.data.get("done"))
    store.update(ctx.session, record, done=bool(done))
    ctx.invalidate()
    if done:
        return [toast("완료했어요", action={"label": "실행 취소", "command": call("toggle", id=record_id, done=False)}), reload()]
    return None


# ---- 추가 ----


@ui_screen("checklist/add")
def add_screen(ctx: UiContext) -> dict:
    return screen(
        "추가하기",
        text_field("text", label="내용", placeholder="장볼 것, 할 일…", submit=call("save")),
        text_field("memo", label="메모(선택)", multiline=True),
        button("저장", call("save"), icon="check", width="fill"),
        max_width=FORM_WIDTH,
    )


@ui_action("checklist/add", "save")
def add_save(ctx: UiContext) -> list:
    _add(ctx)
    return [toast("추가했어요"), back()]


@ui_action("checklist", "clear_done")
def clear_done(ctx: UiContext) -> list:
    removed = [r for r in store.records(ctx.session, COLLECTION) if r.data.get("done")]
    for r in removed:
        ctx.session.delete(r)
    ctx.session.commit()
    ctx.invalidate()
    return [toast(f"{len(removed)}개를 지웠어요"), reload()]


# ---- 항목 상세 ----


@ui_screen("checklist/item")
def item(ctx: UiContext) -> dict:
    record = _item_or_error(ctx, _id_param(ctx))
    who = record.created_by.display_name or record.created_by.email if record.created_by else "알 수 없음"
    return screen(
        "항목",
        text_field("text", label="내용", value=record.data.get("text", "")),
        text_field("memo", label="메모", value=record.data.get("memo", ""), multiline=True),
        text(f"{who}님이 {_kst(record.created_at)}에 추가 · 마지막 수정 {_kst(record.updated_at)}", style="body_small", color="on_surface_variant"),
        spacer("sm"),
        row(
            button("삭제", call("delete", confirm="이 항목을 지울까요?"), variant="danger", icon="delete"),
            button("저장", call("save"), icon="check"),
            spacing="sm",
            arrange="end",
            width="fill",
        ),
        topics=[f"checklist:{record.id}"],
        max_width=FORM_WIDTH,
    )


def _id_param(ctx: UiContext) -> int:
    try:
        return int(ctx.params.get("id", ""))
    except ValueError:
        raise UiError("잘못된 요청입니다") from None


@ui_action("checklist/item", "save")
def save(ctx: UiContext) -> list:
    record = _item_or_error(ctx, _id_param(ctx))
    value = ctx.text("text")
    if not value:
        raise UiError("내용을 입력하세요")
    store.update(ctx.session, record, text=value[:MAX_TEXT], memo=ctx.text("memo")[:1000] or None)
    ctx.invalidate("checklist", f"checklist:{record.id}")
    return [toast("저장했어요"), back()]


@ui_action("checklist/item", "delete")
def delete(ctx: UiContext) -> list:
    record = _item_or_error(ctx, _id_param(ctx))
    store.delete(ctx.session, record)
    ctx.invalidate("checklist", f"checklist:{record.id}")
    return [toast("지웠어요"), back()]
