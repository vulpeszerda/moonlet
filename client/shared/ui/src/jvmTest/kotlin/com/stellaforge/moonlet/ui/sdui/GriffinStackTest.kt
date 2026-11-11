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
import kotlin.test.assertTrue
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout

/**
 * 네이티브 그리핀 대화(LEADER-704)는 '그리핀 알파' 메뉴 스택에서만 그린다(집주인 지시 UP-231, 두 벌 관리):
 * - 알파: 목록(네이티브, LEADER-724 4)에서 대화를 열면 네이티브 화면이 쌓이고(서버 SDUI 화면을 부르지 않음) 뒤로 가면 목록이다.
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
            // 알파의 레포 목록도 네이티브(LEADER-724 4) — SDUI로 받지 않는다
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
     * 알파 목록 → 대화(LEADER-724 4). 폰(한 칸)은 지금처럼 레포 목록 → 세션 목록 → 대화로 쌓이고, 뒤로 가면 목록이다.
     * 넓은 창 두 칸에서 왼쪽 세션 목록이 연 대화는 오른쪽 칸을 바꾼다(쌓지 않음). 보관함도 네이티브, 그리핀 밖 화면은 SDUI(DV-804).
     */
    @Test
    fun alphaListsStackOnPhoneAndLeftListReplacesRightOnWide() = runBlocking {
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo(), "admin.cc", nativeGriffin = true) }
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
            // 그리핀 밖 화면(tf 티켓)은 알파 스택에서도 SDUI
            withContext(Dispatchers.Main) { vm.open("tf/ticket", mapOf("t" to "DV-1")) }
            until { vm.current.route == "tf/ticket" && vm.current.screen != null }
            assertNull(vm.current.griffinList)
            assertEquals(listOf("tf/ticket"), asked.distinct())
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
