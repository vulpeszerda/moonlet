#!/usr/bin/env bash
# Android 릴리스 배포: versionCode 올리기 → 전용 키로 서명한 릴리스 빌드 → 서버에 게시 → 모든 기기에 업데이트 알림
# → 같은 APK를 Firebase App Distribution에도 올림(서버보다 빨리 받는 길)
#
#   scripts/release-android.sh <versionName> ["변경 내용"] [--mandatory] [--no-announce] [--no-firebase] [--precheck "<명령>"]
#   예) scripts/release-android.sh 0.1.1 "메시지 화면 개선"
#   --precheck: 빌드가 끝나고 게시 바로 전에 <명령>을 돌려 0이 아니면 게시하지 않고 종료 3(배포 보류·취소 확인용)
# 종료: 0 게시 · 1 실패 · 3 게시 전 확인이 멈춤 · 5 다른 Android 배포가 도는 중(잠금) · 6 이미 같은 번호가 게시됨(버전 파일이 뒤처짐)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# 플랫폼별 배포 잠금(LEADER-617): 잠금을 쥔 채 이 스크립트를 다시 실행한다. 아래는 잠금 안에서만 돈다.
. "$ROOT/scripts/release-lock.sh"
release_lock android "$0" "$@"
VERSION_NAME="${1:?사용법: $0 <versionName> [\"변경 내용\"] [--mandatory] [--no-announce] [--no-firebase] [--precheck <명령>]}"
NOTES="${2:-}"
shift $(( $# >= 2 ? 2 : 1 ))

NO_FIREBASE=0
PRECHECK=""
EXTRA_ARGS=()
while [ $# -gt 0 ]; do
    case "$1" in
        --no-firebase) NO_FIREBASE=1; shift ;;
        --precheck) PRECHECK="${2:?--precheck <명령>}"; shift 2 ;;
        *) EXTRA_ARGS+=("$1"); shift ;;
    esac
done

PROPS="$ROOT/client/apps/android/version.properties"
CURRENT_CODE="$(grep -E '^versionCode=' "$PROPS" | cut -d= -f2)"
NEXT_CODE=$((CURRENT_CODE + 1))
# 잠금을 잡은 뒤 다시 본다: 기다리는 사이 다른 배포가 이 번호를 먼저 냈으면 빌드하지 않는다(versionCode가 엉키지 않게, 종료 6)
(cd "$ROOT/server" && uv run python -m moonlet_server.release_status android check --version-code "$NEXT_CODE")

# '배포 상태' 화면(LEADER-551)에 배포 중·실패를 남긴다. 기록이 안 돼도 배포는 계속한다. 게시에 성공하면 release_cli가 지운다.
deploy_status() { (cd "$ROOT/server" && uv run python -m moonlet_server.release_status android "$@" --version-name "$VERSION_NAME") >/dev/null 2>&1 \
    || echo "⚠ 배포 상태 기록 실패(계속): $1" >&2; }
STEP="빌드 실패"
PUBLISHED=0
on_exit() { local code=$?; [ "$code" -eq 0 ] || [ "$PUBLISHED" = 1 ] || deploy_status failed --reason "$STEP"; }
trap on_exit EXIT
deploy_status building

# 셸에 남은 잘못된 JAVA_HOME(예: 옛 Android Studio 경로)이 있어도 동작하도록 실제로 쓸 수 있는지 확인한다.
if [ ! -x "${JAVA_HOME:-}/bin/java" ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi

echo "▶ $VERSION_NAME (versionCode $CURRENT_CODE → $NEXT_CODE) 빌드"
(cd "$ROOT/client" && ./gradlew :apps:android:assembleProductionRelease -q \
    -Pmoonlet.versionCode="$NEXT_CODE" -Pmoonlet.versionName="$VERSION_NAME")
APK="$ROOT/client/apps/android/build/outputs/apk/production/release/android-production-release.apk"

# 빌드에 수 분이 걸리니, 그 사이에 걸린 배포 보류·취소를 게시 바로 전에 다시 본다. 게시 뒤에는 거둘 수 없다.
if [ -n "$PRECHECK" ]; then
    PRECHECK_CODE=0
    bash -c "$PRECHECK" || PRECHECK_CODE=$?
    if [ "$PRECHECK_CODE" -ne 0 ]; then
        echo "✘ 게시 전 확인이 멈춤(종료 $PRECHECK_CODE) — 게시하지 않음" >&2
        STEP="게시 전 확인(배포 보류·취소)이 멈춰 게시하지 않았어요"
        exit 3
    fi
fi

echo "▶ 서버에 게시"
STEP="서버 게시 실패"
(cd "$ROOT/server" && uv run python -m moonlet_server.release_cli android "$APK" \
    --version-code "$NEXT_CODE" --version-name "$VERSION_NAME" --notes "$NOTES" --repo "$ROOT" ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"})

PUBLISHED=1
# 게시에 성공했을 때만 버전 파일을 올린다.
sed -i '' -e "s/^versionCode=.*/versionCode=$NEXT_CODE/" -e "s/^versionName=.*/versionName=$VERSION_NAME/" "$PROPS"

if [ "$NO_FIREBASE" -eq 1 ]; then
    echo "… Firebase App Distribution 배포 건너뜀(--no-firebase)"
else
    GOOGLE_SERVICES="$ROOT/client/apps/android/google-services.json"
    FIREBASE_APP_ID="$(grep -m1 '"mobilesdk_app_id"' "$GOOGLE_SERVICES" | sed -E 's/.*: *"([^"]+)".*/\1/')"
    FIREBASE_SA="$HOME/srv/moonlet/secrets/firebase-service-account.json"
    # 버전을 고정한다(#827): 이 명령은 서비스 계정 키와 함께 돌아, @latest면 새로 올라온 패키지가 그대로 키를 쥔다.
    # 15.37.0은 지금까지 배포에서 실제로 써 온 버전(npx 캐시)이다. 올릴 때는 이 줄을 바꿔 PR로.
    FIREBASE_CMD=(npx -y firebase-tools@15.37.0 appdistribution:distribute "$APK" \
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
