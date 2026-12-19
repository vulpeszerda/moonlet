package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.Placeable
import androidx.compose.ui.unit.Constraints
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.DisableSelection
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.FilledTonalButton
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
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.isSpecified
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.em
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.chat.TextLink
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.ui.components.Avatar
import com.stellaforge.moonlet.ui.components.AvatarSize
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CountBadge
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.RoundCheck
import com.stellaforge.moonlet.ui.components.SectionHeader
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.KeyedRows
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.LIST_HEADLINE_LINES
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.LocalListRowSide
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.MoonletLinearProgress
import com.stellaforge.moonlet.ui.components.MoonletSwitch
import com.stellaforge.moonlet.ui.components.TextPill
import com.stellaforge.moonlet.ui.components.glyphNamed
import androidx.compose.foundation.Image
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.LocalLinkUnderline
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlinx.coroutines.Job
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
    /** 모르는 노드 타입을 만났을 때(이용 기록용). */
    val onUnknown: (type: String) -> Unit = {},
    /**
     * 렌더러 12 image_picker upload: 지금 화면의 액션 [action]을 form[id] = [그 파일 하나]로 부르고, 결과 명령 attached를 돌려준다.
     * 실패하면(알림은 화면이 띄운다) null. 시험·스냅샷처럼 서버가 없으면 이 칸이 null이라 올리지 않는다.
     */
    val upload: (suspend (action: String, id: String, file: JsonObject) -> JsonObject?)? = null,
    /** 렌더러 16 화면 search action: 액션을 args {q}로 부르고 search_hits의 hits를 돌려준다(DV-577). 서버가 없으면 null — 묻지 않는다. */
    val search: (suspend (action: String, q: String) -> Map<String, String>?)? = null,
    /**
     * 누른 자리가 로딩을 그리는 실행(LEADER-502, [Press]): 위쪽 로딩 없이 명령을 돌리고 그 일을 돌려준다.
     * null이면(시험·스냅샷·시트) 누른 자리는 따닥만 막고 [onCommands]로 실행한다.
     */
    val press: ((List<JsonObject>) -> Job)? = null,
    /** 렌더러 21 load_more: 같은 화면 안에서 이어 받는다(ServerScreenViewModel.loadMore). null이면(시험·스냅샷·시트) fallback을 그린다. */
    val loadMore: ((JsonObject) -> Unit)? = null,
    /** 이어 받는 중인 load_more의 key — 그 줄은 스피너. */
    val moreLoading: () -> String? = { null },
    /** 렌더러 33 seen: 1초 넘게 보인 노드의 seen 글을 화면에 모은다. null이면(시험·스냅샷·시트) 세지 않는다. */
    val onSeen: ((String) -> Unit)? = null,
)

/**
 * 서버 노드 하나를 Compose로 그린다. 모르는 타입은 fallback 노드를 대신 그리거나 건너뛴다
 * (서버가 새 타입을 먼저 쓰더라도 구버전 앱이 깨지지 않게).
 */
@Composable
internal fun UiNode(node: JsonObject, scope: RenderScope, modifier: Modifier = Modifier) {
    // 화면 search(렌더러 15): 거르는 동안 filter가 맞지 않는 노드는 그리지 않는다
    val filter = LocalSearchFilter.current
    if (node.hiddenBy(filter)) return
    // 글 고르기(DV-469): 화면 본문은 SelectionContainer 안에서 그린다. 누르는 노드·입력 노드는 고르기에서 빼
    // 누르기·길게 누르기(번호 복사 long_click 등)가 고르기와 부딪히지 않게 한다.
    if (node.pressable) DisableSelection { UiNodeContent(node, scope, modifier) } else UiNodeContent(node, scope, modifier)
}

/** 눌러서 무언가를 하는 노드: 누르는 명령이 있거나 그 자체가 입력·버튼이다. 이 노드 안의 글은 고르지 않는다. */
private val JsonObject.pressable: Boolean
    get() = type in PRESS_TYPES || commands("click").isNotEmpty() || commands("long_click").isNotEmpty() ||
        (type == "list_item" && commands("action").isNotEmpty()) || pressableFigure

private val PRESS_TYPES = setOf("button", "icon_button", "text_field", "switch", "checkbox", "chips", "image_picker", "video", "month_calendar")

