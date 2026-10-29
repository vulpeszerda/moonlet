package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.moonletButtonColors

/** 버튼 변형. DANGER는 테두리 버튼이다 — 위험 동작을 채운 버튼으로 쓰지 않는다(배치 규칙). */
enum class ButtonVariant { FILLED, TONAL, OUTLINED, TEXT, DANGER;
    companion object {
        fun of(name: String?): ButtonVariant = entries.firstOrNull { it.name.equals(name, ignoreCase = true) } ?: FILLED
    }
}

/** 버튼(디자인 시스템 '버튼', SDUI `button`). 조건이 안 맞으면 숨기지 말고 [enabled] = false로 흐리게. */
@Composable
fun MoonletButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: ButtonVariant = ButtonVariant.FILLED,
    icon: ImageVector? = null,
    enabled: Boolean = true,
) {
    val content: @Composable RowScope.() -> Unit = {
        if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(Space.SM))
        }
        Text(label)
    }
    val c = MoonletTheme.colors
    when (variant) {
        ButtonVariant.FILLED -> Button(onClick, modifier, enabled, colors = moonletButtonColors(), content = content)
        ButtonVariant.TONAL -> FilledTonalButton(
            onClick, modifier, enabled,
            colors = ButtonDefaults.filledTonalButtonColors(containerColor = c.accentSoft, contentColor = c.onAccentSoft),
            content = content,
        )
        ButtonVariant.OUTLINED -> OutlinedButton(
            onClick, modifier, enabled,
            colors = ButtonDefaults.outlinedButtonColors(contentColor = c.accent),
            border = BorderStroke(1.dp, c.lineStrong),
            content = content,
        )
        ButtonVariant.TEXT -> TextButton(onClick, modifier, enabled, colors = ButtonDefaults.textButtonColors(contentColor = c.accent), content = content)
        ButtonVariant.DANGER -> OutlinedButton(
            onClick, modifier, enabled,
            colors = ButtonDefaults.outlinedButtonColors(contentColor = c.danger),
            border = BorderStroke(1.dp, if (enabled) c.danger else c.line),
            content = content,
        )
    }
}
