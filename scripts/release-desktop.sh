#!/usr/bin/env bash
# 데스크톱 릴리스: versionCode 올리기 → macOS DMG(이 맥) + Windows MSI(GitHub Actions) 빌드 → 서버 게시 → 데스크톱 기기 알림
# 게시하면 첫 설치용 공개 주소도 이 버전을 준다:
#   https://moonlet.stella-forge.com/download/windows   https://moonlet.stella-forge.com/download/desktop (macOS)
#
#   scripts/release-desktop.sh <versionName> ["변경 내용"] [--only mac|windows] [--mandatory] [--no-announce]
#   예) scripts/release-desktop.sh 1.0.2 "Windows 지원"     (versionName은 MSI/DMG 규칙상 1.x 이상)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION_NAME="${1:?사용법: $0 <versionName> [\"변경 내용\"] [--only mac|windows] [--mandatory] [--no-announce]}"
NOTES="${2:-}"
shift $(( $# >= 2 ? 2 : 1 ))

ONLY=""
EXTRA=()
while [ $# -gt 0 ]; do
    case "$1" in
        --only) ONLY="${2:?--only mac|windows}"; shift 2 ;;
        *) EXTRA+=("$1"); shift ;;
    esac
done
BUILD_MAC=$([ "$ONLY" != "windows" ] && echo 1 || echo 0)
BUILD_WIN=$([ "$ONLY" != "mac" ] && echo 1 || echo 0)

PROPS="$ROOT/client/apps/desktop/version.properties"
CURRENT_CODE="$(grep -E '^versionCode=' "$PROPS" | cut -d= -f2)"
NEXT_CODE=$((CURRENT_CODE + 1))
WORKFLOW=windows-desktop.yml

if [ ! -x "${JAVA_HOME:-}/bin/java" ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi

if [ "$BUILD_WIN" = 1 ]; then
    # Windows는 GitHub의 origin/main을 빌드하므로, 맥 빌드와 같은 코드가 되도록 이 체크아웃이 origin/main과 같아야 한다.
    git -C "$ROOT" fetch -q origin
    if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$(git -C "$ROOT" rev-parse origin/main)" ]; then
        echo "✘ 이 체크아웃(HEAD)이 origin/main과 다릅니다. main을 최신으로 맞춘 뒤 다시 실행하세요." >&2
        exit 1
    fi
    TITLE="windows $VERSION_NAME ($NEXT_CODE)"
    echo "▶ $TITLE MSI 빌드 시작(GitHub Actions)"
    (cd "$ROOT" && gh workflow run "$WORKFLOW" --ref main -f version_code="$NEXT_CODE" -f version_name="$VERSION_NAME")
    RUN_ID=""
    for _ in $(seq 1 30); do
        RUN_ID="$(cd "$ROOT" && gh run list --workflow "$WORKFLOW" --limit 10 --json databaseId,displayTitle \
            --jq "[.[] | select(.displayTitle == \"$TITLE\")][0].databaseId // empty")"
        [ -n "$RUN_ID" ] && break
        sleep 2
    done
    [ -n "$RUN_ID" ] || { echo "✘ 워크플로 실행을 찾지 못했습니다" >&2; exit 1; }
fi

if [ "$BUILD_MAC" = 1 ]; then
    echo "▶ macOS DMG 빌드"
    (cd "$ROOT/client" && ./gradlew :apps:desktop:packageDmg -q \
        -Pmoonlet.versionCode="$NEXT_CODE" -Pmoonlet.versionName="$VERSION_NAME")
    DMG="$ROOT/client/apps/desktop/build/compose/binaries/main/dmg/Moonlet-$VERSION_NAME.dmg"
fi

if [ "$BUILD_WIN" = 1 ]; then
    echo "▶ Windows MSI 빌드 대기(run $RUN_ID)"
    (cd "$ROOT" && gh run watch "$RUN_ID" --exit-status --interval 30 >/dev/null) \
        || { echo "✘ Windows 빌드 실패: $(cd "$ROOT" && gh run view "$RUN_ID" --json url --jq .url)" >&2; exit 1; }
    MSI_DIR="$(mktemp -d)"
    (cd "$ROOT" && gh run download "$RUN_ID" -n moonlet-msi -D "$MSI_DIR")
    MSI="$(ls "$MSI_DIR"/*.msi | head -1)"
fi

publish() { # $1=릴리스 플랫폼 $2=파일, 나머지는 release_cli 옵션
    local platform="$1" artifact="$2"
    shift 2
    (cd "$ROOT/server" && uv run python -m moonlet_server.release_cli "$platform" "$artifact" \
        --version-code "$NEXT_CODE" --version-name "$VERSION_NAME" --notes "$NOTES" "$@")
}

echo "▶ 서버에 게시"
# 데스크톱 기기(맥·Windows 모두 기기 플랫폼 desktop)에 알림은 한 번만 보낸다. 각 앱은 자기 OS 릴리스를 확인한다.
if [ "$BUILD_WIN" = 1 ] && [ "$BUILD_MAC" = 1 ]; then
    publish windows "$MSI" --no-announce ${EXTRA[@]+"${EXTRA[@]}"}
    publish desktop "$DMG" ${EXTRA[@]+"${EXTRA[@]}"}
elif [ "$BUILD_WIN" = 1 ]; then
    publish windows "$MSI" ${EXTRA[@]+"${EXTRA[@]}"}
else
    publish desktop "$DMG" ${EXTRA[@]+"${EXTRA[@]}"}
fi
[ -n "${MSI_DIR:-}" ] && rm -rf "$MSI_DIR"

# 게시에 성공했을 때만 버전 파일을 올린다.
sed -i '' -e "s/^versionCode=.*/versionCode=$NEXT_CODE/" -e "s/^versionName=.*/versionName=$VERSION_NAME/" "$PROPS"
echo "✔ 완료. version.properties 변경을 커밋하세요(strict 레포면 PR로)."
