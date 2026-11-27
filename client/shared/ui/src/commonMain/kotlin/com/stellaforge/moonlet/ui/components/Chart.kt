package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.testTag
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.constrainHeight
import androidx.compose.ui.unit.constrainWidth
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/** 차트 종류(SDUI chart의 kind). */
enum class ChartKind { LINE, AREA, BAR, HBAR, PIE, DONUT;
    val round: Boolean get() = this == PIE || this == DONUT
    val lines: Boolean get() = this == LINE || this == AREA
    companion object {
        fun of(name: String?): ChartKind? = entries.firstOrNull { it.name.lowercase() == name }
    }
}

/** 계열 하나: 이름(하나뿐이면 없을 수 있다)·색·값(null은 빈 값). 원·도넛은 [colors]가 조각 색. */
data class ChartSeries(val name: String?, val color: Color, val values: List<Double?>)

/** 그릴 차트. 값 수는 [labels]와 같다(만드는 쪽이 맞춘다). */
data class ChartData(
    val kind: ChartKind,
    val labels: List<String>,
    val series: List<ChartSeries>,
    val stacked: Boolean = false,
    val title: String? = null,
    val unit: String? = null,
    /** 원·도넛 조각 색(12시부터 시계 방향). */
    val sliceColors: List<Color> = emptyList(),
) {
    val isEmpty: Boolean
        get() = series.all { s -> s.values.all { it == null } } || (kind.round && series.sumOf { s -> s.values.sumOf { it ?: 0.0 } } <= 0)
}

internal const val CHART_EMPTY = "보여 줄 값이 없어요"
private val PLOT_HEIGHT = 140.dp
private val PIE = 132.dp
private val HOLE = 82.dp
private val MARK = 10.dp
private val POINT = 6.dp
private val GRID = 1.dp
private val LINE = 2.dp
private val SPLIT = 2.dp
private val CORNER = 4.dp
private const val DOTS = 12

/** 차트·그림 폭: 부모 폭을 다 쓰고 560dp까지(왼쪽 맞춤), 폭 제약이 없으면 280dp. */
internal fun Modifier.figureWidth(): Modifier = layout { m, c ->
    val w = if (c.hasBoundedWidth) minOf(c.maxWidth, 560.dp.roundToPx()) else 280.dp.roundToPx()
    val p = m.measure(c.copy(minWidth = w, maxWidth = w, minHeight = 0))
    layout(c.constrainWidth(p.width), c.constrainHeight(p.height)) { p.place(0, 0) }
}

/**
 * 짧은 누름만 받는다: 누른 것을 먼저 먹지 않아 스크롤·답 길게 누르기(글 고르기)를 막지 않는다(UX-317).
 * [onTap]이 참(받았음)이면 뗀 것을 먹어 뒤의 카드가 또 눌리지 않게 한다. 마우스는 올려도 [onHover]를 부른다.
 */
internal fun Modifier.figureTaps(key: Any?, onHover: (Offset?, IntSize) -> Unit, onTap: (Offset, IntSize) -> Boolean): Modifier =
    pointerInput(key) {
        awaitEachGesture {
            awaitFirstDown(requireUnconsumed = false)
            val up = withTimeoutOrNull(viewConfiguration.longPressTimeoutMillis) { waitForUpOrCancellation() }
            if (up != null && onTap(up.position, size)) up.consume()
        }
    }.pointerInput(key) {
        awaitPointerEventScope {
            while (true) {
                val e = awaitPointerEvent()
                val p = e.changes.firstOrNull() ?: continue
                if (p.type != PointerType.Mouse || p.pressed) continue
                if (e.type == PointerEventType.Move || e.type == PointerEventType.Enter) onHover(p.position, size)
                else if (e.type == PointerEventType.Exit) onHover(null, size)
            }
        }
    }

/**
 * 차트(디자인 시스템 '차트', SDUI `chart`, 렌더러 39 — LEADER-1092·UX-317, 결정 UP-322~325). 제목 → 값 줄 → 그림 → x 이름.
 * 색만으로 구별하지 않는다: 선·영역은 계열마다 점 모양, 막대·원은 이름표 순서와 값 글. [face]는 놓인 면의 색(끝 점 테두리), [alt]는 대체 글.
 */
