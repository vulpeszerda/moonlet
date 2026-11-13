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
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

@OptIn(ExperimentalComposeUiApi::class)
class PulseTest {
    @Test
    fun laterMarksJoinTheExistingPulse() {
        val showSecond = mutableStateOf(false)
        val scene = ImageComposeScene(40, 20, Density(1f)) {
            PulseProvider {
                Row(Modifier.background(Color.White)) {
                    Box(Modifier.size(20.dp).pulse(true).background(Color.Green))
                    if (showSecond.value) Box(Modifier.size(20.dp).pulse(true).background(Color.Green))
                }
            }
        }
        try {
            for (frame in 0..5) scene.render(frame * 100_000_000L)
            showSecond.value = true
            val colors = (6..20).map { frame ->
                val bitmap = Bitmap.makeFromImage(scene.render(frame * 100_000_000L))
                val first = bitmap.getColor(10, 10)
                assertEquals(first, bitmap.getColor(30, 10), "늦게 나타난 점도 같은 위상: $frame")
                first
            }
            assertTrue(colors.distinct().size >= 3, "동기화된 점들이 계속 깜빡인다")
        } finally {
            scene.close()
        }
    }
}
