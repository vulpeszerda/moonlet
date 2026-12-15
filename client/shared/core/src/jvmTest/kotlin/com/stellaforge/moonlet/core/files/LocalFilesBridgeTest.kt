package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFileList
import com.stellaforge.moonlet.core.remote.RemoteFileRoots
import com.stellaforge.moonlet.core.remote.RemoteFileWriter
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 파일 노바가 이 휴대폰 파일을 읽는 길(LEADER-1360, UX-433 3절): 열린 대화 알리기(files_open) · 읽기 부탁에 답하기(files_req → files_result). */
@OptIn(ExperimentalCoroutinesApi::class)
class LocalFilesBridgeTest {
    private class Phone : RemoteFilesHost {
        override val hostName = "Pixel"
        override val os = "android"
        val zip = ByteArray(30) { it.toByte() }
        override suspend fun roots() = RemoteFileRoots("/storage/emulated/0", listOf("다운로드" to "/storage/emulated/0/Download"), "/", "android")
        override suspend fun list(path: String, max: Int) = RemoteFileList(path, null, listOf(entry()), 1, false)
        private fun entry() = RemoteFileEntry("a.zip", "/storage/emulated/0/Download/a.zip", "file", zip.size.toLong(), 1, false, null)
        override suspend fun stat(path: String): RemoteFileEntry =
            if (path.endsWith("a.zip")) entry() else throw RemoteError("not_found", "파일이 없어요")
        override suspend fun readText(path: String, maxBytes: Int) = ByteArray(0) to 0L
        override suspend fun thumb(path: String, maxSide: Int) = byteArrayOf(9, maxSide.toByte())
        val writes = mutableListOf<String>()
        override suspend fun mkdir(path: String) =
            RemoteFileEntry(path.substringAfterLast('/'), path, "dir", 0, 1, false, null).also { writes += "mkdir $path" }
        override suspend fun rename(path: String, name: String) =
            RemoteFileEntry(name, path.substringBeforeLast('/') + "/" + name, "file", 30, 1, false, null).also { writes += "rename $path $name" }
        override suspend fun move(path: String, toDir: String): RemoteFileEntry {
            if (path.endsWith("dup.zip")) throw RemoteError("exists", "같은 이름이 이미 있어요")
            writes += "move $path $toDir"
            return RemoteFileEntry(path.substringAfterLast('/'), toDir + "/" + path.substringAfterLast('/'), "file", 30, 1, false, null)
        }
        override suspend fun trash(path: String) = throw RemoteError("no_trash", "휴대폰에는 휴지통이 없어 지우지 않아요")
        override suspend fun read(path: String, offset: Long, max: Int) =
            zip.copyOfRange(offset.toInt().coerceAtMost(zip.size), (offset + max).toInt().coerceAtMost(zip.size))
        override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = throw RemoteError("failed", "안 돼요")
    }

    private val sent = mutableListOf<JsonObject>()
    private fun req(id: String, op: String, args: String) = Json.parseToJsonElement("""{"type":"files_req","id":"$id","op":"$op","args":$args}""").jsonObject
    private fun result(id: String) = sent.single { it["type"]?.jsonPrimitive?.contentOrNull == "files_result" && it["id"]?.jsonPrimitive?.contentOrNull == id }
    private fun opens() = sent.filter { it["type"]?.jsonPrimitive?.contentOrNull == "files_open" }
        .map { o -> o["sessions"]!!.jsonArray.map { it.jsonPrimitive.int } }

