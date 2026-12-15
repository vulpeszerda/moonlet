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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.Dp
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

/**
 * PDF 쪽 보기 본문: 앱 바 `파일 이름` + `3 / 12`, 쪽 그림을 세로로. [images]에 없는 쪽은 보일 때 [onNeed]로 부르고 그동안 빈 자리(쪽 번호).
 * 두 손가락으로 키우고(1~4배) 옆으로 옮긴다 — 한 손가락은 목록이 받아 쪽을 넘긴다. 두 번 누르면 2배 ↔ 원래.
 */
@Composable
internal fun PdfView(name: String, total: Int?, error: String?, images: Map<Int, ByteArray>, ratios: MutableMap<Int, Float>,
                     onNeed: (Int) -> Unit, onBack: (() -> Unit)?, list: LazyListState = rememberLazyListState()) {
        val c = MoonletTheme.colors
        val current by remember(list) {
            derivedStateOf {
                val first = list.layoutInfo.visibleItemsInfo.firstOrNull()
                currentPage(list.firstVisibleItemIndex, list.firstVisibleItemScrollOffset, first?.size ?: 0)
            }
        }
        var scale by remember { mutableFloatStateOf(1f) }
        var shift by remember { mutableFloatStateOf(0f) }
        ScreenScaffold(
            title = displayName(name), subtitle = total?.let { "${current.coerceAtMost(it)} / $it" },
            loading = total == null && error == null, error = error, onBack = onBack,
        ) {
            if (total == null) return@ScreenScaffold
            LazyColumn(
                Modifier.fillMaxSize()
                    // 두 손가락으로 키우고(1~4배) 옆으로 옮긴다. 한 손가락은 목록이 받아 쪽을 넘긴다. 두 번 누르면 2배 ↔ 원래
                    .pointerInput(Unit) {
                        awaitEachGesture {
                            awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
                            do {
                                val event = awaitPointerEvent(PointerEventPass.Initial)
                                if (event.changes.count { it.pressed } >= 2) {
                                    scale = (scale * event.calculateZoom()).coerceIn(1f, 4f)
                                    val limit = size.width * (scale - 1) / 2
                                    shift = if (scale == 1f) 0f else (shift + event.calculatePan().x).coerceIn(-limit, limit)
                                    event.changes.forEach { it.consume() }
                                }
                            } while (event.changes.any { it.pressed })
                        }
                    }
                    .pointerInput(Unit) { detectTapGestures(onDoubleTap = { scale = if (scale > 1f) 1f else 2f; shift = 0f }) }
                    .graphicsLayer { scaleX = scale; scaleY = scale; translationX = shift }
                    .testTag("pdf-pages"),
                state = list,
                contentPadding = insetPadding(LocalTopBarInset.current, bottom = LocalBottomBarInset.current + Space.LG),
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
