package com.stellaforge.moonlet.core

import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import com.stellaforge.moonlet.core.auth.SessionManager
import com.stellaforge.moonlet.core.auth.SessionStore
import com.stellaforge.moonlet.core.auth.SettingsSessionStore
import com.stellaforge.moonlet.core.data.AdminRepository
import com.stellaforge.moonlet.core.data.FeatureRepository
import com.stellaforge.moonlet.core.network.MoonletApi

/**
 * 플랫폼 앱이 진입점에서 채워 넘기는 의존성.
 * 공통 코드는 이것만 보고 플랫폼 차이를 모른다.
 */
class PlatformServices(
    val apiBaseUrl: String,
    val googleSignIn: GoogleSignInProvider? = null,
    val sessionStore: SessionStore = SettingsSessionStore(),
)

/** 공통 계층의 컴포지션 루트. 앱 하나당 하나만 만든다. */
class MoonletCore(platform: PlatformServices) {
    val api = MoonletApi(platform.apiBaseUrl, tokenProvider = platform.sessionStore::readToken)
    val session = SessionManager(api, platform.sessionStore, platform.googleSignIn)
    val admin = AdminRepository(api)
    val features = FeatureRepository(api)
}
