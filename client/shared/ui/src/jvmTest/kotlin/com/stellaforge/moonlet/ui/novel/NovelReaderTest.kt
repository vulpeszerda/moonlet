package com.stellaforge.moonlet.ui.novel

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelMarkBody
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.core.novel.NovelPlaceBody
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelText
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.core.novel.snipAt
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.reader.TextPrefs
import com.stellaforge.moonlet.ui.sdui.MENU_SCREENS
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 소설 이어 읽기(LEADER-1507) — 화가 끝나면 다음 화로, 앞으로 가면 앞 화로 이어지나, 자리를 언제 저장하나를 실제 누르기·굴리기로 본다.
 * 글은 모두 지어낸 것이다. 그림은 MOONLET_UI_SNAPSHOT_DIR이 있을 때만.
 */
@OptIn(ExperimentalComposeUiApi::class)
class NovelReaderTest {
    private val titles = listOf("첫눈", "편지 한 통", "꺼진 등불", "바다 안개", "손님")

    private inner class Fake(var last: Int, var place: NovelPlace = NovelPlace(1), var started: Boolean = false, val lines: Int = 40) : NovelSource {
        val asked = ArrayList<Int>()
        val saved = ArrayList<NovelPlaceBody>()
        var marks = emptyList<NovelPlace>()
        var broken = emptySet<Int>()
        val edited = HashMap<Int, String>()

        fun body(n: Int) = edited[n] ?: (1..lines).joinToString("\n\n") { "${n}화의 $it 번째 문단. 등대의 불이 꺼지자 바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다." }
        fun title(n: Int) = titles[(n - 1) % titles.size]
        override suspend fun work(id: String) = NovelWork(id, "등대지기의 겨울", (1..last).map { NovelEpisode(it, title(it)) }, place, started, (1 until place.n).toList(), marks)
        override suspend fun text(id: String, n: Int): NovelText {
            asked += n
            if (n in broken) throw ApiException(503, "이 화를 열지 못했어요")
            return NovelText(n, title(n), body(n))
        }
        override suspend fun savePlace(id: String, body: NovelPlaceBody) { saved += body }
        override suspend fun mark(id: String, body: NovelMarkBody): List<NovelPlace> {
            val m = NovelPlace(body.n, body.pos, body.snip, body.len)
            marks = if (body.on) marks + m else marks - m
            return marks
        }
    }

    private val now = CoroutineScope(Dispatchers.Unconfined)
    private fun book(source: NovelSource, n: Int? = null) = NovelBook(source, "abc", n, now, now)
    private fun prefs(scroll: Boolean) = TextPrefs(PropertiesSettings(Properties())).also { it.scroll(scroll) }

    // ---- 쪽 넘김 ----

    @Test
    fun pagesRunIntoTheNextEpisodeAndBack() {
        val source = Fake(3)
        val book = book(source)
        val s = scene { NovelReader(book, prefs(false), {}) }
        try {
            frames(s, 10)
            assertEquals(At(1), book.at)
            val pages = ArrayList<At>()
            while (book.at.n == 1) { pages += book.at; tap(s, RIGHT); assertTrue(pages.size < 100) }
            assertTrue(pages.size > 2, "한 화가 여러 쪽 ${pages.size}")
            assertEquals(At(2), book.at, "마지막 쪽 다음 = 다음 화 첫 쪽")
            assertTrue(1 in book.done)
            tap(s, LEFT)
            assertEquals(pages.last(), book.at, "첫 쪽 앞 = 앞 화 마지막 쪽(넘겨 온 그 쪽)")
        } finally {
            s.close()
        }
    }

