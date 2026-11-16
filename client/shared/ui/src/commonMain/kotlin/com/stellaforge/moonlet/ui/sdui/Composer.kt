package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.interaction.MutableInteractionSource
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
import androidx.compose.foundation.lazy.LazyListLayoutInfo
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
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.withFrameMillis
import kotlinx.coroutines.launch
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.runtime.derivedStateOf
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.unit.Constraints
import kotlin.math.roundToInt
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.text.TextLayoutResult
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
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.text.input.TextFieldValue
import kotlinx.serialization.json.JsonArray
import androidx.compose.ui.unit.Dp
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.common.safeBottom
import com.stellaforge.moonlet.ui.components.RoundIconButton
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.floatingShadow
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
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.focus.FocusManager
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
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
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull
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

/**
 * stick_bottom 화면의 따라가기 상태. [follow]가 꺼지면(위로 올려 읽는 중) "맨 아래로" 버튼을 보인다.
 *
 * 화면 pin(렌더러 23, 그리핀 — LEADER-643, Claude 앱): 글을 보낸 뒤 서버가 새 pin(방금 보낸 내 말 줄의 key)을 주면 그 줄을
 * 목록 맨 위에 붙이고([pinned]), 답은 그 아래로 채워진다. 처음에는 그 자리를 지키고, 사람이 맨 아래까지 내려 읽으면 다시 새 내용을 따라간다.
 * 답이 짧아도 내 말이 위에 머물게 목록 끝에 빈 칸([filler])을 둔다. 맨 아래로 내려 읽거나 "맨 아래로"를 누르면 놓으며, 화면을 새로 열면 없다.
 */
@Stable
internal class StickBottom(private val state: LazyListState, follow: Boolean) {
    var follow by mutableStateOf(follow)

    /** 맨 위에 붙인 줄의 key. 없으면 보통 따라가기. */
    var pinned by mutableStateOf<String?>(null)
        private set

    /** 목록 끝 빈 칸 높이(px) — 붙인 줄부터 목록 끝까지가 보이는 칸 높이가 되게. */
    var filler by mutableStateOf(0)
        private set

    /**
     * 붙인 줄을 목록 위 여백 위끝보다 더 올리는 양(px) = 목록 위 여백 − 상단 바 − 줄 간격. 이만큼 올리면 앞 메시지 끝이 상단 바
     * 아래끝(divider)에 닿아 바 아래에는 안 보이고, 내 말 위에는 줄 간격만 보인다. 위 여백(16dp)이 줄 간격(12dp)보다 커서
     * 위 여백 끝에 붙이면 앞 줄 끝 4dp가 divider 아래에 남았다(LEADER-680·686 — 줄 위에 빈 칸을 달면 간격이 그 줄만 넓어진다).
     */
    private var lift = 0

    /** 보내기를 누를 때의 pin. 서버가 이와 다른 pin을 주면 그 줄을 붙인다. 보내지 않았으면 null. */
    private var sentAt: String? = null
    private var armed = false

    /**
     * 붙인 줄을 제자리에 지키는 중인가(LEADER-780) — 붙인 뒤 사람이 스크롤하지 않았다. 그동안 빈 칸은 화면 한 장 + [lift]로 넉넉히 둔다.
     * 빈 칸을 배치 뒤에 맞추면([fit]) 답이 줄어든 프레임에 목록 끝이 모자라, 목록이 끝을 넘지 않으려 스크롤을 당겨 내 말이 아래로 끌려왔다.
     * 넉넉한 빈 칸은 보이는 칸 아래에 있어 보이지 않는다. 사람이 움직이면(드래그·휠·찾기·답 참조 이동) 놓고 [fit]대로 맞춘다.
     */
    private var hold by mutableStateOf(false)

    /** 내가 붙이는 스크롤이 도는 중 — 그 움직임은 사람이 움직인 것이 아니다. */
    private var settling = false

    /** 지키는 자리(첫 줄 번호 · 어긋남). 여기서 벗어나면 사람이 움직인 것이다. */
    private var heldAt: Pair<Int, Int>? = null

    /** 보내기를 눌렀다 — 다음에 오는 새 pin을 붙인다. */
    fun arm(pin: String?) {
        armed = true
        sentAt = pin
    }

    /** 화면을 다시 받을 때마다: 보낸 뒤 새 pin이 왔고 그 줄이 목록 [index]에 있으면 붙이고 그 줄까지 스크롤한다. [lift]는 위 [StickBottom.lift](px). */
    suspend fun onPin(pin: String?, index: Int, lift: Int) {
        if (!armed || pin == null || pin == sentAt || index < 0) return
        armed = false
        follow = false
        pinned = pin
        this.lift = lift
        hold = true
        filler = state.layoutInfo.viewportSize.height // 처음엔 화면 한 장 — 그래야 그 줄을 맨 위까지 올릴 수 있다. 붙인 뒤 [fit]이 맞춘다
        snapshotFlow { state.layoutInfo.totalItemsCount }.first { it > index + 1 } // 빈 칸 줄이 목록에 들어간 뒤
        settle { state.animateScrollToItem(index, lift) } // Claude 앱처럼 부드럽게 올라간다(LEADER-681)
    }

    private suspend fun settle(scroll: suspend () -> Unit) {
        settling = true
        try {
            scroll()
            heldAt = state.firstVisibleItemIndex to state.firstVisibleItemScrollOffset
        } catch (e: CancellationException) {
            currentCoroutineContext().ensureActive() // 화면을 다시 받아 붙이기를 넘기는 중이면 그쪽([handOver])이 잇는다
            hold = false // 사람 스크롤이 끼어들어 끊겼다 — 그 자리는 사람이 고른 것
        } finally {
            settling = false
        }
    }

    /** 배치가 바뀔 때마다: 지키는 자리에서 벗어났으면 사람이 움직인 것 — 놓는다. 그 뒤 자리는 사람이 고른 것이다. */
    fun watch() {
        val at = heldAt ?: return
        if (!hold || settling) return
        if (at != state.firstVisibleItemIndex to state.firstVisibleItemScrollOffset) {
            hold = false
            heldAt = null
        }
    }

