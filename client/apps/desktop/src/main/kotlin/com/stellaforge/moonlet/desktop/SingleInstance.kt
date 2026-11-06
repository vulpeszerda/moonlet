package com.stellaforge.moonlet.desktop

import java.io.File
import java.io.RandomAccessFile
import java.nio.channels.FileLock

/**
 * 이 사용자 계정에서 데스크톱 앱이 하나만 돌게 하는 파일 잠금(DV-480).
 * 잠금은 프로세스가 끝나면(업데이트로 끝날 때 포함) 운영체제가 푼다.
 */
internal object SingleInstance {
    // 쥔 잠금은 여기 둔다 — 지역 변수면 쓰레기 수집이 채널을 닫아 잠금이 풀릴 수 있다.
    private val held = mutableMapOf<String, FileLock>()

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
}
