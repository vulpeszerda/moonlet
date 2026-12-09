package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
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
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.jetbrains.compose.resources.decodeToImageBitmap
import kotlin.math.abs

/*
 * 만화·이미지 뷰어(UX-304 5절). 바탕은 늘 검정. 보기 [한 장씩|세로로 이어서] · 넘기는 방향 [왼쪽→오른쪽|오른쪽→왼쪽](한 장씩만, 묶음마다 기억) ·
 * 맞춤 [화면에 맞춤|폭에 맞춤]. 두 번 누르기 = 2.5배/원래대로, 벌리기 = 1~4배. 확대 중에는 밀어도 쪽이 안 넘어가고, 가장자리에서 한 번 더 밀면 넘어간다.
 * 읽는 중 아래 가운데 "12 / 180". 마지막 장에서 한 번 더 넘기면 "마지막 장이에요 / 다음: … / [이어서 열기]".
 */

/** 장 그림 받아 두기: 지금 장 ±2만 들고 있는다(큰 그림 여러 장으로 메모리가 차지 않게). */
@Stable
internal class PageCache(private val pages: ComicPages, preloaded: Map<Int, ImageBitmap> = emptyMap()) {
    val images = mutableStateMapOf<Int, ImageBitmap>().apply { putAll(preloaded) }
    val failed = mutableStateMapOf<Int, String>()
    private val loading = mutableSetOf<Int>()

    suspend fun around(i: Int, onFirst: (ImageBitmap) -> Unit = {}) {
        images.keys.filter { abs(it - i) > KEEP }.forEach { images.remove(it) }
        for (k in listOf(i, i + 1, i - 1, i + 2, i - 2)) {
            if (k !in pages.names.indices || k in images || k in loading) continue
            loading += k
            try {
                val bitmap = withContext(Dispatchers.Default) { pages.load(k).decodeToImageBitmap() }
                images[k] = bitmap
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
) {
    val n = pages.names.size
    var rec by remember(record.key) { mutableStateOf(record) }
    var bars by remember { mutableStateOf(initialBars || initialSheet) }
    var sheet by remember { mutableStateOf(initialSheet) }
    var index by remember(pages) { mutableStateOf(record.pos.coerceIn(0, (n - 1).coerceAtLeast(0))) }
    val rtl = rec.rtl && !prefs.vertical
    val zoom = remember { Zoom() }
    val idle = remember { Zoom() } // 옆 쪽(지금 쪽이 아닌 것)은 확대하지 않는다
    val scope = rememberCoroutineScope()

    fun save(change: (ReadingRecord) -> ReadingRecord) { rec = change(rec); onRecord(rec) }

    LaunchedEffect(index, cache) { cache.around(index.coerceAtMost(n - 1), onCover) }
    LaunchedEffect(index) {
        zoom.reset()
        if (n > 0 && index < n) save { it.copy(pos = index, total = n) }
    }

    Box(Modifier.fillMaxSize().background(ReaderColors.COMIC_BG).testTag("comic-reader")) {
        if (prefs.vertical) {
            val list = rememberLazyListState(index)
            LaunchedEffect(list) { snapshotFlow { list.firstVisibleItemIndex }.collect { index = it } }
            Box(Modifier.fillMaxSize().zoomable(zoom, onTap = { x, w -> if (x in w / 3..w * 2 / 3) bars = !bars }, onEdge = null)) {
                LazyColumn(Modifier.fillMaxSize().zoomLayer(zoom).testTag("comic-vertical"), state = list) {
                    items(n + 1) { i ->
                        if (i == n) LastCard(next, onNext, Modifier.fillMaxWidth().height(320.dp))
                        else PageImage(cache, i, ContentScale.FillWidth, Modifier.fillMaxWidth())
                    }
                }
            }
        } else {
            val pager = rememberPagerState(initialPage = index) { n + 1 }
            LaunchedEffect(pager) { snapshotFlow { pager.currentPage }.collect { index = it } }
            LaunchedEffect(index) { if (pager.currentPage != index) pager.scrollToPage(index) }
            // 왼쪽 쪽·오른쪽 쪽: 오른쪽→왼쪽이면 누르는 칸·미는 방향이 거꾸로(왼쪽 = 다음)
            val go = { dir: Int -> val to = (index + if (rtl) -dir else dir).coerceIn(0, n); if (to != index) scope.launch { pager.animateScrollToPage(to) }; Unit }
            CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr) {
                HorizontalPager(pager, Modifier.fillMaxSize().testTag("comic-pager"), reverseLayout = rtl, userScrollEnabled = zoom.scale <= 1f,
                    beyondViewportPageCount = 1, key = { it }) { i ->
                    Box(Modifier.fillMaxSize().zoomable(if (i == index) zoom else idle,
                        onTap = { x, w -> when { x < w / 3 -> go(-1); x > w * 2 / 3 -> go(1); else -> bars = !bars } },
                        onEdge = { dir -> go(dir) }), contentAlignment = Alignment.Center) {
                        when {
                            i == n -> LastCard(next, onNext, Modifier.fillMaxSize())
                            prefs.fitWidth -> Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                                PageImage(cache, i, ContentScale.FillWidth, Modifier.fillMaxWidth().zoomLayer(if (i == index) zoom else null))
                            }
                            else -> PageImage(cache, i, ContentScale.Fit, Modifier.fillMaxSize().zoomLayer(if (i == index) zoom else null))
                        }
                    }
                }
            }
        }
        if (!bars && index < n) Text("${index + 1} / $n", style = MaterialTheme.typography.labelSmall, color = ReaderColors.COMIC_TEXT,
            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = Space.SM).background(ReaderColors.COMIC_BG).padding(horizontal = Space.SM)
                .testTag("comic-count"))
        if (bars) ComicBars(name, index, n, rtl, onClose, onFirst = { index = 0 }, onInfo = { onInfo(index.coerceAtMost(n - 1)) }, onSeek = { index = it }, onView = { sheet = true },
            // 노바를 열기 전에 지금 쪽을 기록한다 — 돌아오면 이 쪽에서 다시 연다
            onNova = onNova?.let { f -> { if (n > 0) save { it.copy(pos = index.coerceAtMost(n - 1), total = n) }; f("위치: 쪽 ${(index + 1).coerceAtMost(n)}/$n") } })
    }
    if (sheet) ComicSheet(prefs, rtl = rec.rtl, onRtl = { on -> save { it.copy(rtl = on) } }) { sheet = false }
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
                      onNova: (() -> Unit)? = null) {
    val type = MaterialTheme.typography
    val fg = ReaderColors.COMIC_BAR_TEXT
    var menu by remember { mutableStateOf(false) }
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
                MoonletDropdownMenu(menu, onDismissRequest = { menu = false }) {
                    DropdownMenuItem(text = { Text("처음부터") }, onClick = { menu = false; onFirst() }, modifier = Modifier.testTag("comic-first"))
                    DropdownMenuItem(text = { Text("파일 정보") }, onClick = { menu = false; onInfo() }, modifier = Modifier.testTag("comic-info"))
                }
            }
        }
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(ReaderColors.COMIC_BAR).padding(horizontal = Inset.PAGE, vertical = Space.SM)
            .testTag("comic-bottombar")) {
            Text("${(index + 1).coerceAtMost(n)} / $n", style = type.labelMedium, color = fg, modifier = Modifier.align(Alignment.CenterHorizontally))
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
