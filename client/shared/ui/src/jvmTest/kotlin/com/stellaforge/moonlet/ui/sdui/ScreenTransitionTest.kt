package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.AnimatedContent
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 그리핀 세션을 바꿀 때의 화면 전환(LEADER-532). 전환 동안 두 화면이 함께 그려지는데,
 * 나가는 화면이 빠지며 화면 틀(상단 바 제목·대화 화면 표시)을 지우면 들어온 세션의 제목이 비고 탭 바가 입력창 위로 올라온다.
 */
class ScreenTransitionTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면 모양(본문만 줄임) — 그리핀 카드 입력창
    private fun session(id: Int) = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"$id"},"title":"세션 $id","stick_bottom":true,
           "body":[{"type":"text","text":"세션 $id 의 답"}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    /** [at]은 바꾼 때부터 지난 ms. 애니메이션 시계가 이어지게 16ms씩 그린다. */
    private class Frame(val topBar: TopBarState, val chrome: ChromeVisibility, val scene: ImageComposeScene, val switch: () -> Unit) {
        private var now = 0L

        fun at(ms: Long) {
            while (now < ms) {
                now = minOf(now + 16, ms)
                scene.render(START + now * MS)
            }
        }
    }

    private fun run(separate: Boolean, block: Frame.() -> Unit) {
        val topBar = TopBarState()
        val chrome = ChromeVisibility(64f)
        var current by mutableStateOf(session(3))
        val scene = ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                CompositionLocalProvider(LocalTopBar provides topBar, LocalChromeVisibility provides chrome) {
                    AnimatedContent(current, transitionSpec = { screenTransition(forward = true) }) { shown ->
                        val form = remember(shown) { mutableStateMapOf<String, JsonElement>() }
                        val scope = remember(shown) { RenderScope(baseUrl = "", form = form, onCommands = {}, onEdit = { id, v -> form[id] = v }) }
                        val content = @Composable {
                            ServerScreenContent(shown, shown.title, scope, remember(shown) { LazyListState() },
                                loading = false, error = null, onRefresh = {}, onBack = {})
                        }
                        if (separate) LeavingScreen(leaving = shown !== current, content) else content()
                    }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(START)
            Frame(topBar, chrome, scene) {
                current = session(4)
                scene.render(START) // 바뀐 화면을 그려 전환을 시작한다
            }.block()
        } finally {
            scene.close()
        }
    }

    @Test
    fun switchingSessionsKeepsIncomingTitleAndChatChromeThroughAndAfterTransition() = run(separate = true) {
        assertEquals("세션 3", topBar.title)
        switch()
        at(SCREEN_EXIT_MS / 2L) // 전환 중간: 두 화면이 함께 그려지는 때
        assertEquals("세션 4", topBar.title)
        assertTrue(chrome.chatScreen, "전환 중에도 대화 화면이라 탭 바를 치운 채로 둔다")
        at(SCREEN_ENTER_MS + 100L) // 전환 끝: 나가는 화면이 빠짐
        assertEquals("세션 4", topBar.title)
        assertNotNull(topBar.onBack)
        assertTrue(chrome.chatScreen)
    }

    /** 떼어 놓지 않으면 나가는 화면이 빠지는 순간 상단 바 제목·"대화 화면" 표시를 지운다 — [LeavingScreen]이 막는 바로 그 문제. */
    @Test
    fun withoutSeparatingLeavingScreenWipesFrame() = run(separate = false) {
        switch()
        at(SCREEN_ENTER_MS + 100L)
        assertNull(topBar.title)
        assertFalse(chrome.chatScreen)
    }

    private companion object {
        const val MS = 1_000_000L
        const val START = 16 * MS
    }
}
