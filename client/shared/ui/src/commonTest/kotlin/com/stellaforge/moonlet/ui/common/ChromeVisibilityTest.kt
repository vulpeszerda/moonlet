package com.stellaforge.moonlet.ui.common

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import kotlin.test.Test
import kotlin.test.assertEquals

/** [ChromeVisibility]: 스크롤에 따라 상단 바·탭 바를 숨기고 보이는 정도(moonlet #224, Gmail처럼). */
class ChromeVisibilityTest {
    private fun scroll(chrome: ChromeVisibility, deltaY: Float) {
        chrome.connection.onPreScroll(Offset(0f, deltaY), NestedScrollSource.Drag)
    }

    @Test
    fun hidesGraduallyWhileScrollingForward() {
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -40f)
        assertEquals(0.4f, chrome.hidden)
        scroll(chrome, -40f)
        assertEquals(0.8f, chrome.hidden)
        scroll(chrome, -40f) // 100을 넘어도 1을 넘지 않는다
        assertEquals(1f, chrome.hidden)
    }

    @Test
    fun showsImmediatelyOnAnyBackwardScroll() {
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -60f)
        assertEquals(0.6f, chrome.hidden)
        scroll(chrome, 1f) // 조금만 반대로 와도 바로 다시 보인다
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun doesNotConsumeScroll() {
        val chrome = ChromeVisibility(maxHidePx = 100f)
        val consumed = chrome.connection.onPreScroll(Offset(0f, -40f), NestedScrollSource.Drag)
        assertEquals(Offset.Zero, consumed)
    }

    @Test
    fun showResetsToVisible() {
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -80f)
        chrome.show()
        assertEquals(0f, chrome.hidden)
    }
}
