package com.stellaforge.moonlet.core.messaging

import com.russhwolf.settings.Settings
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.io.buffered
import kotlinx.io.files.Path
import kotlinx.io.files.SystemFileSystem
import kotlinx.io.readString
import kotlinx.io.writeString

/** 링버퍼 내용을 프로세스가 죽어도 남도록 저장하는 곳. */
interface DedupStore {
    fun load(): List<String>
    fun save(idsOldestFirst: List<String>)
}

/**
 * 파일 저장소(Android·iOS·Desktop). 한 줄에 ID 하나, 오래된 것부터.
 * 임시 파일에 쓴 뒤 원자적으로 바꿔치기해서 쓰는 도중 죽어도 파일이 깨지지 않는다.
 */
class FileDedupStore(path: String) : DedupStore {
    private val path = Path(path)
    private val tmp = Path("$path.tmp")

    override fun load(): List<String> {
        if (!SystemFileSystem.exists(path)) return emptyList()
        return runCatching {
            SystemFileSystem.source(path).buffered().use { it.readString() }.lineSequence().filter { it.isNotBlank() }.toList()
        }.getOrDefault(emptyList())
    }

    override fun save(idsOldestFirst: List<String>) {
        path.parent?.let { SystemFileSystem.createDirectories(it) }
        SystemFileSystem.sink(tmp).buffered().use { it.writeString(idsOldestFirst.joinToString("\n")) }
        SystemFileSystem.atomicMove(tmp, path)
    }
}

/** 브라우저처럼 파일 시스템이 없는 곳(localStorage 등)용. */
class SettingsDedupStore(private val settings: Settings = Settings(), private val key: String = "moonlet.dedup") : DedupStore {
    override fun load(): List<String> = settings.getStringOrNull(key)?.split('\n')?.filter { it.isNotBlank() } ?: emptyList()

    override fun save(idsOldestFirst: List<String>) = settings.putString(key, idsOldestFirst.joinToString("\n"))
}

/** 웹소켓과 FCM 양쪽에서 같은 메시지가 와도 한 번만 처리되게 한다. */
class MessageDeduplicator(private val store: DedupStore, private val capacity: Int = DEFAULT_CAPACITY) {
    private val mutex = Mutex()
    private var ring: RingBuffer? = null

    /** 처음 보는 ID면 기록(디스크까지)하고 true, 이미 본 ID면 false. */
    suspend fun markIfNew(id: String): Boolean = mutex.withLock {
        val ring = ring ?: RingBuffer.of(capacity, store.load()).also { ring = it }
        if (id in ring) return@withLock false
        ring.add(id)
        store.save(ring.toList())
        true
    }

    companion object {
        const val DEFAULT_CAPACITY = 512
    }
}
