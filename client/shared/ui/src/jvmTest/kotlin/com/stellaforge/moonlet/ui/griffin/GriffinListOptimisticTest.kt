package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ComposerSpec
import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinRowChanges
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.SessionRow
import com.stellaforge.moonlet.core.griffin.Undo
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.EncodedImageFormat

/**
 * 그리핀 목록의 낙관적 업데이트(집주인 지시 LEADER-779, 명세 UX-156 → DV-887): 서버 답보다 화면을 먼저 바꾸고 답이 오면 맞춘다.
 * - 새 세션: start가 세션 번호를 돌려준 때 목록 맨 위에 임시 줄 → 서버가 늦어도 돌아오면 이미 있다 → 서버 줄이 오면 key가 같아 제자리에서 글만 바뀐다.
 * - 보관하기([⋮]): 누르자마자 뺀다. 실패하면 되돌리고 서버 이유(없으면 "보관하지 못했어요. 다시 해 주세요").
 * - 되돌리기는 같은 자리에, 보관함 [다시 시작]은 보관함에서 빼고 세션 목록 맨 위에.
 * 데이터는 서버가 가짜 엔진으로 낸 세션 목록(resources/griffin/list-repo1.json). 연속 그림은 build/griffin-optimistic/(PR·결과 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinListOptimisticTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val repo1 = json.decodeFromString(GriffinList.serializer(), javaClass.getResource("/griffin/list-repo1.json")!!.readText())
    private val base = repo1.sessions.filter { it.state != "running" }.ifEmpty { repo1.sessions }
    private val old = base + listOf(31 to "설정 화면 글자 크기 맞춰 줘", 32 to "로그인 오류 원인 찾아 줘").map { (id, t) ->
        base.first().copy(id = id, title = t, state = "done", action = GriffinDo("admin.cc/session", mapOf("s" to "$id")))
    }

    /** 서버가 새로 연 세션 줄(제목은 서버가 지은 것). */
    private val serverNew = old.first().copy(id = 99, title = "목록 깜빡임 고치기", detail = "방금 · 답을 만드는 중", state = "running",
        action = GriffinDo("admin.cc/session", mapOf("s" to "99")))

    private class Repo(var sessions: List<SessionRow>, val base: GriffinList) : GriffinRepository {
        val calls = mutableListOf<String>()
        var fail: String? = null
        var slow: CompletableDeferred<Unit>? = null
        var hold: CompletableDeferred<Unit>? = null
        var archived = emptyList<SessionRow>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun list(params: Map<String, String>, q: String): GriffinList {
            val answer = if ("archive" in params) archived else sessions // 물은 때의 서버 값
            slow?.await()
            return base.copy(sessions = answer)
        }
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            calls += "$name:$sid"
            hold?.await()
            fail?.let { throw ApiException(500, it) }
            return when (name) {
                "archive" -> {
                    archived = sessions.filter { it.id == sid } + archived
                    sessions = sessions.filter { it.id != sid }
                    OpResult("보관했어요", Undo(action = GriffinDo(op = "reopen", args = JsonObject(mapOf("s" to JsonPrimitive(sid))))))
                }
                "reopen" -> {
                    val back = args["s"]?.jsonPrimitive?.int ?: sid
                    sessions = archived.filter { it.id == back } + sessions
                    archived = archived.filter { it.id != back }
                    OpResult("보관을 되돌렸어요")
                }
                else -> OpResult()
            }
        }
    }

    private val scope = CoroutineScope(Dispatchers.Unconfined)

    /** 계정 공통 먼저 바꾼 것(#581) — 이 시험의 모든 목록·제목 바꾸기 화면이 이것 하나를 함께 쓴다. */
    private val changes = GriffinRowChanges()

    private fun state(repo: Repo, params: Map<String, String> = mapOf("r" to "1")) =
        GriffinListState(repo, params, scope, changes = changes).also { runBlocking { it.load() } }

    private fun ids(st: GriffinListState) = st.rows(st.data!!).map { it.id }

    /** 새 세션 화면이 세션을 열었다([GriffinNewState.opened]의 옛 서버 길) — 그 목록에 얹고, 목록은 돌아오면 조용히 다시 받는다. */
    private fun started(st: GriffinListState, row: SessionRow) {
        changes.show(row, st.params).done()
        scope.launch { st.load() }
    }

    /** 새 세션 화면이 만들 임시 줄(GriffinNewState.startedRow와 같은 값). */
    private fun tempRow(sid: Int) = SessionRow(sid, "목록이 새 세션 뒤에 깜빡여요", detail = "방금", state = "running",
        action = GriffinDo(route = GRIFFIN_SESSION_ROUTE, params = mapOf("s" to "$sid")))

    @Test
    fun newSessionRowIsOnTopBeforeServerKnowsAndServerRowReplacesItInPlace() {
        val repo = Repo(old, repo1)
        val st = state(repo)
        repo.sessions = listOf(serverNew) + old
        repo.slow = CompletableDeferred()
        started(st, tempRow(99))
        assertEquals(listOf(99) + old.map { it.id }, ids(st), "서버 답 전에 맨 위에 있다")
        assertTrue(st.unsynced(99), "서버 줄이 오기 전에는 [⋮]를 쓰지 않는다")
        repo.slow!!.complete(Unit)
        repo.slow = null
        assertEquals(listOf(99) + old.map { it.id }, ids(st), "서버 답 뒤에도 같은 자리")
        assertEquals("목록 깜빡임 고치기", st.rows(st.data!!).first().title, "글은 서버 것으로")
        assertFalse(st.unsynced(99))
    }

    @Test
    fun failedListKeepsTempRowAndServerWithoutItDropsIt() {
        val repo = object : GriffinRepository by Repo(old, repo1) {
            var broken = false
            override suspend fun list(params: Map<String, String>, q: String) =
                if (broken) throw ApiException(503, "잠깐 연결이 안 돼요") else repo1.copy(sessions = old)
        }
        val st = GriffinListState(repo, mapOf("r" to "1"), scope, changes = changes)
        runBlocking { st.load() }
        repo.broken = true
        started(st, tempRow(99))
        assertEquals(99, ids(st).first(), "목록 받기가 실패해도 임시 줄은 남는다")
        repo.broken = false
        runBlocking { st.load() }
        assertFalse(99 in ids(st), "세션을 연 뒤 받은 서버 목록에 없으면 서버를 따른다")
    }

    @Test
    fun archiveRemovesRowAtOnceAndUndoPutsItBackInPlace() {
        val repo = Repo(old, repo1)
        val st = state(repo)
        val target = old[1].id
        repo.hold = CompletableDeferred()
        st.op(target, "archive", JsonObject(emptyMap()))
        assertFalse(target in ids(st), "응답 전에 뺀다")
        repo.hold!!.complete(Unit)
        repo.hold = null
        assertEquals(old.map { it.id } - target, ids(st))
        repo.slow = CompletableDeferred()
        st.op(target, "reopen", JsonObject(mapOf("s" to JsonPrimitive(target))))
        assertEquals(old.map { it.id }, ids(st), "되돌리기는 응답 전에 같은 자리에")
        repo.slow!!.complete(Unit)
    }

    @Test
    fun failedArchivePutsRowBackWithServerReasonOrFallback() = runBlocking {
        for ((reason, shown) in listOf("이미 보관한 세션이에요" to "이미 보관한 세션이에요", "" to "보관하지 못했어요. 다시 해 주세요")) {
            val repo = Repo(old, repo1).apply { fail = reason }
            val st = state(repo)
            st.op(old[0].id, "archive", JsonObject(emptyMap()))
            assertEquals(old.map { it.id }, ids(st), "실패하면 줄이 돌아온다")
            val e = withTimeout(2_000) { st.events.first() }
            assertEquals(shown, (e as GriffinListEvent.Toast).message)
        }
    }

    @Test
    fun reopenFromArchiveMovesRowToSessionListTop() {
        val repo = Repo(old, repo1)
        val list = state(repo)
        list.op(old[2].id, "archive", JsonObject(emptyMap()))
        val arch = state(repo, mapOf("r" to "1", "archive" to "1"))
        assertEquals(listOf(old[2].id), ids(arch))
        repo.slow = CompletableDeferred()
        arch.op(old[2].id, "reopen", JsonObject(mapOf("from" to JsonPrimitive("archive"))))
        assertTrue(ids(arch).isEmpty(), "보관함에서 바로 빠진다")
        assertEquals(old[2].id, ids(list).first(), "세션 목록 맨 위에 바로 얹는다")
        repo.slow!!.complete(Unit)
    }

    @Test
    fun newSessionScreenBuildsTempRowFromFirstLine() = runBlocking {
        val long = "가".repeat(70)
        val data = GriffinNew(title = "새 세션", subtitle = "moonlet", composer = ComposerSpec(placeholder = "무엇을 할까요?"),
            start = JsonObject(mapOf("r" to JsonPrimitive(1))))
        val repo = object : GriffinRepository {
            override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
            override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
            override suspend fun newSession(params: Map<String, String>) = data
        }
        // 세션이 열림 = 서버가 [뒤로 · 그 대화 열기]를 준다 — 그 순간(스택이 navigate를 처리할 때) 보낸 글이 아직 있다
        var row: Pair<Map<String, String>, SessionRow>? = null
        lateinit var s: GriffinNewState
        s = GriffinNewState(repo, mapOf("r" to "1"), scope,
            action = { _, _, _ -> listOf(JsonObject(mapOf("type" to JsonPrimitive("navigate"), "route" to JsonPrimitive(GRIFFIN_SESSION_ROUTE)))) },
            run = { row = s.startedRow(7) })
        s.load()
        s.text = TextFieldValue("\n  $long\n둘째 줄")
        s.send()
        val (where, temp) = assertNotNull(row)
        assertEquals(mapOf("r" to "1"), where)
        assertEquals("가".repeat(60), temp.title, "보낸 첫 글 첫 줄, 60자에서 자름")
        assertEquals("방금" to "running", temp.detail to temp.state)
        val blank = GriffinNewState(repo, mapOf("r" to "1"), scope, action = { _, _, _ -> emptyList() }, run = {}).also { it.load() }
        assertEquals("새 세션", blank.startedRow(8)?.second?.title, "보낸 글이 없으면 상단 바 제목")
    }

    /**
     * 느린 서버 전후 연속 그림(UX-156 확인 방법): 새 세션을 만들고 목록으로 돌아온 때부터, 서버 목록이 1.5초 뒤에 온다.
     * 전(origin/main)은 이 시험에서 [GriffinListState.started] 줄만 뺀 것으로 같은 장면을 찍는다.
     */
    @Test
    fun recordSlowServerReturn() {
        val repo = Repo(old, repo1)
        val st = state(repo)
        val list = LazyListState()
        val out = File("build/griffin-optimistic/after").apply { deleteRecursively(); mkdirs() }
        var t = 0L
        val scene = ImageComposeScene(PHONE_W * 2, PHONE_H * 2, Density(2f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        val topBar = remember { TopBarState() }
                        Column {
                            MoonletTopBar(topBar)
                            CompositionLocalProvider(LocalTopBar provides topBar) {
                                GriffinListScreen(st, emptyFlow(), list, title = null, onBack = {}, onOpen = { _, _ -> }, live = false)
                            }
                        }
                    }
                }
            }
        }
        fun frame(n: Int, name: String? = null) {
            repeat(n) { scene.render(t); t += 16_000_000L }
            name?.let { File(out, "$it.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes) }
        }
        try {
            frame(20, "0-before-new")
            // 새 세션 화면에서 보냄 → 서버가 세션을 엶(start → navigate). 서버 목록 받기는 1.5초 걸린다
            repo.sessions = listOf(serverNew) + old
            repo.slow = CompletableDeferred()
            started(st, tempRow(99)) // 돌아오면 조용히 다시 받는다(run의 load(quiet))
            for (i in 1..12) frame(8, "1-back-%02d".format(i)) // 0.13초마다, 약 1.5초
            assertEquals("s:99", list.layoutInfo.visibleItemsInfo.firstOrNull { it.key.toString().startsWith("s:") }?.key, "서버 답 전에 새 줄이 맨 위")
            repo.slow!!.complete(Unit)
            repo.slow = null
            for (i in 1..6) frame(8, "2-synced-%02d".format(i))
            assertEquals("s:99", list.layoutInfo.visibleItemsInfo.firstOrNull { it.key.toString().startsWith("s:") }?.key)
        } finally {
            scene.close()
        }
    }

    /**
     * 제목 바꾸기 화면(admin.cc/rename, UX-161) — 목록을 찾지 않고 계정 공통 저장소에 바꾼다(#581). 서버 답은 전용 길 op/rename(DV-957):
     * [hold]가 끝날 때까지 붙잡고, [fail]이면 실패. 알림은 [notes]로(화면은 누르자마자 닫혀 스택이 띄운다).
     */
    private fun renamePage(
        sid: Int, title: String, hold: CompletableDeferred<Unit>? = null, fail: String? = null,
        notes: MutableList<String> = mutableListOf(),
    ) = GriffinPageState(Repo(old, repo1).also { it.hold = hold; it.fail = fail }, "admin.cc/rename", mapOf("s" to "$sid"), scope,
        action = { _, _, _ -> CompletableDeferred<Unit>().await(); emptyList() }, run = {}, rows = changes, notify = { notes += it })
        .also { it.fields["title"] = title }

    private fun title(st: GriffinListState, sid: Int) = st.rows(st.data!!).first { it.id == sid }.title

    @Test
    fun renameShowsNewTitleBeforeServerAnswersAndKeepsItAfter() {
        val repo = Repo(old, repo1)
        val st = state(repo)
        val sid = old[1].id
        val wait = CompletableDeferred<Unit>()
        val page = renamePage(sid, "  새 제목  ", hold = wait)
        page.call("rename")
        assertEquals("새 제목", title(st, sid), "[저장]을 누르자마자 목록 줄 제목이 바뀐다(앞뒤 빈칸은 뺀다)")
        assertEquals(old.map { it.id }, ids(st), "줄 자리는 그대로")
        runBlocking { st.load() } // 서버가 아직 모르는 동안 다시 받아도
        assertEquals("새 제목", title(st, sid), "서버 답 전에 받은 옛 목록이 덮어쓰지 않는다")
        repo.sessions = old.map { if (it.id == sid) it.copy(title = "새 제목") else it }
        wait.complete(Unit)
        runBlocking { st.load() }
        assertEquals("새 제목", title(st, sid), "서버 답 뒤에도 같은 제목(서버 것)")
        repo.sessions = old.map { if (it.id == sid) it.copy(title = "서버가 다시 바꿈") else it }
        runBlocking { st.load() }
        assertEquals("서버가 다시 바꿈", title(st, sid), "맞춘 뒤에는 서버를 따른다")
    }

    @Test
    fun failedRenamePutsOldTitleBackWithError() {
        val st = state(Repo(old, repo1))
        val sid = old[1].id
        val notes = mutableListOf<String>()
        renamePage(sid, "새 제목", fail = "", notes = notes).call("rename")
        assertEquals(old[1].title, title(st, sid), "실패하면 옛 제목으로")
        assertEquals(listOf("제목을 바꾸지 못했어요. 다시 해 주세요"), notes, "서버 이유가 없으면 기본 문구")
    }

    @Test
    fun blankRenameOrOtherListLeavesRowsAlone() {
        val st = state(Repo(old, repo1))
        val sid = old[1].id
        renamePage(sid, "   ").call("rename")
        assertEquals(old[1].title, title(st, sid), "빈 제목은 먼저 바꾸지 않는다(서버가 정한다)")
        renamePage(12345, "새 제목", hold = CompletableDeferred()).call("rename")
        assertEquals(old.map { it.title }, st.rows(st.data!!).map { it.title }, "목록에 없는 세션이면 아무것도 바꾸지 않는다")
    }

    /** 같은 세션을 보이는 두 목록(레포 세션 목록·홈 최근 대화)이 제목·보관·되돌리기를 함께 반영한다 — 서로를 모른다(#581). */
    @Test
    fun sameSessionInTwoListsChangesTogether() {
        val repo = Repo(old, repo1)
        val list = state(repo)
        val home = state(repo, emptyMap())
        val sid = old[1].id
        renamePage(sid, "새 제목", hold = CompletableDeferred()).call("rename")
        assertEquals("새 제목" to "새 제목", title(list, sid) to title(home, sid), "제목은 두 목록 모두")
        repo.hold = CompletableDeferred()
        list.op(sid, "archive", JsonObject(emptyMap()))
        assertFalse(sid in ids(home), "보관은 다른 목록에서도 바로 빠진다")
        repo.hold!!.complete(Unit)
        repo.hold = null
        home.op(sid, "reopen", JsonObject(mapOf("s" to JsonPrimitive(sid))))
        assertEquals(old.map { it.id }, ids(list), "다른 목록에서 되돌려도 처음 목록의 같은 자리에")
    }

    /** 보관 전에 시작한 받기가 늦게 와도(보관 전 서버 줄) 뺀 줄이 되살아나지 않고, 그 뒤 받기는 서버를 따른다(#581 완료 조건 3). */
    @Test
    fun lateFetchStartedBeforeArchiveDoesNotBringRowBack() {
        val repo = Repo(old, repo1)
        val list = state(repo)
        val home = state(repo, emptyMap())
        val sid = old[0].id
        repo.slow = CompletableDeferred()
        scope.launch { home.load() } // 보관 전 서버 줄을 물었다 — 늦게 온다
        list.op(sid, "archive", JsonObject(emptyMap()))
        repo.slow!!.complete(Unit)
        repo.slow = null
        assertFalse(sid in ids(home), "늦게 온 옛 답이 줄을 되살리지 않는다")
        assertFalse(sid in ids(list))
        runBlocking { home.load() }
        assertEquals(old.map { it.id } - sid, ids(home), "보관이 끝난 뒤 받은 것은 서버대로")
    }

    companion object {
        const val PHONE_W = 360
        const val PHONE_H = 640
    }
}
