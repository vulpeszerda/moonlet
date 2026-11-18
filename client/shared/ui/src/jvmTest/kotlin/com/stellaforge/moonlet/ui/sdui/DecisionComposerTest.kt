package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 결정 답하기 입력창(LEADER-920 안 B, [DecisionComposer]): 칩을 누르면 그 선택지로 답하고, ↑는 글이나 첨부가 있을 때만
 * 칩 없이 보낸 답(다른 방향)을 보낸다. 360dp 폰에서 칩 두 줄·첨부 없음이면 입력창 높이가 약 230dp를 넘지 않는다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class DecisionComposerTest {
    private class Run(val scene: ImageComposeScene, val picked: MutableList<String>, val height: () -> Int, val setText: (String) -> Unit)

    private fun run(chips: List<String>, block: Run.() -> Unit) {
        val picked = mutableListOf<String>()
        var height = 0
        var text by mutableStateOf("")
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped)) {
                    DecisionComposer(
                        label = "UP-10에 답하기", question = "노바 버튼 문양을 골라 주세요",
                        onClose = { picked += "close" },
                        chips = chips.mapIndexed { i, c -> AnswerChip(c, recommended = i == 1) { picked += c } },
                        text = text, onText = { text = it }, placeholder = "덧붙일 말 · 다른 방향이면 여기에",
                        files = emptyList(), onRemoveFile = {}, onAdd = {}, max = 5,
                        onFree = { picked += "free" }, sending = false,
                        modifier = Modifier.width(WIDTH.dp).onGloballyPositioned { height = it.size.height },
                    )
                }
            }
        }
        try {
            frames(scene)
            Run(scene, picked, { height }, { text = it; frames(scene) }).block()
        } finally {
            scene.close()
        }
    }

    private fun frames(scene: ImageComposeScene) {
        for (f in 0 until 20) scene.render(f * 16_000_000L)
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    @Test
    fun chipAnswersWithItsChoiceAndSendNeedsText() {
        run(CHIPS) {
            // 왼쪽 첫 칩 자리(머리 줄 아래)를 위에서부터 훑어 처음 눌리는 것 — 첫 칩이어야 한다
            var y = 0f
            while (picked.isEmpty() && y < height()) {
                tap(LEFT, y)
                y += 4f
            }
            assertEquals(listOf(CHIPS.first()), picked, "왼쪽 위 칩 = 첫 선택지")
            picked.clear()
            // ↑(오른쪽 아래 원형 버튼): 글이 없으면 보내지 않고, 글을 쓰면 칩 없이 보낸 답
            val sendX = WIDTH - 8f - 20f - 1f
            val sendY = height() - 8f - 8f - 20f
            tap(sendX, sendY)
            assertEquals(emptyList(), picked, "빈 ↑는 보내지 않는다")
            setText("이 그림처럼")
            tap(sendX, sendY)
            assertEquals(listOf("free"), picked)
        }
    }

    @Test
    fun twoChipRowsStayUnder230dp() {
        run(CHIPS) {
            assertTrue(height() <= 230, "칩 두 줄 입력창 높이 ${height()}dp — 약 230dp 안(LEADER-920)")
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 780
        const val LEFT = 16f + 1f + 20f // 바깥 왼쪽 여백 16(Space.LG) + 테두리 + 칩 안쪽
        val CHIPS = listOf("A: 금빛 별", "B: 후광 별", "C: 지금대로", "기각", "보류")
    }
}
