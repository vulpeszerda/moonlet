package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.TouchTarget

/**
 * 분할 버튼(디자인 시스템 '분할 버튼', SDUI `chips` style="segmented"): 바탕(track) 안에 칸이 나란히, 고른 칸만 떠 보인다.
 * [options]는 (값, 표시) 목록. 칸이 넓어야 할 때는 [modifier]에 너비를 준다.
 */
@Composable
fun Segmented(options: List<Pair<String, String>>, selected: String?, onSelect: (String) -> Unit, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    Row(modifier.background(c.track, RoundedCornerShape(Radius.MD)).padding(3.dp)) {
        options.forEach { (value, label) ->
            val on = value == selected
            Box(
                Modifier.weight(1f)
                    .heightIn(min = TouchTarget - 6.dp)
                    .clip(RoundedCornerShape(Radius.MD - 3.dp))
                    .background(if (on) c.surfaceRaised else Color.Transparent)
                    .clickable(role = Role.Tab) { onSelect(value) }
                    .padding(horizontal = Space.SM),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    label,
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = if (on) FontWeight.Bold else FontWeight.SemiBold,
                    color = if (on) c.text else c.textMuted,
                    maxLines = 1,
                )
            }
        }
    }
}
