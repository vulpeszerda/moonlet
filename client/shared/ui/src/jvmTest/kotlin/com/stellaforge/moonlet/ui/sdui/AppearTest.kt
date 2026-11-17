package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.components.KeyedRows
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 사라지는 중의 누름(issue #603): 흐려지며 사라지는 떠 있는 버튼([FloatingIn] — [+ 새 세션]·"맨 아래로")과
 * 접히는 줄([KeyedRows] — [취소]한 대기 말풍선)은 아직 그려져 있어도 눌리지 않는다. 다시 나타나면 다시 눌린다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class AppearTest {
    private var t = 0L

    private fun ImageComposeScene.frames(n: Int) = repeat(n) { render(t); t += 16_000_000L }

    private fun ImageComposeScene.tap(x: Float, y: Float) {
        val at = Offset(x * D, y * D)
        sendPointerEvent(PointerEventType.Move, at)
        sendPointerEvent(PointerEventType.Press, at)
        sendPointerEvent(PointerEventType.Release, at)
        frames(1)
    }

    @Test
    fun floatingButtonIgnoresTapsWhileHiding() {
        var shown by mutableStateOf(true)
        var taps = 0
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            Box(Modifier.fillMaxSize()) {
                FloatingIn(shown, Modifier.align(Alignment.Center)) { pad ->
                    Box(pad.size(56.dp).clickable(onClick = whenShown { taps++ }))
                }
            }
        }
        try {
            scene.frames(30)
            scene.tap(W / 2f, H / 2f)
            assertEquals(1, taps, "보이는 버튼은 눌린다")
            shown = false
            scene.frames(2) // 250ms 중 앞 32ms — 아직 거의 다 보인다
            scene.tap(W / 2f, H / 2f)
            assertEquals(1, taps, "사라지는 중에는 눌러도 아무 일이 없다")
            shown = true
            scene.frames(30)
            scene.tap(W / 2f, H / 2f)
            assertEquals(2, taps, "다시 나타나면 눌린다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun collapsingRowIgnoresTaps() {
        var rows by mutableStateOf(listOf("a", "b"))
        val taps = mutableListOf<String>()
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            Column(Modifier.fillMaxWidth()) {
                KeyedRows(rows.map { k -> k to @androidx.compose.runtime.Composable { Box(Modifier.fillMaxWidth().height(ROW.dp).clickable { taps += k }) } })
            }
        }
        try {
            scene.frames(30)
            scene.tap(W / 2f, ROW / 2f)
            assertEquals(listOf("a"), taps, "보이는 줄은 눌린다")
            rows = listOf("b") // a를 [취소] — 접히기 시작
            scene.frames(1)
            scene.tap(W / 2f, 2f) // 접히는 a의 맨 위 자리
            assertEquals(listOf("a"), taps, "접히는 줄은 눌리지 않는다")
            scene.frames(60)
            scene.tap(W / 2f, ROW / 2f)
            assertEquals(listOf("a", "b"), taps, "다 접히면 밀려 올라온 줄이 그 자리에서 눌린다")
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val W = 200
        const val H = 200
        const val D = 2
        const val ROW = 40
    }
}
