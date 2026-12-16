package com.stellaforge.moonlet.ui.common

import androidx.compose.animation.core.animate
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.add
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.exclude
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarDefaults
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawOutline
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.inset
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.components.LocalScreenBackground
import com.stellaforge.moonlet.ui.components.TextPill
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.overlaySurfaceColor
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.launch

/** 로딩·에러 상태를 공통으로 다루는 화면용 ViewModel. */
abstract class ScreenViewModel : ViewModel() {
    var loading by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        protected set

    protected fun launch(block: suspend () -> Unit) {
        viewModelScope.launch {
            loading = true
            error = null
            try {
                block()
            } catch (e: ApiException) {
                error = e.message
            } finally {
                loading = false
            }
        }
    }

    fun dismissError() {
        error = null
    }
}

/**
 * 좁은 화면(폰)의 상단 바 상태. 화면 위 고정 영역은 이 상단 바 하나뿐이다 — 화면(ScreenScaffold)이
 * 제목·뒤로 가기·로딩 표시·화면 고유 동작을 여기에 올리고, 그 아래에 고정된 제목·버튼 줄을 따로 두지 않는다.
 * 넓은 화면(상단 바 없음)에서는 제공되지 않아 null이고, 그때는 화면 머리 한 줄에 같은 것을 그린다.
 */
class TopBarState {
    var title by mutableStateOf<String?>(null)
    /** 제목 아래 작은 한 줄(렌더러 10 화면 subtitle, 예: 그리핀 세션 상태). 없으면 제목 한 줄. */
    var subtitle by mutableStateOf<String?>(null)
    /** 제목 끝의 작은 표시(예: 그리핀 알파 대화 화면의 '알파', LEADER-723). 없으면 제목만. */
    var badge by mutableStateOf<String?>(null)
    /** 제목 앞 24dp 문양(예: 노바 대화의 노바 문양, LEADER-889). 테마 색으로 물들이지 않고 그대로 그린다. 없으면 제목만. */
    var titleIcon by mutableStateOf<ImageVector?>(null)
    var onBack by mutableStateOf<(() -> Unit)?>(null)
    /** 뒤로 버튼 자리의 아이콘(선택 모드 앱 바의 ✕ — [SelectionBar]). null이면 ←. */
    var backIcon by mutableStateOf<ImageVector?>(null)
    var loading by mutableStateOf(false)
    var actions by mutableStateOf<(@Composable () -> Unit)?>(null)
    /** 제목을 누르면 할 일(예: tf 티켓 번호 복사, moonlet #163). 없으면 제목은 누를 수 없다. */
    var onTitleClick by mutableStateOf<(() -> Unit)?>(null)
    /** 화면 바탕(예: 카드 화면의 bg_grouped). 맨 위에서는 상단 바가 이 색이라 본문과 한 면으로 보인다. null이면 bg. */
    var background by mutableStateOf<Color?>(null)
    /** 본문이 맨 위에서 내려갔는지. 내려가면 상단 바가 면 + 아래 선으로 본문과 나뉜다(moonlet #181). */
    var scrolled by mutableStateOf(false)
}

val LocalTopBar = staticCompositionLocalOf<TopBarState?> { null }

/**
 * 넓은 화면 틀(상단 바 없음)의 바탕. 화면(ScreenScaffold)이 자기 바탕(예: bg_grouped)을 올리면 틀이 그 색을
 * 안전 영역(macOS 신호등 줄·태블릿 시스템 바) 밑까지 칠해, 본문 위아래에 다른 색 띠가 남지 않는다(DV-481).
 */
class FrameBackground {
    var color by mutableStateOf<Color?>(null)
}

val LocalFrameBackground = staticCompositionLocalOf<FrameBackground?> { null }

/**
 * 폰 하단 탭 바(떠 있는 알약)가 본문 아래쪽을 가리는 높이. 본문은 탭 바 뒤까지 이어지고,
 * 스크롤 목록은 끝에 이만큼 빈 칸을 둬 마지막 줄·떠 있는 버튼이 가리지 않게 한다(moonlet #181). 넓은 화면은 0.
 */
val LocalBottomBarInset = staticCompositionLocalOf { 0.dp }

/**
 * 폰 상단 바(+ 상태 표시줄)가 본문 위쪽을 가리는 높이. 본문은 화면 맨 위(상태 표시줄 뒤)부터 그리고, 스크롤 목록은
 * 위에 이만큼 빈 칸을 둬 맨 위에서는 첫 줄이 상단 바 아래에 보이게 한다 — 스크롤하면 반투명 상단 바·상태 표시줄 뒤로
 * 내용이 비쳐 지나간다(DV-494). 넓은 화면은 0.
 * 값이 아니라 읽는 함수다: 상단 바가 스크롤로 숨는 동안 매 프레임 바뀌는데, 값으로 넘기면 읽는 화면 전체가 매 프레임
 * 다시 구성된다(#601). 여백은 [insetPadding]으로 배치 때 읽고, 컴포지션에서는 부르지 않는다.
 */
