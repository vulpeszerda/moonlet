package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.TouchTarget

/**
 * 둥근 큰 체크(디자인 시스템 '체크·스위치' circle, SDUI `checkbox` shape="circle").
 * 28dp 동그라미, 누르는 영역은 48dp. 꺼짐은 테두리, 켜짐은 accent_fill + 흰 체크.
 * 꺼짐 테두리는 line_strong이 아니라 text_muted다 — line_strong은 면 대비 1.5:1이라 빈 칸이 안 보인다(WCAG 3:1, ContrastTest).
 */
@Composable
fun RoundCheck(checked: Boolean, onCheckedChange: (Boolean) -> Unit, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    Box(
        // Material 체크박스처럼 48dp 동그라미 리플(#813)
        modifier.size(TouchTarget).clip(CircleShape).toggleable(checked, role = Role.Checkbox, onValueChange = onCheckedChange),
        contentAlignment = Alignment.Center,
    ) {
        val circle = Modifier.size(28.dp)
        if (checked) {
            Box(circle.background(c.accentFill, CircleShape), contentAlignment = Alignment.Center) {
                Icon(MoonletIcons.Check, contentDescription = null, tint = c.onAccent, modifier = Modifier.size(18.dp))
            }
        } else {
            Box(circle.border(2.dp, c.textMuted, CircleShape))
        }
    }
}
