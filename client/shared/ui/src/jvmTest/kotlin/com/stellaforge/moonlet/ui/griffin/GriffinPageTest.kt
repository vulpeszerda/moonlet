package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.ListAction
import com.stellaforge.moonlet.core.griffin.ModelsPage
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.OptionsPage
import com.stellaforge.moonlet.core.griffin.RenamePage
import com.stellaforge.moonlet.core.griffin.ScheduleEditPage
import com.stellaforge.moonlet.core.griffin.SchedulePage
import com.stellaforge.moonlet.ui.sdui.UiEntry
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 알파 작은 화면(DV-804): 데이터는 GET /api/cc/page, 동작은 그 route의 SDUI 액션 그대로 — 글 칸은 form으로, 돌아온 명령은 스택에. */
class GriffinPageTest {
    private class Repo(var data: GriffinPage) : GriffinRepository {
        val asked = mutableListOf<Pair<String, Map<String, String>>>()
        val ops = mutableListOf<Triple<Int, String, JsonObject>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult().also { ops += Triple(sid, name, args) }
        override suspend fun page(route: String, params: Map<String, String>) = data.also { asked += route to params }
        val redrawn = mutableListOf<Pair<JsonObject, JsonObject>>()
        override suspend fun pageWith(route: String, params: Map<String, String>, form: JsonObject, args: JsonObject) =
            data.also { redrawn += form to args }
    }

    private val actions = mutableListOf<Triple<String, JsonObject, Map<String, JsonElement>>>()
    private val ran = mutableListOf<List<JsonObject>>()
    private var reply: List<JsonObject> = emptyList()

    private fun state(repo: Repo, route: String, params: Map<String, String>) = GriffinPageState(
        repo, route, params, CoroutineScope(Dispatchers.Unconfined),
        action = { name, args, form -> actions += Triple(name, args, form); reply }, run = { ran += it })

    private fun cmd(type: String) = JsonObject(mapOf("type" to JsonPrimitive(type)))

    @Test
    fun renameFillsTheTitleOnceAndSendsItToTheOp() = runBlocking {
        val repo = Repo(GriffinPage(title = "제목 바꾸기", rename = RenamePage("README 첫 줄 읽어 줘")))
        val s = state(repo, "admin.cc/rename", mapOf("s" to "2"))
        s.load()
        assertEquals("admin.cc/rename" to mapOf("s" to "2"), repo.asked.single())
        assertEquals("README 첫 줄 읽어 줘", s.fields["title"])
        s.fields["title"] = "새 제목"
        s.load()
        assertEquals("새 제목", s.fields["title"], "다시 받아도 쓰던 글 그대로")
        s.call("rename")
        assertTrue(actions.isEmpty(), "SDUI 액션이 아니라 전용 길(DV-957)")
        assertEquals(Triple(2, "rename", JsonObject(mapOf("title" to JsonPrimitive("새 제목")))), repo.ops.single())
    }

    @Test
    fun reloadFetchesAgainAndConfirmComesFirst() = runBlocking {
        val repo = Repo(GriffinPage(title = "출근 전 서버 점검", schedule = SchedulePage()))
        val s = state(repo, "admin.cc/schedule", mapOf("id" to "2"))
        s.load()
        reply = listOf(cmd("reload"))
        s.call("pause")
        assertEquals(2, repo.asked.size, "reload는 데이터를 다시 받는다")
        assertTrue(ran.isEmpty(), "reload는 스택에 넘기지 않는다")
        val del = GriffinDo(op = "delete", args = JsonObject(mapOf("id" to JsonPrimitive(1))), confirm = "지울까요?")
        var asked: GriffinDo? = null
        s.perform(del) { asked = it }
        assertEquals(del, asked)
        assertEquals(listOf("pause"), actions.map { it.first }, "확인 전에는 안 부른다")
        s.perform(del, confirmed = true)
        assertEquals(JsonObject(mapOf("id" to JsonPrimitive(1))), actions.last().second)
    }

    @Test
    fun onlyAlphaStackDrawsTheseRoutesNatively() {
        for (route in GRIFFIN_PAGE_ROUTES) {
            assertTrue(UiEntry(route, mapOf("s" to "1"), screens = GriffinScreens).griffinPage, route)
            assertFalse(UiEntry(route, mapOf("s" to "1")).griffinPage, "기존 그리핀은 SDUI 그대로: $route")
        }
        assertFalse(UiEntry("admin.cc/nope", emptyMap(), screens = GriffinScreens).griffinPage, "옮기지 않은 화면은 SDUI")
    }

