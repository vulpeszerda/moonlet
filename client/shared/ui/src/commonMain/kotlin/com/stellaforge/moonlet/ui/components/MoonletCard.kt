package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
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

/** 카드 모서리(moonlet #181 — 회색 바탕 위 흰 카드, 안 D). */
private val CardShape = RoundedCornerShape(20.dp)

/** 카드가 놓인 화면 바탕(ScreenScaffold가 준다). null이면 bg. */
val LocalScreenBackground = staticCompositionLocalOf<Color?> { null }

/**
 * 카드(디자인 시스템 '카드', SDUI `card`). 기본(FILLED)은 테두리·그림자 없는 surface 면, 모서리 20dp —
 * 카드 화면 바탕(bg_grouped)과의 명암으로 나뉜다(moonlet #181, UP-166).
 * 다만 흰 바탕 화면(체크리스트·나 등, 라이트)에서는 카드 면과 바탕이 같은 색이라 예전처럼 테두리 + 옅은 그림자로 경계를 둔다.
 * 테두리는 OUTLINED, 그림자는 ELEVATED(라이트)도 쓴다. [container]는 서버 화면이 색 이름을 줄 때만 쓴다.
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
    // 카드 면이 바탕과 같은 색이면(흰 바탕 위 흰 카드) 경계가 없어 사라지므로 테두리를 둔다.
    val sameAsBehind = variant == CardVariant.FILLED && container == null && bg == (LocalScreenBackground.current ?: c.bg)
    val shadow = when {
        c.isDark || container != null -> 0.dp
        variant == CardVariant.ELEVATED -> 3.dp
        sameAsBehind -> 1.dp
        else -> 0.dp
    }
    val border = if (variant == CardVariant.OUTLINED || sameAsBehind) BorderStroke(1.dp, c.line) else null
    val colors = CardDefaults.cardColors(containerColor = bg, contentColor = c.text)
    val elevation = CardDefaults.cardElevation(defaultElevation = shadow)
    val shape = CardShape
    if (onClick != null) Card(onClick, modifier, shape = shape, colors = colors, elevation = elevation, border = border, content = content)
    else Card(modifier, shape = shape, colors = colors, elevation = elevation, border = border, content = content)
}
