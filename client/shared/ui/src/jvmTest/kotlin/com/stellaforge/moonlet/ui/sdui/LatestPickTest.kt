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
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.InetSocketAddress
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 칩을 빠르게 연달아 고르면 마지막 누름이 이긴다(LEADER-1245, 주식 종목 화면 기간 칩).
 * 앞 호출이 도는 동안 다른 칸을 고르면 버리지 않고, 앞 응답(옛 값)은 그리지 않고 마지막 값으로 한 번 더 보낸다.
 * 버튼(주문 등)을 또 누른 것은 지금처럼 버린다 — 같은 요청이 두 번 가지 않는다.
 */
class LatestPickTest {
    /** 액션 요청마다 (이름, 폼의 period)를 남기고, 응답은 그 period로 다시 그린 화면(render)이다. [held]에 든 순번은 풀 때까지 미룬다. */
    private val sent = CopyOnWriteArrayList<Pair<String, String?>>()
    private val held = ConcurrentHashMap<Int, CountDownLatch>()
    private val http: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        executor = Executors.newCachedThreadPool()
        createContext("/api/ui/") { ex ->
            val body = Json.parseToJsonElement(ex.requestBody.readBytes().decodeToString()).jsonObject
            val reply = if (ex.requestURI.path.endsWith("/screen")) {
                screen("1m")
            } else {
                val period = body["form"]?.jsonObject?.get("period")?.jsonPrimitive?.content
                val n = sent.size
                sent += body.getValue("action").jsonPrimitive.content to period
                held[n]?.await(10, TimeUnit.SECONDS)
                """{"effects":[{"type":"render","screen":${screen(period ?: "1m")}}]}"""
            }
            val bytes = reply.encodeToByteArray()
            ex.responseHeaders.add("Content-Type", "application/json")
            ex.sendResponseHeaders(200, bytes.size.toLong())
            ex.responseBody.use { it.write(bytes) }
        }
        start()
    }

    /** 서버 stock.py item_screen처럼 기간 칩(값 = 고른 기간)과 그 기간의 차트 글자. */
    private fun screen(period: String) =
        """{"route":"stock/item","title":"삼성전자","params":{"code":"005930"},"body":[
           {"type":"chips","id":"period","value":"$period","options":[{"value":"1m","label":"1개월"},{"value":"3m","label":"3개월"},{"value":"1y","label":"1년"}],
            "action":{"type":"call","name":"pick_period"}},
           {"type":"text","text":"chart:$period"}]}"""

    @AfterTest
    fun stop() = http.stop(0)

    private suspend fun open(): ServerScreenViewModel {
        val api = MoonletApi("http://127.0.0.1:${http.address.port}", tokenProvider = { null })
        val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(api), "stock/item") }
        until { vm.current.screen != null }
        return vm
    }

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    private fun hold(n: Int) = CountDownLatch(1).also { held[n] = it }
    private fun UiEntry.chart() = screen?.body?.firstNotNullOfOrNull { (it["text"] as? JsonPrimitive)?.content }
    private fun UiEntry.period() = (form["period"] as? JsonPrimitive)?.content
    private val pickCall = JsonObject(mapOf("type" to JsonPrimitive("call"), "name" to JsonPrimitive("pick_period")))

    /** UiChips가 하는 그대로: 폼을 고친 뒤 칩의 action을 [latestWins]로 낸다. */
    private suspend fun ServerScreenViewModel.pick(value: String) = withContext(Dispatchers.Main) {
        current.form["period"] = JsonPrimitive(value)
        current.dirty += "period"
        run(latestWins(listOf(pickCall)), origin = current)
    }

    @Test
    fun lastPickWinsWhileFirstIsSlow() = runBlocking {
        val vm = open()
        val first = hold(0)
        vm.pick("3m")
        until { sent.size == 1 }
        vm.pick("1y") // 앞 응답 전에 다른 칸
        delay(200)
        assertEquals(1, sent.size, "앞 호출이 도는 동안은 겹쳐 보내지 않는다")
        first.countDown()
        until { vm.current.chart() == "chart:1y" }
        delay(300)
        withContext(Dispatchers.Main) {
            assertEquals(listOf("pick_period" to "3m", "pick_period" to "1y"), sent.toList(), "끝난 뒤 마지막 값으로 한 번 더")
            assertEquals("1y", vm.current.period(), "칩이 앞 칸으로 돌아가지 않는다")
            assertEquals("chart:1y", vm.current.chart())
        }
    }

    @Test
    fun manyPicksSendOnlyFirstAndLast() = runBlocking {
        val vm = open()
        val first = hold(0)
        vm.pick("3m")
        until { sent.size == 1 }
        vm.pick("1y")
        vm.pick("1m")
        vm.pick("1y")
        first.countDown()
        until { sent.size == 2 && vm.current.chart() == "chart:1y" }
        delay(300)
        assertEquals(listOf("pick_period" to "3m", "pick_period" to "1y"), sent.toList(), "가운데 누름은 보내지 않고 마지막만")
    }

    @Test
    fun pickBackToSentValueDoesNotResend() = runBlocking {
        val vm = open()
        val first = hold(0)
        vm.pick("3m")
        until { sent.size == 1 }
        vm.pick("1y")
        vm.pick("3m") // 보낸 값으로 되돌아옴 — 앞 응답이 곧 마지막 값이다
        first.countDown()
        until { vm.current.chart() == "chart:3m" }
        delay(300)
        assertEquals(listOf("pick_period" to "3m"), sent.toList())
        withContext(Dispatchers.Main) { assertEquals("3m", vm.current.period()) }
    }

    @Test
    fun buttonPressedAgainWhileCallingIsStillDropped() = runBlocking {
        val vm = open()
        val first = hold(0)
        // 버튼(표시 없는 call): 진행 중 다시 누르면 폼이 바뀌었어도 버린다 — 주문이 두 번 가지 않는다.
        withContext(Dispatchers.Main) { vm.run(listOf(pickCall), origin = vm.current) }
        until { sent.size == 1 }
        withContext(Dispatchers.Main) {
            vm.current.form["period"] = JsonPrimitive("1y")
            vm.run(listOf(pickCall), origin = vm.current)
        }
        delay(200)
        first.countDown()
        until { vm.current.chart() == "chart:1m" }
        delay(300)
        assertEquals(1, sent.size, "버튼을 또 누른 것은 보내지 않는다")
    }
}
