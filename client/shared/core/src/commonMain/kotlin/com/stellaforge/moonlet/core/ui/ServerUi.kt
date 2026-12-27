package com.stellaforge.moonlet.core.ui

import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/**
 * 서버 정의 화면(SDUI)의 렌더러 버전. 서버는 X-Moonlet-UI 헤더로 이 값을 받아 구버전 앱에 다른 화면을 줄 수 있다.
 * 렌더러에 노드 타입·명령을 추가하면 올린다.
 * 2: image_picker 노드, image·open_url의 "/"로 시작하는 주소를 서버 주소 기준으로 연다.
 * 3: 디자인 시스템(docs/design-system.md) — 새 색 이름(Theme.kt MoonletColors)·간격·모서리·아이콘 크기 이름,
 *    노드 status·count·avatar·section·empty_state, 화면 fab, toast action, checkbox shape circle,
 *    chips style segmented, list_item size large, card variant tinted, danger 버튼은 테두리.
 * 4: video 노드(미디어 스튜디오 영상, 설계 AR-20). Android는 앱 안에서 재생, 다른 기기는 fallback(포스터 → 브라우저).
 *    서버 compat.RENDERER는 3 그대로다 — video는 fallback을 실어 와 렌더러 3 앱도 그린다.
 * 5: copy 명령(글을 클립보드에 넣고 안내, moonlet #145). 서버는 4 이하 앱에 복사 버튼을 그리지 않는다.
 * 6: 화면 title_click(제목을 누르면 할 명령, moonlet #163). 옛 앱은 모르는 칸을 무시한다.
 * 7: 노드 long_click(길게 누르면 할 명령, moonlet #166). 옛 앱은 모르는 칸을 무시하고 click만 한다.
 * 8: 화면 composer(맨 아래 고정 입력창)·stick_bottom(새 내용이 오면 맨 아래로 따라감, 설계 AR-30 11.2).
 *    서버는 7 이하 앱에 composer를 본문 맨 위 카드로 낮춰 보낸다(ui/compat.py).
 * 9: image_picker accept="any"(사진뿐 아니라 일반 파일) · composer attach(입력창 왼쪽 파일 붙이기, 설계 AR-30 P3).
 *    서버는 8 이하 앱에 composer의 attach를 빼고 보낸다(ui/compat.py).
 * 10: 화면 subtitle(상단 바 제목 아래 한 줄) · text font="mono"(고정폭) · text links(글 안 링크를 색으로, 누르면 연다).
 *     (composer 화면의 상단 바 고정(DV-404)은 DV-439에서 없앴다 — 다른 화면처럼 스크롤로 숨는다.) 옛 앱은 모르는 칸을 무시한다.
 * 11: text runs(글자 꾸밈 조각 — 굵게·기울임·인라인 코드·링크). composer가 있는 화면은 폰 하단 탭 바를 숨긴다(DV-411).
 *     서버는 10 이하 앱에 지금처럼 기호를 걷은 글을 보낸다.
 * 12: open_menu에 route·params(다른 메뉴의 그 화면까지 연다 — 그리핀 ↔ tf 티켓, 설계 AR-32). 옛 앱은 route를 무시하고
 *     메뉴 첫 화면을 연다. 앱 안 링크 `moonlet://<route>?…`(DV-437)도 이 버전부터 서버가 믿고 보낸다.
 *     같은 12에 명령 sheet(바텀시트) · 노드 disclosure(접힌 한 줄) · status style="working"(움직이는 점) · composer style="card"(두 줄 카드:
 *     [+] 바텀시트 = 사진·파일 타일 + menu, tools 칩, stop) · image_picker upload(고르는 즉시 한 파일씩 액션으로 맡기고 결과 명령
 *     attached로 id를 받는다). 그리핀(DV-432). 서버는 11 이하 앱에 이것들을 쓰지 않는다.
 * 13: list_item swipe(왼쪽으로 끝까지 밀면 명령 실행, 마우스는 우클릭 메뉴 — 그리핀 세션 밀어 보관, DV-484).
 *     옛 앱은 칸을 무시하고, 서버는 같은 일을 ⋮ 메뉴에도 둔다.
 * 14: composer autofocus(화면을 열면 입력 칸에 한 번 포커스·키보드 — 그리핀 새 세션, AR-40). 옛 앱은 칸을 무시한다.
 * 15: 화면 search(왼쪽 아래 돋보기 → 거르기 칸, 노드 filter 글로 앱 안에서 거름 — 그리핀 세션 목록, DV-570).
 *     옛 앱은 search·filter 칸을 무시한다(거르기 버튼만 없다).
 * 16: search action(입력을 멈추면 그 액션을 args {q}로 불러 서버만 아는 글로도 찾음) · 노드 search_key · 명령 search_hits
 *     (그리핀 세션 목록이 대화 내용까지 찾음, DV-577). 15 앱은 action을 무시하고 filter로만 거른다.
 * 17: progress circular size(아이콘 크기 토큰 s·m·l·xl, 얇은 선 — 아이콘 자리에 두는 작은 스피너, 그리핀 세션 목록 '진행 중' LEADER-586).
 *     옛 앱은 size를 무시해 큰 고리가 되므로, 서버는 16 이하 앱에 정지 아이콘을 보낸다.
 * 18: 화면 dock(composer 바로 위 고정 칸 — 대화와 함께 스크롤되지 않음) · disclosure head(제목 글 대신 그릴 노드)·scroll
 *     (펼친 내용이 받은 높이를 넘으면 그 안에서 스크롤). 그리핀 tf 진행 띠(LEADER-587). 서버는 17 이하 앱에 띠를 본문 끝에 넣는다.
 * 19: disclosure remember(사람이 접고 펼친 상태를 기기에 기억) · dock을 입력창 위에 떠 있는 버블로 그림(대화가 뒤로 흐름, LEADER-590).
 *     18 앱은 remember를 무시하고 dock을 고정 칸으로 그린다 — 서버가 낮출 것은 없다.
 * 20: 화면 안 링크(route가 있는 open_menu · moonlet:// 링크)를 다른 메뉴의 화면이어도 지금 탭 스택에 쌓는다(뒤로 가면 돌아옴, LEADER-594).
 *     그래서 서버는 이 버전부터 메뉴 첫 화면도 route로 보내 쌓게 한다(그리핀 'tf에서 모두 보기'). 19 앱은 지금처럼 그 메뉴 탭으로 옮긴다.
 * 21: 부분 갱신(설계 AR-41, Delta.kt) — 본문 줄을 노드 key로 그리고, 같은 화면을 다시 받을 때 가진 노드를 have로 보내 서버의 same을
 *     가진 노드로 채운다(기기 뼈대는 채운 뒤에 저장). 노드 load_more(그 줄이 보이면 params를 덮어 같은 화면 안에서 이어 받기).
 *     20 이하 앱은 have를 보내지 않아 전체를 받고, load_more는 fallback(이전 보기 버튼)을 그린다.
 * 22: list_item leading_style="mark"(앞 칸을 좁은 표시 칸으로 — 작은 점·스피너를 제목 첫 줄 가운데에, leading이 없어도 칸을 비움.
 *     그리핀 세션 목록 상태 표시, LEADER-629). 21 이하 앱은 칸을 무시하므로 서버가 지금의 원 틀 아이콘을 보낸다.
 * 23: 화면 pin(방금 보낸 내 말 줄의 key — 보낸 뒤 그 줄을 맨 위에 붙이고 답을 아래로 채움, 따라가지 않음. 그리핀, LEADER-643).
 *     옛 앱은 칸을 무시하고 지금처럼 맨 아래를 따라간다 — 서버가 낮출 것은 없다.
 * 24: icon pulse(알파가 1.2초마다 진하게 → 옅게 → 진하게 깜빡임 — 그리핀 세션 목록 '진행 중' 점, LEADER-645).
 *     23 이하 앱은 칸을 무시해 가만히 있는 점이 되므로, 서버가 지금의 스피너를 보낸다.
 * 25: 화면 queue(입력창·dock 바로 위에 테두리 없이 그릴 노드 — 답하는 중에 보낸 대기 말풍선과 [지금 보내기], 그리핀 LEADER-656).
 *     24 이하 앱에는 서버가 같은 노드를 dock 버블에 넣는다.
 * 26: 화면 max_width(dp — 본문 줄을 이 폭까지만 쓰고 넓은 칸에서는 가운데에. 폼 화면이 데스크톱에서 칸 끝까지 늘어나지 않게, LEADER-701).
 *     옛 앱은 칸을 무시하고 지금처럼 칸 폭을 다 쓴다 — 서버가 낮출 것은 없다.
 * 27: tf 메뉴 스택에서 그리핀 화면(목록·새 대화·대화 — admin.cc*)을 앱 화면으로 그린다(#571 3단계 — tf 모듈 대화). 서버는 이 버전부터
 *     모듈 화면 ⋮ "이 모듈과 대화하기"로 그 모듈의 대화 목록·새 대화를 연다. 26 이하 앱은 옛 tf/module/chat(업데이트 안내)으로 간다.
 * 28: 'AI 사용량'(admin.usage) 메뉴 스택에서 Claude 로그인(admin.usage/claude)을 앱 화면으로 그린다(UP-262). 앱은 이 버전을 /me·로그인에도
 *     실어 보내고, 서버는 이 버전부터 메뉴 목록에서 'Claude'(admin.claude)를 뺀다. 27 이하 앱은 'Claude' 메뉴로 로그인한다.
 * 29: row 안 자식의 height "fill" = 그 줄 높이(줄을 IntrinsicSize.Min으로 재서 스크롤 목록 안에서도 0dp가 되지 않음 — tf 티켓 상세
 *     상태 카드의 하위 티켓 사슬 세로선, LEADER-902). 28 이하 앱은 선만 안 보이고 점·"↓ 이걸 기다려요" 글은 그대로라 서버가 낮출 것은 없다.
 * 30: composer style="answer"(답하기 입력창 — label·question·choices 칩·[+] 그림·동영상·X dismiss, tf 결정 화면, LEADER-920 안 B).
 *     서버는 이 버전부터 tf 결정 화면의 본문 안 답하기 카드를 없애고 이 입력창을 쓴다. 29 이하 앱은 지금의 카드 그대로.
 * 31: 공통 대화 경로 새 이름 `chat/…`(chat·chat/archive·chat/new·chat/session·chat/session/tickets·chat/rename·chat/close·chat/menu·
 *     chat/options·chat/models)을 옛 `admin.cc/…`와 같은 앱 화면으로 받는다(LEADER-936 1단계, ui/chat ChatRoutes.kt CHAT_ROUTE_ALIASES).
 *     서버는 이 버전부터 노바·tf 모듈 대화에 새 이름을 보낼 수 있다. 30 이하 앱에는 옛 이름을 보낸다.
 * 32: 네이티브 '파일' 화면(files, AR-51 — ui/files). 서버는 이 버전부터 메뉴 목록에 '파일'을 싣는다(views.shown_keys).
 * 33: 브리핑 기사 상세 앱 화면(news/article — 웹뷰 + 노바 바텀시트, LEADER-987 ② · UX-273, ui/news) · 공통 속성 seen(1초 넘게 보인 노드를
 *     모아 화면을 떠날 때 그 화면 액션 seen {ids}로 한 번) · 명령 share(기기 공유 시트, 없으면 링크 복사 + 알림). 서버는 이 버전부터
 *     브리핑 카드를 상세로 보내고 공유 자리를 share로 둔다. 32 이하 앱은 브라우저 + 읽음, 링크 복사 그대로.
 * 34: icon_button glyph(앱이 아는 문양 이름 — "nova"면 노바 문양을 물들이지 않고 24dp로, color 무시. 모르는 이름이면 path) ·
 *     브리핑 메뉴 스택이 대화 화면(chat/new 등)을 앱 화면으로 연다(LEADER-987 ③ PR-5, UX-274). 서버는 이 버전부터 브리핑 홈 앱 바에
 *     [노바](glyph="nova")를 싣는다. 33 이하 앱에는 버튼을 보내지 않는다.
 * 35: 대화 답 안 UI 블록(```moonlet-ui, UX-286 — 집주인 결정 UP-292·293). 네이티브 대화 DocView가 블록 ui(node)·ui_wait를 그린다.
 *     서버는 이 버전부터 SDUI 화면(tf 티켓 본문·결과·스레드)에 검사한 노드를 싣고, 34 이하 앱에는 대체 글을 보낸다(compat.CHAT_UI_RENDERER).
 * 36: count label(숫자 대신 글자 — 브리핑 새 기사 "N", 집주인 지시 LEADER-1033 · 결정 UP-299 A) · 기사 상세 값의 상대 주소 url(서버의
 *     번역 읽기 화면 `/api/…`)과 original_url(원문, ⋮ "원문 보기"). 서버는 이 버전부터 '전체' 화면 브리핑 줄에 "N"을, 해외 기사에 번역본
 *     주소를 싣는다(compat.NEW_MARK_RENDERER). 35 이하 앱에는 둘 다 보내지 않는다.
 * 37: 네이티브 '서재' 화면(library — 텍스트·만화 뷰어, LEADER-1054·UX-304). 서버는 이 버전부터 메뉴 목록에 '서재'를 싣는다
 *     (compat.LIBRARY_RENDERER). 36 이하 앱에는 보내지 않는다(그릴 화면이 없다).
 * 38: 명령 stock_key(enroll·sign — Android가 지문 뒤의 열쇠로 주식 주문 하나에 서명, AR-57). 서버 액션의 결과로 왔고 그 화면 route가
 *     stock·stock/…일 때만 실행한다. 서버는 37 이하 앱과 Android가 아닌 앱에 보내지 않는다.
 * 39: 노드 chart(차트 일곱 종류 — 선·영역·막대·누적 막대·가로 막대·원·도넛)·canvas(좌표로 그리는 그림), LEADER-1092·UX-317(결정 UP-322~325).
 *     35~38 앱은 노드의 fallback(대체 글)을 그리고, 34 이하 앱의 대화 블록은 서버가 대체 글로 보낸다 — 서버가 낮출 것은 없다.
 * 40: 기사 상세가 원문 페이지 자리에 번역을 끼운다(액션 article의 segments) · 노바 대화 속 링크를 앱 안에서(u), LEADER-1101·UX-321.
 *     서버는 이 버전부터 segments를 싣는다(compat.SEGMENTS_RENDERER). 39 이하 앱은 지금처럼 url(번역 읽기 화면)을 연다.
 * 41: 화면 차트(chart)의 계열 색 info(파랑 — 주식 내림 선, UP-346 (가)). 서버는 40 이하 앱에 info 선을 chart_1로 보낸다
 *     (compat.INFO_LINE_RENDERER). 대화 안 UI 블록의 차트 색은 그대로다(UP-324).
 * 42: 명령 stock_key sign의 purpose "mandate"(노바 전략 위임장 서명, LEADER-1141·UX-334 2단계). 41 이하 앱은 그 purpose를 거절하므로
 *     서버가 위임장 화면에 지문 단추 대신 "앱을 업데이트해 주세요"를 보인다(compat.MANDATE_RENDERER).
 * 43: 노드 grid(카드 여러 열 — min_column·max_columns, 같은 줄 카드 높이 맞춤), 브리핑 목록 넓은 창(LEADER-1173·UX-351, 결정 UP-357).
 *     서버는 42 이하 앱에 카드를 지금처럼 평평하게 보낸다(compat.GRID_RENDERER — fallback 대신 버전 분기).
 * 44: 노드 month_calendar(한 달 달력 — 요일 줄·날짜 7열·점·범례, LEADER-1354 10번 · UX-430 · 결정 UP-403 모양 B).
 *     서버는 43 이하 앱에 달력 없이 그달 일정을 날짜별 목록으로 보낸다(compat.CALENDAR_RENDERER, ui/screens/stock_schedule.py).
 * 45: open_url web(앱 안에서 열 화면 — 미리보기 웹뷰 preview?id=…, LEADER-1472 · UX 명세 DV-22131 4절). 웹뷰가 있는 기기(Android·iOS·
 *     데스크톱)는 그 앱 화면을 지금 탭 스택에 쌓고, 웹·웹뷰가 없는 기기와 44 이하 앱은 url을 브라우저로 연다 — 서버가 낮출 것은 없다
 *     (compat.PREVIEW_WEB_RENDERER — 목록 안내 첫 문장만 가른다).
 * 46: 앱 화면 novel/read(화를 이어 읽는 뷰어, LEADER-1507). 서버는 45 이하 앱에 '소설' 메뉴를 보이지 않는다(compat.NOVEL_RENDERER).
 */
