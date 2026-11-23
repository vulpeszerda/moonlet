package com.stellaforge.moonlet.ui.shell

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.navigationevent.DirectNavigationEventInput
import androidx.navigationevent.NavigationEvent
import androidx.navigationevent.NavigationEventDispatcher
import androidx.navigationevent.NavigationEventDispatcherOwner
import androidx.navigationevent.compose.LocalNavigationEventDispatcherOwner
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * 폰 탭 첫 화면의 뒤로 가기(DV-1639, 집주인 지시 LEADER-1017): 바가 숨어 있으면 먼저 바를 보이고(predictive back을 따라),
 * 다 보인 뒤 한 번 더 뒤로 가면 앱이 나간다(디스패처의 fallback = 시스템 기본 = 앱 종료).
 */
class BarsBackHandlerTest {
    private class Owner : NavigationEventDispatcherOwner {
        var exits = 0
        override val navigationEventDispatcher = NavigationEventDispatcher(onBackCompletedFallback = { exits++ })
    }

    private fun hiddenChrome(amount: Float = 1f) = ChromeVisibility(maxHidePx = 100f).also {
        it.connection.onPostScroll(Offset(0f, -100f * amount), Offset.Zero, NestedScrollSource.Drag)
    }

    private class Setup(val scene: ImageComposeScene, val owner: Owner, val input: DirectNavigationEventInput) {
        var time = 0L
        /** [ms]만큼 프레임을 돌린다(애니메이션 150ms가 끝나게). */
        fun frames(ms: Long = 400) {
            val end = time + ms * 1_000_000
            while (time < end) {
                time += 16_000_000
                scene.render(time)
            }
        }
    }

    private fun setup(chrome: ChromeVisibility, inTab: Boolean = true, hasBack: Boolean = false): Setup {
        val owner = Owner()
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalNavigationEventDispatcherOwner provides owner) {
                BarsBackHandler(chrome, inTab = inTab, hasBack = hasBack)
            }
        }
        val input = DirectNavigationEventInput()
        owner.navigationEventDispatcher.addInput(input)
        return Setup(scene, owner, input).also { it.scene.render(0) }
    }

    @Test
    fun gestureFollowsFingerThenCompletesWithoutExit() {
        val chrome = hiddenChrome()
        val s = setup(chrome)
        try {
            s.input.backStarted(NavigationEvent(progress = 0f))
            s.frames(32)
            s.input.backProgressed(NavigationEvent(progress = 0.5f))
            s.frames(32)
            assertEquals(0.5f, chrome.hidden, 0.0001f, "끄는 만큼(절반) 바가 나온다")
            s.input.backProgressed(NavigationEvent(progress = 1f))
            s.frames(32)
            assertEquals(0f, chrome.hidden, 0.0001f)
            s.input.backCompleted()
            s.frames()
            assertEquals(0f, chrome.hidden, 0.0001f, "완료하면 다 보인다")
            assertEquals(0, s.owner.exits, "바를 보이는 뒤로 가기에서는 앱이 나가지 않는다")

            s.input.backCompleted()
            s.frames(32)
            assertEquals(1, s.owner.exits, "다 보인 뒤 한 번 더 뒤로 가면 앱이 나간다")
        } finally {
            s.scene.close()
        }
    }

    @Test
    fun cancelledGestureReturnsToStart() {
        val chrome = hiddenChrome(0.4f)
        val s = setup(chrome)
        try {
            s.input.backStarted(NavigationEvent(progress = 0f))
            s.frames(32)
            s.input.backProgressed(NavigationEvent(progress = 0.5f))
            s.frames(32)
            assertEquals(0.2f, chrome.hidden, 0.0001f)
            s.input.backCancelled()
            s.frames()
            assertEquals(0.4f, chrome.hidden, 0.0001f, "되돌리면 시작했던 숨김 정도로")
            assertEquals(0, s.owner.exits)
        } finally {
            s.scene.close()
        }
    }

    @Test
    fun buttonBackAnimatesBarsIn() {
        // 3단 버튼 내비게이션·버튼 뒤로: 진행도 없이 완료만 온다 → 150ms 애니메이션으로 다 보인다.
        val chrome = hiddenChrome()
        val s = setup(chrome)
        try {
            s.input.backCompleted()
            // 첫 프레임은 애니메이션 시작 시각만 잡으니 몇 프레임(약 64ms, 150ms의 중간쯤) 뒤에 본다.
            s.frames(64)
            assertTrue(chrome.hidden > 0f && chrome.hidden < 1f, "한 프레임에 바로 바뀌지 않고 움직인다: ${chrome.hidden}")
            s.frames()
            assertEquals(0f, chrome.hidden, 0.0001f)
            assertEquals(0, s.owner.exits)
        } finally {
            s.scene.close()
        }
    }

    @Test
    fun scrollingDuringAnimationWins() {
        val chrome = hiddenChrome()
        val s = setup(chrome)
        try {
            s.input.backCompleted()
            s.frames(48)
            // 애니메이션 도중 다시 아래로 밀어 숨긴다 — 스크롤이 이긴다.
            chrome.connection.onPostScroll(Offset(0f, -100f), Offset.Zero, NestedScrollSource.Drag)
            s.frames()
            assertEquals(1f, chrome.hidden, 0.0001f)
        } finally {
            s.scene.close()
        }
    }

    @Test
    fun visibleBarsExitImmediately() {
        val s = setup(ChromeVisibility(maxHidePx = 100f))
        try {
            s.input.backCompleted()
            s.frames(32)
            assertEquals(1, s.owner.exits, "바가 다 보이면 이 단계는 꺼져 있다")
        } finally {
            s.scene.close()
        }
    }

    @Test
    fun offOnChatScreenStackAndAllMenu() {
        val chat = hiddenChrome().also { it.chatScreen = true }
        for ((name, s) in listOf(
            "대화 화면" to setup(chat),
            "스택 위 하위 화면" to setup(hiddenChrome(), hasBack = true),
            "'전체'에서 연 메뉴" to setup(hiddenChrome(), inTab = false),
        )) {
            try {
                s.input.backCompleted()
                s.frames(32)
                assertEquals(1, s.owner.exits, "$name: 이 단계가 켜지면 안 된다")
            } finally {
                s.scene.close()
            }
        }
        assertEquals(1f, chat.hidden, 0.0001f, "대화 화면에서 바(탭 바)가 엉뚱하게 나오지 않는다")
    }

    @Test
    fun enabledCondition() {
        assertTrue(revealBarsOnBack(inTab = true, hasBack = false, chatScreen = false, barsHidden = true, gesture = false))
        assertTrue(revealBarsOnBack(inTab = true, hasBack = false, chatScreen = false, barsHidden = false, gesture = true), "제스처 중엔 다 보여도 켜진 채")
        assertFalse(revealBarsOnBack(inTab = true, hasBack = false, chatScreen = false, barsHidden = false, gesture = false))
        assertFalse(revealBarsOnBack(inTab = false, hasBack = false, chatScreen = false, barsHidden = true, gesture = false))
        assertFalse(revealBarsOnBack(inTab = true, hasBack = true, chatScreen = false, barsHidden = true, gesture = false))
        assertFalse(revealBarsOnBack(inTab = true, hasBack = false, chatScreen = true, barsHidden = true, gesture = false))
    }
}
