package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.Composable
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 상단 바가 스크롤로 숨는 동안 본문을 매 프레임 다시 구성하지 않는다(moonlet #601). 상단 바 높이(LocalTopBarInset)를
 * 값으로 넘기면 그것을 읽는 화면 전체가 프레임마다 다시 구성됐다 — 이제 위 여백은 배치 때 읽어 다시 배치만 한다.
 * 여백 자체는 예전처럼 상단 바가 숨는 만큼 줄어야 한다(DV-494).
 */
@OptIn(ExperimentalComposeUiApi::class)
class TopBarInsetRecompositionTest {
    private val tabs = listOf(Tab("home", "홈", null), Tab(ALL, "전체", null))

    @Test
    fun hidingTopBarDoesNotRecomposeBody() {
        val chrome = ChromeVisibility(maxHidePx = 64f)
        val compositions = intArrayOf(0)
        val markTop = mutableListOf<Float>()
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme {
                PhoneFrame(
                    topBar = { MoonletTopBar(TopBarState()) },
                    bottomBar = { PhoneBar(tabs, "home") {} },
                    chrome = chrome,
                    keyboardUp = false,
                ) { Body(compositions) { markTop += it } }
            }
        }
        try {
            scene.render(0)
            val before = compositions[0]
            val startTop = markTop.last()
            // 손가락으로 천천히 위로 끌어 상단 바를 프레임마다 조금씩 숨긴다.
            val start = Offset(180f, 400f)
            var t = 0L
            scene.sendPointerEvent(PointerEventType.Press, start, type = PointerType.Touch, timeMillis = t)
            scene.render(t * 1_000_000L)
            val frames = 30
            for (i in 1..frames) {
                t += 16
                scene.sendPointerEvent(PointerEventType.Move, start - Offset(0f, 200f * i / frames), type = PointerType.Touch, timeMillis = t)
                scene.render(t * 1_000_000L)
            }
            val recomposed = compositions[0] - before
            println("#601 상단 바 숨김 ${frames}프레임 동안 본문 다시 구성: ${recomposed}번 (hidden=${chrome.hidden})")
            assertEquals(1f, chrome.hidden, "충분히 끌었으니 상단 바가 다 숨어야 한다")
            assertEquals(0, recomposed, "상단 바가 숨는 동안 본문을 다시 구성하면 안 된다")
            // 여백은 배치 때 읽어 그대로 따라 줄어든다: 화면 여백 16 + 상단 바 64 → 다 숨으면 16.
            assertEquals(16f + 64f, startTop)
            assertEquals(16f, markTop.last())
            assertTrue(markTop.size > 2, "여백은 프레임마다 다시 배치돼야 한다(배치 ${markTop.size}번)")
        } finally {
            scene.close()
        }
    }

    @Composable
    private fun Body(compositions: IntArray, onMarkTop: (Float) -> Unit) {
        compositions[0]++
        Box(Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize(), contentPadding = ScreenContentPadding) {
                items(40) { Box(Modifier.fillMaxWidth().height(48.dp)) }
            }
            // 스크롤과 상관없이 위 여백만 따르는 표시 — 여백이 실제로 줄어드는지 본다.
            Box(Modifier.padding(ScreenContentPadding).size(1.dp).onGloballyPositioned { onMarkTop(it.positionInRoot().y) })
        }
    }
}
