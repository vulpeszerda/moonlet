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
 * 넓은 창의 두 칸(DV-655 → 집주인 지시 LEADER-691): 맨 위가 오른쪽 칸, 그 바로 아래(직전 화면)가 왼쪽 칸이다.
 * - A → B → C면 `A` → `A | B` → `B | C`, 뒤로 가면 `A | B`. 왼쪽 칸에서 연 화면은 오른쪽 칸을 바꾼다(쌓지 않음).
 * - 왼쪽 칸의 서버 액션은 왼쪽 칸 화면(route)으로 부른다 — 맨 위(오른쪽 칸) 화면으로 부르지 않는다.
 * - 접힘은 이동해도 남는다. 닫기(toRoot)면 첫 화면만. 한 칸(twoPane 끔)이면 예전처럼 늘 쌓는다.
 * 상세 화면은 SDUI로 남은 admin.cc/session/tickets로 본다 — 그리핀 대화는 네이티브 화면이라 SDUI 화면을 받지 않는다(LEADER-704).
 */
class TwoPaneStackTest {
    private fun cmd(s: String): JsonObject = Json.parseToJsonElement(s).jsonObject
    private fun nav(s: String) = cmd("""{"type":"navigate","route":"admin.cc/session/tickets","params":{"s":"$s"}}""")

    @Test
    fun listOpensReplaceDetailAndDetailOpensStack() = runBlocking {
        val actions = java.util.concurrent.CopyOnWriteArrayList<String>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString()
                val route = listOf("admin.cc/session/tickets", "tf/ticket").firstOrNull { "\"$it\"" in request } ?: "admin.cc"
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

            fun name(e: UiEntry?) = e?.let { it.route + (it.link.second["s"]?.let { s -> "#$s" } ?: "") }

            // A → B: `A | B`(목록 → 세션 2를 오른쪽 칸에)
            withContext(Dispatchers.Main) { vm.run(listOf(nav("2")), origin = root) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets#2"), stack())
            withContext(Dispatchers.Main) { assertEquals("admin.cc", name(vm.left)) }

            // B → C: `B | C` — 한 칸씩 밀려 왼쪽 칸이 직전 화면(세션 2)이 된다. 첫 화면에 고정되지 않는다(LEADER-691)
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"open_url","url":"moonlet://tf/ticket?t=DV-655"}"""))) }
            until { vm.stack.size == 3 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets#2", "tf/ticket"), stack())
            withContext(Dispatchers.Main) {
                assertEquals("admin.cc/session/tickets#2", name(vm.left))
                assertTrue(vm.isShown(vm.left!!) && !vm.isShown(root))
            }

            // 뒤로: `B | C` → `A | B`
            withContext(Dispatchers.Main) { vm.back() }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets#2"), stack())
            withContext(Dispatchers.Main) { assertEquals("admin.cc", name(vm.left)) }

            // 다시 `B | C`로 연 뒤, 왼쪽 칸(세션 2)에서 연 화면은 오른쪽 칸을 바꾼다: `B | D`(쌓지 않음)
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"open_url","url":"moonlet://tf/ticket?t=DV-655"}"""))) }
            until { vm.stack.size == 3 && vm.current.screen != null }
            val b = withContext(Dispatchers.Main) { vm.left!! }
            withContext(Dispatchers.Main) { vm.run(listOf(nav("4")), origin = b) }
            until { vm.stack.size == 3 && vm.current.link.second["s"] == "4" && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets#2", "admin.cc/session/tickets#4"), stack())
            withContext(Dispatchers.Main) { assertEquals(b, vm.left) }

            // 왼쪽 칸의 서버 액션은 왼쪽 칸 화면으로 부른다(오른쪽 칸이 열려 있어도)
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"call","name":"archive","args":{"s":"2"}}""")), origin = b) }
            until { actions.isNotEmpty() }
            assertTrue("\"route\":\"admin.cc/session/tickets\"" in actions.last(), actions.last())
            // 왼쪽 칸이 낸 back은 오른쪽 칸을 닫지 않는다
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"back"}""")), origin = b) }
            delay(100)
            assertEquals(3, stack().size)

            // 접힘은 사람이 펼칠 때까지 이동·뒤로 가기 뒤에도 남는다(LEADER-691)
            withContext(Dispatchers.Main) {
                vm.leftCollapsed = true
                vm.back()
                assertTrue(vm.leftCollapsed)
                vm.leftCollapsed = false
            }

            // 닫기(×) → 첫 화면만
            withContext(Dispatchers.Main) { vm.toRoot() }
            assertEquals(listOf("admin.cc"), stack())
            withContext(Dispatchers.Main) { assertEquals(null, vm.left) }

            // 한 칸(좁은 창): 목록에서 연 화면도 예전처럼 쌓인다
            withContext(Dispatchers.Main) { vm.twoPane = false }
            withContext(Dispatchers.Main) { vm.run(listOf(nav("2"))) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.run(listOf(nav("4"))) }
            until { vm.stack.size == 3 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets#2", "admin.cc/session/tickets#4"), stack())

            // 넓게 → 좁게 바꿔도 스택은 그대로(열려 있던 상세가 맨 위)
            withContext(Dispatchers.Main) { vm.twoPane = true }
            withContext(Dispatchers.Main) { vm.back() }
            withContext(Dispatchers.Main) { vm.twoPane = false }
            assertEquals("admin.cc/session/tickets#2", stack().last())
        } finally {
            server.stop(0)
        }
    }

    @Test
    fun linkTargetReadsAllInAppLinks() {
        assertEquals("admin.cc/session/tickets" to mapOf("s" to "2"), nav("2").linkTarget())
        assertEquals("tf/ticket" to mapOf("t" to "DV-1"), cmd("""{"type":"open_menu","key":"tf","route":"tf/ticket","params":{"t":"DV-1"}}""").linkTarget())
        assertEquals("tf/ticket", cmd("""{"type":"open_url","url":"moonlet://tf/ticket?t=DV-1"}""").linkTarget()?.first)
        assertEquals(null, cmd("""{"type":"open_menu","key":"tf"}""").linkTarget())
        assertEquals(null, cmd("""{"type":"call","name":"x"}""").linkTarget())
    }
}
