package com.stellaforge.moonlet.ui.common

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * [ChromeVisibility]: 스크롤에 따라 상단 바·탭 바를 숨기고 보이는 정도(moonlet #224·DV-414, Gmail의 상단 바처럼 —
 * 문턱 없이 양방향 비례). 손을 뗐을 때 가까운 쪹으로 붙는 것(onPreFling)은 실제 포인터 이벤트로
 * [com.stellaforge.moonlet.ui.shell.PhoneFrameChromeTest]가 확인한다(suspend 호출이라 여기서는 안 본다).
 */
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

    /** 목록이 끝에 닿아 [deltaY] 중 [consumedY]만 쓰고 나머지는 남긴 스크롤 한 번. */
    private fun scrollPastEnd(chrome: ChromeVisibility, deltaY: Float, consumedY: Float) {
        chrome.connection.onPreScroll(Offset(0f, deltaY), NestedScrollSource.Drag)
        chrome.connection.onPostScroll(Offset(0f, consumedY), Offset(0f, deltaY - consumedY), NestedScrollSource.Drag)
    }

    @Test
    fun keepsHidingPastListEndOnScrollableScreen() {
        // DV-428: 첫 화면보다 조금만 긴 화면 — 목록이 30만 움직이고 끝에 닿아도, 남은 전진 양으로 마저 숨는다(Gmail처럼).
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scrollPastEnd(chrome, -40f, consumedY = -30f)
        assertEquals(0.4f, chrome.hidden, "움직인 30 + 끝에서 남은 10")
        scrollPastEnd(chrome, -80f, consumedY = 0f)
        assertEquals(1f, chrome.hidden, "끝에 닿은 뒤에도 계속 밀면 다 숨는다")
    }

    @Test
    fun shortScreenStaysVisibleEvenWithLeftover() {
        // #224·#240(집주인 결정): 스크롤할 것이 없는 짧은 화면은 밀어도 남은 양만 오므로 그대로 보인다.
        val chrome = ChromeVisibility(maxHidePx = 100f)
        repeat(5) { scrollPastEnd(chrome, -40f, consumedY = 0f) }
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun showForgetsThatScreenWasScrollable() {
        // 다른 화면으로 옮기면(show) 새 화면이 짧을 수 있으니, 앞 화면이 스크롤됐던 것을 잊는다.
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -10f)
        chrome.show()
        repeat(5) { scrollPastEnd(chrome, -40f, consumedY = 0f) }
        assertEquals(0f, chrome.hidden)
    }

    @Test
    fun showsGraduallyWhileScrollingBackward() {
        // DV-414: 반대 방향도 전진과 같은 비율로, 문턱 없이 바로 그만큼 보인다.
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -60f)
        assertEquals(0.6f, chrome.hidden)
        scroll(chrome, 25f)
        assertNear(0.35f, chrome.hidden)
        scroll(chrome, 35f) // 0을 넘어도 밑으로 내려가지 않는다
        assertNear(0f, chrome.hidden)
    }

    @Test
    fun tinyBackwardNoiseOnlyNudgesHiddenProportionally() {
        // moonlet #241·DV-414: 전진 드래그 중 손떨림으로 섞이는 1~2px 역방향 샘플은 그 px만큼만 아주 조금 보정된다
        // (예전처럼 문턱을 넘어 한 번에 완전히 보임으로 튀지 않는다).
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -40f)
        assertEquals(0.4f, chrome.hidden)
        scroll(chrome, 2f) // 노이즈 2px
        assertNear(0.38f, chrome.hidden, "2px만큼만 작게 보정돼야 한다, 완전히 보임으로 튀면 안 된다")
        scroll(chrome, -10f) // 다시 전진하면 그 보정도 바로 덮인다
        assertNear(0.48f, chrome.hidden)
    }

    @Test
    fun slowBackwardDragStillReveals() {
        // moonlet #266: 손가락 샘플은 프레임마다 오므로 천천히 올리면 샘플 하나가 1px이다. 바닥(3px)을 샘플마다 걸면
        // 하나도 반영되지 않았다 — 이어진 역방향 합이 바닥을 넘은 뒤로는 1px도 비례해 보여야 하고, 한 번에 튀지 않는다.
        val chrome = ChromeVisibility(maxHidePx = 100f, noiseFloorPx = 3f)
        scroll(chrome, -100f)
        assertEquals(1f, chrome.hidden)
        var prev = chrome.hidden
        repeat(30) {
            scroll(chrome, 1f)
            assertTrue(prev - chrome.hidden <= 0.01f + 0.0001f, "1px 샘플 하나에 ${prev}에서 ${chrome.hidden}로 튀었다")
            prev = chrome.hidden
        }
        assertNear(0.73f, chrome.hidden, "바닥 3px을 넘은 뒤 27px만큼 비례해 보여야 한다")
    }

    @Test
    fun jitterBelowFloorDoesNotNudge() {
        // moonlet #241·#266: 전진 사이에 섞이는 1~2px 역방향은 합이 바닥(3px)을 못 넘고 전진이 오면 버려진다.
        val chrome = ChromeVisibility(maxHidePx = 100f, noiseFloorPx = 3f)
        scroll(chrome, -40f)
        scroll(chrome, 2f)
        assertEquals(0.4f, chrome.hidden)
        scroll(chrome, -10f)
        scroll(chrome, 2f) // 앞선 2px은 전진에 버려졌으니 다시 2px — 여전히 바닥 아래
        assertNear(0.5f, chrome.hidden)
    }

    private fun assertNear(expected: Float, actual: Float, message: String? = null) =
        assertTrue(abs(expected - actual) < 0.001f, "${message ?: ""} (기대 $expected, 실제 $actual)")

    @Test
    fun revealsWhilePullingAtTopEvenThoughListCannotMoveBack() {
        // 목록이 맨 위에 닿아 더 못 올라가도(post-scroll의 consumed가 0) 당기는 양(pre-scroll의 available)으로 보인다.
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -60f)
        assertEquals(0.6f, chrome.hidden)
        val pull = Offset(0f, 30f)
        chrome.connection.onPreScroll(pull, NestedScrollSource.Drag)
        chrome.connection.onPostScroll(consumed = Offset.Zero, available = pull, NestedScrollSource.Drag)
        assertNear(0.3f, chrome.hidden)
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

    @Test
    fun chatScreenHidesAndShowsLikeOtherScreens() {
        // DV-439: 대화 화면(입력창이 떠 있음, 탭 바만 치움)도 상단 바는 같은 규칙으로 숨고 나온다 — 고정 예외 없음.
        val chrome = ChromeVisibility(maxHidePx = 100f)
        chrome.chatScreen = true
        scroll(chrome, -80f)
        assertEquals(0.8f, chrome.hidden, 0.0001f)
        val pull = Offset(0f, 30f)
        chrome.connection.onPreScroll(pull, NestedScrollSource.Drag)
        assertEquals(0.5f, chrome.hidden, 0.0001f)
    }

    @Test
    fun backGestureRevealsInProportionToProgress() {
        // DV-1639(집주인 지시 LEADER-1017): 탭 첫 화면의 뒤로 제스처를 끄는 만큼 바가 나온다 — 숨김 = 시작 값 × (1 − 진행도).
        val full = ChromeVisibility(maxHidePx = 100f)
        scroll(full, -100f)
        full.backProgress(start = 1f, progress = 0.5f)
        assertEquals(0.5f, full.hidden, 0.0001f)
        full.backProgress(start = 1f, progress = 1f)
        assertEquals(0f, full.hidden, 0.0001f, "끝까지 끌면 다 보인다")

        val part = ChromeVisibility(maxHidePx = 100f)
        scroll(part, -40f)
        part.backProgress(start = 0.4f, progress = 0.5f)
        assertEquals(0.2f, part.hidden, 0.0001f)
        part.backProgress(start = 0.4f, progress = 0f)
        assertEquals(0.4f, part.hidden, 0.0001f, "되돌리면 시작 값으로")
    }

    @Test
    fun backGestureKeepsScreenScrollable() {
        // 뒤로 가기로 바를 보이는 것은 같은 화면이라, show()와 달리 '스크롤되는 화면'임을 잊지 않는다 —
        // 다시 밀면 목록 끝에서 남은 양으로도 마저 숨는다(DV-428).
        val chrome = ChromeVisibility(maxHidePx = 100f)
        scroll(chrome, -100f)
        chrome.backProgress(start = 1f, progress = 1f)
        scrollPastEnd(chrome, -40f, consumedY = 0f)
        assertEquals(0.4f, chrome.hidden, 0.0001f)
    }
}
