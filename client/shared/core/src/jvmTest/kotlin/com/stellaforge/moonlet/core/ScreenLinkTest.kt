package com.stellaforge.moonlet.core

import kotlinx.coroutines.runBlocking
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
        // LEADER-1101: 다른 앱이 Moonlet 안에 아무 페이지나 띄우지 못하게 u를 뺀다. 기사 번호는 그대로
        assertEquals(mapOf("id" to "3"), ScreenLink.parse("moonlet://news/article?id=3&u=https://e.org")!!.fromOutside().params)
        assertEquals(mapOf("p" to "tech"), ScreenLink.parse("moonlet://news?p=tech")!!.fromOutside().params)  // 다른 메뉴의 p는 그대로
    }

    @Test
    fun conversationLinkMovesToTheMenuTheSessionLivesIn() = runBlocking {
        // DV-5907: 노바·롤플레이·tf 모듈 대화도 같은 주소 moonlet://griffin/<번호> — 서버가 알려 준 메뉴 탭에서 연다
        val homes = mapOf(41 to "news", 338 to "roleplay", 31 to "tf", 803 to "stock", 3 to "admin.cc")
        val asked = mutableListOf<Int>()
        val home: suspend (Int) -> String? = { sid -> asked += sid; homes[sid] }
        for ((sid, menu) in homes) {
            assertEquals(ScreenLink(menu, "admin.cc/session", mapOf("s" to "$sid")), ScreenLink.parse("moonlet://griffin/$sid")!!.inHome(home))
        }
        // 서버가 모르면(옛 서버·권한 없음·엔진 꺼짐) 지금처럼 그리핀 메뉴
        assertEquals(ScreenLink("admin.cc", "admin.cc/session", mapOf("s" to "9")), ScreenLink.parse("moonlet://griffin/9")!!.inHome(home))
        // 대화 링크가 아니면 묻지 않는다
        asked.clear()
        val ticket = ScreenLink.parse("moonlet://tf/LEADER-646")!!
        assertEquals(ticket, ticket.inHome(home))
        assertEquals(ScreenLink("admin.cc", "admin.cc/new", emptyMap()), ScreenLink("admin.cc", "admin.cc/new", emptyMap()).inHome(home))
        assertEquals(emptyList(), asked)
        assertNull(ticket.sessionId)
    }
}
