package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import java.net.InetSocketAddress
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 화면 안 링크는 다른 메뉴의 화면이어도 지금 탭 스택에 쌓는다(집주인 지시 LEADER-594, 렌더러 20).
 * SDUI 화면 → tf 티켓 → 뒤로 → 그 화면. 쓰던 글·스크롤은 그 화면(UiEntry)에 남는다.
 * 그리핀 대화(admin.cc/session)는 이제 네이티브 화면이라(LEADER-704, [GriffinStackTest]) 여기서는 SDUI로 남은 세션 tf 목록 화면을 쓴다.
 * route 없는 open_menu(메뉴 첫 화면)만 화면 틀에 넘겨 탭을 옮긴다.
 */
class LinkStackTest {
    private fun cmd(s: String): JsonObject = Json.parseToJsonElement(s).jsonObject

    @Test
    fun inScreenLinksStackOnCurrentTab() = runBlocking {
        val asked = java.util.concurrent.CopyOnWriteArrayList<String>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString().also { asked += it }
                val route = listOf("admin.cc/session/tickets", "tf/ticket").firstOrNull { "\"$it\"" in request } ?: "admin.cc"
                // 그리핀 대화는 입력 칸 msg가 있다 — 뒤로 와서 다시 불러와도 쓰던 글이 남는지 본다.
                val input = if (route == "admin.cc/session/tickets") """,{"type":"text_field","id":"msg","value":""}""" else ""
                val bytes = """{"route":"$route","title":"$route","body":[{"type":"text","text":"안녕"}$input]}""".encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        try {
            val api = MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null })
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(api), "admin.cc") }
            suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
                while (!withContext(Dispatchers.Main) { check() }) delay(20)
            }
            suspend fun routes() = withContext(Dispatchers.Main) { vm.stack.map { it.route } }

            until { vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.open("admin.cc/session/tickets", mapOf("s" to "63")) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            // 사람이 친 글(입력하면 dirty에 든다) — 뒤로 오면 화면을 다시 불러오지만 이 글은 남는다.
            val chat = withContext(Dispatchers.Main) {
                vm.current.also {
                    it.form["msg"] = kotlinx.serialization.json.JsonPrimitive("쓰던 글")
                    it.dirty += "msg"
                }
            }

            // 입력창 위 tf 버블 행 = 서버 open_menu("tf", "tf/ticket", node=…, t=…)
            withContext(Dispatchers.Main) {
                vm.run(listOf(cmd("""{"type":"open_menu","key":"tf","route":"tf/ticket","params":{"node":"moonlet:/","t":"LEADER-594"}}""")))
            }
            until { vm.stack.size == 3 && vm.current.screen != null }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets", "tf/ticket"), routes())
            assert("\"LEADER-594\"" in asked.last { "tf/ticket" in it }) // 그 티켓을 서버에 물었다

            // 뒤로(시스템 뒤로·← 둘 다 vm.back) → 그 그리핀 대화, 쓰던 글 그대로.
            // 돌아온 화면은 다시 불러오니(back의 fetch), 그 응답을 반영한 뒤에 본다 — 응답 전에 보면 지워져도 통과한다(DV-619).
            val askedBeforeBack = asked.size
            withContext(Dispatchers.Main) { vm.back() }
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets"), routes())
            until { asked.size > askedBeforeBack }
            delay(200) // 응답을 화면에 반영(show)할 틈
            withContext(Dispatchers.Main) {
                assertEquals(chat, vm.current)
                assertEquals("쓰던 글", (vm.current.form["msg"] as kotlinx.serialization.json.JsonPrimitive).content)
            }

            // 대화 글 안 tf 번호 링크 = open_url moonlet://tf/moonlet.DV-600(경로형, LEADER-661) — 같은 스택에
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"open_url","url":"moonlet://tf/moonlet.DV-600"}"""))) }
            until { vm.stack.size == 3 && vm.current.screen != null }
            assertEquals("tf/ticket", routes().last())
            withContext(Dispatchers.Main) { vm.back() }

            // route 없는 open_menu(메뉴 첫 화면)는 쌓지 않고 화면 틀에 넘긴다(탭을 옮긴다)
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"open_menu","key":"checklist"}"""))) }
            val event = withTimeout(5_000) { vm.events.first() }
            assertEquals(UiEvent.OpenMenu("checklist"), event)
            assertEquals(listOf("admin.cc", "admin.cc/session/tickets"), routes())

            // 바깥 주소는 지금처럼 브라우저로
            withContext(Dispatchers.Main) { vm.run(listOf(cmd("""{"type":"open_url","url":"https://github.com/vulpeszerda/moonlet"}"""))) }
            assertEquals(UiEvent.OpenUrl("https://github.com/vulpeszerda/moonlet"), withTimeout(5_000) { vm.events.first() })
        } finally {
            server.stop(0)
        }
    }
}
