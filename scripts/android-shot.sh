#!/usr/bin/env bash
# 실제 Android 에뮬레이터 화면 찍기: 디버그 APK → 시험 서버 → 창 없는(headless) 에뮬레이터 → 화면 열기 → (키보드 열기) → 스크린샷.
# JVM 그림(ui-snapshot.sh)은 키보드 높이(IME inset)를 흉내 낼 뿐이라, 레이아웃·키보드·여백을 바꾸면 이걸로도 본다(LEADER-589·591).
#
#   scripts/android-shot.sh [--ime] [--dark] [--no-build] <출력 폴더> <이름>=<화면>[@<누를 것>,…] …
#     <화면>     앱 안 링크 moonlet://<화면>, 예: griffin/3 · tf/moonlet.LEADER-646 · admin.cc/repo?r=1(docs/design-system.md "앱 안 링크 주소")
#     @<누를 것> 화면을 연 뒤 차례로 누를 글자 또는 접근성 설명(예: @찾기 — 세션 목록 거르기 칸 펼치기)
#                !back = 시스템 뒤로 · !shot:<꼬리> = 그 자리에서 <이름>-<꼬리>.png로 찍기(이동 확인, LEADER-594)
#                !up = 손가락으로 아래로 한 번 밀기(위쪽 옛 내용으로 스크롤 — 대화 이어 받기 확인, AR-41) · !down = 그 반대(아래 내용으로)
#                !type:<글> = 포커스된 칸에 치기 · !copyall = 칸 글 전체 복사 · !clear = 칸 비우기 · !wait:<n> = n초 기다리기
#                !rec:<n> = 그 자리부터 n초 화면 녹화 → <이름>.mp4(애니메이션 확인, LEADER-681)
#                !xy:<x>:<y> = 그 좌표(1080×2400 화면 픽셀) 누르기 — 덤프에 안 잡히는 바텀시트 안 칩
#                !swipe:<x1>:<y1>:<x2>:<y2>:<ms> = 그 좌표로 끌기(바텀시트 머리를 위·아래로, DV-1566)
#                !font:<배율> · !dpi:<밀도> = 기기 글자 크기·화면 폭(dp) 바꾸기(그다음 장면에도 남는다)
#                !rotate:<0|1> · !nav:<3|0> · !night:<yes|no> = 가로 화면 · 버튼 세 개짜리 내비게이션 바 · 다크 모드(그다음 장면에도 남는다)
#                !hold:<n> =첫 입력칸 줄의 화면 폭 n% 자리를 길게 누르기(붙여넣기 메뉴, DV-614)
#     --ime      다 누른 뒤 화면의 첫 입력칸을 눌러 키보드를 열고 찍는다
#     --dark     다크 모드로 찍는다
#     --anim     애니메이션 배율을 끄지 않는다(기본은 0 — 화면 전환·키보드 움직임을 !rec로 녹화해 볼 때, LEADER-974)
#     --no-build 이미 만든 APK(client/apps/android/build/outputs/apk/production/debug/)를 그대로 쓴다
#     --family   집주인 대신 가족(family@moonlet.test, 브리핑을 보는 crew)으로 로그인한다(가족에게 보이는 화면, LEADER-1177)
#   → <출력>/<이름>.png (1080×2400, AVD moonlet_pixel)
#
# 예: scripts/android-shot.sh --ime /tmp/shot cc-chat='admin.cc/session?s=3' cc-filter='admin.cc/repo?r=1@찾기'
#
# 시험 서버(scripts/android-shot-server.py)는 개발용 로그인을 켜고 그리핀 화면에 가짜 세션 엔진(server/tests/cc_fixtures.py)을 쓴다.
# 운영 서버·운영 DB·server/.env·client/local.properties를 쓰지 않는다. 에뮬레이터는 -read-only로 띄워 AVD 상태를 바꾸지 않고,
# 사람이 띄운 에뮬레이터와 겹치지 않게 다른 포트(5584)를 쓴다. 끝나면 서버·에뮬레이터를 끈다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IME=0 DARK=0 BUILD=1 ANIM=0 FAMILY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --ime) IME=1 ;;
        --family) FAMILY=1 ;;
        --anim) ANIM=1 ;;
        --dark) DARK=1 ;;
        --no-build) BUILD=0 ;;
        *) break ;;
    esac
    shift
