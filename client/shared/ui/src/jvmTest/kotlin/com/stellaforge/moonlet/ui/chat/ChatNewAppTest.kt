package com.stellaforge.moonlet.ui.chat

import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.chat.ComposerTool
import com.stellaforge.moonlet.core.chat.ChatAgent
import com.stellaforge.moonlet.core.chat.ChatCache
import com.stellaforge.moonlet.core.chat.FileChatStore
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoChoice
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * 새 세션 화면의 앱 상태 길(DV-924, UX-173): 저장소(레포·에이전트)가 차 있으면 바로 그리고, 고르기는 서버 없이 바뀌고,
 * 브랜치 칩만 git 응답을 따로 기다린다. 응답을 일부러 붙잡거나(CompletableDeferred) 실패시켜서 본다.
 */
class ChatNewAppTest {
    private val json = Json { ignoreUnknownKeys = true }

    /** 서버 시험이 서버 글 규칙으로 쓴 모델 칩 고정본(test_new_model_labels_fixture_for_the_app). */
    private val labels = json.parseToJsonElement(javaClass.getResource("/griffin/new-model-labels.json")!!.readText()).jsonObject

    private fun tool(backend: String) = json.decodeFromJsonElement<ComposerTool>(labels.getValue(backend).jsonObject.getValue("tool"))

    private val repos = listOf(RepoChoice("1", "moonlet", "~/w/1"), RepoChoice("2", "tf", "~/w/2"), RepoChoice("3", "notes", "~/w/3"))
    private val state = GriffinState(repos = repos, backends = listOf(
        ChatAgent("claude", "Claude Code", agent = true, model = tool("claude")),
        ChatAgent("codex", "Codex", agent = true, model = tool("codex")),
        ChatAgent("bash", "bash"),
        ChatAgent("openrouter", "OpenRouter", pick = "model"),
    ))

    private fun git(branch: String) = RepoGit(git = true, top = true, here = "지금 브랜치 ${branch}에서 그대로",
        tool = ComposerTool("branch", branch, now = "레포 폴더 · $branch"))

