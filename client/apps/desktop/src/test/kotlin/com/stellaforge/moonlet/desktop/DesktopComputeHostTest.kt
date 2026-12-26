package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.compute.JobOffer
import com.stellaforge.moonlet.core.compute.JobOutcome
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import java.io.File
import java.net.InetSocketAddress
import java.nio.file.Files
import java.security.MessageDigest
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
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
        val ffmpeg = (DesktopComputeHost.findTool("ffmpeg") ?: File("/opt/homebrew/bin/ffmpeg").takeIf { it.canExecute() }) ?: return@runBlocking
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

    @Test
    fun whisperArgsOnlyFromTable() {
        val args = WhisperArgs.args(params("""{"language":"ko","format":"srt"}"""))!!
        assertEquals(listOf("-l", "ko", "-t"), args.take(3))
        assertEquals(listOf("-pp", "-osrt"), args.takeLast(2))
        assertNull(WhisperArgs.args(params("""{"language":"--help","format":"txt"}""")))
        assertNull(WhisperArgs.args(params("""{"language":"ko","format":"wts"}""")))
        assertNull(WhisperArgs.args(params("""{}""")))
        assertEquals(35, WhisperArgs.percent("whisper_print_progress_callback: progress =  35%"))
        assertNull(WhisperArgs.percent("[00:00:01.000 --> 00:00:02.000]  progress = 90%"))  // 받아쓴 말은 진행으로 읽지 않는다
    }

    /** 실행 파일과 모델이 둘 다 있을 때만 whisper를 알린다. ffmpeg가 있고 없고와는 따로다. */
    @Test
    fun announcesWhisperOnlyWithToolAndModel() {
        val tools = Files.createTempDirectory("tools").toFile()
        try {
            val win = System.getProperty("os.name").lowercase().contains("win")
            assertNull(DesktopComputeHost.findWhisper(tools))
            val dir = File(tools, "whisper").apply { mkdirs() }
            File(dir, if (win) "whisper-cli.exe" else "whisper-cli").apply { writeText("x"); setExecutable(true) }
            assertNull(DesktopComputeHost.findWhisper(tools), "모델 없음")
            File(dir, WhisperArgs.MODEL).writeText("m")
            val found = DesktopComputeHost.findWhisper(tools)!!
            assertEquals(setOf("whisper"), DesktopComputeHost(tools, ffmpeg = { null }, whisper = { found }).kinds())
        } finally {
            tools.deleteRecursively()
        }
    }

    /** 가짜 whisper-cli로 처음부터 끝까지: 받은 인자, 작업 폴더 안에서 돈 것, 진행, 결과, 남는 파일 없음. */
    @Test
    fun runsWhisperInsideTempFolderAndLeavesNothing() = runBlocking {
        if (System.getProperty("os.name").lowercase().contains("win")) return@runBlocking
        val root = Files.createTempDirectory("whisper").toFile()
        val work = File(root, "work")
        val seen = File(root, "seen")
        val exe = File(root, "whisper-cli").apply {
            writeText("#!/bin/sh\n{ echo \"\$@\"; pwd; echo \"\$TEMP\"; echo \"r=\$FFREPORT\"; } > '${seen.path}'\n" +
                "echo 'whisper_print_progress_callback: progress =  40%' >&2\necho '비밀 문장'\nprintf '안녕' > output.txt\n")
            setExecutable(true)
        }
        val model = File(root, WhisperArgs.MODEL).apply { writeText("m") }
        try {
            withServer("w1", "RIFF".toByteArray()) { base, input, uploaded ->
                val host = DesktopComputeHost(work, ffmpeg = { null }, whisper = { WhisperTool(exe, model) }, idle = { 0 })
                val progress = mutableListOf<Int>()
                val outcome = host.run(offer("w1", input, "whisper", """{"language":"ko","format":"txt"}"""), base) { progress += it }
                assertIs<JobOutcome.Done>(outcome)
                assertEquals("안녕", uploaded()!!.decodeToString())
                assertEquals(listOf(40), progress)
                val (args, cwd, temp, report) = seen.readLines()
                assertTrue(args.startsWith("-m ${model.path} -l ko -t ") && args.endsWith("-pp -otxt -of output -f input"), args)
                assertEquals(File(work, "w1").canonicalPath, File(cwd).canonicalPath)
                assertEquals(File(work, "w1").absolutePath, temp)
                assertEquals("r=", report)
                assertTrue(work.listFiles().isNullOrEmpty())
            }
        } finally {
            root.deleteRecursively()
        }
    }

    /** 앱이 죽었거나 PC가 꺼져 남은 폴더는 다시 켤 때(tidy) 지운다. 도는 작업의 폴더는 건드리지 않고, 취소·앱 종료 때도 비운다. */
    @Test
    fun wipesLeftoversAfterCrashCancelAndExit() = runBlocking {
        if (System.getProperty("os.name").lowercase().contains("win")) return@runBlocking
        val root = Files.createTempDirectory("wipe").toFile()
        val work = File(root, "work")
        val slow = File(root, "ffmpeg").apply { writeText("#!/bin/sh\nexec sleep 60\n"); setExecutable(true) }
        try {
            File(work, "dead1/deep").mkdirs()
            File(work, "dead1/deep/output.mp4").writeText("남은 결과")
            File(work, "dead1/input").writeText("남은 입력")
            val host = DesktopComputeHost(work, ffmpeg = { slow }, whisper = { null }, idle = { 0 })
            assertTrue(host.wipes)
            host.tidy()
            assertTrue(work.listFiles().isNullOrEmpty(), "비정상 종료 뒤 남은 폴더")

            withServer("c1", ByteArray(100)) { base, input, _ ->
                val job = launch(Dispatchers.IO) { host.run(offer("c1", input, "ffmpeg", """{"preset":"audio_m4a"}"""), base) {} }
                waitFor { File(work, "c1/input").length() == 100L }
                File(work, "dead2").mkdirs()
                host.tidy()
                assertEquals(listOf("c1"), work.list()!!.toList(), "도는 작업은 그대로")
                delay(300)
                job.cancelAndJoin()
                assertTrue(work.listFiles().isNullOrEmpty(), "취소")

                val last = launch(Dispatchers.IO) { host.run(offer("c1", input, "ffmpeg", """{"preset":"audio_m4a"}"""), base) {} }
                waitFor { File(work, "c1/input").length() == 100L }
                delay(300)
                host.wipeNow()
                assertTrue(!work.exists(), "앱 종료")
                last.join()
                assertTrue(work.listFiles().isNullOrEmpty())
                val after = host.run(offer("c1", input, "ffmpeg", """{"preset":"audio_m4a"}"""), base) {}
                assertEquals("shutdown", (after as JobOutcome.Failed).code)
            }
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun gameOrVideoCountsAsInUse() = runBlocking {
        var screen = false
        var gpu: Int? = 3
        fun host() = DesktopComputeHost(File("unused"), idle = { 0 }, screenBusy = { screen }, gpuPercent = { gpu })
        assertFalse(host().inUse(false))
        gpu = 60
        assertTrue(host().inUse(false), "창으로 하는 게임")
        assertFalse(host().inUse(true), "우리 작업이 도는 동안의 GPU는 게임으로 보지 않는다")
        gpu = null
        assertFalse(host().inUse(false), "GPU를 모르면 보지 않는다")
        screen = true
        assertTrue(host().inUse(false) && host().inUse(true), "전체 화면은 늘")
        assertEquals(70, DesktopComputeHost.gpuPercentOf("5\r\n70\r\n"))
        assertNull(DesktopComputeHost.gpuPercentOf("[N/A]"))
    }

    @Test
    fun fullScreenStyleSkipsDesktopMaximizedAndOverlays() {
        val popup = 0x94000000.toInt()  // WS_POPUP | WS_VISIBLE | WS_CLIPSIBLINGS
        assertTrue(WindowsNative.fullScreenStyle("UnityWndClass", popup, 0x8))
        assertTrue(WindowsNative.fullScreenStyle("Chrome_WidgetWin_1", 0x16000000, 0))
        assertFalse(WindowsNative.fullScreenStyle("Progman", popup, 0x80))
        assertFalse(WindowsNative.fullScreenStyle("WorkerW", popup, 0))
        assertFalse(WindowsNative.fullScreenStyle("Chrome_WidgetWin_1", 0x17CF0000, 0), "작업 표시줄 없는 모니터에서 최대화")
        assertFalse(WindowsNative.fullScreenStyle("CEF-OSC-WIDGET", popup, 0x08000020), "드라이버 오버레이")
    }

    private suspend fun waitFor(check: () -> Boolean) = withTimeout(10_000) { while (!check()) delay(20) }

    private fun offer(id: String, input: ByteArray, kind: String, p: String) = JobOffer(id, kind, params(p),
        "/api/compute/jobs/$id/input", input.size.toLong(), sha(input), "", "/api/compute/jobs/$id/output", "t", 60)

    /** 입력을 주고 결과를 받는 가짜 서버. block(주소, 입력, 올라온 결과). */
    private suspend fun withServer(id: String, input: ByteArray, block: suspend CoroutineScope.(String, ByteArray, () -> ByteArray?) -> Unit) {
        var uploaded: ByteArray? = null
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            createContext("/api/compute/jobs/$id/input") { ex -> ex.sendResponseHeaders(200, input.size.toLong()); ex.responseBody.use { it.write(input) } }
            createContext("/api/compute/jobs/$id/output") { ex ->
                uploaded = ex.requestBody.readBytes(); ex.sendResponseHeaders(200, 2); ex.responseBody.use { it.write("{}".toByteArray()) }
            }
            start()
        }
        try {
            coroutineScope { block("http://127.0.0.1:${server.address.port}", input) { uploaded } }
        } finally {
            server.stop(0)
        }
    }

    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }
}
