package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.ProgressIndicatorDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.ui.common.Badge
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 노드를 그리는 데 필요한 화면 상태: 입력 값(폼)과 명령 실행기. */
internal class RenderScope(
    val baseUrl: String,
    val form: SnapshotStateMap<String, JsonElement>,
    val onCommands: (List<JsonObject>) -> Unit,
    val onEdit: (id: String, value: JsonElement) -> Unit,
)

/**
 * 서버 노드 하나를 Compose로 그린다. 모르는 타입은 fallback 노드를 대신 그리거나 건너뛴다
 * (서버가 새 타입을 먼저 쓰더라도 구버전 앱이 깨지지 않게).
 */
@Composable
internal fun UiNode(node: JsonObject, scope: RenderScope, modifier: Modifier = Modifier) {
    when (node.type) {
        "column" -> UiColumn(node, scope, modifier)
        "row" -> UiRow(node, scope, modifier)
        "box" -> Box(modifier.common(node, scope.onCommands), contentAlignment = boxAlignment(node.str("align"))) {
            node.objects("children").forEach { UiNode(it, scope) }
        }
        "card" -> UiCard(node, scope, modifier)
        "text" -> UiText(node, scope, modifier)
        "icon" -> rememberPathIcon(node.str("path"))?.let {
            Icon(
                it,
                contentDescription = node.str("description"),
                modifier = modifier.common(node, scope.onCommands).size((node.float("size") ?: 24f).dp),
                tint = uiColor(node.str("color")) ?: LocalContentColor.current,
            )
        }
        "image" -> UiImage(node, scope, modifier)
        "button" -> UiButton(node, scope, modifier)
        "icon_button" -> IconButton(onClick = { scope.onCommands(node.commands("action")) }, modifier = modifier.common(node, scope.onCommands)) {
            rememberPathIcon(node.str("path"))?.let {
                Icon(it, contentDescription = node.str("description"), tint = uiColor(node.str("color")) ?: LocalContentColor.current)
            }
        }
        "text_field" -> UiTextField(node, scope, modifier)
        "switch", "checkbox" -> UiToggle(node, scope, modifier)
        "chips" -> UiChips(node, scope, modifier)
        "image_picker" -> UiImagePicker(node, scope, modifier)
        "list_item" -> UiListItem(node, scope, modifier)
        "divider" -> HorizontalDivider(modifier.common(node, scope.onCommands), color = uiColor(node.str("color")) ?: MaterialTheme.colorScheme.outlineVariant)
        "spacer" -> Spacer(modifier.size((node.float("size") ?: 8f).dp))
        "progress" -> UiProgress(node, scope, modifier)
        "badge" -> Box(modifier.common(node, scope.onCommands)) {
            Badge(node.str("text").orEmpty(), uiColor(node.str("color")) ?: MaterialTheme.colorScheme.secondaryContainer)
        }
        else -> node.obj("fallback")?.let { UiNode(it, scope, modifier) }
    }
}

@Composable
private fun ColumnScope.Child(child: JsonObject, scope: RenderScope) {
    UiNode(child, scope, child.float("weight")?.takeIf { it > 0f }?.let { Modifier.weight(it) } ?: Modifier)
}

@Composable
private fun RowScope.Child(child: JsonObject, scope: RenderScope) {
    UiNode(child, scope, child.float("weight")?.takeIf { it > 0f }?.let { Modifier.weight(it) } ?: Modifier)
}