done
OUT_ARG="${1:?사용법: $0 [--ime] [--dark] [--no-build] <출력 폴더> <이름>=<화면>[@<누를 것>,…] …}"
shift
[ $# -gt 0 ] || { echo "찍을 화면이 없어요(<이름>=<화면>)" >&2; exit 2; }
mkdir -p "$OUT_ARG"
OUT="$(cd "$OUT_ARG" && pwd)"

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
if [ ! -x "${JAVA_HOME:-}/bin/java" ] && [ -d /opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi
ADB="$ANDROID_HOME/platform-tools/adb"
EMU="$ANDROID_HOME/emulator/emulator"
AVD="${MOONLET_AVD:-moonlet_pixel}"
EPORT=5584
SERIAL="emulator-$EPORT"
SPORT=8791
OWNER="owner@moonlet.test"
GUEST="family@moonlet.test"  # --family: 시험 서버가 만든 가족(브리핑을 보는 crew)
LOGIN="$([ "$FAMILY" = 1 ] && echo "$GUEST" || echo "$OWNER")"
PKG=com.stellaforge.moonlet
TMP="$(mktemp -d /tmp/android-shot.XXXXXX)"
a() { "$ADB" -s "$SERIAL" "$@"; }

cleanup() {
    "$ADB" -s "$SERIAL" emu kill >/dev/null 2>&1 || true
    [ -n "${EMU_PID:-}" ] && kill "$EMU_PID" 2>/dev/null || true
    [ -n "${SRV_PID:-}" ] && kill "$SRV_PID" 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup EXIT

# 화면 요소 찾기: uiautomator 덤프에서 글자·접근성 설명이 같은(또는 class가 같은) 첫 요소의 가운데 좌표.
# 앱은 한글 낱말 줄바꿈 때문에 글 사이에 보이지 않는 U+2060을 넣는다('시⁠각') — 그 글자는 빼고 비교한다(DV-757)
find_xy() {
    a exec-out uiautomator dump /dev/tty 2>/dev/null | python3 -c '
import re, sys, xml.etree.ElementTree as ET
want = sys.argv[1]
raw = sys.stdin.read()
raw = raw[raw.find("<?xml"):raw.rfind(">") + 1]
plain = lambda s: (s or "").replace("⁠", "")
try:
    root = ET.fromstring(raw)
except ET.ParseError:  # 빈 덤프(시스템 창이 가리는 중 등) — 못 찾음으로 치고 부른 쪽이 다시 읽는다(#1052)
    sys.exit(0)
hit = next((n for n in root.iter("node")
            if want in (plain(n.get("text")), plain(n.get("content-desc")), n.get("class"))), None)
if hit is not None:
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", hit.get("bounds")))
    print((x1 + x2) // 2, (y1 + y2) // 2)
' "$1"
}
# 에뮬레이터의 시스템 "… isn't responding"(ANR) 창이 앞에 있으면 [Wait]로 닫는다 — 이 창이 가리면 덤프가 비어 찍기가 멈춘다(#1052)
dismiss_anr() {
    # grep -q는 일찍 끝나 pipefail에서 dumpsys가 SIGPIPE로 실패한 것처럼 보인다 — 끝까지 읽는다
    a shell dumpsys window 2>/dev/null | grep "mCurrentFocus=.*Application Not Responding" >/dev/null || return 1
    echo "  (시스템 '응답 없음' 창이 떠서 [Wait]로 닫음)" >&2
    local xy; xy="$(find_xy Wait || true)"
    if [ -n "$xy" ]; then a shell input tap $xy; else a shell input keyevent KEYCODE_BACK; fi  # 창이 초점을 쥐고 있어 뒤로가기는 창만 닫는다
    sleep 2
}
wait_xy() {  # 나타날 때까지 최대 $2초
    local xy="" i
    for ((i = 0; i < ${2:-30}; i++)); do
        xy="$(find_xy "$1" || true)"
        [ -n "$xy" ] && { echo "$xy"; return 0; }
        dismiss_anr || sleep 1
    done
    echo "화면에서 '$1'을(를) 못 찾음" >&2
    a exec-out screencap -p > "$OUT/_not-found.png" || true
    a exec-out uiautomator dump /dev/tty > "$OUT/_not-found.xml" 2>/dev/null || true  # 화면 요소 글을 보고 누를 글자를 고친다
    a exec-out logcat -d -b main,system,crash,events > "$OUT/_crash.txt" 2>/dev/null || true  # 앱이 튕기거나 꺼져 홈으로 갔으면 그 원인 — 장면 시작부터(DV-1566)
    return 1
}
tap() { local xy; xy="$(wait_xy "$1" "${2:-30}")"; a shell input tap $xy; }
wait_ime() {  # 키보드가 떠서 다 올라올 때까지(화면이 inset을 받을 시간 2초 포함)
    local i
    for ((i = 0; i < 15; i++)); do
        a shell dumpsys input_method | grep -q "mInputShown=true" && { sleep 2; return 0; }
        sleep 1
    done
    return 1
}

APK="$ROOT/client/apps/android/build/outputs/apk/production/debug/android-production-debug.apk"
if [ "$BUILD" = 1 ]; then
    echo "==> 1/5 디버그 APK(서버 = 에뮬레이터에서 본 이 맥 10.0.2.2:$SPORT)"
    (cd "$ROOT/client" && ./gradlew -q :apps:android:assembleProductionDebug \
        -Pmoonlet.apiBaseUrl.android="http://10.0.2.2:$SPORT" -Pmoonlet.lanApiBaseUrl= -Pmoonlet.tailnetApiBaseUrl=)
fi
[ -f "$APK" ] || APK="$(ls "$ROOT"/client/apps/android/build/outputs/apk/production/debug/*.apk | head -1)"

echo "==> 2/5 시험 서버(127.0.0.1:$SPORT, 임시 폴더 $TMP)"
(cd "$ROOT/server" && exec uv run python ../scripts/android-shot-server.py "$TMP/server" "$SPORT" "$OWNER" "$GUEST") > "$TMP/server.log" 2>&1 &
SRV_PID=$!
for i in $(seq 60); do curl -sf "http://127.0.0.1:$SPORT/health" >/dev/null && break; sleep 1; done
curl -sf "http://127.0.0.1:$SPORT/health" >/dev/null || { cat "$TMP/server.log" >&2; echo "시험 서버가 안 뜸" >&2; exit 1; }

echo "==> 3/5 에뮬레이터($AVD, 창 없음, -read-only)"
"$EMU" -avd "$AVD" -port "$EPORT" -no-window -no-audio -no-boot-anim -no-snapshot -read-only -gpu swiftshader_indirect \
    > "$TMP/emulator.log" 2>&1 &
EMU_PID=$!
timeout_at=$((SECONDS + 300))
until [ "$(a shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; do
    [ $SECONDS -lt $timeout_at ] && kill -0 "$EMU_PID" 2>/dev/null || { tail -20 "$TMP/emulator.log" >&2; echo "에뮬레이터 부팅 실패" >&2; exit 1; }
    sleep 3
done
SCALE="$([ "$ANIM" = 1 ] && echo 1 || echo 0)"
a shell settings put global window_animation_scale "$SCALE"
a shell settings put global transition_animation_scale "$SCALE"
a shell settings put global animator_duration_scale "$SCALE"
a shell cmd uimode night "$([ "$DARK" = 1 ] && echo yes || echo no)" >/dev/null
# 부팅 1~2분 뒤 Play 스토어가 WebView를 자동 업데이트하며 WebView를 쓰는 앱(기사 화면)을 강제 종료한다 — 찍는 동안 끈다(-read-only라 AVD에는 안 남음, DV-1566)
a shell pm disable-user --user 0 com.android.vending >/dev/null 2>&1 || true

echo "==> 4/5 설치·개발용 로그인($LOGIN)"
# AVD에 서명이 다른 배포본이 깔려 있을 수 있다 — -read-only라 지워도 AVD에는 남지 않는다
a uninstall "$PKG" >/dev/null 2>&1 || true
a install "$APK" >/dev/null
a shell pm grant "$PKG" android.permission.POST_NOTIFICATIONS  # 권한 묻기 창이 화면을 가리지 않게
a shell am start -W -n "$PKG/$PKG.android.MainActivity" >/dev/null
wait_xy "이메일로 로그인" 90 >/dev/null
tap android.widget.EditText
wait_ime
# 키보드가 뜨는 동안 친 글자가 섞이지 않게 칸을 비우고 치고, 들어간 값을 확인한다
a shell input keycombination 113 29  # Ctrl+A
a shell input keyevent KEYCODE_DEL
a shell input text "$LOGIN"
sleep 1
dismiss_anr || true
got="$(a exec-out uiautomator dump /dev/tty 2>/dev/null | grep -o "text=\"[^\"]*@[^\"]*\"" | head -1)"
[ "$got" = "text=\"$LOGIN\"" ] || { echo "이메일 칸 값이 다름: $got" >&2; exit 1; }
tap "이메일로 로그인"
for i in $(seq 30); do [ -z "$(find_xy "이메일로 로그인" || true)" ] && break; sleep 1; done
[ -z "$(find_xy "이메일로 로그인" || true)" ] || { a exec-out screencap -p > "$OUT/_login.png"; echo "로그인 실패(화면: $OUT/_login.png)" >&2; exit 1; }

echo "==> 5/5 화면 찍기"
for spec in "$@"; do
    name="${spec%%=*}"
    rest="${spec#*=}"
    route="${rest%%@*}"
    taps=""
    [ "$rest" != "$route" ] && taps="${rest#*@}"
    a logcat -c 2>/dev/null || true  # 못 찾을 때 남길 로그를 이 장면 것만으로(DV-1566)
    a shell am start -W -a android.intent.action.VIEW -d "\"moonlet://$route\"" "$PKG" >/dev/null
    sleep 3
    if [ -n "$taps" ]; then
        IFS=',' read -r -a list <<< "$taps"
        for t in "${list[@]}"; do
            case "$t" in
                '!back') a shell input keyevent KEYCODE_BACK; sleep 2 ;;
                '!up') a shell input swipe 540 800 540 2000 250; sleep 2 ;;  # 손가락을 아래로 = 위의 옛 내용으로(AR-41 이어 받기 확인)
                '!down') a shell input swipe 540 2000 540 800 250; sleep 2 ;;  # 손가락을 위로 = 아래 내용으로(긴 폼 아래 칩 누르기, LEADER-701)
                '!xy:'*) t="${t#!xy:}"; a shell input tap "${t%%:*}" "${t#*:}"; sleep 2 ;;  # 좌표 누르기 — 바텀시트는 따로 뜬 창이라 uiautomator 덤프에 안 잡힌다(DV-757)
                '!swipe:'*) IFS=':' read -r -a sw <<< "${t#!swipe:}"; a shell input swipe "${sw[@]}"; sleep 2 ;;  # x1:y1:x2:y2:ms 끌기(바텀시트 머리 끌기, DV-1566)
                '!shot:'*) a exec-out screencap -p > "$OUT/$name-${t#!shot:}.png"; echo "$OUT/$name-${t#!shot:}.png" ;;
                '!type:'*) a shell input text "${t#!type:}"; sleep 1 ;;  # 포커스된 칸에 글 치기(ASCII)
                '!font:'*) a shell settings put system font_scale "${t#!font:}"; sleep 3 ;;  # 기기 글자 크기(1.3 = 130%, LEADER-1092)
                '!dpi:'*) a shell wm density "${t#!dpi:}"; sleep 4 ;;  # 화면 폭 바꾸기: 1080px ÷ (n/160) — 480이면 360dp, 720이면 240dp(LEADER-1092)
                '!rotate:'*)  # 0 = 세로 · 1 = 가로(issue #1202)
                    a shell settings put system accelerometer_rotation 0; a shell settings put system user_rotation "${t#!rotate:}"; sleep 4 ;;
                '!nav:'*)  # 3 = 버튼 세 개짜리 내비게이션 바 · 0 = 제스처 막대(issue #1202)
                    a shell cmd overlay enable-exclusive --category "com.android.internal.systemui.navbar.$([ "${t#!nav:}" = 3 ] && echo threebutton || echo gestural)"; sleep 4 ;;
                '!night:'*) a shell cmd uimode night "${t#!night:}" >/dev/null; sleep 3 ;;  # yes·no — 앱 테마를 중간에 바꾸기(issue #1202)
                '!wait:'*) sleep "${t#!wait:}" ;;  # n초 기다리기(답이 흘러 들어오는 중을 찍기, LEADER-643)
                '!rec:'*)  # 지금부터 n초 화면 녹화 → <이름>.mp4(스크롤 애니메이션 확인, LEADER-681)
                    a shell screenrecord --time-limit "${t#!rec:}" /sdcard/shot-rec.mp4 & REC=$!; sleep 1 ;;
                '!copyall') a shell input keycombination 113 29; a shell input keycombination 113 31; sleep 1 ;;  # Ctrl+A · Ctrl+C
                '!clear') a shell input keycombination 113 29; a shell input keyevent KEYCODE_DEL; sleep 1 ;;
                '!hold:'*)  # 첫 입력칸 세로 가운데, 화면 폭 <n>% 자리를 1.2초 길게 누르기(붙여넣기 메뉴 확인, DV-614)
                    xy="$(wait_xy android.widget.EditText)"
                    x=$((1080 * ${t#!hold:} / 100)); y="${xy#* }"
                    a shell input swipe "$x" "$y" "$x" "$y" 1200; sleep 2 ;;
                *) tap "$t"; sleep 2 ;;
            esac
        done
    fi
    if [ "$IME" = 1 ]; then
        tap android.widget.EditText
        wait_ime || { echo "$name: 키보드가 안 열림" >&2; exit 1; }
    fi
    a exec-out screencap -p > "$OUT/$name.png"
    echo "$OUT/$name.png"
    if [ -n "${REC:-}" ]; then
        wait "$REC" || true; REC=""
        a pull /sdcard/shot-rec.mp4 "$OUT/$name.mp4" >/dev/null && echo "$OUT/$name.mp4"
    fi
    if [ "$IME" = 1 ]; then a shell input keyevent KEYCODE_BACK; sleep 1; fi  # &&로 쓰면 --ime 없을 때 마지막 줄이 1로 끝난다
done
