"""비밀 토큰(집주인 전용, admin.secrets — 설계 AR-38) — 이 맥의 비밀 토큰 저장소(secret_store.py)를 앱에서 넣고·바꾸고·지운다.

값은 앱→서버로 올 때(ctx.form)만 오가고, 화면·토스트·로그에는 끝 4자도 넣지 않는다(목록의 끝 4자만 예외).
추가·수정은 렌더러 12 앱이면 바텀시트, 그 아래는 같은 내용의 화면(admin.secrets/edit)이다.
MOONLET_로 시작하는 이름은 Moonlet 서버·배포가 쓰는 값이라 바꾸거나 지울 때 경고한다(DV-535).
"""

from datetime import UTC, datetime, timedelta, timezone

from ... import secret_store as store
from ...config import MIN_JWT_SECRET_BYTES
from ..compat import SHEET_RENDERER
from ..nodes import (
    FORM_WIDTH, back, button, call, card, empty_state, icon_badge, list_item, navigate, render, screen, section, sheet, swipe_action,
    text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
LOG_ROWS = 20
NEW = "+"  # 토큰 추가 시트 — 토큰 이름(영어 대문자로 시작)과 겹치지 않는다
JWT_SECRET_NAME = "MOONLET_JWT_SECRET"
OPS = {"add": "추가", "update": "바꿈", "delete": "지움"}
SERVER_WARNING = "Moonlet 서버·배포가 쓰는 값이에요. 잘못 바꾸거나 지우면 서버가 안 뜨거나 가족이 로그아웃될 수 있어요."


def _owner_only(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def _kst(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return value or ""
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(KST).strftime("%m/%d %H:%M")


def _who(actor: str | None) -> str:
    """앱에서 저장하면 로그인 이메일이 남는다. 그 밖(secret 명령·운영 스크립트·서명 열쇠 만들기)은 모두 이 맥에서 한 일이다."""
    return "앱" if "@" in (actor or "") else "맥"


def _field(ctx: UiContext, name: str, key: str | None) -> str:
    """입력 칸 id. 목록 화면(바텀시트)은 앱이 화면 하나의 폼에 모든 시트의 칸을 모으므로 토큰마다 다르게 둔다(추가는 NEW, DV-1833).
    수정 화면(admin.secrets/edit)은 토큰 하나뿐이라 그대로다."""
    return name if "/" in ctx.route else f"{name}:{key or NEW}"


def _save_call(ctx: UiContext, key: str | None, confirm: str | None = None) -> dict:
    """시트의 저장은 어느 시트인지(k)를 함께 보낸다 — k가 없으면 칸 id가 같던 옛 시트다(save)."""
    args = ({"n": key} if key else {}) if "/" in ctx.route else {"k": key or NEW}
    return call("save", confirm=confirm, **args)


def _edit_body(ctx: UiContext, entry: dict | None) -> list:
    """추가(entry 없음)·수정 폼. 값 칸은 늘 비어 있다 — 비워 두면 값은 그대로."""
    if entry is None:
        return [
            text_field(_field(ctx, "name", None), label="이름", placeholder="OPENAI_API_KEY"),
            text("영어 대문자·숫자·밑줄(환경 변수 이름처럼)", style="label_small", color="text_muted"),
            text_field(_field(ctx, "description", None), label="설명", placeholder="어디에 쓰는 값인지"),
            text_field(_field(ctx, "value", None), label="값", keyboard="password"),
            text("저장하면 맥미니로만 가요. 앱에는 끝 4자만 남아요.", style="label_small", color="text_muted"),
            button("저장", _save_call(ctx, None), width="fill"),
        ]
    name = entry["name"]
    warn = entry["server"] and SERVER_WARNING
    return [
        warn and card(text(warn, style="body_small", color="danger")),
        text_field(_field(ctx, "description", name), label="설명", value=entry["description"]),
        text_field(_field(ctx, "value", name), label="새 값", keyboard="password"),
        text(f"비워 두면 지금 값({entry['mask']}) 그대로예요.", style="label_small", color="text_muted"),
        text(f"마지막 수정 {_kst(entry['updated_at'])} · {_who(entry['updated_by'])}", style="label_small", color="text_muted"),
        button("저장", _save_call(ctx, name, confirm=f"{name}을 바꿀까요? {SERVER_WARNING}" if warn else None), width="fill"),
        button("지우기", _delete_call(entry), variant="danger", width="fill"),
    ]


def _delete_call(entry: dict) -> dict:
    extra = f" {SERVER_WARNING}" if entry["server"] else ""
    return call("delete", n=entry["name"],
                confirm=f"{entry['name']}을 지울까요? 이 값을 쓰는 스크립트는 다음 실행부터 값을 못 꺼내요. 되돌릴 수 없어요.{extra}")


def _open_edit(ctx: UiContext, entry: dict | None) -> dict | list:
    title = entry["name"] if entry else "토큰 추가"
    if ctx.client_version < SHEET_RENDERER:
        return navigate("admin.secrets/edit", **({"n": entry["name"]} if entry else {}))
    # 시트를 닫아도 앱의 폼에는 적던 값이 남는다 — 열기 전에 화면을 새로 받아(fresh) 폼을 비운다(버린 비밀 값이 나중에 저장되지 않게).
    return [call("fresh"), sheet(title, *_edit_body(ctx, entry))]


def _row(ctx: UiContext, e: dict) -> dict:
    # 보조 글은 두 줄까지라 잘려도 되는 것(날짜·주체)을 뒤에 둔다. 오른쪽 글(trailing)은 이름 폭을 줄여 두지 않는다(issue #892).
    sup = [e["server"] and "서버가 씀", e["mask"], e["description"], f"{_kst(e['updated_at'])} · {_who(e['updated_by'])}"]
    return list_item(
        e["name"],
        supporting=" · ".join(s for s in sup if s),
        leading=icon_badge("key"),
        action=_open_edit(ctx, e),
        swipe=swipe_action("지우기", "delete", _delete_call(e)),
    )


def _log_row(entry: dict) -> dict:
    who = "맥(CLI)" if entry.get("actor") == "mac-cli" else _who(entry.get("actor"))
    return list_item(f"{entry.get('name', '')} {OPS.get(entry.get('op'), entry.get('op', ''))}",
                     supporting=f"{_kst(entry.get('at', ''))} · {who}")


@ui_screen("admin.secrets")
def secrets(ctx: UiContext) -> dict:
    _owner_only(ctx)
    rows = store.entries()
    log = store.audit(LOG_ROWS)
    return screen(
        "비밀 토큰",
        text("맥미니의 스크립트·스킬이 secret get 이름으로 꺼내 쓰는 값이에요. 저장한 값은 다시 볼 수 없고 바꾸기만 할 수 있어요.",
             style="body_small", color="text_muted"),
        button("토큰 추가", _open_edit(ctx, None), icon="add", width="fill"),
        section(f"토큰 {len(rows)}개"),
        rows and card(*[_row(ctx, e) for e in rows], padding="none", spacing="none"),
        not rows and empty_state("key", "아직 넣은 토큰이 없어요"),
        log and section("최근 기록"),
        log and card(*[_log_row(e) for e in log], padding="none", spacing="none"),
        bg="bg_grouped",
    )


@ui_screen("admin.secrets/edit")
def edit(ctx: UiContext) -> dict:
    """렌더러 11 이하 앱의 추가·수정 화면(12 이상은 같은 내용을 바텀시트로)."""
    _owner_only(ctx)
    name = ctx.params.get("n")
    entry = next((e for e in store.entries() if e["name"] == name), None) if name else None
    if name and entry is None:
        raise UiError("없는 토큰이에요")
    return screen(entry["name"] if entry else "토큰 추가", card(*_edit_body(ctx, entry)), bg="bg_grouped", max_width=FORM_WIDTH)


@ui_action("admin.secrets", "fresh")
def fresh(ctx: UiContext) -> None:
    """화면을 다시 그려 폼을 비운다(시트를 열기 전)."""
    _owner_only(ctx)


def _done(ctx: UiContext, message: str) -> list:
    ctx.invalidate("admin.secrets")
    if "/" in ctx.route:
        return [toast(message), back()]
    # reload는 고치던 칸(방금 저장한 비밀 값)을 남긴다 — render로 폼을 새로 채운다.
    return [toast(message), render({**secrets(ctx), "route": ctx.route, "params": ctx.params, "actions": [], "topics": [ctx.feature]})]


@ui_action("admin.secrets", "save")
@ui_action("admin.secrets/edit", "save")
def save(ctx: UiContext) -> list:
    _owner_only(ctx)
    if "/" in ctx.route:
        key = ctx.arg("n")
    else:
        key = ctx.arg("k")
        # 옛 시트(칸 id가 토큰마다 같던 때)의 값은 어느 토큰에 적은 것인지 알 수 없다 — 조용히 버리지 않고 알린다.
        if not key or f"value:{key}" not in ctx.form:
            raise UiError("화면이 오래돼서 저장하지 않았어요. 비밀 토큰 화면을 다시 열어 주세요")
        key = None if key == NEW else key
    name = key or ctx.text(_field(ctx, "name", None))
    if not key and store.get(name) is not None:
        # put은 있는 이름이면 바꾸기다 — 추가로는 되찾을 수 없는 값을 덮지 않고, 서버 값의 바꾸기 경고도 지나치지 않는다(DV-1852).
        raise UiError("이미 있는 이름이에요. 목록에서 눌러 바꿔 주세요")
    value = ctx.text(_field(ctx, "value", key)) or None
    if name == JWT_SECRET_NAME and value is not None and len(value.encode()) < MIN_JWT_SECRET_BYTES:
        # 짧은 서명 키로는 서버가 다음 재시작 때 뜨지 않는다(config.check_startup, issue #818) — 저장 전에 막는다.
        raise UiError(f"{JWT_SECRET_NAME}은 {MIN_JWT_SECRET_BYTES}바이트 이상이어야 해요(짧으면 서버가 다음 재시작 때 안 떠요)")
    try:
        op = store.put(name, value, ctx.form.get(_field(ctx, "description", key)), ctx.user.email)
    except store.SecretError as e:
        raise UiError(str(e)) from None
    return _done(ctx, f"{name} {'추가했어요' if op == 'add' else '저장했어요'}")


@ui_action("admin.secrets", "delete")
@ui_action("admin.secrets/edit", "delete")
def delete(ctx: UiContext) -> list:
    _owner_only(ctx)
    name = str(ctx.arg("n") or "")
    try:
        store.remove(name, ctx.user.email)
    except store.SecretError as e:
        raise UiError(str(e)) from None
    return _done(ctx, f"{name} 지웠어요")
