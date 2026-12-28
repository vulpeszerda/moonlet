package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.window.WindowDraggableArea
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.awt.ComposeWindow
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.FrameWindowScope
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.WindowPlacement
import androidx.compose.ui.window.WindowState
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.core.auth.SecureSessionStore
import com.stellaforge.moonlet.core.auth.SettingsSessionStore
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.chat.FileChatStore
import com.stellaforge.moonlet.core.messaging.FileDedupStore
import com.stellaforge.moonlet.ui.MoonletApp
import com.stellaforge.moonlet.ui.news.DesktopWeb
import com.stellaforge.moonlet.ui.reader.DesktopViewer
import com.stellaforge.moonlet.ui.reader.LocalBook
import androidx.compose.runtime.snapshotFlow
import com.stellaforge.moonlet.ui.novel.NovelWindow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import java.awt.Desktop
import java.awt.desktop.QuitStrategy
import java.awt.event.ComponentAdapter
import java.awt.event.ComponentEvent
import java.io.File
import javax.swing.JOptionPane
import javax.swing.SwingUtilities

fun main(args: Array<String>) {
    // 탐색기 우클릭 "Moonlet으로 보기"가 넘긴 zip·cbz(UX-410 B4). 그 밖의 인자는 지금처럼 무시한다
    val book = bookArg(args)
    val portFile = File(appDataDir(), "instance.port")
    // 한 번에 하나만 켠다. 둘이 켜지면 같은 기기 ID로 웹소켓을 서로 밀어내며 1초마다 다시 붙었다(DV-480).
    if (!SingleInstance.acquire(File(appDataDir(), "instance.lock"))) {
        // 책을 들고 왔으면 켜진 앱에 넘기고 끝낸다(켜진 창이 앞으로 와 서재에서 연다). 못 넘기면 지금처럼 안내
        if (book != null && SingleInstance.send(portFile, book.path)) return
        JOptionPane.showMessageDialog(null, "Moonlet이 이미 켜져 있어요. 작업 표시줄에서 Moonlet 창을 열어 주세요.", "Moonlet",
            JOptionPane.INFORMATION_MESSAGE)
        return
    }
    val explorer = WindowsExplorerMenu.forThisApp()
    // 업데이트로 exe 경로가 바뀌었으면 우클릭 메뉴를 다시 쓴다(켜 둔 사람만, B2)
    if (explorer != null) Thread({ runCatching { explorer.refresh() } }, "moonlet-explorer-menu").apply { isDaemon = true }.start()
    val desktop = DesktopViewer(explorer)
    // 받을 때마다 하나씩 올려 창을 앞으로 부른다(책은 서재가 곧바로 비우니 그것만 보면 놓칠 수 있다)
    val raise = MutableStateFlow(0)
    val open = { f: File -> desktop.openBook.value = LocalBook(f.path, f.name, f.length()); raise.update { it + 1 } }
    book?.let(open)
    SingleInstance.listen(portFile) { p -> bookArg(arrayOf(p))?.let(open) }
    initCrashReporting(
        dsn = System.getProperty("moonlet.sentryDsn").orEmpty(),
        versionName = System.getProperty("moonlet.versionName").orEmpty(),
        versionCode = System.getProperty("moonlet.versionCode").orEmpty(),
        packaged = System.getProperty("jpackage.app-path") != null,
    )
    // 브리핑 기사를 앱 안에서 여는 웹뷰(LEADER-1101). 쿠키·저장소는 Windows는 앱 데이터 폴더, macOS는 번들 ID별 시스템 저장소에 남는다.
    if (isMac() || isWindows()) runCatching { DesktopWeb.start(File(appDataDir(), "webview"), if (isMac()) macWebStores() else emptyList()) }
    val clientId = System.getProperty("moonlet.googleClientId").orEmpty()
    val clientSecret = System.getProperty("moonlet.googleClientSecret").orEmpty()
    val files = runCatching { JvmFilesHost() }.getOrNull()
    val core = MoonletCore(
        PlatformServices(
            platform = ClientPlatform.Desktop,
            apiBaseUrl = System.getenv("MOONLET_API_URL") ?: System.getProperty("moonlet.apiBaseUrl") ?: "http://localhost:8790",
            // MOONLET_API_URL로 다른 서버를 고르면 LAN·Tailscale(운영 맥미니) 주소는 쓰지 않는다.
            lanApiBaseUrls = System.getProperty("moonlet.lanApiBaseUrl").orEmpty().split(',').map { it.trim() }
                .filter { it.isNotEmpty() && System.getenv("MOONLET_API_URL") == null },
            tailnetApiBaseUrls = System.getProperty("moonlet.tailnetApiBaseUrl").orEmpty().split(',').map { it.trim() }
                .filter { it.isNotEmpty() && System.getenv("MOONLET_API_URL") == null },
            dedupStore = FileDedupStore(File(appDataDir(), "dedup.ring").path),
            chatStore = FileChatStore(File(appDataDir(), "griffin").path),
            googleSignIn = if (clientId.isNotBlank()) LoopbackGoogleSignIn(clientId, clientSecret) else null,
            // 데스크톱은 FCM이 없다. 앱이 켜져 있는 동안 웹소켓으로 받고, 꺼져 있던 동안의 메시지는
            // 다시 연결될 때 서버가 미확인(pending) 메시지를 재전송한다.
            pushTokens = null,
            // 패키지된 앱(macOS DMG·Windows MSI)이면 서버에 게시된 새 버전으로 스스로 업데이트한다.
            appInstaller = desktopUpdaterOrNull(beforeExit = { desktop.novel?.let { runBlocking { it.flush() } } }),
            // 원격 조종(맥미니 AI가 이 화면을 보고 누름)은 Windows만. macOS는 화면 기록·손쉬운 사용 권한이 따로 필요해 뺀다.
            remoteControl = if (isWindows()) runCatching { RobotRemoteHost() }.getOrNull() else null,
            // 파일 탐색기(AR-51): 맥·Windows 모두. 허용 스위치는 원격 조종과 같은 것을 쓴다(맥은 "파일만").
            remoteFiles = files,
            // '파일'·뷰어의 "이 PC"(UX-304): 같은 파일 일을 서버를 거치지 않고 바로 쓴다. 허용 스위치와 상관없다(이 PC 사람이 이 PC 파일을 본다)
            localFiles = files,
            // 세션 토큰은 OS 자격 증명 저장소(Windows DPAPI·macOS 키체인)에. 안 되는 OS·실패면 옛 Java Preferences(#828)
            sessionStore = osTokenVault(appDataDir())?.let(::SecureSessionStore) ?: SettingsSessionStore(),
            // 범용 작업 실행기(LEADER-1480): Windows만(사람이 PC를 쓰는지 user32로 본다). "계산 나눠 주기"는 기본 꺼짐
            compute = if (isWindows()) DesktopComputeHost(File(appDataDir(), "compute-tmp")).also { it.wipeOnExit() } else null,
            clearWebData = DesktopWeb::clear,
        ),
    )
    val reads = NovelWindow(core)
    desktop.novel = reads
    // 처리 안 된 오류는 이용 기록에 남긴 뒤(다음 실행 때 보냄) 원래 처리기로 넘긴다.
    val previous = Thread.getDefaultUncaughtExceptionHandler()
    Thread.setDefaultUncaughtExceptionHandler { thread, error ->
        core.usage.recordCrash(error)
        previous?.uncaughtException(thread, error) ?: error.printStackTrace()
    }
    val remote = core.remote
    if (isMac()) setDockIcon()
    application {
        val remoteStatus = remote?.status?.collectAsState()
        val windowState = rememberWindowState(width = 1100.dp, height = 720.dp)
        // 본창을 닫거나 ⌘Q: 두 창을 바로 감추고, 읽던 자리를 저장한 뒤(최대 1.5초) 끝낸다(LEADER-1518)
        var quitting by remember { mutableStateOf(false) }
        val quitScope = rememberCoroutineScope()
        fun quit(end: () -> Unit) {
            if (quitting) return
            quitting = true
            quitScope.launch { reads.flush(); end() }
        }
        if (isMac()) LaunchedEffect(Unit) {
            runCatching {
                Desktop.getDesktop().setQuitStrategy(QuitStrategy.NORMAL_EXIT)
                Desktop.getDesktop().setQuitHandler { _, response -> SwingUtilities.invokeLater { quit { response.performQuit() } } }
            }
        }
        var mainWindow by remember { mutableStateOf<ComposeWindow?>(null) }
        Window(
            onCloseRequest = { quit(::exitApplication) },
            visible = !quitting,
            title = remoteStatus?.value?.let { remoteLabel(it, remote.filesOnly) }?.let { "Moonlet — $it" } ?: "Moonlet",
            state = windowState,
            icon = MoonletAppIcon,
        ) {
            SideEffect { mainWindow = window }
            // 책을 받으면 켜진 창을 앞으로(최소화면 되돌리고, B4)
            LaunchedEffect(Unit) {
                raiseOnAsk(window, windowState, raise)
            }
            // 만화 뷰어 전체화면(A6): 전체화면 전 창 모양을 기억해 두고, 나오면(뷰어를 닫아도) 그 모양으로
            var before by remember { mutableStateOf(WindowPlacement.Floating) }
            // 창 → 뷰어: OS 버튼(맥 초록 버튼·Ctrl+Cmd+F)으로 들어가고 나가도 뷰어가 알게(DV-12256)
            LaunchedEffect(Unit) {
                snapshotFlow { windowState.placement }.collect { p ->
                    if (p != WindowPlacement.Fullscreen) before = p
                    desktop.windowFullscreen = p == WindowPlacement.Fullscreen
                }
            }
            LaunchedEffect(Unit) {
                snapshotFlow { desktop.fullscreen }.collect { on ->
                    if (on && windowState.placement != WindowPlacement.Fullscreen) windowState.placement = WindowPlacement.Fullscreen
                    else if (!on && windowState.placement == WindowPlacement.Fullscreen) windowState.placement = before
                }
            }
            // Windows 전체화면: 남는 테두리 틈(약 7픽셀)으로 작업 표시줄이 비치지 않게 그리는 자리를 화면 끝까지(issue #1107)
            if (isWindows()) DisposableEffect(window) {
                val l = object : ComponentAdapter() {
                    // 한 번 청한 크기를 OS가 되돌리면 다시 청하지 않는다(크기 바꾸기가 끝없이 되풀이되지 않게). 전체화면을 나오면 잊는다
                    var asked: java.awt.Rectangle? = null
                    fun fit() {
                        if (window.placement != WindowPlacement.Fullscreen) { asked = null; return }
                        asked = coverScreen(window, asked) ?: asked
                    }
                    override fun componentResized(e: ComponentEvent) = fit()
                    override fun componentMoved(e: ComponentEvent) = fit()
                    override fun componentShown(e: ComponentEvent) = fit()
                }
                window.addComponentListener(l)
                onDispose { window.removeComponentListener(l) }
            }
            val windowsTitleBar = remember { if (isWindows()) installWindowsTitleBar(window) else null }
            // 메뉴 막대는 OS 제목 표시줄을 못 없앨 때(JetBrains Runtime이 아님)만 둔다. 없앴으면 그 항목은 제목 줄 버튼으로 옮겼다(DV-658).
            if (remote != null && windowsTitleBar == null) RemoteControlMenu(remote)
            if (windowsTitleBar != null) {
                var dark by remember { mutableStateOf(false) }
                Box(Modifier.fillMaxSize()) {
                    MoonletApp(core, extraInsets = WindowInsets(top = WindowsTitleBarHeight), onDarkThemeChanged = { dark = it }, desktop = desktop)
                    WindowsTitleBarArea(window, windowsTitleBar, desktop.darkBackdrop ?: dark, remote)
                }
            } else if (isMac()) {
                // macOS: 제목 표시줄을 투명하게 해 앱 바탕이 창 위끝까지 오게 한다. 신호등 버튼은 OS가 그대로 맡고,
                // 앱은 그 줄 높이만큼 글·버튼을 내린다(DV-481). 창 제목 글자도 숨긴다.
                remember { clearMacTitleBar(window) }
                LaunchedEffect(Unit) { MacEditKeys.install() }
                Box(Modifier.fillMaxSize()) {
                    MoonletApp(core, extraInsets = WindowInsets(top = MacTitleBarHeight), desktop = desktop)
                    MacTitleBarArea(windowState)
                }
            } else {
                MoonletApp(core, desktop = desktop)
            }
        }
        // 읽기 창(LEADER-1518): 본창과 서로 막지 않는다. 본창을 최소화해도 그대로 남는다
        if (reads.isOpen) ReaderWindow(core.layout, mainWindow?.graphicsConfiguration, visible = !quitting, asks = reads.asks, onClose = reads::close) { insets, onEsc, onDark ->
            reads.Content(core, desktop, insets, onEsc, onDark)
        }
        if (remote != null) RemoteControlIndicator(remote)
    }
}

