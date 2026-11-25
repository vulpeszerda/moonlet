"""비밀 토큰 저장소(secret_store.py) · `secret` 명령(scripts/secret) · 집주인 전용 화면 admin.secrets(설계 AR-38, DV-535)."""

import json
import logging
import os
import re
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from moonlet_server import secret_store as store
from moonlet_server.config import Settings
from moonlet_server.main import create_app

from test_api import OWNER, FakeGoogle, login

CLI = Path(__file__).resolve().parents[2] / "scripts" / "secret"
VALUE = "fake-value-do-not-leak-9z8y"  # 시험용 가짜 값 — 응답·로그·기록 어디에도 나오면 안 된다
UI = {"X-Moonlet-UI": "13"}


@pytest.fixture
def client(tmp_path):
    settings = Settings(_env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"),
                        tf_watch=False)
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c


def screen(client, headers, route="admin.secrets", params=None, ui=UI):
    return client.post("/api/ui/screen", json={"route": route, "params": params or {}}, headers=headers | ui)


def act(client, headers, action, form=None, args=None, route="admin.secrets", ui=UI):
    return client.post("/api/ui/action", json={"route": route, "params": {}, "action": action, "form": form or {}, "args": args or {}},
                       headers=headers | ui)


def inputs(node) -> list[tuple[str, str]]:
    """앱 collectInputs처럼 화면 전체(시트 안까지)의 글 입력 칸 (id, 값) — 겹치는 id도 그대로."""
    if isinstance(node, list):
        return [i for v in node for i in inputs(v)]
    if not isinstance(node, dict):
        return []
    here = [(node["id"], node["value"])] if node.get("type") == "text_field" else []
    return here + [i for v in node.values() for i in inputs(v)]


def sheet_args(page, title) -> dict:
    """제목이 title인 시트의 [저장] 명령 인자."""
    def walk(node):
        if isinstance(node, dict):
            yield node
            for v in node.values():
                yield from walk(v)
        elif isinstance(node, list):
            for v in node:
                yield from walk(v)
    [sheet] = [n for n in walk(page) if n.get("type") == "sheet" and n["title"] == title]
    [args] = [n["args"] for n in walk(sheet) if n.get("type") == "call" and n["name"] == "save"]
    return args


def strings(node) -> list[str]:
    if isinstance(node, str):
        return [node]
    children = node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
    return [s for v in children for s in strings(v)]


def save(client, headers, title, **typed):
    """시트 하나에 typed({name·description·value})를 적고 [저장] — 앱처럼 화면의 모든 칸을 함께 보낸다."""
    page = screen(client, headers).json()
    args = sheet_args(page, title)
    form = dict(inputs(page)) | {f"{k}:{args['k']}": v for k, v in typed.items()}
    return act(client, headers, "save", form=form, args=args)


def cli(*args, stdin="", env_file=None, extra_env=None):
    env = {k: v for k, v in os.environ.items() if k != "MOONLET_CC_SESSION"}  # 그리핀 안에서 pytest를 돌려도 같은 결과
    env |= {"SECRETS_VAULT_FILE": str(env_file or store.vault_path()), **(extra_env or {})}
    return subprocess.run([sys.executable, str(CLI), *args], input=stdin, capture_output=True, text=True, env=env)


def test_store_permissions_mask_and_audit_without_value():
    store.put("OPENAI_API_KEY", VALUE, "이미지", "owner@example.com")
    path = store.vault_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(store.audit_path().stat().st_mode) == 0o600
    [e] = store.entries()
    assert e["mask"] == "••••9z8y" and VALUE not in json.dumps(e)
    store.put("SHORT_ONE", "abc12345", None, "mac-cli")
    assert next(e for e in store.entries() if e["name"] == "SHORT_ONE")["mask"] == "••••"
    # 값 없이 저장하면 설명만 바뀐다
    assert store.put("OPENAI_API_KEY", None, "바뀐 설명", "mac-cli") == "update"
    assert store.get("OPENAI_API_KEY") == VALUE
    store.remove("OPENAI_API_KEY", "mac-cli")
    assert store.get("OPENAI_API_KEY") is None
    audit = store.audit_path().read_text()
    assert VALUE not in audit and "9z8y" not in audit
    assert [(a["op"], a["name"]) for a in store.audit()] == [
        ("delete", "OPENAI_API_KEY"), ("update", "OPENAI_API_KEY"), ("add", "SHORT_ONE"), ("add", "OPENAI_API_KEY")]


