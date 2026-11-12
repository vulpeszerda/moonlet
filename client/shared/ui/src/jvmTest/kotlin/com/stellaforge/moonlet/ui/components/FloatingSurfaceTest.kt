package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarData
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarVisuals
import androidx.compose.runtime.Composable
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.Color

/**
 * 띄운 면 스낵바(UX-174, DV-927): 라이트는 Material 기본 스낵바와 픽셀까지 같고,
 * 다크는 면(바깥 12dp 안쪽) 둘레에만 [floatingEdge] 선이 더해진다 — 면 바깥은 그대로.
 */
class FloatingSurfaceTest {
    private val data = object : SnackbarData {
        override val visuals = object : SnackbarVisuals {
            override val message = "보관했어요"
            override val actionLabel = "되돌리기"
            override val withDismissAction = true
            override val duration = SnackbarDuration.Indefinite
        }
        override fun performAction() {}
        override fun dismiss() {}
    }

    private fun draw(mode: ThemeMode, content: @Composable () -> Unit): Bitmap {
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) { MoonletTheme(mode) { Box(Modifier.fillMaxWidth()) { content() } } }
        try {
            repeat(10) { scene.render(it * 16_000_000L) }
            return Bitmap.makeFromImage(scene.render(10 * 16_000_000L))
        } finally {
            scene.close()
        }
    }

    private fun Bitmap.pixels() = IntArray(WIDTH * HEIGHT) { getColor(it % WIDTH, it / WIDTH) }

    @Test
    fun lightSnackbarIsMaterialDefault() {
        assertContentEquals(draw(ThemeMode.LIGHT) { Snackbar(data) }.pixels(), draw(ThemeMode.LIGHT) { MoonletSnackbar(data) }.pixels())
    }

    @Test
    fun darkSnackbarHasEdgeOnSurfaceOnly() {
        val plain = draw(ThemeMode.DARK) { Snackbar(data) }
        val ours = draw(ThemeMode.DARK) { MoonletSnackbar(data) }
        val y = MID
        // 면 왼쪽 끝 1px(x = 12)은 바탕(#21262D)보다 밝은 선
        assertTrue(Color.getR(ours.getColor(12, y)) > Color.getR(plain.getColor(12, y)),
            "선 ${Integer.toHexString(ours.getColor(12, y))} / 바탕 ${Integer.toHexString(plain.getColor(12, y))}")
        // 면 바깥(x = 11)과 면 안쪽(x = 14)은 그대로
        assertEquals(plain.getColor(11, y), ours.getColor(11, y))
        assertEquals(plain.getColor(14, y), ours.getColor(14, y))
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 100
        const val MID = 12 + 24 // 바깥 12dp + 한 줄 스낵바(48dp)의 가운데
    }
}
