package com.stellaforge.moonlet.desktop

import java.util.Base64
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 실제 PowerShell은 Windows에만 있어, 같은 실행기를 sh로 시험한다(제한 시간·출력 상한·종료 코드·입력 닫기). */
class ShellRunnerTest {
    private fun sh(script: String, timeoutMs: Long = 10_000, maxChars: Int = 1000) =
        ShellRunner.run(listOf("/bin/sh", "-c", script), timeoutMs, maxChars)

    @Test
    fun exitCodeAndBothStreams() {
        val r = sh("echo 안녕; echo 오류 >&2; exit 3")
        assertEquals(3, r.exitCode)
        assertEquals("안녕\n", r.stdout)
        assertEquals("오류\n", r.stderr)
        assertFalse(r.timedOut)
        assertFalse(r.truncated)
    }

    @Test
    fun stdinIsClosedSoReadDoesNotHang() {
        val r = sh("read line; echo \"got:\$line\"", timeoutMs = 5000)
        assertFalse(r.timedOut)
        assertEquals("got:\n", r.stdout)
    }

    @Test
    fun timeoutKillsChildrenToo() {
        val started = System.currentTimeMillis()
        val r = sh("echo 시작; sleep 30 & sleep 30; echo 끝", timeoutMs = 500)
        assertTrue(r.timedOut)
        assertNull(r.exitCode)
        assertEquals("시작\n", r.stdout)
        assertTrue(System.currentTimeMillis() - started < 10_000)
    }

    @Test
    fun outputIsCappedButProcessFinishes() {
        val r = sh("yes 가나다 | head -n 100000", maxChars = 50)
        assertEquals(0, r.exitCode)
        assertEquals(50, r.stdout.length)
        assertTrue(r.truncated)
    }

    @Test
    fun powershellCommandIsEncodedWithUtf8Output() {
        val args = ShellRunner.powershellArgs("Get-Date; \"따옴표 'x'\"")
        assertEquals(listOf("powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"), args.dropLast(1))
        val script = String(Base64.getDecoder().decode(args.last()), Charsets.UTF_16LE)
        assertTrue(script.startsWith("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8"))
        assertTrue(script.endsWith("\nGet-Date; \"따옴표 'x'\""))
    }
}
