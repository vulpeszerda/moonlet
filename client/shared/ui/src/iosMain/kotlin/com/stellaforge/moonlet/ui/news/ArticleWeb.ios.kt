package com.stellaforge.moonlet.ui.news

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.UIKitView
import kotlinx.cinterop.ExperimentalForeignApi
import kotlinx.cinterop.useContents
import platform.CoreGraphics.CGRectMake
import platform.Foundation.NSURL
import platform.Foundation.NSURLRequest
import platform.UIKit.UIScrollView
import platform.UIKit.UIScrollViewDelegateProtocol
import platform.WebKit.WKWebView
import platform.WebKit.WKWebViewConfiguration
import platform.darwin.NSObject

/** iOS: WKWebView(UIKitView). 스크롤은 웹뷰 안 스크롤 뷰의 delegate로 잰다. */
internal actual val platformArticleWeb: ArticleWeb? = IosArticleWeb

private class ScrollWatch(var onScroll: (Float) -> Unit) : NSObject(), UIScrollViewDelegateProtocol {
    private var last = 0.0

    @OptIn(ExperimentalForeignApi::class)
    override fun scrollViewDidScroll(scrollView: UIScrollView) {
        val y = scrollView.contentOffset.useContents { y }
        if (y != last) onScroll((y - last).toFloat())
        last = y
    }
}

private object IosArticleWeb : ArticleWeb {
    @OptIn(ExperimentalForeignApi::class)
    @Composable
    override fun Content(url: String, onScroll: (Float) -> Unit, modifier: Modifier) {
        val scrolled by rememberUpdatedState(onScroll)
        // delegate는 약한 참조라 화면이 붙들고 있어야 한다
        val watch = remember { ScrollWatch { scrolled(it) } }
        UIKitView(
            factory = {
                WKWebView(frame = CGRectMake(0.0, 0.0, 0.0, 0.0), configuration = WKWebViewConfiguration()).apply {
                    scrollView.delegate = watch
                    NSURL.URLWithString(url)?.let { loadRequest(NSURLRequest.requestWithURL(it)) }
                }
            },
            modifier = modifier,
        )
    }
}
