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
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer

/**
 * 깜빡이는 표시의 공통 시계(그리핀 세션 목록의 진행 중 점 — 집주인 지시 LEADER-645·1473).
 * 점마다 애니메이션을 따로 두면 늦게 화면에 들어온 점(스크롤로 나타남·새로 생김)이 자기 시작 시각부터 깜빡여 박자가 어긋난다.
 * 그래서 앱에 시계 하나([PulseProvider], `MoonletTheme`이 둔다)를 두고 모든 점이 그 알파를 같이 읽는다.
 */
private class PulseClock {
    var users by mutableIntStateOf(0)
    var alpha: State<Float> by mutableStateOf(mutableStateOf(1f))
}

private val LocalPulseClock = staticCompositionLocalOf { PulseClock() }

/** 진하게 1 → 옅게 [PULSE_MIN] → 진하게를 [PULSE_MS]×2(1.2초)마다. 깜빡이는 점이 하나도 없으면 시계를 멈춘다. */
@Composable
internal fun PulseProvider(content: @Composable () -> Unit) {
    val clock = remember { PulseClock() }
    if (clock.users > 0) {
        clock.alpha = rememberInfiniteTransition(label = "pulse").animateFloat(
            1f, PULSE_MIN, infiniteRepeatable(tween(PULSE_MS), RepeatMode.Reverse), label = "pulse",
        )
    }
    CompositionLocalProvider(LocalPulseClock provides clock, content = content)
}

/** 공통 시계의 알파로 깜빡인다. 알파만 바꿔 자리·크기는 그대로다. */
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

private const val PULSE_MS = 600
private const val PULSE_MIN = 0.25f