val LocalTopBarInset = staticCompositionLocalOf<() -> Dp> { NoTopBarInset }

/** 상단 바가 가리지 않음(넓은 화면, 고정 줄 아래 본문). */
val NoTopBarInset: () -> Dp = { 0.dp }

/**
 * 위 = [extraTop] + [top](), 아래 = [bottom]인 여백. [top]은 배치(measure) 때 읽어 상단 바가 숨는 동안 다시 구성하지 않고
 * 다시 배치만 한다(#601). LazyColumn의 contentPadding이나 Modifier.padding에 그대로 준다.
 */
fun insetPadding(top: () -> Dp, extraTop: Dp = 0.dp, bottom: Dp = 0.dp): PaddingValues = InsetPadding(top, extraTop, bottom)

/** 같은 읽는 함수·값이면 같다 — 다시 구성될 때마다 LazyColumn이 배치 정책을 새로 만들지 않게. */
private data class InsetPadding(val top: () -> Dp, val extraTop: Dp, val bottom: Dp) : PaddingValues {
    override fun calculateTopPadding(): Dp = extraTop + top()
    override fun calculateBottomPadding(): Dp = bottom
    override fun calculateLeftPadding(layoutDirection: LayoutDirection): Dp = 0.dp
    override fun calculateRightPadding(layoutDirection: LayoutDirection): Dp = 0.dp
}

/**
 * OS가 WindowInsets로 알려 주지 않는, 내용이 피할 자리. macOS 데스크톱의 투명 제목 표시줄(신호등 버튼 줄)이 쓴다(DV-481).
 * 폰은 OS가 상태 표시줄·내비게이션 바를 알려 주므로 0. 화면 그림 시험은 여기에 가짜 시스템 바를 넣는다.
 */
val LocalExtraInsets = staticCompositionLocalOf { WindowInsets(0, 0, 0, 0) }

/**
 * 글·버튼이 피할 자리 = OS 안전 영역(상태 표시줄·노치·내비게이션 바·홈 인디케이터·키보드) + [LocalExtraInsets].
 * 배경은 이 자리까지 칠하고(edge-to-edge), 화면 틀(상단 바·탭 바·사이드바·본문)이 각자 이만큼 안으로 들인다(DV-481).
 */
val appSafeInsets: WindowInsets
    @Composable get() = WindowInsets.safeDrawing.add(LocalExtraInsets.current)

/**
 * 화면 아래에서 글·버튼이 피할 높이(내비게이션 바·홈 인디케이터). 탭 바가 숨어도 입력창·스낵바가 그 밑으로 들어가지 않게 한다.
 * 키보드가 올라와 있으면 0 — 앱 뿌리(MoonletApp)가 이미 본문을 키보드 위에서 끝낸다(DV-404).
 */
val safeBottom: Dp
    @Composable get() = appSafeInsets.only(WindowInsetsSides.Bottom).exclude(keyboardInsets).asPaddingValues().calculateBottomPadding()

/**
 * 키보드 높이를 시험에서 넣는 자리. null이면 OS 값(WindowInsets.ime). JVM에는 키보드가 없어, 화면 그림 시험이 Android처럼
 * [LocalExtraInsets] 아래 몫과 이것을 함께 키보드 높이로 넣는다 — [appSafeInsets]의 아래 몫에 키보드가 들어 있는 것까지 흉내 낸다(DV-593).
 */
val LocalKeyboardInsets = staticCompositionLocalOf<WindowInsets?> { null }

/**
 * 키보드가 가리는 높이. [appSafeInsets](safeDrawing)의 아래 몫에도 이 높이가 들어 있다 — 앱 뿌리가 이미 본문을 키보드 위에서
 * 끝내므로, 화면 틀·화면이 아래 여백을 셀 때는 [safeBottom]처럼 이것을 빼야 한다. 빼지 않으면 키보드 높이가 두 번 들어
 * 입력창이 키보드 높이만큼 더 떠오른다(DV-593).
 */
val keyboardInsets: WindowInsets
    @Composable get() = LocalKeyboardInsets.current ?: WindowInsets.ime

