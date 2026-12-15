package com.stellaforge.moonlet.core.remote

import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 파일 탐색기 기기 쪽(AR-51 PR-2a): 파일만 가진 Agent(macOS)·fs_* 명령·조각 보내기 이어 보내기·받아 쓰기. */
@OptIn(ExperimentalCoroutinesApi::class)
class RemoteFilesTest {
    private class FakeFiles : RemoteFilesHost {
        override val hostName = "STELLA-MAC"
        override val os = "macos"
        val disk = mutableMapOf("/Users/s/a.bin" to ByteArray(25) { it.toByte() })
        val trashed = mutableListOf<String>()
        val written = mutableMapOf<String, ByteArray>()
        var aborted = 0
        override suspend fun roots() = RemoteFileRoots("/Users/s", listOf("Macintosh HD" to "/"), "/", "macos")
        override suspend fun list(path: String, max: Int) =
            RemoteFileList(path, "/", listOf(entry("a.bin")), 1, false)
        private fun entry(name: String) = RemoteFileEntry(name, "/Users/s/$name", "file", disk["/Users/s/$name"]?.size?.toLong() ?: 0, 1, false, null)
        override suspend fun stat(path: String): RemoteFileEntry {
            if (path !in disk) throw RemoteError("not_found", "파일이 없어요")
            return entry(path.substringAfterLast('/'))
        }
        override suspend fun readText(path: String, maxBytes: Int) = "가나".encodeToByteArray() to 6L
        override suspend fun thumb(path: String, maxSide: Int) = byteArrayOf(1, 2, 3)
        override suspend fun mkdir(path: String) = entry("x")
        override suspend fun rename(path: String, name: String) = entry(name)
        val moved = mutableListOf<Pair<String, String>>()
        override suspend fun move(path: String, toDir: String): RemoteFileEntry {
            if (path !in disk) throw RemoteError("not_found", "파일이 없어요")
            moved += path to toDir
            return entry(path.substringAfterLast('/'))
        }
        override suspend fun trash(path: String) {
            if (path.startsWith("/Volumes/USB")) throw RemoteError("no_trash", "휴지통에 넣을 수 없는 곳이에요(지우지 않았어요)")
            trashed += path
        }
        override suspend fun trashTo(path: String): String? { trash(path); return "/Users/s/.Trash/" + path.substringAfterLast('/') }
        val restored = mutableListOf<Pair<String, String>>()
        override suspend fun restore(trashPath: String, path: String): RemoteFileEntry {
            restored += trashPath to path
            return entry(path.substringAfterLast('/'))
        }
        override suspend fun read(path: String, offset: Long, max: Int): ByteArray {
            val all = disk.getValue(path)
            return all.copyOfRange(offset.toInt().coerceAtMost(all.size), (offset + max).toInt().coerceAtMost(all.size))
        }
        override suspend fun openWrite(path: String, onConflict: String) = object : RemoteFileWriter {
            val buf = mutableListOf<Byte>()
            override suspend fun write(bytes: ByteArray) { buf += bytes.toList() }
            override suspend fun commit(): String { written[path] = buf.toByteArray(); return path }
            override suspend fun abort() { aborted++ }
        }
    }

    private class FakeApi : RemoteTransferApi {
        val server = mutableListOf<Byte>()
        var failOnce = true
        val finished = mutableListOf<String>()
        var source = ByteArray(0)
        var cutAt = -1
        override suspend fun putChunk(xfer: String, token: String, offset: Long, data: ByteArray): Long {
            if (offset == 10L && failOnce) {  // 도중에 끊김 — 서버에는 들어갔지만 답을 못 받음
                failOnce = false
                server += data.toList()
                throw ApiException(0, "끊김")
            }
            if (offset != server.size.toLong()) throw ApiException(409, "조각 순서", "offset")
            server += data.toList()
            return server.size.toLong()
        }
        override suspend fun received(xfer: String, token: String) = server.size.toLong()
        override suspend fun download(url: String, token: String, from: Long, sink: suspend (ByteArray) -> Unit): Long {
            val end = if (cutAt in 1 until source.size && from < cutAt) cutAt else source.size
            sink(source.copyOfRange(from.toInt(), end))
            if (end < source.size) { cutAt = -1; throw ApiException(0, "끊김") }
            return (end - from)
        }
        override suspend fun finish(xfer: String, token: String, ok: Boolean, code: String?, message: String?, path: String?) {
            finished += "$xfer $ok ${code ?: ""} ${path ?: ""}".trim()
        }
    }

