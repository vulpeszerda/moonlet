"""노바 대화(집주인 지시 LEADER-889, 설계 UX-232) — 메뉴별 AI 도우미의 목록·새 대화·열기·하네스.

메뉴 화면 앱 바 [노바] → 새 대화(늘) → 첫 메시지를 보내면 대화가 생긴다 → 대화 [⋮] → 이전 대화(이 메뉴 노바 대화만) · 새 대화.
  - 화면은 그리핀 것(cc_view 데이터 + 앱 그리핀 부품)을 그대로 쓴다. 칸은 chat_plugins.NOVA_SLOTS만 채운다(tf 모듈 대화와 같다).
  - 세션은 세션 엔진의 nova 소속(target = 메뉴 키, 예 `admin.cc`)이다. 엔진 표 9(`cc_session_scopes`)만 쓴다 — `cc_sessions`는 그대로.
    그리핀 홈·목록·찾기·뱃지·알림에는 섞이지 않는다(엔진 목록 기본 griffin, 이벤트 줄의 scope).
  - 메시지마다 그 메뉴 팩(nova_packs)의 하네스를 다시 싣는다. 그리핀 팩은 엔진 MCP `moonlet_nova`의 읽기 도구 + tf 창구 다섯(LEADER-934).
  - 모델·노력: 새 대화 입력창 모델 칩에서 고른 것(draft — 사람·메뉴마다 6시간 기억)을 첫 메시지에 싣고, 대화에서는 그리핀과 같은
    모델 칩(options)으로 바꾼다. 엔진이 세션 값을 쓴다 — 하네스 모델(nova_packs.MODEL)은 고르지 않았을 때의 기본값이다.
  - 볼 수 있는 사람: 그 메뉴를 볼 수 있는 사람. 그리핀은 집주인만이라 노바(admin.cc)도 집주인만 — 열기·목록·보내기 모두 여기서 막는다.
    기사 토론만 가족도 자기 대화를 연다(LEADER-1177) — 그리핀 대화 길에 들이는 입구 검사는 nova_guest.py.
"""

import json
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import cc_view as view
from . import nova_packs
from .cc import EngineError, EngineOff, scope_topic, session_summary
from .chat_plugins import Harness, scope_of
from .ui.registry import UiContext, UiError
from .ui.screens import cc as ui

SCOPE = nova_packs.NOVA
TOPIC = scope_topic(SCOPE)
PREFILL_MAX = 500  # 새 대화 입력창에 미리 채우는 글(p) 한도


