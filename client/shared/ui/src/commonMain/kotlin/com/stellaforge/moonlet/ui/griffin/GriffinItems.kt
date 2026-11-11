package com.stellaforge.moonlet.ui.griffin

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.DisableSelection
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.griffin.AskCard
import com.stellaforge.moonlet.core.griffin.ChatFile
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.Greeting
import com.stellaforge.moonlet.core.griffin.LiveTurn
import com.stellaforge.moonlet.core.griffin.StateDot
import com.stellaforge.moonlet.core.griffin.TextRun
import com.stellaforge.moonlet.core.griffin.Todo
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.theme.LocalLinkUnderline
import com.stellaforge.moonlet.ui.sdui.WorkingStatus
import com.stellaforge.moonlet.ui.sdui.drawCodeBoxes
import com.stellaforge.moonlet.ui.sdui.linkedTextOf
import com.stellaforge.moonlet.ui.sdui.resolveUrl
import com.stellaforge.moonlet.ui.sdui.richRuns
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/*
 * 네이티브 그리핀 대화의 줄들(LEADER-704). 모양은 지금 SDUI 대화(서버 cc.py chat()·event_node — 렌더러 12, Claude Android 앱 따르기
 * LEADER-470·472)와 같다: 내 말 = 오른쪽 회색 말풍선 · Claude 답 = 바탕 없는 본문 · 도구 실행 = 접힌 한 줄 · 시각 구분선 · 답 아래 복사.
 * 색·간격·글자는 디자인 시스템 토큰만 쓴다(docs/design-system.md).
 */

/** 글 안 링크를 열 때(앱 안 주소면 그 화면, 아니면 브라우저). */
internal typealias OpenLink = (String) -> Unit

/** 데이터 톤 이름 → 글자색(muted · warning · danger). */
@Composable
private fun toneColor(tone: String): Color = when (tone) {
    "warning" -> MoonletTheme.colors.warning
    "danger" -> MoonletTheme.colors.danger
    else -> MoonletTheme.colors.textMuted
}

/** 블록 위 간격 토큰(서버 markdown.doc gap). */
private fun gapOf(name: String) = when (name) {
    "xs" -> Space.XS
    "sm" -> Space.SM
    "md" -> Space.MD
    "lg" -> Space.LG
    "xl" -> Space.XL
    else -> Space.NONE
}

/** 꾸민 글 한 덩이(굵게·기울임·인라인 코드 바탕·링크). SDUI text runs와 같은 그림([richRuns], [drawCodeBoxes]). */
@Composable
internal fun RunsText(
    runs: List<TextRun>,
    style: TextStyle,
    open: OpenLink,
    modifier: Modifier = Modifier,
    color: Color = Color.Unspecified,
    fontWeight: FontWeight? = null,
) {
    val c = MoonletTheme.colors
    val underline = LocalLinkUnderline.current
    val text = remember(runs, c.accent, underline) { richRuns(runs, c.accent, underline, open) }
    val codeBg = MaterialTheme.colorScheme.surfaceContainerHighest
    var layout by remember { mutableStateOf<TextLayoutResult?>(null) }
    Text(text.found(), modifier.drawBehind { layout?.let { drawCodeBoxes(text, it, style.fontSize, codeBg) } }, onTextLayout = { layout = it },
        color = color, style = style, fontWeight = fontWeight)
}

/**
 * Claude 답 본문(서버 markdown.doc 블록). 블록 모양·간격은 SDUI rich 블록(markdown.blocks rich=True)과 같다:
 * 문단 body_large · 제목 headline_small/title_large/title_medium bold · 목록 점·번호 · 코드 블록(복사 버튼) · 인용 · 표 · 가로줄.
 */
