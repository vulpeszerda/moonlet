package com.stellaforge.moonlet.core

import com.russhwolf.settings.Settings
import com.stellaforge.moonlet.core.approval.ApprovalKey
import com.stellaforge.moonlet.core.approval.Approvals
import com.stellaforge.moonlet.core.auth.GoogleSignInProvider
import com.stellaforge.moonlet.core.auth.SessionManager
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.core.auth.SessionStore
import com.stellaforge.moonlet.core.auth.SettingsSessionStore
import com.stellaforge.moonlet.core.settings.AppearanceStore
import com.stellaforge.moonlet.core.settings.GriffinAlphaStore
import com.stellaforge.moonlet.core.claude.ClaudeAuthRepository
import com.stellaforge.moonlet.core.compute.ComputeHost
import com.stellaforge.moonlet.core.compute.ComputeWorker
import com.stellaforge.moonlet.core.data.AdminRepository
import com.stellaforge.moonlet.core.chat.ChatApi
import com.stellaforge.moonlet.core.chat.ChatCache
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatStore
import com.stellaforge.moonlet.core.chat.SettingsChatStore
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.messaging.DedupStore
import com.stellaforge.moonlet.core.messaging.DeliveryChannel
import com.stellaforge.moonlet.core.messaging.DeviceIdentity
import com.stellaforge.moonlet.core.messaging.MessageCenter
import com.stellaforge.moonlet.core.messaging.MessageDeduplicator
import com.stellaforge.moonlet.core.messaging.PushTokenSource
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.network.ServerRoute
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.realtime.RealtimeClient
import com.stellaforge.moonlet.core.realtime.RealtimeCredentials
import com.stellaforge.moonlet.core.remote.RemoteControlAgent
import com.stellaforge.moonlet.core.remote.RemoteControlHost
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import com.stellaforge.moonlet.core.screen.ScreenShare
import com.stellaforge.moonlet.core.ui.UI_RENDERER_VERSION
import kotlinx.serialization.json.JsonPrimitive
import com.stellaforge.moonlet.core.remote.RemoteTransfers
import com.stellaforge.moonlet.core.files.ApiTransfers
import com.stellaforge.moonlet.core.files.FileTransfers
import com.stellaforge.moonlet.core.files.FilesRepository
import com.stellaforge.moonlet.core.files.LocalFilesBridge
import com.stellaforge.moonlet.core.files.LocalTrashBook
import com.stellaforge.moonlet.core.ui.FoldStore
import com.stellaforge.moonlet.core.ui.LayoutStore
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.core.update.AppInstaller
import com.stellaforge.moonlet.core.update.ReleaseNotesNotice
import com.stellaforge.moonlet.core.update.SettingsSeenReleaseStore
import com.stellaforge.moonlet.core.update.UpdateManager
import com.stellaforge.moonlet.core.usage.UsageTracker
import com.stellaforge.moonlet.core.vpn.VpnManager
import com.stellaforge.moonlet.core.vpn.VpnTunnel
import kotlin.concurrent.Volatile
import kotlin.coroutines.cancellation.CancellationException
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeMark
import kotlin.time.TimeSource
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.mapNotNull
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 플랫폼 앱이 진입점에서 채워 넘기는 의존성.
 * 공통 코드는 이것만 보고 플랫폼 차이를 모른다.
 */
