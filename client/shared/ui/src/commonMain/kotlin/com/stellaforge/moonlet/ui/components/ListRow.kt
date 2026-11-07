package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.TouchTarget
import com.stellaforge.moonlet.ui.theme.keepWords

/**
 * 줄의 좌우 안쪽 여백. 전폭 목록·여백 없는 카드 안에서는 [Inset.PAGE], 이미 안쪽 여백이 있는 카드 안에서는 0 —
 * 여백이 두 번 들어가 글 폭이 줄지 않게 한다(LEADER-585). 카드가 정해 준다.
 */
val LocalListRowSide = compositionLocalOf { Inset.PAGE }

/** 제목은 두 줄까지, 넘치면 말줄임(LEADER-584). */
const val LIST_HEADLINE_LINES = 2

/**
 * 리스트 행·채널 목록(디자인 시스템 '리스트 행', SDUI `list_item`): 앞 아이콘(선택) · 제목·부제 · 뒤 아이콘·버튼(선택).
 * 여백·간격은 모두 [Inset] 토큰에서 온다. [trailingTouch]면 뒤 칸이 48dp 누르는 영역(아이콘 버튼)이라 그 안쪽 여백만큼
 * 줄 끝 여백을 줄여, 아이콘은 다른 줄의 '>'와 같은 선에 서고 버튼 오른쪽에 남는 칸이 없다.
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
    trailingTouch: Boolean = false,
    large: Boolean = false,
    headlineColor: Color = Color.Unspecified,
    headlineDecoration: TextDecoration? = null,
    /** 아래 줄 밑에 한 줄 더 — 찾기로 걸린 글 조각(맞은 곳을 칠한 것, DV-577). */
    excerpt: AnnotatedString? = null,
    onClick: (() -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val side = LocalListRowSide.current
    val end = if (trailing != null && trailingTouch) (side - (TouchTarget - IconSize.L) / 2).coerceAtLeast(0.dp) else side
    var m = if (onClick != null) modifier.clickable(onClick = onClick) else modifier
    m = m.fillMaxWidth().heightIn(min = if (large) 68.dp else RowMinHeight)
    Row(m.padding(start = side, end = end), verticalAlignment = Alignment.CenterVertically) {
        // 앞 칸은 아이콘 크기(20·24dp)가 달라도 늘 24dp 이상 — 줄마다 제목이 한 선에서 시작한다.
        leading?.let {
            Box(Modifier.padding(end = Inset.LEADING_GAP).widthIn(min = IconSize.L), contentAlignment = Alignment.Center) {
                CompositionLocalProvider(LocalContentColor provides c.accent) { it() }
            }
        }
        Column(Modifier.weight(1f).padding(vertical = RowVertical)) {
            overline?.let { Text(it.keepWords(), color = c.textMuted, style = type.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            Text(
                headline.keepWords(), color = if (headlineColor == Color.Unspecified) c.text else headlineColor, style = type.bodyLarge,
                textDecoration = headlineDecoration, maxLines = LIST_HEADLINE_LINES, overflow = TextOverflow.Ellipsis,
            )
            supporting?.let { Text(it.keepWords(), color = c.textMuted, style = type.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis) }
            excerpt?.let {
                Text(it, color = c.text, style = type.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp))
            }
        }
        trailing?.let {
            Box(Modifier.padding(start = Inset.TRAILING_GAP)) { CompositionLocalProvider(LocalContentColor provides c.textMuted) { it() } }
        }
    }
}

/** 한 줄 목록의 최소 높이(Material 목록과 같은 56dp). */
private val RowMinHeight: Dp = 56.dp

/** 글 칸 위·아래 여백 — 두 줄(제목 + 부제) 줄이 Material 두 줄 목록(72dp)과 비슷한 높이가 된다. */
private val RowVertical: Dp = 12.dp
