package com.stellaforge.moonlet.desktop

import androidx.compose.runtime.collectAsState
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

fun main() {
    val clientId = System.getProperty("moonlet.googleClientId").orEmpty()
    val clientSecret = System.getProperty("moonlet.googleClientSecret").orEmpty()
    val core = MoonletCore(
        PlatformServices(
            platform = ClientPlatform.Desktop,
            apiBaseUrl = System.getenv("MOONLET_API_URL") ?: System.getProperty("moonlet.apiBaseUrl") ?: "http://localhost:8790",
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
            MoonletApp(core)
        }
        if (remote != null) RemoteControlIndicator(remote)
    }
}

private fun isWindows(): Boolean = "win" in System.getProperty("os.name").lowercase()

private fun appDataDir(): File {
    val home = System.getProperty("user.home")
    val os = System.getProperty("os.name").lowercase()
    return when {
        "mac" in os -> File(home, "Library/Application Support/Moonlet")
        "win" in os -> File(System.getenv("APPDATA") ?: home, "Moonlet")
        else -> File(home, ".local/share/moonlet")
    }
}
