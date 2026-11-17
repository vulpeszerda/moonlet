package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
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
import com.stellaforge.moonlet.ui.common.LocalKeyboardInsets
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import org.jetbrains.skia.Rect
import org.jetbrains.skia.Surface as SkSurface
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 그리핀 카드 입력창의 접힘 ↔ 펼침 전환(LEADER-545): 포커스가 들어오면 한 줄 알약이 두 줄 카드로, 빠지면 다시 한 줄로 —
 * 예전에는 한 프레임에 툭 바뀌었다. 이제 약 200ms 동안 카드 높이가 이어서 바뀌고 아랫줄 도구가 흐려졌다 나타난다.
 * [MOONLET_UI_SNAPSHOT_DIR]이 있으면 전환 프레임을 이어 붙인 `composer-open.{phone,dark.phone}.png`·`composer-close…`를 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ComposerOpenAnimationTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면(렌더러 12) 모양: 카드 입력창 + [+] + 모델·브랜치 칩
    private val screen = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,
           "body":[${(1..8).joinToString(",") { """{"type":"text","text":"$it. 배포 대기를 풀고 바로 다시 시도할게요."}""" }}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요",
                       "attach":{"type":"image_picker","id":"files","label":"파일 붙이기","max":20,"value":[],"accept":"any","upload":"upload"},
                       "tools":[{"type":"button","label":"opus · 중간","variant":"tonal","action":{"type":"sheet","title":"모델 선택","body":[]}},
                                {"type":"button","label":"moonlet/3","variant":"tonal","action":{"type":"sheet","title":"브랜치","body":[]}}]}}""",
    )

    // 아랫줄([+]·칩)이 없는 입력창(LEADER-876 — tf 모듈 대화처럼 placeholder만 받은 카드 입력창)
    private val barless = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"4"},"title":"세션","stick_bottom":true,
           "body":[{"type":"text","text":"줄 1"}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    // 칩 하나만 있는 입력창 — 아랫줄이 있으니 지금처럼 펼친다
    private val oneChip = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"5"},"title":"세션","stick_bottom":true,
           "body":[{"type":"text","text":"줄 1"}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요",
                       "tools":[{"type":"button","label":"opus · 중간","variant":"tonal","action":{"type":"sheet","title":"모델 선택","body":[]}}]}}""",
    )

    private class Run(val scene: ImageComposeScene, val keyboard: MutableState<Int>) {
        var t = 0L
        fun step(): Image = scene.render(t).also { t += FRAME }
        fun settle() = repeat(30) { step() }
        fun tap(x: Float, y: Float) {
            val at = Offset(x * DENSITY, y * DENSITY)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            scene.sendPointerEvent(PointerEventType.Release, at)
        }
    }

    private fun run(dark: Boolean, screen: UiScreen = this.screen, text: String = "", block: Run.() -> Unit) {
        val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive(text))
        val scope = RenderScope(baseUrl = "", form = form, onCommands = {}, onEdit = { id, v -> form[id] = v })
        val keyboard = mutableStateOf(0)
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                // 화면 키보드(dp) — 앱 뿌리(MoonletApp)처럼 본문은 키보드 위에서 끝난다
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp, LocalKeyboardInsets provides WindowInsets(bottom = keyboard.value.dp)) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        Box(Modifier.windowInsetsPadding(keyboardInsets)) {
                            ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                        }
                    }
                }
            }
        }
        try {
            Run(scene, keyboard).apply { settle() }.block()
        } finally {
            scene.close()
        }
    }

    /** 전환 한 번: 탭한 뒤 프레임마다 그림을 모은다(250ms, 전환 200ms + 여유). */
    private fun Run.transition(x: Float, y: Float): List<Image> {
        tap(x, y)
        return List(TRANSITION_FRAMES) { step() }
    }

    /** 다크에서 카드 높이(px): 카드 오른쪽 안쪽 여백 세로줄(x = 오른쪽 끝 - 5dp)에서 카드 면 색 픽셀 수. 바탕(bg)과 면(surface_raised)이 다르다. */
    private fun cardHeight(image: Image): Int {
        val bitmap = Bitmap.makeFromImage(image)
        val x = (WIDTH - 20 - 5) * DENSITY
        val face = DarkMoonletColors.surfaceRaised.toArgb()
        return (0 until HEIGHT * DENSITY).count { bitmap.getColor(x, it) == face }
    }

    @Test
    fun openAndCloseMoveThroughInBetweenHeights() {
        run(dark = true) {
            val closed = cardHeight(step())
            val opening = transition(WIDTH / 2f, (HEIGHT - 8 - 29).toFloat()).map(::cardHeight) // 접힌 알약 가운데(입력 칸)
            val open = opening.last()
            assertTrue(open - closed in 36 * DENSITY..44 * DENSITY, "펼치면 아랫줄 40dp만큼 높아진다($closed → $open)")
            assertTrue(opening.any { it in (closed + 4 * DENSITY)..(open - 4 * DENSITY) }, "펼치는 중간 높이를 지난다: $opening")
            // 재는 줄이 모서리 곡선을 지나 1dp 안쪽 계단 오차는 있다
            assertTrue(opening.zipWithNext().all { (a, b) -> b >= a - DENSITY }, "펼치는 동안 줄어들지 않는다: $opening")

            val closing = transition(WIDTH / 2f, 200f).map(::cardHeight) // 대화 빈 곳 = 포커스를 놓아 접힘
            assertTrue(closing.last() == closed, "다시 접힌 높이: ${closing.last()} != $closed")
            assertTrue(closing.any { it in (closed + 4 * DENSITY)..(open - 4 * DENSITY) }, "접히는 중간 높이를 지난다: $closing")
            assertTrue(closing.zipWithNext().all { (a, b) -> b <= a + DENSITY }, "접히는 동안 커지지 않는다: $closing")
        }
    }

    /** 다크에서 [face] 색 픽셀이 세로줄 [x]dp에서 마지막으로 나오는 y(px). */
    private fun bottomOf(image: Image, x: Int, face: Int): Int {
        val bitmap = Bitmap.makeFromImage(image)
        return (0 until HEIGHT * DENSITY).last { bitmap.getColor(x * DENSITY, it) == face }
    }

    /** 카드 전체 높이(px, 테두리 뺌): 보내기 왼쪽 6dp 세로줄 — 입력 칸 오른쪽 여백(4 + 8)이라 글·버튼이 없고 모서리 곡선도 지나지 않는다. */
    private fun cardFullHeight(image: Image): Int {
        val bitmap = Bitmap.makeFromImage(image)
        val x = (WIDTH - 20 - 1 - 8 - 40 - 6) * DENSITY
        val face = DarkMoonletColors.surfaceRaised.toArgb()
        return (0 until HEIGHT * DENSITY).count { bitmap.getColor(x, it) == face }
    }

    @Test
    fun barlessComposerStaysOneLineWhenFocused() {
        // LEADER-876: [+]·칩이 없으면 포커스를 줘도 한 줄 알약 — 보내기만 남은 빈 아랫줄 40dp가 생기지 않는다
        val tapY = (HEIGHT - 8 - 29).toFloat()
        val heights = mutableMapOf<String, Pair<Int, Int>>()
        run(dark = true, screen = barless) {
            val closed = cardFullHeight(step())
            val opening = transition(WIDTH / 2f, tapY).map(::cardFullHeight)
            // 입력 칸 줄 수(접힘 1 ↔ 포커스 6)를 재는 반올림으로 1px(0.5dp) 차는 난다
            assertTrue(opening.all { abs(it - closed) <= 1 }, "아랫줄이 없으면 높이가 그대로다: $closed → $opening")
            heights["아랫줄 없음"] = closed to opening.last()
        }
        run(dark = true, screen = oneChip) {
            val closed = cardFullHeight(step())
            val open = transition(WIDTH / 2f, tapY).map(::cardFullHeight).last()
            assertTrue(open - closed in 38 * DENSITY..42 * DENSITY, "칩이 있으면 지금처럼 아랫줄 40dp만큼 펼친다($closed → $open)")
            heights["칩 하나"] = closed to open
        }
        // 보고용: 접힘 → 포커스 카드 높이(테두리 뺀 면, dp)
        println(heights.entries.joinToString("\n") { (k, v) -> "높이 $k\t${v.first / DENSITY.toFloat()}dp → ${v.second / DENSITY.toFloat()}dp" })
    }

    @Test
    fun barlessMultiLineGrowsUpAndSendSitsAtBottom() {
        // 아랫줄 없음 + 3줄 글: 입력 칸이 3줄로 자라고, 보내기는 카드 안쪽 아래 끝(한 줄일 때와 같은 자리)
        val face = DarkMoonletColors.surfaceRaised.toArgb()
        val accent = DarkMoonletColors.accent.toArgb()
        val sendX = WIDTH - 20 - 1 - 8 - 20
        val edgeX = WIDTH - 20 - 5
        run(dark = true, screen = barless, text = "첫 줄\n둘째 줄\n셋째 줄") {
            val folded = step()
            val closed = cardHeight(folded)
            val foldedGap = bottomOf(folded, edgeX, face) - bottomOf(folded, sendX, accent)
            val open = transition(WIDTH / 2f, (HEIGHT - 8 - 29).toFloat()).last()
            val grown = cardHeight(open)
            assertTrue(grown - closed >= 30 * DENSITY, "3줄 글은 입력 칸이 자란다: $closed → $grown")
            val gap = bottomOf(open, edgeX, face) - bottomOf(open, sendX, accent)
            assertTrue(abs(gap - foldedGap) <= DENSITY, "보내기 아래 끝 = 카드 안쪽 아래 끝: $foldedGap vs $gap")
        }
    }

    @Test
    fun barlessHeightDoesNotRideTheKeyboard() {
        // 키보드 따라 펼치기(LEADER-782): 아랫줄이 없으면 따라 움직일 펼침이 없다 — 키보드가 오르내리는 프레임 내내 한 줄 높이
        run(dark = true, screen = barless) {
            val closed = cardHeight(step())
            tap(WIDTH / 2f, (HEIGHT - 8 - 29).toFloat())
            val seen = mutableListOf<Int>()
            for (kb in (20..300 step 20) + (280 downTo 0 step 20)) { keyboard.value = kb; seen += cardHeight(step()) }
            tap(WIDTH / 2f, 200f)
            for (kb in 20..300 step 20) { keyboard.value = kb; seen += cardHeight(step()) }
            repeat(TRANSITION_FRAMES) { seen += cardHeight(step()) }
            assertTrue(seen.all { abs(it - closed) <= 1 }, "키보드가 움직여도 높이 그대로(반올림 1px 안): $closed → ${seen.distinct()}")
        }
    }

    @Test
    fun framesForReport() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return
        for (dark in listOf(false, true)) run(dark) {
            val before = step()
            val opening = transition(WIDTH / 2f, (HEIGHT - 8 - 29).toFloat())
            val closing = transition(WIDTH / 2f, 200f)
            val suffix = if (dark) "dark.phone" else "phone"
            File(dir, "png").mkdirs()
            File(dir, "png/composer-open.$suffix.png").writeBytes(strip(listOf(before) + opening.filterIndexed { i, _ -> i in REPORT_FRAMES }))
            File(dir, "png/composer-close.$suffix.png").writeBytes(strip(listOf(opening.last()) + closing.filterIndexed { i, _ -> i in REPORT_FRAMES }))
        }
    }

    /** 화면 아래 [CROP]dp(입력창 자리)만 잘라 왼쪽부터 시간 순으로 잇는다. */
    private fun strip(frames: List<Image>): ByteArray {
        val w = WIDTH * DENSITY
        val h = CROP * DENSITY
        val surface = SkSurface.makeRasterN32Premul(w * frames.size + GAP * (frames.size - 1), h)
        surface.canvas.clear(0xFF888888.toInt())
        frames.forEachIndexed { i, image ->
            val x = (i * (w + GAP)).toFloat()
            surface.canvas.drawImageRect(image, Rect.makeXYWH(0f, (HEIGHT * DENSITY - h).toFloat(), w.toFloat(), h.toFloat()), Rect.makeXYWH(x, 0f, w.toFloat(), h.toFloat()))
        }
        return surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
        const val FRAME = 16_000_000L
        const val TRANSITION_FRAMES = 16
        /** 보고용 프레임: 탭 뒤 약 32·80·128·240ms. */
        val REPORT_FRAMES = setOf(2, 5, 8, 15)
        const val CROP = 170
        const val GAP = 8
    }
}
