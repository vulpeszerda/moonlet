@file:OptIn(ExperimentalWasmJsInterop::class)

package com.stellaforge.moonlet.web

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.window.ComposeViewport
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import com.stellaforge.moonlet.core.auth.GoogleSignInResult
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.messaging.SettingsDedupStore
import com.stellaforge.moonlet.ui.MoonletApp
import kotlinx.coroutines.await
import kotlin.js.Promise

/** index.html의 window.MOONLET_API_URL. 없으면 개발 기본값. */
private fun apiBaseUrl(): String = js("window.MOONLET_API_URL || 'http://localhost:8790'")

/** index.html의 window.MOONLET_GOOGLE_CLIENT_ID (Web OAuth 클라이언트 ID). */
private fun googleClientId(): String = js("window.MOONLET_GOOGLE_CLIENT_ID || ''")

/** index.html에 정의한 Google Identity Services 래퍼. 취소하면 null로 끝난다. */
private external fun moonletGoogleSignIn(clientId: String): Promise<JsString?>

private class GisGoogleSignIn(private val clientId: String) : GoogleSignInProvider {
    override suspend fun requestIdToken(): GoogleSignInResult = try {
        moonletGoogleSignIn(clientId).await<JsString?>()?.toString()
            ?.let { GoogleSignInResult.Success(it) }
            ?: GoogleSignInResult.Cancelled
    } catch (e: Throwable) {
        GoogleSignInResult.Failure(e.message ?: "Google 로그인에 실패했습니다")
    }
}

@OptIn(ExperimentalComposeUiApi::class)
fun main() {
    val clientId = googleClientId()
    val core = MoonletCore(
        PlatformServices(
            platform = ClientPlatform.Web,
            apiBaseUrl = apiBaseUrl(),
            // 브라우저에는 파일 시스템이 없어 링버퍼를 localStorage에 둔다.
            dedupStore = SettingsDedupStore(),
            googleSignIn = clientId.takeIf { it.isNotBlank() }?.let(::GisGoogleSignIn),
            // 웹 푸시(FCM Web)는 아직 연결하지 않았다. 탭이 열려 있는 동안 웹소켓으로 받는다.
            pushTokens = null,
        ),
    )
    ComposeViewport(viewportContainerId = "moonlet") {
        MoonletApp(core)
    }
}
