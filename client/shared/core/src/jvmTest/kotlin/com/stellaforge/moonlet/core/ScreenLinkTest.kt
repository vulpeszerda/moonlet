package com.stellaforge.moonlet.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 앱 안 화면 링크(DV-437): 서버 cc.session_link가 만드는 `moonlet://admin.cc/session?s=<id>`. */
class ScreenLinkTest {
    @Test
    fun griffinSessionLinkOpensSessionScreenInItsMenu() {
        assertEquals(ScreenLink("admin.cc", "admin.cc/session", mapOf("s" to "12")), ScreenLink.parse("moonlet://admin.cc/session?s=12"))
    }

    @Test
    fun menuRootAndSeveralParams() {
        assertEquals(ScreenLink("tf", "tf", emptyMap()), ScreenLink.parse("moonlet://tf"))
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("node" to "moonlet", "id" to "DV-437")),
            ScreenLink.parse("moonlet://tf/ticket?node=moonlet&id=DV-437"))
    }

    @Test
    fun otherAddressesAreNotScreenLinks() {
        assertNull(ScreenLink.parse("https://github.com/vulpeszerda/moonlet/pull/1"))
        assertNull(ScreenLink.parse("/api/cc/file?p=x"))
        assertNull(ScreenLink.parse("moonlet://"))
    }
}
