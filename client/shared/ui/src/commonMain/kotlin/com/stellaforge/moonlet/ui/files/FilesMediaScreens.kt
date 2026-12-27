package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.reader.LocalDesktopViewer
import com.stellaforge.moonlet.ui.reader.ReaderInput
import com.stellaforge.moonlet.ui.reader.TextPrefs
import com.stellaforge.moonlet.ui.reader.readerInput
import com.stellaforge.moonlet.ui.reader.rememberKeyScroll
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.fileVideoPlayer
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.launch
import kotlin.math.abs

/*
 * 미리보기 큰 그림을 눌러 여는 앱 안 보기(LEADER-1361 6번, UX-434 — 결정 UP-413 C "그림 + 앱 안 보기").
 * PDF는 서버가 쪽마다 그린 그림을 세로로 넘긴다(앱에 PDF 엔진 없음). 동영상은 재생 링크(Range)를 바로 재생 — 휴대폰에 받지 않는다.
 * 둘 다 DS 노드가 아니라 파일 메뉴 안 화면이다. 앱 바·버튼은 기존 부품.
 */

internal object PdfKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = PdfScreen(host)
}

internal object PlayKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = PlayScreen(host)
}

/** 미리보기에서 앱 안 보기로 넘기는 params(미리보기와 같은 t·tn·p·s + 보일 이름 n). */
internal fun mediaParams(target: String, targetName: String, path: String, sep: String, name: String) =
    mapOf("t" to target, "tn" to targetName, "p" to path, "s" to sep, "n" to name)

/** 동영상 그림 가운데 재생 표시 — 흰 원 + ▶(기존 아이콘 PlayArrow). [size]는 원 지름. */
@Composable
internal fun PlayBadge(size: Dp) {
    Box(Modifier.size(size).clip(CircleShape).background(Color.White.copy(alpha = 0.9f)).testTag("play-badge"), contentAlignment = Alignment.Center) {
        Icon(MoonletIcons.PlayArrow, contentDescription = "동영상", tint = Color.Black, modifier = Modifier.size(size * 0.6f))
    }
}

/** 미리보기 큰 그림을 눌러 앱 안에서 볼 수 있나 — PDF는 서버 쪽 그림이라 늘(이 기기 파일 빼고), 동영상은 재생기가 있는 플랫폼만. */
internal fun opensInApp(e: FileEntry, target: String, hasPlayer: Boolean): Boolean =
    target != LOCAL_TARGET && (e.isPdf || e.isVideo && hasPlayer)

/** 데이터로 재생하기 전에 물을 크기(100MB 넘음). */
internal const val ASK_VIDEO_BYTES = 100L * 1024 * 1024

internal fun bigVideoQuestion(size: Long) = "큰 동영상이에요(${sizeText(size)}). 데이터로 재생할까요?"

/** 지금 보는 쪽(1부터) — 화면 맨 위에 걸친 쪽이 반 넘게 지나갔으면 다음 쪽. */
internal fun currentPage(firstIndex: Int, firstOffset: Int, firstSize: Int): Int =
    firstIndex + 1 + if (firstSize > 0 && firstOffset * 2 > firstSize) 1 else 0

private const val KEEP_PAGES = 8 // 지금 쪽에서 이만큼 넘게 떨어진 쪽 그림은 비운다(긴 PDF에서 메모리)
private const val PAGE_RATIO = 1 / 1.414f // 아직 안 온 쪽의 자리(A4 세로)

private class PdfScreen(private val host: NativeHost) : NativeScreen {
    val target = host.link["t"].orEmpty()
    val path = host.link["p"].orEmpty()
    val name = host.link["n"] ?: path.substringAfterLast((host.link["s"] ?: "/").first())
    var pages by mutableStateOf<Int?>(null)
    var error by mutableStateOf<String?>(null)
    val images = mutableStateMapOf<Int, ByteArray>()
    val ratios = mutableStateMapOf<Int, Float>()
    private val loading = mutableSetOf<Int>()

