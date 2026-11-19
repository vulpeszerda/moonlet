"""tf 모듈 상세(집주인 지시 LEADER-733): 설정·프롬프트 보기와 읽기 전용 대화의 하네스·맥락(대화 화면은 test_tf_chat)."""

import json
from pathlib import Path

import pytest

from moonlet_server import tf, tf_module
from moonlet_server.ui.compat import SHEET_RENDERER

from test_api import OWNER, login
from test_tf import CHAT_UI, calls
from test_ui import action, screen, walk
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

OAUTH = tf_module._OAUTH  # 가짜 비밀 값 머리 — 쪼개 적은 이유는 tf_module.SECRET_LIKE 주석

RULES = """# [1] 이 층의 규칙 (rules.md — 이 층의 바깥이 정함)

## 0. 이 층은 무엇인가
층 규칙 본문. 예시 `# [9] 가짜 머리`는 머리가 아니다.

# [2] /DV의 R&R (CHARTER.md 등록본 — 모듈이 못 고침, 바꾸려면 Leader에 decision)

# DV의 R&R
미션 본문

# [3] /DV의 규칙 (RULES.md — 모듈이 직접 고침)

- 규칙 하나

# [4] /DV의 목표 (GOALS.md — 모듈이 R&R 범위 안에서 직접 고침)

- 목표 하나"""

def make_home(client, bin_dir) -> Path:
    data = json.loads((bin_dir / "data.json").read_text())
    data["rules"] = RULES
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    inst = Path(tf.load_nodes(client.app.state.settings)[0].path)
    home = inst / ".taskforce" / "homes" / "DV"
    (home / "skills" / "moonlet-fix").mkdir(parents=True)
    (home / "module.toml").write_text(
        'id = "DV"\nsummary = "구축"\n[run]\ncommand = ["python3", "-m", "taskforce.sdk.agent_module"]\nconcurrency = 7\ntimeout = "2h"\n'
        '[[accepts]]\nkind = "build"\n[[accepts]]\nkind = "ops"\n[[timers]]\nname = "release-batch"\ncron = "*/30 * * * *"\n')
    (home / "agent.toml").write_text('model = "opus"\n[models]\nops = "sonnet"\n')
    (home / "MODULE.md").write_text(f"# DV 플레이북\n나는 운영 반장이다.\n키: {OAUTH}-abcdefghijklmnop\n")
    (home / "skills" / "moonlet-fix" / "SKILL.md").write_text("---\nname: moonlet-fix\ndescription: Moonlet 소스를 고칠 때\n---\n절차")
    return home


def texts(data):
    return [n.get("text") or n.get("label") for n in walk(data["body"]) if n.get("type") in ("text", "status")]


def clicks(data):
    return [n["click"] for n in walk(data["body"]) if isinstance(n.get("click"), dict)]


SHEET_UI = {"X-Moonlet-UI": str(SHEET_RENDERER)}


def module_page(client, headers, ui=SHEET_UI):
    return client.post("/api/ui/screen", json={"route": "tf/module", "params": {"node": "tftf:/", "addr": "/DV"}},
                       headers=headers | ui).json()


def test_module_menu_opens_info_and_chat_for_owner_only(env):
    """들어가는 길은 앱 바 ⋮ 바텀시트 뒤(집주인 결정 UP-236) — 본문에는 아무것도 더하지 않는다."""
    client, _ = env
    owner = login(client, OWNER)
    data = module_page(client, owner)
    assert not {"tf/module/info", "tf/module/chat"} & {c.get("route") for c in clicks(data)}  # 본문에는 없다
    [more] = data["actions"]
    assert more["description"] == "모듈 메뉴" and more["action"]["type"] == "sheet" and more["action"]["title"] == "구축"
    items = [n for n in walk(more["action"]["body"]) if n.get("type") == "list_item"]
    assert [(n["headline"], n["action"]["route"]) for n in items] == [
        ("설정·프롬프트 보기", "tf/module/info"), ("이 모듈과 대화하기", "tf/module/chat")]
    # 바텀시트를 못 그리는 옛 앱에는 ⋮가 없다(따로 메뉴 화면을 두지 않음)
    assert not module_page(client, owner, {"X-Moonlet-UI": str(SHEET_RENDERER - 1)}).get("actions")
    # 접근을 받은 가족에게는 없다 — 모듈 글과 Claude 계정은 집주인 것
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert not module_page(client, kid).get("actions")
    assert screen(client, kid, "tf/module/info", node="tftf:/", addr="/DV").status_code == 400
    assert screen(client, kid, "tf/module/chat", node="tftf:/", addr="/DV").status_code == 400
    assert action(client, kid, "tf/module", "chat_open", params={"node": "tftf:/", "addr": "/DV"}).status_code == 400
    # tf 모듈 대화 목록·새 대화도 집주인만(#571 3단계, tf_chat.resolve)
    for path in ("/api/cc/list", "/api/cc/new"):
        assert client.get(path, params={"scope": "tf_module", "target": "tftf:/:/DV"}, headers=kid).status_code == 403


