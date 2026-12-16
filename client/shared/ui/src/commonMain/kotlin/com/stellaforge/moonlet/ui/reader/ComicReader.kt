package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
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
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.IntSize
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.windowInsetsPadding
import com.stellaforge.moonlet.ui.common.appSafeInsets
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletDropdownMenu
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.ReaderColors
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs

/*
 * 만화·이미지 뷰어(UX-304 5절). 바탕은 늘 검정. 보기 [한 장씩|세로로 이어서] · 넘기는 방향 [왼쪽→오른쪽|오른쪽→왼쪽](한 장씩만, 묶음마다 기억) ·
 * 맞춤 [화면에 맞춤|폭에 맞춤]. 두 번 누르기 = 2.5배/원래대로, 벌리기 = 1~4배. 확대 중에는 밀어도 쪽이 안 넘어가고, 가장자리에서 한 번 더 밀면 넘어간다.
 * 읽는 중 아래 가운데 "12 / 180". 마지막 장에서 한 번 더 넘기면 "마지막 장이에요 / 다음: … / [이어서 열기]".
 * 데스크톱(LocalDesktopViewer, 집주인 지시 LEADER-1326 · UX-410)만: 두 장 보기(쪽 = 짝 한 벌, "12–13 / 180") · 맞춤 4가지 · 묶음 끝 설정 ·
 * 반디뷰 키·휠 · 전체화면. 틀은 얇은 도구 막대·자동 숨김·우클릭 메뉴·[⚙] 팝오버(LEADER-1337 · UX-416, ComicDesktopChrome.kt).
 * 휴대폰은 지금 그대로(쪽 = 장, 가운데 누르기로 막대, "보기 설정" 바텀시트).
 */

/** 장 그림 받아 두기: 지금 장 ±2만 들고 있는다(큰 그림 여러 장으로 메모리가 차지 않게). */
@Stable
internal class PageCache(private val pages: ComicPages, preloaded: Map<Int, ImageBitmap> = emptyMap()) {
    val images = mutableStateMapOf<Int, ImageBitmap>().apply { putAll(preloaded) }
    val failed = mutableStateMapOf<Int, String>()
    /** 받은 장의 그림 크기(px). 그림을 놓아도 남긴다 — 두 장 보기 짝짓기가 가로 그림을 가린다(UX-410 A2). */
    val sizes = mutableStateMapOf<Int, IntSize>().apply { preloaded.forEach { (k, b) -> put(k, IntSize(b.width, b.height)) } }
    private val loading = mutableSetOf<Int>()

    /** 지금 장 ±[keep]만 들고 있는다(두 장 보기는 4 — 짝 두 벌). */
    suspend fun around(i: Int, onFirst: (ImageBitmap) -> Unit = {}, keep: Int = KEEP) {
        images.keys.filter { abs(it - i) > keep }.forEach { images.remove(it) }
        for (k in listOf(i) + (1..keep).flatMap { listOf(i + it, i - it) }) {
            if (k !in pages.names.indices || k in images || k in loading) continue
            loading += k
            try {
                val bitmap = withContext(Dispatchers.Default) { decodePage(pages.load(k)) }
                images[k] = bitmap
                sizes[k] = IntSize(bitmap.width, bitmap.height)
                failed.remove(k)
                if (k == 0) onFirst(bitmap)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                failed[k] = e.message ?: "그림을 열지 못했어요"
            } finally {
                loading -= k
            }
        }
    }

    private companion object {
        const val KEEP = 2
    }
}

@Stable
private class Zoom {
    var scale by mutableStateOf(1f)
    var offset by mutableStateOf(Offset.Zero)
    fun reset() { scale = 1f; offset = Offset.Zero }
}