    @Test
    fun backFromAnOpenedEpisodeGoesToThePreviousLastPage() {
        val source = Fake(5)
        val book = book(source, n = 3)
        val s = scene { NovelReader(book, prefs(false), {}) }
        try {
            frames(s, 10)
            assertEquals(At(3), book.at)
            tap(s, LEFT)
            assertEquals(2, book.at.n)
            assertTrue(book.at.edge == Edge.NONE && book.percent in 60..99, "앞 화 마지막 쪽 ${book.at} ${book.percent}%")
            tap(s, RIGHT)
            assertEquals(At(3), book.at)
        } finally {
            s.close()
        }
    }

    @Test
    fun lastEpisodeEndsAndANewOneContinuesRightThere() {
        val source = Fake(1, lines = 12)
        val book = book(source)
        val s = scene { NovelReader(book, prefs(false), {}) }
        try {
            frames(s, 10)
            var guard = 0
            while (book.at.edge != Edge.TAIL) { tap(s, RIGHT); assertTrue(guard++ < 50) }
            settle(s)
            source.saved.last().let { assertTrue(it.n == 1 && it.pos == it.len && 1 in it.done, "끝까지 읽음 $it") }
            assertEquals(100, book.percent)
            source.last = 2
            tap(s, LEFT); tap(s, RIGHT) // 끝에 다시 닿으면 목록을 다시 묻는다
            frames(s, 10)
            tap(s, RIGHT)
            assertEquals(2, book.at.n, "새 화로 이어진다")
        } finally {
            s.close()
        }
    }

    @Test
    fun failedNextEpisodeKeepsTheBookAndRetries() {
        val source = Fake(2, lines = 12).also { it.broken = setOf(2) }
        val book = book(source)
        val s = scene { NovelReader(book, prefs(false), {}) }
        try {
            frames(s, 10)
            var guard = 0
            while (book.at.edge != Edge.TAIL) { tap(s, RIGHT); assertTrue(guard++ < 50) }
            assertNotNull(book.failed[2])
            assertNotNull(book.chapters[1], "읽던 글은 그대로")
            source.broken = emptySet()
            var y = 300f
            while (book.at.n == 1 && y < 520f) { tap(s, Offset(180f, y)); y += 12f } // [다시]
            assertEquals(At(2), book.at)
        } finally {
            s.close()
        }
    }

    // ---- 스크롤 ----

    @Test
    fun scrollRunsThroughSeveralEpisodesBothWays() {
        val source = Fake(200, NovelPlace(23), started = true)
        val book = book(source)
        val s = scene { NovelReader(book, prefs(true), {}) }
        try {
            frames(s, 10)
            assertEquals(23, book.at.n)
            assertTrue(source.asked.toSet().size <= 3, "전체를 한꺼번에 받지 않는다 ${source.asked}")
            var guard = 0
            while (book.at.n < 25) { wheel(s, 12f); assertTrue(guard++ < 400, "${book.at}") }
            assertTrue(book.done.containsAll(listOf(23, 24)))
            guard = 0
            while (book.at.n > 21) { wheel(s, -12f); assertTrue(guard++ < 600, "${book.at}") }
            assertEquals(21, book.at.n, "위로 올리면 앞 화로")
        } finally {
            s.close()
        }
    }

    @Test
    fun scrollToTheVeryEndFinishesTheWork() {
        val source = Fake(2, NovelPlace(2), started = true, lines = 15)
        val book = book(source)
        val s = scene { NovelReader(book, prefs(true), {}) }
        try {
            frames(s, 10)
            var guard = 0
            while (!book.ended) { wheel(s, 12f); assertTrue(guard++ < 200) }
            settle(s)
            source.saved.last().let { assertTrue(it.n == 2 && it.pos == it.len && 2 in it.done, "$it") }
            source.last = 3
            wheel(s, -60f); repeat(20) { wheel(s, 12f) }
            assertNotNull(book.chapters[3], "끝에 다시 닿으면 새 화를 이어 받는다")
        } finally {
            s.close()
        }
    }

    // ---- 자리 ----

