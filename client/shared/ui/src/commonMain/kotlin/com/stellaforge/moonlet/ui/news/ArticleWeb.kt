package com.stellaforge.moonlet.ui.news

import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull
import androidx.compose.runtime.snapshotFlow

/**
 * 앱 안 웹뷰(브리핑 기사 상세, 설계 AR-52 5절 · UX-273 1절): 원문 페이지를 그 자리에 그린다.
 * 기사 상세 화면은 이것 하나만 부르고 플랫폼을 가르지 않는다 — 웹뷰가 없는 플랫폼은 [platformArticleWeb]이 null이다.
 */
internal interface ArticleWeb {
    /** 원문 페이지에 번역을 끼울 수 있나([ArticlePage.run]이 스크립트를 돌린다). iOS는 보류(LEADER-800)라 거짓. */
    val injects: Boolean

    /** 웹뷰가 늘 Compose 위에 그려지나(데스크톱) — 겹쳐 그릴 수 없으니 위에 뜨는 것이 있으면 비키고, 폰 배치(알약·시트)를 쓰지 않는다. */
    val onTop: Boolean get() = false

    /** Moonlet 서버의 번역 읽기 화면만 열 수 있나(웹) — 번역이 없는 기사와 링크는 새 탭. */
    val readerOnly: Boolean get() = false

    /**
     * [page]의 주소를 연다. 사람이 페이지를 스크롤할 때마다 [onScroll]에 세로로 움직인 양(아래로 +, 위로 −, px)을 알린다 — 추천 질문 칩 숨기기.
     * 새 창 링크는 같은 웹뷰에서, 파일 받기는 [onDownload]로(브라우저), http·https가 아닌 주소는 막는다.
     */
    @Composable
    fun Content(page: ArticlePage, onScroll: (Float) -> Unit, onDownload: (String) -> Unit, modifier: Modifier)
}

/**
 * 이 기기의 웹뷰(Android WebView · iOS WKWebView · 데스크톱 시스템 웹뷰 — macOS WKWebView·Windows WebView2, 결정 UP-337 가).
 * 웹은 읽기 화면만([ArticleWeb.readerOnly]). 못 만들면 null — 원문은 브라우저(웹은 새 탭)로 연다.
 */
internal expect val platformArticleWeb: ArticleWeb?

/** 플랫폼 웹뷰가 [ArticlePage]에 붙이는 손잡이. */
internal interface WebHandle {
    fun load(url: String)

    /** 옮겨 가기 전 페이지로(읽던 자리). */
    fun back()

    /** [script]를 페이지에서 돌려 글로 된 답을 [result]로. 못 돌리면 null. */
    fun eval(script: String, result: (String?) -> Unit)
}

/**
 * 웹뷰 한 장의 상태: 처음 주소 [start] · 준비·실패 · 페이지 안에서 옮겨 간 수 · 번역 끼우기([pairs]가 있으면).
 * 플랫폼은 [attach]·[started]·[finished]·[fail]·[moved]만 부르고, 나머지 흐름([run])은 여기 한 곳이다.
 */
