"""네이티브 그리핀 대화 화면 데이터(LEADER-704, cc_view.py): SDUI 대화 화면과 같은 것을 하나도 빠뜨리지 않고 데이터로 준다."""

import json
import re
import time
from pathlib import Path

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server import cc_view
from moonlet_server.cc import EngineError
from moonlet_server.ui.markdown import blocks, doc
from moonlet_server.ui.screens import cc as ui_cc
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_cc import FAMILY, _screen, _texts, action
from test_ui import walk

HISTORY = ("ev:", "tools:", "time:", "copy:", "model:")
# 모든 가짜 세션(목록·대화 장면) — 장면마다 SDUI 화면과 맞댄다
SIDS = sorted({s["id"] for s in [*fx.SESSIONS, fx.MD_SESSION, fx.WT_SESSION, fx.TF_SESSION, fx.MODEL_AFTER, fx.CHAT_SESSION,
                                 fx.TF_CARD_SESSION, fx.TF_ASK_SESSION, fx.EFFORT_XHIGH, fx.BASH_SESSION, fx.GROK_SESSION,
                                 fx.OPENCODE_SESSION, fx.BG_SESSION, fx.SCHED_SESSION, fx.TF_BAND_SESSION, fx.TF_BAND_ASK_SESSION,
                                 fx.LONG_SESSION, fx.CODEX_SESSION, fx.REGEN_FAIL_SESSION]})


def shown(data) -> str:
    """데이터에서 화면에 보일 글을 모은다(글 조각 runs는 이어 붙인다)."""
    out = []

    def go(x):
        if isinstance(x, dict):
            if isinstance(x.get("runs"), list):
                out.append("".join(r.get("text", "") for r in x["runs"]))
            for v in x.values():
                go(v)
        elif isinstance(x, list):
            if x and all(isinstance(r, dict) and "text" in r and set(r) <= {"text", "bold", "italic", "code", "url"} for r in x):
                out.append("".join(r["text"] for r in x))  # 표 칸
            for v in x:
                go(v)
        elif isinstance(x, str):
            out.append(x)
    go(data)
    return "\n".join(out)


def view(client, headers, sid, pages=1):
    return client.get(f"/api/cc/sessions/{sid}", params={"pages": pages}, headers=headers)


def do(client, headers, sid, name, **args):
    return client.post(f"/api/cc/sessions/{sid}/op/{name}", json={"args": args}, headers=headers)


def test_owner_only(client):
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    other = login(client, FAMILY)
    assert view(client, other, 3).status_code == 403
    assert do(client, other, 3, "send", text="x").status_code == 403
    assert view(client, owner, 3).status_code == 200


def test_engine_off_and_missing_session(client):
    owner = login(client, OWNER)
    r = view(client, owner, 1)  # conftest: 엔진 없음
    assert r.status_code == 200 and r.json()["off"] is True and r.json()["refresh"] == 3
    assert do(client, owner, 1, "send", text="안녕").json()["detail"] == "세션 엔진이 꺼져 있어요"
    client.app.state.cc = FakeEngine()
    assert view(client, owner, 999).status_code == 404


def test_same_history_keys_and_texts_as_sdui_screen(client):
    """장면마다 SDUI 화면(지금 앱)의 대화 줄 key와 보이는 글이 데이터에 모두 있다 — 옮기며 잃은 것이 없다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    for sid in SIDS:
        sdui = _screen(client, owner, "admin.cc/session", {"s": str(sid)}).json()
        data = view(client, owner, sid).json()
        keys = [n["key"] for n in sdui["body"] if isinstance(n, dict) and str(n.get("key", "")).startswith(HISTORY)]
        assert [i["key"] for i in data["items"]] == keys, sid
        dump = shown(data)
        # 앱이 제 글로 그리는 것(버튼·카드 머리·안내 — 같은 글을 앱 코드에 둔다)과 SDUI 전용 칸은 맞대지 않는다
        app_owned = {"보관한 세션이에요. 대화는 그대로 남아 있어요.", "이 도구를 써도 될까요?", "첫 파일 쓰기예요. 어디서 작업할까요?",
                     "골라 주세요"}
        for t in _texts({"body": sdui["body"], "dock": sdui.get("dock"), "queue": sdui.get("queue")}):
            if t in app_owned or t.endswith("작업을 허용할까요?") or t.startswith(("항상:", "worktree: 따로", "답을 기다리는 질문")):
                continue
            # 파일 줄의 클립 표시·작업 목록의 ✓▸○는 앱이 그린다(상태는 데이터의 status)
            assert re.sub(r"^(📎|✓|▸|○) ", "", t) in dump, (sid, t)
        assert data["title"] == sdui["title"] and data["subtitle"] == sdui.get("subtitle"), sid
        assert data["pin"] == sdui.get("pin") and data["refresh"] == sdui.get("refresh"), sid
        assert set(data["topics"]) == set(sdui["topics"]), sid


def test_asks_answer_in_composer_and_leave_records(client):
    """issue #621: 열린 선택지·허락 질문은 앱이 맨 아래 답하기 입력창에서 받는다(안내 글 없음) · 닫힌 질문은 대화 안 기록 카드 하나
    (고른 답 또는 "답하지 않음", 따로 "답:" 줄 없음) · 열린 질문은 대화 줄에 넣지 않는다 · [X]는 엔진 dismiss로."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    data = view(client, owner, 26).json()
    assert data["composer"]["hint"] is None
    assert data["asks"] == [{"id": 14, "kind": "choice", "tool": "", "summary": "", "note": "", "question": "며칠 넘은 로그를 지울까요?",
                             "choices": ["7일", "30일", "90일"], "free": True},
                            {"id": 15, "kind": "choice", "tool": "", "summary": "", "note": "", "question": "지운 뒤 알림을 보낼까요?",
                             "choices": ["예", "아니요"], "free": False}]
    records = [(i["key"], i["question"], i["text"]) for i in data["items"] if i["type"] == "ask"]
    assert records == [("ev:2", "어느 폴더부터 볼까요?", "답: logs"), ("ev:4", "Bash 작업을 허용할까요?", "답하지 않음"),
                       ("ev:6", "압축해 둘까요?", "답하지 않음")]
    assert not [i for i in data["items"] if i["type"] == "line" and i["text"].startswith(("답:", "답하지 않음"))]
    four = view(client, owner, 4).json()  # 선택지 + 허락이 함께 열림: 먼저 온 것부터(앱이 "질문 2개 중 1")
    assert [(a["id"], a["question"], a["free"]) for a in four["asks"]] == [(5, "Write 작업을 허용할까요?", False),
                                                                          (6, "로그를 어디까지 지울까요?", True)]
    assert four["composer"]["hint"] is None
    assert view(client, owner, 2).json()["composer"]["hint"] == ui_cc.ASK_HINT  # 옛 작업 위치 질문은 카드에서
    assert set(do(client, owner, 26, "dismiss", ask=14).json()) == {"state"}
    assert ("dismiss", 14) in fake.calls
    assert do(client, owner, 26, "dismiss", ask="x").json()["detail"] == "잘못된 요청입니다"
    # 다시 연결 중(열린 질문을 모름)이면 답이 없는 질문은 "답을 기다려요"
    rec = cc_view.chat(fx.ASK_DONE_EVENTS)[-1]
    assert rec["type"] == "ask" and rec["text"] == "답을 기다려요"
    assert cc_view.line_item({"kind": "answer", "data": {"ask": 1, "choice": None, "dismissed": True}}, None, None)["text"] == "답하지 않음"


