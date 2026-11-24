package com.stellaforge.moonlet.ui.reader

import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.ui.files.readableOnly
import com.stellaforge.moonlet.ui.files.readingSupporting
import kotlinx.coroutines.runBlocking
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** '서재'(UX-304 5절)의 "읽을 것만 보기"·줄 아래 글과 끌어다 놓기(6절)의 계획·읽기. */
class LibraryLogicTest {
    private fun file(name: String, size: Long = 10, read: RandomRead? = null) = DropItem(name, "/d/$name", size, false, read)

    @Test
    fun readingOnlyKeepsFoldersAndReadableFiles() {
        val entries = listOf("만화" to "dir", "a.txt" to "file", "b.cbz" to "file", "c.zip" to "file", "d.jpg" to "file", "e.pdf" to "file", "f.mp4" to "file")
            .map { (n, k) -> FileEntry(n, "/x/$n", k) }
        assertEquals(listOf("만화", "a.txt", "b.cbz", "c.zip", "d.jpg"), readableOnly(entries).map { it.name })
    }

    @Test
    fun readingSupportingShowsSizeAndProgress() {
        val log = ReadingLog(PropertiesSettings(Properties())) { 0L }
        val read = FileEntry("원피스 01권.cbz", "/m/원피스 01권.cbz", "file", 48_000_000)
        val half = FileEntry("삼국지 1권.txt", "/m/삼국지 1권.txt", "file", 2_100_000)
        val fresh = FileEntry("원피스 02권.cbz", "/m/원피스 02권.cbz", "file", 51_000_000)
        val folder = FileEntry("나루토", "/m/나루토", "dir")
        log.touch(ReadingRecord("server", "맥미니", read.path, read.size, read.name, KIND_COMIC, pos = 179, total = 180))
        log.touch(ReadingRecord("server", "맥미니", half.path, half.size, half.name, KIND_TEXT, pos = 340, total = 1000))
        log.touch(ReadingRecord("server", "맥미니", folder.path, 0, folder.name, KIND_COMIC, pos = 39, total = 100))
        assertTrue(readingSupporting("server", read, log)!!.endsWith(" · 다 읽음"))
        assertTrue(readingSupporting("server", half, log)!!.endsWith(" · 34%"))
        assertTrue(!readingSupporting("server", fresh, log)!!.contains("·"), "안 읽은 것은 크기만")
        assertEquals("40%", readingSupporting("server", folder, log))
        assertNull(readingSupporting("server", FileEntry("새 폴더", "/m/새 폴더", "dir"), log))
        assertNull(readingSupporting("lap-1", read, log)?.takeIf { "다 읽음" in it }, "다른 기기의 같은 경로는 다른 책")
    }

    @Test
    fun dropPlanPicksImagesThenFirstReadable() {
        // 그림 여러 장 = 놓은 그림들만, 이름 순(숫자는 크기대로)
        val imgs = planDrop(listOf(file("10.jpg"), file("2.png"), file("메모.pdf"), file("1.webp")))
        assertIs<DropPlan.Images>(imgs)
        assertEquals(listOf("1.webp", "2.png", "10.jpg"), imgs.items.map { it.name })
        // txt·묶음·폴더 하나
        assertEquals(KIND_TEXT, (planDrop(listOf(file("소설.txt"))) as DropPlan.One).kind)
        assertEquals(KIND_COMIC, (planDrop(listOf(file("원피스 01권.cbz"))) as DropPlan.One).kind)
        val dir = planDrop(listOf(DropItem("여행", "/d/여행", 0, true)))
        assertIs<DropPlan.One>(dir)
        assertTrue(dir.item.isDir)
        // 그 밖은 열 것이 없다(스낵바)
        assertNull(planDrop(listOf(file("견적서.pdf"), file("영상.mp4"))))
        assertNull(planDrop(emptyList()))
    }

    @Test
    fun desktopDropOfOneFileOpensAsThisPcBookAndKeepsRecord() {
        val one = file("소설.txt", 1234)
        val o = dropOpen(planDrop(listOf(one))!!, listOf(one), local = true, sep = "/")
        assertEquals(LOCAL_TARGET, o.request.source)
        assertEquals("이 PC", o.request.sourceName)
        assertEquals("/d/소설.txt", o.request.path)
        assertNull(o.dropShelf)
        assertTrue(o.keepRecord)
        // 폴더는 그 안 그림으로(이 PC 폴더 책)
        val dir = DropItem("여행", "/d/여행", 0, true)
        val d = dropOpen(planDrop(listOf(dir))!!, listOf(dir), local = true, sep = "/")
        assertTrue(d.request.folder && d.keepRecord && d.request.source == LOCAL_TARGET)
    }

    @Test
    fun webDropAndImageSetsReadFromDroppedFilesWithoutRecord() = runBlocking {
        val bytes = "안녕".encodeToByteArray()
        val txt = file("메모.txt", bytes.size.toLong(), ByteArrayRead(bytes))
        val web = dropOpen(planDrop(listOf(txt))!!, listOf(txt), local = false, sep = "/")
        assertEquals(DROP_SOURCE, web.request.source)
        assertTrue(!web.keepRecord)
        assertContentEquals(bytes, web.dropShelf!!.open(web.request.source, web.request.path, web.request.size).read(0, bytes.size))
        // 그림 여러 장(데스크톱도): 놓은 것들만 담은 가짜 폴더, 이어 읽기에 안 남김
        val a = file("b.jpg", 1, ByteArrayRead(byteArrayOf(1)))
        val b = file("a.jpg", 1, ByteArrayRead(byteArrayOf(2)))
        val set = dropOpen(planDrop(listOf(a, b))!!, listOf(a, b), local = true, sep = "/")
        assertTrue(set.request.folder && !set.keepRecord)
        assertEquals("그림 2장", set.request.name)
        assertEquals("a.jpg", set.request.start)
        assertEquals(listOf("a.jpg", "b.jpg"), folderImages(set.dropShelf!!.list(DROP_SOURCE, DROP_ROOT)).map { it.name })
        // 웹 폴더: 놓을 때 펼친 안 파일
        val kid = DropItem("sub/1.png", "drop/여행/sub/1.png", 1, false, ByteArrayRead(byteArrayOf(9)))
        val folder = DropItem("여행", "drop/여행", 0, true, children = listOf(kid, DropItem(".DS_Store", "drop/여행/.DS_Store", 1, false)))
        val w = dropOpen(planDrop(listOf(folder))!!, listOf(folder), local = false, sep = "/")
        assertEquals(listOf("sub/1.png"), folderImages(w.dropShelf!!.list(w.request.source, w.request.path)).map { it.name })
        assertContentEquals(byteArrayOf(9), w.dropShelf!!.open(DROP_SOURCE, kid.path, 1).read(0, 1))
    }
}
