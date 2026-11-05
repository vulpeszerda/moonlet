package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * 화면 맨 아래 고정 입력창(렌더러 8 composer, 설계 AR-30 11.2 · LEADER-441).
 * 폰 360×640dp, 떠 있는 탭 바 76dp(#181). 입력창 줄(높이 약 56dp)의 가운데는 아래에서 76 + 8 + 28dp.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ComposerTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면이 내려 주는 모양(본문만 줄임)
    private fun session(disabled: Boolean = false, lines: Int = 3) = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,
           "body":[${(1..lines).joinToString(",") { """{"type":"text","text":"줄 $it"}""" }}],
           "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"
                       ${if (disabled) ""","disabled":true,"hint":"끝난 세션이에요"""" else ""}}}""",
    )

    private class Run(val scene: ImageComposeScene, val sent: MutableList<String>, val form: MutableMap<String, JsonElement>)

    private fun run(
        screen: () -> UiScreen,
        text: String = "",
        enterToSend: Boolean = true,
        listState: LazyListState = LazyListState(),
        heightDp: Int = HEIGHT,
        block: Run.() -> Unit,
    ) {
        val sent = mutableListOf<String>()
        val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive(text))
        val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> c.forEach { sent += it["name"]!!.jsonPrimitive.content } },
                                onEdit = { id, v -> form[id] = v })
        val scene = ImageComposeScene(WIDTH, heightDp, Density(1f)) {
            MoonletTheme {
                CompositionLocalProvider(LocalBottomBarInset provides BAR.dp) {
                    val s = screen()
                    if (enterToSend) {
                        ServerScreenContent(s, s.title, scope, listState, loading = false, error = null, onRefresh = {}, onBack = {})
                    } else {
                        ScreenComposer(s.composer!!, scope, enterToSend = false)
                    }
                }
            }
        }
        try {
            frames(scene)
            Run(scene, sent, form).block()
        } finally {
            scene.close()
        }
    }

    private fun frames(scene: ImageComposeScene) {
        for (f in 0 until 30) scene.render(f * 16_000_000L)
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    private fun Run.key(shift: Boolean) {
        for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
            scene.sendKeyEvent(KeyEvent(Key.Enter, type, codePoint = '\n'.code, isShiftPressed = shift))
        }
        frames(scene)
    }

    private val rowY = (HEIGHT - BAR - 8 - 28).toFloat()

    @Test
    fun sendButtonSitsAboveTheTabBar() {
        // 사람이 누르는 자리: 오른쪽 끝 보내기 버튼(본문 좌우 20dp 안쪽, 버튼 48dp)
        run({ session() }, text = "안녕") {
            tap(WIDTH - 20f - 24f, rowY)
            assertEquals(listOf("send"), sent)
            // 탭 바 자리(아래 76dp)를 눌러도 보내지 않는다 — 입력창이 탭 바에 가리지 않고 그 위에 있다
            tap(WIDTH - 20f - 24f, HEIGHT - BAR / 2f)
            assertEquals(listOf("send"), sent)
        }
    }

    @Test
    fun emptyOrDisabledDoesNotSend() {
        run({ session() }, text = "  ") {
            tap(WIDTH - 44f, rowY)
            assertTrue(sent.isEmpty())
        }
        run({ session(disabled = true) }, text = "안녕") {
            tap(WIDTH - 44f, rowY)
            assertTrue(sent.isEmpty())
        }
    }

    @Test
    fun desktopEnterSendsShiftEnterAddsLine() {
        run({ session() }, text = "안녕") {
            tap(100f, rowY) // 입력창을 눌러 포커스
            key(shift = true)
            assertTrue(sent.isEmpty())
            assertEquals("안녕\n", form["msg"]!!.jsonPrimitive.content)
            key(shift = false)
            assertEquals(listOf("send"), sent)
            assertEquals("안녕\n", form["msg"]!!.jsonPrimitive.content) // Enter는 줄바꿈을 넣지 않는다
        }
    }

    @Test
    fun phoneEnterIsNewLine() {
        run({ session() }, text = "안녕", enterToSend = false) {
            tap(100f, 36f)
            key(shift = false)
            assertTrue(sent.isEmpty())
            assertEquals("안녕\n", form["msg"]!!.jsonPrimitive.content)
        }
    }

    @Test
    fun keyboardUpKeepsComposerVisible() {
        // 키보드(약 300dp)가 올라온 폰: 보이는 높이가 줄어도 입력창은 맨 아래 보이는 자리에 있다
        val h = HEIGHT - 300
        run({ session(lines = 40) }, text = "안녕", heightDp = h) {
            tap(WIDTH - 44f, (h - BAR - 8 - 28).toFloat())
            assertEquals(listOf("send"), sent)
        }
    }

    @Test
    fun followsBottomUnlessScrolledUp() {
        var lines by mutableStateOf(40)
        val list = LazyListState()
        run({ session(lines = lines) }, listState = list) {
            assertFalse(list.canScrollForward, "처음 열면 맨 아래")
            lines = 45
            frames(scene)
            assertFalse(list.canScrollForward, "새 내용이 오면 따라간다")

            runBlocking { list.scrollToItem(0) } // 사용자가 위로 올려 둠
            frames(scene)
            lines = 50
            frames(scene)
            assertEquals(0, list.firstVisibleItemIndex, "위로 올려 둔 동안은 그대로")

            runBlocking { list.scrollToItem(49, 1_000_000) } // 다시 맨 아래까지 내림
            frames(scene)
            lines = 55
            frames(scene)
            assertFalse(list.canScrollForward, "다시 따라간다")
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 76
    }
}
