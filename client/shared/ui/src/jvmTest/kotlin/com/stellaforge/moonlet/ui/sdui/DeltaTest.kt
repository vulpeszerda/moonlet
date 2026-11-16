package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.core.ui.SkeletonCache
import com.stellaforge.moonlet.core.ui.SkeletonStore
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.core.ui.fillSame
import com.stellaforge.moonlet.core.ui.haveOf
import com.stellaforge.moonlet.core.ui.skeletonOf
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.InetSocketAddress
import java.util.Collections
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * SDUI 부분 갱신(렌더러 21, 설계 AR-41): 앱이 가진 노드를 have로 보내고 서버의 same을 채운다 · 모르는 key면 have 없이 다시 받는다 ·
 * 기기 뼈대(AR-15)는 same을 채운 뒤에 저장한다 · load_more는 화면을 쌓지 않고 params만 바꿔 제자리에서 다시 받는다(LEADER-612).
 */
class DeltaTest {
    private val rows = (1..3).joinToString(",") { """{"type":"list_item","headline":"세션 $it","key":"s:$it","h":"h$it"}""" }
    private val full = """{"route":"r","title":"목록","body":[{"type":"card","variant":"list","key":"open","h":"g1","children":[$rows]}]}"""

    private fun screen(json: String) = Json { ignoreUnknownKeys = true }.decodeFromString(UiScreen.serializer(), json)

    @Test
    fun haveAndFill() {
        val prev = screen(full)
        assertEquals(mapOf("open" to "g1", "s:1" to "h1", "s:2" to "h2", "s:3" to "h3"), haveOf(prev))
        // 한 줄만 바뀐 응답: 부모는 오고 그 안의 같은 줄은 same
        val next = screen("""{"route":"r","title":"목록","body":[{"type":"card","variant":"list","key":"open","h":"g2","children":[
            {"type":"same","key":"s:1"},{"type":"same","key":"s:2"},{"type":"list_item","headline":"세션 3 · 새 답","key":"s:3","h":"h9"}]}]}""")
        val filled = fillSame(next, prev)!!
        val kids = filled.body[0]["children"]!!.let { it as kotlinx.serialization.json.JsonArray }.map { it.jsonObject }
        assertEquals(listOf("세션 1", "세션 2", "세션 3 · 새 답"), kids.map { it["headline"]!!.jsonPrimitive.content })
        // 통째로 same
        assertEquals(prev.body, fillSame(screen("""{"route":"r","title":"목록","body":[{"type":"same","key":"open"}]}"""), prev)!!.body)
        // 가진 것에 없는 key
        assertNull(fillSame(screen("""{"route":"r","body":[{"type":"same","key":"s:9"}]}"""), prev))
    }

    /** tf 묶음 카드(DV-934): column·card 자식(줄·선) 안의 same도 가진 노드로 채운다 — 카드 안 묶음 안 줄까지. */
    @Test
    fun fillSameInsideColumnAndCardChildren() {
        val prev = screen("""{"route":"tf","title":"TF","body":[{"type":"card","key":"node:a","h":"c1","children":[
            {"type":"row","key":"a/stats","h":"s1"},
            {"type":"column","key":"a/asks","h":"g1","children":[{"type":"row","key":"a/asks/X","h":"x1"},
              {"type":"divider","key":"a/asks/Y:line","h":"l1"},{"type":"row","key":"a/asks/Y","h":"y1"}]}]}]}""")
        val next = screen("""{"route":"tf","title":"TF","body":[{"type":"card","key":"node:a","h":"c2","children":[
            {"type":"same","key":"a/stats"},
            {"type":"column","key":"a/asks","h":"g2","children":[{"type":"same","key":"a/asks/X"},
              {"type":"divider","key":"a/asks/Z:line","h":"l2"},{"type":"row","key":"a/asks/Z","h":"z1"}]}]}]}""")
        val card = fillSame(next, prev)!!.body[0]
        fun kids(o: JsonObject) = (o["children"] as kotlinx.serialization.json.JsonArray).map { it.jsonObject }
        assertEquals(listOf("row", "column"), kids(card).map { it["type"]!!.jsonPrimitive.content })
        assertEquals("s1", kids(card)[0]["h"]!!.jsonPrimitive.content)
        assertEquals(listOf("x1", "l2", "z1"), kids(kids(card)[1]).map { it["h"]!!.jsonPrimitive.content })
    }

    private class Memory : SkeletonStore {
        val map = mutableMapOf<String, String>()
        override fun get(key: String) = map[key]
        override fun put(key: String, value: String) { map[key] = value }
    }

