package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.SheetItem
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * 앱이 저장소 요약으로 만든 홈·세션 목록(GriffinRows, DV-928)이 같은 순간의 서버 목록 응답(GET /api/cc/list v=4)과 같다.
 * 고정본 list-parity.json은 서버 시험 test_cc_store.py::test_list_parity_fixture_for_the_app이 쓴다 — 서버 줄 글 규칙이 바뀌면 거기서 먼저 걸린다.
 */
class GriffinRowsTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val fixture = json.parseToJsonElement(javaClass.getResource("/griffin/list-parity.json")!!.readText()).jsonObject
    private val now = fixture["now"]!!.jsonPrimitive.content.toDouble()

    private fun check(part: JsonObject): Int {
        val st = json.decodeFromJsonElement<GriffinState>(part["state"]!!)
        val lists = part["lists"]!!.jsonArray
        for (case in lists) {
            val params = json.decodeFromJsonElement<Map<String, String>>(case.jsonObject["params"]!!)
            val server = json.decodeFromJsonElement<GriffinList>(case.jsonObject["list"]!!)
            assertEquals(server, griffinListFrom(st, params, now), "params=$params")
        }
        return lists.size
    }

    @Test
    fun appRowsAreTheServerRows() {
        assertEquals(7, check(fixture))
        // 줄 글 갈래가 고정본에 다 있다: 예약 실행 · backend · worktree · 채팅 비용 · 에러 · 안 읽음 · 진행 중 · 제목 없음 · 보관 수
        val home = json.decodeFromJsonElement<GriffinList>(fixture["lists"]!!.jsonArray[0].jsonObject["list"]!!)
        val details = home.sessions.map { it.detail } + home.repos.map { it.detail }
        listOf("예약 실행", "grok", "worktree", "$0.012", "보관 1개", "OpenRouter 채팅").forEach { w -> assertTrue(details.any { w in it }, w) }
        assertTrue(home.sessions.map { it.state }.toSet() == setOf("running", "unread", "done", "error"))
        assertTrue(home.sessions.any { it.title == "세션 31" })
    }

    @Test
    fun emptyAndOffEnginesToo() {
        check(fixture["empty"]!!.jsonObject)
        check(fixture["off"]!!.jsonObject)
    }

    @Test
    fun homeSheetManageCardEndsWithTheArchiveForAllRepos() {
        // LEADER-885: '관리' 카드 끝에 통합 보관함 — 레포가 없어도 늘, r·b 없이 연다
        val archive = SheetItem("archive", "보관함", "모든 레포에서 보관한 대화를 봐요", GriffinDo(route = "admin.cc/archive"))
        for (part in listOf(fixture, fixture["empty"]!!.jsonObject)) {
            val home = griffinHome(json.decodeFromJsonElement<GriffinState>(part["state"]!!), now)
            assertEquals(archive, home.menu.last().last())
        }
    }

    @Test
    fun moneyAndElapsedLikeTheServer() {
        assertEquals(listOf("$0", "$0.012", "$0.0008", "$1.50", "$12.00"), listOf(0.0, 0.0123, 0.0008, 1.5, 12.0).map(::money))
        assertEquals(listOf("", "방금", "1분 전", "59분 전", "1시간 전", "1일 전"),
            listOf(null, 1000.0 - 59, 1000.0 - 60, 1000.0 - 3599, 1000.0 - 3600, 1000.0 - 86400).map { elapsedLabel(it, 1000.0) })
    }
}