@Composable
fun MoonletChart(data: ChartData, face: Color, alt: String, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val empty = remember(data) { data.isEmpty }
    var picked by remember(data) { mutableIntStateOf(data.labels.lastIndex) }
    val at = picked.coerceIn(0, data.labels.lastIndex.coerceAtLeast(0))
    val xy = !data.kind.round && data.kind != ChartKind.HBAR
    Column(
        modifier.figureWidth().clearAndSetSemantics {
            testTag = "chart"
            role = Role.Image
            contentDescription = alt
            if (xy && !empty) stateDescription = pickedText(data, at)
        },
        verticalArrangement = Arrangement.spacedBy(Space.SM),
    ) {
        // 값 줄에 이름표 없이 단위만 남으면(가로 막대 계열 하나·원·도넛) 그 줄을 그리지 않고 단위를 제목 줄 오른쪽 끝에 둔다(LEADER-1161·UX-344)
        val unitBesideTitle = data.title != null && data.unit != null && !empty && !xy && (data.kind.round || data.series.size <= 1)
        data.title?.let { title ->
            if (unitBesideTitle) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text(title, Modifier.weight(1f).alignByBaseline(), style = type.titleSmall, fontWeight = FontWeight.Bold, color = c.text)
                Text(data.unit!!, Modifier.alignByBaseline(), style = type.labelSmall, color = c.textMuted, maxLines = 1)
            } else Text(title, style = type.titleSmall, fontWeight = FontWeight.Bold, color = c.text)
        }
        if (empty) {
            Text(CHART_EMPTY, style = type.bodyMedium, color = c.textMuted)
            return@Column
        }
        if (!unitBesideTitle) ValueRow(data, if (xy) at else null, face)
        when {
            data.kind.round -> RoundChart(data)
            data.kind == ChartKind.HBAR -> HBarChart(data)
            else -> PlotChart(data, at, face) { picked = it }
        }
    }
}

/** 화면 읽기에 주는 "8월, 전기 312, 가스 48". */
internal fun pickedText(data: ChartData, at: Int): String =
    (listOfNotNull(data.labels.getOrNull(at)) + data.series.map { s -> listOfNotNull(s.name, valueText(s.values.getOrNull(at))).joinToString(" ") })
        .joinToString(", ")

private fun valueText(v: Double?): String = v?.let { chartNumber(it) } ?: "–"

/** 값 줄: 왼쪽 "이름표 + 이름 + 값"(좁으면 줄바꿈), 오른쪽 "고른 x · 단위". [at]이 null이면(가로 막대·원·도넛) 이름표와 단위만. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ValueRow(data: ChartData, at: Int?, face: Color) {
    val c = MoonletTheme.colors
    val style = MaterialTheme.typography.labelSmall
    val unit = data.unit
    val names = at != null || (!data.kind.round && data.series.size > 1)
    if (!names && unit == null) return
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    // 고른 값이 바뀌어도 줄바꿈이 흔들리지 않게 가장 긴 글 몫을 잡아 둔다
    fun room(texts: List<String>): Dp {
        val w = texts.maxByOrNull { it.length }?.let { measurer.measure(it, style, maxLines = 1).size.width } ?: 0
        return with(density) { w.toDp() }
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
        FlowRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(Space.MD), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            if (names) data.series.forEachIndexed { i, s ->
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Box(Modifier.align(Alignment.CenterVertically)) { SeriesMark(data.kind, i, s.color, face) }
                    s.name?.let { Text(it, Modifier.weight(1f, fill = false).alignByBaseline(), style = style, color = c.text, maxLines = 1, overflow = TextOverflow.Ellipsis) }
                    if (at != null) {
                        val min = remember(s, density, style) { room(s.values.map(::valueText)) }
                        Text(valueText(s.values.getOrNull(at)), Modifier.alignByBaseline().widthIn(min = min), style = style, color = c.text, maxLines = 1)
                    }
                }
            }
        }
        val x = at?.let { data.labels.getOrNull(it) }?.takeIf { it.isNotEmpty() }
        Row(Modifier.widthIn(max = 140.dp)) {
            if (x != null) {
                val min = remember(data, density, style) { room(data.labels).coerceAtMost(88.dp) }
                // 한글과 로마자("8월 · kWh")는 줄 상자가 달라 글 밑줄에 맞춘다
                Box(Modifier.weight(1f, fill = false).alignByBaseline().widthIn(min = min), contentAlignment = Alignment.CenterEnd) {
                    Text(x, style = style, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            if (unit != null) Text(if (x != null) " · $unit" else unit, Modifier.alignByBaseline(), style = style, color = c.textMuted, maxLines = 1)
        }
    }
}

/** 이름표: 선·영역은 그 계열의 점 모양, 나머지는 네모. */
@Composable
private fun SeriesMark(kind: ChartKind, index: Int, color: Color, face: Color) {
    Canvas(Modifier.size(MARK)) {
        if (kind.lines) drawMark(index, center, size.minDimension, color, face)
        else drawRoundRect(color, cornerRadius = CornerRadius(2.dp.toPx()))
    }
}

