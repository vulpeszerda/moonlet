package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.LocalMoonletColors
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.floatOrNull
import kotlinx.serialization.json.intOrNull

// ---- JSON 읽기: 형식이 틀린 값은 없는 것으로 본다(서버 실수로 앱이 죽지 않게). ----

internal val JsonObject.type: String get() = str("type").orEmpty()

internal fun JsonObject.str(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

internal fun JsonObject.float(key: String): Float? = (this[key] as? JsonPrimitive)?.floatOrNull

internal fun JsonObject.int(key: String): Int? = (this[key] as? JsonPrimitive)?.intOrNull

internal fun JsonObject.bool(key: String): Boolean? = (this[key] as? JsonPrimitive)?.booleanOrNull

internal fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject

internal fun JsonObject.objects(key: String): List<JsonObject> = (this[key] as? JsonArray)?.filterIsInstance<JsonObject>().orEmpty()

/** 명령 하나 또는 명령 배열. */
internal fun JsonObject.commands(key: String): List<JsonObject> = when (val value = this[key]) {
    is JsonObject -> listOf(value)
    is JsonArray -> value.filterIsInstance<JsonObject>()
    else -> emptyList()
}

internal val JsonElement.text: String? get() = (this as? JsonPrimitive)?.contentOrNull

internal val JsonElement.flag: Boolean get() = (this as? JsonPrimitive)?.booleanOrNull ?: false

// ---- 색 · 글자 ----

/** 색: Moonlet 토큰 이름(docs/design-system.md)을 먼저 찾고, 없으면 Material 이름. "#hex"도 읽지만 Moonlet 화면은 쓰지 않는다. */
@Composable
internal fun uiColor(value: String?): Color? {
    value ?: return null
    if (value.startsWith("#")) return parseHex(value)
    return LocalMoonletColors.current.token(value) ?: MaterialTheme.colorScheme.token(value)
}

private fun parseHex(value: String): Color? {
    val hex = value.removePrefix("#")
    val argb = when (hex.length) {
        6 -> hex.toLongOrNull(16)?.or(0xFF000000)
        8 -> hex.toLongOrNull(16)
        else -> null
    } ?: return null
    return Color(argb.toInt())
}

private fun ColorScheme.token(name: String): Color? = when (name) {
    "primary" -> primary
    "on_primary" -> onPrimary
    "primary_container" -> primaryContainer
    "on_primary_container" -> onPrimaryContainer
    "secondary" -> secondary
    "on_secondary" -> onSecondary
    "secondary_container" -> secondaryContainer
    "on_secondary_container" -> onSecondaryContainer
    "tertiary" -> tertiary
    "on_tertiary" -> onTertiary
    "tertiary_container" -> tertiaryContainer
    "on_tertiary_container" -> onTertiaryContainer
    "error" -> error
    "on_error" -> onError
    "error_container" -> errorContainer
    "on_error_container" -> onErrorContainer
    "background" -> background
    "on_background" -> onBackground
    "surface" -> surface
    "on_surface" -> onSurface
    "surface_variant" -> surfaceVariant
    "on_surface_variant" -> onSurfaceVariant
    "surface_container_lowest" -> surfaceContainerLowest
    "surface_container_low" -> surfaceContainerLow
    "surface_container" -> surfaceContainer
    "surface_container_high" -> surfaceContainerHigh
    "surface_container_highest" -> surfaceContainerHighest
    "outline" -> outline
    "outline_variant" -> outlineVariant
    "transparent" -> Color.Transparent
    else -> null
}

/** "title" → title_medium처럼 크기를 빼면 medium. */
@Composable
internal fun uiTextStyle(name: String?): TextStyle {
    val t = MaterialTheme.typography
    return t.style(name ?: "body_medium") ?: t.bodyMedium
}

private fun Typography.style(name: String): TextStyle? = when (if ('_' in name) name else "${name}_medium") {
    "display_large" -> displayLarge
    "display_medium" -> displayMedium
    "display_small" -> displaySmall
    "headline_large" -> headlineLarge
    "headline_medium" -> headlineMedium
    "headline_small" -> headlineSmall
    "title_large" -> titleLarge
    "title_medium" -> titleMedium
    "title_small" -> titleSmall
    "body_large" -> bodyLarge
    "body_medium" -> bodyMedium
    "body_small" -> bodySmall
    "label_large" -> labelLarge
    "label_medium" -> labelMedium
    "label_small" -> labelSmall
    else -> null
}

internal fun fontWeight(name: String?): FontWeight? = when (name) {
    "normal" -> FontWeight.Normal
    "medium" -> FontWeight.Medium
    "semibold" -> FontWeight.SemiBold
    "bold" -> FontWeight.Bold
    else -> null
}

internal fun textAlign(name: String?): TextAlign? = when (name) {
    "start" -> TextAlign.Start
    "center" -> TextAlign.Center
    "end" -> TextAlign.End
    else -> null
}

internal fun textDecoration(name: String?): TextDecoration? = when (name) {
    "line_through" -> TextDecoration.LineThrough
    "underline" -> TextDecoration.Underline
    else -> null
}

// ---- 배치 ----

internal fun horizontalAlignment(name: String?): Alignment.Horizontal = when (name) {
    "center" -> Alignment.CenterHorizontally
    "end" -> Alignment.End
    else -> Alignment.Start
}

internal fun verticalAlignment(name: String?): Alignment.Vertical = when (name) {
    "center" -> Alignment.CenterVertically
    "bottom" -> Alignment.Bottom
    else -> Alignment.Top
}

internal fun boxAlignment(name: String?): Alignment = when (name) {
    "top_center" -> Alignment.TopCenter
    "top_end" -> Alignment.TopEnd
    "center_start" -> Alignment.CenterStart
    "center" -> Alignment.Center
    "center_end" -> Alignment.CenterEnd
    "bottom_start" -> Alignment.BottomStart
    "bottom_center" -> Alignment.BottomCenter
    "bottom_end" -> Alignment.BottomEnd
    else -> Alignment.TopStart
}

internal fun horizontalArrangement(name: String?, spacing: Float?): Arrangement.Horizontal = when (name) {
    "center" -> Arrangement.spacedBy((spacing ?: 0f).dp, Alignment.CenterHorizontally)
    "end" -> Arrangement.spacedBy((spacing ?: 0f).dp, Alignment.End)
    "space_between" -> Arrangement.SpaceBetween
    "space_around" -> Arrangement.SpaceAround
    else -> Arrangement.spacedBy((spacing ?: 0f).dp)
}

internal fun verticalArrangement(name: String?, spacing: Float?): Arrangement.Vertical = when (name) {
    "center" -> Arrangement.spacedBy((spacing ?: 0f).dp, Alignment.CenterVertically)
    "bottom" -> Arrangement.spacedBy((spacing ?: 0f).dp, Alignment.Bottom)
    "space_between" -> Arrangement.SpaceBetween
    else -> Arrangement.spacedBy((spacing ?: 0f).dp)
}

// ---- 크기 토큰: 이름("sm") 또는 숫자(dp, 옛 서버 화면) ----

private fun JsonElement?.dpOf(named: (String) -> Dp?): Dp? {
    val p = this as? JsonPrimitive ?: return null
    return if (p.isString) named(p.content) else p.floatOrNull?.dp
}

/** 간격(spacing·spacer size): Space 이름 또는 dp. */
internal fun JsonObject.space(key: String): Float? = this[key].dpOf(Space::named)?.value

/** 아이콘 크기: IconSize 이름 또는 dp. */
internal fun JsonObject.iconSize(key: String = "size"): Dp? = this[key].dpOf(IconSize::named)

/** 모서리: Radius 이름("full"은 동그라미) 또는 dp. 없으면 null. */
internal fun JsonObject.radiusShape(): Shape? {
    val p = this["radius"] as? JsonPrimitive ?: return null
    if (p.isString && p.content == "full") return RoundedCornerShape(percent = 50)
    return p.dpOf(Radius::named)?.let { RoundedCornerShape(it) }
}

/** padding: 간격 이름·숫자 하나, [세로, 가로], [위, 오른쪽, 아래, 왼쪽](CSS 순서). */
internal fun JsonObject.paddingValues(key: String = "padding"): PaddingValues? {
    val value = this[key] ?: return null
    if (value is JsonPrimitive) return value.dpOf(Space::named)?.let { PaddingValues(it) }
    val sizes = (value as? JsonArray)?.map { it.dpOf(Space::named) ?: return null } ?: return null
    return when (sizes.size) {
        2 -> PaddingValues(horizontal = sizes[1], vertical = sizes[0])
        4 -> PaddingValues(start = sizes[3], top = sizes[0], end = sizes[1], bottom = sizes[2])
        else -> null
    }
}

/**
 * 모든 노드에 공통인 속성(width/height/aspect, bg/radius/border, click, padding)을 Modifier로.
 * 순서: 크기 → 모양·배경 → 클릭 → 안쪽 여백(CSS처럼 배경 안쪽에 여백).
 */
@Composable
internal fun Modifier.common(
    node: JsonObject,
    scope: RenderScope,
    fillWidthByDefault: Boolean = false,
    includePadding: Boolean = true,
    includeClick: Boolean = true,
): Modifier {
    var m = this
    when (val w = node["width"]) {
        is JsonPrimitive -> m = if (w.isString && w.content == "fill") m.fillMaxWidth() else w.floatOrNull?.let { m.width(it.dp) } ?: m
        null -> if (fillWidthByDefault) m = m.fillMaxWidth()
        else -> {}
    }
    when (val h = node["height"]) {
        is JsonPrimitive -> m = if (h.isString && h.content == "fill") m.fillMaxHeight() else h.floatOrNull?.let { m.height(it.dp) } ?: m
        else -> {}
    }
    node.float("aspect")?.takeIf { it > 0f }?.let { m = m.aspectRatio(it) }

    val rounded = node.radiusShape()
    val shape = rounded ?: RectangleShape
    if (rounded != null) m = m.clip(shape)
    uiColor(node.str("bg"))?.let { m = m.background(it, shape) }
    uiColor(node.str("border"))?.let { m = m.border(1.dp, it, shape) }

    val click = node.commands("click")
    val longClick = node.commands("long_click")  // 렌더러 7: 길게 누르면 할 명령(moonlet #166)
    // 누른 자리에 로딩을 그리고 따닥 누름을 막는다(LEADER-502, [Press]).
    if (includeClick && (click.isNotEmpty() || longClick.isNotEmpty())) m = m.composed {
        val press = rememberPress(scope)
        val clicked = if (longClick.isNotEmpty()) {
            combinedClickable(onLongClick = { press.click(longClick) }, onClick = { press.click(click) })
        } else clickable { press.click(click) }
        clicked.pressing(press.busy)
    }

    // 렌더러 33: 1초 넘게 보이면 화면 스택에 알린다(브리핑 지나침). 모으는 곳이 없으면(시험·시트) 건너뛴다
    node.str("seen")?.let { id -> scope.onSeen?.let { report -> m = m.seenFor(id, report) } }

    if (includePadding) node.paddingValues()?.let { m = m.padding(it) }
    return m
}

/** 서버가 보낸 SVG 경로 → 아이콘. 경로가 깨져 있으면 null. */
@Composable
internal fun rememberPathIcon(path: String?): ImageVector? = remember(path) {
    path ?: return@remember null
    runCatching {
        ImageVector.Builder("sdui", 24.dp, 24.dp, 24f, 24f)
            .addPath(pathData = addPathNodes(path), fill = SolidColor(Color.Black))
            .build()
    }.getOrNull()
}
