package com.stellaforge.moonlet.android

import android.app.Activity
import android.app.Application
import android.util.Log
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.google.firebase.messaging.FirebaseMessaging
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.PlatformServices
import com.stellaforge.moonlet.core.auth.SecureSessionStore
import com.russhwolf.settings.SharedPreferencesSettings
import com.stellaforge.moonlet.core.chat.FileChatStore
import com.stellaforge.moonlet.core.messaging.ClientPlatform
import com.stellaforge.moonlet.core.messaging.FileDedupStore
import com.stellaforge.moonlet.core.messaging.NoticeLedger
import com.stellaforge.moonlet.android.files.AndroidFileAccess
import com.stellaforge.moonlet.android.files.AndroidFilesHost
import com.stellaforge.moonlet.android.files.androidBackup
import com.stellaforge.moonlet.android.update.InstallResultReceiver
import com.stellaforge.moonlet.android.update.PackageInstallerUpdater
import com.stellaforge.moonlet.android.vpn.VpnForegroundService
import com.stellaforge.moonlet.android.vpn.WireGuardVpnTunnel
import com.wireguard.android.backend.GoBackend
import io.sentry.android.core.SentryAndroid
import kotlinx.coroutines.launch
import java.io.File
import java.lang.ref.WeakReference

class MoonletApplication : Application() {
    /** Credential Manager는 Activity 컨텍스트가 필요해서 현재 화면을 약하게 참조해 둔다. */
    var currentActivity = WeakReference<Activity>(null)

    /**
     * 앱 프로세스 동안 하나만 둔다. 화면 없이 FCM으로 깨어난 경우에도 여기서 만들어져
     * 세션 복원과 웹소켓 연결이 시작된다.
     */
    val core: MoonletCore by lazy {
        MoonletCore(
            PlatformServices(
                platform = ClientPlatform.Android,
                apiBaseUrl = BuildConfig.API_BASE_URL,
                lanApiBaseUrls = BuildConfig.LAN_API_BASE_URL.split(',').map { it.trim() }.filter { it.isNotEmpty() },
                tailnetApiBaseUrls = BuildConfig.TAILNET_API_BASE_URL.split(',').map { it.trim() }.filter { it.isNotEmpty() },
                dedupStore = FileDedupStore(File(filesDir, "messaging/dedup.ring").path),
                chatStore = FileChatStore(File(filesDir, "griffin").path),
                googleSignIn = googleSignIn,
                // FCM 토큰은 MoonletMessagingService.onRegistered로 비동기로 들어와 여기에 저장된다.
                pushTokens = { pushTokenStore.token },
                // 알파는 별도 패키지다. 정식 APK 업데이트를 제안하거나 설치하지 않는다.
                appInstaller = if (BuildConfig.ALPHA) null else PackageInstallerUpdater(this),
                vpnTunnel = vpnTunnel,
                // 토큰은 Keystore로 감싸고, 토큰·기기 ID는 백업에서 뺀 파일에 둔다 — 복원된 새 폰은 다시 로그인한다(#828)
                sessionStore = SecureSessionStore(KeystoreTokenVault(this)),
                deviceSettings = SharedPreferencesSettings(KeystoreTokenVault.securePrefs(this)),
                // '파일'·뷰어의 "이 휴대폰"(UX-304): 서버를 거치지 않고 내장 저장소를 읽는다. 처음 열 때 "모든 파일 접근" 안내
                localFiles = AndroidFilesHost(),
                localAccess = AndroidFileAccess(this) { currentActivity.get() },
                // 사진·다운로드 자동 백업(LEADER-1361 8번): 하루 한 번, 충전 중 + 와이파이
                backup = androidBackup(this),
                // 주식 주문 본인 확인: 지문 뒤의 Keystore 열쇠로 서명(AR-57)
                approvals = AndroidApprovalKey({ currentActivity.get() }, googleSignIn?.let { g -> { nonce -> g.requestIdToken(nonce) } }),
                // 브리핑 기사 웹뷰의 쿠키·저장소(LEADER-1101)
                clearWebData = {
                    android.webkit.CookieManager.getInstance().removeAllCookies(null)
                    android.webkit.WebStorage.getInstance().deleteAllData()
                },
            ),
        )
    }

