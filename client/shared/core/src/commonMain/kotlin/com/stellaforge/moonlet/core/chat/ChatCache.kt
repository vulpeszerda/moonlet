package com.stellaforge.moonlet.core.chat

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.network.MoonletJson
import kotlin.concurrent.Volatile
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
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
interface ChatStore {
    fun read(name: String): String?

    /** [value]가 null이면 지운다. */
    fun write(name: String, value: String?)

    fun clear()
}

/** 파일 저장소(Android·iOS·데스크톱): [dir] 아래 이름마다 파일 하나. 임시 파일에 쓴 뒤 바꿔치기해 쓰는 도중 죽어도 깨지지 않는다. */
class FileChatStore(dir: String) : ChatStore {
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
class SettingsChatStore(private val settings: Settings = Settings()) : ChatStore {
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

/**
 * 세션 하나의 앱 쪽 상태. [anchor]는 마지막에 보던 첫 줄, [offset]은 그 줄 위끝에서 얼마나 내려 봤나(px). [anchor]가 null이면 맨 아래였다(옛 기억).
 * [end]는 맨 아래에서 떠났을 때 마지막으로 보인 줄 — 다시 열 때 그 뒤에 새 줄이 왔으면 [anchor] 자리로, 없으면 맨 아래로(LEADER-886).
 */
@Serializable
data class ChatLocal(
    val draft: String = "",
    val anchor: String? = null,
    val offset: Int = 0,
    val unfolded: List<String> = emptyList(),
    val end: String? = null,
)

/**
 * 세션별 기기 기억. 화면 스레드에서는 디스크를 읽지도 JSON을 풀지도 않는다(#585) — 이 실행에서 쓰거나 읽은 것은 메모리에서 바로([local]·[view]),
 * 앱을 켜고 처음 여는 세션은 [load]가 [reader]에서 읽는다. 쓰기는 [writer] 한 줄로 모아 [gap]마다 한 번, 같은 이름은 마지막 것만 JSON으로 바꿔 쓴다 —
 * 답이 흘러오는 동안 데이터가 초마다 바뀌어도 디스크에는 가끔만 쓴다. 최근 [keep]개 세션만 두고 그보다 오래된 것은 지운다.
 * [store]가 null이면 아무것도 기억하지 않는다(시험·옛 진입점). 부르는 쪽은 한 스레드(화면)다.
 *
 * 로그인 세대로 나눈다(#580): 로그인하면 [open]으로 주인(서버·사용자)을 정하고, 화면은 그 세대의 [Handle]로만 읽고 쓴다.
 * [clear](로그아웃) 뒤에는 옛 Handle의 읽기가 바로 비고, 늦게 온 쓰기도 버린다 — 새 로그인의 Handle도 옛 쓰기를 받지 않는다.
 * 기기에는 주인 한 명 것만 둔다: [open]의 주인이 기기에 적힌 주인(없으면 #580 전 캐시)과 다르면 모두 지우고 시작한다.
 */
class ChatCache(
    private val store: ChatStore?,
    scope: CoroutineScope,
    writer: CoroutineDispatcher = Dispatchers.Default.limitedParallelism(1),
    private val gap: Long = SAVE_GAP_MS,
    private val keep: Int = KEEP,
    private val reader: CoroutineDispatcher = Dispatchers.Default,
) {
    private sealed interface Job
    /**
     * [value]는 불변 값(ChatLocal·ChatView·새 대화 글 String, null이면 지움) — JSON으로 바꾸는 것은 [writer]가 모은 뒤 이름마다 마지막 것만.
     * [sid]가 null이면(새 대화 화면 글) 최근 세션 목록에 들지 않는다.
     */
    private data class Put(val gen: Int, val name: String, val space: ChatSpace, val sid: Int?, val value: Any?) : Job
    private data object Clear : Job
    private data class Open(val gen: Int, val owner: String) : Job
    private data class Sync(val done: CompletableDeferred<Unit>) : Job

    private val jobs = Channel<Job>(Channel.UNLIMITED)

    /** 로그인·로그아웃마다 오른다. Handle과 쓰기는 만든 때의 값을 들고, 이 값이 그대로일 때만 읽고 쓴다. */
    @Volatile
    private var gen = 0

    /** 기기의 주인 확인([Open])을 마친 세대 — 그 전에는 옛 주인 것일 수 있어 읽지 않는다. */
    @Volatile
    private var ready = -1

    /** 로그인해 있다([open] 뒤, [clear] 전). */
    @Volatile
    private var opened = false

    /** 이 세대에서 쓰거나 읽은 것(이름 → 값, 없다고 알면 [NONE]). 최근 세션 몇 개만. 세대가 바뀌면 비운다. */
    private val memory = LinkedHashMap<String, Any>()

    init {
        if (store != null) scope.launch(writer) {
            for (first in jobs) {
                // 쓰기만 모은다. 지우기·주인 확인·기다리기는 바로 한다
                if (first is Put) delay(gap)
                val batch = mutableListOf(first)
                while (true) batch += jobs.tryReceive().getOrNull() ?: break
                apply(store, batch)
            }
        }
    }

    /** 로그인(복원 포함) — 이 세대의 주인. [owner]는 서버와 사용자를 가린다(LAN·공개 주소는 같은 서버). */
    fun open(owner: String) {
        if (store == null) return
        val g = ++gen
        opened = true
        memory.clear()
        jobs.trySend(Open(g, owner))
    }

    /** 로그아웃 — 옛 Handle은 바로 못 읽고, 이 기기에 남은 대화·쓰던 글을 모두 지운다. 메모리는 바로 비운다. 디스크가 끝났는지는 [idle]. */
    fun clear() {
        if (store == null) return
        opened = false
        gen++
        memory.clear()
        jobs.trySend(Clear)
    }

    /** 지금까지 맡은 지우기·쓰기가 디스크에 끝날 때까지 기다린다. */
    suspend fun idle() {
        if (store == null) return
        val done = CompletableDeferred<Unit>()
        jobs.trySend(Sync(done))
        done.await()
    }

    /** 지금 세대의 기능·대상 [space] 기억. 로그인하지 않았으면 null. */
    fun handle(space: ChatSpace = ChatSpace.GRIFFIN): Handle? = if (store == null || !opened) null else Handle(gen, space)

    /** 한 로그인 세대·한 기능·대상의 기억. 세대가 바뀌면 읽기는 비고 쓰기는 버린다. 다른 [space]의 같은 sid와 섞이지 않는다(#584). */
    inner class Handle internal constructor(private val gen: Int, private val space: ChatSpace) {
        private val now get() = gen == this@ChatCache.gen
        private val live get() = now && gen == ready
        private fun localName(sid: Int) = space.prefix + LOCAL + sid
        private fun viewName(sid: Int) = space.prefix + VIEW + sid

        /** 메모리에 있는 쓰던 글·자리(없다고 알면 빈 상태). 메모리에 없으면 null — 디스크는 [load]가 본다. */
        fun local(sid: Int): ChatLocal? = if (!now) null else memory[localName(sid)]?.let { it as? ChatLocal ?: ChatLocal() }

        fun putLocal(sid: Int, local: ChatLocal) {
            put(localName(sid), sid, local.takeIf { it != ChatLocal() })
        }

        /** 메모리에 있는 마지막 대화. 디스크는 [load]가 본다. */
        fun view(sid: Int): ChatView? = if (!now) null else memory[viewName(sid)] as? ChatView

        /** 이 세션 기억이 메모리에 있어(있음이든 없음이든) [load]가 디스크를 안 봐도 된다. */
        fun known(sid: Int): Boolean = now && localName(sid) in memory && viewName(sid) in memory

        fun putView(sid: Int, view: ChatView) {
            put(viewName(sid), sid, view.forCache())
        }

        /**
         * 세션 하나의 기억을 [reader]에서 디스크로부터 읽어 메모리에 올린다. 이 앱이 모르는 판·다른 세션 것·깨진 파일은 없는 것으로 친다.
         * 주인 확인([Open]) 전이면 끝날 때까지 기다린다. 읽는 동안 세대가 바뀌었으면 버린다. 그 사이 이 실행이 쓴 것이 있으면 그것이 이긴다.
         */
        suspend fun load(sid: Int): Pair<ChatLocal, ChatView?> {
            val s = store ?: return ChatLocal() to null
            if (!now) return ChatLocal() to null
            if (!known(sid)) {
                if (gen != ready) idle()
                if (!live) return ChatLocal() to null
                val (l, v) = withContext(reader) {
                    read<ChatLocal>(s, localName(sid)) to
                        read<ChatView>(s, viewName(sid))?.takeIf { it.id == sid && it.v <= CHAT_VIEW_VERSION && !it.delta }
                }
                if (!live) return ChatLocal() to null
                if (localName(sid) !in memory) remember(localName(sid), l)
                if (viewName(sid) !in memory) remember(viewName(sid), v)
            }
            return (local(sid) ?: ChatLocal()) to view(sid)
        }

        private fun newName(key: String) = space.prefix + NEW + key.lowercase().replace(KEY_CHARS, "_")

        /**
         * 새 대화 화면 입력창에 쓰던 글(LEADER-972). 세션이 아직 없으니 [key](소속 — 그리핀 메뉴는 "")마다 하나다.
         * 메모리에 있으면 그 글(없다고 알면 ""), 메모리에 없으면 null — 디스크는 [loadNewDraft]가 본다.
         */
        fun newDraft(key: String = ""): String? = if (!now) null else memory[newName(key)]?.let { it as? String ?: "" }

        /** 새 대화 화면 글을 둔다. 빈 글이면 지운다(보냈을 때 등). */
        fun putNewDraft(key: String = "", text: String) {
            put(newName(key), null, text.takeIf { it.isNotBlank() })
        }

        /** 새 대화 화면 글을 [reader]에서 디스크로부터 읽는다. 그 사이 이 실행이 쓴 것이 있으면 그것이 이긴다. */
        suspend fun loadNewDraft(key: String = ""): String {
            val s = store ?: return ""
            if (!now) return ""
            val name = newName(key)
            if (name !in memory) {
                if (gen != ready) idle()
                if (!live) return ""
                val d = withContext(reader) { read<String>(s, name) }
                if (!live) return ""
                if (name !in memory) remember(name, d)
            }
            return newDraft(key).orEmpty()
        }

        private fun put(name: String, sid: Int?, value: Any?) {
            if (!now) return
            remember(name, value)
            jobs.trySend(Put(gen, name, space, sid, value))
        }
    }

    private fun remember(name: String, value: Any?) {
        memory.remove(name)
        memory[name] = value ?: NONE
        while (memory.size > keep * 2) memory.remove(memory.keys.first())
    }

    private inline fun <reified T> read(store: ChatStore, name: String): T? =
        runCatching { store.read(name)?.let { MoonletJson.decodeFromString<T>(it) } }.getOrNull()

    /**
     * 맡은 일을 차례로. 쓰기는 이어진 것끼리 모아 같은 이름은 마지막 것만 JSON으로 바꿔 쓰고, 쓴 세션을 최근 목록 맨 앞으로 올린다.
     * 디스크에 닿기 전에 세대가 바뀐 쓰기(로그아웃 전에 시작한 것)는 버린다.
     */
    private fun apply(store: ChatStore, batch: List<Job>) {
        val puts = mutableListOf<Put>()
        for (job in batch) {
            if (job is Put) {
                puts += job
                continue
            }
            runCatching { write(store, puts) }
            puts.clear()
            when (job) {
                Clear -> runCatching { store.clear() }
                is Open -> {
                    runCatching { if (store.read(OWNER) != job.owner) { store.clear(); store.write(OWNER, job.owner) } }
                    if (job.gen == gen) ready = job.gen
                }
                is Sync -> job.done.complete(Unit)
                is Put -> Unit
            }
        }
        runCatching { write(store, puts) }
    }

    private fun write(store: ChatStore, puts: List<Put>) {
        val now = puts.filter { it.gen == gen && it.gen == ready }
        if (now.isEmpty()) return
        now.associateBy { it.name }.values.forEach { store.write(it.name, encode(it.value)) }
        // 최근 목록은 기능·대상마다 따로 — 한 기능의 대화가 많아도 다른 기능의 기억을 밀어내지 않는다
        now.filter { it.sid != null }.groupBy { it.space }.forEach { (space, puts) ->
            val p = space.prefix
            val recent = (puts.mapNotNull { it.sid }.distinct().reversed() + ids(store, p + INDEX)).distinct()
            val kept = recent.take(keep)
            // 밀려난 세션: 대화·자리는 지우되 쓰던 글이 있으면 글만 남긴다(LEADER-972) — 오래된 세션을 다시 열어도 이어 쓰게.
            // 글만 남긴 세션은 따로 [DRAFT_KEEP]개까지(새로 밀려난 것이 앞), 그보다 오래된 것은 지운다. 다시 쓰면 최근 목록으로 돌아간다
            val parked = mutableListOf<Int>()
            recent.drop(keep).forEach { sid ->
                store.write(p + VIEW + sid, null)
                val draft = read<ChatLocal>(store, p + LOCAL + sid)?.draft.orEmpty()
                if (draft.isBlank()) store.write(p + LOCAL + sid, null)
                else {
                    store.write(p + LOCAL + sid, encode(ChatLocal(draft = draft)))
                    parked += sid
                }
            }
            val old = ids(store, p + DRAFTS)
            val drafts = (parked + old).distinct().filter { it !in kept }
            if (drafts != old) {
                drafts.drop(DRAFT_KEEP).forEach { store.write(p + LOCAL + it, null) }
                store.write(p + DRAFTS, drafts.take(DRAFT_KEEP).joinToString(",").ifEmpty { null })
            }
            store.write(p + INDEX, kept.joinToString(","))
        }
    }

    private fun encode(value: Any?): String? = when (value) {
        is ChatView -> MoonletJson.encodeToString(value)
        is ChatLocal -> MoonletJson.encodeToString(value)
        is String -> MoonletJson.encodeToString(value)
        else -> null
    }

    private fun ids(store: ChatStore, name: String): List<Int> =
        store.read(name).orEmpty().split(',').mapNotNull { it.toIntOrNull() }

    companion object {
        /** 메모리에서 "기억 없음"을 아는 자리. */
        private val NONE = Any()

        /** 디스크에 쓰는 간격(ms). 앱이 이 사이에 죽으면 마지막 1초만 잃는다. */
        const val SAVE_GAP_MS = 1_000L

        /** 기능·대상마다 기억하는 세션 수. 한 세션의 대화는 수십~수백 KB라 웹(localStorage 5MB)에도 들어가게. */
        const val KEEP = 12

        /** 이름 = [ChatSpace.prefix] + 이것 + sid(그리핀은 `cc.view-3`). */
        private const val VIEW = "view-"
        private const val LOCAL = "local-"
        private const val INDEX = "recent"

        /** 최근 목록에서 밀려나 쓰던 글만 남은 세션들(LEADER-972). */
        private const val DRAFTS = "drafts"

        /** 쓰던 글만 남겨 두는 세션 수 — 글은 작아 웹에도 넉넉하다. 끝없이 쌓이지 않게 한도를 둔다. */
        const val DRAFT_KEEP = 50

        /** 새 대화 화면 글: [ChatSpace.prefix] + 이것 + 소속(그리핀 메뉴는 `cc.new-`). */
        private const val NEW = "new-"
        private val KEY_CHARS = Regex("[^a-z0-9_-]")

        /** 기기에 둔 기억의 주인(서버·사용자). */
        private const val OWNER = "owner"
    }
}

/**
 * 기기에 둘 대화: 그 순간에만 맞는 것(지금 도는 턴·답을 기다리는 질문·대기 말풍선·다시 연결 중 안내)은 뺀다 —
 * 다시 열 때 지난 상태로 눌리지 않게. 이것들은 열자마자 받는 데이터가 채운다.
 */
internal fun ChatView.forCache(): ChatView = copy(live = null, asks = emptyList(), waiting = null, reconnecting = null, delta = false)
