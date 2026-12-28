# Moonlet 디자인 시스템

Moonlet 화면은 이 문서의 **토큰**(색·글자·간격·모서리·아이콘 크기 이름)과 **컴포넌트**로만 만든다.
새 화면을 그릴 때 모양을 새로 짜지 않고 아래 컴포넌트를 재사용·확장한다. 없는 부품이 필요하면 먼저 이 문서에 더한다.

- 값(색 hex·dp)은 코드가 기준이다: 앱 `client/shared/ui/.../theme/`(`Theme.kt`·`Type.kt`·`Tokens.kt`). 이 문서는 이름과 뜻만 적는다.
- 서버 화면(SDUI)은 `server/moonlet_server/ui/nodes.py`의 빌더와 토큰 이름만 쓴다. `server/tests/test_ui_design_tokens.py`가
  화면 JSON에 `#hex` 색이나 숫자 간격·모서리·크기가 있으면 실패시키고, `NODE_TYPES`의 모든 노드가 아래 컴포넌트 표에 있는지 본다.
- 렌더러 3을 모르는 앱(렌더러 2 이하)에는 `server/moonlet_server/ui/compat.py`가 새 노드·이름을 옛 노드·값으로 낮춰 보낸다.

## 토큰

### 색
라이트·다크 묶음이 따로 있고 이름은 같다. 모양은 기본으로 기기(시스템) 설정을 따르고, '나' 화면에서 시스템 따름·라이트·다크를 고른다.

| 묶음 | 이름 | 뜻 |
|---|---|---|
| 강조 | `accent` · `accent_fill` · `on_accent` · `accent_soft` · `on_accent_soft` | 글자용 강조 · 채운 면 · 그 위 글자 · 옅은 면 · 그 위 글자 |
| 면 | `bg` · `bg_grouped` · `surface` · `surface_raised` · `nav` · `on_nav` · `track` | 바탕 · 묶음 바탕 · 카드 면 · 한 단계 뜬 면(입력창·찾기 칸 등 늘 떠 있는 면) · 사이드바 · 그 위 글자 · 분할 버튼 바탕 |
| 글·선 | `text` · `text_muted` · `text_faint` · `line` · `line_strong` | 본문 · 보조 글 · 흐린 장식(글자에 쓰지 않는다) · 구분선 · 테두리 |
| 뜻 | `success` · `warning` · `warning_bg` · `danger` · `info` | 성공 · 주의(P1 알약 글자) · 주의 바탕 · 위험 · 안내 |
| 상태 | `status_{live,human,blocked,idle,done}` · `…_text` · `…_bg` · `status_human_fill` · `on_status_human` | 점 · 알약 글자 · 알약 바탕 · 사람 차례 채운 면 · 그 위 글자 |
| 사람 | `avatar_1` ~ `avatar_4` | 아바타 바탕(사용자 id % 4) |
| 차트 | `chart_1` 보라 `#9085E9` · `chart_2` 초록 `#0CA30C` · `chart_3` 분홍 `#D55181` · `chart_4` 노랑 `#C98500` · `chart_5` 청록 `#199E70` · `chart_6` 주황 `#D95926` | 차트·그림 안에서만(글자·바탕 색으로 안 씀, 라이트·다크 같은 값, UP-324). 순서를 바꾸지 않는다. 흰 면(다크는 `bg`·`surface`·`surface_raised`)에만 놓고 그 밖의 면이면 카드 안에(서버 `ui/figure.py` `place`) |

Material 이름(`primary`·`on_surface_variant`·`error_container` …)도 계속 읽는다. 새 화면은 위 이름을 쓴다.

### 글자
Material 3 글자 크기를 그대로 쓴다(`display`·`headline`·`title`·`body`·`label` × `large`·`medium`·`small`, 예: `body_medium` 14sp, `title_medium` 16sp).
바꾸는 것은 둘뿐이다(사람 결정 UP-59).

- 가장 작은 `label_small`만 11 → **12sp**(숫자 알약·시간·탭 이름을 어르신도 읽게). 본문 기본 크기는 키우지 않는다.
- 글꼴은 Pretendard(굵기 400·600·700만, 500을 쓰던 스타일은 600). '나' 화면의 글자 크기 설정(보통 1.0 · 크게 1.15 · 아주 크게 1.3배)의 기본은 지금 크기(1.0)다.

글자 굵기 이름(`font_weight`): `normal` · `semibold` · `bold`(`medium`은 `semibold`로 그린다).

### 간격 · 모서리 · 아이콘 크기

| 종류 | 속성 | 이름(dp) |
|---|---|---|
| 간격 | `padding`(배열 안에도) · `spacing` · `spacer`의 `size` | `none` 0 · `xs` 4 · `sm` 8 · `md` 12 · `lg` 16 · `xl` 24 · `xxl` 32 |
| 모서리 | `radius` | `sm` 8 · `md` 12 · `lg` 16 · `full`(동그라미) |
| 아이콘 크기 | `icon`의 `size` · `progress` 고리의 `size`(렌더러 17) | `s` 16 · `m` 20 · `l` 24 · `xl` 40 |

`width`·`height`(`fill` 또는 이미지 상자 dp)·`weight`·`aspect`·`max_lines`는 배치 값이라 숫자 그대로 쓴다.

### 화면 여백 · 목록 (LEADER-584·585)
휴대폰에서 글이 쓸 폭을 최대로 하려고, 여백은 앱 `Tokens.kt` `Inset` 한 곳에서 정하고 화면마다 덧대지 않는다.

| 값 | dp | 뜻 |
|---|---|---|
| `Inset.PAGE` | 16 | 화면 좌우 여백 = 전폭 목록 줄의 좌우 안쪽 여백(목록 글과 섹션 제목이 한 선) |
| `Inset.LEADING_GAP` | 12 | 줄 앞 아이콘 칸(최소 24dp, 아이콘은 가운데)과 제목 사이 |
| `Inset.TRAILING_GAP` | 8 | 제목과 뒤 아이콘·버튼 사이. 뒤가 아이콘 버튼(48dp)이면 줄 끝 여백은 4dp — 아이콘이 '>'와 같은 선 |

- **목록은 `list_group`**: 목록만 있는 흰 바탕 화면은 `list_item` 줄을 `nodes.list_group(...)`으로 묶는다. 카드 테두리·그림자·모서리 없이 화면 끝까지 닿는다.
  카드(`card(padding="none")`)에 목록을 넣는 것은 묶음 바탕 화면(`bg_grouped` — 홈·전체·tf·배포·토큰, UP-166)과 바텀시트뿐이다.
