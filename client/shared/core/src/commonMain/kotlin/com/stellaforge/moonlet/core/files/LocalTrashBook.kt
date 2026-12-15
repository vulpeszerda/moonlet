package com.stellaforge.moonlet.core.files

import com.russhwolf.settings.Settings
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.Instant

/**
 * "이 휴대폰"/"이 PC"에서 Moonlet으로 휴지통에 보낸 것의 장부(LEADER-1361 9번) — 이 기기 파일은 서버를 거치지 않아
 * 서버 `file_trash` 대신 이 기기 설정에 남긴다. 30일 지난 줄은 목록에서 빼고 장부에서도 지운다(파일은 지우지 않는다).
 */
@OptIn(ExperimentalTime::class)
class LocalTrashBook(private val settings: Settings, private val now: () -> Long = { Clock.System.now().toEpochMilliseconds() }) {
    @Serializable
    internal data class Row(val id: Long, val orig: String, val trash: String? = null, val at: Long)

    private val json = Json { ignoreUnknownKeys = true }
    private val ser = ListSerializer(Row.serializer())

    private fun rows(): List<Row> {
        val raw = settings.getStringOrNull(KEY) ?: return emptyList()
        val all = runCatching { json.decodeFromString(ser, raw) }.getOrDefault(emptyList())
        val keep = all.filter { now() - it.at < DAYS * DAY_MS }
        if (keep.size != all.size) save(keep)
        return keep
    }

    private fun save(rows: List<Row>) = settings.putString(KEY, json.encodeToString(ser, rows.takeLast(MAX)))

    /** 보낸 줄들을 더하고 그 id들을 돌려준다(되돌리기가 쓴다). */
    fun add(items: List<TrashedItem>): List<Long> {
        val list = rows().toMutableList()
        var next = (list.maxOfOrNull { it.id } ?: 0) + 1
        val at = now()
        val ids = items.map { i -> (next++).also { list += Row(it, i.path, i.trashPath, at) } }
        save(list)
        return ids
    }

    fun count(): Int = rows().size

    /** 최근 것부터. */
    fun list(): List<TrashEntry> = rows().sortedByDescending { it.at }.map { r ->
        TrashEntry(r.id, LOCAL_TARGET, r.orig.trimEnd('/', '\\').substringAfterLast('/').substringAfterLast('\\'), r.orig, "owner",
            Instant.fromEpochMilliseconds(r.at).toString(), r.trash != null, r.trash)
    }

    fun get(id: Long): TrashEntry? = list().firstOrNull { it.id == id }

    fun remove(id: Long) = save(rows().filter { it.id != id })

    private companion object {
        const val KEY = "files.local_trash"
        const val DAYS = 30L
        const val DAY_MS = 86_400_000L
        const val MAX = 500
    }
}
