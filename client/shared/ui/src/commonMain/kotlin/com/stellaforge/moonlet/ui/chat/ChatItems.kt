package com.stellaforge.moonlet.ui.chat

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
import androidx.compose.foundation.layout.wrapContentSize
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
import androidx.compose.runtime.SideEffect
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
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.chat.AskCard
import com.stellaforge.moonlet.core.chat.ChatFile
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.Greeting
import com.stellaforge.moonlet.core.chat.LiveJob
import com.stellaforge.moonlet.core.chat.LiveTurn
import com.stellaforge.moonlet.core.chat.StateDot
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.core.chat.Todo
import com.stellaforge.moonlet.core.chat.ticked
import kotlin.time.TimeMark
import kotlin.time.TimeSource
import kotlinx.coroutines.delay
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
    Column(modifier.fillMaxWidth()) {
        for (b in blocks) DocBlockView(b, open, onCopy)
    }
}

/** 블록 하나. 따로 떼어, 답을 흘려 보이는 동안 다 보인 블록(같은 인스턴스)은 건너뛰고 늘어나는 블록만 다시 그린다(#602). */
@Composable
private fun DocBlockView(b: DocBlock, open: OpenLink, onCopy: (String, String) -> Unit) {
    val type = MaterialTheme.typography
    val c = MoonletTheme.colors
    val body = type.bodyLarge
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
                            // RowIcon처럼 둥근 누름 면(#813). 둘레 Space.XS만큼 바깥으로 넘쳐 그려, 자리·크기는 그대로다
                            modifier = Modifier.size(IconSize.M).wrapContentSize(unbounded = true)
                                .clip(RoundedCornerShape(Radius.SM)).clickable { onCopy(copied, "코드를 복사했어요") }
                                .padding(Space.XS).size(IconSize.M).testTag("code-copy"))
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
        // 대화 안 UI 블록(렌더러 35, UX-286): 서버가 검사한 노드를 SDUI 렌더러로. 노드가 없으면 대체 글(runs)
        "ui" -> b.node?.let { ChatUiBlock(it, open, onCopy, top) } ?: RunsText(b.runs, body, open, top)
        "ui_wait" -> ChatUiWait(top)
        else -> RunsText(b.runs, body, open, top)
    }
}

/** 접고 펼치는 시간(LEADER-724 2) — 입력창 펼침(Composer OpenMillis)과 같은 결로 짧게. */
private const val FOLD_MS = 200

/**
 * 접힌 한 줄(도구 실행 묶음):회색 제목 + ›. 누르면 아래를 펼친다. [head]가 있으면 제목 대신 그 줄을 폭 가득.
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
                Modifier.then(if (head != null) Modifier.fillMaxWidth() else Modifier).clip(RoundedCornerShape(Radius.SM)).clickable(onClick = onToggle)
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

/** 답 아래 작은 아이콘 하나(답 복사·인용·다시 받기). 못 누를 때는 흐리게. */
@Composable
private fun RowIcon(icon: ImageVector, label: String, enabled: Boolean = true, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    Icon(icon, contentDescription = label, tint = if (enabled) c.textMuted else c.textFaint,
        modifier = Modifier.clip(RoundedCornerShape(Radius.SM)).clickable(enabled = enabled, onClick = onClick).padding(Space.XS).size(IconSize.M))
}

