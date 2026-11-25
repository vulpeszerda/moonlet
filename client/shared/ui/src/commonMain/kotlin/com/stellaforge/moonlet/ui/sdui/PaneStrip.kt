package com.stellaforge.moonlet.ui.sdui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.layout
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.common.LocalPaneMoving
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.launch

/** 띠 위 칸의 지금 역할. [Off]는 창 밖(왼쪽으로 빠졌거나 스택에서 빠져 나가는 중)이다. */
internal enum class PaneRole { Full, Left, Right, Off }

/** 칸이 보이는 창 안에서 설 자리(x는 창 왼쪽 끝 기준, 왼쪽 밖이면 음수). */
internal data class PaneSpot(val x: Dp, val width: Dp)

/** 두 칸 사이 선의 폭. 오른쪽 칸은 왼쪽 칸 + 이 선 뒤에서 시작한다. */
private val PANE_LINE = 1.dp

/**
 * 스택 [index]번째 화면(아래 → 위)이 설 자리와 역할(LEADER-696). 화면들이 가로 띠 하나에 차례로 놓이고, 보이는 창이 띠 끝 한두 칸을 본다.
 * - 화면이 하나거나 왼쪽 칸을 접었으면([split] 거짓) 맨 위가 창을 다 쓴다.
 * - 아니면 맨 위 바로 아래가 왼쪽 칸([list] 폭), 맨 위가 오른쪽 칸.
 * - 그보다 아래 화면은 창 왼쪽 밖에 왼쪽 칸 폭으로 기다린다 — 뒤로 가거나 펼치면 그 자리에서 밀려 들어온다.
 */
internal fun paneSpot(index: Int, size: Int, split: Boolean, list: Dp, total: Dp): Pair<PaneSpot, PaneRole> {
    val top = size - 1
    return when {
        index == top && (size == 1 || !split) -> PaneSpot(0.dp, total) to PaneRole.Full
        index == top -> PaneSpot(list + PANE_LINE, total - list - PANE_LINE) to PaneRole.Right
        index == top - 1 && split -> PaneSpot(0.dp, list) to PaneRole.Left
        else -> PaneSpot(-list - PANE_LINE, list) to PaneRole.Off
    }
}

/** 띠 위 칸 하나의 움직이는 자리. [leaving]이면 스택에서 빠져 나가는 중이고, [fade]면 밀리지 않고 그 자리에서 사라진다. */
private class StripPane(x: Float, width: Float, alpha: Float) {
    val x = Animatable(x)
    val width = Animatable(width)
    val alpha = Animatable(alpha)
    var leaving = false
    var fade = false
}

/**
 * 넓은 창의 칸 띠(집주인 지시 LEADER-696, 두 칸 규칙 LEADER-691·692). [stack]의 화면이 가로 띠 하나에 놓이고 창이 띠를 따라 움직인다:
 * - `A → A | B`: A가 좁아지는 동안 B가 오른쪽에서 밀려 들어온다. `A | B → A`: B가 오른쪽으로 밀려 나가며 A가 넓어진다.
 * - `A | B → B | C`: A는 왼쪽으로 빠지고 B는 오른쪽 자리에서 왼쪽 자리로 옮기며 C가 오른쪽에서 들어온다. 뒤로 가면 거꾸로.
 * - 왼쪽 칸 접기([folded])·펴기도 같은 움직임이다(왼쪽 칸이 창 왼쪽 밖으로 빠지고 들어옴, 남는 띠 없음 — LEADER-692).
 * - 왼쪽 칸에서 오른쪽 칸을 다른 화면으로 바꾸면(같은 수의 화면에서 하나가 빠지고 하나가 듦) 밀지 않고 그 자리에서 바꿔 그린다.
 * 같은 화면은 [key]로 같은 자리를 지켜, 칸을 옮겨도 다시 만들어지지 않는다(스크롤·입력 그대로).
 * 창 밖에 멈춘 칸은 그리지 않는다. [onResize]가 있으면 두 칸 경계를 마우스로 끌어 왼쪽 칸 폭을 바꾼다(LEADER-692).
 * 앱(ServerScreen)과 화면 그림(ShellSnapshotTest)이 같이 쓴다.
 */
