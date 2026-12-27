#!/usr/bin/env bash
# '배포 상태' 화면의 '지금 배포'·'다시 시도'가 띄우는 앱 배포(집주인 지시 LEADER-617). tf 티켓 없이 서버가 맥에서 바로 띄운다.
#
#   scripts/release-now.sh <android|desktop|windows> [--mandatory] [--notes "<변경 내용>"]
#
# 1) 그 플랫폼 배포 잠금(release-lock.sh)을 잡는다 — 배포 스크립트·moonlet tf 묶음 배포와 같은 잠금. 이미 돌면 종료 5.
# 2) 배포 전용 클론(${MOONLET_RELEASE_CHECKOUT:-~/srv/moonlet/release})을 origin/main으로 맞추고 비밀 파일을 symlink로 잇는다
#    (내용은 읽지 않는다). 운영 서버가 도는 배포 클론(~/srv/moonlet/app)은 읽기만 한다 — 거기서 빌드·커밋하지 않는다.
# 3) 잠금 안에서 다시 본다: 그 플랫폼에 아직 안 나간 변경이 없으면 아무것도 하지 않고 끝(같은 변경을 두 번 내지 않는다).
#    배포 보류된 PR(잠금 폴더의 release-holds.json — moonlet tf가 쓴다)이 실려 있으면 내보내지 않고 화면에 이유를 남긴다.
# 4) 그 클론의 배포 스크립트를 돌린다(잠금은 이미 쥐었으니 스크립트는 다시 잡지 않는다). 배포 중·실패는 스크립트가 status.json에 남긴다.
# 5) 게시했으면 올라간 버전 파일을 PR로 main에 넣는다(층 규칙 2절 앱 배포 상시 승인의 마지막 단계와 같다).
# 변경 내용(--notes)을 비우면 이번에 나가는 머지 제목으로 한 줄을 만든다.
# 종료: 0 끝(게시, 또는 나갈 변경 없음) · 1 실패(화면에 이유) · 4 한쪽만 게시 · 5 다른 배포가 도는 중 · 6 버전 파일이 뒤처짐
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLATFORM="${1:?사용법: $0 <android|desktop|windows> [--mandatory] [--notes \"<변경 내용>\"]}"
case "$PLATFORM" in
    android) LOCK=android ;;
    desktop|windows) LOCK=desktop ;;
    *) echo "✘ 플랫폼은 android·desktop·windows 중 하나" >&2; exit 1 ;;
esac
. "$ROOT/scripts/release-lock.sh"
release_lock "$LOCK" "$0" "$@"

shift
MANDATORY=()
NOTES=""
while [ $# -gt 0 ]; do
    case "$1" in
        --mandatory) MANDATORY=(--mandatory); shift ;;
        --notes) NOTES="${2:-}"; shift 2 ;;
        *) echo "✘ 모르는 인자: $1" >&2; exit 1 ;;
    esac
done

SRV="$HOME/srv/moonlet"
WORK="${MOONLET_RELEASE_CHECKOUT:-$SRV/release}"
case "$PLATFORM" in
    android) PROPS=client/apps/android/version.properties; APP=android; ONLY=() ;;
    desktop) PROPS=client/apps/desktop/version.properties; APP=desktop; ONLY=(--only mac) ;;
    windows) PROPS=client/apps/desktop/version-windows.properties; APP=desktop; ONLY=(--only windows) ;;
esac
PATHS=("client/apps/$APP" client/shared ':(exclude,glob)**/src/*Test/**' ':(exclude,glob)client/apps/*/version*.properties')
# PC 계산 작업은 데스크톱 앱만 켠다 — 이것만 바뀌었으면 Android에 나갈 변경이 아니다(server의 release_queue.py PC_ONLY와 같게)
if [ "$APP" = android ]; then
    PATHS+=(':(exclude,glob)client/shared/core/src/commonMain/kotlin/com/stellaforge/moonlet/core/compute/**')
fi

