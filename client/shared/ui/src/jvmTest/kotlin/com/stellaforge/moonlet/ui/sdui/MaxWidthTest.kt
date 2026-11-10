package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 화면 max_width(렌더러 26, LEADER-701): 폼 화면 본문 줄은 넓은 칸에서 그 폭까지만 쓰고 가운데에 선다.
 * 칸이 그보다 좁으면(폰) 주지 않은 화면과 같고, 주지 않은 화면(목록)은 넓은 칸 폭을 다 쓴다(DV-655).
 */
@OptIn(ExperimentalComposeUiApi::class)
class MaxWidthTest {
    private val json = Json { ignoreUnknownKeys = true }

    /** 칸 폭을 다 쓰는 빨간 띠 하나 — 그 띠의 왼쪽·오른쪽 끝(dp)을 잰다. */
    private fun screen(maxWidth: Int?) = json.decodeFromString<UiScreen>(
        """{"route":"x","title":"폼","body":[{"type":"box","bg":"danger","width":"fill","height":40}]${maxWidth?.let { ""","max_width":$it""" } ?: ""}}""",
    )

    /** [width]dp 칸에 그린 띠의 (왼쪽 끝, 오른쪽 끝) dp. */
    private fun band(screen: UiScreen, width: Int): Pair<Int, Int> {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(width * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        val bitmap = try { Bitmap.makeFromImage(scene.render()) } finally { scene.close() }
        val bg = bitmap.getColor(1, (HEIGHT - 4) * DENSITY)
        // 띠는 상단 바 아래 첫 줄이고 칸 가운데를 지난다 — 가운데 세로선에서 띠 위끝을 찾아 그 20dp 아래 가로줄을 본다
        val top = (TOP_BAR * DENSITY until HEIGHT * DENSITY).first { y -> bitmap.getColor(width * DENSITY / 2, y) != bg }
        val y = top + 20 * DENSITY
        val inked = (0 until width * DENSITY).filter { x -> bitmap.getColor(x, y) != bg }
        return inked.first() / DENSITY to (inked.last() + 1) / DENSITY
    }

    @Test
    fun wideFormIsCappedAndCentered() {
        val (left, right) = band(screen(720), 1300)
        // 720dp는 화면 여백까지 친 폭 — 띠는 좌우 여백(16dp씩)을 뺀 688dp
        assertTrue(right - left in 680..720, "폭 720dp까지(화면 여백 포함): ${right - left}dp")
        assertTrue(kotlin.math.abs(left - (1300 - right)) <= 1, "가운데: 왼쪽 ${left}dp · 오른쪽 ${1300 - right}dp")
    }

    @Test
    fun phoneAndListsKeepFullWidth() {
        // 폰 폭에서는 max_width가 있든 없든 같다
        assertEquals(band(screen(null), 360), band(screen(720), 360))
        // 주지 않은 화면은 넓은 칸 폭을 다 쓴다(화면 여백만 남김)
        val (left, right) = band(screen(null), 1300)
        assertTrue(left < 30 && 1300 - right < 30, "칸 폭을 다 쓴다: ${left}..${right}dp")
    }

    private companion object {
        const val HEIGHT = 300
        const val DENSITY = 1
        const val TOP_BAR = 64
    }
}
