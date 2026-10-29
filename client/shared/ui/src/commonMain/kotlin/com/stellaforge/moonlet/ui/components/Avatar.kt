package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/** 아바타 크기: s 24 · m 32 · l 40. */
enum class AvatarSize(val dp: Dp) { S(24.dp), M(32.dp), L(40.dp) }

/**
 * 아바타(디자인 시스템 '아바타', SDUI `avatar`). 이름 첫 글자 + 사용자 id([seed])로 고른 가족 색.
 * [icon]을 주면 글자 대신 아이콘(시스템 메시지의 Moonlet 등).
 */
@Composable
fun Avatar(name: String, seed: Int, size: AvatarSize = AvatarSize.M, modifier: Modifier = Modifier, icon: ImageVector? = null) {
    val bg = if (icon != null) MoonletTheme.colors.accentFill else MoonletTheme.colors.avatar(seed)
    Box(modifier.size(size.dp).background(bg, CircleShape), contentAlignment = Alignment.Center) {
        if (icon != null) {
            Icon(icon, contentDescription = null, tint = MoonletTheme.colors.onAccent, modifier = Modifier.size(size.dp * 0.6f))
        } else {
            Text(
                name.trim().firstOrNull()?.uppercase() ?: "?",
                style = if (size == AvatarSize.S) MaterialTheme.typography.labelSmall else MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.Bold,
                color = MoonletTheme.colors.onAccent,
            )
        }
    }
}
