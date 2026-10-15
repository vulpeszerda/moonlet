package com.stellaforge.moonlet.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val SpaceColors = darkColorScheme(
    primary = Color(0xFFC9D1FF),          // 달빛
    onPrimary = Color(0xFF1A2050),
    primaryContainer = Color(0xFF2E3670),
    onPrimaryContainer = Color(0xFFE2E6FF),
    secondary = Color(0xFF9AE6F0),        // 성운
    onSecondary = Color(0xFF00363D),
    secondaryContainer = Color(0xFF1F4A55),
    onSecondaryContainer = Color(0xFFC8F4FA),
    tertiary = Color(0xFFFFD98E),         // 별빛
    onTertiary = Color(0xFF3F2E00),
    background = Color(0xFF0A0E1F),
    onBackground = Color(0xFFE3E5F5),
    surface = Color(0xFF0F1428),
    onSurface = Color(0xFFE3E5F5),
    surfaceVariant = Color(0xFF1C2347),
    onSurfaceVariant = Color(0xFFB9BDD8),
    surfaceContainerLowest = Color(0xFF080B18),
    surfaceContainerLow = Color(0xFF111730),
    surfaceContainer = Color(0xFF151B38),
    surfaceContainerHigh = Color(0xFF1B2242),
    surfaceContainerHighest = Color(0xFF222A4E),
    outline = Color(0xFF6E7398),
    outlineVariant = Color(0xFF353B5E),
)

@Composable
fun MoonletTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = SpaceColors, content = content)
}
