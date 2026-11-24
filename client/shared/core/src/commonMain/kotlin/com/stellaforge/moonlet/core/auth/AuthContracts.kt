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

/**
 * 사용자 범위 결과를 쓰는 곳(받은편지함·뱃지·캐시)이 지키는 계약(#579): 시작할 때의 로그인으로 [fetch]하고,
 * 그 로그인이 아직 그대로일 때만 [apply]한다. 검사와 쓰기는 로그인 상태가 바뀌는 것과 같은 잠금 안에서 한다 —
 * 그래서 로그아웃 정리가 끝난 뒤 옛 사용자 결과가 늦게 쓰이지 않는다. 로그인하지 않았으면 [fetch]도 하지 않는다.
 * @return 썼으면 true
 */
interface AuthGuard {
    suspend fun <T> forCurrentUser(fetch: suspend () -> T, apply: (T) -> Unit): Boolean

    /** 검사 없이 바로 쓴다(시험·로그인과 무관한 곳). */
    object None : AuthGuard {
        override suspend fun <T> forCurrentUser(fetch: suspend () -> T, apply: (T) -> Unit): Boolean {
            apply(fetch())
            return true
        }
    }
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

/**
 * 플랫폼 보안 저장소(Android Keystore·iOS Keychain·OS 자격 증명 저장소)에 토큰을 두고, 안 되면 [legacy]로 돌아간다(#828).
 * - [secure]는 못 읽거나 못 쓰면 예외를 던진다. 그때만 [legacy](옛 기본 저장소)를 쓴다.
 * - 옛 자리([legacy])에 토큰이 있으면 처음 만들 때 [secure]로 옮기고 옛 자리에서 지운다 — 업데이트해도 다시 로그인하지 않는다.
 * - 요청마다 읽히므로([MoonletApi] tokenProvider) 값은 메모리에 두고, 보안 저장소는 만들 때 한 번만 읽는다.
 *   만들 때 읽어 두어야 여러 스레드가 동시에 처음 읽다 옮기기가 엇갈리지 않는다.
 */
class SecureSessionStore(
    private val secure: SessionStore,
    private val legacy: SessionStore = SettingsSessionStore(),
) : SessionStore {
    @kotlin.concurrent.Volatile
    private var token: String? = load()

    private fun load(): String? {
        val stored = runCatching { secure.readToken() }.getOrNull()
        if (stored != null) return stored
        val old = legacy.readToken() ?: return null
        if (runCatching { secure.writeToken(old) }.isSuccess) legacy.writeToken(null)
        return old
    }

    override fun readToken(): String? = token

    override fun writeToken(token: String?) {
        this.token = token
        if (token == null) {
            runCatching { secure.writeToken(null) }
            legacy.writeToken(null)
        } else if (runCatching { secure.writeToken(token) }.isSuccess) {
            legacy.writeToken(null)
        } else {
            // 보안 저장소에 옛 토큰이 남아 있으면 다음 실행에 그쪽을 먼저 읽으니 지운다
            runCatching { secure.writeToken(null) }
            legacy.writeToken(token)
        }
    }
}