@Composable
internal fun ComicReader(
    name: String,
    pages: ComicPages,
    record: ReadingRecord,
    prefs: ComicPrefs,
    next: String?,
    onNext: () -> Unit,
    onRecord: (ReadingRecord) -> Unit,
    /** ⋮ "파일 정보" — 지금 장 번호를 준다(폴더 그림이면 그 그림의 정보). */
    onInfo: (Int) -> Unit,
    onClose: () -> Unit,
    onCover: (ImageBitmap) -> Unit = {},
    cache: PageCache = remember(pages) { PageCache(pages) },
    initialBars: Boolean = false,
    initialSheet: Boolean = false,
    /** 위 막대 [노바](UX-397) — 쪽 n/N을 넘긴다(그림은 넘기지 않는다). null이면 버튼 없음(끌어다 놓은 파일). */
    onNova: ((String) -> Unit)? = null,
    /** 데스크톱 `[` — 같은 폴더 앞 묶음. null이면 키가 아무것도 안 한다. */
    onPrev: (() -> Unit)? = null,
    /** 데스크톱이면 반디뷰식 두 장 보기·키·전체화면(UX-410). null(휴대폰·웹)이면 지금 그대로. */
    desktop: DesktopViewer? = LocalDesktopViewer.current,
    /** (데스크톱 시험) 이 자리(px)에 우클릭 메뉴를 열어 둔 채 시작. */
    initialMenu: Offset? = null,
) {
    val n = pages.names.size
    var rec by remember(record.key) { mutableStateOf(record) }
    // 데스크톱은 열 때 막대를 잠깐 보인다(1.5초 뒤 숨김, UX-416 E). 데스크톱 [initialSheet] = [⚙] 팝오버
    var bars by remember { mutableStateOf(initialBars || initialSheet || desktop != null) }
    var sheet by remember { mutableStateOf(initialSheet && desktop == null) }
    val ui = remember { ComicChromeState(settings = initialSheet && desktop != null, menuAt = initialMenu) }
    var index by remember(pages) { mutableStateOf(record.pos.coerceIn(0, (n - 1).coerceAtLeast(0))) }
    val rtl = rec.rtl && !prefs.vertical
    val zoom = remember { Zoom() }
    val idle = remember { Zoom() } // 옆 쪽(지금 쪽이 아닌 것)은 확대하지 않는다
    val scope = rememberCoroutineScope()
    // 두 장 보기(데스크톱만): 쪽(Pager 한 칸) = 짝 한 벌. 휴대폰은 늘 한 장씩이라 쪽 = 장
    val two = desktop != null && prefs.twoPage && !prefs.vertical
    var anchor by remember(pages) { mutableStateOf<Int?>(null) }
    val spreads by remember(n, two, prefs.cover, anchor) {
        derivedStateOf { pairPages(n, two, prefs.cover, { i -> cache.sizes[i]?.let { it.width > it.height } == true }, anchor) }
    }
    // 묶음 끝 설정(데스크톱만): 멈춤이면 끝 카드 쪽이 없다
    val atEnd = if (desktop != null) prefs.atEnd else ComicPrefs.AT_END_ASK
    val card = atEnd != ComicPrefs.AT_END_STOP
    var verticalTo by remember { mutableStateOf<((Int) -> Unit)?>(null) }

    fun save(change: (ReadingRecord) -> ReadingRecord) { rec = change(rec); onRecord(rec) }

    LaunchedEffect(index, cache, two) { cache.around(index.coerceAtMost(n - 1), onCover, keep = if (two) 4 else 2) }
    LaunchedEffect(index) {
        zoom.reset()
        if (n > 0 && index < n) save { it.copy(pos = index, total = n) }
    }
    // 받은 크기로 짝이 바뀌어도(가로 그림) 읽던 장이 짝의 앞 장으로 남게 — 휴대폰에서 이어 읽은 장도 그 장부터
    if (two) LaunchedEffect(spreads, index) {
        if (index < n && spreads.getOrNull(spreadOf(spreads, index))?.first() != index) anchor = index
    }
    // 전체화면은 뷰어가 닫히면 풀어 원래 창으로(A6)
    if (desktop != null) DisposableEffect(desktop) { onDispose { desktop.fullscreen = false } }
    // 뷰어가 열린 동안 OS 버튼으로 창 전체화면을 켜고 끄면 그대로 따른다(DV-12256). 열 때의 창 상태는 따르지 않는다 —
    // 뷰어 밖에서 켠 전체화면을 뷰어 닫기가 풀어 버리지 않게.
    if (desktop != null) LaunchedEffect(desktop) {
        snapshotFlow { desktop.windowFullscreen }.drop(1).collect { desktop.fullscreen = it }
    }

    val focus = remember { FocusRequester() }
    var refocus by remember { mutableStateOf(0) }
    // 메뉴·팝오버가 닫히면 뷰어에 키 포커스를 돌린다.
    // 창이 포커스를 얻을 때도 다시 — 앱을 새로 켜며 책을 열면 창보다 뷰어가 먼저 떠 첫 요청을 놓친다(issue #1106)
    val menuOpen = ui.anyMenu
    val windowFocused = LocalWindowInfo.current.isWindowFocused
    if (desktop != null) LaunchedEffect(menuOpen, refocus, windowFocused) {
        if (menuOpen) return@LaunchedEffect
        runCatching { focus.requestFocus() }
        // 메뉴 popup은 닫히는 애니메이션 동안 포커스를 쥐고 있다 — 사라진 뒤 한 번 더(안 하면 Esc·키가 뷰어로 안 온다)
        val t0 = withFrameMillis { it }
        while (withFrameMillis { it } - t0 < 250) { /* 프레임마다 본다 */ }
        runCatching { focus.requestFocus() }
    }
    // 자동 숨김(E): 마지막 움직임 뒤 1.5초. 메뉴가 열렸거나 막대 위에 있거나 슬라이더를 끄는 동안은 세지 않고, 끝나면 그때부터 다시 센다.
    // 프레임 시계로 센다(시험이 시계를 앞당겨 볼 수 있게)
    val hold = ui.hold
    if (desktop != null) LaunchedEffect(ui.poke, hold, bars) {
        if (!bars || hold) return@LaunchedEffect
        val start = withFrameMillis { it }
        while (withFrameMillis { it } - start < BAR_HIDE_MS) { /* 프레임마다 본다 */ }
        bars = false
    }

    // 쪽 넘기기: 앞으로 만들어질 Pager가 [goPage]를 채운다
    var goPage by remember { mutableStateOf<(Int) -> Unit>({}) }
    val cur = if (index >= n) spreads.size else spreadOf(spreads, index)
    val lastPage = spreads.size - if (card) 0 else 1
    fun step(d: Int) {
        if (prefs.vertical) { verticalTo?.invoke((index + d).coerceIn(0, n)); return }
        val to = (cur + d).coerceIn(0, lastPage.coerceAtLeast(0))
        if (to != cur) goPage(to)
    }
    fun jump(page: Int) {
        if (prefs.vertical) { verticalTo?.invoke(page.coerceIn(0, n)); return }
        val p = page.coerceIn(0, (n - 1).coerceAtLeast(0))
        index = spreads.getOrNull(spreadOf(spreads, p))?.first() ?: p
    }
    val fullscreen = desktop?.fullscreen == true
    fun setFullscreen(on: Boolean) { desktop?.fullscreen = on; if (on) bars = false }
    fun view(two: Boolean, fit: String? = null, rtlOn: Boolean? = null) {
        prefs.vertical(false); prefs.twoPage(two); fit?.let(prefs::fit); rtlOn?.let { on -> save { it.copy(rtl = on) } }
    }
    fun onKey(k: ComicKey) {
        when (k) {
            ComicKey.LEFT -> step(if (rtl) 1 else -1)
            ComicKey.RIGHT -> step(if (rtl) -1 else 1)
            ComicKey.NEXT -> step(1)
            ComicKey.PREV -> step(-1)
            ComicKey.NEXT_ONE -> if (two && index + 1 < n) { anchor = index + 1; index += 1 } else step(1)
            ComicKey.PREV_ONE -> if (two && index in 1 until n) { anchor = index - 1; index -= 1 } else step(-1)
            ComicKey.NEXT_TEN -> jump(index + 10)
            ComicKey.PREV_TEN -> jump(index - 10)
            ComicKey.FIRST -> jump(0)
            ComicKey.LAST -> if (prefs.vertical) verticalTo?.invoke(n - 1) else spreads.lastOrNull()?.let { index = it.first() }
            ComicKey.NEXT_BUNDLE -> if (next != null) onNext()
            ComicKey.PREV_BUNDLE -> onPrev?.invoke()
            ComicKey.SINGLE_SCREEN -> view(false, ComicPrefs.FIT_SCREEN)
            ComicKey.SINGLE_WIDTH -> view(false, ComicPrefs.FIT_WIDTH)
            ComicKey.SINGLE_ORIGINAL -> view(false, ComicPrefs.FIT_ORIGINAL)
            ComicKey.TWO_LTR -> view(true, rtlOn = false)
            ComicKey.TWO_RTL -> view(true, rtlOn = true)
            ComicKey.FLIP_DIR -> save { it.copy(rtl = !it.rtl) }
            ComicKey.VERTICAL -> prefs.vertical(true)
            ComicKey.TOGGLE_COVER -> prefs.cover(!prefs.cover)
            ComicKey.ZOOM_IN -> { zoom.scale = (zoom.scale * 1.25f).coerceIn(1f, 4f) }
            ComicKey.ZOOM_OUT -> { zoom.scale = (zoom.scale / 1.25f).coerceIn(1f, 4f); if (zoom.scale <= 1f) zoom.reset() }
            ComicKey.ZOOM_RESET -> zoom.reset()
            ComicKey.FULLSCREEN -> setFullscreen(!fullscreen)
            ComicKey.ESC -> when {
                sheet -> sheet = false
                ui.closeMenus() -> Unit
                fullscreen -> setFullscreen(false)
                else -> onClose()
            }
        }
    }
    // 묶음 끝 쪽에 닿으면(키·누르기·휠·밀기 모두): 처음으로 · 다음 권(없으면 물어보기 카드). 물어보기는 카드 그대로
    fun landedEnd() {
        if (desktop == null) return
        when (atEnd) {
            ComicPrefs.AT_END_FIRST -> index = 0
            ComicPrefs.AT_END_NEXT -> if (next != null) onNext()
        }
    }

    val keyMod = if (desktop == null) Modifier else Modifier.focusRequester(focus).focusable().onPreviewKeyEvent { e ->
        if (e.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
        val k = comicKey(e.key, e.isShiftPressed, e.isCtrlPressed || e.isMetaPressed, e.isAltPressed) ?: return@onPreviewKeyEvent false
        onKey(k)
        true
    }.wheelTurns(enabled = !prefs.vertical, onZoom = { onKey(if (it) ComicKey.ZOOM_IN else ComicKey.ZOOM_OUT) }, onTurn = { step(it) })
        .chromePointer(ui, onMove = { bars = true; ui.poke++ }, onExit = { if (!ui.hold) bars = false })

    Box(Modifier.fillMaxSize().background(ReaderColors.COMIC_BG).then(keyMod).testTag("comic-reader")) {
        if (prefs.vertical) {
            val list = rememberLazyListState(index)
            LaunchedEffect(list) { snapshotFlow { list.firstVisibleItemIndex }.collect { index = it } }
            DisposableEffect(list) {
                verticalTo = { to -> scope.launch { list.animateScrollToItem(to) } }
                onDispose { verticalTo = null }
            }
            // 데스크톱은 가운데 클릭이 막대를 켜고 끄지 않는다(자동 숨김이 대신함, UX-416 F)
            Box(Modifier.fillMaxSize().zoomable(zoom, onTap = { x, w -> if (desktop == null && x in w / 3..w * 2 / 3) bars = !bars }, onEdge = null)) {
                LazyColumn(Modifier.fillMaxSize().zoomLayer(zoom).testTag("comic-vertical"), state = list) {
                    items(n + 1) { i ->
                        if (i == n) LastCard(next, onNext, Modifier.fillMaxWidth().height(320.dp))
                        else PageImage(cache, i, ContentScale.FillWidth, Modifier.fillMaxWidth())
                    }
                }
            }
        } else {
            val pager = rememberPagerState(initialPage = cur) { spreads.size + if (card) 1 else 0 }
            val nowSpreads by rememberUpdatedState(spreads)
            LaunchedEffect(pager) {
                snapshotFlow { pager.currentPage }.collect { p ->
                    val s = nowSpreads
                    if (p >= s.size) { index = n; landedEnd() } else if (index !in s[p]) index = s[p].first()
                }
            }
            LaunchedEffect(index, spreads) {
                val p = if (index >= n) spreads.size else spreadOf(spreads, index)
                if (pager.currentPage != p) pager.scrollToPage(p)
            }
            goPage = { to -> scope.launch { pager.animateScrollToPage(to) } }
            // 왼쪽 쪽·오른쪽 쪽: 오른쪽→왼쪽이면 누르는 칸·미는 방향이 거꾸로(왼쪽 = 다음)
            val go = { dir: Int -> step(if (rtl) -dir else dir) }
            CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr) {
                HorizontalPager(pager, Modifier.fillMaxSize().testTag("comic-pager"), reverseLayout = rtl, userScrollEnabled = zoom.scale <= 1f,
                    beyondViewportPageCount = 1, key = { it }) { i ->
                    val here = i == cur
                    Box(Modifier.fillMaxSize().zoomable(if (here) zoom else idle,
                        onTap = { x, w -> when { x < w / 3 -> go(-1); x > w * 2 / 3 -> go(1); desktop == null -> bars = !bars } },
                        onEdge = { dir -> go(dir) }), contentAlignment = Alignment.Center) {
                        when {
                            i >= spreads.size -> LastCard(next, onNext, Modifier.fillMaxSize())
                            desktop != null -> SpreadView(cache, spreads[i], rtl, prefs.fit, GAP_DP[prefs.gap.coerceIn(0, 2)].dp, if (here) zoom else null)
                            prefs.fitWidth -> Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                                PageImage(cache, i, ContentScale.FillWidth, Modifier.fillMaxWidth().zoomLayer(if (here) zoom else null))
                            }
                            else -> PageImage(cache, i, ContentScale.Fit, Modifier.fillMaxSize().zoomLayer(if (here) zoom else null))
                        }
                    }
                }
            }
        }
        val label = if (index < n) spreads.getOrNull(cur)?.takeIf { two }?.let { spreadLabel(it, n) } ?: "${index + 1} / $n" else ""
        if (!bars && index < n) Text(label, style = MaterialTheme.typography.labelSmall, color = ReaderColors.COMIC_TEXT,
            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = Space.SM).background(ReaderColors.COMIC_BG).padding(horizontal = Space.SM)
                .testTag("comic-count"))
        // 노바를 열기 전에 지금 쪽을 기록한다 — 돌아오면 이 쪽에서 다시 연다
        val nova = onNova?.let { f -> { if (n > 0) save { it.copy(pos = index.coerceAtMost(n - 1), total = n) }; f("위치: 쪽 ${(index + 1).coerceAtMost(n)}/$n") } }
        if (desktop == null) {
            if (bars) ComicBars(name, index, n, rtl, onClose, onFirst = { index = 0 }, onInfo = { onInfo(index.coerceAtMost(n - 1)) }, onSeek = { index = it }, onView = { sheet = true },
                onNova = nova, label = label.ifEmpty { "${n} / $n" })
        } else {
            // 데스크톱 틀(UX-416): 막대를 누른 뒤에도 키가 뷰어로 가게 포커스를 돌린다
            fun act(f: () -> Unit): () -> Unit = { f(); refocus++ }
            DesktopComicChrome(name, label.ifEmpty { "${n} / $n" }, index, n, rtl, rec.rtl, prefs, fullscreen, desktop.explorerMenu, bars, ui, ComicActions(
                close = onClose,
                mode = { m -> if (m == "vertical") prefs.vertical(true) else view(m == "two"); refocus++ },
                rtl = { on -> save { it.copy(rtl = on) }; refocus++ },
                fit = { v -> prefs.fit(v); refocus++ },
                cover = { on -> prefs.cover(on); refocus++ },
                gap = { g -> prefs.gap(g); refocus++ },
                fullscreen = act { setFullscreen(!fullscreen) },
                first = act { jump(0) },
                info = { onInfo(index.coerceAtMost(n - 1)) },
                seek = { jump(it); refocus++ },
                nova = nova,
            ))
        }
    }
    if (sheet) ComicSheet(prefs, rtl = rec.rtl, onRtl = { on -> save { it.copy(rtl = on) } }) { sheet = false }
}

