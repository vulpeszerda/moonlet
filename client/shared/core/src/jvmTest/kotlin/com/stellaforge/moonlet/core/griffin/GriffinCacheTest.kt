package com.stellaforge.moonlet.core.griffin

import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent

/** 그리핀 알파 세션별 기기 기억(LEADER-724 3): 모아 쓰기 · 최근 몇 개만 · 로그아웃 지우기 · 지난 상태 빼기 · 파일 저장소. */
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

    @Test
    fun writesAreBatchedAndDropMomentaryState() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = cache(store)
        c.putView(3, view(3, 10))
        c.putView(3, view(3, 11))
        c.putLocal(3, GriffinLocal(draft = "쓰던 글"))
        runCurrent()
        assertNull(c.view(3), "1초 모으는 동안은 아직 안 씀")
        advanceTimeBy(GriffinCache.SAVE_GAP_MS + 1)
        val got = c.view(3)!!
        assertEquals(11, got.seq, "마지막 것만")
        assertEquals(3, store.writes, "대화 · 상태 · 최근 목록 한 번씩")
        assertNull(got.live)
        assertEquals(emptyList(), got.asks)
        assertNull(got.waiting)
        assertEquals("쓰던 글", c.local(3).draft)
    }

    @Test
    fun keepsOnlyRecentSessions() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = cache(store, keep = 2)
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
        c.putView(3, view(3, 1))
        c.clear()
        c.putLocal(4, GriffinLocal(draft = "로그아웃 뒤"))
        settle()
        assertNull(c.view(3))
        assertEquals("로그아웃 뒤", c.local(4).draft)
    }

    @Test
    fun unknownVersionOrBrokenFileIsNoMemory() = kotlinx.coroutines.test.runTest {
        val store = Memory()
        val c = cache(store)
        store.map["view-3"] = """{"v":${GRIFFIN_VIEW_VERSION + 1},"id":3}"""
        store.map["local-3"] = "{깨진"
        assertNull(c.view(3))
        assertEquals(GriffinLocal(), c.local(3))
        store.map["view-3"] = """{"id":4}"""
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
}
