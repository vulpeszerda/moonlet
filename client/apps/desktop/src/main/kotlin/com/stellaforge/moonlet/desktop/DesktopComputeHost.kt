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
 * 범용 작업 실행기의 Windows 쪽(LEADER-1480, docs/compute-jobs.md). 지금 아는 kind는 ffmpeg 하나.
 * 명령줄은 서버가 아니라 이 파일의 [FfmpegPresets]가 만든다 — 서버는 preset 이름과 숫자만 보낸다.
 * ffmpeg는 설치하지 않는다: PATH나 앱 폴더 옆에 있을 때만 "ffmpeg"를 알린다(설치는 집주인 결정, 설계 10절).
 */
class DesktopComputeHost(
    private val workRoot: File,
    private val ffmpeg: () -> File? = ::findFfmpeg,
    private val idle: () -> Long? = { if (WindowsNative.available) WindowsNative.idleMs() else null },
    private val http: HttpClient = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build(),
) : ComputeHost {
    override val hostName: String = runCatching { java.net.InetAddress.getLocalHost().hostName }.getOrDefault("PC")

    override fun kinds(): Set<String> = if (ffmpeg() != null) setOf("ffmpeg") else emptySet()

    override fun idleMs(): Long? = idle()

    override fun keepAwake(on: Boolean) {
        if (!WindowsNative.available) return
        // ES_CONTINUOUS | ES_SYSTEM_REQUIRED — 작업 중에는 절전에 들지 않고, 끝나면 원래대로(화면 끄기는 막지 않는다)
        runCatching { Kernel32.INSTANCE.SetThreadExecutionState(if (on) ES_CONTINUOUS or ES_SYSTEM_REQUIRED else ES_CONTINUOUS) }
    }

    override suspend fun run(offer: JobOffer, baseUrl: String, onProgress: (Int) -> Unit): JobOutcome {
        if (offer.kind != "ffmpeg") return JobOutcome.Failed("unknown_kind", "모르는 작업 종류")
        val tool = ffmpeg() ?: return JobOutcome.Failed("tool_missing", "ffmpeg를 찾지 못했어요")
        val args = FfmpegPresets.args(offer.params) ?: return JobOutcome.Failed("bad_params", "모르는 preset")
        // 작업마다 새 임시 폴더 — 끝나면(실패·취소여도) 통째로 지운다(nsfw 결정과 상관없이 PC에 남기지 않는다, 설계 7절)
        val dir = File(workRoot, offer.id.filter { it.isLetterOrDigit() }.take(32)).apply { deleteRecursively(); mkdirs() }
        try {
            val input = File(dir, "input")
            val got = download(baseUrl + offer.inputUrl, offer.token, input)
            if (got != offer.inputSha256) return JobOutcome.Failed("bad_input", "받은 입력이 서버가 알린 것과 달라요")
            val output = File(dir, "output.${FfmpegPresets.ext(offer.params)}")
            val code = runFfmpeg(listOf(tool.path, "-hide_banner", "-nostdin", "-y", "-i", input.path) + args + output.path, onProgress)
            if (code != 0 || !output.isFile) return JobOutcome.Failed("tool_failed", "ffmpeg 종료 코드 $code")
            val sha = upload(baseUrl + offer.outputUrl, offer.token, output)
            return JobOutcome.Done(output.length(), sha)
        } finally {
            dir.deleteRecursively()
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

    /** ffmpeg를 돌린다. 취소되면 프로세스를 끝낸다. 진행은 stderr의 Duration과 `-progress`의 out_time_us로. */
    private suspend fun runFfmpeg(command: List<String>, onProgress: (Int) -> Unit): Int = withContext(Dispatchers.IO) {
        val process = ProcessBuilder(command.take(4) + listOf("-progress", "pipe:1", "-nostats") + command.drop(4))
            .redirectErrorStream(false).start()
        try {
            coroutineScope {
                // 취소되면 프로세스를 바로 끝낸다 — 파이프가 닫혀 아래 읽기가 풀린다
                val killer = launch { try { awaitCancellation() } finally { process.destroyForcibly() } }
                val totalUs = AtomicLong(0)
                val err = Thread {
                    runCatching {
                        process.errorStream.bufferedReader().forEachLine { line ->
                            if (totalUs.get() == 0L) FfmpegPresets.durationUs(line)?.let { totalUs.set(it) }
                        }
                    }
                }.apply { isDaemon = true; start() }
                process.inputStream.bufferedReader().forEachLine { line ->
                    val us = line.removePrefix("out_time_us=").takeIf { it != line }?.toLongOrNull()
                    val total = totalUs.get()
                    if (us != null && total > 0) onProgress((us * 100 / total).toInt().coerceIn(0, 99))
                }
                process.waitFor(10, TimeUnit.MINUTES)
                err.join(1000)
                killer.cancel()
                ensureActive()
                process.exitValue()
            }
        } finally {
            if (process.isAlive) process.destroyForcibly()
        }
    }

    companion object {
        private const val ES_CONTINUOUS = 0x80000000.toInt()
        private const val ES_SYSTEM_REQUIRED = 0x00000001

        fun findFfmpeg(): File? {
            val name = if (System.getProperty("os.name").orEmpty().lowercase().contains("win")) "ffmpeg.exe" else "ffmpeg"
            val beside = System.getProperty("jpackage.app-path")?.let { File(it).parentFile?.resolve("tools")?.resolve(name) }
            val onPath = System.getenv("PATH").orEmpty().split(File.pathSeparatorChar).map { File(it, name) }
            return (listOfNotNull(beside) + onPath).firstOrNull { it.isFile && it.canExecute() }
        }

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
