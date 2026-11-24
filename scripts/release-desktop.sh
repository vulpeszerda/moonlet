#!/usr/bin/env bash
# 데스크톱 릴리스: macOS DMG(이 맥) + Windows MSI(GitHub Actions) 빌드 → 서버 게시 → 데스크톱 기기 알림
# Mac과 Windows는 버전을 따로 센다(LEADER-551, DV-525) — 한쪽 빌드가 실패해도 다른 쪽은 게시하고 그쪽 버전만 올린다.
#   macOS   : client/apps/desktop/version.properties         → 릴리스 플랫폼 desktop
#   Windows : client/apps/desktop/version-windows.properties → 릴리스 플랫폼 windows
# 각 OS의 다음 버전 = 자기 파일의 versionCode+1, versionName 마지막 자리+1.
# 게시하면 첫 설치용 공개 주소도 이 버전을 준다:
#   https://moonlet.stella-forge.com/download/windows   https://moonlet.stella-forge.com/download/desktop (macOS)
#
#   scripts/release-desktop.sh ["변경 내용"] [--only mac|windows] [--mandatory] [--no-announce] [--precheck "<명령>"]
#   --precheck: 빌드가 다 끝나고 게시 바로 전에 <명령>을 돌려 0이 아니면 아무것도 게시하지 않고 종료 3(배포 보류·취소 확인용)
# 종료: 0 고른 OS 모두 게시 · 1 아무것도 게시 못 함 · 3 게시 전 확인이 멈춤 · 4 한쪽만 게시(나머지는 실패, 출력에 이유)
#       5 다른 데스크톱 배포가 도는 중(잠금) · 6 이미 같은 번호가 게시됨(버전 파일이 뒤처짐)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# 플랫폼별 배포 잠금(LEADER-617): Mac·Windows는 이 스크립트 하나가 함께 내므로 잠금 하나(desktop)를 같이 쓴다.
. "$ROOT/scripts/release-lock.sh"
release_lock desktop "$0" "$@"
NOTES=""
if [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; then NOTES="$1"; shift; fi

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
case "$ONLY" in ""|mac|windows) ;; *) echo "✘ --only는 mac 또는 windows" >&2; exit 1 ;; esac
BUILD_MAC=$([ "$ONLY" != "windows" ] && echo 1 || echo 0)
BUILD_WIN=$([ "$ONLY" != "mac" ] && echo 1 || echo 0)

DIR="$ROOT/client/apps/desktop"
MAC_PROPS="$DIR/version.properties"
WIN_PROPS="$DIR/version-windows.properties"
prop() { grep -E "^$2=" "$1" | cut -d= -f2; }
bump_name() { echo "${1%.*}.$(( ${1##*.} + 1 ))"; }
MAC_CODE=$(( $(prop "$MAC_PROPS" versionCode) + 1 )); MAC_NAME="$(bump_name "$(prop "$MAC_PROPS" versionName)")"
WIN_CODE=$(( $(prop "$WIN_PROPS" versionCode) + 1 )); WIN_NAME="$(bump_name "$(prop "$WIN_PROPS" versionName)")"
WORKFLOW=windows-desktop.yml
# 잠금을 잡은 뒤 다시 본다: 기다리는 사이 다른 배포가 이 번호를 먼저 냈으면 빌드하지 않는다(종료 6)
version_check() { (cd "$ROOT/server" && uv run python -m moonlet_server.release_status "$1" check --version-code "$2"); }
if [ "$BUILD_MAC" = 1 ]; then version_check desktop "$MAC_CODE"; fi
if [ "$BUILD_WIN" = 1 ]; then version_check windows "$WIN_CODE"; fi
# 게시 때 업데이트 파일에 서명한다(issue #826). 키가 없거나 앱에 든 공개 키와 짝이 아니면 10분 넘는 빌드 전에 멈춘다.
(cd "$ROOT/server" && uv run python -m moonlet_server.release_signing check \
        "$DIR/src/main/kotlin/com/stellaforge/moonlet/desktop/DesktopUpdater.kt" >/dev/null) \
    || { echo "✘ 데스크톱 업데이트 서명 키를 확인하지 못해 배포하지 않습니다(release_signing check)" >&2; exit 1; }

