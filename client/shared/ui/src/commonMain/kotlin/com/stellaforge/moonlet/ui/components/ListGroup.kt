package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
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
