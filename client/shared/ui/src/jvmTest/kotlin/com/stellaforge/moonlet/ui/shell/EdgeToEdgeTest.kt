package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.mutableStateMapOf
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import kotlinx.serialization.json.Json
import kotlin.test.assertTrue
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import org.jetbrains.skia.Rect as SkRect
import org.jetbrains.skia.Surface as SkSurface
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * edge-to-edge(DV-481): 바탕은 시스템 바 밑까지, 글·버튼은 안전 영역 안. JVM에는 OS 시스템 바가 없어
 * [LocalExtraInsets]에 가짜 상태 표시줄(위 24dp)·내비게이션 바(아래 24dp)를 넣어 화면 틀을 그린다.
 * MOONLET_UI_SNAPSHOT_DIR이 있으면 <dir>/png/edge-*.png에 고치기 전(예전 앱 뿌리의 safeDrawingPadding을 그대로 흉내) | 뒤를 나란히 쓴다.
 */
class EdgeToEdgeTest {
    private val tabs = listOf(Tab("home", "홈", null), Tab("checklist", "할 일", null), Tab(ALL, "전체", null))
    private val phoneBars = WindowInsets(top = STATUS, bottom = NAV)

    @Test
    fun topBarColorReachesUnderStatusBar() {
        // 다크: 예전에는 상태 표시줄 자리가 surface(#161B22) 띠였다. 이제 상단 바 색(bg)이 화면 맨 위까지 온다.
        val dark = render(ThemeMode.DARK) {}
        assertNear(DarkMoonletColors.bg.toArgb(), dark.pixel(300, 10), "상태 표시줄 자리(다크)")
        // 라이트 카드 화면: 상단 바가 bg_grouped라 상태 표시줄 자리도 그 색이다.
        val light = render(ThemeMode.LIGHT) {
            ScreenScaffold("홈", loading = false, error = null, background = LightMoonletColors.bgGrouped) {}
        }
        assertNear(LightMoonletColors.bgGrouped.toArgb(), light.pixel(300, 10), "상태 표시줄 자리(라이트 카드 화면)")
    }

    @Test
    fun contentFillsScreenAndBarsBecomeListPadding() {
        var content: Rect? = null
        var top: Dp? = null
        var bottom: Dp? = null
        val image = render(ThemeMode.DARK) {
            Box(Modifier.fillMaxSize().onGloballyPositioned { content = it.boundsInRoot() })
            top = LocalTopBarInset.current()
            bottom = LocalBottomBarInset.current
        }
        // 본문은 화면 맨 위(상태 표시줄 뒤)부터 아래 끝(탭 바·내비게이션 바 뒤)까지 그린다(DV-494).
        // 예전(DV-481)에는 상태 표시줄 + 상단 바 = 88dp 아래에서 시작해 그 뒤로 비칠 내용이 없었다.
        assertEquals(0f, content!!.top)
        assertEquals(640f, content!!.bottom)
        // 가리는 높이는 목록 여백으로 넘긴다: 위 = 상태 표시줄 24 + 상단 바 64, 아래 = 탭 바 64 + 12 + 내비게이션 바 24.
        assertEquals(88.dp, top)
        assertEquals(100.dp, bottom)
        assertEquals(DarkMoonletColors.surfaceRaised.toArgb(), image.pixel(30, 570), "탭 바 면")
        assertEquals(DarkMoonletColors.bg.toArgb(), image.pixel(180, 630), "내용이 없을 때 내비게이션 바 자리는 바탕")
    }

    @Test
    fun hiddenTopBarLeavesStatusBarAsListPadding() {
        // 스크롤로 상단 바가 다 숨으면 목록 위 여백은 상태 표시줄만큼만 남는다(내용은 그 뒤로도 그려진다).
        var top: Dp? = null
        render(ThemeMode.LIGHT, chrome = hiddenChrome()) { top = LocalTopBarInset.current() }
        assertEquals(24.dp, top)
    }