const val UI_RENDERER_VERSION = 46

/**
 * 서버가 그려 준 화면. 노드·명령은 형식이 계속 늘어나므로 타입으로 고정하지 않고 JSON 그대로 들고 다닌다
 * (모르는 속성·타입이 와도 앱이 깨지지 않게). 형식은 server/moonlet_server/ui/nodes.py 참고.
 */
@Serializable
data class UiScreen(
    val route: String,
    val params: Map<String, String> = emptyMap(),
    val title: String = "",
    /** 상단 바 제목 아래 작은 한 줄(렌더러 10). */
    val subtitle: String? = null,
    val body: List<JsonObject> = emptyList(),
    val actions: List<JsonObject> = emptyList(),
    val topics: List<String> = emptyList(),
    /** 화면 오른쪽 아래에 떠 있는 button 노드(렌더러 3). */
    val fab: JsonObject? = null,
    /** 화면 왼쪽 아래 거르기 `{placeholder, action}`(렌더러 15·16). 노드의 `filter` 글로 앱 안에서, action이 있으면 서버에도 물어 거른다. */
    val search: JsonObject? = null,
    /** 제목(폰은 상단 바)을 누르면 할 명령 — 하나 또는 목록(렌더러 6). */
    @SerialName("title_click") val titleClick: JsonElement? = null,
    /** 화면 바탕 색 이름(예: 카드 화면의 `bg_grouped`, moonlet #181). 없으면 `bg`. */
    val bg: String? = null,
    /** 화면 맨 아래 고정 입력창 `{id, placeholder, send, disabled, hint}`(렌더러 8). 있으면 fab은 쓰지 않는다. */
    val composer: JsonObject? = null,
    /** composer 바로 위에 떠 있는 버블로 그릴 노드 하나(렌더러 18·19, 그리핀 tf 진행 띠). 높이는 화면의 30% + 머리 줄까지. */
    val dock: JsonObject? = null,
    /** dock·composer 바로 위에 면·테두리 없이 그릴 노드 하나(렌더러 25, 그리핀 대기 말풍선 — LEADER-656). 대화는 그 뒤로 흐른다. */
    val queue: JsonObject? = null,
    /** 새 내용이 오면 맨 아래로 따라간다 — 사용자가 위로 올려 보고 있을 때는 그대로(렌더러 8). */
    @SerialName("stick_bottom") val stickBottom: Boolean = false,
    /** stick_bottom 화면을 처음 열 때 맨 아래가 아니라 맨 위부터 보인다(tf 티켓 상세 — 제목·본문부터, LEADER-596). 모르는 앱은 무시하고 맨 아래부터. */
    @SerialName("start_top") val startTop: Boolean = false,
    /** 방금 보낸 내 말 줄의 key(렌더러 23, 그리핀 — LEADER-643). 글을 보낸 뒤 이 값이 바뀌면 그 줄을 맨 위에 붙이고 답을 그 아래로 채운다. */
    val pin: String? = null,
    /** 초. 갱신 알림이 이만큼 없으면 이 화면을 스스로 다시 받는다 — 알림을 놓쳐도 지난 상태에 머물지 않게(그리핀 지금 턴, DV-480). */
    val refresh: Int? = null,
    /** dp. 본문 줄이 쓸 최대 폭 — 넓은 칸에서는 가운데에 선다(렌더러 26, 폼 화면 LEADER-701). 없으면 칸 폭을 다 쓴다(DV-655). */
    @SerialName("max_width") val maxWidth: Int? = null,
)

