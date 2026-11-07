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
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 탭을 누르면 그 메뉴의 첫 화면으로 간다 — 다른 탭에 있는 동안 쌓여 있던 하위 화면은 되살리지 않는다(집주인 지시 LEADER-575).
 * 알림·링크로 여는 화면(open)은 그 뒤에도 지금처럼 쌓인다.
 */
class TabRootTest {
    @Test
    fun tabTapClearsStackButLinksStillOpen() = runBlocking {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString()
                val route = listOf("griffin/session", "griffin/settings").firstOrNull { "\"$it\"" in request } ?: "griffin"
                val bytes = """{"route":"$route","title":"$route","body":[{"type":"text","text":"안녕"}]}""".encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        try {
            val api = MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null })
            val stacks = MenuStacks()
            val vm = withContext(Dispatchers.Main) {
                ServerScreenViewModel(ServerUiRepository(api), "griffin").also { stacks.register("griffin", it) }
            }
            suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
                while (!withContext(Dispatchers.Main) { check() }) delay(20)
            }
            suspend fun routes() = withContext(Dispatchers.Main) { vm.stack.map { it.route } }

            until { vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.open("griffin/session", mapOf("id" to "1")) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.open("griffin/settings", emptyMap()) }
            until { vm.stack.size == 3 && vm.current.screen != null }

            // 탭 누름: 첫 화면만 남는다. 모르는 메뉴(전용 화면 — 스택 없음)를 눌러도 아무 일 없다.
            withContext(Dispatchers.Main) {
                stacks.toRoot("griffin")
                stacks.toRoot("me")
            }
            assertEquals(listOf("griffin"), routes())

            // 알림·딥링크로 하위 화면을 바로 여는 길은 그대로다.
            withContext(Dispatchers.Main) { vm.open("griffin/session", mapOf("id" to "2")) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            assertEquals(listOf("griffin", "griffin/session"), routes())

            // 첫 화면에서 또 눌러도 그대로 첫 화면이다.
            withContext(Dispatchers.Main) {
                stacks.toRoot("griffin")
                stacks.toRoot("griffin")
            }
            assertEquals(listOf("griffin"), routes())
        } finally {
            server.stop(0)
        }
    }
}