class PlatformServices(
    val platform: ClientPlatform,
    val apiBaseUrl: String,
    /** 집 Wi-Fi에서 맥미니에 바로 붙는 주소 후보(AR-36, 공유기마다 하나). 닿는 쪽을 쓴다. 비면 확인하지 않는다(iOS·웹). */
    val lanApiBaseUrls: List<String> = emptyList(),
    /** 집 밖에서 Tailscale이 켜져 있으면 맥미니에 바로 붙는 주소(LEADER-613). LAN 후보가 모두 안 닿을 때만 쓴다. */
    val tailnetApiBaseUrls: List<String> = emptyList(),
    /** 메시지 중복 제거 링버퍼를 디스크(웹은 localStorage)에 남기는 곳. */
    val dedupStore: DedupStore,
    /** 그리핀 알파가 세션마다 마지막 대화·쓰던 글을 두는 곳(LEADER-724 3). 파일이 있는 기기는 파일로 넘긴다 — 데스크톱 기본 저장소는 값이 8KB까지다. */
    val chatStore: ChatStore = SettingsChatStore(),
    val googleSignIn: GoogleSignInProvider? = null,
    val pushTokens: PushTokenSource? = null,
    /** 인앱 업데이트 설치기. 지원하지 않는 플랫폼은 null. */
    val appInstaller: AppInstaller? = null,
    /** 해외 경유 VPN 터널. 지원하지 않는 플랫폼은 null(메뉴는 보이되 안내만 한다). */
    val vpnTunnel: VpnTunnel? = null,
    /** 세션 토큰. 보안 저장소가 있는 플랫폼은 [com.stellaforge.moonlet.core.auth.SecureSessionStore]로 넘긴다(#828). */
    val sessionStore: SessionStore = SettingsSessionStore(),
    /** 기기 ID를 둘 곳. null이면 기본 저장소. Android는 백업에서 뺀 저장소를 넘긴다 — 옛 값은 기본 저장소에서 옮긴다(#828). */
    val deviceSettings: Settings? = null,
    /** 원격 조종(맥미니 AI가 이 화면을 보고 누름). Windows 데스크톱만 넘긴다. 다른 플랫폼은 null. */
    val remoteControl: RemoteControlHost? = null,
    /** 파일 탐색기의 기기 쪽(서버가 rc fs_*로 이 기기 파일을 다룸, AR-51). 데스크톱(맥·Windows)만 넘긴다. */
    val remoteFiles: RemoteFilesHost? = null,
    /** '파일'·뷰어의 "이 휴대폰"/"이 PC" — 서버를 거치지 않고 이 기기 파일을 바로 읽는다(UX-304). Android·데스크톱만. */
    val localFiles: RemoteFilesHost? = null,
    /** [localFiles]를 읽기 전에 받아야 하는 허용(Android). 필요 없으면 null. */
    val localAccess: com.stellaforge.moonlet.core.files.LocalFileAccess? = null,
    /** 휴대폰 사진·다운로드 자동 백업(LEADER-1361 8번). Android만 넘긴다. */
    val backup: com.stellaforge.moonlet.core.files.BackupPlatform? = null,
    /** 지문 뒤의 열쇠로 주식 주문에 서명(AR-57). Android만 넘긴다. */
    val approvals: ApprovalKey? = null,
    /** 범용 작업 실행기(LEADER-1480) — 서버가 내준 계산 작업을 이 PC에서 돌린다. Windows 데스크톱만 넘긴다. */
    val compute: ComputeHost? = null,
    /** 로그아웃할 때 앱 안 웹뷰(브리핑 기사, LEADER-1101)의 쿠키·저장소를 지운다. 메인 스레드에서 부른다. */
    val clearWebData: () -> Unit = {},
)

/**
 * 공통 계층의 컴포지션 루트. 앱(프로세스) 하나당 하나만 만든다.
 * 로그인 상태를 따라 기기 등록, 웹소켓 상시 연결, 받은편지함 동기화를 스스로 관리한다.
 */
class MoonletCore(private val platform: PlatformServices) {
    /** 화면 수명과 무관하게 앱 프로세스 동안 도는 작업용. */
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    /** 공개 서버 주소. 바깥 브라우저로 열 때 쓴다 — 브라우저는 앱의 주소 고르기를 모르고, 링크가 남에게 갈 수 있다. */
    val apiBaseUrl: String get() = platform.apiBaseUrl

    /** 지금 쓸 서버 주소(집 Wi-Fi면 LAN). 앱 안에서 그림·영상 같은 상대 주소를 열 때 쓴다. */
    val route = ServerRoute(platform.apiBaseUrl, platform.lanApiBaseUrls, platform.tailnetApiBaseUrls, onProbe = ::trackProbe)