def test_info_shows_settings_prompt_order_and_masks_secrets(env):
    client, bin_dir = env
    home = make_home(client, bin_dir)
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    owner = login(client, OWNER)
    r = client.post("/api/ui/screen", json={"route": "tf/module/info", "params": {"node": "tftf:/", "addr": "/DV"}},
                    headers=owner | CHAT_UI)  # 알약(status)은 렌더러 3부터
    assert r.status_code == 200, r.text
    t = texts(r.json())
    for want in ("에이전트 · claude", "모델", "opus", "운영 일의 모델", "sonnet", "7", "2h", "30분마다"):
        assert want in t, want
    # 옛 엔진(model_choices 없음)·옛 앱: 보기만 — "준비 중"도, 바꾸기 안내도 없다
    assert "준비 중" not in t and not any("눌러서 바꿀 수" in x for x in t)
    assert "*/30 * * * *" not in t and "추론 강도" not in t and "노력(생각 깊이)" not in t
    # 실행 때 받는 순서: 층 규칙 → R&R → RULES → GOALS → MODULE.md(글 속 '# [9]'는 머리가 아니다)
    order = [x for x in t if x[:2] in ("1.", "2.", "3.", "4.", "5.", "6.")]
    assert order == ["1. 층 규칙", "2. R&R(CHARTER.md)", "3. 규칙(RULES.md)", "4. 목표(GOALS.md)", "5. 플레이북(MODULE.md)"]
    assert "moonlet-fix" in t and "비밀처럼 보이는 글자 1곳을 가렸어요." in t
    assert ["rules", "--", str(home.parents[2]), "DV"] == calls(bin_dir)[-1]["args"]

    doc = json.dumps(screen(client, owner, "tf/module/doc", node="tftf:/", addr="/DV", doc="playbook").json(), ensure_ascii=False)
    assert "운영 반장" in doc and OAUTH not in doc and "가림" in doc
    rule1 = json.dumps(screen(client, owner, "tf/module/doc", node="tftf:/", addr="/DV", doc="r1").json(), ensure_ascii=False)
    assert "가짜 머리" in rule1 and "미션 본문" not in rule1
    assert screen(client, owner, "tf/module/doc", node="tftf:/", addr="/DV", doc="../x").status_code == 400
    # 보기는 홈을 고치지 않는다
    assert before == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}


def test_timer_cron_label():
    from moonlet_server.ui.screens.tf import _cron_label
    assert [_cron_label(e) for e in ("*/30 * * * *", "15 * * * *", "0 */6 * * *", "0 9 * * *", "30 21 * * 1-5", "1 2 3 4 5")] == [
        "30분마다", "매시 15분", "6시간마다 0분", "매일 오전 9:00", "평일 오후 9:30", "1 2 3 4 5"]


def test_info_without_home_shows_rules_only(env):
    client, bin_dir = env
    make_home(client, bin_dir)
    owner = login(client, OWNER)
    r = screen(client, owner, "tf/module/info", node="tftf:/", addr="/AU")  # 홈이 없는 모듈
    assert r.status_code == 200, r.text
    t = texts(r.json())
    assert any("모듈 홈을 찾지 못해" in x for x in t) and "1. 층 규칙" in t and "5. 플레이북(MODULE.md)" not in t


def test_engine_module_command_gives_home_config_and_prompt(env, tmp_path):
    """엔진에 `human module`이 있으면(taskforce-engine#383) 홈 위치를 짐작하지 않고, 설정·시스템 프롬프트도 엔진 것을 쓴다."""
    client, bin_dir = env
    make_home(client, bin_dir)  # 기본 자리의 홈은 쓰이지 않아야 한다
    home = tmp_path / "elsewhere"
    home.mkdir()
    (home / "module.toml").write_text('id = "DV"\n[run]\ncommand = ["python3", "-m", "taskforce.sdk.agent_module"]\n')
    (home / "MODULE.md").write_text("# 다른 자리 플레이북\n")
    data = json.loads((bin_dir / "data.json").read_text())
    data["module"] = {"module": "DV", "home": str(home), "agent": {"model": "sonnet"},
                      "system_prompt": f"엔진이 만든 프롬프트\n## 일하는 법 (taskforce 모듈)\n키: {OAUTH}-abcdefghijklmnop"}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    node = tf.load_nodes(client.app.state.settings)[0]
    info = tf_module.load_info(tf.TfCli(client.app.state.settings), node, "/DV")
    assert info.home == home and info.model == "sonnet"
    assert any("다른 자리 플레이북" in d.text for d in info.docs)
    sp = info.system_prompt()
    assert sp.startswith("엔진이 만든 프롬프트") and "일하는 법 (taskforce 모듈)" in sp and OAUTH not in sp
    assert ["module", "show"] in [c["args"][:2] for c in calls(bin_dir)]