# '배포 상태' 화면(LEADER-551)에 OS마다 배포 중·실패와 이유를 남긴다. 기록이 안 돼도 배포는 계속한다.
# 게시에 성공한 OS는 release_cli가 기록을 지운다. 게시하지 못하고 끝난 OS는 끝날 때 실패로 남긴다.
deploy_status() { # $1=릴리스 플랫폼 $2=상태 $3=버전 [$4=이유]
    (cd "$ROOT/server" && uv run python -m moonlet_server.release_status "$1" "$2" --version-name "$3" --reason "${4:-}") \
        >/dev/null 2>&1 || echo "⚠ 배포 상태 기록 실패(계속): $1 $2" >&2
}
MAC_WHY=""; WIN_WHY=""  # 그 OS를 게시하지 못한 이유(비었으면 스크립트가 중간에 멈춘 것)
MAC_PUB=0; WIN_PUB=0
on_exit() {
    local code=$?
    [ "$code" -eq 0 ] && return 0
    if [ "$BUILD_MAC" = 1 ] && [ "$MAC_PUB" = 0 ]; then
        deploy_status desktop failed "$MAC_NAME" "${MAC_WHY:-배포 스크립트가 중간에 멈췄어요(종료 $code)}"
    fi
    if [ "$BUILD_WIN" = 1 ] && [ "$WIN_PUB" = 0 ]; then
        deploy_status windows failed "$WIN_NAME" "${WIN_WHY:-배포 스크립트가 중간에 멈췄어요(종료 $code)}"
    fi
    return 0
}
trap on_exit EXIT
if [ "$BUILD_MAC" = 1 ]; then deploy_status desktop building "$MAC_NAME"; fi
if [ "$BUILD_WIN" = 1 ]; then deploy_status windows building "$WIN_NAME"; fi