/** 계열 점 모양 여섯: 동그라미·네모·세모·마름모·역세모·빈 고리(순서를 바꾸지 않는다 — 색약에서는 색이 거의 같다). */
private fun DrawScope.drawMark(index: Int, at: Offset, d: Float, color: Color, face: Color) {
    val r = d / 2
    if (index % 6 == 5) { // 빈 고리 — 속은 면 색(선이 비치지 않게)
        val w = minOf(LINE.toPx(), r * 0.6f)
        drawCircle(face, r, at)
        drawCircle(color, r - w / 2, at, style = Stroke(w))
        return
    }
    if (index % 6 == 0) return drawCircle(color, r, at)
    drawPath(markPath(index % 6, at, r), color)
}

private fun markPath(shape: Int, at: Offset, r: Float): Path = Path().apply {
    when (shape) {
        1 -> { val s = r * 0.9f; addRect(Rect(at.x - s, at.y - s, at.x + s, at.y + s)) }
        2 -> { moveTo(at.x, at.y - r); lineTo(at.x + r, at.y + r * 0.8f); lineTo(at.x - r, at.y + r * 0.8f); close() }
        3 -> { moveTo(at.x, at.y - r); lineTo(at.x + r, at.y); lineTo(at.x, at.y + r); lineTo(at.x - r, at.y); close() }
        4 -> { moveTo(at.x, at.y + r); lineTo(at.x + r, at.y - r * 0.8f); lineTo(at.x - r, at.y - r * 0.8f); close() }
        else -> addOval(Rect(at, r))
    }
}

/** 끝 점: 10dp 모양 둘레에 면 색 2dp 테두리. */
private fun DrawScope.drawEndMark(index: Int, at: Offset, color: Color, face: Color) {
    val shape = index % 6
    val r = MARK.toPx() / 2
    val rim = 2.dp.toPx()
    if (shape == 0 || shape == 5) drawCircle(face, r + rim, at)
    else drawPath(markPath(shape, at, r), face, style = Stroke(rim * 2, join = StrokeJoin.Round))
    drawMark(index, at, r * 2, color, face)
}

private fun TextMeasurer.one(text: String, style: TextStyle, maxWidth: Float = Float.MAX_VALUE): TextLayoutResult = measure(
    text, style, overflow = TextOverflow.Ellipsis, maxLines = 1, softWrap = false,
    constraints = if (maxWidth >= 1_000_000f) Constraints() else Constraints(maxWidth = maxWidth.toInt().coerceAtLeast(0)),
)

// ---- 선 · 영역 · 막대(누적) ----

