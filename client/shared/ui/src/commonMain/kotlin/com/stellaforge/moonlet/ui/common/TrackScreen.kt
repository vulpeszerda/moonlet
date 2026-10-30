package com.stellaforge.moonlet.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import com.stellaforge.moonlet.core.usage.UsageTracker
import kotlin.time.TimeSource

/** 화면 [key]가 보이는 동안을 재어 떠날 때 이용 기록(`screen_time`)으로 남긴다. key가 바뀌면 앞 화면을 떠난 것으로 본다. */
@Composable
internal fun TrackScreen(usage: UsageTracker, key: String) {
    DisposableEffect(key) {
        val shown = TimeSource.Monotonic.markNow()
        onDispose { usage.screenTime(key, shown.elapsedNow().inWholeMilliseconds) }
    }
}
