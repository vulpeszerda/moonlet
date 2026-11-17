package com.stellaforge.moonlet.ui.griffin

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.awaitCancellation
import kotlin.test.Test
import kotlin.test.assertEquals

/** 그리핀 화면의 갱신 루프는 그려져 있고 앱이 보이는 동안만 돈다 — 배경이면 멈추고, 돌아오면 한 번 새로 시작한다(#639). */
class RunWhileStartedTest {
    private val owner = object : LifecycleOwner {
        val registry = LifecycleRegistry.createUnsafe(this)
        override val lifecycle: Lifecycle get() = registry
    }
    // 루프는 Main에서, 확인은 시험 스레드에서 한다.
    @Volatile private var starts = 0
    @Volatile private var running = 0
    @Volatile private var most = 0

    private suspend fun loop() {
        starts++
        running++
        most = maxOf(most, running)
        try {
            awaitCancellation()
        } finally {
            running--
        }
    }

    /** repeatOnLifecycle은 Main으로 옮겨 돌아 바로 반영되지 않는다 — 그리며 잠깐 기다린 뒤 지금 값을 본다. */
    private fun settle(scene: ImageComposeScene, until: () -> Boolean = { false }) {
        val end = System.currentTimeMillis() + 2_000
        while (System.currentTimeMillis() < end) {
            scene.render()
            if (until()) return
            Thread.sleep(20)
        }
    }

    @Test
    fun backgroundStopsAndReturnRestartsOnce() {
        owner.registry.currentState = Lifecycle.State.RESUMED
        var shown by mutableStateOf(true)
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                if (shown) RunWhileStarted("list") { loop() }
            }
        }
        try {
            settle(scene) { starts == 1 }
            assertEquals(1, starts)
            assertEquals(1, running)

            owner.registry.currentState = Lifecycle.State.STARTED // 데스크톱 창 포커스만 잃음 — 아직 보인다
            settle(scene)
            assertEquals(1, starts)
            assertEquals(1, running)

            owner.registry.currentState = Lifecycle.State.CREATED // 홈 버튼·화면 끄기
            settle(scene) { running == 0 }
            assertEquals(0, running, "배경에서는 자동 조회가 멈춘다")

            owner.registry.currentState = Lifecycle.State.RESUMED // 앱으로 돌아옴
            settle(scene) { starts == 2 }
            assertEquals(2, starts, "돌아오면 한 번 새로 시작한다(처음 받기)")
            assertEquals(1, running)

            shown = false // 다른 탭으로
            settle(scene) { running == 0 }
            assertEquals(0, running)
            owner.registry.currentState = Lifecycle.State.CREATED
            owner.registry.currentState = Lifecycle.State.RESUMED
            settle(scene)
            assertEquals(2, starts, "그려지지 않은 화면은 앱 복귀에도 돌지 않는다")
            assertEquals(1, most, "루프가 겹쳐 돌지 않는다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun composedInBackgroundWaitsForStart() {
        owner.registry.currentState = Lifecycle.State.CREATED
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                RunWhileStarted("session") { loop() }
            }
        }
        try {
            settle(scene)
            assertEquals(0, starts)
            owner.registry.currentState = Lifecycle.State.STARTED
            settle(scene) { starts == 1 }
            assertEquals(1, starts)
        } finally {
            scene.close()
        }
    }
}
