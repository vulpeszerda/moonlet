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
import androidx.compose.ui.platform.LocalFocusManager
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

private val MAC = System.getProperty("os.name").orEmpty().startsWith("Mac")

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
        // macOS는 웹뷰에 초점이 있어도 키를 앱 화면에도 넘긴다 — 페이지에 붙여 넣은 것이 노바 입력창에도 들어가지 않게 앱 쪽 초점을 놓는다.
        // Windows에서 놓으면 웹뷰가 막 받은 초점까지 앱으로 되가져와 페이지에 글자를 칠 수 없다(DV-2006)
        val focus = LocalFocusManager.current
        LaunchedEffect(web) { web.watch({ scrolled(it) }, { if (MAC) focus.clearFocus(force = true) }) }
        SwingPanel(background = MoonletTheme.colors.bg, factory = { web.panel }, modifier = modifier)
    }
}

/** 파일 받기로 보는 주소 끝(웹뷰는 받기를 알려 주지 않는다) — 이동을 막고 브라우저로 연다. */
private val FILES = setOf("zip", "dmg", "exe", "msi", "pkg", "apk", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "hwp", "csv", "7z", "rar", "gz")

internal fun isFileUrl(url: String): Boolean =
    url.substringBefore('?').substringBefore('#').substringAfterLast('/').substringAfterLast('.', "").lowercase() in FILES

/** 웹뷰가 옮겨 갈 수 있는 주소: http·https, 빈 문서(about:)·블롭(동영상 등 안쪽 틀). 파일·앱 스킴은 막는다. */
internal fun mayNavigate(url: String): Boolean = webHost(url) != null || url.startsWith("about:") || url.startsWith("blob:http")

/**
 * 문서가 시작될 때: 새 창 링크는 같은 웹뷰에서, 위치·카메라·마이크·알림 요청은 거절. 앱을 부르는 길은 두지 않는다.
 * 사람이 링크·단추를 누른 때가 아닌 window.open(저절로 뜨는 광고 창)은 막는다 — 읽던 기사가 광고로 바뀌었다.
 */
