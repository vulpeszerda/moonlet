package com.stellaforge.moonlet.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.stellaforge.moonlet.core.usage.UsageTracker
import kotlin.time.Duration
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/**
 * 화면 [key]가 앞에 떠 있는 동안을 재어 떠날 때 이용 기록(`screen_time`)으로 남긴다. key가 바뀌면 앞 화면을 떠난 것으로 본다.
 * 앱이 앞에서 내려가면(RESUMED를 벗어남 — Android·iOS 배경, 데스크톱 창 최소화·포커스 잃음, 웹 탭 숨김·포커스 잃음)
 * 시계를 멈추고 돌아오면 이어 잰다(LEADER-812 — 배경 시간이 홈에 몰려 점검할 화면이 잘못 뽑힘).
 * 서버가 네이티브 화면 방문 수를 이 기록 수로 세므로 끊어 여러 번 남기지 않고, 떠날 때 한 번만 남긴다.
 */
@Composable
internal fun TrackScreen(usage: UsageTracker, key: String) = TrackScreen(key, usage::screenTime)

@Composable
internal fun TrackScreen(key: String, record: (String, Long) -> Unit, time: TimeSource = TimeSource.Monotonic) {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(key, lifecycle) {
        var stayed = Duration.ZERO
        var shown: TimeMark? = null
        fun start() {
            if (shown == null) shown = time.markNow()
        }
        fun stop() {
            shown?.let { stayed += it.elapsedNow() }
            shown = null
        }
        if (lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) start()
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> start()
                Lifecycle.Event.ON_PAUSE -> stop()
                else -> Unit
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            stop()
            record(key, stayed.inWholeMilliseconds)
        }
    }
}