if [ ! -x "${JAVA_HOME:-}/bin/java" ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi

gh_repo() { (cd "$ROOT" && gh "$@"); }
delete_msi_drafts() { # 워크플로가 MSI를 올린 임시 draft 릴리스(태그 msi-*)를 모두 지운다 — 끊긴 시도의 남은 것까지
    local id
    for id in $(gh_repo api "repos/{owner}/{repo}/releases?per_page=100" --paginate \
                --jq '.[] | select(.draft and (.tag_name | startswith("msi-"))) | .id'); do
        gh_repo api -X DELETE "repos/{owner}/{repo}/releases/$id" >/dev/null || echo "⚠ draft 릴리스 $id 지우기 실패(계속)" >&2
    done
}

if [ "$BUILD_WIN" = 1 ]; then
    # Windows는 GitHub의 origin/main을 빌드하므로, 맥 빌드와 같은 코드가 되도록 이 체크아웃이 origin/main과 같아야 한다.
    git -C "$ROOT" fetch -q origin
    if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$(git -C "$ROOT" rev-parse origin/main)" ]; then
        echo "✘ 이 체크아웃(HEAD)이 origin/main과 다릅니다. main을 최신으로 맞춘 뒤 다시 실행하세요." >&2
        exit 1
    fi
    delete_msi_drafts
    TITLE="windows $WIN_NAME ($WIN_CODE)"
    echo "▶ $TITLE MSI 빌드 시작(GitHub Actions)"
    # 같은 제목의 묵은 실행(전에 끊긴 같은 버전 시도)을 잡지 않도록, 방금 트리거한 실행만 추적한다.
    # gh는 트리거한 실행의 URL을 출력하므로 거기서 run id를 바로 뽑고,
    # URL이 없으면(옛 gh) 트리거 시각 이후에 만들어진 같은 제목의 workflow_dispatch 실행만 찾는다.
    STARTED_AT="$(date -u -v-10S +%Y-%m-%dT%H:%M:%SZ)"  # 이 맥과 GitHub 시계 차이 여유 10초
    TRIGGER_OUT="$(gh_repo workflow run "$WORKFLOW" --ref main -f version_code="$WIN_CODE" -f version_name="$WIN_NAME" 2>&1)" \
        || { echo "$TRIGGER_OUT" >&2; echo "✘ 워크플로 트리거 실패" >&2; WIN_WHY="Windows 빌드(GitHub Actions)를 시작하지 못했어요"; exit 1; }
    echo "$TRIGGER_OUT"
    RUN_ID="$(printf '%s\n' "$TRIGGER_OUT" | sed -nE 's#.*/actions/runs/([0-9]+).*#\1#p' | head -1)"
    for _ in $(seq 1 30); do
        [ -n "$RUN_ID" ] && break
        RUN_ID="$(gh_repo run list --workflow "$WORKFLOW" --event workflow_dispatch --limit 10 \
            --json databaseId,displayTitle,createdAt \
            --jq "[.[] | select(.displayTitle == \"$TITLE\" and .createdAt >= \"$STARTED_AT\")] | sort_by(.createdAt) | last | .databaseId // empty")"
        [ -n "$RUN_ID" ] || sleep 2
    done
    [ -n "$RUN_ID" ] || { echo "✘ 워크플로 실행을 찾지 못했습니다" >&2; WIN_WHY="Windows 빌드 실행을 찾지 못했어요"; exit 1; }
fi

MAC_OK=0
WIN_OK=0
FAILS=()
if [ "$BUILD_MAC" = 1 ]; then
    echo "▶ macOS $MAC_NAME ($MAC_CODE) DMG 빌드"
    if (cd "$ROOT/client" && ./gradlew :apps:desktop:packageDmg -q \
            -Pmoonlet.versionCode="$MAC_CODE" -Pmoonlet.versionName="$MAC_NAME"); then
        DMG="$DIR/build/compose/binaries/main/dmg/Moonlet-$MAC_NAME.dmg"
        MAC_OK=1
    else
        MAC_WHY="macOS DMG 빌드 실패"; FAILS+=("$MAC_WHY")
    fi
fi

if [ "$BUILD_WIN" = 1 ]; then
    echo "▶ Windows MSI 빌드 대기(run $RUN_ID)"
    MSI_DIR="$(mktemp -d)"
    if ! gh_repo run watch "$RUN_ID" --exit-status --interval 30 >/dev/null; then
        WIN_WHY="Windows 빌드 실패: $(gh_repo run view "$RUN_ID" --json url --jq .url)"; FAILS+=("$WIN_WHY")
    elif ! gh_repo release download "msi-$RUN_ID" -p '*.msi' -D "$MSI_DIR"; then
        WIN_WHY="Windows MSI 받기 실패(draft 릴리스 msi-$RUN_ID)"; FAILS+=("$WIN_WHY")
    else
        MSI="$(ls "$MSI_DIR"/*.msi | head -1)"
        WIN_OK=1
    fi
    delete_msi_drafts  # 받아 왔으니(또는 실패했으니) GitHub 쪽 사본은 지운다
fi
cleanup() { [ -n "${MSI_DIR:-}" ] && rm -rf "$MSI_DIR"; return 0; }

if [ "$MAC_OK" = 0 ] && [ "$WIN_OK" = 0 ]; then
    cleanup
    printf '✘ %s\n' "${FAILS[@]}" >&2
    exit 1
fi

# 빌드에 10분 넘게 걸리니, 그 사이에 걸린 배포 보류·취소를 게시 바로 전에 한 번 다시 본다.
# 게시 뒤에는 거둘 수 없다. 멈추면 받아 온 MSI 임시 폴더만 지우고 끝낸다(GitHub 쪽 사본은 위에서 이미 지움).
if [ -n "$PRECHECK" ]; then
    PRECHECK_CODE=0
    bash -c "$PRECHECK" || PRECHECK_CODE=$?
    if [ "$PRECHECK_CODE" -ne 0 ]; then
        cleanup
        echo "✘ 게시 전 확인이 멈춤(종료 $PRECHECK_CODE) — 게시하지 않음" >&2
        MAC_WHY="게시 전 확인(배포 보류·취소)이 멈춰 게시하지 않았어요"; WIN_WHY="$MAC_WHY"
        exit 3
    fi
fi

publish() { # $1=릴리스 플랫폼 $2=파일 $3=versionCode $4=versionName, 나머지는 release_cli 옵션
    local platform="$1" artifact="$2" code="$3" name="$4"
    shift 4
    (cd "$ROOT/server" && uv run python -m moonlet_server.release_cli "$platform" "$artifact" \
        --version-code "$code" --version-name "$name" --notes "$NOTES" --repo "$ROOT" "$@")
}
set_version() { # 게시에 성공한 OS의 버전 파일만 올린다. $1=파일 $2=code $3=name
    sed -i '' -e "s/^versionCode=.*/versionCode=$2/" -e "s/^versionName=.*/versionName=$3/" "$1"
}

echo "▶ 서버에 게시"
# 데스크톱 기기(맥·Windows 모두 기기 플랫폼 desktop)에 알림은 마지막 게시에서 한 번만 보낸다. 각 앱은 자기 OS 릴리스를 확인한다.
if [ "$WIN_OK" = 1 ]; then
    ANNOUNCE=()
    [ "$MAC_OK" = 1 ] && ANNOUNCE=(--no-announce)
    if publish windows "$MSI" "$WIN_CODE" "$WIN_NAME" ${ANNOUNCE[@]+"${ANNOUNCE[@]}"} ${EXTRA[@]+"${EXTRA[@]}"}; then
        WIN_PUB=1
        set_version "$WIN_PROPS" "$WIN_CODE" "$WIN_NAME"
        echo "✔ Windows $WIN_NAME ($WIN_CODE) 게시"
    else
        WIN_OK=0
        WIN_WHY="Windows 서버 게시 실패"; FAILS+=("$WIN_WHY")
    fi
fi
if [ "$MAC_OK" = 1 ]; then
    if publish desktop "$DMG" "$MAC_CODE" "$MAC_NAME" ${EXTRA[@]+"${EXTRA[@]}"}; then
        MAC_PUB=1
        set_version "$MAC_PROPS" "$MAC_CODE" "$MAC_NAME"
        echo "✔ macOS $MAC_NAME ($MAC_CODE) 게시"
    else
        MAC_OK=0
        MAC_WHY="macOS 서버 게시 실패"; FAILS+=("$MAC_WHY")
    fi
fi
cleanup

if [ ${#FAILS[@]} -gt 0 ]; then
    printf '✘ %s\n' "${FAILS[@]}" >&2
    [ "$MAC_OK" = 1 ] || [ "$WIN_OK" = 1 ] || exit 1
    echo "⚠ 한쪽만 게시했습니다. 게시한 쪽의 버전 파일 변경을 커밋하세요(strict 레포면 PR로)." >&2
    exit 4
fi
echo "✔ 완료. 버전 파일 변경을 커밋하세요(strict 레포면 PR로)."
