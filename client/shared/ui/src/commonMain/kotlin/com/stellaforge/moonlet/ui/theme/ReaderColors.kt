package com.stellaforge.moonlet.ui.theme

import androidx.compose.ui.graphics.Color
import kotlin.math.pow

/**
 * 텍스트·만화 뷰어 색(UX-304 4·5·6절). 글 본문은 처음에 앱을 따라가고(라이트 = `white`, 다크 = `dark`),
 * 사람이 색을 고르면 앱 라이트·다크와 상관없이 그 색을 쓴다 — 그래서 여기 따로 둔다.
 * 네 가지 본문 색은 모두 본문 대비 4.5:1 이상(`ReaderColorsTest`가 지킨다).
 */
object ReaderColors {
    class Pair(val key: String, val label: String, val text: Color, val bg: Color)

    val THEMES = listOf(
        Pair("white", "흰 바탕", Color(0xFF1A1C1E), Color(0xFFFFFFFF)),
        Pair("paper", "종이", Color(0xFF3B3226), Color(0xFFF4ECD8)),
        Pair("dark", "어두움", Color(0xFFD6D6D6), Color(0xFF1E1E1E)),
        Pair("black", "검정", Color(0xFFA8A8A8), Color(0xFF000000)),
    )

    /** '직접' 색에서 바탕·글자를 각각 고르는 8색. */
    val CUSTOM = listOf(
        Color(0xFFFFFFFF), Color(0xFFF4ECD8), Color(0xFFD6D6D6), Color(0xFFA8A8A8),
        Color(0xFF5F6368), Color(0xFF3B3226), Color(0xFF1E1E1E), Color(0xFF000000),
    )

    /**
     * 만화 뷰어 바탕(라이트·다크 같음)·막대 바탕·쪽 번호 글자.
     * 막대 바탕은 다크 테마 surface — 노바 문양 보라 끝(#6842FF)이 3:1 넘게(#1E2228이면 2.90, UX moonlet.UX-398·LEADER-1293).
     */
    val COMIC_BG = Color(0xFF000000)
    val COMIC_BAR = DarkMoonletColors.surface
    val COMIC_TEXT = Color(0xFF9AA0A6)
    val COMIC_BAR_TEXT = Color(0xFFE8EAED)

    /** 찾은 글 바탕(반투명 노랑). 어두운 본문에는 옅은 [FIND_DARK] — 밝은 글자가 읽히게(issue #1217). 지금 고른 낱말은 본문 두 색을 맞바꾼다. */
    val FIND = Color(0x80FFC107)
    val FIND_DARK = Color(0x40FFC107)
}

/** WCAG 대비비(1~21). */
fun contrastRatio(a: Color, b: Color): Double {
    fun lum(c: Color): Double {
        fun ch(v: Float): Double = if (v <= 0.03928f) v / 12.92 else ((v + 0.055) / 1.055).pow(2.4)
        return 0.2126 * ch(c.red) + 0.7152 * ch(c.green) + 0.0722 * ch(c.blue)
    }
    val (hi, lo) = lum(a).let { la -> lum(b).let { lb -> if (la > lb) la to lb else lb to la } }
    return (hi + 0.05) / (lo + 0.05)
}
