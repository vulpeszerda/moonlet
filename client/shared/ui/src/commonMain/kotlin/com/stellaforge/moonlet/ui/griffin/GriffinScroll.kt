package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.interaction.DragInteraction
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.unit.Constraints
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.first

/** The layout reserve and the scrolling policy are independent. Layout changes never imply user input. */
internal enum class GriffinScrollMode { Question, Reading, Following }

internal data class TurnRow(val key: String, val offset: Int, val size: Int)

/** Stable lazy item identity across pending → server and live → completed row replacement. */
internal class GriffinTurn {
    val key = "#turn:${kotlin.random.Random.nextLong()}"
    /** First row of this turn, fixed when it is sent. A later server pin (queued or other-device question) joins this turn instead of replacing it. */
    var start: String? = null
    var rows by mutableStateOf<List<TurnRow>>(emptyList())
    var minimum by mutableStateOf(0)
    var contentHeight by mutableStateOf(0)
}

internal data class ConversationRow(val key: String, val index: Int, val offset: Int, val size: Int)

/** Expand the current turn for search, saved positions, pagination and tests. Indices remain lazy-list indices. */
internal fun conversationRows(state: LazyListState, currentTurn: GriffinTurn? = null): List<ConversationRow> =
    state.layoutInfo.visibleItemsInfo.flatMap { item ->
        val turn = currentTurn?.takeIf { it.key == item.key }
        if (turn == null) listOf(ConversationRow(item.key as String, item.index, item.offset, item.size))
        else turn.rows.map { ConversationRow(it.key, item.index, item.offset + it.offset, it.size) }
    }

/** Children and the reserve are measured together: a shrinking answer cannot expose an undersized frame. */
@Composable
internal fun GriffinTurnLayout(scroll: GriffinScroll, turn: GriffinTurn, keys: List<String>, minimum: Int, gap: Int, row: @Composable (String) -> Unit) {
    Layout(content = { keys.forEach { key -> key(key) { Box(Modifier.fillMaxWidth()) { row(key) } } } }) { children, constraints ->
        val measured = children.map { it.measure(constraints.copy(minHeight = 0, maxHeight = Constraints.Infinity)) }
        var y = 0
        val positions = measured.mapIndexed { i, child ->
            TurnRow(keys[i], y, child.height).also { y += child.height + if (i < measured.lastIndex) gap else 0 }
        }
        var correction = scroll.readingCorrection(turn, positions)
        turn.rows = positions
        turn.minimum = minimum
        turn.contentHeight = y
        layout(constraints.maxWidth, maxOf(y, minimum)) {
            // Apply after the parent has committed its measure result, before drawing this frame.
            val pending = correction
            correction = null
            pending?.let { scroll.applyCorrection(it) }
            measured.forEachIndexed { i, child -> child.place(0, positions[i].offset) }
        }
    }
}

@Stable
internal class GriffinScroll(private val list: LazyListState, following: Boolean) {
    var mode by mutableStateOf(if (following) GriffinScrollMode.Following else GriffinScrollMode.Reading)
        private set
    var turn by mutableStateOf<GriffinTurn?>(null)
        private set
    private var operation = 0
    private var armed = false
    private var userMoved by mutableStateOf(false)
    private var reachedEnd = false
    private var dragging by mutableStateOf(false)
    private var navigating by mutableStateOf(false)

    fun arm() {
        armed = true
        userMoved = false
        mode = GriffinScrollMode.Question
        turn = GriffinTurn()
    }

    fun userScroll() {
        mode = GriffinScrollMode.Reading
        userMoved = true
    }

    val connection = object : NestedScrollConnection {
        override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
            if (source == NestedScrollSource.UserInput && available.y != 0f) userScroll()
            return Offset.Zero
        }