    val device = platform.deviceSettings
        ?.let { DeviceIdentity(platform.platform, it, legacy = Settings()) }
        ?: DeviceIdentity(platform.platform)
    val api = MoonletApi(
        route,
        tokenProvider = platform.sessionStore::readToken,
        clientInfo = "${platform.platform.wire}/${platform.appInstaller?.currentVersionCode ?: ""}/${device.deviceId}",
        releaseKey = platform.appInstaller?.platformKey,
    )
    val session = SessionManager(api, platform.sessionStore, platform.googleSignIn, scope)
    /** 이용 기록(앱 시작·머문 시간·앱 오류). 우리 서버로만 보낸다 — 설계 AR-17. */
    val usage = UsageTracker(api::usageEvents, scope, canSend = { session.state.value is SessionState.SignedIn })
    /** 서버 명령 stock_key — 지문 뒤의 열쇠로 서명(AR-57). */
    val approvals = Approvals(platform.approvals) { session.context.value }
    val admin = AdminRepository(api)
    /** 서버 정의 화면(SDUI). */
    val ui = ServerUiRepository(api)
    /** 공통 대화 데이터(네이티브 화면, LEADER-704 — 그리핀·tf 모듈 대화·노바가 함께 쓴다, LEADER-936). 갱신 알림은 [ui]의 invalidations를 같이 쓴다. */
    val chat: ChatRepository = ChatApi(api)
    /** 그리핀 메모리 저장소(레포·에이전트, DV-924). 화면이 서버 화면 모양 대신 이것을 읽는다. */
    val griffinData = GriffinData(chat)
    /** 대화 세션마다 기기에 둔 마지막 대화·쓰던 글·스크롤 자리(LEADER-724 3). 로그아웃하면 지운다. */
    val chatCache = ChatCache(platform.chatStore, scope)
    val claude = ClaudeAuthRepository(api)
    /** 소설 이어 읽기(LEADER-1507). 집주인만 서버가 받아 준다. */
    val novel: com.stellaforge.moonlet.core.novel.NovelSource = com.stellaforge.moonlet.core.novel.NovelApi(api)

    val messages = MessageCenter(api, MessageDeduplicator(platform.dedupStore), device, session)
    val realtime: RealtimeClient = RealtimeClient(
        baseUrl = { route.current },
        credentials = {
            platform.sessionStore.readToken()?.let { RealtimeCredentials(it, device.deviceId, platform.platform.wire) }
        },
        onMessage = { messages.receive(it, DeliveryChannel.WebSocket) },
        // 서버가 토큰을 거부하면 /api/me로 확인해 세션 만료 처리를 태운다.
        onAuthRejected = { scope.launch { session.refresh() } },
        onUiInvalidate = ui::invalidate,
        // 그리핀 저장소는 화면(메인 스레드)이 읽고 고치므로 이벤트도 메인에서 얹는다(DV-928)
        onGriffin = { frame -> scope.launch(Dispatchers.Main) { griffinData.receive(frame) } },
        onRemoteCommand = { remote?.onFrame(it) },
        onScreenRequest = { screen.onRequest(it) },
        onFilesRequest = { filesBridge.onRequest(it) },
        onJob = { compute?.onFrame(it) },
        // 다시 붙으면 그리핀 저장소도 다시 받는다 — 끊긴 동안 놓친 cc 이벤트를 메운다
        onReady = {
            remote?.onConnected(); screen.onConnected(); filesBridge.onConnected(); compute?.onConnected()
            scope.launch(Dispatchers.Main) { griffinData.receive(null) }
        },
        beforeFirstConnect = route::awaitFirstProbe,
        onConnectFailed = route::fallback,
    )
    /**
     * 그리핀 화면 보기(LEADER-1029): 보이는 화면을 서버에 알리고, 그리핀으로 넘어가기 직전·서버가 달라고 할 때 찍어 보낸다.
     * 집주인 계정으로 로그인했을 때만 보낸다 — 가족 다른 사람 기기는 찍지도 보내지도 않는다(화면 틀도 집주인일 때만 찍는 법을 건넨다).
     */
    val screen: ScreenShare = ScreenShare(
        sendText = { realtime.send(it) },
        scope = scope,
        enabled = { (session.state.value as? SessionState.SignedIn)?.me?.user?.isOwner == true },
        base = mapOf(
            "platform" to JsonPrimitive(platform.platform.wire),
            "app_version" to JsonPrimitive(platform.appInstaller?.currentVersionCode?.toString().orEmpty()),
            "ui_version" to JsonPrimitive(UI_RENDERER_VERSION),
        ),
    )
    /** 원격 조종. 허용은 이 기기에서만 켠다(데스크톱 창 메뉴). 호스트가 없는 플랫폼은 null. */
    /** 파일 탐색기 데이터(앱 화면용, AR-51). 집주인만 서버가 받아 준다. */
    val files = FilesRepository(api, platform.localFiles, platform.localFiles?.let { LocalTrashBook(Settings()) })
    /**
     * 파일 노바가 이 기기 파일을 읽는 길(LEADER-1360): 열린 대화 번호를 서버에 알리고, 서버가 부탁하면 이 기기 파일을 읽어 넘긴다.
     * 집주인으로 로그인했을 때만 — 화면 보기와 같은 기준.
     */
    val filesBridge = LocalFilesBridge(
        platform.localFiles, { realtime.send(it) }, scope,
        enabled = { (session.state.value as? SessionState.SignedIn)?.me?.user?.isOwner == true },
    )

