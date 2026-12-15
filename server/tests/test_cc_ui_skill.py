"""답 꾸미기 상세 규격을 그리핀 패키지 스킬 `moonlet-ui`로 뺐다(집주인 지시 LEADER-1364).

- 그리핀(다섯 백엔드 공통 — claude·codex·grok·kimi·opencode): 공통 층에는 언제 쓰나·검사·5개 제한 + 스킬 안내 한 줄만. 규격은 스킬로 받는다.
- 스킬을 못 받는 프로필(노바·tf 모듈 대화): 같은 스킬 파일을 읽어 지금까지처럼 규격 전문을 받는다(원본은 스킬 폴더 한 곳).
"""

from pathlib import Path

from moonlet_server.ccengine import profile, runner, worker
from moonlet_server.ccengine.backends import BACKENDS
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine, _sess

FIVE = ("codex", "grok", "kimi", "opencode")  # + claude(_argv)
# 옮기기 전 common.md에 있던 규격의 줄 머리 — 스킬 없는 프로필은 이것을 모두 그대로 받아야 한다
SPEC_MARKS = ("`card`: `title`(60자)", "`stats`: `items` 2~4개", "`steps`: `items` 1~8개", "`actions`: `items` 1~4개",
              "`gallery`: `images` 2~8개", "`chart`: `kind`(`line`", "`canvas`(좌표로 그리는 그림)", '{"template":"chart"',
              '{"template":"canvas"', "- 그림 글 `color`는 비워 둡니다", "`paper` 채우기·선은", "`{\"tree\": <SDUI 노드>}` 자유형을 쓰고",
              '{"type":"open_url"', '{"type":"sheet"', "가로 줄(`row`)", '{"type":"progress"', "글자 수는 좁은 화면에서",
              "차트·그림은 다른 템플릿 안에 넣지 않습니다", "hex 안 됨")
KEEP = ("```moonlet-ui", "mcp__moonlet_ui__check_ui", "`answer`에 답 전체", "블록은 5개까지", "요점 한 줄")


def _ctx_of(argv: list[str]) -> str:
    return argv[argv.index("--append-system-prompt") + 1]


def test_spec_lives_only_in_skill():
    """규격 원본은 스킬 폴더 한 곳: common.md에는 템플릿 규격·예시가 없고, 스킬 본문 + references에 모두 있다."""
    common = profile.COMMON.read_text()
    assert all(k in common for k in KEEP)
    assert '{"template"' not in common and "`canvas`(" not in common and "`stats`:" not in common
    skill = "\n".join(p.read_text() for p in sorted(profile.UI_SKILL.rglob("*.md")))
    assert all(m in skill for m in SPEC_MARKS)
    assert [p.name for p in sorted((profile.UI_SKILL / "references").iterdir())] == sorted(profile.UI_REFERENCES)


def test_skill_front_matter_and_pointers():
    """스킬 앞머리(name·description)가 있고, 본문이 가리키는 references 파일이 모두 있다."""
    text = (profile.UI_SKILL / "SKILL.md").read_text()
    meta = worker._front_matter(text)
    assert meta["name"] == "moonlet-ui" and "moonlet-ui" in meta["description"]
    for r in profile.UI_REFERENCES:
        assert f"references/{r}" in text and (profile.UI_SKILL / "references" / r).is_file()
    assert Path(profile.UI_SKILL_NOTE.split("`")[3]).is_file()  # 안내 한 줄의 비상 경로(스킬이 안 보일 때 Read)


def test_griffin_five_backends_get_short_common_and_skill(cfg, tmp_path):  # noqa: F811
    """다섯 백엔드 모두 같은 짧은 공통 층(스킬 안내 포함)을 받고, 규격 전문은 받지 않는다. 백엔드마다 분기하지 않는다."""
    e = _bare_engine(cfg)
    short = profile.common(profile.PROFILES[profile.GRIFFIN])
    assert profile.UI_SKILL_NOTE in short and all(k in short for k in KEEP)
    assert profile.ui_min() and profile.ui_min() in short  # 스킬의 "## 최소 꼴" 한 줄(도구를 잘 안 부르는 모델용)
    assert profile.UI_MIN_HEAD not in profile.ui_spec()  # 규격 전문을 받는 프로필에는 안 붙는다(지금 그대로)
    ctxs = {"claude": _ctx_of(e._argv(_sess(), False)), **{n: BACKENDS[n].rules(e) for n in FIVE}}
    for name, ctx in ctxs.items():
        assert ctx.startswith(short + "\n\n"), name
        assert '"kind":"line","title":"우리집 에너지"' not in ctx and "`canvas`(좌표" not in ctx, name
    # 스킬 전달: claude는 --plugin-dir(패키지 = 스킬 폴더의 부모), 나머지는 각 CLI가 찾는 자리에 symlink — references도 따라간다
    argv = e._argv(_sess(), False)
    assert str(worker.PACKAGE_DIR) in [argv[i + 1] for i, a in enumerate(argv) if a == "--plugin-dir"]
    for name in FIVE:
        b = BACKENDS[name]
        root = b.skills_root(e) if name == "opencode" else tmp_path / name / b.skills_dir
        assert "moonlet-ui" in worker.link_skills(worker.plugin_dirs(cfg.worker), root), name
        assert (root / "moonlet-ui" / "references" / "chart.md").read_text() == (profile.UI_SKILL / "references/chart.md").read_text()


def test_skillless_profiles_keep_full_spec(cfg, tmp_path):  # noqa: F811
    """노바·tf 모듈 대화(스킬 없음, 격리)는 지금까지처럼 규격 전문을 받는다 — 스킬 파일을 읽어 붙인다(노바의 다른 백엔드도)."""
    from test_cc_profile import _harness
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    spec = profile.ui_spec()
    assert all(m in spec for m in SPEC_MARKS)
    assert "더 읽을 것" not in spec and "name: moonlet-ui" not in spec and "references/" not in spec
    nova_tools = ("Read", *runner.NOVA_TOOLS)
    for scope, tools in (("tf_module", ("Read",)), ("nova", nova_tools)):
        h = e._check_harness(_harness(home, tools), scope)
        ctx = _ctx_of(e._read_argv({"claude_name": "m", "scope": scope}, h, False))
        assert spec in ctx and profile.UI_SKILL_NOTE not in ctx, scope
    p = profile.of("nova").with_harness(e._check_harness(_harness(home, nova_tools), "nova"), {})
    for name in FIVE:
        ctx = BACKENDS[name].nova_rules(e, p)
        assert spec in ctx and profile.UI_SKILL_NOTE not in ctx, name


def test_missing_skill_falls_back_to_common_only(monkeypatch, tmp_path):
    """스킬 폴더가 없어도(설치 누락) 공통 층은 남는다 — 검사 도구·5개 제한은 그대로 받는다."""
    monkeypatch.setattr(profile, "UI_SKILL", tmp_path / "없음")
    g = profile.common(profile.PROFILES[profile.GRIFFIN])
    n = profile.common(profile.PROFILES[profile.NOVA])
    assert all(k in g for k in KEEP) and n == profile.COMMON.read_text().strip()