CHOICES = {"backend": "claude", "choices": ["", "opus", "sonnet", "haiku"]}


def engine_module(client, bin_dir, agent: dict, choices=CHOICES) -> Path:
    """엔진 `module show`가 홈·agent·model_choices를 주는 상태(taskforce-engine#391)."""
    home = make_home(client, bin_dir)
    data = json.loads((bin_dir / "data.json").read_text())
    data["module"] = {"module": "DV", "home": str(home), "agent": agent, "model_choices": choices}
    data["set-model"] = {"module": "DV", "before": agent.get("model"), "model": None, "applies": "다음 실행부터", "kept_by_kind": []}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    return home


def info_page(client, owner, ui=SHEET_UI):
    return client.post("/api/ui/screen", json={"route": "tf/module/info", "params": {"node": "tftf:/", "addr": "/DV"}},
                       headers=owner | ui).json()


def model_row(data):
    return next(n for n in walk(data["body"]) if n.get("type") == "row" and any(
        c.get("text") == "모델" for c in n.get("children") or [] if isinstance(c, dict)))


def test_info_model_row_opens_sheet_with_engine_choices(env):
    """모델 줄 → 바텀시트(엔진 목록 칩 + 적용 시점 안내 + [저장]) — LEADER-733 할 일 2, UX-134·DV-954 명세."""
    client, bin_dir = env
    engine_module(client, bin_dir, {"model": "claude-x-custom", "effort": "high", "models": {"ops": "sonnet"}})
    owner = login(client, OWNER)
    data = info_page(client, owner)
    t = texts(data)
    assert "모델은 눌러서 바꿀 수 있어요. 바꾸면 다음 실행부터 적용돼요." in t and "준비 중" not in t
    assert "노력(생각 깊이)" in t and "high" in t  # 노력은 보기만(엔진이 쓰기를 안 줌)
    row_ = model_row(data)
    assert row_["click"]["type"] == "sheet" and row_["click"]["title"] == "모델"
    assert any(c.get("type") == "icon" and c.get("name") == "chevron_right" for c in row_["children"])
    sheet_ = row_["click"]["body"]
    [chip] = [n for n in walk(sheet_) if n.get("type") == "chips"]
    # 엔진 목록 그대로 + 손으로 적은 지금 값
    assert [(o["value"], o["label"]) for o in chip["options"]] == [
        ("", "기본"), ("opus", "opus"), ("sonnet", "sonnet"), ("haiku", "haiku"), ("claude-x-custom", "claude-x-custom")]
    assert chip["value"] == "claude-x-custom"
    st = [n.get("text") for n in walk(sheet_) if n.get("type") == "text"]
    assert any(x.startswith("바꾸면 다음 실행부터 적용돼요") and "다시 켤 필요는 없어요" in x for x in st)
    assert "운영 일은 따로 정한 모델(sonnet)을 그대로 써요." in st
    assert any(n.get("type") == "button" and n.get("label") == "저장" for n in walk(sheet_))


def test_info_model_row_view_only_without_choices_or_old_app(env):
    client, bin_dir = env
    engine_module(client, bin_dir, {"model": "gpt-x"}, {"backend": "codex", "choices": None})
    owner = login(client, OWNER)
    data = info_page(client, owner)
    assert "click" not in model_row(data) and not any("눌러서 바꿀 수" in x for x in texts(data))
    assert "준비 중" not in texts(data)
    engine_module_choices = json.loads((bin_dir / "data.json").read_text())
    engine_module_choices["module"]["model_choices"] = CHOICES
    (bin_dir / "data.json").write_text(json.dumps(engine_module_choices, ensure_ascii=False))
    assert "click" in model_row(info_page(client, owner))
    assert "click" not in model_row(info_page(client, owner, {"X-Moonlet-UI": str(SHEET_RENDERER - 1)}))


def set_model(client, headers, model):
    return action(client, headers, "tf/module/info", "set_model", params={"node": "tftf:/", "addr": "/DV"}, form={"model": model})


def toast_of(r) -> str:
    return r.json()["effects"][0]["message"]


