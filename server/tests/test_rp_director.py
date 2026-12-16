"""롤플레이 디렉터 단계 ④(집주인 지시 LEADER-1409, 설계 AR-67, UX 명세 DV-14883 — 집주인 결정 UP-429 "A + 1"):
평행세계(세이브·불러오기·내 말풍선에서 갈라 내기)와 디렉터 패널.

- 엔진(ccengine/rpsave.py): 불러오기·갈라 내기는 늘 새 롤플레이 — 원본 대화는 읽기만, 그 지점 앞에서 보이던 내 말·답 줄을 새 세션에 옮겨 적고
  `rp fork`에 (옛 seq → 새 seq) 표를 준다. 새 세션 첫 턴은 옮겨 적은 대화를 맥락으로 붙인다. 디렉터는 `rp director`로 읽고 쓴다.
  (롤플레이 레포의 진짜 `tools/rp.py` 동작 — 그 턴 상태로 자르기·`## 디렉터` 형식 지키기 — 은 그 레포 test_rp.py Stage4가 본다)
- 서버: 대화 [⋮]에 디렉터·세이브 두 줄(롤플레이·열린 세션·대화 안만) · 화면 데이터 `branch` · op `branch` · SDUI 디렉터·세이브 화면.
"""

import json
from pathlib import Path

import pytest

import cc_fixtures as fx
from moonlet_server import cc_view
from moonlet_server.ccengine import rpsave
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.ui.screens import cc as ui
from test_api import OWNER, login
from test_ccengine import _bare_engine
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_nova import engine
from test_rp_nova import _git, rp_repo
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

# 엔진 시험용 가짜 롤플레이 도구: 받은 인자를 rp-calls.jsonl에 남기고, 하위 명령마다 진짜 rp.py와 같은 꼴의 JSON을 낸다
FAKE_RP = r'''
import json, pathlib, sys
a = sys.argv[1:]
root = pathlib.Path(__file__).resolve().parent.parent
with open(root / "rp-calls.jsonl", "a") as f:
    f.write(json.dumps(a, ensure_ascii=False) + "\n")
sid, cmd = a[a.index("--session") + 1], a[a.index("--session") + 2]
saves = root / "saves.json"
rows = json.loads(saves.read_text()) if saves.exists() else []
def opt(k):
    return a[a.index(k) + 1]
if cmd == "save":
    row = {"id": "s179740800000" + str(len(rows)), "turn": int(opt("--turn")), "cut": int(opt("--cut")), "head": opt("--head"), "at": 1797408000}
    saves.write_text(json.dumps(rows + [row]))
    snap = root / "plays" / sid / "saves" / row["id"]
    snap.mkdir(parents=True)
    (snap / "play.md").write_text("세이브")
    print(json.dumps(row))
elif cmd == "saves":
    print(json.dumps({"saves": rows[::-1]}))
elif cmd == "fork":
    p = root / "plays" / sid
    if (p / "play.md").exists():
        print("plays/" + sid + "/가 이미 있다", file=sys.stderr); sys.exit(1)
    p.mkdir(parents=True)
    (p / "play.md").write_text("갈라 냄 " + opt("--from"))
    (p / "map.json").write_text(pathlib.Path(opt("--map")).read_text())
    print(json.dumps({"session": sid, "turn": 0}))
elif cmd == "director":
    sets = [x.split("=", 1)[1] for x in a if x.startswith("--set=")]
    if any(s.startswith("적극성=9") for s in sets):
        print("적극성은 1~5", file=sys.stderr); sys.exit(2)
    print(json.dumps({"director": {"사건": "드물게", "sets": sets}, "play": True}))
'''


def _play_repo(tmp_path: Path) -> Path:
    root = rp_repo(tmp_path / "roleplay")
    (root / "tools" / "rp.py").write_text(FAKE_RP)
    return root


def _rp_calls(root: Path) -> list[list[str]]:
    f = root / "rp-calls.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def _engine_with_play(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    root = _play_repo(tmp_path)
    repo = e.store.add_repo("roleplay", str(root))
    sid = e.store.add_session(repo["id"], "비 오는 포장마차", "grok-4.7", None, backend="grok")["id"]
    (root / "plays" / str(sid)).mkdir()
    (root / "plays" / str(sid) / "play.md").write_text("# 설정\n")
    return e, root, sid


