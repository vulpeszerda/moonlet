package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.PointerIcon
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.math.sin

/** 그림의 도형(좌표는 그림 단위 — 화면 폭에 맞춰 늘린다). */
sealed interface DrawShape {
    data class Line(val x1: Float, val y1: Float, val x2: Float, val y2: Float) : DrawShape
    data class Box(val x: Float, val y: Float, val w: Float, val h: Float, val r: Float) : DrawShape
    data class Circle(val cx: Float, val cy: Float, val r: Float) : DrawShape
    /** 각도는 0 = 12시, 시계 방향. [sweep]은 0~360. */
    data class Arc(val cx: Float, val cy: Float, val r: Float, val from: Float, val sweep: Float, val pie: Boolean) : DrawShape
    data class Poly(val points: List<Offset>, val close: Boolean) : DrawShape
    data class Curve(val cmds: List<CurveCmd>) : DrawShape
    data class Words(val x: Float, val y: Float, val text: String, val anchor: Float, val style: TextStyle) : DrawShape
}

/** 경로 조각(절대 좌표): M·L(점 하나)·Q(둘)·C(셋)·Z(없음). */
data class CurveCmd(val op: Char, val p: List<Offset>)

/** 도형 하나 + 색. [strokeWidth]는 dp(화면 폭에 줄이지 않음). [press]가 있으면 [label]로 누른다. */
data class DrawItem(
    val shape: DrawShape,
    val fill: Color? = null,
    val stroke: Color? = null,
    val strokeWidth: Float = 2f,
    val label: String? = null,
    /** 누르면 할 일의 번호([MoonletDrawing] onPress에 넘긴다). null이면 누르지 않는 도형. */
    val press: Int? = null,
)

