package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.AskCard
import com.stellaforge.moonlet.core.griffin.BranchChoice
import com.stellaforge.moonlet.core.griffin.ComposerSpec
import com.stellaforge.moonlet.core.griffin.ComposerTool
import com.stellaforge.moonlet.core.griffin.GriffinHead
import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.LiveTurn
import com.stellaforge.moonlet.core.griffin.ModelChoice
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.OptionsPage
import com.stellaforge.moonlet.core.griffin.StateDot
import com.stellaforge.moonlet.core.griffin.StrictSwitch
import com.stellaforge.moonlet.core.griffin.Waiting
import com.stellaforge.moonlet.core.griffin.WaitingItem
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.realtime.ConnectionState
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.yield
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 대화 화면 동작을 누르자마자 반영하고 실패하면 되돌린다(DV-1080 — LEADER-799 4단계).
 * 가짜 서버가 응답을 붙잡거나(CompletableDeferred) 실패시켜서, 동작마다 누른 직후 · 실패 · 늦게 온 옛 응답·받기 · 다시 받기 수 · 폴링을 본다.
 */
class GriffinOptimisticOpTest {
    private val modelTool = ComposerTool(
        type = "model", label = "Opus · 중간", model = "opus", effort = "medium",
        choices = listOf(ModelChoice("", "기본", efforts = listOf("", "medium", "high"), resolved = "Opus"),
            ModelChoice("opus", "Opus", efforts = listOf("", "medium", "high")), ModelChoice("sonnet", "Sonnet", efforts = listOf("", "high"))),
        efforts = mapOf("" to "기본", "medium" to "중간", "high" to "높음"),
    )
    private val branchTool = ComposerTool(
        type = "branch", label = "moonlet/3", now = "worktree에서 일해요",
        branches = listOf(BranchChoice("moonlet/3", current = true), BranchChoice("main")), strict = StrictSwitch(on = false),
    )

    /** 답하는 중인 세션 3: [중지] · 지금 턴 · 질문 하나 · 대기 글 둘 · 모델·브랜치 칩. */
    private val running = GriffinView(
        id = 3, title = "정렬 고치기", subtitle = "답하는 중", status = StateDot("답하는 중", "live"), stoppable = true,
        live = LiveTurn(), asks = listOf(AskCard(7, kind = "choice", choices = listOf("예", "아니요"))),
        waiting = Waiting(listOf(WaitingItem(1, "첫째"), WaitingItem(2, "둘째"))),
        composer = ComposerSpec(stop = true, queues = true, tools = listOf(modelTool, branchTool)), refresh = 5, topics = listOf("admin.cc:s:3"), seq = 40,
    )

    /** 서버가 동작 뒤 줄 바뀐 상태(멈춘 세션). */
    private val stopped = GriffinHead(
        title = "정렬 고치기", subtitle = "쉬는 중", status = StateDot("쉬는 중", "idle"), stoppable = false, live = null, asks = running.asks,
        composer = running.composer.copy(stop = false, queues = false),
    )

