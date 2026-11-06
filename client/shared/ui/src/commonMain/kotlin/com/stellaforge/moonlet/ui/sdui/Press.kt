package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/** 막 누른 직후 다시 누르면 무시하는 시간(따닥 막기, LEADER-502). */
internal val PRESS_COOLDOWN = 500.milliseconds

/**
 * 누를 수 있는 SDUI 노드(button·icon_button·click 있는 줄·카드·목록 줄·입력창 보내기) 하나의 누름 상태(LEADER-502).
 * 누른 명령이 끝날 때까지 [busy] — 그동안 그 자리에 로딩을 그리고, 다시 누르면 무시한다. 막 누른 직후([PRESS_COOLDOWN])도 무시한다.
 * 이렇게 누른 명령은 화면 위쪽 로딩을 켜지 않는다(누른 자리가 보여 주므로). [RenderScope.press]가 없으면(시험·스냅샷·시트) 그냥 실행한다.
 */
@Stable
internal class Press(
    private val scope: RenderScope,
    private val launcher: CoroutineScope,
    private val time: TimeSource = TimeSource.Monotonic,
) {
    var busy by mutableStateOf(false)
        private set
    private var last: TimeMark? = null

    fun click(commands: List<JsonObject>) {
        if (commands.isEmpty() || busy) return
        if (last?.let { it.elapsedNow() < PRESS_COOLDOWN } == true) return
        last = time.markNow()
        val job = scope.press?.invoke(commands) ?: return scope.onCommands(commands)
        if (job.isCompleted) return
        busy = true
        // 기다리기만 한다 — 이 노드가 화면에서 빠져도(다시 그려짐) 명령은 화면 모델에서 끝까지 돈다.
        launcher.launch {
            try { job.join() } finally { busy = false }
        }
    }
}

@Composable
internal fun rememberPress(scope: RenderScope): Press {
    val launcher = rememberCoroutineScope()
    return remember(scope, launcher) { Press(scope, launcher) }
}

/** [busy]인 동안 그 자리를 흐리게 덮고 가운데에 작은 로딩 원을 돌린다(누를 수 있는 줄·카드 — 버튼은 MoonletButton이 글자 옆에 그린다). */
@Composable
internal fun Modifier.pressing(busy: Boolean): Modifier {
    if (!busy) return this
    val c = MoonletTheme.colors
    val turn by rememberInfiniteTransition().animateFloat(0f, 360f, infiniteRepeatable(tween(900, easing = LinearEasing)))
    return drawWithContent {
        drawContent()
        drawRect(c.bg.copy(alpha = 0.55f))
        val d = 20.dp.toPx()
        drawArc(
            c.accent, startAngle = turn, sweepAngle = 270f, useCenter = false,
            topLeft = Offset((size.width - d) / 2, (size.height - d) / 2), size = Size(d, d),
            style = Stroke(2.dp.toPx(), cap = StrokeCap.Round),
        )
    }
}