@Composable
private fun UiColumn(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    Column(
        modifier.common(node, scope.onCommands),
        verticalArrangement = verticalArrangement(node.str("arrange"), node.float("spacing")),
        horizontalAlignment = horizontalAlignment(node.str("align")),
    ) {
        node.objects("children").forEach { Child(it, scope) }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun UiRow(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val spacing = node.float("spacing")
    val arrangement = horizontalArrangement(node.str("arrange"), spacing)
    if (node.bool("wrap") == true) {
        FlowRow(
            modifier.common(node, scope.onCommands),
            horizontalArrangement = arrangement,
            verticalArrangement = verticalArrangement(null, spacing),
        ) {
            node.objects("children").forEach { Child(it, scope) }
        }
    } else {
        Row(modifier.common(node, scope.onCommands), horizontalArrangement = arrangement, verticalAlignment = verticalAlignment(node.str("align"))) {
            node.objects("children").forEach { Child(it, scope) }
        }
    }
}

@Composable
private fun UiCard(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    // 카드의 padding은 바깥 여백이 아니라 안쪽 여백(기본 16)이고, click은 카드 자체의 onClick으로 건다.
    val m = modifier.common(node, scope.onCommands, fillWidthByDefault = true, includePadding = false, includeClick = false)
    val click = node.commands("click")
    val onClick: (() -> Unit)? = if (click.isEmpty()) null else ({ scope.onCommands(click) })
    val content: @Composable ColumnScope.() -> Unit = {
        Column(
            Modifier.padding(node.paddingValues() ?: PaddingValues(16.dp)),
            verticalArrangement = verticalArrangement(null, node.float("spacing") ?: 8f),
        ) {
            node.objects("children").forEach { Child(it, scope) }
        }
    }
    val color = uiColor(node.str("color"))
    when (node.str("variant")) {
        "elevated" -> {
            val colors = color?.let { CardDefaults.elevatedCardColors(containerColor = it) } ?: CardDefaults.elevatedCardColors()
            if (onClick != null) ElevatedCard(onClick, m, colors = colors, content = content) else ElevatedCard(m, colors = colors, content = content)
        }
        "outlined" -> {
            val colors = color?.let { CardDefaults.outlinedCardColors(containerColor = it) } ?: CardDefaults.outlinedCardColors()
            if (onClick != null) OutlinedCard(onClick, m, colors = colors, content = content) else OutlinedCard(m, colors = colors, content = content)
        }
        else -> {
            val colors = color?.let { CardDefaults.cardColors(containerColor = it) } ?: CardDefaults.cardColors()
            if (onClick != null) Card(onClick, m, colors = colors, content = content) else Card(m, colors = colors, content = content)
        }
    }
}

@Composable
private fun UiText(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    Text(
        node.str("text").orEmpty(),
        modifier.common(node, scope.onCommands),
        color = uiColor(node.str("color")) ?: Color.Unspecified,
        style = uiTextStyle(node.str("style")),
        fontWeight = fontWeight(node.str("font_weight")),
        textAlign = textAlign(node.str("align")) ?: TextAlign.Unspecified,
        textDecoration = textDecoration(node.str("decoration")),
        maxLines = node.int("max_lines") ?: Int.MAX_VALUE,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun UiImage(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val shape = when (node.str("shape")) {
        "circle" -> CircleShape
        "rounded" -> RoundedCornerShape(12.dp)
        else -> null
    }
    var m = modifier.common(node, scope.onCommands)
    if (shape != null) m = m.clip(shape)
    AsyncImage(
        model = node.str("url")?.let { resolveUrl(scope.baseUrl, it) },
        contentDescription = node.str("description"),
        modifier = m,
        contentScale = if (node.str("scale") == "fit") ContentScale.Fit else ContentScale.Crop,
    )
}

@Composable
private fun UiButton(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val onClick = { scope.onCommands(node.commands("action")) }
    val enabled = node.bool("enabled") ?: true
    val m = modifier.common(node, scope.onCommands)
    val icon = rememberPathIcon(node.str("icon"))
    val content: @Composable RowScope.() -> Unit = {
        if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
        }
        Text(node.str("label").orEmpty())
    }
    when (node.str("variant")) {
        "tonal" -> FilledTonalButton(onClick, m, enabled, content = content)
        "outlined" -> OutlinedButton(onClick, m, enabled, content = content)
        "text" -> TextButton(onClick, m, enabled, content = content)
        "danger" -> Button(
            onClick, m, enabled,
            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error, contentColor = MaterialTheme.colorScheme.onError),
            content = content,
        )
        else -> Button(onClick, m, enabled, content = content)
    }
}

@Composable
private fun UiTextField(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val id = node.str("id") ?: return
    val multiline = node.bool("multiline") == true
    val submit = node.commands("submit")
    val keyboard = node.str("keyboard")
    OutlinedTextField(
        value = scope.form[id]?.text ?: node.str("value").orEmpty(),
        onValueChange = { scope.onEdit(id, JsonPrimitive(it)) },
        modifier = modifier.common(node, scope.onCommands, fillWidthByDefault = true),
        label = node.str("label")?.let { { Text(it) } },
        placeholder = node.str("placeholder")?.let { { Text(it) } },
        singleLine = !multiline,
        minLines = if (multiline) 3 else 1,
        visualTransformation = if (keyboard == "password") PasswordVisualTransformation() else VisualTransformation.None,
        keyboardOptions = KeyboardOptions(
            keyboardType = when (keyboard) {
                "number" -> KeyboardType.Number
                "email" -> KeyboardType.Email
                "password" -> KeyboardType.Password
                "phone" -> KeyboardType.Phone
                else -> KeyboardType.Text
            },
            imeAction = if (submit.isNotEmpty() && !multiline) ImeAction.Done else ImeAction.Default,
        ),
        keyboardActions = KeyboardActions(onDone = { if (submit.isNotEmpty()) scope.onCommands(submit) }),
    )
}

@Composable
private fun UiToggle(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val id = node.str("id") ?: return
    val checked = scope.form[id]?.flag ?: node.bool("value") ?: false
    val onChange: (Boolean) -> Unit = {
        scope.onEdit(id, JsonPrimitive(it))
        scope.onCommands(node.commands("action"))
    }
    val label = node.str("label")
    val isSwitch = node.type == "switch"
    if (label == null) {
        if (isSwitch) Switch(checked, onChange, modifier.common(node, scope.onCommands))
        else Checkbox(checked, onChange, modifier.common(node, scope.onCommands))
        return
    }
    Row(
        modifier.clickable { onChange(!checked) }.common(node, scope.onCommands, fillWidthByDefault = isSwitch),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (isSwitch) {
            Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
            Switch(checked, onChange)
        } else {
            Checkbox(checked, onChange)
            Text(label, style = MaterialTheme.typography.bodyLarge)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun UiChips(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val id = node.str("id") ?: return
    val multi = node.bool("multi") == true
    val current = scope.form[id] ?: node["value"]
    val selected: Set<String> = when (current) {
        is JsonArray -> current.mapNotNull { it.text }.toSet()
        null -> emptySet()
        else -> setOfNotNull(current.text)
    }
    FlowRow(modifier.common(node, scope.onCommands), horizontalArrangement = horizontalArrangement(null, node.float("spacing") ?: 8f)) {
        node.objects("options").forEach { option ->
            val value = option.str("value") ?: return@forEach
            val isSelected = value in selected
            FilterChip(
                selected = isSelected,
                onClick = {
                    val next: JsonElement = if (multi) {
                        JsonArray((if (isSelected) selected - value else selected + value).map(::JsonPrimitive))
                    } else {
                        JsonPrimitive(value)
                    }
                    scope.onEdit(id, next)
                    scope.onCommands(node.commands("action"))
                },
                label = { Text(option.str("label") ?: value) },
            )
        }
    }
}

@Composable
private fun UiListItem(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val action = node.commands("action")
    val m = if (action.isEmpty()) modifier else modifier.clickable { scope.onCommands(action) }
    ListItem(
        headlineContent = {
            Text(
                node.str("headline").orEmpty(),
                color = uiColor(node.str("color")) ?: Color.Unspecified,
                textDecoration = textDecoration(node.str("decoration")),
            )
        },
        modifier = m.common(node, scope.onCommands, fillWidthByDefault = true),
        overlineContent = node.str("overline")?.let { { Text(it) } },
        supportingContent = node.str("supporting")?.let { { Text(it, maxLines = 2, overflow = TextOverflow.Ellipsis) } },
        leadingContent = node.obj("leading")?.let { { UiNode(it, scope) } },
        trailingContent = node.obj("trailing")?.let { { UiNode(it, scope) } },
        colors = ListItemDefaults.colors(containerColor = Color.Transparent),
    )
}

@Composable
private fun UiProgress(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val value = node.float("value")?.coerceIn(0f, 1f)
    if (node.str("variant") == "circular") {
        val m = modifier.common(node, scope.onCommands)
        val color = uiColor(node.str("color")) ?: ProgressIndicatorDefaults.circularColor
        if (value != null) CircularProgressIndicator(progress = { value }, modifier = m, color = color)
        else CircularProgressIndicator(m, color = color)
    } else {
        val m = modifier.common(node, scope.onCommands, fillWidthByDefault = true)
        val color = uiColor(node.str("color")) ?: ProgressIndicatorDefaults.linearColor
        if (value != null) LinearProgressIndicator(progress = { value }, modifier = m, color = color)
        else LinearProgressIndicator(m, color = color)
    }
}
