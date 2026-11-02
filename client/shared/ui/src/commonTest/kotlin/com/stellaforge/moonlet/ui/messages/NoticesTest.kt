package com.stellaforge.moonlet.ui.messages

import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.messaging.InboxMessage
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 앱 안 알림센터 '알림'(UP-90): 사람끼리 보낸 옛 메시지는 안 보이고, tf 알림만 tf 메뉴로 연다. */
class NoticesTest {
    // 실제 서버가 남기는 모양(tf.py ask_payload · app_updates.announce · 옛 POST /api/messages)
    private val tf = InboxMessage("n3", "tf", "의견이 필요해요 · moonlet", "앱 배포를 승인할까요?", "2026-10-30T02:00:00Z")
    // issue #158 뒤 서버가 남기는 tf 알림: 푸시와 같은 열 화면(tf.py ask_payload의 menu·route·params)이 붙는다.
    private val tfLinked = tf.copy(id = "n4", menu = "tf", route = "tf/ticket", params = """{"node": "moonlet:/", "t": "UP-153"}""")
    private val update = InboxMessage("n2", "app_update", "Moonlet 업데이트", "새 버전 0.1.18이 있어요", "2026-10-29T01:00:00Z")
    private val old = InboxMessage("m1", "message", "아빠: 퇴근", "지금 출발", "2026-10-28T09:00:00Z", senderId = 2, senderName = "아빠")

    @Test
    fun personMessagesAreHidden() {
        assertEquals(listOf(tf, update), notices(listOf(tf, update, old)))
        assertEquals(emptyList(), notices(listOf(old)))
    }

    @Test
    fun onlyTfNoticesOpenAndOnlyWithTfMenu() {
        assertEquals(NoticeTarget("tf", null), noticeTarget(tf, setOf("home", "messages", "tf"))) // 옛 알림: tf 첫 화면
        assertNull(noticeTarget(tf, setOf("home", "messages", "checklist"))) // 가족: tf 메뉴가 없으면 누를 수 없다
        assertNull(noticeTarget(tfLinked, setOf("home", "messages", "checklist")))
        assertNull(noticeTarget(update, setOf("home", "messages", "tf"))) // 앱 소식은 갈 곳이 없다
    }

    @Test
    fun linkedTfNoticeOpensTicketLikePush() {
        // 푸시를 눌렀을 때(MainActivity.openLink)와 같은 ScreenLink로 그 티켓 화면을 연다(issue #158).
        val target = noticeTarget(tfLinked, setOf("home", "messages", "tf"))
        assertEquals(NoticeTarget("tf", ScreenLink("tf", "tf/ticket", mapOf("node" to "moonlet:/", "t" to "UP-153"))), target)
        // params를 못 읽으면 tf 첫 화면으로(누를 수는 있다).
        assertEquals(NoticeTarget("tf", null), noticeTarget(tfLinked.copy(params = "깨짐"), setOf("tf")))
    }
}
