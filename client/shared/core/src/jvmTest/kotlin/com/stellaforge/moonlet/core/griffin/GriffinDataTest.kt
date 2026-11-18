package com.stellaforge.moonlet.core.griffin

import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoChoice
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * 그리핀 저장소(DV-928): 받기 · 웹소켓 cc 이벤트 · 아직 서버가 모르는 변경이 서로 덮지 않는다.
 * 응답이 빠르면 순서 문제가 안 보이므로 받기를 [CompletableDeferred]로 붙잡아 이벤트와 엇갈리게 한다.
 */
class GriffinDataTest {
    private fun s(id: Int, status: String = "idle", unread: Boolean = false, title: String = "세션 $id", at: Double = 1000.0 - id) =
        GriffinSummary(id, title = title, repoId = 1, repoName = "moonlet", status = status, unread = unread, updatedAt = at)

    private class Repo(var next: GriffinState) : ChatRepository {
        var calls = 0
        var hold: CompletableDeferred<Unit>? = null
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = error("안 부름")
        override suspend fun state(): GriffinState {
            calls++
            val answer = next // 물은 때의 서버 값
            hold?.await()
            return answer
        }
    }

    private fun state(seq: Long, vararg sessions: GriffinSummary) =
        GriffinState(seq = seq, repos = listOf(RepoChoice("1", "moonlet", "/m")), sessions = sessions.toList())

    private fun ids(d: GriffinData) = d.state.value!!.sessions!!.map { it.id }

    @Test
    fun eventChangesOnlyThatRowAndOlderEventsAreDropped() = runBlocking {
        val repo = Repo(state(100, s(1), s(2, unread = true)))
        val d = GriffinData(repo).also { it.refresh() }
        assertFalse(d.apply(GriffinEvent(seq = 101, sessions = listOf(s(2, status = "running")))))
        assertEquals("running", d.shown(2)!!.status)
        assertEquals("idle", d.shown(1)!!.status)
        // 받은 데이터(seq 100)보다 옛 이벤트 — 늦게 왔다. 버린다
        d.apply(GriffinEvent(seq = 99, sessions = listOf(s(1, status = "running")), gone = listOf(2)))
        assertEquals(listOf(1, 2), ids(d))
        assertEquals("idle", d.shown(1)!!.status)
        d.apply(GriffinEvent(seq = 102, gone = listOf(1)))
        assertEquals(listOf(2), ids(d))
        assertEquals(1, repo.calls)
    }

    @Test
    fun lateRefreshDoesNotOverwriteNewerEvents() = runBlocking {
        val repo = Repo(state(100, s(1), s(2, unread = true), s(3)))
        val d = GriffinData(repo).also { it.refresh() }
        // 받기를 시작한다(서버 seq 100의 데이터) → 답이 오기 전에 이벤트 둘(101: 2 읽음, 102: 3 빠짐)
        val hold = CompletableDeferred<Unit>().also { repo.hold = it }
        val job = CoroutineScope(Dispatchers.Unconfined).launch { d.refresh() }
        d.apply(GriffinEvent(seq = 101, sessions = listOf(s(2))))
        d.apply(GriffinEvent(seq = 102, gone = listOf(3)))
        hold.complete(Unit)
        job.join()
        assertEquals(listOf(1, 2), ids(d))
        assertFalse(d.shown(2)!!.unread)
        // 그 뒤 데이터(seq 102 이상)는 그대로 따른다
        repo.hold = null
        repo.next = state(103, s(1), s(2, unread = true), s(3))
        d.refresh()
        assertEquals(listOf(1, 2, 3), ids(d))
        assertTrue(d.shown(2)!!.unread)
    }

    @Test
    fun refreshStartedBeforeClearDoesNotRefill() = runBlocking {
        // #580 재현 1: 받기 시작 → 로그아웃(clear) → 옛 답 도착. 비운 저장소가 다시 차면 안 된다
        val repo = Repo(state(100, s(1), s(2)))
        val d = GriffinData(repo)
        val hold = CompletableDeferred<Unit>().also { repo.hold = it }
        val late = CoroutineScope(Dispatchers.Unconfined).async { d.refresh() }
        d.clear()
        hold.complete(Unit)
        assertNull(late.await(), "옛 답은 부른 쪽에도 주지 않는다")
        assertNull(d.state.value)
        assertFalse(d.hasSessions)
        // 그 사이 늦게 온 이벤트도 얹지 않는다(받은 데이터가 없다)
        assertFalse(d.apply(GriffinEvent(seq = 101, sessions = listOf(s(3)))))
        assertNull(d.state.value)
        // 새 세대의 받기는 그대로 반영된다
        repo.hold = null
        repo.next = state(200, s(7))
        d.refresh()
        assertEquals(listOf(7), ids(d))
    }

