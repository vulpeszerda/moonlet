"""tf 모듈 대화 플러그인(#571 3단계, UX-184 안 A — 집주인 결정 UP-247, docs/chat-core.md "3단계 기준").

tf 메뉴 모듈 화면 ⋮ → "이 모듈과 대화하기" → 그 모듈의 대화 목록(대화가 하나도 없으면 바로 새 대화) → 대화.
  - 목록·새 대화·대화는 그리핀 화면(cc_view 데이터 + 앱 그리핀 부품)을 그대로 쓴다. 칸은 chat_plugins.TF_MODULE_SLOTS만 채우고,
    앱은 빈 칸을 그리지 않을 뿐 소속 이름으로 나누지 않는다. 대화 화면 데이터는 cc_view.view가 소속을 보고 만든다.
  - 세션은 세션 엔진의 tf_module 소속(target = `<노드 id>:<모듈 주소>`)이다 — 엔진 DB에 남아 서버를 다시 켜도 이어지고,
    그리핀 홈·목록·뱃지·알림에는 섞이지 않는다(엔진 목록 기본 griffin, 이벤트 줄의 scope).
  - 메시지마다 하네스(tf_module.module_harness — 모듈 프롬프트·모델·홈, 읽기 전용)와 맥락(tf_module.chat_context)을 다시 만들어 싣는다.
  - 업무 실행과는 다른 세션이다. 도는 업무 프로세스에 대화 메시지를 넣지 않는다.
"""

from dataclasses import dataclass
from typing import Any

from . import chat_plugins, chat_routes, tf, tf_module
from . import cc_view as view
from .cc import EngineError, EngineOff, scope_topic, scope_topics, session_summary
from .ui.registry import UiContext, UiError
from .ui.screens import cc as ui
from .ui.screens import tf as tf_ui

SCOPE = chat_plugins.TF_MODULE
TOPIC = scope_topic(SCOPE)


def target_of(node_id: str, addr: str) -> str:
    return f"{node_id}:{addr}"


@dataclass
class Module:
    node: tf.Node
    addr: str
    name: str

    @property
    def target(self) -> str:
        return target_of(self.node.id, self.addr)

    @property
    def params(self) -> dict[str, str]:
        return {"scope": SCOPE, "target": self.target}


def resolve(ctx: UiContext, target: str | None) -> Module:
    """target(`<노드 id>:<모듈 주소>` — 노드 id에도 ':'가 있어 마지막 ':' 뒤가 주소)을 볼 수 있는 모듈로. 집주인만(모듈 글·Claude 계정이 집주인 것)."""
    if not ctx.user.is_owner:
        raise UiError("모듈 설정과 대화는 집주인만 볼 수 있어요")
    node_id, sep, addr = (target or "").rpartition(":")
    if not sep or not tf.MODULE_ADDR.match(addr):
        raise UiError("없는 모듈이에요")
    node = next((n for n in tf_ui._visible_nodes(ctx) if n.id == node_id), None)
    if node is None:
        raise UiError("볼 수 없는 tf예요")
    return Module(node, addr, tf_ui._who(tf_ui._names(ctx, node), addr))


def _info(ctx: UiContext, m: Module) -> tf_module.ModuleInfo:
    return tf_ui._info(ctx, m.node, m.addr)


def turn(ctx: UiContext, m: Module, question: str) -> dict[str, Any]:
    """이번 질문의 엔진 몸통 조각: 하네스(턴마다 다시 읽는다 — 모듈 설정이 바뀌면 다음 질문부터) + 맥락(그때의 티켓 상태)."""
    h = tf_ui._tf(tf_module.module_harness, _info(ctx, m))
    return {"harness": h.payload(), "context": tf_module.chat_context(tf_ui._cli(ctx), m.node, m.addr, question)}


def harness_for(ctx: UiContext, s: dict, question: str) -> dict[str, Any]:
    """대화 화면 [보내기](SDUI admin.cc/session send) — 그 세션 소속 대상의 이번 질문 몸통."""
    return turn(ctx, resolve(ctx, s.get("target")), question)


def entry(ctx: UiContext, node: tf.Node, addr: str) -> tuple[str, dict[str, str]]:
    """모듈 화면 ⋮ "이 모듈과 대화하기"가 열 화면(route, params): 그 모듈의 대화가 하나라도(보관한 것 포함) 있으면 목록, 없으면 새 대화.
    엔진에 못 닿으면 목록(엔진 꺼짐 안내를 그 화면이 보인다)."""
    params = Module(node, addr, "").params
    try:
        any_ = ui._engine(ctx).sessions(None, 1, scope=SCOPE, target=params["target"])
    except (EngineOff, EngineError):
        any_ = True
    return chat_routes.outgoing(view.LIST_ROUTE if any_ else view.NEW_ROUTE, ctx.client_version), params


