package com.stellaforge.moonlet.core.griffin

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.network.MoonletJson
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.io.buffered
import kotlinx.io.files.Path
import kotlinx.io.files.SystemFileSystem
import kotlinx.io.readString
import kotlinx.io.writeString
import kotlinx.serialization.Serializable

/*
 * 그리핀 알파가 세션마다 기기에 두는 것(집주인 지시 LEADER-724 3): 쓰던 글 · 스크롤 자리 · 펼친 도구 묶음 · 마지막에 본 대화.
 * 세션을 열자마자 마지막 대화를 먼저 보이고, 그 대화의 seq로 바뀐 것만 받아 이어 붙인다(LEADER-724 1).
 * 서버에는 올리지 않는다. 기기 저장소 문제로 화면이 깨지지 않게 실패는 "기억 없음"으로 친다.
 */

/** 기기에 이름 → 글 하나를 두는 곳. 시험에서는 메모리로 바꾼다. */
interface GriffinStore {
    fun read(name: String): String?

    /** [value]가 null이면 지운다. */
    fun write(name: String, value: String?)

    fun clear()
}

/** 파일 저장소(Android·iOS·데스크톱): [dir] 아래 이름마다 파일 하나. 임시 파일에 쓴 뒤 바꿔치기해 쓰는 도중 죽어도 깨지지 않는다. */
class FileGriffinStore(dir: String) : GriffinStore {
    private val dir = Path(dir)

    private fun path(name: String) = Path(dir, "$name.json")

    override fun read(name: String): String? {
        val p = path(name)
        if (!SystemFileSystem.exists(p)) return null
        return SystemFileSystem.source(p).buffered().use { it.readString() }
    }

    override fun write(name: String, value: String?) {
        val p = path(name)
        if (value == null) {
            SystemFileSystem.delete(p, mustExist = false)
            return
        }
        SystemFileSystem.createDirectories(dir)
        val tmp = Path(dir, "$name.json.tmp")
        SystemFileSystem.sink(tmp).buffered().use { it.writeString(value) }
        SystemFileSystem.atomicMove(tmp, p)
    }

    override fun clear() {
        if (!SystemFileSystem.exists(dir)) return
        SystemFileSystem.list(dir).forEach { SystemFileSystem.delete(it, mustExist = false) }
    }
}

/** 파일 시스템이 없는 곳(웹 localStorage)용. */
class SettingsGriffinStore(private val settings: Settings = Settings()) : GriffinStore {
    override fun read(name: String): String? = settings.getStringOrNull(PREFIX + name)

    override fun write(name: String, value: String?) {
        if (value == null) settings.remove(PREFIX + name) else settings.putString(PREFIX + name, value)
    }

    override fun clear() {
        settings.keys.filter { it.startsWith(PREFIX) }.forEach(settings::remove)
    }

    private companion object {
        const val PREFIX = "moonlet.griffin."
    }
}

/** 세션 하나의 앱 쪽 상태. [anchor]가 null이면 맨 아래(따라가기)였다. [offset]은 그 줄 위끝에서 얼마나 내려 봤나(px). */
@Serializable
data class GriffinLocal(
    val draft: String = "",
    val anchor: String? = null,
    val offset: Int = 0,
    val unfolded: List<String> = emptyList(),
)

/**
 * 세션별 기기 기억. 읽기는 바로(화면을 열자마자 보이려고), 쓰기는 [writer] 한 줄로 모아 [gap]마다 한 번 —
 * 답이 흘러오는 동안 데이터가 초마다 바뀌어도 디스크에는 가끔만 쓴다. 최근 [keep]개 세션만 두고 그보다 오래된 것은 지운다.
 * [store]가 null이면 아무것도 기억하지 않는다(시험·옛 진입점).
 */
