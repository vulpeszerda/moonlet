package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import org.jetbrains.skia.Rect
import org.jetbrains.skia.Surface as SkSurface
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 세션 목록 거르기의 펼침 ↔ 접힘 전환(DV-576): 예전에는 돋보기 버튼이 한 프레임에 칸으로 툭 바뀌었다.
 * 이제 버튼 면이 그 자리에서 오른쪽으로 넓어지며 글칸·[X]가 나타나고, [X]를 누르면 거꾸로 좁아져 버튼으로 돌아간다.
 * 키보드와 함께 움직이는 자리 계산(searchBottom)은 [searchBottomFollowsKeyboard]에서 본다.
 * [MOONLET_UI_SNAPSHOT_DIR]이 있으면 전환 프레임을 이어 붙인 `search-open.{phone,dark.phone}.png`·`search-close…`를 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ScreenSearchAnimationTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py repo_sessions 모양(줄여서): 세션 카드 · fab · search
    private val screen = json.decodeFromString<UiScreen>(
        """{"route": "admin.cc/repo", "title": "moonlet", "search": {"placeholder": "세션 필터링"},
            "fab": {"type": "button", "label": "새 세션", "action": {"type": "navigate", "route": "admin.cc/new", "params": {"r": "1"}}},
            "body": [{"type": "card", "padding": "none", "spacing": "none", "children": [
              {"type": "list_item", "headline": "README 첫 줄 읽어 줘", "filter": "README 첫 줄 읽어 줘 moonlet",
               "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "2"}}}]}]}""",
    )

    private class Run(val scene: ImageComposeScene) {
        var t = 0L
        fun step(): Image = scene.render(t).also { t += FRAME }
        fun settle() = repeat(30) { step() }
        fun tap(x: Float, y: Float) {
            val at = Offset(x * DENSITY, y * DENSITY)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            scene.sendPointerEvent(PointerEventType.Release, at)
            // 데스크톱 마우스가 위에 머물면 면이 밝아진다(hover) — 손가락처럼 떼어 낸다
            scene.sendPointerEvent(PointerEventType.Move, Offset(WIDTH / 2f * DENSITY, 100f * DENSITY))
        }
    }

    private fun run(dark: Boolean, block: Run.() -> Unit) {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onRefresh = {}, onBack = null)
                    }
                }
            }
        }
        try {
            Run(scene).apply { settle() }.block()
        } finally {
            scene.close()
        }
    }

    /** 전환 한 번: 탭한 뒤 프레임마다 그림을 모은다(전환 250ms + 여유). */
    private fun Run.transition(x: Float, y: Float): List<Image> {
        tap(x, y)
        return List(TRANSITION_FRAMES) { step() }
    }

    /**
     * 다크에서 거르기 면의 오른쪽 끝(dp): 버튼 가운데 줄에서 면(surface_raised) 색인 가장 오른쪽 픽셀.
     * 다 펼친 칸 끝(276dp) 안쪽 약 16dp는 [X]의 그림자가 덮으므로 [OPEN_PROBE]dp까지만 본다.
     */
    private fun faceRight(image: Image): Int {
        val bitmap = Bitmap.makeFromImage(image)
        val y = (HEIGHT - BOTTOM - 28) * DENSITY
        val face = DarkMoonletColors.surfaceRaised.toArgb()
        val px = (EDGE * DENSITY until OPEN_PROBE * DENSITY).lastOrNull { bitmap.getColor(it, y) == face } ?: 0
        return px / DENSITY
    }

    @Test
    fun openAndCloseMoveThroughInBetweenWidths() {
        run(dark = true) {
            val closed = faceRight(step())
            assertTrue(closed in EDGE + 50..EDGE + 56, "닫힌 버튼은 56dp: $closed")
            val opening = transition((EDGE + 28).toFloat(), (HEIGHT - BOTTOM - 28).toFloat()).map(::faceRight)  // 돋보기 버튼
            val open = opening.last()
            assertTrue(open >= OPEN_PROBE - 2, "펼치면 [X] 앞까지 넓어진다: $open")
            assertTrue(opening.any { it in (closed + 30)..(open - 30) }, "펼치는 중간 폭을 지난다: $opening")
            assertTrue(opening.zipWithNext().all { (a, b) -> b >= a - 1 }, "펼치는 동안 좁아지지 않는다: $opening")

            val closing = transition((WIDTH - EDGE - 28).toFloat(), (HEIGHT - BOTTOM - 28).toFloat()).map(::faceRight)  // [X]
            assertEquals(closed, closing.last(), "다시 버튼 폭: $closing")
            assertTrue(closing.any { it in (closed + 30)..(open - 30) }, "접히는 중간 폭을 지난다: $closing")
            assertTrue(closing.zipWithNext().all { (a, b) -> b <= a + 1 }, "접히는 동안 넓어지지 않는다: $closing")
        }
    }

    /**
     * 키보드가 올라오는 동안 거르기 칸이 화면에서 있는 높이(화면 아래에서, dp) = 키보드 높이 + searchBottom 여백.
     * 탭 바(80dp)는 키보드가 뜨기 시작하자마자 치워지지만(barInset → 0), 칸은 버튼 자리에서 툭 떨어지지 않고
     * 키보드가 그 자리를 넘을 때부터 키보드 바로 위를 따라 올라간다.
     */
    @Test
    fun searchBottomFollowsKeyboard() {
        val bar = 80
        val rest = Space.LG.value + bar
        val heights = (0..300 step 10).map { ime ->
            val barInset = if (ime > 0) 0.dp else bar.dp  // 화면 틀은 키보드가 조금이라도 보이면 탭 바를 치운다
            ime + searchBottom(barInset, bar.dp, ime.dp).value
        }
        assertEquals(rest, heights.first(), "키보드 전: 버튼 자리")
        assertTrue(heights.zipWithNext().all { (a, b) -> b >= a }, "키보드를 따라 내려가지 않고 올라가기만 한다: $heights")
        assertTrue(heights.zipWithNext().all { (a, b) -> b - a <= 10f }, "한 걸음에 키보드보다 더 뛰지 않는다: $heights")
        assertEquals(300 + Space.SM.value, heights.last(), "키보드가 다 올라오면 바로 위 8dp")
    }

    @Test
    fun framesForReport() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return
        for (dark in listOf(false, true)) run(dark) {
            val before = step()
            val opening = transition((EDGE + 28).toFloat(), (HEIGHT - BOTTOM - 28).toFloat())
            val closing = transition((WIDTH - EDGE - 28).toFloat(), (HEIGHT - BOTTOM - 28).toFloat())
            val suffix = if (dark) "dark.phone" else "phone"
            File(dir, "png").mkdirs()
            File(dir, "png/search-open.$suffix.png").writeBytes(strip(listOf(before) + opening.filterIndexed { i, _ -> i in REPORT_FRAMES }))
            File(dir, "png/search-close.$suffix.png").writeBytes(strip(listOf(opening.last()) + closing.filterIndexed { i, _ -> i in REPORT_FRAMES }))
        }
    }

    /** 화면 아래 [CROP]dp만 잘라 위에서부터 시간 순으로 쌓는다(가로로 긴 칸이라 세로로 쌓아야 읽힌다). */
    private fun strip(frames: List<Image>): ByteArray {
        val w = WIDTH * DENSITY
        val h = CROP * DENSITY
        val surface = SkSurface.makeRasterN32Premul(w, h * frames.size + GAP * (frames.size - 1))
        surface.canvas.clear(0xFF888888.toInt())
        frames.forEachIndexed { i, image ->
            val y = (i * (h + GAP)).toFloat()
            surface.canvas.drawImageRect(image, Rect.makeXYWH(0f, (HEIGHT * DENSITY - h).toFloat(), w.toFloat(), h.toFloat()), Rect.makeXYWH(0f, y, w.toFloat(), h.toFloat()))
        }
        return surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
        const val EDGE = 20  // 화면 옆 여백
        const val BOTTOM = 16  // Space.LG — 버튼 아래 여백(탭 바·키보드 없음)
        const val OPEN_PROBE = WIDTH - EDGE - 56 - 8 - 20  // 다 펼친 칸 끝(276dp)에서 [X] 그림자 몫을 뺀 곳
        const val FRAME = 16_000_000L
        const val TRANSITION_FRAMES = 20
        /** 보고용 프레임: 탭 뒤 약 32·80·128·192·320ms. */
        val REPORT_FRAMES = setOf(1, 4, 7, 11, 19)
        const val CROP = 100
        const val GAP = 8
    }
}