/**
 * 좌표로 그리는 그림(디자인 시스템 '그림', SDUI `canvas`, 렌더러 39 — LEADER-1092·UX-317). 순서대로 겹쳐 그리고 밖은 자른다.
 * 누르는 도형([DrawItem.press])이 있으면 아래에 "누르기: 책상 · 소파" 줄을 둔다 — 작은 도형이 붙어 있어도 이름으로 정확히 누르게.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun MoonletDrawing(
    width: Float, height: Float, desc: String, items: List<DrawItem>, modifier: Modifier = Modifier, onPress: (Int) -> Unit = {},
) {
    val c = MoonletTheme.colors
    val measurer = rememberTextMeasurer(cacheSize = 64)
    val pressed by rememberUpdatedState(onPress)
    val density = LocalDensity.current.density
    val targets = remember(items) { items.filter { it.press != null } }
    var hand by remember(items) { mutableStateOf(false) }
    Column(modifier.figureWidth(), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
        Layout(
            modifier = Modifier.clipToBounds().testTag("drawing")
                .semantics { contentDescription = desc; role = Role.Image }
                .then(if (targets.isEmpty()) Modifier else Modifier
                    .pointerHoverIcon(if (hand) PointerIcon.Hand else PointerIcon.Default)
                    .figureTaps(
                        Triple(items, width, density),
                        onHover = { p, size -> hand = p != null && size.width > 0 && hitOf(targets, p, size.width / width, density) != null },
                        onTap = { p, size ->
                            val hit = if (size.width > 0) hitOf(targets, p, size.width / width, density) else null
                            hit?.press?.let { pressed(it) } != null
                        },
                    )),
            content = {
                Canvas(Modifier) {
                    val k = size.width / width
                    for (item in items) {
                        val s = item.shape
                        if (s is DrawShape.Words) {
                            val t = measurer.measure(s.text, s.style, softWrap = false, maxLines = 1)
                            drawText(t, item.fill ?: c.text, Offset(s.x * k - t.size.width * s.anchor, s.y * k - t.size.height / 2f))
                            continue
                        }
                        val path = pathOf(s, k)
                        item.fill?.let { drawPath(path, it) }
                        item.stroke?.let { drawPath(path, it, style = Stroke(item.strokeWidth.dp.toPx(), join = StrokeJoin.Round)) }
                    }
                }
                // 화면 읽기: 도형마다 버튼(누름은 위 그림이 받는다)
                for (t in targets) Box(Modifier.semantics {
                    role = Role.Button
                    contentDescription = t.label.orEmpty()
                    onClick { t.press?.let { pressed(it) }; true }
                })
            },
        ) { ms, cs ->
            val w = cs.maxWidth
            val k = w / width
            val h = (height * k).roundToInt().coerceAtLeast(0)
            val draw = ms[0].measure(Constraints.fixed(w, h))
            val min = 48.dp.toPx()
            val spots = targets.mapIndexed { i, t ->
                val b = grown(boundsOf(t.shape, k), min)
                val left = b.left.coerceIn(0f, w.toFloat()).toInt()
                val top = b.top.coerceIn(0f, h.toFloat()).toInt()
                val right = b.right.coerceIn(left.toFloat(), w.toFloat()).toInt().coerceAtLeast(left)
                val bottom = b.bottom.coerceIn(top.toFloat(), maxOf(top, h).toFloat()).toInt().coerceAtLeast(top)
                Triple(left, top, ms[i + 1].measure(Constraints.fixed(right - left, bottom - top)))
            }
            layout(w, h) {
                draw.place(0, 0)
                spots.forEach { (x, y, p) -> p.place(x, y) }
            }
        }
        if (targets.isNotEmpty()) FlowRow(
            // 화면 읽기는 위 도형 버튼이 맡는다(같은 이름을 두 번 읽지 않게)
            Modifier.testTag("drawing-names").clearAndSetSemantics { },
        ) {
            val style = MaterialTheme.typography.labelSmall
            Text("누르기:", Modifier.padding(end = 2.dp, top = Space.SM, bottom = Space.SM), style = style, color = c.textMuted)
            targets.forEachIndexed { i, t ->
                if (i > 0) Text("·", Modifier.padding(vertical = Space.SM), style = style, color = c.textMuted)
                Text(
                    t.label.orEmpty(),
                    Modifier.pointerHoverIcon(PointerIcon.Hand).clickable { t.press?.let { pressed(it) } }.padding(horizontal = Space.XS, vertical = Space.SM),
                    style = style, color = c.accent, maxLines = 1,
                )
            }
        }
    }
}

/** 도형 → 화면 좌표 경로([k] = 화면 폭 / 그림 가로). */
private fun pathOf(s: DrawShape, k: Float): Path = Path().apply {
    when (s) {
        is DrawShape.Line -> { moveTo(s.x1 * k, s.y1 * k); lineTo(s.x2 * k, s.y2 * k) }
        is DrawShape.Box -> {
            val r = (s.r * k).coerceIn(0f, minOf(s.w, s.h) * k / 2)
            addRoundRect(RoundRect(Rect(s.x * k, s.y * k, (s.x + s.w) * k, (s.y + s.h) * k), CornerRadius(r)))
        }
        is DrawShape.Circle -> addOval(Rect(Offset(s.cx * k, s.cy * k), s.r * k))
        is DrawShape.Arc -> {
            val box = Rect(Offset(s.cx * k, s.cy * k), s.r * k)
            when {
                s.sweep >= 360f -> addOval(box)
                s.pie -> { moveTo(box.center.x, box.center.y); arcTo(box, s.from - 90f, s.sweep, forceMoveTo = false); close() }
                else -> arcTo(box, s.from - 90f, s.sweep, forceMoveTo = true)
            }
        }
        is DrawShape.Poly -> {
            s.points.forEachIndexed { i, p -> if (i == 0) moveTo(p.x * k, p.y * k) else lineTo(p.x * k, p.y * k) }
            if (s.close) close()
        }
        is DrawShape.Curve -> for (c in s.cmds) {
            val p = c.p.map { it * k }
            when (c.op) {
                'M' -> moveTo(p[0].x, p[0].y)
                'L' -> lineTo(p[0].x, p[0].y)
                'Q' -> quadraticTo(p[0].x, p[0].y, p[1].x, p[1].y)
                'C' -> cubicTo(p[0].x, p[0].y, p[1].x, p[1].y, p[2].x, p[2].y)
                else -> close()
            }
        }
        is DrawShape.Words -> {}
    }
}

// ---- 누르기(그리기와 나눠 시험한다 — FigureMathTest) ----

/**
 * 누른 점([at], px)에 맞는 도형: ① 점을 품은 것 중 나중에 그린 것 ② 없으면 48dp로 넓힌 칸에 든 것 중 가운데가 가장 가까운 것(같으면 나중 것).
 * [targets]는 누르는 도형만이라, 위에 얹은 글·누르지 않는 도형은 막지 않는다.
 */
