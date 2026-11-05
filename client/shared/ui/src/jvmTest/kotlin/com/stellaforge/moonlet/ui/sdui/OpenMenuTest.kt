package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ScreenLink
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** open_menu route·params(렌더러 12, 설계 AR-32): 그리핀 대화에서 tf 티켓 화면까지, tf 티켓에서 그 대화까지 바로 연다. */
class OpenMenuTest {
    private fun cmd(s: String): JsonObject = Json.parseToJsonElement(s).jsonObject

    @Test
    fun routeAndParamsGoToOpenRequestsLikeLinks() {
        // 서버 nodes.open_menu("tf", "tf/ticket", node="moonlet:/", t="LEADER-12")가 보내는 꼴
        val e = openMenuEvent(cmd("""{"type":"open_menu","key":"tf","route":"tf/ticket","params":{"node":"moonlet:/","t":"LEADER-12"}}"""))!!
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("node" to "moonlet:/", "t" to "LEADER-12")), e.link)
        // 숫자 값도 글로(세션 번호)
        val back = openMenuEvent(cmd("""{"type":"open_menu","key":"admin.cc","route":"admin.cc/session","params":{"s":12}}"""))!!
        assertEquals(ScreenLink("admin.cc", "admin.cc/session", mapOf("s" to "12")), back.link)
    }

    @Test
    fun withoutRouteOpensMenuFirstScreenAsBefore() {
        val e = openMenuEvent(cmd("""{"type":"open_menu","key":"tf"}"""))!!
        assertEquals("tf", e.key)
        assertNull(e.link) // 지금처럼 메뉴 첫 화면(onOpenMenu)
        assertNull(openMenuEvent(cmd("""{"type":"open_menu"}""")))
    }

    @Test
    fun unknownLinksStillGoToBrowser() {
        assertNull(ScreenLink.parse("https://github.com/vulpeszerda/moonlet")) // 앱 안 링크가 아니면 지금처럼 브라우저
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("t" to "LEADER-12")), ScreenLink.parse("moonlet://tf/ticket?t=LEADER-12"))
    }
}
