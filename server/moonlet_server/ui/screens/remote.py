"""원격 조종 관리(집주인 전용, admin.remote) — 맥미니의 AI가 조종할 수 있는 Windows PC, 최근 기록, [모두 끊기].

켜는 것은 기기(Windows 앱 메뉴 막대)에서만 한다. 여기서는 보고 끊기만 한다. 조종 자체는 rc.py·rc_local.py.
"""

from datetime import UTC, datetime, timedelta, timezone

from ..nodes import button, call, card, disclosure, empty_state, list_group, list_item, reload, screen, section, status, text, toast
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
LOG_ROWS = 50
REFRESH = 15  # 보는 동안 앱이 다시 받는 간격(초, 화면 refresh)
OP_LABELS = {"shot": "화면 보기", "move": "마우스 이동", "click": "클릭", "drag": "끌기", "scroll": "스크롤", "type": "글자 입력",
             "key": "키", "info": "상태 보기", "windows": "창 목록", "focus": "창 앞으로", "copy": "복사해 읽기",
             "powershell": "PowerShell",
             "batch": "여러 명령", "off": "모두 끊기"}
STATES = {
    None: ("조종 가능", "live"),
    "disabled": ("허용 꺼짐", "idle"),
    "offline": ("꺼져 있음", "idle"),
    "not_owner": ("집주인 계정 아님", "blocked"),
    # 조종 상태를 안 보내는 앱: 옛 Windows 앱이거나 Mac 앱(조종 기능 없음). 서버는 기기 OS를 몰라 둘 다에 맞는 말로(#745)
    "unsupported": ("조종 안 됨", "blocked"),
    # 맥 데스크톱 앱: 허용을 켜면 파일 탐색기만 쓴다(화면 조종 없음, AR-51)
    "files_only": ("파일만 허용", "live"),
}
UNSUPPORTED_HINT = "Windows 앱 최신 버전에서만 조종돼요"


def _kst(value: str | None, fmt: str = "%m/%d %H:%M:%S") -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(KST).strftime(fmt)


