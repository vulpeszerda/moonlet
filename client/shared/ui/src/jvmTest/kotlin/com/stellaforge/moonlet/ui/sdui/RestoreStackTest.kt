package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.griffin.GriffinScreens
import com.stellaforge.moonlet.ui.griffin.griffinSid
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import java.net.InetSocketAddress
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * Android가 프로세스를 끝냈다 다시 만들면 메뉴마다 쌓여 있던 하위 화면(경로·인자·세션 번호)을 되살린다(#596).
 * 지워졌거나 권한이 없는 화면은 그 화면부터 위를 빼 남은 화면(없으면 메뉴 첫 화면)으로 돌아간다. 연결이 안 되는 것은 화면을 둔다.
 */
class RestoreStackTest {
    /** route·params 문자열에 따라: "gone"이 들면 400(지워진 세션 — 서버 UiError), "secret"이면 403, "down"이면 502, 나머지는 화면. */
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        createContext("/api/ui/screen") { ex ->
            val request = ex.requestBody.readBytes().decodeToString()
            val status = when {
                "gone" in request || "\"s\":\"404\"" in request -> 400
                "secret" in request -> 403
                "down" in request -> 502
                else -> 200
            }
            val route = Regex("\"route\":\"([^\"]+)\"").find(request)?.groupValues?.get(1).orEmpty()
            // 실제 서버처럼 받은 params를 화면에 되돌려 준다
            val params = Regex("\"params\":(\\{[^}]*\\})").find(request)?.groupValues?.get(1) ?: "{}"
            val bytes = (if (status == 200) """{"route":"$route","params":$params,"title":"$route","body":[{"type":"text","text":"안녕"}]}""" else """{"detail":"안 돼요"}""")
                .encodeToByteArray()
            ex.responseHeaders.add("Content-Type", "application/json")
            ex.sendResponseHeaders(status, bytes.size.toLong())
            ex.responseBody.use { it.write(bytes) }
        }
        start()
    }

    private fun repo() = ServerUiRepository(MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null }))

    @AfterTest
    fun stop() = server.stop(0)

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    private suspend fun routes(vm: ServerScreenViewModel) = withContext(Dispatchers.Main) { vm.stack.map { it.route } }

    @Test
    fun savedStackSurvivesProcessRecreation(): Unit = runBlocking {
        // 프로세스가 끝나기 전: tf 메뉴에서 티켓 → 그 첨부까지 들어가 있었다. 그리핀 메뉴는 대화 5번.
        val tf = withContext(Dispatchers.Main) { menuStack(repo(), "tf") }
        withContext(Dispatchers.Main) { tf.open("tf/ticket", mapOf("t" to "DV-1")) }
        until { tf.stack.size == 2 && tf.current.screen != null }
        withContext(Dispatchers.Main) { tf.open("tf/attachment", mapOf("t" to "DV-1", "a" to "x")) }
        until { tf.stack.size == 3 && tf.current.screen != null }
        // 더 보기로 바뀐 params가 아니라 그 화면을 연 링크를 저장한다
        withContext(Dispatchers.Main) { tf.current.params = tf.current.params + ("pages" to "3") }
        val pendingOnly = MenuStacks(mapOf("admin.cc" to listOf("admin.cc/session" to mapOf("s" to "5"))))
        val saved = withContext(Dispatchers.Main) {
            pendingOnly.register("tf", tf)
            encodeLinks(pendingOnly.links())
        }
        // 아직 안 연 메뉴(admin.cc)의 되살릴 화면도 다음 저장에 그대로 실린다
        assertEquals(
            mapOf(
                "admin.cc" to listOf("admin.cc/session" to mapOf("s" to "5")),
                "tf" to listOf("tf/ticket" to mapOf("t" to "DV-1"), "tf/attachment" to mapOf("t" to "DV-1", "a" to "x")),
            ),
            decodeLinks(saved),
        )

        // 다시 만들어진 프로세스: 저장한 글에서 스택을 되살린다. 한 메뉴에 한 번만 꺼낸다.
        val after = MenuStacks(decodeLinks(saved))
        val tfAgain = withContext(Dispatchers.Main) { menuStack(repo(), "tf", restored = after.take("tf")).also { after.register("tf", it) } }
        assertEquals(emptyList(), after.take("tf"))
        assertEquals(listOf("tf", "tf/ticket", "tf/attachment"), routes(tfAgain))
        until { tfAgain.stack.all { it.screen != null } }
        assertEquals(mapOf("t" to "DV-1", "a" to "x"), tfAgain.current.params)
        // 뒤로 가면 저장한 순서대로 돌아간다
        withContext(Dispatchers.Main) { tfAgain.back() }
        assertEquals(listOf("tf", "tf/ticket"), routes(tfAgain))

        // 그리핀 메뉴는 앱 화면(대화) — 같은 세션 번호로 다시 연다(쓰던 글·스크롤은 세션 번호로 기기에 둔 캐시가 채운다)
        val griffin = withContext(Dispatchers.Main) {
            ServerScreenViewModel(repo(), "admin.cc", screens = GriffinScreens, restored = after.take("admin.cc"))
        }
        assertEquals(5, griffin.current.griffinSid)
        delay(300)
        assertEquals(listOf("admin.cc", "admin.cc/session"), routes(griffin), "열리는 대화는 그대로 둔다")
        assertTrue(decodeLinks("망가진 글").isEmpty())
    }

    @Test
    fun goneOrForbiddenFallsBackToSafeScreen(): Unit = runBlocking {
        // 지워진 화면이 가운데 있으면 그 위까지 빼고 남은 맨 위(티켓)로
        val vm = withContext(Dispatchers.Main) {
            menuStack(repo(), "tf", restored = listOf("tf/ticket" to mapOf("t" to "DV-1"), "tf/ticket" to mapOf("t" to "gone"), "tf/attachment" to mapOf("a" to "y")))
        }
        until { vm.stack.size == 2 }
        until { vm.current.screen != null }
        assertEquals(mapOf("t" to "DV-1"), vm.current.params)

        // 권한이 없는 화면이면 메뉴 첫 화면으로
        val forbidden = withContext(Dispatchers.Main) { menuStack(repo(), "tf", restored = listOf("tf/secret" to emptyMap())) }
        until { forbidden.stack.size == 1 }
        until { forbidden.current.screen != null }

        // 지워진 그리핀 대화(서버 400)도 목록으로 — 앱 화면도 열리는지 서버에 물어본다
        val griffin = withContext(Dispatchers.Main) {
            ServerScreenViewModel(
                repo(), "admin.cc", screens = GriffinScreens,
                restored = listOf("admin.cc/repo" to mapOf("r" to "1"), "admin.cc/session" to mapOf("s" to "404")),
            )
        }
        until { griffin.stack.size == 2 }
        assertEquals("admin.cc/repo", griffin.current.route)

        // 연결이 안 되는 것(502)은 지운 게 아니니 둔다 — 다시 연결되면 평소처럼 다시 받는다
        val down = withContext(Dispatchers.Main) { menuStack(repo(), "tf", restored = listOf("tf/down" to emptyMap())) }
        until { down.error != null }
        assertEquals(listOf("tf", "tf/down"), routes(down))
        assertNotNull(down.error)
    }
}