def test_store_rejects_bad_names_and_empty_new_value():
    for bad in ("lower", "1ABC", "A", "WITH-DASH", "A" * 65):
        with pytest.raises(store.SecretError):
            store.put(bad, VALUE, None, "x")
    with pytest.raises(store.SecretError):
        store.put("NEW_ONE", None, "설명만", "x")
    assert not store.vault_path().exists() or store.entries() == []


def test_concurrent_writes_keep_every_entry():
    def worker(i):
        for j in range(10):
            store.put(f"K_{i}_{j}", f"value-{i}-{j}-xxxxxxxx", None, "t")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store.entries()) == 40
    json.loads(store.vault_path().read_text())  # 깨지지 않았다
    assert len(store.audit_path().read_text().splitlines()) == 40


def test_cli_get_list_set_rm():
    r = cli("set", "GITHUB_TOKEN", "--desc", "issue 감시", stdin=VALUE + "\n")
    assert r.returncode == 0 and VALUE not in r.stdout + r.stderr
    assert cli("get", "GITHUB_TOKEN").stdout == VALUE  # 끝 줄바꿈 없이 그대로
    out = cli("list").stdout
    assert "GITHUB_TOKEN\t••••9z8y" in out and VALUE not in out and "mac-cli" in out
    assert cli("get", "NOPE").returncode == 1
    assert cli("rm", "GITHUB_TOKEN").returncode == 0
    assert cli("get", "GITHUB_TOKEN").returncode == 1
    assert "delete\tGITHUB_TOKEN" in cli("log").stdout


def test_cli_get_refuses_server_values_in_griffin_session():
    # UP-219 B: 그리핀 세션은 보호 경로 훅을 안 거치는 `secret get`으로도 서버 값을 못 꺼낸다(DV-613)
    store.put("MOONLET_JWT_SECRET", VALUE, None, "t")
    store.put("GITHUB_TOKEN", VALUE, None, "t")
    griffin = {"MOONLET_CC_SESSION": "7"}
    r = cli("get", "MOONLET_JWT_SECRET", extra_env=griffin)
    assert r.returncode == 2 and r.stdout == "" and VALUE not in r.stderr and "그리핀" in r.stderr
    assert cli("get", "MOONLET_NOPE", extra_env=griffin).returncode == 2  # 있든 없든 같은 답(있는지도 안 알려 줌)
    assert cli("get", "GITHUB_TOKEN", extra_env=griffin).stdout == VALUE  # 서버 값이 아닌 토큰은 그대로
    assert cli("get", "MOONLET_JWT_SECRET").stdout == VALUE  # 그리핀 밖(맥 터미널·서버)은 그대로


def test_owner_adds_edits_deletes_and_value_never_comes_back(client, caplog):
    owner = login(client, OWNER)
    caplog.set_level(logging.DEBUG)
    r = save(client, owner, "토큰 추가", name="OPENAI_API_KEY", description="이미지 생성", value=VALUE)
    assert r.status_code == 200, r.text
    assert VALUE not in r.text
    assert store.get("OPENAI_API_KEY") == VALUE and store.entries()[0]["updated_by"] == OWNER
    page = screen(client, owner).json()
    body = json.dumps(page, ensure_ascii=False)
    assert "OPENAI_API_KEY" in body and "••••9z8y" in body and VALUE not in body
    # 줄을 누르면 수정 바텀시트(렌더러 12+) — 값 칸은 비어 있다
    assert '"type": "sheet"' in body and '"value": ""' in body
    # 옛 앱(렌더러 11)은 같은 내용의 화면으로
    old = json.dumps(screen(client, owner, ui={"X-Moonlet-UI": "11"}).json(), ensure_ascii=False)
    assert '"type": "sheet"' not in old and "admin.secrets/edit" in old
    edit = screen(client, owner, "admin.secrets/edit", {"n": "OPENAI_API_KEY"}).json()
    assert VALUE not in json.dumps(edit, ensure_ascii=False)
    # 값 칸을 비우고 저장 → 설명만 바뀜
    r = save(client, owner, "OPENAI_API_KEY", description="새 설명")
    assert r.status_code == 200 and store.get("OPENAI_API_KEY") == VALUE
    assert store.entries()[0]["description"] == "새 설명"
    assert VALUE not in json.dumps(r.json(), ensure_ascii=False)
    r = act(client, owner, "delete", args={"n": "OPENAI_API_KEY"})
    assert r.status_code == 200 and store.get("OPENAI_API_KEY") is None
    assert VALUE not in caplog.text and "9z8y" not in caplog.text