@Composable
internal fun DocView(blocks: List<DocBlock>, open: OpenLink, onCopy: (String, String) -> Unit, modifier: Modifier = Modifier) {
    val type = MaterialTheme.typography
    val c = MoonletTheme.colors
    val body = type.bodyLarge
    Column(modifier.fillMaxWidth()) {
        for (b in blocks) {
            val top = Modifier.padding(top = gapOf(b.gap))
            when (b.t) {
                "h" -> RunsText(b.runs, listOf(type.headlineSmall, type.titleLarge, type.titleMedium)[(b.level.coerceIn(1, 3)) - 1], open, top,
                    fontWeight = FontWeight.Bold)
                "li" -> Row(top.fillMaxWidth().padding(start = (16 * b.level).dp), horizontalArrangement = Arrangement.spacedBy(Space.XS)) {
                    Text(b.marker, style = body, color = MaterialTheme.colorScheme.onSurfaceVariant, fontWeight = FontWeight.Bold,
                        modifier = Modifier.width(if (b.marker == "•") 20.dp else 24.dp))
                    RunsText(b.runs, body, open, Modifier.weight(1f))
                }
                "sub" -> RunsText(b.runs, body, open, top.padding(start = b.indent.dp))
                // 코드 줄은 접지 않고 가로로 밀어 본다(LEADER-724 2). [복사]는 밀리지 않는 오른쪽 위
                "code" -> Box(top.fillMaxWidth()) {
                    Row(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerHighest, RoundedCornerShape(Radius.SM))
                        .border(1.dp, c.line, RoundedCornerShape(Radius.SM)).padding(vertical = Space.MD).padding(start = Space.MD, end = Space.SM),
                        horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                        Box(Modifier.weight(1f).horizontalScroll(rememberScrollState()).testTag("code-scroll")) {
                            Text(b.text.found(), style = type.bodyMedium.copy(fontFamily = FontFamily.Monospace), softWrap = false)
                        }
                        b.copy?.let { copied ->
                            DisableSelection {
                                Icon(MoonletIcons.Copy, contentDescription = "코드 복사", tint = c.textMuted,
                                    modifier = Modifier.size(IconSize.M).clickable { onCopy(copied, "코드를 복사했어요") }.testTag("code-copy"))
                            }
                        }
                    }
                }
                "quote" -> RunsText(b.runs, body, open, top.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerHigh,
                    RoundedCornerShape(Radius.SM)).padding(horizontal = Space.MD, vertical = Space.SM), color = MaterialTheme.colorScheme.onSurfaceVariant)
                "table" -> Column(top.fillMaxWidth().border(1.dp, c.line, RoundedCornerShape(Radius.SM))) {
                    Row(Modifier.fillMaxWidth().padding(Space.MD), horizontalArrangement = Arrangement.spacedBy(Space.MD)) {
                        b.head.forEach { RunsText(it, type.bodyMedium, open, Modifier.weight(1f), fontWeight = FontWeight.Bold) }
                    }
                    b.rows.forEach { r ->
                        HorizontalDivider(color = c.line)
                        Row(Modifier.fillMaxWidth().padding(Space.MD), horizontalArrangement = Arrangement.spacedBy(Space.MD)) {
                            r.forEach { RunsText(it, type.bodyMedium, open, Modifier.weight(1f)) }
                        }
                    }
                }
                "rule" -> HorizontalDivider(top)
                else -> RunsText(b.runs, body, open, top)
            }
        }
    }
}

/** 접고 펼치는 시간(LEADER-724 2) — 입력창 펼침(Composer OpenMillis)과 같은 결로 짧게. */
private const val FOLD_MS = 200

/**
 * 접힌 한 줄(도구 실행 묶음 · 진행 띠): 회색 제목 + ›. 누르면 아래를 펼친다. [head]가 있으면 제목 대신 그 줄을 폭 가득.
 * 펼치고 접을 때 아래가 [FOLD_MS] 동안 늘고 줄며 흐려졌다 나타나고, ›는 같은 동안 돈다(LEADER-724 2).
 */
