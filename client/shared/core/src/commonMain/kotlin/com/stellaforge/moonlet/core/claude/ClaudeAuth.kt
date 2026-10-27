package com.stellaforge.moonlet.core.claude

import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** 서버(맥)에서 띄워 둔 `claude auth login`. 코드 교환 값은 그 프로세스에만 있어 URL은 이 로그인에서만 유효하다. */
@Serializable
data class ClaudePendingLogin(
    val url: String,
    @SerialName("started_at") val startedAt: String,
    @SerialName("expires_at") val expiresAt: String,
)

/** 맥에 깔린 Claude Code CLI의 로그인 상태(`claude auth status`). */
@Serializable
data class ClaudeAuthStatus(
    @SerialName("logged_in") val loggedIn: Boolean,
    val email: String? = null,
    @SerialName("auth_method") val authMethod: String? = null,
    val subscription: String? = null,
    val error: String? = null,
    val pending: ClaudePendingLogin? = null,
)

@Serializable
data class ClaudeLoginResult(
    val ok: Boolean,
    val message: String,
    val status: ClaudeAuthStatus,
)

@Serializable
internal data class ClaudeCodeRequest(val code: String)

class ClaudeAuthRepository(private val api: MoonletApi) {
    suspend fun status(): ClaudeAuthStatus = api.claudeStatus()

    suspend fun startLogin(): ClaudePendingLogin = api.startClaudeLogin()

    suspend fun submitCode(code: String): ClaudeLoginResult = api.submitClaudeCode(ClaudeCodeRequest(code.trim()))

    suspend fun cancelLogin() = api.cancelClaudeLogin()
}
