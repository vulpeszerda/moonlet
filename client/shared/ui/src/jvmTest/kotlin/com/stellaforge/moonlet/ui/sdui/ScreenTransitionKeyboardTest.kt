package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.AnimatedContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.common.LocalKeyboardInsets
import com.stellaforge.moonlet.ui.common.keyboardInsets
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 화면 전환 중에 키보드가 올라와도 들어오는 화면의 내용은 제자리다(LEADER-974, UX-268 1).
 * 그리핀 [새 대화]는 첫 그림에서 키보드를 띄워(AR-40) 240ms 전환과 키보드가 겹친다. AnimatedContent 기본 크기 애니메이션(SizeTransform)이
 * 줄어든 본문 높이를 늦게 따라가 넘친 만큼의 절반을 부모가 위로 밀었다 — 집주인 녹화(2026-11-21)에서 상단 바는 그대로인데 레포 카드·입력창이
 * 약 50dp 올라갔다가 ~300ms 뒤 내려옴. 앱 뿌리(MoonletApp)처럼 본문은 키보드 위에서 끝난다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ScreenTransitionKeyboardTest {
    private class Run(val scene: ImageComposeScene, val keyboard: androidx.compose.runtime.MutableState<Int>,
                      val screen: androidx.compose.runtime.MutableState<String>) {
        var t = 0L
        val top = mutableMapOf<String, Float>()
        val bottom = mutableMapOf<String, Float>()
        fun step() { scene.render(t); t += FRAME }
    }

    private fun run(block: Run.() -> Unit) {
        val keyboard = mutableStateOf(0)
        val screen = mutableStateOf("list")
        lateinit var r: Run
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            CompositionLocalProvider(LocalKeyboardInsets provides WindowInsets(bottom = keyboard.value.dp)) {
                Box(Modifier.fillMaxSize().windowInsetsPadding(keyboardInsets)) {
                    AnimatedContent(screen.value, Modifier.fillMaxSize(), transitionSpec = { screenTransition(forward = targetState == "new") }) { s ->
                        LeavingScreen(leaving = s != screen.value) {
                            Box(Modifier.fillMaxSize()) {
                                // 맨 위 카드(레포 카드 자리)와 맨 아래 입력창 자리
                                Text(s, Modifier.fillMaxWidth().height(60.dp).onGloballyPositioned { r.top[s] = it.positionInRoot().y / DENSITY })
                                Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(48.dp)
                                    .onGloballyPositioned { r.bottom[s] = (it.positionInRoot().y + it.size.height) / DENSITY })
                            }
                        }
                    }
                }
            }
        }
        r = Run(scene, keyboard, screen)
        try {
            repeat(10) { r.step() }
            r.block()
        } finally {
            scene.close()
        }
    }

    @Test
    fun enteringScreenStaysPutWhileKeyboardRises() {
        run {
            screen.value = "new"
            val tops = mutableListOf<Float>()
            // 전환 둘째 프레임부터 키보드가 약 200ms 동안 올라온다(첫 그림의 포커스 → 키보드)
            for (f in 0 until 30) {
                if (f >= 2) keyboard.value = minOf(KEYBOARD, (f - 1) * 25)
                step()
                top["new"]?.let { tops += it }
            }
            assertTrue(tops.all { it == 0f }, "들어오는 화면 맨 위가 전환 내내 제자리(0dp): $tops")
            assertEquals((HEIGHT - KEYBOARD).toFloat(), bottom["new"], "다 끝나면 입력창은 키보드 바로 위")
        }
    }

    @Test
    fun leavingScreenKeepsItsLastSizeWhileKeyboardDrops() {
        run {
            screen.value = "new"
            keyboard.value = KEYBOARD
            repeat(30) { step() }
            assertEquals((HEIGHT - KEYBOARD).toFloat(), bottom["new"])
            // 뒤로: 화면 빼기와 키보드 내림이 같은 프레임에 시작 — 나가는 화면 입력창은 따로 내려가지 않는다(UX-268 4)
            screen.value = "list"
            val seen = mutableListOf<Float>()
            for (f in 0 until 8) {
                keyboard.value = maxOf(0, KEYBOARD - (f + 1) * 40)
                step()
                bottom["new"]?.let { seen += it }
            }
            assertTrue(seen.all { it == (HEIGHT - KEYBOARD).toFloat() }, "나가는 화면 입력창 아래 끝이 제자리: $seen")
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 780
        const val DENSITY = 2
        const val KEYBOARD = 300
        const val FRAME = 16_000_000L
    }
}
