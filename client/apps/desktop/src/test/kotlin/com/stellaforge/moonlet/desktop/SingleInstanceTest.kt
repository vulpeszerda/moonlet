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

    /** 키 아래 값들을 "키|이름"으로 든 가짜 레지스트리. 키를 지우면 그 아래도 지운다. */
    private class FakeReg : WindowsExplorerMenu.Reg {
        val values = sortedMapOf<String, String>()
        override fun query(key: String): String? = values["$key|"]
        override fun add(key: String, name: String?, value: String): Boolean { values["$key|${name.orEmpty()}"] = value; return true }
        override fun delete(key: String): Boolean { values.keys.removeAll { it.startsWith("$key|") || it.startsWith("$key\\") }; return true }
    }
}
