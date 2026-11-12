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
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.PaneStrip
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
 * 데이터는 서버가 가짜 엔진으로 낸 홈(resources/griffin/list-home.json — GET /api/cc/list?v=3). 그림은 build/griffin-home-tabs/.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinHomeTabsTest {
    private val out = File("build/griffin-home-tabs").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val home = json.decodeFromString(GriffinList.serializer(), javaClass.getResource("/griffin/list-home.json")!!.readText())

    private class Repo(var list: GriffinList) : GriffinRepository {
        val ops = mutableListOf<Pair<Int, String>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += sid to name
            list = list.copy(sessions = list.sessions.filter { it.id != sid })
            return OpResult()
        }
        override suspend fun list(params: Map<String, String>, q: String) = list
        override suspend fun page(route: String, params: Map<String, String>) = GriffinPage()
    }

    private fun listState(data: GriffinList, repo: Repo = Repo(data)) =
        GriffinListState(repo, emptyMap(), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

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

    private fun phone(state: GriffinListState, mode: ThemeMode = ThemeMode.LIGHT, opened: MutableList<Pair<String, Map<String, String>>> = mutableListOf()) =
        Scene(W, PHONE_H, mode) {
            val topBar = remember { TopBarState() }
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        GriffinListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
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
                    if (item == "list") GriffinListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                        onOpen = { _, _ -> }, onFold = {}, live = false)
                }
            }
        }.use { s -> s.pixels().count { it == s.soft } }
        Scene(DESK_W, DESK_H) {
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
                PaneStrip(listOf("list", "right")) { item, _ ->
                    if (item == "list") GriffinListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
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
