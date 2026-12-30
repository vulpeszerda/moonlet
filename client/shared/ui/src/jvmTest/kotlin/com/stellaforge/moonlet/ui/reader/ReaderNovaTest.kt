package com.stellaforge.moonlet.ui.reader

import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatFind
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 서재 뷰어 위 막대 [노바](집주인 지시 LEADER-1293, UX-397) — 앱 화면이 직접 단 노바 버튼(서버 짝 _nova_button 없음)의 짝 시험:
 * - 글 읽기: `← 제목 [찾기][책갈피][노바][⋮]` — 360dp에서 아이콘 다섯이 한 줄(제목 칸 112dp, 긴 제목은 말줄임). 누르면 읽는 위치·쪽 글을 넘기고 자리를 바로 기록.
 * - 만화 읽기: `← 제목 [노바][⋮]` — 쪽 n/N을 넘긴다.
 * - onNova가 없으면(끌어다 놓은 파일) 버튼이 없다 — [⋮] 왼쪽은 지금 그대로.
 * 그림은 build/reader-nova/, MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/png/에도.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ReaderNovaTest {
    private val novel = (1..30).joinToString("\n") { i -> "제${i}회\n" + "그는 오래된 골목을 지나 강가로 걸었다. 바람이 차가웠다.\n".repeat(20) }
    private val long = "아주 긴 제목의 소설 — 달빛 아래 강가를 걷던 사람들의 이야기 제1부.txt"
    private val txt = ReadingRecord("server", "맥미니", "/Users/stella/책/$long", 2_100_000, long, KIND_TEXT, pos = novel.indexOf("제3회"), total = novel.length)
    private val cbz = ReadingRecord("server", "맥미니", "/Users/stella/만화/원피스 01권.cbz", 48_000_000, "원피스 01권.cbz", KIND_COMIC, pos = 1, total = 4)
    private val pages = ComicPages(listOf("1.jpg", "2.jpg", "3.jpg", "4.jpg")) { error("시험은 미리 그린 장만") }
    private val outs = listOfNotNull(File("build/reader-nova"), System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png") }).onEach { it.mkdirs() }

    private fun page(): ImageBitmap = ImageBitmap(60, 90).also { Canvas(it).drawRect(Rect(0f, 0f, 60f, 90f), Paint().apply { color = Color.White }) }

    private var clock = 0L
    private fun scene(mode: ThemeMode, content: @Composable () -> Unit) = ImageComposeScene(W * D, 780 * D, Density(D.toFloat())) {
        MoonletTheme(mode, 1f) { Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() } }
    }.also { frames(it, 20) }

    private fun frames(s: ImageComposeScene, n: Int = 4) = repeat(n) { clock += 16_000_000L; s.render(clock) }
    private fun bitmap(s: ImageComposeScene): Bitmap = Bitmap.makeFromImage(s.render(clock))
    private fun save(s: ImageComposeScene, name: String) =
        s.render(clock).encodeToData(EncodedImageFormat.PNG)!!.bytes.let { b -> outs.forEach { File(it, "$name.png").writeBytes(b) } }

    private fun tap(s: ImageComposeScene, xDp: Float, yDp: Float) {
        val p = Offset(xDp * D, yDp * D)
        s.sendPointerEvent(PointerEventType.Move, p)
        s.sendPointerEvent(PointerEventType.Press, p)
        frames(s, 2)
        s.sendPointerEvent(PointerEventType.Release, p)
        frames(s, 4)
    }

    /** 위 막대 오른쪽 끝에서 [fromRight]번째 48dp 칸(0 = [⋮]) — 막대 높이 64dp, 좌우 4dp. */
    private fun slot(b: Bitmap, fromRight: Int): List<Color> {
        val right = (W - 4 - 48 * fromRight) * D
        return (8 * D until 56 * D).flatMap { y -> (right - 48 * D until right).map { x -> Color(b.getColor(x, y)) } }
    }

    private fun purple(c: Color) = kotlin.math.abs(c.red - 0.41f) < 0.2f && kotlin.math.abs(c.green - 0.26f) < 0.2f && c.blue > 0.8f

    /** 칸에 바탕과 다른 픽셀(아이콘)이 있나. */
    private fun drawn(px: List<Color>): Boolean { val bg = px.first(); return px.any { kotlin.math.abs(it.red - bg.red) + kotlin.math.abs(it.green - bg.green) + kotlin.math.abs(it.blue - bg.blue) > 0.3f } }

    @Test
    fun textBarHasFiveIconsInOneRowAndNovaHandsPositionAndPage() {
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            var seen: String? = null
            var saved: ReadingRecord? = null
            val s = scene(mode) {
                TextReader(long, novel, ENC_UTF8, ENC_UTF8, txt, TextPrefs(PropertiesSettings(Properties())), onRecord = { saved = it }, onEncoding = {},
                    onInfo = {}, onClose = {}, initialBars = true, onNova = { seen = it })
            }
            try {
                save(s, if (mode == ThemeMode.DARK) "reader-text-nova.dark" else "reader-text-nova")
                val b = bitmap(s)
                assertTrue(slot(b, 1).any(::purple), "$mode: [⋮] 바로 왼쪽 칸에 노바 문양")
                assertTrue(slot(b, 0).none(::purple) && slot(b, 2).none(::purple), "$mode: [⋮]·[책갈피] 칸은 그대로")
                // 아이콘 다섯이 한 줄 — 맨 왼쪽 ←와 [찾기](오른쪽에서 넷째 칸)가 제자리에 그려진다(긴 제목이 밀어내지 않음)
                assertTrue(drawn(slot(b, 0)) && drawn(slot(b, 2)) && drawn(slot(b, 3)), "$mode: [⋮]·[책갈피]·[찾기] 칸")
                val back = (8 * D until 56 * D).flatMap { y -> (4 * D until 52 * D).map { x -> Color(b.getColor(x, y)) } }
                assertTrue(drawn(back), "$mode: ← 칸")
                tap(s, W - 4 - 48 - 24f, 32f)
                val got = assertNotNull(seen, "$mode: 노바를 누르면 넘긴다")
                assertTrue(Regex("^위치: 제[23]회 · 쪽 \\d+/\\d+ · \\d+%").containsMatchIn(got), "$mode: 회차·쪽·% — ${got.take(120)}")
                val at = assertNotNull(saved, "$mode: 누른 때 자리를 바로 기록(돌아오면 이 쪽)").pos
                assertTrue(at in novel.indexOf("제2회")..novel.indexOf("제3회"), "$mode: 기록한 자리 = 보던 쪽 $at")
                assertTrue(got.contains("## 지금 보는 쪽\n" + novel.substring(at).trim().take(12)), "$mode: 지금 쪽 글")
                assertTrue(got.length < 6_200, "$mode: 글은 6천 자까지(${got.length})")
            } finally { s.close() }
        }
    }

    /** 끝 두 줄만 남은 마지막 쪽에서도 전체 쪽수가 첫 쪽에서 보던 값 둘레다(issue #1213: 7쪽 → 76쪽). */
    @Test
    fun shortLastPageKeepsTheTotalPageCount() {
        val body = "그는 오래된 골목을 지나 강가로 걸었다. 바람이 차가웠다.\n".repeat(150)
        val text = body + "끝에서 둘째 줄.\n마지막 줄."
        val first = count(text, 0, "reader-text-first-page")
        val last = count(text, body.length, "reader-text-last-page")
        assertEquals(1, first.first)
        assertTrue(first.second > 5, "여러 쪽짜리 글 $first")
        assertTrue(kotlin.math.abs(last.second - first.second) <= 1, "첫 쪽 $first ↔ 마지막 쪽 $last")
        assertTrue(last.first >= last.second - 1, "마지막 쪽 번호는 끝 둘레 $last")
    }

    /** 스크롤 보기의 쪽수도 쪽 보기와 비슷하다 — 글자 수가 아니다(issue #1215: 6,001 / 48,000). */
    @Test
    fun scrollShowsPageCountLikePageView() {
        val line = "그는 오래된 골목을 지나 강가로 걸었다. 바람이 차가웠다.\n"
        val text = line.repeat(150)
        for ((name, pos) in listOf("first" to 0, "middle" to line.length * 75, "last" to line.length * 149)) {
            val page = count(text, pos, "reader-text-$name-of-pages")
            val scroll = count(text, pos, "reader-text-scroll-$name", scroll = true)
            assertTrue(page.second > 5, "여러 쪽짜리 글 $page")
            assertTrue(kotlin.math.abs(scroll.second - page.second) <= 1, "$name: 전체 — 쪽 $page ↔ 스크롤 $scroll")
            // 스크롤은 끝까지 굴려도 화면 맨 위 줄이 자리라 한 쪽쯤 앞이다
            assertTrue(kotlin.math.abs(scroll.first - page.first) <= 1, "$name: 번호 — 쪽 $page ↔ 스크롤 $scroll")
        }
    }

    /** 스크롤 보기: 같은 문단의 다음·이전 낱말을 찾아가면 자리가 그대로이니 쪽수도 그대로다. 짧은 줄 · 화면보다 긴 문단 · 글 끝 문단. */
    @Test
    fun scrollKeepsPageCountWhileFindingInTheSameParagraph() {
        val line = "그는 오래된 골목을 지나 강가로 걸었다. 바람이 차가웠다."
        val twice = "우산 옆에 우산이 있다. $line"
        val lines = "$line\n".repeat(400) // 낱말 사이 몇 글자 차이도 쪽수에 드러날 만큼 긴 글
        val far = "우산을 폈다. " + "$line ".repeat(30) + "우산을 접었다. $line"
        for ((name, text) in listOf("짧은 줄" to "$lines$twice\n$lines", "긴 문단" to "$lines$far\n$lines", "끝 문단" to "$lines$lines$twice")) {
            val hits = findOffsets(text, "우산").map { "$it" }
            assertEquals(2, hits.size, name)
            val find = ChatFind()
            var seen: String? = null
            val s = scene(ThemeMode.LIGHT) {
                TextReader("a.txt", text, ENC_UTF8, ENC_UTF8, txt.copy(pos = 0, total = text.length),
                    TextPrefs(PropertiesSettings(Properties())).also { it.scroll(true) },
                    onRecord = {}, onEncoding = {}, onInfo = {}, onClose = {}, initialBars = true, onNova = { seen = it }, find = find)
            }
            try {
                fun place(): String { seen = null; tap(s, W - 4 - 48 - 24f, 32f); return assertNotNull(seen, name).lineSequence().first() }
                find.open = true; find.focusAsks++; frames(s, 8)
                find.query = "우산"; frames(s, 12)
                assertEquals(hits[0], find.at, name)
                val first = place()
                find.step(hits, 1); frames(s, 12)
                assertEquals(hits[1], find.at, name)
                assertEquals(first, place(), "$name ↓")
                find.step(hits, -1); frames(s, 12)
                assertEquals(hits[0], find.at, name)
                assertEquals(first, place(), "$name ↑")
            } finally { s.close() }
        }
    }

    /** [pos]에서 연 글 읽기가 노바에 넘기는 쪽 n/N(아래 막대와 같은 값). */
    private fun count(text: String, pos: Int, shot: String, scroll: Boolean = false): Pair<Int, Int> {
        var seen: String? = null
        val prefs = TextPrefs(PropertiesSettings(Properties())).also { it.scroll(scroll) }
        val s = scene(ThemeMode.LIGHT) {
            TextReader("a.txt", text, ENC_UTF8, ENC_UTF8, txt.copy(pos = pos, total = text.length), prefs,
                onRecord = {}, onEncoding = {}, onInfo = {}, onClose = {}, initialBars = true, onNova = { seen = it })
        }
        try { save(s, shot); tap(s, W - 4 - 48 - 24f, 32f) } finally { s.close() }
        val (n, all) = assertNotNull(Regex("쪽 (\\d+)/(\\d+)").find(assertNotNull(seen))).destructured
        return n.toInt() to all.toInt()
    }

    @Test
    fun comicBarHasNovaLeftOfMenuAndHandsPageNumber() {
        var seen: String? = null
        val s = scene(ThemeMode.LIGHT) {
            ComicReader("원피스 01권.cbz", pages, cbz, ComicPrefs(PropertiesSettings(Properties())), null, {}, {}, {}, {},
                cache = remember { PageCache(pages, (0..3).associateWith { page() }) }, initialBars = true, onNova = { seen = it })
        }
        try {
            save(s, "reader-comic-nova")
            val b = bitmap(s)
            assertTrue(slot(b, 1).any(::purple), "[⋮] 바로 왼쪽 칸에 노바 문양")
            assertTrue(slot(b, 0).none(::purple), "[⋮] 칸은 그대로")
            tap(s, W - 4 - 48 - 24f, 32f)
            assertEquals("위치: 쪽 2/4", seen)
        } finally { s.close() }
    }

    @Test
    fun droppedFilesHaveNoNova() {
        val s = scene(ThemeMode.LIGHT) {
            TextReader("a.txt", novel, ENC_UTF8, ENC_UTF8, txt, TextPrefs(PropertiesSettings(Properties())), onRecord = {}, onEncoding = {},
                onInfo = {}, onClose = {}, initialBars = true)
        }
        try { assertTrue(slot(bitmap(s), 1).none(::purple), "onNova 없으면 [⋮] 왼쪽은 책갈피 그대로") } finally { s.close() }
    }

    @Test
    fun textNovaKeepsThePageAndSplitsTheRestAroundIt() {
        val text = "가".repeat(10_000) + "[쪽]" + "나".repeat(10_000)
        val at = text.indexOf("[쪽]")
        val out = textNova(text, at, at + 3, "제1회 · 쪽 5/9 · 50%")
        assertTrue(out.startsWith("위치: 제1회 · 쪽 5/9 · 50%"))
        assertTrue(out.contains("## 지금 보는 쪽\n[쪽]") && out.contains("## 앞 글") && out.contains("## 뒤 글"))
        assertEquals(6000, out.count { it == '가' || it == '나' } + 3, "앞뒤 합쳐 6천 자")
        // 맨 앞 쪽이면 앞 글 없이 뒤로 몰아준다
        val first = textNova(text, 0, 100, "x")
        assertNull(Regex("## 앞 글").find(first)) ; assertTrue(first.contains("## 뒤 글"))
    }

    private companion object { const val W = 360; const val D = 2 }
}
