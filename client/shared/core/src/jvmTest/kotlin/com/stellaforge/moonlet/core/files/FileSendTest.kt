package com.stellaforge.moonlet.core.files

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFileList
import com.stellaforge.moonlet.core.remote.RemoteFileRoots
import com.stellaforge.moonlet.core.remote.RemoteFileWriter
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.io.ByteArrayOutputStream
import java.net.InetSocketAddress
import java.util.Collections
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 기기끼리 보내기(LEADER-1361 7번): 서버 대상끼리는 서버 copy만 부르고(앱이 내려받지 않음), 이 기기끼리는 바로 읽고 쓴다. */
class FileSendTest {
    private val mini = SendDest(SERVER_TARGET, "맥미니", "/Users/stella/Documents", "문서", "/", "/")

    @Test
    fun serverTargetsUseServerCopyAndAskOnSameName() = runBlocking {
        val bodies = Collections.synchronizedList(mutableListOf<String>())
        var polls = 0
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/") { ex ->
                val path = ex.requestURI.path
                val (status, body) = when {
                    path == "/api/files/copy" -> {
                        val sent = ex.requestBody.readBytes().decodeToString()
                        bodies += sent
                        // on_conflict 없음 = 서버 기본 fail(기본값은 JSON에 싣지 않는다)
                        if ("on_conflict" !in sent) 409 to """{"error":"exists","detail":"같은 이름이 이미 있어요"}"""
                        else 200 to """{"xfer":{"id":"x1","dir":"copy","size":10,"state":"receiving","received":4,"to_target":"server"}}"""
                    }
                    path == "/api/files/xfer/x1" -> 200 to (if (++polls < 2) """{"xfer":{"id":"x1","dir":"copy","size":10,"state":"receiving","received":8}}"""
                        else """{"xfer":{"id":"x1","dir":"copy","size":10,"state":"done","received":10,"to":"/Users/stella/Documents/a (2).pdf"}}""")
                    else -> 404 to """{"error":"not_found","detail":"없음"}"""
                }
                val bytes = body.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(status, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val files = FilesRepository(MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { "t" }))
            val transfers = FileTransfers(files, scope)
            val asked = mutableListOf<String>()
            val done = async(start = CoroutineStart.UNDISPATCHED) { withTimeout(10_000) { transfers.sent.first() } }
            val entry = FileEntry("a.pdf", "C:\\Users\\stella\\Downloads\\a.pdf", "file", size = 10)
            transfers.send("pc-1", "작업 PC", listOf(entry, FileEntry("사진", "C:\\사진", "dir")), mini) { name, _ -> asked += name; Conflict.RENAME to false }
            // 폴더는 보내지 않는다 — 줄은 파일 하나, 띠 글은 묶음 한 줄
            assertEquals(listOf("작업 PC → 맥미니 · 문서 · 1개"), transfers.items.value.map { it.send })
            val result = done.await()
            assertEquals(SendDone(mini, 1, 0), result)
            assertEquals("맥미니 문서로 보냈어요", sentMessage(result))
            assertEquals(listOf("a.pdf"), asked)
            assertEquals(2, bodies.size)
            assertTrue("\"from_target\":\"pc-1\"" in bodies[1] && "\"to_target\":\"server\"" in bodies[1] && "\"on_conflict\":\"rename\"" in bodies[1], bodies[1])
            assertEquals("done", transfers.items.value.single().phase)
        } finally {
            scope.cancel()
            server.stop(0)
        }
    }

    @Test
    fun thisDeviceToThisDeviceCopiesLocally() = runBlocking {
        val src = "가나다라마바사".encodeToByteArray()
        val written = ByteArrayOutputStream()
        var committed: String? = null
        val host = object : RemoteFilesHost {
            override val hostName = "PC"
            override val os = "windows"
            override suspend fun roots() = RemoteFileRoots("C:\\Users\\me", emptyList(), "\\", "windows")
            override suspend fun list(path: String, max: Int) = RemoteFileList(path, null, emptyList(), 0, false)
            override suspend fun stat(path: String) = RemoteFileEntry("a.txt", path, "file", src.size.toLong(), 0, false, null)
            override suspend fun readText(path: String, maxBytes: Int) = src to src.size.toLong()
            override suspend fun thumb(path: String, maxSide: Int): ByteArray = throw RemoteError("not_image", "x")
            override suspend fun mkdir(path: String) = stat(path)
            override suspend fun rename(path: String, name: String) = stat(path)
            override suspend fun trash(path: String) {}
            override suspend fun read(path: String, offset: Long, max: Int) =
                src.copyOfRange(offset.toInt().coerceAtMost(src.size), (offset + max).toInt().coerceAtMost(src.size))
            override suspend fun openWrite(path: String, onConflict: String) = object : RemoteFileWriter {
                override suspend fun write(bytes: ByteArray) { written.write(bytes) }
                override suspend fun commit(): String = path.also { committed = it }
                override suspend fun abort() {}
            }
        }
        // 닿지 않는 주소 — 서버로 가면 실패한다
        val files = FilesRepository(MoonletApi("http://127.0.0.1:9", tokenProvider = { null }), host)
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val transfers = FileTransfers(files, scope)
            val dest = SendDest(LOCAL_TARGET, "이 PC", "D:\\백업", "백업", "\\", "D:\\")
            val done = async(start = CoroutineStart.UNDISPATCHED) { withTimeout(5_000) { transfers.sent.first() } }
            transfers.send(LOCAL_TARGET, "이 PC", listOf(FileEntry("a.txt", "C:\\Users\\me\\a.txt", "file", size = src.size.toLong())), dest) { _, _ -> Conflict.SKIP to false }
            assertEquals(SendDone(dest, 1, 0), done.await())
            assertEquals("D:\\백업\\a.txt", committed)
            assertEquals("가나다라마바사", written.toByteArray().decodeToString())
        } finally {
            scope.cancel()
        }
    }

    @Test
    fun koreanParticle() {
        assertEquals("문서로", withRo("문서"))
        assertEquals("홈으로", withRo("홈"))
        assertEquals("다운로드로", withRo("다운로드"))
        assertEquals("파일로", withRo("파일"))  // ㄹ 받침은 "로"
        assertEquals("D:\\로", withRo("D:\\"))
        assertEquals("맥미니 문서로 1개 보냈어요(2개 실패)", sentMessage(SendDone(mini, 1, 2)))
    }
}
