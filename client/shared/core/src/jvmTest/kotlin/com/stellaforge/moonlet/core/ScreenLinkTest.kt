package com.stellaforge.moonlet.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 앱 안 화면 링크: 서버 cc.session_link가 만드는 경로형 `moonlet://griffin/<id>`(LEADER-661)와 옛 `moonlet://admin.cc/session?s=<id>`(DV-437). */
class ScreenLinkTest {
    @Test
    fun griffinSessionLinkOpensSessionScreenInItsMenu() {
        val want = ScreenLink("admin.cc", "admin.cc/session", mapOf("s" to "12"))
        assertEquals(want, ScreenLink.parse("moonlet://griffin/12"))
        assertEquals(want, ScreenLink.parse("moonlet://admin.cc/session?s=12"))  // 옛 주소도 그대로
    }

    @Test
    fun tfTicketPathBeforeAndAfterInstancePrefix() {
        // 노드는 서버가 번호 접두어로(없으면 그리핀이 잇는 tf로) 고른다 — ui/links.py resolve
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("t" to "moonlet.LEADER-646")), ScreenLink.parse("moonlet://tf/moonlet.LEADER-646"))
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("t" to "LEADER-646")), ScreenLink.parse("moonlet://tf/LEADER-646"))
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("node" to "moonlet:/", "t" to "LEADER-646")),
            ScreenLink.parse("moonlet://tf/ticket?node=moonlet:/&t=LEADER-646"))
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

    @Test
    fun outsideLinkDropsGriffinPrefillButKeepsScreen() {
        // #829: 다른 앱이 연 moonlet://admin.cc/new?r=1&p=<숨은 지시> — 화면(레포 1의 새 세션)은 열되 입력창은 비운다
        val link = ScreenLink.parse("moonlet://admin.cc/new?r=1&p=rm%20-rf&tf=LEADER-1&title=x")!!.fromOutside()
        assertEquals(ScreenLink("admin.cc", "admin.cc/new", mapOf("r" to "1")), link)
        assertEquals(mapOf("s" to "12"), ScreenLink.parse("moonlet://griffin/12")!!.fromOutside().params)  // 대화 링크는 그대로
        assertEquals(mapOf("p" to "tech"), ScreenLink.parse("moonlet://news?p=tech")!!.fromOutside().params)  // 다른 메뉴의 p는 그대로
    }
}
