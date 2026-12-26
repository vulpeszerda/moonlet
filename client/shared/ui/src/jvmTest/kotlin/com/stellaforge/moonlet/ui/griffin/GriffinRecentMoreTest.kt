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
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.ListAction
import com.stellaforge.moonlet.core.chat.ListEmpty
import com.stellaforge.moonlet.core.chat.ListMore
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.SessionRow
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatListScreen
import com.stellaforge.moonlet.ui.chat.ChatListState
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.SEARCH_DELAY_MS
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.EncodedImageFormat

/**
 * 그리핀 홈 최근 대화 탭 끝 [더 보기](집주인 지시 LEADER-1474, 명세 UX-482):
 * - 7일 줄 아래 [더 보기] 줄이 보이면 다음 50개(7일보다 오래된 열린 세션)를 받아 아래에 붙인다 — 스크롤 없이 처음부터 보여도.
 * - 거르는 중에는 저절로 받지 않고, [더 보기]를 누르면 받는다. 못 받으면 쪽수는 그대로·버튼으로 남는다.
 * - 7일 줄이 없고 오래된 열린 세션이 있으면 빈 안내 없이 바로 받는다.
 * - 새 앱(저장소로 그림): 저장소에 든 줄로 붙이고, 200개 너머는 저장소가 서버에서 더 받는다(open).
 * 그림은 build/griffin-recent-more/.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinRecentMoreTest {
    private val out = File("build/griffin-recent-more").apply { mkdirs() }

    private fun row(id: Int, title: String, ago: String) = SessionRow(
        id, title, "moonlet · $ago", "done", title, swipe = ListAction("archive", "보관", ChatDo(op = "archive")),
        action = ChatDo(route = "admin.cc/session", params = mapOf("s" to id.toString())),
    )

    /** 서버 목록(옛 길 — cc_view.home v=5): 7일 줄 [recent]개 + 오래된 줄 [older]개를 pages대로 자른다. */
    private inner class Repo(val recent: Int, val older: Int) : ChatRepository {
        val asked = mutableListOf<Map<String, String>>()
        val searched = mutableListOf<Pair<Map<String, String>, String>>()
        val gone = mutableSetOf<Int>()
        var fail = false
        var hang: CompletableDeferred<Unit>? = null

        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = OpResult().also { gone += sid }
        override suspend fun page(route: String, params: Map<String, String>) = ChatPage()
        override suspend fun list(params: Map<String, String>, q: String): ChatList {
            if (q.isNotBlank()) searched += params to q else asked += params
            if (fail) throw ApiException(500, "목록을 받지 못했어요")
            hang?.await()
            val pages = params["pages"]?.toInt() ?: 1
            val fresh = (1..recent).map { row(it, "이번 주 대화 $it", "${it}시간 전") }
            val old = (1..older).map { row(1000 + it, "옛 대화 $it", "${8 + it / 10}일 전") }
            val shown = (fresh + old.take(50 * (pages - 1))).filter { it.id !in gone }
            val left = old.size > 50 * (pages - 1)
            return ChatList(
                title = "그리핀", sessions = shown,
                recentEmpty = ListEmpty("최근 7일 동안 새 대화가 없어요. 레포 탭에서 세션을 열어요", "chat").takeIf { !left },
                recentMore = if (left) ListMore((pages + 1).toString(), "더 보기") else null,
            )
        }
    }

    private fun listState(repo: ChatRepository, store: GriffinData? = null) =
        ChatListState(repo, emptyMap(), CoroutineScope(Dispatchers.Unconfined), store = store).also { runBlocking { it.load() } }

    private inner class Scene(mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        private var t = 0L
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(mode, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
                }
            }
        }

        init { frames() }

        fun frames(n: Int = 40) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun save(name: String) = File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)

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

    private fun phone(state: ChatListState, list: LazyListState = LazyListState(), mode: ThemeMode = ThemeMode.LIGHT) = Scene(mode) {
        val topBar = remember { TopBarState() }
        CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
            Column {
                MoonletTopBar(topBar)
                CompositionLocalProvider(LocalTopBar provides topBar) {
                    ChatListScreen(state, emptyFlow(), remember { list }, title = null, onBack = null, onOpen = { _, _ -> }, live = false)
                }
            }
        }
    }

    private fun ids(state: ChatListState) = state.rows(state.data!!).map { it.id }

    @Test
    fun moreRowLoadsNextPageWhenScrolledIntoViewAndKeepsPlace() {
        val repo = Repo(recent = 3, older = 120)
        val state = listState(repo)
        val list = LazyListState()
        phone(state, list).use { s ->
            // 7일 줄 3개 아래에 [더 보기]가 처음부터 보인다 → 스크롤 없이 저절로 2쪽을 받는다
            assertEquals(mapOf("pages" to "2"), repo.asked.last(), "보이면 pages=2를 묻는다")
            assertEquals(2, state.pages)
            assertEquals(listOf(1, 2, 3) + (1001..1050), ids(state), "오래된 50개가 아래에 붙는다")
            assertEquals(2, repo.asked.size, "처음 받기 + 2쪽 — 줄이 밀려 [더 보기]가 안 보이면 더 묻지 않는다")
            // 끝까지 내리면 다시 보여 3쪽
            runBlocking { list.scrollToItem(list.layoutInfo.totalItemsCount - 1) }
            s.frames()
            assertEquals(mapOf("pages" to "3"), repo.asked.last())
            assertTrue((1051..1100).all { it in ids(state) })
            runBlocking { list.scrollToItem(list.layoutInfo.totalItemsCount - 1) }
            s.frames()
            runBlocking { list.scrollToItem(list.layoutInfo.totalItemsCount - 1) }
            s.frames()
            assertEquals(123, ids(state).size, "끝까지 닿는다")
            assertNull(state.data!!.recentMore, "다 받으면 [더 보기]가 없다")
        }
        // 배경 새로 받기(웹소켓·돌아오기)는 지금 쪽수 그대로 묻는다 — 이어 받은 줄이 사라지지 않는다
        runBlocking { state.load() }
        assertEquals(mapOf("pages" to "4"), repo.asked.last())
        assertEquals(123, ids(state).size)
    }

    @Test
    fun drawMoreRowAndSpinner() {
        // ① 목록 끝 [더 보기] 줄(라이트) ③ 다크 — 저절로 받기가 실패해 버튼으로 남은 모습(받기 전 모습과 같다)
        val repo = Repo(recent = 3, older = 120)
        val state = listState(repo)
        repo.fail = true
        phone(state).use { it.save("more-light") }
        phone(state, mode = ThemeMode.DARK).use { it.save("more-dark") }
        assertEquals(1, state.pages)
        // ② 받는 중: 서버가 아직 답하지 않음 — 같은 자리에 스피너
        val slow = Repo(recent = 3, older = 120)
        val waiting = listState(slow)
        slow.hang = CompletableDeferred()
        phone(waiting).use { s ->
            assertTrue(waiting.moreLoading, "보이면 받기 시작")
            s.save("more-loading")
            slow.hang!!.complete(Unit)
            s.frames()
        }
    }

    @Test
    fun whileFilteringOnlyTheButtonLoads() {
        val repo = Repo(recent = 3, older = 120)
        val state = listState(repo)
        state.search.open = true
        state.search.query = "대화"
        phone(state).use { s ->
            s.frames()
            Thread.sleep(SEARCH_DELAY_MS + 200)
            s.frames()
            assertEquals(1, repo.asked.size, "거르는 중에는 [더 보기]가 보여도 저절로 묻지 않는다")
            assertEquals(1, state.pages)
            assertEquals(emptyMap(), repo.searched.last().first, "찾기 범위는 불러온 줄까지(1쪽)")
            s.save("more-filtering")
            // [더 보기] = 7일 줄 3개 바로 아래 가운데. 위에서부터 눌러 본다
            var y = BAR + 60f
            while (state.pages == 1 && y < H - 80f) {
                s.tap(W / 2f, y)
                y += 8f
            }
            assertEquals(2, state.pages, "누르면 받는다")
            assertEquals(mapOf("pages" to "2"), repo.asked.last())
            Thread.sleep(SEARCH_DELAY_MS + 200)
            s.frames()
            assertEquals(mapOf("pages" to "2"), repo.searched.last().first, "받은 뒤 찾기를 넓어진 범위로 다시 묻는다")
        }
    }

    @Test
    fun failureKeepsPagesAndButton() {
        val repo = Repo(recent = 3, older = 120)
        val state = listState(repo)
        repo.fail = true
        runBlocking { state.more() }
        assertEquals(1, state.pages, "못 받으면 쪽수 그대로")
        assertEquals("2", state.data!!.recentMore?.pages, "[더 보기]가 남는다")
        assertFalse(state.moreLoading)
    }

    @Test
    fun noRecentRowsButOlderLoadsWithoutEmptyNotice() {
        val repo = Repo(recent = 0, older = 70)
        val state = listState(repo)
        assertNull(state.data!!.recentEmpty, "오래된 열린 세션이 있으면 빈 안내가 없다")
        phone(state).use { s ->
            assertEquals(2, state.pages, "맨 위 [더 보기]가 보여 바로 받는다")
            assertEquals((1001..1050).toList(), ids(state))
            s.save("more-no-recent")
        }
    }

    @Test
    fun swipeArchiveOnLoadedRow() {
        val repo = Repo(recent = 3, older = 120)
        val state = listState(repo)
        runBlocking { state.more() }
        val row = state.data!!.sessions.first { it.id == 1010 }
        state.op(row.id, row.swipe!!.action!!.op!!, row.swipe!!.action!!.args)
        assertTrue(1010 in repo.gone)
        assertFalse(1010 in ids(state), "이어 받은 줄도 밀면 빠진다")
        runBlocking { state.load() }
        assertEquals(2, state.pages, "보관 뒤 새로 받아도 쪽수 그대로")
        assertEquals(mapOf("pages" to "2"), repo.asked.last())
    }

    // ── 새 앱: 저장소(GET /api/cc/state)로 그린다 ──

    private fun summary(id: Int, agoSec: Double, now: Double) = GriffinSummary(id, "대화 $id", repoId = 0, updatedAt = now - agoSec)

    /** 저장소 서버: 열린 세션 [total]개(7일 안 [recent]개) — open(0 = 200)개까지 주고 더 남으면 openMore. */
    private class StateRepo(val now: Double, recent: Int, total: Int) : ChatRepository {
        val opens = mutableListOf<Int>()
        val all = (1..total).map { i -> GriffinSummary(i, "대화 $i", updatedAt = now - if (i <= recent) i * 3600.0 else 8 * 86400.0 + i * 60) }
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = OpResult()
        override suspend fun list(params: Map<String, String>, q: String): ChatList = error("저장소로 그린다")
        override suspend fun page(route: String, params: Map<String, String>) = ChatPage()
        override suspend fun state(): GriffinState = state(0)

        override suspend fun state(open: Int): GriffinState {
            opens += open
            val n = if (open > 0) maxOf(open, 200) else 200
            return GriffinState(v = 2, sessions = all.take(n), openMore = all.size > n)
        }
    }

    @Test
    fun storeHomePagesOlderRowsLocallyAndReachesPastTwoHundred() {
        val now = System.currentTimeMillis() / 1000.0
        val repo = StateRepo(now, recent = 3, total = 260)
        val store = GriffinData(repo, now = { now })
        val state = listState(repo, store)
        assertEquals(listOf(0), repo.opens)
        assertEquals((1..3).toList(), ids(state), "처음은 7일 줄만")
        assertEquals("2", state.data!!.recentMore?.pages)
        assertNull(state.data!!.recentEmpty)
        repeat(3) { runBlocking { state.more() } }
        assertEquals(4, state.pages)
        assertEquals(153, ids(state).size, "저장소에 든 200개 안에서는 서버에 묻지 않고 붙인다")
        assertEquals(listOf(0), repo.opens)
        runBlocking { state.more() }
        assertEquals(listOf(0, 3 + 200 + 1), repo.opens, "200 너머는 저장소가 open을 키워 받는다")
        assertEquals(203, ids(state).size)
        runBlocking { state.more() }
        runBlocking { state.more() }
        assertEquals(260, ids(state).size, "끝까지 닿는다")
        assertNull(state.data!!.recentMore)
        // 배경 새로 받기도 키운 open 그대로 — 이어 받은 줄이 사라지지 않는다
        runBlocking { store.refresh() }
        assertEquals(repo.opens[repo.opens.size - 2], repo.opens.last())
        assertEquals(260, ids(state).size)
    }

    @Test
    fun storeHomeWithoutOlderRowsKeepsEmptyNotice() {
        val now = System.currentTimeMillis() / 1000.0
        val st = GriffinState(v = 2, sessions = emptyList())
        val home = griffinHome(st, now)
        assertNull(home.recentMore)
        assertEquals("chat", home.recentEmpty?.icon)
        val fresh = griffinHome(GriffinState(v = 2, sessions = listOf(summary(1, 60.0, now))), now)
        assertNull(fresh.recentMore, "7일 줄만 있으면 [더 보기] 없음")
    }

    companion object {
        const val W = 360
        const val H = 640
        const val BAR = 64
        const val D = 2
    }
}
