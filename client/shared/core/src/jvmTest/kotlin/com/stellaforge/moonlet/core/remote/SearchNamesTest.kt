package com.stellaforge.moonlet.core.remote

import com.stellaforge.moonlet.core.files.FilesRepository
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import com.russhwolf.settings.PropertiesSettings
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.TestTimeSource

/** 이름으로 찾기(모든 기기에서 찾기 UX-434 4번 — 기기 fs_search와 이 기기 찾기가 같이 쓴다). */
class SearchNamesTest {
    /** 경로 → 그 폴더 안 (이름, 폴더인가, 숨김). */
    private class Tree(val home: String, val roots: List<String>, val sep: String, val dirs: Map<String, List<Triple<String, Boolean, Boolean>>>) : RemoteFilesHost {
        val listed = mutableListOf<String>()
        var onList: () -> Unit = {}
        override val hostName = "PC"
        override val os = "windows"
        override suspend fun roots() = RemoteFileRoots(home, roots.map { it to it }, sep, os)
        override suspend fun list(path: String, max: Int): RemoteFileList {
            listed += path
            onList()
            val items = dirs[path] ?: throw RemoteError("permission", "권한 없음")
            val entries = items.map { (n, dir, hidden) ->
                RemoteFileEntry(n, path.trimEnd('\\', '/') + sep + n, if (dir) "dir" else "file", 1, 1, hidden, null)
            }
            return RemoteFileList(path, null, entries, entries.size, false)
        }
        override suspend fun stat(path: String) = throw RemoteError("not_found", "없음")
        override suspend fun readText(path: String, maxBytes: Int) = throw RemoteError("not_found", "없음")
        override suspend fun thumb(path: String, maxSide: Int) = throw RemoteError("not_image", "없음")
        override suspend fun mkdir(path: String) = throw RemoteError("permission", "없음")
        override suspend fun rename(path: String, name: String) = throw RemoteError("permission", "없음")
        override suspend fun trash(path: String) = throw RemoteError("permission", "없음")
        override suspend fun read(path: String, offset: Long, max: Int) = ByteArray(0)
        override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = throw RemoteError("permission", "없음")
    }

    private fun f(n: String) = Triple(n, false, false)
    private fun d(n: String) = Triple(n, true, false)

    private val tree = Tree("C:\\Users\\s", listOf("C:\\", "D:\\"), "\\", mapOf(
        "C:\\Users\\s" to listOf(d("Documents"), d("AppData"), d("node_modules"), Triple(".git", true, true), f("보고서.hwp"), d("잠김")),
        "C:\\Users\\s\\Documents" to listOf(f("2024 보고서 최종.pdf"), f("메모.txt"), d("보고서 모음")),
        "C:\\Users\\s\\Documents\\보고서 모음" to listOf(f("1월.xlsx")),
        "C:\\Users\\s\\AppData" to listOf(f("보고서-캐시.tmp")),
        "C:\\Users\\s\\node_modules" to listOf(f("보고서.js")),
        "C:\\" to listOf(d("Users"), d("Windows"), d("Program Files"), d("자료")),
        "C:\\Users" to listOf(d("s"), d("Public")),
        "C:\\Users\\Public" to emptyList(),
        "C:\\Windows" to listOf(f("보고서.sys")),
        "C:\\자료" to listOf(f("옛 보고서.doc")),
        "D:\\" to listOf(f("보고서 백업.zip")),
    ))

    @Test
    fun findsNamesHomeFirstAndSkipsSystemHiddenFolders() = runBlocking {
        val r = searchNames(tree, " 보고서 ")
        // 폭 우선: 홈·드라이브 뿌리 바로 아래부터, 한 층씩 내려간다
        assertEquals(listOf("보고서.hwp", "보고서 백업.zip", "2024 보고서 최종.pdf", "보고서 모음", "옛 보고서.doc"), r.entries.map { it.name })
        assertEquals(false to false, r.truncated to r.timedOut)
        // 시스템·숨김·node_modules 폴더는 열지 않고, 홈은 한 번만 연다(C:\Users 아래에서 다시 만나도)
        assertEquals(false, tree.listed.any { it.endsWith("AppData") || it.endsWith("node_modules") || it.endsWith(".git") || it == "C:\\Windows" })
        assertEquals(1, tree.listed.count { it == "C:\\Users\\s" })
        // 못 여는 폴더(잠김)는 건너뛴다
        assertEquals(true, "C:\\Users\\s\\잠김" in tree.listed)
    }

    @Test
    fun stopsAtMaxAndTime() = runBlocking {
        val r = searchNames(tree, "보고서", max = 2)
        assertEquals(2, r.entries.size)
        assertEquals(true, r.truncated)
        val clock = TestTimeSource()
        tree.onList = { clock += 4_000.milliseconds }
        val slow = searchNames(tree, "보고서", timeoutMs = 10_000, time = clock)
        assertEquals(true, slow.timedOut)
        assertEquals(false, slow.truncated)
    }

    @Test
    fun agentAnswersFsSearch() = runBlocking {
        val sent = Channel<String>(Channel.UNLIMITED)
        val agent = RemoteControlAgent(null, { sent.send(it); true }, CoroutineScope(Dispatchers.Default),
            PropertiesSettings(Properties()), files = tree)
        agent.enable()
        agent.start()
        assertEquals(true, "fs_search" in agent.ops)
        agent.onFrame(Json.parseToJsonElement("""{"type":"rc","id":"9","op":"fs_search","args":{"q":"보고서","max":50,"timeout_ms":10000}}""").jsonObject)
        val result = withTimeout(5_000) {
            var frame: JsonObject
            do frame = Json.parseToJsonElement(sent.receive()).jsonObject while (frame["type"]?.jsonPrimitive?.content != "rc_result")
            frame
        }
        assertEquals(true, result["ok"]!!.jsonPrimitive.boolean)
        val data = result["data"]!!.jsonObject
        assertEquals(5, data["entries"]!!.jsonArray.size)
        assertEquals("C:\\Users\\s\\보고서.hwp", data["entries"]!!.jsonArray[0].jsonObject["path"]!!.jsonPrimitive.content)
        assertEquals(false, data["timed_out"]!!.jsonPrimitive.boolean)
    }

    @Test
    fun localSearchGoesThroughThisDevice() = runBlocking {
        val files = FilesRepository(MoonletApi("http://127.0.0.1:9", tokenProvider = { null }), tree)
        val r = files.search(LOCAL_TARGET, "보고서")
        assertEquals(5, r.entries.size)
        assertEquals(setOf("name"), r.entries.map { it.match }.toSet())
    }
}
