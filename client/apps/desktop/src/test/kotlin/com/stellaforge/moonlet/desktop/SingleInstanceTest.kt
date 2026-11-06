package com.stellaforge.moonlet.desktop

import java.io.File
import java.nio.file.Files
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
}
