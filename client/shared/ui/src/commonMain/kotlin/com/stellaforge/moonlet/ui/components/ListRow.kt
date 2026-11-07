package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.keepWords

/**
 * 리스트 행·채널 목록(디자인 시스템 '리스트 행', SDUI `list_item`).
 * [large]면 최소 68dp(할 일 행 — 두 줄 글과 둥근 체크). 글자가 커지면 행도 따라 커진다.
 */
@Composable
fun ListRow(
    headline: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    overline: String? = null,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    large: Boolean = false,
    headlineColor: Color = Color.Unspecified,
    headlineDecoration: TextDecoration? = null,
    /** 아래 줄 밑에 한 줄 더 — 찾기로 걸린 글 조각(맞은 곳을 칠한 것, DV-577). */
    excerpt: AnnotatedString? = null,
    onClick: (() -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    var m = if (onClick != null) modifier.clickable(onClick = onClick) else modifier
    if (large) m = m.heightIn(min = 68.dp)
    val supportingText = supporting?.let { @Composable { Text(it.keepWords(), color = c.textMuted, maxLines = 2, overflow = TextOverflow.Ellipsis) } }
    ListItem(
        headlineContent = { Text(headline.keepWords(), color = headlineColor, textDecoration = headlineDecoration) },
        modifier = m,
        overlineContent = overline?.let { { Text(it.keepWords(), color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis) } },
        supportingContent = if (excerpt == null) supportingText else ({
            Column {
                supportingText?.invoke()
                Text(excerpt, color = c.text, style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 2.dp))
            }
        }),
        leadingContent = leading,
        trailingContent = trailing,
        colors = ListItemDefaults.colors(containerColor = Color.Transparent, headlineColor = c.text, leadingIconColor = c.accent, trailingIconColor = c.textMuted),
    )
}
