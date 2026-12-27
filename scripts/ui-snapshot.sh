#!/usr/bin/env bash
# 화면 스냅샷: 시험 데이터로 모든 서버 정의 화면(SDUI)을 그려 JSON과 360dp 폰 그림(PNG)을 만든다.
# 디자인 점검(UX 모듈)이 코드만이 아니라 실제로 그려진 화면을 보게 하려는 것이다.
#
#   scripts/ui-snapshot.sh <출력 폴더>
#   → <출력>/json/<화면>.json · <출력>/png/<화면>.{phone,dark.phone,x130.phone,full}.png · <출력>/index.html
#     (라이트 · 다크 · 글자 1.3배를 한 줄에 나란히)
#
# 운영 경로(~/srv/moonlet/)·server/.env·client/local.properties를 읽지 않고, 포트를 열지 않는다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT_ARG="${1:?사용법: $0 <출력 폴더>}"
mkdir -p "$OUT_ARG"
OUT="$(cd "$OUT_ARG" && pwd)"
rm -rf "$OUT/json" "$OUT/griffin" "$OUT/png" "$OUT/index.html"

# 깨끗한 클론에는 local.properties가 없으니 SDK 위치는 환경 변수로만 준다.
if [ -z "${ANDROID_HOME:-}" ] && [ -d "$HOME/Library/Android/sdk" ]; then
    export ANDROID_HOME="$HOME/Library/Android/sdk"
fi
if [ ! -x "${JAVA_HOME:-}/bin/java" ] && [ -d /opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home ]; then
    export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi
export MOONLET_UI_SNAPSHOT_DIR="$OUT"

echo "==> 1/3 서버: 화면 JSON"
(cd "$ROOT/server" && uv run pytest -q tests/test_ui_snapshot.py)

echo "==> 2/3 앱 렌더러: PNG"
(cd "$ROOT/client" && ./gradlew -q :shared:ui:jvmTest --tests '*ScreenSnapshotTest' --tests '*NativeSnapshotTest' --tests '*ShellSnapshotTest' --tests '*EdgeToEdgeTest' --tests '*JumpToBottomSnapshotTest' --tests '*ComposerOpenAnimationTest' --tests '*ScreenSearchAnimationTest' --tests '*ListSpinnerTest' --tests '*ListMarkTest' --tests '*KeyboardInsetTest' --tests '*ChatSnapshotTest' --tests '*NovaTest' --tests '*BottomFadeTest' --tests '*FilesSnapshotTest' --tests '*ReaderSnapshotTest' --tests '*NovelReaderTest' --tests '*ArticleTest' --tests '*ChatUiTest' --tests '*FigureTest' --rerun)

