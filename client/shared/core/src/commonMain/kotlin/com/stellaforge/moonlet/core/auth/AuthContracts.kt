package com.stellaforge.moonlet.core.auth

import com.russhwolf.settings.Settings

/**
 * 플랫폼별 Google 로그인. 각 앱 모듈이 자기 플랫폼 방식으로 구현해 주입한다.
 * - Android: Credential Manager
 * - iOS: GoogleSignIn SDK (Swift에서 구현해 넘김)
 * - Desktop: 시스템 브라우저 + loopback OAuth(PKCE)
 * - Web: Google Identity Services
 * 어떤 방식이든 서버에는 Google ID 토큰만 전달한다.
 */
fun interface GoogleSignInProvider {
    suspend fun requestIdToken(): GoogleSignInResult
}

sealed interface GoogleSignInResult {
    data class Success(val idToken: String) : GoogleSignInResult
    data object Cancelled : GoogleSignInResult
    data class Failure(val message: String) : GoogleSignInResult
}

/** 세션 토큰 저장소. 보안 저장소(Keychain 등)로 바꾸고 싶으면 이 인터페이스만 구현하면 된다. */
interface SessionStore {
    fun readToken(): String?
    fun writeToken(token: String?)
}

/** 플랫폼 기본 key-value 저장소(SharedPreferences, NSUserDefaults, Java Preferences, localStorage). */
class SettingsSessionStore(private val settings: Settings = Settings()) : SessionStore {
    override fun readToken(): String? = settings.getStringOrNull(KEY)

    override fun writeToken(token: String?) {
        if (token == null) settings.remove(KEY) else settings.putString(KEY, token)
    }

    private companion object {
        const val KEY = "moonlet.session_token"
    }
}
