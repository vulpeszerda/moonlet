package com.stellaforge.moonlet.desktop

import java.io.File
import java.nio.file.Files
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** 데스크톱 앱은 하나만 켜진다(DV-480: 둘이 같은 기기 ID로 웹소켓을 서로 밀어냈다). */
class SingleInstanceTest {
    @Test
    fun secondAcquireFailsInSameProcess() {
        val lock = File(Files.createTempDirectory("moonlet-lock").toFile(), "instance.lock")
        assertTrue(SingleInstance.acquire(lock))
        assertFalse(SingleInstance.acquire(lock))
    }

    @Test
    fun otherProcessCannotAcquireWhileHeld() {
        val lock = File(Files.createTempDirectory("moonlet-lock").toFile(), "instance.lock")
        assertTrue(SingleInstance.acquire(lock))
        // 다른 JVM 프로세스(두 번째로 켠 앱)는 같은 파일을 잡지 못한다
        val java = File(System.getProperty("java.home"), "bin/java").path
        val src = File(lock.parentFile, "Probe.java").apply {
            writeText(
                """
                public class Probe { public static void main(String[] a) throws Exception {
                    var c = new java.io.RandomAccessFile(a[0], "rw").getChannel();
                    System.exit(c.tryLock() == null ? 3 : 0);
                } }
                """.trimIndent(),
            )
        }
        val p = ProcessBuilder(java, src.path, lock.path).redirectErrorStream(true).start()
        assertTrue(p.waitFor(60, TimeUnit.SECONDS))
        assertEquals(3, p.exitValue(), p.inputStream.readBytes().decodeToString())
    }

    // ---- 탐색기 우클릭 "Moonlet으로 보기"(UX-410 B4) ----

    private fun dir() = Files.createTempDirectory("moonlet-open").toFile()

    @Test
    fun bookArgOnlyTakesExistingZipOrCbz() {
        val d = dir()
        val zip = File(d, "원피스 01권.ZIP").apply { writeBytes(byteArrayOf(1)) }
        val cbz = File(d, "a.cbz").apply { writeBytes(byteArrayOf(1)) }
        val txt = File(d, "a.txt").apply { writeText("x") }
        // 인자 없음 = 지금 그대로(아무것도 안 연다)
        assertEquals(null, bookArg(emptyArray()))
        assertEquals(zip.absoluteFile, bookArg(arrayOf(zip.path)))
        assertEquals(cbz.absoluteFile, bookArg(arrayOf(cbz.path)))
        // zip이 아니거나 없는 파일·폴더는 열지 않는다(앱만 켠다)
        assertEquals(null, bookArg(arrayOf(txt.path)))
        assertEquals(null, bookArg(arrayOf(File(d, "없음.zip").path)))
        assertEquals(null, bookArg(arrayOf(d.path)))
    }

    @Test
    fun runningAppReceivesPathFromSecondLaunch() {
        val port = File(dir(), "instance.port")
        val got = LinkedBlockingQueue<String>()
        assertTrue(SingleInstance.listen(port) { got.add(it) })
        try {
            val path = "C:\\만화\\원피스 01권.zip"
            assertTrue(SingleInstance.send(port, path))
            assertEquals(path, got.poll(5, TimeUnit.SECONDS))
            // 열쇠가 틀리면(다른 프로그램) 받지 않는다
            val (p, _) = port.readText().split(" ")
            java.net.Socket("127.0.0.1", p.toInt()).use { it.getOutputStream().write("wrong\nC:\\x.zip\n".toByteArray()) }
            assertEquals(null, got.poll(500, TimeUnit.MILLISECONDS))
        } finally {
            SingleInstance.closeAll()
        }
    }

    @Test
    fun sendFailsWhenNoAppIsListening() {
        // 켜진 앱이 받을 자리가 없으면(옛 버전·파일 없음) false — 지금처럼 "이미 켜져 있어요" 안내로 간다
        assertFalse(SingleInstance.send(File(dir(), "instance.port"), "C:\\a.zip"))
        val stale = File(dir(), "instance.port").apply { writeText("1 abc") }
        assertFalse(SingleInstance.send(stale, "C:\\a.zip"))
    }

    @Test
    fun explorerMenuWritesAndRemovesBothKeys() {
        val reg = FakeReg()
        val menu = WindowsExplorerMenu("C:\\Users\\me\\AppData\\Local\\Moonlet\\Moonlet.exe", reg)
        assertFalse(menu.isOn())
        assertTrue(menu.set(true))
        assertTrue(menu.isOn())
        val zip = "HKCU\\Software\\Classes\\SystemFileAssociations\\.zip\\shell\\Moonlet"
        val cbz = "HKCU\\Software\\Classes\\SystemFileAssociations\\.cbz\\shell\\Moonlet"
        assertEquals("Moonlet으로 보기", reg.values["$zip|"])
        assertEquals("C:\\Users\\me\\AppData\\Local\\Moonlet\\Moonlet.exe", reg.values["$cbz|Icon"])
        assertEquals("\"C:\\Users\\me\\AppData\\Local\\Moonlet\\Moonlet.exe\" \"%1\"", reg.values["$zip\\command|"])
        assertTrue(menu.set(false))
        assertFalse(menu.isOn())
        assertTrue(reg.values.isEmpty(), reg.values.toString())
    }

