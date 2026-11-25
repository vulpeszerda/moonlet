package com.stellaforge.moonlet.ui.news

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.webkit.GeolocationPermissions
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive

/** Android: 시스템 WebView. 페이지 안 링크도 이 웹뷰에서 연다(밖 브라우저는 앱 바 [브라우저로 열기]). */
internal actual val platformArticleWeb: ArticleWeb? = AndroidArticleWeb

/** 페이지와 앱 사이 다리(addJavascriptInterface)는 두지 않는다 — 앱이 evaluateJavascript의 답만 받는다. */
private class AndroidHandle(private val view: WebView) : WebHandle {
    private val spots = ArrayDeque<Int>() // 옮겨 가기 전 방문 기록 자리
    private var at = 0

    fun started(moved: Boolean) {
        if (moved) spots.addLast(at)
        at = view.copyBackForwardList().currentIndex
    }

    override fun load(url: String) = view.loadUrl(url)

    override fun back() {
        val now = view.copyBackForwardList().currentIndex
        val step = (spots.removeLastOrNull() ?: (now - 1)) - now
        if (step < 0 && view.canGoBackOrForward(step)) view.goBackOrForward(step) else if (view.canGoBack()) view.goBack()
    }

    override fun eval(script: String, result: (String?) -> Unit) = view.evaluateJavascript(script) { raw ->
        // 답은 JSON으로 한 겹 싸여 온다(글이면 따옴표 글)
        result(runCatching { (Json.parseToJsonElement(raw) as? JsonPrimitive)?.takeIf { it.isString }?.content }.getOrNull())
    }
}

private object AndroidArticleWeb : ArticleWeb {
    override val injects = true

    @SuppressLint("SetJavaScriptEnabled")
    @Composable
    override fun Content(page: ArticlePage, onScroll: (Float) -> Unit, onDownload: (String) -> Unit, modifier: Modifier) {
        val scrolled by rememberUpdatedState(onScroll)
        val download by rememberUpdatedState(onDownload)
        AndroidView(
            factory = { context ->
                WebView(context).apply {
                    val handle = AndroidHandle(this)
                    tag = handle
                    // 언론사 페이지 대부분이 스크립트로 본문을 그린다
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.allowFileAccess = false
                    settings.allowContentAccess = false
                    webViewClient = Client(page, handle)
                    webChromeClient = Chrome
                    setDownloadListener { url, _, _, _, _ -> if (webHost(url) != null) download(url) }
                    setOnScrollChangeListener { _, _, y, _, oldY ->
                        if (y != oldY) {
                            page.moved((y - oldY).toFloat())
                            scrolled((y - oldY).toFloat())
                        }
                    }
                    page.attach(handle)
                    loadUrl(page.start)
                }
            },
            modifier = modifier,
            onRelease = {
                (it.tag as? WebHandle)?.let(page::detach)
                it.destroy()
            },
        )
    }
}

private class Client(private val page: ArticlePage, private val handle: AndroidHandle) : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
        val web = webHost(request.url.toString()) != null
        if (web && request.isForMainFrame && request.hasGesture() && !request.isRedirect) page.clicked()
        return !web
    }

    override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) = handle.started(page.started(url))

    override fun onPageFinished(view: WebView, url: String) = page.finished()

    override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
        if (request.isForMainFrame) page.fail()
    }

    override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
        if (request.isForMainFrame && errorResponse.statusCode >= 400) page.fail()
    }

    override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
        page.detach(handle)
        page.fail()
        return true
    }
}

/** 위치·카메라·마이크는 늘 거절한다. */
private object Chrome : WebChromeClient() {
    override fun onPermissionRequest(request: PermissionRequest) = request.deny()

    override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) = callback.invoke(origin, false, false)
}
