"""브리핑 구성 쓰기 훅 `/v1/hook/news`(설계 AR-52 4절 "구성 쓰기", 브리핑 ③ PR-6).

노바 브리핑 홈 대화의 도구 `mcp__moonlet_news__update_config`(news_mcp.py)가 부른다. 검사 셋을 다 지나야 쓴다:
  ① 세션이 노바 브리핑 홈 대상(profile.news_allowed — 소속 nova, 대상 정확히 `news`)인가
  ② owner_said가 그 세션의 최근 집주인 메시지 3개 안에 실제로 있는 말인가(지어낸 확인 말은 거절)
  ③ 칸·값이 아래 FIELDS 범위 안인가(모르는 칸·틀린 값이 하나라도 있으면 아무것도 안 바꾼다)
통과하면 config.json을 원자적으로 바꿔 쓰고(임시 파일 → os.replace) config-log.jsonl에 한 줄(시각·세션·owner_said·칸 전후)을 더한다.
회차 작업(서버 news/pipeline)은 시작마다 config.json을 다시 읽어 다음 회차부터 반영한다.
엔진은 서버 코드를 import하지 않는다 — 칸 이름은 서버 news/config.DEFAULT_CONFIG와 같다(test_news_config_tool이 맞댄다).
"""

import copy
import json
import os
import re
import time
from pathlib import Path

from . import profile

RECENT = 3  # owner_said를 찾는 최근 집주인 메시지 수(설계 4절)
PERSPECTIVES = ("kr_econ", "world_econ", "ai", "android", "real_estate")
SOURCE_ID = re.compile(r"[a-z0-9_]{2,40}")
MAX_CHANGES = 20


class Bad(ValueError):
    pass


