package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import java.net.InetSocketAddress
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 같은 화면의 조회가 겹칠 때 응답 순서(#583): 배경 갱신·메뉴 재진입·뒤로 가기·load_more가 각각 같은 화면을 받는다.
 * A 시작 → B 시작 → B 완료 → A 완료여도 A가 B를 덮지 않고, 옛 페이지 범위의 응답이 load_more로 넓힌 범위를 덮지 않는다.
 */
class ResponseOrderTest {
    /** 요청마다 번호(0부터)를 매기고 본문에 그 번호를 싣는다. [held]에 든 번호는 테스트가 풀 때까지 응답을 미룬다. */
    private class Server {
        val count = AtomicInteger(0)
        val held = ConcurrentHashMap<Int, CountDownLatch>()
        val failing = ConcurrentHashMap.newKeySet<Int>()
        val http: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            executor = Executors.newCachedThreadPool()
            createContext("/api/ui/screen") { ex ->
                val n = count.getAndIncrement()
                val params = Json.parseToJsonElement(ex.requestBody.readBytes().decodeToString()).jsonObject["params"] ?: JsonObject(emptyMap())
                held[n]?.await(10, TimeUnit.SECONDS)
                val (status, body) = if (n in failing) 503 to """{"detail":"연결 실패"}"""
                else 200 to """{"route":"home","title":"home","params":$params,"body":[{"type":"text","text":"r$n"}]}"""
                val bytes = body.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(status, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        val api = MoonletApi("http://127.0.0.1:${http.address.port}", tokenProvider = { null })
        fun hold(n: Int) = CountDownLatch(1).also { held[n] = it }
    }

    private fun UiEntry.text() = screen?.body?.singleOrNull()?.get("text")?.let { (it as JsonPrimitive).content }

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    @Test
    fun slowEarlierFetchDoesNotOverwriteLaterOne() = runBlocking {
        val s = Server()
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(s.api), "home") }
            until { vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.shown() } // 처음은 init이 받았으니 안 받는다
            // A(요청 1) 시작 → B(요청 2) 시작 → B 완료 → A 완료
            val a = s.hold(1)
            withContext(Dispatchers.Main) { vm.shown() }
            until { s.count.get() == 2 }
            withContext(Dispatchers.Main) { vm.shown() }
            until { vm.current.text() == "r2" }
            a.countDown()
            until { s.count.get() == 3 }
            delay(300)
            withContext(Dispatchers.Main) { assertEquals("r2", vm.current.text(), "늦게 온 A가 B를 덮지 않는다") }

            // 늦게 시작한 B가 실패하면 먼저 시작한 A라도 반영한다(보던 화면보다 새것이다). B의 재시도(요청 5)도 실패시킨다.
            val a2 = s.hold(3)
            s.failing += setOf(4, 5)
            withContext(Dispatchers.Main) { vm.shown() }
            until { s.count.get() == 4 }
            withContext(Dispatchers.Main) { vm.shown() }
            until { s.count.get() >= 5 }
            delay(200)
            a2.countDown()
            until { vm.current.text() == "r3" }
        } finally {
            s.http.stop(0)
        }
    }

    @Test
    fun oldRangeResponseDoesNotOverwriteLoadMore() = runBlocking {
        val s = Server()
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(s.api), "home") }
            until { vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.shown() }
            // 옛 범위의 배경 갱신(요청 1)이 도는 동안 [이전 보기](요청 2, pages=2)가 먼저 끝난다
            val old = s.hold(1)
            withContext(Dispatchers.Main) { vm.shown() }
            until { s.count.get() == 2 }
            val node = JsonObject(mapOf("key" to JsonPrimitive("more"), "params" to JsonObject(mapOf("pages" to JsonPrimitive("2")))))
            withContext(Dispatchers.Main) { vm.loadMore(vm.current, node) }
            until { vm.current.text() == "r2" && vm.current.more == null }
            old.countDown()
            until { s.count.get() == 3 }
            delay(300)
            withContext(Dispatchers.Main) {
                assertEquals("r2", vm.current.text(), "옛 범위 응답이 넓힌 범위를 덮지 않는다")
                assertEquals(mapOf("pages" to "2"), vm.current.params)
            }

            // [이전 보기]가 실패하면 범위를 되돌린다 — 다음에 다시 부른다(503은 MoonletApi가 한 번 다시 묻는다 — 둘 다 실패시킨다)
            s.failing += setOf(3, 4)
            val more3 = JsonObject(mapOf("key" to JsonPrimitive("more"), "params" to JsonObject(mapOf("pages" to JsonPrimitive("3")))))
            withContext(Dispatchers.Main) { vm.loadMore(vm.current, more3) }
            until { s.count.get() >= 5 && vm.current.more == null }
            withContext(Dispatchers.Main) {
                assertEquals(mapOf("pages" to "2"), vm.current.params)
                assertEquals("r2", vm.current.text())
            }
        } finally {
            s.http.stop(0)
        }
    }
}