def resolve(ctx: UiContext, target: str | None) -> nova_packs.NovaPack:
    """메뉴 키 → 팩. 그 메뉴를 볼 수 있는 사람만(그리핀 = 집주인).
    기사 토론(`news.article:<기사>:u<사람>`, ② PR-3·4)은 그 사람 본인만 — 가족도 연다(집주인 결정 LEADER-1177, UX-353).
    가족 대화는 tf 도구가 보내기·읽기뿐이고(GUEST_TF_TOOLS), 프롬프트 끝에 '이 사람은 집주인이 아니다'를 붙인다. 다른 팩은 집주인만.
    돌려주는 팩의 menu는 대상 전체, prompt는 그 기사 맥락을 붙인 것이다(메시지마다 다시 만든다)."""
    p = nova_packs.pack(target)
    if p is None:
        raise UiError("노바가 없는 메뉴예요")
    if p.menu == nova_packs.ARTICLE:
        if not nova_packs.guest_target(target, ctx.user.id):
            raise UiError("노바가 없는 메뉴예요")
        found = nova_packs.parse_article(target)
        p = replace(p, menu=str(target), prompt=f"{p.prompt}\n\n{_article_context(ctx, found[0])}")
        if not ctx.user.is_owner:
            p = replace(p, tf_tools=nova_packs.GUEST_TF_TOOLS, share_tools=(), prompt=f"{p.prompt}\n\n{nova_packs.GUEST_PROMPT}")
        return p
    if p.menu == nova_packs.PEOPLE:
        return _people(ctx, p, target)
    if p.menu == nova_packs.NEWS:
        ui._owner_only(ctx)
        if target != nova_packs.NEWS:  # `news:…` 같은 꼴은 받지 않는다 — 대상은 정확히 news(설계 4절, PR-6 쓰기 도구 경계)
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, prompt=f"{p.prompt}\n\n{_news_context(ctx)}")
    if p.menu == nova_packs.CALC:
        # 부동산 계산기(LEADER-1047, UX-302): 집주인만. 대상은 `calc` 또는 `calc:<있는 계산기>` — `calc:x:y` 같은 꼴은 받지 않는다
        from .calc_forms import FORMS
        from .ui.screens import calc as calc_ui
        ui._owner_only(ctx)
        if target == nova_packs.CALC:
            return p
        slug = str(target).removeprefix(f"{nova_packs.CALC}:")
        if not str(target).startswith(f"{nova_packs.CALC}:") or slug not in FORMS:
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, menu=str(target), prompt=f"{p.prompt}\n\n{calc_ui.nova_context(ctx.user.id, slug)}")
    if p.menu == nova_packs.HOME_RE:
        # 우리 집 부동산(LEADER-1434·1435, UX-462): 집주인만(계산기 노바와 같다 — 노바 버튼도 집주인에게만). 대상은 정확히 `home_re`.
        # 맥락은 대장과 마지막 세금 결과(계산기 nova_context와 같은 꼴, 메시지마다 다시)
        from .home_re import store as home_store
        ui._owner_only(ctx)
        if target != nova_packs.HOME_RE:
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, prompt=f"{p.prompt}\n\n{home_store.nova_context(ctx.session, ctx.user.id)}")
    if p.menu == nova_packs.COOKING:
        # 요리(LEADER-1358, UX-432): 집주인만(요리 메뉴가 가족에게 켜져 있어도). 대상은 `cooking` 또는 `cooking:<있는 레시피 번호>` —
        # 레시피에서 연 대화는 프롬프트에 그 레시피 번호·이름을 붙인다(계산기 `calc:<slug>`처럼)
        from . import cooking
        ui._owner_only(ctx)
        n = nova_packs.parse_cooking(target)
        if n is False:
            raise UiError("노바가 없는 메뉴예요")
        if n is None:
            return p
        rec = cooking.ready_recipe(ctx.session, n)
        if rec is None:
            raise UiError("지워졌거나 아직 정리 중인 레시피예요")
        return replace(p, menu=str(target), prompt=f"{p.prompt}\n\n## 이 대화의 레시피(서버가 넣는다)\n집주인은 레시피 화면에서 이 대화를 열었다. "
                                                   f"'이 레시피'는 id {rec.id} 「{rec.data['name']}」이다 — read_recipe(id={rec.id})로 읽는다.")
    if p.menu == nova_packs.TF:
        # tf(LEADER-1478, UX-484): 집주인만(접근을 받은 가족도 안 연다). 대상은 `tf` 또는 `tf:<인스턴스>`.
        # 프롬프트에 이 대화에서 고를 수 있는 루트 인스턴스와 기본값을 붙인다(메시지마다 다시)
        ui._owner_only(ctx)
        name = nova_packs.parse_tf(target)
        if name is False:
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, menu=str(target), prompt=f"{p.prompt}\n\n{_tf_context(ctx, name)}")
    if p.menu == nova_packs.STOCK:
        # 주식(LEADER-1141, UX-334): 집주인만(도구가 집주인 계좌를 본다). 대상은 `stock` 또는 `stock:<종목 코드>`.
        # 맥락(장·보유 — 토스 조회)은 여기서 붙이지 않는다 — 새 대화·목록 화면도 resolve를 부른다. 보낼 때만 _prompted가 붙인다
        ui._owner_only(ctx)
        if _stock_code(target) is False:
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, menu=str(target))
    if p is nova_packs.RP_HOME:
        # 롤플레이 홈(LEADER-1229, UX-375): 집주인만(세션 팩과 같다). 대상은 정확히 `rp`(pack이 가른다), 맥락 줄은 `롤플레이`
        ui._owner_only(ctx)
        return p
    if p.menu == nova_packs.RP:
        # 롤플레이(LEADER-1210, UX-366): 집주인만(그리핀과 같다). 대상은 `rp:<롤플레이 레포의 열린 그리핀 세션 번호>`만.
        # 앱 바 아래 줄(label)은 `롤플레이 · <그 세션 제목>` — 이전 대화 목록·새 대화도 같은 줄
        ui._owner_only(ctx)
        n = _rp_number(target)
        if n is None:
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, menu=str(target), label=nova_packs.rp_place(n, rp_session(ctx, n)))
    if p.menu in nova_packs.PLACE_KINDS:
        # 파일·서재(LEADER-1293, UX-397): 집주인만(두 메뉴가 집주인 메뉴). 대상은 첫 화면 이름 또는 `<메뉴>:<종류>:<기기>:<경로>`(200자까지)
        ui._owner_only(ctx)
        if not nova_packs.place_target_ok(target):
            raise UiError("노바가 없는 메뉴예요")
        return replace(p, menu=str(target), label=nova_packs.files_place(str(target), _device_name(ctx, target)))
    if p.menu == view.LIST_ROUTE:
        ui._owner_only(ctx)
    return p