internal fun isWindows(): Boolean = "win" in System.getProperty("os.name").lowercase()

internal fun isMac(): Boolean = "mac" in System.getProperty("os.name").lowercase()

/** 패키지한 앱의 WKWebView 쿠키·저장소 자리(번들 ID별). 로그아웃한 뒤 다음에 켤 때 지운다. 패키지하지 않은 실행은 남의 자리를 건드리지 않게 없다. */
private fun macWebStores(): List<File> {
    if (System.getProperty("jpackage.app-path") == null) return emptyList()
    val id = "com.stellaforge.moonlet.desktop"
    val lib = File(System.getProperty("user.home"), "Library")
    return listOf(File(lib, "WebKit/$id"), File(lib, "HTTPStorages/$id"), File(lib, "HTTPStorages/$id.binarycookies"))
}

/** macOS 제목 표시줄(신호등 버튼 줄) 높이. 투명하게 한 뒤 앱 글·버튼이 이 아래에서 시작한다. */
internal val MacTitleBarHeight = 28.dp

/** 제목 표시줄을 투명하게 하고 제목 글자를 숨긴다(창 전환 화면의 제목은 그대로). */
internal fun clearMacTitleBar(window: ComposeWindow) {
    window.rootPane.putClientProperty("apple.awt.fullWindowContent", true)
    window.rootPane.putClientProperty("apple.awt.transparentTitleBar", true)
    window.rootPane.putClientProperty("apple.awt.windowTitleVisible", false)
}

