package com.stellaforge.moonlet.desktop

import java.io.File
import java.io.RandomAccessFile
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.channels.FileLock
import java.security.SecureRandom

/**
 * 이 사용자 계정에서 데스크톱 앱이 하나만 돌게 하는 파일 잠금(DV-480).
 * 잠금은 프로세스가 끝나면(업데이트로 끝날 때 포함) 운영체제가 푼다.
 *
 * 켜진 앱에 파일 경로 넘기기(탐색기 우클릭 "Moonlet으로 보기", UX-410 B4): 켜진 앱이 이 PC 안(127.0.0.1)에서만 받는 자리를 열고
 * 그 포트와 한 번 쓰는 열쇠를 [listen]의 파일에 적는다. 두 번째 실행은 [send]로 열쇠와 경로 한 줄을 보내고 끝난다.
 */
internal object SingleInstance {
    // 쥔 잠금은 여기 둔다 — 지역 변수면 쓰레기 수집이 채널을 닫아 잠금이 풀릴 수 있다.
    private val held = mutableMapOf<String, FileLock>()
    private val servers = mutableListOf<ServerSocket>()

    /** 잡았으면 true(프로세스가 끝날 때까지 쥐고 있는다), 다른 실행이 쥐고 있으면 false. */
    fun acquire(file: File): Boolean {
        file.parentFile?.mkdirs()
        val channel = RandomAccessFile(file, "rw").channel
        // 같은 프로세스가 또 잡으면 OverlappingFileLockException — 그것도 "이미 켜져 있음"이다
        val lock = runCatching { channel.tryLock() }.getOrNull()
        if (lock == null) {
            channel.close()
            return false
        }
        held[file.absolutePath] = lock
        return true
    }

    /** 켜진 앱: 넘겨받을 자리를 열고 [file]에 "포트 열쇠"를 적는다. 받은 경로마다 [onPath](받는 스레드에서). 못 열면 false. */
    fun listen(file: File, onPath: (String) -> Unit): Boolean = runCatching {
        val server = ServerSocket(0, 8, InetAddress.getLoopbackAddress())
        servers += server
        val key = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
        file.parentFile?.mkdirs()
        file.writeText("${server.localPort} $key")
        Thread({
            while (!server.isClosed) {
                val s = runCatching { server.accept() }.getOrNull() ?: continue
                runCatching {
                    s.use { c ->
                        c.soTimeout = 2000
                        val lines = c.getInputStream().bufferedReader(Charsets.UTF_8).readText().lines()
                        if (lines.getOrNull(0) == key) lines.getOrNull(1)?.takeIf { it.isNotBlank() }?.let(onPath)
                    }
                }
            }
        }, "moonlet-single-instance").apply { isDaemon = true }.start()
        true
    }.getOrDefault(false)

    /** 두 번째 실행: 켜진 앱에 [path]를 넘긴다. 받을 자리가 없거나 못 보내면 false. */
    fun send(file: File, path: String): Boolean = runCatching {
        val (port, key) = file.readText().trim().split(" ").let { it[0].toInt() to it[1] }
        Socket().use { s ->
            s.connect(InetSocketAddress(InetAddress.getLoopbackAddress(), port), 2000)
            s.getOutputStream().write("$key\n$path\n".toByteArray(Charsets.UTF_8))
            s.getOutputStream().flush()
        }
        true
    }.getOrDefault(false)

    /** 시험용: 연 자리를 모두 닫는다. */
    internal fun closeAll() { servers.forEach { runCatching { it.close() } }; servers.clear() }
}

/** 실행 인자 중 열 zip·cbz(UX-410 B4). 그 밖(인자 없음·다른 파일·없는 파일)이면 null — 지금처럼 앱만 켠다. */
internal fun bookArg(args: Array<String>): File? =
    args.firstOrNull()?.let(::File)?.takeIf { it.isFile && it.extension.lowercase() in setOf("zip", "cbz") }?.absoluteFile
