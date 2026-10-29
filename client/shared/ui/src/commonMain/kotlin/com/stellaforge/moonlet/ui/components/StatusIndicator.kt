package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/** 상태 표시 모양. */
enum class StatusStyle { DOT, DOT_TEXT, PILL }

/**
 * 상태 표시(디자인 시스템 '상태 표시', SDUI `status`). tone: live·human·blocked·idle·done.
 * 색은 tone 이름으로만 고른다 — 같은 상태는 어느 화면에서나 같은 색이다.
 */
@Composable
fun StatusIndicator(label: String, tone: String, style: StatusStyle = StatusStyle.PILL, modifier: Modifier = Modifier) {
    val colors = MoonletTheme.colors.status(tone) ?: MoonletTheme.colors.status("idle")!!
    when (style) {
        StatusStyle.DOT -> Dot(colors.dot, modifier)
        StatusStyle.DOT_TEXT -> Row(modifier, verticalAlignment = Alignment.CenterVertically) {
            Dot(colors.dot)
            Text(label, style = MaterialTheme.typography.labelMedium, color = MoonletTheme.colors.text, modifier = Modifier.padding(start = 6.dp))
        }
        StatusStyle.PILL -> TextPill(label, colors.bg, colors.text, modifier)
    }
}

/** 글 알약. 바탕색만 받으면 글자색은 테마 글자색이다(서버 `badge` 노드처럼 바탕만 정하는 곳). */
@Composable
fun TextPill(text: String, container: Color, content: Color = MoonletTheme.colors.text, modifier: Modifier = Modifier) {
    Box(modifier.background(container, RoundedCornerShape(percent = 50)).padding(horizontal = Space.SM, vertical = 2.dp)) {
        Text(text, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold, color = content, maxLines = 1)
    }
}

@Composable
private fun Dot(color: Color, modifier: Modifier = Modifier) {
    Box(modifier.size(8.dp).background(color, CircleShape))
}
