#!/usr/bin/env bash
# 데스크톱 릴리스: versionCode 올리기 → macOS DMG(이 맥) + Windows MSI(GitHub Actions) 빌드 → 서버 게시 → 데스크톱 기기 알림
# 게시하면 첫 설치용 공개 주소도 이 버전을 준다:
#   https://moonlet.stella-forge.com/download/windows   https://moonlet.stella-forge.com/download/desktop (macOS)
#
#   scripts/release-desktop.sh <versionName> ["변경 내용"] [--only mac|windows] [--mandatory] [--no-announce] [--precheck "<명령>"]
#   예) scripts/release-desktop.sh 1.0.2 "Windows 지원"     (versionName은 MSI/DMG 규칙상 1.x 이상)
#   --precheck: 빌드가 다 끝나고 게시 바로 전에 <명령>을 돌려 0이 아니면 게시하지 않고 종료 3(배포 보류·취소 확인용)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION_NAME="${1:?사용법: $0 <versionName> [\"변경 내용\"] [--only mac|windows] [--mandatory] [--no-announce] [--precheck <명령>]}"
NOTES="${2:-}"
shift $(( $# >= 2 ? 2 : 1 ))

ONLY=""
PRECHECK=""
EXTRA=()
while [ $# -gt 0 ]; do
    case "$1" in
        --only) ONLY="${2:?--only mac|windows}"; shift 2 ;;
        --precheck) PRECHECK="${2:?--precheck <명령>}"; shift 2 ;;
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

delete_msi_artifacts() { # 레포에 남은 moonlet-msi 산출물을 모두 지운다
    local id
    for id in $(cd "$ROOT" && gh api "repos/{owner}/{repo}/actions/artifacts?name=moonlet-msi&per_page=100" --paginate --jq '.artifacts[].id'); do
        (cd "$ROOT" && gh api -X DELETE "repos/{owner}/{repo}/actions/artifacts/$id" >/dev/null) || echo "⚠ 산출물 $id 지우기 실패(계속)" >&2
    done
}

if [ "$BUILD_WIN" = 1 ]; then
    # Windows는 GitHub의 origin/main을 빌드하므로, 맥 빌드와 같은 코드가 되도록 이 체크아웃이 origin/main과 같아야 한다.
    git -C "$ROOT" fetch -q origin
    if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$(git -C "$ROOT" rev-parse origin/main)" ]; then
        echo "✘ 이 체크아웃(HEAD)이 origin/main과 다릅니다. main을 최신으로 맞춘 뒤 다시 실행하세요." >&2
        exit 1
    fi
    # GitHub Actions 산출물 저장 공간은 한도가 작아(MSI 몇 개면 참), 한도가 차면 업로드 단계에서 빌드가 실패한다(DV-473).
    # 남아 있는 MSI 산출물은 이미 게시했거나 버린 시도라 쓸 데가 없으니, 트리거 전에 지운다.
    delete_msi_artifacts
    TITLE="windows $VERSION_NAME ($NEXT_CODE)"
    echo "▶ $TITLE MSI 빌드 시작(GitHub Actions)"
    # 같은 제목의 묵은 실행(전에 끊긴 같은 버전 시도)을 잡지 않도록, 방금 트리거한 실행만 추적한다.
    # gh는 트리거한 실행의 URL을 출력하므로 거기서 run id를 바로 뽑고,
    # URL이 없으면(옛 gh) 트리거 시각 이후에 만들어진 같은 제목의 workflow_dispatch 실행만 찾는다.
    STARTED_AT="$(date -u -v-10S +%Y-%m-%dT%H:%M:%SZ)"  # 이 맥과 GitHub 시계 차이 여유 10초
    TRIGGER_OUT="$(cd "$ROOT" && gh workflow run "$WORKFLOW" --ref main -f version_code="$NEXT_CODE" -f version_name="$VERSION_NAME" 2>&1)" \
        || { echo "$TRIGGER_OUT" >&2; echo "✘ 워크플로 트리거 실패" >&2; exit 1; }
    echo "$TRIGGER_OUT"
    RUN_ID="$(printf '%s\n' "$TRIGGER_OUT" | sed -nE 's#.*/actions/runs/([0-9]+).*#\1#p' | head -1)"
    for _ in $(seq 1 30); do
        [ -n "$RUN_ID" ] && break
        RUN_ID="$(cd "$ROOT" && gh run list --workflow "$WORKFLOW" --event workflow_dispatch --limit 10 \
            --json databaseId,displayTitle,createdAt \
            --jq "[.[] | select(.displayTitle == \"$TITLE\" and .createdAt >= \"$STARTED_AT\")] | sort_by(.createdAt) | last | .databaseId // empty")"
        [ -n "$RUN_ID" ] || sleep 2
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
    delete_msi_artifacts  # 받아 왔으니 GitHub 쪽 사본은 지워 저장 공간을 비운다
fi

publish() { # $1=릴리스 플랫폼 $2=파일, 나머지는 release_cli 옵션
    local platform="$1" artifact="$2"
    shift 2
    (cd "$ROOT/server" && uv run python -m moonlet_server.release_cli "$platform" "$artifact" \
        --version-code "$NEXT_CODE" --version-name "$VERSION_NAME" --notes "$NOTES" "$@")
}

# 빌드에 10분 넘게 걸리니, 그 사이에 걸린 배포 보류·취소를 두 게시(windows·desktop) 바로 전에 한 번 다시 본다.
# 게시 뒤에는 거둘 수 없다. 멈추면 받아 온 MSI 임시 폴더만 지우고 끝낸다(GitHub 쪽 사본은 위에서 이미 지움).
if [ -n "$PRECHECK" ]; then
    PRECHECK_CODE=0
    bash -c "$PRECHECK" || PRECHECK_CODE=$?
    if [ "$PRECHECK_CODE" -ne 0 ]; then
        [ -n "${MSI_DIR:-}" ] && rm -rf "$MSI_DIR"
        echo "✘ 게시 전 확인이 멈춤(종료 $PRECHECK_CODE) — 게시하지 않음" >&2
        exit 3
    fi
fi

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