echo "▶ $(date '+%F %T') $PLATFORM 배포 시작('지금 배포')"
# 스크립트를 돌리기 전에 멈추면 화면에 실패로 남긴다(그 뒤의 실패는 배포 스크립트가 남긴다)
fail() {
    echo "✘ $1" >&2
    (cd "$ROOT/server" && uv run python -m moonlet_server.release_status "$PLATFORM" failed --reason "$1") >/dev/null 2>&1 || true
    exit 1
}

ORIGIN="$(git -C "$ROOT" remote get-url origin)"
if [ ! -d "$WORK/.git" ]; then
    git clone -q "$ORIGIN" "$WORK" || fail "배포 전용 클론을 만들지 못했어요($WORK)"
fi
git -C "$WORK" fetch -q origin || fail "GitHub에서 최신 main을 받지 못했어요"
# 끊긴 앞 시도가 남긴 버전 파일 변경까지 지우고 origin/main 그대로(이 클론은 배포만 쓴다)
git -C "$WORK" checkout -q -f -B main origin/main
git -C "$WORK" clean -fdq
for pair in ".secrets:$SRV/secrets" "server/.env:$SRV/server.env" "client/local.properties:$SRV/client.local.properties"; do
    link="$WORK/${pair%%:*}"
    [ -e "$link" ] || [ -L "$link" ] || ln -s "${pair#*:}" "$link"
done

LAST="$(git -C "$WORK" log -1 --format=%H -- "$PROPS")"
SUBJECTS="$(git -C "$WORK" log --format=%s "$LAST..HEAD" -- "${PATHS[@]}")"
if [ -z "$SUBJECTS" ]; then
    echo "✔ ${PLATFORM}에 아직 안 나간 변경이 없어요 — 배포하지 않음"
    exit 0
fi
# 배포 보류(AR-37): 사람이 고치거나 되돌리라고 한 PR이 실려 있으면 내보내지 않는다. 보류 목록은 moonlet tf가 쓰고 여기서는 읽기만.
HOLDS="${MOONLET_RELEASE_LOCK_DIR:-$SRV/locks}/release-holds.json"
if [ -f "$HOLDS" ]; then
    HELD="$(printf '%s\n' "$SUBJECTS" | python3 -c '
import json, re, sys
holds, out = json.load(open(sys.argv[1])), {}
for s in sys.stdin.read().splitlines():
    m = re.search(r"\(#(\d+)\)$|^Merge pull request #(\d+)", s.strip())
    n = m and (m.group(1) or m.group(2))
    if n in holds:
        out[n] = holds[n].get("reason", "")
print("; ".join(f"PR #{n} — {r}" for n, r in out.items()))' "$HOLDS")" || fail "배포 보류 목록을 읽지 못했어요"
    [ -z "$HELD" ] || fail "배포 보류: $HELD — 고친 PR이 머지되면 moonlet tf가 보류를 풀어요"
fi
if [ -z "$NOTES" ]; then
    # 머지 제목에서 PR 번호·티켓 번호 괄호를 걷어 낸 첫 줄 + 나머지 개수
    FIRST="$(printf '%s\n' "$SUBJECTS" | head -1 | sed -E 's/ \(#[0-9]+\)$//; s/ ?\([^()]*[A-Z]+-[0-9]+[^()]*\)$//')"
    COUNT="$(printf '%s\n' "$SUBJECTS" | wc -l | tr -d ' ')"
    NOTES="$FIRST"
    [ "$COUNT" -gt 1 ] && NOTES="$FIRST 외 $((COUNT - 1))건"
fi

prop() { grep -E "^$1=" "$WORK/$PROPS" | cut -d= -f2; }
OLD_NAME="$(prop versionName)"
NEW_NAME="${OLD_NAME%.*}.$(( ${OLD_NAME##*.} + 1 ))"
echo "▶ $PLATFORM $OLD_NAME → $NEW_NAME · 변경 내용: $NOTES"

