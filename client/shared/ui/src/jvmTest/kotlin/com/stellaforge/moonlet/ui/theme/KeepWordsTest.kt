package com.stellaforge.moonlet.ui.theme

import androidx.compose.ui.text.Paragraph
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.createFontFamilyResolver
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.sp
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 한글이 띄어쓰기 자리에서만 줄바꿈되는지(issue #151). skiko(데스크톱·iOS·웹과 같은 글자 엔진)로 실제로 줄을 나눠 본다.
 * 글은 디자인 점검(UX-29)에서 끊겼던 실제 서버 화면 글이다.
 */
class KeepWordsTest {
    private fun paragraph(text: String, width: Int) = Paragraph(
        text = text,
        style = TextStyle(fontSize = 16.sp),
        constraints = Constraints(maxWidth = width),
        density = Density(1f),
        fontFamilyResolver = createFontFamilyResolver(),
    )

    // 시각(15:20)의 ':'도 글자 엔진이 끊지 않는 한 덩어리라 단어 글자로 본다(#207).
    private val wordChar = Regex("[\\p{L}\\p{N}:⁠]")

    @Test
    fun breaksOnlyBetweenWords() {
        val texts = listOf(
            "나 · 글자 크기·모양·로그아웃", // 홈 '나' 줄(home.py)
            "미디어 스튜디오 (비공개)", // 전체 메뉴(catalog.py)
            "의견 필요", // tf 숫자 타일(tf.py)
            "주말에 할머니 댁 가기 전에 꽃집에 들러서 카네이션 화분 두 개 사고 포장해 달라고 하기", // 할 일(test_ui_snapshot.py)
            "5시간 세션 34% 남음 · 15:20에 초기화", // Claude 남은 사용량(claude_quota, #207 "초 / 기화")
            "5시간 세션 한도 — 15:20에 다시 시작", // Claude 남은 사용량(claude_quota, #207 "시 / 작")
        )
        for (text in texts) for (width in listOf(40, 60, 90, 130, 200)) {
            val shown = text.keepWords()
            val p = paragraph(shown, width)
            for (line in 0 until p.lineCount - 1) {
                val end = p.getLineEnd(line)
                val before = shown[end - 1]
                val after = shown[end]
                // 한 단어(이어진 글자)가 한 줄 폭보다 짧은데 그 안에서 끊기면 실패
                val word = shown.substring(0, end).takeLastWhile { wordChar.matches(it.toString()) } +
                    shown.substring(end).takeWhile { wordChar.matches(it.toString()) }
                val fits = paragraph(word, 10_000).maxIntrinsicWidth <= width
                assertTrue(
                    !fits || !(wordChar.matches(before.toString()) && wordChar.matches(after.toString())),
                    "'$text' 폭 $width: '${word.replace("⁠", "")}' 단어 가운데서 끊김",
                )
            }
        }
    }

    @Test
    fun longWordStillWrapsWithoutOverflow() {
        val long = "띄어쓰기없이아주길게이어붙인한글할일이름이한줄보다길때".keepWords()
        val p = paragraph(long, 120)
        assertTrue(p.lineCount > 1)
        for (line in 0 until p.lineCount) assertTrue(p.getLineRight(line) <= 120f + 0.5f, "줄 $line 넘침")
    }

    @Test
    fun joinsOnlyInsideWordsWithHangul() {
        assertEquals("로⁠그⁠아⁠웃", "로그아웃".keepWords())
        assertEquals("3⁠개 tf⁠에⁠서", "3개 tf에서".keepWords())
        assertEquals("모⁠양·로⁠그", "모양·로그".keepWords())
        assertEquals("hello world", "hello world".keepWords())
    }
}
