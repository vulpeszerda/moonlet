"""[다시 받기](LEADER-641): 마지막 답을 같은 질문으로 다시 받는다. 순수 함수 — 엔진과 화면이 함께 쓴다.

어디서 다시 이을지는 backend의 `regen`이 정한다(LEADER-642 — 흐름·화면은 하나, 다시 요청하는 방법만 backend마다):
- claude: headless `claude -p`에는 재생성이 없어, 마지막 질문 바로 앞 답에서 대화를 갈라(fork) 같은 질문을 다시 보낸다:
  `--resume <세션> --resume-session-at <그 답의 uuid> --fork-session`. 갈라 낸 대화는 새 session ID를 받고 다음 턴부터 그 ID로 잇는다.
  앞 답이 없으면(첫 턴) 새 대화로 같은 질문을 보낸다.
- grok·Codex·Kimi Code·OpenCode: CLI에 "그 답 시점에서 잇기"가 없어, 새 대화에 그 앞까지의 대화 글을 맥락으로 붙여 보낸다.
- OpenRouter: 대화 기록이 엔진 파일이라 끝의 질문·답 한 쌍을 빼고 다시 보낸다.
- bash: 명령을 다시 돌리는 것이라 없다.

대화 기록은 지우지 않는다. 엔진이 `regen` 표지 이벤트({"after": 마지막 질문 seq})를 남기면, 화면은 그 질문 뒤부터 표지까지의
옛 답을 빼고 그린다(`shown`) — 질문 말풍선은 그대로, 그 아래 새 답.

내 말 [✎ 수정](LEADER-1228, `plan_edit`)도 같은 길이다: 표지의 after를 고른 내 말 바로 앞으로 두어 그 말부터 뒤 대화를 가리고,
backend `regen`이 같은 방법으로 그 말 앞 답 시점에서 잇게 한 뒤 고친 말을 새 내 말로 보낸다.
"""


def shown(events: list[dict]) -> list[dict]:
    """[다시 받기]로 바뀐 옛 답과 표지를 뺀 이벤트(seq 오름차순). 표지의 after < seq < 표지 seq가 옛 답이다."""
    cuts = [(e["data"].get("after"), e.get("seq")) for e in events if e.get("kind") == "regen" and e.get("data")]
    if not cuts:
        return events
    return [e for e in events if e.get("kind") != "regen"
            and not any(a is not None and m is not None and a < (e.get("seq") or 0) < m for a, m in cuts)]


def plan(events: list[dict], fork: bool = True) -> dict | None:
    """마지막 질문을 다시 보낼 계획. events: 한 세션의 user·text·turn_end·regen 이벤트(seq 오름차순, 다른 종류가 섞여도 된다).
    → {"after": 마지막 질문 seq, "first": 다시 보낼 첫 질문 seq, "at": 갈라 낼 앞 답 uuid, "session": 그 답이 있는 claude 대화 ID,
    "messages": [질문 data …], "answered": 마지막 질문에 보이는 답이 있나}.
    at이 None이면 첫 턴이라 새 대화로. 갈라 낼 대화는 그 답을 낸 대화다 — 한 번 갈라 낸 뒤 또 누르면 앞 답은 옛 대화에 있다.
    fork: 앞 답의 uuid로 갈라 내는 backend(claude)인가 — 아니면 uuid를 보지 않는다(at·session은 None).
    답 없이 끝난 턴(오류 — 다시 받기가 실패한 것도, LEADER-657)도 다시 받는다. 기준점은 늘 그 질문 앞 답이라 실패한 시도는 끼어들지 않는다.
    None = 다시 받을 수 없다(질문이 없음, 그 뒤 답도 턴 끝도 아직 없음, 갈라 내야 하는데 앞 답의 uuid가 없는 옛 기록)."""
    seen = shown(events)
    # `! 명령`(LEADER-740)은 에이전트에게 간 질문이 아니라 다시 보내지 않는다
    ev = [e for e in seen if e.get("kind") == "text" or (e.get("kind") == "user" and not (e.get("data") or {}).get("shell"))]
    last = max((i for i, e in enumerate(ev) if e["kind"] == "user"), default=None)
    if last is None:
        return None
    answered = last < len(ev) - 1
    if not answered and not any(e.get("kind") == "turn_end" and (e.get("seq") or 0) > ev[last]["seq"] for e in seen):
        return None  # 아직 답을 만드는 중
    anchor = max((i for i in range(last) if ev[i]["kind"] == "text"), default=None)
    mark = (ev[anchor].get("data") or {}) if anchor is not None and fork else {}
    if fork and anchor is not None and not (mark.get("uuid") and mark.get("session")):
        return None  # 이 기능 전에 쌓인 답 — 어디서 가를지 몰라 막는다(새 대화로 보내면 맥락을 잃는다)
    start = 0 if anchor is None else anchor + 1
    # 앞 답 뒤에 쌓인 질문들(도는 중 줄 서서 한 턴으로 간 것)을 모두 다시 보낸다
    return {"after": ev[last]["seq"], "first": ev[start]["seq"], "at": mark.get("uuid"), "session": mark.get("session"),
            "messages": [e.get("data") or {} for e in ev[start:last + 1]], "answered": answered,
            "answers": _answers(seen, ev[last]["seq"])}