internal fun hitOf(targets: List<DrawItem>, at: Offset, k: Float, density: Float): DrawItem? {
    if (k <= 0f) return null
    targets.lastOrNull { contains(it.shape, at / k) }?.let { return it }
    var best: DrawItem? = null
    var near = Float.MAX_VALUE
    for (t in targets) {
        val b = grown(boundsOf(t.shape, k), 48f * density)
        if (!b.contains(at)) continue
        val d = (b.center - at).getDistance()
        if (d <= near) { near = d; best = t }
    }
    return best
}

private fun grown(b: Rect, min: Float): Rect {
    val w = maxOf(b.width, min)
    val h = maxOf(b.height, min)
    return Rect(b.center.x - w / 2, b.center.y - h / 2, b.center.x + w / 2, b.center.y + h / 2)
}

internal fun boundsOf(s: DrawShape, k: Float): Rect {
    val pts = outline(s).flatten()
    if (pts.isEmpty()) return Rect.Zero
    return Rect(pts.minOf { it.x } * k, pts.minOf { it.y } * k, pts.maxOf { it.x } * k, pts.maxOf { it.y } * k)
}

internal fun contains(s: DrawShape, p: Offset): Boolean = when (s) {
    is DrawShape.Box -> p.x in s.x..(s.x + s.w) && p.y in s.y..(s.y + s.h)
    is DrawShape.Circle -> hypot(p.x - s.cx, p.y - s.cy) <= s.r
    is DrawShape.Arc -> {
        val angle = (atan2(p.x - s.cx, s.cy - p.y) * 180f / PI.toFloat() + 720f) % 360f // 0 = 12시, 시계 방향
        hypot(p.x - s.cx, p.y - s.cy) <= s.r && ((angle - s.from) % 360f + 360f) % 360f <= s.sweep
    }
    is DrawShape.Poly, is DrawShape.Curve -> winding(outline(s), p) != 0
    is DrawShape.Line, is DrawShape.Words -> false
}

private const val CURVE_STEPS = 12

/** 도형의 둘레 점(묶음마다). */
private fun outline(s: DrawShape): List<List<Offset>> = when (s) {
    is DrawShape.Line -> listOf(listOf(Offset(s.x1, s.y1), Offset(s.x2, s.y2)))
    is DrawShape.Box -> listOf(listOf(Offset(s.x, s.y), Offset(s.x + s.w, s.y + s.h)))
    is DrawShape.Circle -> listOf(listOf(Offset(s.cx - s.r, s.cy - s.r), Offset(s.cx + s.r, s.cy + s.r)))
    is DrawShape.Arc -> listOf((0..24).map { i ->
        val a = (s.from + s.sweep * i / 24f) * PI.toFloat() / 180f
        Offset(s.cx + sin(a) * s.r, s.cy - cos(a) * s.r)
    } + if (s.pie) listOf(Offset(s.cx, s.cy)) else emptyList())
    is DrawShape.Poly -> listOf(s.points)
    is DrawShape.Curve -> buildList {
        var sub = mutableListOf<Offset>()
        var at = Offset.Zero
        for (c in s.cmds) {
            when (c.op) {
                'M' -> { if (sub.size > 1) add(sub); sub = mutableListOf(c.p[0]); at = c.p[0] }
                'L' -> { sub += c.p[0]; at = c.p[0] }
                'Q' -> { val a = at; for (i in 1..CURVE_STEPS) { val t = i / CURVE_STEPS.toFloat(); sub += a * ((1 - t) * (1 - t)) + c.p[0] * (2 * t * (1 - t)) + c.p[1] * (t * t) }; at = c.p[1] }
                'C' -> { val a = at; for (i in 1..CURVE_STEPS) { val t = i / CURVE_STEPS.toFloat(); val u = 1 - t
                    sub += a * (u * u * u) + c.p[0] * (3 * t * u * u) + c.p[1] * (3 * t * t * u) + c.p[2] * (t * t * t) }; at = c.p[2] }
                else -> sub.firstOrNull()?.let { first -> add(sub); sub = mutableListOf(first); at = first }
            }
        }
        if (sub.size > 1) add(sub)
    }
    is DrawShape.Words -> emptyList()
}

private fun winding(subs: List<List<Offset>>, p: Offset): Int {
    var n = 0
    for (sub in subs) for (i in sub.indices) {
        val a = sub[i]
        val b = sub[(i + 1) % sub.size]
        if (abs(a.y - b.y) < 1e-6f) continue
        val side = (b.x - a.x) * (p.y - a.y) - (p.x - a.x) * (b.y - a.y)
        if (a.y <= p.y && b.y > p.y && side > 0) n++
        else if (a.y > p.y && b.y <= p.y && side < 0) n--
    }
    return n
}