    @Test
    fun prefetchDoesNotStartASecondRefresh() = runBlocking {
        val repo = Repo(state(100, s(1)))
        val d = GriffinData(repo)
        val hold = CompletableDeferred<Unit>().also { repo.hold = it }
        val first = CoroutineScope(Dispatchers.Unconfined).launch { d.prefetch() }
        d.prefetch() // 홈·목록이 함께 열림 — 이미 받는 중이다
        assertEquals(1, repo.calls)
        hold.complete(Unit)
        first.join()
        assertEquals(listOf(1), ids(d))
        // 받는 중에 로그아웃하면 새 세대의 prefetch는 막히지 않는다
        val again = CompletableDeferred<Unit>().also { repo.hold = it }
        val stuck = CoroutineScope(Dispatchers.Unconfined).launch { d.refresh() } // 옛 사용자의 데이터(세션 1)를 묻는 중
        d.clear()
        repo.hold = null
        repo.next = state(200, s(9))
        d.prefetch()
        assertEquals(3, repo.calls)
        again.complete(Unit)
        stuck.join()
        assertEquals(listOf(9), ids(d), "옛 세대 받기의 답은 버린다")
    }

    @Test
    fun pendingHideSurvivesALateEventAndSettlesOnGone() = runBlocking {
        val repo = Repo(state(100, s(1), s(2)))
        val d = GriffinData(repo).also { it.refresh() }
        val c = d.hide(2)!!
        assertEquals(listOf(1), ids(d))
        // 보관 응답 전에 온, 보관 전 상태의 이벤트(2가 아직 열려 있음) — 뺀 줄이 다시 생기지 않는다
        d.apply(GriffinEvent(seq = 101, sessions = listOf(s(2, status = "running"))))
        assertEquals(listOf(1), ids(d))
        c.done()
        d.apply(GriffinEvent(seq = 102, gone = listOf(2)))
        assertEquals(listOf(1), ids(d))
        c.undo() // 이미 서버가 담았다 — 되돌릴 것이 없다
        assertEquals(listOf(1), ids(d))
    }

    @Test
    fun failedChangesGoBackAndDoneChangesFollowTheNextRefresh() = runBlocking {
        val repo = Repo(state(100, s(1), s(2)))
        val d = GriffinData(repo).also { it.refresh() }
        val hide = d.hide(1)!!
        hide.undo() // 보관 실패
        assertEquals(listOf(1, 2), ids(d))
        val title = d.retitle(2, "새 제목")!!
        assertEquals("새 제목", d.shown(2)!!.title)
        title.undo()
        assertEquals("세션 2", d.shown(2)!!.title)
        val shown = d.show(s(9, status = "closed", at = 2000.0))
        assertEquals("idle", d.shown(9)!!.status) // 보관함에서 꺼낸 줄은 열린 세션으로
        assertTrue(d.unsynced(9))
        shown.done()
        d.refresh() // 동작이 끝난 뒤 시작한 받기가 9를 모른다 — 서버를 따른다
        assertEquals(listOf(1, 2), ids(d))
        val gone = d.dropRepo(1)
        assertTrue(d.state.value!!.repos.isEmpty())
        gone.undo()
        assertEquals(1, d.state.value!!.repos.size)
    }

    @Test
    fun receiveDecodesFramesRefreshesOnReposAndResyncsOnReconnect() = runBlocking {
        val repo = Repo(state(100, s(1)))
        val d = GriffinData(repo)
        d.receive(null) // 받은 적이 없으면 다시 붙어도 받지 않는다
        assertEquals(0, repo.calls)
        d.refresh()
        d.receive(buildJsonObject {
            put("type", "cc"); put("seq", 101)
            put("sessions", kotlinx.serialization.json.JsonArray(listOf(buildJsonObject { put("id", 1); put("status", "running"); put("updated_at", 5.0) })))
        })
        assertEquals("running", d.shown(1)!!.status)
        assertEquals(1, repo.calls)
        d.receive(buildJsonObject { put("type", "cc"); put("seq", 102); put("repos", JsonPrimitive(true)) })
        assertEquals(2, repo.calls)
        d.receive(null)
        assertEquals(3, repo.calls)
        d.receive(buildJsonObject { put("type", "cc"); put("seq", "엉뚱") }) // 모르는 꼴은 버린다
        assertEquals(3, repo.calls)
    }

    @Test
    fun picksAreKeptPerRepoForSixHours() {
        var now = 1000.0
        val d = GriffinData(Repo(state(0)), now = { now })
        d.keepPicks("1", NewPicks("codex", model = "gpt-6-luna"))
        now += 3600
        d.keepPicks("1", NewPicks("codex", model = "gpt-6-luna", effort = "high"))
        assertEquals("high", d.picks("1")!!.effort)
        assertNull(d.picks("2"))
        now += GriffinData.PICKS_TTL - 3600 + 1 // 처음 고른 때부터 6시간 넘음
        assertNull(d.picks("1"))
        d.keepPicks("1", NewPicks("grok"))
        d.keepPicks("1", null)
        assertNull(d.picks("1"))
    }
}
