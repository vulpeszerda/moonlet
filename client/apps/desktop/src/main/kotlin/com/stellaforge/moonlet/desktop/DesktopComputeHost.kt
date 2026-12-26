package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.compute.ComputeHost
import com.stellaforge.moonlet.core.compute.JobOffer
import com.stellaforge.moonlet.core.compute.JobOutcome
import com.stellaforge.moonlet.core.compute.number
import com.sun.jna.platform.win32.Kernel32
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.runInterruptible
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.security.MessageDigest
import java.time.Duration
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * 범용 작업 실행기의 Windows 쪽(LEADER-1480, docs/compute-jobs.md). 아는 kind는 ffmpeg·whisper·comfy_sdxl.
 * 명령줄은 서버가 아니라 이 파일의 표([FfmpegPresets]·[WhisperArgs]·[ComfyArgs])가 만든다 — 서버는 이름과 숫자만 보낸다.
 * 도구는 설치하지 않는다: 정한 자리([toolsDir])나 PATH에 있을 때만 그 kind를 알린다.
 *
 * 작업 파일은 [workRoot] 아래 임시 폴더에만 있고 PC에 남기지 않는다(nsfw도 맡으므로 — 집주인 결정 UP-449 A, 설계 7절):
 * 끝나면(실패·취소·반납) 바로 지우고, 앱이 꺼질 때([wipeOnExit]) 지우고, 앱이 죽었으면 다시 켜질 때 [tidy]가 지운다.
 */