def _people(ctx: UiContext, p: nova_packs.NovaPack, target: str | None) -> nova_packs.NovaPack:
    """생일·기념일(LEADER-1344, UP-397 ②): 그 메뉴가 켜진 사람이 자기 목록 대화(`people:u<자기>`·`people:u<자기>:<자기 카드>`)만.
    카드에서 연 대화는 앱 바 아래 줄이 `생일·기념일 · <이름>`이고 프롬프트에 그 사람 정보를 붙인다.
    가족 대화는 기사 토론과 같이 tf 보내기·읽기만, 파일 보내기 없음, '이 사람은 집주인이 아니다'를 붙인다."""
    from .people import dates as people_dates
    from .people import store as people_store
    found = nova_packs.parse_people(target)
    if found is None or found[0] != ctx.user.id or not ctx.can(nova_packs.PEOPLE):
        raise UiError("노바가 없는 메뉴예요")
    p = replace(p, menu=str(target))
    if found[1] is not None:
        who = people_store.person(ctx.session, ctx.user.id, found[1])
        if who is None:
            raise UiError("없는 사람이에요")
        rows = people_store.rows_by_person(ctx.session, ctx.user.id).get(who.id, [])
        info = json.dumps(people_store.person_out(who, rows, people_dates.today_kst()), ensure_ascii=False)
        p = replace(p, label=f"{nova_packs.PEOPLE_LABEL} · {who.name}",
                    prompt=f"{p.prompt}\n\n## 이 대화의 사람 카드(서버가 넣는다 — 고칠 때 이 id를 쓴다)\n{info}")
    if not ctx.user.is_owner:
        p = replace(p, tf_tools=nova_packs.GUEST_TF_TOOLS, share_tools=(), prompt=f"{p.prompt}\n\n{nova_packs.GUEST_PROMPT}")
    return p


def attaches(p: nova_packs.NovaPack) -> bool:
    """사진·파일을 붙일 수 있는 노바: tf 메뉴 노바만(LEADER-1478, UX-484 — 옛 tf/send 첨부를 옮김)."""
    return nova_packs.pack(p.menu) is nova_packs.PACKS[nova_packs.TF]


def _tf_context(ctx: UiContext, name: str | None) -> str:
    """tf 노바 맥락(UX-484): 이 맥의 루트 tf 인스턴스 이름과 이 대화의 기본 보낼 곳. 목록에서 연 대화는 엔진 기본(instance 비움)."""
    from . import tf
    roots = sorted({n.instance for n in tf.load_nodes(ctx.app.state.settings) if n.is_root})
    engine_default = ctx.app.state.settings.cc_tf_node.split(":", 1)[0]
    head = "## 이 대화의 tf(서버가 넣는다)\n"
    have = f"보낼 수 있는 인스턴스: {', '.join(roots) if roots else '(못 읽음)'}\n"
    if name is None:
        return head + have + f"기본 보낼 곳: {engine_default}(tf 목록 화면에서 연 대화 — send·inbox의 instance는 비운다)"
    return head + have + f"기본 보낼 곳: {name}(집주인이 {name} tf 화면에서 연 대화 — send·inbox에 instance=\"{name}\")"


