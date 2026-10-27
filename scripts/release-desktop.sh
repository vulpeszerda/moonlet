#!/usr/bin/env bash
# macOS 데스크톱 릴리스 배포: versionCode 올리기 → DMG 빌드 → 서버에 게시 → 데스크톱 기기에 업데이트 알림
# 게시하면 첫 설치용 공개 주소(https://moonlet.stella-forge.com/download/desktop)도 이 버전을 준다.
#
#   scripts/release-desktop.sh <versionName> ["변경 내용"] [--mandatory] [--no-announce]
#   예) scripts/release-desktop.sh 1.0.1 "자체 업데이트"     (versionName은 macOS 규칙상 1.x 이상)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION_NAME="${1:?사용법: $0 <versionName> [\"변경 내용\"] [--mandatory] [--no-announce]}"
NOTES="${2:-}"
shift $(( $# >= 2 ? 2 : 1 ))

PROPS="$ROOT/client/apps/desktop/version.properties"
CURRENT_CODE="$(grep -E '^versionCode=' "$PROPS" | cut -d= -f2)"
NEXT_CODE=$((CURRENT_CODE + 1))

if [ ! -x "${JAVA_HOME:-}/bin/java" ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi

echo "▶ $VERSION_NAME (versionCode $CURRENT_CODE → $NEXT_CODE) DMG 빌드"
(cd "$ROOT/client" && ./gradlew :apps:desktop:packageDmg -q \
    -Pmoonlet.versionCode="$NEXT_CODE" -Pmoonlet.versionName="$VERSION_NAME")
DMG="$ROOT/client/apps/desktop/build/compose/binaries/main/dmg/Moonlet-$VERSION_NAME.dmg"

echo "▶ 서버에 게시"
(cd "$ROOT/server" && uv run python -m moonlet_server.release_cli desktop "$DMG" \
    --version-code "$NEXT_CODE" --version-name "$VERSION_NAME" --notes "$NOTES" "$@")

# 게시에 성공했을 때만 버전 파일을 올린다.
sed -i '' -e "s/^versionCode=.*/versionCode=$NEXT_CODE/" -e "s/^versionName=.*/versionName=$VERSION_NAME/" "$PROPS"
echo "✔ 완료. version.properties 변경을 커밋하세요(strict 레포면 PR로)."
