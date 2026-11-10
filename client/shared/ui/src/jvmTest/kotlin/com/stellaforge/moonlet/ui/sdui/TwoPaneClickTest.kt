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
            PaneStrip(listOf(list, detail)) { screen, role ->
                if (role == PaneRole.Left) {
                    CompositionLocalProvider(LocalOpenedLink provides ("admin.cc/session" to mapOf("s" to "2"))) {
                        ServerScreenContent(list, list.title, listScope, LazyListState(), loading = false, error = null, onBack = null)
                    }
                } else {
                    ServerScreenContent(screen, screen.title, detailScope, LazyListState(), loading = false, error = null, onBack = null,
                        onClose = { run.closed++ })
                }
            }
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
     * 왼쪽 칸 접기(LEADER-691 → LEADER-692 → LEADER-696): 오른쪽 칸 머리 줄 맨 왼쪽 접기 아이콘을 누르면 왼쪽 칸이 남김없이 사라지고(세로 띠 없음)
     * 오른쪽 칸이 본문 칸을 다 쓴다. 같은 자리에 나온 ←(숨은 왼쪽 칸 보이기)를 누르면 다시 펼쳐진다.
     */
    @Test
    fun toggleHidesLeftPaneWithoutStripAndExpandsAgain() {
        var collapsed by mutableStateOf(false)
        var detailLeft = -1f
        val scene = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme {
                val listScope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
                val detailScope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
                PaneStrip(listOf(list, detail), folded = collapsed) { screen, role ->
                    if (screen === list) {
                        ServerScreenContent(list, list.title, listScope, LazyListState(), loading = false, error = null, onBack = null)
                    } else {
                        val header = paneHeader(role, 1)
                        Box(Modifier.onGloballyPositioned { detailLeft = it.positionInRoot().x }) {
                            ServerScreenContent(detail, detail.title, detailScope, LazyListState(), loading = false, error = null,
                                onBack = if (header.back == PaneBack.Unfold) ({ collapsed = false }) else null,
                                onClose = {}, onFold = if (header.fold) ({ collapsed = true }) else null)
                        }
                    }
                }
            }
        }
        var t = 1_000L
        fun settle() {
            repeat(30) { scene.render(t * 1_000_000L); t += 16 }
        }
        // 오른쪽 칸 머리 줄 맨 왼쪽 아이콘(칸 시작 + 본문 여백 안쪽 48dp 칸)을 누른다
        fun tapToggle(paneLeft: Float) {
            val before = collapsed
            for (cy in listOf(28f, 36f, 44f)) for (dx in listOf(19f, 27f, 35f)) {
                if (collapsed == before) {
                    scene.tap(Offset(paneLeft + dx, cy), t)
                    t += 200
                }
            }
        }
        try {
            settle()
            assertEquals(361f, detailLeft, "펼침: 오른쪽 칸은 왼쪽 칸 360 + 선 1 뒤에서 시작")
            tapToggle(361f)
            assertTrue(collapsed, "아이콘 누름 → 접힘")
            settle()
            assertEquals(0f, detailLeft, "접힘: 띠도 선도 없이 오른쪽 칸이 본문 칸 맨 왼쪽부터")
            tapToggle(0f)
            assertTrue(!collapsed, "같은 아이콘 → 펼침")
            settle()
            assertEquals(361f, detailLeft)
        } finally {
            scene.close()
        }
    }

    /**
     * 두 칸 폭 조절(LEADER-692): 경계(보이는 선보다 넓은 잡는 영역)를 마우스로 끌면 왼쪽 칸 폭이 따라 바뀌고,
     * 양쪽 칸은 [PANE_MIN] 아래로 줄지 않는다. 끌기를 마치면 한 번 알린다(기기에 남기려고).
     */
    @Test
    fun dragBorderResizesWithinMinimums() {
        var width by mutableStateOf(LIST_PANE)
        var done = 0
        var detailLeft = -1f
        val scene = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme {
                val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
                PaneStrip(listOf(list, detail), listWidth = width, onResize = { width = it }, onResizeDone = { done++ }) { screen, _ ->
                    if (screen === list) {
                        ServerScreenContent(list, list.title, scope, LazyListState(), loading = false, error = null, onBack = null)
                    } else {
                        Box(Modifier.onGloballyPositioned { detailLeft = it.positionInRoot().x }) {
                            ServerScreenContent(detail, detail.title, scope, LazyListState(), loading = false, error = null, onBack = null)
                        }
                    }
                }
            }
        }
        var t = 1_000L
        fun settle() {
            repeat(30) { scene.render(t * 1_000_000L); t += 16 }
        }
        fun drag(fromX: Float, toX: Float) {
            val y = 300f
            scene.sendPointerEvent(PointerEventType.Move, Offset(fromX, y), timeMillis = t)
            scene.sendPointerEvent(PointerEventType.Press, Offset(fromX, y), timeMillis = t + 10)
            t += 20
            for (i in 1..10) {
                scene.sendPointerEvent(PointerEventType.Move, Offset(fromX + (toX - fromX) * i / 10, y), timeMillis = t)
                scene.render(t * 1_000_000L)
                t += 16
            }
            scene.sendPointerEvent(PointerEventType.Release, Offset(toX, y), timeMillis = t)
            t += 16
            settle()
        }
        try {
            settle()
            assertEquals(361f, detailLeft)
            // 선(360)에서 4px 왼쪽을 잡아 끈다 — 보이는 선 위가 아니어도 잡힌다
            drag(356f, 556f)
            assertEquals(561f, detailLeft, "200 오른쪽으로 끔 → 왼쪽 칸 560")
            assertEquals(1, done, "끌기를 마치면 한 번 알림")
            drag(556f, 1090f)
            assertEquals(W - PANE_MIN.value + 1f, detailLeft, "오른쪽 칸 최소 280")
            drag(W - PANE_MIN.value - 4f, 10f)
            assertEquals(PANE_MIN.value + 1f, detailLeft, "왼쪽 칸 최소 280")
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
