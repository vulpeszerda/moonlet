package com.stellaforge.moonlet.ui

import androidx.compose.ui.window.ComposeUIViewController
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import com.stellaforge.moonlet.core.auth.GoogleSignInResult
import com.stellaforge.moonlet.core.auth.SecureSessionStore
import com.stellaforge.moonlet.core.chat.FileChatStore
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.messaging.FileDedupStore
import kotlinx.coroutines.suspendCancellableCoroutine
import platform.Foundation.NSApplicationSupportDirectory
import platform.Foundation.NSSearchPathForDirectoriesInDomains
import platform.Foundation.NSUserDomainMask
import platform.UIKit.UIViewController
import kotlin.coroutines.resume

/**
 * Swift에서 구현하는 콜백 방식 Google 로그인.
 * Swift는 Kotlin suspend 함수를 구현할 수 없어서 콜백으로 받고 여기서 코루틴으로 감싼다.
 * 성공: completion(idToken, nil) / 취소: completion(nil, nil) / 실패: completion(nil, 메시지)
 */
interface IosGoogleSignIn {
    fun signIn(completion: (idToken: String?, error: String?) -> Unit)
}

private class IosGoogleSignInAdapter(private val delegate: IosGoogleSignIn) : GoogleSignInProvider {
    override suspend fun requestIdToken(): GoogleSignInResult = suspendCancellableCoroutine { cont ->
        delegate.signIn { token, error ->
            cont.resume(
                when {
                    token != null -> GoogleSignInResult.Success(token)
                    error != null -> GoogleSignInResult.Failure(error)
                    else -> GoogleSignInResult.Cancelled
                },
            )
        }
    }
}

private var sharedCore: MoonletCore? = null

/** Swift에서 호출하는 iOS 진입점. 코어는 앱 프로세스당 하나만 만든다. */
fun MainViewController(apiBaseUrl: String, googleSignIn: IosGoogleSignIn?): UIViewController {
    val core = sharedCore ?: MoonletCore(
        PlatformServices(
            platform = ClientPlatform.Ios,
            apiBaseUrl = apiBaseUrl,
            dedupStore = FileDedupStore(applicationSupportPath("Moonlet/dedup.ring")),
            chatStore = FileChatStore(applicationSupportPath("Moonlet/griffin")),
            googleSignIn = googleSignIn?.let(::IosGoogleSignInAdapter),
            // TODO: APNs 키를 Firebase에 등록한 뒤 FCM 토큰 공급자 연결 (Apple Developer 계정 필요)
            pushTokens = null,
            // 세션 토큰은 Keychain(이 기기만)에. 옛 NSUserDefaults 값은 처음 실행할 때 옮긴다(#828)
            sessionStore = SecureSessionStore(KeychainTokenVault()),
        ),
    ).also { sharedCore = it }
    return ComposeUIViewController { MoonletApp(core) }
}

/** 앱이 포그라운드로 돌아왔을 때 Swift(scenePhase)에서 호출. */
fun onAppForeground() {
    sharedCore?.onForeground()
}

private fun applicationSupportPath(relative: String): String {
    val base = NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory, NSUserDomainMask, true).first() as String
    return "$base/$relative"
}
