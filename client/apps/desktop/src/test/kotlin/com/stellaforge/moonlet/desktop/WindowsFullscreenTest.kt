package com.stellaforge.moonlet.desktop

import java.awt.Rectangle
import kotlin.test.Test
import kotlin.test.assertEquals

/** issue #1107: Windows 전체화면에서 남는 테두리 틈만큼 창을 화면 밖으로 넓혀 그리는 자리가 화면을 꼭 덮게 한다. */
class WindowsFullscreenTest {
    private val screen = Rectangle(0, 0, 1568, 882)

    @Test
    fun widensWindowByLeftoverResizeBorders() {
        // 집주인 PC에서 본 모양: 창은 화면 크기, 그리는 자리는 왼쪽·오른쪽·아래 7픽셀 안쪽(위는 앱이 그리는 제목 줄이라 0)
        val window = Rectangle(0, 0, 1568, 882)
        val content = Rectangle(7, 0, 1568 - 14, 882 - 7)
        val next = coverScreenBounds(window, content, screen)
        assertEquals(Rectangle(-7, 0, 1568 + 14, 882 + 7), next)
        // 넓힌 창에서 그리는 자리는 화면과 같다(같은 테두리가 남는다고 보고)
        val after = Rectangle(next.x + 7, next.y, next.width - 14, next.height - 7)
        assertEquals(screen, after)
    }

    @Test
    fun keepsWindowWhenContentAlreadyCoversScreen() {
        val window = Rectangle(-7, 0, 1582, 889)
        assertEquals(window, coverScreenBounds(window, Rectangle(screen), screen))
    }

    @Test
    fun followsSecondMonitorOffset() {
        // 오른쪽 두 번째 모니터(화면 좌표가 1568부터)에서도 그 화면 기준으로 맞춘다
        val second = Rectangle(1568, 0, 1280, 720)
        val window = Rectangle(1568, 0, 1280, 720)
        val content = Rectangle(1576, 0, 1280 - 16, 720 - 8)
        assertEquals(Rectangle(1560, 0, 1296, 728), coverScreenBounds(window, content, second))
    }
}
