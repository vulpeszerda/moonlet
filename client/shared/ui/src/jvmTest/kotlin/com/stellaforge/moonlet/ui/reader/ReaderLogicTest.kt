package com.stellaforge.moonlet.ui.reader

import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.createFontFamilyResolver
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.sp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.ui.theme.ReaderColors
import com.stellaforge.moonlet.ui.theme.contrastRatio
import kotlinx.coroutines.runBlocking
import java.io.ByteArrayOutputStream
import java.nio.charset.Charset
import java.util.Properties
import java.util.zip.Deflater
import java.util.zip.ZipEntry as JZipEntry
import java.util.zip.ZipOutputStream
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 뷰어의 계산 부분(UX-304): DEFLATE 풀기 · zip 목록·장 읽기 · 글자 인코딩 · 이름 순 · 이어 읽기 기록 · 색 대비 · 쪽 나누기. */
class ReaderLogicTest {
    private val cp949 = Charset.forName("MS949")

    private fun deflate(data: ByteArray, level: Int): ByteArray {
        val d = Deflater(level, true)
        d.setInput(data); d.finish()
        val out = ByteArrayOutputStream()
        val buf = ByteArray(8192)
        while (!d.finished()) out.write(buf, 0, d.deflate(buf))
        return out.toByteArray()
    }

    @Test
    fun inflatesWhatJavaDeflates() {
        val rnd = Random(7)
        val samples = listOf(
            ByteArray(0),
            "가나다라마바사 아자차카타파하 ".repeat(5000).toByteArray(),       // 반복 많음 → 동적 허프만·긴 거리
            ByteArray(200_000) { rnd.nextInt(256).toByte() },                  // 압축 안 됨 → 그대로 블록
            ByteArray(70_000) { (it % 7).toByte() },
        )
        for (s in samples) for (level in listOf(0, 1, 6, 9)) {
            assertContentEquals(s, inflateRaw(deflate(s, level), s.size), "size=${s.size} level=$level")
            assertContentEquals(s, inflateRaw(deflate(s, level)), "크기 모름 size=${s.size} level=$level")
        }
    }

    private fun zip(entries: List<Pair<String, ByteArray?>>, charset: Charset = Charsets.UTF_8, stored: Set<String> = emptySet()): ByteArray {
        val out = ByteArrayOutputStream()
        ZipOutputStream(out, charset).use { z ->
            for ((name, data) in entries) {
                val e = JZipEntry(name)
                if (name in stored && data != null) {
                    e.method = JZipEntry.STORED; e.size = data.size.toLong(); e.compressedSize = data.size.toLong()
                    e.crc = java.util.zip.CRC32().apply { update(data) }.value
                }
                z.putNextEntry(e)
                data?.let(z::write)
                z.closeEntry()
            }
        }
        return out.toByteArray()
    }

    @Test
    fun readsZipPagesInNaturalOrderFlatteningFolders() = runBlocking {
        val page = { i: Int -> "그림$i".toByteArray() + ByteArray(5000) { (it * i).toByte() } }
        val bytes = zip(listOf(
            "원피스 01권/" to null,
            "원피스 01권/10.jpg" to page(10),
            "원피스 01권/2.jpg" to page(2),
            "원피스 01권/1.png" to page(1),
            "원피스 01권/설명.txt" to "글".toByteArray(),
            "원피스 01권/부록/01.webp" to page(99),
            "__MACOSX/thumbs.db" to ByteArray(3),
        ), stored = setOf("원피스 01권/2.jpg"))
        val src = ByteArrayRead(bytes)
        val comic = zipComic(src)
        // 숫자는 숫자 크기대로, 묶음 안 폴더는 펼쳐 한 줄로(경로 전체로 순서), 그림 아닌 것은 뺀다
        assertEquals(listOf("1.png", "2.jpg", "10.jpg", "01.webp"), comic.names)
        assertContentEquals(page(2), comic.load(1)) // 방식 0(그대로)
        assertContentEquals(page(10), comic.load(2)) // 방식 8(DEFLATE)
        assertContentEquals(page(99), comic.load(3))
    }

