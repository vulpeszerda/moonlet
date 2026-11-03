package com.stellaforge.moonlet.ui.claude

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.claude.ClaudeQuota
import com.stellaforge.moonlet.core.claude.ClaudeQuotaLine
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.components.LocalScreenBackground
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * '남은 사용량' 카드는 공용 흰 카드(surface) 면이다(moonlet #204). Material 기본 카드(surfaceContainerHighest)면
 * 상태색 글자 대비가 4.5:1에 못 미친다(다크 '한도' 3.30:1).
 */
class QuotaCardTest {
    private val quota = ClaudeQuota(listOf(ClaudeQuotaLine("five_hour", "5시간 세션 한도 — 15:20에 다시 시작", "blocked", 0)))

    @Test
    fun cardFaceIsSurfaceOnGroupedBackground() {
        for ((mode, c) in listOf(ThemeMode.LIGHT to LightMoonletColors, ThemeMode.DARK to DarkMoonletColors)) {
            val bitmap = render(mode, c)
            assertEquals(c.bgGrouped.toArgb(), bitmap.getColor(5, 5), "$mode 바탕")
            // 카드 왼쪽 위(20, 20)에서 안쪽으로 조금 들어간, 글자가 없는 자리
            assertEquals(c.surface.toArgb(), bitmap.getColor(300, 40), "$mode 카드 면")
        }
    }

    private fun render(mode: ThemeMode, c: MoonletColors): Bitmap {
        val scene = ImageComposeScene(360, 200, Density(1f)) {
            MoonletTheme(mode, 1f) {
                CompositionLocalProvider(LocalScreenBackground provides c.bgGrouped) {
                    Box(Modifier.fillMaxSize().background(c.bgGrouped).padding(20.dp)) { QuotaCard(quota) }
                }
            }
        }
        try {
            return Bitmap.makeFromImage(scene.render(0))
        } finally {
            scene.close()
        }
    }
}