    fun load() {
        host.scope.launch {
            try {
                pages = host.core.files.pages(target, path)
            } catch (x: ApiException) {
                host.apiError(x)
                error = x.message
            }
        }
    }

    fun page(n: Int) {
        if (n in images || !loading.add(n)) return
        host.scope.launch {
            try {
                images[n] = host.core.files.page(target, path, n)
            } catch (_: ApiException) {
                // 그 쪽만 빈 자리로 둔다 — 다시 보이면 또 부른다
            } finally {
                loading.remove(n)
            }
            images.keys.filter { abs(it - n) > KEEP_PAGES }.forEach { images.remove(it) }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { if (pages == null) load() }
        PdfView(name, pages, error, images, ratios, ::page, chrome.onBack ?: chrome.onClose)
    }
}

private const val MAX_ZOOM = 4f
private const val ZOOM_STEP = 1.25f
private val DRAG_SLOP = 4.dp // 두 번 누르다 손이 조금 떨린 것은 끌기가 아니다

/** 방향키 한 번의 거리는 글 읽기 화면(스크롤 방식, 기본 글씨)과 같다. */
private val KEY_LINE = TextStyle(lineHeight = (TextPrefs.SIZE_DEFAULT * TextPrefs.LINES[1].first).sp)

/** 위아래만 자른다: 키운 쪽이 넓은 창 머리 줄(제목·뒤로)을 덮거나 그 자리 누르기를 가로채지 않게. 옆 여백은 지금처럼 쪽이 쓴다. */
private object ClipY : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline =
        Outline.Rectangle(Rect(-size.width, 0f, size.width * 2, size.height))
}

/**
 * 쪽 목록의 확대. 목록은 화면 가운데를 기준으로 커져(graphicsLayer) 위아래 끝이 화면 밖으로 밀려난다 — 밀려난 만큼 목록 여백을 늘려,
 * 끝까지 굴리면 첫 쪽 맨 위가 앱 바 바로 아래, 마지막 쪽 맨 아래가 아래 여백 바로 위에 온다. 그래서 휠·손·키·끌기가 모두 목록 하나만 굴린다.
 */
private class PdfZoom(private val list: LazyListState, start: Float) {
    var scale by mutableFloatStateOf(start)
        private set
    /** 옆으로 옮긴 거리(화면 px). */
    var shift by mutableFloatStateOf(0f)
        private set
    var size by mutableStateOf(IntSize.Zero)
    lateinit var padding: Padding

    /** 커진 뒤 화면에서 [base]가 되는 여백. 배율은 배치 때 읽어, 벌리는 동안 다시 구성하지 않는다. */
    inner class Padding(private val base: PaddingValues, private val density: Density) : PaddingValues {
        fun top(s: Float): Dp = grown(base.calculateTopPadding(), s)
        fun topPx(s: Float): Int = with(density) { top(s).roundToPx() }
        private fun grown(inset: Dp, s: Float): Dp {
            val half = with(density) { size.height.toDp() } / 2
            return if (s == 1f || size.height == 0) inset else half - (half - inset) / s
        }
        override fun calculateTopPadding(): Dp = top(scale)
        override fun calculateBottomPadding(): Dp = grown(base.calculateBottomPadding(), scale)
        override fun calculateLeftPadding(layoutDirection: LayoutDirection): Dp = 0.dp
        override fun calculateRightPadding(layoutDirection: LayoutDirection): Dp = 0.dp
    }

    /** [to]배로. 여백이 바뀐 만큼 목록을 되돌려 화면 가운데에 보던 곳이 그대로 가운데 남는다. */
    fun zoom(to: Float, shift: Float) {
        val moved = padding.topPx(to) - padding.topPx(scale)
        scale = to
        val limit = size.width * (to - 1) / 2
        this.shift = shift.coerceIn(-limit, limit)
        if (moved != 0) list.requestScrollToItem(list.firstVisibleItemIndex, list.firstVisibleItemScrollOffset + moved)
    }

