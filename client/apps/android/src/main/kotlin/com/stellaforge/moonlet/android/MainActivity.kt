package com.stellaforge.moonlet.android

import android.Manifest
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.ui.MoonletApp
import io.sentry.Sentry
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Deferred
import org.json.JSONObject
import java.lang.ref.WeakReference

class MainActivity : ComponentActivity() {
    private val notificationPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    // 시스템 VPN 연결 동의 창. 결과는 화면이 다시 만들어져도(회전 등) 터널 쪽에서 기다리던 연결 요청으로 간다.
    private val vpnConsent = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        (application as MoonletApplication).vpnTunnel.onConsentResult(it.resultCode == RESULT_OK)
    }

    // 자동 백업 스위치를 처음 켤 때 사진 권한(LEADER-1361 8번). 답은 기다리던 쪽으로
    private var permissionAnswer: CompletableDeferred<Boolean>? = null
    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        permissionAnswer?.complete(result.isNotEmpty() && result.values.all { it })
        permissionAnswer = null
    }

    /** 권한을 묻는다(메인 스레드에서). 앞서 묻던 것은 거절로 끝낸다. */
    fun askPermissions(names: Array<String>): Deferred<Boolean> {
        permissionAnswer?.complete(false)
        return CompletableDeferred<Boolean>().also {
            permissionAnswer = it
            permissions.launch(names)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        val app = application as MoonletApplication
        app.currentActivity = WeakReference(this)
        app.vpnTunnel.consentLauncher = { vpnConsent.launch(it) }
        if (Build.VERSION.SDK_INT >= 33) notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        setContent {
            // 상태 표시줄·내비게이션 바 아이콘 색은 기기 설정이 아니라 앱이 실제로 쓰는 테마(라이트/다크)를 따른다.
            MoonletApp(app.core) { isDark ->
                enableEdgeToEdge(
                    statusBarStyle = if (isDark) SystemBarStyle.dark(Color.TRANSPARENT) else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT),
                    navigationBarStyle = if (isDark) SystemBarStyle.dark(Color.TRANSPARENT) else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT),
                )
            }
        }
        if (savedInstanceState == null) openLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openLink(intent)
    }

    /** 알림이 담아 온 화면(tf 의견 요청 → 티켓 화면)이나 moonlet:// 링크(그리핀 대화 moonlet://griffin/12 등, LEADER-661)의 화면을 연다. */
    private fun openLink(intent: Intent) {
        val core = (application as MoonletApplication).core
        // 디버그 빌드에서만: Sentry 연동 확인용 시험 에러를 보낸다(LEADER-900, DSN을 준 빌드에서 android-shot으로 연다).
        if (BuildConfig.DEBUG && intent.dataString == SENTRY_TEST_LINK) {
            Sentry.captureException(IllegalStateException("Moonlet Sentry 시험 에러(디버그 빌드)"))
            return
        }
        // 이 액티비티는 공개(exported)라 data 링크는 늘 앱 밖에서 온다 — 미리 채우기 값은 뺀다(#829). 앱 안 링크는 인텐트를 거치지 않는다.
        // 대화 링크는 그 대화가 사는 메뉴(노바·롤플레이·tf 모듈 대화) 탭에서 연다(DV-5907).
        ScreenLink.parse(intent.dataString.orEmpty())?.let {
            core.openFromOutside(it)
            return
        }
        // 화면 extra는 알림이 비공개 진입점(NOTIFICATION_ENTRY, exported=false)으로 보낸 것만 믿는다(#829). 다른 앱이 MainActivity로 직접 보낸 extra는 버린다.
        if (intent.component?.className != NOTIFICATION_ENTRY) return
        val menu = intent.getStringExtra(EXTRA_MENU) ?: return
        val route = intent.getStringExtra(EXTRA_ROUTE) ?: return
        val params = runCatching {
            val json = JSONObject(intent.getStringExtra(EXTRA_PARAMS) ?: "{}")
            json.keys().asSequence().associateWith { json.getString(it) }
        }.getOrDefault(emptyMap())
        core.openRequests.value = ScreenLink(menu, route, params)
    }

    companion object {
        const val EXTRA_MENU = "moonlet.menu"
        const val EXTRA_ROUTE = "moonlet.route"
        const val EXTRA_PARAMS = "moonlet.params"
        const val SENTRY_TEST_LINK = "moonlet://debug/sentry-test"

        /** 알림 전용 진입점 — 매니페스트의 비공개 activity-alias(MainActivity를 가리킴). 다른 앱은 이 이름으로 열 수 없다(#829). */
        const val NOTIFICATION_ENTRY = "com.stellaforge.moonlet.android.NotificationEntry"

        /** 알림을 누르면 열 인텐트: 비공개 진입점으로 화면(menu·route·params)을 싣는다. */
        fun notificationIntent(context: Context, menu: String?, route: String?, params: String?): Intent =
            Intent().setClassName(context, NOTIFICATION_ENTRY)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .putExtra(EXTRA_MENU, menu)
                .putExtra(EXTRA_ROUTE, route)
                .putExtra(EXTRA_PARAMS, params)
    }

    override fun onDestroy() {
        val tunnel = (application as MoonletApplication).vpnTunnel
        if (tunnel.consentLauncher != null && !isChangingConfigurations) tunnel.consentLauncher = null
        super.onDestroy()
    }
}