def test_set_model_calls_engine_and_checks_choices(env):
    client, bin_dir = env
    home = engine_module(client, bin_dir, {"model": "opus"})
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    owner = login(client, OWNER)
    # 같은 값 → 바뀐 곳 없음, 엔진을 부르지 않는다
    r = set_model(client, owner, "opus")
    assert r.status_code == 200 and toast_of(r) == "바뀐 곳이 없어요"
    # 목록 밖 값 → 막힘
    assert set_model(client, owner, "gpt-x").status_code == 400
    assert not [c for c in calls(bin_dir) if c["args"][:2] == ["module", "set-model"]]
    # "" → 기본으로
    r = set_model(client, owner, "")
    assert r.status_code == 200, r.text
    assert toast_of(r) == "다음 실행부터 기본 모델로 돌아요" and [e["type"] for e in r.json()["effects"]] == ["toast", "reload"]
    [c] = [c for c in calls(bin_dir) if c["args"][:2] == ["module", "set-model"]]
    assert c["args"][-4:] == ["--", str(home.parents[2]), "DV", ""] and "--via=moonlet" in c["args"]
    r = set_model(client, owner, "sonnet")
    assert toast_of(r) == "다음 실행부터 sonnet로 돌아요"
    assert [c["args"][-1] for c in calls(bin_dir) if c["args"][:2] == ["module", "set-model"]] == ["", "sonnet"]
    assert before == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}  # 홈은 엔진이 고친다(서버는 안 건드림)
    # 집주인 아님 → 막힘
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert set_model(client, kid, "sonnet").status_code == 400
    assert len([c for c in calls(bin_dir) if c["args"][:2] == ["module", "set-model"]]) == 2


# ---- 에이전트 · 모델 · 노력(집주인 지시 LEADER-883, UX-227·UP-252) ----
# 엔진 `module show`의 model_choices.backends(taskforce-engine#433 머지본 dashboard._backend_choices가 이 층 DV에 낸 것과 같은 꼴)
CLAUDE_E = ["low", "medium", "high", "xhigh", "max"]
BACKENDS = {
    "claude": {"models": [{"model": "", "efforts": CLAUDE_E}, {"model": "opus", "efforts": CLAUDE_E},
                          {"model": "sonnet", "efforts": CLAUDE_E}, {"model": "haiku", "efforts": None}],
               "efforts": CLAUDE_E, "error": None},
    "grok": {"models": None, "efforts": None, "error": None},
    "codex": {"models": None, "efforts": ["low", "medium", "high"], "error": None},
    "opencode": {"models": None, "efforts": None, "error": None},
    "kimi": {"models": None, "efforts": None, "error": "kimi CLI가 이 기기에 없어요"},
}
NEW_CHOICES = {"backend": "claude", "choices": ["", "opus", "sonnet", "haiku"], "backends": BACKENDS}


def labelled_row(data, label):
    return next(n for n in walk(data["body"]) if n.get("type") == "row" and any(
        c.get("text") == label for c in n.get("children") or [] if isinstance(c, dict)))


def sheet_chips(row_) -> dict:
    return {n["id"]: n for n in walk(row_["click"]["body"]) if n.get("type") == "chips"}


def sheet_texts(row_) -> list[str]:
    return [n.get("text") for n in walk(row_["click"]["body"]) if n.get("type") == "text"]


def reshow(bin_dir, agent: dict, choices: dict):
    """같은 홈으로 엔진 `module show`가 내는 agent·model_choices만 바꾼다."""
    data = json.loads((bin_dir / "data.json").read_text())
    data["module"] |= {"agent": agent, "model_choices": choices}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))


def set_calls(bin_dir, verb="set-model"):
    return [c["args"] for c in calls(bin_dir) if c["args"][:2] == ["module", verb]]


def test_node_menu_holds_access_and_settings(env):
    """tf 화면 앱 바 오른쪽은 ⋮ 하나(UP-252): 접근 관리 · 전체 설정 · 이 tf 멈추기(루트만, UX-243). 옛 앱은 👤 그대로, 가족에게는 없다."""
    client, _ = env
    owner = login(client, OWNER)

    def acts(headers, node, ui=SHEET_UI):
        return client.post("/api/ui/screen", json={"route": "tf/node", "params": {"node": node}}, headers=headers | ui).json()["actions"]

    from moonlet_server.ui.icons import ICON_PATHS

    [more] = acts(owner, "tftf:/")
    assert (more["path"], more["description"], more["action"]["type"], more["action"]["title"]) == (
        ICON_PATHS["more_vert"], "tf 메뉴", "sheet", "tftf")
    items = [n for n in walk(more["action"]["body"]) if n.get("type") == "list_item"]
    assert [(n["headline"], n["action"].get("route") or n["action"]["name"], n["action"].get("params")) for n in items] == [
        ("접근 관리", "tf/access", {"instance": "tftf"}), ("전체 설정", "tf/settings", {"node": "tftf:/"}), ("이 tf 멈추기", "pause", None)]
    [sub] = acts(owner, "tftf:/DV")  # 하위 tf는 보기 전용 — 접근 관리 한 줄만
    assert [n["headline"] for n in walk(sub["action"]["body"]) if n.get("type") == "list_item"] == ["접근 관리"]
    [old] = acts(owner, "tftf:/", {"X-Moonlet-UI": str(SHEET_RENDERER - 1)})
    assert (old["path"], old["description"], old["action"]["route"]) == (ICON_PATHS["person"], "접근 관리", "tf/access")
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "captain"}, headers=owner)
    kid = login(client, "kid@example.com")
    kid_id = next(m["id"] for m in client.get("/api/admin/members", headers=owner).json() if m["email"] == "kid@example.com")
    action(client, owner, "tf/access", "grant", args={"user": kid_id, "instance": "tftf"}, form={f"{kid_id}:tftf": True})
    assert not acts(kid, "tftf:/")
    assert screen(client, kid, "tf/settings", node="tftf:/").status_code == 400


