package com.stellaforge.moonlet.core.messaging

import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class RingBufferTest {
    @Test
    fun evictsOldestWhenFull() {
        val ring = RingBuffer(3)
        listOf("a", "b", "c").forEach { ring.add(it) }
        assertEquals("a", ring.add("d"))
        assertFalse("a" in ring)
        assertEquals(listOf("b", "c", "d"), ring.toList())
    }

    @Test
    fun duplicateAddIsNoop() {
        val ring = RingBuffer(2)
        ring.add("a")
        ring.add("a")
        assertEquals(listOf("a"), ring.toList())
    }

    @Test
    fun restoreKeepsMostRecentWhenShrunk() {
        val ring = RingBuffer.of(2, listOf("a", "b", "c"))
        assertEquals(listOf("b", "c"), ring.toList())
    }
}

class MemoryDedupStore : DedupStore {
    var saved: List<String> = emptyList()
    override fun load() = saved
    override fun save(idsOldestFirst: List<String>) {
        saved = idsOldestFirst
    }
}

class MessageDeduplicatorTest {
    @Test
    fun secondDeliveryIsDuplicate() = runTest {
        val dedup = MessageDeduplicator(MemoryDedupStore())
        assertTrue(dedup.markIfNew("m1"))
        assertFalse(dedup.markIfNew("m1"))
    }

    @Test
    fun survivesRestartThroughStore() = runTest {
        val store = MemoryDedupStore()
        MessageDeduplicator(store).markIfNew("m1")
        // 새 프로세스를 흉내: 같은 저장소로 새 인스턴스
        assertFalse(MessageDeduplicator(store).markIfNew("m1"))
        assertTrue(MessageDeduplicator(store).markIfNew("m2"))
    }
}