    private val sent = mutableListOf<JsonObject>()
    private val files = FakeFiles()
    private val api = FakeApi()

    private fun TestScope.agent(): RemoteControlAgent {
        val transfers = RemoteTransfers(files, api, backgroundScope, retryDelaysMs = listOf(10, 10, 10), chunk = 10)
        return RemoteControlAgent(null, { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope,
            PropertiesSettings(Properties()), files, transfers) { testScheduler.currentTime }.also { it.start() }
    }

    /** 뒤에서 도는 전송(backgroundScope)은 advanceUntilIdle이 기다리지 않는다 — 다시 보내기 지연을 넘길 만큼 시간을 민다. */
    private fun TestScope.settle() {
        repeat(10) { advanceTimeBy(100); runCurrent() }
    }

    private fun rc(id: String, op: String, args: String = "{}") =
        Json.parseToJsonElement("""{"type":"rc","id":"$id","op":"$op","args":$args}""").jsonObject

    private fun result(id: String) = sent.single { it["type"]?.jsonPrimitive?.contentOrNull == "rc_result" && it["id"]?.jsonPrimitive?.contentOrNull == id }
    private fun JsonObject.data() = this["data"]!!.jsonObject
    private fun JsonObject.code() = this["error"]?.jsonObject?.get("code")?.jsonPrimitive?.contentOrNull

    @Test
    fun filesOnlyAgentAnnouncesOnlyFsOpsAndOs() = runTest {
        val agent = agent()
        assertTrue(agent.filesOnly)
        agent.onConnected()
        runCurrent()
        val state = sent.single { it["type"]?.jsonPrimitive?.contentOrNull == "rc_state" }
        assertEquals(RemoteControlAgent.FS_OPS, state["ops"]!!.jsonArray.map { it.jsonPrimitive.content })
        assertEquals("4", state["rc_version"]!!.jsonPrimitive.content)
        assertEquals("macos", state["os"]!!.jsonPrimitive.content)
        assertEquals("STELLA-MAC", state["host"]!!.jsonPrimitive.content)
        assertNull(state["screen"])

        agent.onFrame(rc("1", "fs_list", """{"path":"/Users/s"}"""))  // 허용 꺼짐
        runCurrent()
        assertEquals("disabled", result("1").code())
        agent.enable()
        agent.onFrame(rc("2", "shot"))  // 화면 조종은 모른다
        runCurrent()
        assertEquals("bad_op", result("2").code())
    }

    @Test
    fun runsFsCommands() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "fs_roots"))
        agent.onFrame(rc("2", "fs_list", """{"path":"/Users/s","max":5000}"""))
        agent.onFrame(rc("3", "fs_preview", """{"path":"/Users/s/a.txt","kind":"text","max_bytes":65536}"""))
        agent.onFrame(rc("4", "fs_trash", """{"paths":["/Users/s/a.bin","/Volumes/USB/x"]}"""))
        agent.onFrame(rc("6", "fs_move", """{"path":"/Users/s/a.bin","to_dir":"/Users/s/문서"}"""))  // 파일 노바 옮기기(LEADER-1361)
        agent.onFrame(rc("7", "fs_move", """{"path":"/Users/s/none","to_dir":"/Users/s/문서"}"""))
        agent.onFrame(rc("5", "fs_stat", """{"path":"/nope"}"""))
        // 파일 노바 읽기(LEADER-1360): 바이트 범위만 base64로 — 해석은 서버가 한다
        agent.onFrame(rc("8", "fs_read", """{"path":"/Users/s/a.bin","offset":20,"length":100}"""))
        agent.onFrame(rc("9", "fs_read", """{"path":"/Users/s/a.bin","offset":0,"length":0}"""))
        // 휴지통에서 되살리기(LEADER-1361 9번)
        agent.onFrame(rc("10", "fs_restore", """{"trash_path":"/Users/s/.Trash/a.bin","path":"/Users/s/a.bin"}"""))
        runCurrent()
        assertEquals("a.bin", result("10").data()["name"]!!.jsonPrimitive.content)
        assertEquals(listOf("/Users/s/.Trash/a.bin" to "/Users/s/a.bin"), files.restored)
        assertTrue("fs_restore" in RemoteControlAgent.FS_OPS)
        assertEquals(listOf<Byte>(20, 21, 22, 23, 24),
            java.util.Base64.getDecoder().decode(result("8").data()["data_b64"]!!.jsonPrimitive.content).toList())
        assertEquals("bad_args", result("9").code())
        assertTrue("fs_read" in RemoteControlAgent.FS_OPS)
        assertEquals("a.bin", result("6").data()["name"]!!.jsonPrimitive.content)
        assertEquals(listOf("/Users/s/a.bin" to "/Users/s/문서"), files.moved)
        assertEquals("not_found", result("7").code())
        assertTrue("fs_move" in RemoteControlAgent.FS_OPS)
        assertEquals("/Users/s", result("1").data()["home"]!!.jsonPrimitive.content)
        assertEquals("a.bin", result("2").data()["entries"]!!.jsonArray[0].jsonObject["name"]!!.jsonPrimitive.content)
        assertEquals("6", result("3").data()["bytes"]!!.jsonPrimitive.content)
        val trash = result("4").data()
        assertEquals(listOf("/Users/s/a.bin"), trash["done"]!!.jsonArray.map { it.jsonPrimitive.content })
        assertEquals("no_trash", trash["failed"]!!.jsonArray[0].jsonObject["code"]!!.jsonPrimitive.content)
        val item = trash["items"]!!.jsonArray.single().jsonObject
        assertEquals("/Users/s/a.bin" to "/Users/s/.Trash/a.bin", item["path"]!!.jsonPrimitive.content to item["trash_path"]!!.jsonPrimitive.content)
        assertEquals("not_found", result("5").code())
        assertEquals("fs_restore", agent.status.value.lastOp)  // 마지막으로 보낸 명령(되살리기)
    }

    @Test
    fun sendAnswersAtOnceThenUploadsChunksResumingFromServer() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "fs_send", """{"path":"/Users/s/a.bin","xfer":"x_1","token":"t","url":"/api/files/xfer/x_1"}"""))
        runCurrent()
        assertTrue(result("1")["ok"]!!.jsonPrimitive.boolean)
        assertEquals(25L, result("1").data()["size"]!!.jsonPrimitive.long)
        settle()
        // 두 번째 조각이 끊겼지만 서버가 받은 곳(20)부터 이어 보냈다 — 같은 바이트가 두 번 들어가지 않는다
        assertEquals(files.disk.getValue("/Users/s/a.bin").toList(), api.server)
    }

    @Test
    fun recvWritesAndFinishesResumingWithRange() = runTest {
        val agent = agent()
        agent.enable()
        api.source = ByteArray(30) { (it * 3).toByte() }
        api.cutAt = 12
        agent.onFrame(rc("1", "fs_recv",
            """{"path":"/Users/s/up.bin","xfer":"x_2","token":"t","url":"/api/files/xfer/x_2/data","size":30,"on_conflict":"fail"}"""))
        settle()
        assertTrue(result("1")["ok"]!!.jsonPrimitive.boolean)
        assertEquals(api.source.toList(), files.written.getValue("/Users/s/up.bin").toList())
        assertEquals(listOf("x_2 true  /Users/s/up.bin"), api.finished)
        assertFalse(files.aborted > 0)
    }
}