def test_info_agent_and_model_effort_rows(env):
    """모듈 설정: '에이전트' 줄(쓸 수 있는 에이전트 칩 + 못 쓰는 것은 회색 줄로 한 번, issue #705)과 '모델 · 노력' 줄(모델 칩 + 그 모델의 노력 칩)."""
    client, bin_dir = env
    engine_module(client, bin_dir, {"model": "opus", "effort": "high", "models": {"ops": "sonnet"}}, NEW_CHOICES)
    owner = login(client, OWNER)
    data = info_page(client, owner)
    t = texts(data)
    assert "실행 방식" not in t and "노력(생각 깊이)" not in t and "Claude Code" in t and "opus · 높음" in t
    assert "눌러서 바꿀 수 있어요. 바꾸면 다음 실행부터 적용돼요." in t
    agent = labelled_row(data, "에이전트")
    assert agent["click"]["title"] == "에이전트"
    chip = sheet_chips(agent)["backend"]
    assert [(o["value"], o["label"]) for o in chip["options"]] == [
        ("claude", "Claude Code"), ("grok", "grok"), ("codex", "Codex"), ("opencode", "OpenCode")]
    assert chip["value"] == "claude"
    assert not [n for n in walk(agent["click"]["body"]) if n.get("color") == "error"]
    applies = "에이전트를 바꾸면 모델·노력은 그 에이전트의 기본으로 돌아가요. 다음 실행부터 적용돼요."
    assert sheet_texts(agent) == ["Kimi Code는 이 모듈에서 쓸 수 없어요.", "kimi CLI가 이 기기에 없어요", applies]

    # 이 층 엔진이 내는 꼴(셋이 이름만 다른 같은 이유) → 이름들 한 줄 + 이유 한 번
    tools_err = "{} 백엔드는 allowed_tools(명령 허용 목록)를 옮길 수 없어요 — agent.toml의 allowed_tools를 빼거나 claude·opencode를 써 주세요"
    layer = {b: c | {"error": tools_err.format(b) if b in ("grok", "codex", "kimi") else None} for b, c in BACKENDS.items()}
    reshow(bin_dir, {"backend": "claude"}, NEW_CHOICES | {"backends": layer})
    agent = labelled_row(info_page(client, owner), "에이전트")
    assert [o["value"] for o in sheet_chips(agent)["backend"]["options"]] == ["claude", "opencode"]
    assert sheet_texts(agent) == ["grok·Codex·Kimi Code는 이 모듈에서 쓸 수 없어요.",
                                  tools_err.format("")[1:], applies]
    # 이유가 서로 다르면 다른 문구만 한 줄씩(이름째로), 이름을 못 빼면 첫 문구 하나
    reshow(bin_dir, {"backend": "claude"}, NEW_CHOICES | {"backends": layer | {"kimi": BACKENDS["kimi"]}})
    assert sheet_texts(labelled_row(info_page(client, owner), "에이전트"))[1:] == [
        tools_err.format("grok"), tools_err.format("codex"), "kimi CLI가 이 기기에 없어요", applies]
    reshow(bin_dir, {"backend": "claude"}, NEW_CHOICES | {"backends": layer | {"kimi": {**BACKENDS["kimi"], "error": "설치 안 됨"}}})
    assert sheet_texts(labelled_row(info_page(client, owner), "에이전트"))[1:3] == [tools_err.format("grok"), applies]
    # 지금 쓰는 에이전트가 못 쓰게 됐어도 그 칩은 남는다(고른 값이 사라지지 않게) · 못 쓰는 것이 없으면 안내 줄 없음
    reshow(bin_dir, {"backend": "kimi"}, NEW_CHOICES | {"backend": "kimi", "choices": None})
    chip = sheet_chips(labelled_row(info_page(client, owner), "에이전트"))["backend"]
    assert [o["value"] for o in chip["options"]][-1] == "kimi" and chip["value"] == "kimi"
    assert sheet_texts(labelled_row(info_page(client, owner), "에이전트")) == [applies]
    reshow(bin_dir, {"backend": "claude"}, NEW_CHOICES | {"backends": {b: c | {"error": None} for b, c in BACKENDS.items()}})
    agent = labelled_row(info_page(client, owner), "에이전트")
    assert len(sheet_chips(agent)["backend"]["options"]) == 5 and sheet_texts(agent) == [applies]
    reshow(bin_dir, {"backend": "claude"}, NEW_CHOICES)
    me = labelled_row(data, "모델 · 노력")
    c = sheet_chips(me)
    assert [o["value"] for o in c["model"]["options"]] == ["", "opus", "sonnet", "haiku"] and c["model"]["value"] == "opus"
    assert [(o["value"], o["label"]) for o in c["effort"]["options"]] == [
        ("", "기본"), ("low", "낮음"), ("medium", "중간"), ("high", "높음"), ("xhigh", "매우 높음"), ("max", "최대")]
    assert c["effort"]["value"] == "high"
    assert "운영 일은 따로 정한 모델(sonnet)을 그대로 써요." in sheet_texts(me)
    assert [n["action"]["name"] for n in walk(me["click"]["body"]) if n.get("type") == "button"] == ["set_model_effort"]

    # 엔진이 모델 목록을 모르는 에이전트(Codex) → 이름 입력칸 + 노력 칩
    reshow(bin_dir, {"backend": "codex"}, NEW_CHOICES | {"backend": "codex", "choices": None})
    me = labelled_row(info_page(client, owner), "모델 · 노력")
    assert [n["id"] for n in walk(me["click"]["body"]) if n.get("type") == "text_field"] == ["model"]
    assert [o["value"] for o in sheet_chips(me)["effort"]["options"]] == ["", "low", "medium", "high"]
    # 노력이 없는 에이전트(grok) → 노력 칩 대신 한 줄, 값은 모델만
    reshow(bin_dir, {"backend": "grok"}, NEW_CHOICES | {"backend": "grok", "choices": None})
    data = info_page(client, owner)
    me = labelled_row(data, "모델 · 노력")
    assert "effort" not in sheet_chips(me) and "이 모델은 노력을 고르지 않아요" in sheet_texts(me) and "grok" in texts(data)
    # 옛 앱 → 보기만
    old = info_page(client, owner, {"X-Moonlet-UI": str(SHEET_RENDERER - 1)})
    assert "click" not in labelled_row(old, "에이전트") and "click" not in labelled_row(old, "모델 · 노력")


