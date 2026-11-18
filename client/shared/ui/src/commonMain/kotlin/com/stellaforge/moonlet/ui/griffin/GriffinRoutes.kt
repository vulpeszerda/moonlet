package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen

/** 그리핀 메뉴 스택에서 앱이 직접(네이티브로) 그리는 그리핀 화면 종류(DV-804). 상태 만들기는 [screen]([GriffinScreens], #582). */
internal sealed interface GriffinNative : NativeKind {
    override fun create(host: NativeHost): NativeScreen = screen(host)

    /** 대화(LEADER-704). */
    data class Session(val sid: Int) : GriffinNative

    /** 레포·세션 목록·보관함 — 목록 데이터를 물을 params(LEADER-724 4). */
    data class Listing(val params: Map<String, String>) : GriffinNative

    /** 새 세션·새 대화. */
    data object New : GriffinNative

    /** 작은 화면([GRIFFIN_PAGE_ROUTES] — 제목 바꾸기·보관·레포 관리·메뉴·옵션·모델·예약·tf 지시). */
    data object Page : GriffinNative
}

/**
 * 그리핀 메뉴 스택은 native다(LEADER-743) — 그 스택의 그리핀 route는 모두 네이티브로 그린다(DV-804). 이 앱이 모르는 route(서버에 새로 생긴 화면)나
 * 필요한 값이 빠진 옛 링크는 null — SDUI로 그린다. 옛 앱은 같은 route를 SDUI로 받는다.
 */
internal fun griffinNative(route: String, params: Map<String, String>): GriffinNative? = when (route) {
    GRIFFIN_SESSION_ROUTE -> params["s"]?.toIntOrNull()?.let { GriffinNative.Session(it) }
    GRIFFIN_NEW_ROUTE -> GriffinNative.New
    in GRIFFIN_PAGE_ROUTES -> GriffinNative.Page
    else -> griffinListParams(route, params)?.let { GriffinNative.Listing(it) }
}