internal const val START_SCRIPT = """
(function () {
  if (window.__mlStart) return; window.__mlStart = true;
  var at = 0;
  var touch = function (e) { if (e.isTrusted) window.__mlTouched = true; };
  ['mousedown', 'keydown'].forEach(function (t) { window.addEventListener(t, touch, true); });
  window.addEventListener('click', function (e) {
    if (e.isTrusted && e.target && e.target.closest && e.target.closest('a,button,[role=button],[role=link]')) at = Date.now();
  }, true);
  window.open = function (u) { if (u && Date.now() - at < 1000) location.href = u; return null; };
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

/**
 * 새 문서를 알려 주지 않아 되풀이해 본다: [준비, 주소, 문서 시작 시각, 스크롤, 응답 코드, 사람이 눌렀나, 지난 기록 수, 뒤로 온 문서인가, 초점].
 * 사람이 눌렀나는 [START_SCRIPT]가 남긴 표시로 본다 — WKWebView는 스크립트를 돌리기만 해도 userActivation이 참이 된다.
 */
internal const val WATCH = "(function(){try{var n=performance.getEntriesByType('navigation')[0]||{};" +
    "return JSON.stringify([document.readyState,location.href,performance.timeOrigin,Math.round(window.scrollY||0),n.responseStatus||0," +
    "window.__mlTouched===true,history.length,n.type==='back_forward',document.hasFocus()])}catch(e){return ''}})()"

internal class Seen(
    val ready: String, val url: String, val origin: Double, val y: Int, val status: Int, val active: Boolean, val entries: Int, val returned: Boolean,
    val focus: Boolean = false,
)

internal fun parseSeen(raw: String?): Seen? = runCatching {
    val a = Json.parseToJsonElement(raw ?: return null) as JsonArray
    fun n(i: Int) = a[i].jsonPrimitive.doubleOrNull ?: 0.0
    fun b(i: Int) = a[i].jsonPrimitive.booleanOrNull == true
    Seen(a[0].jsonPrimitive.content, a[1].jsonPrimitive.content, n(2), n(3).toInt().coerceIn(0, 100_000_000), n(4).toInt(), b(5),
        n(6).toInt().coerceIn(1, 1000), b(7), a.getOrNull(8)?.jsonPrimitive?.booleanOrNull == true) // 처음 문서는 아직 0으로 보일 때가 있다
}.getOrNull()

/**
 * 새 문서가 어떻게 왔나를 가린다: 앱의 ←(appBack)·마우스 뒤로 = [Move.Back], 사람이 옮겨 감·노바 링크(appOpen) = [Move.Forward], 사이트가 저절로 옮김·처음 = [Move.Same].
 * 사이트가 저절로 옮긴 것(bbc.co.uk → bbc.com)은 지난 기록을 바꿔치기해 수가 늘지 않는다.
 */
internal class Trail {
    enum class Move { Same, Forward, Back }

    private val docs = ArrayList<Seen>()

    /** 방금 돌아온 문서에서 읽던 자리. */
    var y = 0
        private set

    fun next(before: Seen?, now: Seen, appBack: Boolean, appOpen: Boolean): Move {
        if (before == null) return Move.Same
        val seen = docs.indexOfLast { it.origin == now.origin }
        return when {
            appBack || !appOpen && docs.isNotEmpty() && (now.returned || seen >= 0) -> {
                y = 0
                val keep = if (seen >= 0) seen else docs.size - 1
                while (docs.size > maxOf(keep, 0)) y = docs.removeAt(docs.lastIndex).y
                Move.Back
            }
            appOpen || before.entries < now.entries || before.active -> {
                docs.add(before)
                Move.Forward
            }
            else -> Move.Same
        }
    }

    val depth: Int get() = docs.size
}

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

    override fun load(url: String) {
        appOpen = url != last?.url // 같은 주소면 다시 열기
        panel.loadUrl(url)
    }

    private val trail = Trail()
    private var appBack = false
    private var appOpen = false
    private var last: Seen? = null
    private var firstEntries = 0 // 지금 문서에 처음 왔을 때의 지난 기록 수

    /** 이전 문서로 — 그 문서 안에서 늘어난 기록(앵커·pushState)은 한 번에 건너뛴다. 웹뷰가 새로 만들어져 지난 기록이 없으면 처음 주소로. */
    override fun back() {
        appBack = true
        val inside = ((last?.entries ?: 0) - firstEntries).coerceIn(0, 20)
        when {
            trail.depth == 0 -> panel.loadUrl(page.start)
            inside > 0 -> eval("(function(){history.go(${-inside - 1});return 'ok'})()") {}
            else -> panel.goBack()
        }
    }

    override fun eval(script: String, result: (String?) -> Unit) = panel.evaluateJavaScript(script) { result(unwrap(it)) }

    suspend fun watch(onScroll: (Float) -> Unit, onFocus: () -> Unit) {
        // 웹뷰가 안 만들어지면 브라우저 + 노바 패널로 돌아간다(UX-321 5절)
        withTimeoutOrNull(CREATE_MS) { while (!panel.isReady()) delay(50) } ?: run {
            DesktopWeb.broken = true
            return
        }
        // 창 폭이 두 칸 ↔ 한 칸으로 바뀌면 화면 틀이 바뀌어 웹뷰가 새로 만들어진다 — 보던 페이지의 읽던 자리로 되돌린다
        var restore = page.lastY
        var at = 0
        if (page.opened) page.reattach(this) else page.attach(this)
        var since = System.currentTimeMillis()
        while (true) {
            if (!panel.isReady()) { // 화면에서 빠졌다 다시 들면 웹뷰가 새로 만들어진다
                delay(SLOW_MS)
                continue
            }
            val now = System.currentTimeMillis()
            val seen = parseSeen(ask(WATCH))?.takeIf { webHost(it.url) != null || it.url.startsWith("chrome-error:") }
            val before = last
            if (seen?.focus == true && before?.focus != true) onFocus()
            when {
                seen == null -> if (before == null && now - since > OPEN_MS && !page.failed) page.fail()
                webHost(seen.url) == null -> if (!page.failed) page.fail()
                before == null || before.origin != seen.origin -> {
                    val move = trail.next(before, seen, appBack, appOpen)
                    if (move == Trail.Move.Forward) page.clicked()
                    if (move == Trail.Move.Back && !appBack) page.wentBack()
                    if (move != Trail.Move.Same) {
                        restore = if (move == Trail.Move.Back) trail.y else 0
                        at = seen.y
                    }
                    appBack = false
                    appOpen = false
                    page.started(seen.url)
                    since = now
                    last = seen
                    firstEntries = seen.entries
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
                // 글이 덜 열려 짧으면 갈 수 있는 데까지 가고 다시 해 본다. 사람이 움직였으면 그만둔다
                if (seen.y == 0 || seen.y == at) at = ask("(function(){window.scrollTo(0,$restore);return ''+Math.round(window.scrollY)})()")?.toIntOrNull() ?: at
                else restore = 0
                if (page.loaded && (at == restore || now - since > RESTORE_MS)) restore = 0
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
        const val ASK_MS = 3_000L
        const val FAST_MS = 120L
        const val SLOW_MS = 250L
        const val RESTORE_MS = 8_000L
    }
}