/**
 * 폰 상단 바·하단 탭 바를 스크롤에 따라 숨기고 보이는 정도(moonlet #224·DV-414, Gmail의 enterAlways 상단 바처럼).
 * `hidden` 0=완전히 보임~1=완전히 숨음. [connection]을 본문에
 * [androidx.compose.ui.input.nestedscroll.nestedScroll]로 걸면, 양방향 모두 같은 식 하나로 문턱 없이 비례해
 * 움직인다 — 전진(핸들이 위로, `consumed.y` 음수)은 목록이 실제로 움직인 만큼(onPostScroll), 반대(핸들이 아래로,
 * `available.y` 양수)는 목록이 쓰기 전에 끈 만큼(onPreScroll) [maxHidePx]를 기준으로 비례해 바뀐다 — 스크롤을
 * 소비하지 않아(Offset.Zero) 본문 스크롤은 그대로다. 화면을 옮기거나 뒤로 가면 [show]로 되돌린다.
 *
 * 전진은 목록이 쓴 양(onPostScroll의 consumed)으로, 반대는 목록이 쓰기 전 양(onPreScroll의 available)으로 보는
 * 것은 비대칭이 아니라 각 방향에 맞는 신호다: 터치 드래그는 목록이 더 못 움직여도 pre-scroll을 보내므로, 전진을
 * pre-scroll로 세면 스크롤할 것이 없는 짧은 화면도 숨는다(moonlet #240) — 그래서 전진은 실제로 움직인 양만 본다.
 * 반대로, 목록이 맨 위에 닿아 더 못 올라가도(onPostScroll의 consumed가 0) 손으로 당기는 양은 pre-scroll로 그대로
 * 들어오므로, 반대 방향은 그 양을 봐야 맨 위에서 당겨도 다시 보인다.
 * 단, 본문이 한 번이라도 실제로 스크롤된 화면이면 목록 끝에 닿아 남은 전진 양(onPostScroll의 available)도 숨기는 데
 * 쓴다 — 첫 화면보다 조금만 긴 화면은 바가 다 숨기 전에 목록이 끝나, 반쯤 숨었다가 손을 떼면 도로 나왔다(DV-428,
 * Gmail은 스크롤되는 화면이면 길이와 상관없이 다 숨는다). 이 판단은 화면 틀 한 곳에서 하므로 모든 스크롤 화면이 같다 —
 * 그리핀 대화 화면(맨 아래 입력창)도 예외가 아니다(DV-439). nestedScroll은 화면 좌표(손가락 방향)로 값을 넘기므로,
 * 최신이 아래인 역방향 목록(reverseLayout)이어도 "내용을 위로 밀면 숨고 아래로 끌면 나온다"가 똑같다.
 *
 * 전진 드래그 중 손떨림으로 섞이는 1~2px짜리 역방향 샘플(moonlet #241)은 크기가 아니라 방향으로 거른다:
 * 역방향 샘플이 이어진 합이 [noiseFloorPx]를 넘기 전까지는 반응하지 않고, 넘은 뒤로는 샘플이 아무리 작아도 그만큼
 * 비례해 보인다. 전진 샘플이 오면 합을 버린다(moonlet #266 — 예전처럼 샘플 하나하나에 바닥을 걸면, 손가락 샘플은
 * 프레임마다 오므로 초당 약 180dp(60Hz)보다 천천히 올릴 때 모든 샘플이 바닥 아래라 바가 영영 안 나왔다).
 * 합이 바닥을 넘는 순간에도 그 샘플만큼만 움직여, 문턱을 넘어 완전히 보임으로 한 번에 튀지 않는다(DV-390·DV-414).
 *
 * 손을 떼거나 플링이 거의 멈출 것 같으면([onPreFling]의 속도가 [settleVelocityPx]보다 작으면), 절반쯤 걸친 채로
 * 두지 않고 더 가까운 쪽(다 보임/다 숨음)에 짧게 움직여 붙는다(Gmail 상단 바의 snap — 한 프레임에 바로 바꾸면
 * 바와 본문 위 여백이 함께 튄다, moonlet #266). 플링 속도가 있으면 계속 스크롤될 테니 그대로 두고 이어지는
 * onPreScroll·onPostScroll에 맡긴다.
 */
