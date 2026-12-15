package com.stellaforge.moonlet.ui.shell

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.navigationevent.DirectNavigationEventInput
import androidx.navigationevent.NavigationEventDispatcher
import androidx.navigationevent.NavigationEventDispatcherOwner
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.LocalNavigationEventDispatcherOwner
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import kotlinx.coroutines.launch
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/**
 * 뒤로 가기 두 번으로 앱 닫기(집주인 지시 LEADER-1353, UX 명세 DV-13952). 디스패처의 fallback = 시스템 기본 = 앱 종료.
 * 순서는 Shell과 같다: 종료 확인을 가장 먼저 구성하고, 그 뒤에 화면 스택·'전체'로 가기·바 보이기가 온다(나중 것이 먼저 받는다).
 */
class ExitConfirmBackHandlerTest {
    private class Owner : NavigationEventDispatcherOwner {
        var exits = 0
        override val navigationEventDispatcher = NavigationEventDispatcher(onBackCompletedFallback = { exits++ })
    }

    private class Nav {
        var stackDepth by mutableStateOf(0)
        var inTab by mutableStateOf(true)
        var tab by mutableStateOf("home")
        var stackBacks = 0
        var toAll = 0
    }

    private class Setup(val scene: ImageComposeScene, val owner: Owner, val input: DirectNavigationEventInput, val snackbar: SnackbarSpot, val nav: Nav) {
        var time = 0L
        var stackDepth by nav::stackDepth
        var inTab by nav::inTab
        var tab by nav::tab
        val stackBacks get() = nav.stackBacks
        val toAll get() = nav.toAll

        fun frames(ms: Long = 64) {
            val end = time + ms * 1_000_000
            while (time < end) {
                time += 16_000_000
                scene.render(time)
            }
        }

        fun back() {
            input.backCompleted()
            frames()
        }

        val message: String? get() = snackbar.host.currentSnackbarData?.visuals?.message
        fun close() = scene.close()
    }

    private fun setup(chrome: ChromeVisibility = ChromeVisibility(maxHidePx = 100f), windowMillis: Long = 400): Setup {
        val owner = Owner()
        val snackbar = SnackbarSpot()
        val s = Nav()
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalNavigationEventDispatcherOwner provides owner) {
                // Shell과 같은 순서: 종료 확인이 맨 먼저(가장 낮은 우선순위).
                ExitConfirmBackHandler(snackbar, place = { s.tab to s.stackDepth }, enabled = true, windowMillis = windowMillis)
                // PhoneShell: '전체'로 가기 → 바 보이기
                NavigationBackHandler(
                    state = rememberNavigationEventState(NavigationEventInfo.None),
                    isBackEnabled = !s.inTab && s.stackDepth == 0,
                    onBackCompleted = { s.toAll++; s.inTab = true },
                )
                BarsBackHandler(chrome, inTab = s.inTab, hasBack = s.stackDepth > 0)
                // 화면 안 스택(ServerScreen)
                NavigationBackHandler(
                    state = rememberNavigationEventState(NavigationEventInfo.None),
                    isBackEnabled = s.stackDepth > 0,
                    onBackCompleted = { s.stackBacks++; s.stackDepth-- },
                )
            }
        }
        val input = DirectNavigationEventInput()
        owner.navigationEventDispatcher.addInput(input)
        return Setup(scene, owner, input, snackbar, s).also { it.frames(16) }
    }

    @Test
    fun firstBackWarnsSecondWithinWindowExits() {
        val s = setup()
        try {
            s.back()
            assertEquals(0, s.owner.exits, "첫 번째 뒤로 가기는 앱을 닫지 않는다")
            assertEquals(ExitConfirmText, s.message, "스낵바로 안내한다")
            assertEquals(false, s.snackbar.host.currentSnackbarData?.visuals?.withDismissAction, "닫기(X) 버튼 없음")
            s.back()
            assertEquals(1, s.owner.exits, "창 안의 두 번째 뒤로 가기는 앱을 닫는다")
        } finally {
            s.close()
        }
    }

    @Test
    fun afterWindowWarnsAgainAndSnackbarGone() {
        val s = setup(windowMillis = 300)
        try {
            s.back()
            assertEquals(ExitConfirmText, s.message)
            Thread.sleep(600)
            s.frames()
            assertNull(s.message, "창이 지나면 안내도 내려간다(보이는 시간 = 창)")
            s.back()
            assertEquals(0, s.owner.exits, "창이 지난 뒤에는 처음부터 — 다시 안내")
            assertEquals(ExitConfirmText, s.message)
        } finally {
            s.close()
        }
    }

    @Test
    fun earlierStepsComeFirst() {
        // 화면 스택이 있으면 스택이 받는다
        val s = setup(chrome = ChromeVisibility(maxHidePx = 100f).also {
            it.connection.onPostScroll(Offset(0f, -100f), Offset.Zero, NestedScrollSource.Drag)
        })
        try {
            s.stackDepth = 1
            s.frames()
            s.back()
            assertEquals(1, s.stackBacks, "스택 뒤로 가기가 먼저")
            assertNull(s.message, "스택이 받으면 종료 안내가 안 뜬다")

            // 탭 밖(‘전체’에서 연 메뉴)이면 '전체'로
            s.inTab = false
            s.frames()
            s.back()
            assertEquals(1, s.toAll, "'전체'로 가기가 먼저")
            assertNull(s.message)

            // 바가 숨어 있으면 바를 먼저 보인다
            s.back()
            s.frames(400)
            assertNull(s.message, "바 보이기가 먼저")

            // 다 보이고 스택 맨 아래 탭 첫 화면 → 이제 종료 안내
            s.back()
            assertEquals(ExitConfirmText, s.message)
            assertEquals(0, s.owner.exits)
        } finally {
            s.close()
        }
    }

    @Test
    fun movingClearsWindow() {
        val s = setup(windowMillis = 5_000)
        try {
            s.back()
            assertEquals(ExitConfirmText, s.message)
            s.tab = "griffin"
            s.frames()
            assertNull(s.message, "탭을 옮기면 창과 안내를 지운다")
            s.back()
            assertEquals(0, s.owner.exits, "다음 뒤로 가기는 처음부터")
            assertEquals(ExitConfirmText, s.message)

            s.stackDepth = 1 // 하위 화면을 열었다
            s.frames()
            assertNull(s.message, "다른 화면으로 옮겨도 지운다")
            s.back() // 스택이 받음
            s.back() // 다시 탭 첫 화면: 처음부터
            assertEquals(0, s.owner.exits)
            assertEquals(ExitConfirmText, s.message)
        } finally {
            s.close()
        }
    }

    @Test
    fun otherSnackbarIsReplacedAtOnce() {
        val s = setup()
        try {
            // 이미 다른 안내가 떠 있다(새 메시지 등, 오래 뜨는 것)
            launchIndefinite(s.snackbar)
            s.frames()
            assertEquals("새 메시지", s.message)
            s.back()
            s.frames()
            assertEquals(ExitConfirmText, s.message, "떠 있던 스낵바를 내리고 바로 띄운다")
        } finally {
            s.close()
        }
    }
}

@OptIn(kotlinx.coroutines.DelicateCoroutinesApi::class)
private fun launchIndefinite(spot: SnackbarSpot) {
    kotlinx.coroutines.GlobalScope.launch(kotlinx.coroutines.Dispatchers.Unconfined) {
        spot.host.showSnackbar("새 메시지", duration = androidx.compose.material3.SnackbarDuration.Indefinite)
    }
}
