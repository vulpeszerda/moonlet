package com.stellaforge.moonlet.desktop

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
        ),
    )
    application {
        Window(
            onCloseRequest = ::exitApplication,
            title = "Moonlet",
            state = rememberWindowState(width = 1100.dp, height = 720.dp),
        ) {
            MoonletApp(core)
        }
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
