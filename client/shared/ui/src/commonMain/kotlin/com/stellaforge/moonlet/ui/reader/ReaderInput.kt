package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isAltPressed
import androidx.compose.ui.input.key.isCtrlPressed
import androidx.compose.ui.input.key.isMetaPressed
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isCtrlPressed as pointerCtrl
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlin.math.abs

/*
 * 데스크톱 글 읽기의 키·휠·포커스(집주인 지시 LEADER-1517). 서재 글 뷰어·이어 읽기 화면·PDF 쪽 보기(#1188)가 함께 쓴다.
 * 창(Dialog)이 아니라 읽기 화면에 붙어 있어 어느 창에 띄워도 같다. 휴대폰·웹([LocalDesktopViewer] 없음)은 아무것도 붙지 않는다.
 */

/** 글 읽기 키 하나가 하는 일. LINE은 스크롤에서 조금씩, 쪽 넘김에서는 한 쪽. */
internal enum class TextKey(val dir: Int, val line: Boolean) { NEXT(1, false), PREV(-1, false), LINE_DOWN(1, true), LINE_UP(-1, true) }

/** 키 → 할 일. 읽기 키가 아니면 null(가로채지 않는다 — Esc로 닫기 등은 그대로). */
internal fun textKey(key: Key): TextKey? = when (key) {
    Key.DirectionRight, Key.PageDown, Key.Spacebar -> TextKey.NEXT
    Key.DirectionLeft, Key.PageUp -> TextKey.PREV
    Key.DirectionDown -> TextKey.LINE_DOWN
    Key.DirectionUp -> TextKey.LINE_UP
    else -> null
}

/** 키·휠을 지금 떠 있는 본문(쪽 넘김·스크롤·기다림)에 잇는다. 본문이 그려질 때마다 [Handle]로 제 동작을 넣는다. */
internal class ReaderInput {
    private var page: (Int) -> Unit = {}
    private var line: ((Int) -> Unit)? = null

    /** 1 = 다음 · -1 = 앞. */
    fun turn(dir: Int) = page(dir)
    fun press(k: TextKey) = (if (k.line) line ?: page else page)(k.dir)

    /** [line]이 null이면 위·아래 방향키도 [page]. */
    @Composable
    fun Handle(line: ((Int) -> Unit)? = null, page: (Int) -> Unit) = SideEffect { this.page = page; this.line = line }
}

/**
 * 읽기 화면 맨 바깥에 붙인다. [blocked](시트·찾기가 열림)면 키도 휠도 쪽을 넘기지 않는다. 휠은 쪽 넘김에서만 가로챈다(스크롤은 목록이 굴린다).
 * 열 때, [blocked]가 풀릴 때, 막대([bars])가 바뀔 때(누른 버튼이 포커스를 쥔 채 사라진다), 창이 포커스를 얻을 때 키 포커스를 가져온다.
 * [onZoom](PDF)이 있으면 `+`·`-`와 Ctrl+휠이 키우기(true)·줄이기이고, 누를 때도 포커스를 가져온다 — 두 칸 창에서 왼쪽 목록을 만지고 돌아와도 키가 듣게.
 */