/**
 * 데스크톱 마우스(UX-416 E·B): 4dp 넘게 움직이면 [onMove](막대 보임 + 숨김 타이머 다시), 창 밖으로 나가면 [onExit],
 * 오른쪽 버튼을 누르면 그 자리에 우클릭 메뉴(누름은 먹는다 — 쪽 넘김 누르기로 가지 않게). 키 넘김은 막대를 띄우지 않는다.
 */
private fun Modifier.chromePointer(ui: ComicChromeState, onMove: () -> Unit, onExit: () -> Unit): Modifier = pointerInput(ui) {
    var last: Offset? = null
    val slop = 4.dp.toPx()
    awaitPointerEventScope {
        while (true) {
            val ev = awaitPointerEvent(PointerEventPass.Initial)
            val pos = ev.changes.firstOrNull()?.position ?: continue
            when (ev.type) {
                // 창에 처음 들어온 움직임은 Enter로 온다
                PointerEventType.Move, PointerEventType.Enter -> {
                    val l = last
                    if (l == null || (pos - l).getDistance() > slop) { last = pos; onMove() }
                }
                PointerEventType.Exit -> { last = null; onExit() }
                PointerEventType.Press -> if (ev.buttons.isSecondaryPressed) {
                    ev.changes.forEach { it.consume() }
                    ui.closeMenus()
                    ui.menuAt = pos
                }
                else -> Unit
            }
        }
    }
}

