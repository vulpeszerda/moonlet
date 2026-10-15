package com.stellaforge.moonlet.desktop

import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.ui.MoonletApp

fun main() {
    val core = MoonletCore(
        PlatformServices(
            apiBaseUrl = System.getenv("MOONLET_API_URL") ?: "http://localhost:8790",
            // TODO: 시스템 브라우저 + loopback OAuth(PKCE)로 GoogleSignInProvider 구현
            googleSignIn = null,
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
