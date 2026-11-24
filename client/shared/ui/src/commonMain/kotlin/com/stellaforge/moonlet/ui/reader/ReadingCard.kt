package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletLinearProgress
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.files.displayName
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import org.jetbrains.compose.resources.decodeToImageBitmap

/**
 * "이어 읽기" 카드(UX-304 2·3절) — '파일' 첫 화면 맨 위(최근 3개)와 '서재'(전부)가 같은 줄을 쓴다.
 * 줄 = 표지(36×48dp, txt는 "TXT" 글자 칸) · 이름 · "맥미니 · 34% · 어제" · 진행 막대(4dp). 꺼진 기기의 줄은 흐리게 + "꺼져 있음" 알약.
 */
@Composable
internal fun ReadingCard(
    records: List<ReadingRecord>,
    offline: (ReadingRecord) -> Boolean,
    cover: (String) -> ByteArray?,
    onOpen: (ReadingRecord) -> Unit,
    modifier: Modifier = Modifier,
    title: String? = "이어 읽기",
    onLong: ((ReadingRecord) -> Unit)? = null,
    footer: (@Composable () -> Unit)? = null,
    now: Long = epochMillis(),
) {
    val c = MoonletTheme.colors
    MoonletCard(modifier.fillMaxWidth().testTag("reading-card"), variant = CardVariant.ELEVATED) {
        title?.let {
            Row(Modifier.fillMaxWidth().padding(horizontal = Inset.PAGE, vertical = Space.MD), verticalAlignment = Alignment.CenterVertically) {
                Icon(MoonletIcons.History, contentDescription = null, tint = c.accent, modifier = Modifier.size(20.dp))
                Text(it, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = c.text, modifier = Modifier.padding(start = Space.SM))
            }
            HorizontalDivider(thickness = 0.5.dp, color = c.line)
        }
        records.forEachIndexed { i, r ->
            if (i > 0) HorizontalDivider(Modifier.padding(start = Inset.PAGE + 36.dp + Space.MD), thickness = 0.5.dp, color = c.line)
            ReadingRow(r, offline(r), cover(r.key), onOpen = { onOpen(r) }, onLong = onLong?.let { f -> { f(r) } }, now = now)
        }
        footer?.invoke()
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ReadingRow(r: ReadingRecord, off: Boolean, cover: ByteArray?, onOpen: () -> Unit, onLong: (() -> Unit)?, now: Long) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    Row(
        Modifier.fillMaxWidth().combinedClickable(onClick = onOpen, onLongClick = onLong).padding(horizontal = Inset.PAGE, vertical = Space.SM)
            .testTag("reading-${r.name}"),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.alpha(if (off) 0.5f else 1f)) { Cover(r, cover) }
        Column(Modifier.weight(1f).padding(start = Space.MD)) {
            Text(displayName(r.name), style = type.bodyMedium, color = if (off) c.textMuted else c.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(r.supporting(now), style = type.labelSmall, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            MoonletLinearProgress(r.progress, Modifier.fillMaxWidth().padding(top = Space.XS).height(4.dp).alpha(if (off) 0.5f else 1f), c.accent)
        }
        if (off) StatusIndicator("꺼져 있음", "idle", modifier = Modifier.padding(start = Space.SM))
    }
}

@Composable
private fun Cover(r: ReadingRecord, cover: ByteArray?) {
    val c = MoonletTheme.colors
    val shape = RoundedCornerShape(4.dp)
    val img = remember(cover) { cover?.let { runCatching { it.decodeToImageBitmap() }.getOrNull() } }
    if (img != null) {
        Image(img, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.size(36.dp, 48.dp).clip(shape))
        return
    }
    val label = when {
        r.kind == KIND_TEXT -> "TXT"
        isBundle(r.name) -> r.name.substringAfterLast('.').uppercase()
        else -> null
    }
    Box(Modifier.size(36.dp, 48.dp).clip(shape).background(c.accentSoft), contentAlignment = Alignment.Center) {
        if (label != null) Text(label, style = type().labelSmall, fontWeight = FontWeight.Bold, color = c.accent)
        else Icon(MoonletIcons.Photo, contentDescription = null, tint = c.accent, modifier = Modifier.size(20.dp))
    }
}

@Composable
private fun type() = MaterialTheme.typography
