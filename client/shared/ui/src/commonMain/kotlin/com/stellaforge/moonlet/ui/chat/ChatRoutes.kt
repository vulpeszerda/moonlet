package com.stellaforge.moonlet.ui.chat

import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen

/**
 * 공통 대화 경로의 새 이름(LEADER-936 1단계) → 지금 서버가 쓰는 이름. 그리핀·tf 모듈 대화·노바가 같은 대화 화면을 쓰는데 경로 이름은 그리핀(`admin.cc/…`)에
 * 묶여 있어, 새 이름 `chat/…`도 같은 화면으로 받는다. 옛 이름은 그대로 받는다(이미 깔린 앱·이미 온 알림·딥링크 `moonlet://griffin/<번호>`).
 * 서버는 렌더러 31 이상 앱에만 새 이름을 보낸다(2단계, UI_RENDERER_VERSION). 앱이 서버에 다시 물을 때는 받은 이름 그대로 싣는다.
 * 그리핀만 쓰는 화면(레포 목록 `admin.cc/repo`·레포 관리 `admin.cc/repos`·예약 `admin.cc/schedule*`)은 새 이름이 없다 — 그리핀 플러그인 것.
 */
internal val CHAT_ROUTE_ALIASES: Map<String, String> = mapOf(
    "chat" to CHAT_LIST_ROUTE,
    "chat/archive" to CHAT_ARCHIVE_ROUTE,
    "chat/new" to CHAT_NEW_ROUTE,
    "chat/session" to CHAT_SESSION_ROUTE,
    "chat/session/tickets" to "admin.cc/session/tickets",
    "chat/rename" to "admin.cc/rename",
    "chat/close" to "admin.cc/close",
    "chat/menu" to "admin.cc/menu",
    "chat/options" to "admin.cc/options",
    "chat/models" to CHAT_MODELS_ROUTE,
)

/** 경로를 앱 안에서 비교할 이름으로 — 새 이름([CHAT_ROUTE_ALIASES])이면 그 옛 이름, 아니면 그대로. */
internal fun chatRoute(route: String): String = CHAT_ROUTE_ALIASES[route] ?: route

/** 대화 메뉴 스택(그리핀·tf)에서 앱이 직접(네이티브로) 그리는 대화 화면 종류(DV-804). 상태 만들기는 [screen]([ChatScreens], #582). */
internal sealed interface ChatNative : NativeKind {
    override fun create(host: NativeHost): NativeScreen = screen(host)

    /** 대화(LEADER-704). */
    data class Session(val sid: Int) : ChatNative

    /** 레포·세션 목록·보관함 — 목록 데이터를 물을 params(LEADER-724 4). */
    data class Listing(val params: Map<String, String>) : ChatNative

    /** 새 세션·새 대화. */
    data object New : ChatNative

    /** 작은 화면([CHAT_PAGE_ROUTES] — 제목 바꾸기·보관·레포 관리·메뉴·옵션·모델·예약·tf 지시). */
    data object Page : ChatNative
}

/**
 * 그리핀 메뉴 스택은 native다(LEADER-743) — 그 스택의 그리핀 route는 모두 네이티브로 그린다(DV-804). 이 앱이 모르는 route(서버에 새로 생긴 화면)나
 * 필요한 값이 빠진 옛 링크는 null — SDUI로 그린다. 옛 앱은 같은 route를 SDUI로 받는다.
 */
internal fun chatNative(route: String, params: Map<String, String>): ChatNative? = when (chatRoute(route)) {
    CHAT_SESSION_ROUTE -> params["s"]?.toIntOrNull()?.let { ChatNative.Session(it) }
    CHAT_NEW_ROUTE -> ChatNative.New
    in CHAT_PAGE_ROUTES -> ChatNative.Page
    else -> chatListParams(route, params)?.let { ChatNative.Listing(it) }
}
