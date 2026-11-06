package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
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
import com.stellaforge.moonlet.ui.common.safeBottom
import com.stellaforge.moonlet.ui.components.RoundIconButton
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
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.focus.FocusManager
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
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
 * 탭 바가 숨어도 내비게이션 바·홈 인디케이터([safeBottom]) 밑으로는 내려가지 않는다(DV-481 edge-to-edge).
 */
@Composable
internal fun composerBottom(barInset: Dp): Dp {
    val hidden = LocalChromeVisibility.current?.hidden ?: 0f
    return maxOf(barInset * (1f - hidden), safeBottom)
}

/** stick_bottom 화면의 따라가기 상태. [follow]가 꺼지면(위로 올려 읽는 중) "맨 아래로" 버튼을 보인다. */
@Stable
internal class StickBottom(private val state: LazyListState) {
    var follow by mutableStateOf(true)

    /** 맨 아래로 내리고 다시 따라간다("맨 아래로" 버튼). */
    suspend fun jump() {
        follow = true
        state.scrollToEnd()
    }
}

/**
 * 화면 칸 stick_bottom(렌더러 8): 처음 열면 맨 아래를 보이고, 새 내용이 오거나 줄 높이가 늦게 바뀌거나 보이는 칸이 줄면(키보드)
 * 맨 아래로 따라간다. 사용자가 위로 올리면 따라가지 않고, 다시 맨 아래까지 내리면 이어서 따라간다.
 *
 * 판단은 스크롤 위치(첫 줄 번호·어긋남)가 움직였는지로 한다. 목록은 첫 줄을 붙잡고 있어서 내용이 늘거나 칸이 줄면 위치는 그대로
 * "아래가 남음"만 생기고, 사용자가 올리면 위치가 움직인다. 예전에는 "스크롤이 멈춤" 신호의 첫 값으로 판단했는데, 폰에서는 그 첫 값이
 * 긴 대화를 맨 위에 처음 배치한 뒤에 와서 "맨 아래 아님 = 사용자가 올림"으로 읽혀 따라가기가 꺼졌다 — 그래서 들어가면 맨 위였다(DV-431).
 */
@Composable
internal fun rememberStickBottom(state: LazyListState): StickBottom {
    val stick = remember(state) { StickBottom(state) }
    LaunchedEffect(stick) {
        var seen: Pair<Int, Int>? = null // 마지막으로 본 위치. 처음 값은 "움직임"이 아니다
        snapshotFlow { state.spot() }
            .collect { (index, offset, behind, scrolling) ->
                val moved = seen != null && seen != index to offset
                seen = index to offset
                when {
                    !behind -> stick.follow = true
                    moved -> stick.follow = false
                    // 손가락이 닿아 있는 등 다른 스크롤이 도는 중이면 끼어들지 않는다(그 스크롤이 끝나면 다시 판단).
                    stick.follow && !scrolling -> try {
                        state.scrollToEnd()
                        seen = state.spot().let { it.index to it.offset } // 내가 옮긴 것은 "움직임"이 아니다
                    } catch (e: CancellationException) {
                        currentCoroutineContext().ensureActive() // 사용자 스크롤이 끼어들어 끊긴 것이면 계속 지켜본다
                    }
                }
            }
    }
    return stick
}

/** 따라가기가 보는 값: 위치(첫 줄 번호·어긋남) · 아래가 남았나 · 스크롤이 도는 중인가. */
private data class Spot(val index: Int, val offset: Int, val behind: Boolean, val scrolling: Boolean)

/**
 * 위치는 마지막 배치 결과(layoutInfo)에서 읽는다 — canScrollForward와 같은 때 바뀐다.
 * firstVisibleItemIndex는 scrollToItem을 부르는 즉시 바뀌어, 새 배치 전의 "아래 남음"과 짝이 어긋난다.
 */
