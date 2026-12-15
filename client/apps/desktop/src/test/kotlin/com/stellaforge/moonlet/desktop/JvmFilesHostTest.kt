package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.remote.RemoteError
import kotlinx.coroutines.runBlocking
import java.awt.image.BufferedImage
import java.nio.file.Files
import java.nio.file.Path
import javax.imageio.ImageIO
import kotlin.io.path.createDirectory
import kotlin.io.path.exists
import kotlin.io.path.readBytes
import kotlin.io.path.writeBytes
import kotlin.io.path.writeText
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** 파일 탐색기 기기 쪽(AR-51 PR-2a) — 실제 디스크(임시 폴더)로 목록·읽기·쓰기·충돌 처리. 휴지통·드라이브 종류는 운영 검증(11절)에서 본다. */
class JvmFilesHostTest {
    private val host = JvmFilesHost()
    private val dir: Path = Files.createTempDirectory("moonlet-files")

    /** PDF 첫 장 그림·쪽 그림·쪽 수(LEADER-1361 6번) — PDFBox로 만든 3쪽 PDF. 깨진 PDF는 not_image(앱은 아이콘). */
    @Test
    fun pdfPagesAndThumb() = runBlocking {
        val pdf = dir.resolve("보고서.pdf")
        org.apache.pdfbox.pdmodel.PDDocument().use { doc ->
            repeat(3) { doc.addPage(org.apache.pdfbox.pdmodel.PDPage(org.apache.pdfbox.pdmodel.common.PDRectangle.A4)) }
            doc.save(pdf.toFile())
        }
        assertEquals(3, host.pdfPages(pdf.toString()))
        val (jpeg, pages) = host.pdfPage(pdf.toString(), 2, 800)
        val img = ImageIO.read(jpeg.inputStream())
        assertEquals(3, pages)
        assertTrue(maxOf(img.width, img.height) in 795..800, "긴 변 800px 안팎: ${img.width}x${img.height}")
        assertTrue(img.height > img.width)  // A4 세로
        val thumb = ImageIO.read(host.thumb(pdf.toString(), 320).inputStream())
        assertTrue(maxOf(thumb.width, thumb.height) in 315..320)
        assertEquals("not_found", assertFailsWith<RemoteError> { host.pdfPage(pdf.toString(), 4, 800) }.code)
        val broken = dir.resolve("깨짐.pdf").also { it.writeText("not a pdf") }
        assertEquals("not_image", assertFailsWith<RemoteError> { host.thumb(broken.toString(), 320) }.code)
    }

    @Test
    fun listsSortedWithHiddenAndLinks() = runBlocking {
        dir.resolve("b.txt").writeText("bb")
        dir.resolve("A.png").writeBytes(byteArrayOf(1))
        dir.resolve(".hidden").writeText("h")
        dir.resolve("sub").createDirectory()
        Files.createSymbolicLink(dir.resolve("link"), dir.resolve("sub"))
        val list = host.list(dir.toString(), 3)
        assertEquals(listOf(".hidden", "A.png", "b.txt"), list.entries.map { it.name })
        assertEquals(5, list.total)
        assertTrue(list.truncated)
        val all = host.list(dir.toString(), 5000).entries.associateBy { it.name }
        assertTrue(all.getValue(".hidden").hidden)
        assertEquals("link" to "dir", all.getValue("link").kind to all.getValue("link").linkKind)
        assertEquals(2L, all.getValue("b.txt").size)
        assertEquals("not_found", assertFailsWith<RemoteError> { host.list(dir.resolve("none").toString(), 10) }.code)
        assertEquals("not_dir", assertFailsWith<RemoteError> { host.list(dir.resolve("b.txt").toString(), 10) }.code)
    }

    @Test
    fun readsInChunksAndText() = runBlocking {
        val body = ByteArray(1000) { it.toByte() }
        dir.resolve("data.bin").writeBytes(body)
        val p = dir.resolve("data.bin").toString()
        assertEquals(body.copyOfRange(0, 400).toList(), host.read(p, 0, 400).toList())
        assertEquals(body.copyOfRange(800, 1000).toList(), host.read(p, 800, 400).toList())
        assertEquals(0, host.read(p, 1000, 400).size)
        val (text, size) = host.readText(p, 10)
        assertEquals(10 to 1000L, text.size to size)
    }

    @Test
    fun writesPartThenRenamesAndHandlesConflicts() = runBlocking {
        val final = dir.resolve("report.pdf")
        val w = host.openWrite(final.toString(), "fail")
        w.write("ab".toByteArray())
        assertTrue(dir.resolve("report.pdf.moonlet-part").exists() && !final.exists())  // 받는 동안은 .moonlet-part
        w.write("cd".toByteArray())
        assertEquals(final.toString(), w.commit())
        assertEquals("abcd", String(final.readBytes()))
        assertFalse(dir.resolve("report.pdf.moonlet-part").exists())

        assertEquals("exists", assertFailsWith<RemoteError> { host.openWrite(final.toString(), "fail") }.code)
        val again = host.openWrite(final.toString(), "rename")
        again.write("x".toByteArray())
        assertEquals(dir.resolve("report (2).pdf").toString(), again.commit())

        val aborted = host.openWrite(dir.resolve("gone.bin").toString(), "fail")
        aborted.write("zz".toByteArray())
        aborted.abort()
        assertFalse(dir.resolve("gone.bin.moonlet-part").exists() || dir.resolve("gone.bin").exists())  // 실패하면 조각을 지운다
        assertEquals("bad_name", assertFailsWith<RemoteError> { host.openWrite(dir.resolve("x.moonlet-part").toString(), "fail") }.code)
    }

