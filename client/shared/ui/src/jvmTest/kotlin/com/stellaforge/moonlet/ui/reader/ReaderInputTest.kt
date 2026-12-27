package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusManager
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.WindowInfo
import androidx.compose.ui.unit.Density
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelMarkBody
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.core.novel.NovelPlaceBody
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelText
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.novel.At
import com.stellaforge.moonlet.ui.novel.Edge
import com.stellaforge.moonlet.ui.novel.NovelBook
import com.stellaforge.moonlet.ui.novel.NovelReader
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** 데스크톱 글 읽기의 키·휠·포커스(집주인 지시 LEADER-1517): 마우스로 누르지 않고 두 읽기 화면을 두 방식으로 읽는다. 글은 지어낸 것이다. */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ReaderInputTest {
    private class Fake(val last: Int, val place: NovelPlace = NovelPlace(1), val lines: Int = 40) : NovelSource {
        val asked = ArrayList<Int>()
        val saved = ArrayList<NovelPlaceBody>()
        var broken = emptySet<Int>()
        override suspend fun work(id: String) = NovelWork(id, "등대", (1..last).map { NovelEpisode(it, "편지") }, place, place.n > 1, emptyList(), emptyList())
        override suspend fun text(id: String, n: Int): NovelText {
            asked += n
            if (n in broken) throw ApiException(503, "이 화를 열지 못했어요")
            return NovelText(n, "편지", (1..lines).joinToString("\n\n") { "${n}화의 $it 번째 문단. 등대의 불이 꺼지자 바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다." })
        }
        override suspend fun savePlace(id: String, body: NovelPlaceBody) { saved += body }
        override suspend fun mark(id: String, body: NovelMarkBody): List<NovelPlace> = emptyList()
    }

    private val now = CoroutineScope(Dispatchers.Unconfined)
    private fun book(source: NovelSource, n: Int? = null) = NovelBook(source, "abc", n, now, now)
    private fun prefs(scroll: Boolean) = TextPrefs(PropertiesSettings(Properties())).also { it.scroll(scroll) }

    // ---- 키 표 ----

    @Test
    fun keyTable() {
        for (k in listOf(Key.DirectionRight, Key.PageDown, Key.Spacebar)) assertEquals(TextKey.NEXT, textKey(k))
        for (k in listOf(Key.DirectionLeft, Key.PageUp)) assertEquals(TextKey.PREV, textKey(k))
        assertEquals(TextKey.LINE_DOWN, textKey(Key.DirectionDown))
        assertEquals(TextKey.LINE_UP, textKey(Key.DirectionUp))
        for (k in listOf(Key.Escape, Key.Enter, Key.Tab, Key.One, Key.F11)) assertEquals(null, textKey(k))
    }

    // ---- 이어 읽기: 쪽 넘김 ----

    @Test
    fun keysTurnPagesAndRunAcrossEpisodes() {
        val book = book(Fake(3))
        desktop({ NovelReader(book, prefs(false), {}) }) { s ->
            for ((next, prev) in listOf(Key.DirectionRight to Key.DirectionLeft, Key.DirectionDown to Key.DirectionUp, Key.PageDown to Key.PageUp, Key.Spacebar to Key.PageUp)) {
                assertEquals(At(1), book.at)
                assertTrue(press(s, next))
                assertTrue(book.at.n == 1 && book.at.pos > 0, "$next ${book.at}")
                press(s, prev)
                assertEquals(At(1), book.at, "$prev")
            }
            val pages = ArrayList<At>()
            while (book.at.n == 1) { pages += book.at; press(s, Key.DirectionRight); assertTrue(pages.size < 100) }
            assertEquals(At(2), book.at, "마지막 쪽 다음 = 다음 화 첫 쪽")
            press(s, Key.DirectionLeft)
            assertEquals(pages.last(), book.at, "첫 쪽 앞 = 앞 화 마지막 쪽")
        }
    }

    /** 누르고 있기: 화면을 다시 그리기 전에 키가 여러 번 와도 쪽도 화도 건너뛰지 않는다. */
    @Test
    fun heldKeySkipsNothing() {
        val book = book(Fake(5))
        desktop({ NovelReader(book, prefs(false), {}) }) { s ->
            val one = ArrayList<At>()
            while (book.at.n < 3) { one += book.at; press(s, Key.DirectionRight); assertTrue(one.size < 200) }
            val again = book(Fake(5))
            desktop({ NovelReader(again, prefs(false), {}) }) { t ->
                val held = ArrayList<At>()
                while (again.at.n < 3) {
                    held += again.at
                    repeat(3) { t.sendKeyEvent(KeyEvent(Key.DirectionRight, KeyEventType.KeyDown)) }
                    frames(t)
                    assertTrue(held.size < 200)
                }
                assertEquals(one, held)
            }
        }
    }

    @Test
    fun wheelTurnsPagesAndRunsAcrossEpisodes() {
        val book = book(Fake(3))
        desktop({ NovelReader(book, prefs(false), {}) }) { s ->
            wheel(s, 1f)
            val second = book.at
            assertTrue(second.n == 1 && second.pos > 0)
            // 0.25초 안에 잇달아 온 휠은 한 번으로
            s.sendPointerEvent(PointerEventType.Scroll, MID, scrollDelta = Offset(0f, 1f), timeMillis = clock / 1_000_000)
            frames(s, 1)
            s.sendPointerEvent(PointerEventType.Scroll, MID, scrollDelta = Offset(0f, 1f), timeMillis = clock / 1_000_000)
            frames(s, 20)
            wheel(s, -1f)
            assertEquals(second, book.at)
            wheel(s, -1f)
            assertEquals(At(1), book.at)
            var guard = 0
            while (book.at.n == 1) { wheel(s, 1f); assertTrue(guard++ < 100) }
            assertEquals(At(2), book.at)
            wheel(s, -1f)
            assertEquals(1, book.at.n, "앞 화로")
        }
    }

    @Test
    fun failedEpisodeIsAskedAgainByKeyButNotFlooded() {
        for (scroll in listOf(false, true)) {
            val source = Fake(2, lines = 12).also { it.broken = setOf(2) }
            val book = book(source)
            desktop({ NovelReader(book, prefs(scroll), {}) }) { s ->
                repeat(60) { press(s, Key.PageDown) }
                assertNotNull(book.failed[2])
                val before = source.asked.count { it == 2 }
                repeat(60) { s.sendKeyEvent(KeyEvent(Key.PageDown, KeyEventType.KeyDown)); wheel(s, 1f) }
                val more = source.asked.count { it == 2 } - before
                assertTrue(more <= 8, "scroll=$scroll 잇달아 와도 1초에 한 번 $more")
                source.broken = emptySet()
                Thread.sleep(1050)
                press(s, Key.PageDown); frames(s, 40)
                assertNotNull(book.chapters[2], "scroll=$scroll 키로 다시 받는다")
                repeat(30) { press(s, Key.PageDown); frames(s, 20) }
                assertEquals(2, book.at.n)
            }
        }
    }

    // ---- 이어 읽기: 스크롤 ----

    @Test
    fun keysScrollAcrossEpisodesAndSaveThePlace() {
        val source = Fake(5, NovelPlace(3, 900, "", 2500))
        val book = book(source)
        desktop({ NovelReader(book, prefs(true), {}) }) { s ->
            val open = book.at
            assertEquals(3, open.n)
            press(s, Key.PageDown); frames(s, 40)
            val page = book.at
            assertTrue(page.n == 3 && page.pos > open.pos, "한 화면 $page")
            repeat(4) { press(s, Key.DirectionDown); frames(s, 40) }
            val lines = book.at
            assertTrue(lines.n == 3 && lines.pos > page.pos, "조금씩 $lines")
            Thread.sleep(1000); frames(s)
            assertEquals(lines.pos, source.saved.last().pos, "키로 옮긴 자리도 저장")
            repeat(4) { press(s, Key.DirectionUp); frames(s, 40) }
            assertTrue(book.at.n == 3 && book.at.pos < lines.pos)
            var guard = 0
            while (book.at.n < 5) { press(s, Key.Spacebar); assertTrue(guard++ < 400, "${book.at}") }
            guard = 0
            while (book.at.n > 2) { press(s, Key.PageUp); assertTrue(guard++ < 400, "${book.at}") }
        }
    }

    /** 넓은 창: 글(720dp) 바깥 빈 곳에 마우스를 두고 굴려도 움직인다. */
    @Test
    fun wheelScrollsFromTheMarginOfAWideWindow() {
        val edge = Offset(60f, 400f)
        val book = book(Fake(3))
        desktop({ NovelReader(book, prefs(true), {}) }, w = 1600) { s ->
            repeat(10) { wheel(s, 3f, edge) }
            assertTrue(book.at.pos > 0, "${book.at}")
        }
        var rec: ReadingRecord? = null
        desktop({ Text(prefs(true)) { rec = it } }, w = 1600) { s ->
            repeat(10) { wheel(s, 3f, edge) }
            assertTrue(settled(s) { rec } > 0)
        }
    }

    // ---- 포커스 ----

    @Test
    fun keysStillWorkAfterBarsSheetAndFind() {
        val book = book(Fake(30, NovelPlace(5)))
        desktop({ NovelReader(book, prefs(false), {}) }) { s ->
            fun works(why: String) {
                frames(s, 30)
                val a = book.at
                press(s, Key.DirectionRight); assertTrue(book.at != a, "$why: 다음")
                press(s, Key.DirectionLeft); assertEquals(a, book.at, "$why: 앞")
            }
            fun dead(why: String) {
                frames(s, 30)
                val a = book.at
                for (k in listOf(Key.DirectionRight, Key.DirectionDown, Key.PageDown, Key.Spacebar)) press(s, k)
                wheel(s, 1f)
                assertEquals(a, book.at, why)
            }
            works("열자마자")
            tap(s, MID); works("막대를 연 채")
            tap(s, Offset(W - 72f, 32f)); works("막대 버튼을 누른 뒤")
            tap(s, MID); works("막대를 닫은 뒤")
            tap(s, MID)
            tap(s, Offset(W - 120f, 32f)) // 찾기
            dead("찾기 칸이 열린 동안")
            press(s, Key.Escape); works("찾기를 닫은 뒤")
            tap(s, Offset(90f, H - 24f - 8f - 22f)) // [화 목록]
            Thread.sleep(400); frames(s, 40)
            dead("시트가 열린 동안")
            tap(s, Offset(180f, 12f)); Thread.sleep(400); frames(s, 40) // 시트 바깥
            works("시트를 닫은 뒤")
        }
    }

    @Test
    fun keysWorkAgainWhenTheWindowGetsFocusBack() {
        val window = object : WindowInfo { override var isWindowFocused by mutableStateOf(true) }
        val book = book(Fake(3))
        var focus: FocusManager? = null
        desktop({
            focus = LocalFocusManager.current
            CompositionLocalProvider(LocalWindowInfo provides window) { NovelReader(book, prefs(false), {}) }
        }) { s ->
            window.isWindowFocused = false; frames(s, 30)
            focus!!.clearFocus(force = true); frames(s)
            press(s, Key.DirectionRight)
            assertEquals(At(1), book.at, "전제: 포커스를 놓치면 안 듣는다")
            window.isWindowFocused = true; frames(s, 30)
            press(s, Key.DirectionRight)
            assertTrue(book.at.pos > 0)
        }
    }

    /** 실제처럼 Dialog 안에 띄워도 클릭 없이 키가 먹고, Esc는 가로채지 않는다(실제 창이 남은 Esc를 뒤로 가기로 바꿔 Dialog를 닫는다 — 시험 장면에는 그 창이 없다). */
    @Test
    fun insideTheDialogKeysWorkAndEscIsLeftAlone() {
        val book = book(Fake(3))
        desktop({
            Dialog(onDismissRequest = {}, properties = DialogProperties(usePlatformDefaultWidth = false)) { NovelReader(book, prefs(false), {}) }
        }) { s ->
            press(s, Key.DirectionRight)
            assertTrue(book.at.pos > 0)
            assertFalse(press(s, Key.Escape))
        }
    }

    // ---- 서재 글 뷰어 ----

    private val text = (1..200).joinToString("\n") { "$it 번째 줄. 등대의 불이 꺼지자 바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다." }

    @Composable
    private fun Text(prefs: TextPrefs, onRecord: (ReadingRecord) -> Unit) = TextReader("등대.txt", text, ENC_UTF8, ENC_UTF8,
        ReadingRecord("local", "이 PC", "/글/등대.txt", 1000, "등대.txt", KIND_TEXT, "/", pos = 0, total = text.length), prefs, onRecord, {}, {}, {})

    @Test
    fun libraryTextTurnsByKeyAndWheel() {
        var rec: ReadingRecord? = null
        desktop({ Text(prefs(false)) { rec = it } }) { s ->
            fun pos(): Int = settled(s) { rec }
            press(s, Key.DirectionRight)
            val second = pos()
            assertTrue(second > 0)
            press(s, Key.DirectionDown)
            val third = pos()
            assertTrue(third > second)
            wheel(s, -1f)
            assertEquals(second, pos())
            wheel(s, 1f)
            assertEquals(third, pos())
            press(s, Key.PageUp); press(s, Key.DirectionUp)
            assertEquals(0, pos())
            // 찾기가 열린 동안은 그대로, 닫으면 다시
            tap(s, MID); tap(s, Offset(W - 120f, 32f)); frames(s, 30)
            press(s, Key.DirectionRight); press(s, Key.Spacebar); wheel(s, 1f)
            assertEquals(0, pos())
            press(s, Key.Escape); frames(s, 30)
            press(s, Key.Spacebar)
            assertEquals(second, pos())
            repeat(200) { press(s, Key.PageDown) }
            assertTrue(pos() in second until text.length)
            assertTrue(rec?.finished == true, "키만으로 끝까지")
        }
    }

    @Test
    fun libraryTextScrollsByKey() {
        var rec: ReadingRecord? = null
        desktop({ Text(prefs(true)) { rec = it } }) { s ->
            fun pos(): Int { frames(s, 40); return settled(s) { rec } }
            press(s, Key.Spacebar)
            val page = pos()
            assertTrue(page > 0)
            repeat(3) { press(s, Key.DirectionDown) } // 한 문단이 세 줄보다 길 수 있다
            val line = pos()
            assertTrue(line > page && line - page < page, "방향키는 한 화면보다 조금 $page → $line")
            // 누르고 있기: 늦은 자리로 되돌아가 끊기지 않는다
            repeat(20) { s.sendKeyEvent(KeyEvent(Key.DirectionDown, KeyEventType.KeyDown)); frames(s, 2) }
            val held = pos()
            assertTrue(held - line > (line - page) * 3, "스무 번이면 세 번의 여섯 배쯤 $line → $held")
            repeat(60) { press(s, Key.PageUp) }
            assertEquals(0, pos())
        }
    }

    // ---- 휴대폰 ----

    @Test
    fun phoneIgnoresKeysAndWheel() {
        val book = book(Fake(3))
        run({ NovelReader(book, prefs(false), {}) }, W) { s ->
            assertFalse(press(s, Key.DirectionRight)); press(s, Key.Spacebar); wheel(s, 1f)
            assertEquals(At(1), book.at)
            assertEquals(Edge.NONE, book.at.edge)
        }
    }

    // ---- 도구 ----

    private var clock = 0L

    private fun desktop(content: @Composable () -> Unit, w: Int = W, act: (ImageComposeScene) -> Unit) =
        run({ CompositionLocalProvider(LocalDesktopViewer provides DesktopViewer()) { content() } }, w, act)

    private fun run(content: @Composable () -> Unit, w: Int, act: (ImageComposeScene) -> Unit) {
        val s = ImageComposeScene(w, H, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) { Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() } }
        }
        try { frames(s, 30); act(s) } finally { s.close() }
    }

    private fun frames(s: ImageComposeScene, n: Int = 4) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    /** 기록은 멈춘 뒤 0.4초(실제 시간)에 남는다 — 0.8초 동안 그대로일 때의 자리. */
    private fun settled(s: ImageComposeScene, rec: () -> ReadingRecord?): Int {
        var last = rec()?.pos
        var same = 0
        while (same < 8) { Thread.sleep(100); frames(s); val p = rec()?.pos; if (p == last) same++ else { same = 0; last = p } }
        return last ?: 0
    }

    /** 받았으면 true. */
    private fun press(s: ImageComposeScene, key: Key): Boolean {
        val took = s.sendKeyEvent(KeyEvent(key, KeyEventType.KeyDown))
        s.sendKeyEvent(KeyEvent(key, KeyEventType.KeyUp))
        frames(s)
        return took
    }

    private fun wheel(s: ImageComposeScene, dy: Float, at: Offset = MID) {
        s.sendPointerEvent(PointerEventType.Scroll, at, scrollDelta = Offset(0f, dy), timeMillis = clock / 1_000_000)
        frames(s, 20)
    }

    private fun tap(s: ImageComposeScene, at: Offset) {
        val t = clock / 1_000_000
        s.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
        s.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 5)
        frames(s, 1)
        s.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 40)
        frames(s)
    }

    private companion object {
        const val W = 360
        const val H = 780
        val MID = Offset(180f, 400f)
    }
}
