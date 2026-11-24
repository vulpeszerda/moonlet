package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFileList
import com.stellaforge.moonlet.core.remote.RemoteFileRoots
import com.stellaforge.moonlet.core.remote.RemoteFileWriter
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import kotlinx.coroutines.runBlocking
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** "이 휴대폰"/"이 PC"(UX-304): [LOCAL_TARGET]은 서버를 부르지 않고 이 기기 파일 일로 간다. */
class FilesLocalTest {
    // 닿지 않는 주소 — 서버로 가면 연결 실패로 시험이 깨진다
    private val api = MoonletApi("http://127.0.0.1:9", tokenProvider = { null })
    private val book = "/storage/emulated/0/Download/달빛.txt"
    private val bytes = "가나다라마바사".encodeToByteArray()

    private val host = object : RemoteFilesHost {
        override val hostName = "폰"
        override val os = "android"
        override suspend fun roots() = RemoteFileRoots("/storage/emulated/0", emptyList(), "/", "android")
        override suspend fun list(path: String, max: Int) = RemoteFileList(path, "/storage/emulated/0",
            listOf(RemoteFileEntry("달빛.txt", book, "file", bytes.size.toLong(), 1L, false, "text/plain")), 1, false)
        override suspend fun stat(path: String) = list("", 1).entries.first()
        override suspend fun readText(path: String, maxBytes: Int) = bytes.copyOf(minOf(maxBytes, bytes.size)) to bytes.size.toLong()
        override suspend fun thumb(path: String, maxSide: Int): ByteArray = throw RemoteError("not_image", "그림이 아니에요")
        override suspend fun mkdir(path: String) = RemoteFileEntry("새 폴더", path, "dir", 0, 0, false, null)
        override suspend fun rename(path: String, name: String) = stat(path).copy(name = name)
        override suspend fun trash(path: String) = throw RemoteError("no_trash", "휴대폰에는 휴지통이 없어 지우지 않아요")
        override suspend fun read(path: String, offset: Long, max: Int) =
            bytes.copyOfRange(offset.toInt().coerceAtMost(bytes.size), (offset + max).toInt().coerceAtMost(bytes.size))
        override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = throw RemoteError("permission", "없음")
    }

    @Test
    fun localGoesToThisDeviceNotServer() = runBlocking {
        val files = FilesRepository(api, host)
        assertTrue(files.hasLocal)
        assertEquals("android", files.localOs)
        assertEquals("/storage/emulated/0", files.roots(LOCAL_TARGET).home)
        val list = files.list(LOCAL_TARGET, "/storage/emulated/0/Download")
        assertEquals(listOf("달빛.txt"), list.entries.map { it.name })
        assertEquals("가나다라마바사", files.text(LOCAL_TARGET, book).text)
        // 뷰어가 쪽마다 읽는 자리(UTF-8 한 글자 = 3바이트)
        assertEquals("나다", files.readLocal(book, 3, 6).decodeToString())
    }

    @Test
    fun localFailuresBecomeScreenMessages() = runBlocking {
        val files = FilesRepository(api, host)
        val e = assertFailsWith<ApiException> { files.thumb(LOCAL_TARGET, book) }
        assertEquals("not_image", e.code)
        // 휴지통이 없으면 지우지 않고 실패로 알린다(영구 삭제 없음)
        val r = files.trash(LOCAL_TARGET, listOf(book))
        assertTrue(r.done.isEmpty())
        assertEquals("no_trash", r.failed.single().code)
    }

    @Test
    fun noLocalOnWeb() = runBlocking {
        val files = FilesRepository(api)
        assertFalse(files.hasLocal)
        assertEquals("unsupported", assertFailsWith<ApiException> { files.list(LOCAL_TARGET, "/") }.code)
    }
}