def test_bad_name_is_shown_as_error(client):
    owner = login(client, OWNER)
    r = save(client, owner, "토큰 추가", name="bad-name", value=VALUE)
    assert r.status_code == 400 and "대문자" in r.json()["detail"] and VALUE not in r.text


def two_tokens():
    store.put("AAA_TOKEN", "aaa-value-000000", "A 설명", "mac-cli")
    store.put("ZZZ_TOKEN", "zzz-value-000000", "Z 설명", "mac-cli")


def vault() -> dict:
    return {e["name"]: (store.get(e["name"]), e["description"]) for e in store.entries()}


def test_sheets_do_not_share_input_ids(client):
    """DV-1833: 앱은 화면 하나의 폼에 모든 시트의 칸을 id로 모은다 — 겹치면 다른 토큰의 설명·값이 저장된다."""
    owner = login(client, OWNER)
    two_tokens()
    page = screen(client, owner).json()
    ids = [i for i, _ in inputs(page)]
    assert len(ids) == len(set(ids)) == 3 + 2 * 2
    form = dict(inputs(page))
    assert {form["name:+"], form["description:+"], form["value:+"]} == {""}  # 추가 시트는 빈칸
    assert form["description:AAA_TOKEN"] == "A 설명" and form["value:AAA_TOKEN"] == ""


def test_saving_one_sheet_never_uses_what_is_typed_in_another(client):
    owner = login(client, OWNER)
    two_tokens()
    page = screen(client, owner).json()
    # A 시트와 추가 시트에 적어 둔 채 Z를 저장한다
    form = dict(inputs(page)) | {"value:AAA_TOKEN": VALUE, "description:AAA_TOKEN": "버린 설명", "name:+": "NEW_TOKEN", "value:+": VALUE}
    r = act(client, owner, "save", form=form | {"description:ZZZ_TOKEN": "새 Z"}, args=sheet_args(page, "ZZZ_TOKEN"))
    assert r.status_code == 200, r.text
    assert vault() == {"AAA_TOKEN": ("aaa-value-000000", "A 설명"), "ZZZ_TOKEN": ("zzz-value-000000", "새 Z")}
    # A의 값만 바꿔도 설명은 A 것 그대로
    assert save(client, owner, "AAA_TOKEN", value="aaa-value-111111").status_code == 200
    # 추가도 추가 시트의 칸만
    assert save(client, owner, "토큰 추가", name="NEW_TOKEN", value="new-value-000000").status_code == 200
    assert vault() == {"AAA_TOKEN": ("aaa-value-111111", "A 설명"), "ZZZ_TOKEN": ("zzz-value-000000", "새 Z"),
                       "NEW_TOKEN": ("new-value-000000", "")}


def test_form_is_reset_before_a_sheet_opens_and_after_saving(client):
    """앱은 시트를 닫거나 저장한 뒤 reload로는 적던 칸을 지킨다 — render라야 비밀 값이 폼에서 빠진다."""
    owner = login(client, OWNER)
    two_tokens()
    page = screen(client, owner).json()
    opens = [a for a in _actions(page) if any(c.get("type") == "sheet" for c in a)]
    assert len(opens) == 3 and all([c["type"] for c in a] == ["call", "sheet"] and a[0]["name"] == "fresh" for a in opens)
    typed = dict(inputs(page)) | {"value:AAA_TOKEN": VALUE}
    [fresh] = act(client, owner, "fresh", form=typed).json()["effects"]
    assert fresh == {"type": "render", "screen": page}
    for name, args in (("save", sheet_args(page, "AAA_TOKEN")), ("delete", {"n": "ZZZ_TOKEN"})):
        r = act(client, owner, name, form=typed, args=args)
        toast, shown = r.json()["effects"]
        assert toast["type"] == "toast" and VALUE not in r.text
        assert shown == {"type": "render", "screen": screen(client, owner).json()}