    @Test
    fun optionsSendBothChoicesAndModelsSendTheSearchWord() = runBlocking {
        val opts = Repo(GriffinPage(title = "모델·effort", options = OptionsPage(model = "opus", effort = "medium")))
        val o = state(opts, "admin.cc/options", mapOf("s" to "3"))
        o.load()
        assertEquals("opus", o.fields["model"])
        o.fields["effort"] = "high"
        o.call("options")
        // 대화 칩과 같은 길(DV-1080): SDUI 액션이 아니라 그 세션의 op/options에 두 값을 함께 — 화면은 다시 받지 않는다
        assertEquals(Triple(3, "options", JsonObject(mapOf("model" to JsonPrimitive("opus"), "effort" to JsonPrimitive("high")))), opts.ops.single())
        assertEquals(1, opts.asked.size)
        val models = Repo(GriffinPage(title = "모델 고르기", models = ModelsPage(q = "gemini")))
        val m = state(models, "admin.cc/models", mapOf("b" to "openrouter", "s" to "10", "q" to "gemini"))
        m.load()
        assertEquals("gemini", m.fields["q"])
        m.fields["q"] = "gpt"
        m.call("search")
        assertEquals(JsonPrimitive("gpt"), actions.last().third["q"])
    }

    @Test
    fun scheduleButtonsAreTheSduiActionsWithTheirArgs() = runBlocking {
        val pause = GriffinDo(op = "pause", args = JsonObject(mapOf("paused" to JsonPrimitive(false))))
        val repo = Repo(GriffinPage(title = "출근 전 서버 점검", schedule = SchedulePage(pause = ListAction("pause", "재개", pause))))
        val s = state(repo, "admin.cc/schedule", mapOf("id" to "2"))
        s.load()
        s.perform(repo.data.schedule!!.pause!!.action!!)
        assertEquals("pause" to pause.args, actions.single().first to actions.single().second)
        reply = listOf(cmd("toast"), cmd("navigate"))
        s.perform(GriffinDo(op = "run", confirm = "돌릴까요?"), confirmed = true)
        assertEquals(listOf(listOf(cmd("toast"), cmd("navigate"))), ran, "[지금 한 번]이 연 세션은 스택이 연다")
    }

    @Test
    fun scheduleFormRedrawsWithTheFormAndSavesWithDaysAsList() = runBlocking {
        val first = GriffinPage(title = "예약 고치기", scheduleEdit = ScheduleEditPage(
            form = mapOf("name" to "아침 커밋 요약", "kind" to "daily", "backend" to "claude", "model" to "opus"), daysValue = listOf("1")))
        val repo = Repo(first)
        val s = state(repo, "admin.cc/schedule/edit", mapOf("id" to "1"))
        s.load()
        assertEquals("아침 커밋 요약", s.fields["name"])
        s.fields["name"] = "저녁 요약"
        s.fields["kind"] = "weekly"
        s.lists["days"] = listOf("1", "3")
        repo.data = first.copy(scheduleEdit = first.scheduleEdit!!.copy(
            form = mapOf("name" to "아침 커밋 요약", "kind" to "weekly", "backend" to "grok", "model" to ""), daysValue = listOf("1", "3")))
        s.refresh(JsonObject(mapOf("agent" to JsonPrimitive("1"))))
        val (form, args) = repo.redrawn.single()
        assertEquals(JsonPrimitive("weekly"), form["kind"])
        assertEquals(JsonArray(listOf(JsonPrimitive("1"), JsonPrimitive("3"))), form["days"], "요일은 목록으로")
        assertEquals(JsonPrimitive("1"), args["agent"])
        assertEquals("저녁 요약", s.fields["name"], "다시 받아도 쓰던 이름 그대로")
        assertEquals("", s.fields["model"], "에이전트를 바꾸면 모델은 서버가 정한 기본으로")
        s.call("save")
        assertEquals("save", actions.single().first)
        assertEquals(JsonArray(listOf(JsonPrimitive("1"), JsonPrimitive("3"))), actions.single().third["days"])
    }
}