@Composable
private fun PlotChart(data: ChartData, picked: Int, face: Color, onPick: (Int) -> Unit) {
    val c = MoonletTheme.colors
    val style = MaterialTheme.typography.labelSmall
    val measurer = rememberTextMeasurer(cacheSize = 96)
    val density = LocalDensity.current
    val ticks = remember(data) { plotTicks(data) }
    val tickTexts = remember(ticks, density, style) { chartTickLabels(ticks).map { measurer.one(it, style) } }
    val gutter = tickTexts.maxOf { it.size.width } + with(density) { 6.dp.toPx() }
    val lineH = tickTexts[0].size.height
    // 막대 위 값 글: 계열 하나이고 여섯 이하일 때만
    val barTexts = data.kind == ChartKind.BAR && data.series.size == 1 && data.labels.size <= 6
    val top = with(density) { if (barTexts) lineH + 2.dp.toPx() else lineH / 2f + 1.dp.toPx() }
    val height = with(density) { (top + lineH + 4.dp.toPx()).toDp() } + PLOT_HEIGHT
    val pick by rememberUpdatedState(onPick)
    fun indexAt(x: Float, width: Int): Int? {
        val slot = (width - gutter) / data.labels.size
        return if (slot <= 0f) null else ((x - gutter) / slot).toInt().coerceIn(0, data.labels.lastIndex)
    }
    Canvas(
        Modifier.fillMaxWidth().height(height).figureTaps(
            data to gutter,
            onHover = { p, size -> p?.let { indexAt(it.x, size.width) }?.let { pick(it) } },
            onTap = { p, size -> indexAt(p.x, size.width)?.let { pick(it) } != null },
        ),
    ) {
        val plot = Rect(gutter.coerceAtMost(size.width), top, size.width, top + PLOT_HEIGHT.toPx())
        val slot = plot.width / data.labels.size
        if (slot <= 0.5f) return@Canvas
        val lo = ticks.first()
        val hi = ticks.last()
        fun y(v: Double): Float = plot.bottom - ((v - lo) / (hi - lo)).toFloat() * plot.height
        fun x(i: Int): Float = plot.left + slot * (i + 0.5f)

        val values = if (barTexts) barValueTexts(data.series[0].values, slot, measurer, style) else emptyList()
        val holes = values.map { (i, t) -> valueRect(x(i), y(data.series[0].values[i]!!), data.series[0].values[i]!! < 0, t) }
        ticks.forEachIndexed { k, v ->
            val gy = y(v)
            for ((a, b) in linePieces(plot.left, plot.right, holes.filter { gy > it.top && gy < it.bottom }.map { it.left - 2.dp.toPx()..it.right + 2.dp.toPx() })) {
                drawLine(c.line, Offset(a, gy), Offset(b, gy), GRID.toPx())
            }
            drawText(tickTexts[k], c.textMuted, Offset(gutter - 6.dp.toPx() - tickTexts[k].size.width, gy - lineH / 2f))
        }
        val px = x(picked)
        // 누적 막대는 조각 틈으로 세로선이 비치지 않게 막대 자리를 비운다
        val stack = if (data.stacked) listOf(y(data.series.sumOf { it.values[picked] ?: 0.0 })..plot.bottom) else emptyList()
        for ((a, b) in linePieces(plot.top, plot.bottom, stack + holes.filter { px > it.left - 1 && px < it.right + 1 }.map { it.top - 2.dp.toPx()..it.bottom + 2.dp.toPx() })) {
            drawLine(c.textMuted, Offset(px, a), Offset(px, b), 1.dp.toPx())
        }
        val zero = y(0.0.coerceIn(lo, hi))
        when {
            data.kind.lines -> drawLines(data, ::x, ::y, zero, face)
            data.stacked -> drawStacks(data, slot, ::x, ::y)
            else -> drawBars(data, slot, ::x, ::y, zero)
        }
        values.forEachIndexed { k, (_, t) -> drawText(t, c.text, holes[k].topLeft) }

        // x 이름
        // 이름 하나는 그림 폭의 1/3까지(xLabelRoom), 어느 이름을 보일지는 xLabelPlan
        val room = xLabelRoom(plot.width, 4.dp.toPx())
        val texts = data.labels.mapIndexed { i, l ->
            measurer.one(l, if (i == picked) style.copy(fontWeight = FontWeight.Bold) else style, if (data.labels.size == 1) plot.width else room)
        }
        val plan = xLabelPlan(plot.left, size.width, slot, texts.map { it.size.width.toFloat() }, picked, 4.dp.toPx())
        for ((i, lx) in plan) drawText(texts[i], if (i == picked) c.text else c.textMuted, Offset(lx, plot.bottom + 4.dp.toPx()))
    }
}