private fun LazyListState.spot(): Spot {
    val first = layoutInfo.visibleItemsInfo.firstOrNull()
    return Spot(first?.index ?: 0, first?.offset ?: 0, canScrollForward, isScrollInProgress)
}

private suspend fun LazyListState.scrollToEnd() {
    val last = layoutInfo.totalItemsCount - 1
    if (last >= 0) scrollToItem(last, END_OFFSET)
}

/** "맨 아래로" 버튼 — 위로 올려 읽는 동안 목록 아래 가운데에 뜬다(DV-431). */
@Composable
internal fun JumpToBottom(onClick: () -> Unit, modifier: Modifier = Modifier) =
    RoundIconButton(MoonletIcons.ArrowDown, "맨 아래로", onClick, modifier.testTag("jump-to-bottom"), floating = true, iconSize = 20.dp)

/** 마지막 줄의 끝까지 — 목록은 내용 끝을 넘겨 스크롤하지 않으므로 큰 값을 주면 맨 아래에서 멈춘다. */
private const val END_OFFSET = 1_000_000

/**
 * 화면 맨 아래 고정 입력창(렌더러 8 화면 칸 `composer = {id, placeholder, send, disabled, hint}`).
 * 글은 다른 입력 칸처럼 form[id]에 두고 send 명령과 함께 간다. 빈 글은 보내지 않는다.
 * 렌더러 9 `attach`(image_picker 노드): 입력창 왼쪽 [붙이기] 버튼과 위쪽 고른 파일 줄. 고른 파일은 form[attach.id]로
 * 함께 가고, 파일만 있어도 보낼 수 있다. 고를 수 없는 기기(iOS·웹)는 버튼을 그리지 않는다.
 * [moreBelow](목록 아래에 가려진 대화가 있음)이면 앱 바와 짝으로 입력 줄에 92% 면 + 위 1dp 선(moonlet #242). 아래 여백(내비게이션 바 몫)은 덮지 않는다(DV-494).
 */
@Composable
internal fun ScreenComposer(
    composer: JsonObject,
    scope: RenderScope,
    modifier: Modifier = Modifier,
    enterToSend: Boolean = enterSends,
    moreBelow: Boolean = false,
) {
    if (composer.str("style") == "card") return CardComposer(composer, scope, modifier, enterToSend)
    val id = composer.str("id") ?: return
    val enabled = composer.bool("disabled") != true
    val value = scope.form[id]?.text.orEmpty()
    val attach = composer.obj("attach")
    val attached = attach?.let { pickedOf(it, scope) }.orEmpty()
    val pick = attach?.let { rememberNodePicker(it, scope) }
    val canSend = enabled && (value.isNotBlank() || attached.isNotEmpty())
    val press = rememberPress(scope)
    val send = { if (canSend) press.click(composer.commands("send")) }
    val c = MoonletTheme.colors
    // 면 + 선(#242)은 입력 줄에만 깐다. 바깥 아래 여백(탭 바·내비게이션 바 몫, [modifier]의 padding)은 덮지 않아
    // 제스처 바 자리로 뒤의 대화가 보인다(DV-494).
    val layer = if (moreBelow) Modifier.coveringEdge(c.line, lineAtTop = true, fill = c.covering, bleed = ScreenSide) else Modifier
    Column(modifier.then(layer).fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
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
                IconButton(onClick = send, enabled = canSend || press.busy, modifier = Modifier.testTag("composer-send")) {
                    if (press.busy) CircularProgressIndicator(Modifier.size(20.dp), color = c.accent, strokeWidth = 2.dp)
                    else Icon(MoonletIcons.Send, contentDescription = "보내기", tint = if (canSend) c.accent else c.textFaint)
                }
            }
        }
    }
}

/** 알약 입력 바 한 줄 높이 — 아이콘 버튼(48dp)과 같다. */
private val ComposerHeight = 48.dp

