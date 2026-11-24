"""데스크톱 업데이트 파일 서명(Moonlet issue #826).

데스크톱 앱은 서버가 준 sha256만 믿고 MSI·DMG를 설치했다. 서버나 releases/가 뚫리면 해시도 함께 바꿀 수 있어
가족 모든 데스크톱에서 코드가 실행된다. 그래서 게시할 때 Ed25519 비밀 키로 "플랫폼·버전·해시"에 서명해
latest.json에 넣고, 앱은 자기 안에 든 공개 키로 서명이 맞을 때만 설치한다.

- 비밀 키는 서버 설정(server.env)·releases/에 두지 않고, 이 맥의 비밀 저장소(~/.secrets/vault.json,
  집주인 결정 UP-214·219)에 SIGNING_KEY_NAME으로 둔다. 서버 프로세스는 이 값을 쓰지 않는다 — 배포 스크립트의 게시 단계만 꺼낸다.
  이름이 MOONLET_으로 시작해 그리핀 세션은 `secret get`으로 꺼낼 수 없다(UP-219 B).
- 서명할 글(SIGNED_PREFIX 버전 1)은 앱의 DesktopUpdater.kt `signedMessage`와 글자 그대로 같아야 한다.

  uv run python -m moonlet_server.release_signing keygen   # 한 번만: 키를 만들어 저장소에 넣고 공개 키만 찍는다
  uv run python -m moonlet_server.release_signing pubkey   # 저장소의 키로 공개 키를 다시 찍는다
  uv run python -m moonlet_server.release_signing check <DesktopUpdater.kt>  # 앱에 든 공개 키와 짝인지(배포 스크립트가 게시 전에)
"""

import argparse
import base64
import re
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import secret_store

SIGNING_KEY_NAME = "MOONLET_UPDATE_SIGNING_KEY"
SIGNED_PREFIX = "moonlet-update/v1"
# 서명하는 릴리스 플랫폼. Android는 OS가 서명 키 일치·다운그레이드 금지를 확인하므로 뺀다.
SIGNED_PLATFORMS = {"desktop", "windows"}


class SigningError(RuntimeError):
    pass


def signed_message(platform: str, version_code: int, sha256: str) -> bytes:
    return f"{SIGNED_PREFIX}\n{platform}\n{version_code}\n{sha256.lower()}".encode()


def _private_key(raw_b64: str) -> Ed25519PrivateKey:
    try:
        return Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw_b64, validate=True))
    except ValueError as e:
        raise SigningError(f"서명 키 형식이 잘못됐어요({SIGNING_KEY_NAME}): {type(e).__name__}") from None


def load_key() -> Ed25519PrivateKey:
    raw = secret_store.get(SIGNING_KEY_NAME)
    if not raw:
        raise SigningError(f"비밀 저장소에 서명 키({SIGNING_KEY_NAME})가 없어요 — 데스크톱 업데이트를 서명할 수 없어 게시하지 않아요")
    return _private_key(raw)


def sign(key: Ed25519PrivateKey, platform: str, version_code: int, sha256: str) -> str:
    return base64.b64encode(key.sign(signed_message(platform, version_code, sha256))).decode()


def public_key_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def keygen() -> str:
    """새 키를 저장소에 넣고 공개 키(base64)를 돌려준다. 이미 있으면 덮어쓰지 않는다 — 덮으면 깔린 앱이 모두 업데이트를 못 받는다."""
    if secret_store.get(SIGNING_KEY_NAME):
        raise SigningError(f"이미 {SIGNING_KEY_NAME}가 있어요. 바꾸면 깔린 데스크톱 앱이 업데이트를 못 받으니 지우고 다시 만들지 마세요")
    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    secret_store.put(
        SIGNING_KEY_NAME,
        base64.b64encode(raw).decode(),
        "데스크톱 업데이트 서명 비밀 키(Ed25519) — 잃거나 바꾸면 깔린 데스크톱 앱이 업데이트를 못 받음(issue #826)",
        "release-signing",
    )
    return public_key_b64(key)


APP_KEY_LINE = re.compile(r'^internal const val UPDATE_PUBLIC_KEY = "([^"]*)"', re.MULTILINE)


def check_app(source: Path) -> str:
    """저장소의 키가 앱(DesktopUpdater.kt)에 든 공개 키와 짝인지 본다. 다르면 게시한 업데이트를 앱이 모두 거절한다."""
    match = APP_KEY_LINE.search(source.read_text())
    if not match:
        raise SigningError(f"앱 공개 키 줄(UPDATE_PUBLIC_KEY)을 찾지 못했어요: {source}")
    ours = public_key_b64(load_key())
    if match.group(1) != ours:
        raise SigningError("저장소의 서명 키가 앱에 든 공개 키와 짝이 아니에요 — 게시하면 데스크톱 앱이 업데이트를 거절해요")
    return ours


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="데스크톱 업데이트 서명 키")
    parser.add_argument("command", choices=["keygen", "pubkey", "check"])
    parser.add_argument("app_source", nargs="?", type=Path, help="check: 앱 DesktopUpdater.kt 경로")
    args = parser.parse_args(argv)
    try:
        if args.command == "keygen":
            print(keygen())
        elif args.command == "check":
            if args.app_source is None:
                parser.error("check에는 DesktopUpdater.kt 경로가 필요해요")
            print(check_app(args.app_source))
        else:
            print(public_key_b64(load_key()))
    except (SigningError, secret_store.SecretError) as e:
        print(f"✘ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