    /** 이 기기 파일 허용(Android). null이면 허용이 필요 없다. */
    val localAccess get() = platform.localAccess
    /** 휴대폰 자동 백업(LEADER-1361 8번) — Android만. 이 휴대폰 기기 시트의 "자동 백업"과 WorkManager 작업이 같이 쓴다. */
    val backup: com.stellaforge.moonlet.core.files.PhoneBackup? = platform.backup?.let { b ->
        com.stellaforge.moonlet.core.files.PhoneBackup(b.source,
            com.stellaforge.moonlet.core.files.ApiBackupServer(files) { api.fileBackupLog(it) }, b.ledger, b.scheduler)
    }
    /** 파일 올리기·받기(앱 전체 하나 — 파일 화면을 떠나도 이어진다). */
    val fileTransfers = FileTransfers(files, scope)
    val remote: RemoteControlAgent? = if (platform.remoteControl == null && platform.remoteFiles == null) null else
        RemoteControlAgent(
            platform.remoteControl, realtime::send, scope,
            files = platform.remoteFiles,
            transfers = platform.remoteFiles?.let { RemoteTransfers(it, ApiTransfers(api), scope) },
        )
    /**
     * 범용 작업(LEADER-1480, docs/compute-jobs.md): 서버가 내준 계산 작업을 이 PC에서 돌린다. 호스트가 없는 플랫폼은 null.
     * "계산 나눠 주기" 스위치는 기본 꺼짐이고, 화면(스위치·작업 중 표시)은 /UX 설계 뒤에 붙인다.
     */
    val compute: ComputeWorker? = platform.compute?.let { host ->
        ComputeWorker(
            host, { realtime.send(it) }, scope, baseUrl = { route.current }, settings = Settings(),
            allowed = { (session.state.value as? SessionState.SignedIn)?.me?.user?.isOwner == true },
        ).also { it.start() }
    }
    val updates = UpdateManager(
        api = api,
        installer = platform.appInstaller,
        apiBaseUrl = { route.current },
        tokenProvider = platform.sessionStore::readToken,
        scope = scope,
        onDownloaded = { base, ms -> usage.track(NET_ROUTE, target = routeName(base), detail = "update", ms = ms) },
    )
    /** 업데이트 뒤 첫 실행 때 바뀐 점 팝업(LEADER-1159). 화면 틀이 로그인 뒤 [ReleaseNotesNotice.load]로 묻는다. */
    val releaseNotes = ReleaseNotesNotice(platform.appInstaller, SettingsSeenReleaseStore(), api::releaseNotes)
    val vpn = VpnManager(api, platform.vpnTunnel, device)
    /** 모양(시스템·라이트·다크)·글자 크기. '나' 화면에서 고른다. */
    val appearance = AppearanceStore()

