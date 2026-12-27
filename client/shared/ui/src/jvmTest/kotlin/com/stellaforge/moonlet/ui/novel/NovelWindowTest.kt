package com.stellaforge.moonlet.ui.novel

import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelMarkBody
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.core.novel.NovelPlaceBody
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelText
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.reader.DesktopViewer
import com.stellaforge.moonlet.ui.reader.LocalDesktopViewer
import com.stellaforge.moonlet.ui.reader.TextPrefs
import com.stellaforge.moonlet.ui.sdui.menuStack
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.ReaderColors
import com.stellaforge.moonlet.ui.theme.contrastRatio
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotSame
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue
import kotlin.time.TimeSource

/** 데스크톱의 따로 뜨는 읽기 창(집주인 지시 LEADER-1518, UX-499): 무엇을 누르면 어떻게 되나, 언제 저장하나, 제목 줄을 피하나. 글은 지어낸 것이다. */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class NovelWindowTest {
    private class Fake(var place: NovelPlace = NovelPlace(3)) : NovelSource {
        val saved = ArrayList<Pair<String, NovelPlaceBody>>()
        val opened = ArrayList<String>()
        var last = 9
        /** 있으면 저장이 이것을 기다린다(느린 서버). */
        var gate: CompletableDeferred<Unit>? = null
        var workGate: CompletableDeferred<Unit>? = null
        override suspend fun work(id: String): NovelWork {
            workGate?.await()
            opened += id
            return NovelWork(id, "등대", (1..last).map { NovelEpisode(it, "편지") }, place, true, emptyList(), emptyList())
        }
        override suspend fun text(id: String, n: Int) = NovelText(n, "편지", (1..60).joinToString("\n\n") { "${n}화의 $it 번째 문단. 등대의 불이 꺼지자 바다는 조용해졌다." })
        override suspend fun savePlace(id: String, body: NovelPlaceBody) {
            gate?.await()
            saved += id to body
            place = NovelPlace(body.n, body.pos, body.snip, body.len)
        }
        override suspend fun mark(id: String, body: NovelMarkBody): List<NovelPlace> = emptyList()
    }

    private val source = Fake()
    private val account = MutableStateFlow<Int?>(1)
    private var refreshed = 0
    private val window = NovelWindow(source, CoroutineScope(Dispatchers.Unconfined), account, onSaved = { refreshed++ })

    /** 읽기 버튼. 창이 그려지면 하는 받기([NovelBook.open])까지. */
    private fun press(work: String, n: Int? = null) {
        assertTrue(window.navigate(NOVEL_READ, buildMap { put("work", work); n?.let { put("n", "$it") } }))
        book.open()
    }
    private val book get() = window.book!!

    // ---- 1절: 누른 것 → 동작 ----

    @Test
    fun onlyTheReaderGoesToTheWindow() {
        assertFalse(window.navigate("novel/work", mapOf("work" to "a")))
        assertFalse(window.isOpen)
    }

    @Test
    fun pressingTheSameWorkKeepsThePlaceAndAsksToRaise() {
        press("a")
        assertTrue(window.isOpen && window.asks.value == 1 && book.at.n == 3)
        book.turn(At(3, 120))
        val before = book
        press("a"); press("a", 3)
        assertSame(before, book)
        assertEquals(At(3, 120), book.at, "이어 읽기 · 지금 읽는 화는 자리 그대로")
        assertEquals(3, window.asks.value, "누를 때마다 앞으로")
        press("a", 6)
        assertSame(before, book)
        assertEquals(At(6), book.at)
        assertEquals(1, book.picks, "막대·시트·찾기를 닫게 알린다")
    }

    @Test
    fun anEpisodeNewerThanTheWindowOpensAndJoinsTheList() {
        press("a")
        source.last = 12
        press("a", 12)
        assertEquals(At(12), book.at)
        assertTrue(book.episodes.any { it.n == 12 })
    }

    @Test
    fun anotherWorkSavesTheFirstAndReusesTheWindow() {
        press("a")
        book.turn(At(3, 120))
        press("b")
        assertEquals("b", book.id)
        assertEquals(listOf("a" to 120), source.saved.map { it.first to it.second.pos })
    }

    @Test
    fun pressingAnEpisodeWhileStillLoadingOpensThatEpisode() {
        val gate = CompletableDeferred<Unit>().also { source.workGate = it }
        press("a"); book.open()
        press("a", 7)
        gate.complete(Unit); book.open()
        assertEquals(At(7), book.at)
    }

    // ---- 3절: 닫기와 저장 ----

    @Test
    fun closingHidesAtOnceThenSavesThenRefreshesTheList() {
        val gate = CompletableDeferred<Unit>().also { source.gate = it }
        press("a")
        book.turn(At(3, 120))
        window.close()
        assertFalse(window.isOpen, "저장을 기다리지 않고 사라진다")
        assertEquals(0, refreshed)
        gate.complete(Unit)
        assertEquals(120, source.saved.single().second.pos)
        assertEquals(1, refreshed, "저장이 끝난 뒤 목록을 다시")
    }

    @Test
    fun openedOnlyIsNotSaved() {
        press("a"); book.open()
        window.close()
        assertTrue(source.saved.isEmpty(), "휴대폰에서 더 읽은 자리를 덮지 않는다")
    }

    @Test
    fun reopeningRightAfterClosingWaitsForTheSave() = runBlocking {
        val gate = CompletableDeferred<Unit>().also { source.gate = it }
        press("a"); book.open()
        book.turn(At(3, 120))
        window.close()
        source.opened.clear()
        press("a"); book.open()
        assertTrue(source.opened.isEmpty(), "저장이 끝나기 전에는 묻지 않는다")
        gate.complete(Unit)
        delay(100)
        assertEquals(At(3, 120), book.at)
    }

    @Test
    fun quittingSavesButNeverHoldsTheAppLongerThanItsLimit() = runBlocking {
        press("a"); book.open()
        book.turn(At(3, 120))
        window.flush()
        assertFalse(window.isOpen)
        assertEquals(120, source.saved.single().second.pos)
        // 이미 닫은 창의 저장도 기다리고, 서버가 답하지 않으면 1.5초에 놓는다
        source.gate = CompletableDeferred()
        press("a"); book.open(); book.turn(At(3, 300)); window.close()
        val t = TimeSource.Monotonic.markNow()
        window.flush()
        assertTrue(t.elapsedNow().inWholeMilliseconds in 1400..2200, "${t.elapsedNow()}")
        window.flush()
    }

    @Test
    fun signingOutThrowsTheWindowAndPendingSavesAway() {
        source.gate = CompletableDeferred()
        press("a"); book.open()
        book.turn(At(3, 120))
        window.close()
        press("b")
        val old = book
        account.value = null
        assertNull(window.book)
        account.value = 2
        source.gate!!.complete(Unit)
        assertTrue(source.saved.isEmpty(), "앞 계정의 저장이 다음 계정으로 나가지 않는다")
        press("b"); book.open()
        assertNotSame(old, book)
        book.turn(At(3, 50)); window.close()
        assertEquals(50, source.saved.single().second.pos, "다음 계정에서는 평소처럼")
    }

    // ---- 본창 ----

    /** 본창 스택에는 쌓이지 않는다. 앱 창이 없는 기기(휴대폰·웹)는 전처럼 쌓는다. */
    @Test
    fun theMainStackStaysWhereItWas(): Unit = runBlocking {
        val repo = ServerUiRepository(MoonletApi("http://127.0.0.1:9", tokenProvider = { null }))
        withContext(Dispatchers.Main) {
            val vm = menuStack(repo, NOVEL_MENU, elsewhere = window::navigate)
            vm.open(NOVEL_READ, mapOf("work" to "a", "n" to "4"))
            delay(600)
            assertEquals(listOf(NOVEL_MENU), vm.stack.map { it.route })
            assertEquals("a", book.id)
            val phone = menuStack(repo, NOVEL_MENU)
            phone.open(NOVEL_READ, mapOf("work" to "a"))
            delay(600)
            assertEquals(listOf(NOVEL_MENU, NOVEL_READ), phone.stack.map { it.route })
        }
    }

    // ---- 그리기 ----

    @Test
    fun windowButtonsStandOutOnEveryBackdrop() {
        for (bg in ReaderColors.THEMES.map { it.bg } + ReaderColors.CUSTOM) {
            val ink = if (needsLightInk(bg)) Color.White else Color.Black
            assertTrue(contrastRatio(ink, bg) >= 3, "$bg")
        }
        assertTrue(needsLightInk(Color.Black) && !needsLightInk(Color.White))
    }

    @Test
    fun textStartsBelowTheTitleBarButThePaperReachesTheTop() {
        for (scroll in listOf(false, true)) for ((w, h) in listOf(400 to 480, 800 to 900)) {
            val prefs = prefs(scroll).also { it.theme("paper") }
            val shot = draw(w, h, prefs, ThemeMode.LIGHT, bars = false)
            val (fg, bg) = prefs.colors(dark = false)
            assertEquals(bg.value, color(shot, 5, 1).value, "바탕은 창 위끝까지")
            for (y in 0 until TITLE) for (x in 0 until w) assertTrue(near(color(shot, x, y), bg), "scroll=$scroll ${w}x$h 제목 줄에 글이 없다 $x,$y")
            assertTrue((TITLE until TITLE + 60).any { y -> (0 until w).any { x -> near(color(shot, x, y), fg) } }, "첫 줄은 바로 아래에")
        }
    }

    @Test
    fun backdropFollowsBarsAndKeysWorkWithoutAClick() {
        val prefs = prefs(false).also { it.theme("black") }
        for (bars in listOf(false, true)) {
            press("a"); val b = book
            var seen: Color? = null
            val s = scene(800, 900, prefs, ThemeMode.LIGHT, bars) { seen = it }
            try {
                frames(s, 30)
                assertEquals(!bars, needsLightInk(seen!!), "앱은 라이트, 읽기 바탕은 검정 — 막대가 뜨면 앱 바탕을 따른다")
                val at = b.at
                s.sendKeyEvent(KeyEvent(Key.DirectionRight, KeyEventType.KeyDown)); frames(s, 4)
                assertTrue(b.at != at)
            } finally { s.close(); window.close() }
        }
    }

    /** 색을 고른 적이 없으면 창 위끝(OS 창 버튼 색의 바탕)도 앱 테마를 따라간다. */
    @Test
    fun defaultBackdropFollowsTheAppTheme() {
        for ((mode, want) in listOf(ThemeMode.LIGHT to Color(0xFFFFFFFF), ThemeMode.DARK to Color(0xFF1E1E1E))) {
            press("a")
            var seen: Color? = null
            val s = scene(800, 900, prefs(false), mode, bars = false) { seen = it }
            try { frames(s, 30); assertEquals(want, seen) } finally { s.close(); window.close() }
        }
    }

    @Test
    fun pickingFromOutsideClosesTheBars() {
        val prefs = prefs(false).also { it.theme("black") }
        press("a")
        var seen: Color? = null
        val s = scene(800, 900, prefs, ThemeMode.LIGHT, bars = true) { seen = it }
        try {
            frames(s, 10)
            assertFalse(needsLightInk(seen!!))
            press("a", 5); frames(s, 10)
            assertTrue(needsLightInk(seen!!), "막대가 닫혔다")
            assertEquals(5, book.at.n)
        } finally { s.close() }
    }

    @Test
    fun drawReaderWindow() {
        val out = File(System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return, "png").apply { mkdirs() }
        for ((w, h) in listOf(400 to 480, 800 to 900)) for (theme in listOf(TextPrefs.THEME_APP) + ReaderColors.THEMES.map { it.key }) for (bars in listOf(false, true))
            for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
                val name = "read-window-${w}x$h-$theme${if (bars) "-bars" else ""}${if (mode == ThemeMode.DARK) ".dark" else ""}.desktop.png"
                File(out, name).writeBytes(draw(w, h, prefs(false).also { it.theme(theme) }, mode, bars).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            }
    }

    // ---- 도구 ----

    private var clock = 0L
    private fun prefs(scroll: Boolean) = TextPrefs(PropertiesSettings(Properties())).also { it.scroll(scroll) }
    private fun frames(s: ImageComposeScene, n: Int) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    private fun scene(w: Int, h: Int, prefs: TextPrefs, mode: ThemeMode, bars: Boolean, onBackdrop: (Color) -> Unit = {}): ImageComposeScene {
        val b = book
        return ImageComposeScene(w, h, Density(1f)) {
            MoonletTheme(mode, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    CompositionLocalProvider(LocalExtraInsets provides WindowInsets(top = TITLE.dp), LocalDesktopViewer provides DesktopViewer()) {
                        NovelReader(b, prefs, {}, initialBars = bars, now = { 1_795_200_000_000L }, windowed = true, onBackdrop = onBackdrop)
                    }
                }
            }
        }
    }

    private fun draw(w: Int, h: Int, prefs: TextPrefs, mode: ThemeMode, bars: Boolean): Image {
        press("a", 1)
        val s = scene(w, h, prefs, mode, bars)
        return try { frames(s, 30); s.render(clock + 1_000_000_000L) } finally { s.close(); window.close() }
    }

    private fun color(image: Image, x: Int, y: Int): Color = Color(pixels.getOrPut(image) { Bitmap.makeFromImage(image) }.getColor(x, y))
    private val pixels = HashMap<Image, Bitmap>()
    private fun near(a: Color, b: Color) = kotlin.math.abs(a.red - b.red) + kotlin.math.abs(a.green - b.green) + kotlin.math.abs(a.blue - b.blue) < 0.12f

    private companion object {
        const val TITLE = 32
    }
}