@Composable
internal fun Fold(
    title: String,
    open: Boolean,
    onToggle: () -> Unit,
    modifier: Modifier = Modifier,
    head: (@Composable () -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    val c = MoonletTheme.colors
    val turn by animateFloatAsState(if (open) 90f else 0f, tween(FOLD_MS, easing = FastOutSlowInEasing), label = "fold-chevron")
    Column(modifier.fillMaxWidth()) {
        DisableSelection {
            Row(
                Modifier.then(if (head != null) Modifier.fillMaxWidth() else Modifier).clickable(onClick = onToggle)
                    .padding(vertical = Space.XS).testTag("disclosure"),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (head != null) Box(Modifier.weight(1f)) { head() }
                else Text(title.found(), style = MaterialTheme.typography.bodyMedium, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false))
                Spacer(Modifier.width(Space.XS))
                Icon(MoonletIcons.ChevronRight, contentDescription = if (open) "접기" else "펼치기", tint = c.textMuted,
                    modifier = Modifier.size(18.dp).rotate(turn))
            }
        }
        AnimatedVisibility(
            open,
            enter = expandVertically(tween(FOLD_MS, easing = FastOutSlowInEasing), expandFrom = Alignment.Top) + fadeIn(tween(FOLD_MS)),
            exit = shrinkVertically(tween(FOLD_MS, easing = FastOutSlowInEasing), shrinkTowards = Alignment.Top) + fadeOut(tween(FOLD_MS)),
        ) {
            Column(Modifier.padding(start = if (head != null) 0.dp else Space.SM, top = Space.XS).testTag("fold-body"),
                verticalArrangement = Arrangement.spacedBy(Space.XS)) { content() }
        }
    }
}

/** 작은 회색 글 줄(턴 끝 · 안내 · 답: · 실패). */
@Composable
private fun SmallLine(text: String, tone: String = "muted", maxLines: Int = Int.MAX_VALUE, modifier: Modifier = Modifier) =
    Text(text.keepWords().found(), modifier, style = MaterialTheme.typography.labelSmall, color = toneColor(tone), maxLines = maxLines, overflow = TextOverflow.Ellipsis)

/** 파일 한 줄 + [받기](서명 링크를 브라우저로). */
@Composable
private fun FileLine(label: String, url: String?, open: OpenLink, tone: String = "muted", maxLines: Int = 2) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
        SmallLine(label, tone, maxLines, Modifier.weight(1f))
        url?.let { MoonletButton("받기", { open(it) }, variant = ButtonVariant.TEXT) }
    }
}

/** 작업 목록(✓ 끝 · ▸ 하는 중 · ○ 남음). 끝난 것은 흐리게. 지난 대화는 붙여서, 지금 턴은 다른 줄과 같은 [gap]으로(SDUI와 같다). */
@Composable
internal fun TodoList(items: List<Todo>, gap: Dp = 0.dp) {
    val marks = mapOf("completed" to "✓", "in_progress" to "▸", "pending" to "○")
    Column(verticalArrangement = Arrangement.spacedBy(gap)) {
        items.forEach {
            Text("${marks[it.status] ?: "○"} ${it.text}".keepWords().found(), style = MaterialTheme.typography.bodySmall,
                color = if (it.status == "completed") MoonletTheme.colors.textMuted else Color.Unspecified)
        }
    }
}

/** tf 블록(티켓 카드·답한 결정, LEADER-598): 얇은 테두리 + 모서리 md + 좁은 여백. 면은 칠하지 않는다(내 말풍선과 헷갈리지 않게). */
@Composable
private fun TfBlock(onClick: (() -> Unit)?, content: @Composable () -> Unit) {
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(Radius.MD)).border(1.dp, MoonletTheme.colors.line, RoundedCornerShape(Radius.MD))
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier).padding(horizontal = Space.MD, vertical = Space.SM),
        verticalArrangement = Arrangement.spacedBy(Space.XS),
    ) { content() }
}

/** 티켓 카드(SDUI tf_ticket_card): 윗줄 · 제목 두 줄까지 · 상태 점과 지금 담당. 대화 줄과 이 대화의 tf 지시 화면이 같이 쓴다. */
@Composable
internal fun TfTicketCard(head: String, title: AnnotatedString, state: StateDot?, owner: String?, onClick: (() -> Unit)?) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    TfBlock(onClick) {
        Text(head, style = type.labelSmall, color = c.textMuted)
        Text(title, style = type.bodyMedium, fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis)
        state?.let { st ->
            Row(horizontalArrangement = Arrangement.spacedBy(Space.XS), verticalAlignment = Alignment.CenterVertically) {
                StatusIndicator(st.label, st.tone, StatusStyle.DOT_TEXT)
                owner?.let { Text("· 지금 $it", style = type.labelSmall, color = c.textMuted, maxLines = 1, modifier = Modifier.weight(1f)) }
            }
        }
    }
}

