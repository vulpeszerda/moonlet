package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.remote.RemoteShellResult
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.nio.charset.Charset
import java.util.Base64
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** 원격 조종 powershell 명령(사람 결정 UP-94): 명령 하나를 돌려 종료 코드·출력을 받는다. 제한 시간이 지나면 자식까지 끝낸다. */
object ShellRunner {
    /**
     * PowerShell 5.1 명령 줄. 명령은 -EncodedCommand(UTF-16LE base64)로 넘긴다 — 따옴표·특수 문자를 Windows 인자 규칙으로 다시 감싸지 않아도 된다.
     * 한글 Windows 기본 출력 인코딩(CP949) 대신 UTF-8로 내보내게 앞에 한 줄을 붙인다.
     */
    fun powershellArgs(command: String): List<String> {
        val script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; \$ProgressPreference = 'SilentlyContinue'\n$command"
        val encoded = Base64.getEncoder().encodeToString(script.toByteArray(Charsets.UTF_16LE))
        return listOf("powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded)
    }

    /** [args]를 사용자 홈에서 돌린다. 표준 입력은 바로 닫는다(입력을 기다리며 멈추지 않게). 출력은 각각 앞 [maxChars]자만 남기고 나머지는 읽어 버린다. */
    fun run(args: List<String>, timeoutMs: Long, maxChars: Int, charset: Charset = Charsets.UTF_8): RemoteShellResult {
        val process = ProcessBuilder(args).directory(File(System.getProperty("user.home"))).start()
        process.outputStream.close()
        val stdout = Capture(process.inputStream, maxChars, charset)
        val stderr = Capture(process.errorStream, maxChars, charset)
        val finished = process.waitFor(timeoutMs, TimeUnit.MILLISECONDS)
        if (!finished) {
            process.descendants().forEach { it.destroyForcibly() }
            process.destroyForcibly()
            process.waitFor(5, TimeUnit.SECONDS)
        }
        // 손자 프로세스가 출력 통로를 잡고 있으면 끝까지 기다리지 않는다.
        stdout.join(2000)
        stderr.join(2000)
        return RemoteShellResult(
            exitCode = if (finished) process.exitValue() else null,
            stdout = stdout.text(),
            stderr = stderr.text(),
            timedOut = !finished,
            truncated = stdout.truncated || stderr.truncated,
        )
    }

    private class Capture(input: InputStream, private val maxChars: Int, private val charset: Charset) {
        // UTF-8 한글은 3바이트라 글자 상한의 4배 바이트까지 모아 두고 글자로 자른다.
        private val limit = maxChars.toLong() * 4
        private val bytes = ByteArrayOutputStream()
        @Volatile var truncated = false
            private set
        private val reader = thread(isDaemon = true, name = "moonlet-rc-shell") {
            val buffer = ByteArray(8192)
            runCatching {
                input.use {
                    while (true) {
                        val n = it.read(buffer)
                        if (n < 0) break
                        val room = (limit - bytes.size()).coerceAtLeast(0).toInt()
                        synchronized(bytes) { bytes.write(buffer, 0, minOf(n, room)) }
                        if (n > room) truncated = true
                    }
                }
            }
        }

        fun join(ms: Long) = reader.join(ms)

        fun text(): String {
            val all = synchronized(bytes) { bytes.toByteArray() }.toString(charset)
            if (all.length <= maxChars) return all
            truncated = true
            return all.take(maxChars)
        }
    }
}