/**
 * 휠(데스크톱, A4): 아래 = 다음, 위 = 이전. 안쪽(폭·높이·원본 맞춤의 스크롤)이 먼저 쓰고, 끝에 닿아 남은 휠만 넘긴다(반디뷰 바운스).
 * Ctrl+휠 = 확대·축소(안쪽 스크롤보다 먼저 가로챈다). 터치패드처럼 잇달아 오는 휠은 한 번 넘긴 뒤 0.25초 쉰다.
 */
private fun Modifier.wheelTurns(enabled: Boolean, onZoom: (Boolean) -> Unit, onTurn: (Int) -> Unit): Modifier = if (!enabled) this else pointerInput(Unit) {
    var last = Long.MIN_VALUE / 2
    awaitPointerEventScope {
        while (true) {
            val ev = awaitPointerEvent(PointerEventPass.Initial)
            if (ev.type != PointerEventType.Scroll) continue
            val dy = ev.changes.sumOf { it.scrollDelta.y.toDouble() }.toFloat()
            if (dy == 0f) continue
            if (ev.keyboardModifiers.pointerCtrl) {
                ev.changes.forEach { it.consume() }
                onZoom(dy < 0)
                continue
            }
            val after = awaitPointerEvent(PointerEventPass.Final)
            if (after.changes.any { it.isConsumed }) continue
            val t = after.changes.firstOrNull()?.uptimeMillis ?: 0L
            after.changes.forEach { it.consume() }
            if (t - last < 250) continue
            last = t
            onTurn(if (dy > 0) 1 else -1)
        }
    }
}

