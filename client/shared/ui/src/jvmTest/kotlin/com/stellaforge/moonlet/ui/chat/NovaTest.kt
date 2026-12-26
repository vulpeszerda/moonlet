package com.stellaforge.moonlet.ui.chat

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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.CoveringAlpha
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.components.NovaGlyph
import com.stellaforge.moonlet.ui.components.NovaGradientStops
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertSame
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 노바(메뉴별 AI 도우미, 집주인 지시 LEADER-889 · 설계 UX-232):
 * - 그리핀 홈 앱 바 [⋮] 바로 왼쪽에 노바 버튼(UP-255) — 누르면 그리핀 노바 새 대화(scope nova · target admin.cc).
 * - 문양은 Amazon Nova 로고 그대로(LEADER-919): 라이트·다크 같은 색(테마로 물들이지 않음), 빛 효과 없음(UP-271 E0).
 * - 노바 새 대화·대화 앱 바: [←] [문양] 제목 / '그리핀'(UX-251 — 읽기 전용 글을 지움). 대화 [⋮]: 이전 대화 · 새 대화.
 * - 입력창 아랫줄 모델 칩(그리핀 부품 그대로, LEADER-934). 새 대화 위에 에이전트 칩 줄 — 노바가 고를 수 있는 에이전트
 *   (Claude·Codex·grok·Kimi Code·OpenCode — 도구 제한을 실행 전에 지키는 것만, Moonlet #733)가 둘 이상이라 그리핀 새 세션 칩 그대로 보인다.
 * 데이터는 서버 응답 그대로(resources/griffin/nova-*.json — 서버 test_nova.test_nova_screen_fixtures_for_the_app이 쓴다).
 * 그림은 build/nova/, MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/png/nova-*.png에도(라이트·다크, 360dp 폭).
 * scripts/ui-snapshot.sh가 이 시험을 돌려 index.html에 싣는다: nova-new · nova-new-menu-open(새 대화 위 [⋮] 시트 — 이전 대화 한 줄, LEADER-952) · nova-session · nova-session-menu-open(대화 위 [⋮] 시트) — DV-1226.
 */
@OptIn(ExperimentalComposeUiApi::class)
class NovaTest {
    private val json = Json { ignoreUnknownKeys = true }
    private fun res(name: String) = javaClass.getResource("/griffin/$name")!!.readText()
    private val home = json.decodeFromString(ChatList.serializer(), res("list-home.json"))
    private val novaNew = json.decodeFromString(ChatNew.serializer(), res("nova-new.json"))
    private val novaView = json.decodeFromString(ChatView.serializer(), res("nova-session.json"))
    private val outs = listOfNotNull(File("build/nova"), System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png") })
        .onEach { it.mkdirs() }

    private class Repo(val list: ChatList? = null, val view: ChatView? = null, val new: ChatNew? = null) : ChatRepository {
        val asked = mutableListOf<Map<String, String>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = view!!
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun list(params: Map<String, String>, q: String) = list!!
        override suspend fun newSession(params: Map<String, String>): ChatNew = new!!.also { asked += params }
        override suspend fun state() = GriffinState()
        override suspend fun repoGit(rid: String): RepoGit = error("노바 대화에는 브랜치 칩이 없다")
        override suspend fun start(request: StartRequest): Int = 41
    }

    private inner class Scene(h: Int, mode: ThemeMode, content: @Composable () -> Unit) : AutoCloseable {
        private var t = 0L
        val scene = ImageComposeScene(W * D, h * D, Density(D.toFloat())) {
            MoonletTheme(mode, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
                }
            }
        }

        init { frames() }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun image(): Image = scene.render(t)
        fun save(name: String) = image().encodeToData(EncodedImageFormat.PNG)!!.bytes.let { b -> outs.forEach { File(it, "$name.png").writeBytes(b) } }
        fun bitmap(): Bitmap = Bitmap.makeFromImage(image())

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

    /** 앱 바 아이콘 칸 하나(48dp 정사각형, 오른쪽 끝에서 [fromRight]번째 칸 — 0이 [⋮])의 픽셀. */
    private fun barSlot(b: Bitmap, fromRight: Int): List<Color> {
        val right = (W - 4 - 48 * fromRight) * D
        return (8 * D until 56 * D).flatMap { y -> (right - 48 * D until right).map { x -> Color(b.getColor(x, y)) } }
    }

    private fun near(c: Color, target: Color, tol: Float = 0.12f) =
        kotlin.math.abs(c.red - target.red) < tol && kotlin.math.abs(c.green - target.green) < tol && kotlin.math.abs(c.blue - target.blue) < tol

    @Test
    fun griffinHomeBarHasNovaLeftOfMenuThatOpensNovaNewChat() {
        val shown = mutableMapOf<ThemeMode, List<Color>>()
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val opened = mutableListOf<Pair<String, Map<String, String>>>()
            val topBar = TopBarState()
            val state = ChatListState(Repo(list = home), emptyMap(), CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
            Scene(PHONE_H, mode) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        ChatListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = null,
                            onOpen = { r, p -> opened += r to p }, live = false)
                    }
                }
            }.use { s ->
                s.save(if (mode == ThemeMode.DARK) "nova-griffin-home.dark" else "nova-griffin-home")
                val b = s.bitmap()
                // [⋮] 바로 왼쪽 칸에 문양: 로고 끝 색(보라·주황 쪽)이 둘 다 보이고, [⋮] 칸에는 없다
                val slot = barSlot(b, 1)
                assertTrue(slot.any { near(it, Color(0xFF6842FF), 0.2f) }, "$mode: [⋮] 왼쪽 칸에 보라(로고 왼위)")
                assertTrue(slot.any { near(it, Color(0xFFFF6200), 0.2f) || near(it, Color(0xFFF0508A), 0.2f) }, "$mode: 같은 칸에 주황 쪽(로고 오른아래)")
                assertTrue(barSlot(b, 0).none { near(it, Color(0xFF6842FF), 0.2f) }, "$mode: [⋮] 칸은 그대로")
                shown[mode] = slot.filter { it.alpha > 0.99f && (it.red - it.blue).let { d -> kotlin.math.abs(d) > 0.25f } }
                // 누르면 그리핀 노바 새 대화(늘 새 대화 — 대화는 첫 메시지 때 생긴다)
                s.tap(W - 4 - 48 - 24f, BAR / 2f)
                assertEquals(listOf("chat/new" to mapOf("scope" to "nova", "target" to "admin.cc")), opened, "$mode: 노바 새 대화를 연다(공통 이름, LEADER-936)")
            }
        }
        // 테마로 물들이지 않는다: 라이트·다크에서 문양 한가운데 줄의 색이 같다(바탕과 섞인 가장자리 말고 속이 찬 픽셀)
        val light = shown[ThemeMode.LIGHT]!!.map { it.toString() }.toSet()
        val dark = shown[ThemeMode.DARK]!!.map { it.toString() }.toSet()
        assertTrue(light.isNotEmpty() && (light intersect dark).size * 2 > light.size, "라이트·다크 문양 색이 같다(겹침 ${(light intersect dark).size}/${light.size})")
    }

    /**
     * 롤플레이 세션(UX-366, LEADER-1210): 서버가 `nova`(노바 대상)를 주면 앱 바가 `[←] 제목… [찾기] [노바] [⋮]` — 노바는 [⋮] 바로 왼쪽,
     * 누르면 그 롤플레이 노바 새 대화. `nova`가 없는 그리핀 세션은 지금처럼 `[찾기] [⋮]`(그 칸은 찾기). 데이터는 서버 응답 그대로
     * (resources/griffin/rp-session.json — 서버 test_rp_nova.test_roleplay_session_fixture_for_the_app이 쓴다).
     */
    @Test
    fun roleplaySessionBarHasNovaLeftOfMenuOnlyWhenServerGivesTarget() {
        val rp = json.decodeFromString(ChatView.serializer(), res("rp-session.json"))
        assertEquals("rp:338", rp.nova)
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val dark = if (mode == ThemeMode.DARK) ".dark" else ""
            for ((view, name) in listOf(rp to "rp-session", rp.copy(nova = null) to "rp-session-plain")) {
                val opened = mutableListOf<Pair<String, Map<String, String>>>()
                val session = ChatSession(Repo(view = view), view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
                val bar = TopBarState()
                Scene(PHONE_H, mode) {
                    Column {
                        MoonletTopBar(bar)
                        CompositionLocalProvider(LocalTopBar provides bar) {
                            ChatSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { r, p -> opened += r to p },
                                onOpenUrl = {}, onLeave = {}, live = false)
                        }
                    }
                }.use { s ->
                    s.save("$name$dark")
                    val b = s.bitmap()
                    val purple = { c: Color -> near(c, Color(0xFF6842FF), 0.2f) }
                    assertTrue(barSlot(b, 0).none(purple), "$mode $name: [⋮] 칸은 그대로")
                    s.tap(W - 4 - 48 - 24f, BAR / 2f) // [⋮] 바로 왼쪽 칸
                    if (view.nova != null) {
                        assertTrue(barSlot(b, 1).any(purple), "$mode: [⋮] 바로 왼쪽 칸에 노바 문양")
                        assertTrue(barSlot(b, 2).none(purple), "$mode: 그 왼쪽은 [찾기]")
                        assertEquals(listOf("chat/new" to mapOf("scope" to "nova", "target" to "rp:338")), opened, "$mode: 그 롤플레이 노바 새 대화")
                        assertTrue(!session.find.open, "$mode: 노바를 눌러 찾기가 열리지 않는다")
                    } else {
                        assertTrue(barSlot(b, 1).none(purple), "$mode: nova 없으면 노바 버튼 없음")
                        assertTrue(opened.isEmpty() && session.find.open, "$mode: 그 칸은 [찾기](지금과 같다)")
                    }
                    assertEquals(view.title, bar.title, "$mode $name: 제목(넘치면 말줄임)")
                }
            }
        }
    }

    /**
     * 롤플레이 홈(UX-375, LEADER-1229): 서버 목록 데이터가 `nova`(노바 대상 `rp`)를 주면 앱 바 오른쪽이 `[노바][보관함]` — 노바는 서버 actions 앞,
     * 누르면 롤플레이 전반 노바 새 대화. `nova`가 없는 목록(옛 서버·그리핀 레포 세션 목록)은 지금처럼 `[보관함]`만. 데이터는 서버 응답 그대로
     * (resources/griffin/rp-list.json — 서버 test_rp_nova.test_roleplay_list_fixture_for_the_app이 쓴다).
     */
    @Test
    fun roleplayHomeBarHasNovaLeftOfArchiveOnlyWhenServerGivesTarget() {
        val rp = json.decodeFromString(ChatList.serializer(), res("rp-list.json"))
        assertEquals("rp", rp.nova)
        assertEquals(listOf("archive"), rp.actions.map { it.icon })
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val dark = if (mode == ThemeMode.DARK) ".dark" else ""
            for ((list, name) in listOf(rp to "rp-home", rp.copy(nova = null) to "rp-home-plain")) {
                val opened = mutableListOf<Pair<String, Map<String, String>>>()
                val state = ChatListState(Repo(list = list), mapOf("list" to "roleplay"), CoroutineScope(Dispatchers.Unconfined))
                    .also { runBlocking { it.load() } }
                val bar = TopBarState()
                Scene(PHONE_H, mode) {
                    Column {
                        MoonletTopBar(bar)
                        CompositionLocalProvider(LocalTopBar provides bar) {
                            ChatListScreen(state, emptyFlow(), remember { LazyListState() }, title = null, onBack = {},
                                onOpen = { r, p -> opened += r to p }, live = false)
                        }
                    }
                }.use { s ->
                    s.save("$name$dark")
                    val b = s.bitmap()
                    val purple = { c: Color -> near(c, Color(0xFF6842FF), 0.2f) }
                    assertTrue(barSlot(b, 0).none(purple), "$mode $name: 맨 오른쪽은 [보관함] 그대로")
                    if (list.nova != null) {
                        assertTrue(barSlot(b, 1).any(purple), "$mode: [보관함] 바로 왼쪽 칸에 노바 문양")
                        s.tap(W - 4 - 48 - 24f, BAR / 2f)
                        assertEquals(listOf("chat/new" to mapOf("scope" to "nova", "target" to "rp")), opened, "$mode: 롤플레이 전반 노바 새 대화")
                    } else {
                        assertTrue(barSlot(b, 1).none(purple), "$mode: nova 없으면 노바 버튼 없음")
                    }
                    opened.clear()
                    s.tap(W - 4 - 24f, BAR / 2f) // 맨 오른쪽 칸 = [보관함]
                    val (route, params) = opened.single()
                    assertTrue(route.endsWith("archive") && params["list"] == "roleplay", "$mode $name: [보관함]은 그대로 롤플레이 보관함($route $params)")
                }
            }
        }
    }

    @Test
    fun logoEndsKeepThreeToOneOnAppBarBackgrounds() {
        // 앱 바 바탕: 맨 위(화면 바탕 bg) · 스크롤됨(92% surface가 bg 위에) — 라이트·다크
        val bars = listOf(LightMoonletColors, DarkMoonletColors).flatMap { c -> listOf(c.bg, c.surface.copy(alpha = CoveringAlpha).compositeOver(c.bg)) }
        for ((_, stop) in NovaGradientStops) for (bar in bars) {
            val (hi, lo) = listOf(stop.luminance(), bar.luminance()).sortedDescending()
            val ratio = (hi + 0.05f) / (lo + 0.05f)
            assertTrue(ratio >= 3f, "로고 색 $stop · 바탕 $bar 대비 $ratio < 3:1")
        }
    }

    /**
     * 서재 뷰어 위 막대(UX-397): 글 읽기 막대 바탕은 앱 테마 bg(위 시험의 라이트·다크 bg와 같다 — TextReader Bars `c.bg`),
     * 만화 막대는 ReaderColors.COMIC_BAR. 읽기 테마 바탕(흰 바탕·종이·어두움·검정)은 본문 바탕이라 막대 밑에 깔리지 않지만 UX 요청대로 함께 잰다.
     * 문양 색은 바꾸지 않는다(집주인 결정 LEADER-919) — 3:1에 못 미치는 바탕은 아래 shortBars에 적고 /UX에 알렸다(DV-9979).
     * 만화 막대는 다크 surface로 바꿔 3:1을 지킨다(UX-398 → LEADER-1293). '종이'는 막대 밑에 깔리지 않아 남긴다.
     */
    @Test
    fun logoEndsOnReaderBarBackgrounds() {
        fun ratio(a: Color, b: Color): Float { val (hi, lo) = listOf(a.luminance(), b.luminance()).sortedDescending(); return (hi + 0.05f) / (lo + 0.05f) }
        val comicBar = com.stellaforge.moonlet.ui.theme.ReaderColors.COMIC_BAR
        val bars = mapOf("만화 막대" to comicBar) +
            com.stellaforge.moonlet.ui.theme.ReaderColors.THEMES.associate { "읽기 테마 ${it.label}" to it.bg }
        val measured = bars.flatMap { (name, bg) -> NovaGradientStops.map { (_, stop) -> Triple(name, stop, ratio(stop, bg)) } }
        val short = measured.filter { it.third < 3f }.map { "${it.first}·${it.second.value.toString(16).take(8)}" }.toSet()
        // 잰 값: 종이 · 주황 끝 2.5대(DV-9979) — 만화 막대는 보라 끝 약 3.14, 나머지는 3:1 이상
        val shortBars = setOf("읽기 테마 종이")
        assertEquals(shortBars, short.map { it.substringBefore('·') }.toSet(), "3:1 미달 바탕이 바뀌었다 — 잰 값: ${measured.filter { it.third < 3.2f }}")
        // 막대와 만화 바탕(검정)은 층이 보이게 ΔL* 5 이상(LEADER-857과 같은 기준)
        fun lStar(c: Color): Float { val y = c.luminance(); return if (y > 0.008856f) 116f * Math.cbrt(y.toDouble()).toFloat() - 16f else 903.3f * y }
        val dL = lStar(comicBar) - lStar(com.stellaforge.moonlet.ui.theme.ReaderColors.COMIC_BG)
        assertTrue(dL >= 5f, "만화 막대와 만화 바탕 ΔL* $dL < 5")
    }

    @Test
    fun novaNewChatAndSessionBarsCarryGlyphAndSessionMenuOpensPreviousAndNew() {
        val params = mapOf("scope" to "nova", "target" to "admin.cc")
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val dark = if (mode == ThemeMode.DARK) ".dark" else ""
            // 새 대화: [←] [문양] 노바 / 그리핀 — 서버 데이터로 그리고, 그리핀 저장소(레포 줄)로 그리지 않는다. 아랫줄에 모델 칩
            val repo = Repo(new = novaNew)
            val newState = ChatNewState(repo, params, CoroutineScope(Dispatchers.Unconfined), action = { _, _, _ -> emptyList() }, run = {},
                store = GriffinData(repo)).also { runBlocking { it.load() } }
            val newBar = TopBarState()
            Scene(PHONE_H, mode) {
                Column {
                    MoonletTopBar(newBar)
                    CompositionLocalProvider(LocalTopBar provides newBar) {
                        ChatNewScreen(newState, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false)
                    }
                }
            }.use { s ->
                s.save("nova-new$dark")
                assertEquals(listOf(params), repo.asked)
                assertEquals("노바" to "그리핀", newBar.title to newBar.subtitle)
                assertSame(NovaGlyph, newBar.titleIcon, "앱 바 제목 앞에 노바 문양")
                assertTrue(newState.data!!.repoLine == null, "레포 줄 없음")
                assertEquals(listOf("claude", "codex", "grok", "kimi", "opencode"), newState.data!!.agents.map { it.id },
                    "에이전트 칩 줄: 노바가 고를 수 있는 에이전트(#733)")
                val chip = newState.data!!.composer.tools.orEmpty().single()
                assertEquals("model" to "기본 · sonnet 5", chip.type to chip.label, "새 대화 아랫줄 모델 칩(그리핀 새 세션과 같은 부품)")
                assertTrue(chip.choices.map { it.id } == listOf("claude-sonnet-5", "fable", "opus", "sonnet", "haiku"), "노바 기본 줄 + 그리핀 모델(fable 포함, LEADER-1481)")
                assertTrue(newBar.actions != null, "새 대화 앱 바 오른쪽에 [⋮](LEADER-952)")
            }
            // 새 대화 [⋮] → '이전 대화' 한 줄 시트(LEADER-952 · UX-253): 앱 바 [⋮]를 실제로 누르고, 그 줄을 누르면 노바 이전 대화 목록으로
            val navs = mutableListOf<JsonObject>()
            val menuRepo = Repo(new = novaNew)
            val menuState = ChatNewState(menuRepo, params, CoroutineScope(Dispatchers.Unconfined), action = { _, _, _ -> emptyList() },
                run = { navs += it }, store = GriffinData(menuRepo)).also { runBlocking { it.load() } }
            val menuBar = TopBarState()
            Scene(PHONE_H, mode) {
                Column {
                    MoonletTopBar(menuBar)
                    CompositionLocalProvider(LocalTopBar provides menuBar) {
                        ChatNewScreen(menuState, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false)
                    }
                }
            }.use { s ->
                s.tap(W - 4 - 24f, BAR / 2f) // 앱 바 맨 오른쪽 칸 = [⋮]
                s.frames(30)
                s.save("nova-new-menu-open$dark")
                var y = PHONE_H - 8f
                while (navs.isEmpty() && y > PHONE_H / 2f) {
                    s.tap(120f, y)
                    y -= 8f
                }
            }
            assertEquals(listOf("navigate" to "admin.cc"), navs.map { it["type"]!!.jsonPrimitive.content to it["route"]!!.jsonPrimitive.content },
                "$mode: 이전 대화 줄 → 노바 이전 대화 목록")
            assertEquals(params, (navs.single()["params"] as JsonObject).mapValues { it.value.jsonPrimitive.content })
            // 대화: 제목 = 대화 제목 · 같은 문양 · 아래 줄 그리핀 · 입력창 아랫줄 모델 칩 · 답 안 세션 링크는 글 흐름 안
            val session = ChatSession(Repo(view = novaView), novaView.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
            val bar = TopBarState()
            Scene(PHONE_H, mode) {
                Column {
                    MoonletTopBar(bar)
                    CompositionLocalProvider(LocalTopBar provides bar) {
                        ChatSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
            }.use { s ->
                s.save("nova-session$dark")
                assertEquals(novaView.title to "그리핀", bar.title to bar.subtitle)
                assertSame(NovaGlyph, bar.titleIcon)
                assertEquals(listOf("model"), novaView.composer.tools.orEmpty().map { it.type }, "대화 입력창 아랫줄 모델 칩(다음 턴부터)")
            }
            // 펼친 입력창(그리핀 대화와 같다 — 접힌 한 줄 카드에는 칩이 없고, 눌러 펼치면 아랫줄에 모델 칩, LEADER-934)
            val focused = ChatSession(Repo(view = novaView), novaView.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
            val focusBar = TopBarState()
            Scene(PHONE_H, mode) {
                Column {
                    MoonletTopBar(focusBar)
                    CompositionLocalProvider(LocalTopBar provides focusBar) {
                        ChatSessionScreen(focused, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
            }.use { s ->
                s.tap(W / 2f, PHONE_H - 60f) // 접힌 입력창 카드(맨 아래)를 누른다
                s.frames(30)
                s.save("nova-session-open$dark")
            }
            // 화면 점검용(DV-1226, UX-250): 대화 위에 [⋮]로 연 바텀시트가 뜬 모습 그대로
            val openSession = ChatSession(Repo(view = novaView), novaView.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
            val openBar = TopBarState()
            Scene(PHONE_H, mode) {
                Column {
                    MoonletTopBar(openBar)
                    CompositionLocalProvider(LocalTopBar provides openBar) {
                        ChatSessionScreen(openSession, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
                ChatSheetHost(ChatSheet.Menu, novaView.title, novaView.menu, op = { _, _ -> }, open = {}, act = {})
            }.use { s ->
                s.frames(30)
                s.save("nova-session-menu-open$dark")
            }
            // [⋮] 바텀시트: 이전 대화(이 메뉴 노바 목록) · 새 대화 · 대화 링크 복사(LEADER-1230, DV-5907) — 모두 아이콘 있는 같은 꼴 줄
            val ran = mutableListOf<ChatDo>()
            Scene(SHEET_H, mode) { Column { SessionMenuSheet(novaView.title, novaView.menu, run = { ran += it }, close = {}) } }.use { s ->
                s.save("nova-session-menu$dark")
                var y = 70f
                while (y < SHEET_H) {
                    s.tap(120f, y)
                    y += 8f
                }
            }
            assertEquals(listOf("admin.cc" to params, "admin.cc/new" to params),
                ran.filter { it.route != null }.map { it.route!! to it.params }.distinct(), "$mode: 위에서부터 이전 대화 · 새 대화")
            assertEquals(listOf("moonlet://griffin/${novaView.id}" to "대화 링크를 복사했어요"),
                ran.filter { it.copy != null }.map { it.copy to it.message }.distinct(), "$mode: 맨 끝 줄은 대화 링크 복사")
            assertEquals("moonlet://griffin/${novaView.id}", ran.last().copy, "$mode: 링크 줄은 맨 아래(위에서부터 눌러 마지막)")
        }
        assertEquals(listOf("history", "add", "link"), novaView.menu.map { it.icon })
        assertTrue(novaView.items.any { it.type == "answer" }, "실제 서버 대화 데이터(답 줄)")
        assertEquals("nova", novaView.glyph)
        assertEquals("admin.cc", (novaNew.start["target"])?.jsonPrimitive?.content)
    }

    private companion object {
        const val W = 360
        const val PHONE_H = 640
        const val SHEET_H = 360
        const val BAR = 64
        const val D = 2
    }
}
