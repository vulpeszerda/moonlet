package com.stellaforge.moonlet.ui.common

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/** 화면 위 고정 영역은 상단 바 하나뿐이다: 탭 첫 화면도 제목·새로고침·동작을 상단 바에 올린다. */
class ScreenScaffoldTest {
    @Test
    fun tabScreenPutsTitleAndActionsInTopBar() {
        val topBar = TopBarState()
        render(topBar) {
            ScreenScaffold("전체", loading = true, error = null, onRefresh = {}, actions = { Text("동작") }) {}
        }.use {
            assertEquals("전체", topBar.title)
            assertNull(topBar.onBack)
            assertNotNull(topBar.onRefresh)
            assertNotNull(topBar.actions)
            assertEquals(true, topBar.loading)
        }
        // 화면을 떠나면 상단 바가 원래대로 돌아간다.
        assertNull(topBar.title)
        assertNull(topBar.actions)
    }

    @Test
    fun subScreenPutsBackInTopBar() {
        val topBar = TopBarState()
        render(topBar) {
            ScreenScaffold("할 일 추가", loading = false, error = null, onRefresh = {}, onBack = {}) {}
        }.use {
            assertEquals("할 일 추가", topBar.title)
            assertNotNull(topBar.onBack)
            assertNull(topBar.actions)
        }
    }

    @Test
    fun titleClickGoesToTopBarWithoutChangingItsHeight() {
        // tf 티켓 화면: 상단 바 제목(번호)을 누르면 번호 복사(moonlet #163)
        val topBar = TopBarState()
        var clicks = 0
        render(topBar) {
            ScreenScaffold("UP-10", loading = false, error = null, onRefresh = {}, onBack = {}, onTitleClick = { clicks++ }) {}
        }.use {
            assertEquals("UP-10", topBar.title)
            topBar.onTitleClick!!.invoke()
            assertEquals(1, clicks)
        }
        assertNull(topBar.onTitleClick)

        // 누를 수 있는 제목도 상단 바 높이는 같다(64dp)
        fun height(onTitleClick: (() -> Unit)?): Int {
            val state = TopBarState().apply { title = "UP-10"; onBack = {}; onRefresh = {}; this.onTitleClick = onTitleClick }
            var h = 0
            val scene = ImageComposeScene(360, 640, Density(1f)) {
                MoonletTheme(ThemeMode.LIGHT, 1f) { Box(Modifier.onSizeChanged { h = it.height }) { MoonletTopBar(state) } }
            }
            scene.render(0)
            scene.close()
            return h
        }
        assertEquals(height(null), height {})
        assertEquals(64, height {})
    }

    @Test
    fun contentReachesTopBarAndBottomBar() {
        // 본문(스크롤 영역)은 상단 바 바로 아래부터 하단 막대 바로 위까지 닿는다.
        // 바깥에 위아래 여백을 두면 스크롤 안 되는 빈 띠가 생긴다(moonlet #172). 여백은 스크롤 안쪽(ScreenContentPadding)에.
        var bounds: Rect? = null
        render(TopBarState()) {
            ScreenScaffold("UP-156", loading = false, error = null, onRefresh = {}, onBack = {}) {
                Box(Modifier.fillMaxSize().onGloballyPositioned { bounds = it.boundsInRoot() })
            }
        }.use {
            assertEquals(Rect(ScreenSide.value, 0f, 360f - ScreenSide.value, 640f), bounds)
        }
    }

    /** 그린 장면을 돌려준다. 닫으면(use 끝) 화면을 떠난 것과 같다. */
    private fun render(topBar: TopBarState, content: @Composable () -> Unit): AutoCloseable {
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalTopBar provides topBar) { content() }
            }
        }
        // 상단 바 상태는 첫 프레임의 효과(DisposableEffect·SideEffect)로 채워진다.
        scene.render(0)
        scene.render(16_000_000L)
        return AutoCloseable { scene.close() }
    }
}