def _talk(e, sid, n, start=1):
    """턴 n개(내 말 · 캐릭터 답 · 턴 끝) → 내 말 seq 목록."""
    seqs = []
    for i in range(start, start + n):
        seqs.append(e.emit(sid, None, "user", {"text": f"말 {i}", **({"ooc": f"지시 {i}"} if i == 2 else {})})["seq"])
        e.emit(sid, None, "text", {"text": f"*서하가 웃었다.* 답 {i}. 이어지는 말", "uuid": "u", "session": "g"})
        e.emit(sid, None, "turn_end", {"status": "ok"})
    return seqs


# ── 엔진 ──

def test_branch_copies_visible_talk_and_leaves_original(cfg, tmp_path):  # noqa: F811
    e, root, sid = _engine_with_play(cfg, tmp_path)
    seqs = _talk(e, sid, 5)
    before = [(x["seq"], x["kind"], x["data"]) for x in e.store.session_events(sid, None, 400)]
    r = rpsave.branch(e, sid, seqs[3])  # 턴 4의 내 말 → 턴 3까지
    nid = r["session"]["id"]
    assert r["turn"] == 3 and r["session"]["title"] == "비 오는 포장마차 · 턴 3에서" and nid != sid
    assert [(x["seq"], x["kind"], x["data"]) for x in e.store.session_events(sid, None, 400)] == before  # 원본 대화 그대로
    new = e.store.session(nid)
    assert (new["backend"], new["model"], new["repo_id"], new["recover_pending"]) == ("grok", "grok-4.7", e.store.session(sid)["repo_id"],
                                                                                     rpsave.BRANCHED)
    evs = e.store.events_of(nid, ("user", "text", "notice"))
    assert [x["kind"] for x in evs] == ["user", "text"] * 3 + ["notice"]
    assert [x["data"]["text"] for x in evs if x["kind"] == "user"] == ["말 1", "말 2", "말 3"]
    assert evs[2]["data"]["ooc"] == "지시 2"  # OOC 지시도 옮긴다
    assert all("uuid" not in x["data"] for x in evs)  # 옛 대화의 갈라 내기 번호는 옮기지 않는다
    assert evs[-1]["data"]["branch"] == {"from": sid, "turn": 3} and "턴 3에서 갈라 낸" in evs[-1]["data"]["text"]
    # 롤플레이 도구: 원본 폴더에서, 옮겨 적은 내 말의 옛 seq → 새 seq 표로
    fork = [c for c in _rp_calls(root) if "fork" in c][-1]
    assert fork[fork.index("--from") + 1] == f"plays/{sid}"
    got = json.loads((root / "plays" / str(nid) / "map.json").read_text())
    assert {int(k): v for k, v in got.items()} == {seqs[i]: evs[2 * i]["seq"] for i in range(3)}
    assert e.menu_of(nid) == "roleplay" and rpsave.is_play(e, nid)
    # 첫 턴 맥락: 옮겨 적은 대화 · 갈라 낸 안내(표시 줄 앞만)
    ctx = rpsave.branch_context(e, nid)
    assert ctx.startswith("(Moonlet 안내) 이 롤플레이는 집주인이 앞 롤플레이의 턴 3에서 갈라 낸")
    assert "[집주인] 말 3" in ctx and "답 3" in ctx and "말 4" not in ctx and "갈라 낸 롤플레이예요" not in ctx


