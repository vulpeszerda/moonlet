package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.sp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelMarkBody
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.core.novel.NovelPlaceBody
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelText
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.novel.NovelBook
import com.stellaforge.moonlet.ui.novel.NovelReader
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.jetbrains.skia.Bitmap
import java.util.Properties
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 스크롤 보기의 줄 간격(#1198): 문단이 바뀌는 자리도 문단 안의 줄 사이와 같다. 그린 화면에서 글자가 시작하는 가로줄을 찾아 잰다.
 * 본문은 모두 "가"라서 줄마다 글자 위끝이 기준선에서 같은 거리에 있다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ScrollLineSpacingTest {
    private val long = "가".repeat(30) // 360dp 폭에서 두 줄
    /** 두 줄 문단 둘 · 한 줄 문단 둘 · 빈 줄 · 한 줄 문단. */
    private val body = listOf(long, long, "가가", "가가", "", "가가").joinToString("\n")
    /** [body]에서 이웃한 글줄 사이가 몇 줄 높이인가. */
    private val steps = listOf(1, 1, 1, 1, 1, 2)

    @Test
    fun textParagraphsKeepTheLineHeight() {
        for ((line, _) in TextPrefs.LINES) {
            val p = prefs(line, scroll = true)
            val gaps = gaps { Text(body, p) {} }
            assertPitch(steps, gaps, p, "글 $line")
        }
    }

    @Test
    fun novelParagraphsKeepTheLineHeight() {
        for ((line, _) in TextPrefs.LINES) {
            val p = prefs(line, scroll = true)
            // 첫 간격은 본문 속 화 제목 → 첫 문단
            val book = book("1화 가가\n$body")
            val gaps = gaps { NovelReader(book, p, {}) }
            assertTrue(abs(gaps.first() - pitch(p)) <= TITLE_SLACK, "본문 속 제목 $line: $gaps")
            assertPitch(steps, gaps.drop(1), p, "소설 $line")
        }
    }

    /** 따로 붙이는 화 제목도 본문 속 제목과 같은 줄 높이(+ 원래 있던 아래 여백). */
    @Test
    fun separateNovelTitleKeepsTheLineHeight() {
        val p = prefs(1.7f, scroll = true)
        val book = book(body)
        val gaps = gaps { NovelReader(book, p, {}) }
        assertTrue(abs(gaps.first() - pitch(p) - Space.LG.value * DENSITY) <= TITLE_SLACK, "화 제목: $gaps")
        assertPitch(steps, gaps.drop(1), p, "제목 뒤")
    }

    /** 쪽 넘김은 그대로: 여백 설정이 없는 글 모양으로 나눈 자리에서 쪽이 시작한다. */
    @Test
    fun pagesStillStartWhereThePlainStyleBreaks() {
        val text = (1..60).joinToString("\n") { "$it 번째 문단. " + "바람이 차가웠고 멀리서 종소리가 들렸다. ".repeat(it % 4 + 1) }
        val p = prefs(1.7f, scroll = false)
        var measurer: TextMeasurer? = null
        var saved = 0
        val s = scene { measurer = rememberTextMeasurer(); Text(text, p) { saved = it.pos } }
        try {
            frames(s)
            val pager = TextPager(text, measurer!!, TextStyle(fontSize = p.size.sp, lineHeight = (p.size * p.line).sp, fontFamily = p.family),
                ((W - Space.XL.value * 2) * DENSITY).toInt(), ((H - STATUS_HEIGHT.value - Space.LG.value * 2) * DENSITY).toInt())
            var start = 0
            repeat(3) {
                start = pager.pageEnd(start)
                tap(s, Offset(W - 30f, H / 2f))
                frames(s); Thread.sleep(600); frames(s)
                assertEquals(start, saved, "${it + 2}쪽의 시작")
            }
        } finally {
            s.close()
        }
    }

    // ---- 도구 ----

    private fun pitch(p: TextPrefs) = p.size * p.line * DENSITY

    /** 첫 간격(두 줄 문단 안의 줄 사이)과 나머지가 같고, 설정한 줄 높이와도 같다. 글자 위·아래를 저마다 픽셀로 올림해 한 줄이 2px까지 크다. */
    private fun assertPitch(steps: List<Int>, gaps: List<Int>, p: TextPrefs, what: String) {
        assertEquals(steps.size, gaps.size, "$what 줄 수 $gaps")
        steps.zip(gaps).forEach { (n, gap) ->
            assertTrue(abs(gap - n * gaps.first()) <= n, "$what: 문단 안 ${gaps.first()}px, 잰 간격 $gaps")
            assertTrue(abs(gap - n * pitch(p)) <= n * 2f, "$what: 줄 높이 ${pitch(p)}px, 잰 간격 $gaps")
        }
    }

    /** 글자가 시작하는 가로줄 사이의 px. 맨 아래 상태 줄은 뺀다. */
    private fun gaps(content: @Composable () -> Unit): List<Int> {
        val s = scene(content)
        try {
            frames(s, 10)
            val bmp = Bitmap.makeFromImage(s.render(clock))
            // 소설 끝 안내(Tail)는 본문과 떨어진 가운데라, 왼쪽에 글자가 있는 줄만 본문으로 친다. 가운데 놓인 제목은 맨 위 한 줄뿐이다
            fun ink(y: Int, to: Int) = (0 until to).any { x -> (bmp.getColor(x, y) and 0xFF) < 0x80 }
            val left = ((Space.XL.value + 30) * DENSITY).toInt()
            val rows = 0 until ((H - STATUS_HEIGHT.value) * DENSITY).toInt()
            val tops = rows.filter { y -> ink(y, bmp.width) && (y == 0 || !ink(y - 1, bmp.width)) }
            val body = tops.filter { y -> ink(y + 8, left) }
            val title = tops.first().takeIf { it < body.first() }
            return (listOfNotNull(title) + body).zipWithNext { a, b -> b - a }
        } finally {
            s.close()
        }
    }

    private fun prefs(line: Float, scroll: Boolean) =
        TextPrefs(PropertiesSettings(Properties())).also { it.theme("white"); it.line(line); it.scroll(scroll) }

    @Composable
    private fun Text(text: String, p: TextPrefs, onRecord: (ReadingRecord) -> Unit) = TextReader("a.txt", text, ENC_UTF8, ENC_UTF8,
        ReadingRecord("server", "맥미니", "/a.txt", 1, "a.txt", KIND_TEXT, pos = 0, total = text.length), p, onRecord, {}, {}, {}, now = { 1_795_200_000_000L })

    private fun book(body: String): NovelBook {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        return NovelBook(object : NovelSource {
            override suspend fun work(id: String) = NovelWork(id, "가", listOf(NovelEpisode(1, "가가")), NovelPlace(1), false, emptyList(), emptyList())
            override suspend fun text(id: String, n: Int) = NovelText(n, "가가", body)
            override suspend fun savePlace(id: String, body: NovelPlaceBody) {}
            override suspend fun mark(id: String, body: NovelMarkBody) = emptyList<NovelPlace>()
        }, "abc", null, scope, scope)
    }

    private var clock = 0L

    private fun scene(content: @Composable () -> Unit) = ImageComposeScene(W * DENSITY, H * DENSITY, Density(DENSITY.toFloat())) {
        MoonletTheme(ThemeMode.LIGHT, 1f) { Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() } }
    }

    private fun frames(s: ImageComposeScene, n: Int = 4) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    private fun tap(s: ImageComposeScene, at: Offset) {
        val p = at * DENSITY.toFloat()
        val t = clock / 1_000_000
        s.sendPointerEvent(PointerEventType.Move, p, timeMillis = t)
        s.sendPointerEvent(PointerEventType.Press, p, timeMillis = t + 5)
        frames(s, 1)
        s.sendPointerEvent(PointerEventType.Release, p, timeMillis = t + 40)
        frames(s)
    }

    private companion object {
        const val W = 360
        const val H = 780
        const val DENSITY = 2
        /** 제목은 글자("1화")와 굵기가 달라 글자 위끝이 몇 px 다르다. 고치기 전의 차이(약 19px)보다는 훨씬 작다. */
        const val TITLE_SLACK = 6f
    }
}
