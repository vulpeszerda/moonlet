package com.stellaforge.moonlet.desktop

import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.remember
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.messaging.FileDedupStore
import com.stellaforge.moonlet.ui.MoonletApp
import java.io.File
import javax.swing.JOptionPane

fun main() {
    // 한 번에 하나만 켠다. 둘이 켜지면 같은 기기 ID로 웹소켓을 서로 밀어내며 1초마다 다시 붙었다(DV-480).
    if (!SingleInstance.acquire(File(appDataDir(), "instance.lock"))) {
        JOptionPane.showMessageDialog(null, "Moonlet이 이미 켜져 있어요. 작업 표시줄에서 Moonlet 창을 열어 주세요.", "Moonlet",
            JOptionPane.INFORMATION_MESSAGE)
        return
    }
    val clientId = System.getProperty("moonlet.googleClientId").orEmpty()
    val clientSecret = System.getProperty("moonlet.googleClientSecret").orEmpty()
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
            googleSignIn = if (clientId.isNotBlank()) LoopbackGoogleSignIn(clientId, clientSecret) else null,
            // 데스크톱은 FCM이 없다. 앱이 켜져 있는 동안 웹소켓으로 받고, 꺼져 있던 동안의 메시지는
            // 다시 연결될 때 서버가 미확인(pending) 메시지를 재전송한다.
            pushTokens = null,
            // 패키지된 앱(macOS DMG·Windows MSI)이면 서버에 게시된 새 버전으로 스스로 업데이트한다.
            appInstaller = desktopUpdaterOrNull(),
            // 원격 조종(맥미니 AI가 이 화면을 보고 누름)은 Windows만. macOS는 화면 기록·손쉬운 사용 권한이 따로 필요해 뺀다.
            remoteControl = if (isWindows()) runCatching { RobotRemoteHost() }.getOrNull() else null,
        ),
    )
    // 처리 안 된 오류는 이용 기록에 남긴 뒤(다음 실행 때 보냄) 원래 처리기로 넘긴다.
    val previous = Thread.getDefaultUncaughtExceptionHandler()
    Thread.setDefaultUncaughtExceptionHandler { thread, error ->
        core.usage.recordCrash(error)
        previous?.uncaughtException(thread, error) ?: error.printStackTrace()
    }
    val remote = core.remote
    application {
        val remoteStatus = remote?.status?.collectAsState()
        Window(
            onCloseRequest = ::exitApplication,
            title = remoteStatus?.value?.let(::remoteLabel)?.let { "Moonlet — $it" } ?: "Moonlet",
            state = rememberWindowState(width = 1100.dp, height = 720.dp),
        ) {
            if (remote != null) RemoteControlMenu(remote)
            if (isMac()) {
                // macOS: 제목 표시줄을 투명하게 해 앱 바탕이 창 위끝까지 오게 한다. 신호등 버튼과 창 끌기는 OS가 그대로 맡고,
                // 앱은 그 줄 높이만큼 글·버튼을 내린다(DV-481). Windows는 OS 제목 표시줄을 그대로 둔다.
                remember {
                    window.rootPane.putClientProperty("apple.awt.fullWindowContent", true)
                    window.rootPane.putClientProperty("apple.awt.transparentTitleBar", true)
                    window.rootPane.putClientProperty("apple.awt.windowTitleVisible", false)
                }
                MoonletApp(core, extraInsets = WindowInsets(top = MacTitleBarHeight))
            } else {
                MoonletApp(core)
            }
        }
        if (remote != null) RemoteControlIndicator(remote)
    }
}

private fun isWindows(): Boolean = "win" in System.getProperty("os.name").lowercase()

private fun isMac(): Boolean = "mac" in System.getProperty("os.name").lowercase()

/** macOS 제목 표시줄(신호등 버튼 줄) 높이. 투명하게 한 뒤 앱 글·버튼이 이 아래에서 시작한다. */
private val MacTitleBarHeight = 28.dp

private fun appDataDir(): File {
    val home = System.getProperty("user.home")
    val os = System.getProperty("os.name").lowercase()
    return when {
        "mac" in os -> File(home, "Library/Application Support/Moonlet")
        "win" in os -> File(System.getenv("APPDATA") ?: home, "Moonlet")
        else -> File(home, ".local/share/moonlet")
    }
}