    /** 내 말을 붙인 뒤 사람이 내려 읽어 맨 아래에서 멈췄으면 붙임을 놓고 다시 따라간다. */
    suspend fun resumeAtBottom() {
        if (pinned != null && !hold && !settling && !state.isScrollInProgress && !state.canScrollForward) jump()
    }

    /** [↓ 맨 아래로]를 보일까 — 위로 올려 읽는 중이거나 붙여 둔 내 말 아래에 읽을 것이 남았다(DV-431). */
    val jumpShown by derivedStateOf { (!this.follow || pinned != null) && more() } // this. — 생성자 인자 follow가 아니라 지금 값

    /**
     * 아래에 읽을 것이 남았나. 지키는 동안의 넉넉한 빈 칸은 읽을 것이 아니다:
     * 빈 칸 줄이 보이는 칸 안에서 시작하면 그 아래는 빈 칸뿐이다.
     */
    private fun more(): Boolean {
        if (!state.canScrollForward) return false
        if (pinned == null || !hold) return true
        val info = state.layoutInfo
        val end = info.visibleItemsInfo.firstOrNull { it.key == FILLER_KEY } ?: return true
        return end.offset > info.viewportEndOffset - info.afterContentPadding
    }

    /**
     * 붙여 둔 줄([from], 보내자마자 띄운 말풍선)이 목록에서 빠지고 그 자리를 서버의 내 말 줄([to], 목록 [index])이 대신했다 — 붙임을 넘기고
     * 그 줄을 맨 위로 마저 올린다(네이티브 그리핀, LEADER-724 1). 말풍선을 붙이는 스크롤이 도는 중에 서버 줄이 오면 그 스크롤은 끊기므로,
     * 이어서 올리지 않으면 한 줄쯤 덜 올라간 채 앞 턴 끝 줄이 비치고 아래 빈 칸 때문에 [↓]가 떴다(LEADER-729). 이미 올라가 있으면 움직이지 않는다.
     * 서버가 새 줄을 주지 않았으면(대기 말풍선으로 감 · 보내기 전 pin 그대로) 놓고 맨 아래로 간다.
     */
    suspend fun handOver(from: String, to: String?, index: Int) {
        if (pinned != from) return
        if (to == null || to == sentAt || index < 0) return jump()
        pinned = to
        snapshotFlow { state.layoutInfo.totalItemsCount }.first { it > index + 1 } // 새 줄이 목록에 들어간 뒤
        // 말풍선(·그 위 시간 구분선)과 서버 줄(·구분선)이 같은 번호·같은 높이면 이미 제자리라 움직이지 않는다(LEADER-780)
        if (state.firstVisibleItemIndex == index && state.firstVisibleItemScrollOffset == lift) {
            if (hold) heldAt = index to lift
            return
        }
        settle { state.animateScrollToItem(index, lift) }
    }

    /**
     * 빈 칸을 맞춘다: 붙인 줄 위끝 ~ 빈 칸 아래끝 = 보이는 칸 높이 + [lift]. 둘이 다 보일 때만 잰다.
     * 빈 칸이 안 보여도 붙인 줄부터 보이는 끝까지가 이미 한 화면이면(답이 화면보다 김) 0.
     * 그 밖(위로 올려 붙인 줄이 안 보임)은 그대로 둔다 — 안 보이는 줄 높이는 모른다.
     * 제자리를 지키는 동안([hold])은 화면 한 장 + [lift] — 붙인 줄 아래가 다 줄어도(답이 접힘·키보드가 내려가 칸이 커짐) 목록 끝이 모자라지 않는다.
     */
    fun fit(info: LazyListLayoutInfo) {
        val key = pinned ?: return
        if (hold) {
            val next = info.viewportSize.height + lift
            if (next != filler) filler = next
            return
        }
        val items = info.visibleItemsInfo
        val pin = items.firstOrNull { it.key == key } ?: return
        // 보이는 칸 끝(목록 안쪽 여백 뺌) + 올린 양 — 줄을 목록 위 여백 위끝보다 [lift]만큼 올려 둘 수 있어야 한다
        val area = info.viewportEndOffset - info.afterContentPadding + lift
        val end = items.firstOrNull { it.key == FILLER_KEY }
        val next = when {
            end != null -> area - (end.offset - pin.offset)
            items.last().let { it.offset + it.size - pin.offset } >= area -> 0
            else -> return
        }.coerceAtLeast(0)
        if (next != filler) filler = next
    }

    /**
     * 붙인 줄 위의 앞 대화가 모두 상단 바([topPx], 바가 숨으면 상태 표시줄) 뒤에 들어갔나. 그러면 목록을 바 아래끝에서 잘라 그린다([veilAbovePin]).
     * 붙인 자리는 앞 메시지 끝을 바 아래끝에 딱 맞추므로 앞 답의 끝줄·아이콘이 반투명 바(DV-494) 뒤에 비쳤다(LEADER-764).
     * 사람이 위로 올려 앞 대화가 바 아래로 나오거나, 내려 읽어 붙인 줄이 바 뒤로 들어가면 보통처럼 바 뒤에도 비친다.
     */
    fun veils(info: LazyListLayoutInfo, topPx: Float): Boolean {
        val key = pinned ?: return false
        val items = info.visibleItemsInfo
        val pin = items.firstOrNull { it.key == key } ?: return false
        val start = info.viewportStartOffset // 줄 offset은 목록 위 여백 끝 기준 — 빼면 목록 위끝 기준
        if (pin.offset - start < topPx - 1) return false
        return items.none { it.index < pin.index && it.offset + it.size - start > topPx + 1 }
    }

    /** 맨 아래로 내리고 다시 따라간다. 붙여 둔 줄도 놓는다. "맨 아래로" 버튼은 [animate]로 부드럽게 내려간다(LEADER-681). */
    suspend fun jump(animate: Boolean = false) {
        pinned = null
        hold = false
        heldAt = null
        filler = 0
        lift = 0
        follow = true
        if (animate) state.animateScrollToEnd() else state.scrollToEnd()
    }
}

