package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.griffin.Choice
import com.stellaforge.moonlet.core.griffin.ComposerSpec
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 알파 새 세션 화면(DV-804): 동작은 SDUI 새 세션 액션 그대로 — 글·파일·고른 칩을 form으로 싣고, 돌아온 명령은 스택에. */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinNewTest {
    private val data = GriffinNew(
        title = "새 세션", subtitle = "moonlet",
        agents = listOf(Choice("claude", "Claude Code"), Choice("codex", "Codex")), agent = "claude", draft = true,
        composer = ComposerSpec(placeholder = "무엇을 할까요?", value = "https://moonlet.example/tf/LEADER-1 "),
        start = JsonObject(mapOf("r" to JsonPrimitive(1), "tf" to JsonPrimitive("LEADER-1"))),
    )

    private class Repo(var data: GriffinNew) : GriffinRepository {
        var loads = 0
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>) = data.also { loads++ }
    }

    private class Calls {
        val actions = mutableListOf<Triple<String, JsonObject, Map<String, JsonElement>>>()
        val ran = mutableListOf<List<JsonObject>>()
        var reply: List<JsonObject> = emptyList()
    }

    private fun state(repo: Repo, calls: Calls) = GriffinNewState(repo, mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined),
        action = { name, args, form -> calls.actions += Triple(name, args, form); calls.reply }, run = { calls.ran += it })

    private fun cmd(type: String, vararg kv: Pair<String, String>) =
        JsonObject(mapOf("type" to JsonPrimitive(type)) + kv.associate { (k, v) -> k to JsonPrimitive(v) })

    @Test
    fun prefillsOnceAndSendsStartWithTheFormAndHandsCommandsToTheStack() = runBlocking {
        val repo = Repo(data)
        val calls = Calls()
        val s = state(repo, calls)
        s.load()
        assertEquals("https://moonlet.example/tf/LEADER-1 ", s.text.text, "서버가 채울 글(링크 + 빈칸)")
        s.text = TextFieldValue("고쳐 줘")
        s.load()
        assertEquals("고쳐 줘", s.text.text, "다시 받아도 쓰던 글 그대로")
        calls.reply = listOf(cmd("back"), cmd("navigate", "route" to "admin.cc/session"))
        s.send()
        val (name, args, form) = calls.actions.single()
        assertEquals("start" to data.start, name to args)
        assertEquals(JsonPrimitive("고쳐 줘"), form["text"])
        assertEquals(JsonPrimitive("claude"), form["backend"])
        assertEquals(JsonArray(emptyList()), form["files"])
        assertEquals(listOf(calls.reply), calls.ran, "세션 열기는 SDUI 화면처럼 스택이 한다")
    }

    /**
     * 보내기(LEADER-741): 누르자마자 입력창이 비고 보낸 글·파일이 말풍선이 된다. 세션이 열리면 대화가 그 말풍선·상단 바·입력창을 이어 받아
     * 첫 프레임부터 그린다(뼈대 없음). 첫 받기가 끝나면 말풍선은 서버의 첫 메시지 줄로 바뀐다.
     */
    @Test
    fun sendShowsBubbleAndSessionPicksItUp() = runBlocking {
        val calls = Calls().apply { reply = listOf(cmd("back"), cmd("navigate", "route" to "admin.cc/session")) }
        val s = state(Repo(data), calls).also { it.load() }
        s.text = TextFieldValue("고쳐 줘")
        s.files += ComposerFile("k", "shot.png", "image/png", fileId = "f1")
        s.focused = true
        s.send()
        assertEquals("", s.text.text, "입력창이 빈다")
        assertTrue(s.files.isEmpty())
        val sent = assertNotNull(s.sent)
        assertEquals("고쳐 줘" to listOf("shot.png"), sent.text to sent.files.map { it.name })
        val h = assertNotNull(s.handoff())
        var asked = 0
        val repo = object : GriffinRepository by Repo(data) {
            override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView {
                asked++
                assertNull(since, "넘겨받은 첫 화면은 서버 것이 아니다 — 전체를 받는다")
                return GriffinView(id = sid, title = "버그 고치기", subtitle = "moonlet")
            }
        }
        val session = GriffinSession(repo, 5, CoroutineScope(Dispatchers.Unconfined)).apply { seed(h) }
        val v = assertNotNull(session.view, "첫 프레임부터 그린다(뼈대 없음)")
        assertEquals("새 세션" to "moonlet", v.title to v.subtitle, "서버가 주기 전 상단 바는 새 세션 화면 글 그대로")
        assertEquals(listOf(sent.key), session.pending.map { it.key }, "같은 말풍선")
        assertEquals(1, session.focusAsks, "키보드가 열려 있었으면 대화 입력창도 바로 포커스")
        assertTrue(session.composerOpen, "펼친 입력창으로 보냈으면 대화 입력창도 펼친 채 시작(접혔다 펼쳐지며 튀지 않게)")
        session.load()
        assertEquals(1, asked)
        assertEquals("버그 고치기", session.view?.title, "제목이 세션 제목으로")
        assertTrue(session.pending.isEmpty(), "서버의 첫 메시지 줄이 대신한다")
    }

    /** 시작 실패(LEADER-741): 말풍선을 거두고 글·파일을 입력창에 되돌린 뒤 알림. 새 세션 화면 그대로. */
    @Test
    fun failedStartPutsTextAndFilesBack() = runBlocking {
        val s = GriffinNewState(Repo(data), mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined),
            action = { _, _, _ -> throw ApiException(400, "레포를 골라 주세요") }, run = { error("안 부름") })
        s.load()
        s.text = TextFieldValue("고쳐 줘")
        s.files += ComposerFile("k", "shot.png", "image/png", fileId = "f1")
        val toasts = mutableListOf<String>()
        val job = launch(Dispatchers.Unconfined) { s.toasts.collect { toasts += it } }
        s.send()
        assertNull(s.sent)
        assertNull(s.handoff())
        assertEquals("고쳐 줘", s.text.text)
        assertEquals(listOf("shot.png"), s.files.map { it.name })
        assertEquals(listOf("레포를 골라 주세요"), toasts)
        job.cancel()
    }

    @Test
    fun reloadIsHandledHereAndOtherCommandsGoToTheStack() = runBlocking {
        val repo = Repo(data)
        val calls = Calls()
        val s = state(repo, calls)
        s.load()
        calls.reply = listOf(cmd("toast", "message" to "바꿨어요"), cmd("reload"))
        s.call("switch_repo", JsonObject(mapOf("branch" to JsonPrimitive("dev"))))
        assertEquals(2, repo.loads, "reload = 이 화면 데이터를 다시 받는다")
        assertEquals(listOf(listOf(cmd("toast", "message" to "바꿨어요"))), calls.ran)
    }

    @Test
    fun tappingAnAgentChipTellsTheServerDraft() {
        val repo = Repo(data)
        val calls = Calls().apply { reply = listOf(cmd("reload")) }
        val s = state(repo, calls).also { runBlocking { it.load() } }
        repo.data = data.copy(agent = "codex")
        val scene = ImageComposeScene(360, 780, Density(1f)) {
            MoonletTheme { GriffinNewScreen(s, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
        }
        try {
            scene.render(0)
            // 둘째 칩(Codex)의 자리를 찾아 누른다: 칩 줄은 위에서 첫 줄, 왼쪽 칩(Claude Code) 오른쪽
            var t = 0L
            for (y in 40..300 step 6) {
                if (calls.actions.isNotEmpty()) break
                val at = Offset(175f, y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000)
                t += 400
            }
        } finally {
            scene.close()
        }
        val (name, _, form) = calls.actions.firstOrNull() ?: error("칩을 누르지 못했어요")
        assertEquals("draft", name)
        assertEquals(JsonPrimitive("codex"), form["backend"])
        assertTrue(repo.loads >= 2, "draft 뒤 데이터를 다시 받아 아랫줄 칩을 바꾼다")
        assertEquals("codex", s.shownAgent, "다시 받은 뒤엔 서버가 기억한 에이전트")
    }
}
