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

/**
 * 화면·목록 여백(LEADER-585) — 화면 좌우, 목록 줄 안쪽, 넓은 화면의 본문 폭을 여기 한 곳에서 정한다.
 * 목록은 화면 끝까지 닿는 전폭 목록(`ListGroup`)이고, 줄 안쪽 여백이 곧 화면 여백이라 목록 글과 섹션 제목이 한 선에 선다.
 */
object Inset {
    /** 화면 좌우 여백 = 전폭 목록 줄의 좌우 안쪽 여백. */
    val PAGE = 16.dp
    /** 목록 줄 앞 아이콘과 글 사이. */
    val LEADING_GAP = 12.dp
    /** 목록 줄 글과 뒤 아이콘·버튼 사이. */
    val TRAILING_GAP = 8.dp
    /** 넓은 화면(데스크톱)에서 본문이 넘지 않는 폭. 남는 폭은 오른쪽에 둔다 — 화면 제목 줄과 왼쪽 선이 맞는다. */
    val CONTENT_MAX = 840.dp
}

/** 손가락으로 누르는 최소 영역. */
val TouchTarget = 48.dp