/** 마지막 내 말(글이 있는 user 줄)의 key — 그 아래에만 [복사][다시 보내기] 줄을 둔다(LEADER-742). 대기 말풍선은 [items]에 없다. */
internal fun lastUserKey(items: List<ChatItem>): String? = items.lastOrNull { it.type == "user" && !it.text.isNullOrBlank() }?.key

/** 말풍선 아래 작은 아이콘 하나(답 복사·다시 받기·인용, 내 말 복사·다시 보내기). 못 누를 때는 흐리게. */
@Composable
private fun RowIcon(icon: ImageVector, label: String, enabled: Boolean = true, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    Icon(icon, contentDescription = label, tint = if (enabled) c.textMuted else c.textFaint,
        modifier = Modifier.clip(RoundedCornerShape(Radius.SM)).clickable(enabled = enabled, onClick = onClick).padding(Space.XS).size(IconSize.M))
}

/**
 * 대화 줄 하나. 모르는 종류는 그리지 않는다(서버가 새 종류를 먼저 써도 깨지지 않게).
 * [last]면(마지막 내 말) 말풍선 아래에 [복사][다시 보내기]. 글 고르기는 감싸는 쪽(SelectableText)이 맡는다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ChatRow(item: ChatItem, session: GriffinSession, open: OpenLink, copy: (String, String) -> Unit, last: Boolean = false) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    when (item.type) {
        "time" -> Row(Modifier.fillMaxWidth().padding(vertical = Space.MD), horizontalArrangement = Arrangement.spacedBy(Space.MD),
            verticalAlignment = Alignment.CenterVertically) {
            HorizontalDivider(Modifier.weight(1f), color = c.line)
            Text(item.label, style = type.labelSmall, color = c.textFaint)
            HorizontalDivider(Modifier.weight(1f), color = c.line)
        }
        "user" -> Column(Modifier.fillMaxWidth().padding(start = Space.XXL), horizontalAlignment = Alignment.End) {
            var zoomed by remember { mutableStateOf<ChatFile?>(null) }
            val base = LocalGriffinBase.current
            UserBubble(item, open, base) { zoomed = it }
            val t = item.text
            if (last && !t.isNullOrBlank()) DisableSelection {
                Row(Modifier.testTag("user-actions")) {
                    RowIcon(MoonletIcons.Copy, "복사") { copy(t, "복사했어요") }
                    RowIcon(MoonletIcons.Send, "다시 보내기", enabled = !session.sending) { session.sendAgain(t) }
                }
            }
            zoomed?.let { f -> ImageViewer(resolveUrl(base, f.url!!), f.name, onOriginal = { open(f.url!!) }, onDismiss = { zoomed = null }) }
        }
        "model" -> Text(item.name, style = type.labelMedium, color = c.textMuted)
        "answer" -> DocView(item.doc, open, copy)
        "copy" -> DisableSelection {
            Row {
                item.text?.let { t -> RowIcon(MoonletIcons.Copy, "답 복사") { copy(t, "답을 복사했어요") } }
                if (item.regen) {
                    val busy = session.busy[session.busyKey("regen")] == true
                    RowIcon(MoonletIcons.Refresh, "다시 받기", enabled = !busy) { session.op("regen") }
                }
                item.text?.let { t -> RowIcon(MoonletIcons.Quote, "인용해서 답하기") { session.quote(t) } }
            }
        }
        "tools" -> {
            // 펼친 상태는 화면 상태에 둔다 — 목록 밖으로 스크롤되면 줄의 remember가 지워져 다시 접히던 것(LEADER-724 2). 기기에도 둔다(3)
            val unfolded = session.unfolded[item.key] == true
            Fold(item.title, unfolded, { session.toggleFold(item.key) }) {
                item.lines.forEach { l -> if (l.url != null) FileLine(l.text, l.url, open, l.tone) else SmallLine(l.text, l.tone, if (l.tone == "danger") 3 else 2) }
            }
        }
        "error" -> Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
            Icon(MoonletIcons.Warning, contentDescription = null, tint = c.danger, modifier = Modifier.size(IconSize.S))
            Text(item.text.orEmpty().keepWords().found(), style = type.bodyMedium, color = c.danger, modifier = Modifier.weight(1f))
        }
        "line" -> SmallLine(item.text.orEmpty(), item.tone)
        "file" -> FileLine("📎 ${item.name}", item.url, open)
        "todos" -> TodoList(item.items)
        "tf_ticket" -> DisableSelection {
            TfTicketCard(item.head, item.title.keepWords().found(), item.state, item.owner) { session.perform(item.action) }
        }
        "tf_ask" -> TfAsk(item, session)
        "tf_notice" -> Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
            SmallLine(item.text.orEmpty(), maxLines = 3, modifier = Modifier.weight(1f))
            item.action?.let { MoonletButton("요약해 줘", { session.perform(it) }, variant = ButtonVariant.TEXT) }
        }
    }
}

/** 내 말 말풍선 한 덩이(글 · 사진 · 파일 칩). 사진을 누르면 [onZoom] — 앱 안에서 크게 본다(LEADER-724 2), 브라우저는 그 안 [원본]으로. */
@Composable
private fun UserBubble(item: ChatItem, open: OpenLink, base: String, onZoom: (ChatFile) -> Unit) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    // 회색 면 + 본문 글자색(LEADER-472). 라이트 surface_raised는 바탕과 같은 흰색이라 surface_container_high(LEADER-505)
    Column(Modifier.background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(Radius.LG))
        .padding(horizontal = Space.MD, vertical = Space.SM).testTag("user-bubble"), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
        if (!item.text.isNullOrEmpty()) {
            val underline = LocalLinkUnderline.current
            val shown = remember(item.text, item.links, c.accent) { linkedTextOf(item.text!!, item.links, c.accent, underline, open) }
            Text(shown.found(), style = type.bodyLarge, color = c.text)
        }
        item.files.forEach { f ->
            if (f.image && f.url != null) {
                AsyncImage(resolveUrl(base, f.url!!), contentDescription = f.name, contentScale = ContentScale.Crop,
                    modifier = Modifier.width(120.dp).aspectRatio(1f).clip(RoundedCornerShape(12.dp)).clickable { onZoom(f) }.testTag("bubble-image"))
            } else {
                Row(Modifier.clip(RoundedCornerShape(Radius.MD)).background(c.track).then(if (f.url != null) Modifier.clickable { open(f.url!!) } else Modifier)
                    .padding(horizontal = Space.SM, vertical = Space.XS), horizontalArrangement = Arrangement.spacedBy(Space.SM),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(MoonletIcons.Description, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(IconSize.L))
                    Column(Modifier.weight(1f, fill = false)) {
                        Text(f.name, style = type.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(f.kind, style = type.labelSmall, color = c.textMuted)
                    }
                }
            }
        }
    }
}

