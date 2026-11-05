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
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        scroll(chrome, -40f)
        assertEquals(0.4f, chrome.hidden)
        scroll(chrome, -40f)
        assertEquals(0.8f, chrome.hidden)
        scroll(chrome, -40f) // 100을 넘어도 1을 넘지 않는다
        assertEquals(1f, chrome.hidden)
    }

    @Test
    fun showsOnceBackwardScrollCrossesThreshold() {
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        scroll(chrome, -60f)
        assertEquals(0.6f, chrome.hidden)
        scroll(chrome, 12f) // 문턱(10f)을 넘는 반대 방향은 바로 다시 보인다
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun ignoresTinyBackwardNoiseDuringForwardDrag() {
        // moonlet #241: 전진 드래그 중 손떨림으로 섞이는 1~2px 역방향 샘플에는 반응하지 않는다.
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        scroll(chrome, -40f)
        assertEquals(0.4f, chrome.hidden)
        scroll(chrome, 2f) // 문턱보다 작은 역방향 노이즈
        assertEquals(0.4f, chrome.hidden, "문턱(10f)보다 작은 역방향은 무시해야 한다")
        scroll(chrome, -10f) // 다시 전진하면 쌓인 역방향 양도 버려진다
        assertEquals(0.5f, chrome.hidden)
    }

    @Test
    fun showsOnceSlowBackwardScrollAccumulatesPastThreshold() {
        // 느린 반대 방향 스크롤도(프레임마다 작은 양이라도) 계속 쌓이면 결국 다시 보인다.
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        scroll(chrome, -60f)
        assertEquals(0.6f, chrome.hidden)
        scroll(chrome, 3f)
        assertEquals(0.6f, chrome.hidden, "아직 문턱 미달")
        scroll(chrome, 3f)
        assertEquals(0.6f, chrome.hidden, "아직 문턱 미달(누적 6f)")
        scroll(chrome, 5f) // 누적 11f로 문턱(10f)을 넘는다
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun staysVisibleWhenListCannotMove() {
        // moonlet #240: 끌었지만 목록이 못 움직였으면(짧은 화면) 숨지 않는다.
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        val drag = Offset(0f, -40f)
        chrome.connection.onPreScroll(drag, NestedScrollSource.Drag)
        chrome.connection.onPostScroll(consumed = Offset.Zero, available = drag, NestedScrollSource.Drag)
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun doesNotConsumeScroll() {
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        val delta = Offset(0f, -40f)
        assertEquals(Offset.Zero, chrome.connection.onPreScroll(delta, NestedScrollSource.Drag))
        assertEquals(Offset.Zero, chrome.connection.onPostScroll(delta, Offset.Zero, NestedScrollSource.Drag))
    }

    @Test
    fun showResetsToVisible() {
        val chrome = ChromeVisibility(maxHidePx = 100f, minRevealPx = 10f)
        scroll(chrome, -80f)
        chrome.show()
        assertEquals(0f, chrome.hidden)
    }
}
