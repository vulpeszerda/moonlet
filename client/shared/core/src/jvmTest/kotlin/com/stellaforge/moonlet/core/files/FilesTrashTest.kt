package com.stellaforge.moonlet.core.files

import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFileList
import com.stellaforge.moonlet.core.remote.RemoteFileRoots
import com.stellaforge.moonlet.core.remote.RemoteFileWriter
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import kotlinx.coroutines.runBlocking
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** "이 휴대폰"/"이 PC" 휴지통(LEADER-1361 9번): 휴지통 안 자리를 이 기기 장부에 남기고, [되돌리기]·목록 [되살리기]로 원래 자리로. */
class FilesTrashTest {
    private val api = MoonletApi("http://127.0.0.1:9", tokenProvider = { null })  // 서버로 가면 연결 실패로 깨진다

    /** 경로 → 내용. 휴지통은 /trash/<번호>-<이름>. */
    private class Disk : RemoteFilesHost {
        val files = mutableMapOf("/s/Download/a.txt" to "a", "/s/Download/b.txt" to "b")
        var n = 0
        override val hostName = "폰"
        override val os = "android"
        private fun e(p: String) = RemoteFileEntry(p.substringAfterLast('/'), p, "file", 1, 0, false, null)
        override suspend fun roots() = RemoteFileRoots("/s", emptyList(), "/", "android")
        override suspend fun list(path: String, max: Int) = RemoteFileList(path, null, files.keys.filter { it.substringBeforeLast('/') == path }.map(::e), 0, false)
        override suspend fun stat(path: String) = e(path)
        override suspend fun readText(path: String, maxBytes: Int) = ByteArray(0) to 0L
        override suspend fun thumb(path: String, maxSide: Int): ByteArray = throw RemoteError("not_image", "아님")
        override suspend fun mkdir(path: String) = e(path)
        override suspend fun rename(path: String, name: String): RemoteFileEntry {
            val to = path.substringBeforeLast('/') + "/" + name
            files[to] = files.remove(path) ?: throw RemoteError("not_found", "파일이 없어요")
            return e(to)
        }
        override suspend fun trash(path: String) { trashTo(path) }
        override suspend fun trashTo(path: String): String {
            val to = "/trash/${++n}-${path.substringAfterLast('/')}"
            files[to] = files.remove(path) ?: throw RemoteError("not_found", "파일이 없어요")
            return to
        }
        override suspend fun restore(trashPath: String, path: String): RemoteFileEntry {
            var to = path
            var i = 2
            while (to in files) to = path.substringBeforeLast('.') + " (${i++})." + path.substringAfterLast('.')
            files[to] = files.remove(trashPath) ?: throw RemoteError("not_found", "휴지통에서 찾지 못했어요")
            return e(to)
        }
        override suspend fun read(path: String, offset: Long, max: Int) = ByteArray(0)
        override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = throw RemoteError("permission", "없음")
    }

    @Test
    fun localTrashUndoAndRestoreFromList() = runBlocking {
        val disk = Disk()
        var now = 1_000_000L
        val book = LocalTrashBook(PropertiesSettings(Properties())) { now }
        val files = FilesRepository(api, disk, book)

        // 둘을 휴지통으로 → 장부 2줄 → [되돌리기] 한 번에 둘 다 원래 자리로, 장부도 빈다
        val r = files.trash(LOCAL_TARGET, listOf("/s/Download/a.txt", "/s/Download/b.txt"))
        assertEquals(listOf("/trash/1-a.txt", "/trash/2-b.txt"), r.items.map { it.trashPath })
        assertEquals(listOf("b.txt", "a.txt"), files.trashList(LOCAL_TARGET).map { it.name }.sortedDescending())
        assertEquals(2, files.undoTrash(LOCAL_TARGET, r))
        assertEquals(setOf("/s/Download/a.txt", "/s/Download/b.txt"), disk.files.keys)
        assertTrue(files.trashList(LOCAL_TARGET).isEmpty())

        // 스낵바가 사라진 뒤: 목록에서 [되살리기] — 같은 이름이 생겼으면 "이름 (2)"
        files.trash(LOCAL_TARGET, listOf("/s/Download/a.txt"))
        disk.files["/s/Download/a.txt"] = "new"
        val row = files.trashList(LOCAL_TARGET).single()
        assertEquals("a.txt" to "/s/Download/a.txt", row.name to row.origPath)
        assertEquals("/s/Download/a (2).txt", files.restore(LOCAL_TARGET, row))
        assertTrue(files.trashList(LOCAL_TARGET).isEmpty())

        // 이름 바꾸기 [되돌리기] — 이 기기는 원래 이름으로 다시
        val renamed = files.rename(LOCAL_TARGET, "/s/Download/b.txt", "c.txt")
        files.undoRename(LOCAL_TARGET, renamed, "b.txt")
        assertTrue("/s/Download/b.txt" in disk.files)

        // 30일 지난 줄은 목록·개수에서 빠진다(파일은 휴지통에 그대로)
        files.trash(LOCAL_TARGET, listOf("/s/Download/b.txt"))
        now += 31L * 86_400_000L
        assertTrue(files.trashList(LOCAL_TARGET).isEmpty())
        assertEquals(0, book.count())
        assertTrue(disk.files.keys.any { it.startsWith("/trash/") })
    }
}
