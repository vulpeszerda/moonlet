package com.stellaforge.moonlet.ui.sdui

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/**
 * 앱 바 [노바]를 다는 메뉴는 그 스택에서 노바 대화를 앱 화면으로 연다(LEADER-1051 — 계산기 [노바]가 SDUI 그리핀 새 세션의 레포 고르기를 열었다).
 * 서버 쪽 짝: `server/tests/test_nova_menus.py`(서버가 노바 버튼을 다는 메뉴 = 이 [NOVA_BUTTON_MENUS]).
 */
class NovaMenuScreensTest {
    @Test
    fun everyNovaButtonMenuOpensNovaChatNatively() {
        assertEquals(setOf("news", "calc", "stock"), NOVA_BUTTON_MENUS, "서버 _nova_button을 다는 메뉴와 같아야 한다")
        for (menu in NOVA_BUTTON_MENUS) {
            val screens = assertNotNull(MENU_SCREENS[menu], "$menu 메뉴 스택에 앱 화면 등록")
            val nova = mapOf("scope" to "nova", "target" to menu)
            for (route in listOf("chat/new", "admin.cc/new")) assertNotNull(screens.kind(route, nova), "$menu: $route 노바 새 대화는 앱 화면")
            assertNotNull(screens.kind("chat/session", mapOf("s" to "3")), "$menu: 보낸 뒤 대화도 앱 화면")
            assertNotNull(screens.kind("chat", nova), "$menu: 이전 대화 목록도 앱 화면")
        }
    }

    @Test
    fun calcScreensStaySdui() {
        val screens = MENU_SCREENS.getValue("calc")
        assertNull(screens.kind("calc", emptyMap()), "계산기 목록은 SDUI 그대로")
        assertNull(screens.kind("calc/form", mapOf("slug" to "acq_tax")), "계산기 입력은 SDUI 그대로")
        assertNull(screens.kind("calc/result", mapOf("slug" to "acq_tax")), "계산 결과는 SDUI 그대로")
    }

    @Test
    fun stockScreensStaySdui() {
        val screens = MENU_SCREENS.getValue("stock")
        val nova = mapOf("scope" to "nova", "target" to "stock:000001")
        assertNotNull(screens.kind("chat/new", nova), "종목에서 연 노바 새 대화도 앱 화면")
        for ((route, params) in listOf("stock" to emptyMap(), "stock/item" to mapOf("symbol" to "000001"), "stock/confirm" to mapOf("id" to "3"),
            "stock/order" to mapOf("symbol" to "000001", "side" to "buy"))) {
            assertNull(screens.kind(route, params), "$route: 주식 화면은 SDUI 그대로(지문 서명 명령은 주식 SDUI 화면에서만)")
        }
    }
}