@Stable
internal class ArticlePage(
    val start: String,
    private val pairs: List<KoPair> = emptyList(),
    /**
     * HTTP 400 이상 답을 '못 열었다'로 보나. 미리보기(ui/preview)는 거짓 — "개발 서버가 꺼져 있어요"·"미리보기가 닫혔어요"는
     * 관문이 내주는 오류 코드 페이지라 그대로 보여야 한다(UX 명세 DV-22131 4절). 연결 실패는 늘 못 연 것이다.
     */
    private val httpErrorFails: Boolean = true,
) {
    var handle by mutableStateOf<WebHandle?>(null)
        private set

    /** 지금 보이는 주소. */
    var url by mutableStateOf(start)
        private set

    /** 글이 준비됐나(DOMContentLoaded) — 그 전에는 로딩을 보인다. */
    var ready by mutableStateOf(false)
        private set
    var loaded by mutableStateOf(false)
        private set
    var failed by mutableStateOf(false)
        private set

    /** 페이지 안 링크나 노바 링크로 옮겨 간 수 — 0보다 크면 ←가 이전 페이지로 간다. */
    var depth by mutableStateOf(0)
        private set

    /** 끼운 결과(잴 때마다 새 값). */
    var report by mutableStateOf<InjectReport?>(null)
        private set

    /** 사람이 이 페이지를 스크롤했나. */
    var scrolled = false
        private set

    /** 데스크톱: 웹뷰가 위에 뜬 것에 자리를 비켜 1dp로 줄어 있나 — 그동안은 글이 안 보이니 재지 않는다. */
    var aside by mutableStateOf(false)

    /** 데스크톱: 마지막으로 본 스크롤 자리 — 창 폭이 바뀌어 웹뷰가 새로 만들어지면 여기로 되돌린다. */
    var lastY = 0

    private var turn by mutableStateOf(0) // 새 문서가 시작될 때마다 오른다
    private var opening = false
    private var goingBack = false

    /** 한 번이라도 웹뷰가 붙었나. */
    var opened = false
        private set

    fun attach(h: WebHandle) {
        opened = true
        handle = h
        url = start
        ready = false
        loaded = false
        failed = false
        depth = 0
        report = null
        scrolled = false
        opening = false
        goingBack = false
        turn++
    }

    /** 같은 화면에서 웹뷰만 새로 만들어졌다(데스크톱) — 옮겨 간 페이지를 그대로 이어 본다. */
    fun reattach(h: WebHandle) {
        handle = h
        ready = false
        loaded = false
        failed = false
        report = null
        opening = false
        goingBack = false
        turn++
    }

    fun detach(h: WebHandle) {
        if (handle === h) handle = null
    }

    /** 사람이 페이지 안 링크를 눌렀다 — 다음 [started]가 옮겨 간 것이다. */
    fun clicked() {
        opening = true
    }

    /** 앱의 ←가 아니라 웹뷰 안에서(마우스 뒤로 단추) 이전 페이지로 갔다 — 다음 [started]가 그것이다. */
    fun wentBack() {
        if (depth > 0) depth--
        goingBack = true
    }

    /** 새 문서가 시작됐다. 사람이 옮겨 간 것이면 참(플랫폼이 되돌아갈 자리를 기억한다) — 사이트가 저절로 옮겨 보낸 것은 세지 않는다. */
    fun started(next: String): Boolean {
        val moved = !goingBack && opening && next != url
        goingBack = false
        opening = false
        if (moved) depth++
        url = next
        ready = false
        loaded = false
        failed = false
        report = null
        scrolled = false
        turn++
        return moved
    }

    fun finished() {
        if (!failed) ready = true
        loaded = true
    }

    fun fail() {
        failed = true
        ready = true
    }

    /** 첫 문서가 HTTP [status]로 답했다(플랫폼이 알려 준다). */
    fun httpStatus(status: Int) {
        if (status >= 400 && httpErrorFails) fail()
    }

    fun moved(dy: Float) {
        if (kotlin.math.abs(dy) > 4f && ready) scrolled = true
    }

    /** 노바 대화 속 링크를 이 웹뷰에서 연다. */
    fun open(next: String): Boolean {
        val h = handle ?: return false
        if (webHost(next) == null) return false
        opening = true
        h.load(next)
        return true
    }

    fun reload() {
        val h = handle ?: return
        failed = false
        ready = false
        h.load(url)
    }

    fun back() {
        if (depth <= 0) return
        depth--
        goingBack = true
        failed = false
        handle?.back()
    }

    /** 글이 준비되기를 기다렸다가 번역을 끼우고, 3초 뒤와 다 열린 뒤에 잰다. 화면에 있는 동안 돈다. */
    suspend fun run() = snapshotFlow { handle to turn }.collectLatest { (h, _) ->
        if (h == null) return@collectLatest
        while (!ready) {
            val probe = parseProbe(h.ask(PROBE))
            if (probe != null && probe.first != "loading" && webHost(probe.second) != null) {
                ready = true
            } else delay(PROBE_MS)
        }
        if (failed || pairs.isEmpty() || depth > 0 || !samePage(url, start)) return@collectLatest
        h.ask(injectScript(pairs))
        delay(SETTLE_MS)
        measure(h)
        withTimeoutOrNull(LOAD_MS) { snapshotFlow { loaded }.first { it } }
        delay(AFTER_LOAD_MS)
        measure(h)
    }

    private suspend fun measure(h: WebHandle) {
        while (aside) { // 비켜 있는 동안 재면 글이 없는 것으로 나온다 — 돌아와 자리 잡은 뒤에 잰다
            snapshotFlow { aside }.first { !it }
            delay(AFTER_LOAD_MS)
        }
        take(parseReport(h.ask(REPORT)) ?: InjectReport(pairs.sumOf { it.ko.length }, 0, 0, 0, 0))
    }

    /** 잰 값을 받는다. */
    fun take(r: InjectReport) {
        if (r.y > 0) scrolled = true
        report = r
    }

    private suspend fun WebHandle.ask(script: String): String? {
        val got = CompletableDeferred<String?>()
        eval(script) { got.complete(it) }
        return withTimeoutOrNull(ASK_MS) { got.await() }
    }

    private companion object {
        const val PROBE_MS = 120L
        const val SETTLE_MS = 3000L
        const val LOAD_MS = 15000L
        const val AFTER_LOAD_MS = 700L
        const val ASK_MS = 4000L
    }
}