    /** 그리핀 알파 모드(대화 [⋮]의 스위치, LEADER-743). 그리핀 화면에는 LocalGriffinAlpha로 내려준다. */
    val griffinAlpha = GriffinAlphaStore()

    /** 서버 정의 화면에서 사람이 접고 펼친 상태(그리핀 tf 진행 띠, LEADER-590). */
    val folds = FoldStore()

    /** 넓은 창 틀의 사람이 고른 모양: 사이드바 접힘·두 칸 폭(LEADER-692). */
    val layout = LayoutStore()

    /** 바깥(알림 등)에서 열어 달라는 서버 정의 화면. 화면 틀이 그 메뉴로 옮겨 화면을 쌓은 뒤 비운다. */
    val openRequests = MutableStateFlow<ScreenLink?>(null)

    /**
     * 앱 밖(다른 앱·웹)에서 온 링크를 연다 — 미리 채우기 값을 빼고([ScreenLink.fromOutside]),
     * 대화 링크(moonlet://griffin/<번호>)면 그 대화가 사는 메뉴(노바·롤플레이·tf 모듈 대화)를 서버에 물어 그 메뉴 탭에서 연다(DV-5907).
     * 못 물으면 지금처럼 그리핀 메뉴에서 연다.
     */
    fun openFromOutside(link: ScreenLink) {
        val outside = link.fromOutside()
        if (outside.sessionId == null) {
            openRequests.value = outside
            return
        }
        scope.launch { openRequests.value = outside.inHome(chat::home) }
    }

    /** 폰 하단 막대 숫자 뱃지(메뉴 키 → 수). 로그인·앞으로 올 때·화면을 옮길 때 새로 받는다(실시간 푸시는 없다). */
    val badges = MutableStateFlow<Map<String, Int>>(emptyMap())

    /** 사이드바에만 붙이는 수(브리핑 안 읽은 새 소식 등, LEADER-1000). 폰 하단 막대는 쓰지 않는다. [badges]와 함께 받는다. */
    val quietBadges = MutableStateFlow<Map<String, Int>>(emptyMap())

    /** 숫자 대신 "N" 표시를 켤 메뉴 키(브리핑 새 기사, LEADER-1033). 폰 하단 막대·사이드바가 쓴다. [badges]와 함께 받는다. */
    val newMarks = MutableStateFlow<Set<String>>(emptySet())

    fun refreshBadges() {
        // 옛 서버(엔드포인트 없음)나 네트워크 오류면 직전 값을 둔다 — 뱃지 때문에 화면이 깨지지 않게.
        // 받는 사이 로그인이 바뀌었으면 쓰지 않는다(#579).
        launchForUser {
            session.forCurrentUser({ api.menuBadges() }) {
                badges.value = it.badges
                quietBadges.value = it.quiet
                newMarks.value = it.new.toSet()
            }
        }
    }

    /** 로그인한 사용자의 작업. 세션이 끝나면 함께 취소된다. 로그인하지 않았으면 돌리지 않는다. */
    @Volatile
    private var userJob: Job? = null

    /** 마지막으로 메뉴 목록을 받은(받으러 간) 때([refreshMenus]). init보다 먼저 둔다. */
    @Volatile
    private var menusAt: TimeMark? = null

    private fun launchForUser(block: suspend CoroutineScope.() -> Unit) {
        val job = userJob ?: return
        scope.launch(job) {
            try {
                block()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // 사용자 범위 작업의 네트워크 실패는 다음 기회에 다시 한다
            }
        }
    }