def _actions(node) -> list[list[dict]]:
    if isinstance(node, list):
        return [a for v in node for a in _actions(v)]
    if not isinstance(node, dict):
        return []
    a = node.get("action")
    return ([a if isinstance(a, list) else [a]] if a else []) + [x for v in node.values() for x in _actions(v)]


def test_save_from_a_sheet_drawn_before_this_change_is_refused(client):
    owner = login(client, OWNER)
    two_tokens()
    before = vault()
    old = {"name": "NEW_TOKEN", "description": "Z 설명", "value": VALUE}
    fresh = dict(inputs(screen(client, owner).json()))
    # 옛 칸만 왔을 때 · 옛 시트를 연 채 화면만 새로 받아 새 칸(빈값)도 함께 왔을 때
    for form in (old, old | fresh):
        for args in ({}, {"n": "AAA_TOKEN"}):
            r = act(client, owner, "save", form=form, args=args)
            assert r.status_code == 400 and "다시 열어" in r.json()["detail"] and VALUE not in r.text
    assert act(client, owner, "save", form=old, args={"k": "AAA_TOKEN"}).status_code == 400
    assert vault() == before


def test_edit_screen_of_old_apps_still_saves(client):
    owner = login(client, OWNER)
    two_tokens()
    edit = screen(client, owner, "admin.secrets/edit", {"n": "AAA_TOKEN"}, ui={"X-Moonlet-UI": "11"}).json()
    assert dict(inputs(edit)) == {"description": "A 설명", "value": ""}
    r = act(client, owner, "save", form=dict(inputs(edit)) | {"value": "aaa-value-111111"}, args={"n": "AAA_TOKEN"},
            route="admin.secrets/edit", ui={"X-Moonlet-UI": "11"})
    assert [e["type"] for e in r.json()["effects"]] == ["toast", "back"]
    r = act(client, owner, "save", form={"name": "NEW_TOKEN", "description": "새", "value": "new-value-000000"},
            route="admin.secrets/edit", ui={"X-Moonlet-UI": "11"})
    assert r.status_code == 200 and vault() == {
        "AAA_TOKEN": ("aaa-value-111111", "A 설명"), "ZZZ_TOKEN": ("zzz-value-000000", "Z 설명"), "NEW_TOKEN": ("new-value-000000", "새")}


@pytest.mark.parametrize("name", ["AAA_TOKEN", "MOONLET_JWT_SECRET"])
@pytest.mark.parametrize("value", ["overwrite-value-0123456789abcdef012345", ""])
def test_adding_an_existing_name_is_refused(client, name, value):
    """DV-1852: 추가로 있는 이름을 적으면 값·설명·수정 시각·감사 기록이 그대로다(시트·옛 앱 화면 모두)."""
    owner = login(client, OWNER)
    two_tokens()
    store.put("MOONLET_JWT_SECRET", "vault-signing-key-0123456789abcdef", "로그인 서명 키", "mac-cli")
    before = store.vault_path().read_bytes(), store.audit_path().read_bytes()
    for typed in (name, f" {name} "):  # 앞뒤 공백은 저장할 때 뗀다
        sheet = save(client, owner, "토큰 추가", name=typed, description="", value=value)
        edit = act(client, owner, "save", form={"name": typed, "description": "", "value": value},
                   route="admin.secrets/edit", ui={"X-Moonlet-UI": "11"})
        for r in (sheet, edit):
            assert r.status_code == 400 and r.json()["detail"] == "이미 있는 이름이에요. 목록에서 눌러 바꿔 주세요"
    assert (store.vault_path().read_bytes(), store.audit_path().read_bytes()) == before


def test_mac_cli_change_shows_on_screen(client):
    owner = login(client, OWNER)
    assert cli("set", "FROM_MAC_TOKEN", stdin="mac-side-value-1234").returncode == 0
    body = json.dumps(screen(client, owner).json(), ensure_ascii=False)
    assert "FROM_MAC_TOKEN" in body and "••••1234" in body and "맥" in body


