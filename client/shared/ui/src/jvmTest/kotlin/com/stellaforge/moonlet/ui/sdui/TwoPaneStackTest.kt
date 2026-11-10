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
import kotlinx.serialization.json.jsonObject
import java.net.InetSocketAddress
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 넓은 창의 목록-상세 두 칸(집주인 지시 DV-655): 스택 맨 아래(목록)는 왼쪽에 남고 그 위가 오른쪽 칸이다.
 * - 목록에서 연 화면은 오른쪽 칸을 바꾼다(쌓지 않음). 오른쪽 칸에서 연 화면은 그 칸에 쌓이고 뒤로 한 단계.
 * - 목록의 서버 액션은 목록 화면(route)으로 부른다 — 맨 위(오른쪽 칸) 화면으로 부르지 않는다.
 * - 닫기(toRoot)면 목록만. 한 칸(twoPane 끔)이면 예전처럼 늘 쌓는다.
 */
class TwoPaneStackTest {
    private fun cmd(s: String): JsonObject = Json.parseToJsonElement(s).jsonObject
    private fun nav(s: String) = cmd("""{"type":"navigate","route":"admin.cc/session","params":{"s":"$s"}}""")

    @Test
    fun listOpensReplaceDetailAndDetailOpensStack() = runBlocking {
        val actions = java.util.concurrent.CopyOnWriteArrayList<String>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString()
                val route = listOf("admin.cc/session", "tf/ticket").firstOrNull { "\"$it\"" in request } ?: "admin.cc"
                val bytes = """{"route":"$route","title":"$route","body":[{"type":"text","text":"안녕"}]}""".encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            createContext("/api/ui/action") { ex ->
                actions += ex.requestBody.readBytes().decodeToString()
                val bytes = """{"effects":[]}""".encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        try {
            val api = MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null })
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(api), "admin.cc").also { it.twoPane = true } }
            suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
                while (!withContext(Dispatchers.Main) { check() }) delay(20)
            }
            suspend fun stack() = withContext(Dispatchers.Main) { vm.stack.map { it.route + (it.link.second["s"]?.let { s -> "#$s" } ?: "") } }
            val root = withContext(Dispatchers.Main) { vm.stack.first() }
            until { root.screen != null }

            // 목록 → 세션 2: 오른쪽 칸에 연다
            withContext(Dispatchers.Main) { vm.run(listOf(nav("2")), origin = root) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session#2"), stack())

            // 오른쪽 칸 → tf 티켓: 그 칸에 쌓인다
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"open_url","url":"moonlet://tf/ticket?t=DV-655"}"""))) }
            until { vm.stack.size == 3 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session#2", "tf/ticket"), stack())

            // 목록에서 다른 줄(세션 4): 오른쪽 칸을 그 화면 하나로 바꾼다(쌓지 않음)
            withContext(Dispatchers.Main) { vm.run(listOf(nav("4")), origin = root) }
            until { vm.stack.size == 2 && vm.current.link.second["s"] == "4" && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session#4"), stack())
            withContext(Dispatchers.Main) { assertEquals("admin.cc/session" to mapOf("s" to "4"), vm.stack[1].link) }

            // 목록의 서버 액션은 목록 화면으로 부른다(오른쪽 칸이 열려 있어도)
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"call","name":"archive","args":{"s":"2"}}""")), origin = root) }
            until { actions.isNotEmpty() }
            assertTrue("\"route\":\"admin.cc\"" in actions.last(), actions.last())
            // 목록이 낸 back은 오른쪽 칸을 닫지 않는다
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"back"}""")), origin = root) }
            delay(100)
            assertEquals(2, stack().size)

            // 닫기(×) → 목록만
            withContext(Dispatchers.Main) { vm.toRoot() }
            assertEquals(listOf("admin.cc"), stack())

            // 한 칸(좁은 창): 목록에서 연 화면도 예전처럼 쌓인다
            withContext(Dispatchers.Main) { vm.twoPane = false }
            withContext(Dispatchers.Main) { vm.run(listOf(nav("2"))) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.run(listOf(nav("4"))) }
            until { vm.stack.size == 3 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session#2", "admin.cc/session#4"), stack())

            // 넓게 → 좁게 바꿔도 스택은 그대로(열려 있던 상세가 맨 위)
            withContext(Dispatchers.Main) { vm.twoPane = true }
            withContext(Dispatchers.Main) { vm.back() }
            withContext(Dispatchers.Main) { vm.twoPane = false }
            assertEquals("admin.cc/session#2", stack().last())
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun linkTargetReadsAllInAppLinks() {
        assertEquals("admin.cc/session" to mapOf("s" to "2"), nav("2").linkTarget())
        assertEquals("tf/ticket" to mapOf("t" to "DV-1"), cmd("""{"type":"open_menu","key":"tf","route":"tf/ticket","params":{"t":"DV-1"}}""").linkTarget())
        assertEquals("tf/ticket", cmd("""{"type":"open_url","url":"moonlet://tf/ticket?t=DV-1"}""").linkTarget()?.first)
        assertEquals(null, cmd("""{"type":"open_menu","key":"tf"}""").linkTarget())
        assertEquals(null, cmd("""{"type":"call","name":"x"}""").linkTarget())
    }
}
