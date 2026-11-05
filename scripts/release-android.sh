#!/usr/bin/env bash
# Android 릴리스 배포: versionCode 올리기 → 전용 키로 서명한 릴리스 빌드 → 서버에 게시 → 모든 기기에 업데이트 알림
# → 같은 APK를 Firebase App Distribution에도 올림(서버보다 빨리 받는 길)
#
#   scripts/release-android.sh <versionName> ["변경 내용"] [--mandatory] [--no-announce] [--no-firebase]
#   예) scripts/release-android.sh 0.1.1 "메시지 화면 개선"
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION_NAME="${1:?사용법: $0 <versionName> [\"변경 내용\"] [--mandatory] [--no-announce] [--no-firebase]}"
NOTES="${2:-}"
shift $(( $# >= 2 ? 2 : 1 ))

NO_FIREBASE=0
EXTRA_ARGS=()
for arg in "$@"; do
    if [ "$arg" = "--no-firebase" ]; then
        NO_FIREBASE=1
    else
        EXTRA_ARGS+=("$arg")
    fi
done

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
    --version-code "$NEXT_CODE" --version-name "$VERSION_NAME" --notes "$NOTES" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"})

# 게시에 성공했을 때만 버전 파일을 올린다.
sed -i '' -e "s/^versionCode=.*/versionCode=$NEXT_CODE/" -e "s/^versionName=.*/versionName=$VERSION_NAME/" "$PROPS"

if [ "$NO_FIREBASE" -eq 1 ]; then
    echo "… Firebase App Distribution 배포 건너뜀(--no-firebase)"
else
    GOOGLE_SERVICES="$ROOT/client/apps/android/google-services.json"
    FIREBASE_APP_ID="$(grep -m1 '"mobilesdk_app_id"' "$GOOGLE_SERVICES" | sed -E 's/.*: *"([^"]+)".*/\1/')"
    FIREBASE_SA="$HOME/srv/moonlet/secrets/firebase-service-account.json"
    FIREBASE_CMD=(npx -y firebase-tools@latest appdistribution:distribute "$APK" \
        --app "$FIREBASE_APP_ID" --project moonlet-909ac \
        --testers teksu.lee@gmail.com --release-notes "$NOTES")
    echo "▶ Firebase App Distribution에 배포(서버보다 빠른 길)"
    if GOOGLE_APPLICATION_CREDENTIALS="$FIREBASE_SA" "${FIREBASE_CMD[@]}"; then
        echo "✔ Firebase App Distribution 배포 완료"
    else
        echo "⚠ Firebase App Distribution 배포 실패(서버 게시는 유지됨). 다시 올리려면:"
        printf 'GOOGLE_APPLICATION_CREDENTIALS=%s \\\n' "$FIREBASE_SA"
        printf '%q ' "${FIREBASE_CMD[@]}"; echo
    fi
fi

echo "✔ 완료. version.properties 변경을 커밋하세요: git -C \"$ROOT\" commit -am \"Android $VERSION_NAME\""
