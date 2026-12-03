"""앱 안 링크(moonlet://) 주소 — 화면 하나에 주소 하나, 서버 메뉴 이름을 드러내지 않는 경로형(집주인 지시 LEADER-661).

    moonlet://griffin/12                → 그리핀 대화 12   (admin.cc/session s=12)
    moonlet://tf/moonlet.LEADER-646     → tf 티켓          (tf/ticket node=moonlet:/ t=LEADER-646)
    moonlet://tf/LEADER-646             → 그리핀이 잇는 tf(cc_tf_node)의 티켓 — 접두어가 생기기 전 번호

티켓 접두어 `<인스턴스>.`은 tf 티켓 번호 제안(vulpeszerda/taskforce-engine#326)과 같은 꼴이다. 접두어가 생긴 뒤에도
같은 인스턴스 안에서는 옛 번호가 그대로 조회되므로, 서버는 접두어를 떼고 tf를 부른다.

옛 주소(`moonlet://<route>?<k>=<v>` — DV-437)는 그대로 열린다. 앱은 주소의 경로를 route로 보내므로
(ScreenLink.parse), 새 주소를 모르는 옛 앱이 보낸 route `griffin/12`도 서버가 여기서 풀어 같은 화면을 준다(resolve).
"""

import re

GRIFFIN = "griffin"
_TICKET = r"(?:[a-z0-9][a-z0-9_-]*\.)?[A-Z][A-Z0-9_]*-\d+"
_ALIAS = re.compile(rf"^(?:{GRIFFIN}/(?P<sid>\d+)|tf/(?P<ticket>{_TICKET}))$")
_PREFIXED = re.compile(r"^(?P<inst>[a-z0-9][a-z0-9_-]*)\.(?P<id>[A-Z][A-Z0-9_]*-\d+)$")


def griffin(sid: int | str) -> str:
    return f"moonlet://{GRIFFIN}/{sid}"


def answer(sid: int | str, seq: int | str) -> str:
    """그리핀 대화 안 답 하나(답 복사 줄 key `copy:<seq>`의 seq) — [인용]이 입력창에 넣는 참조(LEADER-754).
    앱은 같은 대화면 그 답으로 스크롤하고, 다른 대화면 그 대화를 연다. 엔진은 에이전트에 넘길 때 원문 없이 짧은 인용 표시로 바꾼다(ccengine/runner.agent_refs, LEADER-762)."""
    return f"{griffin(sid)}?m={seq}"


COPY_TITLE = "대화 링크 복사"
COPY_NOTE = "다른 그리핀 대화·tf 티켓·메시지에 붙이면 이 대화로 바로 와요"
COPY_DONE = "대화 링크를 복사했어요"


def copy_row(sid: int | str) -> dict:
    """[⋮] '대화 링크 복사' 줄(앱 화면 데이터 꼴) — 그리핀·롤플레이·tf 모듈 대화(cc_view.menu_items)와 노바(nova_packs.menu)가 함께 쓴다(DV-5907)."""
    return {"icon": "link", "title": COPY_TITLE, "note": COPY_NOTE, "do": {"copy": griffin(sid), "message": COPY_DONE}}


def tf_ticket(node_id: str, tid: str) -> str:
    """tf 티켓 주소. 번호에 접두어가 없으면 그 노드의 인스턴스 이름을 붙인다(인스턴스끼리 번호가 겹친다)."""
    return f"moonlet://tf/{tid if _PREFIXED.match(tid) else node_id.split(':', 1)[0] + '.' + tid}"


def split_ticket(tid: str) -> tuple[str | None, str]:
    """`moonlet.LEADER-646` → ("moonlet", "LEADER-646"), 접두어가 없으면 (None, 그대로)."""
    m = _PREFIXED.match(tid)
    return (m["inst"], m["id"]) if m else (None, tid)


def resolve(route: str, params: dict[str, str], tf_node: str) -> tuple[str, dict[str, str]]:
    """앱이 보낸 route·params → 서버 화면의 route·params. 새 주소의 경로(`griffin/12`·`tf/<티켓>`)를 풀고,
    node 없이 온 tf 티켓은 접두어(없으면 tf_node)로 노드를 고른다. 그 밖은 그대로."""
    if m := _ALIAS.match(route):
        route, params = ("admin.cc/session", {**params, "s": m["sid"]}) if m["sid"] else ("tf/ticket", {**params, "t": m["ticket"]})
    if route == "tf/ticket" and not params.get("node"):
        inst, tid = split_ticket(params.get("t", ""))
        params = {**params, "node": f"{inst}:/" if inst else tf_node, "t": tid}
    return route, params


def label(url: str) -> str | None:
    """글 안에 맨 주소로 보일 때의 이름 — 그리핀 대화는 `그리핀 대화 #12`, tf 티켓은 번호(`moonlet.LEADER-646`, 접두어 없이 온
    주소면 `LEADER-646`). 옛 주소도 같은 이름. 앱 안 링크가 아니면 None."""
    if not url.startswith("moonlet://"):
        return None
    path, _, query = url.removeprefix("moonlet://").partition("?")
    params = dict(p.partition("=")[::2] for p in query.split("&") if p)
    route, params = resolve(path.rstrip("/"), params, "")
    if route == "admin.cc/session" and params.get("s", "").isdigit():
        return f"그리핀 대화 #{params['s']}"
    if route == "tf/ticket" and params.get("t"):
        inst = params["node"].split(":", 1)[0]
        return f"{inst}.{params['t']}" if inst else params["t"]
    return None