    @Test
    fun readsCp949NamesFromKoreanWindowsZips() = runBlocking {
        // 한국 Windows 압축 프로그램은 이름을 CP949로 쓰고 UTF-8 표시를 안 단다
        val bytes = zip(listOf("나루토 1화/표지.jpg" to ByteArray(10)), cp949)
        assertEquals("나루토 1화/표지.jpg", zipEntries(ByteArrayRead(bytes)).single().name)
    }

    @Test
    fun readsOnlyTailAndOnePageFromBigZip() = runBlocking {
        // 받기 링크 Range로 읽는 것처럼 — 50MB 묶음에서 첫 장을 열 때 받은 바이트가 묶음 전체보다 훨씬 적어야 한다
        val big = Random(3).nextBytes(1_000_000)
        val bytes = zip((1..50).map { "p$it.jpg" to big }, stored = (1..50).map { "p$it.jpg" }.toSet())
        var got = 0L
        var calls = 0
        val src = object : RandomRead {
            override val size = bytes.size.toLong()
            override suspend fun read(from: Long, len: Int): ByteArray { calls++; return ByteArrayRead(bytes).read(from, len).also { got += it.size } }
        }
        val comic = zipComic(src)
        assertContentEquals(big, comic.load(0))
        assertTrue(got < 1_200_000, "받은 바이트 $got / 묶음 ${bytes.size}")
        assertTrue(calls <= 3, "요청 $calls 번(끝 목록 1 + 장 1)")
    }

