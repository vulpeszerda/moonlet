package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * [PhoneFrame]이 실제 스크롤 포인터 이벤트(마우스/트랙패드 휠, 손가락 터치)로 상단 바·탭 바를 숨기고 보이는지
 * (moonlet #224·DV-414, Gmail처럼). 비례 숨김·보임 자체(문턱 없음)는 같은 [ChromeVisibility.connection]을 직접
 * 부르는 [ChromeVisibilityTest]가 확인한다. 여기서는 전진 스크롤이 실제 nestedScroll 경로를 타고 올라와 숨기는 것,
 * 스크롤할 게 없으면 안 숨는 것, 손가락을 떼면 절반쯘 걸친 채로 두지 않고 가까운 쪽으로 붙는 것(DV-414의 snap),
 * 그리고 실제 터치 드래그·포인터 이벤트로 "손을 떼지 않음"·"손떨림이 섞인 전진 드래그"를 재현해 확인한다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class PhoneFrameChromeTest {
    private val tabs = listOf(Tab("home", "홈", null), Tab(ALL, "전체", null))

    @Test
    fun hidesWhileScrollingForward() {
        val chrome = ChromeVisibility(maxHidePx = 24f)
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme {
                PhoneFrame(
                    topBar = { MoonletTopBar(TopBarState()) },
                    bottomBar = { PhoneBar(tabs, "home") {} },
                    chrome = chrome,
                ) {
                    LazyColumn(Modifier.fillMaxSize()) {
                        items(40) { Box(Modifier.fillMaxWidth().height(48.dp)) }
                    }
                }
            }
        }
        try {
            scene.render(0)
            // 휠을 여러 번 앞으로 돌려 충분히 숨을 때까지 전진 스크롤한다.
            repeat(20) { scroll(scene, Offset(0f, 20f)) }
            assertEquals(1f, chrome.hidden, "충분히 전진 스크롤했으니 완전히 숨어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun staysVisibleWhenContentDoesNotScroll() {
        // 스크롤할 것이 없는 짧은 화면은 휠을 돌려도 그대로 보인다.
        val chrome = ChromeVisibility(maxHidePx = 24f)
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme {
                PhoneFrame(
                    topBar = { MoonletTopBar(TopBarState()) },
                    bottomBar = { PhoneBar(tabs, "home") {} },
                    chrome = chrome,
                ) {
                    Box(Modifier.fillMaxSize())
                }
            }
        }
        try {
            scene.render(0)
            repeat(20) { scroll(scene, Offset(0f, 20f)) }
            assertEquals(0f, chrome.hidden)
        } finally {
            scene.close()
        }
    }

    @Test
    fun touchDragHidesOnLongList() {
        val chrome = ChromeVisibility(maxHidePx = 24f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            drag(scene, distance = 200f)
            assertEquals(1f, chrome.hidden, "긴 목록을 손가락으로 위로 쓸면 숨어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun staysHiddenWhileHoldingStillAfterHiding() {
        // moonlet #241: 숨은 뒤 손가락을 떼지 않고 같은 자리에 가만히 있으면 그대로 숨어 있어야 한다.
        val chrome = ChromeVisibility(maxHidePx = 24f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            drag(scene, distance = 200f, release = false)
            assertEquals(1f, chrome.hidden, "충분히 전진 드래그했으니 완전히 숨어야 한다")
            val holdPos = Offset(180f, 200f)
            var t = 3000L
            repeat(10) {
                t += 16
                scene.sendPointerEvent(PointerEventType.Move, holdPos, type = PointerType.Touch, timeMillis = t)
                scene.render(t * 1_000_000L)
            }
            assertEquals(1f, chrome.hidden, "손가락을 떼지 않고 가만히 있었으니 그대로 숨어 있어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun staysHiddenDespiteJitterDuringForwardDrag() {
        // moonlet #241: 전진 드래그 중 손떨림으로 1~2px 역방향 샘플이 섞여도 숨김 상태가 흔들리지 않는다.
        val chrome = ChromeVisibility(maxHidePx = 24f, noiseFloorPx = 3f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            val start = Offset(180f, 400f)
            var t = 0L
            scene.sendPointerEvent(PointerEventType.Press, start, type = PointerType.Touch, timeMillis = t)
            scene.render(t * 1_000_000L)
            var y = start.y
            // 전진(위로)은 평균 -5px/step, 그중 일부는 손떨림으로 +1~2px 역방향이 섞인다.
            val perStep = listOf(-5f, -5f, 2f, -5f, -5f, -5f, 1f, -5f, -5f, -5f)
            var prevHidden = 0f
            for (dy in perStep) {
                t += 16
                y += dy
                scene.sendPointerEvent(PointerEventType.Move, Offset(180f, y), type = PointerType.Touch, timeMillis = t)
                scene.render(t * 1_000_000L)
                // 손떨림(dy>0, noiseFloorPx=3f 미달)에 반응해 되돌아가면 안 된다 — 전체 구간에서 계속 늘거나 그대로다.
                assertTrue(
                    chrome.hidden >= prevHidden,
                    "손떨림 노이즈(dy=$dy)에 반응해 ${prevHidden}에서 ${chrome.hidden}로 되돌아갔다",
                )
                prevHidden = chrome.hidden
            }
            assertTrue(chrome.hidden > 0.5f, "전체로 보면 계속 전진했으니 많이 숨어 있어야 한다(실제=${chrome.hidden})")
        } finally {
            scene.close()
        }
    }

    @Test
    fun touchDragKeepsVisibleOnShortList() {
        // moonlet #240: 터치 드래그는 목록이 더 못 움직여도 부모에 pre-scroll을 보낸다. 내용이 첫 화면에 다 들어가는
        // 짧은 목록(홈처럼)은 손가락으로 위로 쓸어도 상단 바·탭 바가 그대로 보여야 한다(#224에서 정한 동작).
        val chrome = ChromeVisibility(maxHidePx = 24f)
        val scene = phoneFrameWithList(chrome, items = 3)
        try {
            scene.render(0)
            drag(scene, distance = 200f)
            assertEquals(0f, chrome.hidden)
        } finally {
            scene.close()
        }
    }

    @Test
    fun touchDragHidesFullyOnListJustLongerThanScreen() {
        // DV-428: 첫 화면보다 바 높이 절반도 안 되게 긴 목록. 예전에는 목록이 먼저 끝나 바가 조금만 숨었다가
        // 손을 떼면 도로 나왔다(미디어 기록 등). 이제는 스크롤되는 화면이면 길이와 상관없이 다 숨는다.
        val chrome = ChromeVisibility(maxHidePx = 100f, settleVelocityPx = 500f)
        // 360×640, 본문은 화면 맨 위부터(DV-494)이고 상단 바 64는 목록 위 여백 → 64 + 48×12 = 640 → 목록 끝이 화면보다 20 길게.
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme {
                PhoneFrame(
                    topBar = { MoonletTopBar(TopBarState()) },
                    bottomBar = { PhoneBar(tabs, "home") {} },
                    chrome = chrome,
                    keyboardUp = false,
                ) {
                    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(top = LocalTopBarInset.current)) {
                        items(12) { Box(Modifier.fillMaxWidth().height(48.dp)) }
                        item { Box(Modifier.fillMaxWidth().height(20.dp)) }
                    }
                }
            }
        }
        try {
            scene.render(0)
            drag(scene, distance = 200f)
            assertEquals(1f, chrome.hidden, "조금이라도 스크롤되는 화면이면 다 숨어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun touchDragHidesFullyOnVerticalScrollJustLongerThanScreen() {
        // DV-428: 목록(LazyColumn)이 아닌 verticalScroll 화면('나'·Claude 같은 네이티브 화면)도 같은 틀에서 같은 동작이다.
        val chrome = ChromeVisibility(maxHidePx = 100f, settleVelocityPx = 500f)
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme {
                PhoneFrame(
                    topBar = { MoonletTopBar(TopBarState()) },
                    bottomBar = { PhoneBar(tabs, "home") {} },
                    chrome = chrome,
                    keyboardUp = false,
                ) {
                    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(top = LocalTopBarInset.current)) {
                        Box(Modifier.fillMaxWidth().height(596.dp))
                    }
                }
            }
        }
        try {
            scene.render(0)
            drag(scene, distance = 200f)
            assertEquals(1f, chrome.hidden, "조금이라도 스크롤되는 화면이면 다 숨어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun releasingMidwayWithoutFlingSnapsToHiddenEdge() {
        // DV-414(Gmail의 snap): 손을 뗐을 때 절반을 훌쩍 넘게 숨어 있었으면 플링이 없으면 완전히 숨음으로 붙는다,
        // 걸친 채로 두지 않는다. maxHidePx를 넉넉히 100으로 둬 터치 슬롭(처음 움직임 일부를 드래그로 안 치는 몫)이
        // 비율을 흔들지 않게 한다.
        val chrome = ChromeVisibility(maxHidePx = 100f, settleVelocityPx = 500f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            drag(scene, distance = 90f)
            assertEquals(1f, chrome.hidden, "절반을 훌쩍 넘게 숨었으니 완전히 숨음으로 붙어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun releasingMidwayWithoutFlingSnapsToVisibleEdge() {
        val chrome = ChromeVisibility(maxHidePx = 100f, settleVelocityPx = 500f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            drag(scene, distance = 20f)
            assertEquals(0f, chrome.hidden, "절반에 훌쩍 못 미쳤으니 완전히 보임으로 붙어야 한다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun reverseListFollowsFingerDirection() {
        // DV-439: 최신이 아래인 역방향 목록(reverseLayout, 대화 화면 모양)도 손가락 방향 기준으로 같다 —
        // 맨 아래(최신)에서 시작하니 먼저 아래로 끌어 지난 것을 보고, 내용을 위로 밀면 숨고, 아래로 끌면 나온다.
        val chrome = ChromeVisibility(maxHidePx = 24f)
        val scene = phoneFrameWithList(chrome, items = 40, reverse = true)
        try {
            scene.render(0)
            drag(scene, distance = -150f)
            assertEquals(0f, chrome.hidden, "지난 것을 보려고 아래로 끌면 보인 채")
            drag(scene, distance = 100f)
            assertEquals(1f, chrome.hidden, "내용을 위로 밀면 숨는다")
            drag(scene, distance = -100f)
            assertEquals(0f, chrome.hidden, "아래로 끌면 다시 나온다")
        } finally {
            scene.close()
        }
    }

    private fun phoneFrameWithList(chrome: ChromeVisibility, items: Int, reverse: Boolean = false) = ImageComposeScene(360, 640, Density(1f)) {
        MoonletTheme {
            PhoneFrame(
                topBar = { MoonletTopBar(TopBarState()) },
                bottomBar = { PhoneBar(tabs, "home") {} },
                chrome = chrome,
            ) {
                LazyColumn(Modifier.fillMaxSize(), reverseLayout = reverse) {
                    items(items) { Box(Modifier.fillMaxWidth().height(48.dp)) }
                }
            }
        }
    }

    /** 손가락을 (180, 400)에 대고 [distance]만큼 위로 천천히 끈 뒤 뗀다. */
    private fun drag(scene: ImageComposeScene, distance: Float, release: Boolean = true, settleFrames: Int = 20) {
        val start = Offset(180f, 400f)
        var t = dragClock
        scene.sendPointerEvent(PointerEventType.Press, start, type = PointerType.Touch, timeMillis = t)
        scene.render(t * 1_000_000L)
        val steps = 20
        for (i in 1..steps) {
            t += 16
            scene.sendPointerEvent(
                PointerEventType.Move, start - Offset(0f, distance * i / steps), type = PointerType.Touch, timeMillis = t,
            )
            scene.render(t * 1_000_000L)
        }
        if (!release) return
        // 손을 떼기 전에 잠깐 멈춰 플링이 생기지 않게 한다(끈 양만 본다).
        t += 500
        scene.sendPointerEvent(PointerEventType.Move, start - Offset(0f, distance), type = PointerType.Touch, timeMillis = t)
        scene.sendPointerEvent(PointerEventType.Release, start - Offset(0f, distance), type = PointerType.Touch, timeMillis = t)
        scene.render(t * 1_000_000L)
        // 가까운 쪽으로 붙는 짧은 움직임(#266)이 끝날 때까지 프레임을 더 그린다.
        repeat(settleFrames) {
            t += 16
            scene.render(t * 1_000_000L)
        }
        dragClock = t + 1000
    }

    /** 여러 번 끌 때 시각이 거꾸로 가지 않게 다음 드래그의 시작 시각을 이어 준다(첫 드래그는 0에서). */
    private var dragClock = 0L

    @Test
    fun slowTouchDragDownRevealsHiddenBars() {
        // moonlet #266: 숨은 뒤 손가락을 1px씩(프레임마다) 천천히 내려도 바가 그만큼 다시 나와야 한다.
        // 예전에는 샘플마다 바닥(3px)을 걸어 이렇게 느린 되돌리기는 하나도 반영되지 않았다.
        val chrome = ChromeVisibility(maxHidePx = 24f, noiseFloorPx = 3f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            drag(scene, distance = 200f)
            assertEquals(1f, chrome.hidden, "먼저 다 숨긴다")
            var t = 10_000L
            var y = 300f
            scene.sendPointerEvent(PointerEventType.Press, Offset(180f, y), type = PointerType.Touch, timeMillis = t)
            scene.render(t * 1_000_000L)
            repeat(60) {
                t += 16
                y += 1f
                scene.sendPointerEvent(PointerEventType.Move, Offset(180f, y), type = PointerType.Touch, timeMillis = t)
                scene.render(t * 1_000_000L)
            }
            assertTrue(chrome.hidden < 1f, "천천히 내렸어도 바가 나오기 시작해야 한다(실제=${chrome.hidden})")
        } finally {
            scene.close()
        }
    }

    @Test
    fun snapAnimatesInsteadOfJumping() {
        // moonlet #266: 손을 떼고 가까운 쪽으로 붙을 때 한 프레임에 0/1로 바뀌지 않고 짧게 움직여 붙는다
        // (바로 바꾸면 바와 본문 위 여백이 함께 최대 바 높이 절반만큼 튄다).
        val chrome = ChromeVisibility(maxHidePx = 100f, settleVelocityPx = 500f)
        val scene = phoneFrameWithList(chrome, items = 40)
        try {
            scene.render(0)
            drag(scene, distance = 90f, settleFrames = 0)
            val t = 20 * 16L + 500 + 16 * 3 // drag()가 손을 뗀 시각(820ms)에서 세 프레임 뒤
            scene.render(t * 1_000_000L)
            assertTrue(chrome.hidden > 0.5f && chrome.hidden < 1f, "붙는 중간 프레임은 0과 1 사이여야 한다(실제=${chrome.hidden})")
            scene.render((t + 300) * 1_000_000L)
            assertEquals(1f, chrome.hidden, "다 움직인 뒤에는 완전히 숨음에 붙는다")
        } finally {
            scene.close()
        }
    }

    private fun scroll(scene: ImageComposeScene, delta: Offset, at: Offset = Offset(180f, 320f)) {
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
        scene.sendPointerEvent(PointerEventType.Scroll, at, timeMillis = 10, scrollDelta = delta)
        scene.render(16_000_000L)
    }
}
