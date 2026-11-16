package com.stellaforge.moonlet.core.griffin

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 서버 목록을 그대로 그리는 목록(보관함·옛 서버)의 계정 공통 먼저 바꾼 것(#581): 목록이 여럿이어도 변경은 한 번만 두고,
 * 각 목록은 자기가 받은 서버 줄과 받기 차례 번호로 얹어 그린다. 동작 전에 시작한 늦은 받기는 변경을 덮지 않는다.
 */
class GriffinRowChangesTest {
    private fun row(id: Int, title: String = "세션 $id") = SessionRow(id, title)
    private val open = listOf(row(1), row(2), row(3))
    private val r1 = mapOf("r" to "1")
    private val arch = mapOf("r" to "1", "archive" to "1")
    private fun ids(rows: List<SessionRow>) = rows.map { it.id }

    @Test
    fun hideStaysUntilListFetchedAfterDoneEvenIfLateAnswerStillHasRow() {
        val c = GriffinRowChanges()
        val before = c.begin() // 보관 전에 시작한 받기(늦게 온다 — 서버 줄에 2가 아직 있다)
        val m = c.hide(row(2), archive = false, where = r1, before = 3)
        m.done()
        assertEquals(listOf(1, 3), ids(GriffinRowChanges.rows(c.state.value, open, r1, before)), "늦은 옛 답이 뺀 줄을 되살리지 않는다")
        assertEquals(listOf(1, 3), ids(GriffinRowChanges.rows(c.state.value, open, emptyMap(), before)), "같은 세션을 보이는 다른 목록(홈)도 같이 뺀다")
        val after = c.begin()
        assertEquals(listOf(1, 2, 3), ids(GriffinRowChanges.rows(c.state.value, open, r1, after)), "동작이 끝난 뒤 시작한 받기는 서버를 따른다")
    }

    @Test
    fun archiveScopeAndOpenScopeDoNotMix() {
        val c = GriffinRowChanges()
        val seen = c.begin()
        c.hide(row(9), archive = true)
        c.show(row(9), r1)
        assertEquals(listOf(9, 1, 2, 3), ids(GriffinRowChanges.rows(c.state.value, open, r1, seen)), "다시 시작 → 그 레포 목록 맨 위")
        assertEquals(emptyList(), ids(GriffinRowChanges.rows(c.state.value, listOf(row(9)), arch, seen)), "보관함에서는 빠진다")
        assertEquals(listOf(1, 2, 3), ids(GriffinRowChanges.rows(c.state.value, open, mapOf("r" to "2"), seen)), "다른 레포 목록에는 얹지 않는다")
        // 서버가 9를 열린 목록에 내도 보관함의 빼기가 열린 목록 줄을 지우지 않는다
        assertEquals(listOf(9, 1, 2, 3), ids(GriffinRowChanges.rows(c.state.value, listOf(row(9)) + open, r1, seen)))
    }

    @Test
    fun reshowPutsRowBackInPlaceAndUndoRestores() {
        val c = GriffinRowChanges()
        val seen = c.begin()
        c.hide(row(2), archive = false, where = r1, before = 3).done()
        val back = c.reshow(2)!!
        assertEquals(listOf(1, 2, 3), ids(GriffinRowChanges.rows(c.state.value, open - row(2), r1, seen)), "되돌리기는 같은 자리(3 위)")
        back.undo()
        assertEquals(listOf(1, 3), ids(GriffinRowChanges.rows(c.state.value, open - row(2), r1, seen)), "되돌리기가 실패하면 서버대로")
        assertNull(c.reshow(2), "한 번 되돌린 줄은 다시 쓰지 않는다")
    }

    @Test
    fun startedRowGoesToRepoListAndHomeTogether() {
        val c = GriffinRowChanges()
        val seen = c.begin()
        c.show(row(7, "새"), r1).done()
        c.show(row(7, "새").copy(detail = "moonlet · 방금"), emptyMap()).done()
        assertEquals(7, GriffinRowChanges.rows(c.state.value, open, r1, seen).first().id)
        assertEquals("moonlet · 방금", GriffinRowChanges.rows(c.state.value, open, emptyMap(), seen).first().detail, "홈 줄은 홈 모양으로")
        assertTrue(c.unsynced(c.state.value, 7, open, seen))
    }

    @Test
    fun titleFailsBackAndRepoDrop() {
        val c = GriffinRowChanges()
        val seen = c.begin()
        val t = c.retitle(2, "새 제목")
        assertEquals("새 제목", GriffinRowChanges.rows(c.state.value, open, arch, seen)[1].title, "보관함 줄 제목도 같이")
        t.undo()
        assertEquals("세션 2", GriffinRowChanges.rows(c.state.value, open, r1, seen)[1].title)
        c.dropRepo(5)
        assertEquals(listOf(4), GriffinRowChanges.repos(c.state.value, listOf(RepoRow(4), RepoRow(5)), seen).map { it.id })
    }

    @Test
    fun clearOnLogoutDropsChangesAndIgnoresLateResults() {
        val c = GriffinRowChanges()
        val seen = c.begin()
        val m = c.hide(row(2), archive = false)
        c.clear()
        m.done()
        m.undo()
        assertEquals(listOf(1, 2, 3), ids(GriffinRowChanges.rows(c.state.value, open, r1, seen)), "로그아웃 뒤에는 앞 계정의 변경이 없다")
        assertTrue(c.state.value.isEmpty())
    }

    @Test
    fun dataClearAlsoClearsRowChanges() {
        val d = GriffinData(object : GriffinRepository {
            override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
            override suspend fun op(sid: Int, name: String, args: kotlinx.serialization.json.JsonObject): OpResult = error("안 부름")
        })
        d.rows.retitle(1, "앞 계정")
        d.clear()
        assertTrue(d.rows.state.value.isEmpty(), "계정 전환(로그아웃)에 함께 비운다")
    }
}
