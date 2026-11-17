package com.stellaforge.moonlet.ui.components

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.MutableTransitionState
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.key
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.layout
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 전폭 목록(디자인 시스템 '목록', SDUI `card` variant="list" — 서버 `nodes.list_group`, LEADER-584·585).
 * 카드 테두리·그림자·모서리 없이 줄을 이어 놓고 줄 사이에 얇은 선을 긋는다. 줄 안쪽 여백은 [Inset.PAGE]라
 * 화면 본문에 바로 놓이면([ServerScreen]이 [bleed]로 화면 여백을 걷어 냄) 줄이 화면 가로 끝까지 닿는다.
 */
@Composable
fun ListGroup(rows: List<@Composable () -> Unit>, modifier: Modifier = Modifier) {
    val line = MoonletTheme.colors.line
    Column(modifier) {
        CompositionLocalProvider(LocalListRowSide provides Inset.PAGE) {
            rows.forEachIndexed { i, row ->
                if (i > 0) HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = line)
                row()
            }
        }
    }
}

/**
 * 줄마다 key가 있는 [ListGroup](UX-161 — SDUI `list_group`은 본문 줄 하나라 LazyColumn 항목으로 못 편다).
 * key가 같은 줄은 그대로 두고, 새 줄은 펼쳐지며 나타나고(fadeIn + expandVertically), 빠진 줄은 접히며 사라져
 * 아래 줄이 밀려 올라온다(fadeOut + shrinkVertically) — LazyColumn `animateItem`과 같은 생김·없어짐·밀림을 일반 Column에서 낸다.
 * 처음 그릴 때는 움직이지 않는다. 순서만 바뀐 줄은 미끄러지지 않고 바로 옮긴다(Column에는 자리 움직임이 없다).
 */
@Composable
fun ListGroup(rows: List<Pair<Any, @Composable () -> Unit>>, modifier: Modifier = Modifier, keyed: Boolean) {
    if (!keyed) return ListGroup(rows.map { it.second }, modifier)
    val line = MoonletTheme.colors.line
    Column(modifier) {
        CompositionLocalProvider(LocalListRowSide provides Inset.PAGE) {
            KeyedRows(rows) { HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = line) }
        }
    }
}

/**
 * 줄 key 움직임(UX-161, DV-934 — 전폭 목록·SDUI `column`·`card`가 함께 쓴다): Column 안에서 부른다.
 * key가 같은 줄은 그대로 두고 내용만 바꾸고, 새 줄은 펼쳐지며 나타나고(fadeIn + expandVertically), 빠진 줄은 옛 자리에서
 * 접히며 사라진다(fadeOut + shrinkVertically). 처음 그릴 때는 움직이지 않는다. [between]은 둘째 줄부터 줄 위에 긋는 것(선·간격)으로,
 * 줄과 함께 펼쳐지고 접힌다. 접히는 줄은 눌리지 않는다 — 이미 빠진 것의 버튼([취소] 등)이 다시 가지 않게(issue #603).
 */
@Composable
fun KeyedRows(rows: List<Pair<Any, @Composable () -> Unit>>, between: @Composable () -> Unit = {}) {
    val shown = remember { ShownRows() }
    val entries = shown.merge(rows)
    // 펼침·접힘 목표는 그린 뒤에 바꾼다(그리는 중에 상태를 쓰지 않게)
    SideEffect { entries.forEach { it.visible.targetState = it.wanted } }
    entries.forEachIndexed { i, e ->
        key(e.key) {
            AnimatedVisibility(e.visible, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) {
                Column(if (e.wanted) Modifier else Modifier.blockTouch()) {
                    if (i > 0) between()
                    e.content()
                }
            }
        }
    }
}

/** 안쪽이 받기 전에 누름을 모두 먹는다(접히는 줄). */
private fun Modifier.blockTouch() = pointerInput(Unit) {
    awaitPointerEventScope { while (true) awaitPointerEvent(PointerEventPass.Initial).changes.forEach { it.consume() } }
}

/** [KeyedRows]가 그리는 줄 —빠진 줄([wanted] false)은 접히는 동안 옛 내용으로 남는다. */
private class ShownRow(val key: Any, var content: @Composable () -> Unit, val visible: MutableTransitionState<Boolean>) {
    var wanted = true
}

private class ShownRows {
    private var rows = emptyList<ShownRow>()
    private var first = true

    /**
     * 새 줄 목록에 맞춘다: 남은 줄은 내용만 바꾸고, 새 줄은 접힌 채 넣어 펼치고(처음 그릴 때는 펼친 채), 빠진 줄은 옛 자리
     * (바로 앞 남은 줄 뒤)에 남겨 접는다. 다 접힌 줄은 뺀다. 새 줄 목록의 순서는 그대로 지킨다.
     */
    fun merge(next: List<Pair<Any, @Composable () -> Unit>>): List<ShownRow> {
        val old = rows.associateBy { it.key }
        val keys = next.mapTo(HashSet()) { it.first }
        val fresh = next.map { (k, c) ->
            (old[k]?.also { it.content = c } ?: ShownRow(k, c, MutableTransitionState(first))).also { it.wanted = true }
        }
        first = false
        val out = ArrayList<ShownRow>(fresh.size)
        var at = 0
        for (r in rows) {
            if (r.key in keys) {
                while (at < fresh.size) { val f = fresh[at++]; out += f; if (f.key == r.key) break }
            } else if (r.wanted || !r.visible.isIdle || r.visible.currentState) {
                r.wanted = false
                out += r
            }
        }
        while (at < fresh.size) out += fresh[at++]
        rows = out
        return out
    }
}

/**
 * LazyColumn 안의 전폭 목록(UX-156, DV-877): [ListGroup]과 같은 모양이되 줄 하나 = LazyColumn 항목 하나(key = [key])로 편다.
 * 줄마다 key라 위에 줄이 끼어도 각 줄의 상태가 제자리에 있고, `animateItem`으로 생김(페이드인)·없어짐(페이드아웃)·자리 바뀜(미끄러짐)이 보인다.
 * 줄 사이 0.5dp 구분선은 줄이 위에 직접 긋고(묶음 첫 줄만 빼고), [top]은 묶음 위 간격이다 — LazyColumn `spacedBy`는 줄 사이에도 들어가니 쓰지 않는다.
 */
fun <T> LazyListScope.listGroupItems(rows: List<T>, top: Dp, key: (T) -> Any, row: @Composable (T) -> Unit) =
    itemsIndexed(rows, key = { _, r -> key(r) }) { i, r ->
        Column(Modifier.animateItem().padding(top = if (i == 0) top else 0.dp)) {
            if (i > 0) HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = MoonletTheme.colors.line)
            CompositionLocalProvider(LocalListRowSide provides Inset.PAGE) { row(r) }
        }
    }

/** 부모가 준 좌우 여백 [x]를 걷어 내고 그 폭까지 그린다(전폭 목록·화면 끝까지 닿는 스크롤 목록). */
fun Modifier.bleed(x: Dp): Modifier = layout { measurable, c ->
    val px = x.roundToPx()
    if (!c.hasBoundedWidth) {
        val p = measurable.measure(c)
        return@layout layout(p.width, p.height) { p.place(0, 0) }
    }
    val p = measurable.measure(c.copy(minWidth = c.minWidth + 2 * px, maxWidth = c.maxWidth + 2 * px))
    layout(c.maxWidth, p.height) { p.place(-px, 0) }
}
