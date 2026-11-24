package com.stellaforge.moonlet.core.auth

import com.stellaforge.moonlet.core.model.LoginResponse
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.ServerConfig
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.cancellation.CancellationException

sealed interface SessionState {
    data object Restoring : SessionState

    data class SignedOut(
        val serverConfig: ServerConfig? = null,
        val googleAvailable: Boolean = false,
        val error: String? = null,
    ) : SessionState

    data class SignedIn(val me: Me) : SessionState
}

/**
 * 지금 로그인의 세대(#579). 로그인·로그아웃·만료마다 [epoch]가 바뀐다. [userId]는 로그인하지 않았으면 null.
 * 사용자 범위 작업·캐시는 시작할 때 이 값을 잡아 두고, 결과를 쓰기 전에 [SessionManager.isCurrent]로 확인한다.
 */
data class AuthContext(val epoch: Long, val userId: Int?)

/** 로그인 상태의 단일 출처. UI는 [state]만 관찰한다. */
class SessionManager(
    private val api: MoonletApi,
    private val store: SessionStore,
    private val googleSignIn: GoogleSignInProvider?,
    private val scope: CoroutineScope,
) : AuthGuard {
    private val _state = MutableStateFlow<SessionState>(SessionState.Restoring)
    val state: StateFlow<SessionState> = _state.asStateFlow()

    private val _context = MutableStateFlow(AuthContext(0, null))
    val context: StateFlow<AuthContext> = _context.asStateFlow()

    /** 세대 검사와 상태 바꾸기를 한 줄로 세운다. 네트워크를 기다리는 동안에는 잡지 않는다. */
    private val lock = Mutex()
    /** 로그인·복원 시도마다, 세션이 끝날 때마다 오른다. 시도의 늦은 결과는 이 값이 그대로일 때만 반영한다. */
    private var epoch = 0L
    /** 마지막으로 받은 서버 설정 — 있으면 로그아웃 때 설정 조회를 기다리지 않고 로그인 화면으로 간다. */
    private var lastConfig: ServerConfig? = null

    init {
        // 401은 그 요청이 보낸 토큰이 지금 토큰일 때만 세션을 끝낸다 — 새 로그인 뒤 도착한 옛 요청의 401은 무시(#579).
        // 앱 범위에서 돌린다: 401을 받은 작업이 사용자 범위라 정리 중에 함께 취소돼도 정리는 끝까지 간다.
        api.onUnauthorized = { token -> scope.launch { expire(token) }.join() }
    }

    fun isCurrent(context: AuthContext): Boolean = _context.value == context

    override suspend fun <T> forCurrentUser(fetch: suspend () -> T, apply: (T) -> Unit): Boolean {
        val context = _context.value
        if (context.userId == null) return false
        val value = fetch()
        return lock.withLock { isCurrent(context).also { if (it) apply(value) } }
    }

    /** 앱 시작 시 저장된 토큰으로 세션을 복원한다. */
    suspend fun restore() {
        val attempt = newAttempt()
        if (store.readToken() == null) return signedOut(attempt)
        try {
            val me = api.me()
            lock.withLock { if (attempt == epoch) signedIn(attempt, me) }
        } catch (e: ApiException) {
            // 401이면 이미 expire가 세대를 올려 여기서는 반영되지 않는다
            signedOut(attempt, error = e.message)
        }
    }

    suspend fun signInWithGoogle() {
        val provider = googleSignIn ?: return signedOut(newAttempt(), error = "이 기기에서는 Google 로그인이 설정되지 않았습니다")
        when (val result = provider.requestIdToken()) {
            is GoogleSignInResult.Success -> login { api.loginWithGoogle(result.idToken) }
            GoogleSignInResult.Cancelled -> Unit
            is GoogleSignInResult.Failure -> signedOut(newAttempt(), error = result.message)
        }
    }

    suspend fun signInDev(email: String) = login { api.loginDev(email.trim()) }

    /** 권한이 바뀌었을 수 있을 때(관리자 작업 후 등) 메뉴·권한을 다시 받는다. */
    suspend fun refresh() {
        val context = _context.value
        if (context.userId == null) return
        val me = try { api.me() } catch (e: CancellationException) { throw e } catch (e: Exception) { return }
        lock.withLock { if (isCurrent(context) && _state.value is SessionState.SignedIn) _state.value = SessionState.SignedIn(me) }
    }

    /** 로그아웃 직전(토큰이 아직 유효할 때) 실행할 네트워크 정리. 기기 등록 해제 등. 명시적 로그아웃에서만 부른다. */
    var beforeSignOut: suspend () -> Unit = {}

    /** 로그인될 때마다(복원 포함) 세대 잠금 안에서 부른다. 오래 걸리는 일은 띄우기만 한다. */
    var onSessionStarted: () -> Unit = {}

    /** 세션이 끝날 때마다(로그아웃·만료·계정 비활성화) 실행할 로컬 정리. 세대 잠금 안에서 부르므로 세션을 다시 부르지 않는다. */
    var onSessionEnded: suspend () -> Unit = {}

    /** 부른 화면이 사라져도 끝까지 간다(앱 범위). */
    suspend fun signOut() {
        scope.async {
            cleanupNetwork()
            end(error = null, onlyToken = null)
        }.await()
    }

    /**
     * 서버에서 내 모든 기기를 끊고([revoke]) 이 기기도 로그아웃한다(#822). [revoke]가 실패하면 로그인 그대로 두고 예외를 넘긴다.
     * 기기 등록 해제를 먼저 한다 — 끊긴 뒤에는 그 요청이 401이 되어 '세션 만료' 안내가 뜬다.
     * 끊긴 웹소켓(4401)이 먼저 '세션 만료'로 끝냈어도 마지막 [end]가 안내 없이 로그인 화면으로 덮는다.
     */
    suspend fun signOutEverywhere(revoke: suspend () -> Unit) {
        scope.async { cleanupNetwork() }.await()
        revoke()
        scope.async { end(error = null, onlyToken = null) }.await()
    }

    /** 로그아웃 직전 네트워크 정리. 실패하거나 멈춰도 넘어간다 — 로컬 정리는 부르는 쪽이 한다. */
    private suspend fun cleanupNetwork() {
        if (_context.value.userId == null) return
        try {
            withTimeoutOrNull(NETWORK_CLEANUP_MS) { beforeSignOut() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // 무시
        }
    }

    private suspend fun expire(token: String) {
        end(error = "세션이 만료되었습니다. 다시 로그인해 주세요.", onlyToken = token)
    }

    /** 모든 세션 끝이 지나는 길. [onlyToken]이 있으면 저장된 토큰이 그것일 때만 끝낸다. */
    private suspend fun end(error: String?, onlyToken: String?) {
        val attempt = lock.withLock {
            if (onlyToken != null && store.readToken() != onlyToken) return
            val wasSignedIn = _state.value is SessionState.SignedIn
            store.writeToken(null)
            epoch++
            _context.value = AuthContext(epoch, null)
            try {
                onSessionEnded()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // 정리 하나가 실패해도 로그인 화면으로는 간다
            }
            // 복원 중 만료된 토큰은 오류 없이 로그인 화면으로(전과 같음)
            if (!wasSignedIn && onlyToken != null) Pair(epoch, null) else Pair(epoch, error)
        }
        signedOut(attempt.first, attempt.second)
    }

    private suspend fun login(request: suspend () -> LoginResponse) {
        val attempt = newAttempt()
        try {
            val response = request()
            lock.withLock {
                if (attempt != epoch) return
                store.writeToken(response.accessToken)
                signedIn(attempt, response.me)
            }
        } catch (e: ApiException) {
            signedOut(attempt, error = e.message)
        }
    }

    private suspend fun newAttempt(): Long = lock.withLock { ++epoch }

    /** 잠금 안에서 부른다. */
    private fun signedIn(attempt: Long, me: Me) {
        _context.value = AuthContext(attempt, me.user.id)
        _state.value = SessionState.SignedIn(me)
        onSessionStarted()
        // 다음 로그아웃이 설정 조회를 기다리지 않게 미리 받아 둔다
        if (lastConfig == null) scope.launch { fetchConfig()?.let { config -> lock.withLock { lastConfig = config } } }
    }

    /**
     * 로그인 화면으로. 받아 둔 서버 설정이 있으면 바로 바꾸고 설정은 뒤에서 새로 받는다 —
     * 없으면 설정을 받은 뒤 바꾼다('다시 연결' 버튼이 잠깐 비치지 않게). 어느 쪽이든 그 사이 세대가 바뀌면 반영하지 않는다.
     */
    private suspend fun signedOut(attempt: Long, error: String? = null) {
        val shown = lock.withLock {
            val known = lastConfig
            if (known != null && attempt == epoch) _state.value = signedOutState(known, error)
            known != null
        }
        if (shown) scope.launch { updateConfig(attempt, error) } else updateConfig(attempt, error)
    }

    private suspend fun updateConfig(attempt: Long, error: String?) {
        val config = fetchConfig()
        lock.withLock {
            if (attempt != epoch) return
            if (config != null) lastConfig = config
            _state.value = signedOutState(config, error)
        }
    }

    private fun signedOutState(config: ServerConfig?, error: String?) = SessionState.SignedOut(
        serverConfig = config,
        googleAvailable = googleSignIn != null && config?.googleAuth == true,
        error = error ?: if (config == null) "서버에 연결할 수 없습니다" else null,
    )

    private suspend fun fetchConfig(): ServerConfig? =
        try { api.serverConfig() } catch (e: CancellationException) { throw e } catch (e: Exception) { null }

    private companion object {
        /** 기기 등록 해제 등 로그아웃 전 네트워크 정리를 기다리는 한도. */
        const val NETWORK_CLEANUP_MS = 5_000L
    }
}