/**
 * 대화 줄 하나. 모르는 종류는 그리지 않는다(서버가 새 종류를 먼저 써도 깨지지 않게).
 * 내 말 아래에는 아이콘 줄이 없다(LEADER-754 — 복사는 끌어 고르기로). 글 고르기는 감싸는 쪽(SelectableText)이 맡는다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ChatRow(item: ChatItem, session: ChatSession, open: OpenLink, copy: (String, String) -> Unit) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    when (item.type) {
        "time" -> Row(Modifier.fillMaxWidth().padding(vertical = Space.MD), horizontalArrangement = Arrangement.spacedBy(Space.MD),
            verticalAlignment = Alignment.CenterVertically) {
            HorizontalDivider(Modifier.weight(1f), color = c.line)
            // 시간 구분 글은 정보라 text_muted(4.5:1 넘음). text_faint는 글자에 쓰지 않는다(moonlet #872).
            Text(item.label, style = type.labelSmall, color = c.textMuted)
            HorizontalDivider(Modifier.weight(1f), color = c.line)
        }
        "user" -> Column(Modifier.fillMaxWidth().padding(start = Space.XXL), horizontalAlignment = Alignment.End) {
            var zoomed by remember { mutableStateOf<ChatFile?>(null) }
            val base = LocalChatBase.current
            // [✎ 수정](LEADER-1228·UX-374 안 C): 말풍선·지시 블록을 짧게 한 번 누르면 아래에 뜬다. 끌어 고르기·사진 확대·링크는 그대로
            val tap = if (session.view?.edit == true) Modifier.tapOnce { session.pick(item.key) } else Modifier
            // 고치는 중인 말은 primary 1dp 테두리
            val mark = if (session.editing?.key == item.key) Modifier.border(1.dp, MaterialTheme.colorScheme.primary, RoundedCornerShape(Radius.LG))
            else Modifier
            // 롤플레이 OOC 지시(UX-371 2절): 대사 말풍선 위 8dp. 지시만 보냈으면 지시 블록만
            item.ooc?.takeIf { it.isNotBlank() }?.let { OocBlock(it, mark.then(tap)) }
            if (item.ooc.isNullOrBlank() || !item.text.isNullOrEmpty() || item.files.isNotEmpty()) {
                if (!item.ooc.isNullOrBlank()) Spacer(Modifier.height(Space.SM))
                UserBubble(item, open, base, mark.then(tap)) { zoomed = it }
            }
            if (session.picked == item.key) DisableSelection {
                Spacer(Modifier.height(Space.XS))
                // 롤플레이는 [✎ 수정] 왼쪽에 [⑂ 여기서 갈라 내기](AR-67 단계 ④, UX 명세 DV-14883 4절) — 같은 꼴, 한 줄
                Row(horizontalArrangement = Arrangement.spacedBy(Space.XS), verticalAlignment = Alignment.CenterVertically) {
                    if (session.view?.branch == true) BranchButton(enabled = !session.editBlocked) { session.branch(item) }
                    EditButton(enabled = !session.editBlocked) { session.startEdit(item) }
                }
            }
            if (session.branching == item.key) DisableSelection {
                Spacer(Modifier.height(Space.XS))
                Text("갈라 내는 중…", style = type.labelMedium, color = c.textMuted,
                    modifier = Modifier.padding(vertical = Space.SM).testTag("branching"))
            }
            zoomed?.let { f -> ImageViewer(resolveUrl(base, f.url!!), f.name, onOriginal = { open(f.url!!) }, onDismiss = { zoomed = null }) }
        }
        "model" -> Text(item.name, style = type.labelMedium, color = c.textMuted)
        "answer" -> {
            // 지금 턴에서 옮겨 온 답 줄은 보이던 데서 이어 흐른다(DV-1101). 다 흐르면 놓아, 나중에 다시 스크롤해 와도 다시 흐르지 않게
            val from = session.handoff?.takeIf { it.first == item.key }?.second
            DocView(if (from == null) item.doc else streamed(item.doc, from) { if (it >= item.doc.chars()) session.handoffDone(item.key) },
                open, copy)
        }
        "copy" -> DisableSelection {
            Row {
                item.text?.let { t -> RowIcon(MoonletIcons.Copy, "답 복사") { copy(t, "답을 복사했어요") } }
                // 답 원문이 아니라 그 답을 가리키는 참조 칩(LEADER-754). 서버가 참조(url·label)를 준 답만
                item.url?.let { url -> RowIcon(MoonletIcons.Quote, "인용해서 답하기") { session.quote(url, item.label) } }
                // 순서는 복사 · 인용 · 다시 받기(집주인 지시 LEADER-773)
                if (item.regen) {
                    val busy = session.busy[session.busyKey("regen")] == true
                    RowIcon(MoonletIcons.Refresh, "다시 받기", enabled = !busy) { session.op("regen") }
                }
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
            // do가 없으면(티켓을 열 수 없는 가족, UX-354) 눌리는 모양도 없다
            TfTicketCard(item.head, item.title.keepWords().found(), item.state, item.owner, item.action?.let { a -> { session.perform(a) } })
        }
        "tf_ask" -> TfAsk(item, session)
        "ask" -> AskRecord(item.question.orEmpty(), item.text.orEmpty(), tinted = false)
        "tf_notice" -> Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
            SmallLine(item.text.orEmpty(), maxLines = 3, modifier = Modifier.weight(1f))
            item.action?.let { MoonletButton("요약해 줘", { session.perform(it) }, variant = ButtonVariant.TEXT) }
        }
    }
}

/**
 * 내 말풍선 아래 [✎ 수정](LEADER-1228·UX-374 안 C): 연필 `IconSize.M` + "수정"(`labelMedium`, `textMuted`), 누르는 칸 높이 40dp.
 * 답을 만드는 중이면 흐리게(`textFaint`) 안 눌린다([다시 받기]와 같다).
 */