class ChromeVisibility(
    private val maxHidePx: Float,
    private val noiseFloorPx: Float = 0f,
    private val settleVelocityPx: Float = 0f,
) {
    var hidden by mutableStateOf(0f)
        private set

    /**
     * 대화 화면(맨 아래 입력창)이 떠 있다. 참이면 폰 하단 탭 바를 치운다(입력창이 화면 맨 아래를 쓴다, DV-411).
     * 상단 바는 다른 화면과 같은 규칙으로 스크롤에 따라 숨고 나온다(DV-439 — 집주인이 대화 화면의 고정 예외를 원하지 않음).
     */
    var chatScreen by mutableStateOf(false)

    /** 지금 이어지고 있는 역방향(핸들이 아래로) 샘플의 합. 전진 샘플이나 손을 떼면 0이 된다(moonlet #266). */
    private var backwardRun = 0f

    /** 이 화면의 본문이 한 번이라도 실제로 스크롤됐다 — 스크롤할 것이 없는 짧은 화면과 가른다(#240). [show]로 버린다. */
    private var scrollable = false

    val connection = object : NestedScrollConnection {
        override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
            if (available.y < 0f) {
                backwardRun = 0f
            } else if (available.y > 0f) {
                backwardRun += available.y
                if (backwardRun > noiseFloorPx) scrollTo((hidden - available.y / maxHidePx).coerceIn(0f, 1f))
            }
            return Offset.Zero
        }

        override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
            if (consumed.y != 0f) scrollable = true
            // 목록이 끝에 닿아 남은 전진 양(available)도, 이 화면이 스크롤되는 화면이면 마저 숨기는 데 쓴다(DV-428).
            val forward = consumed.y + if (scrollable) available.y.coerceAtMost(0f) else 0f
            if (forward < 0f) scrollTo((hidden - forward / maxHidePx).coerceIn(0f, 1f))
            return Offset.Zero
        }

        override suspend fun onPreFling(available: Velocity): Velocity {
            backwardRun = 0f
            if (hidden > 0f && hidden < 1f && abs(available.y) < settleVelocityPx) {
                val target = if (hidden > 0.5f) 1f else 0f
                animate(hidden, target, animationSpec = tween(ChromeSettleMillis)) { value, _ -> hidden = value }
            }
            return Velocity.Zero
        }
    }

    fun show() {
        hidden = 0f
        scrollable = false
    }

    /** 스크롤이 숨김 정도를 바꾼 횟수. 뒤로 가기 애니메이션 도중 이것이 바뀌면 스크롤이 이긴다(DV-1639). */
    private var scrolled = 0

    private fun scrollTo(value: Float) {
        if (value != hidden) scrolled++
        hidden = value
    }

    /**
     * 탭 첫 화면의 뒤로 제스처(predictive back)를 따라 바를 보인다: 숨김 = [start] × (1 − [progress])(DV-1639, 집주인 지시 LEADER-1017).
     * 같은 화면이라 [scrollable]은 그대로 둔다([show]는 새 화면용).
     */
    fun backProgress(start: Float, progress: Float) {
        hidden = (start * (1f - progress.coerceIn(0f, 1f))).coerceIn(0f, 1f)
    }

    /** 지금 값에서 [target]까지 짧게 움직인다(뒤로 제스처 취소 → 시작 값, 완료·버튼 → 0). 도중에 스크롤하면 스크롤이 이긴다. */
    suspend fun animateTo(target: Float) {
        val mark = scrolled
        animate(hidden, target.coerceIn(0f, 1f), animationSpec = tween(ChromeSettleMillis)) { value, _ ->
            if (scrolled == mark) hidden = value
        }
    }

    /** 숨은 바를 짧게 애니메이션해 다 보인다(뒤로 가기 완료·버튼 뒤로). 스크롤 위치·[scrollable]은 건드리지 않는다. */
    suspend fun animateShow() = animateTo(0f)
}

/**
 * 화면 틀이 한 곳에 두는 스낵바(DV-444). 화면들은 [LocalSnackbar]의 [host]로 띄우기만 하고, 자리는 틀이 정한다 —
 * 폰은 탭 바 바로 위에서 탭 바가 숨는 만큼 같이 내려오고, 맨 아래 입력창이 있으면 그 위에 뜬다([snackbarBottom]).
 */
@Stable
class SnackbarSpot {
    val host = SnackbarHostState()

    /** 맨 아래 입력창(대화 화면)이 화면 아래에서 차지하는 높이. 입력창이 없으면 0. */
    var composerHeight by mutableStateOf(0.dp)

    /** 지금 뜬 스낵바가 화면 아래에서 차지하는 높이. 없으면 0 — 데스크톱 웹뷰가 그만큼 줄어 스낵바를 가리지 않는다(LEADER-1101). */
    var shownHeight by mutableStateOf(0.dp)

    // 화면마다 알린 떠 있는 것(🔍·[+]·전송 띠)의 위 끝. 화면(칸)이 여럿 떠 있어도 서로 지우지 않게 알린 쪽마다 따로 둔다.
    private val floating = mutableStateMapOf<Any, Dp>()

    /** 아래에 떠 있는 버튼·거르기 칸·전송 띠 중 가장 높은 것의 위 끝(화면 아래에서). 없으면 0 — [ReportFloatingTop]이 알린다(UX-447). */
    val floatingTop: Dp get() = floating.values.maxOrNull() ?: 0.dp

    internal fun reportFloating(owner: Any, top: Dp) {
        if (top > 0.dp) floating[owner] = top else floating.remove(owner)
    }

    internal fun clearFloating(owner: Any) {
        floating.remove(owner)
    }
}