def _device_name(ctx: UiContext, target: str | None) -> str | None:
    """파일 대상의 기기 이름 — 파일 첫 화면 카드와 같은 이름(맥미니 · 이 휴대폰/이 PC · 연결된 PC 이름). 모르면 None."""
    found = nova_packs.parse_place(target)
    if found is None or found[0] != nova_packs.FILES:
        return None
    device, path = found[2], found[3]
    if device == "server":
        return "맥미니"
    if device == "local":  # 이 기기(서버를 거치지 않는 앱 안 파일): Android 저장소 경로면 이 휴대폰
        return "이 휴대폰" if path.startswith(("/storage/", "/sdcard")) else "이 PC"
    try:
        hit = next((d for d in ctx.app.state.rc.devices() if d["id"] == device), None)
    except AttributeError:
        hit = None
    return (hit.get("host") or f"기기 {device[:8]}") if hit else None


def _screen_context(p: nova_packs.NovaPack, raw: Any) -> str:
    """파일·서재 새 대화에 앱이 넘긴 '보던 화면' 글 → 엔진 context(첫 질문 앞, 대화 줄에는 안 보임). 다른 팩·빈 글은 ""."""
    text = str(raw or "").strip()
    if not text or nova_packs.pack(p.menu) not in (nova_packs.PACKS[nova_packs.FILES], nova_packs.PACKS[nova_packs.LIBRARY]):
        return ""
    return f"## 보던 화면(노바를 연 때 — 앱이 넘긴 것)\n{text[:nova_packs.CONTEXT_MAX]}"


def _rp_number(target: str | None) -> int | None:
    """`rp:<번호>` → 번호, 꼴이 틀리면 None(엔진 profile.rp_allowed와 같은 꼴)."""
    n = str(target or "").removeprefix(f"{nova_packs.RP}:")
    ok = str(target or "").startswith(f"{nova_packs.RP}:") and n.isdigit() and n.isascii()
    return int(n) if ok else None


def rp_session(ctx: UiContext, n: int) -> str | None:
    """롤플레이 세션 n의 제목. 롤플레이 레포의 열린 그리핀 세션이 아니면 UiError. 엔진이 꺼져 있으면 제목 없이(None) —
    보내기는 엔진 훅(rpdesk)이 다시 본다."""
    try:
        s = ui._engine(ctx).session(n)["session"]
    except EngineOff:
        return None
    except EngineError:
        raise UiError("없는 롤플레이예요") from None
    if view.nova_of(s) != f"{nova_packs.RP}:{n}":
        raise UiError("롤플레이 세션이 아니에요")
    return s.get("title")


_RP_TITLES: dict[int, tuple[float, str | None]] = {}  # 롤플레이 세션 번호 → (읽은 때, 제목) — 노바 대화 화면마다 엔진을 또 부르지 않게


def placed(ctx: UiContext, s: dict) -> dict:
    """노바 롤플레이 대화(`rp:<번호>`)면 앱 바 아래 줄 글(nova_place)을 붙인 세션 — 다른 세션은 그대로(UX-366).
    세션이 보관됐거나 엔진에 못 닿으면 `롤플레이 #<번호>`."""
    if scope_of(s) != SCOPE:
        return s
    target = s.get("target") or s.get("scope_target")
    if (p := nova_packs.pack(target)) is not None and p.menu in nova_packs.PLACE_KINDS:  # 파일·서재: `파일 · <기기> · <폴더>`(UX-397)
        return {**s, "nova_place": nova_packs.files_place(str(target), _device_name(ctx, target))}
    if (n := _rp_number(target)) is None:
        return s
    hit = _RP_TITLES.get(n)
    if hit is None or time.time() - hit[0] > 60:
        try:
            title = (ui._engine(ctx).session(n)["session"] or {}).get("title")
        except (EngineOff, EngineError):
            title = None
        hit = _RP_TITLES[n] = (time.time(), title)
    return {**s, "nova_place": nova_packs.rp_place(n, hit[1])}


