package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalMinimumInteractiveComponentSize
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.layout.layout
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 칩(디자인 시스템 '칩', SDUI `chips`·구성원·역할 화면): 테두리 없는 알약(높이 36dp).
 * 고른 칩은 먹색 반전(`text` 면 + `bg` 글자 + ✓), 안 고른 칩은 `track` 면 + `text` 글자(moonlet #180, UP-165).
 * 파랑(accent)은 주 버튼·링크 몫이라 쓰지 않는다. 다크는 토큰이 뒤집혀 흰 알약 + 검은 글자가 된다.
 * 글자 양옆 안쪽 여백은 Material 기본보다 [ChipTighten]씩 좁다(칩 하나가 8dp 좁아짐 — 브리핑 관점 칩 다섯이 360dp 폰 한 줄에, UP-288 칩 A).
 */
@Composable
fun MoonletChip(selected: Boolean, onClick: () -> Unit, label: String, modifier: Modifier = Modifier, enabled: Boolean = true) {
    val c = MoonletTheme.colors
    // 누르는 칸은 높이만 48dp로 잡는다(줄 사이 간격도 이것이 만든다). 폭까지 48dp로 잡으면 'AI'처럼 짧은 칩이 알약보다 넓은 칸을 차지해
    // 한 줄에 덜 든다(UP-288 칩 A) — 폰은 48dp보다 작은 누름 칸을 누를 때 저절로 48dp까지 넓혀 받는다(Compose 최소 터치 칸).
    CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {
        Chip(selected, onClick, label, modifier.touchRow(ChipTouch), enabled, c)
    }
}

@Composable
private fun Chip(selected: Boolean, onClick: () -> Unit, label: String, modifier: Modifier, enabled: Boolean, c: com.stellaforge.moonlet.ui.theme.MoonletColors) {
    FilterChip(
        selected = selected,
        onClick = onClick,
        label = { Text(label, Modifier.tighten(ChipTighten), fontWeight = FontWeight.SemiBold) },
        // 못 바꾸는 칩(Captain 권한)은 같은 색을 흐리게만 — Material 기본 비활성 색은 고른 칩의 반전을 지운다.
        // 보이는 알약은 36dp, 누르는 칸은 높이 48dp([touchRow]) 가운데.
        modifier = modifier.height(36.dp).alpha(if (enabled) 1f else 0.6f),
        enabled = enabled,
        leadingIcon = if (selected) ({ Icon(MoonletIcons.Check, contentDescription = null, Modifier.size(18.dp)) }) else null,
        shape = CircleShape,
        border = null,
        colors = FilterChipDefaults.filterChipColors(
            containerColor = c.track,
            labelColor = c.text,
            selectedContainerColor = c.text,
            selectedLabelColor = c.bg,
            selectedLeadingIconColor = c.bg,
            disabledContainerColor = c.track,
            // 비활성 글자 색은 고름과 상관없이 하나라 여기서 고른다 — 고른 칩이 c.text 면에 c.text 글자로 사라지지 않게(UX-172)
            disabledLabelColor = if (selected) c.bg else c.text,
            disabledSelectedContainerColor = c.text,
            disabledLeadingIconColor = c.bg,
        ),
    )
}

/** 칩 글자 양옆 안쪽 여백을 Material 기본(글자 칸 8dp + 칩 8dp)에서 줄이는 양(UP-288 칩 A — 각 4dp). */
internal val ChipTighten = 4.dp

/** 칩 누르는 칸 높이(알약 36dp가 그 가운데). */
internal val ChipTouch = 48.dp

/** 높이를 적어도 [min]으로 잡고 안의 것을 세로 가운데에 둔다. 폭은 안의 것 그대로. */
private fun Modifier.touchRow(min: Dp): Modifier = layout { measurable, constraints ->
    val p = measurable.measure(constraints.copy(minHeight = 0))
    val h = maxOf(p.height, min.roundToPx()).coerceIn(constraints.minHeight, constraints.maxHeight)
    layout(p.width, h) { p.place(0, (h - p.height) / 2) }
}

/**
 * 글자를 재는 폭을 양옆 [each]씩 줄여 알린다 — Material FilterChip은 글자 칸 여백을 바꾸는 인자가 없어, 글자가 그 여백 안으로 [each]만큼 들어가 그려진다.
 * 높이·누르는 자리(48dp)·✓·색은 그대로다.
 */
private fun Modifier.tighten(each: Dp): Modifier = layout { measurable, constraints ->
    val px = each.roundToPx()
    val loose = if (constraints.hasBoundedWidth) constraints.copy(minWidth = 0, maxWidth = constraints.maxWidth + px * 2) else constraints.copy(minWidth = 0)
    val p = measurable.measure(loose)
    val w = (p.width - px * 2).coerceAtLeast(0).coerceIn(constraints.minWidth, constraints.maxWidth)
    layout(w, p.height) { p.place(-px, 0) }
}