def test_set_backend_and_model_effort_call_engine(env):
    client, bin_dir = env
    home = engine_module(client, bin_dir, {"model": "opus", "effort": "high"}, NEW_CHOICES)
    path = str(home.parents[2])
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    owner = login(client, OWNER)
    params = {"node": "tftf:/", "addr": "/DV"}

    def act(name, form):
        return action(client, owner, "tf/module/info", name, params=params, form=form)

    assert toast_of(act("set_backend", {"backend": "claude"})) == "바뀐 곳이 없어요"
    r = act("set_backend", {"backend": "kimi"})  # 엔진이 '이 기기에 없음'이라 준 에이전트 → 서버가 막는다
    assert r.status_code == 400 and "이 Mac에서 쓸 수 없는 에이전트예요: kimi CLI가 이 기기에 없어요" in r.text
    assert act("set_backend", {"backend": "gpt"}).status_code == 400
    assert not set_calls(bin_dir)
    r = act("set_backend", {"backend": "codex"})
    assert r.status_code == 200, r.text
    assert toast_of(r) == "다음 실행부터 Codex로 돌아요"
    [c] = set_calls(bin_dir)
    assert "--backend=codex" in c and c[-3:] == ["--", path, "DV"]  # 모델·노력은 엔진이 그 에이전트 기본으로

    assert toast_of(act("set_model_effort", {"model": "opus", "effort": "high"})) == "바뀐 곳이 없어요"
    assert act("set_model_effort", {"model": "gpt-x", "effort": ""}).status_code == 400
    r = act("set_model_effort", {"model": "opus", "effort": "max"})  # 노력만
    assert toast_of(r) == "다음 실행부터 opus · 최대로 돌아요"
    assert "--effort=max" in set_calls(bin_dir)[-1] and set_calls(bin_dir)[-1][-3:] == ["--", path, "DV"]
    # 노력 없는 모델로 바꾸면서 시트에 남은 노력은 넘기지 않는다 — 엔진이 기본으로 돌린다
    r = act("set_model_effort", {"model": "haiku", "effort": "max"})
    assert toast_of(r) == "다음 실행부터 haiku로 돌아요"
    assert set_calls(bin_dir)[-1][-4:] == ["--", path, "DV", "haiku"] and not any(a.startswith("--effort") for a in set_calls(bin_dir)[-1])
    assert before == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}  # 홈은 엔진이 고친다


SET_ALL = {
    "dry_run": True, "applies": "바꾸지 않음(미리보기)",
    "changed": [{"module": "DV", "before": {"backend": None, "model": "opus", "effort": None},
                 "after": {"backend": None, "model": None, "effort": None}, "changed": True,
                 "kept_by_kind": [{"module": "DV", "kind": "ops", "backend": None, "model": "sonnet"}]}],
    "unchanged": ["Leader"], "skipped": ["AU"],
    "kept_by_kind": [{"module": "DV", "kind": "ops", "backend": None, "model": "sonnet"}],
}


