package com.stellaforge.moonlet.core.messaging

import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** 작업 알림 순서 기억(issue #589): 중복·역순으로 와도 rev가 가장 큰 소식이 최종 상태다. */
class NoticeLedgerTest {
    private val now = 1_800_000_000_000L
    private val day = 24L * 3600 * 1000
    private val key = NoticeLedger.key("notice", "cc:7")

    private sealed class Event(val rev: Long) {
        class Create(rev: Long) : Event(rev)
        class Clear(rev: Long) : Event(rev)
    }

    /** 기기 알림판 흉내: 띄울 것이면 올리고, 지울 것이면 내린다. */
    private suspend fun shownAfter(events: List<Event>, ledger: NoticeLedger = NoticeLedger(MemoryDedupStore()) { now }): Boolean {
        var shown = false
        for (e in events) when (e) {
            is Event.Create -> if (ledger.admit(key, e.rev, now + day)) shown = true
            is Event.Clear -> if (ledger.clear(key, e.rev, now + day)) shown = false
        }
        return shown
    }

    private fun <T> permutations(items: List<T>): List<List<T>> =
        if (items.size <= 1) listOf(items) else items.flatMap { x -> permutations(items - x).map { listOf(x) + it } }

    @Test
    fun anyOrderEndsInTheNewestState() = runTest {
        // 만들기 → 읽음 → 다시 만들기 → 해결: 어떤 순서로 와도 지워진 채, 중복이 섞여도 같다
        val gone = listOf(Event.Create(1), Event.Clear(2), Event.Create(3), Event.Clear(4))
        for (order in permutations(gone)) assertFalse(shownAfter(order + order.take(2)), "순서 ${order.map { it.rev }}")
        // 만들기 → 지우기 → 다시 만들기: 어떤 순서든 새 알림이 떠 있다
        val back = listOf(Event.Create(1), Event.Clear(2), Event.Create(3))
        for (order in permutations(back)) assertTrue(shownAfter(order), "순서 ${order.map { it.rev }}")
    }

    @Test
    fun lateCreateAfterClearDoesNotComeBack() = runTest {
        val ledger = NoticeLedger(MemoryDedupStore()) { now }
        assertTrue(ledger.admit(key, 10, now + day))
        assertTrue(ledger.clear(key, 11, now + day))
        assertFalse(ledger.admit(key, 10, now + day))  // FCM이 늦게 다시 넘긴 옛 만들기
        assertFalse(ledger.clear(key, 11, now + day))  // 같은 지우기 두 번
    }

    @Test
    fun expiredPushIsNotShownAndOldServerPushIsShownAsBefore() = runTest {
        val ledger = NoticeLedger(MemoryDedupStore()) { now }
        assertFalse(ledger.admit(key, 10, now - 1))  // 꺼져 있던 기기에 사흘 뒤 도착
        assertTrue(ledger.admit(key, null, null))  // rev가 없는 옛 서버 푸시는 지금처럼
        assertTrue(ledger.clear(key, null, null))
    }

    @Test
    fun serverStateRestoresMissedClearsAcrossRestart() = runTest {
        val store = MemoryDedupStore()
        val ledger = NoticeLedger(store) { now }
        assertTrue(ledger.admit(key, 10, now + day))
        assertTrue(ledger.admit(NoticeLedger.key("tf_ask", "UP-1"), 20, now + day))
        // 지우기 푸시를 놓침 → 앱을 다시 켜고(같은 저장소로 새 인스턴스) 서버 조회로 맞춘다
        val restarted = NoticeLedger(store) { now }
        val states = listOf(
            NoticeState("notice", "cc:7", "read", 12, now + day),
            NoticeState("tf_ask", "UP-1", "active", 20, now + day),  // 이미 본 것 — 그대로
            NoticeState("notice", "cc:9", "resolved", 30, now + day),  // 처음 듣는 것도 지운다(옛 앱이 띄운 것)
        )
        assertEquals(listOf("notice:cc:7", "notice:cc:9"), restarted.reconcile(states))
        assertEquals(emptyList(), restarted.reconcile(states))  // 두 번째 조회는 할 일 없음
        assertFalse(restarted.admit(key, 10, now + day))  // 조회 뒤 늦게 온 옛 만들기
        assertEquals("tf:UP-1", NoticeLedger.key("tf_ask", "UP-1"))
    }

    @Test
    fun memoryIsDroppedAfterExpiry() = runTest {
        val store = MemoryDedupStore()
        var at = now
        val ledger = NoticeLedger(store) { at }
        ledger.admit(key, 10, now + day)
        at = now + 3 * day  // 만료 + 여유가 지남
        ledger.admit(NoticeLedger.key("notice", "cc:8"), 11, at + day)
        assertEquals(listOf("notice:cc:8"), store.saved.map { it.substringBefore('\t') })
    }
}
