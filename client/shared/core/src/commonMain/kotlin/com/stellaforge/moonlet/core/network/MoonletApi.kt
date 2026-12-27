package com.stellaforge.moonlet.core.network

import com.stellaforge.moonlet.core.claude.ClaudeAuthStatus
import com.stellaforge.moonlet.core.claude.ClaudeCodeRequest
import com.stellaforge.moonlet.core.claude.ClaudeLoginResult
import com.stellaforge.moonlet.core.claude.ClaudePendingLogin
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.chat.Started
import com.stellaforge.moonlet.core.chat.SwitchRequest
import com.stellaforge.moonlet.core.chat.Toasted
import com.stellaforge.moonlet.core.chat.AddedRepo
import com.stellaforge.moonlet.core.chat.RepoRequest
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpRequest
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.PageFormRequest
import com.stellaforge.moonlet.core.chat.SessionHome
import com.stellaforge.moonlet.core.messaging.AckRequest
import com.stellaforge.moonlet.core.messaging.DeviceRegisterRequest
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.NoticeState
import com.stellaforge.moonlet.core.model.DevLoginRequest
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.ReleaseNotes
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
import com.stellaforge.moonlet.core.files.CopyBody
import com.stellaforge.moonlet.core.files.FavoriteBody
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FilesHome
import com.stellaforge.moonlet.core.files.RecentBody
import com.stellaforge.moonlet.core.files.FileList
import com.stellaforge.moonlet.core.files.FilePages
import com.stellaforge.moonlet.core.files.FileSearch
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.FileText
import com.stellaforge.moonlet.core.files.FinishBody
import com.stellaforge.moonlet.core.files.FinishError
import com.stellaforge.moonlet.core.files.PathBody
import com.stellaforge.moonlet.core.files.Received
import com.stellaforge.moonlet.core.files.RenameBody
import com.stellaforge.moonlet.core.files.TargetNameBody
import com.stellaforge.moonlet.core.files.TrashBody
import com.stellaforge.moonlet.core.files.TrashResult
import com.stellaforge.moonlet.core.files.UploadBody
import com.stellaforge.moonlet.core.files.Xfer
import com.stellaforge.moonlet.core.files.XferBox
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.HttpTimeoutConfig
import io.ktor.client.request.prepareRequest
import io.ktor.client.statement.bodyAsChannel
import io.ktor.http.content.ByteArrayContent
import io.ktor.utils.io.readAvailable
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
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject

private const val UI_VERSION_HEADER = "X-Moonlet-UI"
private const val CLIENT_HEADER = "X-Moonlet-Client"
private const val RELEASE_HEADER = "X-Moonlet-Release"
/** 파일 탐색기: 기기가 부르는 전송 길에 싣는 xfer 토큰(서버가 rc 프레임으로만 준다, AR-51 4-5). */
private const val XFER_HEADER = "X-Moonlet-Xfer"
/** POST지만 읽기만 하는 요청 — LAN에서 실패하면 공개 주소로 한 번 다시 보내도 된다. */
private val READ_ONLY_POSTS = setOf("api/ui/screen")
/** 서버 재시작 중 Cloudflare Tunnel이 돌려주는 일시적 오류 — 읽기 요청만 잠깐 뒤 한 번 다시 보낸다(#499). */
private val TRANSIENT_STATUSES = setOf(502, 503)
private const val TRANSIENT_RETRY_DELAY_MS = 1_500L
private const val FILES_PREFIX = "api/files/"
/**
 * 파일 대상 요청의 읽기·전체 한도. 서버는 기기 답을 fs_list·fs_preview 15초, fs_trash 30초, 나머지 10초까지 기다린다
 * (`server/moonlet_server/rc.py` FS_TIMEOUTS). 엔진 기본 읽기 한도(OkHttp 10초)로는 10~15초에 온 답을 놓친다(#1013).
 * 서버의 가장 긴 기다림보다 길게 둔다.
 */
private const val DEVICE_WAIT_MS = 40_000L

/** 받아쓰기 응답(`POST /api/cc/transcribe`). */
@kotlinx.serialization.Serializable
internal data class Transcript(val text: String = "")

