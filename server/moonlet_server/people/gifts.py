"""선물 후보 3개 + 메시지 초안 — AI 한 번(명세 DV-13627 7절, Claude 구독 UP-284, 도구 없음).

입력은 그 사람 정보·예산·말투 예시(집주인이 노바에 붙여 넣은 보낸 메시지, UP-397 ④)뿐이다. 그리핀 대화는 읽지 않는다.
상품명·가격을 지어내지 않고 '종류 + 가격대 + 고른 까닭'만 받는다. 예산이 없으면 가격대를 섞어 3개(UP-397 ⑤).
D-14에 한 번 만들고 D-3은 그것을 그대로 쓴다. [다시 쓰기]·[지금 만들기]를 누를 때만 한 번 더.
"""

import json
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from ..models import utcnow
from . import dates as dt
from . import store
from .models import PeopleTone

log = logging.getLogger(__name__)

Ask = Callable[[str, str], Any]  # (system, prompt) → 답 JSON
AI_TIMEOUT = 180.0
TONE_SAMPLES = 8  # 프롬프트에 넣는 말투 예시 수(같은 관계 먼저)

SYSTEM = """너는 Moonlet 앱 '생일·기념일' 메뉴의 도우미다. 아래 '사람'의 다가오는 날에 맞춰 선물 후보 3개와 메시지 초안 하나를 만든다.
JSON 하나만 답한다(다른 말 없이):
{"gifts": [{"kind": "선물 종류", "price_range": "가격대", "why": "고른 까닭"}, …3개], "draft": "메시지 초안"}

지킬 것:
- kind는 상품명·브랜드가 아니라 선물 종류다(예: "등산용 경량 패딩 조끼", "전통주 선물 세트"). 있는 상품인 척 이름·가격을 지어내지 마라.
- price_range는 "7~10만원" 꼴. 예산이 있으면 셋 다 예산 안에서. 예산이 없으면 낮은·중간·높은 가격대를 하나씩 섞는다.
- why는 고른 까닭 한 줄(20자 안팎)이고 끝에 근거를 괄호로 단다(예: "주말 등산(취향)", "올해 10주년(기념일)").
  근거는 '사람'에 적힌 취향·관계·메모에서 찾는다. '몇 번째'를 까닭으로 쓰는 것은 기념일 주년(10주년 등)일 때만.
- draft는 이 앱 사용자가 그 사람에게 보낼 메시지 글이다. 2~4문장. 따옴표·설명·서명 없이 글만.
  '말투 예시'가 있으면 그 말투(존댓말/반말, 호칭, 이모티콘, 문장 길이, 맺음말)를 따른다. 없으면 관계에 맞는 자연스러운 한국어.
  생일 초안에는 나이·'몇 번째 생일'을 쓰지 않는다(기념일 주년은 써도 된다). 어떤 선물을 고를지 모르니 선물 이야기도 쓰지 않는다.
  번역투(추상명사 주어, '~하는 것은 ~이다', '~한 마음이 크다')를 쓰지 않는다. '사람'에 없는 사실(추억·사건)을 지어내지 마라."""


def claude(settings, model: str) -> Ask:
    """집주인 Claude 구독으로 도구 없는 한 번(브리핑 회차·주식 위임과 같은 호출)."""
    from ..news.ai import ClaudeCli
    cli = ClaudeCli(settings.claude_bin, settings.claude_config_dir, timeout=AI_TIMEOUT, token_file=settings.claude_token_file)

    def ask(system: str, prompt: str) -> Any:
        out = cli.ask("people", model, system, prompt)
        st = cli.tally.stages.get("people") or {}
        log.info("people: 선물·초안 한 번 토큰 입력 %s·출력 %s · %sms", st.get("input_tokens"), st.get("output_tokens"), st.get("ms"))
        cli.tally.stages.clear()
        return out

    return ask


class GiftError(Exception):
    pass


def prompt(o: store.Occ, tones: list[PeopleTone]) -> str:
    p, r = o.person, o.row
    rel = (p.relation or "").strip()
    picked = sorted(tones, key=lambda t: (0 if rel and t.relation == rel else 1, -t.id))[:TONE_SAMPLES]
    day = {"제목": o.title, "양력": dt.ymd(o.when), "남은 날": o.days}
    if r.calendar == dt.LUNAR:
        day["음력"] = store.date_long(r)
    if n := dt.nth(r.kind, r.label, r.year, o.year):
        day["몇 번째"] = n
    who = {"이름": p.name, "관계": rel or "(모름)", "좋아하는 것": p.likes or "(모름)",
           "예산": store.budget_text(p.budget_won) or "(없음 — 가격대를 섞어서)", "메모": p.memo or "(없음)", "날": day}
    return json.dumps({"사람": who, "말투 예시": [t.text for t in picked] or "(없음)"}, ensure_ascii=False, indent=1)


def parse(answer: Any) -> tuple[list[dict[str, str]], str]:
    a = answer if isinstance(answer, dict) else {}
    raw, draft = a.get("gifts"), a.get("draft")
    if not isinstance(raw, list) or len(raw) < 3 or not isinstance(draft, str) or not draft.strip():
        raise GiftError("AI 답의 꼴이 틀림")
    gifts = []
    for g in raw[:3]:
        if not isinstance(g, dict) or not all(isinstance(g.get(k), str) and g[k].strip() for k in ("kind", "price_range", "why")):
            raise GiftError("AI 답의 선물 칸이 틀림")
        gifts.append({"kind": " ".join(g["kind"].split())[:60], "price_range": " ".join(g["price_range"].split())[:30],
                      "why": " ".join(g["why"].split())[:80]})
    return gifts, draft.strip()[:1000]


def make(s: Session, uid: int, o: store.Occ, ask: Ask | None, draft_only: bool = False) -> None:
    """선물·초안을 AI 한 번으로 만들어 그해 기록에 넣는다(draft_only면 초안만 바꾼다). 실패하면 GiftError — 기록은 그대로.
    AI를 부르는 동안 DB 쓰기를 쥐지 않게 먼저 commit한 뒤 부른다."""
    if ask is None:
        raise GiftError("AI가 설정되지 않음")
    text = prompt(o, store.tones(s, uid))
    s.commit()
    try:
        gifts, draft = parse(ask(SYSTEM, text))
    except GiftError:
        raise
    except Exception as e:  # 한도·시간 초과·JSON 아님
        raise GiftError(f"AI 실패 {type(e).__name__}: {str(e)[:300]}") from None  # 로그에만(화면은 짧은 안내)
    rem = store.reminder(s, o)
    if not draft_only or not rem.gifts:
        rem.gifts = gifts
    rem.draft = draft
    rem.made_at = utcnow()
    s.commit()
