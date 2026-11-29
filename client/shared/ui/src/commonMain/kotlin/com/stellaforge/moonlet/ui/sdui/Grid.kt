package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.key
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.JsonObject

/**
 * 노드 grid(렌더러 43 — DS "카드 여러 열", 브리핑 목록 넓은 창 UX-351·결정 UP-357).
 * 자식 카드를 왼쪽→오른쪽, 위→아래로 채운다. 열 수는 [gridColumns], 열 폭은 남는 폭을 똑같이 나눈다(칸 폭을 다 쓴다 — DV-655).
 * 같은 줄 카드는 가장 높은 카드에 높이를 맞추고 카드 맨 아래 줄은 카드 바닥에 붙는다([LocalGridCell]).
 * 마지막 줄이 덜 차면 왼쪽부터 놓고 남은 칸은 비운다(열 폭 그대로). 1열이면 카드를 평평하게 놓은 것과 똑같다.
 */

/** 열 사이(가로)·줄 사이(세로) 간격 — 화면 본문 덩이 사이 간격(ServerScreen rowGap)과 같다. */
internal val GRID_GAP = 12.dp

/** 서버가 안 주면 쓰는 열 최소 폭·열 수 상한(UX-351). */
private const val MIN_COLUMN = 340f
private const val MAX_COLUMNS = 3

/** ComposerLayout이 같은 측정 단계에서 넘기는 본문 폭(화면 좌우 여백을 뺀 폭). 없으면 grid가 스스로 잰다. */
internal val LocalBodyWidth = compositionLocalOf<Dp?> { null }

/** grid 칸 안의 카드인가 — 카드가 칸 높이를 채우고 맨 아래 줄을 바닥에 붙인다(카드 안의 카드에는 내려가지 않는다). */
internal val LocalGridCell = staticCompositionLocalOf { false }

/** 열 수 = clamp(floor((W + gap) / (min + gap)), 1, max). [width] = 화면 좌우 여백을 뺀 폭. */
internal fun gridColumns(width: Dp, minColumn: Dp = MIN_COLUMN.dp, maxColumns: Int = MAX_COLUMNS, gap: Dp = GRID_GAP): Int {
    val n = ((width + gap) / (minColumn + gap)).toInt()
    return n.coerceIn(1, maxColumns.coerceAtLeast(1))
}

/** 이 grid 노드가 [width]에서 그릴 열 수. */
internal fun JsonObject.gridColumnsAt(width: Dp): Int =
    gridColumns(width, (float("min_column") ?: MIN_COLUMN).dp, int("max_columns") ?: MAX_COLUMNS)

internal val JsonObject.isGrid: Boolean get() = type == "grid"

/** 거르는 중 숨는 칸은 뺀 grid의 카드들. */
internal fun JsonObject.gridCells(filter: SearchFilter): List<JsonObject> = objects("children").filterNot { it.hiddenBy(filter) }

/**
 * grid의 한 줄: [cells]를 [columns]칸에 나눠 놓고 높이를 가장 높은 카드에 맞춘다. [keys]는 칸마다의 key(움직임·상태가 제자리에 있게).
 * [draw]는 칸 하나를 그린다(LazyColumn 줄은 UiNode, 한 덩이 grid도 UiNode).
 */
@Composable
internal fun GridRow(cells: List<JsonObject>, keys: List<String>, columns: Int, draw: @Composable (JsonObject) -> Unit) {
    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Max), horizontalArrangement = Arrangement.spacedBy(GRID_GAP)) {
        cells.forEachIndexed { i, cell ->
            key(keys[i]) {
                Box(Modifier.weight(1f).fillMaxHeight()) {
                    CompositionLocalProvider(LocalGridCell provides true) { draw(cell) }
                }
            }
        }
        repeat(columns - cells.size) { Spacer(Modifier.weight(1f)) }
    }
}

/**
 * LazyColumn 밖(바텀시트·대화 화면 덩이)의 grid: 받은 폭으로 열 수를 고르고 줄을 위에서 아래로 쌓는다.
 * 화면 본문 목록에서는 [bodyEntries]가 grid를 줄마다 한 항목으로 펴 이 함수는 안 쓴다.
 */
@Composable
internal fun UiGrid(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val cells = node.gridCells(LocalSearchFilter.current)
    val keys = rowKeys(cells)
    BoxWithConstraints(modifier.fillMaxWidth()) {
        val columns = node.gridColumnsAt(maxWidth)
        Column(verticalArrangement = Arrangement.spacedBy(GRID_GAP)) {
            cells.indices.chunked(columns).forEach { at ->
                GridRow(at.map { cells[it] }, at.map { keys[it] }, columns) { UiNode(it, scope) }
            }
        }
    }
}