    private val googleSignIn by lazy {
        BuildConfig.GOOGLE_SERVER_CLIENT_ID.takeIf { it.isNotBlank() }?.let { clientId ->
            CredentialManagerGoogleSignIn(clientId) { currentActivity.get() }
        }
    }

    val isInForeground: Boolean
        get() = ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)

    val notifier by lazy { MessageNotifier(this, NoticeLedger(FileDedupStore(File(filesDir, "messaging/notices.ledger").path))) }

    val vpnTunnel by lazy { WireGuardVpnTunnel(this) }

    val pushTokenStore by lazy { PushTokenStore(this) }

    override fun onCreate() {
        super.onCreate()
        // 크래시·처리 안 된 오류를 Sentry(moonlet-android)로 보낸다(LEADER-900). DSN을 넣지 않은 빌드(개발·시험)는 켜지 않는다.
        // 아래 이용 기록 처리기보다 먼저 켜서, 앱이 꺼질 때 이용 기록 → Sentry → 시스템 처리기 순으로 넘어간다.
        if (BuildConfig.SENTRY_DSN.isNotBlank()) {
            SentryAndroid.init(this) { options ->
                options.dsn = BuildConfig.SENTRY_DSN
                options.release = "${BuildConfig.APPLICATION_ID}@${BuildConfig.VERSION_NAME}+${BuildConfig.VERSION_CODE}"
                options.environment = when {
                    BuildConfig.DEBUG -> "debug"
                    BuildConfig.ALPHA -> "alpha"
                    else -> "production"
                }
                options.isSendDefaultPii = false
            }
        }
        // 앱이 꺼지는 오류는 이용 기록에 남긴 뒤(다음 실행 때 보냄) 원래 처리기로 넘긴다.
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            runCatching { core.usage.recordCrash(error) }
            previous?.uncaughtException(thread, error)
        }
        notifier.ensureChannel()
        // 자동 백업이 켜져 있으면 하루 한 번 작업이 등록돼 있는지 본다(있으면 그대로)
        core.backup?.ensureScheduled()
        VpnForegroundService.ensureChannel(this)
        // 시스템 설정의 '항상 켜기 VPN'으로 서비스가 깨워지면 마지막 위치로 다시 붙는다.
        GoBackend.setAlwaysOnCallback { core.scope.launch { vpnTunnel.reconnectLast() } }
        // 토큰 발급(또는 갱신)을 요청한다. 결과는 MoonletMessagingService.onRegistered로 온다.
        if (BuildConfig.FIREBASE_ENABLED) {
            FirebaseMessaging.getInstance().register().addOnCompleteListener { task ->
                if (!task.isSuccessful) Log.w(TAG, "FCM 등록 실패", task.exception)
            }
        }

        // 웹소켓이든 FCM이든 새 메시지(중복 제거 후)는 여기로 모인다. 화면을 보고 있으면 앱 안 스낵바가,
        // 백그라운드면 시스템 알림이 보여준다.
        core.scope.launch {
            core.messages.incoming.collect { if (!isInForeground) notifier.show(it) }
        }

        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) {
                core.onForeground()
                InstallResultReceiver.showPendingConfirm(this@MoonletApplication)
                // 푸시를 놓쳤거나(기기 꺼짐·FCM 지연) 서버가 다시 켜진 뒤의 지우기를 서버 상태로 맞춘다(#589)
                core.scope.launch { core.messages.noticeStates()?.let { notifier.sync(it) } }
            }
        })
    }

    private companion object {
        const val TAG = "Moonlet"
    }
}
