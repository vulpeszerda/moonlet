"""데스크톱 업데이트 서명(issue #826): 게시 때 서명이 붙고, 키가 없으면 데스크톱 게시를 멈춘다."""

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from moonlet_server import release_cli, release_signing, secret_store
from moonlet_server.config import Settings

# 앱 시험(DesktopUpdaterTest.signatureVectorMatchesServer)과 같은 값 — 서명할 글의 모양이 두 쪽에서 같은지 본다.
VECTOR_SEED = bytes(range(32))
VECTOR_PUBLIC = "A6EHv/POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg="
VECTOR_SIGNATURE = "nhWhUGp7xgtPpofgNVuJHpsn1JRdwrMvD5h5Ws5xSINukP2PkAgdX+yHdcxqMGsfb1vgTKATgU6svTHj/oD8Dg=="


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETS_VAULT_FILE", str(tmp_path / "secrets" / "vault.json"))
    return tmp_path


@pytest.fixture
def cli(vault, monkeypatch):
    settings = Settings(
        _env_file=None,
        owner_email="owner@example.com",
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{vault / 'test.db'}",
        releases_dir=str(vault / "releases"),
        release_lock_dir=str(vault / "locks"),
    )
    monkeypatch.setattr(release_cli, "get_settings", lambda: settings)
    artifact = vault / "Moonlet.msi"
    artifact.write_bytes(b"msi-bytes")

    def run(platform: str, code: int = 2) -> int:
        return release_cli.main([platform, str(artifact), "--version-code", str(code), "--version-name", "1.0.1", "--no-announce"])

    return run, vault / "releases"


def _public(b64: str) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(b64))


def test_signature_vector_is_fixed():
    key = Ed25519PrivateKey.from_private_bytes(VECTOR_SEED)
    assert release_signing.public_key_b64(key) == VECTOR_PUBLIC
    assert release_signing.signed_message("windows", 44, "AB" * 32) == (
        b"moonlet-update/v1\nwindows\n44\n" + b"ab" * 32
    )
    assert release_signing.sign(key, "windows", 44, "ab" * 32) == VECTOR_SIGNATURE


def test_keygen_stores_key_and_refuses_to_overwrite(vault):
    public = release_signing.keygen()
    stored = secret_store.get(release_signing.SIGNING_KEY_NAME)
    assert stored and stored not in public
    assert release_signing.public_key_b64(release_signing.load_key()) == public
    with pytest.raises(release_signing.SigningError):
        release_signing.keygen()  # 덮어쓰면 깔린 앱이 모두 업데이트를 못 받는다
    assert secret_store.get(release_signing.SIGNING_KEY_NAME) == stored


def test_check_app_matches_embedded_public_key(vault):
    # 배포 스크립트가 게시 전에 본다: 짝이 아닌 키로 서명하면 깔린 앱이 업데이트를 모두 거절한다.
    public = release_signing.keygen()
    source = vault / "DesktopUpdater.kt"
    source.write_text(f'package x\n\ninternal const val UPDATE_PUBLIC_KEY = "{public}"\n')
    assert release_signing.check_app(source) == public
    source.write_text(f'internal const val UPDATE_PUBLIC_KEY = "{VECTOR_PUBLIC}"\n')
    with pytest.raises(release_signing.SigningError):
        release_signing.check_app(source)
    assert release_signing.main(["check", str(source)]) == 1


def test_real_app_source_has_key_line():
    # 앱 파일의 공개 키 줄 모양이 바뀌면 check가 못 찾는다 — 실제 파일로 본다.
    from pathlib import Path

    source = Path(__file__).resolve().parents[2] / "client/apps/desktop/src/main/kotlin/com/stellaforge/moonlet/desktop/DesktopUpdater.kt"
    assert release_signing.APP_KEY_LINE.search(source.read_text())


def test_desktop_publish_without_key_stops_before_upload(cli):
    run, releases = cli
    assert run("windows") == 1
    assert not (releases / "windows" / "latest.json").exists()


def test_desktop_publish_signs_platform_version_and_hash(cli):
    run, releases = cli
    public = release_signing.keygen()
    assert run("windows") == 0 and run("desktop", 3) == 0
    for platform, code in (("windows", 2), ("desktop", 3)):
        latest = json.loads((releases / platform / "latest.json").read_text())
        message = release_signing.signed_message(platform, code, latest["sha256"])
        _public(public).verify(base64.b64decode(latest["signature"]), message)  # 틀리면 InvalidSignature
        history = json.loads((releases / platform / "history.jsonl").read_text().splitlines()[-1])
        assert history["signature"] == latest["signature"]


def test_android_publish_needs_no_key(cli):
    run, releases = cli
    assert run("android") == 0  # Android는 OS가 서명을 확인한다 — 키가 없어도 게시된다
    assert json.loads((releases / "android" / "latest.json").read_text())["signature"] == ""
