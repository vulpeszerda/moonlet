package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.Image
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 떠 있는 버튼(FAB)·거르기 버튼 자리(LEADER-778, 집주인 "fab은 하단 탭이 슬라이드되면 같이 슬라이드되다가 고정되어야지"):
 * 탭 바가 스크롤로 숨는 만큼 같이 내려가고, 다 숨으면 내비게이션 바 위 16dp(탭 바 없는 화면의 자리)에서 멈춘다.
 * 아래 끝 = max(탭 바 윗변, 내비게이션 바) + 16dp. 시험 장면은 내비게이션 바가 0이라 16 + 76 × (1 - 숨김).
 * 자리는 그려진 그림에서 잰다: FAB 면(accent_fill)·거르기 버튼 면(surface_raised, 다크)의 가장 아래 픽셀.
 */
@OptIn(ExperimentalComposeUiApi::class)
class FabPlacementTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py repo_sessions 모양(줄여서): 세션 카드 · fab · (있으면) search
    private fun screen(search: Boolean) = json.decodeFromString<UiScreen>(
        """{"route": "admin.cc/repo", "title": "moonlet", ${if (search) """"search": {"placeholder": "세션 필터링"},""" else ""}
            "fab": {"type": "button", "label": "새 세션", "action": {"type": "navigate", "route": "admin.cc/new", "params": {"r": "1"}}},
            "body": [{"type": "card", "padding": "none", "spacing": "none", "children": [
              {"type": "list_item", "headline": "README 첫 줄 읽어 줘", "filter": "README 첫 줄 읽어 줘 moonlet",
               "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "2"}}}]}]}""",
    )

    private fun render(search: Boolean, hidden: Float): Image {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val chrome = ChromeVisibility(maxHidePx = 1f).also {
            if (hidden > 0f) it.connection.onPostScroll(Offset(0f, -hidden), Offset.Zero, NestedScrollSource.Drag)
        }
        val s = screen(search)
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(ThemeMode.DARK) {
                PhoneFrame(topBar = {}, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp)) }, snackbar = SnackbarSpot(), chrome = chrome) {
                    CompositionLocalProvider(LocalChromeVisibility provides chrome) {
                        ServerScreenContent(s, s.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        try {
            var t = 0L
            var image: Image? = null
            repeat(60) { t += 16_000_000L; image = scene.render(t) }
            return image!!
        } finally {
            scene.close()
        }
    }

    /** [xs] 칸에서 [color] 픽셀이 있는 가장 아래 줄이 화면 아래에서 몇 dp 위인지. */
    private fun bottomOf(image: Image, color: Int, xs: IntRange): Int {
        val bitmap = Bitmap.makeFromImage(image)
        val y = (HEIGHT - 1 downTo 0).first { y -> xs.any { bitmap.getColor(it, y) == color } }
        return HEIGHT - 1 - y
    }

    private fun assertNear(expected: Float, actual: Int, why: String) =
        assertTrue(kotlin.math.abs(actual - expected) <= 2f, "$why: 아래 끝이 화면 아래에서 ${expected}dp 위여야 한다(실제 ${actual}dp)")

    @Test
    fun fabAndSearchFollowTabBarThenStop() {
        for (search in listOf(true, false)) for (hidden in listOf(0f, 0.5f, 1f)) {
            val image = render(search, hidden)
            val expected = 16f + BAR * (1f - hidden)
            assertNear(expected, bottomOf(image, DarkMoonletColors.accentFill.toArgb(), WIDTH / 2 until WIDTH), "FAB(거르기 ${search}, 숨김 $hidden)")
            if (search) assertNear(expected, bottomOf(image, DarkMoonletColors.surfaceRaised.toArgb(), 20 until 76), "거르기 버튼(숨김 $hidden)")
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 76  // 탭 바 64 + 아래 12dp
    }
}