@Composable
internal fun EditButton(enabled: Boolean, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    val tint = if (enabled) c.textMuted else c.textFaint
    Row(Modifier.heightIn(min = 40.dp).clip(RoundedCornerShape(Radius.SM)).clickable(enabled = enabled, onClick = onClick)
        .padding(horizontal = Space.XS).testTag("edit-message"),
        horizontalArrangement = Arrangement.spacedBy(Space.XS), verticalAlignment = Alignment.CenterVertically) {
        Icon(MoonletIcons.Edit, contentDescription = null, tint = tint, modifier = Modifier.size(IconSize.M))
        Text("수정", style = MaterialTheme.typography.labelMedium, color = tint)
    }
}

/**
 * 롤플레이 내 말풍선 아래 [⑂ 여기서 갈라 내기](AR-67 단계 ④, UX 명세 DV-14883 4절): [EditButton]과 똑같은 꼴 —
 * 갈래 아이콘 `IconSize.M` + "여기서 갈라 내기"(`labelMedium`, `textMuted`), 누르는 칸 높이 40dp, 바탕색 없음. 답을 만드는 중이면 흐리게.
 */
@Composable
internal fun BranchButton(enabled: Boolean, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    val tint = if (enabled) c.textMuted else c.textFaint
    Row(Modifier.heightIn(min = 40.dp).clip(RoundedCornerShape(Radius.SM)).clickable(enabled = enabled, onClick = onClick)
        .padding(horizontal = Space.XS).testTag("branch-message"),
        horizontalArrangement = Arrangement.spacedBy(Space.XS), verticalAlignment = Alignment.CenterVertically) {
        Icon(MoonletIcons.CallSplit, contentDescription = null, tint = tint, modifier = Modifier.size(IconSize.M))
        Text("여기서 갈라 내기", style = MaterialTheme.typography.labelMedium, color = tint, maxLines = 1, softWrap = false)
    }
}

/**
 * 짧게 한 번 누름만 [onTap](길게 누름은 글 고르기 몫이라 치지 않는다). 안쪽 사진 확대·링크처럼 이미 쓴 누름과 스크롤은 치지 않는다.
 * 쓴 누름은 소비해, 목록의 "다른 곳 누름"(닫기)이 같은 누름을 다시 보지 않게 한다.
 */
internal fun Modifier.tapOnce(onTap: () -> Unit): Modifier = pointerInput(onTap) {
    awaitEachGesture {
        awaitFirstDown(requireUnconsumed = false)
        val up = withTimeoutOrNull(viewConfiguration.longPressTimeoutMillis) { waitForUpOrCancellation() }
        if (up != null) {
            up.consume()
            onTap()
        }
    }
}

/** 내 말 말풍선 한 덩이(글 · 사진 · 파일 칩). 사진을 누르면 [onZoom] — 앱 안에서 크게 본다(LEADER-724 2), 브라우저는 그 안 [원본]으로. */
@Composable
private fun UserBubble(item: ChatItem, open: OpenLink, base: String, modifier: Modifier = Modifier, onZoom: (ChatFile) -> Unit) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    // 회색 면 + 본문 글자색(LEADER-472). 라이트 surface_raised는 바탕과 같은 흰색이라 surface_container_high(LEADER-505)
    Column(modifier.background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(Radius.LG))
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