/**
 * 그 줄도 Compose 화면이 덮어 마우스를 가져가므로 OS가 창을 끌지 못했다(DV-655). 그 줄을 끌 자리로 둔다 —
 * 끌면 창이 옮겨지고, 두 번 누르면 macOS 제목 표시줄처럼 창을 키우거나(확대) 되돌린다. 신호등 버튼은 OS 것이라 이 위에 있다.
 */
@Composable
internal fun FrameWindowScope.MacTitleBarArea(state: WindowState) {
    WindowDraggableArea(Modifier.fillMaxWidth().height(MacTitleBarHeight).onDoubleClick { state.toggleZoom() }) {
        Box(Modifier.fillMaxSize())
    }
}

/** 제목 표시줄 두 번 누르기: 창을 화면에 맞게 키우거나(Maximized) 원래 크기로 되돌린다. */
internal fun WindowState.toggleZoom() {
    placement = if (placement == WindowPlacement.Maximized) WindowPlacement.Floating else WindowPlacement.Maximized
}

/**
 * 두 번 누르면 [onDoubleClick]. 누름을 소비하지 않는다 — 같은 자리의 창 끌기([WindowDraggableArea])가 첫 누름을 받아야 한다
 * (detectTapGestures는 누름을 소비해 끌기가 멈춘다).
 */
internal fun Modifier.onDoubleClick(onDoubleClick: () -> Unit): Modifier = pointerInput(onDoubleClick) {
    var last = 0L
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false)
        val up = waitForUpOrCancellation()
        // 끌다 놓은 것은 누르기로 세지 않는다
        val tap = up != null && (up.position - down.position).getDistance() <= viewConfiguration.touchSlop
        last = if (tap && last != 0L && down.uptimeMillis - last <= viewConfiguration.doubleTapTimeoutMillis) {
            onDoubleClick()
            0L
        } else if (tap) up!!.uptimeMillis else 0L
    }
}

private fun appDataDir(): File {
    val home = System.getProperty("user.home")
    val os = System.getProperty("os.name").lowercase()
    return when {
        "mac" in os -> File(home, "Library/Application Support/Moonlet")
        "win" in os -> File(System.getenv("APPDATA") ?: home, "Moonlet")
        else -> File(home, ".local/share/moonlet")
    }
}
