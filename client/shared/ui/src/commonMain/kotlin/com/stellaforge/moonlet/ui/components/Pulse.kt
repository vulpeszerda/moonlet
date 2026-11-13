package com.stellaforge.moonlet.ui.components

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer

private class PulseClock {
    var users by mutableStateOf(0)
    var alpha: State<Float> by mutableStateOf(mutableStateOf(1f))
}

private val LocalPulseClock = staticCompositionLocalOf { PulseClock() }

/** 화면에 늦게 들어온 표시도 같은 알파를 읽는다. 표시가 없으면 애니메이션을 멈춘다. */
@Composable
internal fun PulseProvider(content: @Composable () -> Unit) {
    val clock = remember { PulseClock() }
    if (clock.users > 0) {
        clock.alpha = rememberInfiniteTransition().animateFloat(
            1f, 0.25f, infiniteRepeatable(tween(600), RepeatMode.Reverse),
        )
    }
    CompositionLocalProvider(LocalPulseClock provides clock, content = content)
}

@Composable
internal fun Modifier.pulse(on: Boolean): Modifier {
    if (!on) return this
    val clock = LocalPulseClock.current
    DisposableEffect(clock) {
        clock.users++
        onDispose { clock.users-- }
    }
    return graphicsLayer { alpha = clock.alpha.value }
}
