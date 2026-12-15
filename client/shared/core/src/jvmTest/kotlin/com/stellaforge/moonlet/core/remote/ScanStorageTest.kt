package com.stellaforge.moonlet.core.remote

import com.russhwolf.settings.PropertiesSettings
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
import kotlinx.serialization.json.long
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.TestTimeSource

/** 저장 공간 분석(파일 메뉴 개선 10번) — 연결된 PC(fs_usage·fs_scan)와 이 기기가 같이 쓰는 [scanStorage]. 서버 files_storage.py와 같은 규칙. */
class ScanStorageTest {
    private val MB = 1024L * 1024

    /** 파일: 경로 → (크기, 바꾼 때, 내용 표시). 폴더: 경로 → 안 이름들. */
    private class Disk(val dirs: Map<String, List<String>>, val files: Map<String, Triple<Long, Long, String>>) : RemoteFilesHost {
        val hashed = mutableListOf<Pair<String, Long?>>()
        var onList: () -> Unit = {}
        override val hostName = "PC"
        override val os = "macos"
        override suspend fun roots() = RemoteFileRoots("/Users/s", listOf("Macintosh HD" to "/"), "/", os)
        override suspend fun list(path: String, max: Int): RemoteFileList {
            onList()
            val names = dirs[path] ?: throw RemoteError("not_found", "폴더가 없어요")
            val entries = names.map { n ->
                val p = "$path/$n"
                val f = files[p]
                RemoteFileEntry(n, p, if (f == null) "dir" else "file", f?.first ?: 0, f?.second ?: 0, n.startsWith("."), null)
            }
            return RemoteFileList(path, null, entries, entries.size, false)
        }
        override suspend fun digest(path: String, limit: Long?): String {
            hashed += path to limit
            val f = files.getValue(path)
            return if (limit != null) f.third.take(1) else f.third
        }
        override suspend fun usage() = RemoteDiskUsage(500, 450, 50)
        override suspend fun stat(path: String) = throw RemoteError("not_found", "없음")
        override suspend fun readText(path: String, maxBytes: Int) = throw RemoteError("not_found", "없음")
        override suspend fun thumb(path: String, maxSide: Int) = throw RemoteError("not_image", "없음")
        override suspend fun mkdir(path: String) = throw RemoteError("permission", "없음")
        override suspend fun rename(path: String, name: String) = throw RemoteError("permission", "없음")
        override suspend fun trash(path: String) = throw RemoteError("permission", "없음")
        override suspend fun read(path: String, offset: Long, max: Int) = ByteArray(0)
        override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = throw RemoteError("permission", "없음")
    }

    private val disk = Disk(
        mapOf(
            "/Users/s" to listOf("사진", "다운로드", "문서", "Library", ".cache", "작은.txt", "큰.iso"),
            "/Users/s/사진" to listOf("가족.mp4"),
            "/Users/s/다운로드" to listOf("가족 (1).mp4", "a.bin"),
            "/Users/s/문서" to listOf("가족 사본.mp4", "b.bin", "c.txt", "d.txt"),
            "/Users/s/Library" to listOf("huge.db"),
            "/Users/s/.cache" to listOf("huge.bin"),
        ),
        mapOf(
            "/Users/s/사진/가족.mp4" to Triple(2 * MB, 100L, "xx"),
            "/Users/s/다운로드/가족 (1).mp4" to Triple(2 * MB, 300L, "xx"),
            "/Users/s/문서/가족 사본.mp4" to Triple(2 * MB, 200L, "xx"),
            // 크기·앞부분이 같고 끝이 다르다 — 전체 해시로 갈린다
            "/Users/s/다운로드/a.bin" to Triple(3 * MB, 1L, "y1"),
            "/Users/s/문서/b.bin" to Triple(3 * MB, 1L, "y2"),
            // 1MB 미만은 건너뛴다
            "/Users/s/문서/c.txt" to Triple(10L, 1L, "z"),
            "/Users/s/문서/d.txt" to Triple(10L, 1L, "z"),
            "/Users/s/작은.txt" to Triple(5L, 1L, "w"),
            "/Users/s/큰.iso" to Triple(9 * MB, 1L, "i"),
            "/Users/s/Library/huge.db" to Triple(50 * MB, 1L, "h"),
            "/Users/s/.cache/huge.bin" to Triple(50 * MB, 1L, "h"),
        ),
    )