/**
 * 짝 한 벌(한 장이면 한 장)을 [fit]대로(A2): 화면 = 짝 전체가 창 안에 · 폭 = 창 폭에 맞추고 세로 스크롤 · 높이 = 창 높이에 맞추고 가로로 끌기 ·
 * 원본 = 그림 1px = 화면 1px. 두 그림은 같은 높이로 가운데 붙이고 [gap]만큼 띄운다. 오→왼이면 앞 장이 오른쪽.
 */
@Composable
private fun SpreadView(cache: PageCache, spread: List<Int>, rtl: Boolean, fit: String, gap: Dp, zoom: Zoom?) {
    val order = if (rtl) spread.reversed() else spread
    val density = LocalDensity.current
    BoxWithConstraints(Modifier.fillMaxSize().testTag("comic-spread")) {
        val w = maxWidth
        val h = maxHeight
        // 아직 크기를 모르는 장은 세로 그림(2:3)으로 잡아 둔다
        val ratios = order.map { i -> cache.sizes[i]?.let { it.width.toFloat() / it.height.coerceAtLeast(1) } ?: (2f / 3f) }
        val gaps = gap * (order.size - 1)
        val fitW = (w - gaps) / ratios.sum()
        val boxes: List<DpSize> = when (fit) {
            ComicPrefs.FIT_ORIGINAL -> order.map { i -> cache.sizes[i]?.let { with(density) { DpSize(it.width.toDp(), it.height.toDp()) } } ?: DpSize(h * (2f / 3f), h) }
            else -> {
                val rowH = when (fit) {
                    ComicPrefs.FIT_WIDTH -> fitW
                    ComicPrefs.FIT_HEIGHT -> h
                    else -> minOf(h, fitW)
                }
                ratios.map { DpSize(rowH * it, rowH) }
            }
        }
        val contentW = boxes.fold(0.dp) { a, b -> a + b.width } + gaps
        val contentH = boxes.maxOf { it.height }
        val scrollV = fit == ComicPrefs.FIT_WIDTH || fit == ComicPrefs.FIT_ORIGINAL
        val scrollH = fit == ComicPrefs.FIT_HEIGHT || fit == ComicPrefs.FIT_ORIGINAL
        Box(Modifier.fillMaxSize()
            .then(if (scrollV) Modifier.verticalScroll(rememberScrollState()) else Modifier)
            .then(if (scrollH) Modifier.horizontalScroll(rememberScrollState()) else Modifier)) {
            Box(Modifier.size(maxOf(contentW, w), maxOf(contentH, h)), contentAlignment = Alignment.Center) {
                Row(Modifier.zoomLayer(zoom), horizontalArrangement = Arrangement.spacedBy(gap), verticalAlignment = Alignment.CenterVertically) {
                    order.forEachIndexed { k, i -> PageImage(cache, i, ContentScale.FillBounds, Modifier.size(boxes[k])) }
                }
            }
        }
    }
}

