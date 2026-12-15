package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.awt.SwingPanel
import androidx.compose.ui.graphics.Color
import com.stellaforge.moonlet.ui.news.DesktopWeb
import com.stellaforge.moonlet.ui.news.START_SCRIPT
import io.github.kdroidfilter.webview.wry.Rgba
import io.github.kdroidfilter.webview.wry.WryWebViewPanel

/** 데스크톱은 SDUI video 노드에 앱 안 재생기를 두지 않는다 — video는 fallback(포스터 → 브라우저, 집주인 답 UP-111 A). */
internal actual val platformVideoPlayer: VideoPlayer? = null

/**
 * 파일 메뉴 재생기(LEADER-1361 6번): 시스템 웹뷰(Windows WebView2 · macOS WKWebView)가 재생 링크(inline·Range)를 바로 연다 —
 * 웹뷰의 기본 동영상 화면(재생·넘기기·소리·전체 화면 단추)이 그대로 재생기다. 웹뷰를 못 쓰면 null([받아서 열기]만).
 */
internal actual val fileVideoPlayer: VideoPlayer?
    get() = if (DesktopWeb.dataDir != null && !DesktopWeb.broken) WebVideoPlayer else null

private object WebVideoPlayer : VideoPlayer {
    @Composable
    override fun Content(url: String, loop: Boolean, muted: Boolean, onError: () -> Unit, modifier: Modifier) {
        val failed = rememberUpdatedState(onError)
        val base = url.substringBefore('?')
        val panel = remember(url) {
            runCatching {
                WryWebViewPanel(
                    initialUrl = url, dataDirectory = DesktopWeb.dataDir!!.path, initScript = START_SCRIPT,
                    backgroundColor = Rgba(0u, 0u, 0u, 255u), transparent = false, focused = true, bridgeLogger = {},
                ).apply { addNavigateListener { it.startsWith(base) } } // 재생 링크 말고는 옮겨 가지 않는다
            }.getOrNull()
        }
        if (panel == null) {
            LaunchedEffect(Unit) { failed.value() }
            return
        }
        // 화면을 떠나면 소리가 남지 않게 멈춘다(웹뷰는 SwingPanel이 빠질 때 닫힌다)
        DisposableEffect(panel) { onDispose { runCatching { panel.evaluateJavaScript("document.querySelectorAll('video').forEach(function(v){v.pause()})") {} } } }
        SwingPanel(background = Color.Black, factory = { panel }, modifier = modifier)
    }
}
