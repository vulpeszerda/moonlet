package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.awt.ComposeWindow
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.WindowPlacement
import androidx.compose.ui.window.WindowPosition
import androidx.compose.ui.window.WindowState
import com.stellaforge.moonlet.core.ui.LayoutStore
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.withTimeoutOrNull
import java.awt.Dimension
import java.awt.GraphicsConfiguration
import java.awt.GraphicsEnvironment
import java.awt.Rectangle
import java.awt.Toolkit
import kotlin.math.roundToInt

/*
 * 본창과 따로 뜨는 읽기 창의 틀(집주인 지시 LEADER-1518, UX-499): 크기·위치 기억, 제목 줄, 앞으로 가져오기. 무엇을 읽는지는 모른다.
 * 제목은 늘 "Moonlet" — 작업 표시줄·창 전환 화면에 읽는 글이 드러나지 않게.
 */

private val FIRST = Dimension(800, 900)
private val MIN = Dimension(400, 480)

/** 제목 줄에서 끌 수 없는 자리: 왼쪽 macOS 신호등, 오른쪽 Windows 창 버튼. */
private const val LEFT_BUTTONS = 80
private const val RIGHT_BUTTONS = 140
private const val GRAB = 40

/** 창의 보통 크기·위치([box], 최대화를 풀었을 때)와 최대화 여부. */
internal data class ReaderPlace(val box: Rectangle, val maximized: Boolean) {
    fun encode(): String = "${box.x},${box.y},${box.width},${box.height},${if (maximized) 1 else 0}"

    companion object {
        fun decode(text: String?): ReaderPlace? {
            val v = text?.split(',')?.map { it.toIntOrNull() ?: return null } ?: return null
            return if (v.size == 5 && v[2] > 0 && v[3] > 0) ReaderPlace(Rectangle(v[0], v[1], v[2], v[3]), v[4] == 1) else null
        }
    }
}

/**
 * 창을 띄울 자리. [home]은 본창이 있는 모니터, [screens]는 모든 모니터의 쓸 수 있는 자리(작업 표시줄·메뉴 막대를 뺀 것).
 * 저장된 자리의 제목 줄을 잡을 수 있으면 그대로(모니터보다 크면 줄여 안으로), 아니면 [home] 가운데.
 */
internal fun readerBox(saved: Rectangle?, home: Rectangle, screens: List<Rectangle>): Rectangle {
    val on = saved?.let { s ->
        val title = Rectangle(s.x + LEFT_BUTTONS, s.y, (s.width - LEFT_BUTTONS - RIGHT_BUTTONS).coerceAtLeast(GRAB), 28)
        screens.filter { it.intersection(title).let { v -> v.width >= GRAB && v.height >= title.height / 2 } }
            .maxByOrNull { it.intersection(s).let { v -> v.width.toLong() * v.height } }
    }
    val size = saved?.size ?: FIRST
    val screen = on ?: home
    val w = minOf(size.width, screen.width)
    val h = minOf(size.height, screen.height)
    if (saved == null || on == null) return Rectangle(home.x + (home.width - w) / 2, home.y + (home.height - h) / 2, w, h)
    if (w == saved.width && h == saved.height) return saved
    return Rectangle(saved.x.coerceIn(screen.x, screen.x + screen.width - w), saved.y.coerceIn(screen.y, screen.y + screen.height - h), w, h)
}

private fun GraphicsConfiguration.usable(): Rectangle {
    val i = Toolkit.getDefaultToolkit().getScreenInsets(this)
    return bounds.let { Rectangle(it.x + i.left, it.y + i.top, it.width - i.left - i.right, it.height - i.top - i.bottom) }
}

