package com.stellaforge.moonlet.core.messaging

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.decodeFromJsonElement
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class InboxMessageTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val base = """"id":"m1","kind":"message","title":"엄마: 저녁","body":"몇 시?","created_at":"2026-10-29T07:00:00Z""""

    @Test
    fun senderIdIsReadFromNumberOrString() {
        // REST는 숫자, 웹소켓 페이로드는 문자열로 온다.
        assertEquals(3, json.decodeFromString<InboxMessage>("{$base,\"sender_id\":3,\"sender_name\":\"엄마\"}").senderId)
        val ws = json.parseToJsonElement("{$base,\"sender_id\":\"3\",\"sender_name\":\"엄마\"}")
        assertEquals(3, json.decodeFromJsonElement<InboxMessage>(ws).senderId)
    }

    @Test
    fun systemMessageHasNoSender() {
        val m = json.decodeFromString<InboxMessage>("{$base,\"sender_id\":null}")
        assertNull(m.senderId)
        assertEquals("엄마: 저녁", m.subject)
    }

    @Test
    fun subjectDropsSenderPrefix() {
        val m = InboxMessage.fromPushData(mapOf("id" to "m1", "title" to "엄마: 저녁", "sender_id" to "3", "sender_name" to "엄마"))!!
        assertEquals(3, m.senderId)
        assertEquals("저녁", m.subject)
    }
}
