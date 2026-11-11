package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout

/**
 * 네이티브 그리핀 대화(LEADER-704)는 '그리핀 알파' 메뉴 스택에서만 그린다(집주인 지시 UP-231, 두 벌 관리):
 * - 알파: 목록(SDUI)에서 대화를 열면 네이티브 화면이 쌓이고(서버 admin.cc/session을 부르지 않음) 뒤로 가면 목록이다.
 * - 기존 그리핀 메뉴: 같은 route(목록 줄·푸시·moonlet://griffin/N)를 지금처럼 SDUI로 받는다.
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

    private fun repo() = ServerUiRepository(MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }))

    @Test
    fun alphaOpensSessionNativeAndBackReturnsToList() = runBlocking {
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo(), "admin.cc", nativeGriffin = true) }
            until { vm.current.screen != null }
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

    @Test
    fun griffinMenuKeepsSduiSession() = runBlocking {
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo(), "admin.cc") }
            until { vm.current.screen != null }
            // 목록의 세션 줄 · 푸시 알림 · 대화 링크가 모두 같은 route — 기존 그리핀은 SDUI 그대로
            val link = ScreenLink.parse("moonlet://griffin/3")!!
            withContext(Dispatchers.Main) { vm.open(link.route, link.params) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            assertNull(vm.current.griffinSid)
            assertNotNull(vm.current.screen)
            assertEquals(listOf("admin.cc", "admin.cc/session"), asked.distinct())
        } finally {
            server.stop(0)
        }
    }
}