/**
 * OOC 지시 블록(UX-371 2절): 바탕 없음 · 1dp 점선 테두리 `text_muted` · 머리 글 12sp `text_muted` "OOC · 지시" · 본문 15sp `text`.
 * 대사 말풍선(회색 면)과 다르게 보여, 캐릭터 밖에서 한 말임을 안다.
 */
@Composable
internal fun OocBlock(text: String, modifier: Modifier = Modifier) {
    val c = MoonletTheme.colors
    val shape = RoundedCornerShape(Radius.LG)
    Column(
        modifier.drawBehind {
            val r = Radius.LG.toPx()
            val w = 1.dp.toPx()
            drawRoundRect(c.textMuted, topLeft = Offset(w / 2, w / 2), size = Size(size.width - w, size.height - w),
                cornerRadius = CornerRadius(r, r), style = Stroke(w, pathEffect = PathEffect.dashPathEffect(floatArrayOf(5.dp.toPx(), 3.dp.toPx()))))
        }.clip(shape).padding(horizontal = Space.MD, vertical = Space.SM).testTag("ooc-block"),
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text("OOC · 지시", fontSize = 12.sp, lineHeight = 16.sp, color = c.textMuted)
        Text(text.found(), style = MaterialTheme.typography.bodyLarge.copy(fontSize = 15.sp), color = c.text)
    }
}

private fun PendingSend.chatItem() = ChatItem(key, "user", text = text, files = files.map { ChatFile(it.name, it.mime.substringAfter('/').uppercase()) },
    ooc = ooc.ifEmpty { null })

/**
 * 새 세션 화면에서 보내기를 누른 내 말풍선(LEADER-741) — [PendingBubble]과 같은 자리·모양. 세션이 열리면 대화 화면이 같은 말풍선을 이어 그린다.
 * 아직 세션이 없어 말풍선 메뉴는 없다.
 */
@Composable
internal fun SentBubble(p: PendingSend, open: OpenLink) {
    val item = remember(p.key, p.text, p.files) { p.chatItem() }
    Row(Modifier.fillMaxWidth().padding(start = Space.XXL).testTag("pending-bubble"), horizontalArrangement = Arrangement.End) {
        UserBubble(item, open, LocalChatBase.current) {}
    }
}

/**
 * 보내자마자 띄운 내 말풍선(LEADER-724 1) — 서버가 준 내 말 줄과 같은 모양. 사진·파일은 이름 칩으로.
 * 보내지 못했으면 아래에 "보내지 못했어요" + [다시 보내기].
 */
