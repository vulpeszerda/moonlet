package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.ui.chat.ChatNative
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/**
 * 롤플레이 메뉴(UX 명세 DV-5532 6절): 그리핀 밖 메뉴 `roleplay`가 그리핀 목록·새 대화·대화 앱 화면을 빌린다.
 * 첫 화면 route `roleplay`는 롤플레이 목록(서버에 list=roleplay를 싣는다), 보관함·새 롤플레이도 list를 그대로 싣는다.
 */
class RoleplayMenuScreensTest {
    private val screens = MENU_SCREENS.getValue("roleplay")
    private val list = mapOf("list" to "roleplay")

    @Test
    fun roleplayStackDrawsGriffinScreensNatively() {
        assertEquals(ChatNative.Listing(list), screens.kind("roleplay", emptyMap()), "메뉴 첫 화면 = 롤플레이 목록")
        for (route in listOf("chat/archive", "admin.cc/archive")) {
            assertEquals(ChatNative.Listing(list + ("archive" to "1")), screens.kind(route, list), "$route: 롤플레이 보관함")
        }
        for (route in listOf("chat/new", "admin.cc/new")) assertEquals(ChatNative.New, screens.kind(route, list), "$route: 새 롤플레이")
        assertEquals(ChatNative.Session(338), screens.kind("chat/session", mapOf("s" to "338")), "대화는 그리핀 대화 화면")
        assertEquals(ChatNative.Session(338), screens.kind("admin.cc/session", mapOf("s" to "338")), "알림이 여는 옛 이름도")
        assertNull(screens.kind("roleplay/other", emptyMap()), "모르는 화면은 SDUI")
    }
}
