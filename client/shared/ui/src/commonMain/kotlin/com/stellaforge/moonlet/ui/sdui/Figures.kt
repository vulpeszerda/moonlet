package com.stellaforge.moonlet.ui.sdui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import com.stellaforge.moonlet.ui.components.ChartData
import com.stellaforge.moonlet.ui.components.ChartKind
import com.stellaforge.moonlet.ui.components.ChartSeries
import com.stellaforge.moonlet.ui.components.CurveCmd
import com.stellaforge.moonlet.ui.components.DrawItem
import com.stellaforge.moonlet.ui.components.DrawShape
import com.stellaforge.moonlet.ui.components.MoonletChart
import com.stellaforge.moonlet.ui.components.MoonletDrawing
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlin.math.abs

/*
 * SDUI 노드 chart·canvas(렌더러 39 — LEADER-1092·UX-317). 서버 ui/figure.py가 검사해 보내지만 앱은 믿지 않고 한도를 다시 자른다:
 * 틀린 값은 빈 값, 틀린 도형은 그 도형만 뺀다. 그릴 수 없으면 fallback(대체 글).
 */

private const val MAX_SERIES = 6
private const val MAX_SLICES = 6
private const val MAX_VALUE = 1e12
private const val MAX_DRAW = 150
private const val MAX_PIECES = 600
private const val MAX_TEXTS = 40
private const val MAX_CLICKS = 12
private const val MAX_POLY = 100
private const val REST = "기타"
private val CHART_COLORS = (1..6).map { "chart_$it" }
// info(렌더러 41): 주식 내림 선 파랑(UP-346 (가)). 서버는 화면 차트에만 싣고, 대화 블록 차트·canvas에는 보내지 않는다
private val SERIES_COLORS = CHART_COLORS.toSet() + setOf("success", "warning", "danger", "info")
private val DRAW_COLORS = CHART_COLORS.toSet() + setOf("success", "warning", "danger") + setOf("text", "text_muted", "line", "line_strong", "track", "paper")
private val DRAW_STYLES = setOf("label_small", "label_medium", "label_large", "body_small", "body_medium", "body_large", "title_small", "title_medium")
private val FACES = setOf("bg", "surface", "surface_raised")

private fun face(node: JsonObject, c: MoonletColors): Color = node.str("face")?.takeIf { it in FACES }?.let { c.token(it) } ?: c.surface

private fun altOf(node: JsonObject): String = node.obj("fallback")?.str("text") ?: node.str("title") ?: "차트"