def _stock_code(target: str | None) -> str | None | bool:
    """주식 대상의 종목 코드: `stock` → None, `stock:<코드>` → 코드, 꼴이 틀리면 False."""
    from .stock.service import _SYMBOL
    t = str(target or "")
    if t == nova_packs.STOCK:
        return None
    code = t.removeprefix(f"{nova_packs.STOCK}:")
    return code if t.startswith(f"{nova_packs.STOCK}:") and _SYMBOL.fullmatch(code) else False


def _prompted(ctx: UiContext, p: nova_packs.NovaPack) -> nova_packs.NovaPack:
    """보낼 때만 붙이는 맥락(토스를 부른다): 주식 팩 = 지금 장 · 내 보유 요약 · 기다리는 초안 · (종목에서 열었으면) 그 종목 시세·내 보유."""
    if nova_packs.pack(p.menu) is not nova_packs.PACKS[nova_packs.STOCK]:
        return p
    from .ui.screens import stock_nova
    code = _stock_code(p.menu)
    return replace(p, prompt=f"{p.prompt}\n\n{stock_nova.context(ctx.app.state.stock, ctx.user.id, code or None)}")


def _news_cfg(ctx: UiContext) -> dict:
    from .news.config import config_path, load_config
    return load_config(config_path(ctx.app.state.settings))


def _article_context(ctx: UiContext, issue_id: int) -> str:
    """기사 토론 맥락(설계 4절 — 서버가 프롬프트에 넣는다): 이 기사(대표 기사 본문) + 같은 이슈 다른 기사 본문(최대 6개, 각 6천 자, ③ PR-5)."""
    from .news import feed as news_feed
    a = news_feed.article(ctx.app.state.db, _news_cfg(ctx), issue_id)
    if a is None:
        raise UiError("없는 기사예요")
    lines = ["## 기사", f"- 제목: {a['title']}"]
    if a["original_title"] and a["original_title"] != a["title"]:
        lines.append(f"- 원제: {a['original_title']}")
    lines += [f"- 출처: {a['source'] or ''}", f"- 주소: {a['url'] or ''}"]
    for label, key in (("요약", "summary"), ("왜 중요한가", "why"), ("바뀐 점", "changed")):
        if a.get(key):
            lines.append(f"- {label}: {a[key]}")
    if a["body"]:
        lines += ["", "### 본문(앞부분)", a["body"]]
    if a["others"]:
        lines += ["", "## 같은 소식의 다른 기사"]
        for i, o in enumerate(a["others"], 1):
            lines += ["", f"### {i}. {o['source']} — {o['title']}", f"- 주소: {o['url']}", o["body"]]
    return "\n".join(lines)


def _news_context(ctx: UiContext) -> str:
    """브리핑 구성 상의 맥락(설계 4절 — 서버가 프롬프트에 넣는다): 지금 구성(config.json) · 최근 3회차 요약 · 피드백 집계.
    2만 토큰을 넘게 되면 읽기 도구로 옮긴다(설계 4절) — 지금은 구성 약 1만 자."""
    import json
    from .news import feed as news_feed
    db = ctx.app.state.db

    def dump(v) -> str:
        return json.dumps(v, ensure_ascii=False, default=str)
    runs = news_feed.run_summaries(db, 3)
    return "\n".join([
        "## 지금 구성(config.json)", dump(_news_cfg(ctx)), "",
        "## 최근 회차(최근 순, 3회차) — perspectives: articles 받은 기사 · dropped_articles 묶지 못해 빠진 기사 · "
        "new_issues 찾은 새 이슈 · passed 탈락선 통과 이슈 · kept 관점 상한 안에 남은 이슈(새 소식 → 업데이트 → 나머지 순, 그 안에서 점수순) · "
        "shown 회차에 실린 수 · new_shown 그중 처음 실린 새 소식. "
        "ai: 단계(cluster 묶기·점수 · rank 순위 · write 카드 글 · translate 번역)마다 쓴 에이전트·모델·노력(빈 글 = 기본, null = 안 적은 옛 회차) · "
        "ai_cost_usd OpenRouter 요금",
        *([dump(r) for r in runs] or ["(아직 끝난 회차가 없어요)"]), "",
        "## 피드백 집계(모든 사람, 지금까지) — 관점별 ♡ liked · 관심 없음 hidden · 지나침 skipped · 읽음 read, 출처 덜 보기 muted_sources(출처 → 사람 수)",
        dump(news_feed.feedback_summary(db)),
    ])