internal fun plotTicks(data: ChartData): List<Double> {
    if (data.stacked) {
        val sums = data.labels.indices.map { i -> data.series.sumOf { it.values[i] ?: 0.0 } }
        return chartTicks(0.0, sums.maxOrNull() ?: 0.0, zero = true)
    }
    val all = data.series.flatMap { it.values }.filterNotNull()
    return chartTicks(all.minOrNull() ?: 0.0, all.maxOrNull() ?: 0.0, zero = data.kind != ChartKind.LINE)
}

/** 막대 위 값 글: 다 들어가면 그대로, 아니면 '만'·'억' 글, 그래도 안 들어가면 쓰지 않는다(값은 값 줄에 있다). */
private fun DrawScope.barValueTexts(values: List<Double?>, slot: Float, measurer: TextMeasurer, style: TextStyle): List<Pair<Int, TextLayoutResult>> {
    val room = slot - 2.dp.toPx()
    for (form in listOf<(Double) -> String>({ chartNumber(it) }, { chartShort(it) })) {
        val texts = values.mapIndexedNotNull { i, v -> v?.let { i to measurer.one(form(it), style) } }
        if (texts.all { it.second.size.width <= room }) return texts
    }
    return emptyList()
}

private fun DrawScope.valueRect(x: Float, y: Float, below: Boolean, t: TextLayoutResult): Rect {
    val left = (x - t.size.width / 2f).coerceIn(0f, maxOf(0f, size.width - t.size.width))
    val top = if (below) y + 1.dp.toPx() else y - t.size.height - 1.dp.toPx()
    return Rect(Offset(left, top), Size(t.size.width.toFloat(), t.size.height.toFloat()))
}

private fun DrawScope.drawLines(data: ChartData, x: (Int) -> Float, y: (Double) -> Float, zero: Float, face: Color) {
    data.series.forEach { s ->
        for (run in runsOf(s.values)) {
            val line = Path()
            run.forEachIndexed { k, i -> if (k == 0) line.moveTo(x(i), y(s.values[i]!!)) else line.lineTo(x(i), y(s.values[i]!!)) }
            if (data.kind == ChartKind.AREA && run.size > 1) {
                val area = Path().apply { addPath(line); lineTo(x(run.last()), zero); lineTo(x(run.first()), zero); close() }
                drawPath(area, s.color.copy(alpha = 0.12f))
            }
            if (run.size > 1) drawPath(line, s.color, style = Stroke(LINE.toPx(), join = StrokeJoin.Round))
        }
    }
    data.series.forEachIndexed { k, s ->
        val last = s.values.indexOfLast { it != null }
        val alone = runsOf(s.values).filter { it.size == 1 }.map { it[0] }.toSet() // 앞뒤가 빈 값 하나는 선이 없어 점으로
        s.values.forEachIndexed { i, v ->
            if (v != null && i != last && (data.labels.size <= DOTS || i in alone)) drawMark(k, Offset(x(i), y(v)), POINT.toPx(), s.color, face)
        }
    }
    data.series.forEachIndexed { k, s ->
        val last = s.values.indexOfLast { it != null }
        if (last >= 0) drawEndMark(k, Offset(x(last), y(s.values[last]!!)), s.color, face)
    }
}

/** 빈 값으로 끊긴 묶음들(번호). */
internal fun runsOf(values: List<Double?>): List<List<Int>> {
    val out = mutableListOf<MutableList<Int>>()
    values.forEachIndexed { i, v ->
        if (v == null) return@forEachIndexed
        if (i > 0 && values[i - 1] != null && out.isNotEmpty()) out.last() += i else out += mutableListOf(i)
    }
    return out
}

private fun DrawScope.drawBars(data: ChartData, slot: Float, x: (Int) -> Float, y: (Double) -> Float, zero: Float) {
    val (wDp, gDp) = barSizes(slot / density, data.series.size)
    val w = wDp.dp.toPx()
    val g = gDp.dp.toPx()
    val group = w * data.series.size + g * (data.series.size - 1)
    for (i in data.labels.indices) data.series.forEachIndexed { k, s ->
        val v = s.values[i] ?: return@forEachIndexed
        if (v == 0.0) return@forEachIndexed
        val left = x(i) - group / 2 + k * (w + g)
        val end = y(v)
        if (v > 0) drawEnd(s.color, Rect(left, minOf(end, zero - 1.dp.toPx()), left + w, zero), Side.TOP)
        else drawEnd(s.color, Rect(left, zero, left + w, maxOf(end, zero + 1.dp.toPx())), Side.BOTTOM)
    }
}

