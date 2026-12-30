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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.toArgb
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
import androidx.compose.ui.unit.IntOffset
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
import com.stellaforge.moonlet.ui.theme.ReaderColors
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

    /** 60문단. 첫 줄 "가락지", 9·11·13에 등대·등불·등대, 20은 화면보다 긴 문단(끝쪽에 나침반 둘), 30은 한 줄에 우산 둘, 마지막 줄 "하모니카". */
    private val paras = (0..60).map { i ->
        when (i) {
            0 -> "가락지를 잃은 날이었다. $filler"
            9, 13 -> "등대가 보였다. $filler"
            11 -> "등불이 흔들렸다. $filler"
            20 -> (1..30).joinToString(" ") { filler } + " 나침반을 꺼냈다. " + filler + " " + filler + " 다시 나침반을 넣었다. " + filler
            30 -> "우산 옆에 우산이 있다. $filler"
            60 -> "$filler 마지막에 하모니카"
            else -> "$i 번째 문단. $filler"
        }
    }
    private val text = paras.joinToString("\n")
    private fun start(i: Int) = paras.take(i).sumOf { it.length + 1 }

    private inner class Source(val place: NovelPlace, val body: String) : NovelSource {
        override suspend fun work(id: String) = NovelWork(id, "등대", (1..2).map { NovelEpisode(it, "편지") }, place, place.pos > 0, emptyList(), emptyList())
        override suspend fun text(id: String, n: Int) = NovelText(n, "편지", body)
        override suspend fun savePlace(id: String, body: NovelPlaceBody) {}
        override suspend fun mark(id: String, body: NovelMarkBody) = listOf(NovelPlace(body.n, body.pos, body.snip, body.len))
    }

    /** 읽기 화면 하나를 띄운 시험대. */
    private inner class Stage(val novel: Boolean, val scroll: Boolean, from: Int = 0, val title: Int = 0, val theme: String = "white", val body: String = text) {
        val find = ChatFind()
        val book = NovelBook(Source(NovelPlace(1, from, "", body.length), body), "abc", null, now, now)
        var rec = ReadingRecord("local", "이 PC", "/글/등대.txt", 1000, "등대.txt", KIND_TEXT, "/", pos = from, total = body.length)
        var hides = 0
        var ime: ((ImeAction) -> Unit)? = null
        private val prefs = TextPrefs(PropertiesSettings(Properties())).also { it.scroll(scroll); it.theme(theme) }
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
                            else TextReader("등대.txt", body, ENC_UTF8, ENC_UTF8, rec, prefs, { rec = it }, {}, {}, {}, initialBars = true, now = { 0L }, find = find)
                        }
                    }
                }
            }
        }
        val name = "${if (novel) "소설" else "서재"} ${if (scroll) "스크롤" else "쪽"}"
        fun open() { find.open = true; find.focusAsks++; frames(s, 8) }
        fun type(q: String) { find.query = q; frames(s, 8) }
        fun shot(): Image { frames(s, 2); clock += 16_000_000L; return s.render(clock) }
        private val colors = ReaderColors.THEMES.first { it.key == theme }

        /** 지금 낱말(뒤집힌 색)과 나머지 낱말(노랑)이 칠해진 곳의 왼쪽 위. */
        fun now() = boxes(shot(), colors.text)
        fun others() = boxes(shot(), (if (theme in listOf("dark", "black")) ReaderColors.FIND_DARK else ReaderColors.FIND).compositeOver(colors.bg))
        fun step(dir: Int) { find.step(findOffsets(body, find.query).map { if (novel) "1:$it" else "$it" }, dir); frames(s, 8) }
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

    // ---- 지금 낱말의 색(issue #1217) ----

    /** 한 줄에 같은 낱말이 둘: ↓를 누르면 줄은 그대로, 뒤집힌 색만 옮겨 간다. 실제로 그려진 색을 본문 색 네 가지로 본다. */
    @Test
    fun invertedColorMovesToTheNextWordOnTheSameLine() {
        for (theme in ReaderColors.THEMES) for (novel in listOf(false, true)) for (scroll in listOf(true, false)) {
            val stage = Stage(novel, scroll, start(29), theme = theme.key)
            try {
                with(stage) {
                    val why = "$name ${theme.label}"
                    frames(s, 12); open(); type("우산")
                    val first = now().single(); val second = others().single()
                    assertTrue(first.y == second.y && first.x < second.x, "$why $first $second")
                    step(1)
                    assertEquals(second, now().single(), "$why 둘째로")
                    assertEquals(first, others().single(), "$why 첫째는 노랑")
                    find.close(); frames(s, 8)
                    assertEquals(0, now().size + others().size, "$why 닫으면 없다")
                }
            } finally { stage.s.close() }
        }
    }

    /** 쪽을 넘겼다 돌아와도 숫자가 가리키는 낱말은 뒤집힌 색이다. */
    @Test
    fun invertedColorStaysAfterTurningThePage() {
        // 화면보다 긴 문단의 가운데 — 쪽이 제자리로 돌아와도 찾기 칸에 가리지 않는다
        val body = "$filler ".repeat(5) + "우산 옆에 우산이 있다." + " $filler".repeat(40)
        for (novel in listOf(false, true)) {
            val stage = Stage(novel, scroll = false, body = body)
            try {
                with(stage) {
                    frames(s, 12); open(); type("우산"); step(1)
                    val x = now().single().x
                    tap(s, Offset(330f, 400f)); assertEquals(0, now().size, name)
                    tap(s, Offset(30f, 400f)); assertEquals(x, now().single().x, name)
                    assertEquals(1, others().size, name)
                }
            } finally { stage.s.close() }
        }
    }

    /** 본문 첫 줄이 화 제목(앞 빈칸을 떼고 가운데에 그린다)이어도 자리가 맞는다. */
    @Test
    fun invertedColorFitsTheOwnTitleLine() {
        for (scroll in listOf(true, false)) {
            val stage = Stage(novel = true, scroll, body = "  1화 우산 옆 우산\n\n$filler")
            try {
                with(stage) {
                    frames(s, 12); open(); type("우산")
                    val first = now().single(); val second = others().first()
                    assertTrue(first.y == second.y && first.x < second.x, "$name $first $second")
                    step(1); assertEquals(second, now().single(), name)
                }
            } finally { stage.s.close() }
        }
    }

    /** 소설 스크롤에서 앞뒤 화가 함께 보이면 지금 화의 낱말만 뒤집힌다. */
    @Test
    fun otherChaptersStayYellow() {
        val stage = Stage(novel = true, scroll = true, body = "등대가 보였다.")
        try {
            with(stage) {
                frames(s, 12); open(); type("등대"); frames(s, 12)
                val here = now().single(); val next = others().single()
                assertTrue(here.y < next.y, "$here $next")
                find.at = "3:0"; frames(s, 8)
                assertEquals(0 to 2, now().size to others().size, "고른 낱말이 없으면 모두 노랑")
            }
        } finally { stage.s.close() }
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
        // 한 줄에 같은 낱말이 둘: 본문 색 네 가지로 ↓ 앞(1)·뒤(2)
        for (theme in ReaderColors.THEMES) for (novel in listOf(false, true)) {
            val stage = Stage(novel, scroll = true, start(29), theme = theme.key)
            try {
                frames(stage.s, 12); stage.open(); stage.type("우산")
                for (n in 1..2) {
                    File(out, "reader-find-twice-${if (novel) "novel" else "text"}-${theme.key}-$n.phone.png")
                        .writeBytes(stage.shot().encodeToData(EncodedImageFormat.PNG)!!.bytes)
                    stage.step(1)
                }
            } finally { stage.s.close() }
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

    /** 흰 바탕에서 지금 낱말(뒤집힌 색)이 든 줄의 위끝(y). */
    private fun marks(image: Image): List<Int> = boxes(image, ReaderColors.THEMES.first { it.key == "white" }.text).map { it.y }

    /** [color]로 칠한 낱말들의 왼쪽 위. 글자 획과 가르려고, 위 변이 끊김 없고 그 아래 12×18px의 45%가 그 색인 곳만 센다. 한 낱말은 한 번만. */
    private fun boxes(image: Image, color: Color): List<IntOffset> {
        val want = color.toArgb(); val px = pixels(image); val w = image.width
        fun same(a: Int, b: Int) = listOf(16, 8, 0).all { abs((a shr it and 255) - (b shr it and 255)) < 6 }
        val hit = BooleanArray(px.size) { same(px[it], want) }
        val out = ArrayList<IntOffset>()
        for (y in 0..image.height - 18) for (x in 0..w - 12) {
            if (!hit[y * w + x] || out.any { y - it.y < 28 && abs(x - it.x) < 60 }) continue
            if ((0 until 12).all { hit[y * w + x + it] } && (0 until 12 * 18).count { hit[(y + it / 12) * w + x + it % 12] } > 12 * 18 * 0.45) out += IntOffset(x, y)
        }
        return out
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