def params(p: nova_packs.NovaPack) -> dict[str, str]:
    return {"scope": SCOPE, "target": p.menu}


def workdir() -> Path:
    """노바 대화의 실행 위치 — 파일 도구가 없어 쓰지 않지만 엔진이 있는 폴더를 요구한다(배포 클론·운영 데이터 밖)."""
    d = Path(tempfile.gettempdir()) / "moonlet-nova"
    d.mkdir(exist_ok=True)
    return d


def harness(p: nova_packs.NovaPack, ctx: UiContext | None = None) -> dict:
    """엔진 하네스. 가족 대화면 보낸 사람(이름·번호·메뉴)을 싣는다 — 엔진이 tf 티켓 경유·스레드 노트에 남긴다(UX-353).
    이름은 표시 이름만(없으면 '사용자 N') — 메일 주소는 tf에 싣지 않는다."""
    out = Harness(prompt=p.prompt, backend=nova_packs.BACKEND, model=nova_packs.MODEL, cwd=workdir(), tools=p.tools).payload()
    if ctx is not None and not ctx.user.is_owner:
        name = " ".join(str(ctx.user.display_name or "").split())[:40] or f"사용자 {ctx.user.id}"
        menu = nova_packs.PEOPLE_LABEL if nova_packs.parse_people(p.menu) else nova_packs.GUEST_MENU
        out["sender"] = {"id": ctx.user.id, "name": name, "menu": menu}
    return out


# 새 대화 모델 칩에서 고르고 아직 보내지 않은 것(사람, 메뉴) → {"model", "effort", "at"}. 그리핀 새 대화 draft와 같은 6시간
_DRAFTS: dict[tuple[int, str], dict] = {}


def draft(ctx: UiContext, p: nova_packs.NovaPack) -> dict:
    key = (ctx.user.id, p.menu)
    d = _DRAFTS.get(key)
    if d is None or time.time() - d["at"] > ui.DRAFT_TTL:
        d = _DRAFTS[key] = {"b": nova_packs.BACKEND, "model": nova_packs.MODEL, "effort": "", "at": time.time()}
    return d


def set_draft(ctx: UiContext) -> list:
    """새 대화 칩에서 고른 것: 에이전트(chips backend)·model·effort(SDUI admin.cc/new draft — 소속 nova면 그리핀 set_draft가 여기로 넘긴다).
    에이전트를 바꾸면 모델·노력은 그 에이전트 기본으로(그리핀 새 세션과 같다)."""
    d = draft(ctx, resolve(ctx, ctx.params.get("target")))
    backend = ctx.text("backend")
    if backend and backend in nova_packs.BACKENDS and backend != d["b"]:
        d.update(b=backend, model=nova_packs.default_model(backend), effort="")
    for k in ("model", "effort"):
        if ctx.arg(k) is not None:
            d[k] = str(ctx.arg(k))
    d["at"] = time.time()
    return [ui.reload()]


def agents(ctx: UiContext) -> list[dict]:
    """노바가 고를 수 있는 에이전트 중 엔진에 있는 것(엔진 표 순서가 아니라 nova_packs.BACKENDS 순서). 엔진이 꺼졌으면 Claude만."""
    try:
        have = {b["name"]: b for b in ui._backends(ctx)}
    except EngineOff:
        have = {}
    return [have[n] for n in nova_packs.BACKENDS if n in have] or [ui.CLAUDE_BACKEND]


