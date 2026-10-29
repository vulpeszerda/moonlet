package com.stellaforge.moonlet.ui.theme

import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

// 간격·모서리·아이콘 크기 토큰(docs/design-system.md). 서버 화면은 이름(snake_case 소문자)으로 보낸다.

object Space {
    val NONE = 0.dp
    val XS = 4.dp
    val SM = 8.dp
    val MD = 12.dp
    val LG = 16.dp
    val XL = 24.dp
    val XXL = 32.dp

    fun named(name: String): Dp? = when (name) {
        "none" -> NONE
        "xs" -> XS
        "sm" -> SM
        "md" -> MD
        "lg" -> LG
        "xl" -> XL
        "xxl" -> XXL
        else -> null
    }
}

object Radius {
    val SM = 8.dp
    val MD = 12.dp
    val LG = 16.dp

    /** "full"(동그라미)은 모양으로만 그리므로 여기서는 null. */
    fun named(name: String): Dp? = when (name) {
        "sm" -> SM
        "md" -> MD
        "lg" -> LG
        else -> null
    }
}

object IconSize {
    val S = 16.dp
    val M = 20.dp
    val L = 24.dp
    val XL = 40.dp

    fun named(name: String): Dp? = when (name) {
        "s" -> S
        "m" -> M
        "l" -> L
        "xl" -> XL
        else -> null
    }
}

/** 손가락으로 누르는 최소 영역. */
val TouchTarget = 48.dp