    @Test
    fun openingAloneSavesNothing() {
        for (scroll in listOf(false, true)) {
            val source = Fake(30)
            val body = source.body(23)
            val pos = body.indexOf("20 번째")
            source.place = NovelPlace(23, pos, snipAt(body, pos), body.length)
            source.started = true
            val book = book(source)
            val s = scene { NovelReader(book, prefs(scroll), {}) }
            try {
                frames(s, 10); settle(s); settle(s)
                assertEquals(23, book.at.n)
                assertTrue(source.saved.isEmpty(), "scroll=$scroll 열어만 두면 저장하지 않는다 ${source.saved}")
                if (scroll) wheel(s, 5f) else tap(s, RIGHT)
                settle(s)
                val got = source.saved.single()
                assertTrue(got.n == 23 && got.pos > 0 && got.snip == snipAt(body, got.pos) && got.len == body.length, "$got")
                settle(s)
                assertEquals(1, source.saved.size, "같은 자리를 다시 저장하지 않는다")
            } finally {
                s.close()
            }
        }
    }

    /** 읽는 중에 앱이 다크로 바뀌면(색을 고른 적 없을 때) 바탕이 바로 바뀌고, 읽던 글자가 든 쪽에 머문다. */
    @Test
    fun appThemeChangeRecolorsAndKeepsThePlace() {
        for (scroll in listOf(false, true)) {
            var mode by mutableStateOf(ThemeMode.LIGHT)
            val book = book(Fake(3))
            val p = prefs(scroll)
            val s = scene { MoonletTheme(mode) { NovelReader(book, p, {}) } }
            fun corner(): Int { clock += 16_000_000L; return Bitmap.makeFromImage(s.render(clock)).getColor(4, 4) }
            try {
                frames(s, 10)
                repeat(3) { if (scroll) wheel(s, 12f) else tap(s, RIGHT) }
                val reading = book.at
                assertTrue(reading.pos > 0, "scroll=$scroll $reading")
                assertEquals(0xFFFFFFFF.toInt(), corner())
                mode = ThemeMode.DARK
                frames(s, 10)
                assertEquals(0xFF1E1E1E.toInt(), corner())
                val after = book.at
                if (scroll) assertEquals(reading, after)
                else {
                    tap(s, RIGHT)
                    assertTrue(after.n == reading.n && reading.pos in after.pos until book.at.pos, "읽던 글자 $reading 가 쪽 $after..${book.at} 안에")
                }
            } finally {
                s.close()
            }
        }
    }

    @Test
    fun editedEpisodeOpensAtTheSameSentence() {
        for (scroll in listOf(false, true)) {
            val source = Fake(5)
            val body = source.body(3)
            val pos = body.indexOf("3화의 20 번째")
            source.place = NovelPlace(3, pos, snipAt(body, pos), body.length)
            source.started = true
            source.edited[3] = "앞에 새로 넣은 긴 문단. ".repeat(30) + "\n\n" + body
            val book = book(source)
            val s = scene { NovelReader(book, prefs(scroll), {}) }
            try {
                frames(s, 10)
                val at = book.chapter!!.body.indexOf("3화의 20 번째")
                assertTrue(book.at.pos <= at && at - book.at.pos < 1500, "scroll=$scroll ${book.at.pos} ~ $at")
                if (scroll) assertEquals(at, book.at.pos)
            } finally {
                s.close()
            }
        }
    }

    @Test
    fun pickedEpisodeStartsAtItsTopButTheReadingOneAtItsPlace() {
        val source = Fake(30, NovelPlace(23, 700, "", 2000), started = true)
        assertEquals(At(24), book(source, 24).also { it.open() }.at)
        assertTrue(book(source, 23).also { it.open() }.at.pos > 0)
        source.place = NovelPlace(30, 2000, "", 2000) // 다 읽은 화를 다시 고르면 처음부터
        assertEquals(At(30), book(source, 30).also { it.open() }.at)
    }

