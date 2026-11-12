package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.minimumInteractiveComponentSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/**
 * 칩(디자인 시스템 '칩', SDUI `chips`·구성원·역할 화면): 테두리 없는 알약(높이 36dp).
 * 고른 칩은 먹색 반전(`text` 면 + `bg` 글자 + ✓), 안 고른 칩은 `track` 면 + `text` 글자(moonlet #180, UP-165).
 * 파랑(accent)은 주 버튼·링크 몫이라 쓰지 않는다. 다크는 토큰이 뒤집혀 흰 알약 + 검은 글자가 된다.
 */
@Composable
fun MoonletChip(selected: Boolean, onClick: () -> Unit, label: String, modifier: Modifier = Modifier, enabled: Boolean = true) {
    val c = MoonletTheme.colors
    FilterChip(
        selected = selected,
        onClick = onClick,
        label = { Text(label, fontWeight = FontWeight.SemiBold) },
        // 못 바꾸는 칩(Captain 권한)은 같은 색을 흐리게만 — Material 기본 비활성 색은 고른 칩의 반전을 지운다.
        // 보이는 알약은 36dp, 누르는 자리는 48dp(줄 사이 간격도 이것이 만든다).
        modifier = modifier.minimumInteractiveComponentSize().height(36.dp).alpha(if (enabled) 1f else 0.6f),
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
