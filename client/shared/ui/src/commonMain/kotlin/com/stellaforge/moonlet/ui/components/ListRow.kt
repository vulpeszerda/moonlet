package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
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
import androidx.compose.ui.platform.LocalDensity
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
    /**
     * 앞 칸을 좁은 표시 칸([MarkSlot])으로 — 메일 앱의 안 읽음 점처럼 작은 점·스피너를 제목 첫 줄 가운데에 둔다.
     * [leading]이 없어도 칸을 비워 둬 줄마다 제목이 한 선에서 시작한다(그리핀 세션 목록, LEADER-629).
     */
    mark: Boolean = false,
    onClick: (() -> Unit)? = null,
    /** 제목을 칠한 글로(찾기에서 맞은 글자 — UX-434 4번). 있으면 [headline] 대신 그린다. */
    headlineStyled: AnnotatedString? = null,
    /** 아래 줄 글꼴(기본 bodyMedium). 설정 줄의 작은 설명(labelSmall — 자동 백업, UX-434 #8)에 쓴다. */
    supportingStyle: androidx.compose.ui.text.TextStyle? = null,
    /** 제목 줄 수(기본 [LIST_HEADLINE_LINES]). SDUI `list_item`의 `max_lines` — '바뀐 정책' 기사 제목은 한 줄(DV-17232). */
    headlineLines: Int = LIST_HEADLINE_LINES,
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val side = LocalListRowSide.current
    val end = if (trailing != null && trailingTouch) (side - (TouchTarget - IconSize.L) / 2).coerceAtLeast(0.dp) else side
    var m = if (onClick != null) modifier.clickable(onClick = onClick) else modifier
    m = m.fillMaxWidth().heightIn(min = if (large) 68.dp else RowMinHeight)
    // 표시 칸: 줄 여백을 4dp 줄여 그 자리에 표시를 세운다 — 제목이 30dp에서 시작한다(아이콘 칸이면 52dp)
    val start = if (mark) (side - MarkInset).coerceAtLeast(0.dp) else side
    Row(m.padding(start = start, end = end), verticalAlignment = Alignment.CenterVertically) {
        if (mark) {
            // 제목 첫 줄 높이의 칸 가운데 — 줄 세로 가운데가 아니라 첫 줄에 맞춘다(부제가 있어도 제목 옆에 선다)
            val line = with(LocalDensity.current) { type.bodyLarge.lineHeight.toDp() }
            val top = RowVertical + if (overline != null) with(LocalDensity.current) { type.labelSmall.lineHeight.toDp() } else 0.dp
            Box(
                Modifier.align(Alignment.Top).padding(top = top, end = MarkGap).size(width = MarkSlot, height = line),
                contentAlignment = Alignment.Center,
            ) { leading?.let { CompositionLocalProvider(LocalContentColor provides c.accent) { it() } } }
        } else leading?.let {
            // 앞 칸은 아이콘 크기(20·24dp)가 달라도 늘 24dp 이상 — 줄마다 제목이 한 선에서 시작한다.
            Box(Modifier.padding(end = Inset.LEADING_GAP).widthIn(min = IconSize.L), contentAlignment = Alignment.Center) {
                CompositionLocalProvider(LocalContentColor provides c.accent) { it() }
            }
        }
        Column(Modifier.weight(1f).padding(vertical = RowVertical)) {
            overline?.let { Text(it.keepWords(), color = c.textMuted, style = type.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            if (headlineStyled != null) Text(
                headlineStyled, color = if (headlineColor == Color.Unspecified) c.text else headlineColor, style = type.bodyLarge,
                textDecoration = headlineDecoration, maxLines = headlineLines, overflow = TextOverflow.Ellipsis,
            ) else Text(
                headline.keepWords(), color = if (headlineColor == Color.Unspecified) c.text else headlineColor, style = type.bodyLarge,
                textDecoration = headlineDecoration, maxLines = headlineLines, overflow = TextOverflow.Ellipsis,
            )
            supporting?.let { Text(it.keepWords(), color = c.textMuted, style = supportingStyle ?: type.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis) }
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

/** 표시 칸 폭 — 10dp 점·스피너가 들어가는 자리(LEADER-629). 줄 여백에서 [MarkInset]을 빌리고 제목과 [MarkGap]을 띄운다. */
private val MarkSlot: Dp = 12.dp
private val MarkInset: Dp = 4.dp
private val MarkGap: Dp = 6.dp