internal val MoonletJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
}

/** 서버가 4xx/5xx로 응답했거나 연결에 실패한 경우. [message]는 서버의 detail을 그대로 쓴다. [code]는 응답의 error(파일 탐색기 등, 없으면 null). */
class ApiException(val status: Int, override val message: String, val code: String? = null) : Exception(message) {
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

    // 로그인 응답·/me의 메뉴 목록은 렌더러 버전에 따라 다르다(28부터 'Claude'는 'AI 사용량' 안 화면 — UP-262). 렌더러 헤더는 request()가 모든 요청에 싣는다.
    internal suspend fun loginWithGoogle(idToken: String): LoginResponse =
        call(HttpMethod.Post, "api/auth/google", auth = false) { setBody(GoogleLoginRequest(idToken)) }

    internal suspend fun loginDev(email: String): LoginResponse =
        call(HttpMethod.Post, "api/auth/dev", auth = false) { setBody(DevLoginRequest(email)) }

    suspend fun me(): Me = call(HttpMethod.Get, "api/me")

    // ---- 서버 정의 화면(SDUI) ----
    internal suspend fun uiScreen(request: UiScreenRequest): UiScreen =
        call(HttpMethod.Post, "api/ui/screen") { setBody(request) }

    internal suspend fun uiAction(request: UiActionRequest): UiActionResult =
        call(HttpMethod.Post, "api/ui/action") { setBody(request) }

    suspend fun menuBadges(): MenuBadges = call(HttpMethod.Get, "api/ui/badges")

    // ---- 그리핀 대화 데이터(네이티브 화면, LEADER-704) ----
    // have: 가진 줄의 지문(16진수 12자라 주소에 그대로 넣는다, LEADER-880)
    internal suspend fun griffinSession(sid: Int, pages: Int, since: Int? = null, have: List<String> = emptyList()): ChatView =
        call(HttpMethod.Get, "api/cc/sessions/$sid?pages=$pages" + (since?.let { "&since=$it" } ?: "") +
            (if (since != null && have.isNotEmpty()) "&have=" + have.joinToString(",") else ""))

    /** 대화가 사는 메뉴(DV-5907) — 앱 밖에서 온 대화 링크를 그 메뉴 탭에서 연다. */
    internal suspend fun griffinHome(sid: Int): SessionHome = call(HttpMethod.Get, "api/cc/sessions/$sid/home")

    internal suspend fun griffinOp(sid: Int, name: String, request: OpRequest): OpResult =
        call(HttpMethod.Post, "api/cc/sessions/$sid/op/$name") { setBody(request) }

    /** 알파 목록(LEADER-724 4): 비면 레포 목록, r·b면 세션 목록, q는 대화 내용 찾기. */
    internal suspend fun griffinList(params: Map<String, String>): ChatList =
        call(HttpMethod.Get, "api/cc/list" + params.entries.joinToString("&", prefix = if (params.isEmpty()) "" else "?") {
            "${it.key}=${it.value.encodeURLParameter()}"
        })

    /** 알파 새 세션 화면(DV-804): r·b·m·p·tf·title. */
    internal suspend fun griffinNew(params: Map<String, String>): ChatNew =
        call(HttpMethod.Get, "api/cc/new" + params.entries.joinToString("&", prefix = if (params.isEmpty()) "" else "?") {
            "${it.key}=${it.value.encodeURLParameter()}"
        })

    // ---- 그리핀 도메인 데이터·전용 동작(DV-924) ----
    /** [open] > 0이면 열린 세션 요약을 그만큼까지(서버 기본 200 너머, LEADER-1474). */
    internal suspend fun griffinState(open: Int = 0): GriffinState = call(HttpMethod.Get, "api/cc/state" + if (open > 0) "?open=$open" else "")

    internal suspend fun griffinRepoGit(rid: String): RepoGit = call(HttpMethod.Get, "api/cc/repos/${rid.encodeURLParameter()}/git")

    internal suspend fun griffinSwitch(rid: String, request: SwitchRequest): Toasted =
        call(HttpMethod.Post, "api/cc/repos/${rid.encodeURLParameter()}/switch") { setBody(request) }