val LocalSnackbar = staticCompositionLocalOf<SnackbarSpot?> { null }

/**
 * 이 화면의 떠 있는 것(🔍·[+]·전송 띠) 위 끝 [top]을 화면 틀에 알려 스낵바가 그 위에 뜨게 한다(UX-447, issue #1096).
 * [BottomFade]에 넘기는 값과 같은 것을 준다. 화면을 떠나면 지운다. 입력창은 [SnackbarSpot.composerHeight]로 따로 알린다.
 */
@Composable
fun ReportFloatingTop(top: Dp) {
    val spot = LocalSnackbar.current ?: return
    val owner = remember { Any() }
    SideEffect { spot.reportFloating(owner, top) }
    DisposableEffect(spot) { onDispose { spot.clearFloating(owner) } }
}

/**
 * 스낵바 아래 여백: 보이는 만큼의 탭 바([barInset] × (1 − [hidden])), 입력창 높이, 떠 있는 것의 위 끝 + [Space.SM] 중 가장 큰 것 —
 * 어느 것도 가리지 않는다(UX-447). [floatingTop]이 0이면 예전과 같다.
 */
fun snackbarBottom(barInset: Dp, hidden: Float, composerHeight: Dp, floatingTop: Dp = 0.dp): Dp =
    maxOf(barInset * (1f - hidden), composerHeight, if (floatingTop > 0.dp) floatingTop + Space.SM else 0.dp)

/**
 * 화면 틀의 스낵바. [bottom] 위에 화면 너비로 뜬다(폰·넓은 화면이 같이 쓴다). 넓은 화면은 [SnackbarMaxWidth]로 가운데.
 * 다크는 메뉴보다 한 단계 높은 띄운 면(6dp 높이 색 + [floatingEdge], LEADER-802), 라이트는 Material 기본 그대로.
 */
@Composable
fun FrameSnackbar(spot: SnackbarSpot, bottom: Dp, modifier: Modifier = Modifier) {
    val raised = overlaySurfaceColor()
    val edge = floatingEdge(MoonletTheme.colors)
    val density = LocalDensity.current
    val height = Modifier.onSizeChanged { px -> spot.shownHeight = with(density) { if (spot.host.currentSnackbarData == null) 0.dp else px.height.toDp() } }
    androidx.compose.runtime.LaunchedEffect(spot.host.currentSnackbarData) { if (spot.host.currentSnackbarData == null) spot.shownHeight = 0.dp }
    SnackbarHost(spot.host, modifier.then(height).padding(bottom = bottom).padding(16.dp).widthIn(max = SnackbarMaxWidth).fillMaxWidth()) { data ->
        if (raised == null) Snackbar(data)
        else Snackbar(data, Modifier.snackbarEdge(edge, SnackbarDefaults.shape), containerColor = raised)
    }
}

/** 스낵바 면 둘레의 테두리. M3 `Snackbar(data)`는 받은 modifier 뒤에 바깥 여백 12dp를 붙이니, `border`로는 면보다 12dp 바깥에 그려진다 — 그 여백만큼 안쪽에 그린다. */
private fun Modifier.snackbarEdge(edge: BorderStroke, shape: Shape): Modifier = drawWithContent {
    drawContent()
    val w = edge.width.toPx()
    val pad = 12.dp.toPx() + w / 2
    inset(pad) {
        drawOutline(shape.createOutline(size, layoutDirection, this), edge.brush, style = Stroke(w))
    }
}

/** 넓은 화면에서 스낵바가 본문 끝까지 늘어나지 않게 하는 폭(Material 스낵바 최대 폭 600dp + 안쪽 여백). */
val SnackbarMaxWidth = 624.dp

/** 화면이 새로 보이거나 뒤로 갈 때 [ChromeVisibility.show]를 부를 수 있게 공통 화면 틀이 내려주는 것. 없으면(넓은 화면) null. */
val LocalChromeVisibility = staticCompositionLocalOf<ChromeVisibility?> { null }

/** 전진 드래그 중 손떨림으로 섞이는 역방향 샘플(moonlet #241)을 거르는 아주 작은 문턱 — 이어진 역방향 합에 건다(#266). */
private val ChromeNoiseFloor = 3.dp

/** 손을 뗀 뒤 가까운 쪽으로 붙는 데 걸리는 시간(ms). 짧게 움직여 붙어 바·본문이 한 프레임에 튀지 않는다(#266). */
private const val ChromeSettleMillis = 150

/** 손을 뗀 뒤 이보다 느린 플링(거의 멈춤)이면 다 보임/다 숨음 중 가까운 쪽으로 붙는다(Gmail 상단 바의 snap). */
private val ChromeSettleVelocity = 80.dp