@pytest.mark.parametrize("actor, who, log_who", [
    (OWNER, "앱", "앱"), ("mac-cli", "맥", "맥(CLI)"), ("dvops:DV-559", "맥", "맥"), ("release-signing", "맥", "맥"), ("", "맥", "맥")])
def test_who_changed_it_is_app_only_for_login_email(client, actor, who, log_who):
    """issue #891: 맥의 운영 스크립트가 한 일이 목록 줄·수정 시트·최근 기록에서 '앱'으로 보이지 않는다."""
    owner = login(client, OWNER)
    store.put("SOME_TOKEN", VALUE, None, actor)
    # 시각 뒤(글의 끝)에 붙는 누가 글자만 모은다: 목록 줄 supporting, 시트의 '마지막 수정', 최근 기록 supporting
    texts = [t for t in strings(screen(client, owner).json()) if re.search(r"\d\d/\d\d \d\d:\d\d · ", t)]
    assert [t.split(" · ")[-1] for t in texts if t.startswith("마지막 수정")] == [who]
    assert sorted(t.split(" · ")[-1] for t in texts if not t.startswith("마지막 수정")) == sorted([who, log_who])


def test_row_puts_server_mark_and_mask_first_without_trailing(client):
    """issue #892: 오른쪽 글이 이름 폭을 줄이지 않고, 보조 글이 두 줄에서 잘려도 '서버가 씀'·끝 4자가 남는다."""
    owner = login(client, OWNER)
    store.put("MOONLET_UPDATE_SIGNING_KEY", "fake-update-sign-0000000000a7b8", "긴 설명 " * 30, "mac-cli")
    store.put("GITHUB_TOKEN", "fake-github-000000c3d4", "issue 감시", "mac-cli")
    store.put("NO_DESCRIPTION", "short", None, "mac-cli")
    rows = {n["headline"]: n for n in _nodes(screen(client, owner).json(), "list_item") if n.get("leading")}
    assert not any(n.get("trailing") for n in rows.values())
    assert rows["MOONLET_UPDATE_SIGNING_KEY"]["supporting"].startswith("서버가 씀 · ••••a7b8 · 긴 설명")
    assert re.fullmatch(r"••••c3d4 · issue 감시 · \d\d/\d\d \d\d:\d\d · 맥", rows["GITHUB_TOKEN"]["supporting"])
    assert re.fullmatch(r"•••• · \d\d/\d\d \d\d:\d\d · 맥", rows["NO_DESCRIPTION"]["supporting"])


def _nodes(node, kind) -> list[dict]:
    if isinstance(node, list):
        return [n for v in node for n in _nodes(v, kind)]
    if not isinstance(node, dict):
        return []
    return ([node] if node.get("type") == kind else []) + [n for v in node.values() for n in _nodes(v, kind)]


def test_server_values_warn_before_change_or_delete(client):
    owner = login(client, OWNER)
    store.put("MOONLET_JWT_SECRET", VALUE, "로그인 서명 키", "mac-cli")
    body = json.dumps(screen(client, owner).json(), ensure_ascii=False)
    assert "서버가 씀" in body and "가족이 로그아웃" in body  # 줄 표시 + 지우기·저장 확인 창
    edit = json.dumps(screen(client, owner, "admin.secrets/edit", {"n": "MOONLET_JWT_SECRET"}).json(), ensure_ascii=False)
    assert edit.count("가족이 로그아웃") >= 3  # 경고 카드 · 저장 확인 · 지우기 확인


def test_short_jwt_secret_is_refused_but_change_still_works(client):
    """issue #818: 짧은 서명 키로는 서버가 다음 재시작 때 안 뜨므로 저장 전에 막는다. 긴 값으로 바꾸기·설명만 바꾸기는 그대로."""
    owner = login(client, OWNER)
    good = "vault-signing-key-0123456789abcdef"
    store.put("MOONLET_JWT_SECRET", good, "로그인 서명 키", "mac-cli")
    r = save(client, owner, "MOONLET_JWT_SECRET", value="too-short-key")
    assert "32바이트" in r.text and store.get("MOONLET_JWT_SECRET") == good
    rotated = "rotated-signing-key-0123456789abcdef0123"
    assert save(client, owner, "MOONLET_JWT_SECRET", value=rotated).status_code == 200
    assert store.get("MOONLET_JWT_SECRET") == rotated
    assert save(client, owner, "MOONLET_JWT_SECRET", description="새 설명").status_code == 200
    assert store.get("MOONLET_JWT_SECRET") == rotated
    # 다른 이름의 짧은 값은 그대로 저장된다
    assert save(client, owner, "토큰 추가", name="OTHER_TOKEN", value="abc").status_code == 200


