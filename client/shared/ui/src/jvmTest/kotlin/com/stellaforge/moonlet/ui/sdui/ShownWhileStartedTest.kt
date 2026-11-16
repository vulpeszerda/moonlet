package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlin.test.Test
import kotlin.test.assertEquals

/** 메뉴 화면은 그려져 있고 앱이 보이는 동안만 '보임'이다 — 탭을 옮기거나 배경으로 가면 '숨음'(#597). */
class ShownWhileStartedTest {
    private val owner = object : LifecycleOwner {
        val registry = LifecycleRegistry.createUnsafe(this)
        override val lifecycle: Lifecycle get() = registry
    }
    private val calls = mutableListOf<String>()

    @Test
    fun backgroundAndTabSwitchHide() {
        owner.registry.currentState = Lifecycle.State.RESUMED
        var tab by mutableStateOf("home")
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                if (tab == "home") ShownWhileStarted("home", { calls += "shown" }, { calls += "hidden" })
            }
        }
        try {
            scene.render()
            assertEquals(listOf("shown"), calls) // 처음 그릴 때 한 번

            owner.registry.currentState = Lifecycle.State.STARTED // 데스크톱 창 포커스만 잃음 — 아직 보인다
            assertEquals(listOf("shown"), calls)
            owner.registry.currentState = Lifecycle.State.CREATED // 홈 버튼·화면 끄기
            assertEquals(listOf("shown", "hidden"), calls)
            owner.registry.currentState = Lifecycle.State.RESUMED // 앱으로 돌아옴
            assertEquals(listOf("shown", "hidden", "shown"), calls)

            tab = "griffin" // 다른 탭으로
            scene.render()
            assertEquals(listOf("shown", "hidden", "shown", "hidden"), calls)
            owner.registry.currentState = Lifecycle.State.CREATED
            owner.registry.currentState = Lifecycle.State.RESUMED
            assertEquals(4, calls.size, "그려지지 않은 메뉴는 앱 복귀에도 깨어나지 않는다")

            tab = "home" // 탭으로 돌아옴
            scene.render()
            assertEquals("shown", calls.last())
            assertEquals(5, calls.size)
        } finally {
            scene.close()
        }
    }

    @Test
    fun composedInBackgroundStartsHidden() {
        owner.registry.currentState = Lifecycle.State.CREATED
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                ShownWhileStarted("home", { calls += "shown" }, { calls += "hidden" })
            }
        }
        try {
            scene.render()
            assertEquals(listOf("hidden"), calls)
            owner.registry.currentState = Lifecycle.State.STARTED
            assertEquals(listOf("hidden", "shown"), calls)
        } finally {
            scene.close()
        }
    }
}