/** [ChromeVisibility]를 기기 밀도에 맞는 숨김 거리로 하나 만든다. [hideDistance]만큼 쓸어 넘기면 다 숨는다. */
@Composable
fun rememberChromeVisibility(hideDistance: Dp): ChromeVisibility {
    val density = LocalDensity.current
    return remember {
        with(density) {
            ChromeVisibility(
                maxHidePx = hideDistance.toPx(),
                noiseFloorPx = ChromeNoiseFloor.toPx(),
                settleVelocityPx = ChromeSettleVelocity.toPx(),
            )
        }
    }
}

/**
 * 폰 상단 바. 화면이 올린 제목·동작을 그리고, 아무 화면도 올리지 않았으면 [fallbackTitle](없으면 Moonlet)을 띄운다.
 * 맨 위에서는 화면 바탕과 같은 색, 본문이 스크롤되면 92% 면 + 아래 1dp 선(moonlet #181). 선은 그려 넣기만 해 높이는 그대로다.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MoonletTopBar(state: TopBarState, fallbackTitle: String? = null, fallbackBack: (() -> Unit)? = null) {
    val c = MoonletTheme.colors
    TopAppBar(
        modifier = if (state.scrolled) Modifier.coveringEdge(c.line, lineAtTop = false) else Modifier,
        // 바 색은 상태 표시줄·노치 밑까지 칠하고, 제목·버튼만 그 아래로(DV-481).
        windowInsets = appSafeInsets.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Top),
        title = {
            val title = state.title ?: fallbackTitle
            val subtitle = state.subtitle
            TitleIcon(state.titleIcon.takeIf { title != null }) {
                if (title != null && subtitle != null) Column(Modifier.titleClick(state.onTitleClick)) {
                    BadgedTitle(state.badge) { m ->
                        Text(title, m, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
                    }
                    Text(subtitle, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall)
                }
                else if (title != null) BadgedTitle(state.badge, Modifier.titleClick(state.onTitleClick)) { m ->
                    Text(title, m, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                else Text("Moonlet", color = c.accent, fontWeight = FontWeight.Bold)
            }
        },
        navigationIcon = {
            (state.onBack ?: fallbackBack)?.let { back ->
                val icon = state.backIcon.takeIf { state.onBack != null }
                IconButton(onClick = back) { Icon(icon ?: MoonletIcons.Back, contentDescription = if (icon != null) "선택 끝내기" else "뒤로") }
            }
        },
        actions = {
            // 새로고침 버튼은 두지 않는다 — 화면은 실시간 갱신·다시 열 때 불러오기로 새로 받는다(LEADER-600). 로딩 표시만 남긴다.
            if (state.loading) CircularProgressIndicator(Modifier.padding(8.dp).size(20.dp), strokeWidth = 2.dp)
            state.actions?.invoke()
        },
        // 늘 반투명이다: 본문이 상단 바 뒤까지 그려져(DV-494), 스크롤해 올라간 내용이 바 뒤로 비친다. 맨 위에서는 뒤가 같은 바탕이라 한 면으로 보인다.
        colors = TopAppBarDefaults.topAppBarColors(
            containerColor = if (state.scrolled) c.covering else (state.background ?: c.bg).copy(alpha = CoveringAlpha),
            titleContentColor = c.text,
        ),
    )
}

/**
 * 화면 틀. 제목·로딩 표시·[actions](화면 고유 버튼)는 폰에서는 상단 바에 올리고 본문 위에 따로 줄을 두지 않는다.
 * 상단 바가 없는 넓은 화면에서만 본문 머리에 한 줄로 그린다. [onTitleClick]이 있으면 그 제목을 누를 수 있다.
 * [background]는 화면 바탕(카드 화면은 bg_grouped, 없으면 바깥 바탕 bg). [scrolled]는 본문이 맨 위에서 내려갔는지 —
 * 폰 상단 바가 이 둘로 색·선을 정한다(moonlet #181).
 * 새로고침 버튼은 없다(LEADER-600): 서버 정의 화면은 실시간 갱신을 받고, 전용 화면은 열 때마다 다시 불러온다.
 */