    internal suspend fun griffinStart(request: StartRequest): Started = call(HttpMethod.Post, "api/cc/sessions") { setBody(request) }

    /**
     * 입력창 받아쓰기(LEADER-1305): 녹음 WAV(16kHz 모노 16비트)를 올리면 서버(맥미니 whisper)가 한국어 글을 준다. 말이 없으면 "".
     * 서버 재시작 뒤 첫 번째는 모델을 읽느라 20초 넘게 걸릴 수 있어 한도를 넉넉히 둔다.
     */
    suspend fun transcribe(wav: ByteArray): String =
        call<Transcript>(HttpMethod.Post, "api/cc/transcribe", json = false) {
            setBody(ByteArrayContent(wav, ContentType("audio", "wav")))
            timeout { requestTimeoutMillis = 120_000; socketTimeoutMillis = 120_000 }
        }.text

    // ---- 그리핀 레포 추가·빼기(DV-957) ----
    internal suspend fun griffinAddRepo(request: RepoRequest): AddedRepo = call(HttpMethod.Post, "api/cc/repos") { setBody(request) }

    internal suspend fun griffinDeleteRepo(rid: Int): Unit = call(HttpMethod.Delete, "api/cc/repos/$rid")

    /** 알파 작은 화면(DV-804): route + 그 화면 params. */
    internal suspend fun griffinPage(query: Map<String, String>): ChatPage =
        call(HttpMethod.Get, "api/cc/page" + query.entries.joinToString("&", prefix = "?") {
            "${it.key}=${it.value.encodeURLParameter()}"
        })

    /** 알파 작은 화면을 지금 칸 값으로 다시(DV-804 — 예약 폼의 칩). */
    internal suspend fun griffinPageForm(request: PageFormRequest): ChatPage =
        call(HttpMethod.Post, "api/cc/page") { setBody(request) }

    // ---- 관리자: 구성원 ----
    suspend fun members(): List<Member> = call(HttpMethod.Get, "api/admin/members")

    suspend fun invite(email: String, roleKey: String): Member =
        call(HttpMethod.Post, "api/admin/members") { setBody(InviteRequest(email, roleKey)) }

    internal suspend fun updateMember(id: Int, request: MemberUpdateRequest): Member =
        call(HttpMethod.Patch, "api/admin/members/$id") { setBody(request) }

    suspend fun removeMember(id: Int): Unit = call(HttpMethod.Delete, "api/admin/members/$id")

    /** 이 사람의 모든 기기 로그아웃(#822) — 성공 204. 자기 자신이면 지금 이 기기 토큰도 끊긴다. */
    suspend fun logoutAll(id: Int): Unit = call(HttpMethod.Post, "api/admin/members/$id/logout-all")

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