RC=0
if [ "$APP" = android ]; then
    bash "$WORK/scripts/release-android.sh" "$NEW_NAME" "$NOTES" ${MANDATORY[@]+"${MANDATORY[@]}"} || RC=$?
else
    bash "$WORK/scripts/release-desktop.sh" "$NOTES" "${ONLY[@]}" ${MANDATORY[@]+"${MANDATORY[@]}"} || RC=$?
fi
if [ "$RC" -eq 6 ]; then
    fail "다른 배포가 막 이 번호를 냈어요 — 그 버전 기록이 main에 들어간 뒤 다시 시도해 주세요"
fi
[ "$RC" -eq 0 ] || [ "$RC" -eq 4 ] || exit "$RC"

# 5) 게시한 버전 파일을 PR로 main에 넣는다. 실패해도 게시는 그대로다 — moonlet tf의 다음 배포 준비가 게시된 값으로 맞춘다(DV-199와 같은 길).
REPO="$(printf '%s' "$ORIGIN" | sed -E 's#^.*github\.com[:/]##; s#\.git$##')"
BRANCH="release/$(date +%Y-%m-%d)-$PLATFORM-$NEW_NAME-now"
case "$PLATFORM" in android) LABEL=Android ;; desktop) LABEL="데스크톱 Mac" ;; windows) LABEL=Windows ;; esac
TITLE="$LABEL $NEW_NAME 게시('지금 배포')"
pr_failed() { echo "⚠ 버전 파일 PR을 넣지 못함(게시는 됐음): $1" >&2; exit "$RC"; }
git -C "$WORK" checkout -q -b "$BRANCH"
git -C "$WORK" add client/apps/*/version*.properties
if git -C "$WORK" diff --cached | grep -qE "GOCSPX|private_key|storePassword"; then pr_failed "비밀 값처럼 보이는 줄이 있어 커밋하지 않음"; fi
git -C "$WORK" -c user.name="moonlet release" -c user.email="noreply@moonlet.local" commit -qm "$TITLE" || pr_failed "커밋 실패"
# ssh 에이전트가 없는 launchd에서도 되도록 GitHub는 gh 로그인으로 https push(시험의 로컬 원격은 그대로)
case "$ORIGIN" in *github.com*) PUSH_URL="https://github.com/$REPO.git" ;; *) PUSH_URL="$ORIGIN" ;; esac
git -C "$WORK" -c credential.helper= -c 'credential.helper=!gh auth git-credential' push -q "$PUSH_URL" "HEAD:refs/heads/$BRANCH" \
    || pr_failed "push 실패"
BODY="배포 상태 화면의 '지금 배포'로 $PLATFORM ${NEW_NAME}을 게시했어요(집주인 지시 LEADER-617). 게시한 버전 파일만 올립니다.

- 변경 내용: $NOTES
- 운영 반영: 없음(버전 기록만)"
URL="$(cd "$WORK" && gh pr create -R "$REPO" --base main --head "$BRANCH" --title "$TITLE" --body "$BODY")" || pr_failed "PR 만들기 실패"
# 머지하려는 순간 다른 PR이 main에 들어가면 GitHub가 "Base branch was modified"로 거절한다. 몇 초 뒤 다시 하면 된다.
# 머지가 늦으면 그 사이 머지된 PR이 '이미 나간 것'으로 잘못 세지니(#753) 게시 직후 바로 몇 번 다시 시도한다.
MERGE_WAIT="${MOONLET_RELEASE_MERGE_WAIT:-10}"
for try in 1 2 3; do
    (cd "$WORK" && gh pr merge "$URL" -R "$REPO" --squash --delete-branch >/dev/null) && break
    [ "$try" -lt 3 ] || pr_failed "PR 머지 실패(3번 시도): $URL"
    echo "… 버전 파일 PR 머지 실패 — ${MERGE_WAIT}초 뒤 다시($try/3)" >&2
    sleep "$MERGE_WAIT"
done
git -C "$WORK" checkout -q -f -B main origin/main
echo "✔ 끝. 버전 파일 PR $URL 머지"
exit "$RC"
