package com.stellaforge.moonlet.ui

import androidx.compose.ui.window.ComposeUIViewController
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import platform.UIKit.UIViewController

/**
 * Swift에서 호출하는 iOS 진입점.
 * Swift는 Kotlin 기본 인자를 못 쓰므로 필요한 값만 받고 나머지는 기본 구현을 쓴다.
 */
fun MainViewController(apiBaseUrl: String, googleSignIn: GoogleSignInProvider?): UIViewController {
    val core = MoonletCore(PlatformServices(apiBaseUrl = apiBaseUrl, googleSignIn = googleSignIn))
    return ComposeUIViewController { MoonletApp(core) }
}
