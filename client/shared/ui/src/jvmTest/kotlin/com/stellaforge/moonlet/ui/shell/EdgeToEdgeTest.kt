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
        assertEquals(DarkMoonletColors.bg.toArgb(), dark.pixel(300, 10), "상태 표시줄 자리(다크)")
        // 라이트 카드 화면: 상단 바가 bg_grouped라 상태 표시줄 자리도 그 색이다.
        val light = render(ThemeMode.LIGHT) {
            ScreenScaffold("홈", loading = false, error = null, onRefresh = {}, background = LightMoonletColors.bgGrouped) {}
        }
        assertEquals(LightMoonletColors.bgGrouped.toArgb(), light.pixel(300, 10), "상태 표시줄 자리(라이트 카드 화면)")
    }

    @Test
    fun contentStaysInsideSafeArea() {
        var content: Rect? = null
        var inset: Dp? = null
        val image = render(ThemeMode.DARK) {
            Box(Modifier.fillMaxSize().onGloballyPositioned { content = it.boundsInRoot() })
            inset = LocalBottomBarInset.current
        }
        // 본문은 상태 표시줄(24) + 상단 바(64) 아래에서 시작하고, 아래로는 탭 바·내비게이션 바 뒤(화면 끝)까지 이어진다.
        assertEquals(88f, content!!.top)
        assertEquals(640f, content!!.bottom)
        // 탭 바는 내비게이션 바 위로 뜬다: 64 + 12 + 24. 내비게이션 바 자리는 바탕이 보인다(예전에는 surface 띠).
        assertEquals(100.dp, inset)
        assertEquals(DarkMoonletColors.surfaceRaised.toArgb(), image.pixel(30, 570), "탭 바 면")
        assertEquals(DarkMoonletColors.bg.toArgb(), image.pixel(180, 630), "내비게이션 바 자리")
    }

    @Test
    fun hiddenTopBarLeavesStatusBarClear() {
        // 스크롤로 상단 바가 다 숨어도 본문은 상태 표시줄 밑으로 들어가지 않는다.
        var content: Rect? = null
        render(ThemeMode.LIGHT, chrome = hiddenChrome()) {
            Box(Modifier.fillMaxSize().onGloballyPositioned { content = it.boundsInRoot() })
        }
        assertEquals(24f, content!!.top)
    }

    @Test
    fun hiddenTopBarLeavesScreenColorUnderStatusBar() {
        // 라이트 카드 화면에서 상단 바가 다 숨으면 상태 표시줄 자리에 화면 바탕(bg_grouped)이 보인다.
        // 예전에는 틀 바탕(bg, 흰색)이 보여 회색 본문 위에 24dp 흰 띠가 남았다(DV-489, 셸 그림 shell-edge-home).
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val grouped = if (mode == ThemeMode.LIGHT) LightMoonletColors.bgGrouped else DarkMoonletColors.bgGrouped
            val image = render(mode, chrome = hiddenChrome()) {
                ScreenScaffold("홈", loading = false, error = null, onRefresh = {}, background = grouped) {}
            }
            assertEquals(grouped.toArgb(), image.pixel(300, 10), "상태 표시줄 자리($mode)")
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
                ScreenScaffold("홈", loading = false, error = null, onRefresh = {}, background = MoonletTheme.colors.bgGrouped) {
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
            ScreenScaffold("홈", loading = false, error = null, onRefresh = {}, background = MoonletTheme.colors.bgGrouped) {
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
        val MAC_TITLE = 28.dp
        const val DENSITY = 2
        const val WIDE_W = 900
        const val WIDE_H = 560
    }
}