private fun DrawScope.drawStacks(data: ChartData, slot: Float, x: (Int) -> Float, y: (Double) -> Float) {
    val w = barSizes(slot / density, 1).first.dp.toPx()
    for (i in data.labels.indices) {
        val parts = data.series.filter { (it.values[i] ?: 0.0) > 0 }
        var sum = 0.0
        parts.forEachIndexed { k, s ->
            val bottom = y(sum) - if (k == 0) 0f else SPLIT.toPx()
            sum += s.values[i]!!
            val box = Rect(x(i) - w / 2, minOf(y(sum), bottom - 1.dp.toPx()), x(i) + w / 2, bottom)
            if (k == parts.lastIndex) drawEnd(s.color, box, Side.TOP) else drawRect(s.color, box.topLeft, box.size)
        }
    }
}

private enum class Side { TOP, BOTTOM, LEFT, RIGHT }

/** 끝 모서리만 4dp 둥근 막대. */
private fun DrawScope.drawEnd(color: Color, box: Rect, end: Side) {
    val r = CornerRadius(minOf(CORNER.toPx(), box.width / 2, box.height / 2))
    val z = CornerRadius.Zero
    drawPath(Path().apply {
        addRoundRect(RoundRect(
            box,
            topLeft = if (end == Side.TOP || end == Side.LEFT) r else z, topRight = if (end == Side.TOP || end == Side.RIGHT) r else z,
            bottomRight = if (end == Side.BOTTOM || end == Side.RIGHT) r else z, bottomLeft = if (end == Side.BOTTOM || end == Side.LEFT) r else z,
        ))
    }, color)
}

// ---- 가로 막대 ----

@Composable
private fun HBarChart(data: ChartData) {
    val c = MoonletTheme.colors
    val style = MaterialTheme.typography.labelSmall
    val measurer = rememberTextMeasurer(cacheSize = 96)
    val density = LocalDensity.current
    val lineH = remember(density, style) { measurer.one("가", style).size.height }
    val n = data.series.size
    val row = with(density) { maxOf(lineH.toDp() + 4.dp, if (n == 1) 28.dp else 10.dp * n + SPLIT * (n - 1) + 8.dp, 28.dp) }
    Canvas(Modifier.fillMaxWidth().height(row * data.labels.size)) {
        val names = data.labels.map { measurer.one(it, style, size.width * 0.4f) }
        val texts = data.series.map { s -> s.values.map { measurer.one(valueText(it), style) } }
        val gap = 6.dp.toPx()
        val from = names.maxOf { it.size.width } + gap
        val to = size.width - texts.flatten().maxOf { it.size.width } - gap
        val all = data.series.flatMap { it.values }.filterNotNull()
        val lo = minOf(0.0, all.minOrNull() ?: 0.0)
        val hi = maxOf(0.0, all.maxOrNull() ?: 0.0)
        val span = if (hi - lo > 0) hi - lo else 1.0
        val room = (to - from).coerceAtLeast(0f)
        fun x(v: Double): Float = from + ((v - lo) / span).toFloat() * room
        val zero = x(0.0)
        val bar = (if (n == 1) 20.dp else 10.dp).toPx()
        val step = bar + SPLIT.toPx()
        data.labels.forEachIndexed { i, _ ->
            val mid = row.toPx() * (i + 0.5f)
            drawText(names[i], c.text, Offset(0f, mid - names[i].size.height / 2f))
            data.series.forEachIndexed { k, s ->
                val top = mid - (bar * n + SPLIT.toPx() * (n - 1)) / 2 + step * k
                val v = s.values[i]
                val end = v?.let { x(it) } ?: zero
                if (v != null && v > 0) drawEnd(s.color, Rect(zero, top, maxOf(end, zero + 1.dp.toPx()), top + bar), Side.RIGHT)
                if (v != null && v < 0) drawEnd(s.color, Rect(minOf(end, zero - 1.dp.toPx()), top, zero, top + bar), Side.LEFT)
                val t = texts[k][i]
                drawText(t, if (v == null) c.textMuted else c.text, Offset(maxOf(end, zero) + gap, top + bar / 2 - t.size.height / 2f))
            }
        }
    }
}

