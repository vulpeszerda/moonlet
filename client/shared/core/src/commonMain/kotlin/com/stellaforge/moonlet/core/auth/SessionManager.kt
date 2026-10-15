package com.stellaforge.moonlet.core.auth

import com.stellaforge.moonlet.core.model.LoginResponse
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.ServerConfig
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

sealed interface SessionState {
    data object Restoring : SessionState

    data class SignedOut(
        val serverConfig: ServerConfig? = null,
        val googleAvailable: Boolean = false,
        val error: String? = null,
    ) : SessionState

    data class SignedIn(val me: Me) : SessionState
}

/** 로그인 상태의 단일 출처. UI는 [state]만 관찰한다. */
class SessionManager(
    private val api: MoonletApi,
    private val store: SessionStore,
    private val googleSignIn: GoogleSignInProvider?,
    private val scope: CoroutineScope,
) {
    private val _state = MutableStateFlow<SessionState>(SessionState.Restoring)
    val state: StateFlow<SessionState> = _state.asStateFlow()

    init {
        // 어느 요청에서든 401이 나면 토큰을 버리고 로그인 화면으로 보낸다.
        api.onUnauthorized = {
            store.writeToken(null)
            scope.launch { signedOut(error = "세션이 만료되었습니다. 다시 로그인해 주세요.") }
        }
    }

    /** 앱 시작 시 저장된 토큰으로 세션을 복원한다. */
    suspend fun restore() {
        if (store.readToken() == null) return signedOut()
        try {
            _state.value = SessionState.SignedIn(api.me())
        } catch (e: ApiException) {
            if (e.isUnauthorized) store.writeToken(null)
            signedOut(error = if (e.isUnauthorized) null else e.message)
        }
    }

    suspend fun signInWithGoogle() {
        val provider = googleSignIn ?: return signedOut(error = "이 기기에서는 Google 로그인이 설정되지 않았습니다")
        when (val result = provider.requestIdToken()) {
            is GoogleSignInResult.Success -> login { api.loginWithGoogle(result.idToken) }
            GoogleSignInResult.Cancelled -> Unit
            is GoogleSignInResult.Failure -> signedOut(error = result.message)
        }
    }

    suspend fun signInDev(email: String) = login { api.loginDev(email.trim()) }

    /** 권한이 바뀌었을 수 있을 때(관리자 작업 후 등) 메뉴·권한을 다시 받는다. */
    suspend fun refresh() {
        if (_state.value !is SessionState.SignedIn) return
        runCatching { api.me() }.onSuccess { _state.value = SessionState.SignedIn(it) }
    }

    /** 로그아웃 직전(토큰이 아직 유효할 때) 실행할 정리 작업. 기기 등록 해제 등. */
    var beforeSignOut: suspend () -> Unit = {}

    suspend fun signOut() {
        runCatching { beforeSignOut() }
        store.writeToken(null)
        signedOut()
    }

    private suspend fun login(request: suspend () -> LoginResponse) {
        try {
            val response = request()
            store.writeToken(response.accessToken)
            _state.value = SessionState.SignedIn(response.me)
        } catch (e: ApiException) {
            signedOut(error = e.message)
        }
    }

    private suspend fun signedOut(error: String? = null) {
        val config = runCatching { api.serverConfig() }.getOrNull()
        _state.value = SessionState.SignedOut(
            serverConfig = config,
            googleAvailable = googleSignIn != null && config?.googleAuth == true,
            error = error ?: if (config == null) "서버에 연결할 수 없습니다" else null,
        )
    }
}