class DesktopComputeHost(
    private val workRoot: File,
    private val ffmpeg: () -> File? = { findTool("ffmpeg") },
    private val whisper: () -> WhisperTool? = { findWhisper() },
    private val comfy: () -> ComfyTool? = { findComfy() },
    private val idle: () -> Long? = { if (WindowsNative.available) WindowsNative.idleMs() else null },
    /** 전체 화면 앱이 떠 있거나 영상이 화면을 켜 두게 했는가. 못 알아내면 true — 모르면 맡지 않는다. */
    private val screenBusy: () -> Boolean = { runCatching { WindowsNative.fullScreen() || WindowsNative.displayRequired() }.getOrDefault(true) },
    /** GPU 사용률 %(쉬는 속도면 0). 알 수 없으면(NVIDIA가 아님) null — 그때는 보지 않는다. */
    private val gpuPercent: () -> Int? = { nvidiaGpuPercent() },
    private val http: HttpClient = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build(),
) : ComputeHost {
    override val hostName: String = runCatching { java.net.InetAddress.getLocalHost().hostName }.getOrDefault("PC")

    private val lock = Any()
    private var active: File? = null
    private var exiting = false
    @Volatile private var process: Process? = null
    private val gpuLock = Any()
    private var gpuAt = 0L
    private var gpuLast: Int? = null

    override val wipes: Boolean = true

    override fun kinds(): Set<String> = setOfNotNull("ffmpeg".takeIf { ffmpeg() != null }, "whisper".takeIf { whisper() != null },
        "comfy_sdxl".takeIf { comfy() != null })

    override fun idleMs(): Long? = idle()

    /** 게임패드로 하는 게임·보고 있는 영상은 키보드·마우스 입력이 없다. GPU는 우리 작업이 안 돌 때만 본다(그 작업이 쓰는 것과 못 가림). */
    override suspend fun inUse(working: Boolean): Boolean = withContext(Dispatchers.IO) {
        screenBusy() || (!working && (gpu() ?: 0) >= GPU_BUSY)
    }

    /** nvidia-smi를 1초마다 띄우지 않게 [GPU_EVERY_MS] 동안은 앞 값을 쓴다. */
    private fun gpu(): Int? = synchronized(gpuLock) {
        val now = System.nanoTime() / 1_000_000
        if (gpuAt == 0L || now - gpuAt >= GPU_EVERY_MS) {
            gpuLast = gpuPercent()
            gpuAt = now
        }
        gpuLast
    }

    override fun tidy() {
        synchronized(lock) { workRoot.listFiles()?.forEach { if (it != active) it.deleteRecursively() } }
    }

    /** 앱이 꺼질 때(창 닫기·업데이트·로그오프) 도는 도구를 끝내고 임시 폴더를 비운다. 강제 종료·정전은 다음에 켤 때 [tidy]가. */
    fun wipeOnExit() {
        Runtime.getRuntime().addShutdownHook(Thread(::wipeNow, "moonlet-compute-wipe"))
    }

    internal fun wipeNow() {
        synchronized(lock) { exiting = true }
        process?.let(::kill)
        workRoot.deleteRecursively()
    }

    override fun keepAwake(on: Boolean) {
        if (!WindowsNative.available) return
        // ES_CONTINUOUS | ES_SYSTEM_REQUIRED — 작업 중에는 절전에 들지 않고, 끝나면 원래대로(화면 끄기는 막지 않는다)
        runCatching { Kernel32.INSTANCE.SetThreadExecutionState(if (on) ES_CONTINUOUS or ES_SYSTEM_REQUIRED else ES_CONTINUOUS) }
    }

    /** 도구 하나를 부르는 법. 입력·결과는 작업 폴더 안의 이름(상대 경로)이라 도구가 찍는 글에도 사용자 폴더 이름이 없다. */
    private class Step(
        val command: List<String>, val output: String, val progress: ProgressReader,
        /** 있으면 도구가 스스로 끝나지 않는 서버다(ComfyUI): 이 일을 마치면 도구를 끝낸다. */
        val session: (suspend (dir: File, alive: () -> Boolean) -> Unit)? = null,
        /** 도구를 켜기 전에 작업 폴더 안에 만들 폴더. */
        val folders: List<String> = emptyList(),
    )

    private fun plan(offer: JobOffer): Pair<Step?, JobOutcome.Failed?> = when (offer.kind) {
        "ffmpeg" -> {
            val tool = ffmpeg()
            val args = FfmpegPresets.args(offer.params)
            when {
                tool == null -> null to JobOutcome.Failed("tool_missing", "ffmpeg를 찾지 못했어요")
                args == null -> null to JobOutcome.Failed("bad_params", "모르는 preset")
                else -> {
                    val out = "output.${FfmpegPresets.ext(offer.params)}"
                    Step(listOf(tool.absolutePath, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", "-i", INPUT) + args + out,
                        out, FfmpegProgress()) to null
                }
            }
        }
        "whisper" -> {
            val tool = whisper()
            val args = WhisperArgs.args(offer.params)
            when {
                tool == null -> null to JobOutcome.Failed("tool_missing", "whisper를 찾지 못했어요")
                args == null -> null to JobOutcome.Failed("bad_params", "모르는 whisper 값")
                else -> Step(listOf(tool.exe.absolutePath, "-m", tool.model.absolutePath) + args + listOf("-of", "output", "-f", INPUT),
                    "output.${WhisperArgs.ext(offer.params)}", WhisperProgress) to null
            }
        }
        "comfy_sdxl" -> {
            val tool = comfy()
            val spec = ComfyArgs.spec(offer.params)
            when {
                tool == null -> null to JobOutcome.Failed("tool_missing", "ComfyUI를 찾지 못했어요")
                spec == null -> null to JobOutcome.Failed("bad_params", "모르는 그림 값")
                else -> {
                    val port = java.net.ServerSocket(0, 1, java.net.InetAddress.getLoopbackAddress()).use { it.localPort }
                    val session = ComfySession(spec, port, http)
                    Step(listOf(tool.python.absolutePath, "-s", tool.main.absolutePath) + ComfyArgs.args(port), "output.zip", session,
                        { dir, alive -> session.draw(dir, File(dir, INPUT), File(dir, "output.zip"), alive) }, ComfyArgs.folders) to null
                }
            }
        }
        else -> null to JobOutcome.Failed("unknown_kind", "모르는 작업 종류")
    }

    override suspend fun run(offer: JobOffer, baseUrl: String, onProgress: (Int) -> Unit): JobOutcome {
        val (step, refused) = plan(offer)
        if (step == null) return refused!!
        val dir = File(workRoot, offer.id.filter { it.isLetterOrDigit() }.take(32).ifEmpty { "job" })
        synchronized(lock) {
            if (exiting) return JobOutcome.Failed("shutdown", "앱이 꺼지는 중")
            active = dir
            dir.deleteRecursively()
            dir.mkdirs()
        }
        try {
            val got = download(baseUrl + offer.inputUrl, offer.token, File(dir, INPUT))
            if (got != offer.inputSha256) return JobOutcome.Failed("bad_input", "받은 입력이 서버가 알린 것과 달라요")
            val output = File(dir, step.output)
            step.folders.forEach { File(dir, it).mkdirs() }
            val code = runTool(step, dir, onProgress)
            if (code != 0 || !output.isFile) return JobOutcome.Failed("tool_failed", "${offer.kind} 종료 코드 $code")
            val sha = upload(baseUrl + offer.outputUrl, offer.token, output)
            return JobOutcome.Done(output.length(), sha)
        } finally {
            dir.deleteRecursively()
            synchronized(lock) { active = null }  // 잠겨서 못 지운 것이 있으면 1초 뒤 tidy가 다시 지운다
        }
    }

    private suspend fun download(url: String, token: String, dest: File): String = withContext(Dispatchers.IO) {
        val request = HttpRequest.newBuilder(URI(url)).header("X-Job-Token", token).timeout(Duration.ofMinutes(30)).GET().build()
        val response = runInterruptible { http.send(request, HttpResponse.BodyHandlers.ofFile(dest.toPath())) }
        check(response.statusCode() == 200) { "입력 받기 실패 ${response.statusCode()}" }
        sha256(dest)
    }

    private suspend fun upload(url: String, token: String, file: File): String = withContext(Dispatchers.IO) {
        val request = HttpRequest.newBuilder(URI(url)).header("X-Job-Token", token).timeout(Duration.ofMinutes(30))
            .PUT(HttpRequest.BodyPublishers.ofFile(file.toPath())).build()
        val response = runInterruptible { http.send(request, HttpResponse.BodyHandlers.ofString()) }
        check(response.statusCode() == 200) { "결과 올리기 실패 ${response.statusCode()}" }
        sha256(file)
    }

    /** 도구를 작업 폴더에서 돌린다. 취소되면 프로세스를 끝낸다. 도구가 찍는 글(받아쓴 문장 포함)은 진행 %만 읽고 버린다. */
    private suspend fun runTool(step: Step, dir: File, onProgress: (Int) -> Unit): Int = withContext(Dispatchers.IO) {
        val builder = ProcessBuilder(step.command).directory(dir)
        builder.environment().apply {
            remove("FFREPORT")  // 켜져 있으면 ffmpeg가 파일 이름이 든 로그를 남긴다
            for (key in listOf("TEMP", "TMP", "TMPDIR")) put(key, dir.absolutePath)  // 도구의 임시 파일도 이 폴더에
        }
        val process = synchronized(lock) {
            if (exiting) return@withContext -1
            builder.start().also { this@DesktopComputeHost.process = it }
        }
        // 앱이 강제로 꺼지면 도구도 같이 끝나게 — 안 그러면 도구가 파일을 쥐고 있어 다시 켠 앱이 못 지운다
        runCatching { if (WindowsNative.available) WindowsNative.dieWithApp(process.pid()) }
        try {
            coroutineScope {
                // 취소되면 프로세스를 바로 끝낸다 — 파이프가 닫혀 아래 읽기가 풀린다
                val killer = launch { try { awaitCancellation() } finally { process.destroyForcibly() } }
                val report = { line: String -> step.progress.percent(line)?.let { onProgress(it.coerceIn(0, 99)) } }
                val err = Thread { runCatching { process.errorStream.bufferedReader().forEachLine { report(it) } } }
                    .apply { isDaemon = true; start() }
                step.session?.let { session ->
                    Thread { runCatching { process.inputStream.bufferedReader().forEachLine { report(it) } } }.apply { isDaemon = true; start() }
                    session(dir) { process.isAlive }
                    killer.cancel()  // 서버를 끝낸다 — GPU 메모리도 비워진다
                    return@coroutineScope 0
                }
                process.inputStream.bufferedReader().forEachLine { report(it) }
                process.waitFor(10, TimeUnit.MINUTES)
                err.join(1000)
                killer.cancel()
                ensureActive()
                process.exitValue()
            }
        } finally {
            kill(process)
            this@DesktopComputeHost.process = null
        }
    }

    /** 끝날 때까지 기다린다 — Windows는 프로세스가 쥔 파일을 못 지운다. */
    private fun kill(process: Process) {
        if (process.isAlive) process.destroyForcibly().waitFor(5, TimeUnit.SECONDS)
    }

    companion object {
        private const val INPUT = "input"
        private const val ES_CONTINUOUS = 0x80000000.toInt()
        private const val ES_SYSTEM_REQUIRED = 0x00000001
        /** GPU를 이만큼 쓰고 있으면 게임·영상 편집 등으로 본다(바탕 화면만 떠 있으면 몇 %). */
        internal const val GPU_BUSY = 20
        private const val GPU_EVERY_MS = 10_000L

        private val windows = System.getProperty("os.name").orEmpty().lowercase().contains("win")

        /** 우리가 깔아 두는 도구 자리. 앱 폴더 옆이 아닌 까닭: 앱 업데이트가 앱 폴더를 통째로 비운다(DV-22234). */
        fun toolsDir(): File? = System.getenv("LOCALAPPDATA")?.let { File(it, "MoonletTools") }

        fun findTool(name: String, folder: File? = toolsDir()): File? {
            val file = if (windows) "$name.exe" else name
            val onPath = System.getenv("PATH").orEmpty().split(File.pathSeparatorChar).map { File(it, file) }
            return (listOfNotNull(folder?.resolve(file)) + onPath).firstOrNull { it.isFile && it.canExecute() }
        }

        /** whisper.cpp는 실행 파일과 모델이 `whisper/` 폴더에 같이 있을 때만. 하나라도 없으면 null. */
        fun findWhisper(folder: File? = toolsDir()): WhisperTool? {
            val dir = folder?.resolve("whisper") ?: return null
            val exe = dir.resolve(if (windows) "whisper-cli.exe" else "whisper-cli").takeIf { it.isFile && it.canExecute() } ?: return null
            val model = dir.resolve(WhisperArgs.MODEL).takeIf { it.isFile } ?: return null
            return WhisperTool(exe, model)
        }

        /**
         * ComfyUI 포터블(파이썬 포함)과 SDXL 모델이 `comfy/`에 같이 있을 때만. 커서 다른 드라이브에 두고 `comfy`를 그 폴더로 잇는
         * 정션으로 만들어도 된다(docs/compute-jobs.md 8절).
         */
        fun findComfy(folder: File? = toolsDir()): ComfyTool? {
            val dir = folder?.resolve("comfy") ?: return null
            val python = dir.resolve(if (windows) "python_embeded/python.exe" else "python_embeded/python").takeIf { it.isFile && it.canExecute() } ?: return null
            val main = dir.resolve("ComfyUI/main.py").takeIf { it.isFile } ?: return null
            if (!dir.resolve("ComfyUI/models/checkpoints/${ComfyArgs.MODEL}").isFile) return null
            return ComfyTool(python, main)
        }

        /** 성능 단계(P0이 가장 빠름)가 이 숫자부터면 GPU가 쉬는 속도다. 게임을 하면 드라이버가 더 빠른 단계로 올린다. */
        private const val RESTING_PSTATE = 8

        /** NVIDIA 드라이버에 딸린 nvidia-smi로 GPU 사용률을 본다. 없거나 3초 안에 답이 없으면 null. */
        internal fun nvidiaGpuPercent(): Int? = runCatching {
            val exe = File(System.getenv("SystemRoot") ?: return null, "System32/nvidia-smi.exe").takeIf { it.isFile } ?: return null
            val p = ProcessBuilder(exe.path, "--query-gpu=utilization.gpu,pstate","--format=csv,noheader,nounits").redirectErrorStream(true).start()
            if (!p.waitFor(3, TimeUnit.SECONDS)) { p.destroyForcibly(); return null }
            gpuPercentOf(p.inputStream.bufferedReader().readText())
        }.getOrNull()

        /**
         * 줄마다 GPU 하나(`25, P8`) — 가장 바쁜 것. 사용률은 "지금 속도에서 바쁜 시간의 비율"이라, 쉬는 속도에서는 화면을 조금만 그려도
         * 20%를 넘는다(#1172: P8·210MHz에서 14~25%). 그래서 쉬는 단계면 0으로 본다. 단계를 모르면 사용률 그대로.
         */
        internal fun gpuPercentOf(text: String): Int? = text.lines().mapNotNull { line ->
            val cells = line.split(',').map { it.trim() }
            val percent = cells[0].toIntOrNull() ?: return@mapNotNull null
            val pstate = cells.getOrNull(1)?.removePrefix("P")?.toIntOrNull()
            if (pstate != null && pstate >= RESTING_PSTATE) 0 else percent
        }.maxOrNull()

        fun sha256(file: File): String {
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().use { input ->
                val buffer = ByteArray(1 shl 20)
                while (true) {
                    val n = input.read(buffer)
                    if (n < 0) break
                    digest.update(buffer, 0, n)
                }
            }
            return digest.digest().joinToString("") { "%02x".format(it) }
        }
    }
}

class WhisperTool(val exe: File, val model: File)

class ComfyTool(val python: File, val main: File)

/** 도구가 찍는 줄에서 진행 %를 읽는다(아니면 null). */
internal fun interface ProgressReader {
    fun percent(line: String): Int?
}

/** ffmpeg: stderr의 Duration(전체 길이)과 `-progress`의 out_time_us(지금 자리)로. 두 줄은 다른 스레드에서 온다. */
private class FfmpegProgress : ProgressReader {
    private val totalUs = AtomicLong(0)
    override fun percent(line: String): Int? {
        if (totalUs.get() == 0L) FfmpegPresets.durationUs(line)?.let { totalUs.set(it) }
        val us = line.removePrefix("out_time_us=").takeIf { it != line }?.toLongOrNull() ?: return null
        val total = totalUs.get()
        return if (total > 0) (us * 100 / total).toInt() else null
    }
}

/** whisper-cli `-pp`: `whisper_print_progress_callback: progress =  35%`. */
private val WhisperProgress = ProgressReader { WhisperArgs.percent(it) }

/** 서버 compute.WHISPER_LANGUAGES·WHISPER_FORMATS와 같은 값. 모르는 값이면 null — 돌리지 않는다. */
object WhisperArgs {
    const val MODEL = "ggml-small.bin"
    private val languages = setOf("ko", "en", "ja", "auto")
    private val formats = setOf("txt", "srt")
    private val progress = Regex("""progress =\s*(\d{1,3})%""")

    private fun value(params: JsonObject, key: String): String? = params[key]?.jsonPrimitive?.contentOrNull

    fun args(params: JsonObject): List<String>? {
        val language = value(params, "language").takeIf { it in languages } ?: return null
        val format = value(params, "format").takeIf { it in formats } ?: return null
        val threads = (Runtime.getRuntime().availableProcessors() / 2).coerceIn(4, 8)
        return listOf("-l", language, "-t", "$threads", "-pp", "-o$format")
    }

    fun ext(params: JsonObject): String = value(params, "format").takeIf { it in formats } ?: "txt"

    fun percent(line: String): Int? = if ("print_progress_callback" in line) progress.find(line)?.groupValues?.get(1)?.toIntOrNull() else null
}

/** 서버 compute.FFMPEG_PRESETS와 같은 이름. 서버가 모르는 이름을 보내면 null — 돌리지 않는다. */
object FfmpegPresets {
    private val fixed = mapOf(
        "audio_wav16k" to (listOf("-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le") to "wav"),
        "audio_m4a" to (listOf("-vn", "-c:a", "aac", "-b:a", "128k") to "m4a"),
        "video_720p" to (listOf("-vf", "scale=-2:720", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "128k") to "mp4"),
    )

    private fun preset(params: JsonObject): String? = params["preset"]?.jsonPrimitive?.contentOrNull

    fun args(params: JsonObject): List<String>? = when (val name = preset(params)) {
        "thumb_jpg" -> {
            val at = params.number("at") ?: 0.0
            if (at < 0 || at > 86_400) null else listOf("-ss", "%.3f".format(java.util.Locale.ROOT, at), "-frames:v", "1", "-q:v", "3")
        }
        else -> fixed[name]?.first
    }

    fun ext(params: JsonObject): String = if (preset(params) == "thumb_jpg") "jpg" else fixed[preset(params)]?.second ?: "bin"

    /** ffmpeg stderr의 `Duration: 00:01:02.50` → 마이크로초. */
    fun durationUs(line: String): Long? {
        val m = Regex("""Duration: (\d+):(\d{2}):(\d{2})\.(\d{2})""").find(line) ?: return null
        val (h, mi, s, cs) = m.destructured
        return ((h.toLong() * 3600 + mi.toLong() * 60 + s.toLong()) * 100 + cs.toLong()) * 10_000
    }
}
