package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.AddedRepo
import com.stellaforge.moonlet.core.griffin.ClosePage
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.RenamePage
import com.stellaforge.moonlet.core.griffin.RepoChoice
import com.stellaforge.moonlet.core.griffin.RepoGit
import com.stellaforge.moonlet.core.griffin.RepoItem
import com.stellaforge.moonlet.core.griffin.ReposPage
import com.stellaforge.moonlet.core.griffin.Undo
import com.stellaforge.moonlet.core.network.ApiException
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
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
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * 그리핀 3단계(DV-957, DV-922 설계 "3"): 작은 화면 동작이 누르자마자 반영되고 실패하면 되돌아오는지.
 * 응답이 빠르면 안 보이니 가짜 서버가 응답을 붙잡거나([CompletableDeferred]) 실패시킨다. 동작마다:
 * 누른 직후(응답 전) 반영 · 실패 때 되돌림과 알림 · 늦게 온 옛 응답이 새 상태를 덮지 않음 · 동작 뒤 다시 받기 요청 0.
 * 데이터는 서버 시험이 쓴 저장소 고정본(list-parity.json — 실제 cc_view.state_data 출력).
 */
class GriffinSmallActionsTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val fixture = json.parseToJsonElement(javaClass.getResource("/griffin/list-parity.json")!!.readText()).jsonObject
    private val now = fixture["now"]!!.jsonPrimitive.content.toDouble()
    private val base = json.decodeFromJsonElement<GriffinState>(fixture["state"]!!)
    private val sid = base.sessions!!.first().id
    private val oldTitle = base.sessions!!.first().title.orEmpty()

    /** 가짜 서버. 받기 요청 수(states·lists·pages·views)를 센다. [gates]의 이름(동작 이름 또는 제목)이 있으면 그 응답을 붙잡는다. */
    private inner class Repo : GriffinRepository {
        var st = base
        var states = 0
        var lists = 0
        var pages = 0
        var views = 0
        val ops = mutableListOf<Triple<String, Int, JsonObject>>()
        val gates = mutableMapOf<String, CompletableDeferred<Unit>>()
        var fail: String? = null
        var page = GriffinPage()
        var pageGate: CompletableDeferred<GriffinPage>? = null
        var viewTitle = oldTitle
        var viewGate: CompletableDeferred<Unit>? = null
        val deletes = mutableListOf<Int>()
        val adds = mutableListOf<Pair<String, String>>()

        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView {
            views++
            val title = viewTitle
            viewGate?.await()
            return GriffinView(id = sid, title = title)
        }
        override suspend fun state(): GriffinState {
            states++
            val got = st
            gates["state"]?.await()
            return got
        }
        override suspend fun list(params: Map<String, String>, q: String): GriffinList {
            lists++
            return GriffinList()
        }
        override suspend fun newSession(params: Map<String, String>): GriffinNew = error("옛 길을 부르면 안 된다")
        override suspend fun page(route: String, params: Map<String, String>): GriffinPage {
            pages++
            return pageGate?.await() ?: page
        }
        override suspend fun repoGit(rid: String) = RepoGit()
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += Triple(name, sid, args)
            val title = (args["title"] as? JsonPrimitive)?.content
            (gates[title ?: name] ?: gates[name])?.await()
            fail?.let { throw ApiException(400, it) }
            return when (name) {
                // 엔진 rename처럼 공백을 하나로·40자까지 다듬은 제목
                "rename" -> OpResult("제목을 바꿨어요", session = base.sessions!!.first { it.id == sid }.copy(title = title!!.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ").take(40)))
                "archive" -> OpResult("보관했어요", Undo(action = GriffinDo(op = "reopen")))
                else -> OpResult()
            }
        }
        override suspend fun addRepo(path: String, name: String): AddedRepo {
            adds += path to name
            gates["add"]?.await()
            fail?.let { throw ApiException(400, it) }
            return AddedRepo(RepoChoice("99", name.ifEmpty { path.substringAfterLast('/') }, path), "‘${name.ifEmpty { path.substringAfterLast('/') }}’를 등록했어요")
        }
        override suspend fun deleteRepo(rid: Int) {
            deletes += rid
            gates["delete"]?.await()
            fail?.let { throw ApiException(400, it) }
        }
    }

    private val job = SupervisorJob()
    private val scope = CoroutineScope(Dispatchers.Unconfined + job)
    private val topics = MutableSharedFlow<Set<String>>(extraBufferCapacity = 64)

    @AfterTest
    fun stop() = job.cancel()

    private fun store(repo: Repo) = GriffinData(repo, now = { now }).also { runBlocking { it.refresh() } }

    private fun home(repo: Repo, store: GriffinData) =
        GriffinListState(repo, emptyMap(), scope, store = store, now = { now }, deleteRepo = repo::deleteRepo).also { st -> scope.launch { st.run(topics) } }

    private class Page(val state: GriffinPageState, val left: MutableList<Unit>, val notes: MutableList<String>, val via: MutableList<Triple<Int, JsonObject, Int>>)

    private fun page(
        repo: Repo, route: String, params: Map<String, String>, store: GriffinData? = null,
        sessions: List<GriffinSession> = emptyList(), via: Boolean = true,
    ): Page {
        val left = mutableListOf<Unit>()
        val notes = mutableListOf<String>()
        val vias = mutableListOf<Triple<Int, JsonObject, Int>>()
        val st = GriffinPageState(repo, route, params, scope, action = { name, _, _ -> error("옛 SDUI 액션 $name 을 부르면 안 된다") }, run = {},
            sessions = { sessions }, store = store, leave = { left += Unit }, notify = { notes += it },
            archiveVia = { s, a, n -> vias += Triple(s, a, n); via })
        runBlocking { st.load() }
        return Page(st, left, notes, vias)
    }

    private fun title(store: GriffinData) = store.shown(sid)?.title

    // ── 제목 바꾸기 ──

    @Test
    fun renameShowsAtOnceClosesAndSettlesToTheServerTitle() {
        val repo = Repo().also { it.page = GriffinPage(title = "제목 바꾸기", rename = RenamePage(oldTitle)) }
        val store = store(repo)
        val home = home(repo, store)
        val session = GriffinSession(repo, sid, scope).also { runBlocking { it.load() } }
        val p = page(repo, "admin.cc/rename", mapOf("s" to "$sid"), store, sessions = listOf(session))
        val gate = CompletableDeferred<Unit>().also { repo.gates["rename"] = it }
        val (states, lists, views) = Triple(repo.states, repo.lists, repo.views)
        p.state.fields["title"] = "  새   제목  "
        p.state.call("rename")
        // 누른 직후(응답 전): 목록 줄·대화 상단 바가 이미 새 제목, 화면은 바로 닫힌다
        assertEquals("새   제목", title(store))
        assertEquals("새   제목", home.rows(home.data!!).first { it.id == sid }.title)
        assertEquals("새   제목", session.title)
        assertEquals(1, p.left.size, "누르자마자 닫는다")
        assertEquals(listOf(Triple("rename", sid, JsonObject(mapOf("title" to JsonPrimitive("새   제목"))))), repo.ops, "전용 길 op/rename")
        gate.complete(Unit)
        // 응답: 서버가 다듬은 제목으로 맞추고 알림(스택 알림 — 화면은 닫혔다)
        assertEquals("새 제목", title(store))
        assertEquals("새 제목", session.title)
        assertEquals(listOf("제목을 바꿨어요"), p.notes)
        assertEquals(Triple(states, lists, views), Triple(repo.states, repo.lists, repo.views), "동작 뒤 목록·화면 다시 받기 요청 0")
    }

    @Test
    fun renameFailureRestoresTheOldTitleAndTells() {
        val repo = Repo().also { it.fail = "" }
        val store = store(repo)
        val home = home(repo, store)
        val session = GriffinSession(repo, sid, scope).also { runBlocking { it.load() } }
        val gate = CompletableDeferred<Unit>().also { repo.gates["rename"] = it }
        val p = page(repo, "admin.cc/rename", mapOf("s" to "$sid"), store, sessions = listOf(session))
        p.state.fields["title"] = "실패할 제목"
        p.state.call("rename")
        assertEquals("실패할 제목", title(store))
        gate.complete(Unit)
        assertEquals(oldTitle, title(store), "실패하면 옛 제목으로")
        assertEquals(oldTitle, session.title)
        assertEquals(listOf("제목을 바꾸지 못했어요. 다시 해 주세요"), p.notes, "이유가 없으면 기본 글")
    }

    @Test
    fun lateOldRenameAnswerDoesNotOverwriteTheNewTitle() {
        val repo = Repo()
        val store = store(repo)
        val home = home(repo, store)
        val first = CompletableDeferred<Unit>().also { repo.gates["A"] = it }
        val second = CompletableDeferred<Unit>().also { repo.gates["B"] = it }
        page(repo, "admin.cc/rename", mapOf("s" to "$sid"), store).state.also { it.fields["title"] = "A" }.call("rename")
        page(repo, "admin.cc/rename", mapOf("s" to "$sid"), store).state.also { it.fields["title"] = "B" }.call("rename")
        assertEquals("B", title(store))
        second.complete(Unit)
        first.complete(Unit) // 옛 답(A)이 늦게 온다
        assertEquals("B", title(store), "늦게 온 옛 응답이 새 제목을 덮지 않는다")
    }

    @Test
    fun sessionTitleIsNotOverwrittenByALoadThatStartedBefore() {
        val repo = Repo()
        val session = GriffinSession(repo, sid, scope).also { runBlocking { it.load() } }
        repo.viewGate = CompletableDeferred()
        scope.launch { session.load() } // 옛 제목으로 받는 중
        val guess = session.retitle("새 제목")
        guess.settle("새 제목")
        repo.viewGate!!.complete(Unit)
        assertEquals("새 제목", session.title, "그 전에 시작한 받기(옛 제목)가 덮지 않는다")
        repo.viewGate = null
        repo.viewTitle = "새 제목"
        runBlocking { session.load() }
        assertEquals("새 제목", session.title)
        assertEquals("새 제목", session.view?.title, "그 뒤 받기가 오면 서버 제목을 따른다")
    }

    @Test
    fun blankTitleStaysOnThePageAndAsksTheServer() {
        val repo = Repo()
        var asked = false
        val st = GriffinPageState(repo, "admin.cc/rename", mapOf("s" to "$sid"), scope,
            action = { _, _, _ -> asked = true; throw ApiException(400, "제목을 적어 주세요") }, run = {}, leave = { error("닫으면 안 된다") })
        st.fields["title"] = "  "
        st.call("rename")
        assertTrue(asked, "빈 제목은 옛 길 — 서버 이유를 이 화면에")
    }

    // ── 보관(세션 보관 화면 · 세션 메뉴 화면) ──

    @Test
    fun closePageHandsArchiveToTheListBelow() {
        val repo = Repo().also { it.page = GriffinPage(close = ClosePage(intro = "x")) }
        val keep = JsonObject(mapOf("worktree" to JsonPrimitive("keep")))
        val remove = JsonObject(mapOf("worktree" to JsonPrimitive("remove")))
        page(repo, "admin.cc/close", mapOf("s" to "$sid", "from" to "list")).also { it.state.call("archive", keep) }.via.single().let {
            assertEquals(Triple(sid, keep, 1), it, "목록 시트에서 왔으면 목록까지 하나")
        }
        page(repo, "admin.cc/close", mapOf("s" to "$sid", "from" to "session")).also { it.state.call("archive", remove) }.via.single().let {
            assertEquals(Triple(sid, remove, 2), it, "대화 [⋮]에서 왔으면 대화 화면까지 둘")
        }
        page(repo, "admin.cc/menu", mapOf("s" to "$sid")).also { it.state.call("archive") }.via.single().let {
            assertEquals(Triple(sid, JsonObject(emptyMap()), 1), it, "세션 메뉴 화면은 하나")
        }
        assertTrue(repo.ops.isEmpty(), "맡기면 이 화면은 서버를 부르지 않는다(그 목록이 부른다)")
    }

    @Test
    fun listArchiveCarriesTheWorktreeChoiceHidesAtOnceAndReturnsOnFailure() {
        val repo = Repo()
        val store = store(repo)
        val home = home(repo, store)
        val (states, lists) = repo.states to repo.lists
        val gate = CompletableDeferred<Unit>().also { repo.gates["archive"] = it }
        val remove = JsonObject(mapOf("worktree" to JsonPrimitive("remove")))
        home.op(sid, "archive", remove)
        assertFalse(home.rows(home.data!!).any { it.id == sid }, "응답 전에 줄이 빠진다")
        assertEquals(Triple("archive", sid, remove), repo.ops.single(), "고른 worktree를 싣는다")
        gate.complete(Unit)
        assertFalse(home.rows(home.data!!).any { it.id == sid })
        assertEquals(states to lists, repo.states to repo.lists, "다시 받기 0")
        // 실패하면 돌아오고 알린다
        val repo2 = Repo().also { it.fail = "엔진 오류" }
        val store2 = store(repo2)
        val home2 = home(repo2, store2)
        val toasts = mutableListOf<String>()
        scope.launch { home2.events.collect { if (it is GriffinListEvent.Toast) toasts += it.message } }
        val gate2 = CompletableDeferred<Unit>().also { repo2.gates["archive"] = it }
        home2.op(sid, "archive", remove)
        assertFalse(home2.rows(home2.data!!).any { it.id == sid })
        gate2.complete(Unit)
        assertTrue(home2.rows(home2.data!!).any { it.id == sid }, "실패하면 줄이 돌아온다")
        assertEquals(listOf("엔진 오류"), toasts)
    }

    // ── 레포 관리 화면 [빼기]·[추가] ──

    private fun reposPage(): GriffinPage = GriffinPage(title = "레포 관리", repos = ReposPage("안내", base.repos.map {
        RepoItem(it.id.toInt(), it.name, it.path, GriffinDo(op = "delete", args = JsonObject(mapOf("id" to JsonPrimitive(it.id.toInt())))))
    }))

    @Test
    fun reposPageDeleteRemovesAtOnceAndReturnsOnFailure() {
        val repo = Repo().also { it.page = reposPage() }
        val store = store(repo)
        val p = page(repo, "admin.cc/repos", emptyMap(), store)
        val target = base.repos.first().id.toInt()
        val pages = repo.pages
        val gate = CompletableDeferred<Unit>().also { repo.gates["delete"] = it }
        p.state.call("delete", JsonObject(mapOf("id" to JsonPrimitive(target))))
        assertFalse(p.state.data!!.repos!!.items.any { it.id == target }, "응답 전에 그 줄이 빠진다")
        assertFalse(store.state.value!!.repos.any { it.id == "$target" }, "홈 레포 탭(저장소)에서도")
        assertEquals(listOf(target), repo.deletes, "전용 길 DELETE /api/cc/repos/{id}")
        repo.fail = "도는 세션이 있어요"
        gate.complete(Unit)
        assertEquals(base.repos.map { it.id.toInt() }, p.state.data!!.repos!!.items.map { it.id }, "실패하면 같은 자리로 돌아온다")
        assertTrue(store.state.value!!.repos.any { it.id == "$target" })
        assertEquals(pages, repo.pages, "다시 받기 0")
    }

    @Test
    fun reposPageLoadThatStartedBeforeDeleteDoesNotBringTheRowBack() {
        val repo = Repo().also { it.page = reposPage() }
        val p = page(repo, "admin.cc/repos", emptyMap())
        val target = base.repos.first().id.toInt()
        val stale = CompletableDeferred<GriffinPage>()
        repo.pageGate = stale
        scope.launch { p.state.load() } // 빼기 전에 시작한 받기(그 줄이 아직 있음)
        p.state.call("delete", JsonObject(mapOf("id" to JsonPrimitive(target))))
        stale.complete(reposPage())
        assertFalse(p.state.data!!.repos!!.items.any { it.id == target }, "늦게 온 옛 응답이 뺀 줄을 되살리지 않는다")
        repo.pageGate = null
        repo.page = reposPage().let { it.copy(repos = it.repos!!.copy(items = it.repos!!.items.filter { i -> i.id != target })) }
        runBlocking { p.state.load() }
        assertFalse(p.state.data!!.repos!!.items.any { it.id == target })
    }

    @Test
    fun reposPageAddPutsTheRepoInWithoutReloading() {
        val repo = Repo().also { it.page = reposPage() }
        val store = store(repo)
        val p = page(repo, "admin.cc/repos", emptyMap(), store)
        val (pages, states) = repo.pages to repo.states
        p.state.fields["path"] = "/Users/stella/workspace/notes"
        p.state.call("add")
        assertEquals(listOf("/Users/stella/workspace/notes" to ""), repo.adds)
        assertEquals("notes", p.state.data!!.repos!!.items.last().name)
        assertEquals("‘notes’ 레포를 목록에서 뺄까요? 폴더는 그대로예요.", p.state.data!!.repos!!.items.last().delete?.confirm, "서버 줄과 같은 확인 글")
        assertTrue(store.state.value!!.repos.any { it.id == "99" }, "홈 레포 탭에도 바로")
        assertEquals("", p.state.fields["path"], "칸을 비운다")
        assertEquals(pages to states, repo.pages to repo.states, "다시 받기 0")
    }

    // ── 레포 추가 시트(홈·새 세션) ──

    @Test
    fun repoAdderPutsTheRepoInTheStoreAndAnOlderRefreshDoesNotDropIt() = runBlocking {
        val repo = Repo()
        val store = store(repo)
        val states = repo.states
        val stale = CompletableDeferred<Unit>().also { repo.gates["state"] = it }
        scope.launch { store.refresh() } // 추가 전에 시작한 받기(새 레포 없음)
        val (message, rid) = repoAdder(repo, store).add("/Users/stella/workspace/notes", "")
        assertEquals("‘notes’를 등록했어요" to "99", message to rid)
        assertTrue(store.state.value!!.repos.any { it.id == "99" }, "받은 레포를 저장소에 바로 얹는다")
        stale.complete(Unit)
        assertTrue(store.state.value!!.repos.any { it.id == "99" }, "늦게 온 옛 받기가 새 레포를 덮지 않는다")
        assertEquals(states + 1, repo.states, "추가는 다시 받지 않는다(센 것은 미리 시작한 받기 하나)")
        repo.gates.remove("state")
        repo.st = base.copy(repos = base.repos + RepoChoice("99", "notes", "/Users/stella/workspace/notes"))
        store.refresh()
        assertEquals(1, store.state.value!!.repos.count { it.id == "99" }, "서버 데이터가 담으면 하나만")
    }
}