/**
 * 렌더러 12 composer style="card"(그리핀, LEADER-470·472 — Claude 앱 입력창): 대화 위에 떠 있는 둥근 카드(그림자, LEADER-523).
 * 입력 중이 아니면 한 줄 알약 = 원형 [+] · 글(안내 글) · 원형 보내기. 입력 칸을 누르면(포커스) 두 줄로 펼친다:
 * 윗줄 = 붙인 파일 줄 + 글, 아랫줄 = 원형 [+] · tools(모델 칩) · 오른쪽 원형 보내기. 붙인 파일이 있으면 펼친 채로 둔다.
 * 포커스가 빠지면(바깥 탭은 [dismissComposerOnTap], 키보드 내림) 접힌다. 쓰던 글은 접힌 줄에 그대로 보이고 그 자리에서 보낼 수 있다.
 * 글·파일이 없고 stop이 있으면(실행 중) 보내기 자리가 중지.
 * [+]는 바텀시트: 사진·파일 타일(attach) + 서버가 준 menu. attach.upload가 있으면 고르는 즉시 한 파일씩 맡긴다(올리는 동안 보내기를 막는다).
 * 떠 있으니 아래 가려진 대화를 덮는 면([moreBelow])은 그리지 않는다 — 대화는 카드 둘레로 비쳐 보인다.
 */
