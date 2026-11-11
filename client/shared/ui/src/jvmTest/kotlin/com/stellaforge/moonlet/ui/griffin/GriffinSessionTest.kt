package com.stellaforge.moonlet.ui.griffin

import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.yield
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 네이티브 그리핀 대화 상태(LEADER-704): SDUI 화면과 같은 동작을 서버 동작(op)으로. */
class GriffinSessionTest {
    private class Repo(var view: GriffinView = GriffinView(id = 3, topics = listOf("admin.cc:s:3"))) : GriffinRepository {
        val ops = mutableListOf<Pair<String, JsonObject>>()
        var views = 0
        var result: (String) -> OpResult = { OpResult() }
        var fail: String? = null

        override suspend fun view(sid: Int, pages: Int): GriffinView {
            views++
            return view.copy(pages = pages)
        }

        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name to args
            fail?.let { throw ApiException(400, it) }
            return result(name)
        }
    }

    private fun session(repo: Repo) = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))

    @Test
    fun cancelWaitingPutsTheTextBackAfterTheDraft() {
        val repo = Repo().apply { result = { OpResult(text = "거둔 글") } }
        val s = session(repo)
        s.text = TextFieldValue("쓰던 글  ")
        s.cancelWaiting(2)
        assertEquals("cancel_waiting" to JsonObject(mapOf("id" to JsonPrimitive(2))), repo.ops.single())
        assertEquals("쓰던 글\n거둔 글", s.text.text) // 쓰던 글은 지우지 않고 그 뒤에 줄을 바꿔 붙인다(LEADER-700)
        assertEquals(s.text.text.length, s.text.selection.start)
        s.text = TextFieldValue("")
        s.cancelWaiting(1)
        assertEquals("거둔 글", s.text.text)
    }

    @Test
    fun sendCarriesStagedIdsAndClearsOnlyWhatWasSent() {
        val repo = Repo()
        val s = session(repo)
        s.text = TextFieldValue("안녕")
        s.files += ComposerFile("k1", "a.png", "image/png", fileId = "st_1")
        s.send()
        val (name, args) = repo.ops.single()
        assertEquals("send", name)
        assertEquals("안녕", args["text"]!!.jsonPrimitive.content)
        assertEquals("st_1", (args["files"] as JsonArray).single().jsonObject["file_id"]!!.jsonPrimitive.content)
        assertEquals("", s.text.text)
        assertTrue(s.files.isEmpty())
        assertTrue(repo.views >= 1) // 보낸 뒤 데이터를 다시 받는다
    }

    @Test
    fun failedSendKeepsTheDraft() {
        val repo = Repo().apply { fail = "세션 엔진이 꺼져 있어요" }
        val s = session(repo)
        s.text = TextFieldValue("지우면 안 되는 글")
        s.send()
        assertEquals("지우면 안 되는 글", s.text.text)
    }

    @Test
    fun opsWithConfirmAskFirst() {
        val repo = Repo()
        val s = session(repo)
        var asked: GriffinDo? = null
        val archive = GriffinDo(op = "archive", confirm = "보관할까요?")
        s.perform(archive) { asked = it }
        assertEquals(archive, asked)
        assertTrue(repo.ops.isEmpty())
        s.perform(archive, confirmed = true)
        assertEquals("archive", repo.ops.single().first)
    }

    @Test
    fun reloadsOnlyForItsTopics() = runBlocking {
        val repo = Repo()
        val s = session(repo)
        val flow = MutableSharedFlow<Set<String>>(extraBufferCapacity = 8)
        val job = launch(Dispatchers.Default) { s.run(flow) }
        // 받은 데이터(주제 목록)가 화면 상태에 들고 알림을 듣기 시작한 뒤에 보낸다 — 듣는 쪽이 없으면 SharedFlow는 알림을 버린다
        withTimeout(5_000) { while (s.view == null || flow.subscriptionCount.value < 1) yield() }
        flow.emit(setOf("admin.cc:s:99"))
        flow.emit(setOf("admin.cc:s:3"))
        withTimeout(5_000) { while (repo.views < 2) yield() }
        job.cancel()
        assertEquals(2, repo.views)
    }
}
