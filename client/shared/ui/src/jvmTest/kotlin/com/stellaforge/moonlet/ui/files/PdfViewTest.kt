package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerKeyboardModifiers
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.reader.DesktopViewer
import com.stellaforge.moonlet.ui.reader.LocalDesktopViewer
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Paint
import org.jetbrains.skia.Rect
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** PDF 쪽 보기의 키·휠·끌기·확대(issue #1188). 쪽 그림은 네 변이 다른 색이다 — 위 빨강 · 아래 파랑 · 왼쪽 초록 · 오른쪽 자홍. */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class PdfViewTest {
    // ---- 데스크톱 1600×881 ----

    @Test
    fun keysMoveTheSameDistanceOnScreenAtOneAndTwo() = desktop { v ->
        val steps = listOf(1f, 2f).map { scale ->
            if (scale == 2f) { v.doubleTap(); assertNear(2f, v.scale) }
            val pages = listOf(Key.PageDown to Key.PageUp, Key.DirectionRight to Key.DirectionLeft, Key.Spacebar to Key.PageUp).map { (next, prev) ->
                val a = v.at
                assertTrue(v.press(next), "$next"); val down = v.at - a
                assertTrue(v.press(prev), "$prev"); assertEquals(a, v.at, "$prev")
                down * scale
            }
            val a = v.at
            v.press(Key.DirectionDown); val line = (v.at - a) * scale
            v.press(Key.DirectionUp); assertEquals(a, v.at)
            assertTrue(pages.all { it == pages[0] }, "$pages")
            assertTrue(line > 0 && line < pages[0] / 3, "조금씩 $line")
            assertTrue(pages[0] > v.list.layoutInfo.viewportSize.height / 2 && pages[0] < v.list.layoutInfo.viewportSize.height, "보이는 높이 안 ${pages[0]}")
            pages[0] to line
        }
        assertTrue(abs(steps[0].first - steps[1].first) <= 2 && abs(steps[0].second - steps[1].second) <= 2, "1배와 2배가 화면에서 같은 거리 $steps")
    }

    @Test
    fun plusMinusAndCtrlWheelStayWithinOneToFour() = desktop { v ->
        for (bigger in listOf(KeyEvent(Key.Equals, KeyEventType.KeyDown, isShiftPressed = true), KeyEvent(Key.Plus, KeyEventType.KeyDown), KeyEvent(Key.NumPadAdd, KeyEventType.KeyDown))) {
            v.send(bigger); assertNear(1.25f, v.scale)
            v.press(Key.Minus); assertNear(1f, v.scale)
        }
        repeat(10) { v.press(Key.NumPadAdd) }
        assertNear(4f, v.scale)
        repeat(10) { v.press(Key.NumPadSubtract) }
        assertEquals(0, v.list.layoutInfo.beforeContentPadding, "1배면 여백도 원래대로")
        v.wheel(-1f, ctrl = true); assertNear(1.25f, v.scale)
        repeat(10) { v.wheel(-1f, ctrl = true) }
        assertNear(4f, v.scale)
        repeat(10) { v.wheel(1f, ctrl = true) }
        assertNear(1f, v.scale)
        val a = v.at
        v.wheel(3f)
        assertTrue(v.at > a, "그냥 휠은 목록을 굴린다")
        assertNear(1f, v.scale)
        v.press(Key.NumPadAdd)
        val b = v.at
        v.wheel(3f)
        assertTrue(v.at > b)
        assertNear(1.25f, v.scale)
    }

    /** 키우고 줄여도 화면 가운데에 보던 곳이 그대로 가운데다. */
    @Test
    fun zoomKeepsTheMiddle() = desktop { v ->
        repeat(2) { v.press(Key.PageDown) }
        val mid = v.middle
        v.press(Key.NumPadAdd); assertTrue(abs(v.middle - mid) <= 1)
        v.doubleTap(); assertNear(1f, v.scale); assertTrue(abs(v.middle - mid) <= 2)
        v.doubleTap(); assertNear(2f, v.scale); assertTrue(abs(v.middle - mid) <= 3)
    }

    @Test
    fun mouseDragShowsBothSides() = desktop { v ->
        v.drag(Offset(300f, -200f))
        assertEquals(0, v.at, "1배에서는 끌어도 그대로")
        v.doubleTap()
        val shot = v.shot()
        assertFalse(shot.has(GREEN) || shot.has(MAGENTA), "전제: 2배면 양옆이 안 보인다")
        repeat(3) { v.drag(Offset(600f, 0f)) }
        assertTrue(v.shot().has(GREEN), "왼쪽 끝")
        repeat(4) { v.drag(Offset(-600f, 0f)) }
        assertTrue(v.shot().has(MAGENTA), "오른쪽 끝")
        val a = v.at
        v.drag(Offset(0f, -300f))
        assertTrue(abs((v.at - a) * 2 - 300) <= 4, "위아래도 손을 따라온다 ${(v.at - a) * 2}")
        repeat(4) { v.drag(Offset(0f, 600f)) }
        assertEquals(v.listTop, v.shot().first(RED), "끌어서 첫 쪽 맨 위까지")
    }

    @Test
    fun zoomedEndsAreVisibleAndTheHeaderStays() = desktop { v ->
        val head = v.shot().rows(0, v.listTop)
        v.doubleTap()
        repeat(6) { v.press(Key.PageUp) }
        val top = v.shot()
        assertEquals(v.listTop, top.first(RED), "첫 쪽 맨 위")
        assertEquals(head, top.rows(0, v.listTop), "머리 줄을 덮지 않는다")
        repeat(20) { v.wheel(100f) }
        assertFalse(v.list.canScrollForward, "전제: 끝까지 굴렸다")
        assertTrue(v.shot().last(BLUE) in v.h - 20..v.h - 14, "휠로 마지막 쪽 맨 아래 ${v.shot().last(BLUE)}")
    }

    // ---- 휴대폰 360×780 ----

    @Test
    fun phoneZoomedEndsAreVisibleAndOneFingerStillScrolls() = run(360, 780, desktop = false) { v ->
        assertEquals(BAR, v.shot().first(RED))
        v.swipe(-300f)
        assertTrue(v.at > 200, "1배 한 손가락 밀기 ${v.at}")
        repeat(3) { v.swipe(400f) }
        assertEquals(0, v.at)
        assertFalse(v.press(Key.PageDown))
        assertFalse(v.press(Key.NumPadAdd))
        assertEquals(0, v.at)
        v.doubleTap()
        assertNear(2f, v.scale)
        repeat(3) { v.swipe(400f) }
        assertEquals(BAR, v.shot().first(RED), "앱 바 바로 아래")
        repeat(20) { v.swipe(-500f) }
        assertTrue(v.shot().last(BLUE) in 780 - BOTTOM - 20..780 - BOTTOM - 14, "아래 여백 바로 위 ${v.shot().last(BLUE)}")
        v.doubleTap()
        assertNear(1f, v.scale)
    }

    // ---- 도구 ----

    private class Shot(val map: Bitmap) {
        fun at(x: Int, y: Int) = map.getColor(x, y) and 0xFFFFFF
        private fun ys(color: Int) = (0 until map.height).filter { at(map.width / 2, it) == color }
        /** 가운데 세로줄에서 [color]가 처음·마지막 보이는 자리. */
        fun first(color: Int) = ys(color).firstOrNull()
        fun last(color: Int) = ys(color).lastOrNull() ?: -1
        fun has(color: Int) = (0 until map.height step 7).any { y -> (0 until map.width).any { at(it, y) == color } }
        fun rows(from: Int, to: Int) = (from until to).flatMap { y -> (0 until map.width step 3).map { at(it, y) } }
    }

    private inner class View(val scene: ImageComposeScene, val list: LazyListState, val w: Int, val h: Int, val topInset: Int, val touch: Boolean) {
        val listTop get() = h - list.layoutInfo.viewportSize.height
        /** 문서 맨 위에서 굴린 거리(목록 좌표). */
        val at get() = list.firstVisibleItemIndex * (list.layoutInfo.visibleItemsInfo.first().size + 8) + list.firstVisibleItemScrollOffset
        /** 화면 가운데에 온 문서 자리(목록 좌표). */
        val middle get() = at + list.layoutInfo.viewportSize.height / 2 - list.layoutInfo.beforeContentPadding
        val scale: Float get() {
            val half = list.layoutInfo.viewportSize.height / 2f
            return (half - topInset) / (half - list.layoutInfo.beforeContentPadding)
        }

        private var clock = 0L
        private val ms get() = clock / 1_000_000
        fun frames(n: Int) = repeat(n) { clock += 16_000_000L; scene.render(clock) }
        fun shot() = Shot(Bitmap.makeFromImage(scene.render(clock)))
        fun send(e: KeyEvent): Boolean = scene.sendKeyEvent(e).also { scene.sendKeyEvent(KeyEvent(e.key, KeyEventType.KeyUp)); frames(40) }
        fun press(key: Key) = send(KeyEvent(key, KeyEventType.KeyDown))
        fun wheel(dy: Float, ctrl: Boolean = false) {
            scene.sendPointerEvent(PointerEventType.Scroll, Offset(w / 2f, h / 2f), scrollDelta = Offset(0f, dy), timeMillis = ms,
                keyboardModifiers = PointerKeyboardModifiers(isCtrlPressed = ctrl))
            frames(30)
        }

        private val type get() = if (touch) PointerType.Touch else PointerType.Mouse
        private fun event(t: PointerEventType, at: Offset) { scene.sendPointerEvent(t, at, timeMillis = ms, type = type); frames(1) }
        fun doubleTap() {
            val p = Offset(w / 2f, h / 2f)
            repeat(2) { event(PointerEventType.Press, p); event(PointerEventType.Release, p); frames(3) }
            frames(30)
        }
        fun drag(by: Offset) {
            val from = Offset(w / 2f, h / 2f) - by / 2f
            event(PointerEventType.Press, from)
            for (i in 1..10) event(PointerEventType.Move, from + by * (i / 10f))
            frames(10)
            event(PointerEventType.Release, from + by)
            frames(60)
        }
        fun swipe(dy: Float) = drag(Offset(0f, dy))
    }

    private fun desktop(act: (View) -> Unit) = run(1600, 881, desktop = true, act)

    private fun run(w: Int, h: Int, desktop: Boolean, act: (View) -> Unit) {
        val list = LazyListState()
        val images = (1..PAGES).associateWith { page }
        val ratios = mutableStateMapOf<Int, Float>()
        val scene = ImageComposeScene(w, h, Density(1f)) {
            CompositionLocalProvider(
                LocalDesktopViewer provides if (desktop) DesktopViewer() else null,
                LocalTopBar provides if (desktop) null else TopBarState(),
                LocalTopBarInset provides { if (desktop) 0.dp else BAR.dp },
                LocalBottomBarInset provides if (desktop) 0.dp else BOTTOM.dp,
            ) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { PdfView("설명서.pdf", PAGES, null, images, ratios, {}, {}, list) }
                }
            }
        }
        try {
            val v = View(scene, list, w, h, if (desktop) 0 else BAR, touch = !desktop)
            // 쪽 그림(coil)이 풀릴 때까지
            var guard = 0
            do { v.frames(4); Thread.sleep(50) } while (v.shot().first(RED) == null && guard++ < 100)
            v.frames(30)
            act(v)
        } finally {
            scene.close()
        }
    }

    private val page: ByteArray by lazy {
        val s = org.jetbrains.skia.Surface.makeRasterN32Premul(500, 707)
        s.canvas.clear(-1)
        fun band(color: Int, x: Float, y: Float, w: Float, h: Float) = s.canvas.drawRect(Rect.makeXYWH(x, y, w, h), Paint().also { it.color = color or (0xFF shl 24); it.isAntiAlias = false })
        band(GREEN, 0f, 0f, 20f, 707f)
        band(MAGENTA, 480f, 0f, 20f, 707f)
        band(RED, 0f, 0f, 500f, 20f)
        band(BLUE, 0f, 687f, 500f, 20f)
        s.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes
    }

    private fun assertNear(want: Float, got: Float) = assertTrue(abs(want - got) < 0.02f, "$want ≠ $got")

    private companion object {
        const val PAGES = 4
        const val BAR = 64
        const val BOTTOM = 24
        const val RED = 0xFF0000
        const val BLUE = 0x0000FF
        const val GREEN = 0x00FF00
        const val MAGENTA = 0xFF00FF
    }
}
