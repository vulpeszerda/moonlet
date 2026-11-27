package com.stellaforge.moonlet.ui.components

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.roundToLong

/*
 * 차트 계산(그리기와 나눠 시험한다 — FigureMathTest). 서버 ui/figure.py가 값을 검사하지만 앱은 서버를 믿지 않는다:
 * 여기 함수는 어떤 유한한 값이 와도 멈추지 않는다.
 */

/** 천 단위 쉼표, 소수는 둘째 자리까지(아주 작은 값은 여섯째 자리까지) — 서버 figure.fmt와 같은 모양. */
internal fun chartNumber(v: Double, decimals: Int = if (abs(v) < 0.01) 6 else 2): String {
    if (!v.isFinite()) return "–"
    val unit = 10.0.pow(decimals).roundToLong()
    val scaled = (abs(v) * unit).roundToLong()
    val whole = (scaled / unit).toString().reversed().chunked(3).joinToString(",").reversed()
    val frac = (scaled % unit).toString().padStart(decimals, '0').trimEnd('0')
    return (if (v < 0 && scaled != 0L) "-" else "") + whole + if (frac.isEmpty()) "" else ".$frac"
}

/** 축 눈금·좁은 자리: 1만부터 '만', 1억부터 '억'. */
internal fun chartShort(v: Double, decimals: Int = if (abs(v) < 0.01) 6 else 2): String = when {
    abs(v) >= 1e8 -> chartNumber(v / 1e8, 2) + "억"
    abs(v) >= 1e4 -> chartNumber(v / 1e4, 2) + "만"
    else -> chartNumber(v, decimals)
}

/** 눈금 값들의 글. 눈금 사이가 좁으면(0.005) 소수를 더 쓴다. */
internal fun chartTickLabels(ticks: List<Double>): List<String> {
    val step = if (ticks.size > 1) ticks[1] - ticks[0] else 1.0
    var d = 2
    while (d < 6 && abs(step * 10.0.pow(d) - (step * 10.0.pow(d)).roundToLong()) > 1e-6) d++
    return ticks.map { chartShort(it, d) }
}

/** 눈금 3~5개(딱 떨어지는 1·2·5 간격). [zero]면 0을 품는다(막대·영역). */
internal fun chartTicks(min: Double, max: Double, zero: Boolean): List<Double> {
    var lo = if (zero) minOf(0.0, min) else min
    var hi = if (zero) maxOf(0.0, max) else max
    val big = maxOf(abs(lo), abs(hi))
    if (big < 1e-9) {
        lo = 0.0; hi = 1.0
    } else if (hi - lo <= big * 1e-9) { // 모두 같은 값
        lo -= big * 0.1; hi += big * 0.1
    }
    val e = floor(log10((hi - lo) / 4)).toInt()
    for (k in e - 1..e + 2) for (m in STEPS) {
        val step = m * 10.0.pow(k)
        val a = floor(lo / step + 1e-9)
        var b = ceil(hi / step - 1e-9)
        if (b - a > 4) continue
        if (b - a < 2) b = a + 2
        return (0..(b - a).roundToInt()).map { (a + it) * step }
    }
    return listOf(lo, (lo + hi) / 2, hi)
}

private val STEPS = doubleArrayOf(1.0, 2.0, 5.0)

/**
 * 원·도넛 조각들의 "42%" — 최대 나머지 방식이라 합이 늘 100%(LEADER-1161·UX-344). 0보다 큰 조각마다 내림한 %를 주고,
 * 남은 %를 소수 나머지가 큰 조각부터 1씩 준다(같으면 앞 조각 먼저). 0보다 크지만 0%를 받으면 "1% 미만", 0 이하는 "0%".
 */
internal fun chartPercents(values: List<Double>): List<String> {
    val total = values.sumOf { if (it.isFinite() && it > 0) it else 0.0 }
    if (total <= 0 || !total.isFinite()) return values.map { "0%" }
    val exact = values.map { if (it.isFinite() && it > 0) it / total * 100 else 0.0 }
    val whole = exact.map { floor(it + 1e-9).toInt() }.toMutableList()
    val left = 100 - whole.sum()
    exact.indices.filter { exact[it] > 0 }.sortedByDescending { exact[it] - whole[it] }.take(left.coerceAtLeast(0)).forEach { whole[it]++ }
    return exact.indices.map { if (exact[it] > 0 && whole[it] == 0) "1% 미만" else "${whole[it]}%" }
}