    /** 요청마다 본문(JSON 글)을 남기고, have가 있으면 [answer]가 주는 응답을, 없으면 전체를 준다. */
    private fun server(requests: MutableList<String>, answer: (String) -> String): HttpServer =
        HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString()
                requests += request
                val have = Json.parseToJsonElement(request).jsonObject["have"]?.jsonObject.orEmpty()
                val bytes = (if (have.isEmpty()) full else answer(request)).encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }

    @Test
    fun sameFilledBeforeSkeletonSaved() = runBlocking {
        val requests = Collections.synchronizedList(mutableListOf<String>())
        val http = server(requests) { """{"route":"r","title":"목록","body":[{"type":"same","key":"open"}]}""" }
        try {
            val store = Memory()
            val repo = ServerUiRepository(MoonletApi("http://127.0.0.1:${http.address.port}", tokenProvider = { null }), SkeletonCache(store))
            val first = repo.screen("r", emptyMap())
            val again = repo.screen("r", emptyMap(), first)
            assertTrue("\"have\":{\"open\":\"g1\"" in requests[1], requests[1])
            assertEquals(first.body, again.body)
            // 뼈대는 채운 화면 모양(목록 카드) — same을 그대로 저장했으면 글자 줄("t")이 된다
            assertEquals(skeletonOf(first), repo.skeleton("r"))
            assertEquals(listOf("c3"), repo.skeleton("r"))
        } finally {
            http.stop(0)
        }
    }

    @Test
    fun unknownKeyRefetchesWhole() = runBlocking {
        val requests = Collections.synchronizedList(mutableListOf<String>())
        val http = server(requests) { """{"route":"r","title":"목록","body":[{"type":"same","key":"nope"}]}""" }
        try {
            val repo = ServerUiRepository(MoonletApi("http://127.0.0.1:${http.address.port}", tokenProvider = { null }), SkeletonCache(Memory()))
            val first = repo.screen("r", emptyMap())
            val again = repo.screen("r", emptyMap(), first)
            assertEquals(3, requests.size)
            assertTrue("\"have\"" !in requests[2] || "\"have\":{}" in requests[2], requests[2])
            assertEquals(first.body, again.body)
        } finally {
            http.stop(0)
        }
    }

    @Test
    fun loadMoreRefetchesInPlace() = runBlocking {
        val requests = Collections.synchronizedList(mutableListOf<String>())
        val http = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/ui/screen") { ex ->
                val request = ex.requestBody.readBytes().decodeToString()
                requests += request
                val pages = Json.parseToJsonElement(request).jsonObject["params"]!!.jsonObject["pages"]?.jsonPrimitive?.content ?: "1"
                val older = if (pages == "2") """{"type":"text","text":"옛 대화","key":"ev:1","h":"o1"},""" else ""
                val body = """{"route":"admin.cc/session","params":{"s":"2","pages":"$pages"},"title":"세션","body":[
                    {"type":"load_more","key":"more","params":{"pages":"${pages.toInt() + 1}"},"label":"이전 보기",
                     "fallback":{"type":"button","label":"이전 보기"}},$older{"type":"text","text":"새 대화","key":"ev:2","h":"n1"}]}"""
                val bytes = body.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        try {
            val api = MoonletApi("http://127.0.0.1:${http.address.port}", tokenProvider = { null })
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(api, SkeletonCache(Memory())), "admin.cc/session") }
            suspend fun until(check: () -> Boolean) = withTimeout(10_000) { while (!withContext(Dispatchers.Main) { check() }) delay(20) }
            until { vm.current.screen != null }
            val more: JsonObject = withContext(Dispatchers.Main) { vm.current.screen!!.body.first() }
            withContext(Dispatchers.Main) {
                vm.loadMore(vm.current, more)
                assertEquals("more", vm.current.more)
                vm.loadMore(vm.current, more) // 받는 동안 또 불러도 한 번만
            }
            until { vm.current.more == null }
            withContext(Dispatchers.Main) {
                assertEquals(1, vm.stack.size) // 화면을 쌓지 않는다(LEADER-612)
                assertEquals("2", vm.current.params["pages"])
                assertEquals(listOf("more", "ev:1", "ev:2"), vm.current.screen!!.body.map { it["key"]!!.jsonPrimitive.content })
            }
            assertEquals(2, requests.size)
            assertTrue("\"pages\":\"2\"" in requests[1] && "\"ev:2\":\"n1\"" in requests[1], requests[1])
        } finally {
            http.stop(0)
        }
    }

    @Test
    fun bodyKeysFallBackToIndex() {
        val body = screen("""{"route":"r","body":[{"type":"text","key":"a"},{"type":"text"},{"type":"text","key":"a"},{"type":"text","key":"#x"}]}""").body
        assertEquals(listOf("a", "#1", "#2", "#3"), bodyKeys(body))
    }
}