    @Test
    fun listStartsBelowTopBarAtRest() {
        // 맨 위에서는 첫 줄이 상단 바 아래(24 + 64 + 화면 위 여백 16)에서 시작한다 — 가리지 않는다.
        var first: Rect? = null
        render(ThemeMode.LIGHT) {
            ScreenScaffold("홈", loading = false, error = null) {
                LazyColumn(Modifier.fillMaxSize(), contentPadding = ScreenContentPadding) {
                    items(40) { i -> Box(Modifier.fillMaxWidth().height(48.dp).let { if (i == 0) it.onGloballyPositioned { c -> first = c.boundsInRoot() } else it }) }
                }
            }
        }
        assertEquals(104f, first!!.top)
    }

    @Test
    fun listGroupFirstStartsRightBelowTopBar() {
        // 첫 노드가 전폭 목록이면 화면 위 여백 16만 뺀다(LEADER-640): 24 + 64 = 88. 줄 위 여백은 빼지 않는다 —
        // 빼면 첫 줄 위 12dp가 상단 바 밑에 깔려 그 줄만 낮아 보였다(LEADER-699). 첫 노드가 글이면 그대로 24 + 64 + 16 = 104.
        for ((first, expected) in listOf("""{"type":"card","variant":"list","padding":"none","children":[$ROW,$ROW]}""" to 88.dp,
                                         """{"type":"text","text":"안내"}""" to 104.dp)) {
            val list = LazyListState()
            render(ThemeMode.LIGHT) { Screen("admin.cc/repo", first, list) }
            assertEquals(expected, with(Density(1f)) { list.layoutInfo.beforeContentPadding.toDp() }, "첫 노드 $first")
        }
    }

    @Test
    fun listGroupFirstRowIsNotUnderTopBar() {
        // 집주인 지적(LEADER-699): 그리핀 레포 목록·세션 목록의 첫 줄(누르면 회색 면)이 상단 바 밑에 깔려 윗부분이 잘려 보였다.
        // 서버 cc.py 두 화면 모양으로, 맨 위에서 첫 줄 면의 위끝이 상단 바 아래끝(상태 표시줄 24 + 바 64) 아래에 있는지 본다.
        val repoList = """{"type":"card","variant":"list","padding":"none","children":[
            {"type":"list_item","leading":{"type":"icon","name":"folder","color":"accent"},"headline":"moonlet","supporting":"열린 세션 47개 · 28분 전"},
            {"type":"list_item","leading":{"type":"icon","name":"folder","color":"accent"},"headline":"tftf","supporting":"열린 세션 2개 · 5시간 전"}]}"""
        val sessionList = """{"type":"card","variant":"list","padding":"none","children":[$ROW,$ROW,$ROW]}"""
        for ((route, first) in listOf("admin.cc" to repoList, "admin.cc/repo" to sessionList)) {
            val list = LazyListState()
            render(ThemeMode.LIGHT) { Screen(route, first, list) }
            val info = list.layoutInfo
            val rowTop = info.visibleItemsInfo.first().offset - info.viewportStartOffset
            assertTrue(rowTop >= (STATUS + 64.dp).value.toInt(), "$route: 첫 줄 위끝 $rowTop ≥ 상단 바 아래끝 88")
        }
    }