def _off(title: str) -> dict:
    return {"v": view.VIEW_VERSION, "off": True, "title": title, "topics": [TOPIC], "refresh": ui.RECONNECT_REFRESH}


def sessions(ctx: UiContext, target: str | None, archive: bool = False, q: str = "") -> dict:
    """그 모듈의 대화 목록(그리핀 세션 목록과 같은 꼴, cc_view.sessions) 또는 보관함(cc_view.archived).
    앱 바: `<모듈 이름>와 대화` / `읽기만 해요 · <모델>` · 보관함 입구만 · [+ 새 대화]. 줄 ⋮는 제목 바꾸기·보관하기(링크 칸 없음)."""
    m = resolve(ctx, target)
    engine = ui._engine(ctx)
    try:
        rows = engine.sessions("closed" if archive else "open", ui.ARCHIVE_LIMIT, scope=SCOPE, target=m.target)
        q = q.strip()[:200]
        hits = (engine.search(q, [s["id"] for s in rows]) or {}) if q and rows else {}
    except EngineOff:
        return _off("보관함" if archive else f"{m.name}{tf_ui._josa(m.name, '와')} 대화")
    except EngineError as e:
        raise UiError(e.detail) from None
    # 주제는 이 소속 것만(chat:scope:tf_module) — 그리핀 목록 주제(admin.cc)는 그리핀 턴마다 바뀌어 이 목록을 다시 받을 까닭이 없다(목록 동작 뒤에는 앱이 다시 받는다)
    found = {**({"q": q, "hits": {str(k): v for k, v in hits.items()}} if q else {}), "topics": [TOPIC]}
    if archive:
        return {"v": view.VIEW_VERSION, "title": "보관함",
                "intro": "보관한 대화는 그대로 남아 있어요. 열어서 보거나 [다시 시작]으로 이어 가요.",
                "sessions": [{**view.session_item(s), "summary": session_summary(s)} for s in rows],
                "empty": None if rows else {"title": "보관한 대화가 없어요", "icon": "archive"}, "actions": [], **found}
    model = chat_plugins.module_model(_info(ctx, m).model)
    return {
        "v": view.VIEW_VERSION,
        "title": f"{m.name}{tf_ui._josa(m.name, '와')} 대화",
        "subtitle": f"읽기만 해요 · {model}",
        "sessions": [view.session_item(s) for s in rows],
        "empty": None if rows else {"title": "열린 대화가 없어요", "icon": "chat"},
        "actions": [{"icon": "archive", "label": "보관함", "do": view.go(view.ARCHIVE_ROUTE, **m.params)}],
        "fab": {"label": "새 대화", "icon": "add", "do": view.go(view.NEW_ROUTE, **m.params)},
        **found,
    }


def new(ctx: UiContext, target: str | None) -> dict:
    """새 대화(그리핀 새 대화 화면 — 칩 없이): 빈 화면 안내 세 줄 · 보내기만 있는 입력창. 예시 질문 버튼은 그리핀에 없는 부품이라 뺀다(UX-184).
    보내면 앱이 POST /api/cc/sessions에 scope·target을 실어 연다(start)."""
    m = resolve(ctx, target)
    model = chat_plugins.module_model(_info(ctx, m).model)
    return {
        "v": view.VIEW_VERSION,
        "title": "새 대화",
        "greeting": {"title": f"{m.name}에게 물어봐요", "icon": "chat",
                     "note": f"일할 때와 같은 규칙·모델({model})로 답해요\n읽기만 해요 · 파일·티켓은 바꾸지 못해요"},
        "composer": {"placeholder": "메시지를 적어요"},
        "start": m.params,
        "topics": [TOPIC],
    }


def start(ctx: UiContext, body: dict) -> dict:
    """POST /api/cc/sessions(scope=tf_module): 그 모듈과 새 대화를 연다 — 첫 질문과 함께 하네스·맥락을 싣는다.
    파일은 받지 않는다(첨부 칸 없음 — 엔진도 거절한다). 같은 cid는 같은 세션(#590, cc_view.start_session과 같다)."""
    m = resolve(ctx, body.get("target"))
    text = str(body.get("text") or "").strip()
    if not text:
        raise UiError("물어볼 내용을 적어 주세요")
    if body.get("files"):
        raise UiError("이 대화는 파일을 받지 않아요")
    extra: dict[str, Any] = {"scope": SCOPE, "target": m.target, **turn(ctx, m, text[:4000])}
    if cid := str(body.get("cid") or ""):
        extra["cid"] = view._command_key(ctx, cid)
    try:
        s = ui._engine(ctx).create_session(0, text, [], **extra)
    except EngineOff:
        raise view.CommandError("세션 엔진이 꺼져 있어요", 503) from None
    except EngineError as e:
        raise view.CommandError(e.detail, 409 if e.code == "command_conflict" else 400) from None
    ctx.invalidate(*scope_topics(SCOPE))
    return {"session": {"id": s["id"]}, **({"again": True} if s.get("again") else {})}
