package com.stellaforge.moonlet.core.network

import com.stellaforge.moonlet.core.claude.ClaudeAuthStatus
import com.stellaforge.moonlet.core.claude.ClaudeCodeRequest
import com.stellaforge.moonlet.core.claude.ClaudeLoginResult
import com.stellaforge.moonlet.core.claude.ClaudePendingLogin
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinNew
import com.stellaforge.moonlet.core.griffin.GriffinPage
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.RepoGit
import com.stellaforge.moonlet.core.griffin.StartRequest
import com.stellaforge.moonlet.core.griffin.Started
import com.stellaforge.moonlet.core.griffin.SwitchRequest
import com.stellaforge.moonlet.core.griffin.Toasted
import com.stellaforge.moonlet.core.griffin.AddedRepo
import com.stellaforge.moonlet.core.griffin.RepoRequest
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpRequest
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.PageFormRequest
import com.stellaforge.moonlet.core.messaging.AckRequest
import com.stellaforge.moonlet.core.messaging.DeviceRegisterRequest
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.NoticeState
import com.stellaforge.moonlet.core.model.DevLoginRequest
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.model.GoogleLoginRequest
import com.stellaforge.moonlet.core.model.InviteRequest
import com.stellaforge.moonlet.core.model.LoginResponse
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.MemberUpdateRequest
import com.stellaforge.moonlet.core.model.MenuBadges
import com.stellaforge.moonlet.core.model.Permission
import com.stellaforge.moonlet.core.model.Role
import com.stellaforge.moonlet.core.model.RoleCreateRequest
import com.stellaforge.moonlet.core.model.RoleUpdateRequest
import com.stellaforge.moonlet.core.model.ServerConfig
import com.stellaforge.moonlet.core.ui.UI_RENDERER_VERSION
import com.stellaforge.moonlet.core.ui.UiActionRequest
import com.stellaforge.moonlet.core.ui.UiActionResult
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.core.ui.UiScreenRequest
import com.stellaforge.moonlet.core.usage.UsageBatch
import com.stellaforge.moonlet.core.usage.UsageEvent
import com.stellaforge.moonlet.core.vpn.VpnPeerRequest
import com.stellaforge.moonlet.core.vpn.VpnProfile
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.client.plugins.timeout
import io.ktor.client.request.HttpRequestBuilder
import io.ktor.client.request.bearerAuth
import io.ktor.client.request.header
import io.ktor.client.request.request
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.client.statement.bodyAsText
import io.ktor.http.ContentType
import io.ktor.http.HttpMethod
import io.ktor.http.contentType
import io.ktor.http.encodeURLParameter
import io.ktor.http.isSuccess
import io.ktor.serialization.kotlinx.json.json
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.delay
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject

private const val UI_VERSION_HEADER = "X-Moonlet-UI"
private const val CLIENT_HEADER = "X-Moonlet-Client"
private const val RELEASE_HEADER = "X-Moonlet-Release"
/** POST지만 읽기만 하는 요청 — LAN에서 실패하면 공개 주소로 한 번 다시 보내도 된다. */
private val READ_ONLY_POSTS = setOf("api/ui/screen")
/** 서버 재시작 중 Cloudflare Tunnel이 돌려주는 일시적 오류 — 읽기 요청만 잠깐 뒤 한 번 다시 보낸다(#499). */
private val TRANSIENT_STATUSES = setOf(502, 503)
private const val TRANSIENT_RETRY_DELAY_MS = 1_500L

internal val MoonletJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
}

/** 서버가 4xx/5xx로 응답했거나 연결에 실패한 경우. [message]는 서버의 detail을 그대로 쓴다. */
class ApiException(val status: Int, override val message: String) : Exception(message) {
    val isUnauthorized: Boolean get() = status == 401
}