def test_branch_view_ignores_later_rewinds_and_counts_turns(cfg, tmp_path):  # noqa: F811
    e, root, sid = _engine_with_play(cfg, tmp_path)
    seqs = _talk(e, sid, 3)
    cut = rpsave.scene(e, sid)
    assert (cut["turn"], cut["head"]) == (3, "서하가 웃었다.")
    # 세이브 뒤 원본에서 턴 2를 [✎ 수정] — 세이브 때 보이던 대화는 그대로 옮긴다
    e.emit(sid, None, "regen", {"after": seqs[1] - 1, "fork": None, "edit": seqs[1]})
    assert len(rpsave.answered(rpsave.visible(e, sid))) == 1
    assert len(rpsave.answered(rpsave.visible(e, sid, cut["cut"]))) == 3
    # 답 없이 이어 보낸 말은 다음 말과 한 턴(rp 로그가 세는 턴과 같다)
    evs = [{"kind": "user", "seq": 1, "data": {"text": "a"}}, {"kind": "user", "seq": 2, "data": {"text": "b"}},
           {"kind": "text", "seq": 3, "data": {"text": "답"}}, {"kind": "user", "seq": 4, "data": {"text": "c"}}]
    assert [(u["seq"], a) for u, a in rpsave.answered(evs)] == [(1, "답")]
    assert rpsave.head_of("*별표* \"따옴표 안 아주 긴 대사가 이어집니다 정말로 길게.\" 다음") == "별표 따옴표 안 아주 긴 대…"  # 16자


def test_save_load_and_refusals(cfg, tmp_path):  # noqa: F811
    e, root, sid = _engine_with_play(cfg, tmp_path)
    with pytest.raises(EngineError) as none:
        rpsave.save(e, sid)  # 첫 답 전
    assert none.value.code == "no_scene"
    _talk(e, sid, 2)
    saved = rpsave.save(e, sid)["save"]
    assert (saved["turn"], saved["head"]) == (2, "서하가 웃었다.")
    _talk(e, sid, 2, start=3)
    listed = rpsave.saves(e, sid)
    assert listed["turn"] == 4 and [s["id"] for s in listed["saves"]] == [saved["id"]] and listed["busy"] is False
    r = rpsave.load(e, sid, saved["id"])
    assert r["turn"] == 2 and r["session"]["title"].endswith("· 턴 2에서")
    fork = [c for c in _rp_calls(root) if "fork" in c][-1]
    assert fork[fork.index("--from") + 1] == f"plays/{sid}/saves/{saved['id']}"
    assert [x["data"]["text"] for x in e.store.events_of(r["session"]["id"], ("user",))] == ["말 1", "말 2"]
    with pytest.raises(EngineError):
        rpsave.load(e, sid, "s1797408000999")  # 없는 세이브
    # 답 만드는 중이면 세이브·갈라 내기는 막고, 불러오기는 된다(원본 세이브 폴더는 그대로라)
    e.pending[sid] = ["다음 말"]
    assert rpsave.saves(e, sid)["busy"] is True
    for fn in (lambda: rpsave.save(e, sid), lambda: rpsave.branch(e, sid, 1)):
        with pytest.raises(EngineError) as busy:
            fn()
        assert busy.value.status == 409
    assert rpsave.load(e, sid, saved["id"])["turn"] == 2
    e.pending.pop(sid)
    # 롤플레이가 아니거나 보관된 세션은 막는다
    dev = e.store.add_session(e.store.add_repo("demo", str(tmp_path))["id"], "개발", None, None, backend="grok")["id"]
    with pytest.raises(EngineError) as not_rp:
        rpsave.saves(e, dev)
    assert not_rp.value.code == "not_roleplay"
    e.store.update_session(sid, status="closed")
    with pytest.raises(EngineError):
        rpsave.director(e, sid)


def test_branch_refuses_unknown_message_and_failed_fork_is_archived(cfg, tmp_path):  # noqa: F811
    e, root, sid = _engine_with_play(cfg, tmp_path)
    seqs = _talk(e, sid, 2)
    with pytest.raises(EngineError):
        rpsave.branch(e, sid, seqs[0] + 1)  # 답 줄은 갈라 낼 내 말이 아니다
    # 롤플레이 도구가 실패하면 반쯤 만든 롤플레이는 보관함으로 — 원본은 그대로
    (root / "tools" / "rp.py").write_text("import sys\nprint('망가짐', file=sys.stderr)\nsys.exit(1)\n")
    with pytest.raises(EngineError) as bad:
        rpsave.branch(e, sid, seqs[1])
    assert "망가짐" in bad.value.detail
    made = [s for s in e.store.sessions("closed", 10) if s["id"] != sid]
    assert len(made) == 1 and made[0]["title"].endswith("· 턴 1에서")