private fun PendingSend.chatItem() = ChatItem(key, "user", text = text, files = files.map { ChatFile(it.name, it.mime.substringAfter('/').uppercase()) })

/**
 * 새 세션 화면에서 보내기를 누른 내 말풍선(LEADER-741) — [PendingBubble]과 같은 자리·모양. 세션이 열리면 대화 화면이 같은 말풍선을 이어 그린다.
 * 아직 세션이 없어 말풍선 메뉴는 없다.
 */
@Composable
internal fun SentBubble(p: PendingSend, open: OpenLink) {
    val item = remember(p.key, p.text, p.files) { p.chatItem() }
    Row(Modifier.fillMaxWidth().padding(start = Space.XXL).testTag("pending-bubble"), horizontalArrangement = Arrangement.End) {
        UserBubble(item, open, LocalGriffinBase.current) {}
    }
}

/**
 * 보내자마자 띄운 내 말풍선(LEADER-724 1) — 서버가 준 내 말 줄과 같은 모양. 사진·파일은 이름 칩으로.
 * 보내지 못했으면 아래에 "보내지 못했어요" + [다시 보내기].
 */
@Composable
internal fun PendingBubble(p: PendingSend, session: GriffinSession, open: OpenLink, copy: (String, String) -> Unit) {
    val c = MoonletTheme.colors
    Column(Modifier.fillMaxWidth().testTag("pending-bubble"), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
        val item = remember(p.key, p.text, p.files) { p.chatItem() }
        ChatRow(item, session, open, copy) // 아직 서버에 없는 말 — 다시 보내기는 실패 줄의 [다시 보내기]로
        if (p.failed) DisableSelection {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.SM, Alignment.End), verticalAlignment = Alignment.CenterVertically) {
                Icon(MoonletIcons.Warning, contentDescription = null, tint = c.danger, modifier = Modifier.size(IconSize.S))
                Text("보내지 못했어요", style = MaterialTheme.typography.labelSmall, color = c.danger)
                MoonletButton("다시 보내기", { session.resend(p.key) }, variant = ButtonVariant.TEXT, enabled = !session.sending,
                    modifier = Modifier.testTag("resend"))
            }
        }
    }
}