def test_waiting_cancel_returns_text_and_removes_from_engine(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    fake.waiting[3] = {"items": [{"id": 1, "text": "첫째"}, {"id": 2, "text": "둘째", "files": ["a.png"]}], "now": True}
    w = view(client, owner, 3).json()["waiting"]
    assert w == {"items": [{"id": 1, "text": "첫째", "files": []}, {"id": 2, "text": "둘째", "files": ["a.png"]}], "now": True}
    fake.waiting[3] |= {"now": True, "now_note": "현재 응답을 멈추고 보내요"}  # 멈추고 보내는 엔진(#595, UX-190)
    assert view(client, owner, 3).json()["waiting"]["now_note"] == "현재 응답을 멈추고 보내요"
    fake.waiting[3]["now_note"] = ""  # Claude: 옆 글 칸 없음
    assert "now_note" not in view(client, owner, 3).json()["waiting"]
    assert do(client, owner, 3, "cancel_waiting", id=2).json()["text"] == "둘째"
    assert [i["id"] for i in view(client, owner, 3).json()["waiting"]["items"]] == [1]
    assert do(client, owner, 3, "cancel_waiting", id=2).json()["detail"] == "이미 보냈거나 없는 메시지예요"


def test_send_cid_reaches_engine_and_comes_back_on_rows(client):
    """앱이 띄운 말풍선 id(cid)가 엔진까지 가고, 대기 글·대화 줄에 실려 돌아온다(LEADER-775). 없으면 전과 같다."""
    from moonlet_server.cc_view import user_item

    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    assert do(client, owner, 3, "send", text="안녕", files=[], cid="k7").json() == {}
    assert ("send", 3, "안녕", [], "k7") in fake.calls
    assert do(client, owner, 3, "send", text="cid 없이").json() == {}
    assert ("send", 3, "cid 없이", []) in fake.calls
    fake.waiting[3] = {"items": [{"id": 1, "text": "첫째", "cid": "k7"}, {"id": 2, "text": "둘째"}], "now": True}
    assert [i.get("cid") for i in view(client, owner, 3).json()["waiting"]["items"]] == ["k7", None]
    assert user_item({"text": "안녕", "cid": "k7"}, None)["cid"] == "k7"
    assert "cid" not in user_item({"text": "안녕"}, None)


def test_roleplay_ooc_chip_send_and_rows(client):
    """롤플레이 OOC(UX-371): 칩은 롤플레이 세션에만 맨 앞(모델 칩 왼쪽), 지시는 대사와 따로 엔진까지 가고 대화·대기 줄에 실려 온다."""
    from moonlet_server.cc_view import user_item

    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    fake.scoped_ = list(fx.RP_CHATS)
    fake.repos_.append(fx.RP_REPO)
    rp = fx.RP_PLAY["id"]
    tools = view(client, owner, rp).json()["composer"]["tools"]
    assert [t["type"] for t in tools][:2] == ["ooc", "model"] and tools[0]["label"] == "OOC"
    # 그리핀 대화(claude·grok)에는 없다
    assert all(t["type"] != "ooc" for sid in (3, 16) for t in view(client, owner, sid).json()["composer"].get("tools") or [])
    # 대사 + 지시, 지시만 — 둘 다 보내진다. 지시는 대사와 따로
    assert do(client, owner, rp, "send", text="안녕", files=[], cid="c1", ooc="새벽으로").json() == {}
    assert ("send", rp, "안녕", [], "c1", {"ooc": "새벽으로"}) in fake.calls
    assert do(client, owner, rp, "send", text="", ooc="장면을 이어 써").json() == {}
    assert ("send", rp, "", [], {"ooc": "장면을 이어 써"}) in fake.calls
    rows = [i for i in view(client, owner, rp).json()["items"] if i.get("type") == "user"]
    assert rows[0]["ooc"].startswith("다음 장면은 비가 그친 새벽으로")
    assert "ooc" not in user_item({"text": "안녕"}, None)
    fake.waiting[rp] = {"items": [{"id": 1, "text": "", "ooc": "새벽"}], "now": False}
    assert view(client, owner, rp).json()["waiting"]["items"][0]["ooc"] == "새벽"


def test_ops_call_the_same_sdui_actions(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    assert do(client, owner, 3, "send", text="안녕", files=[{"file_id": "st_1", "name": "a.png"}]).json() == {}
    assert ("send", 3, "안녕", ["st_1"]) in fake.calls
    assert do(client, owner, 3, "send", text="").json()["detail"] == "메시지를 적어 주세요"
    assert do(client, owner, 3, "stop").json()["toast"] == "중지했어요"
    assert do(client, owner, 2, "options", model="opus").json()["toast"] == "다음 턴부터 바뀌어요"
    assert ("set_options", 2, {"model": "opus"}) in fake.calls
    r = do(client, owner, 2, "archive").json()  # worktree 없는 세션: 보관하고 목록으로 + [되돌리기]
    assert r["back"] is True and r["undo"] == {"label": "되돌리기", "do": {"op": "reopen", "args": {"s": 2}}}
    up = do(client, owner, 3, "upload", file={"name": "a.txt", "mime": "text/plain", "data": "aGk="}).json()
    assert up["file"]["file_id"] and up["file"]["name"] == "a.txt"
    assert do(client, owner, 2, "answer", ask=fx.ASK["id"], free=1, text="직접 쓴 답").status_code == 200
    assert ("answer", fx.ASK["id"], "직접 쓴 답") in fake.calls
    assert do(client, owner, 3, "rm_rf").json()["detail"] == "없는 동작입니다"


HEAD = ("title", "subtitle", "status", "closed", "stoppable", "live", "asks", "waiting", "composer", "menu", "refresh")


class StoppingEngine(FakeEngine):
    """멈추기·답하기가 엔진 상태를 바꾸는 가짜 — 응답 state가 동작 뒤 엔진 값인지 본다(DV-1080)."""

    def __init__(self):
        super().__init__()
        self.stopped: set[int] = set()
        self.answered: set[int] = set()
        self.off_after = False

    def stop(self, sid):
        super().stop(sid)
        self.stopped.add(sid)
        self.off = self.off_after  # 동작은 됐는데 그 뒤 엔진에 못 닿음

    def answer(self, ask_id, choice):
        self.answered.add(ask_id)
        return super().answer(ask_id, choice)

    def session(self, sid):
        info = super().session(sid)
        if sid in self.stopped:
            info = {**info, "session": {**info["session"], "status": "idle"}, "live": None}
        return {**info, "asks": [a for a in info["asks"] if a["id"] not in self.answered]}


def test_op_response_carries_changed_state(client):
    """대화 화면 동작(멈추기·답하기·칩) 응답에 바뀐 상태 state(DV-1080, LEADER-799 4단계) — 앱은 이것으로 맞추고 화면 전체를 다시 받지 않는다.
    state는 대화 화면 데이터의 같은 칸과 같은 함수로 만든다(동작 뒤 화면을 다시 받았을 때와 같은 값)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = StoppingEngine()
    before = view(client, owner, 3).json()
    assert before["stoppable"] is True and before["composer"]["stop"] is True and before["live"]
    fake.calls.clear()
    r = do(client, owner, 3, "stop").json()
    called = [c[0] for c in fake.calls]
    assert r["toast"] == "중지했어요" and set(r["state"]) == set(HEAD)
    # 응답은 엔진 세션 하나만 더 본다 — 대화 이벤트를 다시 읽지 않고, 멈추기는 칩을 다시 만들지 않는다(git 명령 없이)
    assert "events" not in called and "session_git" not in called and called.count("session") == 1
    after = view(client, owner, 3).json()
    assert {k: r["state"][k] for k in HEAD} == {k: after[k] for k in HEAD}
    assert r["state"]["stoppable"] is False and r["state"]["composer"]["stop"] is False and r["state"]["live"] is None

    # 질문 답: 그 질문이 빠진 asks · 상태 글이 '질문 대기'에서 벗어남
    assert view(client, owner, 2).json()["asks"]
    r = do(client, owner, 2, "answer", ask=fx.ASK["id"], choice="worktree").json()
    assert r["state"]["asks"] == [] and r["state"]["status"] == view(client, owner, 2).json()["status"]

    # 모델·노력 칩: 칩을 다시 만든다(브랜치 칩까지) — 고른 값이 칩 글에 실린 엔진 값
    fake.calls.clear()
    r = do(client, owner, 2, "options", effort="high").json()
    assert [t["type"] for t in r["state"]["composer"]["tools"]] == [t["type"] for t in view(client, owner, 2).json()["composer"]["tools"]]
    assert any(c[0] == "session_git" for c in fake.calls)

    # 대화 줄 밖 동작이 아닌 것(보내기·올리기)은 state가 없다 — 대화 줄은 세션 주제 알림 → since로
    assert "state" not in do(client, owner, 3, "send", text="안녕").json()

    # 다른 에이전트(OpenCode·OpenRouter 모델 칩, Codex 멈추기)도 같은 길 — 칸이 다를 뿐 같은 state. tf 모듈 대화는 test_tf_chat
    for sid, name in ((fx.OPENCODE_SESSION["id"], "options"), (fx.CHAT_SESSION["id"], "options"), (fx.CODEX_SESSION["id"], "stop")):
        got = do(client, owner, sid, name, model="x").json()
        assert {k: got["state"][k] for k in HEAD} == {k: view(client, owner, sid).json()[k] for k in HEAD}


def test_op_state_engine_off_and_rejected(client):
    """동작은 됐는데 그 뒤 엔진에 못 닿으면 state 없이 알림만(앱은 먼저 바꾼 그대로) · 거절은 400(state 없음) · 엔진이 꺼져 있으면 동작 자체가 거절."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = StoppingEngine()
    fake.off_after = True
    r = do(client, owner, 3, "stop")
    assert r.status_code == 200 and r.json() == {"toast": "중지했어요"}
    fake.off = False
    r = do(client, owner, 2, "answer", ask=fx.ASK["id"], choice="")
    assert r.status_code == 400 and r.json()["detail"] == "답을 적어 주세요"
    r = do(client, owner, 2, "options", effort="huge")
    assert r.status_code == 400 and "state" not in r.json()
    fake.off = True
    assert do(client, owner, 3, "stop").json()["detail"] == "세션 엔진이 꺼져 있어요"


def test_composer_tools_and_menus(client):
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    data = view(client, owner, 3).json()
    model = next(t for t in data["composer"]["tools"] if t["type"] == "model")
    assert model["label"].startswith("Opus 5.5") and model["model"] == "opus" and model["effort"] == "medium"
    assert {c["id"] for c in model["choices"]} == {"", "fable", "opus", "sonnet", "haiku"} and model["efforts"]["medium"] == "중간"
    assert data["composer"]["stop"] is True and data["composer"]["placeholder"] == "메시지를 대기열에 추가…"
    # 보낸 글이 대기열로 가는지 — 알파가 보내자마자 띄운 말풍선을 대화가 아니라 대기열에 둔다(LEADER-730)
    assert data["composer"]["queues"] is True
    assert view(client, owner, 1).json()["composer"]["queues"] is False
    assert data["composer"]["attach"] == {"max": 20, "chunk": 8 * 1024 * 1024}
    assert [m["title"] for m in data["menu"]] == ["제목 바꾸기", "대화 링크 복사", "보관하기"]
    assert data["menu"][1]["do"] == {"copy": "moonlet://griffin/3", "message": "대화 링크를 복사했어요"}
    assert data["menu"][2]["do"]["route"] == "admin.cc/close"  # worktree가 있으면 남길지 지울지 묻는 화면(SDUI 그대로)
    # 입력창 모델 칩·노력 글은 SDUI와 같다(LEADER-705): 칩에 "기본 · " 없음, 기본 effort는 풀린 단계로(칩에도, LEADER-708)
    sdui = _screen(client, owner, "admin.cc/session", {"s": "2"}).json()["composer"]["tools"][0]
    model2 = next(t for t in view(client, owner, 2).json()["composer"]["tools"] if t["type"] == "model")
    effort_row = sdui["action"]["body"][1]["children"][0]
    assert model2["label"] == sdui["label"] == "Opus 5.5 (1M) · 높음"
    assert model2["effort_shown"] == effort_row["trailing"]["children"][0]["text"] == "기본 · 높음"
    assert model2["effort_base"] == effort_row["action"]["body"][0]["children"][0]["supporting"] == "지금 high · 모델마다 정해진 기본값"
    closed = view(client, owner, 1).json()
    assert closed["closed"] and closed["composer"]["disabled"] and closed["composer"]["tools"] is None
    assert closed["menu"][2] == {"icon": "unarchive", "title": "다시 시작", "note": "보관함에서 꺼내 이 대화를 이어 가요",
                                 "do": {"op": "reopen", "args": {}}}


def test_doc_follows_the_same_rules_as_sdui_blocks():
    """블록 데이터의 종류·위 간격은 SDUI rich 블록과 같다(같은 파서 규칙)."""
    md = ("# 제목\n첫 문단 **굵게** `코드`\n\n- 하나\n- 둘\n  이어짐\n 덜 들여씀\n1. 첫째\n\n> 인용\n\n```bash\n$ ls\nout\n```\n\n"
          "| a | b |\n|---|---|\n| 1 | 2 |\n\n---\n끝 https://example.com/x.")
    data, nodes = doc(md), blocks(md, rich=True)
    assert [b["t"] for b in data] == ["h", "p", "li", "li", "sub", "li", "quote", "code", "table", "rule", "p"]
    gaps = []
    for n in nodes:
        pad = n.get("padding") or ["none"]
        gaps.append(pad[0])
    assert [b["gap"] for b in data] == gaps
    assert data[7]["copy"] == "ls" and data[8]["head"][0] == [{"text": "a"}]
    assert data[1]["runs"] == [{"text": "첫 문단 "}, {"text": "굵게", "bold": True}, {"text": " "}, {"text": "코드", "code": True}]
    assert data[-1]["runs"][-2] == {"text": "https://example.com/x", "url": "https://example.com/x"}


def test_ticket_numbers_link_in_answer_runs(client):
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    sdui = _screen(client, owner, "admin.cc/session", {"s": str(fx.TF_CARD_SESSION["id"])}).json()
    sdui_urls = sorted({r["url"] for n in walk(sdui) for r in n.get("runs") or [] if str(r.get("url", "")).startswith("moonlet://tf/")})
    data = view(client, owner, fx.TF_CARD_SESSION["id"]).json()
    urls = sorted({r["url"] for i in data["items"] if i["type"] == "answer" for b in i["doc"] for r in b.get("runs") or []
                   if str(r.get("url", "")).startswith("moonlet://tf/")})
    assert urls == sdui_urls


def merge(old: list[dict], got: list[dict]) -> list[dict] | None:
    """앱이 할 일(DV-782): same 줄은 제 줄을 key로 꺼내 쓴다. 없는 key면 None(앱은 전체를 다시 받는다)."""
    mine = {i["key"]: i for i in old}
    out = []
    for i in got:
        if i.get("same"):
            if i["key"] not in mine:
                return None
            out.append(mine[i["key"]])
        else:
            out.append(i)
    return out


def since(client, headers, sid, seq, have=None):
    params = {"since": seq, **({"have": ",".join(have)} if have is not None else {})}
    return client.get(f"/api/cc/sessions/{sid}", params=params, headers=headers).json()


def test_have_sends_only_lines_whose_fingerprint_changed(client, monkeypatch):
    """앱이 가진 줄의 지문 h를 have로 주면 지금 턴 줄도 같은 것은 same — 내용이 오는 줄은 새 key거나 내용이 바뀐 줄뿐이다
    (LEADER-880). 합치면 전체와 같고, have 없는 옛 앱(since만)은 지금처럼 지금 턴을 통째로 받는다."""
    label, start = ui_cc.time_label, time.time()
    monkeypatch.setattr(ui_cc, "time_label", lambda at, now=None: label(at, start))  # 도는 사이 자정을 넘겨도 시각 줄이 그대로(#1231)
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    every = fake.events
    before = after = 0
    for sid in SIDS:
        full = view(client, owner, sid).json()
        assert all(i.get("h") for i in full["items"]), sid
        for cut in [e["seq"] for e in every(sid, 30)]:
            fake.events = lambda s, limit=30, cut=cut: [e for e in every(s, limit) if e["seq"] <= cut]
            old = view(client, owner, sid).json()
            fake.events = every
            mine = {i["key"]: i for i in old["items"]}
            got = since(client, owner, sid, old["seq"], [i["h"] for i in old["items"]])
            if not got.get("delta"):
                continue
            assert merge(old["items"], got["items"]) == full["items"], (sid, cut)
            sent = [i for i in got["items"] if not i.get("same")]
            assert all(i["key"] not in mine or mine[i["key"]] != i for i in sent), (sid, cut)
            legacy = since(client, owner, sid, old["seq"])
            assert merge(old["items"], legacy["items"]) == full["items"], (sid, cut)
            before += sum(1 for i in legacy["items"] if not i.get("same"))
            after += len(sent)
    # 남은 것은 새 줄·바뀐 줄뿐(위 단언) — 가짜 장면에서 1366 → 907, 줄어든 459줄이 그대로 다시 오던 줄이다
    assert after < before, (before, after)


def test_have_on_a_running_turn_with_two_commands(client):
    """명령어 2개를 돌리는 턴에 이벤트가 하나 더 오면(도구 결과) 내 말·끝난 명령 묶음은 다시 오지 않고 바뀐 묶음만 온다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    sid = fx.CHAT_SESSION["id"]
    turn = [
        fx._ev(1, "user", {"text": "시험 돌려 줘"}, sid),
        fx._ev(2, "text", {"text": "먼저 봐요."}, sid),
        fx._ev(3, "tool", {"id": "t1", "name": "Bash", "summary": "ls"}, sid),
        fx._ev(4, "tool_result", {"id": "t1", "ok": True, "summary": "server client"}, sid),
        fx._ev(5, "text", {"text": "이제 시험."}, sid),
        fx._ev(6, "tool", {"id": "t2", "name": "Bash", "summary": "pytest"}, sid),
        fx._ev(7, "tool_result", {"id": "t2", "ok": False, "summary": "1 failed"}, sid),
    ]
    fake.events = lambda s, limit=30: [e for e in turn if e["seq"] <= 6] if s == sid else []
    old = view(client, owner, sid).json()
    fake.events = lambda s, limit=30: turn if s == sid else []
    legacy = since(client, owner, sid, old["seq"])
    got = since(client, owner, sid, old["seq"], [i["h"] for i in old["items"]])
    resent = lambda v: [i["key"] for i in v["items"] if not i.get("same")]  # noqa: E731
    assert resent(legacy) == [i["key"] for i in got["items"]] and len(got["items"]) == 6  # 고치기 전: 턴 6줄을 통째로
    assert resent(got) == ["tools:6"], resent(got)  # 내 말·끝난 묶음·답 글은 same
    assert merge(old["items"], got["items"]) == view(client, owner, sid).json()["items"]


def test_since_sends_changed_lines_only_and_merges_to_the_full_list(client):
    """since로 물으면 바뀐 줄만 오고, 앱이 가진 줄과 합치면 전체로 받은 것과 같다 — 모든 장면, 이벤트가 하나씩 늘어나는 모든 때."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    every = fake.events
    tried = sent = total = 0
    for sid in SIDS:
        full = view(client, owner, sid).json()
        seqs = [e["seq"] for e in every(sid, 30)]
        assert full["seq"] == max(seqs, default=0) and "delta" not in full, sid
        for cut in [0, *seqs]:
            fake.events = lambda s, limit=30, cut=cut: [e for e in every(s, limit) if e["seq"] <= cut]
            old = view(client, owner, sid).json()
            fake.events = every
            got = since(client, owner, sid, old["seq"])
            items = merge(old["items"], got["items"]) if got.get("delta") else got["items"]
            assert items == full["items"], (sid, cut)
            rest = {k: v for k, v in got.items() if k not in ("items", "delta")}
            assert rest == {k: v for k, v in full.items() if k != "items"}, sid
            if got.get("delta"):
                tried += 1
                sent += sum(1 for i in got["items"] if not i.get("same"))
                total += len(got["items"])
    # 거의 모든 때 delta로 왔고(전체로 돌아간 것은 아직 내 말이 없던 때뿐), 다시 보낸 줄은 일부다
    # (가짜 장면은 대부분 턴 하나라 그 턴을 다시 보낸다 — 턴이 여럿인 긴 대화일수록 줄어든다)
    assert tried > 100 and sent < total * 0.8, (tried, sent, total)


def test_since_with_nothing_new_sends_only_keys(client):
    """새 이벤트가 없으면(지금 턴 글만 자람 — 스트리밍) 지난 대화는 key만, 지금 턴 글은 live.doc에 전체로 온다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    sid = fx.LONG_SESSION["id"]
    full = view(client, owner, sid).json()
    got = since(client, owner, sid, full["seq"])
    assert got["delta"] is True and len(got["items"]) == len(full["items"])
    assert all(i.get("same") or i["type"] == "time" for i in got["items"])
    assert len(str(got["items"])) < len(str(full["items"])) / 3
    live = since(client, owner, 3, view(client, owner, 3).json()["seq"])["live"]
    assert "".join(r["text"] for b in live["doc"] for r in b.get("runs") or []) == fx.LIVE["text"]


def test_since_falls_back_to_full_list(client):
    """앱이 받은 곳을 맞출 수 없으면(엔진 DB가 바뀌어 seq가 앞으로 감 · 받은 범위 밖) delta 없이 전체."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    full = view(client, owner, 3).json()
    got = since(client, owner, 3, full["seq"] + 100)
    assert "delta" not in got and got["items"] == full["items"]
    sid = fx.LONG_SESSION["id"]
    got = since(client, owner, sid, 1)  # 앞 페이지는 받지 않은 범위
    assert "delta" not in got and got["items"] == view(client, owner, sid).json()["items"]


# ── 목록(LEADER-724 4): 알파의 레포·세션 목록 데이터 ──

def lists(client, headers, **params):
    return client.get("/api/cc/list", params=params, headers=headers)


def test_list_owner_only_and_engine_off(client):
    owner = login(client, OWNER)
    r = lists(client, owner)  # conftest: 엔진 없음
    assert r.status_code == 200 and r.json()["off"] is True
    assert lists(client, owner, r=1).json()["off"] is True
    client.app.state.cc = FakeEngine()
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    assert lists(client, login(client, FAMILY)).status_code == 403


def test_home_list_has_the_same_rows_as_sdui_home(client):
    """레포 목록: SDUI 첫 화면(admin.cc)과 같은 '답을 기다려요' 줄·레포 줄(같은 순서·같은 아래 줄)·상단 바 입구."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    sdui = _screen(client, owner, "admin.cc").json()
    data = lists(client, owner).json()
    items = [n for n in walk(sdui) if n.get("type") == "list_item"]
    repo_rows = [n for n in items if str(n.get("key", "")).startswith("r:")]
    assert [r["name"] for r in data["repos"]] == [n["headline"] for n in repo_rows]
    assert [r["detail"] for r in data["repos"]] == [n.get("supporting") for n in repo_rows]
    assert all(r["do"] == {"route": "admin.cc/repo", "params": {"r": str(r["id"])}} for r in data["repos"])
    waiting = [n for n in items if n.get("overline") in ("그리핀 질문", "새 답")]
    assert waiting, "가짜 엔진에 답을 기다리는 세션이 있어야 맞대 볼 수 있다"
    assert [(w["title"], w["overline"]) for w in data["waiting"]] == [(n["headline"], n["overline"]) for n in waiting]
    assert all(w["do"] == {"route": "admin.cc/session", "params": {"s": str(w["id"])}} for w in data["waiting"])
    # 옛 앱(v 없음)은 상단 바 입구를 SDUI 홈과 같이 그대로 받는다(LEADER-755 전 모양)
    assert [a["label"] for a in data["actions"]] == [a.get("description") for a in sdui["actions"]]
    assert "menu" not in data and "fab" not in data
    assert data["topics"] == sdui["topics"]


def test_home_menu_for_new_app(client):
    """v=2 앱(LEADER-755): 상단 바 입구 대신 [⋮] 시트 카드(① 레포 없는 대화 ② 예약 작업·레포 관리)와 [+ 레포 추가] fab.
    옛 입구와 같은 엔진·같은 화면을 연다. 레포가 없으면 빈 목록 버튼은 없다(fab와 같은 일)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    old = lists(client, owner).json()
    data = lists(client, owner, v=2).json()
    assert "actions" not in data
    talk, manage = data["menu"]
    assert [(i["icon"], i["title"], i["do"]) for i in talk] == [(a["icon"], a["label"], a["do"]) for a in old["actions"] if a["icon"] == "chat"]
    assert talk and all(i["note"] == "레포 없이 바로 대화해요" for i in talk)
    assert [(i["icon"], i["title"], i["do"]["route"]) for i in manage] == [
        ("schedule", "예약 작업", "admin.cc/schedules"), ("folder", "레포 관리", "admin.cc/repos"), ("archive", "보관함", "admin.cc/archive")]
    assert data["fab"] == {"icon": "add", "label": "레포 추가", "do": {"route": "admin.cc/repos", "params": {"add": "1"}}}
    assert data["repos"] == old["repos"] and data["waiting"] == old["waiting"]
    # 레포가 없으면: 예약 API를 묻지 않아 예약 줄이 없고, 빈 목록에 버튼이 없다. 옛 앱에는 버튼이 그대로다
    fake.repos_ = []
    empty = lists(client, owner, v=2).json()
    assert [i["title"] for i in empty["menu"][-1]] == ["레포 관리", "보관함"] and "button" not in empty["empty"]
    assert lists(client, owner).json()["empty"]["button"]["do"] == {"route": "admin.cc/repos", "params": {}}


def test_home_recent_tab_for_two_tab_app(client, monkeypatch):
    """v=3 앱(LEADER-776, UX-154): '답을 기다려요' 대신 최근 대화 탭 줄 — 보관하지 않은 세션 중 7일 안에 활동한 것, 최신 순.
    줄은 세션 목록 줄과 같고(밀어서 보관·[⋮] 포함), 아래 줄 앞에 레포 이름(레포 없는 대화는 엔진 이름), 질문 수 asks가 붙는다.
    8일 전에 마지막으로 활동한 열린 세션은 최근 대화에 없고 레포 안 세션 목록에는 있다. 옛 앱(v=2)은 그대로 waiting을 받는다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    stale = fx._s(30, "지난주에 하던 일", "idle", "", 86400 * 8)
    monkeypatch.setattr(fx, "SESSIONS", [*fx.SESSIONS, stale])
    old = lists(client, owner, v=2).json()
    data = lists(client, owner, v=3).json()
    assert old["waiting"] and "sessions" not in old and "recent_empty" not in old
    assert data["waiting"] == [] and data["repos"] == old["repos"] and data["fab"] == old["fab"] and data["menu"] == old["menu"]
    opened = [s for s in [*fx.SESSIONS, fx.CHAT_SESSION] if s["status"] != "closed" and s["id"] != stale["id"]]
    assert [s["id"] for s in data["sessions"]] == [s["id"] for s in sorted(opened, key=lambda s: -s["updated_at"])]
    assert stale["id"] not in [s["id"] for s in data["sessions"]]
    assert stale["id"] in [s["id"] for s in lists(client, owner, r=1).json()["sessions"]]
    rows = {s["id"]: s for s in data["sessions"]}
    in_repo = {s["id"]: s for p in ({"r": "1"}, {"r": "2"}, {"b": "openrouter"}) for s in lists(client, owner, **p).json()["sessions"]}
    for sid, row in rows.items():
        same = in_repo[sid]
        assert {k: v for k, v in row.items() if k not in ("detail", "asks")} == {k: v for k, v in same.items() if k != "detail"}, sid
    assert rows[3]["detail"] == f"moonlet · {in_repo[3]['detail']}"
    assert rows[4]["detail"].startswith("image-gen · ") and rows[4]["asks"] == 2 and rows[3]["asks"] == 0
    chat = rows[fx.CHAT_SESSION["id"]]
    assert chat["detail"] == f"OpenRouter 채팅 · {in_repo[fx.CHAT_SESSION['id']]['detail']}"
    assert data["recent_empty"] == {"title": "최근 7일 동안 새 대화가 없어요. 레포 탭에서 세션을 열어요", "icon": "chat"}
    # 모두 오래되면 빈 탭(레포 탭은 그대로)
    monkeypatch.setattr(fx, "SESSIONS", [stale])
    monkeypatch.setattr(fx, "CHAT_SESSION", {**fx.CHAT_SESSION, "updated_at": stale["updated_at"]})
    empty = lists(client, owner, v=3).json()
    assert empty["sessions"] == [] and empty["repos"]


def test_home_recent_tab_search(client, monkeypatch):
    """최근 대화 탭의 거르기 칸(LEADER-860): q가 있으면 그 탭 줄(7일 안 열린 세션)만 대상으로 엔진에 찾기를 묻고
    세션 목록과 같은 꼴로 q·hits를 싣는다. q가 없거나 옛 앱(v=2, 탭 없음)이면 묻지 않고 응답에 q·hits가 없다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    stale = fx._s(30, "지난주에 하던 일", "idle", "", 86400 * 8)
    monkeypatch.setattr(fx, "SESSIONS", [*fx.SESSIONS, stale])
    data = lists(client, owner, v=4, q="  가이드  ").json()
    asked = [c for c in fake.calls if c[0] == "search"]
    assert asked == [("search", "가이드", [s["id"] for s in data["sessions"]])] and stale["id"] not in asked[0][2]
    assert data["q"] == "가이드" and data["hits"] == {"2": "…첫 줄은 ‘# Moonlet — 작업 가이드’예요"}
    fake.calls.clear()
    plain = lists(client, owner, v=4).json()
    old = lists(client, owner, v=2, q="가이드").json()
    assert not [c for c in fake.calls if c[0] == "search"]
    assert "hits" not in plain and "q" not in plain and "hits" not in old
    assert plain["sessions"] == data["sessions"]


def _sorted_engine(fake):
    """진짜 엔진처럼 최근 활동 순으로 limit개를 주고, 물은 limit을 적는 가짜 엔진(FakeEngine은 넣은 순서 그대로 준다)."""
    real, asked = fake.sessions, []

    def sessions(status=None, limit=50, **kw):
        asked.append((status, limit))
        return sorted(real(status, 10**6, **kw), key=lambda s: (-s["updated_at"], -s["id"]))[:limit]

    fake.sessions = sessions
    return asked


def test_home_recent_more_pages(client, monkeypatch):
    """v=5 앱(LEADER-1474, UX-482): 최근 대화 탭 = 7일 안 열린 세션 전부 + 오래된 열린 세션 50 × (pages − 1)개(최근 활동 순).
    남았으면 recent_more(다음 pages), 끝이면 없다. 7일 줄이 없어도 recent_more가 있으면 빈 안내가 없다. 보관한 세션은 안 나온다.
    v=4(옛 앱)는 pages를 보내도 지금처럼 7일 줄만이다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    asked = _sorted_engine(fake)
    fresh = [fx._s(40 + i, f"이번 주 {i}", "idle", "", 3600 * (i + 1)) for i in range(2)]
    old = [fx._s(1000 + i, f"옛 대화 {i}", "idle", "", 86400 * 8 + 60 * i) for i in range(120)]
    gone = [fx._s(2000 + i, f"보관 {i}", "closed", "", 86400 * 9 + 60 * i) for i in range(5)]
    monkeypatch.setattr(fx, "SESSIONS", [*gone, *old, *fresh])
    recent_ids = [s["id"] for s in sorted([*fresh, fx.CHAT_SESSION], key=lambda s: -s["updated_at"])]
    old_ids = [s["id"] for s in old]  # 이미 최근 활동 순(60초씩 더 오래됨)

    def ids(data):
        return [s["id"] for s in data["sessions"]]

    one = lists(client, owner, v=5).json()
    assert ids(one) == recent_ids and one["recent_more"] == {"pages": "2", "label": "더 보기"} and "recent_empty" not in one
    two = lists(client, owner, v=5, pages=2).json()
    assert ids(two) == recent_ids + old_ids[:50] and two["recent_more"]["pages"] == "3"
    four = lists(client, owner, v=5, pages=4).json()
    assert ids(four) == recent_ids + old_ids and "recent_more" not in four
    assert not {s["id"] for s in gone} & set(ids(four))
    # 옛 앱(v=4)은 pages를 보내도 7일 줄만 — recent_more 없이 빈 안내도 지금 그대로
    legacy = lists(client, owner, v=4, pages=3).json()
    assert ids(legacy) == recent_ids and "recent_more" not in legacy and legacy["recent_empty"]
    # 7일 줄이 없어도 오래된 열린 세션이 있으면 빈 안내 없이 recent_more만
    monkeypatch.setattr(fx, "SESSIONS", old)
    monkeypatch.setattr(fx, "CHAT_SESSION", {**fx.CHAT_SESSION, "status": "closed"})
    bare = lists(client, owner, v=5).json()
    assert bare["sessions"] == [] and bare["recent_more"]["pages"] == "2" and "recent_empty" not in bare
    # 열린 세션이 하나도 없으면 지금 빈 안내 그대로
    monkeypatch.setattr(fx, "SESSIONS", gone)
    none = lists(client, owner, v=5).json()
    assert none["sessions"] == [] and "recent_more" not in none and none["recent_empty"]["icon"] == "chat"
    assert asked


def test_home_recent_more_reaches_past_archive_limit(client, monkeypatch):
    """열린 세션이 200개(ARCHIVE_LIMIT)를 넘어도 [더 보기]로 끝까지 닿는다 — 엔진에는 필요한 개수 + 1만큼 묻는다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    asked = _sorted_engine(fake)
    old = [fx._s(1000 + i, f"옛 대화 {i}", "idle", "", 86400 * 8 + 60 * i) for i in range(260)]
    monkeypatch.setattr(fx, "SESSIONS", old)
    monkeypatch.setattr(fx, "CHAT_SESSION", {**fx.CHAT_SESSION, "status": "closed"})
    five = lists(client, owner, v=5, pages=5).json()
    assert [s["id"] for s in five["sessions"]] == [s["id"] for s in old[:200]] and five["recent_more"]["pages"] == "6"
    asked.clear()
    six = lists(client, owner, v=5, pages=6).json()
    assert [s["id"] for s in six["sessions"]] == [s["id"] for s in old[:250]] and six["recent_more"]["pages"] == "7"
    assert ("open", 251) in asked
    seven = lists(client, owner, v=5, pages=7).json()
    assert [s["id"] for s in seven["sessions"]] == [s["id"] for s in old] and "recent_more" not in seven


def test_state_open_limit_reaches_past_archive_limit(client, monkeypatch):
    """앱 저장소(GET /api/cc/state)는 열린 세션을 200개까지 — 더 남으면 open_more. 앱 [더 보기]가 open을 키우면 그만큼 받는다(LEADER-1474)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    _sorted_engine(fake)
    old = [fx._s(1000 + i, f"옛 대화 {i}", "idle", "", 86400 * 8 + 60 * i) for i in range(260)]
    monkeypatch.setattr(fx, "SESSIONS", old)
    monkeypatch.setattr(fx, "CHAT_SESSION", {**fx.CHAT_SESSION, "status": "closed"})
    base = client.get("/api/cc/state", headers=owner).json()
    assert len(base["sessions"]) == 200 and base["open_more"] is True
    assert client.get("/api/cc/state", params={"open": 50}, headers=owner).json()["sessions"] == base["sessions"]
    more = client.get("/api/cc/state", params={"open": 251}, headers=owner).json()
    assert [s["id"] for s in more["sessions"]] == [s["id"] for s in old[:251]] and more["open_more"] is True
    end = client.get("/api/cc/state", params={"open": 301}, headers=owner).json()
    assert len(end["sessions"]) == 260 and "open_more" not in end


def test_home_recent_more_search_covers_loaded_rows(client, monkeypatch):
    """q가 있으면 같은 pages로 불러온 줄(7일 + 이어 받은 오래된 줄) id 전부로 찾는다 = 찾는 범위는 불러온 줄까지(LEADER-860)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    _sorted_engine(fake)
    old = [fx._s(1000 + i, f"옛 대화 {i}", "idle", "", 86400 * 8 + 60 * i) for i in range(70)]
    monkeypatch.setattr(fx, "SESSIONS", [*fx.SESSIONS, *old])
    data = lists(client, owner, v=5, pages=2, q="가이드").json()
    (call,) = [c for c in fake.calls if c[0] == "search"]
    assert call[2] == [s["id"] for s in data["sessions"]] and old[49]["id"] in call[2] and old[50]["id"] not in call[2]
    fake.calls.clear()
    lists(client, owner, v=5, q="가이드").json()
    (call,) = [c for c in fake.calls if c[0] == "search"]
    assert old[0]["id"] not in call[2]


def test_home_repo_sheet_for_new_app(client):
    """v=4 앱(LEADER-791, UX-162): 최근 대화 탭 [+ 새 대화](r 없는 새 세션), 레포 줄 [⋮] '목록에서 빼기'(레포 관리 빼기와 같은 SDUI 액션·확인 글),
    [⋮] 시트에서 '레포 관리' 줄이 빠지고 예약 작업이 없으면 ② 카드도 없다. [+ 레포 추가]는 같은 do(새 앱이 시트로 가로챈다).
    옛 앱(v=3)은 지금 그대로 — '레포 관리' 줄, 레포 줄 메뉴 없음, 최근 대화 fab 없음."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    old = lists(client, owner, v=3).json()
    data = lists(client, owner, v=4).json()
    assert "recent_fab" not in old and all("menu" not in r for r in old["repos"])
    assert [i["title"] for i in old["menu"][-1]] == ["예약 작업", "레포 관리", "보관함"]
    assert data["recent_fab"] == {"icon": "add", "label": "새 대화", "do": {"route": "admin.cc/new", "params": {}}}
    assert data["fab"] == old["fab"] == {"icon": "add", "label": "레포 추가", "do": {"route": "admin.cc/repos", "params": {"add": "1"}}}
    # '레포 관리' 자리를 걷고 미리보기 입구(UX 명세 DV-22131 6절 — 예약 작업 · 미리보기 · 보관함)
    assert [i["title"] for i in data["menu"][-1]] == ["예약 작업", "미리보기", "보관함"] and data["menu"][:-1] == old["menu"][:-1]
    assert data["sessions"] == old["sessions"] and [{k: v for k, v in r.items() if k != "menu"} for r in data["repos"]] == old["repos"]
    # 레포 줄 [⋮]의 빼기 = 레포 관리 화면의 빼기와 같은 do
    managed = {i["id"]: i["delete"] for i in page(client, owner, "admin.cc/repos").json()["repos"]["items"]}
    for r in data["repos"]:
        (item,) = r["menu"]
        path = next(x["path"] for x in fx.REPOS if x["id"] == r["id"])
        assert (item["icon"], item["title"], item["note"]) == ("delete", "목록에서 빼기", f"그리핀 목록에서만 빼요. 폴더 {path}는 그대로예요")
        assert item["do"] == managed[r["id"]]
    target = data["repos"][-1]
    assert action(client, owner, "admin.cc/repos", "delete", args=target["menu"][0]["do"]["args"]).status_code == 200
    assert ("delete_repo", target["id"]) in fake.calls
    # 예약 작업이 없는 엔진: ② 카드에는 통합 보관함만 남는다(LEADER-885 — 옛 앱은 '레포 관리'·보관함)
    client.app.state.cc = FakeEngine(schedules=None)
    plain = lists(client, owner, v=4).json()
    assert all(i["title"] != "레포 관리" for card in plain["menu"] for i in card)
    assert plain["menu"][-1] == [cc_view.preview_item(0), cc_view.ARCHIVE_ALL_ITEM]
    assert [i["title"] for i in lists(client, owner, v=3).json()["menu"][-1]] == ["레포 관리", "보관함"]


def test_session_list_has_the_same_rows_as_sdui_repo(client):
    """세션 목록: SDUI 레포 화면(admin.cc/repo)과 같은 세션(같은 순서·제목·아래 줄·거르기 글), [⋮]는 같은 메뉴, [+ 새 세션]·보관함."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    for params in ({"r": "1"}, {"r": "2"}, {"b": "openrouter"}):
        sdui = _screen(client, owner, "admin.cc/repo", params).json()
        data = lists(client, owner, **params).json()
        rows = [n for n in walk(sdui) if n.get("type") == "list_item" and str(n.get("key", "")).startswith("s:")]
        assert [s["id"] for s in data["sessions"]] == [int(n["key"][2:]) for n in rows], params
        assert [(s["title"], s["detail"], s["filter"]) for s in data["sessions"]] == \
            [(n["headline"], n.get("supporting") or "", n["filter"]) for n in rows], params
        assert data["title"] == sdui["title"] and data.get("subtitle") == sdui.get("subtitle"), params
        assert data["fab"]["do"] == {"route": "admin.cc/new", "params": params}
        assert [a["label"] for a in data["actions"]] == [a.get("description") for a in sdui["actions"]], params
    rows = lists(client, owner, r=1).json()["sessions"]
    assert rows and [m["title"] for m in rows[0]["menu"]] == ["제목 바꾸기", "대화 링크 복사", "보관하기"]
    assert {r["state"] for r in rows} <= {"running", "unread", "done", "error"}


def test_session_list_swipe_archives_like_sdui(client):
    """밀어서 보관(DV-877): SDUI 세션 목록에서 밀리는 줄(swipe)만 밀리고, 확인 없이 보관 → 알림 [되돌리기] = 다시 열기.
    보관함 줄·답을 만드는 중인 줄은 밀리지 않는다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    for params in ({"r": "1"}, {"r": "2"}, {"b": "openrouter"}):
        sdui = _screen(client, owner, "admin.cc/repo", params).json()
        swiped = {int(n["key"][2:]) for n in walk(sdui) if n.get("type") == "list_item"
                  and str(n.get("key", "")).startswith("s:") and n.get("swipe")}
        data = lists(client, owner, **params).json()
        assert {s["id"] for s in data["sessions"] if s["swipe"]} == swiped, params
    states = {s["id"]: s["status"] for s in fake.sessions()}
    rows = lists(client, owner, r=1).json()["sessions"]
    assert any(not s["swipe"] for s in rows if states[s["id"]] in ("running", "queued")), "가짜 엔진에 돌고 있는 세션이 있어야 한다"
    assert all(not s["swipe"] for s in rows if states[s["id"]] in ("running", "queued"))
    row = next(s for s in rows if s["swipe"])
    assert row["swipe"] == {"icon": "archive", "label": "보관", "do": {"op": "archive", "args": {}}}
    r = do(client, owner, row["id"], "archive").json()
    assert r["toast"].startswith("보관했어요") and r["undo"]["label"] == "되돌리기"
    assert r["undo"]["do"]["op"] == "reopen" and ("close", row["id"], "keep") in fake.calls  # worktree는 남긴다
    assert all(not s["swipe"] for s in lists(client, owner, archive=1).json()["sessions"])


def test_session_list_search_finds_in_conversations(client):
    """q: SDUI 세션 목록 찾기(search 액션)와 같은 엔진 찾기 — 대화에 낱말이 있는 세션의 글 조각."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    data = lists(client, owner, r=1, q="가이드").json()
    assert data["q"] == "가이드" and data["hits"] == {"2": "…첫 줄은 ‘# Moonlet — 작업 가이드’예요"}
    assert "hits" not in lists(client, owner, r=1).json()


def test_archive_has_the_same_rows_as_sdui_archive(client):
    """보관함(DV-804): SDUI 보관함과 같은 세션·같은 안내 글. [다시 시작]은 꺼낸 뒤 그 대화를 연다(SDUI 보관함과 같다)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    for params in ({}, {"r": "1"}, {"b": "openrouter"}):
        sdui = _screen(client, owner, "admin.cc/archive", params).json()
        data = lists(client, owner, archive=1, **params).json()
        rows = [n for n in walk(sdui) if n.get("type") == "list_item" and str(n.get("key", "")).startswith("s:")]
        assert [s["id"] for s in data["sessions"]] == [int(n["key"][2:]) for n in rows], params
        # 통합 보관함(r·b 없음)은 아래 줄 앞에 레포 이름이 붙는다(LEADER-885) — SDUI 보관함(옛 앱)은 그대로
        where = (lambda s: next(x["name"] for x in fx.REPOS if x["id"] == s["repo_id"]) + " · ") if not params else (lambda s: "")
        by_id = {s["id"]: s for s in fake.sessions()}
        assert [(s["title"], s["detail"], s["filter"]) for s in data["sessions"]] == \
            [(n["headline"], where(by_id[int(n["key"][2:])]) + (n.get("supporting") or ""), n["filter"]) for n in rows], params
        assert data["title"] == sdui["title"] and data["intro"] in _texts(sdui), params
        assert "fab" not in data and data["actions"] == []
    rows = lists(client, owner, archive=1).json()["sessions"]
    sid = rows[0]["id"]  # 가짜 엔진의 보관 세션
    again = next(m for m in rows[0]["menu"] if m["title"] == "다시 시작")
    r = do(client, owner, sid, again["do"]["op"], **again["do"]["args"]).json()
    assert r["toast"] == "다시 열었어요" and r["open"] == {"route": "admin.cc/session", "params": {"s": str(sid)}}
    assert ("reopen", sid) in fake.calls
    assert lists(client, owner, archive=1, q="x").json()["q"] == "x"


def test_archive_everywhere_has_recent_rows(client, monkeypatch):
    """통합 보관함(LEADER-885, UX-228): r·b 없이 열면 모든 레포·레포 없는 대화의 보관 세션을 최근 대화 줄(recent_item)로 —
    아래 줄 앞에 레포 이름(레포 없는 대화는 엔진 이름), 최근 갱신이 위. 레포별 보관함(r·b)은 지금 모양(session_item) 그대로.
    [다시 시작]은 세션 번호로 부르니 그 세션(그 레포·엔진)을 연다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    older = fx._s(41, "옛 이미지 작업", "closed", "", 86400 * 5, repo=2)
    newer = fx._s(42, "어제 고친 버그", "closed", "", 86400, repo=2)
    # 엔진 순서가 최근순이 아니어도(older가 newer 앞) 최근 갱신이 위로 온다. 레포 없는 대화도 보관해 둔다
    monkeypatch.setattr(fx, "SESSIONS", [*fx.SESSIONS, older, newer])
    monkeypatch.setattr(fx, "CHAT_SESSION", {**fx.CHAT_SESSION, "id": 43, "status": "closed", "updated_at": fx.NOW - 3600})
    rows = lists(client, owner, archive=1).json()["sessions"]
    assert [r["id"] for r in rows] == [43, 42, 1, 41]
    one = {s["id"]: s for p in ({"r": "1"}, {"r": "2"}) for s in lists(client, owner, archive=1, **p).json()["sessions"]}
    for r in rows:
        if r["id"] == 43:
            assert r["detail"].startswith("OpenRouter 채팅 · ")
            continue
        assert r["detail"] == f"{'moonlet' if r['id'] == 1 else 'image-gen'} · {one[r['id']]['detail']}", r["id"]
        assert {k: v for k, v in r.items() if k not in ("detail", "asks")} == {k: v for k, v in one[r["id"]].items() if k != "detail"}
        assert r["asks"] == 0 and "asks" not in one[r["id"]]
    assert rows[1]["detail"] == "image-gen · 1일 전" and "image-gen" in rows[1]["filter"]
    # 다시 시작 → 그 세션을 연다
    again = next(m for m in rows[1]["menu"] if m["title"] == "다시 시작")
    r = do(client, owner, 42, again["do"]["op"], **again["do"]["args"]).json()
    assert r["open"] == {"route": "admin.cc/session", "params": {"s": "42"}} and ("reopen", 42) in fake.calls


def test_list_of_missing_repo(client):
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    data = lists(client, owner, r=99).json()
    assert data["sessions"] == [] and data["empty"]["title"] == "목록에서 뺀 레포예요"


# ── 새 세션(DV-804) ──

def new(client, headers, **params):
    return client.get("/api/cc/new", params=params, headers=headers)


def test_new_owner_only_and_engine_off(client):
    owner = login(client, OWNER)
    assert new(client, owner).json()["off"] is True  # conftest: 엔진 없음
    client.app.state.cc = FakeEngine()
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    assert new(client, login(client, FAMILY), r=1).status_code == 403


def test_new_engine_error_is_a_reason_not_500(client, monkeypatch):
    """LEADER-843: 엔진이 오류를 내면(운영 11-12~13 세션 목록 500 4번) 새 세션 화면은 500이 아니라 그 이유로 거절한다 — 새 데이터 길·SDUI 둘 다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()

    def broken(*a, **k):
        raise EngineError("error", "엔진 오류 500", 500)
    monkeypatch.setattr(fake, "sessions", broken)  # 새 앱(v=2)은 레포 줄 순서를 세션 목록으로 정한다
    r = new(client, owner, v=2)
    assert r.status_code == 400 and r.json()["detail"] == "엔진 오류 500"
    monkeypatch.setattr(fake, "repos", broken)
    r = _screen(client, owner, "admin.cc/new")
    assert r.status_code == 400 and r.json()["detail"] == "엔진 오류 500"


def test_new_session_has_the_same_parts_as_sdui_new(client):
    """새 세션: SDUI admin.cc/new와 같은 제목·부제·에이전트 칩·인사 글·입력창(채운 글·칩 글)·[+] 예약으로. 레포 없는 옛 링크는 레포 칩도."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    cont = {"r": "1", "p": "https://moonlet.example/tf/LEADER-1", "tf": "LEADER-1", "title": "이어 얘기"}
    for params in ({"r": "1"}, {"r": "2"}, {}, cont):
        sdui = _screen(client, owner, "admin.cc/new", params).json()
        data = new(client, owner, **params).json()
        assert data["title"] == sdui["title"] and data.get("subtitle") == sdui.get("subtitle"), params
        chips = {n["id"]: n for n in walk(sdui) if n.get("type") == "chips"}
        assert [(a["id"], a["label"]) for a in data["agents"]] == \
            [(o["value"], o["label"]) for o in chips["backend"]["options"]], params
        assert data["agent"] == chips["backend"]["value"], params
        if "r" in params:
            assert data["repos"] is None and data["draft"] is True
        else:
            assert [(r["id"], r["label"]) for r in data["repos"]] == [(o["value"], o["label"]) for o in chips["repo"]["options"]]
            assert data["repo"] == chips["repo"]["value"] and data["draft"] is False
        texts = _texts(sdui)
        assert data["greeting"]["title"] in texts and data["greeting"]["note"] in texts, params
        c = sdui["composer"]
        assert data["composer"]["placeholder"] == c["placeholder"] and data["composer"]["value"] == c.get("value", ""), params
        assert [t["label"] for t in data["composer"]["tools"] or []] == [t["label"] for t in c.get("tools") or []], params
        assert [p["title"] for p in data["composer"]["plus"]] == ["이 프롬프트를 예약으로"]
        assert data["composer"]["plus"][0]["do"] == {"op": "to_schedule", "args": {"r": int(params["r"])} if "r" in params else {}}
        assert data["topics"] == sdui["topics"]
    data = new(client, owner, **cont).json()
    assert data["start"] == {"r": 1, "tf": "LEADER-1", "title": "이어 얘기"} and data["composer"]["value"].endswith(" ")
    assert new(client, owner, r=1).json()["start"] == {"r": 1}


def test_new_chips_call_the_sdui_draft_and_start(client):
    """칩의 동작은 SDUI 새 세션 액션 그대로(draft·switch_repo·strict) — 앱이 /api/ui/action으로 부르고 데이터를 다시 받는다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    model, branch = new(client, owner, r=1).json()["composer"]["tools"]
    assert model["label"] == "Opus 5.5 (1M) · 중간" and model["op"] == "draft" and model["note"] == "첫 메시지부터 이 모델로 해요."
    assert branch["label"] == "main" and branch["worktree"]["do"] == {"op": "draft", "args": {"wt": "1"}}
    assert all(b["do"] is None or b["do"]["op"] == "switch_repo" for b in branch["branches"])
    assert branch["strict"]["do"]["op"] == "strict" and branch["strict"]["do"]["args"]["r"] == 1
    act = lambda name, **a: action(client, owner, "admin.cc/new", name, params={"r": "1"}, args=a, form={"backend": "claude"})  # noqa: E731
    assert act(model["op"], model="opus", effort="high").json()["effects"] == [{"type": "reload"}]
    act("draft", **branch["worktree"]["do"]["args"])
    model, branch = new(client, owner, r=1).json()["composer"]["tools"]
    assert (model["label"], branch["label"]) == ("opus · 높음", "새 worktree")
    assert branch["worktree"]["title"] == "레포 폴더에서 시작" and branch["worktree"]["icon"] == "account_tree"
    r = action(client, owner, "admin.cc/new", "start", params={"r": "1"}, args=new(client, owner, r=1).json()["start"],
               form={"text": "x", "backend": "claude", "files": []}).json()["effects"]
    assert r[0] == {"type": "back"} and r[1]["route"] == "admin.cc/session"
    assert ("create_session", 1, "x", [], {"model": "opus", "effort": "high", "worktree": True}) in fake.calls
    # Kimi Code: 노력은 못 고르고 보이기만(SDUI 노력 줄 "이 에이전트에서는 못 바꿔요")
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "kimi"})
    kimi = new(client, owner, r=1).json()["composer"]["tools"][0]
    assert kimi["label"] == "K2.8 Preview · 최대" and kimi["effort_locked"] == "기본 · 최대"
    # OpenCode: 모델은 찾기가 있는 고르기 화면(SDUI 그대로)
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, form={"backend": "opencode"})
    oc = new(client, owner, r=1).json()["composer"]["tools"][0]
    assert oc["do"] == {"route": "admin.cc/models", "params": {"b": "opencode", "r": "1"}}


def test_new_chat_and_no_repos(client):
    """레포 없는 backend(openrouter)는 SDUI new_chat과 같은 모델 줄·인사, start 인자는 b·m. 레포가 하나도 없으면 [레포 관리]."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    sdui = _screen(client, owner, "admin.cc/new", {"b": "openrouter"}).json()
    data = new(client, owner, b="openrouter").json()
    assert data["title"] == sdui["title"] and data["greeting"]["title"] in _texts(sdui) and data["greeting"]["icon"] == "chat"
    line = next(n for n in walk(sdui) if n.get("type") == "list_item" and n.get("overline") == "모델")
    assert (data["model"]["name"], data["model"]["id"]) == (line["headline"], line["supporting"])
    assert data["model"]["do"] == {"route": "admin.cc/models", "params": {"b": "openrouter", "m": line["supporting"]}}
    assert data["start"] == {"b": "openrouter", "m": line["supporting"]}
    assert data["composer"]["placeholder"] == sdui["composer"]["placeholder"]
    assert new(client, owner, b="openrouter", m="qwen/qwen3-32b").json()["start"]["m"] == "qwen/qwen3-32b"
    fake.repos_ = []
    empty = new(client, owner).json()
    assert empty["need_repo"] == {"title": "먼저 세션을 열 레포를 등록해 주세요", "label": "레포 관리",
                                  "do": {"route": "admin.cc/repos", "params": {}}}
    # 새 앱(v=2, LEADER-791): [레포 추가] → 레포 추가 시트(앱이 add=1을 가로챈다)
    assert new(client, owner, v=2).json()["need_repo"] == {"title": "먼저 세션을 열 레포를 등록해 주세요", "label": "레포 추가",
                                                         "do": {"route": "admin.cc/repos", "params": {"add": "1"}}}


# ── 그리핀 도메인 데이터·전용 동작(DV-924) ──

def test_state_matches_the_new_view(client):
    """GET /api/cc/state: 옛 새 세션 화면(v=2)과 같은 레포 순서·에이전트·모델 칩 글. 집주인만, 엔진이 꺼져 있으면 off."""
    owner = login(client, OWNER)
    ui_cc._DRAFTS.clear()  # 앞 시험이 옛 길에서 고른 draft가 옛 화면 칩 글을 바꾸지 않게
    assert client.get("/api/cc/state", headers=owner).json() == {"v": 1, "off": True, "repos": [], "backends": [], "sessions": []}
    fake = client.app.state.cc = FakeEngine()
    fake.repos_ = list(reversed(fx.REPOS))
    st = client.get("/api/cc/state", headers=owner).json()
    old = new(client, owner, v=2).json()
    assert [(r["id"], r["name"], r["path"]) for r in st["repos"]] == [(r["id"], r["name"], r["path"]) for r in old["repo_line"]["items"]]
    in_repo = [b for b in st["backends"] if b["pick"] == "repo"]
    assert [(b["name"], b["label"]) for b in in_repo] == [(a["id"], a["label"]) for a in old["agents"]]
    claude = next(b for b in in_repo if b["name"] == "claude")
    assert claude["agent"] is True and claude["model"] == old["composer"]["tools"][0]
    assert next(b for b in in_repo if b["name"] == "opencode")["model"]["do"] == {"route": "admin.cc/models", "params": {"b": "opencode"}}
    assert all("model" not in b for b in st["backends"] if b["pick"] != "repo")
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    assert client.get("/api/cc/state", headers=login(client, FAMILY)).status_code == 403


LABELS = Path(__file__).parents[2] / "client/shared/ui/src/jvmTest/resources/griffin/new-model-labels.json"


def test_new_model_labels_fixture_for_the_app():
    """새 앱은 고른 모델·노력으로 모델 칩 글을 제가 만든다(DV-924, Kotlin ComposerTool.picked). 그 시험의 기대값은 이 서버 글이다 —
    서버 글 규칙(model_sheet_data·model_chip_label)이 바뀌면 여기서 걸린다: 고정본을 지우고 이 시험을 다시 돌려 새로 쓰고, 앱 쪽도 맞춘다."""
    out = {}
    for b in fx.BACKENDS:
        if b.get("pick") != "repo" or not (choices := ui_cc.model_choices(b)):
            continue
        picks = []
        for c in choices:
            for e in c["efforts"]:
                t = cc_view.model_sheet_data({"model": c["id"], "effort": e}, choices, note=cc_view.NEW_MODEL_NOTE, act="draft")
                picks.append([c["id"], e, t["label"], t["effort_shown"], t["effort_locked"], t["effort_base"]])
        out[b["name"]] = {"tool": cc_view.backend_data(b)["model"], "picks": picks}
    if not LABELS.exists():
        LABELS.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    assert json.loads(LABELS.read_text()) == out


def test_repo_git_is_the_branch_chip(client):
    """GET /api/cc/repos/{id}/git: 옛 화면 브랜치 칩과 같은 글·시트 줄. 새 worktree 글·worktree 줄 재료(top·here). git 아님 → git false."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    g = client.get("/api/cc/repos/1/git", headers=owner).json()
    branch = new(client, owner, r=1).json()["composer"]["tools"][1]
    assert g["git"] is True and g["tool"]["label"] == branch["label"] == "main"
    assert g["tool"]["branches"] == branch["branches"] and g["tool"]["strict"] == branch["strict"] and g["tool"]["worktree"] is None
    assert g["new_label"] == "새 worktree" and g["top"] is True and g["here"] == "지금 브랜치 main에서 그대로"
    assert client.get("/api/cc/repos/2/git", headers=owner).json()["new_label"] == "새 worktree · strict"
    fake.git_ = {"git": False}
    assert client.get("/api/cc/repos/1/git", headers=owner).json() == {"git": False}
    client.app.state.cc = FakeEngine(off=True)
    assert client.get("/api/cc/repos/1/git", headers=owner).json()["detail"] == "세션 엔진이 꺼져 있어요"


def test_switch_branch(client):
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    r = client.post("/api/cc/repos/1/switch", json={"branch": "dev"}, headers=owner)
    assert r.json() == {"toast": "레포 폴더를 dev 브랜치로 바꿨어요"} and ("repo_switch", 1, "dev") in fake.calls
    assert client.post("/api/cc/repos/1/switch", json={}, headers=owner).status_code == 400


def test_start_session_carries_the_picks(client):
    """POST /api/cc/sessions: 몸통의 에이전트·모델·노력·worktree·파일·이어 얘기(tf)로 연다 — 서버 draft를 읽지 않는다. 같은 cid면 세션 하나."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    action(client, owner, "admin.cc/new", "draft", params={"r": "1"}, args={"model": "sonnet"}, form={"backend": "claude"})  # 옛 길의 draft
    go_ = lambda **b: client.post("/api/cc/sessions", json=b, headers=owner)  # noqa: E731
    r = go_(repo_id=1, text="x", model="opus", effort="high", worktree=True, files=["st_1"], cid="c1")
    assert r.json() == {"session": {"id": 9}}
    key = next(c[4]["cid"] for c in fake.calls if c[0] == "create_session")
    assert key.endswith(":c1") and key.split(":")[0].isdigit()  # 사용자마다 따로인 요청 ID를 엔진에 넘긴다(#590)
    assert ("create_session", 1, "x", ["st_1"], {"model": "opus", "effort": "high", "worktree": True, "cid": key}) in fake.calls
    # 다시 온 같은 cid: 기억은 엔진이 한다(#590) — 서버는 엔진이 붙인 again을 그대로 넘긴다
    assert go_(repo_id=1, text="x", model="opus", effort="high", worktree=True, files=["st_1"], cid="c1").json() == \
        {"session": {"id": 9}, "again": True}
    go_(repo_id=2, text="y", backend="codex", tf="LEADER-1", title="이어")
    assert ("create_session", 2, "y", [], {"backend": "codex", "tf_root": "LEADER-1", "title": "이어"}) in fake.calls
    go_(text="z", backend="openrouter", model="qwen/qwen3-32b")
    assert ("create_session", 0, "z", [], {"backend": "openrouter", "model": "qwen/qwen3-32b"}) in fake.calls
    assert go_(repo_id=1, text=" ").json()["detail"] == "첫 메시지를 적거나 파일을 붙여 주세요"
    assert go_(text="x").json()["detail"] == "레포를 골라 주세요"
    client.app.state.cc = FakeEngine(off=True)
    r = go_(repo_id=1, text="x", cid="c2")
    assert r.status_code == 503 and r.json()["detail"] == "세션 엔진이 꺼져 있어요"  # 열렸는지 모름 — 같은 cid로 다시 보내도 된다(#590)


def test_start_session_errors_and_lookup_by_cid(client, monkeypatch):
    """#590: 거절은 상태로 가른다(400 몸통 · 409 같은 cid에 다른 내용 · 503 엔진에 못 닿음), 결과는 cid로 다시 본다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    go_ = lambda **b: client.post("/api/cc/sessions", json=b, headers=owner)  # noqa: E731
    look = lambda cid: client.get(f"/api/cc/commands/{cid}", headers=owner)  # noqa: E731
    r = look("c9")
    assert r.status_code == 404  # 아직 아무것도 안 열었다 — 다시 보내도 겹치지 않는다
    assert go_(repo_id=1, text="x", cid="c9").json() == {"session": {"id": 9}}
    assert look("c9").json() == {"state": "done", "session": {"id": 9}}
    assert go_(repo_id=1, text=" ").status_code == 400

    def conflict(*a, **k):
        raise EngineError("command_conflict", "같은 요청 번호로 다른 내용이 왔어요. 새로 보내 주세요", 409)
    monkeypatch.setattr(fake, "create_session", conflict)
    r = go_(repo_id=1, text="다른 글", cid="c9")
    assert r.status_code == 409 and r.json()["detail"] == "같은 요청 번호로 다른 내용이 왔어요. 새로 보내 주세요"
    client.app.state.cc = FakeEngine(off=True)
    assert look("c9").status_code == 503


def test_new_view_logs_its_steps(client, caplog):
    """옛 새 세션 화면·새 데이터 길은 단계별 시간을 로그 한 줄로 남긴다(DV-924 — 반영 전후를 이 줄로 잰다)."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    with caplog.at_level("INFO", logger="moonlet_server.cc_view"):
        new(client, owner, r=1, v=2)
        client.get("/api/cc/state", headers=owner)
        client.get("/api/cc/repos/1/git", headers=owner)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("cc 시간")]
    assert re.fullmatch(r"cc 시간 new repos=\d+ backends=\d+ sessions=\d+ tools=\d+", lines[0])
    assert re.fullmatch(r"cc 시간 state repos=\d+ backends=\d+ sessions=\d+ schedules=\d+ previews=\d+", lines[1])
    assert re.fullmatch(r"cc 시간 git r=1 git=\d+", lines[2])


def test_new_repo_line_for_new_app(client):
    """v=2 앱(LEADER-791, UX-162): 레포 칩·부제 대신 레포 줄(지금 레포 + 시트의 레포들, 홈 레포 탭과 같은 순서).
    r이 없으면(최근 대화 [+ 새 대화]) 최근에 일한 레포로 열고, r을 붙인 것과 같은 draft·아랫줄 칩·start를 준다.
    옛 앱(v 없음)의 r 없는 옛 링크는 지금처럼 레포 칩(엔진 순서 첫 레포)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    fake.repos_ = list(reversed(fx.REPOS))  # 엔진 순서 첫 레포(image-gen)와 최근에 일한 레포(moonlet)를 다르게
    first = fake.repos_[0]["id"]
    home = lists(client, owner, v=4).json()["repos"]
    recent = home[0]["id"]
    assert recent != first, "엔진 순서 첫 레포와 최근 레포가 달라야 기본 레포를 맞대 볼 수 있다"
    data = new(client, owner, v=2).json()
    line = data["repo_line"]
    assert (line["id"], line["name"]) == (str(recent), home[0]["name"])
    assert line["path"] == next(r["path"] for r in fx.REPOS if r["id"] == recent)
    assert [(i["id"], i["name"]) for i in line["items"]] == [(str(r["id"]), r["name"]) for r in home]
    assert data["repos"] is None and data["subtitle"] is None and data["draft"] is True
    same = new(client, owner, r=recent, v=2).json()
    assert data["start"] == same["start"] == {"r": recent}
    assert data["composer"]["tools"] == same["composer"]["tools"] and data["composer"]["tools"]
    assert data["composer"]["plus"][0]["do"]["args"] == {"r": recent}
    # r이 있으면 그 레포가 레포 줄 — 시트에서 고르면 앱이 r을 바꿔 다시 받는다
    other = new(client, owner, r=first, v=2).json()["repo_line"]
    assert other["id"] == str(first) and other["items"] == line["items"]
    # 옛 앱: 지금 그대로(엔진 순서 첫 레포 칩)
    old = new(client, owner).json()
    assert "repo_line" not in old and old["repo"] == str(first) and old["draft"] is False
    assert new(client, owner, r=1).json()["subtitle"] == "moonlet"


def test_schedule_empty_opens_repo_add(client):
    """예약 작업·예약 만들기의 빈 화면(레포 없음) 버튼은 레포 추가(add=1 — 새 앱은 시트, 옛 앱은 레포 관리의 '레포 추가' 칸, LEADER-791)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine(schedules=[])
    fake.repos_ = []
    add = {"route": "admin.cc/repos", "params": {"add": "1"}}
    for route in ("admin.cc/schedules", "admin.cc/schedule/edit"):
        button = page(client, owner, route).json()["empty"]["button"]
        assert (button["label"], button["do"]) == ("레포 추가", add), route


# ── 작은 화면들(DV-804): 제목 바꾸기·세션 보관·레포 관리·세션 메뉴 ──

def page(client, headers, route, **params):
    return client.get("/api/cc/page", params={"route": route, **params}, headers=headers)


def strings(x) -> set[str]:
    """JSON 안 모든 글(키 빼고 값만)."""
    if isinstance(x, dict):
        return set().union(*(strings(v) for v in x.values()))
    if isinstance(x, list):
        return set().union(*(strings(v) for v in x))
    return {x} if isinstance(x, str) else set()


def korean(x) -> set[str]:
    return {s for s in strings(x) if re.search("[가-힣]", s)}


def test_page_owner_only_unknown_route_and_engine_off(client):
    owner = login(client, OWNER)
    assert page(client, owner, "admin.cc/repos").json() == {"v": 1, "off": True, "title": "레포 관리", "topics": ["admin.cc"]}
    client.app.state.cc = FakeEngine()
    assert page(client, owner, "admin.cc/nope").status_code == 404  # 네이티브로 그리지 않는 화면 → 앱은 SDUI로
    assert page(client, owner, "admin.cc/rename").status_code == 400  # s 없음
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    assert page(client, login(client, FAMILY), "admin.cc/repos").status_code == 403


def test_pages_say_the_same_as_sdui(client):
    """화면에 보일 글(한글이 든 값 — 제목·안내·줄·확인 문구)이 모두 같은 SDUI 화면에 있고, 갱신 주제도 같다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    for route, params in (("admin.cc/rename", {"s": "2"}), ("admin.cc/close", {"s": "3"}), ("admin.cc/close", {"s": "7"}),
                          ("admin.cc/close", {"s": "2"}), ("admin.cc/repos", {}), ("admin.cc/menu", {"s": "2"}),
                          ("admin.cc/menu", {"s": "1"}), ("admin.cc/options", {"s": "3"}), ("admin.cc/options", {"s": "10"}),
                          ("admin.cc/models", {"b": "openrouter", "m": "deepseek/deepseek-chat"}),
                          ("admin.cc/models", {"b": "openrouter", "s": "10", "q": "gemini"})):
        sdui = _screen(client, owner, route, params).json()
        data = page(client, owner, route, **params).json()
        assert data["title"] == sdui["title"] and data["topics"] == sdui["topics"], (route, params)
        assert korean(data) <= strings(sdui), (route, params, korean(data) - strings(sdui))
    rename = page(client, owner, "admin.cc/rename", s="2").json()["rename"]
    field = next(n for n in walk(_screen(client, owner, "admin.cc/rename", {"s": "2"}).json()) if n.get("type") == "text_field")
    assert rename["value"] == field["value"]
    dirty = page(client, owner, "admin.cc/close", s="3").json()["close"]
    assert dirty["remove"] is None and dirty["warn"] and dirty["worktree"]["warn"] and dirty["worktree"]["files"]
    assert dirty["keep"] == {"op": "archive", "args": {"worktree": "keep"}}
    clean = page(client, owner, "admin.cc/close", s="7").json()["close"]
    assert clean["remove"] == {"op": "archive", "args": {"worktree": "remove"}} and not clean["warn"]
    repos = page(client, owner, "admin.cc/repos").json()["repos"]
    assert [r["name"] for r in repos["items"]] == ["moonlet", "image-gen"] and repos["empty"] is None
    assert repos["items"][0]["delete"]["op"] == "delete" and repos["items"][0]["delete"]["args"] == {"id": 1}
    menu = page(client, owner, "admin.cc/menu", s="1").json()["menu"]
    assert [m["title"] for m in menu] == ["제목 바꾸기", "대화 링크 복사", "다시 시작"] and menu[2]["do"]["op"] == "reopen"
    # 모델·effort: 칩 값·고른 값이 SDUI chips와 같다
    opts = page(client, owner, "admin.cc/options", s="3").json()["options"]
    chips = {n["id"]: n for n in walk(_screen(client, owner, "admin.cc/options", {"s": "3"}).json()) if n.get("type") == "chips"}
    for key, value in (("models", "model"), ("efforts", "effort")):
        assert [(c["id"], c["label"]) for c in opts[key]] == [(o["value"], o["label"]) for o in chips[value]["options"]]
        assert opts[value] == chips[value]["value"]
    prompt = page(client, owner, "admin.cc/options", s="10").json()["prompt"]
    assert prompt["model"]["do"] == {"route": "admin.cc/models", "params": {"b": "openrouter", "s": "10"}}
    # 모델 고르기: 줄·고른 표시가 SDUI list_item과 같고, 누르면 pick
    q = {"b": "openrouter", "s": "10", "q": "gemini"}
    models = page(client, owner, "admin.cc/models", **q).json()["models"]
    sdui_items = [n for n in walk(_screen(client, owner, "admin.cc/models", q).json()) if n.get("type") == "list_item"]
    rows = [i for g in models["groups"] for i in g["items"]]
    assert [(i["name"], i["detail"], i["current"]) for i in rows] == \
        [(n["headline"], n["supporting"], bool(n.get("trailing"))) for n in sdui_items]
    assert models["q"] == "gemini" and rows[0]["do"]["op"] == "pick" and "model" in rows[0]["do"]["args"]


def test_page_actions_are_the_sdui_actions(client):
    """동작은 그 route의 SDUI 액션 그대로 — 앱은 form(제목·경로)을 실어 /api/ui/action을 부른다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    r = action(client, owner, "admin.cc/rename", "rename", params={"s": "2"}, form={"title": "새 제목"}).json()["effects"]
    assert r[0] == {"type": "back"} and r[1]["message"] == "제목을 바꿨어요"
    assert ("rename", 2, "새 제목") in fake.calls
    r = action(client, owner, "admin.cc/repos", "add", form={"path": "/Users/stella/workspace/x", "name": ""}).json()["effects"]
    assert r[-1] == {"type": "reload"}
    assert "x" in [i["name"] for i in page(client, owner, "admin.cc/repos").json()["repos"]["items"]]
    clean = page(client, owner, "admin.cc/close", s="7").json()["close"]
    r = action(client, owner, "admin.cc/close", "archive", params={"s": "7"}, args=clean["remove"]["args"]).json()["effects"]
    assert [e["type"] for e in r] == ["back", "back", "toast"]
    assert any(c[0] == "close" and c[1] == 7 for c in fake.calls)
    r = action(client, owner, "admin.cc/options", "options", params={"s": "3"}, form={"model": "sonnet", "effort": "high"}).json()["effects"]
    assert r[-1] == {"type": "reload"}
    r = action(client, owner, "admin.cc/models", "search", params={"b": "openrouter", "s": "10"}, form={"q": "gpt"}).json()["effects"]
    assert r[-1]["route"] == "admin.cc/models" and r[-1]["params"]["q"] == "gpt"


def test_schedule_pages_say_the_same_as_sdui(client):
    """예약 목록·상세(DV-804): 글·줄·버튼이 SDUI 화면과 같고, 동작은 그 route의 SDUI 액션(pause 등)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine(schedules=fx.SCHEDULES)
    for route, params in (("admin.cc/schedules", {}), ("admin.cc/schedules", {"r": "1"}), ("admin.cc/schedules", {"r": "99"}),
                          ("admin.cc/schedule", {"id": "1"}), ("admin.cc/schedule", {"id": "2"}), ("admin.cc/schedule", {"id": "77"})):
        sdui = _screen(client, owner, route, params).json()
        data = page(client, owner, route, **params).json()
        assert data["title"] == sdui["title"] and data["topics"] == sdui["topics"], (route, params)
        assert data.get("subtitle") == sdui.get("subtitle"), (route, params)
        assert korean(data) <= strings(sdui), (route, params, korean(data) - strings(sdui))
    # 목록: 줄(이름·아래 줄)이 SDUI list_item과 같은 순서, 레포를 정하면 묶음 머리가 없다
    every = page(client, owner, "admin.cc/schedules").json()
    rows = [i for g in every["schedules"]["groups"] for i in g["items"]]
    sdui_items = [n for n in walk(_screen(client, owner, "admin.cc/schedules", {}).json()) if n.get("type") == "list_item"]
    assert [(i["name"], i["detail"]) for i in rows] == [(n["headline"], n["supporting"]) for n in sdui_items]
    assert all(g["title"] for g in every["schedules"]["groups"]) and every["actions"][0]["do"]["route"] == "admin.cc/schedule/edit"
    one = page(client, owner, "admin.cc/schedules", r="1").json()
    assert [g["title"] for g in one["schedules"]["groups"]] == [None] and one["actions"][0]["do"]["params"] == {"r": "1"}
    assert page(client, owner, "admin.cc/schedules", r="99").json()["empty"]["button"]["label"] == "예약 만들기"
    # 상세: 일시정지 카드 · [재개] · 지운 예약은 빈 상태
    paused = page(client, owner, "admin.cc/schedule", id="2").json()
    assert paused["schedule"]["paused"] and paused["schedule"]["pause"]["label"] == "재개"
    assert paused["schedule"]["pause"]["do"] == {"op": "pause", "args": {"paused": False}}
    assert page(client, owner, "admin.cc/schedule", id="77").json()["empty"]["title"] == "지운 예약이에요"
    one = page(client, owner, "admin.cc/schedule", id="1").json()["schedule"]
    assert one["runs"] and one["runs"][0]["do"]["route"] == "admin.cc/session" and one["delete"]["confirm"]
    r = action(client, owner, "admin.cc/schedule", "pause", params={"id": "1"}, args={"paused": True})
    assert r.status_code == 200 and ("update_schedule", 1, {"paused": True}) in fake.calls


def test_schedule_edit_page_says_the_same_as_sdui(client):
    """예약 만들기·고치기(DV-804): 글·칩이 SDUI 폼과 같고, form을 실어 POST로 다시 받으면 SDUI 액션 preview처럼 그 값으로 다시 그린다."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine(schedules=fx.SCHEDULES)
    for params in ({"r": "1"}, {}, {"id": "1"}, {"id": "3"}, {"id": "77"}):
        sdui = _screen(client, owner, "admin.cc/schedule/edit", params).json()
        data = page(client, owner, "admin.cc/schedule/edit", **params).json()
        assert data["title"] == sdui["title"] and data["topics"] == sdui["topics"], params
        assert data.get("subtitle") == sdui.get("subtitle"), params
        assert korean(data) <= strings(sdui), (params, korean(data) - strings(sdui))
    edit = page(client, owner, "admin.cc/schedule/edit", id="1").json()
    e = edit["schedule_edit"]
    assert e["repos"] is None and e["form"]["name"] == "아침 커밋 요약" and e["form"]["kind"] == "daily"
    assert e["form"]["ampm"] == "am" and e["form"]["h12"] == "9" and e["time"]["value"] == "오전 9:00"
    assert e["preview"]["title"] and e["model"]["label"] == "모델 · 노력" and edit["actions"][0]["do"] == {"op": "save", "args": {}}
    new = page(client, owner, "admin.cc/schedule/edit").json()["schedule_edit"]
    assert new["repos"] and new["form"]["repo"] == new["repos"][0]["id"]
    # 칩을 고르면: 지금 form으로 다시 — 매주는 요일 칩, 오후 3시, 에이전트를 바꾸면 모델·노력은 그 에이전트 기본
    form = {**e["form"], "days": ["1", "3"], "kind": "weekly", "ampm": "pm", "h12": "3"}
    r = client.post("/api/cc/page", headers=owner, json={"route": "admin.cc/schedule/edit", "params": {"id": "1"}, "form": form})
    w = r.json()["schedule_edit"]
    assert r.status_code == 200 and w["days"] and w["days_value"] == ["1", "3"] and w["time"]["value"] == "오후 3:00"
    r = client.post("/api/cc/page", headers=owner, json={"route": "admin.cc/schedule/edit", "params": {"id": "1"},
                                                          "form": {**form, "backend": "grok"}, "args": {"agent": "1"}})
    g = r.json()["schedule_edit"]
    assert g["form"]["backend"] == "grok" and g["form"]["model"] == "" and g["form"]["effort"] == ""
    assert client.post("/api/cc/page", headers=owner, json={"route": "admin.cc/nope"}).status_code == 404
    # [저장]은 SDUI 액션 save 그대로
    eff = action(client, owner, "admin.cc/schedule/edit", "save", params={"id": "1"}, form=form).json()["effects"]
    assert eff[0] == {"type": "back"} and any(c[0] == "update_schedule" and c[2]["cron"] == "0 15 * * 1,3" for c in fake.calls)


def test_turn_end_without_values_draws_no_status_line():
    """보일 값이 없는 턴 끝(#594): 상태 줄은 빠지고 [복사]·[다시 받기] 줄은 그 자리 그대로 — 앱 줄과 SDUI 노드 모두."""
    from moonlet_server import cc_view
    from moonlet_server.ui.screens.cc import chat

    events = [
        {"kind": "user", "seq": 1, "data": {"text": "해 줘"}},
        {"kind": "text", "seq": 2, "data": {"text": "했어"}},
        {"kind": "turn_end", "seq": 3, "data": {"status": "ok"}},
        {"kind": "user", "seq": 4, "data": {"text": "또"}},
        {"kind": "text", "seq": 5, "data": {"text": "또 했어"}},
        {"kind": "turn_end", "seq": 6, "data": {"status": "ok", "duration_ms": 9000}},
    ]
    keys = ["ev:1", "ev:2", "copy:3", "ev:4", "ev:5", "copy:6", "ev:6"]
    items = cc_view.chat(events, regen=True)
    assert [i["key"] for i in items] == keys
    assert [i["type"] for i in items if i["key"].startswith("copy:")] == ["copy", "copy"] and items[5]["regen"] is True
    assert items[-1]["text"] == "9초"
    nodes = chat(events, regen={"op": "regen"})
    assert [n["key"] for n in nodes] == keys and nodes[-1]["text"] == "9초"


def test_answer_ref_on_copy_row_and_bubble_label():
    """[인용] 참조(LEADER-754): 답 복사 줄에 그 답 주소·라벨(꾸밈 뗀 맨글 앞 12글자 + …)을 싣고, 참조를 담은 내 말은 라벨만 링크 글로 보인다."""
    from moonlet_server import cc_view

    events = [
        {"kind": "user", "seq": 1, "data": {"text": "해 줘"}},
        {"kind": "text", "seq": 2, "data": {"text": "**어쩌구저쩌구** 이렇게\n\n- 했어 그리고 더"}},
        {"kind": "turn_end", "seq": 3, "data": {"status": "ok"}},
        {"kind": "user", "seq": 4, "data": {"text": "[어쩌구저쩌구 이렇게 했…](moonlet://griffin/7?m=3) 왜?"}},
        {"kind": "text", "seq": 5, "data": {"text": "짧은 [답]"}},
        {"kind": "turn_end", "seq": 6, "data": {"status": "ok"}},
    ]
    items = {i["key"]: i for i in cc_view.chat(events, sid=7, regen=True)}
    assert items["copy:3"]["url"] == "moonlet://griffin/7?m=3" and items["copy:3"]["label"] == "어쩌구저쩌구 이렇게 했…"
    assert items["copy:6"]["url"] == "moonlet://griffin/7?m=6" and items["copy:6"]["label"] == "짧은 답"  # 12글자 이하는 … 없이, 대괄호는 뺀다
    mine = items["ev:4"]
    assert mine["text"] == "어쩌구저쩌구 이렇게 했… 왜?"
    assert mine["links"] == [{"text": "어쩌구저쩌구 이렇게 했…", "url": "moonlet://griffin/7?m=3"}]
    assert all("url" not in i for i in cc_view.chat(events) if i["type"] == "copy")  # sid 없이 부르면 참조를 싣지 않는다


def test_last_at_predicts_time_divider_before_next_message(client):
    """last_at(LEADER-780): 앱이 보내자마자 띄우는 말풍선 위 구분선을 서버와 같은 조건으로 그리게 "앞 이벤트 시각"을 준다.
    도구 이벤트는 빼고 그리지 않는 이벤트(state 등)는 넣는다 — chat()이 다음 내 말 앞에서 견주는 값과 같아야 한다."""
    from moonlet_server import cc_view
    from moonlet_server.ui.screens import cc as ui

    base = 1_794_400_000.0
    events = [
        {"kind": "user", "seq": 1, "at": base, "data": {"text": "해 줘"}},
        {"kind": "text", "seq": 2, "at": base + 5, "data": {"text": "했어"}},
        {"kind": "turn_end", "seq": 3, "at": base + 6, "data": {"status": "ok"}},
        {"kind": "state", "seq": 4, "at": base + 9, "data": {}},
        {"kind": "tool", "seq": 5, "at": base + 99, "data": {"name": "Bash"}},
    ]
    at = cc_view.last_at(events)
    assert at == base + 9
    for gap, divider in ((60, False), (ui.GAP_SECONDS + 1, True)):
        nxt = [*events, {"kind": "user", "seq": 6, "at": at + gap, "data": {"text": "다음"}}]
        assert ("time:6" in [i["key"] for i in cc_view.chat(nxt)]) is divider, gap
    assert cc_view.last_at([]) is None
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    assert "last_at" in view(client, owner, 3).json()


# ── 작은 화면 동작의 전용 길(DV-957): 앱이 먼저 바꾸고, 실패하면 되돌린다 ──

def test_rename_op_returns_the_engine_title(client):
    """op/rename: 엔진 rename → 알림 + 엔진이 다듬은 제목의 세션 요약(앱이 먼저 바꾼 제목을 이것으로 맞춘다). 엔진 꺼짐은 400."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    r = do(client, owner, 3, "rename", title="새 제목")
    assert r.status_code == 200 and r.json()["toast"] == "제목을 바꿨어요"
    assert r.json()["session"]["id"] == 3 and r.json()["session"]["title"] == "새 제목"
    assert ("rename", 3, "새 제목") in fake.calls
    assert set(r.json()) == {"toast", "session"}  # back 없음 — 앱은 누르자마자 화면을 닫는다
    assert do(client, owner, 3, "nope").json()["detail"] == "없는 동작입니다"
    client.app.state.cc = FakeEngine(off=True)
    assert do(client, owner, 3, "rename", title="x").json()["detail"] == "세션 엔진이 꺼져 있어요"


def test_archive_op_carries_the_worktree_choice(client):
    """세션 보관 화면의 [보관(worktree 지우기)]도 op/archive로 — args worktree=remove만 지운다(옛 SDUI admin.cc/close archive와 같다)."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    r = do(client, owner, 7, "archive", worktree="remove").json()
    assert r["toast"].startswith("보관했어요") and r["undo"]["do"]["op"] == "reopen"
    do(client, owner, 7, "archive", worktree="nonsense")
    do(client, owner, 7, "archive")
    assert [c for c in fake.calls if c[0] == "close"] == [("close", 7, "remove"), ("close", 7, "keep"), ("close", 7, "keep")]


def test_repo_add_and_delete(client):
    """POST /api/cc/repos → 받은 레포(state 레포 줄과 같은 모양)·알림. DELETE /api/cc/repos/{id} → {}. 거절은 엔진 이유로 400."""
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    r = client.post("/api/cc/repos", json={"path": " /Users/stella/workspace/notes ", "name": ""}, headers=owner)
    assert r.json() == {"repo": {"id": "3", "name": "notes", "path": "/Users/stella/workspace/notes", "closed": 0},
                        "toast": "‘notes’를 등록했어요"}
    assert ("add_repo", "/Users/stella/workspace/notes", "") in fake.calls
    state = client.get("/api/cc/state", headers=owner).json()["repos"]
    assert next(x for x in state if x["id"] == "3") == r.json()["repo"]
    assert client.post("/api/cc/repos", json={"path": " "}, headers=owner).json()["detail"] == "폴더 경로를 적어 주세요"
    bad = client.post("/api/cc/repos", json={"path": "/Users/stella/srv/x"}, headers=owner)
    assert bad.status_code == 400 and "등록할 수 없어요" in bad.json()["detail"]
    assert client.delete("/api/cc/repos/2", headers=owner).json() == {} and ("delete_repo", 2) in fake.calls
    client.app.state.cc = FakeEngine(off=True)
    assert client.delete("/api/cc/repos/2", headers=owner).json()["detail"] == "세션 엔진이 꺼져 있어요"


def test_new_action_routes_are_owner_only(client):
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)
    other = login(client, FAMILY)
    assert client.post("/api/cc/repos", json={"path": "/x"}, headers=other).status_code == 403
    assert client.delete("/api/cc/repos/1", headers=other).status_code == 403
    assert do(client, other, 3, "rename", title="x").status_code == 403


