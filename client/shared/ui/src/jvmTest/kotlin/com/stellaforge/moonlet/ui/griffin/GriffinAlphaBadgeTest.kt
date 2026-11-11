package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap

/**
 * 그리핀 알파(네이티브) 대화 화면의 '알파' 표시(LEADER-723): 폰 상단 바 제목 끝에 알약으로 보이고,
 * 제목이 길어도 오른쪽 [⋮] 버튼 자리 밖으로 밀려나지 않는다. 같은 상단 바를 쓰는 SDUI 화면(배지 없는 ScreenScaffold)에는 없다.
 */
class GriffinAlphaBadgeTest {
    private val longTitle = "모바일 앱에서 그리핀 대화 화면이 느려지는 문제를 찾아 고치고 배포까지 하는 긴 세션"

    @Test
    fun nativeSessionShowsAlphaInsideTopBar() {
        val topBar = TopBarState()
        val session = GriffinSession(FixedRepo(GriffinView(id = 3, title = longTitle, subtitle = "대기 · moonlet")), 3,
            CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        val (badge, pill) = draw(topBar) {
            GriffinSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                onOpenUrl = {}, onLeave = {}, live = false)
        }
        assertEquals("알파", badge)
        assertTrue(pill.isNotEmpty(), "상단 바에 '알파' 알약이 보인다")
        // 오른쪽 끝 48dp는 [⋮] 세션 메뉴 자리 — 알약이 그 안쪽에 있어야 긴 제목에 밀려 잘리지 않은 것이다
        assertTrue(pill.max() < (WIDTH - 48) * DENSITY, "알약이 메뉴 버튼 자리를 넘지 않는다: x≤${pill.max() / DENSITY}dp")
    }

    @Test
    fun plainScaffoldHasNoBadge() {
        val topBar = TopBarState()
        val (badge, pill) = draw(topBar) {
            ScreenScaffold(title = longTitle, loading = false, error = null, onBack = {}, subtitle = "대기 · moonlet") { Text("본문") }
        }
        assertNull(badge)
        assertTrue(pill.isEmpty(), "SDUI 화면(배지 없음)에는 알약이 없다")
    }

    /** 폰 배치(상단 바 + 화면)로 그리고, (화면이 올린 표시, 상단 바 줄에서 알약 바탕색 accentSoft가 칠해진 x 좌표들)을 돌려준다. */
    private fun draw(topBar: TopBarState, screen: @Composable () -> Unit): Pair<String?, List<Int>> {
        var soft = 0
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                soft = MoonletTheme.colors.accentSoft.toArgb()
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    Column {
                        MoonletTopBar(topBar)
                        CompositionLocalProvider(LocalTopBar provides topBar) { screen() }
                    }
                }
            }
        }
        try {
            repeat(30) { scene.render(it * 16_000_000L) }
            val bitmap = Bitmap.makeFromImage(scene.render(30 * 16_000_000L))
            // 화면을 닫으면 상단 바 표시도 지워지니 닫기 전에 읽는다
            return topBar.badge to (0 until BAR * DENSITY).flatMap { y -> (0 until WIDTH * DENSITY).filter { x -> bitmap.getColor(x, y) == soft } }
        } finally {
            scene.close()
        }
    }

    private class FixedRepo(private val view: GriffinView) : GriffinRepository {
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 64
        const val DENSITY = 2
    }
}
