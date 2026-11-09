"""[다시 받기](LEADER-641): 마지막 Claude 답을 같은 질문으로 다시 받는다. 순수 함수 — 엔진과 화면이 함께 쓴다.

headless `claude -p`에는 재생성이 없어, 마지막 질문 바로 앞 Claude 답에서 대화를 갈라(fork) 같은 질문을 다시 보낸다:
`--resume <세션> --resume-session-at <그 답의 uuid> --fork-session`. 갈라 낸 대화는 새 session ID를 받고 다음 턴부터 그 ID로 잇는다.
앞 답이 없으면(첫 턴) 새 대화로 같은 질문을 보낸다.

대화 기록은 지우지 않는다. 엔진이 `regen` 표지 이벤트({"after": 마지막 질문 seq})를 남기면, 화면은 그 질문 뒤부터 표지까지의
옛 답을 빼고 그린다(`shown`) — 질문 말풍선은 그대로, 그 아래 새 답.
"""


def shown(events: list[dict]) -> list[dict]:
    """[다시 받기]로 바뀐 옛 답과 표지를 뺀 이벤트(seq 오름차순). 표지의 after < seq < 표지 seq가 옛 답이다."""
    cuts = [(e["data"].get("after"), e.get("seq")) for e in events if e.get("kind") == "regen" and e.get("data")]
    if not cuts:
        return events
    return [e for e in events if e.get("kind") != "regen"
            and not any(a is not None and m is not None and a < (e.get("seq") or 0) < m for a, m in cuts)]


def plan(events: list[dict]) -> dict | None:
    """마지막 질문을 다시 보낼 계획. events: 한 세션의 user·text·regen 이벤트(seq 오름차순, 다른 종류가 섞여도 된다).
    → {"after": 마지막 질문 seq, "at": 갈라 낼 앞 답 uuid, "session": 그 답이 있는 claude 대화 ID, "messages": [질문 data …]}.
    at이 None이면 첫 턴이라 새 대화로. 갈라 낼 대화는 그 답을 낸 대화다 — 한 번 갈라 낸 뒤 또 누르면 앞 답은 옛 대화에 있다.
    None = 다시 받을 수 없다(질문이 없음, 그 뒤 답이 아직 없음, 앞 답의 uuid가 없는 옛 기록)."""
    ev = [e for e in shown(events) if e.get("kind") in ("user", "text")]
    last = max((i for i, e in enumerate(ev) if e["kind"] == "user"), default=None)
    if last is None or last == len(ev) - 1:
        return None
    anchor = max((i for i in range(last) if ev[i]["kind"] == "text"), default=None)
    mark = (ev[anchor].get("data") or {}) if anchor is not None else {}
    if anchor is not None and not (mark.get("uuid") and mark.get("session")):
        return None  # 이 기능 전에 쌓인 답 — 어디서 가를지 몰라 막는다(새 대화로 보내면 맥락을 잃는다)
    start = 0 if anchor is None else anchor + 1
    # 앞 답 뒤에 쌓인 질문들(도는 중 줄 서서 한 턴으로 간 것)을 모두 다시 보낸다
    return {"after": ev[last]["seq"], "at": mark.get("uuid"), "session": mark.get("session"),
            "messages": [e.get("data") or {} for e in ev[start:last + 1]]}
