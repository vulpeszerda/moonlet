package com.stellaforge.moonlet.core.messaging

import com.stellaforge.moonlet.core.ScreenLink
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
    fun linkIsReadFromServerNoticeAndMissingForOldOnes() {
        // 서버 알림 목록 응답 모양(issue #158): tf 알림에 푸시와 같은 menu·route·params(JSON 문자열)가 붙는다.
        val tf = json.decodeFromString<InboxMessage>(
            """{"id":"n1","kind":"tf","title":"의견이 필요해요 · moonlet","body":"b","created_at":"2026-11-02T00:00:00Z",""" +
                """"menu":"tf","route":"tf/ticket","params":"{\"node\": \"moonlet:/\", \"t\": \"UP-153\"}"}""",
        )
        assertEquals(ScreenLink("tf", "tf/ticket", mapOf("node" to "moonlet:/", "t" to "UP-153")), tf.link)
        assertNull(json.decodeFromString<InboxMessage>("{$base}").link) // 옛 서버·옛 알림
    }

    @Test
    fun subjectDropsSenderPrefix() {
        val m = InboxMessage.fromPushData(mapOf("id" to "m1", "title" to "엄마: 저녁", "sender_id" to "3", "sender_name" to "엄마"))!!
        assertEquals(3, m.senderId)
        assertEquals("저녁", m.subject)
    }
}