/** 결정 카드(AR-32 4.5): 답을 기다리면 선택지 버튼 + 코멘트 칸(눈에 띄는 tinted 카드), 답했으면 가벼운 tf 블록 "답함: …". */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TfAsk(item: ChatItem, session: GriffinSession) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val openTicket: @Composable () -> Unit = { MoonletButton("tf에서 보기", { session.perform(item.action) }, variant = ButtonVariant.TEXT) }
    val answered = item.answered
    if (answered != null) {
        DisableSelection {
            TfBlock(null) {
                Text(item.head, style = type.labelSmall, color = c.textMuted)
                Text(item.title.keepWords().found(), style = type.bodyMedium, fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                    Icon(MoonletIcons.CheckCircle, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(IconSize.S))
                    Text(answered.keepWords(), style = type.bodySmall, color = c.textMuted, maxLines = 2, modifier = Modifier.weight(1f))
                    openTicket()
                }
            }
        }
        return
    }
    val noteKey = "tfnote_${item.ticket}"
    MoonletCard(Modifier.fillMaxWidth(), CardVariant.TINTED) {
        Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                Text(item.head, style = type.labelSmall, color = c.textMuted, modifier = Modifier.weight(1f))
                openTicket()
            }
            Text(item.title.keepWords(), style = type.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
            item.question?.let { Text(it.keepWords(), style = type.bodySmall, color = c.textMuted, maxLines = 8, overflow = TextOverflow.Ellipsis) }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                item.choices.forEachIndexed { i, choice ->
                    val args = buildJsonObject {
                        put("node", JsonPrimitive(item.node)); put("ticket", JsonPrimitive(item.ticket)); put("choice", JsonPrimitive(choice))
                        put("note", JsonPrimitive(session.drafts[noteKey].orEmpty()))
                    }
                    MoonletButton(choice, { session.op("tf_answer", args) { session.drafts.remove(noteKey) } },
                        variant = if (i == 0) ButtonVariant.FILLED else ButtonVariant.OUTLINED,
                        loading = session.busy.keys.any { it.startsWith("tf_answer:") && item.ticket in it })
                }
            }
            OutlinedTextField(session.drafts[noteKey].orEmpty(), { session.drafts[noteKey] = it }, Modifier.fillMaxWidth(),
                placeholder = { Text("코멘트(선택)") }, minLines = 3)
            item.needs?.let { Text(it.keepWords(), style = type.labelSmall, color = c.textMuted) }
        }
    }
}

/** 블록 하나의 글자 수(흘려 보일 때 세는 단위). 가로줄은 한 글자로 센다. */
private fun DocBlock.size(): Int = when (t) {
    "code" -> text.length
    "table" -> (head + rows.flatten()).sumOf { cell -> cell.sumOf { it.text.length } }
    "rule" -> 1
    else -> runs.sumOf { it.text.length }
}

private fun List<TextRun>.take(n: Int): List<TextRun> {
    var left = n
    return buildList {
        for (r in this@take) {
            if (left <= 0) break
            add(if (r.text.length <= left) r else r.copy(text = r.text.take(left)))
            left -= r.text.length
        }
    }
}

/** 답 글의 앞 [n]글자만. 걸친 블록은 그 안에서 자르고(표는 통째로), 뒤 블록은 뺀다. */
internal fun List<DocBlock>.firstChars(n: Int): List<DocBlock> {
    var left = n
    return buildList {
        for (b in this@firstChars) {
            if (left <= 0) break
            val size = b.size()
            add(when {
                size <= left || b.t == "table" || b.t == "rule" -> b
                b.t == "code" -> b.copy(text = b.text.take(left))
                else -> b.copy(runs = b.runs.take(left))
            })
            left -= size
        }
    }
}