    @Test
    fun detectsEncoding() {
        val ko = "제1회\n어느 날 아침, 그는 눈을 떴다.\n".repeat(3000)
        assertEquals(ENC_UTF8, detectEncoding(ko.toByteArray()))
        assertEquals(ENC_CP949, detectEncoding(ko.toByteArray(cp949)))
        assertEquals(ko, decodeText(ko.toByteArray(cp949), ENC_CP949))
        // BOM은 BOM대로, 떼고 푼다
        assertEquals(ENC_UTF8, detectEncoding(byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + "가".toByteArray()))
        assertEquals("가", decodeText(byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + "가".toByteArray(), ENC_UTF8))
        assertEquals(ENC_UTF16LE, detectEncoding(byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 0x00, 0xAC.toByte())))
        assertEquals("가", decodeText(byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 0x00, 0xAC.toByte()), ENC_UTF16LE))
        // 앞 64KB 끝에서 잘린 여러 바이트 글자는 깨짐이 아니다
        val cut = ("a".repeat(65_535) + "가나다").toByteArray()
        assertTrue(isUtf8(cut))
        // CRLF → \n
        assertEquals("가\n나\n", decodeText("가\r\n나\r".toByteArray(), ENC_UTF8))
        assertEquals("CP949", encodingLabel(ENC_CP949))
    }

    @Test
    fun ordersNamesByNumberSize() {
        val names = listOf("원피스 10권.cbz", "원피스 2권.cbz", "원피스 02권 외전.cbz", "원피스 1권.cbz", "Alpha.cbz", "alpha2.cbz")
        // 2와 02는 같은 크기 — 그다음 글자(" 외전" < ".cbz")로 가른다
        assertEquals(listOf("alpha.cbz", "alpha2.cbz", "원피스 1권.cbz", "원피스 02권 외전.cbz", "원피스 2권.cbz", "원피스 10권.cbz"),
            names.sortedWith(NaturalOrder).map { it.lowercase() })
        val entries = names.map { FileEntry(it, "/m/$it", "file", size = 10) } + FileEntry("폴더", "/m/폴더", "dir")
        assertEquals("원피스 10권.cbz", nextBundle(entries, "원피스 2권.cbz")?.name)
        assertNull(nextBundle(entries, "원피스 10권.cbz"))
        assertEquals("/Users/stella", parentOf("/Users/stella/a.cbz", "/"))
        assertEquals("/", parentOf("/a.cbz", "/"))
        assertEquals("C:\\", parentOf("C:\\a.cbz", "\\"))
        assertEquals("C:\\만화", parentOf("C:\\만화\\a.cbz", "\\"))
    }

    @Test
    fun picksViewerByKind() {
        assertEquals(KIND_TEXT, readerKind(FileEntry("소설.TXT", "/a/소설.TXT", "file")))
        assertEquals(KIND_COMIC, readerKind(FileEntry("a.cbz", "/a/a.cbz", "file")))
        assertEquals(KIND_COMIC, readerKind(FileEntry("a.zip", "/a/a.zip", "file")))
        assertEquals(KIND_COMIC, readerKind(FileEntry("01.webp", "/a/01.webp", "file")))
        assertNull(readerKind(FileEntry("a.pdf", "/a/a.pdf", "file")))
        assertNull(readerKind(FileEntry("메모.md", "/a/메모.md", "file")))   // md는 지금처럼 미리보기
        assertNull(readerKind(FileEntry("a.heic", "/a/a.heic", "file")))    // 뷰어 그림은 jpg·jpeg·png·webp·gif만
        assertNull(readerKind(FileEntry("책.txt", "/a/책.txt", "dir")))
    }

    @Test
    fun keepsReadingRecordsOnThisDevice() {
        val props = Properties()
        var clock = 1_795_200_000_000L
        val log = ReadingLog(PropertiesSettings(props)) { clock }
        val a = ReadingRecord("server", "맥미니", "/m/a.txt", 2048, "a.txt", KIND_TEXT)
        val b = ReadingRecord("pc-1", "STELLA-PC", "C:\\만화\\b.cbz", 50_000_000, "b.cbz", KIND_COMIC, "\\")
        log.touch(a); clock += 1000; log.touch(b)
        assertEquals(listOf("b.cbz", "a.txt"), log.records.map { it.name }) // 최근 연 것부터
        log.update(a.key) { it.copy(pos = 700, total = 2000, bookmarks = listOf(10, 500)) }
        assertEquals("a.txt", log.records.first().name)
        // 같은 경로라도 크기가 다르면 다른 책(파일이 바뀌었다)
        assertNull(log.get(readingKey("server", "/m/a.txt", 9999)))
        log.putCover(b.key, byteArrayOf(1, 2, 3))
        // 다시 켜도 그대로(앱 저장소)
        val again = ReadingLog(PropertiesSettings(props)) { clock }
        assertEquals(listOf("a.txt", "b.cbz"), again.records.map { it.name })
        assertEquals(listOf(10, 500), again.get(a.key)!!.bookmarks)
        assertEquals(0.35f, again.get(a.key)!!.progress)
        assertContentEquals(byteArrayOf(1, 2, 3), again.cover(b.key))
        again.remove(b.key)
        assertEquals(listOf("a.txt"), again.records.map { it.name })
        assertNull(ReadingLog(PropertiesSettings(props)).cover(b.key)) // 목록에서 빼면 표지도
        // 부제: "맥미니 · 35% · 어제", 만화 마지막 장 = 다 읽음
        assertEquals("맥미니 · 35% · 어제", again.get(a.key)!!.supporting(clock + 86_400_000L))
        assertTrue(b.copy(pos = 179, total = 180).done)
        assertEquals("STELLA-PC · 다 읽음 · 오늘", b.copy(pos = 179, total = 180, openedAt = clock).supporting(clock))
        assertTrue(a.copy(finished = true).done)
        assertFalse(a.copy(pos = 1999, total = 2000).done)
    }

    @Test
    fun readerColorsKeepBodyContrast() {
        // 시안 6절: 네 가지 본문 색과 만화 쪽 번호는 4.5:1 이상
        ReaderColors.THEMES.forEach { assertTrue(contrastRatio(it.text, it.bg) >= 4.5, "${it.label} ${contrastRatio(it.text, it.bg)}") }
        assertTrue(contrastRatio(ReaderColors.COMIC_TEXT, ReaderColors.COMIC_BG) >= 4.5)
        assertTrue(contrastRatio(ReaderColors.COMIC_BAR_TEXT, ReaderColors.COMIC_BAR) >= 4.5)
        assertEquals(21.0, contrastRatio(ReaderColors.CUSTOM[0], ReaderColors.CUSTOM[7]), 0.01)
        assertTrue(contrastRatio(ReaderColors.CUSTOM[0], ReaderColors.CUSTOM[1]) < 4.5) // 직접 색 경고가 뜨는 쌍
        val p = TextPrefs(PropertiesSettings(Properties()))
        assertEquals(18, p.size)
        p.size(40); assertEquals(32, p.size)
        p.size(2); assertEquals(12, p.size)
    }

    /** 고른 적이 없으면 앱을 따라가고(기본값은 저장하지 않는다), 이미 고른 색은 앱이 라이트든 다크든 그대로(집주인 지시 LEADER-1532). */
    @Test
    fun bodyColorFollowsTheAppUntilOneIsPicked() {
        val props = Properties()
        val p = TextPrefs(PropertiesSettings(props))
        val theme = ReaderColors.THEMES.associate { it.key to (it.text to it.bg) }
        assertEquals("app", p.theme)
        assertEquals(theme["dark"], p.colors(dark = true))
        assertEquals(theme["white"], p.colors(dark = false))
        assertTrue(props.isEmpty, "기본값을 저장소에 써 넣지 않는다 $props")
        for (key in theme.keys + "custom") {
            val saved = Properties().also { it.setProperty("moonlet.reader.theme", key) }
            val want = theme[key] ?: (ReaderColors.CUSTOM[5] to ReaderColors.CUSTOM[1])
            for (dark in listOf(false, true)) assertEquals(want, TextPrefs(PropertiesSettings(saved)).colors(dark), "$key dark=$dark")
        }
    }

    @Test
    fun pagesForwardAndBackLandOnSameStarts() {
        val measurer = TextMeasurer(createFontFamilyResolver(), Density(2f), LayoutDirection.Ltr)
        val text = (1..40).joinToString("\n") { i -> "제${i}회\n" + "그는 오래된 골목을 지나 강가로 걸었다. 바람이 차가웠다. ".repeat(i % 7 + 3) }
        val pager = TextPager(text, measurer, TextStyle(fontSize = 18.sp, lineHeight = (18 * 1.7).sp), 656, 1300)
        val starts = mutableListOf(0)
        while (true) { val e = pager.pageEnd(starts.last()); if (e >= text.length) break; assertTrue(e > starts.last()); starts += e }
        assertTrue(starts.size > 5, "쪽 ${starts.size}")
        // 넘겨 온 길이 없을 때(이어 읽기로 가운데서 열었을 때) 앞 쪽은 앞으로 넘긴 쪽 처음 둘레(한 줄 안쪽) — 넘겨 온 길이 있으면 뷰어가 그 자리를 그대로 쓴다
        for (k in 1 until starts.size) {
            val b = pager.pageStartBefore(starts[k])
            assertTrue(b < starts[k] && kotlin.math.abs(b - starts[k - 1]) <= 40, "쪽 $k: ${starts[k - 1]} ↔ $b")
        }
        // 찾은 자리 · 진행 막대 → 그 글자가 든 쪽
        val hit = text.indexOf("제20회")
        val page = pager.pageContaining(hit)
        assertTrue(page <= hit && pager.pageEnd(page) > hit)
        assertEquals("제20회", chapterAt(chapterHeads(text), hit + 30))
        assertEquals(listOf(hit), findOffsets(text, "제20회"))
        assertEquals("1,204", grouped(1204))
    }
}
