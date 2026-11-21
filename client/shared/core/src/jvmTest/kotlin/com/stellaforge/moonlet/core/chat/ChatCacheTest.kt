package com.stellaforge.moonlet.core.chat

import com.stellaforge.moonlet.core.network.MoonletJson
import java.nio.file.Files
import kotlin.coroutines.CoroutineContext
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent

/**
 * 그리핀 알파 세션별 기기 기억(LEADER-724 3): 모아 쓰기 · 최근 몇 개만 · 로그아웃 지우기 · 지난 상태 빼기 · 파일 저장소.
 * 로그인 세대 나누기(#580): 로그아웃 뒤 옛 읽기·늦은 쓰기 · 다른 주인·#580 전 캐시.
 * 화면 스레드에서는 디스크를 보지 않는다(#585): 메모리에 없는 것은 [ChatCache.Handle.load]가 읽는다.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class ChatCacheTest {
    private class Memory : ChatStore {
        val map = mutableMapOf<String, String>()
        var writes = 0
        var reads = 0
        override fun read(name: String): String? {
            reads++
            return map[name]
        }
        override fun write(name: String, value: String?) {
            writes++
            if (value == null) map.remove(name) else map[name] = value
        }
        override fun clear() = map.clear()
    }

    /** 맡긴 일을 [runAll]까지 쥐고 있는 디스패처 — 읽는 도중 로그아웃을 끼우려고. */
    private class Held : CoroutineDispatcher() {
        val tasks = mutableListOf<Runnable>()
        override fun dispatch(context: CoroutineContext, block: Runnable) {
            tasks += block
        }
        fun runAll() = tasks.toList().also { tasks.clear() }.forEach { it.run() }
    }

    private fun view(sid: Int, seq: Int) = ChatView(id = sid, seq = seq, items = listOf(ChatItem("ev:$seq", "user", text = "말 $seq")),
        live = LiveTurn(status = LiveStatus("답하는 중")), asks = listOf(AskCard(1)), waiting = Waiting(listOf(WaitingItem(1, "기다리는 글"))))

    /** 쓰는 줄은 backgroundScope라 advanceUntilIdle이 기다리지 않는다 — 모으는 시간만큼 넘긴다. */
    private fun TestScope.settle() = advanceTimeBy(ChatCache.SAVE_GAP_MS + 1)

    private fun TestScope.cache(store: ChatStore, keep: Int = 12) =
        ChatCache(store, backgroundScope, StandardTestDispatcher(testScheduler), keep = keep, reader = Dispatchers.Unconfined)

    /** 로그인한 기억: 주인을 정하고 기기 확인이 끝난 Handle. */
    private fun TestScope.signedIn(c: ChatCache, owner: String = A): ChatCache.Handle {
        c.open(owner)
        runCurrent()
        return c.handle()!!
    }

    /** 앱을 다시 켜고 같은 주인으로 로그인한 것처럼 메모리가 빈 새 기억으로 디스크를 읽는다. */
    private fun reopen(store: ChatStore, sid: Int = 3) = runBlocking {
        val c = ChatCache(store, CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, reader = Dispatchers.Unconfined)
        c.open(A)
        c.handle()!!.load(sid)
    }

    @Test
    fun writesAreBatchedAndDropMomentaryState() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = signedIn(cache(store))
        c.putView(3, view(3, 10))
        c.putView(3, view(3, 11))
        c.putLocal(3, ChatLocal(draft = "쓰던 글"))
        runCurrent()
        assertEquals(1, store.writes, "1초 모으는 동안은 아직 안 씀(주인만)")
        assertEquals(11, c.view(3)?.seq, "그동안에도 이 실행은 마지막 것을 메모리에서 바로 본다")
        settle()
        assertEquals(4, store.writes, "주인 · 대화 · 상태 · 최근 목록 한 번씩")
        val (local, got) = reopen(store)
        assertEquals(11, got!!.seq, "마지막 것만")
        assertNull(got.live)
        assertEquals(emptyList(), got.asks)
        assertNull(got.waiting)
        assertEquals("쓰던 글", local.draft)
    }

    @Test
    fun readsOnScreenThreadNeverTouchDisk() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        store.map["owner"] = A
        store.map["cc.view-3"] = MoonletJson.encodeToString(view(3, 5))
        val c = signedIn(cache(store))
        val before = store.reads
        assertNull(c.view(3), "메모리에 없으면 디스크를 읽지 않고 null")
        assertNull(c.local(3))
        assertEquals(before, store.reads)
        assertEquals(5, c.load(3).second?.seq, "load가 읽어 올린다")
        val reads = store.reads
        assertEquals(5, c.view(3)?.seq, "그 뒤로는 메모리에서")
        c.load(3)
        assertEquals(reads, store.reads, "한 번 읽은 세션은 다시 안 읽는다")
    }

    @Test
    fun loadKeepsWhatThisRunWroteMeanwhile() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        store.map["owner"] = A
        store.map["cc.view-3"] = MoonletJson.encodeToString(view(3, 5))
        store.map["cc.local-3"] = MoonletJson.encodeToString(ChatLocal(draft = "옛 글"))
        val c = signedIn(cache(store))
        c.putLocal(3, ChatLocal(draft = "새 글"))
        val (local, got) = c.load(3)
        assertEquals("새 글", local.draft, "아직 디스크에 안 쓴 새 글이 이긴다")
        assertEquals(5, got?.seq, "없던 대화만 디스크에서")
    }

    @Test
    fun keepsOnlyRecentSessions() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = signedIn(cache(store, keep = 2))
        for (sid in 1..3) {
            c.putView(sid, view(sid, sid))
            c.putLocal(sid, ChatLocal(anchor = "ev:$sid"))
            settle()
        }
        assertEquals(setOf("owner", "cc.view-2", "cc.local-2", "cc.view-3", "cc.local-3", "cc.recent"), store.map.keys)
        assertNull(reopen(store, 1).second, "가장 오래된 세션 1은 지워졌다")
        assertEquals(ChatLocal(), reopen(store, 1).first, "쓰던 글이 없으면 자리도 함께 지운다")
        assertEquals(3, reopen(store, 3).second?.seq)
    }

    @Test
    fun evictedSessionKeepsOnlyItsDraft() = kotlinx.coroutines.test.runTest {
        // LEADER-972: 최근 목록에 밀려도 쓰던 글은 남아, 오래된 세션을 다시 열어도 이어 쓴다
        val store = Memory()
        val c = signedIn(cache(store, keep = 2))
        c.putView(1, view(1, 1))
        c.putLocal(1, ChatLocal(draft = "쓰던 1", anchor = "ev:1", offset = 5))
        settle()
        for (sid in 2..3) {
            c.putView(sid, view(sid, sid))
            settle()
        }
        assertNull(store.map["cc.view-1"], "대화는 지운다")
        assertEquals("1", store.map["cc.drafts"])
        assertEquals("2,3".split(',').toSet(), store.map["cc.recent"]!!.split(',').toSet())
        val (local, got) = reopen(store, 1)
        assertEquals(ChatLocal(draft = "쓰던 1"), local, "글만 남긴다 — 대화가 없으니 자리는 뺀다")
        assertNull(got)

        // 다시 열어 보내면(글이 빔) 최근 목록으로 돌아가고 글만 남긴 목록에서 빠진다
        c.putLocal(1, ChatLocal())
        settle()
        assertNull(store.map["cc.local-1"])
        assertNull(store.map["cc.drafts"], "남긴 글이 없으면 목록도 지운다")
    }

    @Test
    fun parkedDraftsAreCapped() = kotlinx.coroutines.test.runTest {
        // 쓰던 글만 남긴 세션도 끝없이 쌓이지 않는다 — 가장 오래 밀려난 것부터 지운다
        val store = Memory()
        val c = signedIn(cache(store, keep = 1))
        for (sid in 1..ChatCache.DRAFT_KEEP + 2) {
            c.putLocal(sid, ChatLocal(draft = "글 $sid"))
            settle()
        }
        assertEquals(ChatCache.DRAFT_KEEP, store.map["cc.drafts"]!!.split(',').size)
        assertNull(store.map["cc.local-1"], "가장 먼저 밀려난 세션 1의 글은 지웠다")
        assertEquals("글 2", reopen(store, 2).first.draft)
        assertEquals("글 ${ChatCache.DRAFT_KEEP + 2}", reopen(store, ChatCache.DRAFT_KEEP + 2).first.draft)
    }

    @Test
    fun draftsSurviveRestartOnEveryStore() {
        // LEADER-972 할 일 1: 파일(Android·iOS·데스크톱)과 Settings(웹 localStorage) 저장소 모두 앱을 껐다 켜도 쓰던 글이 남는다
        val settings = com.russhwolf.settings.PropertiesSettings(java.util.Properties())
        val dir = Files.createTempDirectory("griffin-drafts").toFile()
        val stores = listOf<() -> ChatStore>({ FileChatStore(dir.path) }, { SettingsChatStore(settings) })
        for (make in stores) runBlocking {
            fun signedIn() = ChatCache(make(), CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, gap = 0, reader = Dispatchers.Unconfined)
                .apply { open(A) }.handle()!!
            signedIn().apply {
                putLocal(7, ChatLocal(draft = "기존 대화 쓰던 글\n둘째 줄"))
                putNewDraft("", "새 대화 쓰던 글")
            }
            val again = signedIn()
            assertEquals("기존 대화 쓰던 글\n둘째 줄", again.load(7).first.draft, "${make()::class.simpleName}")
            assertEquals("새 대화 쓰던 글", again.loadNewDraft(""), "${make()::class.simpleName}")
        }
    }

    @Test
    fun newSessionDraftSurvivesRestartAndClearsWhenEmpty() = kotlinx.coroutines.test.runTest {
        // LEADER-972: 새 대화 화면 입력창 글도 기기에 — 소속마다 따로, 최근 세션 목록·한도와 상관없이
        val store = Memory()
        val c = signedIn(cache(store, keep = 1))
        c.putNewDraft("", "새 대화 글")
        c.putNewDraft("tf-DV", "tf 대화 글")
        assertEquals("새 대화 글", c.newDraft(""), "메모리에서 바로")
        settle()
        for (sid in 1..3) {
            c.putView(sid, view(sid, sid))
            settle()
        }
        fun reopenNew(key: String) = runBlocking {
            val again = ChatCache(store, CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, reader = Dispatchers.Unconfined)
            again.open(A)
            val h = again.handle()!!
            assertNull(h.newDraft(key), "새 실행의 메모리에는 없다 — 디스크는 load가")
            h.loadNewDraft(key)
        }
        assertEquals("새 대화 글", reopenNew(""))
        assertEquals("tf 대화 글", reopenNew("tf-DV"))
        assertEquals("", reopenNew("tf-other"))
        assertEquals("3", store.map["cc.recent"], "최근 목록에 새 대화가 섞이지 않는다")

        c.putNewDraft("", "")
        c.putNewDraft("tf-DV", "   ")
        settle()
        assertEquals("", reopenNew(""), "보내서 비우면 지운다")
        assertTrue(store.map.keys.none { it.startsWith("cc.new-") }, "빈 글은 두지 않는다")
    }

    @Test
    fun sameSidInAnotherFeatureNeverMixes() = kotlinx.coroutines.test.runTest {
        // #584: 그리핀 sid 3과 다른 기능의 세션 3은 초안·대화·최근 목록을 따로 둔다
        val store = Memory()
        val c = cache(store, keep = 1)
        signedIn(c)
        val griffin = c.handle()!!
        val tf = c.handle(TF)!!
        griffin.putLocal(3, ChatLocal(draft = "그리핀 초안"))
        griffin.putView(3, view(3, 7))
        assertEquals("그리핀 초안", griffin.local(3)?.draft)
        // 메모리는 keep*2칸을 기능끼리 나눠 써 여기서 밀려나지만(keep = 1) 디스크에는 남는다 — 아래 again에서 읽힌다
        tf.putLocal(3, ChatLocal(draft = "tf 초안"))
        assertEquals("tf 초안", tf.local(3)?.draft)
        assertNull(tf.view(3), "다른 기능의 대화는 안 보인다")
        settle()
        tf.putLocal(4, ChatLocal(draft = "tf 다른 세션"))
        settle()
        assertEquals(setOf("owner", "cc.view-3", "cc.local-3", "cc.recent", "tf.leader.local-3", "tf.leader.drafts", "tf.leader.local-4", "tf.leader.recent"),
            store.map.keys, "최근 목록도 기능마다 — tf가 넘친 것은 tf 것만 밀린다(쓰던 글은 글만 남김, LEADER-972)")
        assertEquals("3", store.map["tf.leader.drafts"])
        val again = ChatCache(store, CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, reader = Dispatchers.Unconfined)
        again.open(A)
        runBlocking {
            assertEquals("그리핀 초안", again.handle()!!.load(3).first.draft, "그리핀은 #584 전과 같은 이름이라 그대로 읽힌다")
            assertEquals(ChatLocal(draft = "tf 초안"), again.handle(TF)!!.load(3).first)
        }
    }

    @Test
    fun clearDropsEverythingBeforeIt() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = cache(store)
        val old = signedIn(c)
        old.putView(3, view(3, 1))
        old.putLocal(3, ChatLocal(draft = "로그아웃 앞"))
        c.clear()
        assertNull(old.view(3), "메모리는 바로 빈다")
        assertNull(old.local(3))
        val now = signedIn(c)
        now.putLocal(4, ChatLocal(draft = "다시 로그인한 뒤"))
        settle()
        assertNull(now.view(3))
        assertNull(reopen(store).second)
        assertEquals("다시 로그인한 뒤", now.local(4)?.draft)
        assertEquals(setOf("owner", "cc.local-4", "cc.recent"), store.map.keys)
    }

    @Test
    fun clearHidesOldReadsAtOnceAndDropsLateWrites() = kotlinx.coroutines.test.runTest {
        // #580 재현 2: 저장된 초안이 clear 직후에도 읽히고, clear 뒤에 온 옛 세대 쓰기가 저장되던 것
        val store = Memory()
        val c = cache(store)
        val old = signedIn(c)
        old.putLocal(3, ChatLocal(draft = "옛 사용자 초안"))
        old.putView(3, view(3, 1))
        settle()
        assertEquals("옛 사용자 초안", old.local(3)?.draft)
        c.clear()
        // 디스크 지우기가 끝나기 전에도 바로 못 읽는다
        assertTrue(store.map.keys.any { it.endsWith("local-3") }, "아직 디스크에는 있다")
        assertNull(old.local(3))
        assertNull(old.view(3))
        assertEquals(ChatLocal() to null, old.load(3))
        assertNull(c.handle(), "로그아웃 중에는 새 기억도 없다")
        // 로그아웃 뒤 늦게 끝난 화면 작업의 쓰기
        old.putLocal(3, ChatLocal(draft = "늦은 쓰기"))
        c.idle()
        assertEquals(emptyMap(), store.map, "지우기가 끝나면 아무것도 없다 — 늦은 쓰기도")
        // 다른 사람이 로그인: 옛 Handle의 쓰기는 새 세대에도 들어가지 않는다
        val now = signedIn(c, B)
        old.putLocal(3, ChatLocal(draft = "더 늦은 쓰기"))
        now.putLocal(5, ChatLocal(draft = "새 사용자 초안"))
        c.idle()
        assertEquals(ChatLocal(), now.load(3).first)
        assertEquals("새 사용자 초안", now.local(5)?.draft)
    }

    @Test
    fun writeQueuedBeforeClearNeverLands() = kotlinx.coroutines.test.runTest {
        // 모으는 1초 사이에 로그아웃 → 다시 로그인: 그 전 쓰기는 디스크에 닿지 않는다
        val store = Memory()
        val c = cache(store)
        signedIn(c).putLocal(3, ChatLocal(draft = "옛 초안"))
        c.clear()
        val now = signedIn(c)
        settle()
        c.idle()
        assertEquals(ChatLocal(), now.load(3).first)
        assertTrue(store.map.keys.none { it.endsWith("local-3") })
    }

    @Test
    fun clearWhileReadingDiscardsTheLateRead() {
        val store = Memory()
        store.map["owner"] = A
        store.map["cc.view-3"] = MoonletJson.encodeToString(view(3, 5))
        store.map["cc.local-3"] = MoonletJson.encodeToString(ChatLocal(draft = "옛 글"))
        val writer = Held()
        val reader = Held()
        val c = ChatCache(store, CoroutineScope(Dispatchers.Unconfined), writer, gap = 0, reader = reader)
        c.open(A)
        // 주인 확인까지만 쓰는 줄을 돌린다 — 디스크 지우기가 끝나기 전에 읽기가 끝나는 경우
        writer.runAll()
        val h = c.handle()!!
        var got: Pair<ChatLocal, ChatView?>? = null
        CoroutineScope(Dispatchers.Unconfined).launch { got = h.load(3) }
        c.clear()
        reader.runAll()
        assertEquals(ChatLocal() to null, got, "로그아웃 앞에 시작한 읽기는 버린다")
        assertNull(h.view(3))
        assertNull(h.local(3))
    }

    @Test
    fun otherOwnerOrOwnerlessCacheIsDroppedOnOpen() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        // #580 전 캐시(주인 없음, 앞머리 없는 이름)
        store.map["view-3"] = MoonletJson.encodeToString(view(3, 1))
        store.map["local-3"] = """{"draft":"옛 판 초안"}"""
        store.map["recent"] = "3"
        val first = signedIn(cache(store))
        assertEquals(setOf("owner"), store.map.keys, "주인 없는 캐시는 버린다")
        first.putLocal(3, ChatLocal(draft = "A의 초안"))
        settle()
        // 앱을 다시 켬 — 같은 주인이면 이어 보인다
        assertEquals("A의 초안", signedIn(cache(store)).load(3).first.draft)
        // 다른 사용자(또는 다른 서버)로 열면 같은 sid라도 보이지 않는다
        val other = signedIn(cache(store), B)
        assertEquals(ChatLocal(), other.load(3).first)
        assertEquals(setOf("owner"), store.map.keys)
        assertEquals(B, store.map["owner"])
    }

    @Test
    fun unknownVersionOrBrokenFileIsNoMemory() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = signedIn(cache(store))
        store.map["cc.view-3"] = """{"v":${CHAT_VIEW_VERSION + 1},"id":3}"""
        store.map["cc.local-3"] = "{깨진"
        assertEquals(ChatLocal() to null, c.load(3))
        store.map["cc.view-3"] = """{"id":4}"""
        assertNull(signedIn(cache(store)).load(3).second, "다른 세션 것")
    }

    @Test
    fun fileStoreRoundTripsAndClears() {
        val dir = Files.createTempDirectory("griffin-cache").toFile()
        val s = FileChatStore(dir.resolve("griffin").path)
        assertNull(s.read("view-1"))
        s.write("view-1", "한글 대화")
        assertEquals("한글 대화", FileChatStore(dir.resolve("griffin").path).read("view-1"))
        s.write("view-1", null)
        assertNull(s.read("view-1"))
        s.write("a", "1")
        s.clear()
        assertNull(s.read("a"))
    }

    private companion object {
        const val A = "https://moonlet.test|1"
        const val B = "https://moonlet.test|2"
        val TF = ChatSpace("tf", "leader")
    }
}