    /** 주소 확인 한 번 = 직접 후보마다 한 줄(target `lan`·`lan-a`·`ts`) + 공개 한 줄(성공 200·실패 0). 1주 뒤 중앙값을 비교한다(AR-36 9절). */
    private fun trackProbe(result: ServerRoute.ProbeResult) {
        result.lanMs.forEach { (url, ms) ->
            usage.track(NET_ROUTE, target = route.label(url), detail = "probe", status = if (ms != null) 200 else 0, ms = ms)
        }
        usage.track(NET_ROUTE, target = "public", detail = "probe", status = if (result.publicMs != null) 200 else 0, ms = result.publicMs)
    }

    private fun routeName(base: String) = route.label(base)

    init {
        remote?.start()
        usage.start()
        route.start(scope)
        // 주소가 바뀌면(LAN ↔ 공개) 웹소켓을 새 주소로 다시 붙인다. 바뀐 주소를 net_route `switch`로 남겨 실제로 어느 길을 썼는지 본다(DV-665).
        scope.launch {
            route.base.drop(1).collect {
                usage.track(NET_ROUTE, target = route.label(it), detail = "switch")
                realtime.switchServer()
            }
        }
        // 로그아웃 때만, 토큰이 아직 유효할 때 하는 네트워크 정리. 실패해도 아래 로컬 정리는 한다.
        session.beforeSignOut = { approvals.signingOut { messages.unregisterDevice() } }
        // 로그아웃·만료·계정 비활성화 모두 지나는 로컬 정리(#579)
        session.onSessionEnded = ::onSignedOut
        // 로그인마다(같은 사람이 다시 로그인해도 새 세대) 사용자 범위 작업을 새로 시작한다. 정리와 같은 잠금 안에서 불린다.
        session.onSessionStarted = { onSignedIn() }
        // VPN 권한이 빠지면(역할 변경) 터널을 내린다. 서버도 노드에서 이 기기를 지우므로 붙어 있어 봐야 통신이 안 된다.
        // 세션 복원 중(Restoring)에는 판단하지 않는다 — 부팅 시 '항상 켜기'로 올라온 터널을 내리지 않도록.
        scope.launch {
            session.state
                .mapNotNull {
                    when (it) {
                        SessionState.Restoring -> null
                        is SessionState.SignedOut -> false
                        is SessionState.SignedIn -> it.me.can(Menu.VPN)
                    }
                }
                .distinctUntilChanged()
                .collect { allowed -> if (!allowed) vpn.disconnect() }
        }
        scope.launch { vpn.watchdog() }
        // 끊겨 있던 동안의 화면 갱신 알림은 다시 오지 않으므로, 다시 붙으면 열린 서버 정의 화면을 모두 새로 불러온다.
        scope.launch {
            var wasConnected = false
            realtime.state.collect { state ->
                val connected = state == ConnectionState.Connected
                if (connected && !wasConnected) {
                    ui.invalidate(setOf(ServerUiRepository.ALL_TOPICS))
                    // 끊긴 동안(자고 깬 PC 등) 서버에 생긴 메뉴도 받는다 — 데스크톱·웹은 앞으로 오기 신호가 없다(LEADER-1355).
                    refreshMenus()
                }
                wasConnected = connected
            }
        }
        // 서버가 새 버전을 알리면(kind=app_update) 바로 확인한다.
        scope.launch {
            messages.incoming.collect { if (it.kind == "app_update") updates.check() }
        }
        // 로그인 토큰이 없는 채 켠 기기(새로 깐 기기)는 지금 버전을 본 것으로 둔다 — 첫 로그인 뒤 팝업이 안 뜬다.
        releaseNotes.onStart(signedIn = runCatching { platform.sessionStore.readToken() }.getOrNull() != null)
        scope.launch { session.restore() }
    }