@Composable
internal fun PendingBubble(p: PendingSend, session: ChatSession, open: OpenLink, copy: (String, String) -> Unit) {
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

/**
 * 결정 기록 카드(LEADER-920 안 B): 버튼·코멘트 칸 없이 번호 · 질문(제목) · 상태 한 줄 12sp. 답은 맨 아래 답하기 입력창에서([TfAnswerBar]).
 * 열린 결정은 TINTED "아래 입력창에서 답해요" — X로 입력창을 닫았으면 이 카드를 눌러 다시 연다. 답했으면 가벼운 tf 블록 "답함: …".
 * 옛 서버(칩을 주지 않음)는 지금까지의 카드 안 버튼 + 코멘트 칸.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TfAsk(item: ChatItem, session: ChatSession) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val openTicket: @Composable () -> Unit = { MoonletButton("tf에서 보기", { session.perform(item.action) }, variant = ButtonVariant.TEXT) }
    val answered = item.answered
    if (answered == null && item.inComposer) {
        val closed = item.ticket in session.tfClosed
        // 누르기는 카드 onClick으로 — 리플이 카드 모서리를 따른다(#813). 입력창이 열려 있으면 누를 것이 없다
        MoonletCard(Modifier.fillMaxWidth().testTag("tf-ask-record"), CardVariant.TINTED,
            onClick = if (closed) { { session.tfClosed.remove(item.ticket); Unit } } else null) {
            Column(Modifier.padding(start = Space.LG, end = Space.SM, top = Space.XS, bottom = Space.MD), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                    Text(item.head, style = type.labelSmall, color = c.textMuted, modifier = Modifier.weight(1f))
                    openTicket()
                }
                Text(item.title.keepWords().found(), style = type.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(if (closed) TF_ASK_REOPEN else ASK_BELOW, style = type.labelMedium, color = c.textMuted)
            }
        }
        return
    }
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
                item.choices.forEach { choice ->
                    val args = buildJsonObject {
                        put("node", JsonPrimitive(item.node)); put("ticket", JsonPrimitive(item.ticket)); put("choice", JsonPrimitive(choice))
                        put("note", JsonPrimitive(session.drafts[noteKey].orEmpty()))
                    }
                    MoonletButton(choice, { session.op("tf_answer", args) { session.drafts.remove(noteKey) } },
                        // 첫 번째라서가 아니라 추천 안만 채운다(LEADER-920)
                        variant = if (choice.endsWith(" (추천)")) ButtonVariant.FILLED else ButtonVariant.OUTLINED,
                        loading = session.busy.keys.any { it.startsWith("tf_answer:") && item.ticket in it })
                }
            }
            OutlinedTextField(session.drafts[noteKey].orEmpty(), { session.drafts[noteKey] = it }, Modifier.fillMaxWidth(),
                placeholder = { Text("코멘트(선택)") }, minLines = 3)
            item.needs?.let { Text(it.keepWords(), style = type.labelSmall, color = c.textMuted) }
        }
    }
}

/**
 * 블록 하나의 글자 수(흘려 보일 때 세는 단위). 가로줄과 표는 한 글자로 센다 — 표는 통째로 드러나니,
 * 안의 글자를 세면 표가 다 보인 뒤에도 그만큼 다음 글이 멈춘다(DV-1101). UI 블록(ui·ui_wait)도 통째로 드러나니 한 글자.
 */
private fun DocBlock.size(): Int = when (t) {
    "code" -> text.length
    in WHOLE -> 1
    else -> runs.sumOf { it.text.length }
}

/** 흘려 보일 때 자르지 않고 통째로 드러내는 블록. */
private val WHOLE = setOf("table", "rule", "ui", "ui_wait")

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

/** 블록마다 시작 글자 위치(앞 블록 글자 수의 합). 마지막 칸은 전체 글자 수. */
internal fun List<DocBlock>.starts(): IntArray {
    val at = IntArray(size + 1)
    forEachIndexed { i, b -> at[i + 1] = at[i] + b.size() }
    return at
}

/**
 * 답 글의 앞 [n]글자만. 걸친 블록은 그 안에서 자르고(표는 통째로), 뒤 블록은 뺀다.
 * 다 보이는 블록은 같은 인스턴스 그대로 둬 DocView가 다시 그리지 않게 하고, [starts]로 걸친 블록만 찾는다(#602 — 프레임마다 앞에서부터 세지 않게).
 */
internal fun List<DocBlock>.firstChars(n: Int, starts: IntArray = starts()): List<DocBlock> {
    // 시작이 n보다 앞인 블록 수(starts는 늘기만 한다)
    var lo = 0
    var hi = size
    while (lo < hi) {
        val mid = (lo + hi) ushr 1
        if (starts[mid] < n) lo = mid + 1 else hi = mid
    }
    if (lo == 0) return emptyList()
    val b = this[lo - 1]
    if (starts[lo] <= n || b.t in WHOLE) return if (lo == size) this else subList(0, lo)
    val left = n - starts[lo - 1]
    return subList(0, lo - 1) + if (b.t == "code") b.copy(text = b.text.take(left)) else b.copy(runs = b.runs.take(left))
}

internal fun List<DocBlock>.chars(): Int = sumOf { it.size() }

/** 기본으로 흘리는 속도(초당 글자). 읽는 속도보다 넉넉히 빠르고, Claude가 쓰는 속도보다 느리지 않게. */
internal const val STREAM_CPS = 40f

/**
 * 밀린 글자를 따라잡는 시간(초). 밀린 글자가 [STREAM_CPS] × 이 값을 넘으면 그 양에 비례해 빨라진다(밀린 글자 ÷ 이 값).
 * 서버는 쓴 글 전체를 1~1.5초마다 다시 준다(엔진 live 0.5초 · 서버 알림 1초, DV-782) — 다음 갱신 전에 다 드러내고 멈추지 않게 그보다 길게.
 */
private const val CATCHUP_S = 1.5f

/**
 * 지금 턴 답을 써지는 대로 흘려 보인다(LEADER-724 1): 새 글이 오면 늘어난 글자를 앞에서부터 일정한 속도로 드러낸다(DV-1101 —
 * 덩어리 크기·갱신 간격에 끌려가지 않게). 밀린 글자가 많을 때만 [CATCHUP_S]에 맞춰 빨라진다.
 * 화면을 처음 열 때 이미 쓴 글은 바로 다 보이고([from]이 있으면 그 글자부터 이어 흐른다), 글이 줄면(다시 쓰기) 바로 맞춘다.
 * [onShown]은 보인 글자 수를 받는다(턴이 끝나 답 줄로 옮겨 갈 때 이어 흐르게).
 */
@Composable
internal fun streamed(doc: List<DocBlock>, from: Int? = null, onShown: ((Int) -> Unit)? = null): List<DocBlock> {
    val starts = remember(doc) { doc.starts() }
    val total = starts.last()
    var shown by remember { mutableStateOf(from?.coerceAtMost(total) ?: total) }
    LaunchedEffect(total) {
        if (total <= shown) {
            shown = total
            return@LaunchedEffect
        }
        var pos = shown.toFloat()
        var last = withFrameMillis { it }
        while (shown < total) {
            val now = withFrameMillis { it }
            val rate = maxOf(STREAM_CPS, (total - pos) / CATCHUP_S)
            pos = (pos + rate * (now - last) / 1000f).coerceAtMost(total.toFloat())
            last = now
            shown = pos.toInt()
        }
    }
    if (onShown != null) SideEffect { onShown(shown) }
    return if (shown >= total) doc else remember(doc, shown) { doc.firstChars(shown, starts) }
}

/**
 * 경과가 1초마다 오르는 글(DV-1706): 서버가 준 [elapsed]초에 받은 뒤 지난 초를 제 시계(단조 시계)로 더해 [tpl]을 채운다.
 * 서버 시계와 맞출 필요가 없다. 새 데이터가 오면 그 값에서 다시 센다. [tpl]이 없으면(옛 서버) [text] 그대로.
 */
@Composable
internal fun ticking(text: String, tpl: String?, elapsed: Int?, since: ((String, Int) -> TimeMark)? = null): String {
    if (tpl == null || elapsed == null) return text
    // 받은 시각은 줄 밖([since], 보통 ChatSession.tickSince)에서 — 줄이 다시 만들어져도 이어 센다(DV-22136)
    val mark = remember(tpl, elapsed) { since?.invoke(tpl, elapsed) ?: TimeSource.Monotonic.markNow() }
    var plus by remember(mark) { mutableStateOf(mark.elapsedNow().inWholeSeconds) }
    LaunchedEffect(mark) {
        while (true) {
            val ms = mark.elapsedNow().inWholeMilliseconds
            plus = ms / 1000
            delay(1000 - ms % 1000)
        }
    }
    return ticked(text, tpl, elapsed, plus)
}

/** 지금 턴 상태 줄 경과의 받은 시각 키([ChatSession.tickSince]). */
internal const val TICK_STATUS = "status"

/** 작업 줄 [j] 경과의 받은 시각 키. */
internal fun tickKey(j: LiveJob): String = "job:${j.id}"

/** 지금 턴(SDUI live_now): 바탕 없는 답 글 → 작업 목록 → 움직이는 점 + 짧은 상태(또는 멈춘 상태 줄) → 답 끝이면 작업 줄 [멈추기]. */
@Composable
internal fun LiveRows(live: LiveTurn, session: ChatSession, open: OpenLink, copy: (String, String) -> Unit) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        val doc = streamed(live.doc) { session.liveShown = it }
        if (doc.isNotEmpty()) DocView(doc, open, copy)
        if (live.todos.isNotEmpty()) TodoList(live.todos, 12.dp)
        val st = live.status
        val stText = ticking(st.text, st.tpl, st.elapsed) { t, e -> session.tickSince(TICK_STATUS, t, e) }
        if (st.working) WorkingStatus(stText)
        else StatusIndicator(stText, st.tone, StatusStyle.DOT_TEXT)
        live.jobs.forEach { j ->
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                SmallLine(ticking(j.label, j.tpl, j.elapsed) { t, e -> session.tickSince(tickKey(j), t, e) }, maxLines = 2, modifier = Modifier.weight(1f))
                val args = buildJsonObject { put("job", JsonPrimitive(j.id)) }
                MoonletButton("멈추기", { session.op("stop_job", args) }, variant = ButtonVariant.TEXT,
                    loading = session.busy[session.busyKey("stop_job", args)] == true)
            }
        }
    }
}

