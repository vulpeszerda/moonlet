#!/usr/bin/env bash
# Android 릴리스 배포: versionCode 올리기 → 전용 키로 서명한 릴리스 빌드 → 서버에 게시 → 모든 기기에 업데이트 알림
#
#   scripts/release-android.sh <versionName> ["변경 내용"] [--mandatory] [--no-announce]
#   예) scripts/release-android.sh 0.1.1 "메시지 화면 개선"
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION_NAME="${1:?사용법: $0 <versionName> [\"변경 내용\"] [--mandatory] [--no-announce]}"
NOTES="${2:-}"
shift $(( $# >= 2 ? 2 : 1 ))

PROPS="$ROOT/client/apps/android/version.properties"
CURRENT_CODE="$(grep -E '^versionCode=' "$PROPS" | cut -d= -f2)"
NEXT_CODE=$((CURRENT_CODE + 1))

# 셸에 남은 잘못된 JAVA_HOME(예: 옛 Android Studio 경로)이 있어도 동작하도록 실제로 쓸 수 있는지 확인한다.
if [ ! -x "${JAVA_HOME:-}/bin/java" ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi

echo "▶ $VERSION_NAME (versionCode $CURRENT_CODE → $NEXT_CODE) 빌드"
(cd "$ROOT/client" && ./gradlew :apps:android:assembleRelease -q \
    -Pmoonlet.versionCode="$NEXT_CODE" -Pmoonlet.versionName="$VERSION_NAME")
APK="$ROOT/client/apps/android/build/outputs/apk/release/android-release.apk"

echo "▶ 서버에 게시"
(cd "$ROOT/server" && uv run python -m moonlet_server.release_cli android "$APK" \
    --version-code "$NEXT_CODE" --version-name "$VERSION_NAME" --notes "$NOTES" "$@")

# 게시에 성공했을 때만 버전 파일을 올린다.
sed -i '' -e "s/^versionCode=.*/versionCode=$NEXT_CODE/" -e "s/^versionName=.*/versionName=$VERSION_NAME/" "$PROPS"
echo "✔ 완료. version.properties 변경을 커밋하세요: git -C \"$ROOT\" commit -am \"Android $VERSION_NAME\""
