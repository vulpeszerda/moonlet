package com.stellaforge.moonlet.ui.reader

import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Constraints

/**
 * 쪽 넘김 계산(UX-304 4절): 쪽 처음 글자 위치에서, 본문 칸([width]×[height] px)에 다 보이는 마지막 줄까지가 한 쪽이다.
 * 글 전체를 미리 재지 않고 쪽 둘레(앞뒤 몇천 자)만 잰다 — 몇 MB txt도 바로 열린다.
 * 앞 쪽은 문단 처음부터 재어 줄바꿈 자리가 뒤로 넘길 때와 같게 한다.
 */
internal class TextPager(
    private val text: String,
    private val measurer: TextMeasurer,
    private val style: TextStyle,
    private val width: Int,
    private val height: Int,
    /** 맨 앞 이만큼은 굵게(소설 화 제목). 굵은 글은 폭이 넓어 재는 것도 굵게 재야 줄바꿈이 맞는다. */
    private val bold: Int = 0,
) {
    val length: Int get() = text.length

    private fun measure(from: Int, to: Int): TextLayoutResult =
        measurer.measure(boldHead(text.substring(from, to), bold - from), style, constraints = Constraints(maxWidth = width.coerceAtLeast(1)))

    /** [start] 쪽의 끝(다음 쪽 처음). */
    fun pageEnd(start: Int): Int {
        if (start >= text.length) return text.length
        var n = CHUNK
        while (true) {
            val end = minOf(text.length, start + n)
            val r = measure(start, end)
            var last = -1
            for (i in 0 until r.lineCount) if (r.getLineBottom(i) <= height) last = i else break
            if (last < 0) return minOf(text.length, start + maxOf(1, r.getLineEnd(0, visibleEnd = false)))
            if (last == r.lineCount - 1 && end < text.length) { n *= 2; continue }
            return start + r.getLineEnd(last, visibleEnd = false)
        }
    }

    /** [start] 쪽 바로 앞 쪽의 처음. */
    fun pageStartBefore(start: Int): Int {
        if (start <= 0) return 0
        var back = CHUNK
        while (true) {
            val from = paragraphStart(maxOf(0, start - back))
            // 앞 쪽 끝의 줄바꿈은 빈 줄로 재지 않는다(그 쪽을 그릴 때도 끝 줄바꿈을 뗀다)
            val to = if (text[start - 1] == '\n' && start - 1 >= from) start - 1 else start
            val r = measure(from, to)
            val bottom = r.getLineBottom(r.lineCount - 1)
            var first = r.lineCount - 1
            while (first > 0 && bottom - r.getLineTop(first - 1) <= height) first--
            if (first == 0 && from > 0) { back *= 2; continue }
            return from + r.getLineStart(first)
        }
    }

    /** 전체 쪽수를 어림할 한 쪽의 글자 수. 마지막 쪽은 몇 줄만 남을 수 있어 바로 앞 쪽의 것을 쓴다(issue #1213). */
    fun charsPerPage(start: Int, end: Int): Int =
        if (end >= text.length && start > 0) maxOf(end - start, start - pageStartBefore(start)) else end - start

    /** [offset] 글자가 든 쪽의 처음 — 문단 처음부터 쪽을 넘겨 찾는다(찾기·진행 막대). */
    fun pageContaining(offset: Int): Int {
        var s = paragraphStart(offset.coerceIn(0, text.length))
        while (true) {
            val e = pageEnd(s)
            if (e > offset || e >= text.length || e <= s) return s
            s = e
        }
    }

    /** [i]가 든 문단(줄)의 처음. */
    fun paragraphStart(i: Int): Int = if (i <= 0) 0 else text.lastIndexOf('\n', i - 1) + 1

    private companion object {
        const val CHUNK = 3000
    }
}

/** [text]의 앞 [n]자를 굵게. */
internal fun boldHead(text: String, n: Int): AnnotatedString = if (n <= 0) AnnotatedString(text) else
    AnnotatedString(text, listOf(AnnotatedString.Range(SpanStyle(fontWeight = FontWeight.Bold), 0, minOf(n, text.length))))

/** 회차 머리줄(제1회·제 12 화·1장·Chapter 3·프롤로그). 글 앞부터 (글자 위치, 보일 이름). */
internal fun chapterHeads(text: String): List<Pair<Int, String>> {
    val out = ArrayList<Pair<Int, String>>()
    var at = 0
    while (at <= text.length) {
        val nl = text.indexOf('\n', at).let { if (it < 0) text.length else it }
        val line = text.substring(at, nl).trim()
        if (line.length in 1..40 && HEAD.containsMatchIn(line)) out += at to line.take(20)
        at = nl + 1
        if (out.size >= 5000) break
    }
    return out
}

private val HEAD = Regex("^(제\\s*\\d+\\s*[회화장권부편]|\\d+\\s*[회화장]\\b|\\d+\\s*[회화장]$|chapter\\s*\\d+|프롤로그|에필로그|외전)", RegexOption.IGNORE_CASE)

/** [pos] 앞의 가장 가까운 회차 이름. */
internal fun chapterAt(heads: List<Pair<Int, String>>, pos: Int): String? {
    var lo = 0
    var hi = heads.size - 1
    var found: String? = null
    while (lo <= hi) {
        val mid = (lo + hi) / 2
        if (heads[mid].first <= pos) { found = heads[mid].second; lo = mid + 1 } else hi = mid - 1
    }
    return found
}

/** 찾는 글 [word](소문자)가 나온 자리들(앞에서부터, 최대 [max]개). */
internal fun findOffsets(text: String, word: String, max: Int = 2000): List<Int> {
    if (word.isEmpty()) return emptyList()
    val lower = text.lowercase()
    val out = ArrayList<Int>()
    var j = lower.indexOf(word)
    while (j >= 0 && out.size < max) { out += j; j = lower.indexOf(word, j + word.length) }
    return out
}

/** 1,204 꼴. */
internal fun grouped(n: Int): String = n.toString().reversed().chunked(3).joinToString(",").reversed()
