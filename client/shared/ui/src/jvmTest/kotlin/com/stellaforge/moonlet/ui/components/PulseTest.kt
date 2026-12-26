package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 그리핀 목록의 진행 중 점이 모두 같은 박자로 깜빡인다 — 늦게 화면에 들어온 점도(집주인 지시 LEADER-1473). */
@OptIn(ExperimentalComposeUiApi::class)
class PulseTest {
    @Test
    fun laterMarksJoinTheExistingPulse() {
        val showSecond = mutableStateOf(false)
        // MoonletTheme이 공통 시계를 두는지까지 본다(앱의 모든 화면이 이 테마 안에 있다).
        val scene = ImageComposeScene(40, 20, Density(1f)) {
            MoonletTheme {
                Row(Modifier.background(Color.White)) {
                    Box(Modifier.size(20.dp).pulse(true).background(Color.Green))
                    if (showSecond.value) Box(Modifier.size(20.dp).pulse(true).background(Color.Green))
                }
            }
        }
        try {
            // 첫 점만 있는 채로 시계를 0.45초 앞으로 돌린 뒤(옅어지는 도중) 두 번째 점을 넣는다.
            for (frame in 0..9) scene.render(frame * 50_000_000L)
            showSecond.value = true
            val colors = (10..40).map { frame ->
                val bitmap = Bitmap.makeFromImage(scene.render(frame * 50_000_000L))
                val first = bitmap.getColor(10, 10)
                assertEquals(first, bitmap.getColor(30, 10), "늦게 나타난 점도 같은 밝기: frame $frame")
                first
            }
            assertTrue(colors.distinct().size >= 3, "같은 박자로 계속 깜빡인다")
        } finally {
            scene.close()
        }
    }
}
