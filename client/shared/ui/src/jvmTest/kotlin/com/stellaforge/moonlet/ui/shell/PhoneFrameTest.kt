package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.Image
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 회색 바탕 + 흰 카드 + 떠 있는 알약 탭 바(안 D, moonlet #181 · 집주인 결정 UP-166).
 * 360×640dp(밀도 1) 폰에서 탭 바는 좌우 16·아래 12dp 떨어진 높이 64dp 알약 → y 564~628, x 16~344.
 */
class PhoneFrameTest {
    private val tabs = listOf(Tab("home", "홈", null), Tab("checklist", "할 일", null), Tab(ALL, "전체", null))

    @Test
    fun barFloatsAboveBottomAndSidesWhileContentFlowsBehind() {
        var content: Rect? = null
        var inset: Dp? = null
        val image = render(ThemeMode.DARK) {
            Box(Modifier.fillMaxSize().onGloballyPositioned { content = it.boundsInRoot() })
            inset = LocalBottomBarInset.current
        }
        // 본문은 탭 바 뒤(화면 끝)까지 이어지고, 탭 바가 가리는 높이(64 + 12)를 넘겨받는다.
        assertEquals(640f, content!!.bottom)
        assertEquals(76.dp, inset)
        // 다크: 탭 바 면은 surface_raised, 탭 바 옆·아래 틈은 바탕(bg)이 보인다.
        val c = DarkMoonletColors
        assertEquals(c.surfaceRaised.toArgb(), image.pixel(30, 596), "탭 바 면")
        assertEquals(c.bg.toArgb(), image.pixel(8, 596), "탭 바 왼쪽 틈")
        assertEquals(c.bg.toArgb(), image.pixel(180, 634), "탭 바 아래 틈")
    }

    @Test
    fun listEndStaysAboveFloatingBar() {
        // 목록을 끝까지 내려도 마지막 줄이 탭 바(y 564부터)에 가리지 않는다.
        var last: Rect? = null
        render(ThemeMode.LIGHT) {
            ScreenScaffold("할 일", loading = false, error = null, onRefresh = {}) {
                LazyColumn(Modifier.fillMaxSize(), state = remember { LazyListState(99) }, contentPadding = ScreenContentPadding) {
                    items(40) { i ->
                        val mark = if (i == 39) Modifier.onGloballyPositioned { last = it.boundsInRoot() } else Modifier
                        Box(mark.fillMaxWidth().height(48.dp))
                    }
                }
            }
        }
        assertTrue(last!!.bottom <= 564f, "마지막 줄 아래 = ${last!!.bottom}")
    }

    @Test
    fun topBarMatchesBackgroundAtTopAndShowsLineWhenScrolled() {
        val c = LightMoonletColors
        // 맨 위: 화면 바탕(bg_grouped)의 92% 반투명 면, 선 없음. 상단 바는 늘 반투명이라 뒤로 지나가는 내용이 비친다(DV-494).
        // 여기서는 뒤에 틀 바탕(bg)만 있다 — 앱에서는 화면이 같은 bg_grouped를 깔아 한 면으로 보인다(screenBackgroundReachesTopBar).
        val top = render(ThemeMode.LIGHT, TopBarState().apply { title = "홈"; background = c.bgGrouped })
        assertNear(c.bgGrouped.copy(alpha = 0.92f).compositeOver(c.bg).toArgb(), top.pixel(300, 10))
        assertNear(c.bgGrouped.copy(alpha = 0.92f).compositeOver(c.bg).toArgb(), top.pixel(300, 63))
        // 스크롤 뒤: 92% surface 면 + 아래 1dp line. 높이는 그대로(64dp)라 선은 63번째 줄에 그려진다.
        val scrolled = render(ThemeMode.LIGHT, TopBarState().apply { title = "홈"; background = c.bgGrouped; scrolled = true })
        assertEquals(c.surface.copy(alpha = 0.92f).compositeOver(c.bg).toArgb(), scrolled.pixel(300, 10))
        assertEquals(c.line.toArgb(), scrolled.pixel(300, 63))
        assertEquals(c.bg.toArgb(), scrolled.pixel(300, 64), "선 아래는 본문")
    }

    @Test
    fun screenBackgroundReachesTopBar() {
        // 화면(ScreenScaffold)이 올린 바탕이 상단 바까지 가서, 맨 위에서는 바와 본문이 한 면이다.
        val c = LightMoonletColors
        val image = render(ThemeMode.LIGHT) {
            ScreenScaffold("홈", loading = false, error = null, onRefresh = {}, background = c.bgGrouped) {}
        }
        assertNear(c.bgGrouped.toArgb(), image.pixel(200, 10), "상단 바")
        assertEquals(c.bgGrouped.toArgb(), image.pixel(200, 300), "본문")
    }

    private fun render(mode: ThemeMode, topBar: TopBarState = TopBarState(), content: @Composable () -> Unit = {}): Image {
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme(mode, 1f) {
                PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = { PhoneBar(tabs, "home") {} }) {
                    CompositionLocalProvider(LocalTopBar provides topBar) { content() }
                }
            }
        }
        try {
            // 상단 바 색은 바뀌며 움직이니(Material 애니메이션) 프레임을 이어 그려 다 바뀐 뒤를 본다.
            for (frame in 0 until 60) scene.render(frame * 16_000_000L)
            return scene.render(60 * 16_000_000L)
        } finally {
            scene.close()
        }
    }

    private fun Image.pixel(x: Int, y: Int): Int {
        val bitmap = Bitmap.makeFromImage(this)
        return bitmap.getColor(x, y)
    }
}

/**
 * 색이 채널마다 2 이내로 같다. 92% 반투명 층을 같은 색 위에 겹치면 반올림으로 1쯤 어긋나서(DV-494), 눈에 안 보이는 차이는 같다고 본다.
 */
internal fun assertNear(expected: Int, actual: Int, message: String? = null) {
    val near = (0..24 step 8).all { shift -> kotlin.math.abs((expected shr shift and 0xFF) - (actual shr shift and 0xFF)) <= 2 }
    assertTrue(near, "${message ?: "색"}: expected ${Integer.toHexString(expected)} but was ${Integer.toHexString(actual)}")
}