    @Test
    fun largeOrdersBySizeAndSkipsHiddenAndLibrary() = runBlocking {
        val r = scanStorage(disk, null, "large")
        assertEquals("/Users/s", r.path)
        assertEquals(listOf("큰.iso", "a.bin", "b.bin"), r.entries.take(3).map { it.name })
        assertEquals(false, r.entries.any { it.name.startsWith("huge") })
        assertEquals(9, r.files)
        assertEquals(false, r.partial)
    }

    @Test
    fun dupGroupsByHashOldestFirst() = runBlocking {
        val r = scanStorage(disk, null, "dup")
        assertEquals(1, r.groups.size)
        val g = r.groups[0]
        assertEquals(2 * MB to 4 * MB, g.size to g.save)
        assertEquals(listOf("가족.mp4", "가족 사본.mp4", "가족 (1).mp4"), g.files.map { it.name })
        // 작은 파일은 해시하지 않는다
        assertEquals(false, disk.hashed.any { it.first.endsWith(".txt") })
    }

    @Test
    fun folderScopeAndTimeLimit() = runBlocking {
        val r = scanStorage(disk, "/Users/s/문서", "large")
        assertEquals(listOf("b.bin", "가족 사본.mp4", "c.txt", "d.txt"), r.entries.map { it.name })
        assertFailsWith<RemoteError> { scanStorage(disk, "/없는/폴더", "large") }
        assertFailsWith<RemoteError> { scanStorage(disk, null, "all") }
        val clock = TestTimeSource()
        disk.onList = { clock += 30_000.milliseconds }
        val slow = scanStorage(disk, null, "large", timeoutMs = 60_000, time = clock)
        assertEquals(true, slow.partial)
        disk.onList = {}
    }

    private suspend fun ask(agent: RemoteControlAgent, sent: Channel<String>, frame: String): JsonObject {
        agent.onFrame(Json.parseToJsonElement(frame).jsonObject)
        return withTimeout(5_000) {
            var f: JsonObject
            do f = Json.parseToJsonElement(sent.receive()).jsonObject while (f["type"]?.jsonPrimitive?.content != "rc_result")
            f
        }
    }

    @Test
    fun agentAnswersFsUsageAndFsScan() = runBlocking {
        val sent = Channel<String>(Channel.UNLIMITED)
        val agent = RemoteControlAgent(null, { sent.send(it); true }, CoroutineScope(Dispatchers.Default), PropertiesSettings(Properties()), files = disk)
        agent.enable()
        agent.start()
        assertEquals(true, "fs_usage" in agent.ops && "fs_scan" in agent.ops)
        val usage = ask(agent, sent, """{"type":"rc","id":"1","op":"fs_usage","args":{}}""")["data"]!!.jsonObject
        assertEquals(listOf(500L, 450L, 50L), listOf("total", "used", "free").map { usage[it]!!.jsonPrimitive.long })
        val scan = ask(agent, sent, """{"type":"rc","id":"2","op":"fs_scan","args":{"kind":"dup","timeout_ms":60000}}""")
        assertEquals(true, scan["ok"]!!.jsonPrimitive.boolean)
        val groups = scan["data"]!!.jsonObject["groups"]!!.jsonArray
        assertEquals(1, groups.size)
        assertEquals(3, groups[0].jsonObject["files"]!!.jsonArray.size)
        assertEquals("/Users/s/사진/가족.mp4", groups[0].jsonObject["files"]!!.jsonArray[0].jsonObject["path"]!!.jsonPrimitive.content)
    }

    @Test
    fun localUsageAndScanGoThroughThisDevice() = runBlocking {
        val files = FilesRepository(MoonletApi("http://127.0.0.1:9", tokenProvider = { null }), disk)
        assertEquals(450L, files.usage(LOCAL_TARGET).used)
        val r = files.scan(LOCAL_TARGET, "dup")
        assertEquals(listOf(3), r.groups.map { it.files.size })
        assertEquals("가족.mp4", r.groups[0].files[0].name)
    }
}
