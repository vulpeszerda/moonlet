package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * [PhoneFrame]이 실제 스크롤 포인터 이벤트(마우스/트랙패드 휠)로 상단 바·탭 바를 숨기는지(moonlet #224, Gmail처럼).
 * 이 하네스의 휠 이벤트는 역방향(위로)일 때 이미 맨 위면 디스패치 자체를 안 해(스크롤할 게 없으니) 반대로 돌려 바로
 * 보이는 규칙은 재현할 수 없다 — 그 규칙(조금만 반대로 와도 0으로)은 같은 [ChromeVisibility.connection]을 직접
 * 부르는 [ChromeVisibilityTest.showsImmediatelyOnAnyBackwardScroll]가 확인한다. 여기서는 전진 스크롤이 실제
 * nestedScroll 경로를 타고 올라와 숨기는 것과, 스크롤할 게 없으면 안 숨는 것만 확인한다.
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

    private fun phoneFrameWithList(chrome: ChromeVisibility, items: Int) = ImageComposeScene(360, 640, Density(1f)) {
        MoonletTheme {
            PhoneFrame(
                topBar = { MoonletTopBar(TopBarState()) },
                bottomBar = { PhoneBar(tabs, "home") {} },
                chrome = chrome,
            ) {
                LazyColumn(Modifier.fillMaxSize()) {
                    items(items) { Box(Modifier.fillMaxWidth().height(48.dp)) }
                }
            }
        }
    }

    /** 손가락을 (180, 400)에 대고 [distance]만큼 위로 천천히 끈 뒤 뗀다. */
    private fun drag(scene: ImageComposeScene, distance: Float) {
        val start = Offset(180f, 400f)
        var t = 0L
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
        // 손을 떼기 전에 잠깐 멈춰 플링이 생기지 않게 한다(끈 양만 본다).
        t += 500
        scene.sendPointerEvent(PointerEventType.Move, start - Offset(0f, distance), type = PointerType.Touch, timeMillis = t)
        scene.sendPointerEvent(PointerEventType.Release, start - Offset(0f, distance), type = PointerType.Touch, timeMillis = t)
        scene.render(t * 1_000_000L)
    }

    private fun scroll(scene: ImageComposeScene, delta: Offset, at: Offset = Offset(180f, 320f)) {
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
        scene.sendPointerEvent(PointerEventType.Scroll, at, timeMillis = 10, scrollDelta = delta)
        scene.render(16_000_000L)
    }
}
