package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout

/**
 * 네이티브 그리핀 대화(LEADER-704)는 SDUI 스택 안에 그대로 쌓인다: 목록(SDUI)에서 대화를 열면 네이티브 화면이 쌓이고 뒤로 가면 목록이다.
 * 대화 화면은 SDUI로 받지 않는다(서버 /api/ui/screen admin.cc/session을 부르지 않음) — 옛 앱만 그 화면을 받는다.
 */
class GriffinStackTest {
    private val asked = CopyOnWriteArrayList<String>()
    private val server: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        createContext("/api/ui/screen") { ex ->
            val req = ex.requestBody.readBytes().decodeToString()
            val route = Regex("\"route\":\"([^\"]+)\"").find(req)!!.groupValues[1]
            asked += route
            val bytes = """{"route":"$route","title":"그리핀","topics":["admin.cc"],"body":[]}""".encodeToByteArray()
            ex.responseHeaders.add("Content-Type", "application/json")
            ex.sendResponseHeaders(200, bytes.size.toLong())
            ex.responseBody.use { it.write(bytes) }
        }
        start()
    }

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    @Test
    fun sessionOpensNativeAndBackReturnsToList() = runBlocking {
        try {
            val repo = ServerUiRepository(MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }))
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo, "admin.cc") }
            until { vm.current.screen != null }
            // 목록의 세션 줄 · 푸시 알림 · 대화 링크(moonlet://griffin/3)가 모두 같은 route로 연다
            val link = ScreenLink.parse("moonlet://griffin/3")!!
            withContext(Dispatchers.Main) { vm.open(link.route, link.params) }
            until { vm.stack.size == 2 }
            assertEquals(3, vm.current.griffinSid)
            assertNull(vm.current.screen)
            withContext(Dispatchers.Main) { vm.back() }
            until { vm.stack.size == 1 }
            delay(200)
            assertEquals(listOf("admin.cc"), asked.distinct())
        } finally {
            server.stop(0)
        }
    }
}