def _answers(seen: list[dict], after: int) -> list[str]:
    """seq `after` 뒤에 보이는 답 글(턴마다 이어 붙임, 순서대로) — OpenRouter가 기록 끝의 답과 맞춰 되감을 쌍 수를 센다."""
    turns: dict = {}
    for e in seen:
        if e.get("kind") == "text" and (e.get("seq") or 0) > after:
            turns.setdefault(e.get("turn") or e.get("seq"), []).append(((e.get("data") or {}).get("text") or "").strip())
    return ["\n\n".join(x for x in t if x) for t in turns.values()]


def plan_edit(events: list[dict], target: int, fork: bool = True) -> dict | None:
    """내 말 [✎ 수정](LEADER-1228·UX-374): 고른 내 말(seq `target`)과 그 뒤 대화를 지우고 고친 말로 다시 잇는 계획.
    [다시 받기](plan)의 "그 앞 답 시점으로 되감기"를 고른 말 바로 앞까지로 넓힌 것이다 — 돌려주는 꼴도 같다:
    {"after": target-1(표지가 target부터 가린다), "first": 다시 보낼 첫 질문 seq, "at"·"session": 갈라 낼 앞 답(claude),
    "messages": 고른 말 앞, 앞 답 뒤에 남는 질문 data(한 턴으로 같이 간 것 — 다시 보낸다), "answered", "answers": 지워질 답 글}.
    None = 고칠 수 없다(보이는 내 말이 아님 · `!` 명령 · 갈라 내야 하는데 앞 답 uuid가 없는 옛 기록)."""
    seen = shown(events)
    ev = [e for e in seen if e.get("kind") == "text" or (e.get("kind") == "user" and not (e.get("data") or {}).get("shell"))]
    idx = next((i for i, e in enumerate(ev) if e["kind"] == "user" and e.get("seq") == target), None)
    if idx is None:
        return None
    anchor = max((i for i in range(idx) if ev[i]["kind"] == "text"), default=None)
    mark = (ev[anchor].get("data") or {}) if anchor is not None and fork else {}
    if fork and anchor is not None and not (mark.get("uuid") and mark.get("session")):
        return None
    start = 0 if anchor is None else anchor + 1
    answers = _answers(seen, target)
    return {"after": target - 1, "first": ev[start]["seq"], "at": mark.get("uuid"), "session": mark.get("session"),
            "messages": [e.get("data") or {} for e in ev[start:idx]], "answered": bool(answers), "answers": answers}
