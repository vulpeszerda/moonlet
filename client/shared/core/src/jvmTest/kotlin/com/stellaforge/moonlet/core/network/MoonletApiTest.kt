package com.stellaforge.moonlet.core.network

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.net.ServerSocket
import kotlin.concurrent.thread
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class MoonletApiTest {
    /** 화면을 떠나 요청을 취소하면 '연결 실패'(ApiException 0)가 아니라 취소로 끝나야 한다 — 그래야 client_error가 남지 않는다(#214). */
    @Test
    fun cancelledRequestStaysCancellation() = runBlocking {
        ServerSocket(0).use { server ->
            val accepted = CompletableDeferred<Unit>()
            // 연결은 받고 답은 하지 않는 서버: 요청이 기다리는 동안 취소한다.
            thread(isDaemon = true) { runCatching { server.accept().also { accepted.complete(Unit) } } }
            val api = MoonletApi("http://127.0.0.1:${server.localPort}", tokenProvider = { null })
            var caught: Throwable? = null
            val request = async(Dispatchers.IO) {
                try {
                    api.me()
                } catch (e: Throwable) {
                    caught = e
                    throw e
                }
            }
            withTimeout(5_000) { accepted.await() }
            request.cancel()
            assertFailsWith<CancellationException> { request.await() }
            assertTrue(caught is CancellationException, "취소가 다른 예외로 바뀜: $caught")
        }
    }

    /** 진짜 연결 실패는 그대로 ApiException(0)이다 — 이용 기록의 'network' 오류는 계속 남는다. */
    @Test
    fun connectionFailureIsStillNetworkError() = runBlocking {
        val port = ServerSocket(0).use { it.localPort } // 닫힌 포트
        val api = MoonletApi("http://127.0.0.1:$port", tokenProvider = { null })
        val e = assertFailsWith<ApiException> { api.me() }
        assertEquals(0, e.status)
    }
}
