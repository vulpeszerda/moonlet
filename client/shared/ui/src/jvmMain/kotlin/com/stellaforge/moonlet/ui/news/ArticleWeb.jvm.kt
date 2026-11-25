package com.stellaforge.moonlet.ui.news

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.awt.SwingPanel
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import io.github.kdroidfilter.webview.wry.Rgba
import io.github.kdroidfilter.webview.wry.WryWebViewPanel
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import javax.swing.SwingUtilities

/**
 * 데스크톱: 시스템 웹뷰(macOS WKWebView · Windows WebView2, wry — 결정 UP-337 가). 앱(Main.kt)이 [DesktopWeb.dataDir]을 정한 뒤에만 쓴다.
 * 못 만들면(WebView2 없음, 네이티브 파일을 못 읽음) null이 되어 지금처럼 브라우저 + 노바 패널로 돌아간다.
 */
internal actual val platformArticleWeb: ArticleWeb?
    get() = if (DesktopWeb.dataDir != null && !DesktopWeb.broken) JvmArticleWeb else null

/** 데스크톱 웹뷰의 저장 폴더와 지우기. */
object DesktopWeb {
    /** 쿠키·저장소를 둘 폴더(Windows). macOS WKWebView는 번들 ID별 시스템 저장소를 쓴다. null이면 웹뷰를 쓰지 않는다(시험). */
    var dataDir: File? = null
        private set

    /** 한 번 못 만들면 이 실행 동안은 다시 해 보지 않는다. */
    internal var broken by mutableStateOf(false)

    /** 지금 살아 있는 웹뷰. */
    internal var live: WryWebViewPanel? = null

    /** 앱을 켤 때: 지난 로그아웃이 남긴 표시가 있으면 웹뷰를 만들기 전에 저장소를 지운다. */
    fun start(dir: File, macStores: List<File> = emptyList()) {
        val mark = mark(dir)
        if (mark.exists()) {
            (macStores + dir).forEach { runCatching { it.deleteRecursively() } }
            mark.delete()
        }
        dir.mkdirs()
        dataDir = dir
    }

    /** 로그아웃: 살아 있는 웹뷰의 쿠키를 바로 지우고, 나머지 저장소는 다음에 켤 때 지운다(쓰는 중인 폴더는 지울 수 없다). */
    fun clear() {
        val dir = dataDir ?: return
        runCatching { live?.clearAllCookies() }
        runCatching { mark(dir).writeText("") }
    }

    private fun mark(dir: File) = File(dir.parentFile, dir.name + ".clear")
}

private object JvmArticleWeb : ArticleWeb {
    override val injects = true
    override val onTop = true

    @Composable
    override fun Content(page: ArticlePage, onScroll: (Float) -> Unit, onDownload: (String) -> Unit, modifier: Modifier) {
        val scrolled by rememberUpdatedState(onScroll)
        val download by rememberUpdatedState(onDownload)
        val web = remember(page) {
            runCatching { JvmWeb(page, { download(it) }) }.getOrElse {
                DesktopWeb.broken = true
                null
            }
        } ?: return
        DisposableEffect(web) {
            DesktopWeb.live = web.panel
            onDispose {
                if (DesktopWeb.live === web.panel) DesktopWeb.live = null
                page.detach(web)
            }
        }
        LaunchedEffect(web) { web.watch { scrolled(it) } }
        SwingPanel(background = MoonletTheme.colors.bg, factory = { web.panel }, modifier = modifier)
    }
}

/** 파일 받기로 보는 주소 끝(웹뷰는 받기를 알려 주지 않는다) — 이동을 막고 브라우저로 연다. */
private val FILES = setOf("zip", "dmg", "exe", "msi", "pkg", "apk", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "hwp", "csv", "7z", "rar", "gz")

internal fun isFileUrl(url: String): Boolean =
    url.substringBefore('?').substringBefore('#').substringAfterLast('/').substringAfterLast('.', "").lowercase() in FILES

/** 웹뷰가 옮겨 갈 수 있는 주소: http·https, 빈 문서(about:)·블롭(동영상 등 안쪽 틀). 파일·앱 스킴은 막는다. */
internal fun mayNavigate(url: String): Boolean = webHost(url) != null || url.startsWith("about:") || url.startsWith("blob:http")

/** 문서가 시작될 때: 새 창 링크는 같은 웹뷰에서, 위치·카메라·마이크·알림 요청은 거절. 앱을 부르는 길은 두지 않는다. */
internal const val START_SCRIPT = """
(function () {
  if (window.__mlStart) return; window.__mlStart = true;
  window.open = function (u) { if (u) location.href = u; return null; };
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest ? e.target.closest('a[target]') : null;
    if (a && a.target && a.target !== '_self' && a.target !== '_top' && a.target !== '_parent') a.target = '_self';
  }, true);
  var no = function () { return Promise.reject(new DOMException('denied', 'NotAllowedError')); };
  try { navigator.mediaDevices.getUserMedia = no; navigator.mediaDevices.getDisplayMedia = no; } catch (e) {}
  try {
    var deny = function (ok, err) { if (err) err({code: 1, message: 'denied', PERMISSION_DENIED: 1}); return 0; };
    navigator.geolocation.getCurrentPosition = deny; navigator.geolocation.watchPosition = deny;
  } catch (e) {}
  try { Notification.requestPermission = function () { return Promise.resolve('denied'); }; } catch (e) {}
})();
"""

