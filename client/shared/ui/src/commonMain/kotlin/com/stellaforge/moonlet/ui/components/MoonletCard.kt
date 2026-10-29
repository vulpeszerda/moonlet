package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/** 카드 변형. TINTED는 강조 옅은 면(accent_soft) — 홈 '오늘' 카드처럼 눈에 띄워야 할 때. */
enum class CardVariant { FILLED, ELEVATED, OUTLINED, TINTED;
    companion object {
        fun of(name: String?): CardVariant = entries.firstOrNull { it.name.equals(name, ignoreCase = true) } ?: FILLED
    }
}

/**
 * 카드(디자인 시스템 '카드', SDUI `card`). 기본(FILLED) 모양은 테마가 정한다:
 * 라이트는 흰 면 + 그림자 1단계, 다크는 바탕보다 한 단계 밝은 면.
 * [container]는 서버 화면이 색 이름을 줄 때만 쓴다.
 */
@Composable
fun MoonletCard(
    modifier: Modifier = Modifier,
    variant: CardVariant = CardVariant.FILLED,
    container: Color? = null,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val c = MoonletTheme.colors
    val bg = container ?: when (variant) {
        CardVariant.TINTED -> c.accentSoft
        CardVariant.OUTLINED -> c.surface
        else -> c.surface
    }
    val shadow = if (!c.isDark && container == null && (variant == CardVariant.FILLED || variant == CardVariant.ELEVATED)) {
        if (variant == CardVariant.ELEVATED) 3.dp else 1.dp
    } else {
        0.dp
    }
    val border = if (variant == CardVariant.OUTLINED || (!c.isDark && variant == CardVariant.FILLED && container == null)) BorderStroke(1.dp, c.line) else null
    val colors = CardDefaults.cardColors(containerColor = bg, contentColor = c.text)
    val elevation = CardDefaults.cardElevation(defaultElevation = shadow)
    val shape = MaterialTheme.shapes.large
    if (onClick != null) Card(onClick, modifier, shape = shape, colors = colors, elevation = elevation, border = border, content = content)
    else Card(modifier, shape = shape, colors = colors, elevation = elevation, border = border, content = content)
}