    /** `+`·`-`·Ctrl+휠 한 번. */
    fun step(bigger: Boolean) {
        val to = (if (bigger) scale * ZOOM_STEP else scale / ZOOM_STEP).coerceIn(1f, MAX_ZOOM).let { if (it < 1.01f) 1f else it }
        zoom(to, shift * to / scale)
    }

    /** 마우스로 끈 만큼(화면 px) 따라간다. */
    fun drag(by: Offset) {
        zoom(scale, shift + by.x)
        list.dispatchRawDelta(-by.y / scale)
    }
}

/**
 * PDF 쪽 보기 본문: 앱 바 `파일 이름` + `3 / 12`, 쪽 그림을 세로로. [images]에 없는 쪽은 보일 때 [onNeed]로 부르고 그동안 빈 자리(쪽 번호).
 * 두 손가락으로 키우고(1~4배) 옆으로 옮긴다 — 한 손가락은 목록이 받아 쪽을 넘긴다. 두 번 누르면 2배 ↔ 원래.
 * 데스크톱(#1188): 키로 넘기고([readerInput]), `+`·`-`·Ctrl+휠로 1.25배씩, 키운 동안 마우스로 끌어 옮긴다.
 */
@Composable
internal fun PdfView(name: String, total: Int?, error: String?, images: Map<Int, ByteArray>, ratios: MutableMap<Int, Float>,
                     onNeed: (Int) -> Unit, onBack: (() -> Unit)?, list: LazyListState = rememberLazyListState(), initialZoom: Float = 1f) {
    val c = MoonletTheme.colors
    val current by remember(list) {
        derivedStateOf {
            val first = list.layoutInfo.visibleItemsInfo.firstOrNull { it.index == list.firstVisibleItemIndex }
            currentPage(list.firstVisibleItemIndex, list.firstVisibleItemScrollOffset, first?.size ?: 0)
        }
    }
    val zoom = remember(list) { PdfZoom(list, initialZoom) }
    val input = remember { ReaderInput() }
    val desktop = LocalDesktopViewer.current != null
    Box(Modifier.fillMaxSize().readerInput(input, scroll = true, blocked = total == null, bars = false, onZoom = zoom::step)) {
        ScreenScaffold(
            title = displayName(name), subtitle = total?.let { "${current.coerceAtMost(it)} / $it" },
            loading = total == null && error == null, error = error, onBack = onBack,
        ) {
            if (total == null) return@ScreenScaffold
            // 보이는 높이 = 목록 높이에서 (커진 만큼 늘린) 여백을 뺀 것
            val keys = rememberKeyScroll(list, KEY_LINE, { zoom.scale }) {
                list.layoutInfo.let { it.viewportSize.height - it.beforeContentPadding - it.afterContentPadding }
            }
            input.Handle(line = keys::line, page = keys::page)
            val top = LocalTopBarInset.current
            val bottom = LocalBottomBarInset.current + Space.LG
            val density = LocalDensity.current
            val padding = remember(zoom, top, bottom, density) { zoom.Padding(insetPadding(top, bottom = bottom), density).also { zoom.padding = it } }
            LazyColumn(
                Modifier.fillMaxSize()
                    .clip(ClipY)
                    .onSizeChanged { zoom.size = it }
                    // 두 손가락으로 키우고(1~4배) 옆으로 옮긴다. 한 손가락은 목록이 받아 쪽을 넘긴다. 두 번 누르면 2배 ↔ 원래
                    .pointerInput(zoom) {
                        awaitEachGesture {
                            awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
                            do {
                                val event = awaitPointerEvent(PointerEventPass.Initial)
                                if (event.changes.count { it.pressed } >= 2) {
                                    zoom.zoom((zoom.scale * event.calculateZoom()).coerceIn(1f, MAX_ZOOM), zoom.shift + event.calculatePan().x)
                                    event.changes.forEach { it.consume() }
                                }
                            } while (event.changes.any { it.pressed })
                        }
                    }
                    .pointerInput(zoom) { detectTapGestures(onDoubleTap = { zoom.zoom(if (zoom.scale > 1f) 1f else 2f, 0f) }) }
                    .then(if (desktop) Modifier.mouseDrag(zoom) else Modifier)
                    .graphicsLayer { scaleX = zoom.scale; scaleY = zoom.scale; translationX = zoom.shift }
                    .testTag("pdf-pages"),
                state = list,
                contentPadding = padding,
                verticalArrangement = Arrangement.spacedBy(Space.SM),
            ) {
                items(total, key = { it }) { i ->
                    val n = i + 1
                    LaunchedEffect(n) { onNeed(n) }
                    val img = images[n]
                    val shape = Modifier.fillMaxWidth().aspectRatio(ratios[n] ?: PAGE_RATIO)
                    if (img != null) {
                        AsyncImage(img, contentDescription = "${n}쪽", contentScale = ContentScale.FillWidth,
                            onSuccess = { s -> s.painter.intrinsicSize.let { if (it.height > 0f) ratios[n] = it.width / it.height } },
                            modifier = shape.background(Color.White).testTag("pdf-page-$n"))
                    } else {
                        Box(shape.background(c.surface), contentAlignment = Alignment.Center) {
                            Text("${n}쪽", color = c.textMuted, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }
    }
}

/** 키운 동안 마우스로 누른 채 끌면 쪽이 따라온다. 손가락은 목록과 두 손가락 옮기기가 받는다. */
private fun Modifier.mouseDrag(zoom: PdfZoom): Modifier = pointerInput(zoom) {
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false)
        if (down.type != PointerType.Mouse || zoom.scale <= 1f) return@awaitEachGesture
        var from = down.position
        var dragging = false
        while (true) {
            val change = awaitPointerEvent().changes.firstOrNull { it.id == down.id } ?: break
            if (!change.pressed) break
            val by = change.position - from
            if (!dragging && by.getDistance() < DRAG_SLOP.toPx()) continue
            dragging = true
            from = change.position
            zoom.drag(by)
            change.consume()
        }
    }
}

private class PlayScreen(private val host: NativeHost) : NativeScreen {
    val target = host.link["t"].orEmpty()
    val path = host.link["p"].orEmpty()
    val name = host.link["n"] ?: path.substringAfterLast((host.link["s"] ?: "/").first())
    var url by mutableStateOf<String?>(null)
    var error by mutableStateOf<String?>(null)
    var failed by mutableStateOf(false)

    fun load() {
        host.scope.launch {
            try {
                url = host.core.files.playUrl(target, path)
            } catch (x: ApiException) {
                host.apiError(x)
                error = x.message
            }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { if (url == null) load() }
        val player = fileVideoPlayer
        ScreenScaffold(title = displayName(name), loading = url == null && error == null, error = error, onBack = chrome.onBack ?: chrome.onClose) {
            val u = url ?: return@ScreenScaffold
            Box(
                Modifier.fillMaxSize().padding(insetPadding(LocalTopBarInset.current, bottom = LocalBottomBarInset.current)).background(Color.Black),
                contentAlignment = Alignment.Center,
            ) {
                when {
                    failed || player == null -> Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                        Text("동영상을 재생하지 못했어요", color = Color.White, style = MaterialTheme.typography.bodyMedium)
                        MoonletButton("다시", { failed = false; url = null; load() }, variant = ButtonVariant.TONAL)
                    }
                    else -> player.Content(u, loop = false, muted = false, onError = { failed = true }, modifier = Modifier.fillMaxSize().testTag("files-player"))
                }
            }
        }
    }
}
