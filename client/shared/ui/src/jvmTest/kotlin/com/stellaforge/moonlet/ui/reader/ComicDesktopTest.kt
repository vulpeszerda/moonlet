package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerKeyboardModifiers
import org.jetbrains.skia.Bitmap
import androidx.compose.ui.unit.Density
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 데스크톱 만화 뷰어 반디뷰식 보기(집주인 지시 LEADER-1326, 화면 UX-410): 두 장 짝짓기 · 키 · Esc 단계 · 휴대폰 그대로 + 스냅샷.
 */
@OptIn(ExperimentalComposeUiApi::class, androidx.compose.ui.InternalComposeUiApi::class)
class ComicDesktopTest {
    private val tall = { _: Int -> false }

    // ---- 짝짓기(A2) ----

    @Test
    fun coverOnFirstPageAloneThenPairs() {
        assertEquals(listOf(listOf(0), listOf(1, 2), listOf(3, 4), listOf(5)), pairPages(6, two = true, cover = true, wide = tall))
    }

    @Test
    fun coverOffPairsFromFirstAndLastLeftoverIsAlone() {
        assertEquals(listOf(listOf(0, 1), listOf(2, 3), listOf(4)), pairPages(5, two = true, cover = false, wide = tall))
    }

    @Test
    fun wideImageIsAloneAndPairingRestartsAfterIt() {
        // 3쪽(번호 2)이 가로 그림: 1쪽 표지, 2쪽은 짝이 가로라 혼자, 3쪽 혼자, 그 뒤 4·5쪽부터 다시 짝(추정 동작)
        val wide = { i: Int -> i == 2 }
        assertEquals(listOf(listOf(0), listOf(1), listOf(2), listOf(3, 4), listOf(5)), pairPages(6, true, true, wide))
    }

    @Test
    fun singleModeIsOnePageEach() {
        assertEquals(listOf(listOf(0), listOf(1), listOf(2)), pairPages(3, two = false, cover = true, wide = tall))
    }

    @Test
    fun anchorShiftsPairsByOnePage() {
        // Shift+PageDown: [1,2]를 보다가 한 장만 → 2부터 다시 짝([2,3]), 앞의 1은 혼자
        val s = pairPages(6, true, true, tall, anchor = 2)
        assertEquals(listOf(listOf(0), listOf(1), listOf(2, 3), listOf(4, 5)), s)
        assertEquals(2, spreadOf(s, 3))
        assertEquals(s.size, spreadOf(s, 6)) // 마지막 장 뒤 = 끝 카드
    }

    @Test
    fun unknownSizeCountsAsTallUntilLoaded() {
        val sizes = mutableMapOf<Int, Boolean>()
        val wide = { i: Int -> sizes[i] == true }
        assertEquals(listOf(listOf(0), listOf(1, 2), listOf(3, 4)), pairPages(5, true, true, wide))
        sizes[1] = true // 받아 보니 가로
        assertEquals(listOf(listOf(0), listOf(1), listOf(2, 3), listOf(4)), pairPages(5, true, true, wide))
    }

    @Test
    fun spreadLabels() {
        assertEquals("12–13 / 180", spreadLabel(listOf(11, 12), 180))
        assertEquals("1 / 180", spreadLabel(listOf(0), 180))
    }

    // ---- 키(A4) ----