    /** after < versionCode <= upto인 게시 기록의 변경 내용, 최신순(업데이트 뒤 첫 실행 팝업, LEADER-1159). */
    suspend fun releaseNotes(platform: String, after: Int, upto: Int): ReleaseNotes =
        call(HttpMethod.Get, "api/app/$platform/notes?after=$after&upto=$upto")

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
        json: Boolean = true,
        crossinline block: HttpRequestBuilder.() -> Unit = {},
    ): T {
        val token = if (auth) tokenProvider() else null
        val response = try {
            send(method, path, token, json) { block() }.let { first ->
                if (first.status.value !in TRANSIENT_STATUSES || !isReadOnly(method, path)) return@let first
                delay(TRANSIENT_RETRY_DELAY_MS)
                send(method, path, token, json) { block() }
            }
        } catch (e: CancellationException) {
            // 화면을 떠나 취소된 요청은 오류가 아니다 — 감싸면 '네트워크 오류'로 기록되고 코루틴도 멈추지 않는다(#214).
            throw e
        } catch (e: Exception) {
            throw ApiException(0, "서버에 연결할 수 없습니다 (${e.message})")
        }
        if (!response.status.isSuccess()) {
            if (response.status.value == 401 && token != null) onUnauthorized(token)
            throw response.apiError()
        }
        return if (T::class == Unit::class) Unit as T else response.body()
    }

    // ---- 파일 탐색기(files, 설계 AR-51) ----
    internal suspend fun fileTargets(): List<FileTarget> = call(HttpMethod.Get, "api/files/targets")

    /** 열린 주간 정리안(LEADER-1362 3번) — 없으면 null. 옛 서버(404)도 null로 본다(부르는 쪽 [com.stellaforge.moonlet.core.files.FilesRepository.tidy]). */
    internal suspend fun fileTidy(): com.stellaforge.moonlet.core.files.TidyResponse = call(HttpMethod.Get, "api/files/tidy")

    /** 기기 별칭 바꾸기 — 빈 글이면 원래 이름으로(LEADER-1361 1번). 바뀐 대상을 돌려준다. */
    internal suspend fun fileTargetName(target: String, name: String): FileTarget =
        call(HttpMethod.Post, "api/files/targets/${target.encodeURLParameter()}/name") { setBody(TargetNameBody(name)) }

    /** 꺼진 PC 깨우기(Wake-on-LAN, LEADER-1361 2번) — 서버가 신호만 보낸다. 켜졌는지는 targets로 본다. */
    internal suspend fun fileWake(target: String): JsonObject =
        call(HttpMethod.Post, "api/files/targets/${target.encodeURLParameter()}/wake")

    /** '파일' 첫 화면 즐겨찾기·최근 연 파일(LEADER-1361 5번). 넣기·빼기도 바뀐 전체를 돌려준다. */
    internal suspend fun filesHome(): FilesHome = call(HttpMethod.Get, "api/files/home")

    internal suspend fun addFileFavorite(target: String, path: String): FilesHome =
        call(HttpMethod.Post, "api/files/favorites") { setBody(FavoriteBody(target, path)) }

    internal suspend fun removeFileFavorite(target: String, path: String): FilesHome =
        call(HttpMethod.Delete, "api/files/favorites?target=${target.encodeURLParameter()}&path=${path.encodeURLParameter()}")

    internal suspend fun addFileRecent(target: String, path: String, name: String): FilesHome =
        call(HttpMethod.Post, "api/files/recent") { setBody(RecentBody(target, path, name)) }

    internal suspend fun removeFileRecent(target: String, path: String): FilesHome =
        call(HttpMethod.Delete, "api/files/recent?target=${target.encodeURLParameter()}&path=${path.encodeURLParameter()}")

    /** 휴대폰 자동 백업 한 번의 결과를 files_log에 한 줄(LEADER-1361 8번). */
    internal suspend fun fileBackupLog(body: com.stellaforge.moonlet.core.files.BackupLogBody): JsonObject =
        call(HttpMethod.Post, "api/files/backup-log") { setBody(body) }

    internal suspend fun fileRoots(target: String): FileRoots = call(HttpMethod.Get, "${filesPath(target)}/list?path=")

    internal suspend fun fileList(target: String, path: String): FileList =
        call(HttpMethod.Get, "${filesPath(target)}/list?path=${path.encodeURLParameter()}")

    internal suspend fun fileSearch(target: String, q: String): FileSearch =
        call(HttpMethod.Get, "${filesPath(target)}/search?q=${q.encodeURLParameter()}")

    /** 기기 디스크 사용량(파일 메뉴 개선 10번) — 기기 시트를 열 때만. */
    internal suspend fun fileUsage(target: String): com.stellaforge.moonlet.core.files.FileUsage =
        call(HttpMethod.Get, "${filesPath(target)}/usage")

    /** 큰 파일·중복 찾기 — 서버·기기가 60초까지 훑는다(연결된 PC는 서버가 70초까지 기다림). */
    internal suspend fun fileScan(target: String, kind: String, path: String?): com.stellaforge.moonlet.core.files.FileScan =
        call(HttpMethod.Post, "${filesPath(target)}/scan") {
            setBody(com.stellaforge.moonlet.core.files.ScanBody(kind, path))
            timeout { requestTimeoutMillis = 100_000; socketTimeoutMillis = 100_000 }
        }

    internal suspend fun fileStat(target: String, path: String): FileEntry =
        call(HttpMethod.Get, "${filesPath(target)}/stat?path=${path.encodeURLParameter()}")

    internal suspend fun fileText(target: String, path: String): FileText =
        call(HttpMethod.Get, "${filesPath(target)}/preview?kind=text&path=${path.encodeURLParameter()}")

    /** 그림 미리보기(긴 변 320px JPEG 바이트) — 그림·PDF 첫 장·동영상 한 장면(LEADER-1361 6번). */
    internal suspend fun fileThumb(target: String, path: String): ByteArray =
        bytes("${filesPath(target)}/preview?kind=thumb&path=${path.encodeURLParameter()}")

    /** PDF [n]쪽(1부터) 큰 그림(긴 변 1600px JPEG). */
    internal suspend fun filePage(target: String, path: String, n: Int): ByteArray =
        bytes("${filesPath(target)}/preview?kind=page&n=$n&path=${path.encodeURLParameter()}")

    internal suspend fun filePages(target: String, path: String): FilePages =
        call(HttpMethod.Get, "${filesPath(target)}/preview?kind=pages&path=${path.encodeURLParameter()}")

    internal suspend fun fileMkdir(target: String, path: String): FileEntry =
        call(HttpMethod.Post, "${filesPath(target)}/mkdir") { setBody(PathBody(path)) }

    internal suspend fun fileRename(target: String, path: String, name: String): FileEntry =
        call(HttpMethod.Post, "${filesPath(target)}/rename") { setBody(RenameBody(path, name)) }

    internal suspend fun fileTrash(target: String, paths: List<String>): TrashResult =
        call(HttpMethod.Post, "${filesPath(target)}/trash") { setBody(TrashBody(paths)) }

    // 휴지통·되돌리기(LEADER-1361 9번)
    internal suspend fun fileTrashCounts(): com.stellaforge.moonlet.core.files.TrashCounts = call(HttpMethod.Get, "api/files/trash")

    internal suspend fun fileTrashList(target: String): com.stellaforge.moonlet.core.files.TrashList = call(HttpMethod.Get, "${filesPath(target)}/trash")

    internal suspend fun fileTrashRestore(target: String, id: Long): com.stellaforge.moonlet.core.files.RestoreResult =
        call(HttpMethod.Post, "${filesPath(target)}/trash/$id/restore")

    internal suspend fun fileUndo(logId: Long): com.stellaforge.moonlet.core.files.UndoResult =
        call(HttpMethod.Post, "api/files/undo") { setBody(com.stellaforge.moonlet.core.files.UndoBody(logId)) }

    internal suspend fun fileNovaChange(): com.stellaforge.moonlet.core.files.NovaChangeBox = call(HttpMethod.Get, "api/files/undo/nova")

    internal suspend fun fileDownload(target: String, path: String): Xfer =
        call<XferBox>(HttpMethod.Post, "${filesPath(target)}/download") { setBody(PathBody(path)) }.xfer

    internal suspend fun fileUpload(target: String, dir: String, name: String, size: Long, onConflict: String): XferBox =
        call(HttpMethod.Post, "${filesPath(target)}/upload") { setBody(UploadBody(dir, name, size, onConflict)) }

    internal suspend fun fileCopy(body: CopyBody): Xfer =
        call<XferBox>(HttpMethod.Post, "api/files/copy") { setBody(body) }.xfer

    internal suspend fun xfer(id: String): Xfer = call<XferBox>(HttpMethod.Get, "api/files/xfer/${id.encodeURLParameter()}").xfer

    internal suspend fun cancelXfer(id: String): Xfer = call<XferBox>(HttpMethod.Delete, "api/files/xfer/${id.encodeURLParameter()}").xfer

    /** 조각 하나(앱의 올리기는 [xferToken] 없이, 기기의 받기는 서버가 rc로 준 토큰과 함께). 서버가 받은 끝 위치를 돌려준다. */
    internal suspend fun putChunk(id: String, offset: Long, data: ByteArray, xferToken: String? = null): Long =
        call<Received>(HttpMethod.Put, "api/files/xfer/${id.encodeURLParameter()}?offset=$offset", json = false) {
            xferToken?.let { header(XFER_HEADER, it) }
            setBody(ByteArrayContent(data, ContentType.Application.OctetStream))
        }.received

    /** 기기: 올리기 전송의 본문을 [from]부터 받아 [sink]로 흘린다(Range). 받은 바이트 수. */
    internal suspend fun xferData(path: String, xferToken: String, from: Long, sink: suspend (ByteArray) -> Unit): Long {
        val token = tokenProvider()
        var got = 0L
        client.prepareRequest(route.current.trimEnd('/') + "/" + path.trimStart('/')) {
            method = HttpMethod.Get
            token?.let { bearerAuth(it) }
            header(XFER_HEADER, xferToken)
            if (from > 0) header("Range", "bytes=$from-")
            timeout { requestTimeoutMillis = HttpTimeoutConfig.INFINITE_TIMEOUT_MS; socketTimeoutMillis = 60_000 }
            clientInfo?.let { header(CLIENT_HEADER, it) }
        }.execute { response ->
            if (!response.status.isSuccess()) throw response.apiError()
            val channel = response.bodyAsChannel()
            val buffer = ByteArray(256 * 1024)
            while (true) {
                val n = channel.readAvailable(buffer, 0, buffer.size)
                if (n <= 0) break
                sink(buffer.copyOf(n))
                got += n
            }
        }
        return got
    }

    internal suspend fun finishXfer(id: String, xferToken: String, ok: Boolean, code: String?, message: String?, path: String?): Unit =
        call(HttpMethod.Post, "api/files/xfer/${id.encodeURLParameter()}/finish") {
            header(XFER_HEADER, xferToken)
            setBody(FinishBody(ok, code?.let { FinishError(it, message.orEmpty()) }, path))
        }

    /** 받기 링크처럼 서버가 준 상대 주소를 바깥 브라우저로 열 때 — 공개 주소 기준(브라우저는 앱의 주소 고르기를 모른다). */
    fun publicUrl(relative: String): String = route.publicUrl.trimEnd('/') + "/" + relative.trimStart('/')

    // ---- 소설(LEADER-1507, 서버 routers/novel.py) ----

    internal suspend fun novel(id: String): com.stellaforge.moonlet.core.novel.NovelWork =
        call(HttpMethod.Get, "api/novel/${id.encodeURLParameter()}")

    internal suspend fun novelText(id: String, n: Int): com.stellaforge.moonlet.core.novel.NovelText =
        call(HttpMethod.Get, "api/novel/${id.encodeURLParameter()}/$n")

    internal suspend fun novelPlace(id: String, body: com.stellaforge.moonlet.core.novel.NovelPlaceBody) {
        call<JsonObject>(HttpMethod.Put, "api/novel/${id.encodeURLParameter()}/place") { setBody(body) }
    }

    internal suspend fun novelMark(id: String, body: com.stellaforge.moonlet.core.novel.NovelMarkBody): com.stellaforge.moonlet.core.novel.NovelMarks =
        call(HttpMethod.Put, "api/novel/${id.encodeURLParameter()}/mark") { setBody(body) }

    private fun filesPath(target: String) = "api/files/${target.encodeURLParameter()}"

    /**
     * 받기 링크([Xfer.url], 서버가 준 상대 주소)의 [from]부터 최대 [len]바이트(Range — 뷰어가 묶음의 한 장만 읽는다, DV-1719).
     * 끝을 넘으면 있는 만큼(끝 뒤면 빈 배열). 링크가 서명을 실어 로그인 헤더는 없다.
     */
    internal suspend fun rangeBytes(url: String, from: Long, len: Int): ByteArray {
        val response = try {
            send(HttpMethod.Get, url.trimStart('/'), null, json = false) {
                header("Range", "bytes=$from-${from + len - 1}")
                timeout { requestTimeoutMillis = 120_000; socketTimeoutMillis = 60_000 }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw ApiException(0, "서버에 연결할 수 없습니다 (${e.message})")
        }
        if (response.status.value == 416) return ByteArray(0)
        if (!response.status.isSuccess()) throw response.apiError()
        val body: ByteArray = response.body()
        // Range를 모르는 응답(200 전체)이면 그 자리만 잘라 준다
        if (response.status.value != 206 && (from > 0 || body.size > len)) {
            val start = from.coerceAtMost(body.size.toLong()).toInt()
            return body.copyOfRange(start, minOf(body.size.toLong(), from + len).toInt())
        }
        return body
    }

    private suspend fun bytes(path: String): ByteArray {
        val token = tokenProvider()
        val response = try {
            send(HttpMethod.Get, path, token, json = false) {}
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw ApiException(0, "서버에 연결할 수 없습니다 (${e.message})")
        }
        if (!response.status.isSuccess()) throw response.apiError()
        return response.body()
    }

    /**
     * LAN 주소에서 연결 오류가 나면 공개 주소로 내려온다. 읽기만 하는 요청만 공개 주소로 한 번 다시 보낸다 —
     * 나머지는 서버가 이미 처리했을 수 있어 두 번 실행되지 않게 오류 그대로 둔다(AR-36 5-2).
     */
    private suspend fun send(
        method: HttpMethod,
        path: String,
        token: String?,
        json: Boolean = true,
        block: HttpRequestBuilder.() -> Unit,
    ): HttpResponse {
        val base = route.current
        return try {
            request(base, method, path, token, json, block)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (!route.isLan(base)) throw e
            route.fallback(base)
            if (!isReadOnly(method, path)) throw e
            request(route.publicUrl, method, path, token, json, block)
        }
    }

    private fun isReadOnly(method: HttpMethod, path: String) = method == HttpMethod.Get || path in READ_ONLY_POSTS

    /** 파일 대상 요청(`api/files/{target}/…`) — 서버가 기기에 rc로 묻고 답을 기다린다. 기기를 거치지 않는 targets·xfer는 뺀다. */
    private fun asksDevice(path: String): Boolean {
        if (!path.startsWith(FILES_PREFIX)) return false
        // `api/files/targets`는 뒤에 '/'가 없어 빈 값이 된다. `api/files/targets/{id}/name`(별칭)도 기기에 묻지 않는다
        val target = path.removePrefix(FILES_PREFIX).substringBefore('/', missingDelimiterValue = "")
        return target.isNotEmpty() && target != "xfer" && target != "targets"
    }

    private suspend fun request(
        base: String,
        method: HttpMethod,
        path: String,
        token: String?,
        json: Boolean,
        block: HttpRequestBuilder.() -> Unit,
    ): HttpResponse = client.request(base.trimEnd('/') + "/" + path) {
        this.method = method
        // 바이트 본문(파일 조각)은 본문이 자기 Content-Type을 갖는다
        if (json) contentType(ContentType.Application.Json)
        val asksDevice = asksDevice(path)
        if (route.isLan(base) || asksDevice) timeout {
            if (route.isLan(base)) connectTimeoutMillis = ServerRoute.LAN_CONNECT_TIMEOUT_MS
            if (asksDevice) {
                requestTimeoutMillis = DEVICE_WAIT_MS
                socketTimeoutMillis = DEVICE_WAIT_MS
            }
        }
        token?.let { bearerAuth(it) }
        // 렌더러 번호는 모든 요청에 — SDUI·로그인·/me만이 아니라 대화 데이터(api/cc/…)도 이 번호로 경로 이름(chat/… 또는 admin.cc/…)을 고른다(LEADER-936)
        header(UI_VERSION_HEADER, UI_RENDERER_VERSION)
        clientInfo?.let { header(CLIENT_HEADER, it) }
        releaseKey?.let { header(RELEASE_HEADER, it) }
        block()
    }

    private suspend fun HttpResponse.apiError(): ApiException {
        val text = runCatching { bodyAsText() }.getOrDefault("")
        val body = runCatching { MoonletJson.parseToJsonElement(text).jsonObject }.getOrNull()
        val detail = (body?.get("detail") as? JsonPrimitive)?.content ?: "요청 실패 (${status.value})"
        return ApiException(status.value, detail, (body?.get("error") as? JsonPrimitive)?.content)
    }
}
