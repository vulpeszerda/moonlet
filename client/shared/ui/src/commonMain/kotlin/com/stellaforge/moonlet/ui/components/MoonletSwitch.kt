package com.stellaforge.moonlet.ui.components

import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 스위치(디자인 시스템 '체크·스위치', SDUI `switch`·구성원 관리): Material 스위치에 꺼짐 손잡이·테두리만 text_muted를 준다(moonlet #528).
 * Material 기본 꺼짐 색은 다크에서 손잡이·트랙·테두리가 같은 색이라 손잡이가 안 보인다(WCAG 3:1, ContrastTest).
 * 켜짐 색과 꺼짐 트랙은 그대로 둔다. [RoundCheck]의 꺼짐 테두리와 같은 색이다.
 */
@Composable
fun MoonletSwitch(checked: Boolean, onCheckedChange: ((Boolean) -> Unit)?, modifier: Modifier = Modifier, enabled: Boolean = true) {
    val c = MoonletTheme.colors
    Switch(
        checked = checked,
        onCheckedChange = onCheckedChange,
        modifier = modifier,
        enabled = enabled,
        colors = SwitchDefaults.colors(uncheckedThumbColor = c.textMuted, uncheckedBorderColor = c.textMuted),
    )
}
