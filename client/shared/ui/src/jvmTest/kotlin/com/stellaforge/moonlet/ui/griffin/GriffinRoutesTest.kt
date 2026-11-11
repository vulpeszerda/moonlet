package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.filterIsInstance
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 알파가 어느 그리핀 route를 네이티브로 그리는지(DV-804) — 모르는 route는 SDUI로 떨어진다. */
class GriffinRoutesTest {
    @Test
    fun listRoutesAreNativeAndUnknownRoutesFallBackToSdui() {
        assertEquals(emptyMap(), griffinListParams("admin.cc", emptyMap()))
        assertEquals(mapOf("r" to "1"), griffinListParams("admin.cc/repo", mapOf("r" to "1", "pages" to "2")))
        assertNull(griffinListParams("admin.cc/repo", emptyMap()), "레포도 backend도 없는 옛 링크는 SDUI")
        assertEquals(mapOf("archive" to "1"), griffinListParams("admin.cc/archive", emptyMap()))
        assertEquals(mapOf("b" to "openrouter", "archive" to "1"), griffinListParams("admin.cc/archive", mapOf("b" to "openrouter")))
        assertNull(griffinListParams("admin.cc/some-new-screen", emptyMap()))
        assertNull(griffinListParams("tf/ticket", mapOf("t" to "DV-1")))
    }

    @Test
    fun archiveReopenOpensTheConversation() = runBlocking {
        val open = GriffinDo(route = "admin.cc/session", params = mapOf("s" to "1"))
        val repo = object : GriffinRepository {
            val asked = mutableListOf<Map<String, String>>()
            override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
            override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult(toast = "다시 열었어요", open = open)
            override suspend fun list(params: Map<String, String>, q: String) = GriffinList(title = "보관함").also { asked += params }
        }
        val state = GriffinListState(repo, mapOf("archive" to "1"), CoroutineScope(Dispatchers.Unconfined))
        state.load()
        assertEquals(listOf(mapOf("archive" to "1")), repo.asked)
        state.op(1, "reopen", JsonObject(mapOf("from" to JsonPrimitive("archive"))))
        val event = withTimeout(2_000) { state.events.filterIsInstance<GriffinListEvent.Open>().first() }
        assertEquals(open, event.action)
    }
}