@Composable
private fun UiNodeContent(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    when (node.type) {
        "column" -> UiColumn(node, scope, modifier)
        "row" -> UiRow(node, scope, modifier)
        "box" -> Box(modifier.common(node, scope), contentAlignment = boxAlignment(node.str("align"))) {
            node.objects("children").forEach { UiNode(it, scope) }
        }
        "card" -> UiCard(node, scope, modifier)
        "text" -> UiText(node, scope, modifier)
        "icon" -> rememberPathIcon(node.str("path"))?.let {
            Icon(
                it,
                contentDescription = node.str("description"),
                modifier = modifier.common(node, scope).size(node.iconSize() ?: IconSize.L).pulse(node.bool("pulse") == true),
                tint = uiColor(node.str("color")) ?: LocalContentColor.current,
            )
        }
        "image" -> UiImage(node, scope, modifier)
        "button" -> UiButton(node, scope, modifier)
        "icon_button" -> {
            val press = rememberPress(scope)
            // glyph(렌더러 34): 앱이 아는 문양(노바)은 물들이지 않고 그대로 24dp — 그리핀 NovaButton과 같은 모양(DS 노바 버튼). 모르는 이름이면 path
            val glyph = glyphNamed(node.str("glyph"))
            IconButton(onClick = { press.click(node.commands("action")) }, modifier = modifier.common(node, scope)) {
                val tint = uiColor(node.str("color")) ?: LocalContentColor.current
                if (press.busy) CircularProgressIndicator(Modifier.size(20.dp), color = tint, strokeWidth = 2.dp)
                else if (glyph != null) Image(glyph, contentDescription = node.str("description"), modifier = Modifier.size(24.dp))
                else rememberPathIcon(node.str("path"))?.let { Icon(it, contentDescription = node.str("description"), tint = tint) }
            }
        }
        "text_field" -> UiTextField(node, scope, modifier)
        "switch", "checkbox" -> UiToggle(node, scope, modifier)
        "chips" -> UiChips(node, scope, modifier)
        "image_picker" -> UiImagePicker(node, scope, modifier)
        "video" -> UiVideo(node, scope, modifier) // 렌더러 4
        "list_item" -> UiListItem(node, scope, modifier)
        "divider" -> HorizontalDivider(modifier.common(node, scope), color = uiColor(node.str("color")) ?: MaterialTheme.colorScheme.outlineVariant)
        "spacer" -> Spacer(modifier.size((node.space("size") ?: 8f).dp))
        "progress" -> UiProgress(node, scope, modifier)
        "badge" -> Box(modifier.common(node, scope)) {
            TextPill(node.str("text").orEmpty(), uiColor(node.str("color")) ?: MoonletTheme.colors.statusIdleBg)
        }
        "disclosure" -> UiDisclosure(node, scope, modifier) // 렌더러 12
        "load_more" -> UiLoadMore(node, scope, modifier) // 렌더러 21(AR-41) — 같은 화면 안에서 이어 받기
        "grid" -> UiGrid(node, scope, modifier) // 렌더러 43(UX-351) — 카드 여러 열
        // 렌더러 12 style="working": 움직이는 점 + 짧은 상태 글(그리핀 작업 중 표시)
        "status" -> if (node.str("style") == "working") WorkingStatus(node.str("label").orEmpty(), modifier.common(node, scope))
        else StatusIndicator(
            node.str("label").orEmpty(),
            node.str("tone") ?: "idle",
            when (node.str("style")) {
                "dot" -> StatusStyle.DOT
                "dot_text" -> StatusStyle.DOT_TEXT
                else -> StatusStyle.PILL
            },
            modifier.common(node, scope),
        )
        "count" -> CountBadge(node.int("value") ?: 0, node.str("tone") ?: "accent", modifier.common(node, scope), label = node.str("label"))
        "avatar" -> Avatar(
            node.str("name").orEmpty(),
            node.int("seed") ?: 0,
            when (node.str("size")) {
                "s" -> AvatarSize.S
                "l" -> AvatarSize.L
                else -> AvatarSize.M
            },
            modifier.common(node, scope),
        )
        "chart" -> UiChart(node, scope, modifier) // 렌더러 39(LEADER-1092)
        "canvas" -> UiCanvas(node, scope, modifier) // 렌더러 39
        "month_calendar" -> UiMonthCalendar(node, scope, modifier) // 렌더러 44(LEADER-1354 10번) — 한 달 달력
        "section" -> SectionHeader(node.str("title").orEmpty(), modifier.common(node, scope))
        "empty_state" -> EmptyState(
            node.str("text").orEmpty(),
            modifier.common(node, scope),
            icon = rememberPathIcon(node.str("icon")),
            error = node.str("variant") == "error",
            button = node.obj("button")?.let { { UiNode(it, scope) } },
        )
        else -> {
            val type = node.type
            if (type.isNotEmpty()) LaunchedEffect(type) { scope.onUnknown(type) }
            node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        }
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
    val keyed = keyedKids(node, LocalSearchFilter.current)
    Column(
        modifier.common(node, scope),
        verticalArrangement = verticalArrangement(node.str("arrange"), if (keyed != null) 0f else node.space("spacing")),
        horizontalAlignment = horizontalAlignment(node.str("align")),
    ) {
        if (keyed != null) KeyedKids(keyed, scope, node.space("spacing"))
        else node.objects("children").forEach { Child(it, scope) }
    }
}

/**
 * column·card 자식의 줄 key(DV-934 — tf 메뉴 묶음 카드): 자식에 서버 key가 하나라도 있으면 (key, 자식) 목록, 아니면 null(예전처럼 순서대로).
 * key 규칙은 전폭 목록과 같다([rowKeys]). 자식에 weight가 있거나 arrange가 space_between이면 자리를 나누는 Column 기능이 필요해 null.
 * 거르기(화면 search)로 숨은 자식은 먼저 뺀다 — 간격이 자식 몫으로 들어가 숨은 자식 자리에 빈칸이 쌓이지 않게.
 */
private fun keyedKids(node: JsonObject, filter: SearchFilter): List<Pair<String, JsonObject>>? {
    val kids = node.objects("children")
    val keys = rowKeys(kids)
    if (keys.all { it.startsWith("#") } || node.str("arrange") == "space_between" || kids.any { (it.float("weight") ?: 0f) > 0f }) return null
    return keys.zip(kids).filterNot { it.second.hiddenBy(filter) }
}

/** [keyedKids]를 줄 key 움직임([KeyedRows])으로 그린다. 자식 사이 간격은 둘째 자식부터 그 위 빈칸으로 넣어 자식과 함께 펼치고 접는다(모양은 spacedBy와 같다). */
@Composable
private fun KeyedKids(kids: List<Pair<String, JsonObject>>, scope: RenderScope, spacing: Float?) {
    val gap = (spacing ?: 0f).dp
    KeyedRows(kids.map { (k, child) -> k to @Composable { UiNode(child, scope) } }) { Spacer(Modifier.height(gap)) }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun UiRow(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val spacing = node.space("spacing")
    val arrangement = horizontalArrangement(node.str("arrange"), spacing)
    if (node.bool("wrap") == true) {
        FlowRow(
            modifier.common(node, scope),
            horizontalArrangement = arrangement,
            verticalArrangement = verticalArrangement(null, spacing),
        ) {
            node.objects("children").forEach { Child(it, scope) }
        }
    } else if (node.objects("children").any { it.str("height") == "fill" }) {
        FillHeightRow(node, scope, modifier.common(node, scope), arrangement, verticalAlignment(node.str("align")))
    } else {
        Row(modifier.common(node, scope), horizontalArrangement = arrangement, verticalAlignment = verticalAlignment(node.str("align"))) {
            node.objects("children").forEach { Child(it, scope) }
        }
    }
}

/**
 * 자식 중 height "fill"이 있는 row(렌더러 29, LEADER-902 상태 카드 세로선): fill이 아닌 자식을 먼저 실제로 재고, 그 가장 큰 높이를
 * fill인 자식(세로선)에 준다. 스크롤 목록 안에서는 높이 제약이 무한이라 그냥 Row면 fill인 자식이 0dp가 된다.
 * 전에는 Row + height(IntrinsicSize.Min)이었는데, 알약이 둘째 줄로 내려가는 wrap row(FlowRow)의 추정 높이가 한 줄 몫이라
 * 줄이 낮게 잡혀 글 칸 아랫부분이 잘렸다(DV-1424, 집주인 "지금진행 티켓 텍스트 하단 잘린다"). 추정 대신 실제로 재서 맞춘다.
 * 자식마다 Box(propagateMinConstraints)로 싸서 weight 자식은 나눈 폭, fill 자식은 줄 높이를 그대로 받는다.
 */
@Composable
private fun FillHeightRow(
    node: JsonObject, scope: RenderScope, modifier: Modifier,
    arrangement: Arrangement.Horizontal, align: Alignment.Vertical,
) {
    val kids = node.objects("children")
    val fill = kids.map { it.str("height") == "fill" }
    val weight = kids.map { it.float("weight")?.takeIf { w -> w > 0f } ?: 0f }
    Layout(
        content = { kids.forEach { Box(propagateMinConstraints = true) { UiNode(it, scope) } } },
        modifier = modifier,
    ) { measurables, constraints ->
        val n = measurables.size
        val gap = arrangement.spacing.roundToPx()
        val maxW = constraints.maxWidth
        val bounded = constraints.hasBoundedWidth
        val widths = IntArray(n)
        val placeables = arrayOfNulls<Placeable>(n)
        var used = gap * (n - 1).coerceAtLeast(0)
        // 1) 폭이 정해진 자식: fill 아님은 실제로 재고, fill은 고유 폭만(높이는 줄 높이가 정해진 뒤 잰다)
        for (i in 0 until n) {
            if (weight[i] > 0f) continue
            val room = if (bounded) (maxW - used).coerceAtLeast(0) else Constraints.Infinity
            if (fill[i]) {
                widths[i] = measurables[i].maxIntrinsicWidth(Constraints.Infinity).coerceAtMost(room)
            } else {
                placeables[i] = measurables[i].measure(Constraints(maxWidth = room)).also { widths[i] = it.width }
            }
            used += widths[i]
        }
        // 2) weight 자식: 남은 폭을 나눠 그 폭 그대로
        val total = weight.sum()
        val rest = if (bounded) (maxW - used).coerceAtLeast(0) else 0
        for (i in 0 until n) {
            if (weight[i] <= 0f) continue
            widths[i] = (rest * weight[i] / total).toInt()
            if (!fill[i]) placeables[i] = measurables[i].measure(Constraints.fixedWidth(widths[i]))
        }
        // 3) 줄 높이 = fill 아닌 자식의 실제 높이와 fill 자식이 제 안에 그리는 것(점 등)의 최소 높이 중 큰 것
        var h = placeables.maxOfOrNull { it?.height ?: 0 } ?: 0
        for (i in 0 until n) if (fill[i]) h = maxOf(h, measurables[i].minIntrinsicHeight(widths[i]))
        h = h.coerceIn(constraints.minHeight, constraints.maxHeight)
        for (i in 0 until n) if (fill[i]) placeables[i] = measurables[i].measure(Constraints.fixed(widths[i], h))
        val sum = widths.sum() + gap * (n - 1).coerceAtLeast(0)
        val w = if (bounded && (constraints.minWidth == maxW || total > 0f)) maxW else sum.coerceIn(constraints.minWidth, maxW)
        val xs = IntArray(n)
        with(arrangement) { arrange(w, widths, layoutDirection, xs) }
        layout(w, h) {
            for (i in 0 until n) placeables[i]!!.place(xs[i], align.align(placeables[i]!!.height, h))
        }
    }
}

/**
 * 깜빡이는 표시(렌더러 24 icon pulse — 그리핀 세션 목록의 진행 중 점, 집주인 지시 LEADER-645):
 * 진하게 → 옅게 → 진하게를 [PULSE_MS]×2(1.2초)마다. 알파만 바꿔 자리·크기는 그대로다.
 */
@Composable
private fun Modifier.pulse(on: Boolean): Modifier {
    if (!on) return this
    val alpha by rememberInfiniteTransition().animateFloat(1f, PULSE_MIN, infiniteRepeatable(tween(PULSE_MS), RepeatMode.Reverse))
    return graphicsLayer { this.alpha = alpha }
}

private const val PULSE_MS = 600
private const val PULSE_MIN = 0.25f

/** 전폭 목록(서버 `nodes.list_group`): 카드 노드의 변형이라 이 변형을 모르는 옛 앱은 여백 없는 카드로 그린다(LEADER-585). */
internal val JsonObject.isListGroup: Boolean get() = str("type") == "card" && str("variant") == "list"

/**
 * 전폭 목록 줄의 key(UX-161): 줄 노드의 `key`, 없으면 `id`. 없거나 겹치면 `#<번호>`(서버 key는 #으로 시작하지 않는다 — 본문 줄 key와 같은 규칙).
 * 옛 앱은 줄의 key를 모르고 무시하니 예전처럼 그린다.
 */
internal fun rowKeys(rows: List<JsonObject>): List<String> {
    val seen = HashSet<String>()
    return rows.mapIndexed { i, r -> (r.str("key") ?: r.str("id"))?.takeIf { !it.startsWith("#") && seen.add(it) } ?: "#$i" }
}

@Composable
private fun UiCard(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    if (node.isListGroup) {
        // 숨은 줄은 먼저 빼고 넘긴다 — 줄 앞 구분선은 ListGroup이 긋기 때문에, 숨은 줄 몫의 선이 쌓여 회색 띠가 되지 않게(DV-656)
        val filter = LocalSearchFilter.current
        val children = node.objects("children").filterNot { it.hiddenBy(filter) }
        // 줄 key(UX-161): 서버가 준 key/id로 줄을 이어 그려 다시 받아도 바뀐 줄만 움직인다. 한 줄도 없으면(옛 서버) 예전처럼 순서대로
        val keys = rowKeys(children)
        ListGroup(children.zip(keys) { child, k -> k to @Composable { UiNode(child, scope) } },
            modifier.common(node, scope, fillWidthByDefault = true, includePadding = false, includeClick = false),
            keyed = keys.any { !it.startsWith("#") })
        return
    }
    // 카드의 padding은 바깥 여백이 아니라 안쪽 여백(기본 lg)이고, click은 카드 자체의 onClick으로 건다.
    val m = modifier.common(node, scope, fillWidthByDefault = true, includePadding = false, includeClick = false)
    val click = node.commands("click")
    val press = rememberPress(scope)
    val onClick: (() -> Unit)? = if (click.isEmpty()) null else ({ press.click(click) })
    val padding = node.paddingValues() ?: PaddingValues(Space.LG)
    // 카드에 안쪽 여백이 있으면 그 안 목록 줄은 제 좌우 여백을 빼 여백이 두 번 들어가지 않게 한다(LEADER-585).
    val padded = padding.calculateLeftPadding(LayoutDirection.Ltr) > 0.dp
    val spacing = node.space("spacing") ?: Space.SM.value
    val keyed = keyedKids(node, LocalSearchFilter.current)
    // grid 칸(렌더러 43): 같은 줄의 가장 높은 카드에 맞춰 칸을 채우고, 맨 아래 줄(브리핑 출처·♡ 줄)은 카드 바닥에 붙인다(UX-351)
    val cell = LocalGridCell.current
    MoonletCard(m.pressing(press.busy).then(if (cell) Modifier.fillMaxHeight() else Modifier),
        CardVariant.of(node.str("variant")), container = uiColor(node.str("color")), onClick = onClick) {
        Column(
            Modifier.padding(padding).then(if (cell) Modifier.weight(1f) else Modifier),
            verticalArrangement = verticalArrangement(null, if (keyed != null) 0f else spacing),
        ) {
            CompositionLocalProvider(LocalListRowSide provides if (padded) 0.dp else Inset.PAGE, LocalGridCell provides false) {
                if (keyed != null) KeyedKids(keyed, scope, spacing)
                else {
                    val kids = node.objects("children")
                    kids.forEachIndexed { i, kid ->
                        // 남는 높이는 맨 아래 줄 위에 둔다 — 빈 Spacer를 끼우면 카드 spacing이 한 번 더 들어간다
                        if (cell && i == kids.lastIndex && kids.size > 1) {
                            Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.BottomStart) { UiNode(kid, scope) }
                        } else Child(kid, scope)
                    }
                }
            }
        }
    }
}

@Composable
private fun UiText(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val link = MoonletTheme.colors.accent
    val underline = LocalLinkUnderline.current
    val codeBg = MaterialTheme.colorScheme.surfaceContainerHighest  // 코드 블록(markdown.py bg) 바탕과 같은 색
    val open: (String) -> Unit = { url -> scope.onCommands(listOf(openUrlCommand(url))) }
    val runs = node.objects("runs")
    val style = uiTextStyle(node.str("style")).let { if (node.str("font") == "mono") it.copy(fontFamily = FontFamily.Monospace) else it }
    val text = if (runs.isNotEmpty()) richText(runs, link, underline, open)
               else linkedText(node.str("text").orEmpty(), node.objects("links"), link, underline, open)
    var layout by remember { mutableStateOf<TextLayoutResult?>(null) }
    Text(
        text,
        modifier.common(node, scope).drawBehind { layout?.let { drawCodeBoxes(text, it, style.fontSize, codeBg) } },
        onTextLayout = { layout = it },
        color = uiColor(node.str("color")) ?: Color.Unspecified,
        style = style,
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
    var m = modifier.common(node, scope)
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
    val press = rememberPress(scope)
    MoonletButton(
        label = node.str("label").orEmpty(),
        onClick = { press.click(node.commands("action")) },
        loading = press.busy,
        modifier = modifier.common(node, scope),
        variant = ButtonVariant.of(node.str("variant")),
        icon = rememberPathIcon(node.str("icon")),
        enabled = node.bool("enabled") ?: true,
    )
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
        modifier = modifier.common(node, scope, fillWidthByDefault = true),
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
    // enabled=false(DV-14883 디렉터 "모르는 것" — 기억이 꺼지면 흐리게): 흐린 모양으로 그리고 누르지 않는다. 체크는 지금처럼 늘 켠 상태로
    val enabled = !isSwitch || node.bool("enabled") != false
    // 둥근 큰 체크(렌더러 3): 28dp 동그라미, 누르는 영역 48dp. 할 일 행의 앞자리에 쓴다.
    if (!isSwitch && node.str("shape") == "circle") {
        Row(modifier.common(node, scope), verticalAlignment = Alignment.CenterVertically) {
            RoundCheck(checked, onChange)
            label?.let { Text(it.keepWords(), style = MaterialTheme.typography.bodyLarge) }
        }
        return
    }
    if (label == null) {
        if (isSwitch) MoonletSwitch(checked, onChange, modifier.common(node, scope), enabled = enabled)
        else Checkbox(checked, onChange, modifier.common(node, scope))
        return
    }
    Row(
        // common()과 같은 순서 — 크기 → 모양(radius면 clip)·배경 → 클릭 → 안쪽 여백. 리플이 모서리를 따른다(#813)
        modifier.common(node, scope, fillWidthByDefault = isSwitch, includePadding = false).clickable(enabled = enabled) { onChange(!checked) }
            .then(node.paddingValues()?.let { Modifier.padding(it) } ?: Modifier),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (isSwitch) {
            Text(label.keepWords(), Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
            MoonletSwitch(checked, onChange, enabled = enabled)
        } else {
            Checkbox(checked, onChange)
            Text(label.keepWords(), style = MaterialTheme.typography.bodyLarge)
        }
    }
}

/** 칩이 낸 call에 붙이는 앱 안 표시(서버로 가지 않는다) — 진행 중에 다른 칸을 또 고르면 버리지 않고 마지막 값으로 한 번 더 보낸다(LEADER-1245). */
internal const val LATEST_WINS = "latest_wins"

/** 칩 고르기의 call 명령에 [LATEST_WINS]를 단다. 버튼 누름(주문 등)은 달지 않아 지금처럼 진행 중 같은 호출을 버린다. */
internal fun latestWins(commands: List<JsonObject>): List<JsonObject> =
    commands.map { if (it.type == "call") JsonObject(it + (LATEST_WINS to JsonPrimitive(true))) else it }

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
    // 분할 버튼(렌더러 3): 하나만 고르는 칩 묶음을 Segmented로.
    if (node.str("style") == "segmented" && !multi) {
        Segmented(
            node.objects("options").mapNotNull { o -> o.str("value")?.let { it to (o.str("label") ?: it) } },
            selected.firstOrNull(),
            onSelect = { value ->
                scope.onEdit(id, JsonPrimitive(value))
                scope.onCommands(latestWins(node.commands("action")))
            },
            modifier = modifier.common(node, scope),
            enabled = node.bool("enabled") != false, // 기대는 칸이 꺼지면 흐리게(DV-14883 적극성 ← 자율)
        )
        return
    }
    val options = node.objects("options").mapNotNull { o -> o.str("value")?.let { it to (o.str("label") ?: it) } }
    val arrangement = horizontalArrangement(null, node.space("spacing") ?: 8f)
    fun pick(value: String, isSelected: Boolean) {
        val next: JsonElement = if (multi) {
            JsonArray((if (isSelected) selected - value else selected + value).map(::JsonPrimitive))
        } else {
            JsonPrimitive(value)
        }
        scope.onEdit(id, next)
        scope.onCommands(latestWins(node.commands("action")))
    }
    if (node.str("style") == "scroll") {
        ScrollChipRow(options, selected, arrangement, modifier.common(node, scope), ::pick)
        return
    }
    FlowRow(modifier.common(node, scope), horizontalArrangement = arrangement) {
        options.forEach { (value, label) ->
            val isSelected = value in selected
            MoonletChip(selected = isSelected, onClick = { pick(value, isSelected) }, label = label)
        }
    }
}

/**
 * chips style="scroll": 한 줄로 두고 넘친 칩은 옆으로 민다(집주인 결정 UP-289 안 B, UX-277).
 * 줄은 본문 오른쪽 여백([Inset.PAGE]) 밖 화면 끝까지 이어지고, 끝까지 밀면 마지막 칩 뒤에 그 여백이 남는다.
 * 밀어 볼 것이 남은 쪽 끝은 그리핀 입력창 도구 줄과 같은 [fadeEdges]로 흐리게. 고른 칩이 화면 밖이면 보이게 스크롤한다.
 */
@Composable
private fun ScrollChipRow(
    options: List<Pair<String, String>>,
    selected: Set<String>,
    arrangement: Arrangement.Horizontal,
    modifier: Modifier,
    onPick: (String, Boolean) -> Unit,
) {
    val state = rememberScrollState()
    var viewport by remember { mutableIntStateOf(0) }
    val spans = remember { mutableStateMapOf<String, IntRange>() }
    val edge = with(LocalDensity.current) { Inset.PAGE.roundToPx() }
    val chosen = selected.firstOrNull()
    val span = chosen?.let { spans[it] }
    LaunchedEffect(chosen, span, viewport) {
        if (span == null || viewport == 0) return@LaunchedEffect
        when {
            span.last + edge > state.value + viewport -> state.scrollTo(span.last + edge - viewport)
            span.first < state.value -> state.scrollTo(span.first)
        }
    }
    Row(
        modifier
            .layout { m, c -> // 오른쪽 본문 여백만큼 넓혀 화면 끝까지
                if (!c.hasBoundedWidth) return@layout m.measure(c).let { p -> layout(p.width, p.height) { p.place(0, 0) } }
                val p = m.measure(c.copy(minWidth = c.minWidth + edge, maxWidth = c.maxWidth + edge))
                layout(c.maxWidth, p.height) { p.place(0, 0) }
            }
            .onSizeChanged { viewport = it.width }
            .fadeEdges(state.canScrollBackward, state.canScrollForward)
            .horizontalScroll(state)
            .padding(end = Inset.PAGE)
            .testTag("chips-scroll"),
        horizontalArrangement = arrangement,
    ) {
        options.forEach { (value, label) ->
            val isSelected = value in selected
            MoonletChip(
                selected = isSelected,
                onClick = { onPick(value, isSelected) },
                label = label,
                modifier = Modifier.onPlaced { val x = it.positionInParent().x.toInt(); spans[value] = x..(x + it.size.width) },
            )
        }
    }
}

@Composable
private fun UiListItem(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val action = node.commands("action")
    val press = rememberPress(scope)
    // 렌더러 16: 대화 내용으로 찾은 줄은 맞은 글 조각을 낱말을 칠해 아래에 보인다(DV-577)
    val filter = LocalSearchFilter.current
    val accent = MoonletTheme.colors.accent
    val excerpt = node.searchSnippet(filter)?.takeIf { filter.words.isNotEmpty() }
        ?.let { highlightWords(it, filter.words, SpanStyle(color = accent, fontWeight = FontWeight.SemiBold)) }
    // 두 칸에서 오른쪽 칸에 열린 화면의 줄은 칠해 둔다(macOS 메일처럼, DV-655)
    val opened = LocalOpenedLink.current
    val selected = opened != null && action.firstNotNullOfOrNull { it.linkTarget() } == opened
    SwipeAction(node.obj("swipe"), scope) { // 렌더러 13: 밀어서 실행 · 우클릭 메뉴(DV-484)
        ListRow(
            headline = node.str("headline").orEmpty(),
            modifier = modifier.common(node, scope, fillWidthByDefault = true).pressing(press.busy)
                .let { if (selected) it.background(MoonletTheme.colors.accentSoft) else it },
            supporting = node.str("supporting"),
            excerpt = excerpt,
            overline = node.str("overline"),
            leading = node.obj("leading")?.let { { UiNode(it, scope) } },
            trailing = node.obj("trailing")?.let { { UiNode(it, scope) } },
            trailingTouch = node.obj("trailing")?.str("type") == "icon_button",
            large = node.str("size") == "large",
            headlineColor = uiColor(node.str("color")) ?: Color.Unspecified,
            headlineDecoration = textDecoration(node.str("decoration")),
            mark = node.str("leading_style") == "mark", // 렌더러 22: 좁은 표시 칸(LEADER-629)
            // 제목 줄 수: 서버가 보낸 max_lines(없으면 두 줄). '바뀐 정책' 기사 제목 한 줄(DV-17232)
            headlineLines = node.int("max_lines")?.coerceAtLeast(1) ?: LIST_HEADLINE_LINES,
            onClick = if (action.isEmpty()) null else ({ press.click(action) }),
        )
    }
}

@Composable
private fun UiProgress(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val value = node.float("value")?.coerceIn(0f, 1f)
    if (node.str("variant") == "circular") {
        // size(렌더러 16): 아이콘 크기 토큰 — 아이콘 자리에 두는 작은 스피너라 선도 얇게(LEADER-586)
        val size = node.iconSize()
        val m = modifier.common(node, scope).let { if (size != null) it.size(size) else it }
            .let { m0 -> node.str("description")?.let { d -> m0.semantics { contentDescription = d } } ?: m0 }
        val color = uiColor(node.str("color")) ?: ProgressIndicatorDefaults.circularColor
        // 10dp 표시 칸 스피너(LEADER-629)는 1dp 선이면 흐려 1.5dp는 둔다
        val stroke = if (size != null) (size / 10).coerceAtLeast(1.5.dp) else ProgressIndicatorDefaults.CircularStrokeWidth
        if (value != null) CircularProgressIndicator(progress = { value }, modifier = m, color = color, strokeWidth = stroke)
        // 아이콘 자리 스피너는 옅은 바탕 링을 깐다(LEADER-601): 짧은 원호만 돌면 아이콘이 잘린 것처럼 보이고, 옆 줄 아이콘과 같은 원 틀이 안 보였다
        else if (size != null) CircularProgressIndicator(m, color = color, strokeWidth = stroke, trackColor = color.copy(alpha = 0.22f))
        else CircularProgressIndicator(m, color = color, strokeWidth = stroke)
    } else {
        val m = modifier.common(node, scope, fillWidthByDefault = true)
        val color = uiColor(node.str("color")) ?: ProgressIndicatorDefaults.linearColor
        // 값 있는 막대는 틈·끝 점 없이 track 위 한 줄(DV-1662) — 렌더러 번호는 그대로(새 속성 없음)
        if (value != null) MoonletLinearProgress(value, m, color)
        else LinearProgressIndicator(m, color = color)
    }
}

/** open_url 명령 하나(서버 nodes.open_url과 같은 모양). */
internal fun openUrlCommand(url: String): JsonObject =
    JsonObject(mapOf("type" to JsonPrimitive("open_url"), "url" to JsonPrimitive(url)))

/**
 * text 노드 글 + links(렌더러 10 `[{text, url}]`) → 링크 자리만 [linkColor]로 칠하고 누르면 [onOpen]하는 글.
 * 링크 글은 앞에서부터 차례로 찾고(같은 글이 여럿이면 처음 것), 못 찾은 링크는 건너뛴다.
 * 한글 줄바꿈 묶기([keepWords])는 조각마다 따로 한다 — 묶기 문자가 끼면 서버가 준 글과 위치가 어긋나므로.
 */
internal fun linkedText(
    text: String, links: List<JsonObject>, linkColor: Color, underline: Boolean = false, onOpen: (String) -> Unit,
): AnnotatedString = linkedTextOf(text, links.mapNotNull { l -> l.str("url")?.let { TextLink(l.str("text").orEmpty(), it) } }, linkColor, underline, onOpen)

/** [linkedText]의 데이터 판(네이티브 그리핀 내 말 말풍선, LEADER-704). */
internal fun linkedTextOf(
    text: String, links: List<TextLink>, linkColor: Color, underline: Boolean = false, onOpen: (String) -> Unit,
): AnnotatedString =
    buildAnnotatedString {
        var at = 0
        for (link in links) {
            val label = link.text.takeIf { it.isNotEmpty() } ?: continue
            val url = link.url
            val start = text.indexOf(label, at).takeIf { it >= 0 } ?: continue
            append(text.substring(at, start).keepWords())
            withLink(LinkAnnotation.Clickable(url, TextLinkStyles(linkSpan(linkColor, underline))) { onOpen(url) }) {
                append(label.keepWords())
            }
            at = start + label.length
        }
        append(text.substring(at).keepWords())
    }

/** 링크 글자 꾸밈: 색(accent), [underline]이면 밑줄(읽는 글 화면 [com.stellaforge.moonlet.ui.theme.ReadingText], DV-455). */
private fun linkSpan(color: Color, underline: Boolean) =
    SpanStyle(color = color, textDecoration = if (underline) TextDecoration.Underline else null)

private val NARROW_NO_BREAK_SPACE = Char(0x202F)
private val NO_BREAK_SPACE = Char(0x00A0)
private val WORD_JOINER = Char(0x2060)
private val ZERO_WIDTH_SPACE = Char(0x200B)
private val HANGUL = Char(0xAC00)..Char(0xD7A3)

/**
 * 화면에 그린 글 → 복사할 글(DV-469): 줄바꿈 때문에 넣은 숨은 글자([keepWords]·[codeChunk]의 묶기·끊기, 코드 양옆 여백)를 빼고
 * 코드 안 줄바꿈 없는 띄어쓰기는 보통 띄어쓰기로 되돌린다.
 */
internal fun String.forCopy(): String = buildString(length) {
    for (c in this@forCopy) when (c) {
        WORD_JOINER, ZERO_WIDTH_SPACE, NARROW_NO_BREAK_SPACE -> {}
        NO_BREAK_SPACE -> append(' ')
        else -> append(c)
    }
}

/** 인라인 코드 글자 크기(본문 대비). 고정폭은 같은 크기에서 더 크고 넓어 보여 본문보다 한 단계 작게(DV-430, Discord와 비슷하게). */
private const val CODE_SCALE = 0.85f

/** richText가 인라인 코드 자리(양옆 여백 포함)에 다는 표시 — UiText가 이 자리에 둥근 바탕을 그린다. */
internal const val CODE_TAG = "code"

/** 인라인 코드 글 → 한 덩어리(띄어쓰기는 줄바꿈 없는 띄어쓰기, 글자 사이 WORD JOINER). 한글끼리는 넣지 않는다 — 고정폭 글꼴에
 *  없는 한글을 대신 그리는 글꼴에서 WORD JOINER가 바탕에 틈을 낸다(한글끼리는 원래 줄바꿈 자리라 짧은 코드에선 드물다).
 *  경로 안의 `/` 뒤만 줄바꿈 자리로 연다(DV-430 — `turn.py:1`/`71`처럼 글자 중간에서 갈리지 않게). 맨 앞 `/`(`/mcp`)는 묶는다. */
private fun codeChunk(raw: String): String = buildString {
    raw.forEachIndexed { i, c ->
        if (i > 0 && !(raw[i - 1] in HANGUL && c in HANGUL)) append(if (i > 1 && raw[i - 1] == '/') ZERO_WIDTH_SPACE else WORD_JOINER)
        append(if (c == ' ') NO_BREAK_SPACE else c)
    }
}

/**
 * text 노드 runs(렌더러 11 `[{text, bold?, italic?, code?, url?}]`, 서버 markdown.runs) → 꾸민 글(DV-411).
 * 굵게 = SemiBold, 기울임 = Italic, 인라인 코드 = 고정폭([CODE_SCALE]배) + [CODE_TAG] 표시(바탕은 [drawCodeBoxes]가 둥글게 그린다),
 * 링크 = [linkColor] + 누르면 [onOpen]. 보통 조각은 한글 줄바꿈 묶기([keepWords])를 한다.
 * 인라인 코드는 한 덩어리로 줄바꿈한다(`/mcp`가 `/`에서 갈리지 않게) — 글자 사이 WORD JOINER, 띄어쓰기는 줄바꿈 없는 띄어쓰기.
 * 양옆 여백은 본문 글꼴의 좁은 줄바꿈 없는 띄어쓰기 — 고정폭 글꼴은 얇은 띄어쓰기도 한 칸 너비로 그려 여백이 커진다(DV-430).
 */
internal fun richText(runs: List<JsonObject>, linkColor: Color, underline: Boolean = false, onOpen: (String) -> Unit): AnnotatedString =
    richRuns(runs.mapNotNull { run ->
        run.str("text")?.let { TextRun(it, run.bool("bold") == true, run.bool("italic") == true, run.bool("code") == true, run.str("url")) }
    }, linkColor, underline, onOpen)

/** [richText]의 데이터 판 — 네이티브 그리핀 대화(LEADER-704)가 서버 markdown.doc 조각을 같은 꾸밈으로 그린다. */
internal fun richRuns(runs: List<TextRun>, linkColor: Color, underline: Boolean = false, onOpen: (String) -> Unit): AnnotatedString =
    buildAnnotatedString {
        for (run in runs) {
            val raw = run.text
            val code = run.code
            val style = SpanStyle(
                fontWeight = if (run.bold) FontWeight.SemiBold else null,
                fontStyle = if (run.italic) FontStyle.Italic else null,
                fontSize = if (code) CODE_SCALE.em else TextUnit.Unspecified,
            )
            val url = run.url
            val body: AnnotatedString.Builder.() -> Unit = {
                if (code) {
                    pushStringAnnotation(CODE_TAG, raw)
                    append(NARROW_NO_BREAK_SPACE)
                    withStyle(SpanStyle(fontFamily = FontFamily.Monospace)) { append(codeChunk(raw)) }
                    append(NARROW_NO_BREAK_SPACE)
                    pop()
                } else {
                    append(raw.keepWords())
                }
            }
            if (url != null) {
                withLink(LinkAnnotation.Clickable(url, TextLinkStyles(style.merge(linkSpan(linkColor, underline)))) { onOpen(url) }) { withStyle(style) { body() } }
            } else {
                withStyle(style) { body() }
            }
        }
    }

/**
 * [CODE_TAG] 자리마다 둥근 바탕을 그린다(DV-430). 줄마다 따로 — 줄바꿈되면 줄 끝·줄 머리에서 각각 둥글게 끝난다.
 * 높이는 줄 높이가 아니라 코드 글자 높이(기준선 위 [CODE_SCALE]em·아래 0.3em)라 줄 사이가 붙지 않는다.
 */
internal fun DrawScope.drawCodeBoxes(text: AnnotatedString, layout: TextLayoutResult, bodySize: TextUnit, color: Color) {
    val ranges = text.getStringAnnotations(CODE_TAG, 0, text.length)
    if (ranges.isEmpty()) return
    val radius = CornerRadius(4.dp.toPx())
    for (r in ranges) {
        if (r.start >= layout.layoutInput.text.length) continue
        val end = minOf(r.end, layout.layoutInput.text.length)
        for (line in layout.getLineForOffset(r.start)..layout.getLineForOffset(end - 1)) {
            val a = maxOf(r.start, layout.getLineStart(line))
            val b = minOf(end, layout.getLineEnd(line, visibleEnd = true))
            if (b <= a) continue
            val left = layout.getHorizontalPosition(a, usePrimaryDirection = true)
            val right = layout.getBoundingBox(b - 1).right
            val baseline = layout.getLineBaseline(line)
            val em = if (bodySize.isSpecified) bodySize.toPx() * CODE_SCALE
                     else (layout.getLineBottom(line) - layout.getLineTop(line)) * 0.6f
            drawRoundRect(color, Offset(left, baseline - em), Size(right - left, em * 1.3f), radius)
        }
    }
}