    @Test
    fun announcesOpenChatsAndReadsBytesForServer() = runTest {
        val bridge = LocalFilesBridge(Phone(), { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope, enabled = { true })
        bridge.opened(7)
        runCurrent()
        bridge.opened(7) // 넓은 창에서 같은 대화가 두 칸에
        bridge.closed(7)
        runCurrent()
        assertEquals(listOf(7), opens().last())  // 하나 닫아도 아직 열려 있다
        bridge.onRequest(req("r1", "read", """{"path":"/storage/emulated/0/Download/a.zip","offset":25,"length":100}"""))
        bridge.onRequest(req("r2", "stat", """{"path":"/storage/emulated/0/Download/a.zip"}"""))
        bridge.onRequest(req("r3", "stat", """{"path":"/nope"}"""))
        bridge.onRequest(req("r4", "list", """{"path":"/storage/emulated/0/Download"}"""))
        bridge.onRequest(req("r5", "thumb", """{"path":"/storage/emulated/0/Download/a.zip","side":4096}"""))
        bridge.onRequest(req("r6", "trash", """{"path":"/storage/emulated/0/Download/a.zip"}"""))  // 휴지통 명령은 없다
        runCurrent()
        val bytes = java.util.Base64.getDecoder().decode(result("r1")["data"]!!.jsonObject["data_b64"]!!.jsonPrimitive.content)
        assertEquals(listOf<Byte>(25, 26, 27, 28, 29), bytes.toList())
        assertEquals("30", result("r2")["data"]!!.jsonObject["size"]!!.jsonPrimitive.content)
        assertEquals("not_found", result("r3")["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        assertEquals("a.zip", result("r4")["data"]!!.jsonObject["entries"]!!.jsonArray[0].jsonObject["name"]!!.jsonPrimitive.content)
        val thumb = java.util.Base64.getDecoder().decode(result("r5")["data"]!!.jsonObject["jpeg_b64"]!!.jsonPrimitive.content)
        assertEquals(listOf<Byte>(9, 1024.toByte()), thumb.toList())  // 긴 변은 1024까지
        assertEquals("bad_op", result("r6")["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        bridge.closed(7)
        bridge.onConnected()
        runCurrent()
        assertEquals(emptyList<Int>(), opens().last())
    }

    /** 주간 정리안의 이 휴대폰 줄 실행(DV-14463): 새 폴더·이름 바꾸기·옮기기만, 같은 이름이면 그 줄 실패. */
    @Test
    fun runsTidyMoveRenameMkdirForServer() = runTest {
        val phone = Phone()
        val bridge = LocalFilesBridge(phone, { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope, enabled = { true })
        bridge.onRequest(req("w1", "mkdir", """{"path":"/storage/emulated/0/Documents/영수증"}"""))
        bridge.onRequest(req("w2", "move", """{"path":"/storage/emulated/0/Download/a.zip","to_dir":"/storage/emulated/0/Documents/영수증"}"""))
        bridge.onRequest(req("w3", "rename", """{"path":"/storage/emulated/0/Download/b.pdf","name":"보험증권.pdf"}"""))
        bridge.onRequest(req("w4", "move", """{"path":"/storage/emulated/0/Download/dup.zip","to_dir":"/storage/emulated/0/Documents"}"""))
        bridge.onRequest(req("w5", "move", """{"path":"/storage/emulated/0/Download/a.zip"}"""))  // 옮길 곳 없음
        runCurrent()
        assertEquals(
            listOf(
                "mkdir /storage/emulated/0/Documents/영수증",
                "move /storage/emulated/0/Download/a.zip /storage/emulated/0/Documents/영수증",
                "rename /storage/emulated/0/Download/b.pdf 보험증권.pdf",
            ),
            phone.writes,
        )
        assertEquals("/storage/emulated/0/Documents/영수증/a.zip", result("w2")["data"]!!.jsonObject["path"]!!.jsonPrimitive.content)
        assertEquals("보험증권.pdf", result("w3")["data"]!!.jsonObject["name"]!!.jsonPrimitive.content)
        assertEquals("exists", result("w4")["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        assertEquals("bad_args", result("w5")["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
    }

    @Test
    fun familyAccountNeitherAnnouncesNorReads() = runTest {
        val bridge = LocalFilesBridge(Phone(), { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope, enabled = { false })
        bridge.opened(7)
        bridge.onRequest(req("r1", "read", """{"path":"/storage/emulated/0/Download/a.zip","offset":0,"length":10}"""))
        runCurrent()
        assertTrue(opens().isEmpty())
        assertEquals("unsupported", result("r1")["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        // 이 기기 파일이 없는 플랫폼(iOS·웹)도 알리지 않는다
        val none = LocalFilesBridge(null, { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope, enabled = { true })
        none.opened(3)
        runCurrent()
        assertTrue(opens().isEmpty())
    }
}