def test_settings_screen_previews_with_engine_dry_run_and_applies(env):
    """전체 설정(UX-227 3번): 에이전트 칩 · 모델 · 노력 줄 · 요약 · [M개 모듈 바꾸기] · 바뀌는/그대로인 모듈 — 미리보기는 엔진 dry-run 결과만."""
    client, bin_dir = env
    engine_module(client, bin_dir, {"model": "opus"}, NEW_CHOICES)
    data = json.loads((bin_dir / "data.json").read_text())
    data["set-all"] = SET_ALL
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    owner = login(client, OWNER)
    r = screen(client, owner, "tf/settings", node="tftf:/")
    assert r.status_code == 200, r.text
    page = r.json()
    t = texts(page)
    assert page["title"] == "tftf 전체 설정" and page["bg"] == "bg_grouped"
    [pick] = [n for n in walk(page["body"]) if n.get("type") == "list_item" and n.get("overline") == "모델 · 노력"]
    assert pick["headline"] == "기본 · 기본" and pick["action"]["type"] == "sheet"
    assert [x["action"]["name"] for x in walk(pick["action"]["body"]) if x.get("type") == "button"] == ["preview"]
    for want in ("에이전트", "2개 중 1개 모듈이 바뀌어요", "스크립트 모듈 1개는 빠져요", "바뀌는 모듈", "구축",
                 "Claude Code · opus · 기본 → Claude Code · 기본 · 기본", "운영 일은 따로 정한 모델(sonnet)을 그대로 써요.",
                 "그대로인 모듈", "Leader", "감사", "스크립트라 빠져요"):
        assert want in t, want
    [btn] = [n for n in walk(page["body"]) if n.get("type") == "button" and n.get("label", "").endswith("모듈 바꾸기")]
    assert btn["label"] == "1개 모듈 바꾸기"
    assert btn["action"]["confirm"] == "1개 모듈의 에이전트·모델·노력을 바꿀까요? 다음 실행부터 적용돼요."
    [dry] = set_calls(bin_dir, "set-all")
    assert "--dry-run" in dry and {"--backend=claude", "--model=", "--effort="} <= set(dry)
    # 에이전트 칩을 바꾸면 그 값으로 다시 미리 본다(모델·노력은 그 에이전트 기본)
    params = {"node": "tftf:/"}
    r = action(client, owner, "tf/settings", "preview", params=params, form={"backend": "codex", "model": "opus", "effort": "high"})
    assert r.status_code == 200, r.text
    assert {"--backend=codex", "--model=", "--effort=", "--dry-run"} <= set(set_calls(bin_dir, "set-all")[-1])
    # 같은 에이전트에서 모델 · 노력 [확인]
    p2 = {"node": "tftf:/", "b": "codex"}
    action(client, owner, "tf/settings", "preview", params=p2, form={"backend": "codex", "model": "gpt-5", "effort": "high"})
    assert {"--backend=codex", "--model=gpt-5", "--effort=high"} <= set(set_calls(bin_dir, "set-all")[-1])
    # 못 쓰는 에이전트 → 빨간 줄, 버튼 없음, 엔진 미리보기도 부르지 않는다
    n = len(set_calls(bin_dir, "set-all"))
    page = screen(client, owner, "tf/settings", node="tftf:/", b="kimi").json()
    assert "Kimi Code: kimi CLI가 이 기기에 없어요" in texts(page) and len(set_calls(bin_dir, "set-all")) == n
    assert not [x for x in walk(page["body"]) if x.get("type") == "button" and "모듈 바꾸기" in x.get("label", "")]
    # 적용 — dry-run 없이, 고른 값 그대로
    r = action(client, owner, "tf/settings", "apply_all", params={"node": "tftf:/", "b": "codex", "e": "high"})
    assert r.status_code == 200, r.text
    assert toast_of(r) == "1개 모듈을 바꿨어요 · 다음 실행부터 적용돼요" and [e["type"] for e in r.json()["effects"]] == ["toast", "reload"]
    last = set_calls(bin_dir, "set-all")[-1]
    assert "--dry-run" not in last and {"--backend=codex", "--model=", "--effort=high"} <= set(last) and "--via=moonlet" in last
    # 모두 같은 값이면 버튼 대신 한 줄
    data["set-all"] = SET_ALL | {"changed": [], "unchanged": ["Leader", "DV"]}
    (bin_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    assert "모두 이미 이 설정이에요" in texts(screen(client, owner, "tf/settings", node="tftf:/").json())
    # 하위 tf는 보기 전용
    assert screen(client, owner, "tf/settings", node="tftf:/DV").status_code == 400


def test_chat_prompt_and_context_use_tf_read_commands_only(env):
    """대화 하네스의 시스템 프롬프트(규칙 → 플레이북 → 읽기 전용 안내, 비밀 꼴 가림)와 질문 앞 맥락(이 모듈의 티켓 + 질문에 나온 티켓).
    맥락은 tf 읽기 명령으로만 만든다 — 상태를 바꾸는 명령을 부르지 않고 홈도 고치지 않는다. 엔진 턴은 test_ccengine_scope, 화면은 test_tf_chat."""
    client, bin_dir = env
    home = make_home(client, bin_dir)
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    cli, node = client.app.state.tf, tf.load_nodes(client.app.state.settings)[0]
    h = tf_module.module_harness(tf_module.load_info(cli, node, "/DV"))
    assert (h.cwd, h.model, h.tools) == (home, "opus", ("Read", "Glob", "Grep"))  # 실행 때와 같은 모델(agent.toml model)
    assert h.prompt.index("층 규칙 본문") < h.prompt.index("미션 본문") < h.prompt.index("운영 반장") < h.prompt.index("읽기 전용 대화")
    assert OAUTH not in h.prompt
    ctx = tf_module.chat_context(cli, node, "/DV", "UP-10은 왜 이렇게 했어?")
    assert "## 지금 맡은 티켓 (/DV)" in ctx and "DV-45" in ctx and "## 티켓 UP-10" in ctx and "# 지난 대화" not in ctx
    tf_cmds = {" ".join(c["args"][:2]) if c["args"][0] in ("ticket", "module") else c["args"][0] for c in calls(bin_dir)}
    assert tf_cmds <= {"rules", "module show", "ticket board", "ticket list", "ticket show"}
    assert before == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}


