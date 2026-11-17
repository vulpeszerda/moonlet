package com.stellaforge.moonlet.ui.griffin

import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.griffin.ComposerSpec
import com.stellaforge.moonlet.core.griffin.GriffinBackend
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.Greeting
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.RepoChoice
import com.stellaforge.moonlet.core.griffin.RepoGit
import com.stellaforge.moonlet.core.griffin.StartRequest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * tf 모듈 대화(#571 3단계, UX-184 안 A): 소속(scope·target)을 붙여 연 새 대화는 그리핀 저장소(레포·에이전트)가 차 있어도
 * 서버 데이터(그 소속 플러그인이 칸을 채운 것)로 그리고, 보내면 소속을 실어 `POST /api/cc/sessions`로 연다.
 * 그리핀 저장소에는 얹지 않는다 — 그리핀 홈·목록에 tf 모듈 대화가 섞이지 않게.
 */
class GriffinModuleChatTest {
    private val scope = mapOf("scope" to "tf_module", "target" to "tftf:/:/DV")

    /** 서버 tf_chat.new와 같은 꼴: 안내 세 줄 · 보내기만 있는 입력창 · start = 소속. */
    private val serverNew = GriffinNew(
        title = "새 대화",
        greeting = Greeting("구축에게 물어봐요", "일할 때와 같은 규칙·모델(opus)로 답해요\n읽기만 해요 · 파일·티켓은 바꾸지 못해요", "chat"),
        composer = ComposerSpec(placeholder = "메시지를 적어요"),
        start = JsonObject(scope.mapValues { JsonPrimitive(it.value) }),
    )

    /** 그리핀 저장소가 열린 그리핀 세션을 든 상태(홈이 미리 받음). */
    private val griffin = GriffinState(repos = listOf(RepoChoice("1", "moonlet", "~/w/1")),
        backends = listOf(GriffinBackend("claude", "Claude Code", agent = true)), sessions = listOf(GriffinSummary(3, title = "그리핀 대화")))

    private inner class Repo : GriffinRepository {
        val asked = mutableListOf<Map<String, String>>()
        val starts = mutableListOf<StartRequest>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>): GriffinNew = serverNew.also { asked += params }
        override suspend fun state() = griffin
        override suspend fun repoGit(rid: String): RepoGit = error("소속 대화에는 브랜치 칩이 없다")
        override suspend fun start(request: StartRequest): Int {
            starts += request
            return 41
        }
    }

    @Test
    fun scopedNewChatDrawsServerDataAndStartsWithScopeOutsideTheGriffinStore() = runBlocking {
        val repo = Repo()
        val store = GriffinData(repo).also { it.refresh() }
        val effects = mutableListOf<List<JsonObject>>()
        val actions = mutableListOf<String>()
        val s = GriffinNewState(repo, scope, CoroutineScope(Dispatchers.Unconfined), action = { name, _, _ -> actions += name; emptyList() },
            run = { effects += it }, store = store)
        assertNull(s.data, "그리핀 저장소가 차 있어도 그리핀 새 세션(레포 줄·에이전트 칩)으로 그리지 않는다")
        s.load()
        val d = s.data!!
        assertEquals(listOf(scope), repo.asked, "서버 데이터를 소속을 실어 받는다")
        assertEquals("구축에게 물어봐요", d.greeting?.title)
        assertNull(d.repoLine)
        assertTrue(d.agents.isEmpty() && d.composer.attach == null && d.composer.tools == null && d.composer.plus.isEmpty(), "[+]·칩 없음")

        s.text = TextFieldValue("요즘 뭐 해?")
        s.send()
        val req = repo.starts.single()
        assertEquals(StartRequest(text = "요즘 뭐 해?", cid = req.cid, scope = "tf_module", target = "tftf:/:/DV"), req)
        assertTrue(actions.isEmpty(), "옛 SDUI start를 부르지 않는다")
        assertEquals(listOf("back", "navigate"), effects.single().map { (it["type"] as JsonPrimitive).content }, "세션이 열리면 스택이 대화로 바꾼다")
        assertEquals("41", effects.single()[1]["params"]?.jsonObject?.get("s")?.jsonPrimitive?.content)
        assertEquals(listOf(3), store.state.value?.sessions?.map { it.id }, "그리핀 저장소에 tf 모듈 대화를 얹지 않는다")
        assertNull(s.startedRow(41), "그리핀 세션 목록에 미리 얹을 줄도 없다")
    }
}
