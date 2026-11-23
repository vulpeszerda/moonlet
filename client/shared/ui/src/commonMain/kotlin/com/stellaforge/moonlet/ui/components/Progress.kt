package com.stellaforge.moonlet.ui.components

import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 값 있는 진행 막대 — 디자인 시스템 '진행 표시'(docs/design-system.md, DV-1662·UX-296).
 * Material 3 기본(채운 구간 + 틈 + 남은 구간 + 끝 점)은 작은 카드 안에서 막대 두 개처럼 읽혀서(집주인 세션 268),
 * 틈·끝 점 없이 `track` 위 한 줄로 그린다. 높이는 M3 기본 4dp, 끝은 둥글게.
 * SDUI progress(값 있는 linear)·앱 업데이트 띠·파일 올리기 두 곳이 함께 쓴다(한 컴포넌트 한 모양). 값 없는 막대·원형은 그대로 M3.
 */
@Composable
fun MoonletLinearProgress(value: Float, modifier: Modifier = Modifier, color: Color = MoonletTheme.colors.accent) {
    LinearProgressIndicator(
        progress = { value.coerceIn(0f, 1f) },
        modifier = modifier,
        color = color,
        trackColor = MoonletTheme.colors.track,
        strokeCap = StrokeCap.Round,
        gapSize = 0.dp,
        drawStopIndicator = {},
    )
}