@Serializable
data class UiActionResult(val effects: List<JsonObject> = emptyList())

@Serializable
internal data class UiScreenRequest(val route: String, val params: Map<String, String>, val have: Map<String, String> = emptyMap())

@Serializable
internal data class UiActionRequest(
    val route: String,
    val params: Map<String, String>,
    val action: String,
    val args: JsonObject,
    val form: Map<String, JsonElement>,
)

class ServerUiRepository(private val api: MoonletApi, private val skeletons: SkeletonCache = SkeletonCache()) {
    // 받는 화면들이 메인 스레드 차례를 얻기 전에 알림이 몰려와도 버리지 않게 넉넉히 둔다.
    // 16개일 때는 몰린 알림 사이에서 그리핀 턴 끝 알림이 밀려 사라질 수 있었다(DV-480). 받는 쪽은 모으기만 해 곧 비운다.
    private val _invalidations = MutableSharedFlow<Set<String>>(extraBufferCapacity = 256, onBufferOverflow = BufferOverflow.DROP_OLDEST)

    /** 서버가 갱신을 알린 주제들. [ALL_TOPICS]면 열린 화면을 모두 다시 불러온다(재연결로 알림을 놓쳤을 수 있을 때). */
    val invalidations: SharedFlow<Set<String>> = _invalidations.asSharedFlow()