/** x 이름 하나의 최대 폭: 그림 폭의 1/3 − 틈. 칸 폭에 묶지 않는다(점이 많으면 "24일 2…"로 잘렸다, LEADER-1161). */
internal fun xLabelRoom(plotWidth: Float, gap: Float): Float = plotWidth / 3 - gap

/**
 * x 이름을 어디에 그릴까: 번호 → 왼쪽 x(LEADER-1161·UX-344). 처음·마지막은 늘 보인다. 가운데는 고른 간격으로 —
 * 최소 간격 s = ceil((가장 넓은 이름 + [gap]) / 칸), 칸 수 m = (n−1)/s, 이름 round(k·(n−1)/m). 끝 이름이 칸 밖으로 못 나가
 * 안쪽으로 밀려 이웃과 겹치면 m을 하나씩 줄인다(빼서 간격이 들쭉날쭉해지지 않게). 고른 것은 늘 보이고(끝과 겹치면 안쪽으로 민다)
 * 그와 겹치는 가운데 이름만 잠시 숨긴다. [widths]는 이미 줄임표로 줄인 글 폭(그림 폭의 1/3 이하).
 */
internal fun xLabelPlan(left: Float, width: Float, slot: Float, widths: List<Float>, picked: Int, gap: Float): Map<Int, Float> {
    val n = widths.size
    if (n == 0 || slot <= 0f) return emptyMap()
    fun at(i: Int): Float = (left + slot * (i + 0.5f) - widths[i] / 2).coerceIn(left, maxOf(left, width - widths[i]))
    fun apart(i: Int, x: Float, j: Int, x2: Float) = x + widths[i] + gap <= x2 || x2 + widths[j] + gap <= x
    val ends = linkedMapOf(0 to at(0))
    if (n > 1) ends[n - 1] = at(n - 1)
    val s = ceil((widths.max() + gap) / slot).toInt().coerceAtLeast(1)
    var middle: List<Int> = emptyList()
    for (m in maxOf(1, (n - 1) / s) downTo 2) {
        val idx = (1 until m).map { k -> ((2L * k * (n - 1) + m) / (2L * m)).toInt() }
        val all = ends.keys + idx
        if (all.withIndex().all { (a, i) -> all.withIndex().all { (b, j) -> a == b || apart(i, at(i), j, at(j)) } }) { middle = idx; break }
    }
    val out = LinkedHashMap(ends)
    if (picked in 1 until n - 1) {
        val from = out.getValue(0) + widths[0] + gap
        val to = out.getValue(n - 1) - gap - widths[picked]
        out[picked] = if (to < from) from else at(picked).coerceIn(from, to)
    }
    for (i in middle) {
        if (i in out) continue
        val x = at(i)
        if (out.all { (j, x2) -> apart(i, x, j, x2) }) out[i] = x
    }
    return out
}

/** 세로 막대 묶음: 막대 두께와 틈(dp 수). 두께는 24 이하, 여러 계열이면 칸에 맞춰 줄이되 2 이상. 틈은 2까지. */
internal fun barSizes(slot: Float, count: Int): Pair<Float, Float> {
    val n = count.coerceAtLeast(1)
    val room = slot * 0.8f
    val gap = if (n == 1) 0f else ((room - 2f * n) / (n - 1)).coerceIn(0f, 2f)
    return ((room - gap * (n - 1)) / n).coerceIn(2f, 24f) to gap
}

/** 가로선이 글 자리를 지나지 않게 남는 구간들(LEADER-1092 — 막대 값 글 자리의 격자를 비운다). */
internal fun linePieces(from: Float, to: Float, holes: List<ClosedFloatingPointRange<Float>>): List<Pair<Float, Float>> {
    val out = mutableListOf<Pair<Float, Float>>()
    var x = from
    for (h in holes.sortedBy { it.start }) {
        if (h.start > x) out += x to minOf(h.start, to)
        x = maxOf(x, h.endInclusive)
    }
    if (x < to) out += x to to
    return out.filter { it.second > it.first }
}
