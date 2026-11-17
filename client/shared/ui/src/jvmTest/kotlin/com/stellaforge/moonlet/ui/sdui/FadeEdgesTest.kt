package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.runBlocking
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * LEADER-864: 칩 줄은 옆으로 밀어 볼 것이 남은 쪽 끝을 흐리게 한다 — 맨 왼쪽은 오른쪽만, 중간은 양쪽, 맨 오른쪽은 왼쪽만.
 * 칩 줄과 같은 꼴(fadeEdges(canScrollBackward, canScrollForward).horizontalScroll)을 흰 바탕 위 빨간 내용으로 그려 끝 픽셀을 본다.
 */
class FadeEdgesTest {
    private val width = 200
    private val content = 600

    @Test
    fun fadesTheSideThatCanStillScroll() {
        // 스크롤 위치 → (왼쪽 흐림, 오른쪽 흐림)
        for ((at, want) in listOf(0 to (false to true), 200 to (true to true), content - width to (true to false))) {
            val state = ScrollState(0)
            val scene = ImageComposeScene(width, 40, Density(1f)) {
                Box(Modifier.background(Color.White)) {
                    Row(Modifier.width(width.dp).fadeEdges(state.canScrollBackward, state.canScrollForward).horizontalScroll(state)) {
                        Box(Modifier.size(content.dp, 40.dp).background(Color.Red))
                    }
                }
            }
            try {
                scene.render(0)
                runBlocking { state.scrollTo(at) }
                scene.render(16_000_000L)
                val bitmap = Bitmap.makeFromImage(scene.render(32_000_000L))
                fun faded(x: Int) = (bitmap.getColor(x, 20) shr 8 and 0xFF) > 200 // 빨강이 흰 바탕으로 옅어지면 초록 채널이 오른다
                assertEquals(false, faded(width / 2), "가운데는 흐리지 않음(at=$at)")
                assertEquals(want, faded(1) to faded(width - 2), "(왼쪽, 오른쪽) 흐림(at=$at)")
            } finally {
                scene.close()
            }
        }
    }
}