    /** 세션 잠금 안에서 불린다 — 오래 걸리는 일은 띄우기만 한다. */
    private fun onSignedIn() {
        userJob?.cancel()
        userJob = SupervisorJob(scope.coroutineContext[Job])
        // 메뉴 목록은 로그인(복원)하며 방금 받았다
        menusAt = TimeSource.Monotonic.markNow()
        // 그리핀 기기 기억의 주인 = 서버(공개 주소 — LAN·Tailscale은 같은 서버의 다른 길) + 사용자(#580)
        chatCache.open("${platform.apiBaseUrl}|${session.context.value.userId}")
        // 앱이 살아 있는 동안 웹소켓은 항상 붙어 있게 한다.
        realtime.start(scope)
        launchForUser { messages.registerDevice(platform.pushTokens?.currentToken()) }
        launchForUser { messages.refreshInbox() }
        scope.launch { updates.check() }
        refreshBadges()
        usage.track("app_start", detail = "cold")
        scope.launch { usage.flush() }
    }

    /**
     * 메뉴·권한 목록(/api/me)을 다시 받는다 — 앱이 떠 있는 동안 서버에 생긴 메뉴를 알게(LEADER-1355).
     * 앞으로 오기와 웹소켓 다시 붙기는 거의 같이 오니 [MENUS_MIN_GAP] 안에는 한 번만 간다.
     */
    private fun refreshMenus() {
        if (menusAt?.let { it.elapsedNow() < MENUS_MIN_GAP } == true) return
        menusAt = TimeSource.Monotonic.markNow()
        launchForUser { session.refresh() }
    }

    /** 세션 잠금 안에서 불린다 — 세션을 다시 부르지 않는다. 그 사이 사용자 범위 결과는 쓰이지 않는다. */
    private suspend fun onSignedOut() {
        userJob?.cancel()
        userJob = null
        badges.value = emptyMap()
        quietBadges.value = emptyMap()
        newMarks.value = emptySet()
        realtime.stop()
        messages.clear()
        vpn.clear()
        chatCache.clear()
        // 그리핀 저장소는 화면(메인 스레드)이 읽고 고친다
        withContext(Dispatchers.Main) {
            griffinData.clear()
            runCatching { platform.clearWebData() }
        }
        vpn.disconnect()
    }

    /** 플랫폼이 새 푸시 토큰을 받았을 때(FCM onNewToken 등). */
    fun onPushTokenChanged(token: String) {
        launchForUser { messages.registerDevice(token) }
    }

    /** 앱이 포그라운드로 돌아왔을 때. 끊겨 있던 웹소켓을 바로 다시 붙이고 업데이트를 확인한다. */
    fun onForeground() {
        scope.launch { route.probe() }
        realtime.reconnectNow()
        screen.onForeground()
        if (session.state.value is SessionState.SignedIn) {
            scope.launch { updates.check() }
            refreshBadges()
            // 메뉴 목록(/api/me)도 다시 받는다 — 앱이 떠 있는 동안 서버에 생긴 메뉴가 '전체'에서 안 열렸다(LEADER-1355).
            refreshMenus()
            usage.track("app_start", detail = "resume")
            scope.launch { usage.flush() }
        }
    }
}

/** 주소 고르기 측정 이벤트(AR-36 9절). target = lan·lan-a·ts·public, detail = probe(확인)·switch(쓰는 주소가 바뀜)·update(앱 업데이트 내려받기). */
private const val NET_ROUTE = "net_route"

/** 메뉴 목록을 다시 받는 가장 짧은 간격(앞으로 오기 + 웹소켓 다시 붙기가 겹칠 때 한 번만). */
private val MENUS_MIN_GAP = 30.seconds