internal fun List<DocBlock>.chars(): Int = sumOf { it.size() }

/** 새로 붙은 글자를 드러내는 시간. 서버는 쓴 글 전체를 1초쯤마다 다시 준다(엔진 live 0.5초 · 서버 알림 1초, DV-782) — 그동안 이어 흐르게. */
private const val STREAM_MS = 900f

/**
 * 지금 턴 답을 써지는 대로 흘려 보인다(LEADER-724 1): 새 글이 오면 늘어난 글자를 [STREAM_MS] 동안 앞에서부터 조금씩 드러낸다.
 * 화면을 처음 열 때 이미 쓴 글은 바로 다 보이고, 글이 줄면(다시 쓰기) 바로 맞춘다.
 */
@Composable
internal fun streamed(doc: List<DocBlock>): List<DocBlock> {
    val total = remember(doc) { doc.chars() }
    var shown by remember { mutableStateOf(total) }
    LaunchedEffect(total) {
        if (total <= shown) {
            shown = total
            return@LaunchedEffect
        }
        val from = shown
        val start = withFrameMillis { it }
        while (shown < total) {
            val t = withFrameMillis { it } - start
            shown = (from + (total - from) * (t / STREAM_MS).coerceAtMost(1f)).toInt().coerceAtLeast(from + 1).coerceAtMost(total)
        }
    }
    return if (shown >= total) doc else remember(doc, shown) { doc.firstChars(shown) }
}

/** 지금 턴(SDUI live_now): 바탕 없는 답 글 → 작업 목록 → 움직이는 점 + 짧은 상태(또는 멈춘 상태 줄) → 답 끝이면 작업 줄 [멈추기]. */
@Composable
internal fun LiveRows(live: LiveTurn, session: GriffinSession, open: OpenLink, copy: (String, String) -> Unit) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        val doc = streamed(live.doc)
        if (doc.isNotEmpty()) DocView(doc, open, copy)
        if (live.todos.isNotEmpty()) TodoList(live.todos, 12.dp)
        if (live.status.working) WorkingStatus(live.status.text)
        else StatusIndicator(live.status.text, live.status.tone, StatusStyle.DOT_TEXT)
        live.jobs.forEach { j ->
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                SmallLine(j.label, maxLines = 2, modifier = Modifier.weight(1f))
                val args = buildJsonObject { put("job", JsonPrimitive(j.id)) }
                MoonletButton("멈추기", { session.op("stop_job", args) }, variant = ButtonVariant.TEXT,
                    loading = session.busy[session.busyKey("stop_job", args)] == true)
            }
        }
    }
}

