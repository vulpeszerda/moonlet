package com.stellaforge.moonlet.core.novel

import kotlin.test.Test
import kotlin.test.assertEquals

/** 읽던 자리를 고쳐진 글에서 다시 찾기(LEADER-1507 ⑤). 글은 지어낸 것이다. */
class FindPlaceTest {
    private val text = (1..60).joinToString("\n\n") { "$it 번째 문단. 등대의 불이 꺼지자 바다는 조용해졌다." }
    private val pos = text.indexOf("30 번째")
    private val place = NovelPlace(3, pos, snipAt(text, pos), text.length)

    @Test
    fun sameTextKeepsThePlace() = assertEquals(pos, findPlace(text, place))

    @Test
    fun editBeforeThePlaceFollowsTheSnippet() {
        val longer = "새로 넣은 첫 문단.\n\n$text"
        assertEquals(longer.indexOf("30 번째"), findPlace(longer, place))
        val shorter = text.substring(text.indexOf("5 번째"))
        assertEquals(shorter.indexOf("30 번째"), findPlace(shorter, place))
    }

    @Test
    fun nearestOfRepeatedSnippets() {
        val line = "노인은 성냥을 찾아 주머니를 더듬었다. 내일은 배가 오겠지 하고 그는 생각했다.\n"
        val before = line + "가".repeat(100) + "\n" + line + "나".repeat(100)
        val second = before.lastIndexOf("노인은")
        val saved = NovelPlace(1, second, snipAt(before, second), before.length)
        val after = "다".repeat(10) + "\n" + before
        assertEquals(second + 11, findPlace(after, saved))
    }

    @Test
    fun rewrittenTextFallsBackToTheSameRatio() {
        val other = "완전히 다시 쓴 글. ".repeat(500)
        assertEquals((pos.toLong() * other.length / text.length).toInt(), findPlace(other, place))
    }

    @Test
    fun finishedEpisodeStaysAtItsEnd() {
        assertEquals(text.length + 5, findPlace(text + "덧붙인 글", NovelPlace(3, text.length, "", text.length)))
        assertEquals(0, findPlace(text, NovelPlace(3)))
    }

    @Test
    fun snippetDoesNotSplitAnEmoji() {
        val s = "가".repeat(SNIP - 1) + "😀나"
        assertEquals("가".repeat(SNIP - 1), snipAt(s, 0))
    }
}
