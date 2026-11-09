# 플랫폼별 배포 잠금(집주인 지시 LEADER-617) — 배포 스크립트가 맨 앞에서 source하고 `release_lock <이름> "$0" "$@"`를 부른다.
# 잠금을 쥔 채 그 스크립트를 다시 실행하고 그 종료 코드로 끝낸다. 이미 다른 배포가 쥐고 있으면 기다리지 않고 종료 5.
# 잠금은 macOS lockf(1) — 커널 파일 잠금이라 스크립트가 끝나거나 죽으면 저절로 풀린다(PID·만료 시간을 따로 두지 않는다).
# lockf는 잠금을 자기만 쥐고 실행한 명령에는 넘기지 않는다 — 빌드가 남긴 Gradle 데몬이 잠금을 붙잡지 않는다.
# MOONLET_RELEASE_LOCKED에 그 이름이 있으면(release-now.sh가 이미 잡음, 또는 다시 실행된 안쪽) 그냥 돌아간다.
# 잠금 파일: ${MOONLET_RELEASE_LOCK_DIR:-~/srv/moonlet/locks}/release-<이름>.lock — 서버(release_lock.py)가 '배포 중'을 같은 파일로 본다.
release_lock() {
    local name="$1" rc=0
    shift
    case " ${MOONLET_RELEASE_LOCKED:-} " in *" $name "*) return 0 ;; esac
    local dir="${MOONLET_RELEASE_LOCK_DIR:-$HOME/srv/moonlet/locks}"
    mkdir -p "$dir"
    MOONLET_RELEASE_LOCKED="${MOONLET_RELEASE_LOCKED:-} $name" lockf -k -t 0 "$dir/release-$name.lock" bash "$@" || rc=$?
    if [ "$rc" -eq 75 ]; then  # lockf가 잠금을 못 잡음(EX_TEMPFAIL)
        echo "✘ 다른 $name 배포가 돌고 있어요(잠금 $dir/release-$name.lock) — 끝난 뒤 다시 하세요" >&2
        exit 5
    fi
    exit "$rc"
}
