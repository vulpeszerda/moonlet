package com.stellaforge.moonlet.ui.griffin

import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.SessionRow
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.chat.Undo
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.chat.ChatListState
import com.stellaforge.moonlet.ui.chat.ChatNewState
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * 홈·세션 목록이 앱 저장소를 읽는다(DV-928, DV-922 2단계). 응답이 빠르면 낙관적 반영이 안 보이므로 서버 동작을 붙잡거나 실패시켜서 본다:
 * 새로 연 세션 줄이 바로 생기는지 · 보관·다시 시작 실패 때 되돌아오는지 · 늦게 온 옛 이벤트가 새 상태를 덮지 않는지 ·
 * 다른 세션이 턴을 도는 동안 목록이 전체를 다시 받지 않는지(요청 수). 데이터는 서버 시험이 쓴 저장소 고정본(list-parity.json).
 */
class GriffinStoreListTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val fixture = json.parseToJsonElement(javaClass.getResource("/griffin/list-parity.json")!!.readText()).jsonObject
    private val now = fixture["now"]!!.jsonPrimitive.content.toDouble()
    private val base = json.decodeFromJsonElement<GriffinState>(fixture["state"]!!)

    /** 가짜 서버: 저장소 데이터(state)·목록(list — 보관함만)·동작(op·start). [hold]면 동작 응답을 붙잡는다. */
    private inner class Repo : ChatRepository {
        var st = base
        var states = 0
        var lists = 0
        val ops = mutableListOf<String>()
        var hold: CompletableDeferred<Unit>? = null
        var fail: String? = null
        var archived = listOf<SessionRow>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun state(): GriffinState = st.also { states++ }
        override suspend fun list(params: Map<String, String>, q: String): ChatList {
            lists++
            return ChatList(title = "보관함", sessions = archived)
        }
        override suspend fun newSession(params: Map<String, String>): ChatNew = error("옛 길을 부르면 안 된다")
        override suspend fun repoGit(rid: String) = RepoGit()
        override suspend fun start(request: StartRequest): Int = 77
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += "$name:$sid"
            hold?.await()
            fail?.let { throw ApiException(500, it) }
            return when (name) {
                "archive" -> OpResult("보관했어요", Undo(action = ChatDo(op = "reopen")))
                else -> OpResult()
            }
        }
    }

    private val job = SupervisorJob()
    private val scope = CoroutineScope(Dispatchers.Unconfined + job)
    private val topics = MutableSharedFlow<Set<String>>(extraBufferCapacity = 64)

    @AfterTest
    fun stop() = job.cancel()

    /** 앱을 켠 뒤 저장소를 받아 둔 상태. 목록은 화면에 보이는 것처럼 [ChatListState.run]을 돌린다(저장소가 바뀌면 다시 그림). */
    private fun opened(repo: Repo): Pair<GriffinData, (Map<String, String>) -> ChatListState> {
        val store = GriffinData(repo, now = { now }).also { runBlocking { it.refresh() } }
        return store to { params -> ChatListState(repo, params, scope, store = store, now = { now }).also { st -> scope.launch { st.run(topics) } } }
    }

    private fun ids(st: ChatListState) = st.rows(st.data!!).map { it.id }

    @Test
    fun listsDrawFromTheStoreWithoutAskingTheServer() {
        val repo = Repo()
        val (_, list) = opened(repo)
        val home = list(emptyMap())
        val repo1 = list(mapOf("r" to "1"))
        assertEquals(griffinHome(base, now), home.data, "홈은 저장소로 만든 목록 그대로")
        assertEquals(listOf("moonlet", "image-gen"), home.data!!.repos.map { it.name })
        assertTrue(ids(repo1).isNotEmpty() && repo1.data!!.sessions.all { s -> base.sessions!!.first { it.id == s.id }.repoId == 1 })
        assertEquals(1 to 0, repo.states to repo.lists, "열 때 받은 저장소 한 번뿐, 목록은 묻지 않는다")
    }

    @Test
    fun archiveHidesAtOnceAndComesBackWhenItFails() = runBlocking {
        val repo = Repo()
        val (store, list) = opened(repo)
        val home = list(emptyMap())
        val repo1 = list(mapOf("r" to "1"))
        val sid = repo1.data!!.sessions.first { it.swipe != null }.id
        repo.hold = CompletableDeferred()
        repo.fail = "엔진이 바빠요"
        repo1.op(sid, "archive", JsonObject(emptyMap()))
        assertFalse(sid in ids(repo1), "응답 전에 세션 목록에서 빠진다")
        assertFalse(sid in ids(home), "같은 저장소라 홈 최근 대화에서도 빠진다")
        // 응답을 기다리는 사이, 보관 전 상태의 이벤트가 늦게 온다 — 뺀 줄이 다시 생기지 않는다
        store.apply(com.stellaforge.moonlet.core.griffin.GriffinEvent(seq = base.seq + 1, sessions = listOf(base.sessions!!.first { it.id == sid })))
        assertFalse(sid in ids(repo1))
        repo.hold!!.complete(Unit)
        assertTrue(sid in ids(repo1), "실패하면 같은 자리로 돌아온다")
        assertEquals(ids(list(mapOf("r" to "1"))), ids(repo1))
        assertEquals(1, repo1.returned[sid], "밀어서 보관이면 민 줄도 제자리로")
        assertEquals(1 to 0, repo.states to repo.lists, "되돌릴 때도 서버 목록을 다시 받지 않는다")
    }

    @Test
    fun archiveSucceedsThenTheEventConfirmsAndUndoPutsItBack() = runBlocking {
        val repo = Repo()
        val (store, list) = opened(repo)
        val repo1 = list(mapOf("r" to "1"))
        val before = ids(repo1)
        val sid = before.first { id -> repo1.data!!.sessions.first { it.id == id }.swipe != null }
        repo1.op(sid, "archive", JsonObject(emptyMap()))
        store.apply(com.stellaforge.moonlet.core.griffin.GriffinEvent(seq = base.seq + 2, gone = listOf(sid)))
        assertFalse(sid in ids(repo1))
        repo1.op(sid, "reopen", JsonObject(emptyMap())) // 알림의 [되돌리기]
        assertEquals(before, ids(repo1), "되돌리면 같은 자리(마지막 활동 순)")
        assertEquals(listOf("archive:$sid", "reopen:$sid"), repo.ops)
        assertEquals(1 to 0, repo.states to repo.lists)
    }

    @Test
    fun reopenFromTheArchiveShowsInTheSessionListAtOnceAndGoesAwayIfItFails() = runBlocking {
        val repo = Repo()
        val (_, list) = opened(repo)
        val repo1 = list(mapOf("r" to "1"))
        val closed = GriffinSummary(40, title = "보관했던 대화", repoId = 1, repoName = "moonlet", status = "closed", updatedAt = now - 7200)
        repo.archived = listOf(sessionItem(closed, now).copy(summary = closed))
        val archive = list(mapOf("r" to "1", "archive" to "1")) // 보관함은 지금처럼 그때 묻는다
        assertEquals(listOf(40), ids(archive))
        assertEquals(1, repo.lists)
        repo.hold = CompletableDeferred()
        repo.fail = "다시 시작하지 못했어요"
        archive.op(40, "reopen", JsonObject(mapOf("from" to JsonPrimitive("archive"))))
        assertEquals(emptyList(), ids(archive), "보관함에서 바로 빠진다")
        assertTrue(40 in ids(repo1), "세션 목록에는 바로 생긴다")
        assertEquals("done", repo1.data!!.sessions.first { it.id == 40 }.state, "보관함 요약(closed)을 열린 세션처럼 그린다")
        repo.hold!!.complete(Unit)
        assertFalse(40 in ids(repo1), "실패하면 세션 목록에서 다시 빠진다")
        assertEquals(listOf(40), ids(archive), "보관함에는 돌아온다")
    }

    @Test
    fun reopenFromTheArchiveDoesNotReloadTheArchive() = runBlocking {
        val repo = Repo()
        val (_, list) = opened(repo)
        val repo1 = list(mapOf("r" to "1"))
        val closed = GriffinSummary(40, title = "보관했던 대화", repoId = 1, repoName = "moonlet", status = "closed", updatedAt = now - 7200)
        repo.archived = listOf(sessionItem(closed, now).copy(summary = closed))
        val archive = list(mapOf("r" to "1", "archive" to "1"))
        val lists = repo.lists
        archive.op(40, "reopen", JsonObject(mapOf("from" to JsonPrimitive("archive"))))
        assertEquals(emptyList(), ids(archive))
        assertTrue(40 in ids(repo1))
        assertEquals(lists, repo.lists, "다시 시작 뒤 보관함·목록 다시 받기 0(DV-957)")
    }

    @Test
    fun reopenFromTheArchiveOfAllReposShowsInThatRepoList() = runBlocking {
        // 통합 보관함(r·b 없음, LEADER-885)에서 [다시 시작] — 요약이 전역 저장소에 얹혀 그 레포 목록·홈 최근 대화에 바로 생긴다
        val repo = Repo()
        val (_, list) = opened(repo)
        val home = list(emptyMap())
        val repo1 = list(mapOf("r" to "1"))
        val repo2 = list(mapOf("r" to "2"))
        val closed = GriffinSummary(41, title = "보관했던 이미지 작업", repoId = 2, repoName = "image-gen", status = "closed", updatedAt = now - 7200)
        repo.archived = listOf(sessionItem(closed, now).let { it.copy(detail = "image-gen · ${it.detail}", summary = closed) })
        val archive = list(mapOf("archive" to "1"))
        assertEquals(listOf(41), ids(archive))
        archive.op(41, "reopen", JsonObject(mapOf("from" to JsonPrimitive("archive"))))
        assertEquals(emptyList(), ids(archive), "보관함에서 바로 빠진다")
        assertTrue(41 in ids(repo2), "그 레포(image-gen) 세션 목록에 바로 생긴다")
        assertFalse(41 in ids(repo1), "다른 레포 목록에는 없다")
        assertTrue(41 in ids(home), "홈 최근 대화에도")
        assertEquals(listOf("reopen:41"), repo.ops)
    }

    @Test
    fun newSessionRowIsThereAsSoonAsTheSessionOpens() = runBlocking {
        val repo = Repo()
        val (store, list) = opened(repo)
        val home = list(emptyMap())
        val repo1 = list(mapOf("r" to "1"))
        val new = ChatNewState(repo, mapOf("r" to "1"), scope, action = { _, _, _ -> emptyList() }, run = {}, store = store)
        new.text = TextFieldValue("목록 깜빡임 고쳐 줘\n둘째 줄")
        new.send()
        val row = assertNotNull(repo1.data!!.sessions.firstOrNull(), "세션 목록 맨 위")
        assertEquals(77 to "목록 깜빡임 고쳐 줘", row.id to row.title)
        assertEquals("방금", row.detail)
        assertEquals("running", row.state)
        val top = home.data!!.sessions.first()
        assertEquals(77 to "moonlet · 방금", top.id to top.detail, "홈 최근 대화 맨 위에도(레포 이름 · 방금)")
        assertTrue(home.unsynced(77), "서버 줄이 오기 전에는 [⋮]를 쓰지 않는다")
        // 서버 요약이 cc 이벤트로 오면 그 줄로(제목은 서버가 지은 것)
        store.apply(com.stellaforge.moonlet.core.griffin.GriffinEvent(seq = base.seq + 1, sessions = listOf(
            GriffinSummary(77, title = "목록 깜빡임 고치기", repoId = 1, repoName = "moonlet", status = "running", updatedAt = now))))
        assertEquals("목록 깜빡임 고치기", repo1.data!!.sessions.first().title)
        assertFalse(home.unsynced(77))
        assertEquals(1 to 0, repo.states to repo.lists, "세션을 연 뒤에도 목록을 다시 받지 않는다")
    }

    /** 다른 세션이 턴을 도는 동안(엔진 이벤트마다 ui 알림 admin.cc + cc 이벤트): 목록은 다시 받지 않고, 바뀐 줄만 고쳐진다. */
    @Test
    fun otherSessionsTurningDoNotRefetchTheList() = runBlocking {
        val repo = Repo()
        val (store, list) = opened(repo)
        val home = list(emptyMap())
        val repo2 = list(mapOf("r" to "2"))
        val turning = base.sessions!!.first { it.repoId == 2 && it.status != "running" }
        repeat(20) { i ->
            topics.emit(setOf("admin.cc", "admin.cc:s:${turning.id}"))
            store.receive(buildJsonObject {
                put("type", "cc"); put("seq", base.seq + 1 + i)
                put("sessions", buildJsonArray {
                    add(json.encodeToJsonElement(GriffinSummary.serializer(), turning.copy(status = if (i < 19) "running" else "idle", unread = i == 19, updatedAt = now - 1)))
                })
            })
            if (i == 0) assertEquals("running", repo2.data!!.sessions.first { it.id == turning.id }.state, "그 줄만 바로 진행 중")
        }
        val row = repo2.data!!.sessions.first()
        assertEquals(turning.id to "unread", row.id to row.state, "턴이 끝나면 맨 위·안 읽음")
        assertEquals("image-gen · 방금", home.data!!.sessions.first { it.id == turning.id }.detail)
        assertEquals(1 to 0, repo.states to repo.lists, "알림 20번 동안 서버 요청 0번(처음 저장소 받기 하나뿐)")
        topics.emit(setOf(ServerUiRepository.ALL_TOPICS))
        assertEquals(1 to 0, repo.states to repo.lists)
    }

    /** 레포별 마지막 에이전트(1단계에서 빠진 것): 고르고 닫았다 다시 열면 그 에이전트·모델로, 보내면 잊는다. */
    @Test
    fun newSessionRemembersThePicksPerRepoUntilSent() = runBlocking {
        val repo = Repo()
        val (store, _) = opened(repo)
        fun open(r: String) = ChatNewState(repo, mapOf("r" to r), scope, action = { _, _, _ -> emptyList() }, run = {}, store = store)
        val first = open("1")
        val agents = first.data!!.agents.map { it.id }
        assertEquals(agents.first(), first.shownAgent)
        val other = agents.first { it != agents.first() }
        first.pickAgent(other)
        first.call("draft", JsonObject(mapOf("effort" to JsonPrimitive("high"))))
        val again = open("1")
        assertEquals(other to "high", again.shownAgent to again.effort, "닫았다 다시 열어도 그 레포는 고른 것으로")
        assertEquals(agents.first(), open("2").shownAgent, "다른 레포는 첫 에이전트")
        again.text = TextFieldValue("시작")
        again.send()
        assertEquals(agents.first() to "", open("1").let { it.shownAgent to it.effort }, "보내면 잊는다")
    }
}