/** 새 문서를 알려 주지 않아 되풀이해 본다: [준비, 주소, 문서 시작 시각, 스크롤, 응답 코드, 사람이 눌렀나]. */
internal const val WATCH = "(function(){try{var n=performance.getEntriesByType('navigation')[0]||{};" +
    "return JSON.stringify([document.readyState,location.href,performance.timeOrigin,Math.round(window.scrollY||0),n.responseStatus||0," +
    "!!(navigator.userActivation&&navigator.userActivation.hasBeenActive)])}catch(e){return ''}})()"

internal class Seen(val ready: String, val url: String, val origin: Double, val y: Int, val status: Int, val active: Boolean)

internal fun parseSeen(raw: String?): Seen? = runCatching {
    val a = Json.parseToJsonElement(raw ?: return null) as JsonArray
    fun n(i: Int) = a[i].jsonPrimitive.doubleOrNull ?: 0.0
    Seen(a[0].jsonPrimitive.content, a[1].jsonPrimitive.content, n(2), n(3).toInt().coerceIn(0, 100_000_000), n(4).toInt(), a[5].jsonPrimitive.booleanOrNull == true)
}.getOrNull()

/** 웹뷰가 준 답은 JSON 글로 한 겹 싸여 온다(안 싸인 것도 받는다). */
internal fun unwrap(raw: String): String? =
    runCatching { (Json.parseToJsonElement(raw) as? JsonPrimitive)?.takeIf { it.isString }?.content }.getOrNull() ?: raw.takeIf { it.isNotBlank() && it != "null" }

private class JvmWeb(private val page: ArticlePage, private val download: (String) -> Unit) : WebHandle {
    val panel = WryWebViewPanel(
        initialUrl = if (page.depth > 0) page.url else page.start, dataDirectory = DesktopWeb.dataDir!!.path, initScript = START_SCRIPT,
        backgroundColor = Rgba(255u, 255u, 255u, 255u), transparent = false, focused = false, bridgeLogger = {},
    ).apply {
        // 듣는 곳이 없으면 모든 이동을 막는다(DV-1855)
        addNavigateListener { url ->
            when {
                webHost(url) != null && isFileUrl(url) -> {
                    SwingUtilities.invokeLater { download(url) }
                    false
                }
                else -> mayNavigate(url)
            }
        }
    }

    override fun load(url: String) = panel.loadUrl(url)

    /** 웹뷰가 새로 만들어져 지난 기록이 없으면 처음 주소로. */
    override fun back() = if (panel.canGoBack()) panel.goBack() else panel.loadUrl(page.start)

    override fun eval(script: String, result: (String?) -> Unit) = panel.evaluateJavaScript(script) { result(unwrap(it)) }

    suspend fun watch(onScroll: (Float) -> Unit) {
        // 웹뷰가 안 만들어지면 브라우저 + 노바 패널로 돌아간다(UX-321 5절)
        withTimeoutOrNull(CREATE_MS) { while (!panel.isReady()) delay(50) } ?: run {
            DesktopWeb.broken = true
            return
        }
        // 창 폭이 두 칸 ↔ 한 칸으로 바뀌면 화면 틀이 바뀌어 웹뷰가 새로 만들어진다 — 보던 페이지의 읽던 자리로 되돌린다
        var restore = page.lastY
        if (page.opened) page.reattach(this) else page.attach(this)
        var last: Seen? = null
        var since = System.currentTimeMillis()
        while (true) {
            if (!panel.isReady()) { // 화면에서 빠졌다 다시 들면 웹뷰가 새로 만들어진다
                delay(SLOW_MS)
                continue
            }
            val now = System.currentTimeMillis()
            val seen = parseSeen(ask(WATCH))?.takeIf { webHost(it.url) != null || it.url.startsWith("chrome-error:") }
            val before = last
            when {
                seen == null -> if (before == null && now - since > OPEN_MS && !page.failed) page.fail()
                webHost(seen.url) == null -> if (!page.failed) page.fail()
                before == null || before.origin != seen.origin -> {
                    // 사람이 눌렀거나 오래 읽던 문서에서 바뀐 것만 옮겨 간 것으로 센다 — 사이트가 저절로 옮겨 보내는 것이 있다(bbc.co.uk → bbc.com)
                    if (before != null && (before.active || now - since > READ_MS)) page.clicked()
                    page.started(seen.url)
                    since = now
                    last = seen
                    if (seen.status >= 400) page.fail()
                }
                else -> {
                    val dy = seen.y - before.y
                    if (dy != 0) {
                        page.moved(dy.toFloat())
                        onScroll(dy.toFloat())
                    }
                    last = seen
                }
            }
            if (seen?.ready == "complete" && !page.loaded) page.finished()
            if (restore > 0 && page.ready && seen != null) {
                if (seen.y == 0) eval("(function(){window.scrollTo(0,$restore);return 'ok'})()") {}
                if (page.loaded) restore = 0
            } else if (restore == 0 && seen != null) page.lastY = seen.y
            delay(if (page.ready) SLOW_MS else FAST_MS)
        }
    }

    private suspend fun ask(script: String): String? {
        val got = CompletableDeferred<String?>()
        eval(script) { got.complete(it) }
        return withTimeoutOrNull(ASK_MS) { got.await() }
    }

    private companion object {
        const val CREATE_MS = 10_000L
        const val OPEN_MS = 15_000L
        const val READ_MS = 2_000L
        const val ASK_MS = 3_000L
        const val FAST_MS = 120L
        const val SLOW_MS = 400L
    }
}