    @Test
    fun explorerMenuRefreshRewritesOnlyWhenOnAndPathChanged() {
        val reg = FakeReg()
        // 꺼져 있으면 켜지 않는다
        assertFalse(WindowsExplorerMenu("C:\\new\\Moonlet.exe", reg).refresh())
        assertTrue(reg.values.isEmpty())
        WindowsExplorerMenu("C:\\old\\Moonlet.exe", reg).set(true)
        val now = WindowsExplorerMenu("C:\\new\\Moonlet.exe", reg)
        assertTrue(now.refresh())
        assertEquals("\"C:\\new\\Moonlet.exe\" \"%1\"", reg.values["HKCU\\Software\\Classes\\SystemFileAssociations\\.cbz\\shell\\Moonlet\\command|"])
        // 같으면 다시 쓰지 않는다
        assertFalse(now.refresh())
    }

    @Test
    fun explorerMenuRemovesHalfWrittenKeysWhenCommandFails() {
        // issue #1105: command 쓰기가 실패하면 메뉴 글·아이콘만 남은 반쪽 키를 남기지 않는다
        val reg = FakeReg(failOn = "\\command")
        assertFalse(WindowsExplorerMenu("C:\\Moonlet\\Moonlet.exe", reg).set(true))
        assertTrue(reg.values.isEmpty(), reg.values.toString())
    }

    @Test
    fun regValueSurvivesWindowsCommandLine() {
        // issue #1105: Java가 잇는 명령줄을 reg.exe(MSVC 규칙)가 다시 나눴을 때 /d 값이 한 인자로 그대로 와야 한다
        val exes = listOf(
            "C:\\Users\\me\\AppData\\Local\\Moonlet\\Moonlet.exe",
            "C:\\Program Files\\Moonlet\\Moonlet.exe",
            "C:\\사용자\\홍 길동\\Moonlet\\Moonlet.exe",
        )
        for (exe in exes) {
            val value = "\"$exe\" \"%1\""
            val args = listOf("reg", "add", "HKCU\\X\\command", "/ve", "/t", "REG_SZ", "/d", value, "/f")
            // 고치기 전(그대로 넘김): 값이 둘로 쪼개져 reg.exe가 "Invalid syntax"로 실패했다
            assertEquals(args.size + 1, parseMsvc(javaCommandLine(args)).size)
            assertEquals(args, parseMsvc(javaCommandLine(args.map(WindowsExplorerMenu::windowsArg))))
        }
        // 따옴표 없는 값·키는 바꾸지 않는다
        assertEquals("C:\\a b\\Moonlet.exe", WindowsExplorerMenu.windowsArg("C:\\a b\\Moonlet.exe"))
        // 따옴표 앞 역슬래시는 두 배로
        assertEquals(listOf("a\\\"b"), parseMsvc(javaCommandLine(listOf(WindowsExplorerMenu.windowsArg("a\\\"b")))))
    }

    /** JDK ProcessImpl(Windows)이 인자를 잇는 규칙: 공백이 있고 이미 "…"로 감싸이지 않았으면 감싼다(끝 역슬래시는 하나 더). */
    private fun javaCommandLine(args: List<String>): String = args.joinToString(" ") { a ->
        val quoted = a.length >= 2 && a.startsWith('"') && a.endsWith('"')
        if (quoted || (' ' !in a && '\t' !in a && a.isNotEmpty())) a
        else "\"" + a + (if (a.endsWith('\\')) "\\" else "") + "\""
    }

    /** Windows C 런타임(MSVC)이 명령줄을 인자로 나누는 규칙. */
    private fun parseMsvc(line: String): List<String> {
        val out = mutableListOf<String>()
        val cur = StringBuilder()
        var inQ = false
        var has = false
        var i = 0
        while (i < line.length) {
            val c = line[i]
            when {
                c == '\\' -> {
                    var n = 0
                    while (i < line.length && line[i] == '\\') { n++; i++ }
                    if (i < line.length && line[i] == '"') {
                        repeat(n / 2) { cur.append('\\') }
                        if (n % 2 == 1) { cur.append('"'); i++ }
                    } else repeat(n) { cur.append('\\') }
                    has = true
                    continue
                }
                c == '"' -> { inQ = !inQ; has = true }
                (c == ' ' || c == '\t') && !inQ -> { if (has) { out += cur.toString(); cur.clear(); has = false } }
                else -> { cur.append(c); has = true }
            }
            i++
        }
        if (has) out += cur.toString()
        return out
    }

    /** 키 아래 값들을 "키|이름"으로 든 가짜 레지스트리. 키를 지우면 그 아래도 지운다. */
    private class FakeReg(private val failOn: String? = null) : WindowsExplorerMenu.Reg {
        val values = sortedMapOf<String, String>()
        override fun query(key: String): String? = values["$key|"]
        override fun add(key: String, name: String?, value: String): Boolean {
            if (failOn != null && key.endsWith(failOn)) return false
            values["$key|${name.orEmpty()}"] = value; return true
        }
        override fun delete(key: String): Boolean { values.keys.removeAll { it.startsWith("$key|") || it.startsWith("$key\\") }; return true }
    }
}