def test_family_has_no_menu_and_no_api(client):
    owner = login(client, OWNER)
    assert "admin.secrets" in {m["key"] for m in client.get("/api/me", headers=owner).json()["menus"]}
    # 역할 권한이 아니므로 역할에서 켤 수도 없고, Captain으로 올려도 안 생긴다.
    assert client.patch("/api/admin/roles/crew", json={"permissions": ["home", "admin.secrets"]}, headers=owner).status_code == 400
    store.put("OPENAI_API_KEY", VALUE, None, "mac-cli")
    for email, role in (("family@example.com", "crew"), ("mate@example.com", "captain")):
        client.post("/api/admin/members", json={"email": email, "role_key": role}, headers=owner)
        other = login(client, email)
        assert "admin.secrets" not in {m["key"] for m in client.get("/api/me", headers=other).json()["menus"]}
        assert screen(client, other).status_code == 403
        assert screen(client, other, "admin.secrets/edit").status_code == 403
        assert act(client, other, "save", form={"name:+": "EVIL_TOKEN", "value:+": "x" * 20}, args={"k": "+"}).status_code == 403
        assert act(client, other, "fresh").status_code == 403
        assert act(client, other, "delete", args={"n": "OPENAI_API_KEY"}).status_code == 403
    assert store.get("OPENAI_API_KEY") == VALUE and store.get("EVIL_TOKEN") is None


def test_server_reads_jwt_secret_from_vault():
    """UP-219 답 B(DV-559): server.env 대신 vault에 둔 서버 비밀 키를 서버가 읽는다."""
    from moonlet_server import config

    store.put("MOONLET_JWT_SECRET", "vault-signing-key-0123456789abcdef", "로그인 서명 키", "mac-cli")
    config.get_settings.cache_clear()
    os.environ.pop("MOONLET_JWT_SECRET", None)
    try:
        assert config.get_settings().jwt_secret == "vault-signing-key-0123456789abcdef"
    finally:
        config.get_settings.cache_clear()
        os.environ.pop("MOONLET_JWT_SECRET", None)


def test_vault_secrets_do_not_leak_to_child_env(monkeypatch):
    """issue #824: vault의 서버 비밀을 Settings로만 읽고 os.environ에 넣지 않는다 — 서버가 띄우는 자식(tf·스튜디오 도구·
    claude)이 env를 찍어도 비밀이 없다. 환경에 이미 있는 값이 vault보다 앞서는 순서는 그대로."""
    import subprocess
    import sys

    from moonlet_server import config

    store.put("MOONLET_JWT_SECRET", "vault-signing-key-0123456789abcdef", "로그인 서명 키", "mac-cli")
    store.put("MOONLET_REALCALC_API_KEY", "vault-realcalc-key-0123", "부동산계산기", "mac-cli")
    store.put("MOONLET_NOT_A_FIELD", "vault-other-0123456789", "서버 칸 아님", "mac-cli")
    monkeypatch.delenv("MOONLET_JWT_SECRET", raising=False)
    monkeypatch.setenv("MOONLET_REALCALC_API_KEY", "env-wins")
    config.get_settings.cache_clear()
    try:
        settings = config.get_settings()
        assert settings.jwt_secret == "vault-signing-key-0123456789abcdef"
        assert settings.realcalc_api_key == "env-wins"
        assert "MOONLET_JWT_SECRET" not in os.environ and "MOONLET_NOT_A_FIELD" not in os.environ
        printed = subprocess.run([sys.executable, "-c", "import os; print(dict(os.environ))"],
                                 capture_output=True, text=True, check=True).stdout
        assert "vault-signing-key" not in printed and "vault-other" not in printed and "vault-realcalc" not in printed
    finally:
        config.get_settings.cache_clear()