@Composable
private fun PageImage(cache: PageCache, i: Int, scale: ContentScale, modifier: Modifier) {
    val img = cache.images[i]
    val err = cache.failed[i]
    when {
        img != null -> Image(img, contentDescription = "${i + 1}쪽", contentScale = scale,
            modifier = if (scale == ContentScale.FillWidth) modifier.aspectRatio(img.width.toFloat() / img.height.coerceAtLeast(1)) else modifier)
        err != null -> Box(modifier.height(320.dp), contentAlignment = Alignment.Center) {
            Text(err, color = ReaderColors.COMIC_BAR_TEXT, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(Inset.PAGE))
        }
        else -> Box(modifier.height(320.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = ReaderColors.COMIC_TEXT) }
    }
}

@Composable
private fun LastCard(next: String?, onNext: () -> Unit, modifier: Modifier) {
    Box(modifier.testTag("comic-last"), contentAlignment = Alignment.Center) {
        Column(Modifier.widthIn(max = 360.dp).background(ReaderColors.COMIC_BAR, MaterialTheme.shapes.large).padding(Space.XL),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            Text("마지막 장이에요", style = MaterialTheme.typography.titleMedium, color = ReaderColors.COMIC_BAR_TEXT)
            if (next != null) {
                Text("다음: $next", style = MaterialTheme.typography.bodyMedium, color = ReaderColors.COMIC_TEXT, maxLines = 2, overflow = TextOverflow.Ellipsis)
                MoonletButton("이어서 열기", onNext, Modifier.padding(top = Space.SM).testTag("comic-next"))
            }
        }
    }
}