/** 내 말을 붙여 둔 채 앞 대화가 다 상단 바 뒤에 있으면 바 뒤로는 그리지 않는다([StickBottom.veils], LEADER-764). 목록(LazyColumn)에 단다. */
@Composable
internal fun Modifier.veilAbovePin(stick: StickBottom?, state: LazyListState): Modifier {
    if (stick == null) return this
    // 상단 바 높이는 스크롤 중 매 프레임 바뀌니 그리기 때 읽는다(#601)
    val inset = LocalTopBarInset.current
    val density = LocalDensity.current
    val veil by remember(stick, state, inset, density) { derivedStateOf { stick.veils(state.layoutInfo, with(density) { inset().toPx() }) } }
    return drawWithContent {
        if (!veil) drawContent()
        // 옆으로는 넉넉히(줄 그림자·bleed) — 위만 자른다
        else clipRect(left = -size.width, top = inset().toPx(), right = size.width * 2, bottom = size.height * 2) { this@drawWithContent.drawContent() }
    }
}

/** 목록 끝 빈 칸 줄의 key — 서버 key(AR-41)와 겹치지 않게 서버가 쓰지 않는 글자로. */
internal const val FILLER_KEY = "#pin-filler"

/**
 * 화면 칸 stick_bottom(렌더러 8): 처음 열면 맨 아래를 보이고, 새 내용이 오거나 줄 높이가 늦게 바뀌거나 보이는 칸이 줄면(키보드)
 * 맨 아래로 따라간다. 사용자가 위로 올리면 따라가지 않고, 다시 맨 아래까지 내리면 이어서 따라간다.
 *
 * [startTop](화면 start_top)이면 처음에는 따라가지 않고 맨 위에 둔다 — 사람이 맨 아래까지 내리거나 "맨 아래로"·글 보내기를 하면
 * 그때부터 따라간다(LEADER-596).
 *
 * 판단은 스크롤 위치(첫 줄 번호·어긋남)가 움직였는지로 한다. 목록은 첫 줄을 붙잡고 있어서 내용이 늘거나 칸이 줄면 위치는 그대로
 * "아래가 남음"만 생기고, 사용자가 올리면 위치가 움직인다. 예전에는 "스크롤이 멈춤" 신호의 첫 값으로 판단했는데, 폰에서는 그 첫 값이
 * 긴 대화를 맨 위에 처음 배치한 뒤에 와서 "맨 아래 아님 = 사용자가 올림"으로 읽혀 따라가기가 꺼졌다 — 그래서 들어가면 맨 위였다(DV-431).
 */