- **여백은 한 번만**: 안쪽 여백이 있는 카드(`padding` 기본 `lg` 등) 안의 `list_item`은 제 좌우 여백을 빼고 그린다(앱이 한다).
- **긴 제목**: 목록 줄 제목은 두 줄까지, 넘치면 말줄임(…). 전문은 줄을 눌러 들어간 화면에서 보인다.
- **넓은 창은 칸 폭을 다 쓴다**: 본문 폭 한도는 없다(DV-655). 사이드바를 뺀 본문 칸이 840dp 이상(창 1100dp부터)이면 목록-상세 두 칸 —
  메뉴 첫 화면(목록)이 왼쪽 360dp에 남고, 목록에서 연 화면은 오른쪽 칸을 바꾼다(쌓지 않음, 연 줄은 `accent_soft`로 칠함).
  오른쪽 칸 안에서 연 화면은 그 칸에 쌓이고 ←로 한 단계, ×·Esc(뒤로)로 닫는다. 더 좁으면 지금처럼 한 칸 쌓기. 서버 화면은 따로 할 일이 없다.
  목록 카드는 `grid`로 여러 열(열 폭 340dp 이상, 최대 3열 — 브리핑 목록, UX-351·결정 UP-357): 칸 폭을 열끼리 똑같이 나누고, 같은 줄 카드는 높이를 맞춘다.
  폰·좁은 칸(두 칸의 왼쪽 목록 칸 포함)은 1열이라 카드를 평평하게 놓은 것과 같다.
- 시험: `ListRowWidthTest`가 360dp 폭 세션 줄의 제목 폭(248dp)·[⋮] 48dp·예시 제목 한 줄을 지킨다.

## 컴포넌트