/** 열린 질문 기록 카드의 상태 줄 — 답은 맨 아래 답하기 입력창에서(issue #621). */
internal const val ASK_BELOW = "아래 입력창에서 답해요"

/** X로 닫은 결정 기록 카드의 상태 줄 — 누르면 맨 아래 답하기 입력창이 다시 열린다(LEADER-920). */
internal const val TF_ASK_REOPEN = "눌러서 아래 입력창에서 답해요"

/** 맨 아래 답하기 입력창에서 답하는 결정(LEADER-920) — 서버가 칩을 준 열린 결정. 옛 서버는 칩이 없어 카드 안 버튼으로. */
internal val ChatItem.inComposer: Boolean get() = type == "tf_ask" && answered == null && (chips.isNotEmpty() || free != null)

/** 맨 아래 답하기 입력창에서 답하는 질문(issue #621). 그 밖(옛 작업 위치 질문)은 대화 안 카드의 버튼으로. */
internal val AskCard.inComposer: Boolean get() = kind == "choice" || kind == "permission"

/** 질문 글 — 서버가 지어 준 글(옛 서버는 허락 질문에 비워 둔다). */
internal val AskCard.questionText: String
    get() = question.ifEmpty { if (kind == "permission") "${tool.ifEmpty { "도구" }} 작업을 허용할까요?" else "골라 주세요" }