@Composable
internal fun rememberStickBottom(state: LazyListState, startTop: Boolean = false): StickBottom {
    val stick = remember(state) { StickBottom(state, follow = !startTop) }
    LaunchedEffect(stick) {
        var seen: Pair<Int, Int>? = null // 마지막으로 본 위치. 처음 값은 "움직임"이 아니다
        snapshotFlow { state.spot() }
            .collect { spot ->
                val (index, offset, behind, scrolling, laidOut) = spot
                val moved = seen != null && seen != index to offset
                seen = index to offset
                when {
                    // 보낸 직후에는 질문 자리를 지킨다. 내려 읽어 하단에서 멈추면 새 내용을 따라간다.
                    stick.pinned != null -> {
                        stick.watch()
                        stick.resumeAtBottom()
                    }
                    // 줄을 아직 배치하기 전의 "아래 없음"은 맨 아래에 닿은 것이 아니다(start_top이 첫 프레임에 따라가기를 켜지 않게)
                    !behind -> if (laidOut) stick.follow = true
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
    LaunchedEffect(stick) {
        snapshotFlow { state.layoutInfo }.collect {
            stick.watch()
            stick.fit(it)
        }
    }
    return stick
}

/** 따라가기가 보는 값: 위치(첫 줄 번호·어긋남) · 아래가 남았나 · 스크롤이 도는 중인가 · 줄을 배치했나. */
private data class Spot(
    val index: Int, val offset: Int, val behind: Boolean, val scrolling: Boolean, val laidOut: Boolean,
    val count: Int, val last: Triple<Int, Int, Int>?, val viewportEnd: Int,
)

/**
 * 위치는 마지막 배치 결과(layoutInfo)에서 읽는다 — canScrollForward와 같은 때 바뀐다.
 * firstVisibleItemIndex는 scrollToItem을 부르는 즉시 바뀌어, 새 배치 전의 "아래 남음"과 짝이 어긋난다.
 */
private fun LazyListState.spot(): Spot {
    val first = layoutInfo.visibleItemsInfo.firstOrNull()
    // 같은 긴 답변 줄의 높이만 늘어도 따라간다. 위치·아래 남음만 보면 두 번째 갱신부터 놓칠 수 있다.
    val last = layoutInfo.visibleItemsInfo.lastOrNull()
    return Spot(first?.index ?: 0, first?.offset ?: 0, canScrollForward, isScrollInProgress, first != null,
        layoutInfo.totalItemsCount, last?.let { Triple(it.index, it.offset, it.size) }, layoutInfo.viewportEndOffset)
}

private suspend fun LazyListState.scrollToEnd() {
    val last = layoutInfo.totalItemsCount - 1
    if (last >= 0) scrollToItem(last, END_OFFSET)
}

/** 마지막 줄까지 부드럽게 내린 뒤, 마지막 줄이 화면보다 길어 남은 끝만큼은 바로 맞춘다. */
private suspend fun LazyListState.animateScrollToEnd() {
    val last = layoutInfo.totalItemsCount - 1
    if (last < 0) return
    animateScrollToItem(last)
    scrollToItem(last, END_OFFSET)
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
 * 그리핀 카드 입력창처럼 대화 위에 떠 있는 알약만 그린다 — 줄 전체를 덮는 면·위 구분선(예전 moonlet #242)은 없다.
 * 면이 입력 줄에만 깔리고 내비게이션 바 자리는 비어 띠도 떠 있는 것도 아닌 모양이었다(LEADER-597). 대신 화면 틀이 입력창 칸 뒤에 바탕색으로 짙어지는 그라데이션을 깐다(ServerScreen).
 */
@Composable
internal fun ScreenComposer(
    composer: JsonObject,
    scope: RenderScope,
    modifier: Modifier = Modifier,
    enterToSend: Boolean = enterSends,
    onSend: () -> Unit = {},
) {
    if (composer.str("style") == "card") return CardComposer(composer, scope, modifier, enterToSend, onSend)
    val id = composer.str("id") ?: return
    val enabled = composer.bool("disabled") != true
    val value = scope.form[id]?.text.orEmpty()
    val attach = composer.obj("attach")
    val attached = attach?.let { pickedOf(it, scope) }.orEmpty()
    val pick = attach?.let { rememberNodePicker(it, scope) }
    val canSend = enabled && (value.isNotBlank() || attached.isNotEmpty())
    val press = rememberPress(scope)
    val send = { if (canSend) { onSend(); press.click(composer.commands("send")) } }
    val c = MoonletTheme.colors
    Column(modifier.fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
        composer.str("hint")?.let {
            Text(it, style = MaterialTheme.typography.labelSmall, color = MoonletTheme.colors.textMuted, modifier = Modifier.padding(bottom = Space.XS))
        }
        attach?.let { PickedTiles(it, scope) }
        // 둥근 알약 한 바 안에 [+] · 입력 칸 · [보내기](DV-404). 여러 줄이 되면 위로 자란다.
        // 테두리·그림자는 그리핀 카드 입력창과 같은 떠 있는 면(LEADER-542) — 진한 회색 선이 이 입력창에만 남지 않게.
        val pill = RoundedCornerShape(ComposerHeight / 2)
        Surface(
            Modifier.fillMaxWidth().heightIn(min = ComposerHeight).floatingShadow(pill, c.isDark),
            shape = pill,
            color = c.surfaceRaised,
            contentColor = c.text,
            border = floatingEdge(c),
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
                val (text, onText) = rememberComposerText(id, scope)
                val labels = remember(text.text, c.onAccentSoft) { LinkLabels(composerLinks(text.text), c.onAccentSoft) }
                var layout by remember { mutableStateOf<TextLayoutResult?>(null) }
                BasicTextField(
                    value = text,
                    onValueChange = onText,
                    visualTransformation = labels,
                    onTextLayout = { layout = it },
                    modifier = Modifier.weight(1f).align(Alignment.CenterVertically).padding(vertical = Space.MD)
                        .linkChips(labels, { layout }, c.accentSoft).openLinkChips(labels, { layout }, scope).testTag("composer")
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
 * 떠 있으니 아래 가려진 대화를 덮는 면은 그리지 않는다 — 대화는 카드 둘레로 비쳐 보인다.
 */
@Composable
private fun CardComposer(composer: JsonObject, scope: RenderScope, modifier: Modifier, enterToSend: Boolean, onSend: () -> Unit) {
    val id = composer.str("id") ?: return
    val attach = composer.obj("attach")
    val attached = attach?.let { pickedOf(it, scope) }.orEmpty()
    val thumbs = remember { mutableStateMapOf<String, ByteArray>() }
    // [+] 시트의 타일: 사진 찍기 · 동영상 찍기(카메라가 있는 기기만) · 사진·동영상 고르기 · 파일 고르기 — 모두 같은 첨부 흐름(LEADER-549)
    val add = attach?.let { rememberAttach(it, scope, thumbs) }
    val max = attach?.int("max") ?: 4
    val tiles = add?.let { rememberPlusTiles(max, it) }
    val menu = composer.objects("menu")
    val stop = composer.commands("stop")
    val press = rememberPress(scope)
    val (text, onText) = rememberComposerText(id, scope)
    val files = attachedFiles(attached, thumbs)
    ChatComposer(
        text = text,
        onText = onText,
        placeholder = composer.str("placeholder"),
        hint = composer.str("hint"),
        enabled = composer.bool("disabled") != true,
        files = files,
        onRemoveFile = { i -> attach?.str("id")?.let { scope.onEdit(it, JsonArray(attached.filterIndexed { j, _ -> j != i })) } },
        attach = attach != null,
        tiles = tiles,
        room = attach != null && attached.size < max,
        plusMenu = if (menu.isEmpty()) null else ({ close -> menu.forEach { UiNode(it, scope.closingWith(close), Modifier.fillMaxWidth()) } }),
        tools = composer.objects("tools").map { node -> { m: Modifier -> ToolNode(node, scope, m) } },
        sending = press.busy,
        onSend = { onSend(); press.click(composer.commands("send")) },
        onStop = if (stop.isEmpty()) null else ({ press.click(stop) }),
        onOpenLink = { url -> scope.onCommands(listOf(openUrlCommand(url))) },
        autofocus = composer.bool("autofocus") == true,
        enterToSend = enterToSend,
        modifier = modifier,
    )
}

/** [+] 시트 타일 동작 — 고르거나 찍은 파일을 모두 [add]로(LEADER-549). 카메라가 없는 기기는 그 타일이 null. */
@Composable
internal fun rememberPlusTiles(max: Int, add: (List<PickedImage>) -> Unit) = PlusTiles(
    photo = rememberCamera(video = false) { add(listOf(it)) },
    video = rememberCamera(video = true) { add(listOf(it)) },
    gallery = rememberImagePicker(max, video = true, onPicked = add),
    files = rememberImagePicker(max, anyFile = true, onPicked = add),
)

/**
 * 그리핀 카드 입력창(LEADER-470·472 — Claude 앱 입력창). SDUI composer style="card"([CardComposer])와 네이티브 그리핀 대화(LEADER-704)가 같이 쓴다.
 * 대화 위에 떠 있는 둥근 카드(그림자, LEADER-523). 입력 중이 아니면 한 줄 알약 = 원형 [+] · 글(안내 글) · 원형 보내기.
 * 입력 칸을 누르면(포커스) 두 줄로 펼친다: 윗줄 = 붙인 파일 줄 + 글, 아랫줄 = 원형 [+] · [tools](칩) · 오른쪽 원형 보내기.
 * 붙인 파일이 있으면 펼친 채로 둔다. 포커스가 빠지면(바깥 탭은 [dismissComposerOnTap], 키보드 내림) 접힌다.
 * 글·파일이 없고 [onStop]이 있으면(실행 중) 보내기 자리가 중지. [+]는 바텀시트: 사진·파일 타일([tiles], [room]일 때) + [plusMenu].
 * 올리는 중인 파일이 있으면 보내기를 막는다. 보내기 자리는 [sending]인 동안 로딩(LEADER-502).
 */
@Composable
internal fun ChatComposer(
    text: TextFieldValue,
    onText: (TextFieldValue) -> Unit,
    placeholder: String?,
    hint: String?,
    enabled: Boolean,
    files: List<ComposerFile>,
    onRemoveFile: (Int) -> Unit,
    attach: Boolean,
    tiles: PlusTiles?,
    room: Boolean,
    plusMenu: (@Composable (close: () -> Unit) -> Unit)?,
    tools: List<@Composable (Modifier) -> Unit>,
    sending: Boolean,
    onSend: () -> Unit,
    onStop: (() -> Unit)?,
    onOpenLink: (String) -> Unit,
    modifier: Modifier = Modifier,
    autofocus: Boolean = false,
    enterToSend: Boolean = enterSends,
    focusAsks: Int = 0,
    /** 입력 칸 키 먼저 보기 — 그리핀 알파 단축키(LEADER-724 4). 참을 돌려주면 그 키를 썼다. SDUI는 null(지금 그대로). */
    onKey: ((KeyEvent, send: () -> Unit) -> Boolean)? = null,
    /** 입력창 아래 작은 안내 한 줄(그리핀 알파 단축키 안내). */
    footer: String? = null,
    /** 펼친 채로 시작한다(새 세션 화면에서 이어 받은 대화 입력창, LEADER-741). */
    startOpen: Boolean = false,
) {
    val value = text.text
    val busy = files.any { it.uploading }
    val empty = value.isBlank() && files.isEmpty()
    val canSend = enabled && !empty && !busy
    val focusManager = LocalFocusManager.current
    val send = {
        if (canSend) {
            // 폰은 보내면 키보드를 내리고 입력창이 바닥으로 접힌다(Claude 앱, LEADER-643). Enter로 보내는 기기는 이어 쓰게 둔다
            if (!enterToSend) focusManager.clearFocus()
            onSend()
        }
    }
    val hasPlus = enabled && (attach || plusMenu != null)
    var plusOpen by remember { mutableStateOf(false) }
    var focused by remember { mutableStateOf(false) }
    val field = remember { FocusRequester() }
    // autofocus(렌더러 14, AR-40): 첫 글을 쓰러 오는 화면은 처음 그릴 때 한 번만 포커스·키보드. 같은 화면을 다시 받아도 다시 하지 않는다
    val keyboard = LocalSoftwareKeyboardController.current
    if (enabled && autofocus) LaunchedEffect(Unit) {
        field.requestFocus()
        keyboard?.show() // 첫 그림 직후 포커스만으로 키보드가 안 뜨는 기기가 있어 함께 부른다
    }
    // 그리핀 알파 [인용해서 답하기](LEADER-724 2): 올라갈 때마다 입력창을 고른다. SDUI는 늘 0이라 하지 않는다
    if (enabled && focusAsks > 0) LaunchedEffect(focusAsks) {
        field.requestFocus()
        keyboard?.show()
    }
    // 이어 받은 입력창(LEADER-741 — 새 세션 화면에서 펼친 채 보냄): 펼친 채 시작해 포커스가 올 때까지 접지 않는다(접혔다 다시 펼치지 않게)
    var holdOpen by remember { mutableStateOf(startOpen) }
    if (holdOpen) LaunchedEffect(Unit) {
        withTimeoutOrNull(1_000) { snapshotFlow { focused }.first { it } }
        holdOpen = false
    }
    val stay = holdOpen || files.isNotEmpty()
    val expanded = focused || stay
    CollapseWhenKeyboardHides(focused)
    // 펼침 정도 0(한 줄 알약) → 1(두 줄 카드). 펼칠 때·접을 때 둘 다 이 값이 이어서 움직인다(LEADER-545).
    // 화면 키보드가 오르내리는 동안은 키보드 높이를 따라 함께 움직인다(LEADER-782)
    val open = rememberComposerOpen(expanded, stay)
    val c = MoonletTheme.colors
    // 카드 위 회색 원·알약(Claude 앱 입력창). 라이트는 옅은 테두리에 맞춰 옅게(LEADER-532), 색은 Moonlet 회색 그대로(LEADER-505).
    val soft = c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f)
    val plus: @Composable () -> Unit = {
        if (hasPlus) {
            RoundButton(MoonletIcons.Add, "더하기", onClick = { plusOpen = true }, bg = soft, tint = c.text, tag = "composer-plus")
        }
    }
    // 보내기·중지는 같은 자리라 누름 상태 하나를 같이 쓴다 — 보내는 동안 그 자리에서 로딩이 돈다(LEADER-502).
    val action: @Composable () -> Unit = {
        if (sending) {
            RoundButton(null, "보내는 중", onClick = {}, bg = soft, tint = c.accent, tag = "composer-send")
        } else if (empty && onStop != null) {
            RoundButton(MoonletIcons.Stop, "중지", onClick = onStop, bg = c.text, tint = c.bg, tag = "composer-stop")
        } else {
            RoundButton(MoonletIcons.ArrowUp, "보내기", onClick = send, enabled = canSend,
                bg = if (canSend) c.accent else soft, tint = if (canSend) c.onAccent else c.textFaint, tag = "composer-send")
        }
    }
    Column(modifier.fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
        val shape = RoundedCornerShape(CardRadius)
        Surface(
            // 알약 어디를 눌러도 입력 칸으로 간다(접힌 줄의 빈 곳·카드 여백).
            Modifier.fillMaxWidth().floatingShadow(shape, c.isDark).testTag("composer-card")
                .clickable(remember { MutableInteractionSource() }, indication = null, enabled = enabled) { field.requestFocus() },
            shape = shape,
            color = c.surfaceRaised,
            contentColor = c.text,
            border = floatingEdge(c),
        ) {
            Column(Modifier.padding(Space.SM)) {
                hint?.let {
                    Text(it, style = MaterialTheme.typography.labelSmall, color = c.textMuted, modifier = Modifier.padding(start = Space.SM, top = Space.XS, end = Space.SM))
                }
                if (expanded) AttachmentRow(files, onRemoveFile, Modifier.padding(start = Space.XS, top = Space.XS, bottom = Space.XS))
                val textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) c.text else c.textFaint)
                // 링크는 칩 라벨로 그린다(LEADER-664). 글·커서 상태는 rememberComposerText — 채운 링크 뒤에 커서
                val labels = remember(text.text, c.onAccentSoft) { LinkLabels(composerLinks(text.text), c.onAccentSoft) }
                var layout by remember { mutableStateOf<TextLayoutResult?>(null) }
                // 입력 칸·도구 줄·[+]·보내기를 한 레이아웃에 두고 펼침 정도([open])로 자리를 옮긴다(LEADER-545, [OpenLayout]).
                // 입력 칸은 접힘·펼침 모두 같은 칸이다 — 칸이 새로 생기면 포커스(키보드)를 잃는다.
                OpenLayout(
                    open = open,
                    hasPlus = hasPlus,
                    firstLine = { layout?.takeIf { it.lineCount > 0 }?.getLineBottom(0) ?: 0f },
                    field = {
                        BasicTextField(
                            value = text,
                            onValueChange = onText,
                            visualTransformation = labels,
                            onTextLayout = { layout = it },
                            modifier = Modifier.padding(vertical = FieldPad)
                                .linkChips(labels, { layout }, c.accentSoft).openLinkChips(labels, { layout }, onOpenLink)
                                .testTag("composer").focusRequester(field).onFocusChanged { focused = it.isFocused }
                                .onPreviewKeyEvent {
                                    if (onKey?.invoke(it, send) == true) return@onPreviewKeyEvent true
                                    if (!enterToSend || !isSendKey(it)) return@onPreviewKeyEvent false
                                    if (it.type == KeyEventType.KeyDown) send()
                                    true
                                },
                            enabled = enabled,
                            textStyle = textStyle,
                            cursorBrush = SolidColor(c.accent),
                            minLines = 1,
                            // 접히는 동안도 여러 줄로 잰다 — 1줄로 바로 줄이면 칸 높이가 먼저 줄어 카드가 툭 튄다(#598). 다 접힌 뒤 1줄
                            maxLines = if (expanded || open > 0f) 6 else 1,
                            decorationBox = { inner ->
                                Box {
                                    if (value.isEmpty()) placeholder?.let {
                                        Text(it, style = textStyle, color = if (enabled) c.textMuted else c.textFaint, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    }
                                    inner()
                                }
                            },
                        )
                    },
                    // 아랫줄 도구는 펼치는 동안 흐려졌다 나타나며 살짝 올라온다. 다 접히면 그리지 않는다(접힌 줄을 누르면 입력 칸).
                    tools = {
                        if (open > 0f) Row(
                            Modifier.fillMaxWidth().graphicsLayer { alpha = open; translationY = (1f - open) * ToolsRise.toPx() },
                            horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically,
                        ) {
                            // tools의 button은 회색 알약 칩으로(모델 칩 "opus · 중간"), 그 밖의 노드는 그대로.
                            // 칩 하나면 줄이 모자랄 때 말줄임. 둘 이상이면(모델 · 브랜치, DV-608) 제 폭 그대로 두고 칩 줄을 옆으로 밀어 본다
                            // — 말줄임으로는 뒤 칩이 다 사라진다. [tf에 맡기기] 칩은 없앴다(LEADER-625, tf에 맡기기는 대화에서 도구로).
                            CompositionLocalProvider(LocalToolChipColor provides soft) {
                                if (tools.size >= 2) {
                                    val scroll = rememberScrollState()
                                    Row(
                                        Modifier.weight(1f, fill = false).fadeEnd(scroll.canScrollForward).horizontalScroll(scroll).testTag("composer-tools"),
                                        horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically,
                                    ) { tools.forEach { it(Modifier) } }
                                } else tools.forEach { it(Modifier.weight(1f, fill = false)) }
                            }
                        }
                    },
                    plus = plus,
                    action = action,
                )
            }
        }
        footer?.let {
            Text(it, style = MaterialTheme.typography.labelSmall, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.align(Alignment.End).padding(top = Space.XS, end = Space.MD).testTag("composer-footer"))
        }
    }
    if (plusOpen) {
        val close = { plusOpen = false }
        val shown = tiles?.takeIf { room }?.closingWith(close) ?: PlusTiles()
        BottomSheet(close) {
            SheetFrame("세션에 추가", close) {
                PlusTilesGrid(shown)
                plusMenu?.invoke(close)
            }
        }
    }
}

/** 입력창 아랫줄 칩의 회색 면 — 카드가 정한다(다크·라이트마다 옅기가 달라서). 칩을 그리는 쪽은 이 색을 쓴다. */
internal val LocalToolChipColor = staticCompositionLocalOf { Color.Unspecified }

/** 카드 모서리 — 접힌 한 줄(안쪽 8 + 원형 버튼 40 + 8 + 테두리)이 알약이 되는 반지름. */
private val CardRadius = 29.dp

/** 접힘 ↔ 펼침 전환 시간(ms) — Claude 앱처럼 짧게(LEADER-545). */
private const val OpenMillis = 200

/** 펼칠 때 아랫줄 도구가 올라오는 거리. */
private val ToolsRise = 8.dp

/** 원형 버튼([+]·보내기) 지름. */
private val ButtonSize = 40.dp

/**
 * 카드 안쪽 배치(LEADER-545). [open] 0 = 한 줄 알약 `[+] 입력 칸 [보내기]`, 1 = 두 줄 카드 `입력 칸 / [+] 도구 … [보내기]`.
 * 그 사이 값은 둘을 이어 그린다 — 예전에는 두 모양을 if로 바꿔 끼워 툭 바뀌었다.
 * - [+]·보내기는 늘 카드 아랫줄 양 끝이다. 카드가 위로 자라므로 화면에서는 제자리에 있고, 카드 안에서 위치만 이어서 옮긴다(같은 버튼, 다시 만들지 않음).
 * - 입력 칸은 [+]·보내기 사이(접힘)에서 카드 폭 전체(펼침)로 넓어지며 위로 올라간다.
 * - 높이는 접힌 줄 높이에서 "입력 칸 + 아랫줄"까지 이어서 바뀐다. 도구 줄은 넘치는 부분이 카드 모양에 잘린다.
 * - 입력 칸은 전환 내내 여러 줄 그대로 재고, 접힌 높이는 첫 줄([firstLine], 칸 안 글 첫 줄 아래 끝 px, 0 = 모름)로 정한다.
 *   보이는 칸은 그 사이를 이어서 잘라 보인다 — 줄 수를 바로 바꾸면 칸 높이가 먼저 바뀌어 카드가 튄다(#598).
 */
@Composable
internal fun OpenLayout(
    open: Float,
    hasPlus: Boolean,
    firstLine: () -> Float = { 0f },
    field: @Composable () -> Unit,
    tools: @Composable () -> Unit,
    plus: @Composable () -> Unit,
    action: @Composable () -> Unit,
) = Layout(listOf(field, tools, plus, action)) { (fieldM, toolsM, plusM, actionM), constraints ->
    val w = constraints.maxWidth
    val btn = ButtonSize.roundToPx()
    val gap = Space.SM.roundToPx()
    val inset = Space.XS.roundToPx()
    // 접힘: [+](있으면 40 + 8, 없으면 8) + 칸 안쪽 4 · 오른쪽은 칸 안쪽 4 + 8 + 보내기 40. 펼침: 양쪽 8.
    val plusSlot = if (hasPlus) btn + gap else 0
    val left = mix((if (hasPlus) plusSlot else gap) + inset, gap, open)
    val right = mix(inset + gap + btn, gap, open)
    // 입력 칸은 남은 폭을 다 쓴다 — 글 폭만큼만 재면 빈 칸은 안내 글 폭만 길게 눌러 붙여넣기가 된다(DV-614).
    val fieldW = (w - left - right).coerceAtLeast(0)
    val text = fieldM.first().measure(constraints.copy(minWidth = fieldW, maxWidth = fieldW, minHeight = 0))
    // 접힌 한 줄 칸 = 위 여백 + 첫 줄 + 아래 여백. 첫 줄을 모르면 지금 칸 높이
    val pad = FieldPad.roundToPx()
    val line = firstLine().roundToInt()
    val one = if (line > 0) minOf(pad + line + pad, text.height) else text.height
    val row = maxOf(one, btn)
    val height = mix(row, text.height + btn, open)
    val buttonY = mix((row - btn) / 2, text.height, open)
    // 보이는 칸: 접힘은 위 여백 + 첫 줄(둘째 줄 윗부분이 비치지 않게), 펼침은 칸 전체
    val shown = mix(one - pad, text.height, open)
    // 칩 줄은 보내기 버튼 앞 8에서 끝난다 — 마지막 칩(밀어 본 끝도)이 보내기에 붙지 않게(LEADER-625).
    val toolRow = toolsM.firstOrNull()?.measure(Constraints.fixed((w - plusSlot - btn - gap).coerceAtLeast(0), btn))
    val plusButton = plusM.firstOrNull()?.measure(Constraints())
    val actionButton = actionM.first().measure(Constraints())
    layout(w, height) {
        val textY = mix((row - one) / 2, 0, open)
        if (text.height <= one || shown >= text.height) text.place(left, textY)
        else text.placeWithLayer(left, textY) { clip = true; shape = TopPart(shown.toFloat()) }
        toolRow?.place(plusSlot, text.height)
        plusButton?.place(0, buttonY)
        actionButton.place(w - actionButton.width, buttonY)
    }
}

private fun mix(from: Int, to: Int, t: Float): Int = (from + (to - from) * t).roundToInt()

/** 입력 칸 여백(위아래). */
private val FieldPad = Space.SM

/** 위에서 [height]px까지만 남기는 자르기 모양 — 접히는 동안 여러 줄 입력 칸을 보이는 만큼만. */
private class TopPart(private val height: Float) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density) =
        Outline.Rectangle(Rect(0f, 0f, size.width, minOf(height, size.height)))
}

/**
 * 입력창 펼침 정도(0 = 한 줄 알약, 1 = 두 줄 카드). 화면 키보드가 오르내리는 동안은 그 높이를 프레임마다 따라간다(LEADER-782) —
 * 예전에는 키보드가 다 내려간 뒤에야 포커스가 풀려 그때부터 200ms 접힘이 따로 돌아 "탁 > 탁" 두 번 움직였다.
 * - 내려감: 첫 프레임부터 남은 키보드 비율(지금 높이 ÷ 내리기 시작한 높이)을 따라가 키보드가 0에 닿을 때 알약도 0. 붙인 파일 등으로 펼친 채 두는 것([stay])은 그대로.
 * - 올라옴(펼침): 지금 높이 ÷ 지난번 다 올라온 높이. 그 높이를 아직 모르면(처음 한 번) 200ms. 눌렀는데 키보드가 아직이면 잠깐 기다린다.
 * - 키보드가 움직이지 않으면(키보드 없는 데스크톱·웹·하드웨어 키보드) 지금처럼 200ms. 보내기처럼 포커스를 놓았는데 키보드가 아직 떠 있으면
 *   내려가기 시작할 때까지 잠깐([KeyboardWaitMillis]) 기다린다 — 그사이 다른 입력 칸으로 옮겨 키보드가 그대로면 그때 200ms로 접는다.
 * 내려가는 중에 다시 누르면 그 자리 값부터 다시 펼친다(키보드가 다시 올라오는 비율을 따라감).
 */
@Composable
private fun rememberComposerOpen(expanded: Boolean, stay: Boolean): Float {
    val kb = keyboardInsets.getBottom(LocalDensity.current)
    val open = remember { Animatable(if (expanded) 1f else 0f) }
    val ride = remember { KeyboardRide() }
    val scope = rememberCoroutineScope()
    // 따라갈 값은 그리는 중에 정해 이 프레임에 보인다 — 효과에서 정하면 키보드가 움직인 다음 프레임에야 따라갔다.
    // 효과가 [open]을 그 값으로 옮기면 비운다(그 뒤는 [open]이 잇는다)
    val now = remember(kb, expanded, stay) { mutableStateOf(ride.step(kb, expanded, stay, open.value)) }
    LaunchedEffect(kb, expanded, stay) {
        val target = if (expanded) 1f else 0f
        val follow = now.value
        if (follow != null) {
            open.snapTo(follow)
            now.value = null
        } else {
            // 접는데 키보드가 아직 떠 있다(보내기) · 펼치는데 화면 키보드가 있는 기기에서 아직 안 올라왔다 — 움직이기 시작하면 따라간다
            if ((!expanded && kb > 0) || (expanded && kb == 0 && ride.knowsKeyboard)) framesFor(KeyboardWaitMillis)
            // 같은 곳으로 가는 중이면 잇는다 — 키보드 높이가 바뀔 때마다 200ms를 새로 시작하면 끝나지 않는다
            if (open.value != target && !(open.isRunning && open.targetValue == target)) {
                scope.launch { open.animateTo(target, tween(OpenMillis, easing = FastOutSlowInEasing)) }
            }
        }
        framesFor(KeyboardSettleMillis) // 키보드가 멈췄다 — 다 올라온 높이를 기억하고, 중간에 멈췄으면 남은 만큼 200ms로
        ride.settle(kb)
        if (follow != null && open.value != target) open.animateTo(target, tween(OpenMillis, easing = FastOutSlowInEasing))
    }
    return now.value ?: open.value
}

/** 키보드 높이(px)가 프레임마다 어떻게 바뀌는지 보고 입력창 펼침이 따라갈 값을 낸다([rememberComposerOpen]). */
internal class KeyboardRide {
    private var last = 0
    /** 내리기 시작한 높이(내려가는 중이 아니면 0). */
    private var from = 0
    /** 지난번 다 올라온 높이(모르면 0). */
    private var full = 0

    /** 키보드 높이가 [kb]로 바뀌었다 — 따라갈 펼침 정도. null이면 따라가지 않는다(200ms로 목표까지). */
    fun step(kb: Int, expanded: Boolean, stay: Boolean, open: Float): Float? {
        val prev = last
        last = kb
        return when {
            kb < prev -> {
                if (from == 0) from = prev
                if (stay) null else minOf(open, kb.toFloat() / from)
            }
            kb > prev -> {
                from = 0
                if (!expanded || full == 0) null else maxOf(open, minOf(1f, kb.toFloat() / full))
            }
            else -> null
        }
    }

    /** 이 기기에 화면 키보드가 올라온 적이 있다(다 올라온 높이를 안다). */
    val knowsKeyboard get() = full > 0

    /** 키보드가 [kb]에서 멈췄다. */
    fun settle(kb: Int) {
        from = 0
        if (kb > 0) full = kb
    }
}

/** 화면 프레임 시계로 [millis]만큼 기다린다 — 키보드 높이도 프레임마다 오므로 같은 시계로 잰다. */
private suspend fun framesFor(millis: Long) {
    val start = withFrameMillis { it }
    while (withFrameMillis { it } - start < millis) Unit
}

/** 포커스를 놓은 뒤 키보드가 움직이기 시작하기를 기다리는 시간(ms). */
private const val KeyboardWaitMillis = 150L

/** 키보드 높이가 이만큼 그대로면 멈춘 것으로 본다(ms). */
private const val KeyboardSettleMillis = 120L

/**
 * 키보드를 내리면(Android 뒤로·내림 키) 입력 칸 포커스도 놓아 카드를 접는다.
 * Compose는 키보드가 내려가도 포커스를 그대로 두므로, 키보드가 "열려 있다가 닫힘"을 보고 놓는다. 키보드가 없는 데스크톱은 늘 닫혀 있어 아무 일도 없다.
 */
@Composable
private fun CollapseWhenKeyboardHides(focused: Boolean) {
    val keyboard = keyboardInsets.getBottom(LocalDensity.current) > 0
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

/** 옆으로 밀어 볼 것이 남았으면 오른쪽 끝을 흐리게 — 잘린 칩이 깨진 것이 아니라 더 있다는 표시(DV-608). */
private fun Modifier.fadeEnd(on: Boolean): Modifier = if (!on) this else
    graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }.drawWithContent {
        drawContent()
        val w = ToolsFade.toPx().coerceAtMost(size.width)
        drawRect(Brush.horizontalGradient(listOf(Color.Black, Color.Transparent), startX = size.width - w, endX = size.width),
            topLeft = Offset(size.width - w, 0f), size = Size(w, size.height), blendMode = BlendMode.DstIn)
    }

/** 흐리게 하는 끝 폭. */
private val ToolsFade = 32.dp

/** 아랫줄 도구 하나: button은 [ToolChip], 그 밖의 노드는 그대로. */
@Composable
private fun ToolNode(node: JsonObject, scope: RenderScope, modifier: Modifier = Modifier) {
    if (node.type == "button") {
        val chip = rememberPress(scope)
        ToolChip(node.str("label").orEmpty(), modifier.pressing(chip.busy)) { chip.click(node.commands("action")) }
    } else UiNode(node, scope, modifier)
}

/**
 * 아랫줄 회색 알약 칩(40dp) — 모델·노력, 브랜치.누르면 그 칩의 명령(바텀시트 등). 폭이 모자라면 글이 말줄임.
 * 칩은 포커스를 받지 않는다 — 마우스로 누르면 clickable이 누르는 순간 포커스를 가져가, 입력 칸이 포커스를 잃고 카드가 접히며
 * 칩이 사라져 뗌이 칩에 닿지 않았다(시트가 안 열리고 입력창만 줄어듦, LEADER-697).
 * [enabled]가 아니면 MoonletChip 비활성과 같은 흐림(0.6)으로 못 누른다 — 자리·크기는 그대로(UX-172).
 */
@Composable
internal fun ToolChip(label: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    Surface(onClick = onClick, enabled = enabled, shape = CircleShape, color = LocalToolChipColor.current, contentColor = MoonletTheme.colors.text,
        modifier = modifier.heightIn(min = 40.dp).alpha(if (enabled) 1f else 0.6f).focusProperties { canFocus = false }.testTag("composer-tool")) {
        Box(Modifier.padding(horizontal = Space.LG), contentAlignment = Alignment.Center) {
            Text(label, style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** 원형 아이콘 버튼(40dp) — 입력창 [+]·보내기·중지. [icon]이 없으면 그 자리에 로딩 원(보내는 중). */
@Composable
private fun RoundButton(icon: ImageVector?, description: String, onClick: () -> Unit, bg: Color, tint: Color, tag: String, enabled: Boolean = true) =
    RoundIconButton(icon, description, onClick, Modifier.testTag(tag), container = bg, content = tint, enabled = enabled)