    @Test
    fun keyTableMatchesBandiView() {
        fun k(key: Key, shift: Boolean = false, ctrl: Boolean = false, alt: Boolean = false) = comicKey(key, shift, ctrl, alt)
        assertEquals(ComicKey.RIGHT, k(Key.DirectionRight))
        assertEquals(ComicKey.LEFT, k(Key.DirectionLeft))
        assertEquals(ComicKey.NEXT, k(Key.PageDown))
        assertEquals(ComicKey.NEXT, k(Key.Spacebar))
        assertEquals(ComicKey.PREV, k(Key.PageUp))
        assertEquals(ComicKey.PREV, k(Key.Backspace))
        assertEquals(ComicKey.NEXT_ONE, k(Key.PageDown, shift = true))
        assertEquals(ComicKey.PREV_ONE, k(Key.PageUp, shift = true))
        assertEquals(ComicKey.NEXT_TEN, k(Key.PageDown, ctrl = true))
        assertEquals(ComicKey.PREV_TEN, k(Key.PageUp, ctrl = true))
        assertEquals(ComicKey.FIRST, k(Key.MoveHome))
        assertEquals(ComicKey.LAST, k(Key.MoveEnd))
        assertEquals(ComicKey.NEXT_BUNDLE, k(Key.RightBracket))
        assertEquals(ComicKey.PREV_BUNDLE, k(Key.LeftBracket))
        assertEquals(ComicKey.SINGLE_SCREEN, k(Key.One))
        assertEquals(ComicKey.SINGLE_SCREEN, k(Key.Nine))
        assertEquals(ComicKey.SINGLE_WIDTH, k(Key.Eight))
        assertEquals(ComicKey.SINGLE_ORIGINAL, k(Key.Zero))
        assertEquals(ComicKey.SINGLE_ORIGINAL, k(Key.Eight, shift = true)) // *
        assertEquals(ComicKey.SINGLE_ORIGINAL, k(Key.NumPadMultiply))
        assertEquals(ComicKey.TWO_LTR, k(Key.Seven))
        assertEquals(ComicKey.TWO_RTL, k(Key.Six))
        assertEquals(ComicKey.FLIP_DIR, k(Key.Two))
        assertEquals(ComicKey.VERTICAL, k(Key.Five))
        assertEquals(ComicKey.TOGGLE_COVER, k(Key.S, shift = true))
        assertEquals(ComicKey.ZOOM_IN, k(Key.Equals, shift = true)) // +
        assertEquals(ComicKey.ZOOM_IN, k(Key.NumPadAdd))
        assertEquals(ComicKey.ZOOM_OUT, k(Key.Minus))
        assertEquals(ComicKey.ZOOM_RESET, k(Key.Zero, alt = true))
        assertEquals(ComicKey.FULLSCREEN, k(Key.F11))
        assertEquals(ComicKey.FULLSCREEN, k(Key.Enter, alt = true))
        assertEquals(ComicKey.ESC, k(Key.Escape))
        // 뺀 것: 회전 Alt+방향키 · 확대 고정 Ctrl+K · Z · 그냥 S
        assertNull(k(Key.DirectionLeft, alt = true))
        assertNull(k(Key.K, ctrl = true))
        assertNull(k(Key.Z))
        assertNull(k(Key.S))
    }

    private val n = 8
    private val pages = ComicPages((1..n).map { "$it.jpg" }) { error("시험은 미리 그린 장만") }
    private fun cache(wide: Set<Int> = emptySet()) = PageCache(pages, (0 until n).associateWith { if (it in wide) page(it, 1200, 900) else page(it) })
    private fun prefs(two: Boolean = true, cover: Boolean = true) = ComicPrefs(PropertiesSettings(Properties())).also { it.twoPage(two); it.cover(cover) }
    private val rec = ReadingRecord("local", "이 PC", "C:\\만화\\원피스 01권.cbz", 48_000_000, "원피스 01권.cbz", KIND_COMIC, "\\", pos = 0, total = n)