    /**
     * 받은 화면마다 모양을 저장해 두고, 다음에 그 화면을 열 때 [skeleton]으로 먼저 그린다.
     * [have]: 지금 보이는 같은 화면(렌더러 21). 그 key 노드를 have로 보내 바뀐 노드만 받고, same을 채운 **뒤** 뼈대를 저장한다
     * (채우기 전에 저장하면 same 줄이 글자 줄로 남는다, AR-15). 가진 것에 없는 key가 오면 have 없이 한 번 더 받는다.
     */
    suspend fun screen(route: String, params: Map<String, String>, have: UiScreen? = null): UiScreen {
        val prev = have?.takeIf { it.route == route }
        val sent = prev?.let(::haveOf).orEmpty()
        val got = api.uiScreen(UiScreenRequest(route, params, sent))
        val full = if (prev == null || sent.isEmpty()) got else fillSame(got, prev) ?: api.uiScreen(UiScreenRequest(route, params))
        return full.also { skeletons.put(it, route) }
    }

    /** [route]에 저장된 뼈대. 처음 여는 화면이면 기본 뼈대. */
    fun skeleton(route: String): List<String> = skeletons.get(route) ?: DEFAULT_SKELETON

    suspend fun action(route: String, params: Map<String, String>, action: String, args: JsonObject, form: Map<String, JsonElement>): UiActionResult =
        api.uiAction(UiActionRequest(route, params, action, args, form))

    /** 앱에서는 MoonletCore(웹소켓 ui 프레임·재연결)만 부른다. 공개인 것은 화면 시험이 알림을 넣으려고(DV-480). */
    fun invalidate(topics: Set<String>) {
        _invalidations.tryEmit(topics)
    }

    companion object {
        const val ALL_TOPICS = "*"
    }
}