@Composable
fun ScreenScaffold(
    title: String,
    loading: Boolean,
    error: String?,
    onBack: (() -> Unit)? = null,
    actions: (@Composable () -> Unit)? = null,
    onTitleClick: (() -> Unit)? = null,
    background: Color? = null,
    scrolled: Boolean = false,
    subtitle: String? = null,
    /** 넓은 화면 머리 줄 맨 왼쪽(뒤로 가기 앞)에 둘 버튼 — 두 칸의 왼쪽 칸 접기(LEADER-691). 상단 바가 있는 폰에서는 쓰지 않는다. */
    leading: (@Composable () -> Unit)? = null,
    /** 제목 끝의 작은 표시(예: '알파', LEADER-723). 제목이 길면 제목만 말줄임하고 표시는 늘 보인다. */
    badge: String? = null,
    /** 제목 앞 24dp 문양(예: 노바, LEADER-889) — 물들이지 않고 그대로 그린다. 제목이 길어도 문양은 늘 보인다. */
    titleIcon: ImageVector? = null,
    /** 뒤로 버튼 자리 아이콘(선택 모드의 ✕). null이면 ←. */
    backIcon: ImageVector? = null,
    /**
     * 상단 바가 없을 때 기본 머리 줄 대신 그릴 것 — 다른 화면 안에 끼워 넣은 화면(브리핑 기사 상세의 노바 바텀시트, UX-273)이
     * 제 머리를 따로 그릴 때 빈 것을 준다. null이면 기본 머리 줄.
     */
    header: (@Composable () -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    val topBar = LocalTopBar.current
    if (topBar != null) {
        SideEffect { topBar.backIcon = backIcon }
        // 상단 바에 제목·뒤로 가기·동작을 올린다(화면을 떠나면 원래대로).
        // 동작은 매번 새 람다라, 상단 바에는 늘 최신 것을 부르는 고정 람다를 둔다.
        val currentActions by rememberUpdatedState(actions)
        val currentTitleClick by rememberUpdatedState(onTitleClick)
        val hasActions = actions != null
        val hasTitleClick = onTitleClick != null
        DisposableEffect(topBar, onBack, title, hasActions, hasTitleClick) {
            topBar.onBack = onBack
            topBar.title = title
            topBar.actions = if (hasActions) ({ currentActions?.invoke() }) else null
            topBar.onTitleClick = if (hasTitleClick) ({ currentTitleClick?.invoke() }) else null
            onDispose {
                topBar.onBack = null
                topBar.title = null
                topBar.subtitle = null
                topBar.badge = null
                topBar.titleIcon = null
                topBar.backIcon = null
                topBar.actions = null
                topBar.onTitleClick = null
                topBar.loading = false
                topBar.background = null
                topBar.scrolled = false
            }
        }
        // 컴포지션 중에 다른 상태를 바로 쓰지 않도록 SideEffect로 넘긴다.
        SideEffect {
            topBar.loading = loading
            topBar.subtitle = subtitle
            topBar.badge = badge
            topBar.titleIcon = titleIcon
            topBar.background = background
            topBar.scrolled = scrolled
        }
    } else LocalFrameBackground.current?.let { frame ->
        DisposableEffect(frame, background) {
            frame.color = background
            onDispose { frame.color = null }
        }
    }
    // 위·아래 여백은 바깥에 두지 않는다. 바깥에 두면 상단 바 아래·하단 막대 위에 스크롤 안 되는 빈 띠가 생긴다(#172).
    // 본문은 스크롤 안쪽에 [ScreenContentPadding]을 준다.
    val bg = if (background != null) Modifier.background(background) else Modifier
    Column(Modifier.fillMaxSize().then(bg).padding(horizontal = ScreenSide), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (topBar == null && header != null) header()
        else if (topBar == null) Row(Modifier.padding(top = ScreenEdge), verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null || leading != null) {
                // 아이콘을 본문 왼쪽 선에 맞춘다(IconButton 안쪽 여백만큼 당김).
                Row(Modifier.offset(x = (-12).dp), verticalAlignment = Alignment.CenterVertically) {
                    leading?.invoke()
                    if (onBack != null) IconButton(onClick = onBack) {
                        Icon(backIcon ?: MoonletIcons.Back, contentDescription = if (backIcon != null) "선택 끝내기" else "뒤로")
                    }
                }
            }
            // 제목·부제는 폰 상단 바처럼 한 줄 말줄임 — 좁은 왼쪽 칸에서 긴 경로가 머리 줄을 늘리지 않게(UP-234)
            Box(Modifier.weight(1f)) {
                TitleIcon(titleIcon) {
                    Column {
                        BadgedTitle(badge, Modifier.titleClick(onTitleClick)) { m ->
                            Text(title, m, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.headlineSmall)
                        }
                        subtitle?.let { Text(it, color = MoonletTheme.colors.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall) }
                    }
                }
            }
            if (loading) CircularProgressIndicator(Modifier.padding(8.dp).padding(end = 4.dp), strokeWidth = 2.dp)
            actions?.invoke()
        }
        // 고정된 오류 줄은 스크롤되지 않으니 상단 바 아래에 두고, 그 아래 본문은 상단 바 몫을 다시 띄우지 않는다(DV-494).
        val barTop = LocalTopBarInset.current
        error?.let { Text(it, if (topBar == null) Modifier else Modifier.padding(insetPadding(barTop, ScreenEdge)), color = MoonletTheme.colors.danger) }
        Box(Modifier.fillMaxWidth().weight(1f)) {
            CompositionLocalProvider(
                LocalScreenBackground provides background,
                LocalTopBarInset provides if (error != null) NoTopBarInset else barTop,
                content = content,
            )
        }
    }
}

