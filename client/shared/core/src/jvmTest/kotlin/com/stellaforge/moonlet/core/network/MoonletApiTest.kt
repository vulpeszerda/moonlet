package com.stellaforge.moonlet.core.network

import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicInteger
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

    /** 모든 요청에 기기 정보와 릴리스 플랫폼을 싣는다 — 서버 '배포 상태'가 Windows 앱을 Mac 최신과 비교하지 않게(LEADER-533). */
    @Test
    fun sendsClientAndReleaseHeaders() = runBlocking {
        val seen = CompletableDeferred<Pair<String?, String?>>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/") { ex ->
                seen.complete(ex.requestHeaders.getFirst("X-Moonlet-Client") to ex.requestHeaders.getFirst("X-Moonlet-Release"))
                val body = """{"badges":{}}""".encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, body.size.toLong())
                ex.responseBody.use { it.write(body) }
            }
            start()
        }
        try {
            val route = ServerRoute("http://127.0.0.1:${server.address.port}")
            MoonletApi(route, tokenProvider = { null }, clientInfo = "desktop/44/dev", releaseKey = "windows").menuBadges()
            assertEquals("desktop/44/dev" to "windows", withTimeout(5_000) { seen.await() })
        } finally {
            server.stop(0)
        }
    }

    /** [statuses] 차례로 답하는(끝나면 마지막 것을 되풀이) 서버. 받은 요청 수를 센다. */
    private fun statusServer(vararg statuses: Int): Pair<HttpServer, AtomicInteger> {
        val hits = AtomicInteger()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/") { ex ->
                val n = hits.getAndIncrement()
                val status = statuses[minOf(n, statuses.size - 1)]
                val body = (if (status == 200) """{"badges":{}}""" else """{"detail":"bad gateway"}""").encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(status, body.size.toLong())
                ex.responseBody.use { it.write(body) }
            }
            start()
        }
        return server to hits
    }

    /** 서버 재시작 중 Tunnel이 돌려준 502는 읽기 요청이면 잠깐 뒤 한 번 다시 보내 성공한다 — client_error로 남지 않는다(#499). */
    @Test
    fun transient502IsRetriedOnceForReads() = runBlocking {
        val (server, hits) = statusServer(502, 200)
        try {
            MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }).menuBadges()
            assertEquals(2, hits.get())
        } finally {
            server.stop(0)
        }
    }

    /** 다시 보내도 503이면 그 오류를 그대로 낸다 — 계속 멈춰 있는 서버는 계속 'http' 오류로 기록된다. */
    @Test
    fun persistent503FailsAfterOneRetry() = runBlocking {
        val (server, hits) = statusServer(503)
        try {
            val e = assertFailsWith<ApiException> {
                MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }).menuBadges()
            }
            assertEquals(503, e.status)
            assertEquals(2, hits.get())
        } finally {
            server.stop(0)
        }
    }

    /** 쓰는 요청은 서버가 이미 처리했을 수 있어 다시 보내지 않는다(AR-36 5-2와 같은 기준). */
    @Test
    fun writesAreNotRetried() = runBlocking {
        val (server, hits) = statusServer(502, 200)
        try {
            val e = assertFailsWith<ApiException> {
                MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }).usageEvents(emptyList())
            }
            assertEquals(502, e.status)
            assertEquals(1, hits.get())
        } finally {
            server.stop(0)
        }
    }

    /**
     * PC 폴더 목록처럼 서버가 기기 답을 15초까지 기다리는 요청은, 10초를 넘겨 온 답도 받는다(#1013 — 운영 12-09 10.5초 답을 앱이 10초에 놓침).
     * 엔진 기본 읽기 한도(OkHttp 10초)를 쓰면 이 시험은 '서버에 연결할 수 없습니다'로 실패한다.
     */
    @Test
    fun deviceFileListWaitsPastTenSeconds() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            executor = java.util.concurrent.Executors.newCachedThreadPool()
            createContext("/") { ex ->
                Thread.sleep(11_000)
                val body = """{"target":"pc-1","path":"C:\\Users","entries":[]}""".encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, body.size.toLong())
                ex.responseBody.use { it.write(body) }
            }
            start()
        }
        try {
            val list = MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }).fileList("pc-1", "C:\\Users")
            assertEquals("C:\\Users", list.path)
        } finally {
            server.stop(0)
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