private fun JsonElement?.number(limit: Double = MAX_VALUE): Double? =
    (this as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.takeIf { it.isFinite() && abs(it) <= limit }

/** 누르는 도형이 있는 그림 — 글 고르기에서 뺀다([UiNode]). */
internal val JsonObject.pressableFigure: Boolean get() = type == "canvas" && objects("draw").any { it.commands("click").isNotEmpty() }

@Composable
internal fun UiChart(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val c = MoonletTheme.colors
    val data = remember(node, c) { chartData(node, c) }
    if (data == null) {
        node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        return
    }
    MoonletChart(data, face(node, c), altOf(node), modifier.common(node, scope))
}

internal fun chartData(node: JsonObject, c: MoonletColors): ChartData? {
    val kind = ChartKind.of(node.str("kind")) ?: return null
    val rows = (node["series"] as? JsonArray)?.filterIsInstance<JsonObject>()?.take(if (kind.round) 1 else MAX_SERIES) ?: return null
    var labels = (node["labels"] as? JsonArray)?.map { it.text.orEmpty() } ?: return null
    val stacked = kind == ChartKind.BAR && node.bool("stacked") == true
    val positive = kind.round || stacked
    val all = labels.size
    var values = rows.map { r ->
        val raw = r["values"] as? JsonArray
        List(all) { i -> raw?.getOrNull(i).number()?.takeIf { !positive || it >= 0 } }
    }
    if (kind.round) {
        val keep = values.firstOrNull()?.let { v -> slices(labels, v) } ?: (emptyList<String>() to emptyList())
        labels = keep.first
        values = listOf(keep.second)
        return ChartData(kind, labels, listOf(ChartSeries(null, colorOf(null, 0, c), keep.second)), title = titleOf(node), unit = node.str("unit")?.take(4),
            sliceColors = CHART_COLORS.mapNotNull { c.token(it) })
    }
    val max = if (kind.lines) 60 else 12
    labels = labels.takeLast(max)
    return ChartData(
        kind, labels,
        rows.mapIndexed { i, r -> ChartSeries(r.str("name")?.take(40), colorOf(r.str("color"), i, c), values[i].takeLast(max)) },
        stacked, titleOf(node), node.str("unit")?.take(4),
    )
}

private fun titleOf(node: JsonObject): String? = node.str("title")?.take(60)?.takeIf { it.isNotBlank() }

private fun colorOf(name: String?, index: Int, c: MoonletColors): Color =
    c.token(name?.takeIf { it in SERIES_COLORS } ?: CHART_COLORS[index % CHART_COLORS.size]) ?: c.text

/** 원·도넛 조각: 빈 값은 빼고 여섯을 넘으면 큰 값 다섯 + '기타'. */
private fun slices(labels: List<String>, values: List<Double?>): Pair<List<String>, List<Double?>> {
    val pairs = labels.zip(values).mapNotNull { (n, v) -> v?.let { n to it } }
    if (pairs.size <= MAX_SLICES) return pairs.map { it.first } to pairs.map { it.second }
    val keep = pairs.indices.sortedByDescending { pairs[it].second }.take(MAX_SLICES - 1).toSet()
    val rest = pairs.indices.filterNot { it in keep }.sumOf { pairs[it].second }
    val kept = pairs.filterIndexed { i, _ -> i in keep } + (REST to rest)
    return kept.map { it.first } to kept.map { it.second }
}

@Composable
internal fun UiCanvas(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val press = rememberPress(scope)
    val drawing = remember(node, c, type) { drawingData(node, c, type) }
    if (drawing == null || drawing.items.isEmpty()) {
        node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        return
    }
    MoonletDrawing(drawing.width, drawing.height, drawing.desc, drawing.items, modifier.common(node, scope).pressing(press.busy)) { i ->
        press.click(drawing.commands[i])
    }
}

internal class DrawingData(val width: Float, val height: Float, val desc: String, val items: List<DrawItem>, val commands: List<List<JsonObject>>)

internal fun drawingData(node: JsonObject, c: MoonletColors, type: Typography): DrawingData? {
    val size = (node["size"] as? JsonArray)?.map { it.number(1000.0)?.toFloat() } ?: return null
    if (size.size != 2 || size.any { it == null || it < 1f }) return null
    val (w, h) = size.map { it!! }
    if (w / h !in 0.19f..5.01f) return null
    val paper = face(node, c)
    val limit = 10.0 * maxOf(w, h)
    val items = mutableListOf<DrawItem>()
    val commands = mutableListOf<List<JsonObject>>()
    var texts = 0
    var pieces = 0
    fun color(name: String?): Color? = if (name == "paper") paper else name?.takeIf { it in DRAW_COLORS }?.let { c.token(it) }
    for (o in node.objects("draw").take(MAX_DRAW)) {
        val shape = shapeOf(o, limit, c, type) ?: continue
        if (shape is DrawShape.Words) {
            if (++texts > MAX_TEXTS) continue
            items += DrawItem(shape, fill = color(o.str("color")) ?: c.text)
            continue
        }
        if (shape is DrawShape.Curve) {
            if (pieces + shape.cmds.size > MAX_PIECES) continue
            pieces += shape.cmds.size
        }
        val line = shape is DrawShape.Line
        var fill = if (line) null else color(o.str("fill"))
        var stroke = color(o.str("stroke"))
        if (fill == null && stroke == null) stroke = c.text
        o["alpha"].number()?.toFloat()?.coerceIn(0f, 1f)?.let { a -> if (fill != null) fill = fill.copy(alpha = a) else stroke = stroke?.copy(alpha = a) }
        val click = if (line) emptyList() else o.commands("click")
        val label = o.str("label")?.take(12)?.takeIf { it.isNotBlank() }
        val press = if (click.isNotEmpty() && label != null && commands.size < MAX_CLICKS) commands.size else null
        if (press != null) commands += click
        items += DrawItem(shape, fill, stroke, (o["width"].number() ?: 2.0).toFloat().coerceIn(1f, 12f), label, press)
    }
    return DrawingData(w, h, node.str("desc")?.take(200) ?: "그림", items, commands)
}

private fun shapeOf(o: JsonObject, limit: Double, c: MoonletColors, type: Typography): DrawShape? {
    fun n(key: String): Float? = o[key].number(limit)?.toFloat()
    return when (o.str("op")) {
        "line" -> DrawShape.Line(n("x1") ?: return null, n("y1") ?: return null, n("x2") ?: return null, n("y2") ?: return null)
        "rect" -> DrawShape.Box(n("x") ?: return null, n("y") ?: return null, n("w")?.takeIf { it > 0 } ?: return null, n("h")?.takeIf { it > 0 } ?: return null,
            (n("r") ?: 0f).coerceAtLeast(0f))
        "circle" -> DrawShape.Circle(n("cx") ?: return null, n("cy") ?: return null, n("r")?.takeIf { it > 0 } ?: return null)
        "arc" -> {
            val from = o["from"].number(3600.0)?.toFloat() ?: return null
            val to = o["to"].number(3600.0)?.toFloat() ?: return null
            val turn = to - from
            // 늘 시계 방향: 350 → 10은 20도. 한 바퀴를 넘으면 한 바퀴
            val sweep = if (turn >= 360f) 360f else (turn % 360f + 360f) % 360f
            if (sweep <= 0f) return null
            DrawShape.Arc(n("cx") ?: return null, n("cy") ?: return null, n("r")?.takeIf { it > 0 } ?: return null, from % 360f, sweep, o.bool("pie") == true)
        }
        "poly" -> {
            val pts = points((o["points"] as? JsonArray)?.take(MAX_POLY) ?: return null, limit) ?: return null
            if (pts.size < 2) null else DrawShape.Poly(pts, o.bool("close") == true)
        }
        "path" -> DrawShape.Curve(curve(o["cmds"] as? JsonArray ?: return null, limit) ?: return null)
        "text" -> {
            val text = o.str("text")?.take(40)?.takeIf { it.isNotBlank() } ?: return null
            val style = type.named(o.str("style")?.takeIf { it in DRAW_STYLES } ?: "label_small")
            DrawShape.Words(n("x") ?: return null, n("y") ?: return null, text, when (o.str("anchor")) { "center" -> 0.5f; "end" -> 1f; else -> 0f }, style)
        }
        else -> null
    }
}

private fun Typography.named(name: String) = when (name) {
    "label_medium" -> labelMedium
    "label_large" -> labelLarge
    "body_small" -> bodySmall
    "body_medium" -> bodyMedium
    "body_large" -> bodyLarge
    "title_small" -> titleSmall
    "title_medium" -> titleMedium
    else -> labelSmall
}

private fun points(raw: List<JsonElement>, limit: Double): List<Offset>? = raw.map { p ->
    val xy = p as? JsonArray ?: return null
    if (xy.size != 2) return null
    Offset(xy[0].number(limit)?.toFloat() ?: return null, xy[1].number(limit)?.toFloat() ?: return null)
}

/** cmds [["M",x,y],["C",…],["Z"]] → 경로 조각. 하나라도 틀리면 null(그 도형을 뺀다). */
private fun curve(raw: JsonArray, limit: Double): List<CurveCmd>? {
    if (raw.size !in 2..MAX_PIECES) return null
    return raw.mapIndexed { i, e ->
        val cmd = e as? JsonArray ?: return null
        val op = (cmd.firstOrNull() as? JsonPrimitive)?.contentOrNull ?: return null
        val count = when (op) { "M", "L" -> 1; "Q" -> 2; "C" -> 3; "Z" -> 0; else -> return null }
        if (cmd.size != 1 + count * 2 || (i == 0 && op != "M")) return null
        CurveCmd(op[0], List(count) { k ->
            Offset(cmd[1 + k * 2].number(limit)?.toFloat() ?: return null, cmd[2 + k * 2].number(limit)?.toFloat() ?: return null)
        })
    }
}