def test_split_rules_and_mask():
    parts = tf_module.split_rules(RULES)
    assert [s.split(" ")[0] for s, _ in parts] == ["이", "/DV의", "/DV의", "/DV의"]
    assert "가짜 머리" in parts[0][1]
    text, n = tf_module.mask(f'a {OAUTH}-xyz_1 b "{tf_module._PKEY}": "-----BEGIN" ghp_' + "a" * 30)
    assert n == 3 and OAUTH not in text and "ghp_" not in text


@pytest.mark.live
def test_live_real_modules_load():
    """이 맥의 진짜 tf 노드의 모든 모듈로 설정·프롬프트를 읽어 본다(내용은 찍지 않고 개수만)."""
    from moonlet_server.config import Settings

    settings = Settings(_env_file=None)
    cli = tf.TfCli(settings)
    nodes = [n for n in tf.load_nodes(settings) if n.alive]
    if not nodes:
        pytest.skip("살아 있는 tf 노드 없음")
    for node in nodes:
        for m in [x for x in cli.board(node)["modules"] if x["address"].startswith("/")]:
            info = tf_module.load_info(cli, node, m["address"])
            print(node.id, m["address"], "home" if info.home else "no-home", info.backend, info.model,
                  [d.key for d in info.docs], len(info.skills), "masked", info.masked, len(info.system_prompt()))
            assert info.docs, (node.id, m["address"])


@pytest.mark.live
def test_live_set_all_dry_run_renders():
    """진짜 엔진의 model_choices.backends와 set-all --dry-run(바꾸지 않음, taskforce-engine#432)을 전체 설정 화면 줄 글로 풀어 본다."""
    from moonlet_server.config import Settings
    from moonlet_server.ui.screens.tf import _choice_label, _conf_label

    settings = Settings(_env_file=None)
    cli = tf.TfCli(settings)
    nodes = [n for n in tf.load_nodes(settings) if n.alive and n.is_root]
    if not nodes:
        pytest.skip("살아 있는 루트 tf 노드 없음")
    for node in nodes:
        board = cli.board(node)
        backends = next((b for m in board["modules"] if tf.MODULE_ADDR.match(m["address"])
                         if (b := (cli.module(node, m["address"]).get("model_choices") or {}).get("backends"))), None)
        if not backends:
            print(node.id, "옛 엔진 — backends 없음")
            continue
        for b, c in backends.items():
            print(node.id, b, "models", None if c["models"] is None else [x["model"] for x in c["models"]], "efforts", c["efforts"],
                  "error", c["error"], "기본 →", _choice_label("", "", c))
        for b in ("claude", "codex"):
            try:
                plan = cli.set_all(node, None, b, "", "", dry_run=True)
            except tf.TfError as e:
                print(node.id, b, "거절:", e)
                continue
            print(node.id, b, "바뀜", len(plan["changed"]), "그대로", len(plan["unchanged"]), "빠짐", plan["skipped"])
            for x in plan["changed"]:
                print("  ", x["module"], _conf_label(x["before"], backends), "→", _conf_label(x["after"], backends))
