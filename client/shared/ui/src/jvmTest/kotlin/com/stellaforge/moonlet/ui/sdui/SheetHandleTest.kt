package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 시트 손잡이(LEADER-863, UX-215): 막대 32×4dp, 위 8dp · 아래 4dp — M3 기본(위아래 22dp씩)보다 좁아 Claude 앱 시트처럼 보인다.
 * 손잡이 아래 [✕]·제목 머리 줄(48dp)은 그대로라, 시트 위 끝 → 제목 가운데가 16 + 24 = 40dp다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class SheetHandleTest {
    @Test
    fun handleIsNarrowAndTitleRowSits40dpDown() {
        val bg = Color.White.toArgb()
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface(Modifier.fillMaxSize(), color = Color.White) {
                    Column { SheetHandle(); SheetFrame("세션에 추가", {}) {} }
                }
            }
        }
        val bitmap = try { Bitmap.makeFromImage(scene.render()) } finally { scene.close() }
        // 가운데 세로선에서 막대가 칠해진 줄
        val bar = (0 until HEIGHT).filter { y -> bitmap.getColor(WIDTH / 2, y) != bg }.takeWhile { it < 16 }
        assertEquals(8..11, bar.first()..bar.last(), "막대 위끝 8dp · 두께 4dp")
        // 막대가 칠해진 칸(폭)
        val inked = (0 until WIDTH).filter { x -> bitmap.getColor(x, 9) != bg }
        assertEquals(32, inked.last() - inked.first() + 1, "막대 폭 32dp")
        // 머리 줄(시트 면 bg_grouped)이 16dp에서 시작한다 — 손잡이 영역 합 16dp
        val frame = (0 until HEIGHT).first { y -> y > 11 && bitmap.getColor(2, y) != bg }
        assertEquals(16, frame, "손잡이 영역 16dp(위 8 + 막대 4 + 아래 4)")
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 120
    }
}
