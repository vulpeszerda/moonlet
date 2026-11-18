package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatListEvent
import com.stellaforge.moonlet.ui.chat.ChatListScreen
import com.stellaforge.moonlet.ui.chat.ChatListState
import com.stellaforge.moonlet.ui.chat.ChatNewScreen
import com.stellaforge.moonlet.ui.chat.ChatNewState
import com.stellaforge.moonlet.ui.chat.HOME_REPOS
import com.stellaforge.moonlet.ui.chat.orEmpty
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
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 레포 관리 화면을 걷고 그 일을 홈·새 세션의 시트로(집주인 지시 LEADER-791, 명세 UX-162):
 * - 최근 대화 탭 [+ 새 대화] → 새 세션(r 없음). 레포 탭 [+ 레포 추가] → 화면 이동 없이 레포 추가 시트.
 * - 홈 [⋮] 시트에 '레포 관리'가 없다. 레포 줄 [⋮] → '목록에서 빼기' → 확인 → SDUI 액션 delete, 줄이 먼저 빠지고 실패하면 돌아온다.
 * - 레포 추가 시트: '폴더 경로' 칸에 바로 쓴다, [추가] = SDUI 액션 add(path·name), 실패하면 시트가 남고 오류 글.
 * - 새 세션: 레포 줄이 에이전트 칩 위, 최근 대화 FAB로 오면 최근 레포 + 아랫줄 칩, 시트에서 바꾸면 r이 바뀌고 쓰던 글은 남는다.
 * 데이터는 서버가 가짜 엔진으로 낸 것(resources/griffin/list-home-v4.json — GET /api/cc/list?v=4,
 * new-recent.json — GET /api/cc/new?v=2). 그림은 build/griffin-repo-sheet/.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinRepoSheetTest {
    private val out = File("build/griffin-repo-sheet").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val home = json.decodeFromString(ChatList.serializer(), javaClass.getResource("/griffin/list-home-v4.json")!!.readText())
    private val newRecent = json.decodeFromString(ChatNew.serializer(), javaClass.getResource("/griffin/new-recent.json")!!.readText())

    private class Repo(var list: ChatList, var new: ChatNew? = null) : ChatRepository {
        val newParams = mutableListOf<Map<String, String>>()
        /** 있으면 목록 받기가 이것을 기다린다(서버 답 전 상태를 보려고). */
        var hold: CompletableDeferred<Unit>? = null
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun list(params: Map<String, String>, q: String): ChatList {
            hold?.await()
            return list
        }
        override suspend fun newSession(params: Map<String, String>): ChatNew {
            newParams += params
            val d = new!!
            val line = d.repoLine ?: return d
            // 서버처럼: r이 오면 그 레포가 레포 줄(이름·경로)
            val picked = params["r"]?.let { r -> line.items.firstOrNull { it.id == r } } ?: return d
            return d.copy(repoLine = line.copy(id = picked.id, name = picked.name, path = picked.path))
        }
        override suspend fun page(route: String, params: Map<String, String>) = ChatPage()

        /** 레포 빼기(DELETE /api/cc/repos/{id}, DV-957) — 부른 레포를 적고, [deleteGate]가 있으면 그것을 기다린다. */
        val deletes = mutableListOf<Int>()
        var deleteGate: CompletableDeferred<Unit>? = null
        override suspend fun deleteRepo(rid: Int) {
            deletes += rid
            deleteGate?.await()
        }
    }

    /** 레포 추가(POST /api/cc/repos, DV-957) 가짜 — 부른 것(경로·이름)을 적고, [answer]가 돌려줄 것을 정한다. */
    private class ReposAction {
        val calls = mutableListOf<Pair<String, String>>()
        var answer: suspend () -> Pair<String?, String> = { null to "9" }
        val action = RepoAdder { path, name -> calls += path to name; answer() }
    }

    private fun listState(data: ChatList, repo: Repo = Repo(data)) =
        ChatListState(repo, emptyMap(), CoroutineScope(Dispatchers.Unconfined), deleteRepo = repo::deleteRepo).also { runBlocking { it.load() } }

    private inner class Scene(w: Int, h: Int, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        var danger = 0
        var accent = 0
        private var t = 0L
        val scene = ImageComposeScene(w * D, h * D, Density(D.toFloat())) {
            MoonletTheme(mode, 1f) {
                danger = MoonletTheme.colors.danger.toArgb()
                accent = MoonletTheme.colors.accent.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
                }
            }
        }

        init { frames() }

        fun frames(n: Int = 40) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)
        fun save(name: String) = File(out, "$name.png").writeBytes(image().encodeToData(EncodedImageFormat.PNG)!!.bytes)
        fun pixels(): IntArray = Bitmap.makeFromImage(image()).let { b -> IntArray(b.width * b.height) { b.getColor(it % b.width, it / b.width) } }
        fun changedFrom(before: IntArray) = pixels().zip(before).count { (a, b) -> a != b }

        fun tap(xDp: Float, yDp: Float) {
            val at = Offset(xDp * D, yDp * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(30)
        }

        /** [x]에서 [from]부터 [to]까지 [step]씩 눌러 [done]이 될 때까지. 됐으면 true. */
        fun tapUntil(x: Float, from: Float, to: Float, step: Float, done: () -> Boolean): Boolean {
            var y = from
            while (if (step < 0) y > to else y < to) {
                tap(x, y)
                if (done()) return true
                y += step
            }
            return false
        }

        override fun close() = scene.close()
    }

    private fun phone(state: ChatListState, actions: ReposAction?, opened: MutableList<Pair<String, Map<String, String>>> = mutableListOf()) =
        Scene(W, PHONE_H) {
            val topBar = remember { TopBarState() }
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}, LocalReposAction provides actions?.action) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        ChatListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                            onOpen = { r, p -> opened += r to p }, live = false)
                    }
                }
            }
        }

    @Test
    fun recentTabFabOpensNewSessionAndReposFabOpensAddSheet() {
        assertEquals("새 대화", home.recentFab?.label)
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val actions = ReposAction()
        val state = listState(home)
        phone(state, actions, opened).use { s ->
            s.save("recent-fab")
            // 오른쪽 아래를 아래에서 위로 눌러 처음 열리는 것 = [+ 새 대화]
            assertTrue(s.tapUntil(W - 50f, PHONE_H - 8f, PHONE_H - 120f, -8f) { opened.isNotEmpty() })
            assertEquals("admin.cc/new" to emptyMap(), opened.first(), "최근 대화 [+ 새 대화]는 레포를 정하지 않고 새 세션을 연다")
            opened.clear()
            state.tab = HOME_REPOS
            s.frames()
            val plain = s.pixels()
            assertTrue(s.tapUntil(W - 50f, PHONE_H - 8f, PHONE_H - 120f, -8f) { s.changedFrom(plain) > SHEET_CHANGE }, "[+ 레포 추가]를 누르면 시트가 뜬다")
            assertTrue(opened.isEmpty(), "레포 관리 화면으로 가지 않는다 — 시트로 연다")
            s.frames(30)
            s.save("repo-add-sheet")
        }
        // 화면 스택이 레포 관리 액션을 주지 않는 틀(옛 틀)이면 지금처럼 레포 관리 화면(add=1)
        opened.clear()
        phone(listState(home).also { it.tab = HOME_REPOS }, null, opened).use { s ->
            s.tapUntil(W - 50f, PHONE_H - 8f, PHONE_H - 120f, -8f) { opened.isNotEmpty() }
            assertEquals("admin.cc/repos" to mapOf("add" to "1"), opened.firstOrNull())
        }
    }

    @Test
    fun homeSheetHasNoRepoManageAndRepoRowsHaveMenu() {
        val routes = home.menu.flatten().mapNotNull { it.action?.route }
        assertFalse("admin.cc/repos" in routes, "홈 [⋮] 시트에 '레포 관리'가 없다")
        assertEquals(listOf("admin.cc/repo", "admin.cc/schedules"), routes, "① 레포 없는 대화 ② 예약 작업만")
        assertTrue(home.repos.isNotEmpty() && home.repos.all { r -> r.menu.single().title == "목록에서 빼기" && r.menu.single().action?.op == "delete" })
    }

    @Test
    fun repoRowMenuDeleteAsksThenRemovesRowFirst() {
        val actions = ReposAction()
        val repo = Repo(home).also { it.deleteGate = CompletableDeferred() }
        val state = listState(home, repo).also { it.tab = HOME_REPOS }
        val target = home.repos.first()
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        phone(state, actions, opened).use { s ->
            s.save("repos-tab")
            val plain = s.pixels()
            // 첫 레포 줄 오른쪽 끝 [⋮] — 시트가 뜨면 화면 전체가 어두워진다(줄에 커서를 올린 칠과 가린다)
            // (첫 줄 위 끝은 [⋮] 버튼 높이 밖이라 줄 가운데 언저리부터 누른다)
            assertTrue(s.tapUntil(W - 28f, BAR + 96f, BAR + 200f, 6f) { s.changedFrom(plain) > SHEET_CHANGE }, "레포 줄 [⋮]를 누르면 시트가 뜬다")
            assertTrue(opened.isEmpty(), "[⋮]는 줄 누르기(그 레포 세션 목록)와 따로 눌린다")
            s.save("repo-menu-sheet")
            // 시트의 '목록에서 빼기' 줄 → 시트가 닫히고 확인 창(아직 부르지 않는다)
            val sheet = s.pixels()
            assertTrue(s.tapUntil(120f, PHONE_H - 8f, PHONE_H / 2f, -8f) { s.changedFrom(sheet) > 100_000 })
            assertTrue(repo.deletes.isEmpty(), "확인 전에는 부르지 않는다")
            s.save("repo-delete-confirm")
            // 확인 창 가운데에서 아래로 — [확인]은 오른쪽 아래
            assertTrue(s.tapUntil(W - 70f, PHONE_H / 2f, PHONE_H * 0.8f, 6f) { repo.deletes.isNotEmpty() }, "[확인]을 누르면 빼기 동작")
            assertEquals(listOf(target.id), repo.deletes, "전용 길 DELETE /api/cc/repos/{id}(DV-957)")
            assertFalse(state.repoRows(state.data!!).any { it.id == target.id }, "서버 답 전에 줄을 먼저 뺀다")
            s.frames()
            s.save("repo-removed")
            repo.deleteGate?.complete(Unit)
        }
        assertTrue(actions.calls.isEmpty())
    }

    @Test
    fun repoDeleteFailureBringsRowBackWithReason() {
        val gate = CompletableDeferred<Unit>()
        val repo = Repo(home).also { it.deleteGate = gate }
        val state = listState(home, repo)
        val toasts = mutableListOf<String>()
        CoroutineScope(Dispatchers.Unconfined).launch { state.events.collect { if (it is ChatListEvent.Toast) toasts += it.message } }
        val target = home.repos.last()
        state.dropRepo(target.id)
        assertFalse(state.repoRows(state.data!!).any { it.id == target.id })
        gate.completeExceptionally(ApiException(400, ""))
        assertTrue(state.repoRows(state.data!!).any { it.id == target.id }, "실패하면 줄이 돌아온다")
        assertEquals(listOf("레포를 빼지 못했어요. 다시 해 주세요"), toasts, "서버 이유가 없으면 기본 글")
    }

    @Test
    fun repoAddSheetWritesInPathAndKeepsSheetOnError() {
        val actions = ReposAction()
        actions.answer = { throw ApiException(400, "홈 폴더 아래만 등록할 수 있어요") }
        var added: String? = "아직"
        var closed = false
        Scene(W, PHONE_H) {
            RepoAddSheet(actions.action, onClose = { closed = true }) { message, _ -> added = message }
        }.use { s ->
            s.frames(40)
            s.save("repo-add-open")
            // 열자마자 '폴더 경로' 칸에 포커스 — 칸 가운데 세로줄에 포커스 테두리(accent)가 있다. [추가] 버튼은 왼편이라 이 줄에 없고,
            // 포커스가 없으면 칸 테두리는 회색이다(시트 안 키 입력은 이 장면이 팝업 층에 보내지 못해 그림으로 본다)
            val px = s.pixels()
            val column = (0 until PHONE_H * D).count { y -> px[y * W * D + W * D / 2] == s.accent }
            assertTrue(column >= 2, "'폴더 경로' 칸에 포커스(가운데 세로줄 accent 픽셀 $column)")
            val before = s.pixels()
            // [추가]: 시트 아래쪽 왼편 버튼
            assertTrue(s.tapUntil(60f, PHONE_H - 8f, PHONE_H / 3f, -6f) { actions.calls.isNotEmpty() }, "[추가]를 누르면 add")
            assertEquals("" to "", actions.calls.single(), "'폴더 경로'·이름 칸 글")
            s.frames()
            assertFalse(closed, "실패하면 시트를 닫지 않는다")
            assertEquals("아직", added)
            assertTrue(s.pixels().count { it == s.danger } > 200 && s.changedFrom(before) > 500, "경로 칸 아래 오류 글(빨강)")
            s.save("repo-add-error")
            // 다시 누르면 성공 — 서버 알림을 넘긴다
            actions.answer = { "‘x’를 등록했어요" to "9" }
            s.tapUntil(60f, PHONE_H - 8f, PHONE_H / 3f, -6f) { actions.calls.size > 1 }
            assertEquals("‘x’를 등록했어요", added)
        }
    }

    @Test
    fun newSessionRepoLineAboveAgentsAndPickKeepsText() {
        val line = assertNotNull(newRecent.repoLine, "서버 v=2: 레포 줄")
        assertNull(newRecent.subtitle, "레포 줄에 이름이 있어 부제는 없다")
        assertNull(newRecent.repos, "레포 칩은 없다")
        assertTrue(newRecent.composer.tools.orEmpty().map { it.type }.containsAll(listOf("model", "branch")), "FAB로 와도 아랫줄 칩(모델·브랜치)")
        assertTrue(line.items.size >= 2 && line.id == line.items.first().id, "기본 = 최근에 일한 레포(시트 맨 위)")
        val repo = Repo(home, newRecent)
        val actions = mutableListOf<Pair<String, Map<String, JsonElement>>>()
        lateinit var state: ChatNewState
        state = ChatNewState(repo, emptyMap(), CoroutineScope(Dispatchers.Unconfined),
            action = { name, _, form -> actions += name to (form + ("params" to JsonPrimitive(state.params.toString()))); emptyList() },
            run = {}).also { runBlocking { it.load() } }
        assertEquals(line.id, state.params["r"], "r 없이 열면 받은 레포로 r을 붙인다 — draft·칩 동작이 그 레포를 안다")
        val other = line.items.first { it.id != line.id }
        Scene(W, PHONE_H) {
            ChatNewScreen(state, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false)
        }.use { s ->
            s.frames(40)
            s.save("new-repo-line")
            state.text = androidx.compose.ui.text.input.TextFieldValue("쓰던 글")
            s.frames()
            val plain = s.pixels()
            // 레포 줄은 맨 위(상단 바 아래 첫 줄) — 누르면 레포 시트
            assertTrue(s.tapUntil(W / 2f, 70f, 160f, 6f) { s.changedFrom(plain) > SHEET_CHANGE }, "레포 줄을 누르면 레포 시트")
            s.frames(30)
            s.save("new-repo-sheet")
            state.pickRepo(other.id)
            s.frames()
            s.save("new-repo-picked")
        }
        assertEquals(other.id, state.params["r"])
        assertEquals(other.id, state.data?.repoLine?.id, "고른 레포로 다시 받았다")
        assertEquals(mapOf("r" to other.id), repo.newParams.last())
        assertEquals("쓰던 글", state.text.text, "쓰던 글은 그대로")
        state.call("draft")
        assertTrue(actions.last().second["params"].toString().contains("r=${other.id}"), "동작도 고른 레포로")
    }

    @Test
    fun startedSessionGoesOnTopOfRecentTab() {
        // 옛 서버(세션 요약 길 없음): 홈 목록과 새 세션 화면은 계정 공통 저장소 하나만 함께 쓴다 — 서로를 찾지 않는다(#581)
        val homeRepo = Repo(home)
        val store = GriffinData(homeRepo)
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val homeState = ChatListState(homeRepo, emptyMap(), scope, store = store).also { runBlocking { it.load() } }
        val s = ChatNewState(Repo(home, newRecent), emptyMap(), scope, action = { _, _, _ -> emptyList() }, run = {}, store = store)
            .also { runBlocking { it.load() } }
        val row = assertNotNull(s.homeRow(77))
        assertEquals("${newRecent.repoLine!!.name} · 방금", row.detail, "최근 대화 줄처럼 아래 줄 앞에 레포 이름")
        homeRepo.hold = CompletableDeferred()
        s.opened(77)
        assertEquals(77, homeState.rows(homeState.data!!).first().id, "서버 답 전에 최근 대화 맨 위")
        assertEquals(row.detail, homeState.rows(homeState.data!!).first().detail)
        homeRepo.hold?.complete(Unit)
    }

    private companion object {
        const val W = 360
        const val PHONE_H = 720
        const val BAR = 64
        const val D = 2
        /** 시트가 뜨면 바뀌는 픽셀 수 하한 — 시트 뒤 화면 전체가 어두워진다(720×1440의 약 30%). 줄 위 커서 칠은 수만 개라 걸리지 않는다. */
        const val SHEET_CHANGE = 300_000
    }
}
