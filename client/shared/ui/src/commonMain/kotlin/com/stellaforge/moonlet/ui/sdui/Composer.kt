package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.height
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.sp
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
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.animateContentSize
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.draw.drawBehind
import com.stellaforge.moonlet.ui.common.LocalSnackbar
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
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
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
import androidx.compose.ui.input.key.isAltPressed
import androidx.compose.ui.input.key.isCtrlPressed
import androidx.compose.ui.input.key.isMetaPressed
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.focus.FocusManager
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.input.pointer.pointerInput
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import androidx.compose.runtime.withFrameNanos
import androidx.compose.runtime.snapshots.Snapshot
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

/** 꾸밈 키 없는 Tab — 입력어 추천 넣기(LEADER-973). Shift+Tab(포커스 뒤로)·⌘/Ctrl·Alt+Tab은 지금 그대로. */
internal fun isPlainTab(event: KeyEvent): Boolean =
    event.key == Key.Tab && !event.isShiftPressed && !event.isCtrlPressed && !event.isMetaPressed && !event.isAltPressed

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
 * 화면 pin(렌더러 23, 그리핀 — LEADER-643, Claude 앱, 요구사항 moonlet #604): 글을 보낸 뒤 서버가 새 pin(방금 보낸 내 말 줄의 key)을 주면
 * 그 줄을 목록 맨 위에 붙이고([pinned]), 답은 그 아래로 채워진다. 붙임은 다음에 보낼 때까지(화면을 새로 열면 없다) 남고, 그동안 셋 중 한 상태다.
 * - 지키기([hold]): 보낸 뒤 사람이 스크롤하지 않았다 — 답이 길어져도 내 말 자리 그대로, 아래에 읽을 것이 남으면 [↓].
 * - 따라가기([follow]): [↓]를 눌렀거나 사람이 직접 끝까지 내려왔다 — 끝([target])을 따라간다. 내 말부터 끝까지가 한 화면보다
 *   짧으면 끝은 "내 말이 맨 위"인 자리라, 답이 줄어도 내 말이 내려앉지 않는다.
 * - 읽기(둘 다 아님): 사람이 움직였다 — 그 자리를 지킨다. 사람 스크롤이 답 끝에 닿았을 때만 다시 따라간다(멈춤·높이 바뀜만으로는 아니다).
 * 목록 끝 빈 칸([filler])은 지키기·따라가기 동안 화면 한 장 + [lift]로 넉넉히 둔다(LEADER-780): 답이 줄어든 프레임에 목록 끝이 모자라면
 * 목록이 스크롤을 당겨 내 말이 아래로 끌려왔다. 읽는 동안은 "내 말이 맨 위"까지만 내려갈 수 있게 딱 맞춘다([fit]) — 빈 칸 속으로
 * 스크롤해 들어가지 않고, 짧은 턴으로 끝까지 내려오면 처음 보냈을 때와 같은 자리다.
 */
@Stable
internal class StickBottom(private val state: LazyListState, follow: Boolean) {
    var follow by mutableStateOf(follow)

    /**
     * 돌아와 새 답을 받기 전이다(LEADER-886) — 맨 아래에 닿아도 따라가기를 켜지 않는다. 기기에 둔 옛 대화로 떠날 때 자리를 열면 아래가 짧아
     * 맨 아래에 닿고, 그때 따라가기가 켜져 새 답이 오자 맨 아래로 내려갔다. 받은 뒤 [resume]이 푼다. [jump]·보내기도 푼다.
     */
    var hush = false

    /** 앱이 배경으로 간다 — 그동안 온 답을 따라 내려가지 않게 따라가기를 끈다(내 말을 지키는 중이면 그대로 지킨다). */
    fun away() {
        hush = true
        follow = false
        aimed = null
    }

    /**
     * 돌아와 새 답을 받았다 — 아래에 새로 읽을 것이 없으면(맨 아래) 지금처럼 따라간다. 있으면 그 자리 그대로 [↓].
     * 내 말을 지키는 중이면 그대로 지킨다 — 짧은 답이면 보낸 자리가 곧 끝이라, 돌아오기만 해도 따라가기가 켜졌다(LEADER-1477).
     */
    fun resume() {
        if (!hush) return
        hush = false
        if (pinned == null) {
            if (!state.canScrollForward && !still) follow = true
        } else if (!hold && bottom(state.layoutInfo)) {
            follow = true
            aimed = null
        }
    }

    /**
     * 사람이 끝까지 내리기 전에는 맨 아래에 있어도 따라가지 않는다(붙인 줄이 없을 때, LEADER-1477) — 선택지 카드로 답했다([stay]).
     * 사람 스크롤이 맨 아래에 닿거나 [jump]하면 푼다.
     */
    var still = false

    /** [still] 동안 사람의 마지막 스크롤이 아래(끝 쪽)였나 — 자리 바뀜만으로는 모른다(질문 카드가 빠지면 목록이 스스로 자리를 고친다). */
    private var down = false

    /** 맨 아래에 닿았을 때 따라가도 되나. [still]이면 사람이 아래로 스크롤해 닿았을 때만 — 그때 [still]을 푼다. */
    fun mayFollow(): Boolean {
        if (!still) return true
        if (!down) return false
        still = false
        down = false
        return true
    }

    /**
     * 선택지 카드(답하기 입력창)로 답했다(LEADER-1477) — 보낼 때처럼 답을 따라 내려가지 않는다. 대화에 새 내 말 줄이 생기지 않아 붙일 줄이 없으니
     * 지금 자리를 지킨다. 사람이 직접 끝까지 내리거나 [↓]를 누르면 다시 따라간다.
     */
    fun stay() {
        follow = false
        aimed = null
        touched = false
        down = false
        if (pinned != null) keep() else still = true
    }

    /** 맨 위에 붙인 줄의 key. 없으면 보통 따라가기. */
    var pinned by mutableStateOf<String?>(null)
        private set

    /** 목록 끝 빈 칸 높이(px) — 붙인 줄부터 목록 끝까지가 보이는 칸 높이가 되게. */
    var filler by mutableStateOf(0)
        private set

    /** 목록 줄 key(빈 칸 줄 앞까지, 목록 순서대로) — 화면이 그릴 때마다 넣는다. 붙인 줄이 안 보일 때 그 번호와 끝까지의 높이를 찾는다. */
    var keys: List<String> = emptyList()

    /** 본 적 있는 줄 높이(key → px). 붙인 줄이 화면 밖에 있어도 그 줄부터 끝까지의 높이를 잰다. */
    private val sizes = HashMap<String, Int>()

    /** 사람 스크롤이 있었다 — 멈추면 끝에서 멈췄는지 본다. */
    private var touched = false

    /**
     * 따라가는 중에 사람이 아래(끝 쪽)로 스크롤하고 있다(#1177) — 자리가 움직여도 따라가기를 끄지 않는다. 새 줄이 막 생겨 끝까지 조금 남은
     * 프레임에 휠이 들어오면 "사람이 움직임"으로 읽혀 꺼졌다. 스크롤이 멈추거나 위로 올리면 푼다.
     */
    private var onward = false

    /** 마지막으로 맞춘 끝과 그때의 배치 — 같은 배치에서 같은 끝으로 거듭 스크롤하지 않는다. */
    private var aimed: Any? = null

    /**
     * 사람 스크롤(드래그·관성·휠)을 알아챈다 — 목록(LazyColumn)에 단다([stickBottom]). 내가 부르는 scrollToItem은 여기를 지나지 않는다.
     * 스크롤 위치만 보면 지금 턴 줄이 끝난 답 줄로 바뀌어 첫 줄 번호가 바뀐 것도 "사람이 움직임"으로 읽혀 따라가기가 꺼졌다.
     *
     * 아래(끝 쪽)로는 끝([target])까지만 움직이고 나머지는 여기서 먹는다(LEADER-880). 붙여 둔 동안의 넉넉한 빈 칸은 목록에게는 스크롤할 자리라,
     * 읽을 것이 없는데도 첫 움직임이 빈 칸 속으로 들어갔다가 놓인 뒤 [fit]이 빈 칸을 줄여 끝으로 되돌아왔다(데스크톱 휠·트랙패드에서
     * "잠깐 올라갔다 내려옴"). 끝에 있어 움직일 것이 없으면 놓지도 않는다 — 지키기·따라가기 그대로라, 그 뒤 입력창이 접히거나 답이 줄어도
     * 내 말이 내려앉지 않는다. 끝까지 높이를 모르면(null) 예전처럼 목록에 맡긴다.
     */
    val userScroll = object : NestedScrollConnection {
        override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
            if (available.y == 0f) return Offset.Zero
            if (pinned == null) {
                if (still) down = available.y < 0f
                return Offset.Zero
            }
            if (available.y < 0f) {
                val info = state.layoutInfo
                val room = fromEnd(info)?.coerceAtLeast(0)
                if (room != null) {
                    val reaches = -available.y > room
                    if (reaches && room <= 1) return available
                    // 이미 따라가는 중이거나 이 움직임이 답 끝에 닿는다 — 멈출 때까지 기다리면 그사이 답이 늘어 끝이 아니게 된다(#1177)
                    // this@ — 생성자 인자 follow가 아니라 지금 값
                    if (this@StickBottom.follow || (reaches && belowPin(info))) chase() else letGo()
                    return if (reaches) Offset(0f, available.y + room) else Offset.Zero
                }
            }
            letGo()
            return Offset.Zero
        }
    }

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

    /** 스크롤이 돌지 않을 때 마지막으로 본 자리. 스크롤 중에 여기서 벗어나면 다른 스크롤(사람·찾기·답 참조 이동)이 움직인 것이다. */
    private var restAt: Pair<Int, Int>? = null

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
        hush = false
        still = false
        pinned = pin
        this.lift = lift
        hold = true
        touched = false
        aimed = null
        sizes.clear()
        filler = state.layoutInfo.viewportSize.height // 처음엔 화면 한 장 — 그래야 그 줄을 맨 위까지 올릴 수 있다. 붙인 뒤 [fit]이 맞춘다
        snapshotFlow { state.layoutInfo.totalItemsCount }.first { it > index + 1 } // 빈 칸 줄이 목록에 들어간 뒤
        settle { state.animateScrollToItem(index, lift) } // Claude 앱처럼 부드럽게 올라간다(LEADER-681)
    }

    /** 붙이는 스크롤을 몇 번째 띄웠나 — 내 다음 스크롤이 앞 스크롤을 끊은 것은 사람이 움직인 것이 아니다. */
    private var settles = 0

    /** [interrupted]: 다른 스크롤이 끼어들어 끊겼을 때. */
    private suspend fun settle(interrupted: () -> Unit = ::letGo, scroll: suspend () -> Unit) {
        val mine = ++settles
        settling = true
        try {
            scroll()
            heldAt = state.firstVisibleItemIndex to state.firstVisibleItemScrollOffset
            restAt = heldAt
        } catch (e: CancellationException) {
            currentCoroutineContext().ensureActive() // 화면을 다시 받아 붙이기를 넘기는 중이면 그쪽([handOver])이 잇는다
            if (mine == settles) interrupted() // 사람 스크롤이 끼어들어 끊겼다 — 그 자리는 사람이 고른 것
        } finally {
            if (mine == settles) settling = false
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

    /** 지금 자리를 지킨다 — 붙인 직후와 같은 상태(넉넉한 빈 칸). 사람이 움직이면 [watch]·[letGo]가 놓는다. */
    private fun keep() {
        hold = true
        heldAt = state.firstVisibleItemIndex to state.firstVisibleItemScrollOffset
        restAt = heldAt
    }

    /** 사람이 움직였다 — 지키기·따라가기를 멈추고 읽는 자리로 둔다. */
    private fun letGo() {
        touched = true
        hold = false
        heldAt = null
        follow = false
        onward = false
        aimed = null
    }

    /** 사람이 끝으로 내려간다 — 따라간다(#1177). 스크롤이 멈추면 [track]이 그사이 늘어난 끝에 맞춘다. */
    private fun chase() {
        touched = false
        hold = false
        heldAt = null
        follow = true
        onward = true
        aimed = null
    }

    /**
     * 배치·스크롤이 바뀔 때마다(붙여 둔 동안): 내가 붙이는 스크롤이 아닌 스크롤(찾기·답 참조 이동 포함)이 돌면 놓는다.
     * 사람 스크롤이 끝에서 멈췄으면 따라가기를 켜고, 따라가는 중이면 끝에 맞춘다. 사람 스크롤이 도는 동안은 끼어들지 않는다.
     */
    suspend fun track() {
        if (pinned == null) return
        watch()
        if (settling) return
        // 스크롤 위치 흐름이 실어 온 값이 아니라 지금 값 — 내 스크롤이 끝난 뒤 늦게 온 "스크롤 중"을 사람 스크롤로 읽지 않게.
        // 스크롤 중이어도 자리가 그대로면 놓지 않는다: 끝에서 아래로 끈 손짓은 [userScroll]이 다 먹어 움직이지 않는다(LEADER-880)
        val at = state.firstVisibleItemIndex to state.firstVisibleItemScrollOffset
        if (state.isScrollInProgress) {
            if (at != restAt) { if (follow && onward) restAt = at else letGo() }
            return
        }
        onward = false
        restAt = at
        val info = state.layoutInfo
        if (touched) {
            touched = false
            // 답 끝까지 내려왔으면 따라간다. 짧은 턴의 끝(= 보낸 자리, 내 말이 맨 위)이면 보낸 직후처럼 지킨다 — 거기서 따라가기를 켜면
            // 살짝 건드리기만 해도 켜져, 답이 한 화면을 넘을 때 내 말이 위로 밀려났다(LEADER-1477)
            if (atEnd(info)) { if (belowPin(info)) follow = true else keep() }
            fit(info) // 따라가기면 빈 칸을 넉넉히 — 다음 배치를 기다리면 그 사이 답이 줄 때 목록 끝이 모자란다
        }
        if (follow) aim()
    }

    /** [↓ 맨 아래로]를 보일까 — 따라가지 않는 동안 아래에 읽을 것이 남았다(DV-431). */
    val jumpShown by derivedStateOf { !this.follow && more() } // this. — 생성자 인자 follow가 아니라 지금 값

    /**
     * 아래에 읽을 것이 남았나(입력창에 가려진 줄 포함). 붙여 둔 동안의 빈 칸은 읽을 것이 아니다:
     * 빈 칸 줄이 입력창 위(보이는 칸 끝)에서 시작하면 그 아래는 빈 칸뿐이다.
     */
    private fun more(): Boolean {
        if (!state.canScrollForward) return false
        if (pinned == null) return true
        val info = state.layoutInfo
        val end = info.visibleItemsInfo.firstOrNull { it.key == FILLER_KEY } ?: return true
        return end.offset > info.viewportEndOffset - info.afterContentPadding
    }

    /** 붙인 줄의 목록 번호. 안 보이면 [keys]에서 찾는다. 없으면 -1. */
    private fun pinIndex(info: LazyListLayoutInfo): Int {
        val key = pinned ?: return -1
        return info.visibleItemsInfo.firstOrNull { it.key == key }?.index ?: keys.indexOf(key)
    }

    /**
     * 붙인 줄 위끝 ~ 빈 칸 줄 위끝(px). 둘 다 보이면 배치에서, 아니면 본 적 있는 줄 높이([sizes])로 더한다.
     * 그 사이에 한 번도 못 본 줄이 있으면 null.
     */
    private fun span(info: LazyListLayoutInfo): Int? {
        val key = pinned ?: return null
        val items = info.visibleItemsInfo
        items.forEach { item -> (item.key as? String)?.let { sizes[it] = item.size } }
        val pin = items.firstOrNull { it.key == key }
        val end = items.firstOrNull { it.key == FILLER_KEY }
        if (pin != null && end != null) return end.offset - pin.offset
        val from = keys.indexOf(key).takeIf { it >= 0 } ?: return null
        var sum = 0
        for (k in keys.subList(from, keys.size)) sum += (sizes[k] ?: return null) + info.mainAxisItemSpacing
        return sum
    }

    /**
     * 붙여 둔 동안의 끝 = 붙인 줄을 위끝에서 얼마나 올린 자리인가([LazyListState.scrollToItem]의 어긋남). 붙인 줄부터 끝까지([span])가
     * 보이는 칸(입력창 위까지) + [lift]보다 짧으면 [lift](붙인 줄이 맨 위), 길면 빈 칸 줄 위끝(= 마지막 줄 끝 + 줄 간격)이 보이는 칸 끝에 닿게.
     */
    private fun target(info: LazyListLayoutInfo, span: Int): Int = maxOf(lift, span - (info.viewportEndOffset - info.afterContentPadding))

    /** 보이는 칸 끝(입력창 위) — 목록 안쪽 아래 여백을 뺀 자리. */
    private fun visEnd(info: LazyListLayoutInfo): Int = info.viewportEndOffset - info.afterContentPadding

    /**
     * 지금 자리가 끝([target])에서 얼마나 위인가(px, 음수면 지나침). 붙인 줄이 위로 화면 밖이면 붙인 줄부터 끝까지가 한 화면보다 길어
     * 끝 = 빈 칸 줄 위끝이 보이는 칸 끝에 닿은 자리라 높이 없이 잰다. 그 밖에 높이를 모르거나 둘 다 안 보이면 null.
     */
    private fun fromEnd(info: LazyListLayoutInfo): Int? {
        val items = info.visibleItemsInfo
        val pin = items.firstOrNull { it.key == pinned }
        val end = items.firstOrNull { it.key == FILLER_KEY }
        if (pin == null && end != null && items.first().index > pinIndex(info)) return end.offset - visEnd(info)
        val span = span(info) ?: return null
        val offset = target(info, span)
        pin?.let { return it.offset + offset }
        end?.let { return it.offset - (span - offset) }
        return null
    }

    /** 끝에 닿았거나 지나쳤다(넉넉한 빈 칸 속으로 내려간 것 포함). */
    private fun atEnd(info: LazyListLayoutInfo): Boolean = fromEnd(info)?.let { it <= 1 } ?: false

    /**
     * 끝이 붙인 자리(내 말이 맨 위, [lift])보다 아래인가 — 붙인 줄부터 끝까지가 한 화면보다 길다(붙인 줄이 위로 화면 밖이면 그렇다).
     * 아니면 끝 = 보낸 자리라, 거기 닿은 것은 "끝까지 내렸다"가 아니다(LEADER-1477). 높이를 모르면 아니다.
     */
    private fun belowPin(info: LazyListLayoutInfo): Boolean {
        val items = info.visibleItemsInfo
        if (items.none { it.key == pinned } && items.any { it.key == FILLER_KEY } && items.first().index > pinIndex(info)) return true
        val span = span(info) ?: return false
        return target(info, span) > lift + 1
    }

    /** 사람이 내려와 닿은 답 끝 — 여기서만 다시 따라간다. */
    private fun bottom(info: LazyListLayoutInfo): Boolean = atEnd(info) && belowPin(info)

    /**
     * 끝([target])으로 가는 스크롤 자리(목록 번호 · 어긋남). 붙인 줄부터 끝까지 사이에 못 본 줄이 있어 높이를 모르면(멀리 올려 읽다가 [↓])
     * 빈 칸 줄(목록 마지막) 위끝을 보이는 칸 끝에 둔다 — 한 화면보다 짧은 턴이었으면 다음 배치에서 높이를 알고 [aim]이 마저 맞춘다.
     */
    private fun end(info: LazyListLayoutInfo): Pair<Int, Int>? {
        val index = pinIndex(info).takeIf { it >= 0 } ?: return null
        // 붙인 줄부터 끝 사이 줄이 하나도 안 보이면(답이 줄어 목록이 빈 칸만 보이는 자리로 밀림) 본 높이가 낡았다 — 붙인 줄을 맨 위로 먼저
        if (info.visibleItemsInfo.none { it.index in index until info.totalItemsCount - 1 }) return index to lift
        val span = span(info) ?: return (info.totalItemsCount - 1) to -visEnd(info)
        return index to target(info, span)
    }

    /** 따라가는 중: 끝에 맞춘다. 배치가 끝난 다음 프레임 시작에(목록이 줄을 치우는 배치 도중 스크롤하면 배치 안에서 다시 재려다 죽는다). */
    private suspend fun aim() {
        withFrameNanos {}
        if (settling || !follow) return
        val info = state.layoutInfo
        if (fromEnd(info)?.let { kotlin.math.abs(it) <= 1 } == true) return
        val (index, offset) = end(info) ?: return
        val at = listOf(index, offset, info.totalItemsCount, info.viewportEndOffset, info.afterContentPadding, filler)
        if (at == aimed) return
        aimed = at
        // 끊겨도 놓지 않는다 — 아래로 굴린 휠일 수 있다. 위로 올렸거나 다른 데로 옮긴 것이면 [userScroll]·[track]이 놓는다(#1177)
        settle(interrupted = { aimed = null }) { state.scrollToItem(index, offset) }
    }

    /**
     * 붙여 둔 줄([from], 보내자마자 띄운 말풍선)이 목록에서 빠지고 그 자리를 서버의 내 말 줄([to], 목록 [index])이 대신했다 — 붙임을 넘기고
     * 그 줄을 맨 위로 마저 올린다(네이티브 그리핀, LEADER-724 1). 말풍선을 붙이는 스크롤이 도는 중에 서버 줄이 오면 그 스크롤은 끊기므로,
     * 이어서 올리지 않으면 한 줄쯤 덜 올라간 채 앞 턴 끝 줄이 비치고 아래 빈 칸 때문에 [↓]가 떴다(LEADER-729). 이미 올라가 있으면 움직이지 않는다.
     * 서버가 새 줄을 주지 않았으면(대기 말풍선으로 감 · 보내기 전 pin 그대로) 놓고 맨 아래로 간다.
     */
    suspend fun handOver(from: String, to: String?, index: Int) {
        handing = null
        if (pinned != from) return
        if (to == null || to == sentAt || index < 0) return release()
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
     * [handOver]의 앞 단계 — 말풍선([from])이 빠지고 서버 줄([to], 목록 [index])이 들어온 그 구성에서 부른다(LEADER-880 깜빡임).
     * 목록은 첫 줄을 key로 붙잡는데 붙인 자리의 첫 줄이 바로 그 말풍선(또는 그 위 구분선)이라, key가 사라지면 옛 번호 자리로 배치한다.
     * 서버가 최근 이벤트만 주어 새 줄과 함께 맨 앞 옛 줄이 빠지면 그 번호에는 다른 줄(생각 중 줄)이 있어, 내 말·명령어 줄이 위로 한 프레임
     * 사라졌다 [handOver]가 되돌렸다(Android 녹화). 같은 배치에서 서버 줄을 첫 줄로 잡아 두면 움직이지 않는다.
     * 붙이는 스크롤이 도는 중이면 끊기는데, 그것은 사람이 움직인 것이 아니다.
     */
    /** [anchor]가 첫 줄로 잡은 서버 줄 — [handOver]가 붙임을 넘기기 전 그 배치에서도 [veils]가 붙인 줄로 본다(바 뒤 앞 대화가 한 프레임 비치지 않게). */
    private var handing: String? = null

    fun anchor(from: String, to: String?, index: Int) {
        if (pinned != from || to == null || to == sentAt || index < 0) return
        val first = Snapshot.withoutReadObservation {
            state.layoutInfo.visibleItemsInfo.firstOrNull { it.index == state.firstVisibleItemIndex }?.key
        }
        if (first != from) return
        settles++
        settling = false
        handing = to
        state.requestScrollToItem(index, lift)
        if (hold) {
            heldAt = index to lift
            restAt = heldAt
        }
    }

    /**
     * 빈 칸을 맞춘다. 지키기·따라가기 동안은 화면 한 장 + [lift] — 붙인 줄 아래가 다 줄어도(답이 줄어듦·접힘·키보드가 내려가 칸이 커짐)
     * 목록 끝이 모자라지 않는다. 읽는 동안은 붙인 줄 위끝 ~ 빈 칸 아래끝 = 보이는 칸 높이 + [lift](끝까지 내려오면 붙인 줄이 맨 위).
     * 붙인 줄부터 끝까지의 높이를 모르면 그대로 둔다.
     */
    fun fit(info: LazyListLayoutInfo) {
        if (pinned == null) return
        val span = span(info)
        val next = when {
            hold || follow -> info.viewportSize.height + lift
            // 보이는 칸 끝(목록 안쪽 여백 뺌) + 올린 양 — 줄을 목록 위 여백 위끝보다 [lift]만큼 올려 둘 수 있어야 한다
            span != null -> (info.viewportEndOffset - info.afterContentPadding + lift - span).coerceAtLeast(0)
            else -> return
        }
        if (next != filler) filler = next
    }

    /**
     * 붙인 줄 위의 앞 대화가 모두 상단 바([topPx], 바가 숨으면 상태 표시줄) 뒤에 들어갔나. 그러면 목록을 바 아래끝에서 잘라 그린다([stickBottom]).
     * 붙인 자리는 앞 메시지 끝을 바 아래끝에 딱 맞추므로 앞 답의 끝줄·아이콘이 반투명 바(DV-494) 뒤에 비쳤다(LEADER-764).
     * 사람이 위로 올려 앞 대화가 바 아래로 나오거나, 내려 읽어 붙인 줄이 바 뒤로 들어가면 보통처럼 바 뒤에도 비친다.
     */
    fun veils(info: LazyListLayoutInfo, topPx: Float): Boolean {
        val key = pinned ?: return false
        val items = info.visibleItemsInfo
        val pin = items.firstOrNull { it.key == key } ?: items.firstOrNull { it.key == handing } ?: return false
        val start = info.viewportStartOffset // 줄 offset은 목록 위 여백 끝 기준 — 빼면 목록 위끝 기준
        if (pin.offset - start < topPx - 1) return false
        return items.none { it.index < pin.index && it.offset + it.size - start > topPx + 1 }
    }

    /**
     * 맨 아래로 내리고 다시 따라간다. "맨 아래로" 버튼은 [animate]로 부드럽게 내려간다(LEADER-681).
     * 붙여 둔 동안은 붙임을 두고 그 끝([target])으로 — 지금 턴이 짧으면 처음 보냈을 때처럼 내 말이 맨 위에 온다(#604).
     */
    suspend fun jump(animate: Boolean = false) {
        hush = false
        still = false
        hold = false
        heldAt = null
        touched = false
        aimed = null
        follow = true
        if (pinned == null) {
            if (animate) state.animateScrollToEnd() else state.scrollToEnd()
            return
        }
        val info = state.layoutInfo
        fit(info)
        if (animate) end(info)?.let { (index, offset) -> settle { state.animateScrollToItem(index, offset) } }
        if (follow) aim() // 내려가는 사이 끝이 바뀌었거나(답이 더 옴) 높이를 몰랐으면 마저 맞춘다
    }

    /** 붙임을 놓고 맨 아래로 — 보낸 글이 대화에 새 줄로 오지 않았다(대기 말풍선으로 감 · 서버 pin 그대로). */
    private suspend fun release() {
        pinned = null
        hold = false
        heldAt = null
        touched = false
        filler = 0
        lift = 0
        follow = true
        state.scrollToEnd()
    }
}

/**
 * stick_bottom 목록(LazyColumn)에 단다: 사람 스크롤을 알리고([StickBottom.userScroll]), 내 말을 붙여 둔 채 앞 대화가 다 상단 바 뒤에 있으면
 * 바 뒤로는 그리지 않는다([StickBottom.veils], LEADER-764).
 */
@Composable
internal fun Modifier.stickBottom(stick: StickBottom?, state: LazyListState): Modifier {
    if (stick == null) return this
    // 상단 바 높이는 스크롤 중 매 프레임 바뀌니 그리기 때 읽는다(#601)
    val inset = LocalTopBarInset.current
    val density = LocalDensity.current
    val veil by remember(stick, state, inset, density) { derivedStateOf { stick.veils(state.layoutInfo, with(density) { inset().toPx() }) } }
    return nestedScroll(stick.userScroll).drawWithContent {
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
        // 한 프레임 뒤부터 본다: 목록이 입력창과 같은 측정 단계(ComposerLayout, issue #643)에서 다시 짜이기 전의 옛 배치로
        // 맨 아래로 옮기면, 새로 짠 배치에서 위치가 바뀌어 "사용자가 올림"으로 읽혀 따라가기가 꺼졌다
        withFrameMillis { }
        var seen: Pair<Int, Int>? = null // 마지막으로 본 위치. 처음 값은 "움직임"이 아니다
        snapshotFlow { state.spot() }
            .collect { spot ->
                val (index, offset, behind, scrolling, laidOut) = spot
                val moved = seen != null && seen != index to offset
                seen = index to offset
                when {
                    // 내 말을 붙여 둔 동안은 지키기·따라가기·읽기([StickBottom.track])
                    stick.pinned != null -> stick.track()
                    // 줄을 아직 배치하기 전의 "아래 없음"은 맨 아래에 닿은 것이 아니다(start_top이 첫 프레임에 따라가기를 켜지 않게)
                    // 돌아와 새 답을 받기 전([StickBottom.hush])의 맨 아래도 아니다 — 기기에 둔 옛 대화가 짧아 닿은 것이다(LEADER-886)
                    // 선택지 카드로 답한 뒤([StickBottom.still])는 사람이 아래로 스크롤해 맨 아래에 닿았을 때만(LEADER-1477)
                    !behind -> if (laidOut && !stick.hush && stick.mayFollow()) stick.follow = true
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
            stick.fit(it)
            stick.track()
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
    if (composer.str("style") == "answer") return SduiAnswerComposer(composer, scope, modifier, onSend)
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
    /**
     * Claude 입력어 추천(LEADER-973·UX-267 A안). 빈 입력창(글·파일 없음)이면 안내 글 자리에 같은 모양으로 그리고, 보내기가 켜져 그 글로 바로 보낸다.
     * 넣기: 폰은 포커스를 얻을 때 한 번 전체 골라진 채, 키보드 기기는 Tab(커서는 끝). null이면 지금 그대로(새 세션·SDUI 입력창).
     */
    suggestion: String? = null,
    /** 롤플레이 OOC 지시(UX-371). null이면 OOC 칩·지시 칸이 없다(그리핀·노바·SDUI). */
    ooc: OocInput? = null,
) {
    val value = text.text
    val busy = files.any { it.uploading }
    val hasOoc = ooc != null && ooc.text.text.isNotBlank()
    // 지시만 있어도 보낼 수 있다(UX-371 — 캐릭터가 그 지시대로 장면을 이어 쓴다)
    val empty = value.isBlank() && files.isEmpty() && !hasOoc
    val shown = suggestion?.takeIf { enabled && it.isNotBlank() && value.isEmpty() && files.isEmpty() && !hasOoc }
    // 말로 입력(LEADER-1305, UX-402 안 B): 펼친 아랫줄 보내기 왼쪽 마이크. 듣는 동안·받아쓰는 동안은 보내기를 끄고 입력창을 접지 않는다
    val dictation = LocalDictation.current?.takeIf { enabled }
    val voiceScope = rememberCoroutineScope()
    val voice = dictation?.let { d -> remember(d) { VoiceInput(d, voiceScope) } }
    val snackbarSpot = LocalSnackbar.current
    voice?.let { v ->
        v.text = { text }
        v.onText = onText
        v.snackbar = snackbarSpot
        DisposableEffect(v) { onDispose { v.dispose() } }
    }
    val voiceState = voice?.state ?: VoiceState.IDLE
    val canSend = enabled && (!empty || shown != null) && !busy && voiceState == VoiceState.IDLE
    val focusManager = LocalFocusManager.current
    val field = remember { FocusRequester() }
    val oocField = remember { FocusRequester() }
    voice?.onFilled = { field.requestFocus() }
    var oocFocused by remember { mutableStateOf(false) }
    val send = {
        if (canSend) {
            // 빈 입력창의 추천은 입력창에 넣은 뒤 보통 보내기 길로 — 말풍선·대기열이 직접 친 글과 같다
            if (empty && shown != null) onText(TextFieldValue(shown, TextRange(shown.length)))
            // 폰은 보내면 키보드를 내리고 입력창이 바닥으로 접힌다(Claude 앱, LEADER-643). Enter로 보내는 기기는 이어 쓰게 둔다
            if (!enterToSend) focusManager.clearFocus()
            else if (oocFocused) field.requestFocus() // 보내면 지시 칸이 닫힌다 — 이어 쓸 자리는 대사 칸
            onSend()
        }
    }
    val hasPlus = enabled && (attach || plusMenu != null)
    var plusOpen by remember { mutableStateOf(false) }
    var focused by remember { mutableStateOf(false) }
    // OOC 칩(UX-371 동작 규칙): 칩 = 커서가 지시 칸에 있음. 켜면 지시 칸을 열고 그 끝으로, 끄면 대사 칸 끝으로(지시가 비었으면 칸을 닫는다).
    // 칩·✕는 포커스를 받지 않아 누르는 동안 키보드가 닫히지 않는다
    var oocAsks by remember { mutableStateOf(0) }
    if (oocAsks > 0) LaunchedEffect(oocAsks) {
        withFrameNanos { } // 막 연 지시 칸이 자리를 잡은 뒤
        oocField.requestFocus()
    }
    val toDialogue = {
        onText(text.copy(selection = TextRange(value.length)))
        field.requestFocus()
    }
    val toggleOoc: () -> Unit = {
        if (ooc != null) {
            if (oocFocused) {
                if (!hasOoc) ooc.onOpen(false)
                toDialogue()
            } else {
                ooc.onText(ooc.text.copy(selection = TextRange(ooc.text.text.length)))
                ooc.onOpen(true)
                oocAsks++
            }
        }
    }
    val clearOoc: () -> Unit = {
        ooc?.onText(TextFieldValue(""))
        ooc?.onOpen(false)
        toDialogue()
    }
    // 폰: 입력창이 포커스를 얻을 때 한 번 추천을 진짜 글로, 전체 골라진 채 넣는다 — 그냥 치면 통째로 바뀌고 한 번 누르면 고칠 자리(UX-267).
    // 누른 자리에 커서를 두는 입력 칸 처리 뒤에 넣어야 고름이 남는다(그래서 다음 프레임의 효과로). 포커스가 있는 동안은 다시 넣지 않는다
    if (!enterToSend) LaunchedEffect(focused) {
        if (focused) shown?.let { onText(TextFieldValue(it, TextRange(0, it.length))) }
    }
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
    // 함께 보낼 지시가 있으면 입력창 밖을 눌러도 접지 않는다 — 지시가 숨지 않게(UX-371)
    val stay = holdOpen || files.isNotEmpty() || (ooc?.open == true && hasOoc) || voiceState != VoiceState.IDLE
    val expanded = focused || oocFocused || stay
    CollapseWhenKeyboardHides(focused || oocFocused)
    // 펼침 정도 0(한 줄 알약) → 1(두 줄 카드). 펼칠 때·접을 때 둘 다 이 값이 이어서 움직인다(LEADER-545).
    // 화면 키보드가 오르내리는 동안은 키보드 높이를 따라 함께 움직인다(LEADER-782)
    // 아랫줄에 그릴 것([+]·칩)이 없으면 펼치지 않는다 — 보내기만 남은 빈 줄 높이가 생긴다(LEADER-876). 파일은 [+]로만 붙으니 그때 파일도 없다
    // OOC 칩은 [+] 바로 오른쪽, 모델 칩 왼쪽(UX-371)
    val chips: List<@Composable (Modifier) -> Unit> = if (ooc == null) tools else listOf<@Composable (Modifier) -> Unit>({ m ->
        ToolChip("OOC", m, enabled = enabled, selected = oocFocused, tag = "composer-ooc-chip", onClick = toggleOoc)
    }) + tools
    // 마이크가 있으면 [+]·칩이 없는 입력창도 펼친다 — 마이크는 펼친 아랫줄에만 있다(UX-402)
    val bar = hasPlus || chips.isNotEmpty() || voice != null
    val open = rememberComposerOpen(expanded && bar, stay && bar)
    val c = MoonletTheme.colors
    // 카드 위 회색 원·알약(Claude 앱 입력창). 라이트는 옅은 테두리에 맞춰 옅게(LEADER-532), 색은 Moonlet 회색 그대로(LEADER-505).
    val soft = c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f)
    val mic: @Composable () -> Unit = {
        // 칩 줄처럼 펼치는 동안 흐려졌다 나타나고, 다 접히면 그리지 않는다(접힌 알약에는 마이크가 없다)
        if (voice != null && open > 0f) Box(Modifier.graphicsLayer { alpha = open; translationY = (1f - open) * ToolsRise.toPx() }) {
            MicButton(voice.state, onClick = voice::toggle, soft = soft)
        }
    }
    val shownHint = when (voiceState) {
        VoiceState.LISTENING -> VoiceInput.LISTENING_HINT
        VoiceState.TRANSCRIBING -> VoiceInput.TRANSCRIBING_HINT
        VoiceState.IDLE -> hint
    }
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
                shownHint?.let {
                    Text(it, style = MaterialTheme.typography.labelSmall, color = c.textMuted,
                        modifier = Modifier.padding(start = Space.SM, top = Space.XS, end = Space.SM).testTag("composer-hint"))
                }
                if (expanded) AttachmentRow(files, onRemoveFile, Modifier.padding(start = Space.XS, top = Space.XS, bottom = Space.XS))
                // 지시 칸(UX-371): 대사 칸 위, 카드 안. 펼친 동안만 — 지시 글이 있으면 [stay]로 펼친 채다
                if (ooc != null && ooc.open && expanded) OocField(
                    value = ooc.text,
                    onValue = ooc.onText,
                    focus = oocField,
                    onFocus = { oocFocused = it },
                    onClear = clearOoc,
                    onKey = {
                        if (!enterToSend || !isSendKey(it)) return@OocField false
                        if (it.type == KeyEventType.KeyDown) send()
                        true
                    },
                    enabled = enabled,
                )
                val textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) c.text else c.textFaint)
                // 링크는 칩 라벨로 그린다(LEADER-664). 글·커서 상태는 rememberComposerText — 채운 링크 뒤에 커서
                val labels = remember(text.text, c.onAccentSoft) { LinkLabels(composerLinks(text.text), c.onAccentSoft) }
                var layout by remember { mutableStateOf<TextLayoutResult?>(null) }
                // 입력 칸·도구 줄·[+]·보내기를 한 레이아웃에 두고 펼침 정도([open])로 자리를 옮긴다(LEADER-545, [OpenLayout]).
                // 입력 칸은 접힘·펼침 모두 같은 칸이다 — 칸이 새로 생기면 포커스(키보드)를 잃는다.
                OpenLayout(
                    open = open,
                    hasPlus = hasPlus,
                    bar = bar,
                    firstLine = { layout?.takeIf { it.lineCount > 0 }?.getLineBottom(0) ?: 0f },
                    field = {
                        BasicTextField(
                            value = text,
                            onValueChange = onText,
                            visualTransformation = labels,
                            onTextLayout = { layout = it },
                            modifier = Modifier.padding(vertical = FieldPad)
                                .linkChips(labels, { layout }, c.accentSoft).openLinkChips(labels, { layout }, onOpenLink)
                                .testTag("composer").focusRequester(field).onFocusChanged {
                                    focused = it.isFocused
                                    // 대사 칸을 직접 누름 = 칩 꺼짐 — 빈 지시 칸은 닫는다(UX-371)
                                    if (it.isFocused && ooc != null && ooc.open && !hasOoc) ooc.onOpen(false)
                                }
                                .onPreviewKeyEvent {
                                    if (onKey?.invoke(it, send) == true) return@onPreviewKeyEvent true
                                    // Tab = 추천 넣기(키보드 기기, 커서는 글 끝). 추천이 없으면 Tab은 지금 그대로
                                    if (shown != null && enterToSend && isPlainTab(it)) {
                                        if (it.type == KeyEventType.KeyDown) onText(TextFieldValue(shown, TextRange(shown.length)))
                                        return@onPreviewKeyEvent true
                                    }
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
                                    // 추천은 안내 글과 같은 자리·같은 모양 — 켜진 보내기가 "보낼 수 있는 추천"이라는 표시다(UX-267)
                                    if (shown != null) {
                                        Text(shown, style = textStyle, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.testTag("composer-suggestion").semantics { contentDescription = "추천: $shown" })
                                    } else if (value.isEmpty()) placeholder?.let {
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
                                if (chips.size >= 2) {
                                    val scroll = rememberScrollState()
                                    Row(
                                        Modifier.weight(1f, fill = false).fadeEdges(scroll.canScrollBackward, scroll.canScrollForward).horizontalScroll(scroll).testTag("composer-tools"),
                                        horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically,
                                    ) { chips.forEach { it(Modifier) } }
                                } else chips.forEach { it(Modifier.weight(1f, fill = false)) }
                            }
                        }
                    },
                    plus = plus,
                    action = action,
                    hasMic = voice != null,
                    mic = mic,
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

/**
 * [ChatComposer]의 "답하기" 변형(issue #621 — 네이티브 그리핀 전용, 대응 SDUI 노드 없음). 답을 기다리는 동안 맨 아래 입력창 자리에 놓인다.
 * 머리 줄(작은 강조 글 [label] + 굵은 [question]) · 오른쪽 X(32dp 원, [onDismiss] = 답하지 않음) · [preview](고정폭 명령 미리보기) ·
 * [buttons](답 버튼 줄) · [note] 한 줄 · [draft]가 있으면 직접 답 칸 + ↑. [+]·모델 칩은 없다.
 * 바깥은 보통 입력창과 같은 둥근 면 — [tinted]면 TINTED 카드 바탕(선택지), 아니면 기본 면 + 주 색 1.5dp 테두리(허락).
 */
@Composable
internal fun AnswerComposer(
    label: String,
    question: String,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    tinted: Boolean = false,
    preview: String? = null,
    note: String? = null,
    draft: String? = null,
    onDraft: (String) -> Unit = {},
    placeholder: String = "직접 답 쓰기",
    onSend: () -> Unit = {},
    sending: Boolean = false,
    enabled: Boolean = true,
    buttons: @Composable () -> Unit,
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val soft = c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f)
    val shape = RoundedCornerShape(CardRadius)
    Column(modifier.fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
        Surface(
            Modifier.fillMaxWidth().floatingShadow(shape, c.isDark).testTag("composer-answer"),
            shape = shape,
            color = if (tinted) c.accentSoft else c.surfaceRaised,
            contentColor = c.text,
            border = if (tinted) floatingEdge(c) else BorderStroke(1.5.dp, c.accent),
        ) {
            Column(Modifier.padding(start = Space.LG, top = Space.MD, end = Space.SM, bottom = Space.MD),
                verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Row(verticalAlignment = Alignment.Top) {
                    Column(Modifier.weight(1f).padding(top = Space.XS), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(label, style = type.labelMedium, color = c.accent, fontWeight = FontWeight.Bold)
                        Text(question, style = type.titleSmall, maxLines = 4, overflow = TextOverflow.Ellipsis)
                    }
                    RoundIconButton(MoonletIcons.Close, "답하지 않기", onDismiss, Modifier.testTag("composer-dismiss"),
                        container = if (tinted) c.surfaceRaised else soft, content = c.text, enabled = enabled, size = 32.dp, iconSize = 18.dp)
                }
                Column(Modifier.padding(end = Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                    preview?.let {
                        Text(it, style = type.bodySmall.copy(fontFamily = FontFamily.Monospace), maxLines = 4,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.fillMaxWidth().background(c.track, RoundedCornerShape(8.dp)).padding(Space.SM))
                    }
                    buttons()
                    note?.let { Text(it, style = type.labelSmall, color = c.textMuted) }
                }
                if (draft != null) {
                    val canSend = enabled && draft.isNotBlank() && !sending
                    Row(Modifier.fillMaxWidth().padding(end = Space.XS).background(c.surfaceRaised, RoundedCornerShape(CardRadius))
                        .padding(start = Space.LG, end = Space.XS, top = Space.XS, bottom = Space.XS),
                        verticalAlignment = Alignment.CenterVertically) {
                        val textStyle = type.bodyLarge.copy(color = c.text)
                        BasicTextField(draft, onDraft, Modifier.weight(1f).padding(vertical = FieldPad).testTag("composer-answer-field"),
                            enabled = enabled, textStyle = textStyle, cursorBrush = SolidColor(c.accent), maxLines = 4,
                            decorationBox = { inner ->
                                Box {
                                    if (draft.isEmpty()) Text(placeholder, style = textStyle, color = c.textMuted, maxLines = 1)
                                    inner()
                                }
                            })
                        if (sending) RoundButton(null, "보내는 중", onClick = {}, bg = soft, tint = c.accent, tag = "composer-answer-send")
                        else RoundButton(MoonletIcons.ArrowUp, "답 보내기", onClick = { if (canSend) onSend() }, enabled = canSend,
                            bg = if (canSend) c.accent else soft, tint = if (canSend) c.onAccent else c.textFaint, tag = "composer-answer-send")
                    }
                }
            }
        }
    }
}

/** 결정 답하기 입력창([DecisionComposer])의 칩 하나 — 누르면 그 선택지로 답한다(글·첨부도 함께). */
internal class AnswerChip(val label: String, val recommended: Boolean, val onClick: () -> Unit)

/** 답에 붙이는 동영상 한 개 한도(LEADER-920) — 넘으면 고를 때 막는다(서버도 같은 값으로 거절한다). */
internal const val ANSWER_VIDEO_MAX = 100L * 1024 * 1024

/** 칩이 이보다 많으면(약 세 줄 넘음) 칩 줄을 가로로 밀어 본다 — 입력창이 화면을 다 덮지 않게(LEADER-920 "약 230dp"). */
private const val ChipsFlowMax = 7

/** 동영상을 붙이면 글 칸 위에 붙는 안내(LEADER-920). */
internal const val VIDEO_HINT = "AI는 동영상을 못 봐요 — 볼 곳을 한 줄 적어 주세요"

/**
 * 결정 답하기 입력창(LEADER-920 안 B). SDUI composer style="answer"([SduiAnswerComposer] — tf 결정 화면)와 네이티브 그리핀(결정)이 같이 쓴다.
 * 위에서부터: 머리 줄(주 색 12sp 굵게 [label] + 굵은 14sp [question] 두 줄까지 · 오른쪽 32dp X = [onClose], 보통 입력창으로) ·
 * 칩 줄([chips] — 줄바꿈, 32dp, 13sp 굵게 주 색 글자, text_muted 1dp 테두리, 추천만 accent_soft 바탕 + accent 테두리 + " · 추천") ·
 * 붙인 파일 줄 · 동영상 안내 · [+](그림·동영상) 글 칸 ↑. ↑([onFree])는 글이나 첨부가 있으면 켜진다 — 칩 없이 보낸 답("다른 방향").
 * 바깥은 보통 입력창과 같은 떠 있는 둥근 면(라이트 흰색 · 다크 입력창 면) — 노란 면은 쓰지 않는다.
 * [onAdd]가 null이면 [+]가 없다. 고를 때 [max]개·동영상 [ANSWER_VIDEO_MAX]를 넘는 것은 받지 않고 이유를 한 줄 보인다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun DecisionComposer(
    label: String,
    question: String,
    onClose: () -> Unit,
    chips: List<AnswerChip>,
    text: String,
    onText: (String) -> Unit,
    placeholder: String,
    files: List<ComposerFile>,
    onRemoveFile: (Int) -> Unit,
    onAdd: ((List<PickedImage>) -> Unit)?,
    max: Int,
    onFree: (() -> Unit)?,
    sending: Boolean,
    modifier: Modifier = Modifier,
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val soft = c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f)
    val busy = files.any { it.uploading }
    var refused by remember { mutableStateOf<String?>(null) }
    val add: ((List<PickedImage>) -> Unit)? = onAdd?.let { take ->
        { picked: List<PickedImage> ->
            val big = picked.filter { it.mime.startsWith("video/") && (it.size ?: 0) > ANSWER_VIDEO_MAX }
            val ok = (picked - big.toSet()).take((max - files.size).coerceAtLeast(0))
            refused = when {
                big.isNotEmpty() -> "동영상은 하나에 ${ANSWER_VIDEO_MAX / 1024 / 1024}MB까지 붙일 수 있어요"
                ok.size < picked.size -> "한 번에 ${max}개까지 붙일 수 있어요"
                else -> null
            }
            if (ok.isNotEmpty()) take(ok)
        }
    }
    val room = files.size < max
    val tiles = add?.let { a -> rememberPlusTiles(max, a).copy(files = null) } // 그림·동영상만(LEADER-920)
    var plusOpen by remember { mutableStateOf(false) }
    val canSend = onFree != null && !sending && !busy && (text.isNotBlank() || files.isNotEmpty())
    val shape = RoundedCornerShape(CardRadius)
    Column(modifier.fillMaxWidth().padding(top = Space.SM, bottom = Space.SM)) {
        Surface(
            Modifier.fillMaxWidth().floatingShadow(shape, c.isDark).testTag("composer-answer"),
            shape = shape, color = c.surfaceRaised, contentColor = c.text, border = floatingEdge(c),
        ) {
            Column(Modifier.padding(start = Space.LG, top = Space.MD, end = Space.SM, bottom = Space.SM),
                verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Row(verticalAlignment = Alignment.Top) {
                    Column(Modifier.weight(1f).padding(top = Space.XS), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(label, style = type.labelMedium.copy(fontSize = 12.sp), color = c.accent, fontWeight = FontWeight.Bold,
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(question, style = type.titleSmall.copy(fontSize = 14.sp), fontWeight = FontWeight.Bold, maxLines = 2,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.testTag("composer-answer-question"))
                    }
                    RoundIconButton(MoonletIcons.Close, "보통 입력창으로", onClose, Modifier.testTag("composer-dismiss"),
                        container = soft, content = c.text, size = 32.dp, iconSize = 18.dp)
                }
                val chip: @Composable (AnswerChip) -> Unit = { ch ->
                    val pill = RoundedCornerShape(16.dp)
                    Box(Modifier.height(32.dp).clip(pill)
                        .background(if (ch.recommended) c.accentSoft else c.surfaceRaised)
                        // 보통 칩 테두리는 text_muted — line은 입력창 면 위 1.36:1(다크 1.08:1)이라 3:1을 못 넘음(UX 판정, DV-1211 note 16).
                        .border(1.dp, if (ch.recommended) c.accent else c.textMuted, pill)
                        .clickable(enabled = !sending && !busy, onClick = ch.onClick)
                        .padding(horizontal = Space.MD).testTag(if (ch.recommended) "answer-chip-recommended" else "answer-chip"),
                        contentAlignment = Alignment.Center) {
                        Text(if (ch.recommended) "${ch.label} · 추천" else ch.label, style = type.labelLarge.copy(fontSize = 13.sp),
                            fontWeight = FontWeight.SemiBold, color = c.accent, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
                if (chips.size > ChipsFlowMax) Row(Modifier.padding(end = Space.SM).horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(Space.SM)) { chips.forEach { chip(it) } }
                else FlowRow(Modifier.padding(end = Space.SM), horizontalArrangement = Arrangement.spacedBy(Space.SM),
                    verticalArrangement = Arrangement.spacedBy(Space.SM)) { chips.forEach { chip(it) } }
                AttachmentRow(files, onRemoveFile)
                val note = refused ?: VIDEO_HINT.takeIf { files.any { it.mime.startsWith("video/") } }
                note?.let {
                    Text(it, style = type.labelSmall.copy(fontSize = 12.sp), color = if (refused != null) c.danger else c.textMuted,
                        modifier = Modifier.testTag("composer-answer-note"))
                }
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(Space.XS)) {
                    if (add != null) RoundButton(MoonletIcons.Add, "그림·동영상 붙이기", onClick = { plusOpen = true }, enabled = room && !sending,
                        bg = soft, tint = if (room) c.text else c.textFaint, tag = "composer-plus")
                    val textStyle = type.bodyLarge.copy(color = c.text)
                    BasicTextField(text, onText, Modifier.weight(1f).align(Alignment.CenterVertically).padding(vertical = FieldPad)
                        .testTag("composer-answer-field"),
                        enabled = !sending, textStyle = textStyle, cursorBrush = SolidColor(c.accent), maxLines = 4,
                        decorationBox = { inner ->
                            Box {
                                if (text.isEmpty()) Text(placeholder, style = textStyle, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                inner()
                            }
                        })
                    if (onFree != null) {
                        if (sending) RoundButton(null, "보내는 중", onClick = {}, bg = soft, tint = c.accent, tag = "composer-answer-send")
                        else RoundButton(MoonletIcons.ArrowUp, "답 보내기", onClick = { if (canSend) onFree() }, enabled = canSend,
                            bg = if (canSend) c.accent else soft, tint = if (canSend) c.onAccent else c.textFaint, tag = "composer-answer-send")
                    }
                }
            }
        }
    }
    if (plusOpen && tiles != null) {
        val close = { plusOpen = false }
        BottomSheet(close) {
            SheetFrame("그림·동영상 붙이기", close) { PlusTilesGrid(tiles.closingWith(close)) }
        }
    }
}

/**
 * 렌더러 30 composer style="answer"(LEADER-920 안 B — tf 결정 화면): [DecisionComposer]를 화면 정의로.
 * 글은 form[id], 첨부는 form[attach.id](고르는 즉시 attach.upload로 맡김). 칩은 choices[i].send를, ↑는 send를 그 값들과 함께 부른다.
 * X는 dismiss 명령(서버가 보통 입력창으로 다시 그린다).
 */
@Composable
private fun SduiAnswerComposer(composer: JsonObject, scope: RenderScope, modifier: Modifier, onSend: () -> Unit) {
    val id = composer.str("id") ?: return
    val attach = composer.obj("attach")
    val thumbs = remember { mutableStateMapOf<String, ByteArray>() }
    val attached = attach?.let { pickedOf(it, scope) }.orEmpty()
    val add = attach?.let { rememberAttach(it, scope, thumbs) }
    val press = rememberPress(scope)
    val send = composer.commands("send")
    DecisionComposer(
        label = composer.str("label").orEmpty(),
        question = composer.str("question").orEmpty(),
        onClose = { press.click(composer.commands("dismiss")) },
        chips = composer.objects("choices").map { ch ->
            AnswerChip(ch.str("label").orEmpty(), ch.bool("recommended") == true) { onSend(); press.click(ch.commands("send")) }
        },
        text = scope.form[id]?.text.orEmpty(),
        onText = { scope.onEdit(id, JsonPrimitive(it)) },
        placeholder = composer.str("placeholder").orEmpty(),
        files = attachedFiles(attached, thumbs),
        onRemoveFile = { i -> attach?.str("id")?.let { scope.onEdit(it, JsonArray(attached.filterIndexed { j, _ -> j != i })) } },
        onAdd = add,
        max = attach?.int("max") ?: 5,
        onFree = if (send.isEmpty()) null else ({ onSend(); press.click(send) }),
        sending = press.busy,
        modifier = modifier,
    )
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
 * - 아랫줄이 없으면([bar] 거짓, LEADER-876) 늘 접힌 줄 모양이다. 입력 칸은 자르지 않고 글 줄 수만큼 위로 자라며, 보내기는 한 줄이면 가운데·여러 줄이면 아래 끝.
 */
@Composable
internal fun OpenLayout(
    open: Float,
    hasPlus: Boolean,
    bar: Boolean = true,
    firstLine: () -> Float = { 0f },
    field: @Composable () -> Unit,
    tools: @Composable () -> Unit,
    plus: @Composable () -> Unit,
    action: @Composable () -> Unit,
    /** 보내기 왼쪽 8dp 마이크(LEADER-1305, UX-402 안 B) — 칩 줄은 그만큼(40 + 8) 더 일찍 끝난다. */
    hasMic: Boolean = false,
    mic: @Composable () -> Unit = {},
) = Layout(listOf(field, tools, plus, action, mic)) { (fieldM, toolsM, plusM, actionM, micM), constraints ->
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
    val one = if (bar && line > 0) minOf(pad + line + pad, text.height) else text.height
    val row = maxOf(one, btn)
    val height = mix(row, text.height + btn, open)
    val buttonY = if (!bar && one > btn) row - btn else mix((row - btn) / 2, text.height, open)
    // 보이는 칸: 접힘은 위 여백 + 첫 줄(둘째 줄 윗부분이 비치지 않게), 펼침은 칸 전체
    val shown = mix(one - pad, text.height, open)
    // 칩 줄은 보내기 버튼 앞 8에서 끝난다 — 마지막 칩(밀어 본 끝도)이 보내기에 붙지 않게(LEADER-625).
    // 마이크가 있으면 마이크 앞 8에서 끝난다 — 칩이 마이크 밑으로 들어가지 않게(UX-402)
    val micSlot = if (hasMic) btn + gap else 0
    val toolRow = toolsM.firstOrNull()?.measure(Constraints.fixed((w - plusSlot - btn - gap - micSlot).coerceAtLeast(0), btn))
    val plusButton = plusM.firstOrNull()?.measure(Constraints())
    val actionButton = actionM.first().measure(Constraints())
    val micButton = micM.firstOrNull()?.measure(Constraints())
    layout(w, height) {
        val textY = mix((row - one) / 2, 0, open)
        if (text.height <= one || shown >= text.height) text.place(left, textY)
        else text.placeWithLayer(left, textY) { clip = true; shape = TopPart(shown.toFloat()) }
        toolRow?.place(plusSlot, text.height)
        plusButton?.place(0, buttonY)
        actionButton.place(w - actionButton.width, buttonY)
        micButton?.place(w - actionButton.width - gap - micButton.width, buttonY)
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

/**
 * 옆으로 밀어 볼 것이 남은 쪽 끝을 흐리게 — 잘린 칩이 깨진 것이 아니라 더 있다는 표시(DV-608 오른쪽, LEADER-864 왼쪽).
 * DstIn 마스크라 바탕색과 상관없이 다크·라이트 같은 코드.
 */
internal fun Modifier.fadeEdges(start: Boolean, end: Boolean): Modifier = if (!start && !end) this else
    graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }.drawWithContent {
        drawContent()
        val w = ToolsFade.toPx().coerceAtMost(size.width)
        if (start) drawRect(Brush.horizontalGradient(listOf(Color.Transparent, Color.Black), startX = 0f, endX = w),
            topLeft = Offset.Zero, size = Size(w, size.height), blendMode = BlendMode.DstIn)
        if (end) drawRect(Brush.horizontalGradient(listOf(Color.Black, Color.Transparent), startX = size.width - w, endX = size.width),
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
 * 글이 바뀌어 폭이 달라지면 한 프레임에 튀지 않고 약 150ms 동안 이어서 바뀐다(UX-268 3, "브랜치" → "main").
 */
@Composable
internal fun ToolChip(
    label: String,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    /** 켜진 칩(UX-371 OOC) — DS "고른 칩": `text` 면 + `bg` 글 + ✓. */
    selected: Boolean = false,
    tag: String = "composer-tool",
    onClick: () -> Unit,
) {
    val c = MoonletTheme.colors
    Surface(onClick = onClick, enabled = enabled, shape = CircleShape, color = if (selected) c.text else LocalToolChipColor.current,
        contentColor = if (selected) c.bg else c.text,
        modifier = modifier.animateContentSize(tween(ToolChipResizeMillis)).heightIn(min = 40.dp).alpha(if (enabled) 1f else 0.6f)
            .focusProperties { canFocus = false }.testTag(tag).semantics { this.selected = selected }) {
        Box(Modifier.padding(horizontal = Space.LG), contentAlignment = Alignment.Center) {
            Text(if (selected) "✓ $label" else label, style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/**
 * 롤플레이 OOC 지시 입력(UX-371): 지시 글 · 지시 칸이 열렸나. [ChatComposer]가 아랫줄 맨 앞 OOC 칩과 대사 칸 위 지시 칸으로 그린다.
 * 칩 = 커서가 지시 칸에 있음. 켜면 지시 칸(끝)으로, 끄면 대사 칸(끝)으로 — 지시 글이 있으면 칸이 남아 함께 보내진다.
 */
internal class OocInput(
    val text: TextFieldValue,
    val onText: (TextFieldValue) -> Unit,
    val open: Boolean,
    val onOpen: (Boolean) -> Unit,
)

/**
 * 지시 칸(UX-371 1절): 대사 칸 위, 카드 안. 높이 44dp(길면 3줄까지), 면 `track`, 모서리 12dp, 머리 글 11sp "OOC · 지시",
 * 본문 14sp, 안내 글 "다음 장면·줄거리 지시", 오른쪽 ✕(누름 40dp) = 지시 글 지움.
 */
@Composable
private fun OocField(
    value: TextFieldValue,
    onValue: (TextFieldValue) -> Unit,
    focus: FocusRequester,
    onFocus: (Boolean) -> Unit,
    onClear: () -> Unit,
    onKey: (KeyEvent) -> Boolean,
    enabled: Boolean,
) {
    val c = MoonletTheme.colors
    val body = MaterialTheme.typography.bodyMedium.copy(fontSize = 14.sp, color = c.text)
    Row(
        Modifier.fillMaxWidth().padding(bottom = Space.XS).heightIn(min = 44.dp).clip(RoundedCornerShape(12.dp)).background(c.track)
            .testTag("composer-ooc-box"),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f).padding(start = Space.MD, top = Space.XS, bottom = Space.XS)) {
            Text("OOC · 지시", fontSize = 11.sp, lineHeight = 14.sp, color = oocHeadColor(c.textMuted, c.text, c.track), maxLines = 1)
            BasicTextField(
                value = value,
                onValueChange = onValue,
                modifier = Modifier.fillMaxWidth().focusRequester(focus).onFocusChanged { onFocus(it.isFocused) }
                    .onPreviewKeyEvent(onKey).testTag("composer-ooc"),
                enabled = enabled,
                textStyle = body,
                cursorBrush = SolidColor(c.accent),
                maxLines = 3,
                decorationBox = { inner ->
                    Box {
                        if (value.text.isEmpty()) Text("다음 장면·줄거리 지시", style = body, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        inner()
                    }
                },
            )
        }
        Box(Modifier.size(40.dp).focusProperties { canFocus = false }.clickable(onClick = onClear).testTag("composer-ooc-clear"),
            contentAlignment = Alignment.Center) {
            Icon(MoonletIcons.Close, contentDescription = "지시 지우기", tint = c.textMuted, modifier = Modifier.size(18.dp))
        }
    }
}

/** 지시 칸 머리 글 색: `text_muted`가 `track` 위 4.5:1이 안 되면 `text`(UX-371 수치). */
internal fun oocHeadColor(muted: Color, text: Color, track: Color): Color =
    if (com.stellaforge.moonlet.ui.theme.contrastRatio(muted, track) >= 4.5) muted else text

/** 칩 글이 바뀔 때 폭이 따라가는 시간(ms). */
private const val ToolChipResizeMillis = 150

/**
 * 입력창 마이크(LEADER-1305, UX-402 상태 표): 쉬는 중 = 회색 원 · 듣는 중 = 강조색 원 + 둘레가 1.2초마다 뜀(알파 0.35→0) ·
 * 받아쓰는 중 = 회색 원 안 로딩(보내는 중과 같은 모양). 설명은 상태마다 바뀐다.
 */
@Composable
private fun MicButton(state: VoiceState, onClick: () -> Unit, soft: Color) {
    val c = MoonletTheme.colors
    when (state) {
        VoiceState.IDLE -> RoundButton(MoonletIcons.Mic, "말로 입력", onClick = onClick, bg = soft, tint = c.text, tag = "composer-mic")
        VoiceState.TRANSCRIBING -> RoundButton(null, "받아쓰는 중", onClick = {}, bg = soft, tint = c.accent, tag = "composer-mic")
        VoiceState.LISTENING -> {
            val pulse by rememberInfiniteTransition(label = "mic").animateFloat(
                0f, 1f, infiniteRepeatable(tween(MicPulseMillis, easing = LinearEasing)), label = "mic-pulse",
            )
            val ring = c.accent
            Box(Modifier.drawBehind {
                drawCircle(ring.copy(alpha = 0.35f * (1f - pulse)), radius = size.minDimension / 2f * (1f + MicPulseGrow * pulse))
            }) {
                RoundButton(MoonletIcons.Mic, "듣기 멈추기", onClick = onClick, bg = c.accent, tint = c.onAccent, tag = "composer-mic")
            }
        }
    }
}

/** 듣는 중 둘레가 한 번 뛰는 시간(ms) · 커지는 비율(40dp → 52dp — 카드 안쪽 여백 8 안). */
private const val MicPulseMillis = 1_200
private const val MicPulseGrow = 0.3f

/** 원형 아이콘 버튼(40dp) — 입력창 [+]·마이크·보내기·중지. [icon]이 없으면 그 자리에 로딩 원(보내는 중). */
@Composable
private fun RoundButton(icon: ImageVector?, description: String, onClick: () -> Unit, bg: Color, tint: Color, tag: String, enabled: Boolean = true) =
    RoundIconButton(icon, description, onClick, Modifier.testTag(tag), container = bg, content = tint, enabled = enabled)