        /** Only the user's own movement (drag, wheel, fling) toward the end counts as arriving there; a shrinking answer does not. */
        override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
            val delta = consumed.y + available.y
            if (delta < 0f) reachedEnd = !list.canScrollForward
            else if (delta > 0f) reachedEnd = false
            return Offset.Zero
        }
    }

    suspend fun observeDrag() {
        list.interactionSource.interactions.collect {
            when (it) {
                is DragInteraction.Start -> { dragging = true; userScroll() }
                is DragInteraction.Stop, is DragInteraction.Cancel -> dragging = false
            }
        }
    }

    suspend fun pin(index: Int, lift: Int) {
        if (!armed || index < 0) return
        armed = false
        if (userMoved) return
        move {
            snapshotFlow { list.layoutInfo.visibleItemsInfo.any { it.key == turn?.key } || list.layoutInfo.totalItemsCount > index }.first { it }
            list.animateScrollToItem(index, lift)
        }
    }

    /** Explicit navigation is the only programmatic action that changes reading intent. */
    suspend fun navigate(index: Int, offset: Int, animate: Boolean = true) {
        mode = GriffinScrollMode.Reading
        userMoved = false
        move { if (animate) list.animateScrollToItem(index, offset) else list.scrollToItem(index, offset) }
    }

    suspend fun jump(animate: Boolean = false) {
        userMoved = false
        mode = GriffinScrollMode.Following
        move {
            val last = list.layoutInfo.totalItemsCount - 1
            if (last >= 0) {
                if (animate) list.animateScrollToItem(last, END) else list.scrollToItem(last, END)
            }
        }
        // A short turn has no overflowing answer to follow. Preserve its question position.
        if (mode == GriffinScrollMode.Following && turn?.let { it.contentHeight <= it.minimum } == true) mode = GriffinScrollMode.Question
    }

    private suspend fun move(block: suspend () -> Unit) {
        val mine = ++operation
        navigating = true
        try { block() }
        catch (e: CancellationException) { currentCoroutineContext().ensureActive() }
        finally { if (operation == mine) navigating = false }
    }

    suspend fun restore(index: Int, offset: Int) = move { list.scrollToItem(index, offset) }

    /** Preserve the visible row when preceding rows change height; never cancel a user's active gesture. */
    fun readingCorrection(turn: GriffinTurn, next: List<TurnRow>): Pair<Int, Int>? {
        if (mode != GriffinScrollMode.Reading || navigating || dragging || list.isScrollInProgress || next == turn.rows) return null
        val item = list.layoutInfo.visibleItemsInfo.firstOrNull { it.key == turn.key } ?: return null
        if (item.index != list.firstVisibleItemIndex) return null
        val old = turn.rows.firstOrNull { item.offset + it.offset + it.size > 0 } ?: return null
        val new = next.firstOrNull { it.key == old.key }
            ?: next.getOrNull(turn.rows.indexOf(old).coerceAtMost(next.lastIndex)) ?: return null
        val inside = -item.offset - old.offset
        val retained = if (inside >= 0) inside.coerceAtMost((new.size - 1).coerceAtLeast(0)) else inside
        val desired = new.offset + retained
        return (item.index to desired).takeIf { desired != list.firstVisibleItemScrollOffset }
    }
    fun applyCorrection(target: Pair<Int, Int>) {
        if (list.firstVisibleItemIndex != target.first || list.firstVisibleItemScrollOffset != target.second) {
            list.requestScrollToItem(target.first, target.second)
        }
    }

    val more by derivedStateOf {
        val info = list.layoutInfo
        val tail = info.visibleItemsInfo.lastOrNull() ?: return@derivedStateOf false
        if (tail.index < info.totalItemsCount - 1) true
        else {
            val height = turn?.takeIf { it.key == tail.key }?.contentHeight ?: tail.size
            tail.offset + height > info.viewportEndOffset - info.afterContentPadding + 1
        }
    }

    val jumpShown by derivedStateOf { mode != GriffinScrollMode.Following && more }

    suspend fun update() {
        if (navigating || dragging || list.isScrollInProgress || armed || list.layoutInfo.visibleItemsInfo.isEmpty()) return
        if (mode == GriffinScrollMode.Reading && userMoved) {
            userMoved = false // Consume this gesture even away from the end; a later shrink is not new user intent.
            if (reachedEnd && !list.canScrollForward) mode = if (turn?.let { it.contentHeight <= it.minimum } == true) GriffinScrollMode.Question else GriffinScrollMode.Following
        }
        if (mode == GriffinScrollMode.Following && list.canScrollForward) move {
            list.scrollToItem(list.layoutInfo.totalItemsCount - 1, END)
        }
    }

    /** Include intent as well as geometry so releasing a drag can resume following without a new server update. */
    fun observation(): Any = listOf(list.layoutInfo, list.isScrollInProgress, dragging, navigating, userMoved, mode, turn?.contentHeight)

    companion object { private const val END = 1_000_000 }
}

@Composable
internal fun rememberGriffinScroll(list: LazyListState, startReading: Boolean, provided: GriffinScroll? = null): GriffinScroll {
    val scroll = provided ?: remember(list) { GriffinScroll(list, !startReading) }
    LaunchedEffect(scroll) { scroll.observeDrag() }
    LaunchedEffect(scroll) { snapshotFlow { scroll.observation() }.collect { scroll.update() } }
    return scroll
}

/** Keep old messages from flickering through the translucent header when the question sits just below it. */
internal fun Modifier.veilAboveQuestion(scroll: GriffinScroll, list: LazyListState, top: Float): Modifier = drawWithContent {
    val info = list.layoutInfo
    val question = info.visibleItemsInfo.firstOrNull { it.key == scroll.turn?.key }
    val veil = question != null && question.offset - info.viewportStartOffset >= top - 1 &&
        info.visibleItemsInfo.none { it.index < question.index && it.offset + it.size - info.viewportStartOffset > top + 1 }
    if (veil) clipRect(left = -size.width, top = top, right = size.width * 2, bottom = size.height * 2) { this@drawWithContent.drawContent() }
    else drawContent()
}