    @Test
    fun ownTitleLineIsNotRepeated() {
        fun titled(body: String) = Chapter(NovelEpisode(24, "바다 안개"), body).titled
        assertTrue(titled("아침이 되어도 안개는 걷히지 않았다."))
        assertTrue(titled("24화를 쓰던 날이었다."))
        assertEquals(false, titled("\n24화 바다 안개\n\n아침"))
        assertEquals(false, titled("제 24 화\n\n아침"))
        assertTrue(titled("124화 바다 안개"))
        // 본문에 든 제목 줄은 그 줄만 굵게, 쪽으로 나누는 글은 본문 그대로
        val own = Chapter(NovelEpisode(24, "바다 안개"), "24화 바다 안개\n\n아침")
        assertEquals("24화 바다 안개", own.page.substring(0, own.bold))
        assertEquals(own.body, own.page)
        val plain = Chapter(NovelEpisode(24, "바다 안개"), "아침")
        assertEquals("24화 바다 안개\n\n" to 0, plain.page.substring(0, plain.bold) to plain.ownTitle)
    }

    /** 본문이 "24화 …"로 시작하는 글(운영의 실제 꼴)도 두 방식 모두 화를 넘는다. */
    @Test
    fun episodesWithTheirOwnTitleLineRunOnToo() {
        for (scroll in listOf(false, true)) {
            val source = Fake(3).also { f -> (1..3).forEach { n -> f.edited[n] = "${n}화 ${f.title(n)}\n\n" + f.body(n) } }
            val book = book(source)
            val s = scene { NovelReader(book, prefs(scroll), {}) }
            try {
                frames(s, 10)
                var guard = 0
                while (book.at.n < 3) { if (scroll) wheel(s, 12f) else tap(s, RIGHT); assertTrue(guard++ < 400, "${book.at}") }
                assertTrue(book.done.containsAll(listOf(1, 2)))
            } finally {
                s.close()
            }
        }
    }

    // ---- 막대 ----

    @Test
    fun barsShowBookmarkAndEpisodeListJumps() {
        val source = Fake(30, NovelPlace(23), started = true)
        val book = book(source)
        var closed = 0
        val s = scene { NovelReader(book, prefs(false), { closed++ }) }
        try {
            frames(s, 10)
            tap(s, CENTER) // 가운데 = 막대
            tap(s, Offset(W - 72f, 32f)) // 책갈피
            assertEquals(listOf(23), book.marks.map { it.n })
            tap(s, Offset(W - 72f, 32f))
            assertTrue(book.marks.isEmpty() && source.marks.isEmpty())
            tap(s, Offset(90f, H - 24f - 8f - 22f)) // [화 목록]
            Thread.sleep(400); frames(s, 60)
            var y = H - 8f
            while (book.at.n == 23 && y > H / 2f) { tap(s, Offset(120f, y)); y -= 10f }
            assertTrue(book.at.n in 24..30 && book.at.pos == 0, "누른 화로 ${book.at}")
            assertEquals(0, closed)
        } finally {
            s.close()
        }
        val back = scene { NovelReader(book(source), prefs(true), { closed++ }, initialBars = true) }
        try {
            frames(back, 10)
            tap(back, Offset(24f, 32f))
            assertEquals(1, closed)
        } finally {
            back.close()
        }
    }

    @Test
    fun menuDrawsOnlyTheReaderNatively() {
        val screens = MENU_SCREENS.getValue(NOVEL_MENU)
        assertNotNull(screens.kind(NOVEL_READ, mapOf("work" to "abc")))
        assertNull(screens.kind("novel", emptyMap()))
        assertNull(screens.kind("novel/work", mapOf("work" to "abc")))
    }

    // ---- 스냅샷 ----