/**
 * 대화 안 질문 기록 카드(issue #621): 버튼·입력 칸 없이 질문 글 + 상태 한 줄(12sp).
 * 열린 선택지는 TINTED("아래 입력창에서 답해요"), 허락·닫힌 질문(고른 답 또는 "답하지 않음")은 기본 면.
 */
@Composable
internal fun AskRecord(question: String, note: String, tinted: Boolean, modifier: Modifier = Modifier) {
    MoonletCard(modifier.fillMaxWidth(), if (tinted) CardVariant.TINTED else CardVariant.FILLED) {
        Column(Modifier.padding(horizontal = Space.LG, vertical = Space.MD), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
            Text(question.keepWords().found(), style = MaterialTheme.typography.titleSmall,
                color = if (tinted) MoonletTheme.colors.text else MoonletTheme.colors.textMuted)
            Text(note.keepWords().found(), style = MaterialTheme.typography.labelMedium, color = MoonletTheme.colors.textMuted)
        }
    }
}

/**
 * 답을 기다리는 질문 카드. 선택지·허락은 맨 아래 답하기 입력창에서 답하므로 여기서는 기록 카드만(issue #621).
 * 첫 쓰기 자리(worktree/main — 엔진이 이제 묻지 않는다, LEADER-604)와 모르는 종류는 지금처럼 카드 안 버튼으로.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun AskCardView(ask: AskCard, session: ChatSession, onAnswer: () -> Unit = {}) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    fun answer(choice: String) {
        onAnswer() // 답을 따라 맨 아래로 내려가지 않게(LEADER-1477)
        session.op("answer", buildJsonObject { put("ask", JsonPrimitive(ask.id)); put("choice", JsonPrimitive(choice)) })
    }
    val loading = session.busy.keys.any { it.startsWith("answer:") && "\"ask\":${ask.id}" in it }
    when (ask.kind) {
        "permission", "choice" -> AskRecord(ask.questionText, ASK_BELOW, tinted = ask.kind == "choice")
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
internal fun ArchivedCard(session: ChatSession) {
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