@Composable
private fun CardComposer(composer: JsonObject, scope: RenderScope, modifier: Modifier, enterToSend: Boolean) {
    val id = composer.str("id") ?: return
    val enabled = composer.bool("disabled") != true
    val value = scope.form[id]?.text.orEmpty()
    val attach = composer.obj("attach")
    val attached = attach?.let { pickedOf(it, scope) }.orEmpty()
    val thumbs = remember { mutableStateMapOf<String, ByteArray>() }
    val photos = attach?.let { rememberUploadPicker(it, scope, thumbs, anyFile = false) }
    val files = attach?.let { rememberUploadPicker(it, scope, thumbs, anyFile = true) }
    val room = attach != null && attached.size < (attach.int("max") ?: 4)
    val menu = composer.objects("menu")
    val stop = composer.commands("stop")
    val busy = attached.any { it.uploading() }
    val empty = value.isBlank() && attached.isEmpty()
    val canSend = enabled && !empty && !busy
    val press = rememberPress(scope)
    val send = { if (canSend) press.click(composer.commands("send")) }
    var plusOpen by remember { mutableStateOf(false) }
    var focused by remember { mutableStateOf(false) }
    val field = remember { FocusRequester() }
    val expanded = focused || attached.isNotEmpty()
    CollapseWhenKeyboardHides(focused)
    val c = MoonletTheme.colors
    // 카드 위 회색 원·알약(Claude 앱 입력창). 라이트는 옅은 테두리에 맞춰 옅게(LEADER-532), 색은 Moonlet 회색 그대로(LEADER-505).
    val soft = c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f)
    val plus: @Composable () -> Unit = {
        if (enabled && (attach != null || menu.isNotEmpty())) {
            RoundButton(MoonletIcons.Add, "더하기", onClick = { plusOpen = true }, bg = soft, tint = c.text, tag = "composer-plus")
            Spacer(Modifier.width(Space.SM))
        } else if (!expanded) Spacer(Modifier.width(Space.SM))
    }
    // 보내기·중지는 같은 자리라 누름 상태 하나를 같이 쓴다 — 보내는 동안 그 자리에서 로딩이 돈다(LEADER-502).
    val action: @Composable () -> Unit = {
        if (press.busy) {
            RoundButton(null, "보내는 중", onClick = {}, bg = soft, tint = c.accent, tag = "composer-send")
        } else if (empty && stop.isNotEmpty()) {
            RoundButton(MoonletIcons.Stop, "중지", onClick = { press.click(stop) }, bg = c.text, tint = c.bg, tag = "composer-stop")
        } else {
            RoundButton(MoonletIcons.ArrowUp, "보내기", onClick = send, enabled = canSend,
                bg = if (canSend) c.accent else soft, tint = if (canSend) c.onAccent else c.textFaint, tag = "composer-send")
        }
    }
    Column(modifier.fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
        val shape = RoundedCornerShape(CardRadius)
        Surface(
            // 알약 어디를 눌러도 입력 칸으로 간다(접힌 줄의 빈 곳·카드 여백).
            Modifier.fillMaxWidth().cardShadow(shape, c.isDark).testTag("composer-card")
                .clickable(remember { MutableInteractionSource() }, indication = null, enabled = enabled) { field.requestFocus() },
            shape = shape,
            color = c.surfaceRaised,
            contentColor = c.text,
            border = BorderStroke(1.dp, c.text.copy(alpha = if (c.isDark) CardEdgeDark else CardEdgeLight)),
        ) {
            Column(Modifier.padding(Space.SM)) {
                composer.str("hint")?.let {
                    Text(it, style = MaterialTheme.typography.labelSmall, color = c.textMuted, modifier = Modifier.padding(start = Space.SM, top = Space.XS, end = Space.SM))
                }
                if (expanded) attach?.let { AttachmentStrip(it, scope, thumbs, Modifier.padding(start = Space.XS, top = Space.XS, bottom = Space.XS)) }
                val textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) c.text else c.textFaint)
                // 입력 칸은 접힘·펼침 모두 이 줄의 같은 자리에 둔다 — 자리가 바뀌면 칸이 새로 생겨 포커스(키보드)를 잃는다.
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (!expanded) plus()
                    BasicTextField(
                        value = value,
                        onValueChange = { scope.onEdit(id, JsonPrimitive(it)) },
                        modifier = Modifier.weight(1f).padding(horizontal = if (expanded) Space.SM else Space.XS, vertical = Space.SM)
                            .testTag("composer").focusRequester(field).onFocusChanged { focused = it.isFocused }
                            .onPreviewKeyEvent {
                                if (!enterToSend || !isSendKey(it)) return@onPreviewKeyEvent false
                                if (it.type == KeyEventType.KeyDown) send()
                                true
                            },
                        enabled = enabled,
                        textStyle = textStyle,
                        cursorBrush = SolidColor(c.accent),
                        minLines = 1,
                        maxLines = if (expanded) 6 else 1,
                        decorationBox = { inner ->
                            Box {
                                if (value.isEmpty()) composer.str("placeholder")?.let {
                                    Text(it, style = textStyle, color = if (enabled) c.textMuted else c.textFaint, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                }
                                inner()
                            }
                        },
                    )
                    if (!expanded) {
                        Spacer(Modifier.width(Space.SM))
                        action()
                    }
                }
                if (expanded) Row(verticalAlignment = Alignment.CenterVertically) {
                    plus()
                    Row(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
                        // tools의 button은 회색 알약 칩으로(모델 칩 "opus · 중간"), 그 밖의 노드는 그대로.
                        // 줄이 모자라면 첫 칩(모델 = 설정 보기)이 먼저 말줄임되고 뒤 칩([tf에 맡기기] = 동작)은 다 보인다(moonlet #295)
                        composer.objects("tools").forEachIndexed { i, node ->
                            val shrink = if (i == 0) Modifier.weight(1f, fill = false) else Modifier
                            if (node.type == "button") {
                                val chip = rememberPress(scope)
                                ToolChip(node.str("label").orEmpty(), soft, shrink.pressing(chip.busy)) { chip.click(node.commands("action")) }
                            } else UiNode(node, scope, shrink)
                        }
                    }
                    action()
                }
            }
        }
    }
    if (plusOpen) {
        val close = { plusOpen = false }
        val pick = { f: (() -> Unit)? -> f?.takeIf { room }?.let { { close(); it() } } }
        BottomSheet(close) {
            SheetFrame("세션에 추가", close) { PlusSheetContent(pick(photos), pick(files), menu, scope.closingWith(close)) }
        }
    }
}

