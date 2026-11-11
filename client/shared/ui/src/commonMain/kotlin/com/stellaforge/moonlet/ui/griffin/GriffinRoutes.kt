package com.stellaforge.moonlet.ui.griffin

/** 알파 스택에서 앱이 직접(네이티브로) 그리는 그리핀 화면 종류(DV-804). */
internal sealed interface GriffinNative {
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
 * 알파 스택의 그리핀 route는 모두 네이티브다(DV-804). 이 앱이 모르는 route(서버에 새로 생긴 화면)나
 * 필요한 값이 빠진 옛 링크는 null — SDUI로 그린다. 기존 그리핀 메뉴·푸시·링크는 이 표를 쓰지 않는다(UP-231 두 벌 관리).
 */
internal fun griffinNative(route: String, params: Map<String, String>): GriffinNative? = when (route) {
    GRIFFIN_SESSION_ROUTE -> params["s"]?.toIntOrNull()?.let { GriffinNative.Session(it) }
    GRIFFIN_NEW_ROUTE -> GriffinNative.New
    in GRIFFIN_PAGE_ROUTES -> GriffinNative.Page
    else -> griffinListParams(route, params)?.let { GriffinNative.Listing(it) }
}