@Composable
internal fun Modifier.readerInput(input: ReaderInput, scroll: Boolean, blocked: Boolean, bars: Boolean, onZoom: ((Boolean) -> Unit)? = null): Modifier {
    if (LocalDesktopViewer.current == null) return this
    val focus = remember { FocusRequester() }
    val windowFocused = LocalWindowInfo.current.isWindowFocused
    LaunchedEffect(blocked, bars, windowFocused) {
        if (blocked) return@LaunchedEffect
        runCatching { focus.requestFocus() }
        // 시트는 닫히는 동안 포커스를 쥐고 있을 수 있다 — 사라진 뒤 한 번 더(만화 뷰어와 같다)
        val t0 = withFrameMillis { it }
        while (withFrameMillis { it } - t0 < 250) { /* 프레임마다 본다 */ }
        runCatching { focus.requestFocus() }
    }
    return focusRequester(focus).focusable().onPreviewKeyEvent { e ->
        if (blocked || e.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
        // `+`는 Shift+`=`라 아래 Shift 거르기보다 먼저 본다
        if (onZoom != null) when (comicKey(e.key, e.isShiftPressed, e.isCtrlPressed || e.isMetaPressed, e.isAltPressed)) {
            ComicKey.ZOOM_IN -> { onZoom(true); return@onPreviewKeyEvent true }
            ComicKey.ZOOM_OUT -> { onZoom(false); return@onPreviewKeyEvent true }
            else -> {}
        }
        if (e.isShiftPressed || e.isCtrlPressed || e.isMetaPressed || e.isAltPressed) return@onPreviewKeyEvent false
        val k = textKey(e.key) ?: return@onPreviewKeyEvent false
        input.press(k)
        true
    }.wheelTurns(enabled = !blocked && (!scroll || onZoom != null), onZoom = onZoom, onTurn = if (scroll) null else input::turn)
        .then(if (onZoom == null) Modifier else Modifier.pointerInput(focus) {
            awaitEachGesture {
                awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
                runCatching { focus.requestFocus() }
            }
        })
}

/**
 * 휠(데스크톱): 아래 = 다음, 위 = 이전. 안쪽 스크롤이 먼저 쓰고, 끝에 닿아 남은 휠만 넘긴다(반디뷰 바운스).
 * [onTurn]이 null이면 그냥 휠은 건드리지 않는다. Ctrl+휠 = [onZoom](안쪽 스크롤보다 먼저 가로챈다, null이면 건드리지 않는다). 터치패드처럼 잇달아 오는 휠은 한 번 넘긴 뒤 0.25초 쉰다.
 * pointerInput은 처음 받은 함수를 계속 쥐므로 늘 최신 것을 부른다 — 안 그러면 첫 쪽 기준으로만 넘긴다(issue #1185).
 */
@Composable
internal fun Modifier.wheelTurns(enabled: Boolean, onZoom: ((Boolean) -> Unit)? = null, onTurn: ((Int) -> Unit)?): Modifier {
    val zoom by rememberUpdatedState(onZoom)
    val turn by rememberUpdatedState(onTurn)
    return if (!enabled) this else pointerInput(Unit) {
        var last = Long.MIN_VALUE / 2
        awaitPointerEventScope {
            while (true) {
                val ev = awaitPointerEvent(PointerEventPass.Initial)
                if (ev.type != PointerEventType.Scroll) continue
                val dy = ev.changes.sumOf { it.scrollDelta.y.toDouble() }.toFloat()
                if (dy == 0f) continue
                if (ev.keyboardModifiers.pointerCtrl) {
                    val z = zoom ?: continue
                    ev.changes.forEach { it.consume() }
                    z(dy < 0)
                    continue
                }
                if (turn == null) continue
                val after = awaitPointerEvent(PointerEventPass.Final)
                if (after.changes.any { it.isConsumed }) continue
                val t = after.changes.firstOrNull()?.uptimeMillis ?: 0L
                after.changes.forEach { it.consume() }
                if (t - last < 250) continue
                last = t
                turn?.invoke(if (dy > 0) 1 else -1)
            }
        }
    }
}

/**
 * 키로 목록을 부드럽게 굴린다. 누르고 있으면 남은 거리에 더해 끊기지 않고, 휠·손이 끼어들면 멈춘다.
 * 목록이 graphicsLayer로 커져 있으면([scale]배) 목록 좌표의 거리를 그만큼 줄여 화면에서 같은 거리를 간다. [view]는 보이는 높이(목록 좌표).
 */
internal class KeyScroll(private val list: LazyListState, private val scope: CoroutineScope, private val linePx: Float,
                         private val scale: () -> Float = { 1f }, private val view: () -> Int = { list.layoutInfo.viewportSize.height }) {
    private var left = 0f
    private var job: Job? = null

    /** 방향키 한 번 = 세 줄. */
    fun line(dir: Int) = by(dir * linePx * 3 / scale())

    /** 한 화면에서 두 줄을 겹쳐 남긴다 — 읽던 줄을 놓치지 않게. */
    fun page(dir: Int) = (linePx / scale()).let { by(dir * (view() - it * 2).coerceAtLeast(it)) }

    private fun by(px: Float) {
        if (job?.isActive == true) {
            left = if (left * px < 0) px else left + px
            return
        }
        left = px
        job = scope.launch {
            list.scroll {
                while (left != 0f) {
                    withFrameMillis { }
                    val step = if (abs(left) < 4f) left else left * 0.3f
                    left -= step
                    if (scrollBy(step) == 0f) break // 끝에 닿음
                }
            }
        }
    }
}

@Composable
internal fun rememberKeyScroll(list: LazyListState, style: TextStyle, scale: () -> Float = { 1f },
                               view: () -> Int = { list.layoutInfo.viewportSize.height }): KeyScroll {
    val scope = rememberCoroutineScope()
    val linePx = with(LocalDensity.current) { style.lineHeight.toPx() }
    return remember(list, linePx) { KeyScroll(list, scope, linePx, scale, view) }
}

/** 스크롤 본문의 여백: 목록은 창 폭 전체라 넓은 창의 양옆 빈 곳에서도 휠이 먹고, 글만 [BODY_MAX] 안에 가운데로 둔다. */
internal fun scrollPadding(width: Dp): PaddingValues =
    PaddingValues(horizontal = Space.XL + ((width - BODY_MAX) / 2).coerceAtLeast(0.dp), vertical = Space.LG)
