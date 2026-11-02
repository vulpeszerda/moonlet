package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextAlign
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords

/** 빈 화면·오류(디자인 시스템 '빈 화면', SDUI `empty_state`). [error]면 아이콘이 위험 색. */
@Composable
fun EmptyState(text: String, modifier: Modifier = Modifier, icon: ImageVector? = null, error: Boolean = false, button: (@Composable () -> Unit)? = null) {
    Column(
        modifier.fillMaxWidth().padding(Space.XXL),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(Space.SM),
    ) {
        if (icon != null) Icon(icon, contentDescription = null, tint = if (error) MoonletTheme.colors.danger else MoonletTheme.colors.accent, modifier = Modifier.size(IconSize.XL))
        Text(text.keepWords(), style = MaterialTheme.typography.bodyMedium, color = MoonletTheme.colors.textMuted, textAlign = TextAlign.Center)
        button?.invoke()
    }
}
