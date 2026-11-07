package com.stellaforge.moonlet.ui.shell

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * 하단 탭 바는 탭의 홈(첫 화면)에서만 보인다(집주인 지시 LEADER-580). 하위 화면(상단 바에 뒤로 가기가 있음)과
 * '전체'에서 연 메뉴에서는 숨고, 홈으로 돌아오면 다시 나온다. 숨고 나올 때는 짧게 접히고 펴지며 본문 아래 여백도 따라 바뀐다.
 * 360×640dp(밀도 1): 탭 바는 y 564~628, 가리는 높이 76dp.
 */
class TabBarHomeOnlyTest {
    private val tabs = listOf(Tab("home", "홈", null), Tab("checklist", "할 일", null), Tab(ALL, "전체", null))

    @Test
    fun shownOnlyOnTabRoot() {
        assertTrue(tabBarShown(inTab = true, hasBack = false), "막대 메뉴의 첫 화면")
        assertFalse(tabBarShown(inTab = true, hasBack = true), "막대 메뉴의 하위 화면(세션 대화·티켓 상세)")
        assertFalse(tabBarShown(inTab = false, hasBack = false), "'전체'에서 연 메뉴(VPN·관리·나)")
        assertFalse(tabBarShown(inTab = false, hasBack = true), "'전체'에서 연 메뉴의 하위 화면")
    }

    @Test
    fun hidesWhenSubScreenOpensAndReturnsOnBack() {
        // 앱(PhoneShell)처럼 화면이 상단 바에 뒤로 가기를 올렸는지로 탭 바를 정한다.
        var sub by mutableStateOf(false)
        var inset: Dp? = null
        val topBar = TopBarState()
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                PhoneFrame(
                    topBar = { MoonletTopBar(topBar) },
                    bottomBar = { PhoneBar(tabs, "home") {} },
                    tabHome = tabBarShown(inTab = true, hasBack = topBar.onBack != null),
                ) {
                    inset = LocalBottomBarInset.current
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        ScreenScaffold(if (sub) "세션" else "홈", loading = false, error = null, onRefresh = {}, onBack = if (sub) ({ sub = false }) else null) {}
                    }
                }
            }
        }
        val bar = LightMoonletColors.surfaceRaised.toArgb()
        val bg = LightMoonletColors.bg.toArgb()
        var t = 0L
        var last = scene.render(t)
        fun frames(n: Int) = repeat(n) { t += 16_000_000L; last = scene.render(t) }
        fun pixel(x: Int, y: Int) = Bitmap.makeFromImage(last).getColor(x, y)
        try {
            frames(30)
            assertEquals(76.dp, inset, "홈: 탭 바 높이만큼 여백")
            assertEquals(bar, pixel(30, 596), "홈: 탭 바 보임")

            sub = true
            frames(5)
            val mid = inset!!
            assertTrue(mid > 0.dp && mid < 76.dp, "숨는 중에는 여백이 줄어드는 중이다(툭 튀지 않음): $mid")
            frames(30)
            assertEquals(0.dp, inset, "하위 화면: 탭 바 자리 여백 없음")
            assertEquals(bg, pixel(30, 596), "하위 화면: 탭 바 숨음")

            topBar.onBack!!.invoke()
            frames(30)
            assertEquals(76.dp, inset, "뒤로 가 홈: 여백 다시")
            assertEquals(bar, pixel(30, 596), "뒤로 가 홈: 탭 바 다시 보임")
        } finally {
            scene.close()
        }
    }
}