/** [home]: 본창이 있는 모니터. [content]는 (제목 줄 자리, 남은 Esc, 위끝 바탕이 어두운가)를 받는다. */
@Composable
internal fun ReaderWindow(
    layout: LayoutStore,
    home: GraphicsConfiguration?,
    visible: Boolean,
    asks: Flow<Int>,
    onClose: () -> Unit,
    content: @Composable (insets: WindowInsets, onEsc: () -> Unit, onDark: (Boolean) -> Unit) -> Unit,
) {
    val first = remember {
        val env = GraphicsEnvironment.getLocalGraphicsEnvironment()
        val saved = ReaderPlace.decode(layout.readerWindow)
        val box = readerBox(saved?.box, (home ?: env.defaultScreenDevice.defaultConfiguration).usable(), env.screenDevices.map { it.defaultConfiguration.usable() })
        ReaderPlace(box, saved?.maximized == true)
    }
    val state = remember {
        WindowState(if (first.maximized) WindowPlacement.Maximized else WindowPlacement.Floating, false,
            WindowPosition(first.box.x.dp, first.box.y.dp), DpSize(first.box.width.dp, first.box.height.dp))
    }
    Window(onCloseRequest = onClose, state = state, visible = visible, title = "Moonlet", icon = MoonletAppIcon) {
        remember { window.minimumSize = MIN }
        LaunchedEffect(Unit) { raiseOnAsk(window, state, asks) }
        Remember(layout, state, first)

        // 전체 화면(맥 초록 버튼)에서 Esc는 창을 닫기 전에 전체 화면부터 나온다
        var before by remember { mutableStateOf(state.placement) }
        LaunchedEffect(Unit) { snapshotFlow { state.placement }.collect { if (it != WindowPlacement.Fullscreen) before = it } }
        val onEsc = { if (state.placement == WindowPlacement.Fullscreen) state.placement = before else onClose() }

        val windowsTitleBar = remember { if (isWindows()) installWindowsTitleBar(window) else null }
        var dark by remember { mutableStateOf(false) }
        Box(Modifier.fillMaxSize()) {
            when {
                windowsTitleBar != null -> {
                    content(WindowInsets(top = WindowsTitleBarHeight), onEsc) { dark = it }
                    WindowsTitleBarArea(window, windowsTitleBar, dark, remote = null)
                }
                isMac() -> {
                    remember { clearMacTitleBar(window) }
                    content(WindowInsets(top = MacTitleBarHeight), onEsc) {}
                    MacTitleBarArea(state)
                }
                else -> content(WindowInsets(0, 0, 0, 0), onEsc) {}
            }
        }
    }
}

/** 옮기거나 크기를 바꾸면 잠시 뒤, 닫을 때는 바로 자리를 남긴다. 전체 화면·최소화는 남기지 않고, 최대화는 보통 크기를 지킨 채 표시만 남긴다. */
@Composable
private fun Remember(layout: LayoutStore, state: WindowState, first: ReaderPlace) {
    val keep = remember {
        var last = first
        fun() {
            if (state.isMinimized || state.placement == WindowPlacement.Fullscreen) return
            val at = state.position
            last = if (state.placement == WindowPlacement.Maximized) last.copy(maximized = true)
            else if (at.isSpecified) ReaderPlace(Rectangle(at.x.value.roundToInt(), at.y.value.roundToInt(), state.size.width.value.roundToInt(), state.size.height.value.roundToInt()), false)
            else return
            layout.readerWindow = last.encode()
        }
    }
    LaunchedEffect(Unit) {
        // 최대화할 때 크기가 모양보다 먼저 바뀔 수 있어 멈춘 뒤에 본다
        snapshotFlow { listOf(state.placement, state.position, state.size, state.isMinimized) }.collectLatest { delay(300); keep() }
    }
    DisposableEffect(Unit) { onDispose { keep() } }
}

/**
 * [asks]가 1 이상으로 바뀔 때마다 창을 앞으로 가져온다(최소화면 되돌리고).
 *
 * 창을 띄우면서 청하면 [asks]가 창이 뜨기 전부터 1이다. 창이 막 뜨는 중에 올리기·포커스 요청을 하면
 * Windows에서 창은 맨 앞·활성인데 Java가 키 포커스를 놓쳐, 창을 바꿨다 오기 전까지 뷰어 키가 안 먹었다(issue #1106,
 * 책 없이 켠 뒤 넘기면 먹음 — 집주인 PC 1.0.123에서 비교). 창이 뜨고 OS가 포커스를 넘길 때까지(최대 2초) 기다린 뒤에 본다.
 */
internal suspend fun raiseOnAsk(window: ComposeWindow, state: WindowState, asks: Flow<Int>) {
    while (!window.isShowing) delay(50)
    withTimeoutOrNull(2_000) { while (!window.isFocused) delay(50) }
    asks.collect {
        if (it <= 0) return@collect
        state.isMinimized = false
        // 이미 맨 앞에서 포커스를 가진 창은 더 올리지 않는다(포커스 요청이 키를 받는 자리를 흔들지 않게)
        if (window.isFocused) return@collect
        // Windows는 뒤에 있던 앱의 toFront를 작업 표시줄 깜빡임으로만 바꾸곤 해서, 잠깐 맨 위로 올렸다 내린다
        window.isAlwaysOnTop = true
        window.toFront()
        window.isAlwaysOnTop = false
        window.requestFocus()
    }
}
