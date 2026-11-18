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
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatListScreen
import com.stellaforge.moonlet.ui.chat.ChatListState
import com.stellaforge.moonlet.ui.chat.HOME_RECENT
import com.stellaforge.moonlet.ui.chat.HOME_REPOS
import com.stellaforge.moonlet.ui.chat.orEmpty
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.PaneStrip
import com.stellaforge.moonlet.ui.sdui.SEARCH_DELAY_MS
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 그리핀 홈 [최근 대화 | 레포] 두 탭(집주인 지시 LEADER-776, 명세 UX-154):
 * - 처음은 최근 대화 탭 — 세션 목록과 같은 줄(상태 점·제목·아래 줄 '레포 · …'·[⋮]), 질문 대기면 [⋮] 앞 "질문 N", 떠 있는 버튼 없음.
 * - 레포 탭 — 레포 줄·안내 글·[+ 레포 추가]. 고른 탭은 목록 상태에 남아 레포를 열었다 돌아와도 그대로.
 * - 최근 대화 줄을 밀어 보관하면 그 줄이 바로 빠진다(세션 목록과 같은 부품, DV-877).
 * - 최근 대화 탭에만 세션 목록과 같은 거르기 칸(왼쪽 아래 '세션 필터링' — LEADER-860, 명세 UX-214).
 * 데이터는 서버가 가짜 엔진으로 낸 홈(resources/griffin/list-home.json — GET /api/cc/list?v=3). 그림은 build/griffin-home-tabs/.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinHomeTabsTest {
    private val out = File("build/griffin-home-tabs").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val home = json.decodeFromString(ChatList.serializer(), javaClass.getResource("/griffin/list-home.json")!!.readText())

    /** [hits]: 서버가 대화 내용에서 찾은 것(물은 낱말 → 세션 번호 → 조각). */
    private class Repo(var list: ChatList, val hits: Map<String, Map<String, String>> = emptyMap()) : ChatRepository {
        val ops = mutableListOf<Pair<Int, String>>()
        val asked = mutableListOf<Pair<Map<String, String>, String>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += sid to name
            list = list.copy(sessions = list.sessions.filter { it.id != sid })
            return OpResult()
        }
        override suspend fun list(params: Map<String, String>, q: String): ChatList {
            if (q.isNotBlank()) asked += params to q
            return list.copy(hits = hits[q].orEmpty())
        }
        override suspend fun page(route: String, params: Map<String, String>) = ChatPage()
    }

    private fun listState(data: ChatList, repo: Repo = Repo(data)) =
        ChatListState(repo, emptyMap(), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    private inner class Scene(w: Int, h: Int, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        var soft = 0
        private var t = 0L
        val scene = ImageComposeScene(w * D, h * D, Density(D.toFloat())) {
            MoonletTheme(mode, 1f) {
                soft = MoonletTheme.colors.accentSoft.toArgb()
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

        fun tap(xDp: Float, yDp: Float) {
            val at = Offset(xDp * D, yDp * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(30)
        }

        override fun close() = scene.close()
    }

    private fun phone(state: ChatListState, mode: ThemeMode = ThemeMode.LIGHT, opened: MutableList<Pair<String, Map<String, String>>> = mutableListOf()) =
        Scene(W, PHONE_H, mode) {
            val topBar = remember { TopBarState() }
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        ChatListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                            onOpen = { r, p -> opened += r to p }, live = false)
                    }
                }
            }
        }

    /** 오른쪽 아래를 아래에서 위로 눌러 본다 — [+ 레포 추가]가 있으면 그 화면이 열린다. */
    private fun Scene.tapFab() {
        var y = PHONE_H - 8f
        while (y > PHONE_H - 120f) {
            tap(W - 50f, y)
            y -= 8f
        }
    }

    @Test
    fun recentTabFirstThenReposTabWithFabAndTabSurvivesReturn() {
        // 서버가 준 최근 대화: 진행 중·새 답(질문 1)·에러(질문 2)·레포 없는 대화가 섞여 있다
        assertEquals(listOf("running", "done", "unread", "unread", "done", "error", "running"), home.sessions.map { it.state })
        assertEquals(mapOf(2 to 1, 4 to 2), home.sessions.filter { it.asks > 0 }.associate { it.id to it.asks })
        assertTrue(home.sessions.any { it.detail.startsWith("OpenRouter 채팅 · ") } && home.sessions.first().detail.startsWith("moonlet · "))
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val state = listState(home)
        assertEquals(HOME_RECENT, state.tab, "처음 열면 최근 대화")
        phone(state, opened = opened).use { s ->
            s.save("recent")
            s.tapFab()  // 그 자리에는 세션 줄이 있어 대화가 열릴 수는 있다
            assertTrue(opened.none { it.first == "admin.cc/repos" }, "최근 대화 탭에는 [+ 레포 추가]가 없다")
            opened.clear()
            // 첫 줄(진행 중 세션 3)을 누르면 그 대화가 열린다 — 레포를 거치지 않고 한 번에
            s.tap(120f, BAR + 90f)
            assertEquals("admin.cc/session" to mapOf("s" to "3"), opened.single())
            opened.clear()
            s.tap(W * 0.75f, BAR + 28f)
            assertEquals(HOME_REPOS, state.tab, "분할 버튼 오른쪽을 누르면 레포 탭")
            s.tapFab()
            assertEquals("admin.cc/repos" to mapOf("add" to "1"), opened.firstOrNull(), "레포 탭에는 [+ 레포 추가]")
        }
        // 레포를 열었다 돌아오면 같은 목록 상태(스택의 화면에 붙어 있음)로 다시 그린다 — 레포 탭 그대로
        val repos = phone(listState(home).also { it.tab = HOME_REPOS }).use { it.pixels() }
        phone(state).use { s ->
            assertTrue(s.pixels().contentEquals(repos), "돌아와도 레포 탭")
            s.save("repos")
        }
    }

    /** 왼쪽 아래를 아래에서 위로 눌러 본다 — 접힌 거르기 칸이 있으면 펴진다. */
    private fun Scene.tapSearch(state: ChatListState) {
        var y = PHONE_H - 8f
        while (y > PHONE_H - 120f && !state.search.open) {
            tap(40f, y)
            y -= 8f
        }
    }

    private fun Scene.type(state: ChatListState, q: String) {
        state.search.open = true
        state.search.query = q
        frames()
        Thread.sleep(SEARCH_DELAY_MS + 200)  // 입력을 멈추면 서버에 대화 내용 찾기를 묻는다
        frames()
    }

    /** 최근 대화 탭의 거르기 칸(LEADER-860, 명세 UX-214): 세션 목록과 같은 칸·같은 자리. 레포 탭엔 없다. */
    @Test
    fun recentTabHasSearchAndReposTabDoesNot() {
        val repos = listState(home).also { it.tab = HOME_REPOS }
        phone(repos).use { s ->
            s.tapSearch(repos)
            assertFalse(repos.search.open, "레포 탭에는 거르기 칸이 없다")
        }
        val state = listState(home)
        phone(state).use { s ->
            s.save("recent-search-closed")
            s.tapSearch(state)
            assertTrue(state.search.open, "최근 대화 탭 왼쪽 아래 접힌 칸을 누르면 펴진다")
        }
    }

    @Test
    fun recentTabFiltersByTitleAndServerHits() {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        // 제목에 없는 낱말 — 서버가 대화 안에서 찾아 세션 20의 조각을 준다
        val repo = Repo(home, hits = mapOf("캐시" to mapOf("20" to "…업로드 캐시가 비어 있어서 매번 다시 줄여요")))
        val state = listState(home, repo)
        phone(state, opened = opened).use { s ->
            // 제목으로: 다른 레포 대화 중 README 하나만 남는다
            s.type(state, "README")
            s.tap(120f, BAR + 90f)
            assertEquals("admin.cc/session" to mapOf("s" to "2"), opened.single(), "제목으로 거르면 README 줄이 맨 위")
            opened.clear()
            s.type(state, "캐시")
            assertEquals(emptyMap<String, String>() to "캐시", repo.asked.last(), "홈은 params 없이 q만 묻는다")
            s.save("recent-search-hit")
            s.tap(120f, BAR + 90f)
            assertEquals("admin.cc/session" to mapOf("s" to "20"), opened.single(), "서버가 찾은 대화가 남는다")
        }
        // 맞는 것이 없으면 #nohit 빈 화면 — 줄이 없어 눌러도 아무것도 안 열린다
        val none = listState(home)
        phone(none, opened = opened.also { it.clear() }).use { s ->
            s.type(none, "없는낱말")
            s.save("recent-search-nohit")
            s.tap(120f, BAR + 90f)
            assertTrue(opened.isEmpty())
        }
    }

    @Test
    fun searchHidesNewChatFabButNotRepoAddAndValueSurvivesTabs() {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val data = home.copy(recentFab = home.fab!!.copy(label = "새 대화", action = home.fab!!.action!!.copy(route = "admin.cc/new", params = emptyMap())))
        phone(listState(data), opened = opened).use { s -> s.tapFab() }
        assertTrue(opened.any { it.first == "admin.cc/new" }, "거르기 전에는 [+ 새 대화]")
        opened.clear()
        // 편 칸이 오른쪽 아래까지 차지해(닫기 단추) 눌러 볼 수 없다 — [+ 새 대화]가 없는 홈과 그림이 같은지로 본다
        val shut = phone(listState(home)).use { it.pixels() }
        assertFalse(phone(listState(data)).use { it.pixels() }.contentEquals(shut), "[+ 새 대화]가 있으면 그림이 다르다(아래 비교가 버튼을 잡는다)")
        val bare = listState(home)
        val noFab = phone(bare).use { s -> s.type(bare, "없는낱말"); s.frames(); s.pixels() }
        val state = listState(data)
        phone(state, opened = opened).use { s ->
            s.type(state, "없는낱말")
            s.frames()
            assertTrue(s.pixels().contentEquals(noFab), "거르기를 펴면 [+ 새 대화]를 치운다")
            s.tap(W * 0.75f, BAR + 28f)
            assertEquals(HOME_REPOS, state.tab)
            s.tapFab()
            assertEquals("admin.cc/repos" to mapOf("add" to "1"), opened.firstOrNull(), "레포 탭 [+ 레포 추가]는 그대로")
            s.tap(W * 0.25f, BAR + 28f)
            assertEquals(HOME_RECENT, state.tab)
            assertTrue(state.search.open && state.search.query == "없는낱말", "레포 탭에 갔다 와도 거른 값이 남는다")
        }
    }

    @Test
    fun drawEmptyAndDark() {
        phone(listState(home.copy(sessions = emptyList()))).use { s -> s.save("recent-empty") }
        phone(listState(home), ThemeMode.DARK).use { s -> s.save("recent-dark") }
    }

    @Test
    fun swipeArchiveTakesRowOutOfRecent() {
        val row = home.sessions.first { it.swipe != null }
        val repo = Repo(home)
        val state = listState(home, repo)
        state.op(row.id, row.swipe!!.action!!.op!!, row.swipe!!.action!!.args)
        assertEquals(listOf(row.id to "archive"), repo.ops)
        assertFalse(state.rows(state.data!!).any { it.id == row.id }, "밀어 보관한 줄은 최근 대화에서 빠진다")
        assertFalse(home.sessions.first { it.state == "running" }.swipe != null, "답을 만드는 중인 줄은 밀리지 않는다(DV-877)")
    }

    /** 넓은 창 두 칸: 왼쪽 칸도 같은 홈 — 오른쪽에 연 대화의 줄을 칠한다. */
    @Test
    fun drawWideTwoPaneWithOpenedRow() {
        val state = listState(home)
        val plain = Scene(DESK_W, DESK_H) {
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
                PaneStrip(listOf("list", "right")) { item, _ ->
                    if (item == "list") ChatListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                        onOpen = { _, _ -> }, onFold = {}, live = false)
                }
            }
        }.use { s -> s.pixels().count { it == s.soft } }
        Scene(DESK_W, DESK_H) {
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
                PaneStrip(listOf("list", "right")) { item, _ ->
                    if (item == "list") ChatListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                        onOpen = { _, _ -> }, opened = "admin.cc/session" to mapOf("s" to "2"), onFold = {}, live = false)
                }
            }
        }.use { s ->
            s.save("desktop-two-pane")
            assertTrue(s.pixels().count { it == s.soft } > plain + 10_000, "오른쪽에 연 대화(세션 2)의 줄을 칠한다")
        }
    }

    private companion object {
        const val W = 360
        const val PHONE_H = 640
        const val BAR = 64
        const val DESK_W = 1100
        const val DESK_H = 700
        const val D = 2
    }
}