/** 카드 모서리 — 접힌 한 줄(안쪽 8 + 원형 버튼 40 + 8 + 테두리)이 알약이 되는 반지름. */
private val CardRadius = 29.dp

/**
 * 카드 테두리 — 글자색의 아주 옅은 선(Claude 앱 입력창, LEADER-532). 예전 진한 회색 1px 선(line_strong)에 그림자가 겹쳐 테두리가 탁하고 이중으로 보였다.
 * 다크는 그림자가 안 보이니 선을 조금 더 남기고, 바탕(bg)보다 밝은 카드 면(surface_raised)으로 구분한다.
 */
private const val CardEdgeLight = 0.06f
private const val CardEdgeDark = 0.10f

/**
 * 카드 그림자 — 넓게 퍼지는 옅은 그림자 + 가장자리를 잡는 짧은 그림자(LEADER-532). Material 높이 그림자(shadowElevation)는 아래쪽만 진해 선과 겹쳐 보였다.
 * 다크에서는 검은 그림자가 바탕에 묻히므로 짙게 깔아 카드 뒤 대화 글만 눌러 준다.
 */
private fun Modifier.cardShadow(shape: Shape, dark: Boolean): Modifier =
    dropShadow(shape, Shadow(radius = 24.dp, color = Color.Black, offset = DpOffset(0.dp, 6.dp), alpha = if (dark) 0.45f else 0.08f))
        .dropShadow(shape, Shadow(radius = 3.dp, color = Color.Black, offset = DpOffset(0.dp, 1.dp), alpha = if (dark) 0.30f else 0.05f))

/**
 * 키보드를 내리면(Android 뒤로·내림 키) 입력 칸 포커스도 놓아 카드를 접는다.
 * Compose는 키보드가 내려가도 포커스를 그대로 두므로, 키보드가 "열려 있다가 닫힘"을 보고 놓는다. 키보드가 없는 데스크톱은 늘 닫혀 있어 아무 일도 없다.
 */
@Composable
private fun CollapseWhenKeyboardHides(focused: Boolean) {
    val keyboard = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    val focus = LocalFocusManager.current
    val was = remember { booleanArrayOf(false) }
    LaunchedEffect(keyboard) {
        if (was[0] && !keyboard && focused) focus.clearFocus()
        was[0] = keyboard
    }
}

/**
 * 대화 목록 빈 곳을 탭하면 입력 칸 포커스를 놓는다(떠 있는 카드가 접히고 키보드가 내려감, LEADER-523).
 * 자식이 다 처리한 뒤(Final)에 보고, 링크·버튼 누름(뗌이 소비됨)이나 스크롤(움직임이 소비됨)은 탭으로 치지 않는다.
 */
internal fun Modifier.dismissComposerOnTap(focus: FocusManager): Modifier = pointerInput(focus) {
    awaitEachGesture {
        awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Final)
        if (waitForUpOrCancellation(PointerEventPass.Final) != null) focus.clearFocus()
    }
}

/** 아랫줄 회색 알약 칩(40dp) — 모델·노력, [tf에 맡기기]. 누르면 그 칩의 명령(모델 바텀시트 등). 폭이 모자라면 글이 말줄임. */
@Composable
private fun ToolChip(label: String, bg: Color, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Surface(onClick = onClick, shape = CircleShape, color = bg, contentColor = MoonletTheme.colors.text,
        modifier = modifier.heightIn(min = 40.dp).testTag("composer-tool")) {
        Box(Modifier.padding(horizontal = Space.LG), contentAlignment = Alignment.Center) {
            Text(label, style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** 원형 아이콘 버튼(40dp) — 입력창 [+]·보내기·중지. [icon]이 없으면 그 자리에 로딩 원(보내는 중). */
@Composable
private fun RoundButton(icon: ImageVector?, description: String, onClick: () -> Unit, bg: Color, tint: Color, tag: String, enabled: Boolean = true) =
    RoundIconButton(icon, description, onClick, Modifier.testTag(tag), container = bg, content = tint, enabled = enabled)