@Composable
private fun ComicBars(name: String, index: Int, n: Int, rtl: Boolean, onClose: () -> Unit, onFirst: () -> Unit, onInfo: () -> Unit, onSeek: (Int) -> Unit, onView: () -> Unit,
                      onNova: (() -> Unit)? = null, label: String = "${(index + 1).coerceAtMost(n)} / $n") {
    val type = MaterialTheme.typography
    val fg = ReaderColors.COMIC_BAR_TEXT
    var menu by remember { mutableStateOf(false) }
    val closeMenu = { menu = false }
    Box(Modifier.fillMaxSize()) {
        // 바탕은 창 위끝까지, 버튼은 데스크톱 제목 줄 아래로(Windows OS 창 버튼 밑에 [⋮]이 깔리지 않게, DV-9976)
        Row(Modifier.fillMaxWidth().background(ReaderColors.COMIC_BAR).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
            .height(64.dp).padding(horizontal = Space.XS).testTag("comic-topbar"),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose, modifier = Modifier.testTag("reader-back")) { Icon(MoonletIcons.Back, contentDescription = "닫기", tint = fg) }
            Text(name, style = type.titleMedium, color = fg, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            // [노바]는 [⋮] 바로 왼쪽(DS 노바 · UX-397)
            onNova?.let { f -> com.stellaforge.moonlet.ui.components.NovaButton(com.stellaforge.moonlet.ui.files.LIBRARY_NOVA, { _, _ -> f() }) }
            Box {
                IconButton(onClick = { menu = true }, modifier = Modifier.testTag("reader-more")) { Icon(MoonletIcons.MoreVert, contentDescription = "더 보기", tint = fg) }
                MoonletDropdownMenu(menu, onDismissRequest = closeMenu) {
                    DropdownMenuItem(text = { Text("처음부터") }, onClick = { closeMenu(); onFirst() }, modifier = Modifier.testTag("comic-first"))
                    DropdownMenuItem(text = { Text("파일 정보") }, onClick = { closeMenu(); onInfo() }, modifier = Modifier.testTag("comic-info"))
                }
            }
        }
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(ReaderColors.COMIC_BAR).padding(horizontal = Inset.PAGE, vertical = Space.SM)
            .testTag("comic-bottombar")) {
            Text(label, style = type.labelMedium, color = fg, modifier = Modifier.align(Alignment.CenterHorizontally))
            var drag by remember { mutableStateOf<Float?>(null) }
            // 오른쪽→왼쪽이면 진행 막대도 거꾸로(오른쪽 끝이 처음)
            CompositionLocalProvider(LocalLayoutDirection provides if (rtl) LayoutDirection.Rtl else LayoutDirection.Ltr) {
                Slider(drag ?: index.toFloat(), { drag = it }, valueRange = 0f..(n - 1).coerceAtLeast(1).toFloat(),
                    onValueChangeFinished = { drag?.let { onSeek(it.toInt().coerceIn(0, n - 1)) }; drag = null },
                    modifier = Modifier.fillMaxWidth().testTag("comic-seek"),
                    colors = SliderDefaults.colors(thumbColor = MoonletTheme.colors.accent, activeTrackColor = MoonletTheme.colors.accent,
                        inactiveTrackColor = ReaderColors.COMIC_TEXT.copy(alpha = 0.4f)))
            }
            MoonletButton("보기 설정", onView, Modifier.fillMaxWidth().height(44.dp).testTag("comic-view"), variant = ButtonVariant.TONAL, icon = MoonletIcons.Settings)
        }
    }
}