def _model_tool(d: dict, rows: list[dict]) -> dict | None:
    b = next((x for x in rows if x["name"] == d["b"]), ui.CLAUDE_BACKEND)
    return view.model_sheet_data(d, nova_packs.choices(ui.model_choices(b), b["name"]), note=view.NEW_MODEL_NOTE, act="draft")


def harness_for(ctx: UiContext, s: dict, question: str) -> dict[str, Any]:
    """대화 화면 [보내기](SDUI admin.cc/session send) — 그 세션 메뉴 팩의 이번 질문 하네스(권한도 여기서 다시 본다)."""
    return {"harness": harness(_prompted(ctx, resolve(ctx, s.get("target"))), ctx)}


def _off(title: str) -> dict:
    return {"v": view.VIEW_VERSION, "off": True, "title": title, "topics": [TOPIC], "refresh": ui.RECONNECT_REFRESH}


def sessions(ctx: UiContext, target: str | None, archive: bool = False, q: str = "") -> dict:
    """이전 대화(그 메뉴의 노바 대화만 — 그리핀 세션 목록과 같은 꼴) 또는 보관함.
    앱 바: '이전 대화' / '노바 · <메뉴>' · 보관함 입구만 · [+ 새 대화]."""
    p = resolve(ctx, target)
    engine = ui._engine(ctx)
    try:
        rows = engine.sessions("closed" if archive else "open", ui.ARCHIVE_LIMIT, scope=SCOPE, target=p.menu)
        q = q.strip()[:200]
        hits = (engine.search(q, [s["id"] for s in rows]) or {}) if q and rows else {}
    except EngineOff:
        return _off("보관함" if archive else "이전 대화")
    except EngineError as e:
        raise UiError(e.detail) from None
    found = {**({"q": q, "hits": {str(k): v for k, v in hits.items()}} if q else {}), "topics": [TOPIC]}
    if archive:
        return {"v": view.VIEW_VERSION, "title": "보관함", "intro": "보관한 노바 대화예요. 열어서 보거나 [다시 시작]으로 이어 가요.",
                "sessions": [{**view.session_item(s), "summary": session_summary(s)} for s in rows],
                "empty": None if rows else {"title": "보관한 대화가 없어요", "icon": "archive"}, "actions": [], **found}
    return {
        "v": view.VIEW_VERSION,
        "title": "이전 대화",
        "subtitle": f"{nova_packs.TITLE} · {p.label}",
        "sessions": [view.session_item(s) for s in rows],
        "empty": None if rows else {"title": "노바와 나눈 대화가 없어요", "icon": "chat"},
        "actions": [{"icon": "archive", "label": "보관함", "do": view.go(view.ARCHIVE_ROUTE, **params(p))}],
        "fab": {"label": "새 대화", "icon": "add", "do": view.go(view.NEW_ROUTE, **params(p))},
        **found,
    }


