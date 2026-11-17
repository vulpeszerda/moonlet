package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.griffin.Choice
import com.stellaforge.moonlet.core.griffin.ComposerSpec
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject

/**
 * 새 세션 화면·SDUI 대화 화면도 입력창 높이가 바뀐 그 프레임에 목록 아래 여백이 따라온다(issue #643, 대화 화면은 #599).
 * 입력창 높이는 화면 틀에 알리는 스낵바 자리([SnackbarSpot.composerHeight])로 읽는다 — 그것은 그 프레임 배치 뒤에 적히니,
 * 목록이 한 프레임 늦으면 바뀐 프레임에 둘이 어긋난다. 바꾼 뒤 한 프레임만 그리고 목록 끝 여백 = 입력창 + 12dp인지 본다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ComposerFrameTest {
    private val json = Json { ignoreUnknownKeys = true }

    /** 서버 cc.session 모양: 대화 · (있으면) 입력창 위 tf 진행 띠(dock) · 입력창 */
    private fun chat(dock: Boolean) = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":false,
           "body":[${(1..40).joinToString(",") { """{"type":"text","text":"줄 $it"}""" }}],
           ${if (dock) """"dock":{"type":"column","children":[{"type":"text","text":"LEADER-589 키보드 여백 고치기"},{"type":"text","text":"구축 · DV-59x — 처리 중"}]},""" else ""}
           "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    @Test
    fun sduiChatListFollowsComposerInSameFrame() {
        var screen by mutableStateOf(chat(dock = false))
        val list = LazyListState(10)
        val spot = SnackbarSpot()
        check(list, spot, step = { f -> screen = chat(dock = f % 2 == 0) }) {
            val scope = remember { RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> }) }
            ServerScreenContent(screen, screen.title, scope, list, loading = false, error = null, onBack = null)
        }
    }

    private class Repo(val data: GriffinNew) : GriffinRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>) = data
    }

    @Test
    fun newSessionListFollowsComposerInSameFrame() {
        val data = GriffinNew(title = "새 세션", subtitle = "moonlet", agents = listOf(Choice("claude", "Claude Code")), agent = "claude",
            draft = true, composer = ComposerSpec(placeholder = "무엇을 할까요?"), start = JsonObject(emptyMap()))
        val s = GriffinNewState(Repo(data), mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined),
            action = { _, _, _ -> emptyList() }, run = {})
        runBlocking { s.load() }
        val list = LazyListState()
        val spot = SnackbarSpot()
        // 파일을 붙이면 입력창 위에 파일 줄이 생기고, 떼면 없어진다
        check(list, spot, step = { f ->
            if (f % 2 == 0) s.files += ComposerFile("k$f", "shot.png", "image/png", fileId = "f$f") else s.files.clear()
        }) {
            GriffinNewScreen(s, emptyFlow(), list, onBack = {}, onOpenLink = {}, live = false)
        }
    }

    private fun check(list: LazyListState, spot: SnackbarSpot, step: (Int) -> Unit, content: @Composable () -> Unit) {
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme { CompositionLocalProvider(LocalSnackbar provides spot) { content() } }
        }
        try {
            var t = 0L
            repeat(10) { scene.render(t); t += FRAME }
            val heights = mutableSetOf(spot.composerHeight.value)
            for (f in 0 until 4) {
                step(f)
                scene.render(t); t += FRAME
                val composer = spot.composerHeight.value
                heights += composer
                assertEquals(composer + 28f, list.layoutInfo.afterContentPadding.toFloat(), "${f + 1}번째 바꾼 그 프레임: 목록 끝 여백 = 입력창 + fade 위 여백 28dp")
            }
            assertTrue(heights.size >= 2, "입력창 높이가 실제로 바뀌었다: $heights")
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 780
        const val FRAME = 16_000_000L
    }
}
