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
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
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
