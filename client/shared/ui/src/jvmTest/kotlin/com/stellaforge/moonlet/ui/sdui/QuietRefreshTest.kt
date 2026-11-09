package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import java.net.InetSocketAddress
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/** 배경 갱신(quiet)이 실패해도 보던 화면 위에 오류 글을 띄우지 않는다(#300). 보여줄 화면이 없을 때만 오류를 띄운다. */
class QuietRefreshTest {
    @Test
    fun quietRefreshFailureKeepsScreenWithoutError() = runBlocking {
        val failing = AtomicBoolean(false)
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString()
                val route = if ("\"child\"" in request) "child" else "home"
                val (status, body) =
                    if (failing.get()) 503 to """{"detail":"연결 실패"}"""
                    else 200 to """{"route":"$route","title":"$route","body":[{"type":"text","text":"안녕"}]}"""
                val bytes = body.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(status, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        try {
            val errors = AtomicInteger(0)
            val api = MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null })
            val vm = withContext(Dispatchers.Main) {
                ServerScreenViewModel(ServerUiRepository(api), "home") { _, _ -> errors.incrementAndGet() }
            }
            suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
                while (!withContext(Dispatchers.Main) { check() }) delay(20)
            }

            until { vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.open("child", emptyMap()) }
            until { vm.stack.size == 2 && vm.current.screen != null }

            // 뒤로 가면 보던 화면을 조용히 다시 불러온다 — 이때 연결이 끊겼다.
            failing.set(true)
            withContext(Dispatchers.Main) { vm.back() }
            // onError와 오류 반영은 같은 Main 차례에 끝나므로, 횟수가 오르면 fetch가 끝난 것이다.
            until { errors.get() == 1 }
            withContext(Dispatchers.Main) {
                assertEquals("home", vm.current.screen?.route)
                assertNull(vm.error)
            }

            // 메뉴를 처음 열 때는 init이 이미 받았으니 다시 받지 않고, 다시 열면 조용히 새로 받는다(LEADER-600 — 새로고침 버튼 대신).
            withContext(Dispatchers.Main) { vm.shown() }
            delay(300)
            assertEquals(1, errors.get())
            withContext(Dispatchers.Main) { vm.shown() }
            until { errors.get() == 2 }
            withContext(Dispatchers.Main) {
                assertNull(vm.error)
                assertEquals("home", vm.current.screen?.route)
            }

            // 화면을 못 받아 오류만 보이던 메뉴는 다시 열어 받으면 오류가 걷힌다.
            val fresh = withContext(Dispatchers.Main) {
                ServerScreenViewModel(ServerUiRepository(api), "home") { _, _ -> errors.incrementAndGet() }
            }
            until { errors.get() == 3 }
            withContext(Dispatchers.Main) { assertNotNull(fresh.error) }
            failing.set(false)
            withContext(Dispatchers.Main) { fresh.shown(); fresh.shown() }
            until { fresh.current.screen != null }
            withContext(Dispatchers.Main) { assertNull(fresh.error) }
        } finally {
            server.stop(0)
        }
    }
}
