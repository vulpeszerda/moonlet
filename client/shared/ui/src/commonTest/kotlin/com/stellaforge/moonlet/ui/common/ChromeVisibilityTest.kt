package com.stellaforge.moonlet.ui.common

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import kotlin.test.Test
import kotlin.test.assertEquals

/** [ChromeVisibility]: 스크롤에 따라 상단 바·탭 바를 숨기고 보이는 정도(moonlet #224, Gmail처럼). */
class ChromeVisibilityTest {
    /** 목록이 [deltaY]만큼 실제로 움직인 스크롤 한 번(pre → 목록이 다 씀 → post). */
    private fun scroll(chrome: ChromeVisibility, deltaY: Float) {
        val delta = Offset(0f, deltaY)
        chrome.connection.onPreScroll(delta, NestedScrollSource.Drag)
        chrome.connection.onPostScroll(consumed = delta, available = Offset.Zero, NestedScrollSource.Drag)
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
    fun staysVisibleWhenListCannotMove() {
        // moonlet #240: 끌었지만 목록이 못 움직였으면(짧은 화면) 숨지 않는다.
        val chrome = ChromeVisibility(maxHidePx = 100f)
        val drag = Offset(0f, -40f)
        chrome.connection.onPreScroll(drag, NestedScrollSource.Drag)
        chrome.connection.onPostScroll(consumed = Offset.Zero, available = drag, NestedScrollSource.Drag)
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun doesNotConsumeScroll() {
        val chrome = ChromeVisibility(maxHidePx = 100f)
        val delta = Offset(0f, -40f)
        assertEquals(Offset.Zero, chrome.connection.onPreScroll(delta, NestedScrollSource.Drag))
        assertEquals(Offset.Zero, chrome.connection.onPostScroll(delta, Offset.Zero, NestedScrollSource.Drag))
    }

    @Test
    fun showResetsToVisible() {
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -80f)
        chrome.show()
        assertEquals(0f, chrome.hidden)
    }
}