def test_director_passes_sets_and_reports_rp_error(cfg, tmp_path):  # noqa: F811
    e, root, sid = _engine_with_play(cfg, tmp_path)
    assert rpsave.director(e, sid)["director"]["사건"] == "드물게"
    got = rpsave.director(e, sid, {"묘사": "많이", "정리 주기": "3"})
    assert got["director"]["sets"] == ["묘사=많이", "정리 주기=3"] and got["title"] == "비 오는 포장마차"
    with pytest.raises(EngineError) as bad:
        rpsave.director(e, sid, {"적극성": "9"})
    assert bad.value.detail == "적극성은 1~5"


def test_first_turn_carries_context_once_and_regen_clears_it(cfg, tmp_path):  # noqa: F811
    e, root, sid = _engine_with_play(cfg, tmp_path)
    seqs = _talk(e, sid, 2)
    nid = rpsave.branch(e, sid, seqs[1])["session"]["id"]
    e._branch_done(nid)
    assert e.store.session(nid)["recover_pending"] == 0
    assert _git(root, "config", "--get", "ikran.nova") == "rp"


# ── 서버 ──

def test_menu_rows_only_in_open_roleplay_chat(env):
    client, _ = env
    owner = login(client, OWNER)
    engine(client, fx.RP_PLAY, fx._rp(353, "보관한 상황극", "closed", 60))
    v = client.get("/api/cc/sessions/350", headers=owner).json()
    assert [m["title"] for m in v["menu"]] == ["제목 바꾸기", "대화 링크 복사", "디렉터", "세이브·불러오기", "보관하기"]
    d, s = v["menu"][2], v["menu"][3]
    assert (d["icon"], d["note"], d["do"]) == ("tune", "묘사·적극성·사건 빈도, 기능 켜고 끄기", {"route": "admin.cc/rp/director", "params": {"s": "350"}})
    assert (s["icon"], s["note"], s["do"]) == ("history", "지금 장면을 저장하고, 새 롤플레이로 불러와요", {"route": "admin.cc/rp/saves", "params": {"s": "350"}})
    assert v["branch"] is True and v["edit"] is True
    closed = client.get("/api/cc/sessions/353", headers=owner).json()
    assert "디렉터" not in [m["title"] for m in closed["menu"]] and "branch" not in closed
    # 그리핀 세션·목록 줄 [⋮]에는 없다
    g = client.get("/api/cc/sessions/2", headers=owner).json()
    assert "디렉터" not in [m["title"] for m in g["menu"]] and "branch" not in g
    assert [m["title"] for m in cc_view.list_menu(fx.RP_PLAY)] == ["제목 바꾸기", "대화 링크 복사", "보관하기"]
    # SDUI [⋮] 시트(옛 앱)도 같은 줄, 목록 줄 시트(sid_arg)에는 없다
    assert [x["headline"] for x in ui.session_menu_items(fx.RP_PLAY)][2:4] == ["디렉터", "세이브·불러오기"]
    assert "디렉터" not in [x["headline"] for x in ui.session_menu_items(fx.RP_PLAY, sid_arg=True)]


