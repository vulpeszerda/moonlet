package com.stellaforge.moonlet.core.griffin

import com.stellaforge.moonlet.core.network.MoonletJson
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent

/**
 * 그리핀 알파 세션별 기기 기억(LEADER-724 3): 모아 쓰기 · 최근 몇 개만 · 로그아웃 지우기 · 지난 상태 빼기 · 파일 저장소.
 * 로그인 세대 나누기(#580): 로그아웃 뒤 옛 읽기·늦은 쓰기 · 다른 주인·#580 전 캐시.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class GriffinCacheTest {
    private class Memory : GriffinStore {
        val map = mutableMapOf<String, String>()
        var writes = 0
        override fun read(name: String) = map[name]
        override fun write(name: String, value: String?) {
            writes++
            if (value == null) map.remove(name) else map[name] = value
        }
        override fun clear() = map.clear()
    }

    private fun view(sid: Int, seq: Int) = GriffinView(id = sid, seq = seq, items = listOf(ChatItem("ev:$seq", "user", text = "말 $seq")),
        live = LiveTurn(status = LiveStatus("답하는 중")), asks = listOf(AskCard(1)), waiting = Waiting(listOf(WaitingItem(1, "기다리는 글"))))

    /** 쓰는 줄은 backgroundScope라 advanceUntilIdle이 기다리지 않는다 — 모으는 시간만큼 넘긴다. */
    private fun TestScope.settle() = advanceTimeBy(GriffinCache.SAVE_GAP_MS + 1)

    private fun TestScope.cache(store: GriffinStore, keep: Int = 12) =
        GriffinCache(store, backgroundScope, StandardTestDispatcher(testScheduler), keep = keep)

    /** 로그인한 기억: 주인을 정하고 기기 확인이 끝난 Handle. */
    private fun TestScope.signedIn(c: GriffinCache, owner: String = A): GriffinCache.Handle {
        c.open(owner)
        runCurrent()
        return c.handle()!!
    }

    @Test
    fun writesAreBatchedAndDropMomentaryState() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = signedIn(cache(store))
        c.putView(3, view(3, 10))
        c.putView(3, view(3, 11))
        c.putLocal(3, GriffinLocal(draft = "쓰던 글"))
        runCurrent()
        assertNull(c.view(3), "1초 모으는 동안은 아직 안 씀")
        advanceTimeBy(GriffinCache.SAVE_GAP_MS + 1)
        val got = c.view(3)!!
        assertEquals(11, got.seq, "마지막 것만")
        assertEquals(4, store.writes, "주인 · 대화 · 상태 · 최근 목록 한 번씩")
        assertNull(got.live)
        assertEquals(emptyList(), got.asks)
        assertNull(got.waiting)
        assertEquals("쓰던 글", c.local(3).draft)
    }

    @Test
    fun keepsOnlyRecentSessions() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = signedIn(cache(store, keep = 2))
        for (sid in 1..3) {
            c.putView(sid, view(sid, sid))
            c.putLocal(sid, GriffinLocal(draft = "$sid"))
            settle()
        }
        assertNull(c.view(1))
        assertEquals("", c.local(1).draft)
        assertEquals(listOf(2, 3), listOf(2, 3).filter { c.view(it) != null })
    }

    @Test
    fun clearDropsEverythingBeforeIt() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = cache(store)
        signedIn(c).putView(3, view(3, 1))
        c.clear()
        val now = signedIn(c)
        now.putLocal(4, GriffinLocal(draft = "다시 로그인한 뒤"))
        settle()
        assertNull(now.view(3))
        assertEquals("다시 로그인한 뒤", now.local(4).draft)
    }

    @Test
    fun clearHidesOldReadsAtOnceAndDropsLateWrites() = kotlinx.coroutines.test.runTest {
        // #580 재현 2: 저장된 초안이 clear 직후에도 읽히고, clear 뒤에 온 옛 세대 쓰기가 저장되던 것
        val store = Memory()
        val c = cache(store)
        val old = signedIn(c)
        old.putLocal(3, GriffinLocal(draft = "옛 사용자 초안"))
        old.putView(3, view(3, 1))
        settle()
        assertEquals("옛 사용자 초안", old.local(3).draft)
        c.clear()
        // 디스크 지우기가 끝나기 전에도 바로 못 읽는다
        assertTrue(store.map.keys.any { it.endsWith("local-3") }, "아직 디스크에는 있다")
        assertEquals(GriffinLocal(), old.local(3))
        assertNull(old.view(3))
        assertNull(c.handle(), "로그아웃 중에는 새 기억도 없다")
        // 로그아웃 뒤 늦게 끝난 화면 작업의 쓰기
        old.putLocal(3, GriffinLocal(draft = "늦은 쓰기"))
        c.idle()
        assertEquals(emptyMap(), store.map, "지우기가 끝나면 아무것도 없다 — 늦은 쓰기도")
        // 다른 사람이 로그인: 옛 Handle의 쓰기는 새 세대에도 들어가지 않는다
        val now = signedIn(c, B)
        old.putLocal(3, GriffinLocal(draft = "더 늦은 쓰기"))
        now.putLocal(5, GriffinLocal(draft = "새 사용자 초안"))
        c.idle()
        assertEquals(GriffinLocal(), now.local(3))
        assertEquals("새 사용자 초안", now.local(5).draft)
    }

    @Test
    fun writeQueuedBeforeClearNeverLands() = kotlinx.coroutines.test.runTest {
        // 모으는 1초 사이에 로그아웃 → 다시 로그인: 그 전 쓰기는 디스크에 닿지 않는다
        val store = Memory()
        val c = cache(store)
        signedIn(c).putLocal(3, GriffinLocal(draft = "옛 초안"))
        c.clear()
        val now = signedIn(c)
        settle()
        c.idle()
        assertEquals(GriffinLocal(), now.local(3))
        assertTrue(store.map.keys.none { it.endsWith("local-3") })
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
        first.putLocal(3, GriffinLocal(draft = "A의 초안"))
        settle()
        // 앱을 다시 켬 — 같은 주인이면 이어 보인다
        assertEquals("A의 초안", signedIn(cache(store)).local(3).draft)
        // 다른 사용자(또는 다른 서버)로 열면 같은 sid라도 보이지 않는다
        val other = signedIn(cache(store), B)
        assertEquals(GriffinLocal(), other.local(3))
        assertEquals(setOf("owner"), store.map.keys)
        assertEquals(B, store.map["owner"])
    }

    @Test
    fun unknownVersionOrBrokenFileIsNoMemory() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = signedIn(cache(store))
        store.map["cc.view-3"] = """{"v":${GRIFFIN_VIEW_VERSION + 1},"id":3}"""
        store.map["cc.local-3"] = "{깨진"
        assertNull(c.view(3))
        assertEquals(GriffinLocal(), c.local(3))
        store.map["cc.view-3"] = """{"id":4}"""
        assertNull(c.view(3), "다른 세션 것")
    }

    @Test
    fun fileStoreRoundTripsAndClears() {
        val dir = Files.createTempDirectory("griffin-cache").toFile()
        val s = FileGriffinStore(dir.resolve("griffin").path)
        assertNull(s.read("view-1"))
        s.write("view-1", "한글 대화")
        assertEquals("한글 대화", FileGriffinStore(dir.resolve("griffin").path).read("view-1"))
        s.write("view-1", null)
        assertNull(s.read("view-1"))
        s.write("a", "1")
        s.clear()
        assertNull(s.read("a"))
    }

    private companion object {
        const val A = "https://moonlet.test|1"
        const val B = "https://moonlet.test|2"
    }
}
