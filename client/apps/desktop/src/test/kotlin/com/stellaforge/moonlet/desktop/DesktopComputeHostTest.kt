package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.compute.JobOffer
import com.stellaforge.moonlet.core.compute.JobOutcome
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import java.io.File
import java.net.InetSocketAddress
import java.nio.file.Files
import java.security.MessageDigest
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

class DesktopComputeHostTest {
    private fun params(s: String) = Json.parseToJsonElement(s).jsonObject

    @Test
    fun presetsBuildFixedArgsAndRejectUnknown() {
        assertEquals(listOf("-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"), FfmpegPresets.args(params("""{"preset":"audio_wav16k"}""")))
        assertEquals("wav", FfmpegPresets.ext(params("""{"preset":"audio_wav16k"}""")))
        assertEquals(listOf("-ss", "12.500", "-frames:v", "1", "-q:v", "3"), FfmpegPresets.args(params("""{"preset":"thumb_jpg","at":12.5}""")))
        assertEquals("jpg", FfmpegPresets.ext(params("""{"preset":"thumb_jpg","at":1}""")))
        assertNull(FfmpegPresets.args(params("""{"preset":"-i /etc/passwd"}""")))
        assertNull(FfmpegPresets.args(params("""{"preset":"thumb_jpg","at":-3}""")))
        assertNull(FfmpegPresets.args(params("""{}""")))
    }

    @Test
    fun durationLine() {
        assertEquals(62_500_000L, FfmpegPresets.durationUs("  Duration: 00:01:02.50, start: 0.000000, bitrate: 128 kb/s"))
        assertNull(FfmpegPresets.durationUs("Stream #0:0: Audio"))
    }

    /** 가짜 서버(입력·결과 길) + 가짜 ffmpeg로 받기 → 실행 → 올리기를 처음부터 끝까지. 임시 폴더는 끝나면 사라진다. */
    @Test
    fun runsJobEndToEndWithFakeFfmpeg() = runBlocking {
        if (System.getProperty("os.name").lowercase().contains("win")) return@runBlocking  // 가짜 ffmpeg가 sh 스크립트
        val root = Files.createTempDirectory("compute").toFile()
        val input = "가짜 영상".toByteArray() + ByteArray(4000) { 7 }
        var uploaded: ByteArray? = null
        var token: String? = null
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/compute/jobs/j1/input") { ex ->
                token = ex.requestHeaders.getFirst("X-Job-Token")
                ex.sendResponseHeaders(200, input.size.toLong()); ex.responseBody.use { it.write(input) }
            }
            createContext("/api/compute/jobs/j1/output") { ex ->
                uploaded = ex.requestBody.readBytes()
                val body = """{"ok":true}""".toByteArray()
                ex.sendResponseHeaders(200, body.size.toLong()); ex.responseBody.use { it.write(body) }
            }
            start()
        }
        // 마지막 인자(출력 파일)에 고정 바이트를 쓰고, 진행을 ffmpeg처럼 알린다
        val fake = File(root, "ffmpeg").apply {
            writeText("#!/bin/sh\necho '  Duration: 00:00:10.00, start: 0' >&2\nsleep 0.5\necho out_time_us=5000000\nfor a in \"\$@\"; do last=\"\$a\"; done\nprintf 'WAVDATA' > \"\$last\"\n")
            setExecutable(true)
        }
        try {
            val host = DesktopComputeHost(File(root, "work"), ffmpeg = { fake }, idle = { 0 })
            assertEquals(setOf("ffmpeg"), host.kinds())
            val offer = JobOffer("j1", "ffmpeg", params("""{"preset":"audio_wav16k"}"""), "/api/compute/jobs/j1/input", input.size.toLong(),
                sha(input), "talk.mp4", "/api/compute/jobs/j1/output", "tok-1", 60)
            val progress = mutableListOf<Int>()
            val outcome = host.run(offer, "http://127.0.0.1:${server.address.port}") { progress += it }
            assertIs<JobOutcome.Done>(outcome)
            assertContentEquals("WAVDATA".toByteArray(), uploaded)
            assertEquals(sha("WAVDATA".toByteArray()), outcome.sha256)
            assertEquals("tok-1", token)
            assertEquals(listOf(50), progress)
            assertTrue(File(root, "work").listFiles().isNullOrEmpty())  // 임시 폴더를 지웠다

            // 받은 입력의 해시가 다르면 돌리지 않는다
            val bad = host.run(JobOffer("j1", "ffmpeg", offer.params, offer.inputUrl, 1, "0".repeat(64), "", offer.outputUrl, "t", 60),
                "http://127.0.0.1:${server.address.port}") {}
            assertEquals("bad_input", (bad as JobOutcome.Failed).code)
            // 도구가 없으면 tool_missing
            val none = DesktopComputeHost(File(root, "work"), ffmpeg = { null }, idle = { 0 })
            assertEquals(emptySet(), none.kinds())
            assertEquals("tool_missing", (none.run(offer, "http://x") {} as JobOutcome.Failed).code)
        } finally {
            server.stop(0)
            root.deleteRecursively()
        }
    }

    /** 진짜 ffmpeg가 있으면(맥미니 brew) 실제 preset 명령으로 1초짜리 소리를 16kHz WAV로 바꿔 본다. 없으면 건너뛴다. */
    @Test
    fun realFfmpegPresetProducesWav() = runBlocking {
        val ffmpeg = (DesktopComputeHost.findFfmpeg() ?: File("/opt/homebrew/bin/ffmpeg").takeIf { it.canExecute() }) ?: return@runBlocking
        val root = Files.createTempDirectory("compute-real").toFile()
        try {
            val src = File(root, "tone.m4a")
            val made = ProcessBuilder(ffmpeg.path, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-c:a", "aac", src.path).redirectErrorStream(true).start().waitFor()
            assertEquals(0, made)
            val input = src.readBytes()
            var uploaded: ByteArray? = null
            val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
                createContext("/api/compute/jobs/r1/input") { ex -> ex.sendResponseHeaders(200, input.size.toLong()); ex.responseBody.use { it.write(input) } }
                createContext("/api/compute/jobs/r1/output") { ex ->
                    uploaded = ex.requestBody.readBytes(); ex.sendResponseHeaders(200, 2); ex.responseBody.use { it.write("{}".toByteArray()) }
                }
                start()
            }
            try {
                val host = DesktopComputeHost(File(root, "work"), ffmpeg = { ffmpeg }, idle = { 0 })
                val offer = JobOffer("r1", "ffmpeg", params("""{"preset":"audio_wav16k"}"""), "/api/compute/jobs/r1/input", input.size.toLong(),
                    sha(input), "tone.m4a", "/api/compute/jobs/r1/output", "t", 60)
                val outcome = host.run(offer, "http://127.0.0.1:${server.address.port}") {}
                assertIs<JobOutcome.Done>(outcome)
                val wav = uploaded!!
                assertEquals("RIFF", String(wav, 0, 4))
                assertEquals("WAVE", String(wav, 8, 4))
                // fmt 청크: 모노(1) · 16000Hz
                assertEquals(1, (wav[22].toInt() and 0xff) or ((wav[23].toInt() and 0xff) shl 8))
                assertEquals(16000, java.nio.ByteBuffer.wrap(wav, 24, 4).order(java.nio.ByteOrder.LITTLE_ENDIAN).int)
            } finally {
                server.stop(0)
            }
        } finally {
            root.deleteRecursively()
        }
    }

    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }
}