@Composable
internal fun <T : Any> PaneStrip(
    stack: List<T>,
    folded: Boolean = false,
    listWidth: Dp = LIST_PANE,
    onResize: ((Dp) -> Unit)? = null,
    onResizeDone: () -> Unit = {},
    /** 화면이 그 자리에서 바꿔 든 화면(새 세션 → 대화, LEADER-741). 그 둘은 페이드 없이 바로 바꿔 그린다. */
    replacedOf: (T) -> T? = { null },
    pane: @Composable (item: T, role: PaneRole) -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize().clipToBounds()) {
        val total = maxWidth
        val list = clampListPane(listWidth, total)
        val split = !folded
        val count = stack.size
        val panes = remember { LinkedHashMap<T, StripPane>() }
        // 나간 칸을 치운 뒤 다시 그리게 하는 신호(panes는 그리는 동안 고치는 보통 맵이라).
        var removed by remember { mutableIntStateOf(0) }
        check(removed >= 0) // 읽어 두어야 치운 뒤 다시 그린다
        val started = remember { booleanArrayOf(false) }
        SideEffect { started[0] = true }

        // 새로 든 화면과 빠진 화면을 맞춘다. 둘이 함께면 오른쪽 칸을 바꾼 것이다(왼쪽 칸에서 연 화면, DV-655).
        val added = stack.filter { it !in panes }
        val gone = panes.filter { (item, p) -> item !in stack && !p.leaving }
        val replace = added.isNotEmpty() && gone.isNotEmpty()
        // 그 자리에서 바꾼 화면이면 나가는 칸을 바로 치우고 새 칸을 제자리에 그대로 그린다(전환 없음)
        val swapped = replace && added.all { replacedOf(it) in gone.keys }
        if (swapped) gone.keys.forEach { panes.remove(it) }
        else gone.values.forEach {
            it.leaving = true
            it.fade = replace
        }
        stack.forEachIndexed { i, item ->
            panes[item]?.let {
                // 나가던 화면이 다시 들면 그대로 돌아온다.
                it.leaving = false
                it.fade = false
                return@forEachIndexed
            }
            val (spot, _) = paneSpot(i, count, split, list, total)
            // 맨 위에 새로 쌓인 화면만 오른쪽에서 밀려 들어온다. 처음 그릴 때(창을 넓히거나 메뉴를 다시 엶)는 제자리에.
            val slide = started[0] && i == count - 1 && !replace
            panes[item] = StripPane(if (slide) total.value else spot.x.value, spot.width.value, if (replace && !swapped && started[0]) 0f else 1f)
        }

        var dragging by remember { mutableStateOf(false) }
        val lastTotal = remember { floatArrayOf(total.value) }
        LaunchedEffect(stack.toList(), split, list, total, dragging) {
            // 끄는 동안·창 크기를 바꿀 때는 바로 따라간다.
            val instant = dragging || lastTotal[0] != total.value
            lastTotal[0] = total.value
            val move = tween<Float>(SCREEN_ENTER_MS, easing = FastOutSlowInEasing)
            for ((item, p) in panes.toList()) {
                if (p.leaving) {
                    launch {
                        if (p.fade) p.alpha.animateTo(0f, tween(SCREEN_EXIT_MS)) else p.x.animateTo(total.value, move)
                        if (panes[item] === p && p.leaving) {
                            panes.remove(item)
                            removed++
                        }
                    }
                    continue
                }
                val (spot, _) = paneSpot(stack.indexOf(item), count, split, list, total)
                if (instant) {
                    p.x.snapTo(spot.x.value)
                    p.width.snapTo(spot.width.value)
                } else {
                    launch { p.x.animateTo(spot.x.value, move) }
                    launch { p.width.animateTo(spot.width.value, move) }
                }
                if (p.alpha.value < 1f) launch { p.alpha.animateTo(1f, tween(SCREEN_ENTER_MS)) }
            }
        }

        val line = MoonletTheme.colors.line
        // 나가는 칸을 먼저(밑에) 그린다 — 바꿔 그릴 때 새 칸이 위에서 나타난다.
        val order = panes.entries.sortedBy { (item, _) -> if (item in stack) 1 else 0 }
        for ((item, p) in order) key(item) {
            val index = stack.indexOf(item)
            val role = if (p.leaving || index < 0) PaneRole.Off else paneSpot(index, count, split, list, total).second
            // 창 밖(왼쪽)에 멈춘 칸은 그리지 않는다. 움직이는 동안·나가는 동안은 그린다.
            val onScreen by remember(p) { derivedStateOf { p.x.value + p.width.value > 0.5f } }
            if (p.leaving || role != PaneRole.Off || onScreen) {
                Box(
                    Modifier
                        .offset { IntOffset(p.x.value.dp.roundToPx(), 0) }
                        .layout { measurable, constraints ->
                            val w = p.width.value.dp.roundToPx().coerceAtLeast(0)
                            val placeable = measurable.measure(Constraints.fixed(w, constraints.maxHeight))
                            layout(w, constraints.maxHeight) { placeable.place(0, 0) }
                        }
                        .graphicsLayer { alpha = p.alpha.value }
                        // 칸 왼쪽 끝 선: 창 왼쪽 끝에 붙지 않은 칸만(두 칸 사이, 밀려 나가는 칸의 앞).
                        .drawWithContent {
                            drawContent()
                            if (p.x.value > 0.5f) drawRect(line, Offset(-PANE_LINE.toPx(), 0f), Size(PANE_LINE.toPx(), size.height))
                        }
                        .clipToBounds(),
                ) {
                    // 움직이는 동안(경계를 끄는 동안도)은 칸 안 웹뷰가 비킨다(LEADER-1101)
                    val moving by remember(p) { derivedStateOf { p.x.isRunning || p.width.isRunning || p.alpha.isRunning } }
                    CompositionLocalProvider(LocalPaneMoving provides (moving || dragging || role == PaneRole.Off)) { pane(item, role) }
                }
            }
        }

        if (count >= 2 && split && onResize != null) {
            val start by rememberUpdatedState(list)
            val resize by rememberUpdatedState(onResize)
            val resized by rememberUpdatedState(onResizeDone)
            val left = panes[stack[count - 2]]
            Box(
                Modifier
                    .offset { IntOffset(((left?.let { it.x.value + it.width.value } ?: list.value) - PANE_HANDLE_LEFT.value).dp.roundToPx(), 0) }
                    .width(PANE_HANDLE).fillMaxHeight()
                    .pointerHoverIcon(resizeHorizontalCursor)
                    // 누른 자리부터 마우스를 그대로 따라간다(draggable은 처음 몇 px을 버려 경계가 커서보다 뒤처진다).
                    .pointerInput(total) {
                        awaitEachGesture {
                            val down = awaitFirstDown()
                            var w = start
                            dragging = true
                            drag(down.id) { change ->
                                w = clampListPane(w + change.positionChange().x.toDp(), total)
                                resize(w)
                                change.consume()
                            }
                            dragging = false
                            resized()
                        }
                    }
                    .semantics { contentDescription = "두 칸 폭 조절" },
            )
        }
    }
}