    @Test
    fun drawNovelReader() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val out = File(dir, "png").apply { mkdirs() }
        fun source(n: Int, percent: Int): Fake = Fake(70, started = true, lines = 30).also {
            val body = it.body(n)
            val pos = body.lastIndexOf('\n', body.length * percent / 100) + 1
            it.place = NovelPlace(n, pos, snipAt(body, pos), body.length)
        }
        fun shot(n: Int, percent: Int, scroll: Boolean, bars: Boolean = false, sheet: NovelSheet? = null, broken: Set<Int> = emptySet(), theme: String? = "paper"): @Composable () -> Unit {
            val book = book(source(n, percent).also { it.broken = broken })
            return { NovelReader(book, prefs(scroll).also { p -> theme?.let(p::theme) },{}, bars, sheet, now = { 1_795_200_000_000L }) }
        }
        val shots: Map<String, () -> (@Composable () -> Unit)> = mapOf(
            "novel-read-page" to { shot(24, 0, scroll = false) },
            "novel-read-app" to { shot(24, 0, scroll = false, theme = null) }, // 색을 고른 적 없는 기본값(앱 따라가기)
            "novel-read-seam" to { shot(23, 88, scroll = true) },
            // 두 줄 이상 문단이 빈 줄 없이 이어지는 소설 — 문단 사이도 줄 간격과 같다(#1198)
            "novel-read-scroll-dense" to {
                val dense = Fake(1).also { f -> f.edited[1] = f.body(1).replace("\n\n", "\n") }
                val book = book(dense);
                { NovelReader(book, prefs(true).also { p -> p.theme("paper") }, {}, now = { 1_795_200_000_000L }) }
            },
            "novel-read-bars" to { shot(23, 41, scroll = true, bars = true) },
            "novel-read-end" to { shot(70, 90, scroll = true) },
            "novel-read-failed" to { shot(23, 90, scroll = true, broken = setOf(24)) },
            "novel-read-episodes" to { shot(23, 41, scroll = false, sheet = NovelSheet.EPISODES) },
        )
        for ((name, make) in shots) for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val dark = if (mode == ThemeMode.DARK) ".dark" else ""
            File(out, "$name$dark.phone.png").writeBytes(png(scene(W, H, mode, make())))
            if (name == "novel-read-bars" || name == "novel-read-seam") File(out, "$name$dark.desktop.png").writeBytes(png(scene(1600, 881, mode, make())))
        }
    }

    // ---- 도구 ----

    private var clock = 0L

    private fun scene(w: Int = W, h: Int = H, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) = ImageComposeScene(w * 2, h * 2, Density(2f)) {
        MoonletTheme(mode, 1f) { Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() } }
    }

    private fun frames(s: ImageComposeScene, n: Int = 4) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    /** 저장은 멈춘 뒤 0.8초. */
    private fun settle(s: ImageComposeScene) { frames(s); Thread.sleep(1000); frames(s) }

    private fun tap(s: ImageComposeScene, at: Offset) {
        val p = Offset(at.x * 2, at.y * 2)
        val t = clock / 1_000_000
        s.sendPointerEvent(PointerEventType.Move, p, timeMillis = t)
        s.sendPointerEvent(PointerEventType.Press, p, timeMillis = t + 5)
        frames(s, 1)
        s.sendPointerEvent(PointerEventType.Release, p, timeMillis = t + 40)
        frames(s, 4)
    }

    private fun wheel(s: ImageComposeScene, dy: Float) {
        s.sendPointerEvent(PointerEventType.Scroll, Offset(W.toFloat(), H.toFloat()), scrollDelta = Offset(0f, dy), timeMillis = clock / 1_000_000)
        frames(s, 12)
    }

    private fun png(s: ImageComposeScene): ByteArray = try {
        frames(s, 10); Thread.sleep(400); frames(s, 30)
        s.render(clock + 1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
    } finally {
        s.close()
    }

    private companion object {
        const val W = 360
        const val H = 780
        val RIGHT = Offset(330f, 400f)
        val LEFT = Offset(30f, 400f)
        val CENTER = Offset(180f, 400f)
    }
}