@Composable
private fun ComicSheet(prefs: ComicPrefs, rtl: Boolean, onRtl: (Boolean) -> Unit, close: () -> Unit) {
    val c = MoonletTheme.colors
    BottomSheet(close) {
        SheetFrame("보기 설정", close) {
            Column(Modifier.padding(bottom = Space.LG).testTag("comic-view-sheet"), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                Text("보기", style = MaterialTheme.typography.labelLarge, color = c.textMuted)
                Segmented(listOf("single" to "한 장씩", "vertical" to "세로로 이어서"), if (prefs.vertical) "vertical" else "single",
                    { prefs.vertical(it == "vertical") }, Modifier.fillMaxWidth().testTag("comic-mode"))
                Text("넘기는 방향", style = MaterialTheme.typography.labelLarge, color = c.textMuted)
                // '한 장씩'일 때만 켜짐(세로면 흐리게, 눌러도 그대로)
                Segmented(listOf("ltr" to "왼쪽→오른쪽", "rtl" to "오른쪽→왼쪽"), if (rtl) "rtl" else "ltr",
                    { if (!prefs.vertical) onRtl(it == "rtl") }, Modifier.fillMaxWidth().alpha(if (prefs.vertical) 0.38f else 1f).testTag("comic-dir"))
                Text("맞춤", style = MaterialTheme.typography.labelLarge, color = c.textMuted)
                Segmented(listOf("screen" to "화면에 맞춤", "width" to "폭에 맞춤"), if (prefs.fitWidth) "width" else "screen",
                    { prefs.fitWidth(it == "width") }, Modifier.fillMaxWidth().testTag("comic-fit"))
            }
        }
    }
}

/** 확대된 만큼 그린다([zoom]이 null이면 그대로). */
private fun Modifier.zoomLayer(zoom: Zoom?): Modifier = if (zoom == null) this else graphicsLayer {
    scaleX = zoom.scale; scaleY = zoom.scale; translationX = zoom.offset.x; translationY = zoom.offset.y
}

/**
 * 누르기·두 번 누르기·벌리기·확대 중 끌기. 확대가 아니면 한 손가락 밀기는 쪽 넘김(Pager)에 넘긴다.
 * 확대 중 가장자리에 닿은 채로 64dp 넘게 더 밀면 [onEdge](-1 왼쪽 쪽 · +1 오른쪽 쪽).
 */
private fun Modifier.zoomable(zoom: Zoom, onTap: (Float, Float) -> Unit, onEdge: ((Int) -> Unit)?): Modifier =
    pointerInput(zoom) {
        detectTapGestures(
            onDoubleTap = { if (zoom.scale > 1f) zoom.reset() else zoom.scale = 2.5f },
            onTap = { onTap(it.x, size.width.toFloat()) },
        )
    }.pointerInput(zoom) {
        awaitEachGesture {
            awaitFirstDown(requireUnconsumed = false)
            var over = 0f
            var startedZoomed = zoom.scale > 1f
            do {
                val ev = awaitPointerEvent()
                val fingers = ev.changes.count { it.pressed }
                if (fingers > 1 || zoom.scale > 1f) {
                    val s = (zoom.scale * ev.calculateZoom()).coerceIn(1f, 4f)
                    val maxX = size.width * (s - 1) / 2
                    val maxY = size.height * (s - 1) / 2
                    val want = zoom.offset + ev.calculatePan()
                    val clamped = Offset(want.x.coerceIn(-maxX, maxX), want.y.coerceIn(-maxY, maxY))
                    if (fingers == 1 && startedZoomed) over += want.x - clamped.x
                    if (fingers > 1) startedZoomed = false
                    zoom.scale = s
                    zoom.offset = if (s <= 1f) Offset.Zero else clamped
                    ev.changes.forEach { if (it.positionChanged()) it.consume() }
                }
            } while (ev.changes.any { it.pressed })
            if (onEdge != null && abs(over) > 64.dp.toPx()) onEdge(if (over > 0) -1 else 1)
        }
    }