// ---- 원 · 도넛 ----

@Composable
private fun RoundChart(data: ChartData) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val values = data.series.first().values.map { it ?: 0.0 }
    val total = values.sum()
    val percents = remember(values) { chartPercents(values) }
    fun color(i: Int): Color = data.sliceColors.getOrNull(i) ?: c.textMuted
    Layout(content = {
        Box(Modifier.size(PIE), contentAlignment = Alignment.Center) {
            Canvas(Modifier.size(PIE).graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }) {
                val r = size.minDimension / 2
                var start = -90f
                val cuts = mutableListOf<Float>()
                values.forEachIndexed { i, v ->
                    if (v <= 0) return@forEachIndexed
                    val sweep = (v / total * 360).toFloat()
                    drawArc(color(i), start, sweep, useCenter = true)
                    cuts += start
                    start += sweep
                }
                // 조각 틈·구멍은 면 색으로 덮지 않고 비운다
                if (cuts.size > 1) for (a in cuts) {
                    val rad = a * PI.toFloat() / 180f
                    drawLine(Color.Black, center, Offset(center.x + cos(rad) * (r + 1), center.y + sin(rad) * (r + 1)), SPLIT.toPx(), blendMode = BlendMode.Clear)
                }
                if (data.kind == ChartKind.DONUT) drawCircle(Color.Black, HOLE.toPx() / 2, blendMode = BlendMode.Clear)
            }
            if (data.kind == ChartKind.DONUT) DonutTotal(total)
        }
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            data.labels.forEachIndexed { i, name ->
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    SeriesMark(data.kind, i, color(i), Color.Transparent)
                    Text(name, Modifier.weight(1f), style = type.labelSmall, color = c.text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text("${chartNumber(values[i])} · ${percents[i]}", style = type.labelSmall, color = c.text, maxLines = 1)
                }
            }
        }
    }) { ms, cs ->
        val loose = cs.copy(minWidth = 0, minHeight = 0)
        val pie = ms[0].measure(loose)
        val gap = Space.LG.roundToPx()
        // 폭이 280dp보다 좁거나(큰 글자는 그만큼 넓어야) 목록 줄 하나라도 원 옆에서 한 줄에 안 들어가면 목록은 원 아래로(#943)
        val side = (cs.maxWidth - pie.width - gap).coerceAtLeast(0)
        if (cs.maxWidth >= (280.dp * maxOf(1f, fontScale)).roundToPx() && ms[1].maxIntrinsicWidth(Constraints.Infinity) <= side) {
            val list = ms[1].measure(loose.copy(maxWidth = side))
            val h = maxOf(pie.height, list.height)
            layout(cs.maxWidth, h) { pie.place(0, (h - pie.height) / 2); list.place(pie.width + gap, (h - list.height) / 2) }
        } else {
            val list = ms[1].measure(loose)
            layout(cs.maxWidth, pie.height + gap + list.height) { pie.place((cs.maxWidth - pie.width) / 2, 0); list.place(0, pie.height + gap) }
        }
    }
}

/** 도넛 구멍 안 합계. 긴 수는 '만'·'억' 글로, 그래도 넘치면 작은 글로. */
@Composable
private fun DonutTotal(total: Double) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val (text, style) = remember(total, density, type) { donutText(total, type.titleLarge.copy(fontWeight = FontWeight.Bold), type.titleSmall.copy(fontWeight = FontWeight.Bold), measurer, density) }
    Column(Modifier.padding(4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(text, style = style, color = c.text, maxLines = 1)
        Text("합계", style = type.labelSmall, color = c.textMuted, maxLines = 1)
    }
}

private fun donutText(total: Double, big: TextStyle, small: TextStyle, measurer: TextMeasurer, density: Density): Pair<String, TextStyle> {
    val room = with(density) { (HOLE - 8.dp).roundToPx() }
    val forms = listOf(chartNumber(total) to big, chartShort(total) to big, chartNumber(total) to small)
    return forms.firstOrNull { (t, s) -> measurer.measure(t, s, maxLines = 1).size.width <= room } ?: (chartShort(total) to small)
}
