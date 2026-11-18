package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.claude.CLAUDE_LOGIN_ROUTE
import com.stellaforge.moonlet.ui.claude.ClaudeLoginKind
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
 * 'AI 사용량' 메뉴 스택(UP-262 — 'Claude' 메뉴를 이 안으로): 사용량 화면은 SDUI, 서버 ⋮·카드의 [Claude 다시 로그인]이 연
 * admin.usage/claude는 앱의 Claude 로그인 화면이다(서버에 묻지 않음). 뒤로 가면 'AI 사용량'으로 돌아온다.
 * 다른 메뉴 스택은 이 route를 앱 화면으로 열지 않는다.
 */
class UsageStackTest {
    private val asked = CopyOnWriteArrayList<String>()
    private val server: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        createContext("/api/ui/screen") { ex ->
            val req = ex.requestBody.readBytes().decodeToString()
            val route = Regex("\"route\":\"([^\"]+)\"").find(req)!!.groupValues[1]
            asked += route
            val bytes = """{"route":"$route","title":"AI 사용량","topics":["admin.usage"],"body":[]}""".encodeToByteArray()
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
    fun usageStackOpensClaudeLoginNativeAndBackReturnsToUsage() = runBlocking {
        try {
            val vm = withContext(Dispatchers.Main) { menuStack(repo(), Menu.ADMIN_USAGE) }
            until { vm.current.screen != null }
            assertNull(vm.current.kind, "사용량 화면은 SDUI")
            withContext(Dispatchers.Main) { vm.open(CLAUDE_LOGIN_ROUTE, emptyMap()) }
            until { vm.stack.size == 2 }
            assertEquals(ClaudeLoginKind, vm.current.kind)
            assertNull(vm.current.screen)
            withContext(Dispatchers.Main) { vm.back() }
            until { vm.stack.size == 1 }
            assertEquals(Menu.ADMIN_USAGE, vm.current.route)
            delay(200)
            assertEquals(listOf(Menu.ADMIN_USAGE), asked.distinct(), "로그인 화면은 서버에 묻지 않는다")

            val other = withContext(Dispatchers.Main) { menuStack(repo(), "home") }
            until { other.current.screen != null }
            withContext(Dispatchers.Main) { other.open(CLAUDE_LOGIN_ROUTE, emptyMap()) }
            until { other.stack.size == 2 }
            assertNull(other.current.kind)
        } finally {
            server.stop(0)
        }
    }
}