    @Composable
    private fun Screen(route: String, first: String, list: LazyListState) {
        val s = Json { ignoreUnknownKeys = true }.decodeFromString<UiScreen>("""{"route":"$route","title":"moonlet","body":[$first]}""")
        val scope = remember { RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> }) }
        ServerScreenContent(s, s.title, scope, list, loading = false, error = null, onBack = null)
    }

    @Test
    fun scrolledContentShowsBehindStatusBarTopBarAndNavigationBar() {
        // 집주인 지적(LEADER-524): 바탕색만 끝까지 칠해지고 내용은 시스템 바 뒤로 안 들어갔다. 색만 보는 시험은 이것을 못 잡아서,
        // 여기서는 실제 내용(빨간 줄)을 스크롤해 두고 상태 표시줄·상단 바·내비게이션 바 자리에 그 빨강이 보이는지 본다.
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val image = render(mode) { RedList() }
            assertTinted(image.pixel(300, 10), "상태 표시줄 자리($mode)")
            assertTinted(image.pixel(200, 50), "상단 바 뒤($mode)")
            assertTinted(image.pixel(180, 632), "내비게이션 바 자리($mode)")
        }
        // 상단 바가 다 숨어도 상태 표시줄 가림막 뒤로 내용이 비치고, 상단 바 자리에는 내용이 그대로 보인다.
        val hidden = render(ThemeMode.LIGHT, chrome = hiddenChrome()) { RedList() }
        assertTinted(hidden.pixel(300, 10), "상단 바 숨김: 상태 표시줄 자리")
        assertEquals(RED.toArgb(), hidden.pixel(200, 50), "상단 바 숨김: 상단 바 자리")
    }

    @Test
    fun chatListRunsBehindComposerAndNavigationBar() {
        // 그리핀 대화(맨 아래 입력창): 대화가 입력창 위에서 끝나지 않고 입력창 뒤·내비게이션 바 뒤(화면 끝)까지 그려진다(DV-494).
        // 키보드가 열리면 내비게이션 바는 키보드 밑이라, 대화는 키보드 위 끝까지.
        for (keyboard in listOf(false, true)) {
            val h = if (keyboard) 340 else 640
            val list = LazyListState(10)
            var composer = 0f
            drawMode = ThemeMode.LIGHT
            draw(360, h, density = 1) {
                New(WindowInsets(top = STATUS, bottom = if (keyboard) 0.dp else NAV)) {
                    val topBar = remember { TopBarState() }
                    val chrome = remember { ChromeVisibility(maxHidePx = 1f) }
                    val spot = remember { SnackbarSpot() }
                    PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = { PhoneBar(tabs, "home") {} }, snackbar = spot, chrome = chrome,
                               keyboardUp = keyboard, background = topBar.background) {
                        CompositionLocalProvider(LocalTopBar provides topBar, LocalChromeVisibility provides chrome) {
                            val s = chatScreen()
                            val scope = remember { RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> }) }
                            ServerScreenContent(s, s.title, scope, list, loading = false, error = null, onBack = null)
                        }
                    }
                    composer = spot.composerHeight.value
                }
            }
            val info = list.layoutInfo
            // 목록 칸은 화면(키보드 위) 끝까지다.
            assertEquals(h, info.viewportSize.height, "키보드=$keyboard: 목록 칸 높이")
            // 보이는 줄 중 가장 아래 줄이 입력창이 덮은 자리(화면 아래 composer만큼)까지 내려와 있다 = 입력창 뒤에 대화가 그려진다.
            val lowest = info.visibleItemsInfo.maxOf { it.offset + it.size } - info.viewportStartOffset
            assertTrue(composer >= 48f, "입력창 높이를 틀에 알렸다($composer)")
            assertTrue(lowest > h - composer, "키보드=$keyboard: 가장 아래 줄 끝 $lowest > 입력창 위 끝 ${h - composer}")
            if (!keyboard) assertTrue(lowest > h - NAV.value, "내비게이션 바 자리까지 그려진다($lowest)")
            // 맨 아래까지 내리면 마지막 줄은 입력창 위 fade 시작 자리(16dp 위)에 선다(가리지도 옅어지지도 않음, LEADER-862·875).
            assertEquals(composer.dp + 16.dp, info.afterContentPadding.let { with(Density(1f)) { it.toDp() } }, "키보드=$keyboard: 목록 끝 여백")
        }
    }

    /** 서버 cc.py 세션 화면 모양(본문만 줄임) — 맨 아래 입력창이 있는 대화 화면. 따라가기(stick_bottom)는 꺼서 스크롤 위치를 고정한다. */
    private fun chatScreen() = Json { ignoreUnknownKeys = true }.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":false,
           "body":[${(1..40).joinToString(",") { """{"type":"text","text":"줄 $it"}""" }}],
           "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    /** 빨간 줄 40개를 200dp 내려 둔 화면 — 줄 사이 틈이 없어 화면 어디에 내용이 그려졌는지 색으로 바로 보인다. */
    @Composable
    private fun RedList() {
        ScreenScaffold("홈", loading = false, error = null) {
            LazyColumn(Modifier.fillMaxSize(), state = remember { LazyListState(0, 200) }, contentPadding = ScreenContentPadding) {
                items(40) { Box(Modifier.fillMaxWidth().height(48.dp).background(RED)) }
            }
        }
    }

    /** 반투명 층 너머로라도 빨강이 섞여 보인다(빨강 채널이 초록·파랑보다 뚜렷이 큼). 바탕만 있으면 세 채널이 거의 같다. */
    private fun assertTinted(argb: Int, where: String) {
        val r = argb shr 16 and 0xFF
        val g = argb shr 8 and 0xFF
        val b = argb and 0xFF
        assertTrue(r - g > 10 && r - b > 10, "$where: 내용(빨강)이 비쳐야 한다 — ${Integer.toHexString(argb)}")
    }

    @Test
    fun hiddenTopBarLeavesScreenColorUnderStatusBar() {
        // 라이트 카드 화면에서 상단 바가 다 숨으면 상태 표시줄 자리에 화면 바탕(bg_grouped)이 보인다.
        // 예전에는 틀 바탕(bg, 흰색)이 보여 회색 본문 위에 24dp 흰 띠가 남았다(DV-489, 셸 그림 shell-edge-home).
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val grouped = if (mode == ThemeMode.LIGHT) LightMoonletColors.bgGrouped else DarkMoonletColors.bgGrouped
            val image = render(mode, chrome = hiddenChrome()) {
                ScreenScaffold("홈", loading = false, error = null, background = grouped) {}
            }
            assertNear(grouped.toArgb(), image.pixel(300, 10), "상태 표시줄 자리($mode)")
            assertEquals(grouped.toArgb(), image.pixel(300, 40), "본문 맨 위($mode)")
        }
    }

    @Test
    fun chatScreenKeepsComposerAboveNavigationBar() {
        // 대화 화면은 탭 바를 치운다(DV-411). 그때 아래 여백은 내비게이션 바 높이라 입력창이 그 위에 선다.
        var inset: Dp? = null
        render(ThemeMode.LIGHT, chrome = ChromeVisibility(maxHidePx = 1f).apply { chatScreen = true }) {
            inset = LocalBottomBarInset.current
        }
        assertEquals(24.dp, inset)
    }

    @Test
    fun macSidebarColorReachesWindowTop() {
        // macOS 투명 제목 표시줄: 사이드바 색이 창 위끝까지 오고, 신호등 줄(28dp) 안에는 글이 없다(사이드바 줄 전체가 nav 한 색).
        drawMode = ThemeMode.LIGHT
        val image = draw(WIDE_W, WIDE_H, density = 1) { New(WindowInsets(top = MAC_TITLE)) { WideScene() } }
        val bitmap = Bitmap.makeFromImage(image)
        for (y in 0 until 28) for (x in 0 until 260) {
            assertEquals(LightMoonletColors.nav.toArgb(), bitmap.getColor(x, y), "신호등 줄의 사이드바 ($x, $y)")
        }
        assertEquals(LightMoonletColors.bgGrouped.toArgb(), bitmap.getColor(700, 5), "신호등 줄의 본문")
    }

    @Test
    fun snapshots() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png").apply { mkdirs() } } ?: return
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            drawMode = mode
            val suffix = if (mode == ThemeMode.DARK) ".dark" else ""
            val before = draw(360, 640) { Old(phoneBars) { PhoneScene() }; PhoneOverlay() }
            val after = draw(360, 640) { New(phoneBars) { PhoneScene() }; PhoneOverlay() }
            save(sideBySide(listOf(before, after)), File(dir, "edge-phone$suffix.png"))
            // 데스크톱 macOS: 예전 = OS 제목 표시줄(28dp 회색 줄) 아래에 앱, 이제 = 투명 줄 위에 신호등만.
            val macBefore = draw(WIDE_W, WIDE_H) {
                Column {
                    MacTitleBar(opaque = true)
                    Box(Modifier.weight(1f)) { New(WindowInsets(0, 0, 0, 0)) { WideScene() } }
                }
            }
            val macAfter = draw(WIDE_W, WIDE_H) { New(WindowInsets(top = MAC_TITLE)) { WideScene() }; MacTitleBar(opaque = false) }
            save(sideBySide(listOf(macBefore, macAfter)), File(dir, "edge-mac$suffix.png"))
        }
    }

    private var drawMode = ThemeMode.LIGHT

    private fun save(image: Image, file: File) {
        file.writeBytes(image.encodeToData(EncodedImageFormat.PNG)!!.bytes)
    }

    /** 예전 앱 뿌리: surface 면 위에 safeDrawingPadding(여기서는 가짜 시스템 바만큼 padding)으로 전부 들였다. */
    @Composable
    private fun Old(bars: WindowInsets, content: @Composable () -> Unit) {
        val d = androidx.compose.ui.platform.LocalDensity.current
        val ld = androidx.compose.ui.unit.LayoutDirection.Ltr
        Surface(Modifier.fillMaxSize()) {
            Box(
                Modifier.padding(
                    top = with(d) { bars.getTop(d).toDp() },
                    bottom = with(d) { bars.getBottom(d).toDp() },
                    start = with(d) { bars.getLeft(d, ld).toDp() },
                ),
            ) { content() }
        }
    }

    /** 지금 앱 뿌리: bg 면, 시스템 바는 화면 틀이 appSafeInsets로 피한다. */
    @Composable
    private fun New(bars: WindowInsets, content: @Composable () -> Unit) {
        CompositionLocalProvider(LocalExtraInsets provides bars) {
            Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
        }
    }

    @Composable
    private fun PhoneScene() {
        val topBar = remember { TopBarState() }
        PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = { PhoneBar(tabs, "home") {} }, snackbar = remember { SnackbarSpot() }, background = topBar.background) {
            CompositionLocalProvider(LocalTopBar provides topBar) {
                ScreenScaffold("홈", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
                    LazyColumn(Modifier.fillMaxSize(), contentPadding = ScreenContentPadding) {
                        items(12) { i -> Card("할 일 ${i + 1}") }
                    }
                }
            }
        }
    }

    @Composable
    private fun WideScene() {
        WideFrame(sidebar = { Sidebar(me, "home") {} }, snackbar = remember { SnackbarSpot() }) {
            ScreenScaffold("홈", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
                LazyColumn(Modifier.fillMaxSize(), contentPadding = ScreenContentPadding) {
                    items(8) { i -> Card("할 일 ${i + 1}") }
                }
            }
        }
    }

    @Composable
    private fun Card(text: String) {
        val c = MoonletTheme.colors
        Box(
            Modifier.fillMaxWidth().padding(horizontal = Space.LG, vertical = Space.XS)
                .background(c.surface, RoundedCornerShape(Radius.MD)).padding(Space.LG),
        ) { Text(text, color = c.text) }
    }

    /** 가짜 상태 표시줄 글(시각)과 홈 인디케이터 — 그림을 볼 때 시스템 바 자리를 알게 한다. 앱 내용이 아니다. */
    @Composable
    private fun PhoneOverlay() {
        val ink = MoonletTheme.colors.text
        Box(Modifier.fillMaxSize()) {
            Text("9:41", color = ink, fontSize = 12.sp, modifier = Modifier.align(Alignment.TopStart).padding(start = 20.dp, top = 4.dp))
            Box(Modifier.align(Alignment.BottomCenter).padding(bottom = 9.dp).size(120.dp, 5.dp).background(ink, CircleShape))
        }
    }

    /** macOS 신호등 버튼 줄. [opaque]면 예전 OS 제목 표시줄(회색 면 + 창 제목). */
    @Composable
    private fun MacTitleBar(opaque: Boolean) {
        val dark = MoonletTheme.colors.isDark
        Box(
            Modifier.fillMaxWidth().height(MAC_TITLE)
                .let { if (opaque) it.background(if (dark) Color(0xFF2B2B2D) else Color(0xFFE8E6E8)) else it },
        ) {
            Row(Modifier.align(Alignment.CenterStart).padding(start = 9.dp)) {
                listOf(Color(0xFFFF5F57), Color(0xFFFEBC2E), Color(0xFF28C840)).forEach {
                    Box(Modifier.size(12.dp).background(it, CircleShape))
                    Spacer(Modifier.width(8.dp))
                }
            }
            if (opaque) Text("Moonlet", fontSize = 13.sp, color = if (dark) Color(0xFFDDDDDD) else Color(0xFF333333), modifier = Modifier.align(Alignment.Center))
        }
    }

    private val me = Me(
        user = Member(1, "dad@example.com", "아빠", role = RoleRef("captain", "Captain"), status = UserStatus.ACTIVE, isOwner = true, createdAt = ""),
        permissions = emptyList(),
        menus = listOf(Menu("home", "홈", "main", 0), Menu("checklist", "할 일", "main", 1), Menu("griffin", "그리핀", "main", 2)),
    )

    private fun hiddenChrome() = ChromeVisibility(maxHidePx = 1f).also {
        it.connection.onPostScroll(Offset(0f, -1f), Offset.Zero, NestedScrollSource.Drag)
    }

    private fun render(mode: ThemeMode, chrome: ChromeVisibility? = null, content: @Composable () -> Unit): Image {
        drawMode = mode
        return draw(360, 640, density = 1) {
            New(phoneBars) {
                val topBar = remember { TopBarState() }
                PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = { PhoneBar(tabs, "home") {} }, chrome = chrome, background = topBar.background) {
                    CompositionLocalProvider(LocalTopBar provides topBar) { content() }
                }
            }
        }
    }

    private fun draw(width: Int, height: Int, density: Int = DENSITY, content: @Composable () -> Unit): Image {
        val mode = drawMode
        val scene = ImageComposeScene(width * density, height * density, Density(density.toFloat())) {
            MoonletTheme(mode, 1f) { Box(Modifier.fillMaxSize()) { content() } }
        }
        try {
            for (frame in 0 until 60) scene.render(frame * 16_000_000L)
            return scene.render(60 * 16_000_000L)
        } finally {
            scene.close()
        }
    }

    private fun sideBySide(images: List<Image>): Image {
        val gap = 16 * DENSITY
        val surface = SkSurface.makeRasterN32Premul(images.sumOf { it.width } + gap * (images.size - 1), images.maxOf { it.height })
        var x = 0f
        images.forEach {
            surface.canvas.drawImageRect(it, SkRect.makeXYWH(x, 0f, it.width.toFloat(), it.height.toFloat()))
            x += it.width + gap
        }
        return surface.makeImageSnapshot()
    }

    private fun Image.pixel(x: Int, y: Int): Int = Bitmap.makeFromImage(this).getColor(x, y)

    private companion object {
        val STATUS = 24.dp
        val NAV = 24.dp
        val RED = Color(0xFFFF0000)
        const val ROW = """{"type":"list_item","headline":"세션","supporting":"방금"}"""
        val MAC_TITLE = 28.dp
        const val DENSITY = 2
        const val WIDE_W = 900
        const val WIDE_H = 560
    }
}
