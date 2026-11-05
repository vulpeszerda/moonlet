package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.unit.Dp
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.covering
import com.stellaforge.moonlet.ui.common.coveringEdge
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.testTag
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 이 기기에서 Enter가 보내기인지(데스크톱·웹). 폰은 Enter가 줄바꿈이고 보내기 버튼으로 보낸다(설계 AR-30 11.2). */
internal expect val enterSends: Boolean

/** Shift 없는 Enter — [enterSends] 기기에서 보내기. Shift+Enter는 그대로 줄바꿈. */
internal fun isSendKey(event: KeyEvent): Boolean = event.key == Key.Enter && !event.isShiftPressed

/**
 * 입력창 아래 여백 = 떠 있는 탭 바 높이([barInset], 스크롤로 숨으면 그만큼 줄어듦).
 * 키보드 높이는 더하지 않는다: 앱 뿌리(MoonletApp의 safeDrawingPadding)가 이미 본문을 키보드 위에서 끝내고,
 * 키보드가 올라와 있는 동안은 화면 틀이 탭 바를 치운다(PhoneFrame). 예전에는 여기서 키보드 높이를 한 번 더 띄워
 * 입력창과 키보드 사이에 키보드만 한 빈칸이 생겼다(DV-404).
 */
@Composable
internal fun composerBottom(barInset: Dp): Dp {
    val hidden = LocalChromeVisibility.current?.hidden ?: 0f
    return barInset * (1f - hidden)
}

/**
 * 화면 칸 stick_bottom(렌더러 8): 처음 열면 맨 아래를 보이고, 새 내용이 오거나 보이는 칸이 줄면(키보드) 맨 아래로 따라간다.
 * 사용자가 끌어 위로 올려 둔 채 손을 떼면 따라가지 않고, 다시 맨 아래까지 내리면 이어서 따라간다.
 */
@Composable
internal fun StickToBottom(state: LazyListState, body: List<JsonObject>) {
    var follow by remember(state) { mutableStateOf(true) }
    // 스크롤이 멈출 때만 판단한다(내용이 막 늘어난 순간은 "맨 아래 아님"으로 보이므로 그때 판단하면 따라가기가 풀린다).
    LaunchedEffect(state) {
        snapshotFlow { state.isScrollInProgress }.collect { scrolling -> if (!scrolling) follow = !state.canScrollForward }
    }
    val viewport by remember(state) { derivedStateOf { state.layoutInfo.viewportSize.height } }
    LaunchedEffect(state, body, viewport) {
        if (follow && body.isNotEmpty()) state.scrollToItem(body.lastIndex, END_OFFSET)
    }
}

/** 마지막 줄의 끝까지 — 목록은 내용 끝을 넘겨 스크롤하지 않으므로 큰 값을 주면 맨 아래에서 멈춘다. */
private const val END_OFFSET = 1_000_000

/**
 * 화면 맨 아래 고정 입력창(렌더러 8 화면 칸 `composer = {id, placeholder, send, disabled, hint}`).
 * 글은 다른 입력 칸처럼 form[id]에 두고 send 명령과 함께 간다. 빈 글은 보내지 않는다.
 * 렌더러 9 `attach`(image_picker 노드): 입력창 왼쪽 [붙이기] 버튼과 위쪽 고른 파일 줄. 고른 파일은 form[attach.id]로
 * 함께 가고, 파일만 있어도 보낼 수 있다. 고를 수 없는 기기(iOS·웹)는 버튼을 그리지 않는다.
 * [moreBelow](목록 아래에 가려진 대화가 있음)이면 앱 바와 짝으로 칸 전체(아래 여백 포함)에 92% 면 + 위 1dp 선(moonlet #242).
 */
@Composable
internal fun ScreenComposer(
    composer: JsonObject,
    scope: RenderScope,
    modifier: Modifier = Modifier,
    enterToSend: Boolean = enterSends,
    moreBelow: Boolean = false,
) {
    val id = composer.str("id") ?: return
    val enabled = composer.bool("disabled") != true
    val value = scope.form[id]?.text.orEmpty()
    val attach = composer.obj("attach")
    val attached = attach?.let { pickedOf(it, scope) }.orEmpty()
    val pick = attach?.let { rememberNodePicker(it, scope) }
    val canSend = enabled && (value.isNotBlank() || attached.isNotEmpty())
    val send = { if (canSend) scope.onCommands(composer.commands("send")) }
    val c = MoonletTheme.colors
    val layer = if (moreBelow) Modifier.coveringEdge(c.line, lineAtTop = true, fill = c.covering, bleed = ScreenSide) else Modifier
    Column(layer.then(modifier).fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
        composer.str("hint")?.let {
            Text(it, style = MaterialTheme.typography.labelSmall, color = MoonletTheme.colors.textMuted, modifier = Modifier.padding(bottom = Space.XS))
        }
        attach?.let { PickedTiles(it, scope) }
        // 둥근 알약 한 바 안에 [+] · 입력 칸 · [보내기](DV-404, 탭 바 알약과 같은 면·테두리). 여러 줄이 되면 위로 자란다.
        Surface(
            Modifier.fillMaxWidth().heightIn(min = ComposerHeight),
            shape = RoundedCornerShape(ComposerHeight / 2),
            color = c.surfaceRaised,
            contentColor = c.text,
            border = if (c.isDark) BorderStroke(1.dp, c.line) else BorderStroke(1.dp, c.lineStrong),
        ) {
            Row(Modifier.padding(horizontal = Space.XS), verticalAlignment = Alignment.Bottom) {
                if (pick != null && enabled) {
                    val room = attached.size < (attach.int("max") ?: 4)
                    IconButton(onClick = pick, enabled = room, modifier = Modifier.testTag("composer-attach")) {
                        Icon(MoonletIcons.Add, contentDescription = attach.str("label") ?: "파일 붙이기",
                            tint = if (room) c.textMuted else c.textFaint)
                    }
                } else {
                    Spacer(Modifier.width(Space.MD))
                }
                val textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) c.text else c.textFaint)
                BasicTextField(
                    value = value,
                    onValueChange = { scope.onEdit(id, JsonPrimitive(it)) },
                    modifier = Modifier.weight(1f).align(Alignment.CenterVertically).padding(vertical = Space.MD).testTag("composer")
                        .onPreviewKeyEvent {
                            // Shift 없는 Enter는 줄바꿈으로 넘기지 않고(눌림·뗌 모두 먹음) 눌릴 때 한 번 보낸다.
                            if (!enterToSend || !isSendKey(it)) return@onPreviewKeyEvent false
                            if (it.type == KeyEventType.KeyDown) send()
                            true
                        },
                    enabled = enabled,
                    textStyle = textStyle,
                    cursorBrush = SolidColor(c.accent),
                    minLines = 1,
                    maxLines = 6,
                    decorationBox = { field ->
                        Box {
                            // 안내 글은 글자라 text_muted(4.5:1). 막힌 입력만 text_faint로 흐리게 둔다(moonlet #257).
                            if (value.isEmpty()) composer.str("placeholder")?.let {
                                Text(it, style = textStyle, color = if (enabled) c.textMuted else c.textFaint,
                                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                            field()
                        }
                    },
                )
                IconButton(onClick = send, enabled = canSend, modifier = Modifier.testTag("composer-send")) {
                    Icon(MoonletIcons.Send, contentDescription = "보내기", tint = if (canSend) c.accent else c.textFaint)
                }
            }
        }
    }
}

/** 알약 입력 바 한 줄 높이 — 아이콘 버튼(48dp)과 같다. */
private val ComposerHeight = 48.dp
