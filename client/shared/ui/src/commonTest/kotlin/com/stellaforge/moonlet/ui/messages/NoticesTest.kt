package com.stellaforge.moonlet.ui.messages

import com.stellaforge.moonlet.core.messaging.InboxMessage
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** 앱 안 알림센터 '알림'(UP-90): 사람끼리 보낸 옛 메시지는 안 보이고, tf 알림만 tf 메뉴로 연다. */
class NoticesTest {
    // 실제 서버가 남기는 모양(tf.py ask_payload · app_updates.announce · 옛 POST /api/messages)
    private val tf = InboxMessage("n3", "tf", "의견이 필요해요 · moonlet", "앱 배포를 승인할까요?", "2026-10-30T02:00:00Z")
    private val update = InboxMessage("n2", "app_update", "Moonlet 업데이트", "새 버전 0.1.18이 있어요", "2026-10-29T01:00:00Z")
    private val old = InboxMessage("m1", "message", "아빠: 퇴근", "지금 출발", "2026-10-28T09:00:00Z", senderId = 2, senderName = "아빠")

    @Test
    fun personMessagesAreHidden() {
        assertEquals(listOf(tf, update), notices(listOf(tf, update, old)))
        assertEquals(emptyList(), notices(listOf(old)))
    }

    @Test
    fun onlyTfNoticesOpenAndOnlyWithTfMenu() {
        assertEquals("tf", noticeTarget(tf, setOf("home", "messages", "tf")))
        assertNull(noticeTarget(tf, setOf("home", "messages", "checklist"))) // 가족: tf 메뉴가 없으면 누를 수 없다
        assertNull(noticeTarget(update, setOf("home", "messages", "tf"))) // 앱 소식은 갈 곳이 없다
    }
}