/**
 * Moonlet 서버 REST API. 인증 토큰은 [tokenProvider]에서 매 요청마다 읽는다.
 * [clientInfo]("<platform>/<versionCode>/<deviceId>")는 모든 요청에 실어, 서버 이용 기록이 기기·버전별로 오류를 가리게 한다.
 * [releaseKey](이 앱이 따라가는 릴리스 플랫폼 — android|desktop(macOS)|windows)도 함께 실어, 서버 '배포 상태' 화면이
 * 데스크톱 앱을 Mac·Windows 최신과 맞게 비교한다(LEADER-533). 기기 플랫폼은 둘 다 desktop이라 clientInfo만으로는 못 가린다.
 * 주소는 요청마다 [route]에서 고른다(집 Wi-Fi면 LAN, 아니면 공개 주소 — 설계 AR-36).
 */
class MoonletApi(
    private val route: ServerRoute,
    private val tokenProvider: () -> String?,
    httpClient: HttpClient = HttpClient(),
    private val clientInfo: String? = null,
    private val releaseKey: String? = null,
) {
    constructor(baseUrl: String, tokenProvider: () -> String?, httpClient: HttpClient = HttpClient(), clientInfo: String? = null) :
        this(ServerRoute(baseUrl), tokenProvider, httpClient, clientInfo)

    /** 토큰을 보낸 요청이 401을 받으면 그 요청이 보낸 토큰으로 호출된다(세션 만료·계정 비활성화). 받는 쪽이 지금 토큰인지 가린다(#579). */
    var onUnauthorized: suspend (token: String) -> Unit = {}

    private val client = httpClient.config {
        expectSuccess = false
        install(ContentNegotiation) { json(MoonletJson) }
        install(HttpTimeout)
    }

    // ---- 인증 ----
    suspend fun serverConfig(): ServerConfig = call(HttpMethod.Get, "api/config", auth = false)

    // 로그인 응답·/me의 메뉴 목록은 렌더러 버전에 따라 다르다(28부터 'Claude'는 'AI 사용량' 안 화면 — UP-262). 그래서 SDUI와 같은 헤더를 싣는다.
    internal suspend fun loginWithGoogle(idToken: String): LoginResponse =
        call(HttpMethod.Post, "api/auth/google", auth = false) {
            header(UI_VERSION_HEADER, UI_RENDERER_VERSION)
            setBody(GoogleLoginRequest(idToken))
        }

    internal suspend fun loginDev(email: String): LoginResponse =
        call(HttpMethod.Post, "api/auth/dev", auth = false) {
            header(UI_VERSION_HEADER, UI_RENDERER_VERSION)
            setBody(DevLoginRequest(email))
        }

    suspend fun me(): Me = call(HttpMethod.Get, "api/me") { header(UI_VERSION_HEADER, UI_RENDERER_VERSION) }

    // ---- 서버 정의 화면(SDUI) ----
    internal suspend fun uiScreen(request: UiScreenRequest): UiScreen =
        call(HttpMethod.Post, "api/ui/screen") {
            header(UI_VERSION_HEADER, UI_RENDERER_VERSION)
            setBody(request)
        }

    internal suspend fun uiAction(request: UiActionRequest): UiActionResult =
        call(HttpMethod.Post, "api/ui/action") {
            header(UI_VERSION_HEADER, UI_RENDERER_VERSION)
            setBody(request)
        }

    suspend fun menuBadges(): MenuBadges = call(HttpMethod.Get, "api/ui/badges")

    // ---- 그리핀 대화 데이터(네이티브 화면, LEADER-704) ----
    // have: 가진 줄의 지문(16진수 12자라 주소에 그대로 넣는다, LEADER-880)
    internal suspend fun griffinSession(sid: Int, pages: Int, since: Int? = null, have: List<String> = emptyList()): GriffinView =
        call(HttpMethod.Get, "api/cc/sessions/$sid?pages=$pages" + (since?.let { "&since=$it" } ?: "") +
            (if (since != null && have.isNotEmpty()) "&have=" + have.joinToString(",") else ""))

    internal suspend fun griffinOp(sid: Int, name: String, request: OpRequest): OpResult =
        call(HttpMethod.Post, "api/cc/sessions/$sid/op/$name") { setBody(request) }

    /** 알파 목록(LEADER-724 4): 비면 레포 목록, r·b면 세션 목록, q는 대화 내용 찾기. */
    internal suspend fun griffinList(params: Map<String, String>): GriffinList =
        call(HttpMethod.Get, "api/cc/list" + params.entries.joinToString("&", prefix = if (params.isEmpty()) "" else "?") {
            "${it.key}=${it.value.encodeURLParameter()}"
        })

    /** 알파 새 세션 화면(DV-804): r·b·m·p·tf·title. */
    internal suspend fun griffinNew(params: Map<String, String>): GriffinNew =
        call(HttpMethod.Get, "api/cc/new" + params.entries.joinToString("&", prefix = if (params.isEmpty()) "" else "?") {
            "${it.key}=${it.value.encodeURLParameter()}"
        })

    // ---- 그리핀 도메인 데이터·전용 동작(DV-924) ----
    internal suspend fun griffinState(): GriffinState = call(HttpMethod.Get, "api/cc/state")

    internal suspend fun griffinRepoGit(rid: String): RepoGit = call(HttpMethod.Get, "api/cc/repos/${rid.encodeURLParameter()}/git")

    internal suspend fun griffinSwitch(rid: String, request: SwitchRequest): Toasted =
        call(HttpMethod.Post, "api/cc/repos/${rid.encodeURLParameter()}/switch") { setBody(request) }

    internal suspend fun griffinStart(request: StartRequest): Started = call(HttpMethod.Post, "api/cc/sessions") { setBody(request) }

    // ---- 그리핀 레포 추가·빼기(DV-957) ----
    internal suspend fun griffinAddRepo(request: RepoRequest): AddedRepo = call(HttpMethod.Post, "api/cc/repos") { setBody(request) }

    internal suspend fun griffinDeleteRepo(rid: Int): Unit = call(HttpMethod.Delete, "api/cc/repos/$rid")

    /** 알파 작은 화면(DV-804): route + 그 화면 params. */
    internal suspend fun griffinPage(query: Map<String, String>): GriffinPage =
        call(HttpMethod.Get, "api/cc/page" + query.entries.joinToString("&", prefix = "?") {
            "${it.key}=${it.value.encodeURLParameter()}"
        })

    /** 알파 작은 화면을 지금 칸 값으로 다시(DV-804 — 예약 폼의 칩). */
    internal suspend fun griffinPageForm(request: PageFormRequest): GriffinPage =
        call(HttpMethod.Post, "api/cc/page") { setBody(request) }

    // ---- 관리자: 구성원 ----
    suspend fun members(): List<Member> = call(HttpMethod.Get, "api/admin/members")

    suspend fun invite(email: String, roleKey: String): Member =
        call(HttpMethod.Post, "api/admin/members") { setBody(InviteRequest(email, roleKey)) }

    internal suspend fun updateMember(id: Int, request: MemberUpdateRequest): Member =
        call(HttpMethod.Patch, "api/admin/members/$id") { setBody(request) }

    suspend fun removeMember(id: Int): Unit = call(HttpMethod.Delete, "api/admin/members/$id")

    // ---- 관리자: 역할 ----
    suspend fun permissions(): List<Permission> = call(HttpMethod.Get, "api/admin/permissions")

    suspend fun roles(): List<Role> = call(HttpMethod.Get, "api/admin/roles")

    internal suspend fun createRole(request: RoleCreateRequest): Role =
        call(HttpMethod.Post, "api/admin/roles") { setBody(request) }

    internal suspend fun updateRole(key: String, request: RoleUpdateRequest): Role =
        call(HttpMethod.Patch, "api/admin/roles/$key") { setBody(request) }

    suspend fun deleteRole(key: String): Unit = call(HttpMethod.Delete, "api/admin/roles/$key")

    // ---- 기기 · 메시지 ----
    internal suspend fun registerDevice(request: DeviceRegisterRequest): Unit =
        call(HttpMethod.Put, "api/devices") { setBody(request) }

    internal suspend fun unregisterDevice(deviceId: String): Unit = call(HttpMethod.Delete, "api/devices/$deviceId")

    suspend fun messages(): List<InboxMessage> = call(HttpMethod.Get, "api/messages")

    internal suspend fun ackMessages(request: AckRequest): Unit =
        call(HttpMethod.Post, "api/messages/ack") { setBody(request) }

    /** 기기 알림 상태(지운 표지 포함, issue #589). */
    internal suspend fun notices(): List<NoticeState> = call(HttpMethod.Get, "api/notices")

    // ---- 앱 업데이트 ----
    suspend fun latestRelease(platform: String): AppRelease = call(HttpMethod.Get, "api/app/$platform/latest")

    // ---- VPN ----
    internal suspend fun registerVpnPeer(request: VpnPeerRequest): VpnProfile =
        call(HttpMethod.Put, "api/vpn/peer") { setBody(request) }

    // ---- 관리자: Claude Code 로그인 ----
    suspend fun claudeStatus(): ClaudeAuthStatus = call(HttpMethod.Get, "api/claude/status")

    suspend fun startClaudeLogin(): ClaudePendingLogin = call(HttpMethod.Post, "api/claude/login")

    internal suspend fun submitClaudeCode(request: ClaudeCodeRequest): ClaudeLoginResult =
        call(HttpMethod.Post, "api/claude/login/code") { setBody(request) }

    suspend fun cancelClaudeLogin(): Unit = call(HttpMethod.Delete, "api/claude/login")

    // ---- 이용 기록 ----
    internal suspend fun usageEvents(events: List<UsageEvent>): Unit =
        call(HttpMethod.Post, "api/usage/events") { setBody(UsageBatch(events)) }

    private suspend inline fun <reified T> call(
        method: HttpMethod,
        path: String,
        auth: Boolean = true,
        crossinline block: HttpRequestBuilder.() -> Unit = {},
    ): T {
        val token = if (auth) tokenProvider() else null
        val response = try {
            send(method, path, token) { block() }.let { first ->
                if (first.status.value !in TRANSIENT_STATUSES || !isReadOnly(method, path)) return@let first
                delay(TRANSIENT_RETRY_DELAY_MS)
                send(method, path, token) { block() }
            }
        } catch (e: CancellationException) {
            // 화면을 떠나 취소된 요청은 오류가 아니다 — 감싸면 '네트워크 오류'로 기록되고 코루틴도 멈추지 않는다(#214).
            throw e
        } catch (e: Exception) {
            throw ApiException(0, "서버에 연결할 수 없습니다 (${e.message})")
        }
        if (!response.status.isSuccess()) {
            if (response.status.value == 401 && token != null) onUnauthorized(token)
            throw ApiException(response.status.value, response.errorDetail())
        }
        return if (T::class == Unit::class) Unit as T else response.body()
    }

    /**
     * LAN 주소에서 연결 오류가 나면 공개 주소로 내려온다. 읽기만 하는 요청만 공개 주소로 한 번 다시 보낸다 —
     * 나머지는 서버가 이미 처리했을 수 있어 두 번 실행되지 않게 오류 그대로 둔다(AR-36 5-2).
     */
    private suspend fun send(method: HttpMethod, path: String, token: String?, block: HttpRequestBuilder.() -> Unit): HttpResponse {
        val base = route.current
        return try {
            request(base, method, path, token, block)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (!route.isLan(base)) throw e
            route.fallback(base)
            if (!isReadOnly(method, path)) throw e
            request(route.publicUrl, method, path, token, block)
        }
    }

    private fun isReadOnly(method: HttpMethod, path: String) = method == HttpMethod.Get || path in READ_ONLY_POSTS

    private suspend fun request(
        base: String,
        method: HttpMethod,
        path: String,
        token: String?,
        block: HttpRequestBuilder.() -> Unit,
    ): HttpResponse = client.request(base.trimEnd('/') + "/" + path) {
        this.method = method
        contentType(ContentType.Application.Json)
        if (route.isLan(base)) timeout { connectTimeoutMillis = ServerRoute.LAN_CONNECT_TIMEOUT_MS }
        token?.let { bearerAuth(it) }
        clientInfo?.let { header(CLIENT_HEADER, it) }
        releaseKey?.let { header(RELEASE_HEADER, it) }
        block()
    }

    private suspend fun HttpResponse.errorDetail(): String {
        val text = runCatching { bodyAsText() }.getOrDefault("")
        val detail = runCatching { MoonletJson.parseToJsonElement(text).jsonObject["detail"] }.getOrNull()
        return (detail as? JsonPrimitive)?.content ?: "요청 실패 (${status.value})"
    }
}