/** [ScreenScaffold] 본문의 위·아래 화면 여백(상단 바·탭 바 몫은 뺀 것). */
internal val ScreenEdge = 16.dp

/** [ScreenScaffold] 본문의 좌우 여백(토큰 [Inset.PAGE] — 전폭 목록 줄의 안쪽 여백과 같다). */
val ScreenSide = Inset.PAGE

/**
 * [ScreenScaffold] 본문의 위·아래 여백. 스크롤 목록의 contentPadding(또는 스크롤 안쪽 padding)으로 준다.
 * 폰에서는 아래에 떠 있는 탭 바 높이([LocalBottomBarInset])를 더해 마지막 줄이 탭 바에 가리지 않는다.
 * 위 여백은 배치 때 읽으니(#601) 컴포지션에서 calculateTopPadding()을 부르지 않는다.
 */
val ScreenContentPadding: PaddingValues
    @Composable get() = insetPadding(LocalTopBarInset.current, ScreenEdge, ScreenEdge + LocalBottomBarInset.current)

/** 목록이 맨 위에서 내려갔는지(상단 바 선 표시용). 스크롤할 때마다가 아니라 참·거짓이 바뀔 때만 다시 그린다. */
@Composable
fun LazyListState.scrolledState(): Boolean {
    val scrolled by remember(this) { derivedStateOf { firstVisibleItemIndex > 0 || firstVisibleItemScrollOffset > 0 } }
    return scrolled
}

/** 고정 층(상단 바)이 본문을 가리고 있을 때의 면: 92% surface(moonlet #181). */
val MoonletColors.covering: Color get() = surface.copy(alpha = CoveringAlpha)

/** 본문 위에 떠 있는 층(상단 바·상태 표시줄 가림막)의 불투명도 — 뒤의 내용이 살짝 비친다. */
const val CoveringAlpha = 0.92f

/**
 * 고정 층이 본문을 가리고 있을 때 본문 쪽 끝에 긋는 1dp [line] — 상단 바는 아래([lineAtTop] 거짓), 맨 아래 입력창은 위.
 * [fill]이 있으면 층 전체를 그 면으로 깐다. [bleed]만큼 좌우로 넘쳐 그린다(본문 좌우 여백 안에 놓인 층이 화면 끝까지 닿게).
 * 그려 넣기만 해 높이는 그대로다.
 */
fun Modifier.coveringEdge(line: Color, lineAtTop: Boolean, fill: Color? = null, bleed: Dp = 0.dp): Modifier = drawWithContent {
    val x = -bleed.toPx()
    val w = size.width + 2 * bleed.toPx()
    val h = 1.dp.toPx()
    if (fill != null) drawRect(fill, topLeft = Offset(x, 0f), size = Size(w, size.height))
    drawContent()
    drawRect(line, topLeft = Offset(x, if (lineAtTop) 0f else size.height - h), size = Size(w, h))
}

/** [ScrollState] 판(세로 스크롤 Column). */
@Composable
fun ScrollState.scrolledState(): Boolean {
    val scrolled by remember(this) { derivedStateOf { value > 0 } }
    return scrolled
}

/** 제목 + 끝의 [badge] 알약(디자인 시스템 [TextPill], accentSoft). 제목이 길면 제목만 줄어 말줄임하고 알약은 밀려나지 않는다. */
@Composable
private fun BadgedTitle(badge: String?, modifier: Modifier = Modifier, title: @Composable (Modifier) -> Unit) {
    if (badge == null) return title(modifier)
    val c = MoonletTheme.colors
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
        title(Modifier.weight(1f, fill = false))
        TextPill(badge, c.accentSoft, c.onAccentSoft, Modifier.testTag("title-badge"))
    }
}

/** 제목 앞 24dp 문양 + 8dp 사이(노바, LEADER-889). [icon]이 없으면 제목만 — 높이·자리는 그대로다. 문양은 tint 없이 원래 색으로. */
@Composable
private fun TitleIcon(icon: ImageVector?, title: @Composable () -> Unit) {
    if (icon == null) return title()
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
        Image(icon, contentDescription = null, modifier = Modifier.size(24.dp).testTag("title-icon"))
        title()
    }
}

/** 제목 누르기. 크기·여백은 그대로 두고 누르는 동작만 더한다(상단 바 높이가 바뀌지 않게). 눌림 면은 둥글게(#813). */
private fun Modifier.titleClick(onClick: (() -> Unit)?): Modifier =
    if (onClick != null) clip(RoundedCornerShape(Radius.SM)).clickable(onClick = onClick) else this