def test_new_action_routes_announce(client):
    """새 길의 동작도 ui 알림(옛 앱)을 내고 cc 이벤트(새 앱 저장소 — 다른 기기)를 깨운다."""
    owner = login(client, OWNER)
    client.app.state.cc = FakeEngine()
    sent = []
    hub = client.app.state.hub
    orig = hub.broadcast

    async def spy(msg, user_ids=None):
        sent.append(msg)
        await orig(msg, user_ids=user_ids)
    hub.broadcast = spy
    try:
        # ui 알림은 붙어 있는 기기 중 권한 있는 사람에게만 간다(issue #831) — 집주인 기기를 붙여 둔다
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "token": owner["Authorization"].removeprefix("Bearer "),
                          "device_id": "device-cc-announce", "platform": "web"})
            assert ws.receive_json()["type"] == "ready"
            do(client, owner, 3, "rename", title="b")
            client.post("/api/cc/repos", json={"path": "/Users/stella/workspace/z"}, headers=owner)
            client.delete("/api/cc/repos/1", headers=owner)
    finally:
        hub.broadcast = orig
    assert [m["topics"] for m in sent if m.get("type") == "ui"] == [["admin.cc", "admin.cc:s:3"], ["admin.cc"], ["admin.cc"]]


def test_live_tick():
    """지금 턴의 경과가 1초마다 오르게(DV-1706): 엔진이 준 자리 표시 글·경과 초를 상태·작업 줄에 싣는다.
    글(text·label)은 옛 앱이 그대로 그리게 남기고, 옛 엔진(값 없음)이면 싣지 않는다."""
    live = {**fx.LIVE, "status_tpl": "도구 Bash · {t} · 하위 작업 1", "elapsed_s": 72}
    st = cc_view.live_data(live)["status"]
    assert st == {"text": "도구 Bash · 1분 12초 · 하위 작업 1", "tone": "live", "working": True,
                  "tpl": "도구 Bash · {t} · 하위 작업 1", "elapsed": 72}
    assert "tpl" not in cc_view.live_data(fx.LIVE)["status"]  # 옛 엔진
    bg = {**fx.BG_LIVE, "jobs": [{**fx.BG_LIVE["jobs"][0], "elapsed_s": 250}]}
    assert cc_view.live_data(bg)["jobs"] == [{"id": "b7x2", "label": "⚙ find / -name codex 2>/dev/null · 명령 · 4분 10초",
                                              "tpl": "⚙ find / -name codex 2>/dev/null · 명령 · {t}", "elapsed": 250}]
    assert "tpl" not in cc_view.live_data(fx.BG_LIVE)["jobs"][0]
    assert "tpl" not in cc_view.live_data({**fx.BG_LIVE, "status_tpl": "x {t}", "elapsed_s": 3})["status"]  # 답 끝 줄은 멈춘 줄
