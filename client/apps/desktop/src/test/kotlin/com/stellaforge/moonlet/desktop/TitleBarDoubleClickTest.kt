package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.window.WindowPlacement
import androidx.compose.ui.window.WindowState
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * macOS 제목 표시줄 자리(창 위끝 28dp)를 두 번 누르면 창을 키우고, 또 두 번 누르면 되돌린다(DV-655).
 * 한 번 누르기·끌기는 세지 않는다 — 끌기는 같은 자리의 창 끌기(WindowDraggableArea)가 맡는다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class TitleBarDoubleClickTest {
    @Test
    fun doubleClickTogglesZoomButSingleClickAndDragDoNot() {
        var count = 0
        val scene = ImageComposeScene(400, 28, Density(1f)) {
            Box(Modifier.fillMaxSize().onDoubleClick { count++ })
        }
        try {
            var t = 0L
            fun click(x: Float, toX: Float = x) {
                scene.sendPointerEvent(PointerEventType.Press, Offset(x, 10f), timeMillis = t)
                t += 30
                if (toX != x) scene.sendPointerEvent(PointerEventType.Move, Offset(toX, 10f), timeMillis = t).also { t += 30 }
                scene.sendPointerEvent(PointerEventType.Release, Offset(toX, 10f), timeMillis = t)
                t += 60
                scene.render(t * 1_000_000)
            }
            click(100f)
            assertEquals(0, count, "한 번 누르기")
            click(100f)
            assertEquals(1, count, "두 번 누르기")
            t += 1_000
            click(100f)
            click(100f, toX = 250f) // 두 번째가 끌기
            assertEquals(1, count, "누르고 끌기는 두 번 누르기가 아니다")
            t += 1_000
            click(50f)
            t += 1_000 // 너무 늦게 두 번째
            click(50f)
            assertEquals(1, count, "느린 두 번 누르기")
        } finally {
            scene.close()
        }
    }

    @Test
    fun toggleZoomFlipsPlacement() {
        val state = WindowState()
        state.toggleZoom()
        assertEquals(WindowPlacement.Maximized, state.placement)
        state.toggleZoom()
        assertEquals(WindowPlacement.Floating, state.placement)
    }
}
