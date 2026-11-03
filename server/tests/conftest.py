import pytest


@pytest.fixture(autouse=True)
def _no_real_media_tools(monkeypatch):
    # 기본 도구 위치(~/workspace/image-gen 등)는 이 맥에 실제로 있다. 시험이 진짜 도구를 부르거나 watch를 띄우지 않게
    # 끄고, 미디어 도구 시험(test_tools.py)만 가짜 도구를 넣는다.
    monkeypatch.setenv("MOONLET_STUDIO_TOOLS", "")
    monkeypatch.setenv("MOONLET_STUDIO_WATCH", "false")


@pytest.fixture(autouse=True)
def _no_real_claude_usage(monkeypatch):
    # 이 맥에는 진짜 Claude 로그인이 있다. 시험이 키체인을 읽거나 Anthropic을 부르지 않게 조회를 끈다(UP-177).
    # 조회 자체는 test_claude_quota.py가 가짜 토큰·응답으로 시험한다.
    from moonlet_server import claude_quota

    monkeypatch.setattr(claude_quota, "oauth_usage", lambda: None)