    @Test
    fun mkdirRenameThumb() = runBlocking {
        assertEquals("dir", host.mkdir(dir.resolve("새 폴더").toString()).kind)
        assertEquals("exists", assertFailsWith<RemoteError> { host.mkdir(dir.resolve("새 폴더").toString()) }.code)
        dir.resolve("a.txt").writeText("a")
        dir.resolve("b.txt").writeText("b")
        assertEquals("exists", assertFailsWith<RemoteError> { host.rename(dir.resolve("a.txt").toString(), "b.txt") }.code)
        assertEquals("bad_name", assertFailsWith<RemoteError> { host.rename(dir.resolve("a.txt").toString(), "../c") }.code)
        assertEquals("c.txt", host.rename(dir.resolve("a.txt").toString(), "c.txt").name)

        val image = BufferedImage(800, 400, BufferedImage.TYPE_INT_RGB)
        ImageIO.write(image, "png", dir.resolve("big.png").toFile())
        val jpeg = ImageIO.read(host.thumb(dir.resolve("big.png").toString(), 320).inputStream())
        assertEquals(320 to 160, jpeg.width to jpeg.height)  // 긴 변 320px
        assertEquals("not_image", assertFailsWith<RemoteError> { host.thumb(dir.resolve("b.txt").toString(), 320) }.code)
        assertEquals("report (2).pdf", JvmFilesHost.numbered("report.pdf", 2))
        assertEquals(".bashrc (3)", JvmFilesHost.numbered(".bashrc", 3))
    }

    /** fs_move(파일 노바 옮기기, LEADER-1361): 다른 폴더로 옮기고, 같은 이름이 있으면 덮지 않는다. */
    @Test
    fun moveToOtherFolderWithoutOverwriting() = runBlocking {
        val docs = dir.resolve("문서").createDirectory()
        dir.resolve("보고서.pdf").writeText("r")
        dir.resolve("dup.txt").writeText("new")
        docs.resolve("dup.txt").writeText("old")
        val moved = host.move(dir.resolve("보고서.pdf").toString(), docs.toString())
        assertEquals(docs.resolve("보고서.pdf").toString() to "file", moved.path to moved.kind)
        assertFalse(dir.resolve("보고서.pdf").exists())
        assertEquals("exists", assertFailsWith<RemoteError> { host.move(dir.resolve("dup.txt").toString(), docs.toString()) }.code)
        assertEquals("old" to "new", String(docs.resolve("dup.txt").readBytes()) to String(dir.resolve("dup.txt").readBytes()))
        assertEquals("not_found", assertFailsWith<RemoteError> { host.move(dir.resolve("none").toString(), docs.toString()) }.code)
        assertEquals("not_dir", assertFailsWith<RemoteError> { host.move(dir.resolve("dup.txt").toString(), dir.resolve("dup.txt").toString()) }.code)
        assertEquals("bad_args", assertFailsWith<RemoteError> { host.move(docs.toString(), docs.toString()) }.code)
    }

    /** 휴지통 되살리기(LEADER-1361 9번): 원래 폴더가 없으면 만들고, 같은 이름이 있으면 "이름 (2)". */
    @Test
    fun restoreMakesFolderAndNumbers() = runBlocking {
        val bin = dir.resolve("bin").createDirectory()
        bin.resolve("a.txt").writeText("a")
        val back = host.restore(bin.resolve("a.txt").toString(), dir.resolve("없던 폴더").resolve("a.txt").toString())
        assertEquals(dir.resolve("없던 폴더").resolve("a.txt").toString(), back.path)
        bin.resolve("a.txt").writeText("a2")
        val again = host.restore(bin.resolve("a.txt").toString(), dir.resolve("없던 폴더").resolve("a.txt").toString())
        assertEquals("a (2).txt", again.name)
        assertEquals("not_found", assertFailsWith<RemoteError> { host.restore(bin.resolve("a.txt").toString(), dir.resolve("x").toString()) }.code)
    }

    @Test
    fun readsTrashRecords() {
        assertEquals("/Users/s/.Trash/a 12.31.02.txt", JvmFilesHost.movedTo("# Moved \"/Users/s/a.txt\" to \"/Users/s/.Trash/a 12.31.02.txt\"\n"))
        assertEquals(null, JvmFilesHost.movedTo("error"))
        // Windows 10 휴지통 $I(판 2): 판 · 크기 · 때 · 글자 수 · UTF-16LE 경로(끝 0 포함)
        val path = "C:\\Users\\s\\문서\\a.txt"
        val name = (path + "\u0000").toByteArray(Charsets.UTF_16LE)
        val rec = java.nio.ByteBuffer.allocate(28 + name.size).order(java.nio.ByteOrder.LITTLE_ENDIAN)
            .putLong(2).putLong(5).putLong(0).putInt(path.length + 1).put(name).array()
        assertEquals(path, JvmFilesHost.recycledFrom(rec))
        assertEquals("", JvmFilesHost.recycledFrom(ByteArray(4)))
    }
}