| 이름 | 변형 | 쓰는 곳 | SDUI 노드 | 컴포넌트 |
|---|---|---|---|---|
| 배치 | 세로·가로(줄바꿈)·겹침·띄우기 | 모든 곳 | `column` · `row` · `box` · `spacer` | (Compose 그대로) |
| 글·아이콘·이미지 | — | 모든 곳 | `text` · `icon` · `image` | (Compose 그대로) |
| 글 배지·사진 고르기 | — | tf | `badge` · `image_picker` | `StatusIndicator`(pill) · `ImagePicker` |
| 영상 | 누르면 재생(반복·소리 없음) · 대체 표시(포스터 + 브라우저 재생) | 미디어 스튜디오 | `video` | `VideoPlayer`(Android) · 다른 기기는 `fallback` |
| 앱 바 | 기본·하위 · 맨 위/스크롤 뒤 | 모든 화면 | (화면 `title`) | `common/Common.kt` `MoonletTopBar` |
| 채널 목록 | 폰 홈·데스크톱 사이드바 | 홈·Shell | `list_item` | `ListRow` |
| 하단 탭 바 | 떠 있는 알약 바 · 고른 칸 = 채운 아이콘 + 굵은 글자(`text`) · 안 고른 칸 = 윤곽 아이콘 + 보통 글자(`text_muted`), 칸 알약 없음 | Shell(폰) | (메뉴 `icon_path` · `icon_path_outlined`) | `shell/` `PhoneBar` |
| 업데이트 배너 | — | Shell | — | `update/` |
| 섹션 머리 | — | 홈·tf·나 | `section` | `SectionHeader` |
| 리스트 행 | 기본·large · 앞 아이콘(선택)·제목·부제·뒤 아이콘/버튼(선택) · 제목 두 줄 + 말줄임 | 체크리스트·tf·홈 | `list_item` | `ListRow` |
| 전폭 목록 | 카드 없이 화면 가로 끝까지 · 줄 사이 얇은 `line` 선 · LazyColumn 안에서는 줄마다 key + `animateItem`(공용 도우미 — 줄이 생기고 빠지고 자리 바뀌는 게 움직여 보인다, UX-156) | 그리핀 목록·체크리스트·원격·스튜디오·예약 | `card` variant=`list` = `nodes.list_group` | `ListGroup` · LazyColumn 안 `listGroupItems` |
| 밀어서 실행 | 왼쪽으로 끝까지 밀면 실행 · 민 자리 뒤 `accent_soft` 면 + 아이콘·글 · 마우스는 우클릭 메뉴(렌더러 13) | 그리핀 세션 목록(밀어 보관 — SDUI·네이티브) | `list_item`의 `swipe` = `nodes.swipe_action` · 네이티브 목록은 세션 줄 `swipe`(`cc_view.list_swipe`) | `components/SwipeRow.kt`(SDUI는 `sdui/Swipe.kt`가 감쌈) |
| 카드 | filled·elevated·outlined·tinted | 홈·tf | `card` | `MoonletCard` |
| 카드 여러 열 | 열 수 = 본문 폭에 `min_column`(340dp) 열이 몇 개 드나(1~`max_columns` 3) · 열·줄 간격 12dp · 같은 줄 카드 높이 맞춤, 맨 아래 줄은 카드 바닥 · 덜 찬 마지막 줄은 왼쪽부터 · LazyColumn 안에서는 줄마다 한 항목(렌더러 43 — 42 이하 앱엔 서버가 평평하게) | 브리핑 목록 | `grid` = `nodes.grid` | `sdui/Grid.kt` `UiGrid` · `GridRow` |
| 한 달 달력 | 카드 안 · 머리 "‹  2026년 12월  ›"(`title_medium` 15sp 굵게, ‹ ›는 명령이 없으면 흐림) · 요일 줄 일~토(`text_muted` 12sp) · 날짜 7열(칸 = 폭 ÷ 7, 360dp에서 약 46dp, 날짜 14sp) · 오늘 = `accent_fill` 원 + `on_accent` 글 · 고른 날 = `accent` 테두리 원 · 일요일·`red_days`(휴장) 글 = `danger` · 날짜 아래 점(지름 6dp, 한 칸 3개까지, 색 = `marks`의 토큰) · 맨 아래 범례 "● 실적 ● 휴장 ● 배당"(점 = 달력 점과 같은 토큰). 요일 자리(`lead`)·날 수(`days`)는 서버가 달력으로 센다. 점 토큰: 실적 `accent` · 휴장 `danger` · 배당 `success`(바탕 대비 3:1 이상 — 그림 요소) · 날을 누르면 form[`id`] = 날짜 + `on_select`(렌더러 44 — 43 이하 앱엔 서버가 날짜별 목록) | 주식 일정 | `month_calendar` = `nodes.month_calendar` | `components/MonthCalendar.kt` · `sdui/UiNode.kt` |
| 메시지 행 | — | 메시지(네이티브) | — | `MessageRow` |
| 메시지 입력줄 | 한 줄(48dp) → 펼침 | 메시지(네이티브) | — | `messages/MessagesScreen.kt` |
| 아바타 | s·m·l | 홈·메시지·나 | `avatar` | `Avatar` |
| 상태 표시 | dot·dot_text·pill × 5 tone | tf·나(연결) | `status` | `StatusIndicator` |
| 숫자 배지 | accent·human · **"N" 글자**(숫자 대신 새 소식 표시 — 같은 크기·모양, 바탕 `accent_fill`·글자 `on_accent`, 같은 칸에 수가 있으면 수가 먼저. 브리핑 메뉴, LEADER-1033 · UP-299 A) | 홈 · 하단 막대 · 사이드바 · '전체' | `count` (`label`, 렌더러 36) | `CountBadge`(`label`) · `NewMarkBadge` |
| 진행 표시 | 막대·고리 · 아이콘 크기 고리(`size`, 선 굵기 = 크기의 1/10 — 아이콘 자리에 두는 스피너, 렌더러 17) | 홈 · 그리핀 세션 목록(진행 중) | `progress` | 값 있는 막대는 틈·끝 점 없이 `track` 위 한 줄(4dp, 끝 둥글게) — `MoonletLinearProgress`(업데이트 띠·파일 올리기도 같은 함수). 값 없는 막대·고리는 Material 그대로 |
| 차트 | 선·영역·막대·누적 막대·가로 막대·원·도넛 · 제목 → 값 줄(이름표 + 이름 + 값, 오른쪽 "고른 x · 단위") → 그림 → x 이름 · 누르면 그 x의 값이 값 줄에(말풍선·끌기 없음) · **색만으로 구별하지 않는다**: 선·영역은 계열마다 점 모양 여섯(동그라미·네모·세모·마름모·역세모·빈 고리), 막대·원은 이름표 순서 = 그림 순서 · 값이 없으면 "보여 줄 값이 없어요" · 폭은 부모를 다 쓰고 560dp까지(LEADER-1092·UX-317, UP-322~325) | 대화 답 · SDUI 화면 | `chart` = `nodes.chart`(렌더러 39, 모르는 앱은 `fallback` 대체 글) | `components/Chart.kt` `MoonletChart` · 계산 `ChartMath.kt` |
| 그림 | 좌표로 그리는 그림(선·네모·원·호·다각형·경로·글), 가로를 화면 폭에 맞춰 늘림(글 크기·선 굵기는 그대로) · 도형마다 누르기(점을 품은 것 중 나중 것, 없으면 48dp 안에서 가운데가 가까운 것) · 누를 도형이 있으면 아래 "누르기: 책상 · 소파" 줄(LEADER-1092, UP-322·325) | 대화 답 · SDUI 화면 | `canvas` = `nodes.canvas`(렌더러 39, 모르는 앱은 `fallback`) | `components/Drawing.kt` `MoonletDrawing` |
| 구분선 | 선·날짜 | 메시지 | `divider` | (Material 그대로) |
| 빈 화면 | empty·error | 체크리스트·tf | `empty_state` | `EmptyState` |
| 버튼 | filled·tonal·outlined·text·danger | 모든 곳 | `button` | `MoonletButton` |
| 떠 있는 버튼 | 글 있음(알약, 높이 56dp) · 아이콘만(56dp 원, 거르기 버튼과 같은 크기) | 체크리스트 · 파일 폴더(아이콘만) | 화면 `fab` | `FloatingAction` |
| 배지 단 떠 있는 버튼 | 원형 떠 있는 버튼 + 오른쪽 위 숫자 배지, 누르면 드롭다운 목록(행 = `[상태] 번호 · 담당` `labelSmall` `text_muted` / 제목 `bodyMedium` 두 줄까지, LEADER-797) | 그리핀 대화(tf 진행) | — | `BadgedIconButton` |
| 아이콘 버튼 | — | 모든 곳 | `icon_button` | (Material 그대로) |
| 텍스트 입력 | — | 체크리스트·메시지 | `text_field` | (Material 그대로) |
| 분할 버튼 | segmented · 작은 변형(도구 막대용, `small = true`): 높이 28dp(바깥 2dp 포함) · `labelMedium` · 칸 폭 = 글 폭 + 좌우 `Space.SM` · 고른 칸 = `accent_fill` 면 + `on_accent` 굵게(다크 `track` 위 `surface_raised`는 대비 약 1.3:1이라, UX-416) | 나·미디어 스튜디오 · 작은 변형은 데스크톱 만화 뷰어 막대 | `chips` style="segmented" | `Segmented` |
| 칩 | 테두리 없는 알약(36dp) · 고른 칩 = `text` 면 + `bg` 글자 + ✓ · 안 고른 칩 = `track` 면 + `text` 글자 · 글자 양옆 안쪽 여백은 Material 기본보다 4dp씩 좁다(칩 하나 8dp 좁음 — 브리핑 관점 칩 다섯이 360dp 폰 한 줄에, UP-288 칩 A) · 누르는 칸은 높이 48dp(알약이 가운데), 폭은 알약 그대로 — 짧은 칩도 폰은 누를 때 48dp까지 넓혀 받는다 | tf 답하기·체크리스트·미디어 스튜디오·구성원·역할·브리핑 관점·기사 추천 질문 | `chips` | `MoonletChip` |
| 칩 줄(옆으로 밀기) | 한 줄로 두고 넘친 칩은 옆으로 민다 · 줄은 본문 오른쪽 여백 밖 화면 끝까지, 끝까지 밀면 마지막 칩 뒤 16dp(`Inset.PAGE`) · 밀어 볼 것이 남은 쪽 끝 32dp 흐림(`fadeEdges`) · 고른 칩이 화면 밖이면 보이게 스크롤. 언제 쓰나: 개수가 늘어날 수 있는 하나만 고르는 필터 줄(UP-289 안 B) | 브리핑 관점 | `chips` style="scroll" | `sdui/UiNode.kt` `ScrollChipRow` |
| 알약(떠 있는 시작 버튼) | 화면 바닥에서 좌우·아래 16dp 띄운 높이 56dp 둥근 끝 면 · 먹색 반전(`text` 면 + `bg` 글자, titleSmall 굵게) · 옅은 그림자 · 뒤에 `BottomFade` | 브리핑 기사 상세("✦ 노바와 이 기사 이야기하기" / "✦ 노바 대화 이어 가기 · N") | — | `news/NewsScreens.kt` `Pill` |
| 기사 상세(웹뷰 + 노바 시트) | 앱 바(← 도메인 · ↗ 브라우저로 열기 · 공유) + 앱 바 아래 전부 웹뷰 + 바닥 알약과 그 위 8dp 추천 질문 칩 한 줄(가로로 밀림, 아래로 스크롤하면 칩만 숨음, 대화가 있으면 없음) · 알약·칩 → 노바 시트 **반**(위 끝 = 화면 절반) → 끌면 **전체**(앱 바 바로 아래, 앱 바 버튼은 늘 보임) → 아래로 끌기·[⌄]·뒤로 가기로 **접힘**(알약). 시트 = `bg` 면 · 위 모서리 16dp · 손잡이 36×4dp · 머리(한국어 제목 15sp 굵게 + 해외만 "원제: …" 12sp `text_muted` + [⌄] 36dp) · 안은 노바 대화(`ChatSessionScreen`·새 대화 입력창 재사용) · 웹뷰를 어둡게 덮지 않음 · 입력창을 누르면 전체 · 높이는 움직이는 동안 바꾸지 않음(올라갈 때 먼저 늘리고 내려간 뒤 줄임). 넓은 화면(840dp 이상)은 왼쪽 웹뷰 + 오른쪽 노바 패널 360dp(접기·알약 없음, 칩 줄바꿈). 데스크톱(시스템 웹뷰, UP-338 A)은 피드 접힘 · 왼쪽 기사(최소 440dp) · 오른쪽 노바(기본 360dp, 300dp부터 끌어 바꿈), 앱 바 [노바][공유][⋮][×]. 모자라면 피드, 노바 순으로 저절로 접고 나란히 못 들면 [노바]가 기사 자리를 바꾼다. 웹뷰가 Compose 위에 그려지므로 시트·대화 상자·메뉴·칸 움직임 동안 1dp로 비키고(`common/WebCover.kt`) 스낵바는 그 높이만큼 아래를 줄인다. 웹은 번역 읽기 화면만 앱 안, 웹뷰가 없으면 원문을 브라우저로 열고 패널만(머리 카드: 제목 · 원제 · 출처 · 요약 3줄 · [원문 다시 열기]). 해외 기사(번역 있음)는 원문 페이지의 글 자리에 저장된 AI 번역을 끼우고, 덜 들어가거나(남아 보이는 글자 80% 미만) 동의·구독 창이 덮으면 읽기 화면으로 — 앱 바 둘째 줄 `AI 번역` · `AI 번역 · 읽기 화면` · `원문 (영어)`, ⋮에서 다른 모습을 고른다(LEADER-1101 · UX-321). 노바 대화 속 웹 링크는 같은 웹뷰에서, ←는 옮겨 간 페이지부터 | 브리핑(`news/article`, LEADER-987 ② · UX-273 안 A — UP-287) | — (값은 액션 `article`의 결과 명령 `article`) | `news/NewsScreens.kt` `ArticleFrame` · 웹뷰 `news/ArticleWeb.kt`(expect/actual — Android WebView · iOS WKWebView · 데스크톱 wry(WKWebView·WebView2) · 웹 iframe(읽기 화면만)) |
| 체크·스위치 | 네모·circle · 꺼진 스위치 손잡이·테두리 = `text_muted`(#528) | 체크리스트·홈·구성원 | `checkbox` · `switch` | `RoundCheck` · `MoonletSwitch` |
| 접힌 줄 | 제목 + `>` · 누르면 펼침(렌더러 12) | 그리핀(도구 실행) | `disclosure` | `sdui/Sheet.kt` `UiDisclosure` |
| 세로 단계(블로커 사슬) | 점 + 세로선 + 단계 글 · 이 티켓 = 속이 빈 점(`box` `text_muted` 테두리) · 가운데 = `idle` dot · 끝 = 상황 tone dot + "지금 여기" · 5단계부터 가운데 접음 · 다른 갈래는 맨 아래 접힌 줄 하나(LEADER-902) | tf 티켓 상세 상태 카드 | `row`/`column`/`status` dot/`disclosure` 조합 | (SDUI 노드 그대로 — 렌더러 29부터 선이 이어짐) |
| 이어 받기 | 가운데 글 버튼 · 스크롤해 보이면 같은 화면 안에서 이어 받음, 받는 동안 작은 스피너(렌더러 21, AR-41) | 그리핀 대화 [이전 보기] · 세션 목록 [더 보기] | `load_more` | `sdui/LoadMore.kt` `UiLoadMore` |
| 바텀시트 | 위 모서리 28dp · 라이트: `bg_grouped` 바탕 + 흰 카드 · 다크: 면 = `surface`(0dp) + 3dp 카드(안 원형 아이콘 면 `line_strong`, 구분선 `line_strong`) · 제목 + 닫기 · 안 명령을 누르면 닫고 실행(렌더러 12) | 그리핀(모델·[+]·세션 메뉴) | 명령 `sheet` | `sdui/Sheet.kt` |
| 카드 입력창 | 두 줄 둥근 카드(윗줄 글, 아랫줄 [+] · 칩 · 마이크 · 보내기/중지)(렌더러 12) · 마이크(`MoonletIcons.Mic`, 집주인만·녹음되는 기기만, 펼친 아랫줄에만 — 누르면 듣는 중(강조색 원이 뜀) → 다시 누르면 받아쓰는 중(로딩) → 글을 입력 칸 끝에 채움, 보내지 않음. LEADER-1305, UX-402 안 B) | 그리핀(SDUI 새 세션 · 네이티브 대화) | 화면 `composer` style="card" | `sdui/Composer.kt` `ChatComposer`(SDUI는 `CardComposer`가 감싼다) |
| 카드 입력창 — "답하기" 변형 | 그리핀이 답을 기다리는 동안 맨 아래 입력창 자리(issue #621): 머리 줄(주 색 12sp 굵게 "그리핀이 물어요"·"그리핀이 허락을 구해요", 여럿이면 "· 질문 N개 중 1" + 굵은 질문 글) · 오른쪽 X(32dp 원 = 답하지 않음) · 버튼 줄(선택지 = 테두리 버튼 줄, 허락 = 명령 미리보기 + [한 번 허용](채움)·[항상 허용]·[거부] 한 줄 + 안내 한 줄) · 직접 답을 받는 선택지만 글 칸 + ↑. [+]·칩 없음. 바깥은 보통 입력창과 같은 둥근 면 — 선택지 `accent_soft`(TINTED), 허락 기본 면 + 주 색 1.5dp 테두리. 대화 안 질문 카드는 버튼 없는 기록(질문 + 상태 한 줄 12sp) | 그리핀 대화(네이티브만) | — (대응 SDUI 노드 없음) | `sdui/Composer.kt` `AnswerComposer` · `griffin/GriffinItems.kt` `AskRecord` |
| 카드 입력창 — 결정 "답하기" 변형 | tf 결정이 내 답을 기다리는 동안 맨 아래 입력창 자리(LEADER-920 안 B — 답하는 곳은 여기 하나): 머리 줄(주 색 12sp 굵게 "<번호>에 답하기", 여럿이면 "· 질문 N개 중 1" + 굵은 14sp 질문 두 줄까지) · 오른쪽 X(32dp 원 = 보통 입력창으로, 결정은 열린 채 — tf 결정 화면은 "내 답 기다림" 알약, 그리핀은 대화 안 결정 기록을 눌러 다시) · 칩 줄(선택지 + 기각 + 보류, 줄바꿈, 32dp, 13sp 굵게 `accent` 글자, `line` 1dp 테두리 — 추천만 `accent_soft` 바탕 + `accent` 테두리 + " · 추천", 7개 넘으면 가로로 밀기) · 붙인 파일 줄 · 동영상이면 안내 한 줄(12sp `text_muted`) · [+](그림·동영상, 5개·동영상 100MB) 글 칸 ↑(글이나 첨부가 있으면 켜짐 = 칩 없이 보낸 답 "다른 방향"). 바깥은 보통 입력창과 같은 떠 있는 면 — 노란 면 없음. 대화 안 결정 카드는 버튼 없는 기록 | tf 결정 화면 · 그리핀 대화(네이티브) | 화면 `composer` style="answer"(렌더러 30: label·question·choices[{label, recommended, send}]·attach·dismiss) | `sdui/Composer.kt` `DecisionComposer`(SDUI는 `SduiAnswerComposer`가 감싼다) · `griffin/GriffinSessionScreen.kt` `TfAnswerBar` |
| 그리핀 대화(네이티브) | 내 말 말풍선 · 바탕 없는 답(`markdown.doc` 블록) · 접힌 도구 줄 · 시각 구분선 · 답 복사/다시 받기 · tf 티켓·결정 카드 · 질문 카드 · 대기 말풍선 · 다시 연결 중 버블(입력창 위) · tf 진행 버튼(대화 왼쪽 위 `BadgedIconButton` + 드롭다운, LEADER-781 — 메뉴 행 `[상태] 번호 · 담당` / 제목 두 줄, LEADER-797) — 모양은 위 SDUI 부품과 같다(LEADER-704) | 그리핀 대화 | — (데이터 `GET /api/cc/sessions/{sid}`) | `griffin/` `GriffinSessionScreen`·`GriffinItems`·`GriffinSheets` |
| 대화 안 UI 블록 | 답 마크다운 안 ```` ```moonlet-ui ```` JSON(UX-286 · 집주인 결정 UP-292·293). 서버 `chat_ui`가 읽기용 노드·이름 토큰·허용 명령(`open_url`·`copy`·`navigate`·`sheet`)만 통과시키고 템플릿 5개를 기존 노드로 펼친다: `card`(filled · 아이콘 원 + `title_medium` 굵게 + 본문 + 글 버튼) · `stats`(`tinted` 칸 160dp 줄바꿈 — 값 `headline_small` 굵게, 이름 `label_medium` `text_muted`) · `steps`(위 "세로 단계"와 같은 점 + 세로선, 지금 = `live` 점 + 굵게) · `actions`(첫 버튼 tonal, 나머지 outlined) · `gallery`(정사각 104dp, 간격 `sm`, 누르면 큰 사진 보기). 흘러오는 중 안 닫힌 블록은 64dp `track` 자리 + "그리는 중…" `text_muted`. 렌더러 34 이하·찾기·복사는 대체 글 | 그리핀·tf 모듈 대화·노바(네이티브) · tf 티켓 본문·결과·스레드(SDUI) | 블록 `ui`·`ui_wait`(`markdown.doc`) · SDUI는 노드 그대로(렌더러 35) | `chat/ChatUi.kt` `ChatUiBlock`·`ChatUiWait` · `server/…/ui/chat_ui.py` |
| 말풍선 메뉴 · 사진 크게 보기 | 내 말·답을 길게 눌러(마우스는 우클릭) Material 드롭다운 [복사 · 인용해서 답하기 · 다시 보내기(내 말만) · 글 고르기(손가락 기기만)] · 사진을 누르면 `scrim` 바탕 전체 화면(벌려 키우기·두 번 눌러 2.5배·[원본]) · 도구 묶음 펼침 200ms 애니메이션(LEADER-724 2) | 그리핀 대화(네이티브만) | — | `griffin/GriffinBubble.kt` `BubbleMenu`·`ImageViewer` |
| 대화 안 찾기 | 상단 바 돋보기 → 대화 위에 뜬 둥근 칸(`surface_raised` · `Radius.LG` · 떠 있는 그림자) [돋보기 · 글칸 · n/m · ↑ · ↓ · X] · 맞은 글자 바탕 `accent_soft`, 지금 고른 줄은 `warning_bg` · 가장 최근 것부터, 접힌 도구 묶음 안에서 맞으면 펼침 · Enter 앞 · Shift+Enter 뒤 · Esc 닫기(LEADER-724 3) | 그리핀 대화(네이티브만) | — | `griffin/GriffinFind.kt` `FindBar` |
| 그리핀 알파 목록 · 단축키 | 레포 목록·세션 목록을 SDUI 목록과 같은 부품으로(`ListGroup`·`ListRow` mark 칸 — 새 답 `accent` 점 · 진행 중 깜빡이는 `status_live` 점(모든 줄이 공통 시계 `components/Pulse.kt`로 같은 박자, SDUI icon pulse도 같음 — LEADER-1473) · 에러 경고 · 거르기 `ScreenSearch` · [+ 새 세션] `FloatingAction`), 홈 최근 대화 탭 [+ 새 대화] `FloatingAction` · 레포 줄 오른쪽 [⋮](`MoreVert`, `trailingTouch`) → 시트 '목록에서 빼기' → 확인 창, 먼저 뺀다 · [+ 레포 추가]·레포 없음 [레포 추가] → 레포 추가 시트(`BottomSheet`+`SheetFrame` · 안내 `bodySmall` `text_muted` · `MoonletCard` 안 칸 둘 + [추가], 실패는 칸 아래 `isError` 글) · 새 세션 레포 줄(`ModelLineCard`와 같은 모양, `folder` · 레포 · 이름 · 경로 · "바꾸기") → 레포 고르기 시트(지금 레포 체크)(LEADER-791, UX-162), 두 칸 왼쪽에서 열린 줄 `accent_soft` · 키보드 기기는 입력창 아래 `labelSmall` `text_muted` 한 줄로 단축키 안내(⌘/Ctrl+Enter 보내기 · Esc 중지 · ↑ 마지막 글 고치기 · ⌘/Ctrl+F 찾기)(LEADER-724 4) | 그리핀 알파(네이티브만) | — | `griffin/GriffinList.kt` `GriffinListScreen` · `GriffinSessionScreen` `composerKey`·`screenKey` |
| 원형 아이콘 면 · 아이콘 줄 | 둥근 `surface_container_high` 면 위 아이콘 · 줄 = 면 + 제목 + 회색 부제(+ `>`) | 그리핀 시트 | `list_item`의 `leading` = `nodes.icon_badge` · 줄 `nodes.icon_item`(있는 노드만, 모든 렌더러) | `IconBadge` |
| 큰 둥근 타일 | 원형 아이콘 면 + 글, `surface` 면 모서리 20dp | 그리핀 [+] 시트(사진·파일) | — (앱이 그림) | `IconTile` |
| 원형 아이콘 버튼 | 기본 · 떠 있음(테두리 + 그림자, '맨 아래로') | 카드 입력창 [+]·마이크·보내기·중지 · `stick_bottom` 화면 | (화면 `stick_bottom` · `composer`) | `RoundIconButton` |
| 마크다운 표 | 머리 칸 굵게 · 줄마다 `line` 선 · `line` 테두리 · 넉넉한 칸 여백(rich) | 그리핀 답 | `markdown.blocks(rich=True)`가 `column`·`row`·`divider`로 | (SDUI 노드 그대로) |
| 확인 대화상자 | — | 위험 동작 | 명령 `call.confirm` | (Material 그대로) |
| 대화상자 — 목록 변형 | 구성원 대화상자와 같은 면(`surface_raised`)·모서리 28dp · Material 기본 `scrim`이 홈·탭 바를 덮음 · 좌우 화면 끝에서 24dp(360dp 폰 폭 312dp, 데스크톱 최대 400dp 가운데) · 안쪽 24dp(아래 12dp) · 제목 22sp 굵게(600) `text` · 부제 13sp `text_muted` · 항목(최대 3개) = 1줄째 15sp `text`(줄바꿈) + 2줄째 12sp `text_muted`, 사이 1dp `line`, 위아래 10dp · 넘치면 "그 밖에 N개 더 — …" 13sp `text_muted` · 버튼 오른쪽 정렬 간격 8dp(글자 버튼 + 채운 버튼) · 화면 높이를 넘으면 목록만 스크롤, 버튼은 늘 보임(LEADER-1160 안 A) | 업데이트 뒤 첫 실행 "업데이트했어요"(LEADER-1159 — Android·데스크톱) | — (데이터 `GET /api/app/<플랫폼>/notes?after=&upto=`) | `update/ReleaseNotesDialog.kt` · 언제 뜨나 `core/update/ReleaseNotes.kt` `ReleaseNotesNotice` |
| 공유 | 기기 공유 시트(Android 공유 시트 · iOS `UIActivityViewController`) · 공유 시트가 없는 데스크톱·웹은 링크 복사 + 스낵바 "링크를 복사했어요"(렌더러 33) | 브리핑 카드 아랫줄 · 기사 상세 앱 바 | 명령 `share`(url, title) — 32 이하 앱에는 화면이 `copy`를 보낸다 | `sdui/Share.kt` `rememberSharer`(expect/actual) |
| 보였음 알림 `seen` | 공통 속성(글). 노드 높이의 절반 넘게 1초 넘게 보이면 화면에 모아 두었다가, 화면을 떠날 때(다른 화면·탭·배경) 그 화면 액션 `seen` {ids}로 한 번 보낸다. 보는 중에는 보내지 않는다(서버가 그 자리에서 순서를 바꾸지 않게) · 같은 화면이 스택에 있는 동안 같은 노드는 한 번(렌더러 33, 모르는 앱은 무시) | 브리핑 피드 카드(지나침 — 눌러 읽은 카드는 서버가 세지 않음) | 노드 속성 `seen` | `sdui/Seen.kt` `seenFor` · `ServerScreenViewModel.flushSeen` |
| 토스트 | 기본·실행 취소 | 액션 결과 | 명령 `toast` | `UndoSnackbar` |
| 드롭다운 메뉴 | — | 그리핀 대화·목록 우클릭 | — | `MoonletDropdownMenu` |
| 노바 문양 `NovaGlyph` | 24dp · Amazon Nova 로고 그대로(LEADER-919 — LobeHub `@lobehub/icons-static-svg` `icons/nova-color.svg`의 패스·색) · 그라데이션 하나(오른아래 `#FF6200` → 0.399 `#E433FF` → 0.96 `#6842FF` 왼위, `NovaGradientStops`) · **테마로 물들이지 않음**(라이트·다크 같은 색, `Image`로 그린다) · 빛·반짝임 없음(UP-271 E0) · 앱 바 바탕 넷(라이트·다크 × 맨 위·스크롤됨)에서 로고 끝 색 3:1 이상(`NovaTest`) | 노바 버튼 · 노바 대화 앱 바 제목 앞(`ScreenScaffold(titleIcon=)`, 서버 데이터 `glyph: "nova"`) | — (서버 `glyph` 이름만) | `components/Nova.kt` `NovaGlyph`·`NovaMark` |
| 노바 버튼 `NovaButton(menu, onOpen)` | 앱 바 아이콘 버튼(문양 24dp · 누름 48dp, 다른 앱 바 아이콘과 같은 상태 표현) · contentDescription "노바에게 묻기" · 누르면 늘 그 메뉴의 노바 새 대화(`chat/new?scope=nova&target=<메뉴 키>`) · 노출 토글 없음 — 메뉴가 자기 앱 바 [⋮] 바로 왼쪽에 직접 넣는다(UP-255) | 그리핀 홈(`admin.cc`) · 브리핑 홈(SDUI `icon_button(glyph="nova")`) | `icon_button(…, glyph="nova")`(렌더러 34 — 문양을 물들이지 않고 그린다, `color` 무시. 33 이하 앱에는 서버가 버튼을 뺀다) | `components/Nova.kt` `NovaButton` · SDUI `UiNode` `icon_button` |
| 경로 표시줄 `PathBar` | `기기 이름 › … › 지금 폴더` 한 줄 · 경로 구분자(`/`·`\`)로 자름 · 가로로 밀림(처음엔 끝이 보임) · 지금 폴더 굵게 `text`, 앞 조각 `text_muted` · 앞 조각을 누르면 그 폴더로 · 위 고정이 아니라 본문 첫 줄(함께 스크롤, UP-252) | 파일 폴더 화면 | — (SDUI 노드 없음, 쓰는 화면이 생기면 더함) | `components/FileParts.kt` `PathBar` |
| 파일 열 머리 `FileColumns` | 넓은 창 목록 위 [이름 · 수정일(120dp) · 크기(80dp)] · 누르면 그 열로 정렬, 다시 누르면 뒤집기 · 고른 열 굵게 + `accent` ▲(오름)/▼(내림) | 파일 폴더 화면(데스크톱 넓은 창) | — | `FileColumns` · 줄 끝 폭 `FileColumnDate`·`FileColumnSize` |
| 파일 타일 `FileTile` | 104dp 정사각 `surface` 면(모서리 12dp, `line` 1dp 테두리) 안 썸네일/종류 아이콘 + 이름 12sp 두 줄 말줄임 · 고르면 `accent` 2dp 테두리 + 오른쪽 위 `accent_fill` 원 체크 · 360dp에서 3열 | 파일 격자 보기 | — | `FileTile` |
| 전송 띠 `TransferDock` | 탭 바 위에 떠 있는 둥근 `surface_raised` 띠 "⬆ 올리는 중 2/5 · 38%" + 아래 얇은 진행 막대 · 누르면 전송 시트(파일마다 이름·진행 막대·"맥미니까지 100% → 기기까지 40%", 실패 줄은 눌러 이어 올리기, [모두 취소]) · 다 끝나면 "✓ N개 올렸어요" 3초 · 다크에서 띠와 탭 바(`nav`)·카드(`surface`)는 명도 차 ΔL* 5 이상(`FilesSnapshotTest` 스냅샷으로 잼) | 파일 화면 | — | `TransferDock` · 시트 줄 `files/FilesScreens.kt` `TransferRow` |
| 선택 모드 앱 바 | 길게 누르기(데스크톱 ⌘/Ctrl·Shift 클릭)로 들어감 · 앱 바가 [✕ · "N개 선택" · 동작 아이콘 · ⋮]로 바뀜(위 고정은 앱 바 하나) · 고른 줄은 바탕 `accent_soft` + 앞 아이콘 자리에 `accent_fill` 원 체크(바탕만으론 3:1이 안 남) | 파일 폴더 화면 | — | `SelectionScaffold` |

### 층 나누기(바탕 · 카드 · 바) — moonlet #181, 집주인 결정 UP-166
선 대신 바탕/카드 명암과 '띄움'으로 층을 나눈다.

- **바탕**: 카드·묶음(`surface` 면)을 쓰는 화면(홈·전체·tf)은 화면 `bg: "bg_grouped"`(회색 바탕). 목록만 있는 화면(체크리스트·알림 등)은 `bg`(흰 바탕) 그대로다.
- **카드**(`card` filled): 테두리·그림자 없는 `surface` 면, 모서리 20dp. 흰 바탕 화면(라이트)에서는 카드 면과 바탕이 같아 예전처럼 1dp `line` 테두리 + 옅은 그림자를 둔다.
- **앱 바**: 늘 92% 반투명. 맨 위에서는 화면 바탕색, 제목 굵게. 본문이 스크롤되면 92% `surface` 면 + 아래 1dp `line`(높이는 그대로).
- **맨 아래 입력창**(렌더러 8 `composer`): 그리핀 카드(`style: "card"`)와 보통 입력창(알약) 모두 제 면을 가진 채 대화 위에 떠 있고, 칸 전체를 덮는 면·구분선이 없다(LEADER-597, 예전 #242의 면 + 선은 뺐다).
- **아래 떠 있는 요소 뒤 fade**(LEADER-862, UX-216, `BottomFade`): 탭 바·떠 있는 버튼·거르기 칸·입력창(그 위 대기 말풍선·dock·다시 연결 띠 포함) 중 하나라도 보이면,
  그중 가장 높은 것의 위 끝(stackTop)을 기준으로 화면(칸) 폭 전체에 한 겹 깐다 — stackTop − 16dp까지는 본문 그대로, 거기서 40dp 동안 화면 바탕색 0 → 100%, stackTop + 24dp 아래는 바탕색.
  색은 그 화면의 바탕(`screen.bg`, 없으면 `bg`). 본문 위·떠 있는 요소와 스낵바 아래에 그리고, 누름은 가로채지 않는다. 떠 있는 것이 없거나 탭 바가 스크롤로 다 숨으면 없다(스낵바만으로는 깔지 않는다).
  목록 아래 여백은 stackTop + 16dp 이상 — 맨 끝까지 내리면 마지막 줄이 옅어지지 않는다.
- **하단 탭 바(폰)**: 화면 끝에서 좌우 16·아래 12dp 떨어져 떠 있는 알약(높이 64dp). 라이트는 `surface_raised` + 그림자, 다크는 `surface_raised` + 1dp `line` 테두리.
  본문은 탭 바 뒤까지 이어지고, 스크롤 목록 끝·떠 있는 버튼은 탭 바 높이(64 + 12dp + 시스템 내비)만큼 위로 올린다(`LocalBottomBarInset`).
  탭 바가 스크롤로 숨으면 떠 있는 버튼·거르기 버튼도 같이 내려가 내비게이션 바 위 16dp에서 멈춘다(스낵바·입력창과 같다, LEADER-778).
  스낵바는 보이는 탭 바·입력창·떠 있는 버튼(거르기 칸·전송 띠 포함) 중 가장 높은 것의 위 끝 + 8dp에 뜬다 — 떠 있는 버튼을 가리지 않는다(UX-447).
- **띄운 면의 높이(다크)**(LEADER-802): 테마 `surfaceTint` = `text`(라이트는 끔). 잠깐 열리는 면은 높이로 밝힌다 — 드롭다운 3dp, 스낵바·툴팁 6dp — 그리고 `floatingEdge` 테두리. 새 메뉴는 `MoonletDropdownMenu`. 바텀시트는 면 0dp(= `surface`), 안 카드·타일 3dp, 안 원형 아이콘 면 `line_strong`을 색으로 칠한다(`SheetFrame`, LEADER-850·857). 라이트는 Material 기본(그림자).
  다크 밝기 순서: `bg`(#0B0F14) < 카드 `surface` = 시트 면 < 입력창·대화상자 `surface_raised` < 시트 안 카드·메뉴(3dp) < 스낵바·툴팁(6dp). 시트 안 아이콘 면 `line_strong`은 작은 그림 요소다. 6dp 면 위에는 `text_muted`를 쓰지 않는다(4.45:1).
  **다크 겹친 면은 한 단계마다 ΔL* 5 이상**(CIE 명도 차, ContrastTest `darkLayersDifferByLStar`, LEADER-857 — 시트 1dp/카드 3dp가 ΔL* 2.8로 구분이 안 됐다).
  tint만으로 올리면 3dp 위 글자색이 4.5를 못 넘는다(8dp에서 `accent` 4.04) — 단계를 더 벌릴 땐 아래 면을 내린다.
- **edge-to-edge — 내용은 화면 끝까지, 조작 요소만 띄운다**(DV-494, 집주인 지시 LEADER-524): 스크롤되는 내용은 상태 표시줄·앱 바 뒤와
  탭 바·입력창·내비게이션 바(제스처 바) 뒤까지 그린다. 시스템 바·앱 바가 가리는 높이(inset)는 본문 바깥 padding으로 먹지 않는다.
  그 높이는 스크롤 목록의 안쪽 여백(`ScreenContentPadding` — `LocalTopBarInset`·`LocalBottomBarInset`)과 조작 요소(앱 바 글·버튼, 탭 바, 입력창, 떠 있는 버튼) 자리에만 쓴다.
  이 일은 화면 틀(`Shell.kt` `PhoneFrame`) 한 곳이 한다. 새 화면은 스크롤 목록에 `ScreenContentPadding`을 주면 끝이다.
  스크롤되지 않는 고정 줄(오류 줄·업데이트 안내)만 앱 바 아래에 두고, 그 아래 목록은 앱 바 몫을 다시 띄우지 않는다.
  앱 바가 스크롤로 다 숨으면 상태 표시줄 자리에만 92% 바탕 가림막을 깐다. 시험: `EdgeToEdgeTest`(빨간 줄을 스크롤해 시스템 바 자리에 내용이 보이는지 픽셀로 본다).
  화면 전체를 덮는 창(읽기·만화·사진 크게 보기·폴더 고르기)도 바탕은 끝까지 칠하고 내용은 시스템 바 안쪽에 둔다. 아이콘 색은 그 자리에 칠한 색으로 정한다(`FullScreenDialog`·`SystemBarColors`, issue #1202).
- 카드/바탕(1.07~1.10)·탭 바/바탕(다크 1.24)의 색 대비는 3:1보다 낮다. 층을 색이 아니라 띄움과 모양으로 나누는 방식이라서다(`ContrastTest`에서 뺌).

### 배치 규칙
- 위험 동작(`danger`)은 채운 버튼으로 쓰지 않고(테두리 버튼), 화면 맨 위에 두지 않는다.
- 조건부 버튼은 늘 같은 자리에 나온다. 조건이 안 맞으면 흐리게(`enabled: false`) 두고, 권한이 없을 때만 숨긴다.
- 누르면 로딩은 누른 자리에서 돈다(LEADER-502): 버튼은 글자 앞, 아이콘 버튼·입력창 보내기는 아이콘 자리, click 있는 줄·카드·목록 줄은 흐리게 덮고 가운데.
  처리 중이거나 막 누른 직후(0.5초)에 다시 누르면 무시한다. 앱이 공용으로 하므로(`sdui/Press.kt`·`MoonletButton`) 서버 화면은 따로 할 일이 없다.
  위쪽 로딩은 화면을 처음 불러올 때·새로고침·시트 안 버튼(누르면 시트가 닫혀 누른 자리가 없음)·확인 창 뒤 실행에만 남는다.
- 누르는 면은 `clip(모양)`을 `clickable`보다 먼저, 카드·Surface는 `onClick` 인자로(리플·hover가 모양을 따르게, moonlet #813). 소스 검사 시험(`RippleShapeSourceTest`)이 지킨다.
- 고른 상태(칩·하단 탭)는 파랑이 아니라 먹색 반전·채운 아이콘으로 보인다. 파랑(`accent`)은 주 버튼과 링크에만 쓴다(UP-165).
- Row 안 `height: fill` = 그 줄 높이(렌더러 29 — 줄을 가장 높은 자식 글에 맞춰 잰다). 세로선처럼 옆 글 높이만큼 늘어나야 하는 것에 쓴다.

### 화면 이동 규칙 — 집주인 지시 LEADER-594
"화면 안 링크는 지금 탭 스택에 쌓고, 탭을 바꾸는 것은 하단 탭(사이드바)과 메뉴 줄뿐이다." 뒤로(시스템 뒤로·앱 바 ←)는 늘 링크를 누른 그 화면으로 돌아온다.

| 누른 것 | 명령 | 어디에 열리나 | 하단 탭 |
|---|---|---|---|
| 같은 메뉴의 하위 화면 | `navigate` | 지금 탭 스택에 쌓음 | 그대로 |
| 다른 메뉴의 화면(그리핀 → tf 티켓, tf 티켓 → 그리핀 대화) | `open_menu` + `route` | 지금 탭 스택에 쌓음(렌더러 20) | 그대로 |
| 글 안 앱 링크 `moonlet://griffin/12`·`moonlet://tf/moonlet.LEADER-646`(아래 "앱 안 링크 주소") | `open_url` | 지금 탭 스택에 쌓음(렌더러 20) | 그대로 |
| 메뉴 줄(홈 카드·'전체' 목록·메뉴 첫 화면으로 가기) | `open_menu`(`route` 없음) | 그 메뉴 탭의 지금 화면 | 그 메뉴로 |
| 하단 탭·사이드바 | — | 그 메뉴 첫 화면(쌓인 하위 화면은 비움, LEADER-575) | 그 메뉴로 |
| 푸시 알림·알림 목록·다른 앱에서 연 `moonlet://` 링크 | `openRequests` | 그 화면이 속한 메뉴 탭 위에 쌓음 | 그 메뉴로 |

- 다른 메뉴의 첫 화면을 지금 스택에 쌓고 싶으면 `open_menu(key, route=key)`처럼 route를 준다. 19 이하 앱에는 route 없이 보낸다(`compat.STACK_RENDERER`).
- 알림은 "지금 탭"이 정해지지 않은 바깥에서 오므로, 그 화면이 속한 메뉴 탭으로 옮겨 그 위에 쌓는다. 뒤로 가면 그 메뉴 첫 화면이다.
- 쌓인 화면마다 스크롤 위치·쓰던 글을 따로 둬서(`UiEntry`) 돌아오면 그대로다. 시험: `LinkStackTest`(그리핀 → tf 티켓 → 뒤로), `TabRootTest`(탭 누르면 첫 화면).

### 앱 안 링크 주소 (LEADER-661)
화면 하나에 주소 하나, 서버 메뉴 이름(`admin.cc`)·한 글자 키를 드러내지 않는 경로형이다. 표는 서버 `ui/links.py`와 앱 `ScreenLink.parse` 두 곳에 같다.

| 화면 | 주소 | 옛 주소(계속 열림) | 글 안 맨 주소로 보이는 이름 |
|---|---|---|---|
| 그리핀 대화 | `moonlet://griffin/12` | `moonlet://admin.cc/session?s=12` | 그리핀 대화 #12 |
| tf 티켓 | `moonlet://tf/moonlet.LEADER-646` | `moonlet://tf/ticket?node=moonlet:/&t=LEADER-646` | moonlet.LEADER-646 |
| tf 티켓(접두어 없는 번호) | `moonlet://tf/LEADER-646` — 그리핀이 잇는 tf(`cc_tf_node`) | — | LEADER-646 |

- 티켓 접두어 `<인스턴스>.`은 tf 티켓 번호 제안(taskforce-engine#326)과 같은 꼴. 서버가 접두어로 노드를 고르고 떼어 tf를 부른다.
- 새 주소를 모르는 옛 앱은 경로를 그대로 route로 보낸다(`griffin/12`). 서버 `routers/ui.py`가 화면·액션 요청 모두 `links.resolve`로 풀어 같은 화면을 준다.
  옛 앱이 **다른 앱에서** 새 주소를 받으면 메뉴를 못 찾아 열리지 않는다 — 앱을 업데이트하면 열린다.
- 그 밖의 화면은 옛 꼴 `moonlet://<route>?<k>=<v>`로 연다(`scripts/android-shot.sh`가 쓴다). 새로 사람에게 보일 주소가 생기면 이 표에 더한다.

## 새 컴포넌트 추가 순서
1. 이 문서의 컴포넌트 표에 행을 더한다.
2. 토큰이 필요하면 앱 `theme/`에 더한다(이 문서 토큰 표도).
3. 앱 `components/`에 컴포넌트를 만든다(토큰만 쓰고, 색·dp가 아니라 `tone`·`variant`·`size` 이름을 받는다).
4. SDUI가 쓸 거면 `UiNode.kt`·`nodes.py`(`NODE_TYPES`)·`compat.py`에 노드를 더하고 렌더러 버전(`UI_RENDERER_VERSION`)을 올린다.
