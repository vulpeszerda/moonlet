package com.stellaforge.moonlet.android

import android.app.Activity
import android.app.Application
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import java.lang.ref.WeakReference

class MoonletApplication : Application() {
    /** Credential Manager는 Activity 컨텍스트가 필요해서 현재 화면을 약하게 참조해 둔다. */
    var currentActivity = WeakReference<Activity>(null)

    /** 화면 회전 등으로 Activity가 다시 만들어져도 세션 상태가 유지되도록 앱 수명 동안 하나만 둔다. */
    val core: MoonletCore by lazy {
        MoonletCore(
            PlatformServices(
                apiBaseUrl = BuildConfig.API_BASE_URL,
                googleSignIn = BuildConfig.GOOGLE_SERVER_CLIENT_ID.takeIf { it.isNotBlank() }?.let { clientId ->
                    CredentialManagerGoogleSignIn(clientId) { currentActivity.get() }
                },
            ),
        )
    }
}