    /** 저장소·git·열기를 테스트가 풀어 줄 때까지 붙잡는 가짜 서버. 옛 길(newSession)을 부르면 실패. */
    private class Repo(val st: GriffinState) : ChatRepository {
        val gits = mutableListOf<Pair<String, CompletableDeferred<RepoGit>>>()
        val starts = mutableListOf<StartRequest>()
        var reply: suspend (StartRequest) -> Int = { 9 }
        var states = 0
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>): ChatNew = error("옛 길을 부르면 안 된다")
        override suspend fun state() = st.also { states++ }
        override suspend fun repoGit(rid: String) = CompletableDeferred<RepoGit>().also { gits += rid to it }.await()
        override suspend fun start(request: StartRequest): Int {
            starts += request
            return reply(request)
        }
    }

    private class Ran {
        val effects = mutableListOf<List<JsonObject>>()
        val actions = mutableListOf<String>()
    }

    /** 앱을 켠 뒤 저장소를 이미 받아 둔 상태로 연다(홈이 미리 받음). */
    private fun opened(repo: Repo, ran: Ran = Ran(), params: Map<String, String> = mapOf("r" to "1"), cache: ChatCache.Handle? = null): ChatNewState {
        val store = GriffinData(repo).also { runBlocking { it.refresh() } }
        return ChatNewState(repo, params, CoroutineScope(Dispatchers.Unconfined),
            action = { name, _, _ -> ran.actions += name; emptyList() }, run = { ran.effects += it }, store = store, cache = cache)
    }

    /** 앱을 켤 때마다 새로 만드는 기기 기억(같은 폴더) — 쓰기를 기다리지 않는다. */
    private fun cache(dir: java.io.File) =
        ChatCache(FileChatStore(dir.path), CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, gap = 0, reader = Dispatchers.Unconfined)
            .apply { open("https://moonlet.test|1") }.handle()!!

    /** LEADER-972: 새 대화 화면에 쓰던 글은 화면을 나가거나 앱을 껐다 켜도 입력창에 돌아오고, 보내면 지워진다. 소속(tf 모듈 대화)과 섞이지 않는다. */
    @Test
    fun newSessionDraftComesBackAfterRestartAndGoesAwayWhenSent() {
        val dir = java.nio.file.Files.createTempDirectory("griffin-new-draft").toFile()
        val repo = Repo(state)
        opened(repo, cache = cache(dir)).text = TextFieldValue("새 대화에 쓰다 만 글")
        // 앱을 껐다 켬: 메모리가 빈 새 기억 — 화면을 만들면 디스크에서 읽어 채운다
        val again = opened(Repo(state), cache = cache(dir))
        assertEquals("새 대화에 쓰다 만 글", again.text.text)
        assertEquals("새 대화에 쓰다 만 글".length, again.text.selection.start, "커서는 글 끝")
        // 같은 실행에서 다시 열면 메모리에서 바로
        val c = cache(dir)
        opened(Repo(state), cache = c).text = TextFieldValue("고쳐 쓴 글")
        assertEquals("고쳐 쓴 글", opened(Repo(state), cache = c).text.text)
        // 다른 소속의 새 대화 화면은 따로
        assertEquals("", opened(Repo(state), params = mapOf("scope" to "tf", "target" to "DV"), cache = cache(dir)).text.text)
        // 보내면 지운다
        val sending = opened(repo, cache = cache(dir))
        assertEquals("고쳐 쓴 글", sending.text.text)
        sending.send()
        assertEquals(1, repo.starts.size)
        assertEquals("", opened(Repo(state), cache = cache(dir)).text.text, "보낸 글은 다시 돌아오지 않는다")
    }

    private fun ChatNewState.chips() = data?.composer?.tools.orEmpty().map { it.type to it.label }

    /** 확인 1: 저장소가 찼으면 서버 응답 없이 첫 프레임부터 카드·에이전트·모델 칩. 브랜치 칩만 "브랜치"로 흐림, 앱 바 로딩 원 없음. */
    @Test
    fun filledStoreDrawsAtOnceAndOnlyTheBranchChipWaits() {
        val repo = Repo(state)
        val s = opened(repo)
        val d = assertNotNull(s.data, "받기 전에 이미 그린다")
        assertEquals("moonlet", d.repoLine?.name)
        assertEquals(listOf("claude", "codex", "bash"), d.agents.map { it.id })
        assertEquals("claude", s.shownAgent)
        assertEquals(listOf("model" to "Opus 5.5 (1M) · 중간", "branch" to "브랜치"), s.chips())
        assertTrue(s.gitWaiting, "브랜치 칩만 흐리고 못 누름")
        assertFalse(s.loading || s.waiting, "앱 바 로딩 원 없음")
        assertEquals(listOf("1"), repo.gits.map { it.first }, "고른 레포 git을 따로 받는 중")
        assertEquals(1, repo.states, "열 때 서버를 다시 기다리지 않는다(홈이 미리 받은 한 번뿐)")
    }

    /** 확인 2: git 응답이 오면 칩 글이 서버 값으로, 흐림 풀림. git 아님·실패면 칩을 빼고 알림 없음. */
    @Test
    fun gitReplyFillsTheChipOrDropsIt() = runBlocking {
        val repo = Repo(state)
        val s = opened(repo)
        repo.gits.single().second.complete(git("moonlet/12 · strict"))
        assertFalse(s.gitWaiting)
        assertEquals("branch" to "moonlet/12 · strict", s.chips()[1])
        val wt = assertNotNull(s.data?.composer?.tools?.get(1)?.worktree, "에이전트 레포 맨 위 폴더 — 새 worktree 줄")
        assertEquals("새 worktree에서 시작" to ChatDo(op = "draft", args = JsonObject(mapOf("wt" to JsonPrimitive("1")))), wt.title to wt.action)

        val toasts = mutableListOf<String>()
        val failed = Repo(state)
        val f = opened(failed)
        val job = launch(Dispatchers.Unconfined) { f.toasts.collect { toasts += it } }
        failed.gits.single().second.completeExceptionally(ApiException(400, "세션 엔진이 꺼져 있어요"))
        assertEquals(listOf("model"), f.chips().map { it.first }, "실패면 칩을 뺀다")
        assertFalse(f.gitWaiting)
        assertTrue(toasts.isEmpty(), "스낵바 없음 — 브랜치는 안 골라도 보낸다")
        job.cancel()
    }

    @Test
    fun notAGitRepoHasNoBranchChip() {
        val repo = Repo(state)
        val s = opened(repo)
        repo.gits.single().second.complete(RepoGit(git = false))
        assertEquals(listOf("model"), s.chips().map { it.first })
    }

    /** 새 worktree를 골라 둔 채 레포를 바꾸면 기다리는 칩 글도 "새 worktree". 에이전트를 바꾸면 모델·노력·worktree는 처음으로. */
    @Test
    fun picksAreAppStateWithoutTheServer() {
        val repo = Repo(state)
        val ran = Ran()
        val s = opened(repo, ran)
        repo.gits.single().second.complete(git("main"))
        s.call("draft", JsonObject(mapOf("wt" to JsonPrimitive("1"))))
        assertEquals("branch" to "새 worktree", s.chips()[1])
        assertEquals("레포 폴더에서 시작", s.data?.composer?.tools?.get(1)?.worktree?.title)
        s.call("draft", JsonObject(mapOf("model" to JsonPrimitive("sonnet"), "effort" to JsonPrimitive("high"))))
        assertEquals("model" to "sonnet · 높음", s.chips()[0])
        s.pickRepo("2")
        assertEquals("branch" to "새 worktree", s.chips()[1], "기다리는 동안에도 고른 worktree 글")
        assertEquals("model" to "sonnet · 높음", s.chips()[0], "레포를 바꿔도 고른 모델 그대로")
        s.pickAgent("codex")
        assertEquals(Triple("", "", false), Triple(s.model, s.effort, s.worktree))
        assertEquals("model", s.chips()[0].first)
        assertEquals(labels.getValue("codex").jsonObject.getValue("tool").jsonObject.getValue("label").jsonPrimitive.content, s.chips()[0].second)
        assertTrue(ran.actions.isEmpty(), "고르기는 서버 액션을 부르지 않는다")
        assertEquals(1, repo.states, "고르기는 저장소를 다시 받지 않는다(홈이 미리 받은 한 번뿐)")
    }

    /**
     * UX-268 3: 같은 레포 새 대화를 다시 열면 git 응답을 기다리는 동안 그 레포의 지난 브랜치 글을 흐리게 — "브랜치" → "main"으로 폭이 튀지 않는다.
     * 처음 받는 레포는 지금처럼 "브랜치", 다른 레포의 글은 쓰지 않는다(UX-173). 새 worktree를 골랐으면 그 레포의 새 worktree 글.
     */
    @Test
    fun reopeningTheSameRepoWaitsWithItsLastBranch() {
        val repo = Repo(state)
        val store = GriffinData(repo).also { runBlocking { it.refresh() } }
        fun open(r: String) = ChatNewState(repo, mapOf("r" to r), CoroutineScope(Dispatchers.Unconfined),
            action = { _, _, _ -> emptyList() }, run = {}, store = store)
        val first = open("1")
        assertEquals("branch" to "브랜치", first.chips()[1], "처음 받는 레포")
        repo.gits.last().second.complete(git("main"))
        assertEquals("branch" to "main", first.chips()[1])

        val again = open("1")
        assertTrue(again.gitWaiting, "다시 받는 중 — 흐리게 막는다")
        assertEquals("branch" to "main", again.chips()[1], "기다리는 동안 지난 브랜치 글")
        again.pickRepo("2")
        assertEquals("branch" to "브랜치", again.chips()[1], "다른 레포는 지난 글이 없어 브랜치 — moonlet의 main을 쓰지 않는다")
        repo.gits.last().second.complete(git("dev"))
        again.call("draft", JsonObject(mapOf("wt" to JsonPrimitive("1"))))
        again.pickRepo("1")
        assertEquals("branch" to "새 worktree", again.chips()[1], "새 worktree를 골랐으면 그 레포의 새 worktree 글")
        repo.gits.last().second.complete(git("feature"))
        assertEquals("branch" to "새 worktree", again.chips()[1])
        assertEquals("feature", store.lastGit("1")?.tool?.label, "새 응답으로 지난 글을 바꾼다")
    }

    /** 확인 3: 레포를 바꾸면 카드·에이전트·모델 칩은 바로(흐림·로딩 원 없음), 브랜치 칩만 "브랜치". 늦게 온 옛 git 응답은 버린다. */
    @Test
    fun aLateGitReplyForTheOldRepoIsDropped() {
        val repo = Repo(state)
        val s = opened(repo)
        val (_, first) = repo.gits.single()
        s.pickRepo("2")
        assertEquals("tf", s.shownLine?.name)
        assertFalse(s.waiting || s.loading, "에이전트·모델 칩은 흐리지 않고 앱 바도 돌지 않는다")
        assertEquals("branch" to "브랜치", s.chips()[1])
        s.pickRepo("3")
        val (two, three) = repo.gits.drop(1).map { it.second }
        three.complete(git("notes-main"))
        first.complete(git("moonlet-main"))
        two.complete(git("tf-main"))
        assertEquals("branch" to "notes-main", s.chips()[1], "지금 고른 레포의 응답만 칩에")
        assertEquals("notes", s.data?.repoLine?.name)
    }

    /** 확인 4: git 응답 전에 보내도 막지 않고 고른 값으로 바로 연다 — 세션이 열리면 스택이 대화로 바꾼다. 같은 보내기는 같은 cid. */
    @Test
    fun sendingBeforeTheGitReplyStartsWithThePicks() {
        val repo = Repo(state)
        val ran = Ran()
        val s = opened(repo, ran, params = mapOf("r" to "1", "tf" to "LEADER-1", "title" to "이어 얘기", "p" to "https://moonlet.example/tf/LEADER-1"))
        assertEquals("https://moonlet.example/tf/LEADER-1 ", s.text.text, "링크 + 빈칸")
        s.pickRepo("2")
        s.call("draft", JsonObject(mapOf("model" to JsonPrimitive("opus"), "wt" to JsonPrimitive("1"))))
        s.files += ComposerFile("k", "shot.png", "image/png", fileId = "f1")
        s.send()
        val req = repo.starts.single()
        assertEquals(StartRequest(repoId = 2, backend = "claude", model = "opus", worktree = true, text = "https://moonlet.example/tf/LEADER-1 ",
            files = listOf("f1"), tf = "LEADER-1", title = "이어 얘기", cid = req.cid), req)
        assertTrue(!req.cid.isNullOrEmpty())
        val effects = ran.effects.single()
        assertEquals(listOf("back", "navigate"), effects.map { (it["type"] as JsonPrimitive).content })
        assertEquals("9", effects[1]["params"]?.jsonObject?.get("s")?.jsonPrimitive?.content)
        assertEquals(mapOf("r" to "2"), s.startedRow(9)?.first, "목록에 미리 얹는 줄도 고른 레포")
        assertTrue(ran.actions.isEmpty(), "옛 SDUI start를 부르지 않는다")
    }

    /** 확인 5: 열기 실패면 말풍선을 거두고 글·파일을 되돌린 뒤 서버 이유를 알림으로. */
    @Test
    fun failedStartPutsTextAndFilesBack() = runBlocking {
        val repo = Repo(state).apply { reply = { throw ApiException(400, "첫 메시지를 적거나 파일을 붙여 주세요") } }
        val s = opened(repo)
        val toasts = mutableListOf<String>()
        val job = launch(Dispatchers.Unconfined) { s.toasts.collect { toasts += it } }
        s.text = TextFieldValue("고쳐 줘")
        s.files += ComposerFile("k", "shot.png", "image/png", fileId = "f1")
        s.send()
        assertNull(s.sent)
        assertEquals("고쳐 줘", s.text.text)
        assertEquals(listOf("shot.png"), s.files.map { it.name })
        assertEquals(listOf("첫 메시지를 적거나 파일을 붙여 주세요"), toasts)
        job.cancel()
    }

    /** 앱을 막 켬(저장소 빔): 받기 전엔 뼈대(data 없음), `/api/cc/state`가 오면 그린다. r 없이 열면(최근 대화 [+ 새 대화]) 맨 위 레포. */
    @Test
    fun emptyStoreWaitsForTheStateThenDraws() = runBlocking {
        val repo = Repo(state)
        val s = ChatNewState(repo, emptyMap(), CoroutineScope(Dispatchers.Unconfined), action = { _, _, _ -> emptyList() }, run = {})
        assertNull(s.data, "뼈대")
        s.load()
        assertEquals("moonlet", s.data?.repoLine?.name)
        assertEquals("1", s.params["r"])
        assertEquals(1, repo.states)
    }

    /** 레포 없는 새 대화(b = openrouter)와 이 길이 없는 서버(state() = null)는 옛 길로 그린다. */
    @Test
    fun chatAndOldServerUseTheOldPath() = runBlocking {
        var asked = 0
        val old = ChatNew(title = "새 OpenRouter")
        val chat = object : ChatRepository by Repo(state) {
            override suspend fun newSession(params: Map<String, String>) = old.also { asked++ }
        }
        val c = ChatNewState(chat, mapOf("b" to "openrouter"), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {},
            store = GriffinData(chat).also { it.refresh() })
        assertNull(c.data, "레포 없는 대화는 앱 상태로 그리지 않는다")
        c.load()
        assertEquals("새 OpenRouter" to 1, c.data?.title to asked)
        val legacy = object : ChatRepository by Repo(state) {
            override suspend fun state() = null
            override suspend fun newSession(params: Map<String, String>) = old
        }
        val l = ChatNewState(legacy, mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> emptyList() }, {})
        l.load()
        assertEquals("새 OpenRouter", l.data?.title)
    }

    /** 브랜치 전환은 전용 길 — 알림 뒤 칩을 다시 받는다. */
    @Test
    fun switchingBranchUsesTheNewPath() = runBlocking {
        var switched: Pair<String, String>? = null
        val base = Repo(state)
        val repo = object : ChatRepository by base {
            override suspend fun switchBranch(rid: String, branch: String): String {
                switched = rid to branch
                return "레포 폴더를 $branch 브랜치로 바꿨어요"
            }
        }
        val s = ChatNewState(repo, mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined), { _, _, _ -> error("SDUI 부름") }, {},
            store = GriffinData(repo).also { it.refresh() })
        base.gits.single().second.complete(git("main"))
        val toasts = mutableListOf<String>()
        val job = launch(Dispatchers.Unconfined) { s.toasts.collect { toasts += it } }
        s.call("switch_repo", JsonObject(mapOf("op" to JsonPrimitive("switch"), "branch" to JsonPrimitive("dev"))))
        assertEquals("1" to "dev", switched)
        assertEquals(listOf("레포 폴더를 dev 브랜치로 바꿨어요"), toasts)
        assertEquals(2, base.gits.size, "칩을 다시 받는다")
        assertEquals("branch" to "main", s.chips()[1], "같은 레포라 다시 받는 동안 지금 칩 그대로(흐리지 않음)")
        job.cancel()
    }

    /** 고른 모델·노력의 칩 글·시트 글이 서버 글 규칙과 같다 — 서버가 만든 고정본의 모든 줄(Claude Code·Codex·Kimi Code·grok). */
    @Test
    fun pickedLabelsMatchTheServer() {
        assertTrue(labels.keys.containsAll(listOf("claude", "codex")), labels.keys.toString())
        var rows = 0
        for ((backend, v) in labels) {
            val base = tool(backend)
            for (row in v.jsonObject.getValue("picks").jsonArray) {
                val r = (row as JsonArray).map { it.jsonPrimitive.takeIf { p -> p.isString }?.content }
                val t = base.picked(r[0]!!, r[1]!!)
                assertEquals(listOf(r[2], r[3], r[4], r[5]), listOf(t.label, t.effortShown, t.effortLocked, t.effortBase), "$backend ${r[0]} ${r[1]}")
                rows++
            }
        }
        assertTrue(rows > 20, "$rows")
    }
}
