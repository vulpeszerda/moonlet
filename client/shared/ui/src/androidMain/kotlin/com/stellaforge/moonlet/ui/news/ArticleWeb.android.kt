package com.stellaforge.moonlet.ui.news

import android.annotation.SuppressLint
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView

/** Android: 시스템 WebView. 페이지 안 링크도 이 웹뷰에서 연다(밖 브라우저는 앱 바 [브라우저로 열기]). */
internal actual val platformArticleWeb: ArticleWeb? = AndroidArticleWeb

private object AndroidArticleWeb : ArticleWeb {
    @SuppressLint("SetJavaScriptEnabled")
    @Composable
    override fun Content(url: String, onScroll: (Float) -> Unit, modifier: Modifier) {
        val scrolled by rememberUpdatedState(onScroll)
        AndroidView(
            factory = { context ->
                WebView(context).apply {
                    // 언론사 페이지 대부분이 스크립트로 본문을 그린다
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    webViewClient = WebViewClient()
                    setOnScrollChangeListener { _, _, y, _, oldY -> if (y != oldY) scrolled((y - oldY).toFloat()) }
                    loadUrl(url)
                }
            },
            modifier = modifier,
            onRelease = { it.destroy() },
        )
    }
}