/**
 * 답을 기다리는 질문 카드(SDUI ask_card 렌더러 12): 권한은 Claude 앱 권한 카드(제목 · 고정폭 요약 · 세로로 꽉 찬 버튼),
 * 선택지는 버튼 + 직접 쓰기, 첫 쓰기 자리는 worktree/main. 버튼 글·안내 글은 지금 SDUI 화면과 같다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun AskCardView(ask: AskCard, session: GriffinSession) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    fun answer(choice: String) = session.op("answer", buildJsonObject { put("ask", JsonPrimitive(ask.id)); put("choice", JsonPrimitive(choice)) })
    val loading = session.busy.keys.any { it.startsWith("answer:") && "\"ask\":${ask.id}" in it }
    when (ask.kind) {
        "permission" -> MoonletCard(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text("${ask.tool.ifEmpty { "도구" }} 작업을 허용할까요?".keepWords(), style = type.titleSmall)
                if (ask.summary.isNotEmpty()) Text(ask.summary, style = type.bodySmall.copy(fontFamily = FontFamily.Monospace), maxLines = 12,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth().background(c.track, RoundedCornerShape(Radius.MD)).padding(Space.MD))
                MoonletButton("한 번 허용", { answer("allow") }, Modifier.fillMaxWidth(), loading = loading)
                MoonletButton("이 세션 동안 항상 허용", { answer("always") }, Modifier.fillMaxWidth(), variant = ButtonVariant.OUTLINED, enabled = !loading)
                MoonletButton("거부", { answer("deny") }, Modifier.fillMaxWidth(), variant = ButtonVariant.OUTLINED, enabled = !loading)
                Text("항상: 이 세션 안에서 같은 도구·같은 경로는 다시 묻지 않아요. 10분 안에 답이 없으면 거부해요.".keepWords(), style = type.labelSmall, color = c.textMuted)
            }
        }
        "choice" -> MoonletCard(Modifier.fillMaxWidth(), CardVariant.TINTED) {
            Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text(ask.question.ifEmpty { "골라 주세요" }.keepWords(), style = type.titleSmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                    ask.choices.forEach { MoonletButton(it, { answer(it) }, variant = ButtonVariant.OUTLINED, enabled = !loading) }
                }
                val key = "ask_${ask.id}"
                Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(session.drafts[key].orEmpty(), { session.drafts[key] = it }, Modifier.weight(1f), placeholder = { Text("직접 쓰기") }, singleLine = true)
                    MoonletButton("보내기", {
                        val typed = session.drafts[key].orEmpty()
                        session.op("answer", buildJsonObject { put("ask", JsonPrimitive(ask.id)); put("free", JsonPrimitive(1)); put("text", JsonPrimitive(typed)) }) {
                            session.drafts.remove(key)
                        }
                    }, variant = ButtonVariant.TEXT, loading = loading)
                }
            }
        }
        "workspace" -> MoonletCard(Modifier.fillMaxWidth(), CardVariant.TINTED) {
            Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text("첫 파일 쓰기예요. 어디서 작업할까요?".keepWords(), style = type.titleSmall)
                if (ask.summary.isNotEmpty()) Text("${ask.tool} ${ask.summary}".keepWords(), style = type.bodySmall, color = c.textMuted)
                Text("worktree: 따로 브랜치에서 · main: 지금 폴더에서(${ask.note})".keepWords(), style = type.bodySmall, color = c.textMuted)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                    MoonletButton("worktree에서", { answer("worktree") }, loading = loading)
                    MoonletButton("main에서", { answer("main") }, variant = ButtonVariant.OUTLINED, enabled = !loading)
                }
            }
        }
        else -> MoonletCard(Modifier.fillMaxWidth(), CardVariant.TINTED) {
            Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text("답을 기다리는 질문(${ask.kind})", style = type.titleSmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                    ask.choices.forEach { MoonletButton(it, { answer(it) }, variant = ButtonVariant.OUTLINED, enabled = !loading) }
                }
            }
        }
    }
}

/** 보관한 세션 머리: 대화는 그대로 · [다시 시작](같은 Claude Code 세션을 --resume). */
@Composable
internal fun ArchivedCard(session: GriffinSession) {
    MoonletCard(Modifier.fillMaxWidth(), CardVariant.TINTED) {
        Row(Modifier.padding(Space.LG), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
            Icon(MoonletIcons.Archive, contentDescription = null, tint = MoonletTheme.colors.textMuted)
            Text("보관한 세션이에요. 대화는 그대로 남아 있어요.".keepWords(), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
            MoonletButton("다시 시작", { session.op("reopen") }, variant = ButtonVariant.TONAL, icon = MoonletIcons.Unarchive,
                loading = session.busy[session.busyKey("reopen")] == true)
        }
    }
}

/** 빈 대화 가운데 인사말 + 큰 여백(LEADER-470 — Claude 앱의 빈 세션). */
@Composable
internal fun GreetingView(g: Greeting) {
    Column(Modifier.fillMaxWidth().padding(horizontal = Space.LG, vertical = Space.XXL), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        Icon(g.icon?.let(MoonletIcons::named) ?: MoonletIcons.Terminal, contentDescription = null, tint = MoonletTheme.colors.accent,
            modifier = Modifier.size(IconSize.XL))
        Text(g.title.keepWords(), style = MaterialTheme.typography.headlineSmall, textAlign = TextAlign.Center)
        g.note?.let { Text(it.keepWords(), style = MaterialTheme.typography.bodyMedium, color = MoonletTheme.colors.textMuted, textAlign = TextAlign.Center) }
    }
}
