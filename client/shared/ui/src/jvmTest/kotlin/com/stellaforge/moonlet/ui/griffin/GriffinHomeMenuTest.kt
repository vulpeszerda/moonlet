package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoItem
import com.stellaforge.moonlet.core.chat.ReposPage
import com.stellaforge.moonlet.core.settings.GriffinAlphaStore
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.ChatListScreen
import com.stellaforge.moonlet.ui.chat.ChatListState
import com.stellaforge.moonlet.ui.chat.ChatPageScreen
import com.stellaforge.moonlet.ui.chat.ChatPageState
import com.stellaforge.moonlet.ui.chat.HOME_REPOS
import com.stellaforge.moonlet.ui.chat.HomeMenuSheet
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.PaneStrip
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import java.util.Properties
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
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 그리핀 홈(레포 목록) 상단 바를 [⋮] 하나로(집주인 지시 LEADER-755, 명세 UX-149):
 * - 상단 바 오른쪽은 [⋮] 하나. 누르면 "그리핀" 시트 — ① 레포 없는 대화 ② 예약 작업·레포 관리 ③ 알파 모드 스위치(시트가 닫히지 않는다).
 * - 오른쪽 아래 [+ 레포 추가]는 레포 관리를 열고 '폴더 경로' 칸에 바로 쓰게 한다(add=1).
 * 데이터는 서버가 가짜 엔진으로 낸 홈(resources/griffin/list-home.json — GET /api/cc/list?v=3). 그림은 build/griffin-home-menu/.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinHomeMenuTest {
    private val out = File("build/griffin-home-menu").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val home = json.decodeFromString(ChatList.serializer(), javaClass.getResource("/griffin/list-home.json")!!.readText())

    private class Repo(val list: ChatList, val page: ChatPage = ChatPage()) : ChatRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun list(params: Map<String, String>, q: String) = list
        override suspend fun page(route: String, params: Map<String, String>) = page
    }

    private fun listState(data: ChatList) =
        ChatListState(Repo(data), emptyMap(), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    private inner class Scene(w: Int, h: Int, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit) : AutoCloseable {
        var accent = 0
        private var t = 0L
        val scene = ImageComposeScene(w * D, h * D, Density(D.toFloat())) {
            MoonletTheme(mode, 1f) {
                accent = MoonletTheme.colors.accent.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
                }
            }
        }

        init { frames() }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)
        fun save(name: String) = File(out, "$name.png").writeBytes(image().encodeToData(EncodedImageFormat.PNG)!!.bytes)
        fun pixels(): IntArray = Bitmap.makeFromImage(image()).let { b -> IntArray(b.width * b.height) { b.getColor(it % b.width, it / b.width) } }
        fun count(color: Int) = pixels().count { it == color }

        fun tap(xDp: Float, yDp: Float) {
            val at = Offset(xDp * D, yDp * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(20)
        }

        override fun close() = scene.close()
    }

    /** 시트를 위에서 아래로 눌러 본 차례: 연 화면(route·params)과 알파 줄("alpha"). 같은 줄을 여러 번 눌러도 한 번만 적는다. */
    private fun sheetOrder(cards: List<List<com.stellaforge.moonlet.core.chat.SheetItem>>, name: String): Pair<List<String>, Boolean> {
        val store = GriffinAlphaStore(PropertiesSettings(Properties()))
        val log = mutableListOf<String>()
        var closed = false
        Scene(W, SHEET_H) {
            val on by store.on.collectAsState()
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(on) { store.set(it); log += "alpha" }) {
                Column { HomeMenuSheet(home.title, cards, run = { a -> log += "${a.route}${a.params}" }, close = { closed = true }) }
            }
        }.use { s ->
            s.save("$name-off")
            var y = 70f // 시트 제목 줄 아래부터
            while (y < SHEET_H) {
                s.tap(80f, y)
                if (name == "sheet" && log.lastOrNull() == "alpha" && store.on.value) s.save("$name-on")
                y += 8f
            }
        }
        return log.fold(mutableListOf<String>()) { acc, e -> if (acc.lastOrNull() != e) acc += e; acc } to closed
    }

    @Test
    fun sheetHasTalkThenManageThenAlphaAndAlphaKeepsTheSheet() {
        assertEquals(2, home.menu.size, "서버가 준 카드: ① 대화 ② 관리")
        val (order, closed) = sheetOrder(home.menu, "sheet")
        assertEquals(listOf("admin.cc/repo{b=openrouter}", "admin.cc/schedules{}", "admin.cc/repos{}", "alpha"), order,
            "위에서부터 ① OpenRouter 대화 ② 예약 작업 · 레포 관리 ③ 알파 모드")
        assertFalse(closed, "알파 줄을 눌러도 시트는 닫히지 않는다")
        // 엔진이 없으면 ① 카드가 오지 않는다(서버 test_home_menu_for_new_app) — 관리 · 알파만
        val (noTalk, _) = sheetOrder(home.menu.drop(1), "sheet-no-engine")
        assertEquals(listOf("admin.cc/schedules{}", "admin.cc/repos{}", "alpha"), noTalk)
    }

    @Test
    fun appMadeSheetEndsWithArchiveThatOpensWithoutParams() {
        // 새 앱이 저장소로 만든 홈 시트(GriffinRows, 서버 고정본 list-parity.json): '관리' 카드 끝 보관함 → admin.cc/archive{}(LEADER-885)
        val parity = json.parseToJsonElement(javaClass.getResource("/griffin/list-parity.json")!!.readText()).jsonObject
        val st = json.decodeFromJsonElement(com.stellaforge.moonlet.core.griffin.GriffinState.serializer(), parity["state"]!!)
        val made = griffinHome(st, parity["now"]!!.jsonPrimitive.content.toDouble())
        val (order, _) = sheetOrder(made.menu, "sheet-archive")
        assertEquals("admin.cc/archive{}", order.dropLast(1).last(), "알파 줄 바로 위가 통합 보관함")
        assertTrue("admin.cc/schedules{}" in order && order.indexOf("admin.cc/schedules{}") < order.indexOf("admin.cc/archive{}"))
    }

    @Test
    fun alphaSwitchInHomeSheetSavesOnDevice() {
        val settings = PropertiesSettings(Properties())
        val store = GriffinAlphaStore(settings)
        Scene(W, SHEET_H) {
            val on by store.on.collectAsState()
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(on, store::set)) {
                Column { HomeMenuSheet(home.title, home.menu, run = {}, close = {}) }
            }
        }.use { s ->
            var y = SHEET_H - 8f // 맨 아래 카드가 알파 — 아래에서부터 눌러 처음 바뀌는 자리
            while (!store.on.value && y > 0) {
                s.tap(80f, y)
                y -= 8f
            }
        }
        assertTrue(store.on.value, "알파 줄을 누르면 켜진다")
        assertTrue(GriffinAlphaStore(settings).on.value, "기기에 바로 남는다")
    }

    @Test
    fun phoneHomeHasOneMenuButtonAndRepoAddFab() {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val topBar = TopBarState()
        val store = GriffinAlphaStore(PropertiesSettings(Properties()))
        Scene(W, PHONE_H) {
            val on by store.on.collectAsState()
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(on, store::set)) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        // [+ 레포 추가]는 레포 탭에만 있다(LEADER-776 — 두 탭은 GriffinHomeTabsTest)
                        ChatListScreen(listState(home).also { it.tab = HOME_REPOS }, emptyFlow(), remember { LazyListState() }, title = null,
                            onBack = null, onOpen = { r, p -> opened += r to p }, live = false)
                    }
                }
            }
        }.use { s ->
            s.save("phone-home")
            val plain = s.pixels()
            // 엔진 입구는 [⋮] 하나에 모은다(LEADER-755). 그 바로 왼쪽은 노바 버튼 하나뿐이다(집주인 결정 UP-255, LEADER-889 — NovaTest).
            // 그보다 왼쪽(옛 아이콘 자리)은 비었다: 눌러도 아무것도 열리지 않고 그림도 그대로
            s.tap(W - 120f, BAR / 2f)
            assertTrue(opened.isEmpty() && s.pixels().contentEquals(plain), "상단 바 아이콘은 [노바] [⋮] 둘뿐")
            s.tap(W - 72f, BAR / 2f)
            assertEquals(listOf("chat/new" to mapOf("scope" to "nova", "target" to "admin.cc")), opened, "[⋮] 왼쪽은 노바")
            opened.clear()
            s.frames(60) // 노바 버튼 물결이 사라진 뒤 [⋮] 시트를 견준다
            // 오른쪽 아래 [+ 레포 추가] → 레포 관리(add=1)
            var y = PHONE_H - 8f
            while (opened.isEmpty() && y > PHONE_H - 120f) {
                s.tap(W - 50f, y)
                y -= 8f
            }
            assertEquals("admin.cc/repos" to mapOf("add" to "1"), opened.singleOrNull(), "FAB는 레포 관리의 '레포 추가'를 연다")
            // [⋮]를 누르면 시트가 뜬다(그림이 바뀐다)
            s.tap(W - 28f, BAR / 2f)
            s.frames(30)
            assertTrue(s.pixels().zip(plain).count { (a, b) -> a != b } > 20_000, "[⋮]를 누르면 '그리핀' 시트가 뜬다")
            s.save("phone-home-sheet")
        }
    }

    /** 넓은 창 두 칸: 왼쪽 칸이 그리핀 홈이면 그 칸 상단 바에 [⋮]·[닫기]가 있고, 시트를 그린다(첨부용 그림). */
    @Test
    fun drawWideLeftPaneMenu() {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        Scene(DESK_W, DESK_H) {
            CompositionLocalProvider(LocalGriffinAlpha provides GriffinAlpha(false) {}) {
                PaneStrip(listOf("list", "right")) { item, _ ->
                    if (item == "list") ChatListScreen(listState(home), emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                        onOpen = { r, p -> opened += r to p }, onFold = {}, live = false)
                }
            }
        }.use { s ->
            s.frames(40)
            s.save("desktop-two-pane")
            val plain = s.pixels()
            // 왼쪽 칸 오른쪽 끝부터 왼쪽으로 눌러 [⋮]를 찾는다(시트가 뜨면 그림이 크게 바뀐다)
            var x = LEFT - 8f
            while (x > LEFT - 120f && s.pixels().zip(plain).count { (a, b) -> a != b } < 20_000) {
                s.tap(x, BAR / 2f)
                s.frames(20)
                x -= 8f
            }
            assertTrue(opened.isEmpty(), "상단 바를 눌러 화면이 열리지 않는다 — 입구는 시트 안에 있다")
            s.save("desktop-two-pane-sheet")
        }
    }

    /** [+ 레포 추가](add=1)로 연 레포 관리는 '레포 추가' 카드까지 내려가 '폴더 경로' 칸에 포커스한다. add 없이 열면 위에서 시작한다. */
    @Test
    fun repoAddOpensWithPathFieldInView() {
        val many = ChatPage(title = "레포 관리", repos = ReposPage(
            intro = "세션을 열 폴더를 등록해요. 홈 폴더 아래만 되고 ~/로 시작해 적어도 돼요. ~/srv 아래(운영 배포 클론)는 안 돼요.",
            items = (1..9).map { RepoItem(it, "repo-$it", "/Users/stella/workspace/repo-$it") }))
        fun draw(params: Map<String, String>, name: String): Int {
            val state = ChatPageState(Repo(home, many), "admin.cc/repos", params, CoroutineScope(Dispatchers.Unconfined),
                action = { _, _, _ -> emptyList() }, run = {}).also { runBlocking { it.load() } }
            return Scene(W, PHONE_H) {
                ChatPageScreen(state, emptyFlow(), remember { LazyListState() }, onBack = {}, live = false)
            }.use { s ->
                s.frames(40)
                s.save(name)
                s.count(s.accent)
            }
        }
        val top = draw(emptyMap(), "repos")
        val add = draw(mapOf("add" to "1"), "repos-add")
        // 카드의 [추가] 버튼(accent 칠)과 포커스된 칸 테두리(accent)가 화면에 들어온다
        assertTrue(add > top + 2_000, "add=1이면 '레포 추가' 카드가 보이게 내려가고 칸에 포커스한다 (accent 픽셀 $top → $add)")
    }

    private companion object {
        const val W = 360
        const val PHONE_H = 640
        const val SHEET_H = 560
        const val BAR = 64
        const val DESK_W = 1100
        const val DESK_H = 700
        const val LEFT = 360
        const val D = 2
    }
}
