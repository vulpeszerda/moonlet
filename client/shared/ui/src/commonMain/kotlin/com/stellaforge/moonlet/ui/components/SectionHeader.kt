package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

/** 섹션 머리(디자인 시스템 '섹션 머리', SDUI `section`): 목록 묶음 위의 작은 제목. */
@Composable
fun SectionHeader(title: String, modifier: Modifier = Modifier) {
    Text(
        title,
        style = MaterialTheme.typography.labelLarge,
        color = MoonletTheme.colors.textMuted,
        modifier = modifier.padding(start = Space.XS, top = Space.SM, end = Space.XS),
    )
}