/** 메뉴 [menu] 안의 서버 정의 화면 [route]([params]) — SDUI navigate 명령과 같은 값. */
data class ScreenLink(val menu: String, val route: String, val params: Map<String, String>) {
    /**
     * 앱 밖(다른 앱·웹 링크)에서 들어온 링크로 쓸 때: 그리핀 입력창을 미리 채우는 값(p 첫 메시지·tf·title)을 뺀다(#829).
     * 숨은 지시가 채워진 채 [보내기]를 누르게 하는 길을 막는다. 화면은 그대로 연다. 앱 안 링크·알림은 이것을 거치지 않는다.
     * 기사 화면의 아무 주소 열기(u, LEADER-1101)도 앱 안 노바 대화에서만 쓴다 — 다른 앱이 Moonlet 안에 제 페이지를 띄우지 못하게 뺀다.
     */
    fun fromOutside(): ScreenLink = when {
        menu == PREFILL_MENU -> copy(params = params - PREFILL_KEYS)
        route == ARTICLE_ROUTE -> copy(params = params - "u")
        else -> this
    }

    /** 그리핀 메뉴로 여는 대화 링크면 그 세션 번호(DV-5907) — 노바·롤플레이·tf 모듈 대화도 같은 주소(moonlet://griffin/<번호>)다. */
    val sessionId: Int? get() = if (menu == PREFILL_MENU && route == SESSION_ROUTE) params["s"]?.toIntOrNull() else null

    /** 대화 링크를 그 대화가 사는 메뉴로 옮긴다([home] = 세션 번호 → 메뉴 키, 모르면 null — 그대로 그리핀 메뉴). 대화 링크가 아니면 그대로. */
    suspend fun inHome(home: suspend (Int) -> String?): ScreenLink =
        sessionId?.let { sid -> home(sid)?.let { copy(menu = it) } } ?: this

    companion object {
        const val SCHEME = "moonlet://"

        /** 미리 채우기 값을 받는 화면은 그리핀(admin.cc/new·admin.cc/schedule/edit)뿐이다. 다른 메뉴의 p(뉴스 관점 등)는 그대로. */
        private const val PREFILL_MENU = "admin.cc"
        private val PREFILL_KEYS = setOf("p", "tf", "title")
        private const val ARTICLE_ROUTE = "news/article"
        private const val SESSION_ROUTE = "admin.cc/session"

        /** 경로형 주소(LEADER-661) — 그리핀 대화 `griffin/12`, tf 티켓 `tf/moonlet.LEADER-646`·`tf/LEADER-646`. */
        private val GRIFFIN = Regex("""griffin/(\d+)""")
        private val TF_TICKET = Regex("""tf/((?:[a-z0-9][a-z0-9_-]*\.)?[A-Z][A-Z0-9_]*-\d+)""")

        /**
         * 앱 안 화면 링크. 경로형 `moonlet://griffin/12`·`moonlet://tf/moonlet.LEADER-646`(LEADER-661 — 서버 ui/links.py와 같은 표)은
         * 그 화면으로 풀고(tf 노드는 서버가 번호 접두어로 고른다), 그 밖은 옛 꼴 `moonlet://<route>?<k>=<v>&…`(DV-437) — 메뉴 = route의 첫 마디.
         * 이 꼴이 아니면 null — 보통 주소는 브라우저로 연다.
         */
        fun parse(url: String): ScreenLink? {
            if (!url.startsWith(SCHEME)) return null
            val rest = url.removePrefix(SCHEME).substringBefore('#')
            val route = rest.substringBefore('?').trimEnd('/')
            GRIFFIN.matchEntire(route)?.let { return ScreenLink(PREFILL_MENU, SESSION_ROUTE, mapOf("s" to it.groupValues[1])) }
            TF_TICKET.matchEntire(route)?.let { return ScreenLink("tf", "tf/ticket", mapOf("t" to it.groupValues[1])) }
            val menu = route.substringBefore('/')
            if (menu.isEmpty()) return null
            // 값은 번호 같은 맨 글자만 싣는다(퍼센트 인코딩은 풀지 않는다)
            val params = rest.substringAfter('?', "").split('&').filter { it.isNotEmpty() }
                .associate { it.substringBefore('=') to it.substringAfter('=', "") }
            return ScreenLink(menu, route, params)
        }
    }
}
