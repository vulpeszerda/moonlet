package com.stellaforge.moonlet.web

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.window.ComposeViewport
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.ui.MoonletApp

/** index.html에서 window.MOONLET_API_URL로 API 주소를 덮어쓸 수 있다. */
@OptIn(ExperimentalWasmJsInterop::class)
private fun apiBaseUrl(): String = js("window.MOONLET_API_URL || 'http://localhost:8790'")

@OptIn(ExperimentalComposeUiApi::class)
fun main() {
    val core = MoonletCore(
        PlatformServices(
            apiBaseUrl = apiBaseUrl(),
            // TODO: Google Identity Services로 GoogleSignInProvider 구현
            googleSignIn = null,
        ),
    )
    ComposeViewport(viewportContainerId = "moonlet") {
        MoonletApp(core)
    }
}