def test_branch_op_opens_new_play(env):
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, fx.RP_PLAY)
    r = client.post("/api/cc/sessions/350/op/branch", json={"args": {"seq": 7}}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["open"] == {"route": "admin.cc/session", "params": {"s": "360"}}
    assert ("rp_branch", 350, 7) in e.calls
    assert client.post("/api/cc/sessions/350/op/branch", json={"args": {}}, headers=owner).status_code == 400


def _screen(client, owner, route, **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": {k: str(v) for k, v in params.items()}},
                    headers={**owner, "X-Moonlet-UI": "44"})  # 지금 앱(옛 앱은 compat이 부품을 바꾼다)
    assert r.status_code == 200, r.text
    return r.json()


def _act(client, owner, route, action, params, **args):
    r = client.post("/api/ui/action", json={"route": route, "params": params, "action": action, "args": args.pop("args", {}),
                                            "form": args.pop("form", {})}, headers=owner)
    assert r.status_code == 200, r.text
    return {"commands": r.json()["effects"]}


def _walk(node):
    if node.get("type"):
        yield node
    for k in ("body", "children"):
        for c in node.get(k) or []:
            yield from _walk(c)
    for k in ("trailing",):
        if isinstance(node.get(k), dict):
            yield from _walk(node[k])


def test_director_screen_shape_and_saves_each_change(env):
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, fx.RP_PLAY)
    s = _screen(client, owner, "admin.cc/rp/director", s=350)
    assert (s["title"], s["subtitle"], s["bg"]) == ("디렉터", "비 오는 포장마차", "bg_grouped")
    nodes = list(_walk(s))
    assert [n["text"] for n in nodes if n["type"] == "text"][0] == "바꾸면 바로 저장돼요. 다음 턴부터 반영돼요."
    assert [n["title"] for n in nodes if n["type"] == "section"] == ["조절", "기능"]
    picks = [n for n in nodes if n["type"] == "chips"]
    assert [(p["style"], p["value"], [o["label"] for o in p["options"]]) for p in picks] == [
        ("segmented", "보통", ["적게", "보통", "많이"]), ("segmented", "3", ["1", "2", "3", "4", "5"]),
        ("segmented", "드물게", ["드물게", "보통", "자주"])]
    texts = [n["text"] for n in nodes if n["type"] == "text"]
    assert "캐릭터가 먼저 움직이는 정도" in texts and "뜻밖의 일이 일어나는 빈도" in texts
    rows = [n for n in nodes if n["type"] == "list_item"]
    assert [r["headline"] for r in rows] == ["기억", "마음", "반복 감시", "자율", "모르는 것", "시간", "검수", "연출", "정리 주기"]
    assert rows[4]["supporting"] == "캐릭터가 모를 일을 말하지 않아요 (기억이 켜져 있어야 해요)"
    assert all(r["trailing"]["type"] == "switch" and r["trailing"]["value"] is True for r in rows[:8])
    assert "enabled" not in rows[4]["trailing"]
    assert rows[8]["trailing"]["children"][0]["text"] == "매 턴" and rows[8]["action"]["type"] == "sheet"
    # 고르면 바로 저장: 분할 버튼(폼 값) · 스위치(불) · 정리 주기 시트(v)
    params = {"s": "350"}
    p = picks[0]
    got = _act(client, owner, "admin.cc/rp/director", "director_set", params, args=p["action"]["args"], form={p["id"]: "많이"})
    assert ("rp_director", 350, {"묘사": "많이"}) in e.calls and got["commands"][-1]["type"] == "reload"
    mem = rows[0]["trailing"]
    _act(client, owner, "admin.cc/rp/director", "director_set", params, args=mem["action"]["args"], form={mem["id"]: False})
    assert ("rp_director", 350, {"기억": "끔"}) in e.calls
    _act(client, owner, "admin.cc/rp/director", "director_set", params, args={"k": "정리 주기", "v": "3"})
    s2 = _screen(client, owner, "admin.cc/rp/director", s=350)
    rows2 = [n for n in _walk(s2) if n["type"] == "list_item"]
    assert rows2[0]["trailing"]["value"] is False and rows2[4]["trailing"]["enabled"] is False  # 기억이 꺼지면 "모르는 것"은 흐리게
    assert rows2[4]["trailing"]["value"] is True  # 흐리게 둔 칸의 값은 그대로(다시 켜면 그 값으로)
    # 적극성 ← 자율(UX 보충): 자율이 꺼지면 적극성 분할 버튼을 흐리게 · 사건은 연출과 상관없이 돌아 그대로
    assert all("enabled" not in p for p in picks)
    _act(client, owner, "admin.cc/rp/director", "director_set", params, args={"k": "자율"}, form={rows[3]["trailing"]["id"]: False})
    _act(client, owner, "admin.cc/rp/director", "director_set", params, args={"k": "연출"}, form={rows[7]["trailing"]["id"]: False})
    picks3 = [n for n in _walk(_screen(client, owner, "admin.cc/rp/director", s=350)) if n["type"] == "chips"]
    assert [p.get("enabled") for p in picks3] == [None, False, None] and picks3[1]["value"] == "3"
    # 흐린 적극성은 이름 옆 부제가 이유(issue #1103) — 자율이 켜지면 원래 부제
    texts3 = [n["text"] for n in _walk(_screen(client, owner, "admin.cc/rp/director", s=350)) if n["type"] == "text"]
    assert "자율이 켜져 있어야 해요" in texts3 and "캐릭터가 먼저 움직이는 정도" not in texts3
    assert "뜻밖의 일이 일어나는 빈도" in texts3  # 사건은 연출과 상관없이 그대로
    assert "자율이 켜져 있어야 해요" not in texts
    assert rows2[8]["trailing"]["children"][0]["text"] == "3턴마다"
    # 저장 실패: 알림 뒤 다시 그린다(파일 값으로)
    bad = _act(client, owner, "admin.cc/rp/director", "director_set", params, args={"k": "적극성"}, form={picks[1]["id"]: "9"})
    assert bad["commands"][0]["message"].startswith("저장하지 못했어요") and bad["commands"][-1]["type"] == "reload"
    assert client.post("/api/ui/action", json={"route": "admin.cc/rp/director", "params": params, "action": "director_set",
                                               "args": {"k": "없는 칸"}}, headers=owner).status_code == 400


