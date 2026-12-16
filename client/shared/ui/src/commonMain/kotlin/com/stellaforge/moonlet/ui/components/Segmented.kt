package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.TouchTarget

/**
 * 분할 버튼(디자인 시스템 '분할 버튼', SDUI `chips` style="segmented"): 바탕(track) 안에 칸이 나란히, 고른 칸만 떠 보인다.
 * [options]는 (값, 표시) 목록. 칸이 넓어야 할 때는 [modifier]에 너비를 준다.
 * [small] = 도구 막대용 작은 변형(데스크톱 만화 뷰어 막대, UX-416): 높이 28dp(바깥 2dp 포함) · labelMedium · 칸 폭은 글 폭 + 좌우 SM ·
 * 고른 칸 accentFill 면 + onAccent 글(다크 track 위 surfaceRaised는 대비 약 1.3:1이라). 기본값(false)은 지금 모양 그대로.
 * [enabled] = false: 글을 흐리게(textFaint) 두고 누르지 않는다 — 고른 칸은 그대로 보인다(롤플레이 디렉터 "적극성 ← 자율", DV-14883).
 */
@Composable
fun Segmented(
    options: List<Pair<String, String>>, selected: String?, onSelect: (String) -> Unit, modifier: Modifier = Modifier, small: Boolean = false,
    enabled: Boolean = true,
) {
    val c = MoonletTheme.colors
    val pad = if (small) 2.dp else 3.dp
    Row(modifier.background(c.track, RoundedCornerShape(Radius.MD)).padding(pad)) {
        options.forEach { (value, label) ->
            val on = value == selected
            Box(
                (if (small) Modifier.height(28.dp - pad * 2) else Modifier.weight(1f).heightIn(min = TouchTarget - 6.dp))
                    .clip(RoundedCornerShape(Radius.MD - pad))
                    .background(if (on) (if (small) c.accentFill else c.surfaceRaised) else Color.Transparent)
                    .clickable(enabled = enabled, role = Role.Tab) { onSelect(value) }
                    .padding(horizontal = Space.SM),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    label,
                    style = if (small) MaterialTheme.typography.labelMedium else MaterialTheme.typography.labelLarge,
                    fontWeight = if (on) FontWeight.Bold else FontWeight.SemiBold,
                    color = if (!enabled) c.textFaint else if (on) (if (small) c.onAccent else c.text) else c.textMuted,
                    maxLines = 1,
                )
            }
        }
    }
}