class GriffinCache(
    private val store: GriffinStore?,
    scope: CoroutineScope,
    writer: CoroutineDispatcher = Dispatchers.Default.limitedParallelism(1),
    private val gap: Long = SAVE_GAP_MS,
    private val keep: Int = KEEP,
) {
    private sealed interface Job
    private data class Put(val name: String, val sid: Int, val value: String?) : Job
    private data object Clear : Job

    private val jobs = Channel<Job>(Channel.UNLIMITED)

    init {
        if (store != null) scope.launch(writer) {
            for (first in jobs) {
                delay(gap)
                val batch = mutableListOf(first)
                while (true) batch += jobs.tryReceive().getOrNull() ?: break
                runCatching { apply(store, batch) }
            }
        }
    }

    fun local(sid: Int): GriffinLocal = read<GriffinLocal>(LOCAL + sid) ?: GriffinLocal()

    fun putLocal(sid: Int, local: GriffinLocal) {
        put(LOCAL + sid, sid, if (local == GriffinLocal()) null else MoonletJson.encodeToString(local))
    }

    /** 마지막에 본 대화. 이 앱이 모르는 판이거나 다른 세션 것이면 없는 것으로 친다. */
    fun view(sid: Int): GriffinView? = read<GriffinView>(VIEW + sid)?.takeIf { it.id == sid && it.v <= GRIFFIN_VIEW_VERSION && !it.delta }

    fun putView(sid: Int, view: GriffinView) {
        put(VIEW + sid, sid, MoonletJson.encodeToString(view.forCache()))
    }

    /** 로그아웃 — 이 기기에 남은 대화·쓰던 글을 모두 지운다. */
    fun clear() {
        if (store != null) jobs.trySend(Clear)
    }

    private fun put(name: String, sid: Int, value: String?) {
        if (store != null) jobs.trySend(Put(name, sid, value))
    }

    private inline fun <reified T> read(name: String): T? =
        store?.let { s -> runCatching { s.read(name)?.let { MoonletJson.decodeFromString<T>(it) } }.getOrNull() }

    /** 모은 쓰기를 차례로: 같은 이름은 마지막 것만 쓰고, 쓴 세션을 최근 목록 맨 앞으로 올린다. 지우기가 끼면 그 앞의 쓰기는 버린다. */
    private fun apply(store: GriffinStore, batch: List<Job>) {
        val after = batch.subList(batch.indexOfLast { it == Clear } + 1, batch.size).filterIsInstance<Put>()
        if (Clear in batch) store.clear()
        if (after.isEmpty()) return
        after.associateBy { it.name }.values.forEach { store.write(it.name, it.value) }
        val recent = (after.map { it.sid }.distinct().reversed() + recent(store)).distinct()
        recent.drop(keep).forEach { sid ->
            store.write(VIEW + sid, null)
            store.write(LOCAL + sid, null)
        }
        store.write(INDEX, recent.take(keep).joinToString(","))
    }

    private fun recent(store: GriffinStore): List<Int> = store.read(INDEX).orEmpty().split(',').mapNotNull { it.toIntOrNull() }

    companion object {
        /** 디스크에 쓰는 간격(ms). 앱이 이 사이에 죽으면 마지막 1초만 잃는다. */
        const val SAVE_GAP_MS = 1_000L

        /** 기억하는 세션 수. 한 세션의 대화는 수십~수백 KB라 웹(localStorage 5MB)에도 들어가게. */
        const val KEEP = 12

        private const val VIEW = "view-"
        private const val LOCAL = "local-"
        private const val INDEX = "recent"
    }
}

/**
 * 기기에 둘 대화: 그 순간에만 맞는 것(지금 도는 턴·답을 기다리는 질문·대기 말풍선·다시 연결 중 안내)은 뺀다 —
 * 다시 열 때 지난 상태로 눌리지 않게. 이것들은 열자마자 받는 데이터가 채운다.
 */
internal fun GriffinView.forCache(): GriffinView = copy(live = null, asks = emptyList(), waiting = null, reconnecting = null, delta = false)
