package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.griffin.GriffinScreens
import com.stellaforge.moonlet.ui.griffin.griffinList
import com.stellaforge.moonlet.ui.griffin.griffinNew
import com.stellaforge.moonlet.ui.griffin.griffinSid
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 그리핀 메뉴 스택은 네이티브다(집주인 지시 LEADER-743 — 실험실 '그리핀 알파'를 기본 그리핀으로 올림):
 * - 목록(네이티브, LEADER-724 4)에서 대화를 열면 네이티브 화면이 쌓이고(서버 SDUI 화면을 부르지 않음) 뒤로 가면 목록이다.
 * - 푸시·대화 링크(moonlet://griffin/N)도 그리핀 메뉴 스택으로 열려 네이티브다. 그리핀 밖 메뉴 스택은 SDUI 그대로.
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
    fun griffinMenuOpensSessionNativeAndBackReturnsToList() = runBlocking {
        try {
            val vm = withContext(Dispatchers.Main) { menuStack(repo(), Menu.GRIFFIN) }
            // 레포 목록도 네이티브(LEADER-724 4) — SDUI로 받지 않는다
            assertNotNull(vm.current.griffinList)
            val link = ScreenLink.parse("moonlet://griffin/3")!!
            withContext(Dispatchers.Main) { vm.open(link.route, link.params) }
            until { vm.stack.size == 2 }
            assertEquals(3, vm.current.griffinSid)
            assertNull(vm.current.screen)
            withContext(Dispatchers.Main) { vm.back() }
            until { vm.stack.size == 1 }
            delay(200)
            assertEquals(emptyList(), asked.distinct())
        } finally {
            server.stop(0)
        }
    }

    /**
     * 목록 → 대화(LEADER-724 4). 폰(한 칸)은 지금처럼 레포 목록 → 세션 목록 → 대화로 쌓이고, 뒤로 가면 목록이다.
     * 넓은 창 두 칸에서 왼쪽 세션 목록이 연 대화는 오른쪽 칸을 바꾼다(쌓지 않음). 보관함도 네이티브, 그리핀 밖 화면은 SDUI(DV-804).
     */
    @Test
    fun griffinListsStackOnPhoneAndLeftListReplacesRightOnWide() = runBlocking {
        try {
            val vm = withContext(Dispatchers.Main) { menuStack(repo(), Menu.GRIFFIN) }
            withContext(Dispatchers.Main) { vm.open("admin.cc/repo", mapOf("r" to "1")) }
            until { vm.stack.size == 2 }
            assertNotNull(vm.current.griffinList, "세션 목록도 네이티브")
            withContext(Dispatchers.Main) { vm.open("admin.cc/session", mapOf("s" to "3")) }
            until { vm.stack.size == 3 }
            assertEquals(3, vm.current.griffinSid, "폰: 목록 → 대화로 쌓인다")
            withContext(Dispatchers.Main) { vm.back() }
            until { vm.stack.size == 2 && vm.current.griffinList != null }
            // 넓은 창: 목록 | 대화
            withContext(Dispatchers.Main) {
                vm.open("admin.cc/session", mapOf("s" to "3"))
            }
            until { vm.stack.size == 3 }
            withContext(Dispatchers.Main) { vm.twoPane = true }
            val list = vm.left!!
            assertNotNull(list.griffinList)
            withContext(Dispatchers.Main) { vm.open("admin.cc/session", mapOf("s" to "2"), origin = list) }
            until { vm.current.griffinSid == 2 }
            assertEquals(3, vm.stack.size, "왼쪽 목록이 연 대화는 오른쪽 칸을 바꾼다")
            assertTrue(vm.left === list)
            // 보관함도 네이티브 목록(DV-804) — SDUI로 받지 않는다
            withContext(Dispatchers.Main) { vm.open("admin.cc/archive", mapOf("r" to "1"), origin = list) }
            until { vm.current.route == "admin.cc/archive" }
            assertEquals(mapOf("r" to "1", "archive" to "1"), vm.current.griffinList)
            assertEquals(emptyList(), asked.distinct())
            // 그리핀 밖 화면(tf 티켓)은 그리핀 스택에서도 SDUI
            withContext(Dispatchers.Main) { vm.open("tf/ticket", mapOf("t" to "DV-1")) }
            until { vm.current.route == "tf/ticket" && vm.current.screen != null }
            assertNull(vm.current.griffinList)
            assertEquals(listOf("tf/ticket"), asked.distinct())
        } finally {
            server.stop(0)
        }
    }

    private fun cmd(type: String, route: String? = null, vararg params: Pair<String, String>) = JsonObject(buildMap {
        put("type", JsonPrimitive(type))
        route?.let { put("route", JsonPrimitive(it)) }
        if (params.isNotEmpty()) put("params", JsonObject(params.associate { (k, v) -> k to JsonPrimitive(v) }))
    })

    /**
     * 새 세션 → 첫 메시지(LEADER-741): 서버의 [뒤로 · 그 대화 열기]를 빼고 쌓지 않고 그 자리에서 바꾼다 — 스택은 목록 → 대화(새 세션은 남지 않음),
     * 대화는 바꾼 화면을 안다(전환 없이 그리고 말풍선을 이어 받으려고). 네이티브(그리핀 메뉴 스택)·SDUI(옛 앱과 같은 길) 모두. 다른 [뒤로 · 열기]는 지금처럼 빼고 쌓는다.
     */
    @Test
    fun startingFromNewSessionSwapsInPlace() = runBlocking {
        try {
            for (alpha in listOf(true, false)) {
                val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo(), "admin.cc", screens = GriffinScreens.takeIf { alpha }) }
                withContext(Dispatchers.Main) { vm.open("admin.cc/repo", mapOf("r" to "1")) }
                until { vm.stack.size == 2 && (alpha || vm.current.screen != null) }
                val list = vm.current
                withContext(Dispatchers.Main) { vm.open("admin.cc/new", mapOf("r" to "1")) }
                until { vm.stack.size == 3 && (alpha || vm.current.screen != null) }
                val new = vm.current
                assertEquals(alpha, new.griffinNew)
                withContext(Dispatchers.Main) { vm.run(listOf(cmd("back"), cmd("navigate", "admin.cc/session", "s" to "5")), origin = new) }
                until { vm.current.route == "admin.cc/session" && (alpha || vm.current.screen != null) }
                assertEquals(3, vm.stack.size, "alpha=$alpha: 목록 → 대화")
                assertTrue(vm.stack[1] === list && new !in vm.stack, "alpha=$alpha: 새 세션 화면은 빠지고 그 자리에 대화")
                assertTrue(vm.current.replaced === new, "alpha=$alpha: 그 자리에서 바꿈")
                if (alpha) assertEquals(5, vm.current.griffinSid)
                // 새 세션이 아닌 화면의 [뒤로 · 열기]는 지금처럼 빼고 쌓는다
                val session = vm.current
                withContext(Dispatchers.Main) { vm.run(listOf(cmd("back"), cmd("navigate", "admin.cc/schedules", "r" to "1")), origin = session) }
                until { vm.current.route == "admin.cc/schedules" && (alpha || vm.current.screen != null) }
                assertEquals(3, vm.stack.size)
                assertNull(vm.current.replaced)
            }
        } finally {
            server.stop(0)
        }
    }

    /**
     * tf 메뉴 스택은 그리핀 화면을 등록한다(#571): tf 화면 위에 대화를 네이티브로 쌓고, 뒤로 가면 tf 화면이다.
     * 그리핀 화면을 등록하지 않은 메뉴 스택(예: 홈)은 네이티브를 켜지 않는다 — 그 스택에 쌓인 화면은 SDUI 그대로.
     */
    @Test
    fun tfStackOpensGriffinNativeAndOtherStacksStaySdui() = runBlocking {
        try {
            val tf = withContext(Dispatchers.Main) { menuStack(repo(), "tf") }
            until { tf.current.screen != null }
            withContext(Dispatchers.Main) { tf.open("admin.cc/session", mapOf("s" to "3", "scope" to "tf_module")) }
            until { tf.stack.size == 2 }
            assertEquals(3, tf.current.griffinSid)
            withContext(Dispatchers.Main) { tf.back() }
            until { tf.stack.size == 1 }
            assertEquals("tf", tf.current.route)
            assertEquals(listOf("tf"), asked.distinct())

            val other = withContext(Dispatchers.Main) { menuStack(repo(), "home") }
            until { other.current.screen != null }
            withContext(Dispatchers.Main) { other.open("admin.cc/session", mapOf("s" to "3")) }
            until { other.stack.size == 2 && other.current.screen != null }
            assertNull(other.current.griffinSid)
            assertEquals(listOf("tf", "home", "admin.cc/session"), asked.distinct())
        } finally {
            server.stop(0)
        }
    }
}