def test_saves_screen_save_delete_undo_load(env):
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, fx.RP_PLAY, fx._rp(351, "우주 정거장의 마지막 요리사", "running", 5))
    params = {"s": "350"}
    s = _screen(client, owner, "admin.cc/rp/saves", s=350)
    assert (s["title"], s["bg"]) == ("세이브·불러오기", "bg_grouped")
    btn = s["body"][0]
    assert (btn["type"], btn["label"], btn.get("enabled"), btn["width"]) == ("button", "지금 장면 세이브 (턴 3)", None, "fill")
    assert [t["text"] for t in s["body"][1]["children"]] == ["불러오면 그 장면에서 새 롤플레이가 시작돼요.", "이 롤플레이는 그대로예요."]
    assert s["body"][2]["text"] == "아직 세이브가 없어요. 위 버튼으로 지금 장면을 남겨 두세요."
    got = _act(client, owner, "admin.cc/rp/saves", "save", params)
    assert got["commands"] == [{"type": "reload"}] and ("rp_save", 350) in e.calls
    s = _screen(client, owner, "admin.cc/rp/saves", s=350)
    [row] = s["body"][2]["children"]
    assert row["headline"] == "턴 3 · …서연이? 너 맞지?" and row["supporting"] == "12월 16일 17:00"
    load = row["trailing"]
    assert (load["label"], load["variant"]) == ("불러오기", "text")
    assert load["action"]["confirm"] == "턴 3에서 새 롤플레이를 열까요? 이 롤플레이는 그대로 남아요." and load["action"]["confirm_label"] == "열기"
    assert row["swipe"]["label"] == "지우기"
    gone = _act(client, owner, "admin.cc/rp/saves", "unsave", params, args=row["swipe"]["action"]["args"])
    toast_ = gone["commands"][0]
    assert toast_["message"] == "세이브를 지웠어요" and toast_["action"]["label"] == "되돌리기"
    assert "아직 세이브가 없어요" in _screen(client, owner, "admin.cc/rp/saves", s=350)["body"][2]["text"]
    _act(client, owner, "admin.cc/rp/saves", "unsave", params, args=toast_["action"]["command"]["args"])
    assert _screen(client, owner, "admin.cc/rp/saves", s=350)["body"][2]["type"] == "card"
    opened = _act(client, owner, "admin.cc/rp/saves", "load", params, args=load["action"]["args"])
    assert opened["commands"] == [{"type": "navigate", "route": "admin.cc/session", "params": {"s": "361"}}]
    assert any(c[0] == "rp_load" and c[1] == 350 for c in e.calls)
    # 답을 만드는 중이면 버튼을 흐리게
    busy = _screen(client, owner, "admin.cc/rp/saves", s=351)
    assert busy["body"][0]["enabled"] is False and busy["refresh"]
    assert client.post("/api/ui/action", json={"route": "admin.cc/rp/saves", "params": params, "action": "load",
                                               "args": {"id": "../x"}}, headers=owner).status_code == 400
