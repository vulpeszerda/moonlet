package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.approval.ApprovalKey
import com.stellaforge.moonlet.core.approval.ApprovalRequest
import com.stellaforge.moonlet.core.approval.ApprovalResult
import com.stellaforge.moonlet.core.approval.Approvals
import com.stellaforge.moonlet.core.auth.AuthContext
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CompletableDeferred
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
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull

/** 명령 stock_key(렌더러 38, AR-57)는 주식 화면의 서버 액션 응답으로 왔을 때만 지문 창을 띄운다. */
class StockKeyTest {
    private val digest = "a".repeat(64)
    private val sign = """{"type":"stock_key","op":"sign","purpose":"order","ref":"42","digest":"$digest","expires_ms":1795545600000,
        "key_id":3,"title":"매수 주문 확인","text":"삼성전자 10주","next":"approve_send","carry":{"id":42}}"""

    /** 액션 이름 → 응답 effects. 없는 이름은 500. 화면은 받은 route 그대로 빈 화면. */
    private val effects = mutableMapOf("approve_begin" to "[$sign]", "approve_send" to "[]")
    private val actions = CopyOnWriteArrayList<JsonObject>()
    private val screens = AtomicInteger()
    private val http: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        executor = Executors.newCachedThreadPool()
        createContext("/api/ui/") { ex ->
            val body = Json.parseToJsonElement(ex.requestBody.readBytes().decodeToString()).jsonObject
            val route = body.getValue("route").jsonPrimitive.content
            val reply = if (ex.requestURI.path.endsWith("/screen")) {
                screens.incrementAndGet()
                """{"route":"$route","title":"t","params":{},"body":[{"type":"text_field","id":"memo","value":"쓰던 글"}]}"""
            } else {
                actions += body
                effects[body.getValue("action").jsonPrimitive.content]?.let { """{"effects":$it}""" }
            }
            val bytes = (reply ?: """{"detail":"응답 없음"}""").encodeToByteArray()
            ex.responseHeaders.add("Content-Type", "application/json")
            ex.sendResponseHeaders(if (reply == null) 500 else 200, bytes.size.toLong())
            ex.responseBody.use { it.write(bytes) }
        }
        start()
    }

    private class Key : ApprovalKey {
        val prompts = AtomicInteger()
        var answer: suspend () -> ApprovalResult = { ApprovalResult.Signed("sig") }
        override suspend fun enroll(request: ApprovalRequest): ApprovalResult = prompts.incrementAndGet().let { answer() }
        override suspend fun sign(request: ApprovalRequest): ApprovalResult = prompts.incrementAndGet().let { answer() }
        override fun forget(userId: Int) = Unit
    }

    private val key = Key()

    @AfterTest
    fun stop() = http.stop(0)

    private suspend fun open(route: String): ServerScreenViewModel {
        val api = MoonletApi("http://127.0.0.1:${http.address.port}", tokenProvider = { null })
        val vm = withContext(Dispatchers.Main) {
            ServerScreenViewModel(ServerUiRepository(api), route, approvals = Approvals(key) { AuthContext(1, 7) })
        }
        until { vm.current.screen != null }
        return vm
    }

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    private fun commands(json: String) = listOf(Json.parseToJsonElement(json).jsonObject)
    private fun call(name: String) = commands("""{"type":"call","name":"$name"}""")
    private suspend fun ServerScreenViewModel.press(list: List<JsonObject>) = withContext(Dispatchers.Main) { run(list, origin = current) }.join()
    private fun names() = actions.map { it.getValue("action").jsonPrimitive.content }

    @Test
    fun actionResponseOnStockScreenSignsAndSends() = runBlocking {
        for (route in listOf("stock", "stock/order")) {
            actions.clear()
            open(route).press(call("approve_begin"))
            assertEquals(listOf("approve_begin", "approve_send"), names(), route)
            assertEquals(Json.parseToJsonElement("""{"id":42,"ok":{"key_id":3,"sig":"sig"}}"""), actions[1]["args"])
            assertEquals(JsonObject(emptyMap()), actions[1]["form"], "폼은 싣지 않는다")
            assertEquals(JsonPrimitive(route), actions[1]["route"])
        }
        assertEquals(2, key.prompts.get())
    }

    @Test
    fun otherMenusDoNotRunIt() = runBlocking {
        for (route in listOf("home", "stocks", "stock.x", "stockings/order", "admin.cc/session", "chat/session", "news/stock")) {
            actions.clear()
            open(route).press(call("approve_begin"))
            assertEquals(listOf("approve_begin"), names(), route)
        }
        assertEquals(0, key.prompts.get())
    }

    /** 화면 노드(대화 블록의 버튼도)·시트·토스트 단추는 모두 run으로 들어온다. 액션이 준 render·시트·토스트 안에 든 것도 실행하지 않는다. */
    @Test
    fun nodesSheetsToastsAndRenderDoNotRunIt() = runBlocking {
        val vm = open("stock/order")
        vm.press(commands(sign)) // 노드·시트 안 버튼·토스트 단추·대화 블록
        withContext(Dispatchers.Main) { vm.run(commands(sign)) }.join() // 토스트 단추(origin 없음)
        effects["render"] = """[{"type":"render","screen":{"route":"stock/order","title":"t","params":{},
            "body":[{"type":"button","label":"b","action":$sign}],"composer":{"id":"c","send":$sign}}}]"""
        effects["sheet"] = """[{"type":"sheet","title":"s","body":[{"type":"button","label":"b","action":$sign}]}]"""
        effects["toast"] = """[{"type":"toast","message":"m","action":{"label":"b","command":$sign}}]"""
        for (name in listOf("render", "sheet", "toast")) vm.press(call(name))
        withContext(Dispatchers.Main) {
            vm.run(vm.current.screen!!.body.single().commands("action")).join()
            vm.run(vm.sheet!!.second.objects("body").single().commands("action")).join()
        }
        assertEquals(listOf("render", "sheet", "toast"), names())
        assertEquals(0, key.prompts.get())
    }

    /** 확인 창 뒤에 이어 실행되는 것, 다른 화면을 연 뒤의 것도 실행하지 않는다. */
    @Test
    fun afterConfirmOrNavigateDoesNotRunIt() = runBlocking {
        val vm = open("stock/order")
        effects["ask"] = """[{"type":"call","name":"none","confirm":"할까요?"},$sign]"""
        effects["none"] = "[]"
        vm.press(call("ask"))
        withContext(Dispatchers.Main) { vm.answerConfirm(true) }
        until { "none" in names() }
        delay(200)
        effects["go"] = """[{"type":"navigate","route":"stock/other"},$sign]"""
        vm.press(call("go"))
        assertEquals("stock/other", vm.current.route)
        assertEquals(0, key.prompts.get())

        // 확인을 받고 부른 액션의 응답은 보통 응답이다
        vm.press(commands("""{"type":"call","name":"approve_begin","confirm":"보낼까요?"}"""))
        withContext(Dispatchers.Main) { vm.answerConfirm(true) }
        until { "approve_send" in names() }
        assertEquals(1, key.prompts.get())
    }

    @Test
    fun cancelSendsNothing() = runBlocking {
        key.answer = { ApprovalResult.Cancelled }
        open("stock/order").press(call("approve_begin"))
        assertEquals(1, key.prompts.get())
        assertEquals(listOf("approve_begin"), names())
    }

    @Test
    fun failureReasonIsSent() = runBlocking {
        key.answer = { ApprovalResult.Failed("changed") }
        open("stock/order").press(call("approve_begin"))
        assertEquals(Json.parseToJsonElement("""{"id":42,"error":"changed"}"""), actions.last()["args"])
    }

    @Test
    fun pressingTwiceShowsOnePrompt() = runBlocking {
        val finger = CompletableDeferred<ApprovalResult>()
        key.answer = { finger.await() }
        val vm = open("stock/order")
        val first = withContext(Dispatchers.Main) { vm.run(call("approve_begin"), origin = vm.current) }
        until { key.prompts.get() == 1 }
        vm.press(call("approve_begin"))
        finger.complete(ApprovalResult.Signed("sig"))
        first.join()
        assertEquals(1, key.prompts.get())
        assertEquals(1, names().count { it == "approve_send" })
    }

    /** 지문 창을 기다리는 동안 화면을 떠나면(뒤로 · 다른 탭) 보내지 않는다. */
    @Test
    fun leavingTheScreenSendsNothing() = runBlocking {
        val leave = listOf<(ServerScreenViewModel) -> Unit>({ it.back() }, { it.hidden() })
        for (go in leave) {
            actions.clear()
            val finger = CompletableDeferred<ApprovalResult>()
            key.answer = { finger.await() }
            key.prompts.set(0)
            val vm = open("stock")
            vm.press(commands("""{"type":"navigate","route":"stock/order"}"""))
            val job = withContext(Dispatchers.Main) { vm.run(call("approve_begin"), origin = vm.current) }
            until { key.prompts.get() == 1 }
            withContext(Dispatchers.Main) { go(vm) }
            finger.complete(ApprovalResult.Signed("sig"))
            job.join()
            assertEquals(listOf("approve_begin"), names())
        }
    }

    /** 응답을 못 받으면 액션을 다시 보내지 않고, 알린 뒤 화면을 새로 받는다. */
    @Test
    fun lostResponseReloadsWithoutResending() = runBlocking {
        effects.remove("approve_send")
        val vm = open("stock/order")
        val before = screens.get()
        vm.press(call("approve_begin"))
        assertEquals(listOf("approve_begin", "approve_send"), names())
        assertEquals(before + 1, screens.get())
        assertNotNull(vm.current.screen)
        Unit
    }
}
