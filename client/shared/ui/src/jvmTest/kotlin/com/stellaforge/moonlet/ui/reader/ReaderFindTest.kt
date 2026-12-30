package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.platform.InterceptPlatformTextInput
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.PlatformTextInputMethodRequest
import androidx.compose.ui.platform.SoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelMarkBody
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.core.novel.NovelPlaceBody
import com.stellaforge.moonlet.core.novel.NovelSource
import com.stellaforge.moonlet.core.novel.NovelText
import com.stellaforge.moonlet.core.novel.NovelWork
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatFind
import com.stellaforge.moonlet.ui.chat.FindBar
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.novel.NovelBook
import com.stellaforge.moonlet.ui.novel.NovelReader
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import java.util.Properties
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 글 읽기 화면의 찾기(issue #1209): 찾은 줄이 늘 찾기 칸 아래끝 + 16dp에, Enter는 뒤로, 검색 키는 키보드만 내린다. 글은 지어낸 것이다. */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ReaderFindTest {
    private val filler = "바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다."

    /** 60문단. 첫 줄 "가락지", 9·11·13에 등대·등불·등대, 20은 화면보다 긴 문단(끝쪽에 나침반 둘), 마지막 줄 "하모니카". */
    private val paras = (0..60).map { i ->
        when (i) {
            0 -> "가락지를 잃은 날이었다. $filler"
            9, 13 -> "등대가 보였다. $filler"
            11 -> "등불이 흔들렸다. $filler"
            20 -> (1..30).joinToString(" ") { filler } + " 나침반을 꺼냈다. " + filler + " " + filler + " 다시 나침반을 넣었다. " + filler
            60 -> "$filler 마지막에 하모니카"
            else -> "$i 번째 문단. $filler"
        }
    }
    private val text = paras.joinToString("\n")
    private fun start(i: Int) = paras.take(i).sumOf { it.length + 1 }

    private inner class Source(val place: NovelPlace) : NovelSource {
        override suspend fun work(id: String) = NovelWork(id, "등대", (1..2).map { NovelEpisode(it, "편지") }, place, place.pos > 0, emptyList(), emptyList())
        override suspend fun text(id: String, n: Int) = NovelText(n, "편지", text)
        override suspend fun savePlace(id: String, body: NovelPlaceBody) {}
        override suspend fun mark(id: String, body: NovelMarkBody) = listOf(NovelPlace(body.n, body.pos, body.snip, body.len))
    }

    /** 읽기 화면 하나를 띄운 시험대. */
    private inner class Stage(val novel: Boolean, val scroll: Boolean, from: Int = 0, val title: Int = 0) {
        val find = ChatFind()
        val book = NovelBook(Source(NovelPlace(1, from, "", text.length)), "abc", null, now, now)
        var rec = ReadingRecord("local", "이 PC", "/글/등대.txt", 1000, "등대.txt", KIND_TEXT, "/", pos = from, total = text.length)
        var hides = 0
        var ime: ((ImeAction) -> Unit)? = null
        private val prefs = TextPrefs(PropertiesSettings(Properties())).also { it.scroll(scroll); it.theme("white") }
        private val keyboard = object : SoftwareKeyboardController {
            override fun show() {}
            override fun hide() { hides++ }
        }
        val s = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalExtraInsets provides WindowInsets(top = title.dp), LocalSoftwareKeyboardController provides keyboard) {
                    ImeSpy({ ime = it }) {
                        Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                            if (novel) NovelReader(book, prefs, {}, initialBars = true, now = { 0L }, windowed = title > 0, find = find)
                            else TextReader("등대.txt", text, ENC_UTF8, ENC_UTF8, rec, prefs, { rec = it }, {}, {}, {}, initialBars = true, now = { 0L }, find = find)
                        }
                    }
                }
            }
        }
        val name = "${if (novel) "소설" else "서재"} ${if (scroll) "스크롤" else "쪽"}"
        fun open() { find.open = true; find.focusAsks++; frames(s, 8) }
        fun type(q: String) { find.query = q; frames(s, 8) }
        fun shot(): Image { frames(s, 2); clock += 16_000_000L; return s.render(clock) }
        fun at() = find.at!!.substringAfter(':').toInt()
        fun key(k: Key, shift: Boolean = false) {
            for (t in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) s.sendKeyEvent(KeyEvent(k, t, isShiftPressed = shift))
            frames(s, 8)
        }
        fun assertAtSpot(why: String) {
            val y = marks(shot())
            assertTrue(y.any { abs(it - (title + SPOT)) <= 2 }, "$name $why: 찾은 줄 위끝 ${title + SPOT} ≠ $y")
        }
    }

    private fun each(from: Int = 0, title: Int = 0, scrolls: List<Boolean> = listOf(true, false), act: Stage.() -> Unit) {
        for (novel in listOf(false, true)) for (scroll in scrolls) {
            val stage = Stage(novel, scroll, from, title)
            try { frames(stage.s, 12); stage.act() } finally { stage.s.close() }
        }
    }

    // ---- 자리 ----

    @Test
    fun foundLineSitsRightBelowTheBar() {
        for (title in listOf(0, 32)) each(title = title) {
            open()
            type("가락지"); assertAtSpot("글 맨 처음 줄")
            type("나침반"); assertAtSpot("긴 문단의 아래쪽 줄")
            val first = at()
            find.step(listOf(find.at!!, find.at!!.replace("$first", "${text.lastIndexOf("나침반")}")), 1); frames(s, 8)
            assertTrue(at() > first); assertAtSpot("같은 문단 안의 다음 낱말")
            type("하모니카"); assertAtSpot("글 맨 끝 줄")
        }
    }

    @Test
    fun closingPutsThePageBackAndNeverRepaginates() = each(scrolls = listOf(false)) {
        val before = pixels(shot())
        open(); type("가락지"); assertAtSpot("첫 쪽")
        find.close(); frames(s, 8)
        assertContentEquals(before, pixels(shot()), "$name 닫으면 제자리")
        open(); type("가락지"); type("가락지없음")
        find.close(); frames(s, 8)
        assertContentEquals(before, pixels(shot()), "$name 없음이어도 제자리")
    }

    /** 스크롤: 찾기 칸을 열거나 닫아도 보던 글이 움직이지 않는다. */
    @Test
    fun scrollStaysPutWhenTheBarOpensAndCloses() = each(from = start(15), scrolls = listOf(true)) {
        val before = pixels(shot(), 200, 600)
        open()
        assertContentEquals(before, pixels(shot(), 200, 600), "$name 열 때")
        type("나침반"); val y = marks(shot()).first()
        find.query = "없는말"; frames(s, 8)
        assertEquals(emptyList(), marks(shot()))
        find.query = "나침반"; frames(s, 8)
        assertEquals(y, marks(shot()).first())
        val found = pixels(shot(), 400, 600)
        find.close(); frames(s, 8)
        assertContentEquals(found, pixels(shot(), 400, 600), "$name 닫을 때")
    }

    @Test
    fun handScrollIsNotPulledBackButAskingAgainIs() = each(scrolls = listOf(true)) {
        open(); type("하모니카"); assertAtSpot("찾음")
        wheel(s, -3f)
        val y = marks(shot())
        assertTrue(y.isNotEmpty() && y.first() > SPOT + 20, "$name 손으로 굴러간다 $y")
        frames(s, 30)
        assertEquals(y, marks(shot()), "$name 다시 끌어오지 않는다")
        key(Key.Enter); assertAtSpot("하나뿐인 낱말을 다시 고름")
    }

    @Test
    fun anotherPageIsNotShifted() = each(scrolls = listOf(false)) {
        tap(s, Offset(330f, 400f)); val second = pixels(shot(), 200, 600)
        tap(s, Offset(30f, 400f))
        open(); type("가락지"); assertAtSpot("찾음")
        tap(s, Offset(330f, 400f))
        assertContentEquals(second, pixels(shot(), 200, 600), "$name 넘긴 쪽은 제자리")
    }

    // ---- 읽는 자리 ----

    @Test
    fun typingOnGoesForwardFromTheFoundWord() = each(from = start(10)) {
        open()
        type("등"); assertEquals(start(11), at(), name)
        type("등ㄷ"); assertEquals(null, find.at, name)
        type("등대"); assertEquals(start(13), at(), "$name 화면 위쪽의 9번째 문단으로 되돌아가지 않는다")
        assertAtSpot("이어 침")
    }

    @Test
    fun bookmarkSticksToTheFoundParagraph() = each(from = start(10), scrolls = listOf(true)) {
        open(); type("나침반")
        Thread.sleep(500); frames(s, 4)
        // 저장은 실제 시계로 0.4초 뒤다 — 전체 묶음처럼 바쁘면 늦으니 5초까지 기다린다
        if (!novel) for (i in 1..50) { if (rec.pos == start(20)) break; Thread.sleep(100); frames(s, 4) }
        if (!novel) assertEquals(start(20), rec.pos, name)
        tap(s, Offset(W - 72f, 32f))
        assertEquals(listOf(start(20)), if (novel) book.marks.map { it.pos } else rec.bookmarks, name)
    }

    // ---- 키 ----

    @Test
    fun enterGoesForwardAndSearchOnlyHidesTheKeyboard() = each {
        open(); type("등") // 9·11·13 — 셋이라야 앞뒤가 갈린다
        assertEquals(start(9), at())
        key(Key.Enter); assertEquals(start(11), at(), "$name Enter = 다음")
        key(Key.Enter, shift = true); assertEquals(start(9), at(), "$name Shift+Enter = 앞")
        val before = hides
        ime!!(ImeAction.Search); frames(s, 8)
        assertEquals(start(9), at(), "$name 검색 키는 머문다")
        assertEquals(before + 1, hides, "$name 키보드만 내린다")
        type("없는말"); ime!!(ImeAction.Search); frames(s, 8)
        assertEquals(before + 2, hides)
    }

    @Test
    fun chatKeepsItsOwnDirection() {
        val find = ChatFind().also { it.open = true; it.query = "등"; it.at = "b" }
        val hits = listOf("a", "b", "c")
        var ime: ((ImeAction) -> Unit)? = null
        val s = ImageComposeScene(W, 200, Density(1f)) { MoonletTheme(ThemeMode.LIGHT, 1f) { ImeSpy({ ime = it }) { FindBar(find, hits) } } }
        try {
            frames(s, 8)
            s.sendKeyEvent(KeyEvent(Key.Enter, KeyEventType.KeyDown)); assertEquals("a", find.at)
            s.sendKeyEvent(KeyEvent(Key.Enter, KeyEventType.KeyDown, isShiftPressed = true)); assertEquals("b", find.at)
            ime!!(ImeAction.Search); assertEquals("a", find.at)
        } finally { s.close() }
    }

    /** 다음 화로 넘어가 고른 낱말이 없을 때("0/5"): 뒤 = 읽는 자리 뒤의 첫 낱말, 앞 = 그 앞 낱말. 대화는 지금처럼 맨 끝. */
    @Test
    fun stepWithNothingPickedStartsAtTheReadingPlace() {
        val hits = listOf("2:10", "2:50", "2:90")
        fun step(dir: Int, next: Int?) = ChatFind().also { it.at = "1:3"; it.step(hits, dir, next) }.at
        val next = nextHit(listOf(10, 50, 90), 20)
        assertEquals("2:50", step(1, next)); assertEquals("2:10", step(-1, next))
        assertEquals("2:10", step(1, nextHit(listOf(10, 50, 90), 95)), "뒤에 없으면 처음으로 돈다")
        assertEquals("2:90", step(-1, nextHit(listOf(10, 50, 90), 0)))
        assertEquals("2:90", step(1, null)); assertEquals("2:90", step(-1, null))
    }

    // ---- 스냅샷 ----

    @Test
    fun drawFind() {
        val out = File(System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return, "png").apply { mkdirs() }
        each {
            open()
            for ((n, q) in listOf("first" to "가락지", "long" to "나침반", "last" to "하모니카")) {
                type(q)
                File(out, "reader-find-${if (novel) "novel" else "text"}-${if (scroll) "scroll" else "page"}-$n.phone.png")
                    .writeBytes(shot().encodeToData(EncodedImageFormat.PNG)!!.bytes)
            }
        }
    }

    // ---- 도구 ----

    private val now = CoroutineScope(Dispatchers.Unconfined)
    private var clock = 0L
    private fun frames(s: ImageComposeScene, n: Int) = repeat(n) { clock += 16_000_000L; s.render(clock) }

    /** 화면 키보드의 검색 키를 시험이 누를 수 있게 글칸의 입력 요청을 엿본다. */
    @Composable
    private fun ImeSpy(got: ((ImeAction) -> Unit) -> Unit, content: @Composable () -> Unit) =
        InterceptPlatformTextInput({ request: PlatformTextInputMethodRequest, _ -> request.onImeAction?.let(got); awaitCancellation() }, content)

    /** 노랗게 칠한 줄들의 위끝(y). 찾기 칸 아래만 본다. */
    private fun marks(image: Image): List<Int> {
        val b = Bitmap.makeFromImage(image)
        val rows = (0 until image.height).filter { y -> (0 until image.width).count { x -> b.getColor(x, y).let { c ->
            abs((c shr 16 and 255) - 255) < 6 && abs((c shr 8 and 255) - 224) < 6 && abs((c and 255) - 131) < 6 } } >= 8 }
        return rows.filter { it - 1 !in rows }
    }

    private fun pixels(image: Image, top: Int = 0, bottom: Int = image.height): IntArray {
        val b = Bitmap.makeFromImage(image)
        return IntArray(image.width * (bottom - top)) { b.getColor(it % image.width, top + it / image.width) }
    }

    private fun wheel(s: ImageComposeScene, dy: Float) {
        s.sendPointerEvent(PointerEventType.Scroll, Offset(180f, 400f), scrollDelta = Offset(0f, dy), timeMillis = clock / 1_000_000)
        frames(s, 30)
    }

    private fun tap(s: ImageComposeScene, at: Offset) {
        val t = clock / 1_000_000
        s.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
        s.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 5)
        frames(s, 1)
        s.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 40)
        frames(s, 30)
    }

    private companion object {
        const val W = 360
        const val H = 780

        /** 막대 64 + 8 + 찾기 칸 48 + 16. */
        const val SPOT = 136
    }
}