def _owner_only(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def _device_row(device: dict) -> dict:
    label, tone = STATES[device["reason"]]
    detail = [UNSUPPORTED_HINT] if device["reason"] == "unsupported" else []
    if device["enabled"]:
        detail.append(f"{_kst(device['until'], '%m/%d %H:%M')}까지 허용" if device["until"] else "끌 때까지 허용")
    if screen_info := device.get("screen"):
        detail.append(f"화면 {screen_info.get('w')}×{screen_info.get('h')}")
    if not device["online"] and device["last_seen"]:
        detail.append(f"마지막 연결 {_kst(device['last_seen'], '%m/%d %H:%M')}")
    return list_item(
        device["host"] or f"기기 {device['id'][:8]}",
        supporting=" · ".join(detail) or None,
        trailing=status(label, tone),
        key=f"d:{device['id']}",  # 전폭 목록 줄 key(UX-161)
    )


def _log_row(entry: dict) -> dict:
    op = entry.get("op", "")
    args = entry.get("args") or {}
    what = OP_LABELS.get(op, op)
    if op == "drag" and "x2" in args:
        what += f" ({args.get('x')}, {args.get('y')}) → ({args.get('x2')}, {args.get('y2')})"
    elif op in ("move", "click", "scroll") and "x" in args:
        what += f" ({args.get('x')}, {args.get('y')})"
    elif op == "type":
        what += f" “{args.get('text', '')}”"
    elif op == "key":
        what += f" {args.get('combo', '')}"
    elif op == "powershell":
        command = str(args.get("command", ""))
        what += f" “{command[:80]}{'…' if len(command) > 80 else ''}”"
        if entry.get("exit_code") is not None:
            what += f" → {entry['exit_code']}"
    where = entry.get("host") or str(entry.get("device_id", ""))[:8]
    result = "성공" if entry.get("ok") else f"실패({entry.get('error')})"
    return list_item(
        what,
        supporting=f"{_kst(entry.get('at'))} · {where} · {entry.get('actor', '')} · {result} · {entry.get('ms', 0)}ms",
    )


FILE_OPS = {"roots": "시작 위치", "list": "폴더 보기", "stat": "정보 보기", "preview": "미리보기", "mkdir": "새 폴더",
            "rename": "이름 바꾸기", "trash": "휴지통으로", "download": "받기", "upload": "올리기", "search": "찾기",
            "copy": "다른 기기로 보내기"}


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return ""


def _file_row(entry: dict) -> dict:
    op = entry.get("op", "")
    what = FILE_OPS.get(op, op)
    path = entry.get("to") or entry.get("path") or ""
    if op == "trash":
        what += f" {entry.get('count', 0)}개"
    elif op == "search":
        what += f" ‘{entry.get('q', '')}’ {entry.get('count') or 0}개"
    elif path:
        name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or path
        what += f" {name}"
    if entry.get("bytes"):
        what += f" ({_size(int(entry['bytes']))})"
    where = entry.get("host") or str(entry.get("target", ""))[:8]
    result = "성공" if entry.get("ok") else f"실패({entry.get('error')})"
    if entry.get("state") == "canceled":
        result = "취소"
    return list_item(what, supporting=f"{_kst(entry.get('at'))} · {where} · {result} · {entry.get('ms', 0)}ms")


@ui_screen("admin.remote")
def remote(ctx: UiContext) -> dict:
    _owner_only(ctx)
    rc = ctx.app.state.rc
    devices = rc.devices()
    entries = rc.recent(LOG_ROWS)
    file_entries = ctx.app.state.files.recent(LOG_ROWS)
    any_enabled = any(d["enabled"] for d in devices)
    return screen(
        "원격 조종",
        text(
            "맥미니의 AI(Claude Code)가 Windows PC의 Moonlet 앱으로 화면을 보고 마우스·키보드를 움직여요. "
            "허용은 그 PC의 Moonlet 창 메뉴 막대 '원격 조종'에서만 켤 수 있어요.",
            style="body_small",
            color="text_muted",
        ),
        not ctx.app.state.settings.rc_local_port
        and card(text("맥미니 쪽 창구가 꺼져 있어요 — 지금은 PC에서 허용해도 조종되지 않아요.", style="body_small")),
        section("기기"),
        devices and list_group(*[_device_row(d) for d in devices]),
        not devices and empty_state("computer", "Moonlet 데스크톱 앱이 깔린 기기가 없어요"),
        button(
            "모두 끊기",
            call("off", confirm="허용된 모든 기기의 원격 조종을 끌까요? 다시 켜려면 그 PC에서 켜야 해요."),
            variant="danger",
            icon="block",
            enabled=any_enabled,
        ),
        # 파일 탐색기(files, AR-51)의 기록은 이 화면에만 둔다(UX-262). 원격 조종 기록(rc_log)과 겹치지 않는다.
        # 조종 기록 50줄 뒤에 묻히지 않게 [모두 끊기] 바로 아래 접힌 한 줄로 둔다 — 건수·마지막 시각은 접힌 채 보인다(#767).
        disclosure(
            f"파일 기록 최근 {len(file_entries)}건 · 마지막 {_kst(file_entries[0].get('at'), '%m/%d %H:%M')}"
            if file_entries else "파일 기록 0건",
            file_entries and list_group(*[_file_row(e) for e in file_entries]),
            not file_entries and empty_state("folder", "아직 파일 기록이 없어요"),
            remember="remote.files",
        ),
        section(f"최근 기록 {len(entries)}건"),
        entries and list_group(*[_log_row(e) for e in entries]),
        not entries and empty_state("history", "아직 기록이 없어요"),
        # 기기 상태·조종 기록은 갱신 알림 없이 바뀌어, 앱이 이 화면을 스스로 다시 받는다 — 새로고침 버튼이 없다(LEADER-600).
        refresh=REFRESH,
    )


@ui_action("admin.remote", "off")
def turn_off(ctx: UiContext) -> list:
    _owner_only(ctx)
    ctx.after.append(lambda: ctx.app.state.rc.turn_off_all("owner"))
    return [toast("모든 기기에 끊기를 보냈어요"), reload()]
