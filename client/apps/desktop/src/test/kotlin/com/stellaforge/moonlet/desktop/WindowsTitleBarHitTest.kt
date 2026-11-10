package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.jetbrains.WindowDecorations.CustomTitleBar
import java.awt.Window
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * Windows 제목 줄(DV-658): 빈 곳은 OS 제목 표시줄로 알려야 OS가 끌기·두 번 눌러 최대화·스냅을 한다.
 * 앱 버튼(원격 조종) 위는 앱 영역으로 알려야 버튼이 눌린다 — 누른 채 버튼 밖으로 나가도 놓을 때까지 앱 영역이다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class WindowsTitleBarHitTest {
    private class FakeTitleBar : CustomTitleBar {
        val hits = mutableListOf<Boolean>()
        override fun getHeight() = 32f
        override fun setHeight(height: Float) {}
        override fun getProperties(): MutableMap<String, Any> = mutableMapOf()
        override fun putProperties(m: MutableMap<String, *>?) {}
        override fun putProperty(key: String?, value: Any?) {}
        override fun getLeftInset() = 0f
        override fun getRightInset() = 138f
        override fun forceHitTest(client: Boolean) { hits += client }
        override fun getContainingWindow(): Window? = null
    }

    @Test
    fun emptyAreaGoesToOsAndButtonStaysInApp() {
        val bar = FakeTitleBar()
        var clicks = 0
        // 400x32 제목 줄, 오른쪽 끝 60x32가 앱 버튼
        val scene = ImageComposeScene(400, 32, Density(1f)) {
            Box(Modifier.fillMaxSize().titleBarHitTest(bar)) {
                Box(Modifier.size(60.dp, 32.dp).align(Alignment.CenterEnd).clickable { clicks++ })
            }
        }
        try {
            fun last(type: PointerEventType, x: Float): Boolean {
                scene.sendPointerEvent(type, Offset(x, 16f))
                return bar.hits.last()
            }
            assertEquals(false, last(PointerEventType.Move, 100f), "빈 곳 위로 움직임 → OS")
            assertEquals(false, last(PointerEventType.Press, 100f), "빈 곳 누름 → OS(끌기)")
            last(PointerEventType.Release, 100f)
            assertEquals(true, last(PointerEventType.Press, 370f), "버튼 누름 → 앱")
            assertEquals(true, last(PointerEventType.Move, 100f), "누른 채 버튼 밖 → 놓을 때까지 앱")
            last(PointerEventType.Release, 100f)
            assertEquals(false, last(PointerEventType.Move, 120f), "놓은 뒤 빈 곳 → 다시 OS")
            scene.sendPointerEvent(PointerEventType.Press, Offset(370f, 16f))
            scene.sendPointerEvent(PointerEventType.Release, Offset(370f, 16f))
            assertEquals(1, clicks, "버튼은 눌린다")
        } finally {
            scene.close()
        }
    }
}
