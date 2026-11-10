package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

/**
 * 넓은 창 두 칸(DV-655)을 실제로 눌러 본다: 오른쪽 칸이 열려 있어도 왼쪽 목록 줄이 눌리고(그 줄의 화면을 연다),
 * 오른쪽 칸 머리 줄 맨 끝 ×가 칸을 닫는다. 오른쪽 칸에 열린 줄은 accent_soft로 칠한다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class TwoPaneClickTest {
    private val json = Json { ignoreUnknownKeys = true }
    private fun row(s: String) =
        """{"type":"list_item","headline":"세션 $s","supporting":"moonlet","action":{"type":"navigate","route":"admin.cc/session","params":{"s":"$s"}}}"""
    private val list: UiScreen = json.decodeFromString(
        """{"route":"admin.cc","title":"그리핀","body":[{"type":"card","variant":"list","children":[${row("1")},${row("2")},${row("3")}]}]}""",
    )
    private val detail: UiScreen = json.decodeFromString(
        """{"route":"admin.cc/session","params":{"s":"2"},"title":"세션 2","body":[{"type":"text","text":"안녕"}]}""",
    )

    private val W = 1100
    private val H = 600

    private class Run(val commands: MutableList<JsonObject> = mutableListOf(), var closed: Int = 0)

    private fun scene(run: Run, colors: (MoonletColors) -> Unit = {}) = ImageComposeScene(W, H, Density(1f)) {
        MoonletTheme {
            colors(MoonletTheme.colors)
            val listScope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = { run.commands += it }, onEdit = { _, _ -> })
            val detailScope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
            ListDetailPanes(
                list = {
                    CompositionLocalProvider(LocalOpenedLink provides ("admin.cc/session" to mapOf("s" to "2"))) {
                        ServerScreenContent(list, list.title, listScope, LazyListState(), loading = false, error = null, onBack = null)
                    }
                },
                detail = {
                    ServerScreenContent(detail, detail.title, detailScope, LazyListState(), loading = false, error = null, onBack = null,
                        onClose = { run.closed++ })
                },
            )
        }
    }

    private fun ImageComposeScene.tap(at: Offset, t: Long) {
        sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
        sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
        render((t + 16) * 1_000_000L)
        sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
        render((t + 80) * 1_000_000L)
    }

    @Test
    fun listRowsStayClickableAndCloseClosesDetail() {
        val run = Run()
        val scene = scene(run)
        try {
            for (f in 0 until 30) scene.render(f * 16_000_000L) // 목록 칸이 줄어드는 움직임이 끝나게
            // 목록 칸(왼쪽 360dp) 안을 위에서부터 눌러 첫 줄을 찾는다
            var t = 1_000L
            var y = 40f
            while (run.commands.isEmpty() && y < H) {
                scene.tap(Offset(200f, y), t)
                t += 200
                y += 8f
            }
            val first = run.commands.firstOrNull()
            assertEquals("1", first?.let { it["params"].toString().let { p -> Regex("\"s\":\"(\\d)\"").find(p)?.groupValues?.get(1) } }, "첫 줄을 누름: $first")
            assertEquals("navigate", first!!["type"]!!.jsonPrimitive.content)

            // 오른쪽 칸 머리 줄 맨 끝의 × (위 16dp + 줄 높이 안, 오른쪽 끝 48dp 칸)
            var hit = false
            for (cy in listOf(28f, 36f, 44f)) for (cx in listOf(W - 40f, W - 32f, W - 24f)) {
                if (!hit) {
                    scene.tap(Offset(cx, cy), t)
                    t += 200
                    hit = run.closed > 0
                }
            }
            assertEquals(1, run.closed, "× 누름")
        } finally {
            scene.close()
        }
    }

    /**
     * 왼쪽 칸 접기(LEADER-691): 오른쪽 칸 머리 줄 맨 왼쪽 아이콘을 누르면 왼쪽 칸이 세로 띠로 접히고, 오른쪽 칸이 그만큼 넓어진다
     * (띠는 내용 위에 뜨지 않고 자리를 차지한다). 띠를 누르면 다시 펼쳐진다.
     */
    @Test
    fun toggleCollapsesLeftToStripAndStripExpands() {
        var collapsed by mutableStateOf(false)
        var detailLeft = -1f
        val scene = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme {
                val listScope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
                val detailScope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
                ListDetailPanes(
                    list = { ServerScreenContent(list, list.title, listScope, LazyListState(), loading = false, error = null, onBack = null) },
                    detail = {
                        Box(Modifier.onGloballyPositioned { detailLeft = it.positionInRoot().x }) {
                            ServerScreenContent(detail, detail.title, detailScope, LazyListState(), loading = false, error = null, onBack = null,
                                onClose = {}, pane = PaneToggle(collapsed) { collapsed = !collapsed })
                        }
                    },
                    strip = if (collapsed) ({ PaneStrip(list.title) { collapsed = false } }) else null,
                )
            }
        }
        var t = 1_000L
        fun settle() {
            repeat(30) { scene.render(t * 1_000_000L); t += 16 }
        }
        try {
            settle()
            assertEquals(361f, detailLeft, "펼침: 오른쪽 칸은 왼쪽 칸 360 + 선 1 뒤에서 시작")
            // 오른쪽 칸 머리 줄 맨 왼쪽 아이콘(칸 시작 + 본문 여백 안쪽 48dp 칸)
            for (cy in listOf(28f, 36f, 44f)) for (cx in listOf(380f, 388f, 396f)) {
                if (!collapsed) {
                    scene.tap(Offset(cx, cy), t)
                    t += 200
                }
            }
            assertTrue(collapsed, "아이콘 누름 → 접힘")
            settle()
            assertEquals(41f, detailLeft, "접힘: 오른쪽 칸은 띠 40 + 선 1 뒤에서 시작(띠가 자리를 차지)")

            // 띠 가운데를 누르면 펼친다
            scene.tap(Offset(20f, 300f), t)
            t += 200
            assertTrue(!collapsed, "띠 누름 → 펼침")
            settle()
            assertEquals(361f, detailLeft)
        } finally {
            scene.close()
        }
    }

    @Test
    fun openedRowIsTinted() {
        var colors: MoonletColors? = null
        val scene = scene(Run()) { colors = it }
        try {
            for (f in 0 until 30) scene.render(f * 16_000_000L)
            val bitmap = Bitmap.makeFromImage(scene.render(30 * 16_000_000L))
            // 목록 칸 x=300(글 오른쪽 빈 자리)을 위에서 아래로 훑어 accent_soft 띠를 찾는다
            val soft = colors!!.accentSoft.toArgb()
            val tinted = (0 until H).filter { bitmap.getColor(300, it) == soft }
            assertTrue(tinted.size in 40..80, "칠한 줄 높이: ${tinted.size}")
            // 칠한 띠는 둘째 줄 하나 — 그 위 줄(첫 줄)은 칠하지 않는다
            assertNotEquals(soft, bitmap.getColor(300, tinted.first() - 30))
            // 오른쪽 칸(x=800)에는 칠하지 않는다
            assertNotEquals(soft, bitmap.getColor(800, tinted.first() + 10))
        } finally {
            scene.close()
        }
    }
}