def _num(v, lo: float, hi: float, integer: bool = False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (integer and not float(v).is_integer()):
        raise Bad(f"{'정수' if integer else '숫자'}여야 한다")
    if not lo <= v <= hi:
        raise Bad(f"{lo:g}~{hi:g} 안이어야 한다")
    return int(v) if integer else float(v)


def _text(v, most: int) -> str:
    if not isinstance(v, str) or not v.strip():
        raise Bad("빈 글이 아니어야 한다")
    if len(v) > most:
        raise Bad(f"{most}자 안이어야 한다")
    return v.strip()


def _url(v) -> str:
    v = _text(v, 500)
    if not re.match(r"https?://[^\s/]+\.[^\s]+$", v):
        raise Bad("http(s) 주소여야 한다")
    return v


def _slots(v) -> list[int]:
    if not isinstance(v, list) or not 1 <= len(v) <= 8:
        raise Bad("1~8개 시각 목록이어야 한다")
    out = sorted({_num(x, 0, 23, integer=True) for x in v})
    if len(out) != len(v):
        raise Bad("같은 시각이 두 번 있다")
    return out


def _topics(v) -> list[str]:
    if not isinstance(v, list) or len(v) > 30:
        raise Bad("30개까지의 글 목록이어야 한다")
    return [_text(x, 100) for x in v]


def _perspective(v) -> str:
    if v not in PERSPECTIVES:
        raise Bad(f"관점은 {'·'.join(PERSPECTIVES)} 중 하나다")
    return v


# 구성 칸(설계 4절 "구성 칸": 출처(관점·주소·신뢰도·켜짐), 관점별 앵커, 기본 가중치, 회차 시각, 제외 주제, 탈락선·관점 상한·전체 상한)
TOP = {
    "slots": _slots,
    "excluded_topics": _topics,
    "min_score": lambda v: _num(v, 0, 10),
    "per_perspective": lambda v: _num(v, 1, 30, integer=True),
    "total": lambda v: _num(v, 1, 100, integer=True),
}
PERSPECTIVE_FIELDS = {"weight": lambda v: _num(v, 0, 3), "anchor": lambda v: _text(v, 1500)}


def _bool(v) -> bool:
    if not isinstance(v, bool):
        raise Bad("true 또는 false여야 한다")
    return v


SOURCE_FIELDS = {"enabled": _bool, "trust": lambda v: _num(v, -0.5, 0.5), "perspective": _perspective, "url": _url}


def _new_source(sid: str, v) -> dict:
    if not isinstance(v, dict) or set(v) - {"name", "perspective", "url", "trust"}:
        raise Bad("새 출처는 {name, perspective, url, trust?}여야 한다")
    return {"id": sid, "name": _text(v.get("name"), 40), "perspective": _perspective(v.get("perspective")),
            "url": _url(v.get("url")), "kind": "rss", "trust": _num(v.get("trust", 0.0), -0.5, 0.5), "enabled": True}


def apply(cfg: dict, changes) -> tuple[dict, list[dict]]:
    """바꾼 새 구성과 바뀐 칸 [{field, before, after}]. 하나라도 틀리면 Bad(아무것도 안 바꾼다)."""
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise Bad(f"changes는 1~{MAX_CHANGES}개의 {{field, value}} 목록이다")
    new = copy.deepcopy(cfg)
    done = []
    for c in changes:
        if not isinstance(c, dict) or "value" not in c:
            raise Bad("changes의 줄마다 field와 value가 있어야 한다")
        field, v = str(c.get("field") or ""), c["value"]
        parts = field.split(".")
        try:
            if len(parts) == 1 and field in TOP:
                before, after = new.get(field), TOP[field](v)
                new[field] = after
            elif len(parts) == 3 and parts[0] == "perspectives" and parts[2] in PERSPECTIVE_FIELDS:
                p = new.get("perspectives", {}).get(parts[1])
                if p is None:
                    raise Bad(f"없는 관점이다(관점: {'·'.join(PERSPECTIVES)})")
                before, after = p.get(parts[2]), PERSPECTIVE_FIELDS[parts[2]](v)
                p[parts[2]] = after
            elif parts[0] == "sources" and len(parts) in (2, 3):
                sources = new.setdefault("sources", [])
                src = next((s for s in sources if s.get("id") == parts[1]), None)
                if len(parts) == 2:
                    if src is not None:
                        raise Bad("이미 있는 출처다 — 칸(sources.<id>.<칸>)을 바꿔라")
                    if not SOURCE_ID.fullmatch(parts[1]):
                        raise Bad("새 출처 id는 영문 소문자·숫자·_ 2~40자다")
                    before, after = None, _new_source(parts[1], v)
                    sources.append(after)
                elif parts[2] in SOURCE_FIELDS:
                    if src is None:
                        raise Bad("없는 출처다")
                    before, after = src.get(parts[2]), SOURCE_FIELDS[parts[2]](v)
                    src[parts[2]] = after
                else:
                    raise Bad("바꿀 수 없는 칸이다")
            else:
                raise Bad("바꿀 수 없는 칸이다")
        except Bad as e:
            raise Bad(f"{field or '(field 없음)'}: {e}") from None
        done.append({"field": field, "before": before, "after": after})
    return new, done


def _norm(s) -> str:
    return " ".join(str(s or "").split())


def said_recently(store, sid: int, said: str, recent: int | None = RECENT) -> bool:
    """owner_said가 그 세션 최근 집주인 메시지 recent개(None이면 전부) 중 하나에 실제로 들어 있나(공백은 하나로 보고 맞댄다).
    한 글자 말("응")은 메시지 전체가 그 말일 때만 — 아무 메시지에나 들어 있는 글자로 확인을 지어내지 못하게.
    spawn·예약이 연 세션의 첫 프롬프트(`user` 줄의 `origin`, #820)는 집주인 원문이 아니라 세지 않는다.
    깨우기 글은 `user` 줄을 만들지 않아 처음부터 들지 않는다."""
    said = _norm(said)
    if not said:
        return False
    owner = [e for e in store.events_of(sid, ("user",)) if not e["data"].get("origin")]
    texts = [_norm(e["data"].get("text")) for e in (owner if recent is None else owner[-recent:])]
    return any(said == t or (len(said) >= 2 and said in t) for t in texts)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def update(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절은 {ok: False, error} — 노바가 그 글을 집주인에게 전한다."""
    engine._live_turn(sid, turn_id)
    s = engine.store.session(sid)
    if not s or not profile.news_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 브리핑 구성을 바꿀 수 없다"}
    if op != "update_config":
        return {"ok": False, "error": "op는 update_config다"}
    said = _norm(args.get("owner_said"))[:500]
    if not said_recently(engine.store, sid, said):
        return {"ok": False, "error": f"owner_said가 이 대화의 최근 집주인 메시지 {RECENT}개 안에 없다 — "
                                      "초안을 보이고 집주인 확인을 받은 뒤, 그 말을 원문 그대로 넣어라"}
    path = engine.cfg.news_dir / "config.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"ok": False, "error": "브리핑 구성 파일이 아직 없다(첫 회차 전) — 집주인에게 알려라"}
    except (OSError, ValueError):
        return {"ok": False, "error": "브리핑 구성 파일을 읽지 못했다 — 집주인에게 알려라"}
    if not isinstance(cfg, dict):
        return {"ok": False, "error": "브리핑 구성 파일 꼴이 틀렸다 — 집주인에게 알려라"}
    try:
        new, done = apply(cfg, args.get("changes"))
    except Bad as e:
        return {"ok": False, "error": f"바꾸지 않았다 — {e}"}
    write_atomic(path, json.dumps(new, ensure_ascii=False, indent=1))
    line = {"at": time.time(), "session": sid, "turn": turn_id, "owner_said": said, "changes": done}
    with (engine.cfg.news_dir / "config-log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return {"ok": True, "changed": done,
            "message": "구성을 바꿨다. 다음 회차부터 반영된다. 무엇이 어떻게 바뀌었는지 집주인에게 짧게 알려라."}
