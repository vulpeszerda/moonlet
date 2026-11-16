package com.stellaforge.moonlet.ui.common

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
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TestTimeSource

/** 화면 머문 시간은 앱이 앞에 떠 있는 동안만 잰다 — 배경으로 간 시간은 세지 않는다(LEADER-812). */
class TrackScreenTest {
    private val time = TestTimeSource()
    private val recorded = mutableListOf<Pair<String, Long>>()
    private val owner = object : LifecycleOwner {
        val registry = LifecycleRegistry.createUnsafe(this)
        override val lifecycle: Lifecycle get() = registry
    }

    @Test
    fun backgroundTimeIsNotCounted() {
        owner.registry.currentState = Lifecycle.State.RESUMED
        var key by mutableStateOf("home")
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                TrackScreen(key, { k, ms -> recorded += k to ms }, time)
            }
        }
        try {
            scene.render()
            time += 5.seconds
            owner.registry.currentState = Lifecycle.State.CREATED // 홈 버튼·화면 끄기
            assertEquals(emptyList(), recorded) // 방문 하나는 떠날 때 한 번만 남긴다(서버가 방문 수로 센다)
            time += 600.seconds // 배경에 둔 10분은 세지 않는다
            owner.registry.currentState = Lifecycle.State.RESUMED
            time += 3.seconds
            key = "griffin" // 다른 화면으로
            scene.render()
            assertEquals(listOf("home" to 8_000L), recorded)
            time += 2.seconds
        } finally {
            scene.close()
        }
        assertEquals(listOf("home" to 8_000L, "griffin" to 2_000L), recorded)
    }

    @Test
    fun startsCountingOnlyWhenResumed() {
        owner.registry.currentState = Lifecycle.State.STARTED // 보이지만 앞이 아님(데스크톱 창 포커스 잃음 등)
        val scene = ImageComposeScene(100, 100) {
            CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                TrackScreen("home", { k, ms -> recorded += k to ms }, time)
            }
        }
        try {
            scene.render()
            time += 60.seconds
            owner.registry.currentState = Lifecycle.State.RESUMED
            time += 4.seconds
        } finally {
            scene.close()
        }
        assertEquals(listOf("home" to 4_000L), recorded)
    }
}