    private class Repo(var view: GriffinView) : GriffinRepository {
        val ops = mutableListOf<Pair<String, JsonObject>>()
        var views = 0
        /** 동작 응답 — 붙잡아 두었다가 시험이 끝내거나 실패시킨다. */
        val replies = ArrayDeque<CompletableDeferred<OpResult>>()
        /** 받기 응답 — null이면 바로 [view]. */
        var viewGate: CompletableDeferred<GriffinView>? = null

        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView {
            views++
            return viewGate?.await() ?: view
        }

        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name to args
            return CompletableDeferred<OpResult>().also { replies += it }.await()
        }
    }

    private fun session(repo: Repo, connection: MutableStateFlow<ConnectionState>? = null) =
        GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined), connection = connection)

    private fun args(vararg kv: Pair<String, Any>) = JsonObject(kv.associate { (k, v) -> k to if (v is Int) JsonPrimitive(v) else JsonPrimitive(v.toString()) })

    private suspend fun loaded(repo: Repo) = session(repo).also { it.load() }

    @Test
    fun stopHidesAtOnceAndSettlesFromTheReplyWithoutRefetch() = runBlocking {
        val repo = Repo(running)
        val s = loaded(repo)
        assertEquals(1, repo.views)
        s.op("stop")
        // 응답 전: [중지]가 이미 사라졌다
        assertFalse(s.view!!.stoppable)
        assertFalse(s.view!!.composer.stop)
        repo.replies.removeFirst().complete(OpResult(toast = "중지했어요", state = stopped))
        assertEquals("쉬는 중", s.view!!.subtitle)
        assertEquals(null, s.view!!.live)
        assertEquals(1, repo.views, "동작 뒤 세션 전체 다시 받기 0")
        assertEquals(running.seq, s.view!!.seq, "대화 줄·seq는 그대로 — 바뀐 줄은 세션 주제 알림으로")
    }

    @Test
    fun failedOpRestoresAndToasts() = runBlocking {
        val repo = Repo(running)
        val s = loaded(repo)
        val toasts = mutableListOf<String>()
        val watch = launch(Dispatchers.Unconfined) { s.events.collect { if (it is GriffinEvent.Toast) toasts += it.message } }
        s.op("stop")
        assertFalse(s.view!!.stoppable)
        repo.replies.removeFirst().completeExceptionally(ApiException(503, "세션 엔진이 꺼져 있어요"))
        assertTrue(s.view!!.stoppable, "실패하면 되돌린다")
        assertTrue(s.view!!.composer.stop)
        assertEquals(listOf("세션 엔진이 꺼져 있어요"), toasts)
        assertEquals(1, repo.views)
        watch.cancelAndJoin()
    }

    @Test
    fun answerAndDismissDropTheAskAtOnce() = runBlocking {
        val repo = Repo(running)
        val s = loaded(repo)
        s.op("answer", args("ask" to 7, "choice" to "예"))
        assertTrue(s.view!!.asks.isEmpty(), "답하기 입력창이 바로 보통 입력창으로")
        repo.replies.removeFirst().completeExceptionally(ApiException(400, "이미 답한 질문이에요"))
        assertEquals(listOf(7), s.view!!.asks.map { it.id }, "실패하면 질문이 돌아온다")
        // 직접 쓴 답이 비면 서버가 거절한다 — 먼저 빼지 않는다
        s.op("answer", args("ask" to 7, "free" to 1, "text" to " "))
        assertEquals(1, s.view!!.asks.size)
        repo.replies.removeFirst().complete(OpResult())
        s.op("dismiss", args("ask" to 7))
        assertTrue(s.view!!.asks.isEmpty())
        repo.replies.removeFirst().complete(OpResult(state = stopped.copy(asks = emptyList(), waiting = running.waiting)))
        assertTrue(s.view!!.asks.isEmpty())
        // [취소]: 그 대기 글이 바로 빠진다
        s.cancelWaiting(2)
        assertEquals(listOf(1), s.view!!.waiting!!.items.map { it.id })
    }

    @Test
    fun chipsChangeAtOnce() = runBlocking {
        val repo = Repo(running)
        val s = loaded(repo)
        fun tool(type: String) = s.view!!.composer.tools!!.single { it.type == type }
        s.op("options", args("model" to "sonnet", "effort" to ""))
        assertEquals("Sonnet", tool("model").label)
        assertEquals("sonnet", tool("model").model, "시트 체크도 고른 모델")
        s.op("options", args("effort" to "high"))
        assertEquals("Sonnet · 높음", tool("model").label)
        s.op("git", args("op" to "switch", "branch" to "main"))
        assertEquals("main", tool("branch").label)
        assertEquals(listOf(false, true), tool("branch").branches.map { it.current })
        s.op("strict", args("r" to 1, "on" to "1"))
        assertEquals("main · strict", tool("branch").label)
        assertTrue(tool("branch").strict!!.on)
        // 결과를 모르는 동작(새 worktree)은 먼저 바꾸지 않는다
        s.op("git", args("op" to "worktree"))
        assertEquals("main · strict", tool("branch").label)
        assertEquals(1, repo.views)
    }

    @Test
    fun lateOldReplyOrFetchDoesNotOverwriteNewerState() = runBlocking {
        val repo = Repo(running)
        val s = loaded(repo)
        fun label() = s.view!!.composer.tools!!.single { it.type == "model" }.label
        s.op("options", args("effort" to "high")) // 첫째
        s.op("options", args("effort" to "")) // 둘째 — 첫째 응답 전에
        assertEquals("Opus", label())
        // 첫째 응답이 늦게 온다(높음) — 둘째(기본)를 덮지 않는다
        val first = running.composer.copy(tools = listOf(modelTool.copy(label = "Opus · 높음", effort = "high"), branchTool))
        repo.replies.removeFirst().complete(OpResult(state = stopped.copy(composer = first)))
        assertEquals("Opus", label())
        // 응답 전에 시작한 받기(옛 칩 '중간')가 끝나도 먼저 바꾼 것을 덮지 않는다
        repo.viewGate = CompletableDeferred()
        val fetch = launch(Dispatchers.Unconfined) { s.load() }
        val second = running.composer.copy(tools = listOf(modelTool.copy(label = "Opus", effort = ""), branchTool))
        repo.replies.removeFirst().complete(OpResult(state = stopped.copy(composer = second)))
        repo.viewGate!!.complete(running)
        fetch.join()
        assertEquals("Opus", label(), "응답 전에 시작한 받기(옛 상태)가 늦게 와도 덮지 않는다")
        // 응답 뒤에 시작한 받기는 서버를 따른다
        repo.viewGate = null
        repo.view = running.copy(composer = second)
        s.load()
        assertEquals("Opus", label())
        repo.view = running
        s.load()
        assertEquals("Opus · 중간", label(), "그 뒤 받기는 서버 그대로(먼저 바꾼 것은 걷힘)")
    }

    @Test
    fun oldServerWithoutStateStillRefetches() = runBlocking {
        val repo = Repo(running)
        val s = loaded(repo)
        s.op("stop")
        repo.view = running.copy(stoppable = false, composer = running.composer.copy(stop = false))
        repo.replies.removeFirst().complete(OpResult(toast = "중지했어요"))
        assertEquals(2, repo.views, "state가 없으면(옛 서버·엔진에 못 닿음) 지금처럼 다시 받는다")
        assertFalse(s.view!!.stoppable)
        assertTrue(s.view!!.asks.isNotEmpty(), "다시 받은 서버 값 그대로")
    }

    @Test
    fun pollsOnlyWhileTheSocketIsDown() = runBlocking {
        val repo = Repo(running.copy(refresh = 1))
        val connection = MutableStateFlow(ConnectionState.Connected)
        val s = session(repo, connection)
        val job = launch(Dispatchers.Default) { s.run(MutableSharedFlow()) }
        withTimeout(5_000) { while (repo.views < 1) yield() }
        delay(2_300)
        assertEquals(1, repo.views, "웹소켓이 붙어 있으면 refresh 폴링 0")
        connection.value = ConnectionState.Disconnected
        withTimeout(5_000) { while (repo.views < 3) delay(50) }
        connection.value = ConnectionState.Connected
        delay(1_200) // 돌던 기다림 하나가 끝날 때까지
        val settled = repo.views
        delay(2_300)
        assertEquals(settled, repo.views, "다시 붙으면 폴링이 멈춘다")
        job.cancelAndJoin()
    }

    @Test
    fun optionsPageSendsTheChipOpAndRevertsOnFailure() = runBlocking {
        var reply: CompletableDeferred<OpResult> = CompletableDeferred()
        val ops = mutableListOf<Pair<String, JsonObject>>()
        var pages = 0
        val repo = object : GriffinRepository {
            override suspend fun view(sid: Int, pages: Int, since: Int?) = running
            override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = reply.await().also { ops += name to args }
            override suspend fun page(route: String, params: Map<String, String>) =
                GriffinPage(options = OptionsPage(model = "opus", effort = "medium")).also { pages++ }
        }
        val chat = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined)).also { it.load() }
        val page = GriffinPageState(repo, "admin.cc/options", mapOf("s" to "3"), CoroutineScope(Dispatchers.Unconfined),
            action = { _, _, _ -> error("SDUI 액션이 아니라 대화 동작 op/options") }, run = {}, sessions = { listOf(chat) })
        page.load()
        page.fields["effort"] = "high"
        page.call("options")
        reply.completeExceptionally(ApiException(400, "effort는 low·medium·high·xhigh·max 중 하나예요"))
        assertEquals("medium", page.fields["effort"], "실패하면 칩을 되돌린다")
        reply = CompletableDeferred()
        page.fields["effort"] = "high"
        page.call("options")
        val after = running.composer.copy(tools = listOf(modelTool.copy(label = "Opus · 높음", effort = "high"), branchTool))
        reply.complete(OpResult(toast = "다음 턴부터 바뀌어요", state = stopped.copy(composer = after)))
        assertEquals("high", page.fields["effort"])
        assertEquals("Opus · 높음", chat.view!!.composer.tools!!.first().label, "아래 대화 입력창 칩도 응답 상태로 — 대화를 다시 받지 않는다")
        assertEquals(1, pages, "작은 화면도 다시 받지 않는다")
        assertEquals(listOf("options"), ops.map { it.first })
    }
}
