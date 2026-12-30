package com.stellaforge.moonlet.ui.theme

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import com.stellaforge.moonlet.ui.reader.FindPaint
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 글 읽기 찾기의 색(issue #1217): 본문 색 네 가지에서 찾은 낱말의 글자는 4.5:1, 지금 낱말과 나머지 낱말의 바탕은 3:1 이상. */
class ReaderColorsTest {
    @Test
    fun foundWordsKeepContrast() {
        for (t in ReaderColors.THEMES) {
            // "등대 등대"의 둘째가 지금 낱말 — 실제로 칠하는 색을 꺼내 잰다
            val spans = FindPaint("등대", 3, t.text, t.bg).paint("등대 등대", 0, 0).spanStyles
            val now = spans.last()
            assertEquals(3 to 5, now.start to now.end)
            val other = spans.first { it.start == 0 }.item.background.compositeOver(t.bg)
            fun check(what: String, min: Double, a: Color, b: Color) = assertTrue(contrastRatio(a, b) >= min, "${t.label} $what ${contrastRatio(a, b)}")
            check("나머지 낱말의 글자", 4.5, t.text, other)
            check("지금 낱말의 글자", 4.5, now.item.color, now.item.background)
            check("지금 낱말과 나머지 낱말의 바탕", 3.0, now.item.background, other)
        }
    }

    /** 그리는 조각이 글의 중간부터여도 자리가 맞고, 조각 밖이거나 없으면 모두 노랑이다. */
    @Test
    fun currentWordIsPlacedInsideThePiece() {
        fun now(at: Int?, start: Int) = FindPaint("등대", at, Color.Black, Color.White).paint("등대 등대", start, 0).spanStyles
            .filter { it.item.background == Color.Black }.map { it.start to it.end }
        assertEquals(listOf(3 to 5), now(103, 100))
        assertEquals(listOf(0 to 1), now(99, 100), "앞 쪽에서 걸쳐 온 낱말")
        assertEquals(emptyList(), now(105, 100)); assertEquals(emptyList(), now(90, 100)); assertEquals(emptyList(), now(null, 0))
    }
}
