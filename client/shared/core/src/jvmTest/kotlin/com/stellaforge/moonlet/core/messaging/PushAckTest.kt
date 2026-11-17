package com.stellaforge.moonlet.core.messaging

import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.runBlocking
import java.net.ServerSocket
import kotlin.concurrent.thread
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.seconds
import kotlin.time.measureTime

class PushAckTest {
    /** 서버가 ack에 답하지 않아도 FCM 수신 처리는 짧게 끝나고, 메시지는 이미 목록에 들어가 있다(#592). */
    @Test
    fun slowAckDoesNotHoldPushCallback() = runBlocking {
        ServerSocket(0).use { server ->
            // 연결은 받고 답은 하지 않는 서버
            thread(isDaemon = true) { runCatching { while (true) server.accept() } }
            val center = MessageCenter(
                MoonletApi("http://127.0.0.1:${server.localPort}", tokenProvider = { null }),
                MessageDeduplicator(MemoryDedupStore()),
                DeviceIdentity(ClientPlatform.Android),
            )
            val data = mapOf("id" to "m1", "title" to "엄마: 저녁", "sender_id" to "3", "sender_name" to "엄마")
            var first: InboxMessage? = null
            val took = measureTime { first = center.receivePush(data) }
            assertEquals("m1", first?.id)
            assertEquals(listOf("m1"), center.inbox.value.map { it.id })
            assertTrue(took < 8.seconds, "ack를 기다리느라 $took 걸림")
            // 같은 푸시가 다시 와도(ack가 안 닿아 서버가 다시 보냄) 새 메시지로 치지 않는다
            assertNull(center.receivePush(data))
        }
    }
}