    @Test
    fun keysTurnSpreadsInTwoPageRtl() {
        val desktop = DesktopViewer()
        var saved: ReadingRecord? = null
        var nextOpened = 0
        var prevOpened = 0
        val p = prefs()
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec.copy(rtl = true), p, next = "원피스 02권.cbz", onNext = { nextOpened++ }, onRecord = { saved = it },
                    onInfo = {}, onClose = {}, cache = remember { cache() }, onPrev = { prevOpened++ })
            }
        }
        try {
            frames(scene)
            key(scene, Key.Spacebar); settle(scene)
            assertEquals(1, saved?.pos, "표지 다음 짝 [2,3]의 앞 장")
            // 오→왼: ← = 다음
            key(scene, Key.DirectionLeft); settle(scene)
            assertEquals(3, saved?.pos)
            key(scene, Key.DirectionRight); settle(scene)
            assertEquals(1, saved?.pos)
            key(scene, Key.PageDown, shift = true); settle(scene)
            assertEquals(2, saved?.pos, "한 장만 넘김")
            key(scene, Key.PageDown); settle(scene)
            assertEquals(4, saved?.pos, "밀린 짝 [2,3] 다음 [4,5]")
            key(scene, Key.MoveHome); settle(scene)
            assertEquals(0, saved?.pos)
            key(scene, Key.PageDown, ctrl = true); settle(scene)
            assertTrue(saved!!.pos in 6..7, "10장 다음 → 마지막 짝 ${saved?.pos}")
            key(scene, Key.MoveEnd); settle(scene)
            assertEquals(6, saved?.pos, "마지막 짝 [6,7]의 앞 장")
            key(scene, Key.RightBracket); frames(scene)
            key(scene, Key.LeftBracket); frames(scene)
            assertEquals(1, nextOpened)
            assertEquals(1, prevOpened)
            key(scene, Key.Seven); frames(scene)
            assertFalse(saved!!.rtl, "7 = 두 장 왼→오")
            key(scene, Key.Two); frames(scene)
            assertTrue(saved!!.rtl, "2 = 방향 바꾸기")
            key(scene, Key.One); frames(scene)
            assertFalse(p.twoPage)
            assertEquals(ComicPrefs.FIT_SCREEN, p.fit)
            key(scene, Key.Eight); frames(scene)
            assertEquals(ComicPrefs.FIT_WIDTH, p.fit)
            key(scene, Key.Zero); frames(scene)
            assertEquals(ComicPrefs.FIT_ORIGINAL, p.fit)
            key(scene, Key.Six); frames(scene)
            assertTrue(p.twoPage)
            key(scene, Key.S, shift = true); frames(scene)
            assertFalse(p.cover)
            key(scene, Key.Five); frames(scene)
            assertTrue(p.vertical)
        } finally {
            scene.close()
        }
    }

    @Test
    fun escClosesSheetThenFullscreenThenViewer() {
        val desktop = DesktopViewer()
        var closed = 0
        var show by mutableStateOf(true)
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                if (show) ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, onClose = { closed++; show = false }, cache = remember { cache() })
            }
        }
        try {
            frames(scene)
            key(scene, Key.F11); frames(scene)
            assertTrue(desktop.fullscreen)
            key(scene, Key.Escape); frames(scene)
            assertFalse(desktop.fullscreen, "전체화면만 나감")
            assertEquals(0, closed)
            key(scene, Key.Escape); frames(scene)
            assertEquals(1, closed)
            // 뷰어가 닫힌 뒤에는 아무 키도 가로채지 않는다(닫기·전체화면이 다시 안 불림)
            key(scene, Key.Escape); key(scene, Key.F11); frames(scene)
            assertEquals(1, closed)
            assertFalse(desktop.fullscreen)
        } finally {
            scene.close()
        }
    }

    @Test
    fun closingViewerInFullscreenRestoresWindow() {
        val desktop = DesktopViewer()
        var show by mutableStateOf(true)
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                if (show) ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, {}, cache = remember { cache() })
            }
        }
        try {
            frames(scene)
            key(scene, Key.F11); frames(scene)
            assertTrue(desktop.fullscreen)
            show = false; frames(scene)
            assertFalse(desktop.fullscreen)
        } finally {
            scene.close()
        }
    }

    /**
     * issue #1106: Windows에서 앱을 새로 켜며 zip을 열면 뷰어가 창보다 먼저 떠 키 포커스 요청을 놓쳤다 —
     * 창이 포커스를 얻는 순간(isWindowFocused false → true) 뷰어가 키 포커스를 다시 잡아 F11·Space가 바로 듣는다.
     */
    @Test
    fun keysWorkWhenWindowFocusArrivesAfterViewer() {
        val desktop = DesktopViewer()
        val window = FakeWindowInfo(focused = false)
        var focusManager: androidx.compose.ui.focus.FocusManager? = null
        val scene = scene(1600, 881) {
            focusManager = androidx.compose.ui.platform.LocalFocusManager.current
            CompositionLocalProvider(LocalDesktopViewer provides desktop, androidx.compose.ui.platform.LocalWindowInfo provides window) {
                ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, {}, cache = remember { cache() })
            }
        }
        try {
            settle(scene)
            // 창에 포커스가 오기 전이라 뷰어의 요청이 사라진 상태(Windows 새로 켜기)
            focusManager!!.clearFocus(force = true); frames(scene)
            key(scene, Key.F11); frames(scene)
            assertFalse(desktop.fullscreen, "전제: 포커스를 놓치면 키가 안 듣는다")
            // 창이 포커스를 얻으면 뷰어가 다시 잡는다
            window.isWindowFocused = true; settle(scene)
            key(scene, Key.F11); frames(scene)
            assertTrue(desktop.fullscreen, "창 포커스를 얻은 뒤 F11 첫 번에 전체화면")
        } finally {
            scene.close()
        }
    }

    private class FakeWindowInfo(focused: Boolean) : androidx.compose.ui.platform.WindowInfo {
        override var isWindowFocused by mutableStateOf(focused)
    }

    /** DV-12256: OS 버튼(맥 초록 버튼·Ctrl+Cmd+F)으로 창 전체화면을 켜고 끄면 뷰어도 따라, Esc·F11이 첫 번에 듣는다. */
    @Test
    fun osFullscreenButtonSyncsViewer() {
        val desktop = DesktopViewer()
        var closed = 0
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, onClose = { closed++ }, cache = remember { cache() })
            }
        }
        try {
            frames(scene)
            // F11로 들어간 뒤 창이 따라 전체화면 → OS 버튼으로 나감
            key(scene, Key.F11); desktop.windowFullscreen = true; frames(scene)
            assertTrue(desktop.fullscreen)
            desktop.windowFullscreen = false; frames(scene)
            assertFalse(desktop.fullscreen, "OS 버튼으로 나가면 뷰어도 창 모드")
            key(scene, Key.F11); frames(scene)
            assertTrue(desktop.fullscreen, "F11 첫 번에 다시 전체화면")
            desktop.windowFullscreen = true; frames(scene)
            desktop.windowFullscreen = false; frames(scene)
            key(scene, Key.Escape); frames(scene)
            assertEquals(1, closed, "창 모드에서 Esc 첫 번에 뷰어 닫힘")
            // OS 버튼으로 들어가면 뷰어도 전체화면 → Esc 첫 번은 전체화면만 나감
            desktop.windowFullscreen = true; frames(scene)
            assertTrue(desktop.fullscreen)
            key(scene, Key.Escape); frames(scene)
            assertFalse(desktop.fullscreen)
            assertEquals(1, closed)
        } finally {
            scene.close()
        }
    }

    /** 뷰어를 열 때 이미 전체화면이던 창은 뷰어 것으로 치지 않는다 — 뷰어를 닫아도 창 전체화면이 그대로 남게. */
    @Test
    fun windowFullscreenBeforeOpeningIsNotAdopted() {
        val desktop = DesktopViewer().also { it.windowFullscreen = true }
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, {}, cache = remember { cache() })
            }
        }
        try {
            frames(scene)
            assertFalse(desktop.fullscreen)
        } finally {
            scene.close()
        }
    }

    @Test
    fun atEndSettings() {
        for ((mode, expectNext, expectPos) in listOf(Triple(ComicPrefs.AT_END_STOP, 0, 7), Triple(ComicPrefs.AT_END_FIRST, 0, 0), Triple(ComicPrefs.AT_END_NEXT, 1, 7))) {
            val desktop = DesktopViewer()
            var saved: ReadingRecord? = null
            var nextOpened = 0
            val p = prefs(two = false).also { it.atEnd(mode) }
            val scene = scene(1600, 881) {
                CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                    ComicReader("원피스 01권.cbz", pages, rec.copy(pos = 7), p, "원피스 02권.cbz", { nextOpened++ }, { saved = it }, {}, {}, cache = remember { cache() })
                }
            }
            try {
                frames(scene)
                key(scene, Key.PageDown); settle(scene)
                assertEquals(expectNext, nextOpened, mode)
                assertEquals(expectPos, saved?.pos ?: 7, mode)
            } finally {
                scene.close()
            }
        }
    }

    @Test
    fun wheelTurnsPages() {
        val desktop = DesktopViewer()
        var saved: ReadingRecord? = null
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, { saved = it }, {}, {}, cache = remember { cache() })
            }
        }
        try {
            frames(scene)
            wheel(scene, 1f); settle(scene)
            assertEquals(1, saved?.pos)
            // 잇달아 굴려도 지금 쪽에서 이어 넘어간다(issue #1185: 첫 쪽 기준에 머물렀다)
            wheel(scene, 1f); settle(scene)
            assertEquals(3, saved?.pos)
            wheel(scene, 1f); settle(scene)
            assertEquals(5, saved?.pos)
            wheel(scene, -1f); settle(scene)
            assertEquals(3, saved?.pos, "위로 굴리면 이전")
            // Ctrl+휠: 쪽은 그대로 두고 확대·축소. 두 장이 창보다 좁아 x=100은 바탕(어두움)이고, 1.25배면 쪽의 흰 테두리가 온다
            assertFalse(whiteAt(scene, 100, 440), "전제: 확대 전에는 바탕")
            wheel(scene, -1f, ctrl = true); frames(scene)
            assertTrue(whiteAt(scene, 100, 440), "Ctrl+휠 위 = 확대")
            wheel(scene, 1f, ctrl = true); frames(scene)
            assertFalse(whiteAt(scene, 100, 440), "Ctrl+휠 아래 = 축소")
            assertEquals(3, saved?.pos)
            wheel(scene, 1f); settle(scene)
            assertEquals(5, saved?.pos, "확대를 풀면 다시 넘어간다")
        } finally {
            scene.close()
        }
    }

    private fun wheel(scene: ImageComposeScene, dy: Float, ctrl: Boolean = false) = scene.sendPointerEvent(PointerEventType.Scroll, Offset(800f, 440f),
        scrollDelta = Offset(0f, dy), timeMillis = clock / 1_000_000, keyboardModifiers = PointerKeyboardModifiers(isCtrlPressed = ctrl))

    private fun whiteAt(scene: ImageComposeScene, x: Int, y: Int): Boolean =
        (Bitmap.makeFromImage(scene.render(clock)).getColor(x, y) shr 16 and 0xFF) > 200

    @Test
    fun phoneIgnoresDesktopPrefsAndKeys() {
        // 휴대폰(LocalDesktopViewer 없음): 두 장 설정이 켜져 있어도 한 장씩, 키를 안 받는다
        var saved: ReadingRecord? = null
        var closed = 0
        val scene = scene(360, 780) {
            ComicReader("원피스 01권.cbz", pages, rec, prefs(two = true), null, {}, { saved = it }, {}, { closed++ }, cache = remember { cache() })
        }
        try {
            frames(scene)
            key(scene, Key.Spacebar); key(scene, Key.Escape); settle(scene)
            assertEquals(0, saved?.pos ?: 0)
            assertEquals(0, closed)
            // 한 번 누르기는 두 번 누르기 대기(300ms)가 지난 뒤에 불린다 — 실제 시간과 프레임을 함께 넉넉히 흘린다
            tap(scene, Offset(330f, 400f))
            repeat(3) { Thread.sleep(200); frames(scene, 5, 64) }
            settle(scene)
            assertEquals(1, saved?.pos, "한 장씩 넘어간다")
        } finally {
            scene.close()
        }
    }

    // ---- 데스크톱 틀(집주인 지시 LEADER-1337, 화면 UX-416): 자동 숨김 · 우클릭 메뉴 · Esc ----

    /** 막대가 보이나: 위 막대 가운데 빈 자리(800, 5) — 막대가 없으면 표지(흰 쪽)가 보인다. */
    private fun barShown(scene: ImageComposeScene): Boolean {
        val bmp = Bitmap.makeFromImage(scene.render(clock))
        return (bmp.getColor(800, 5) shr 16 and 0xFF) < 128
    }

    private fun move(scene: ImageComposeScene, at: Offset) {
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = clock / 1_000_000)
        frames(scene, 1)
    }

    private fun rightClick(scene: ImageComposeScene, at: Offset) {
        val t = clock / 1_000_000
        val right = PointerButtons(isSecondaryPressed = true)
        scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t, buttons = right, button = PointerButton.Secondary)
        frames(scene, 1)
        scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 40, buttons = PointerButtons(), button = PointerButton.Secondary)
        frames(scene, 10)
    }

    /** 1.5초 넘게(프레임 시계) + 페이드 150ms — 숨김은 프레임 시간 차로 세니(ComicReader `BAR_HIDE_MS`) 96ms 걸음으로 1.76초. */
    private fun waitHide(scene: ImageComposeScene) { frames(scene, 2); frames(scene, 18, 96) }

    @Test
    fun barsShowOnMoveAndHideAfterIdle() {
        val desktop = DesktopViewer()
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, {}, cache = remember { cache() })
            }
        }
        try {
            frames(scene, 15)
            assertTrue(barShown(scene), "열 때 잠깐 보인다")
            waitHide(scene)
            assertFalse(barShown(scene), "1.5초 뒤 숨는다")
            move(scene, Offset(800f, 440f)); frames(scene, 15)
            assertTrue(barShown(scene), "마우스가 움직이면 보인다")
            waitHide(scene)
            assertFalse(barShown(scene))
            // 같은 자리에서 가운데 클릭: 막대를 띄우지 않는다(F)
            tap(scene, Offset(800f, 440f))
            repeat(3) { Thread.sleep(200); frames(scene, 5, 64) }
            assertFalse(barShown(scene), "가운데 클릭은 아무것도 안 함")
            // 막대 위에 있는 동안은 숨지 않는다
            move(scene, Offset(800f, 20f)); frames(scene, 15)
            move(scene, Offset(810f, 22f)); frames(scene, 5)
            waitHide(scene)
            assertTrue(barShown(scene), "막대 위 hover 중에는 안 숨음")
            move(scene, Offset(800f, 440f))
            waitHide(scene)
            assertFalse(barShown(scene), "막대를 떠나면 1.5초 뒤 숨음")
            // 창 밖으로 나가면 바로 숨음
            move(scene, Offset(700f, 440f)); frames(scene, 15)
            assertTrue(barShown(scene))
            scene.sendPointerEvent(PointerEventType.Exit, Offset(700f, -5f), timeMillis = clock / 1_000_000)
            frames(scene, 15)
            assertFalse(barShown(scene), "창 밖 = 바로 숨김")
        } finally {
            scene.close()
        }
    }

    @Test
    fun openMenuKeepsBarsAndRightClickDoesNotTurnPage() {
        val desktop = DesktopViewer()
        var saved: ReadingRecord? = null
        val p = prefs()
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec.copy(rtl = true), p, null, {}, { saved = it }, {}, {}, cache = remember { cache() })
            }
        }
        try {
            frames(scene, 15)
            // 오→왼이라 왼쪽 1/3 클릭은 '다음' — 우클릭은 넘기지 않고 메뉴만 연다
            rightClick(scene, Offset(400f, 300f))
            settle(scene)
            assertEquals(0, saved?.pos ?: 0, "우클릭은 쪽을 넘기지 않는다")
            waitHide(scene)
            assertTrue(barShown(scene), "메뉴가 열린 동안은 막대가 안 숨음")
            // 커서 자리 아래 첫 줄 "한 장씩"(위 여백 8 + 32dp 줄 가운데)
            tap(scene, Offset(460f, 300f + 8f + 16f))
            frames(scene, 10)
            assertFalse(p.twoPage, "메뉴 '한 장씩'")
            waitHide(scene)
            assertFalse(barShown(scene), "메뉴가 닫히면 1.5초 뒤 숨음")
        } finally {
            scene.close()
        }
    }

    /** 메뉴 줄 i의 가운데 y(커서 y=300). 줄 32dp, 위 여백 8dp, 묶음 사이 1dp 선(보기 3 | 방향 1 | 맞춤 4 | 두 장 4 | 그 밖 3). */
    private fun rowY(i: Int): Float {
        val dividers = listOf(3, 4, 8, 12).count { i >= it }
        return 300f + 8f + 32f * i + dividers + 16f
    }

    @Test
    fun menuRowsDoWhatTheirKeysDo() {
        // fullscreen은 뷰어가 닫히면(scene.close) 풀리니 닫기 전에 읽어 둔다
        class Out(val p: ComicPrefs, val full: Boolean, val saved: ReadingRecord?)
        fun run(two: Boolean, pos: Int, act: (ImageComposeScene) -> Unit): Out {
            val desktop = DesktopViewer()
            var saved: ReadingRecord? = null
            val p = prefs(two)
            val scene = scene(1600, 881) {
                CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                    ComicReader("원피스 01권.cbz", pages, rec.copy(rtl = true, pos = pos), p, null, {}, { saved = it }, {}, {}, cache = remember { cache() })
                }
            }
            try {
                frames(scene, 15)
                act(scene)
                settle(scene)
                return Out(p, desktop.fullscreen, saved)
            } finally {
                scene.close()
            }
        }
        fun viaMenu(two: Boolean, row: Int, pos: Int = 0) = run(two, pos) { s -> rightClick(s, Offset(400f, 300f)); settle(s); tap(s, Offset(460f, rowY(row))) }
        fun viaKey(two: Boolean, k: Key, shift: Boolean = false, pos: Int = 0) = run(two, pos) { s -> key(s, k, shift = shift) }
        // 보기: 한 장씩 = 1 · 두 장씩 = 7 · 세로 = 5
        listOf(Triple(0, Key.One, true), Triple(1, Key.Seven, false), Triple(2, Key.Five, true)).forEach { (row, k, two) ->
            val m = viaMenu(two, row)
            val kk = viaKey(two, k)
            assertEquals(kk.p.twoPage to kk.p.vertical, m.p.twoPage to m.p.vertical, "보기 줄 $row = $k")
        }
        // 방향 = 2 (같은 줄을 두 번 열지 않는다 — 한 번 연 결과로 둘 다 본다)
        val dir = viaMenu(true, 3)
        assertEquals(viaKey(true, Key.Two).saved?.rtl, dir.saved?.rtl, "방향 줄 = 2")
        assertEquals(false, dir.saved?.rtl)
        // 표지 = Shift+S
        val cover = viaMenu(true, 8)
        assertEquals(viaKey(true, Key.S, shift = true).p.cover, cover.p.cover, "표지 줄 = Shift+S")
        assertFalse(cover.p.cover)
        // 전체화면 = F11
        assertTrue(viaMenu(true, 12).full, "전체화면 줄 = F11")
        assertTrue(viaKey(true, Key.F11).full)
        // 처음부터 = Home
        assertEquals(0, viaMenu(true, 13, pos = 5).saved?.pos, "처음부터 줄 = Home")
        assertEquals(0, viaKey(true, Key.MoveHome, pos = 5).saved?.pos)
    }

    @Test
    fun escClosesMenuThenFullscreenThenViewer() {
        val desktop = DesktopViewer()
        var closed = 0
        var show by mutableStateOf(true)
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                if (show) ComicReader("원피스 01권.cbz", pages, rec, prefs(), null, {}, {}, {}, onClose = { closed++; show = false }, cache = remember { cache() })
            }
        }
        try {
            frames(scene)
            key(scene, Key.F11); frames(scene)
            assertTrue(desktop.fullscreen)
            rightClick(scene, Offset(800f, 300f))
            key(scene, Key.Escape); frames(scene, 25)
            assertTrue(desktop.fullscreen, "첫 Esc는 메뉴만 닫는다")
            assertEquals(0, closed)
            key(scene, Key.Escape); frames(scene, 10)
            assertFalse(desktop.fullscreen, "둘째 Esc는 전체화면만 나감")
            assertEquals(0, closed)
            key(scene, Key.Escape); frames(scene, 10)
            assertEquals(1, closed, "셋째 Esc는 뷰어 닫기")
        } finally {
            scene.close()
        }
    }

    @Test
    fun hiddenBarDoesNotCatchClicks() {
        val desktop = DesktopViewer()
        var saved: ReadingRecord? = null
        var closed = 0
        val scene = scene(1600, 881) {
            CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                ComicReader("원피스 01권.cbz", pages, rec.copy(rtl = true), prefs(), null, {}, { saved = it }, {}, { closed++ }, cache = remember { cache() })
            }
        }
        try {
            frames(scene, 15)
            waitHide(scene)
            assertFalse(barShown(scene))
            // 숨은 [←] 자리를 누름 = 만화 왼쪽 1/3(오→왼이라 다음)
            val at = Offset(20f, 20f)
            val t = clock / 1_000_000
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t)
            frames(scene, 1)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 40)
            repeat(3) { Thread.sleep(200); frames(scene, 5, 64) }
            settle(scene)
            assertEquals(0, closed, "숨은 닫기 버튼이 누름을 받지 않는다")
            assertEquals(1, saved?.pos, "만화가 누름을 받아 넘어감")
        } finally {
            scene.close()
        }
    }

    // ---- 스냅샷(MOONLET_UI_SNAPSHOT_DIR이 있을 때만) ----

    @Test
    fun drawDesktopComic() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val out = File(dir, "png").apply { mkdirs() }
        fun shot(name: String, w: Int, h: Int, desktop: DesktopViewer?, wide: Set<Int> = emptySet(), pos: Int = 0, rtl: Boolean = true, gap: Int = 0,
                 sheet: Boolean = false, menu: Offset? = null, hidden: Boolean = false, two: Boolean = true, vertical: Boolean = false) {
            val p = prefs(two).also { it.gap(gap); it.vertical(vertical) }
            val content: @Composable () -> Unit = {
                CompositionLocalProvider(LocalDesktopViewer provides desktop) {
                    ComicReader("원피스 01권.cbz", pages, rec.copy(pos = pos, rtl = rtl), p, "원피스 02권.cbz", {}, {}, {}, {}, cache = remember { cache(wide) },
                        initialSheet = sheet, initialMenu = menu)
                }
            }
            val s = scene(w, h, content)
            frames(s, 15)
            if (hidden) waitHide(s)
            File(out, "$name.png").writeBytes(png(s))
        }
        val win = DesktopViewer(object : ExplorerMenu { override fun isOn() = false; override fun set(on: Boolean) = true })
        val mac = DesktopViewer()
        // 두 장 짝(막대 숨음)
        shot("reader-comic-two-rtl-cover.desktop", 1600, 881, mac, hidden = true)
        shot("reader-comic-two-rtl-second.desktop", 1600, 881, mac, pos = 1, hidden = true)
        shot("reader-comic-two-wide-alone.desktop", 1600, 881, mac, wide = setOf(3), pos = 3, hidden = true)
        shot("reader-comic-two-gap-wide.desktop", 1600, 881, mac, pos = 1, gap = 2, hidden = true)
        // UX-416 G ①~⑥
        shot("reader-comic-two-bars.desktop", 1600, 881, mac, pos = 1)
        shot("reader-comic-two-hidden.desktop", 1600, 881, mac, pos = 1, hidden = true)
        shot("reader-comic-context-menu.desktop", 1600, 881, mac, pos = 1, menu = Offset(900f, 200f))
        shot("reader-comic-settings-windows.desktop", 1600, 881, win, pos = 1, sheet = true)
        shot("reader-comic-vertical-bars.desktop", 1600, 881, mac, vertical = true)
        shot("reader-comic-narrow-bars.desktop", 700, 881, mac, pos = 1)
        shot("reader-comic-settings-windows-small.desktop", 1280, 720, win, sheet = true)
        // 휴대폰 보기 설정 시트는 지금 그대로(세 줄)
        shot("reader-comic-view-unchanged.phone", 360, 780, null, sheet = true, two = false)
    }

    private fun page(i: Int, w: Int = 600, h: Int = 900): ImageBitmap {
        val bmp = ImageBitmap(w, h)
        val canvas = Canvas(bmp)
        canvas.drawRect(Rect(0f, 0f, w.toFloat(), h.toFloat()), Paint().apply { color = Color.White })
        canvas.drawRect(Rect(40f, 40f, w - 40f, h / 2f), Paint().apply { color = Color(0xFF3B6EA5 + i * 0x101010) })
        canvas.drawRect(Rect(40f, h / 2f + 20f, w / 2f, h - 40f), Paint().apply { color = Color(0xFF444444) })
        // 쪽 번호만큼 작은 막대(어느 장이 왼쪽인지 그림으로 보이게)
        repeat(i + 1) { k -> canvas.drawRect(Rect(w - 60f - k * 24f, h - 80f, w - 44f - k * 24f, h - 40f), Paint().apply { color = Color(0xFFD9534F) }) }
        return bmp
    }

    private fun scene(w: Int, h: Int, content: @Composable () -> Unit): ImageComposeScene =
        ImageComposeScene(w, h, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    val bar = remember { TopBarState() }
                    CompositionLocalProvider(LocalTopBar provides bar) { Box(Modifier.fillMaxSize()) { content() } }
                }
            }
        }

    private var clock = 0L

    /** [n]장을 [stepMs]씩 시계를 밀며 그린다. 1600×881 한 장이 약 40ms라, 시간만 흘리면 되는 곳은 큰 걸음으로 장 수를 줄인다(LEADER-1479 시험 다이어트). */
    private fun frames(scene: ImageComposeScene, n: Int = 4, stepMs: Long = 16) = repeat(n) { clock += stepMs * 1_000_000L; scene.render(clock) }

    /** 애니메이션이 끝날 때까지: 프레임 시계로 약 0.7초(예전 16ms × 40장과 같은 시간을 64ms 걸음으로) + 실제 시간 0.1초. */
    private fun settle(scene: ImageComposeScene) { frames(scene, 4); frames(scene, 9, 64); Thread.sleep(100); frames(scene, 4) }

    private fun key(scene: ImageComposeScene, key: Key, shift: Boolean = false, ctrl: Boolean = false) {
        for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) scene.sendKeyEvent(KeyEvent(key, type, isShiftPressed = shift, isCtrlPressed = ctrl))
        frames(scene, 1)
    }

    private fun tap(scene: ImageComposeScene, at: Offset) {
        val t = clock / 1_000_000
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
        scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 5)
        frames(scene, 1)
        scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 40)
        frames(scene, 1)
    }

    private fun png(scene: ImageComposeScene): ByteArray = try {
        frames(scene, 3)
        Thread.sleep(200)
        frames(scene, 3)
        scene.render(clock + 1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
    } finally {
        scene.close()
    }
}