echo "==> 3/3 index.html"
{
    echo '<!doctype html><meta charset="utf-8"><title>Moonlet 화면 스냅샷</title>'
    echo '<style>body{font-family:sans-serif;background:#222;color:#eee;margin:16px}'
    echo 'main{display:flex;flex-direction:column;gap:24px}figure{margin:0}.row{display:flex;gap:12px}img{width:360px;display:block;border:1px solid #555}</style>'
    echo '<h1>Moonlet 화면 스냅샷</h1><p>화면마다 라이트 · 다크 · 글자 1.3배(입력 칸이 있으면 · 키보드 열림). 라이트 그림을 누르면 내용 끝까지 그린 그림이 열려요.</p><main>'
    for f in "$OUT"/json/*.json; do
        name="$(basename "$f" .json)"
        echo "<figure><div class=\"row\"><a href=\"png/$name.full.png\"><img src=\"png/$name.phone.png\" alt=\"$name 라이트\"></a>"
        echo "<img src=\"png/$name.dark.phone.png\" alt=\"$name 다크\"><img src=\"png/$name.x130.phone.png\" alt=\"$name 1.3배\">"
        if [ -f "$OUT/png/$name.ime.phone.png" ]; then echo "<img src=\"png/$name.ime.phone.png\" alt=\"$name 키보드 열림\">"; fi
        # 그리핀 대화는 같은 데이터의 네이티브 화면(ChatSnapshotTest, LEADER-704)을 옆에
        if [ -f "$OUT/png/$name.native.phone.png" ]; then echo "<img src=\"png/$name.native.phone.png\" alt=\"$name 네이티브\"><img src=\"png/$name.native.dark.phone.png\" alt=\"$name 네이티브 다크\">"; fi
        echo "</div><figcaption>$name</figcaption></figure>"
    done
    # 그리핀 시트(ChatSnapshotTest, DV-915): 홈 레포 탭·레포 추가 시트(키보드 열림)·새 세션 레포 고르기 시트
    for f in "$OUT"/png/*.repos.native.phone.png "$OUT"/png/*.repo-add*.native.phone.png "$OUT"/png/*.repo-sheet.native.phone.png; do
        [ -f "$f" ] || continue
        name="$(basename "$f" .native.phone.png)"
        echo "<figure><img src=\"png/$(basename "$f")\" alt=\"$name\"><figcaption>$name(그리핀 네이티브)</figcaption></figure>"
    done
    # 롤플레이 입력창 펼침(ChatSnapshotTest, PR #975 · UX-373): OOC 켜짐(커서가 지시 칸) · OOC 끔(지시 글이 남고 커서가 대사 칸) — 라이트 · 다크
    for name in roleplay-chat.ooc-on roleplay-chat.ooc-off; do
        [ -f "$OUT/png/$name.native.phone.png" ] || continue
        echo "<figure><div class=\"row\"><img src=\"png/$name.native.phone.png\" alt=\"$name 라이트\"><img src=\"png/$name.native.dark.phone.png\" alt=\"$name 다크\"></div><figcaption>$name(롤플레이 입력창 펼침)</figcaption></figure>"
    done
    # 그리핀 대화 답 안 UI 블록(ChatSnapshotTest, PR #792 · DV-1654): 폰 라이트 · 다크 · 흘러오는 중(ui_wait 자리), 답 전체(라이트 · 다크)
    name=griffin-chat-ui
    echo "<figure><div class=\"row\"><img src=\"png/$name.native.phone.png\" alt=\"$name 라이트\"><img src=\"png/$name.native.dark.phone.png\" alt=\"$name 다크\">"
    echo "<img src=\"png/$name-live.native.phone.png\" alt=\"$name 흘러오는 중\"></div><figcaption>$name(그리핀 대화 UI 블록)</figcaption></figure>"
    echo "<figure><div class=\"row\"><img src=\"png/$name.native.tall.png\" alt=\"$name 답 전체\"><img src=\"png/$name.native.dark.tall.png\" alt=\"$name 답 전체 다크\"></div><figcaption>$name(답 전체)</figcaption></figure>"
    # 카드 둘 줄 · 진행 막대 카드 · 블록 6개(넘친 블록 안내) — DV-1662
    echo "<figure><div class=\"row\"><img src=\"png/$name-more.native.tall.png\" alt=\"$name-more 답 전체\"><img src=\"png/$name-more.native.dark.tall.png\" alt=\"$name-more 답 전체 다크\"></div><figcaption>$name-more(카드 높이·진행 막대·넘친 블록)</figcaption></figure>"
    # tf 티켓 본문 폭(304dp)의 대화 UI 블록(ChatUiTest.drawAt304, issue #797 · UX-301): 라이트 · 다크
    name=native-chat-ui.w304
    echo "<figure><div class=\"row\"><img src=\"png/$name.phone.png\" alt=\"$name 라이트\"><img src=\"png/$name.dark.phone.png\" alt=\"$name 다크\"></div><figcaption>$name(tf 티켓 폭 304dp UI 블록)</figcaption></figure>"
    # 차트 일곱 종류·좌표 그림(FigureTest.drawEverywhere, UX-317): 폭 240·304·360·560dp와 글자 1.3배(240·304) — 라이트 · 다크
    echo "<figure><div class=\"row\">"
    for name in native-figures.w240 native-figures.w304 native-figures.w360 native-figures.w560 native-figures.w240.x130 native-figures.w304.x130; do
        echo "<img src=\"png/$name.tall.png\" alt=\"$name 라이트\" style=\"width:auto;height:2000px\"><img src=\"png/$name.dark.tall.png\" alt=\"$name 다크\" style=\"width:auto;height:2000px\">"
    done
    echo "</div><figcaption>native-figures(차트·그림, 폭 240·304·360·560 · 글자 1.3배)</figcaption></figure>"
    # 네이티브 화면('나'·메시지·구성원 편집 대화상자 — NativeSnapshotTest)
    for name in native-me native-messages native-member-dialog; do
        echo "<figure><div class=\"row\"><img src=\"png/$name.phone.png\" alt=\"$name 라이트\"><img src=\"png/$name.dark.phone.png\" alt=\"$name 다크\">"
        echo "<img src=\"png/$name.x130.phone.png\" alt=\"$name 1.3배\"></div><figcaption>$name(네이티브)</figcaption></figure>"
    done
    # 노바(NovaTest, DV-1226): 그리핀 홈 노바 버튼 · 새 대화 · 대화 · 대화 위 [⋮] 시트(이전 대화 · 새 대화) · 새 대화 위 [⋮] 시트(이전 대화, LEADER-952)
    for name in nova-griffin-home nova-new nova-new-menu-open nova-session nova-session-menu-open; do
        echo "<figure><div class=\"row\"><img src=\"png/$name.png\" alt=\"$name 라이트\"><img src=\"png/$name.dark.png\" alt=\"$name 다크\"></div><figcaption>$name(노바)</figcaption></figure>"
    done
    # 파일 탐색기(FilesSnapshotTest, AR-51·UX-262 안 B): 첫 화면 · 폴더 목록·격자 · 선택 모드 · 전송 · 넓은 창
    for name in files-home files-home-off files-dir files-dir-grid files-dir-select files-transfers; do
        echo "<figure><div class=\"row\"><img src=\"png/$name.phone.png\" alt=\"$name 라이트\"><img src=\"png/$name.dark.phone.png\" alt=\"$name 다크\"></div><figcaption>$name(파일)</figcaption></figure>"
    done
    for name in files-wide.desktop files-wide.dark.desktop; do
        echo "<figure><img src=\"png/$name.png\" alt=\"$name\" style=\"width:auto;max-width:100%\"><figcaption>$name(파일 넓은 창)</figcaption></figure>"
    done
    # 서재·뷰어(ReaderSnapshotTest, PR #859·#869): 휴대폰에서 본 파일 첫 화면(이어 읽기 없음, LEADER-1076) · 서재 · 텍스트·만화 뷰어(다크는 있는 것만)
    for name in files-home-phone files-access-sheet library-home library-home-empty-web library-dir \
        reader-text-white reader-text-paper reader-text-dark reader-text-black reader-text-bars reader-text-scroll reader-text-view reader-text-more \
        reader-comic reader-comic-bars reader-comic-rtl-bars reader-comic-vertical reader-comic-view reader-comic-last; do
        echo "<figure><div class=\"row\"><img src=\"png/$name.phone.png\" alt=\"$name 라이트\">"
        if [ -f "$OUT/png/$name.dark.phone.png" ]; then echo "<img src=\"png/$name.dark.phone.png\" alt=\"$name 다크\">"; fi
        echo "</div><figcaption>$name(서재·뷰어)</figcaption></figure>"
    done
    for name in reader-text-wide.desktop reader-comic-wide.desktop library-drop.desktop library-drop.dark.desktop; do
        echo "<figure><img src=\"png/$name.png\" alt=\"$name\" style=\"width:auto;max-width:100%\"><figcaption>$name(서재·뷰어 넓은 창)</figcaption></figure>"
    done
    # 소설 이어 읽기(NovelReaderTest, LEADER-1507): 쪽 넘김 첫 쪽 · 화 바뀌는 자리 · 막대 · 마지막 화 끝 · 다음 화 실패 · 화 목록 시트 · 넓은 창
    for name in novel-read-page novel-read-seam novel-read-bars novel-read-end novel-read-failed novel-read-episodes; do
        echo "<figure><div class=\"row\"><img src=\"png/$name.phone.png\" alt=\"$name 라이트\"><img src=\"png/$name.dark.phone.png\" alt=\"$name 다크\"></div><figcaption>$name(소설)</figcaption></figure>"
    done
    for name in novel-read-seam novel-read-bars; do
        echo "<figure><img src=\"png/$name.desktop.png\" alt=\"$name\" style=\"width:auto;max-width:100%\"><figcaption>$name(소설 넓은 창)</figcaption></figure>"
    done
    # 브리핑 기사 상세(ArticleTest, LEADER-987 ② · UX-273 안 A): 접힘 · 반 · 전체 · 이어 가기 · 넓은 화면 · 데스크톱 · 관점 칩 한 줄(UP-288 칩 A)
    for name in news-article-folded news-article-half news-article-full news-article-again news-article-family news-chips-one-line; do
        echo "<figure><img src=\"png/$name.png\" alt=\"$name\"><figcaption>$name(브리핑)</figcaption></figure>"
    done
    for name in news-article-wide news-article-desktop; do
        echo "<figure><img src=\"png/$name.png\" alt=\"$name\" style=\"width:auto;max-width:100%\"><figcaption>$name(브리핑 넓은 창)</figcaption></figure>"
    done
    # 폰 하단 막대(ShellSnapshotTest): 할 일 → 전체 → VPN → TF, 전체 끝까지·가족
    for name in shell-route shell-all; do
        echo "<figure><img src=\"png/$name.png\" alt=\"$name\" style=\"width:auto;max-width:100%\"><figcaption>$name(하단 막대)</figcaption></figure>"
    done
    # 가짜 상태 표시줄·내비게이션 바를 넣은 화면 틀(ShellSnapshotTest, LEADER-521): 상단 바 숨김 0·50·100%, 그리핀은 키보드 열림까지
    for name in shell-edge-home shell-edge-todo shell-edge-tf shell-edge-cc; do
        echo "<figure><img src=\"png/$name.png\" alt=\"$name\" style=\"width:auto;max-width:100%\"><figcaption>$name(시스템 바 넣은 틀)</figcaption></figure>"
    done
    echo '</main>'
} > "$OUT/index.html"

echo "완료: $OUT/index.html ($(ls "$OUT"/json/*.json | wc -l | tr -d ' ')개 화면)"
