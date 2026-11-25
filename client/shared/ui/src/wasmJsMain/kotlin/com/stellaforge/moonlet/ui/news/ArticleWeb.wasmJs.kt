package com.stellaforge.moonlet.ui.news

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.WebElementView
import kotlinx.browser.document
import org.w3c.dom.HTMLIFrameElement

/** 웹: 번역 읽기 화면(Moonlet 서버)만 앱 안에서 연다(LEADER-1101, UX-321 6절). 다른 사이트는 끼울 수 없어 새 탭. */
internal actual val platformArticleWeb: ArticleWeb? = WasmReader

private object WasmReader : ArticleWeb {
    override val injects = false
    override val onTop = true
    override val readerOnly = true

    @OptIn(ExperimentalComposeUiApi::class)
    @Composable
    override fun Content(page: ArticlePage, onScroll: (Float) -> Unit, onDownload: (String) -> Unit, modifier: Modifier) {
        LaunchedEffect(page) { page.finished() }
        WebElementView(
            factory = {
                (document.createElement("iframe") as HTMLIFrameElement).apply {
                    src = page.start
                    // 읽기 화면은 글과 사진뿐이다 — 스크립트를 막고 링크만 새 탭으로
                    setAttribute("sandbox", "allow-popups allow-popups-to-escape-sandbox")
                    setAttribute("referrerpolicy", "no-referrer")
                    setAttribute("style", "border:0;width:100%;height:100%")
                }
            },
            modifier = modifier,
        )
    }
}
