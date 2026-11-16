package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.ScheduleEditPage
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 예약 폼 미리 보기의 응답 순서(#583): 칩 A의 느린 응답이 칩 B 뒤에 와도 B가 남는다. 같은 인자라도 바뀐 칸 값으로 다시 묻고,
 * 끊은 미리 보기의 agent=1은 이어 싣는다. 미리 본 뒤의 알림 갱신은 칸 값을 실어 고른 것을 되돌리지 않는다.
 */
class GriffinPageOrderTest {
    /** 부를 때마다 줄을 하나 세우고, 테스트가 [answer]로 그 줄의 응답을 정한다. 끊겨도 응답은 끝까지 기다린다(늦은 응답 흉내). */
    private class Repo : GriffinRepository {
        class Call(val form: JsonObject?, val args: JsonObject?, val reply: CompletableDeferred<GriffinPage> = CompletableDeferred())
        val calls = mutableListOf<Call>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun page(route: String, params: Map<String, String>) = wait(Call(null, null))
        override suspend fun pageWith(route: String, params: Map<String, String>, form: JsonObject, args: JsonObject) = wait(Call(form, args))
        private suspend fun wait(c: Call): GriffinPage {
            calls += c
            return withContext(NonCancellable) { c.reply.await() }
        }
    }

    private fun page(kind: String) = GriffinPage(title = "예약 고치기", scheduleEdit = ScheduleEditPage(form = mapOf("name" to "요약", "kind" to kind)))

    private fun state(repo: Repo) = GriffinPageState(
        repo, "admin.cc/schedule/edit", mapOf("id" to "1"), CoroutineScope(Dispatchers.Unconfined),
        action = { _, _, _ -> emptyList() }, run = {})

    @Test
    fun slowPreviewOfAnEarlierChipDoesNotOverwriteTheLaterChip() = runBlocking {
        val repo = Repo()
        val s = state(repo)
        CoroutineScope(Dispatchers.Unconfined).launch { s.load() }
        repo.calls[0].reply.complete(page("daily"))
        assertEquals("daily", s.fields["kind"])

        // A 고름 → B 고름(같은 인자) → B 응답 → A 응답
        s.fields["kind"] = "weekly"
        s.refresh()
        s.fields["kind"] = "monthly"
        s.refresh()
        assertEquals(3, repo.calls.size, "같은 인자라도 바뀐 칸 값으로 다시 묻는다")
        assertEquals(JsonPrimitive("monthly"), repo.calls[2].form!!["kind"])
        repo.calls[2].reply.complete(page("monthly"))
        repo.calls[1].reply.complete(page("weekly"))
        assertEquals("monthly", s.data?.scheduleEdit?.form?.get("kind"), "늦게 온 A 응답이 B를 덮지 않는다")
        assertEquals("monthly", s.fields["kind"])
    }

    @Test
    fun cutPreviewCarriesAgentDefaultsAndLaterRefreshKeepsTheChoice() = runBlocking {
        val repo = Repo()
        val s = state(repo)
        CoroutineScope(Dispatchers.Unconfined).launch { s.load() }
        repo.calls[0].reply.complete(page("daily"))

        // 에이전트를 바꾸고(agent=1) 응답 전에 칩을 또 고른다 — 끊은 미리 보기의 agent=1을 잃지 않는다
        s.refresh(JsonObject(mapOf("agent" to JsonPrimitive("1"))))
        s.fields["kind"] = "weekly"
        s.refresh()
        assertEquals(JsonPrimitive("1"), repo.calls[2].args!!["agent"])
        repo.calls[2].reply.complete(page("weekly"))
        repo.calls[1].reply.complete(page("daily"))
        // 다음 미리 보기에는 agent=1이 다시 실리지 않는다(끝난 미리 보기의 인자는 비운다)
        s.refresh()
        assertEquals(null, repo.calls[3].args!!["agent"])
        repo.calls[3].reply.complete(page("weekly"))

        // 미리 본 뒤 알림 갱신: 칸 값을 실어 묻고, 그보다 먼저 시작한 미리 보기의 늦은 응답은 버린다
        s.fields["kind"] = "monthly"
        s.refresh()
        CoroutineScope(Dispatchers.Unconfined).launch { s.load() }
        assertEquals(JsonPrimitive("monthly"), repo.calls[5].form!!["kind"], "다시 받기도 지금 칸 값으로")
        repo.calls[5].reply.complete(page("monthly"))
        repo.calls[4].reply.complete(page("weekly"))
        assertEquals("monthly", s.data?.scheduleEdit?.form?.get("kind"))
    }
}