def new(ctx: UiContext, target: str | None) -> dict:
    """새 대화(늘 — 버튼을 누를 때마다): 빈 화면 안내 · 입력창(보내기 + 아랫줄 모델 칩). 대화는 첫 메시지를 보낼 때 생긴다(start) —
    버튼만 눌렀다 나가면 빈 대화가 쌓이지 않는다(Leader 결정). 예시 질문 칩은 그리핀 새 대화에 없는 부품이라 뺀다(UX-232 '없으면 빼도 됨').
    에이전트 칩(agents)은 노바에 허락된 백엔드 중 엔진에 있는 것이 둘 이상일 때만(UX-251 — 그리핀 새 세션 칩 그대로, #733).
    고르면 draft로 아랫줄 모델 칩이 그 에이전트 것으로 바뀐다."""
    p = resolve(ctx, target)
    d = draft(ctx, p)
    rows = agents(ctx)
    if d["b"] not in {b["name"] for b in rows}:  # 고른 에이전트가 엔진에서 빠졌으면 첫 것으로
        d.update(b=rows[0]["name"], model=nova_packs.default_model(rows[0]["name"]), effort="")
    return {
        "v": view.VIEW_VERSION,
        "title": nova_packs.TITLE,
        "subtitle": p.label,  # = nova_packs.place(대상) — 롤플레이는 resolve가 `롤플레이 · <세션 제목>`으로 채운다
        "glyph": "nova",
        "agents": view._choices((b["name"], b["label"]) for b in rows) if len(rows) > 1 else [],
        "agent": d["b"],
        "draft": True,
        "greeting": {"title": "노바에게 물어봐요", "icon": "chat", "note": nova_packs.greeting(p)},
        # p: 입력창에 미리 채울 첫 질문(보내기는 집주인이 누른다) — 만화 뷰어 열기 실패의 [노바에게 묻기](LEADER-1360, UX-433 ①')
        "composer": {"placeholder": "메시지를 적어요", "tools": [t for t in (_model_tool(d, rows),) if t] or None,
                     # tf 노바만 사진·파일 붙이기(UX-484 — 그리핀 새 대화 composer.attach와 같은 꼴)
                     **({"attach": {"max": ui.MAX_FILES, "chunk": ui.CHUNK_BYTES}} if attaches(p) else {}),
                     **({"value": str(ctx.params["p"])[:PREFILL_MAX]} if ctx.params.get("p") else {})},
        "start": params(p),
        # 앱 바 [⋮] — 보내기 전에도 지난 대화로(LEADER-952 · UX-253). 이미 새 대화 화면이라 '새 대화' 줄은 뺀다.
        "menu": [m for m in nova_packs.menu({"target": p.menu}) if m["icon"] == "history"],
        "topics": [TOPIC],
    }


def start(ctx: UiContext, body: dict) -> dict:
    """POST /api/cc/sessions(scope=nova): 첫 질문과 함께 그 메뉴 노바 대화를 연다. 파일은 받지 않는다. 같은 cid는 같은 세션(#590)."""
    p = resolve(ctx, body.get("target"))
    text = str(body.get("text") or "").strip()
    if not text:
        raise UiError("물어볼 내용을 적어 주세요")
    files = body.get("files") or []
    if files and (not attaches(p) or not isinstance(files, list)):  # 첨부는 tf 노바만(UX-484 — 엔진도 같은 대상만 받는다)
        raise UiError("이 대화는 파일을 받지 않아요")
    d = draft(ctx, p)  # 몸통에 에이전트·모델·노력이 있으면 그것(앱 상태), 없으면 새 대화 칩에서 고른 것
    backend = str(body.get("backend") or d["b"] or nova_packs.BACKEND)
    if backend not in nova_packs.BACKENDS:
        raise UiError("노바가 고를 수 없는 에이전트예요")
    same = backend == d["b"]  # draft 모델·노력은 그 draft 에이전트의 것 — 다른 에이전트로 보내면 기본으로
    model = str(body.get("model") or (d["model"] if same else "") or nova_packs.default_model(backend))
    effort = str(body.get("effort") or (d["effort"] if same else "") or "")
    extra: dict[str, Any] = {"scope": SCOPE, "target": p.menu, "harness": harness(_prompted(ctx, p), ctx), "backend": backend,
                             **({"model": model} if model else {}), **({"effort": effort} if effort else {})}
    if seen := _screen_context(p, body.get("context")):
        extra["context"] = seen
    if body.get("auto"):  # 앱이 대신 보낸 첫 말(주간 정리안 "이번 주 정리안 보여 줘") — 대화 줄에는 보이되 집주인 확인 말이 아니다
        extra["origin"] = "auto"
    if cid := str(body.get("cid") or ""):
        extra["cid"] = view._command_key(ctx, cid)
    try:
        s = ui._engine(ctx).create_session(0, text, [str(f) for f in files], **extra)
    except EngineOff:
        raise view.CommandError("세션 엔진이 꺼져 있어요", 503) from None
    except EngineError as e:
        raise view.CommandError(e.detail, 409 if e.code == "command_conflict" else 400) from None
    _DRAFTS.pop((ctx.user.id, p.menu), None)  # 보냈으니 고른 것은 잊는다(그리핀 start와 같다)
    ctx.invalidate(scope_topic(SCOPE))
    return {"session": {"id": s["id"]}, **({"again": True} if s.get("again") else {})}
