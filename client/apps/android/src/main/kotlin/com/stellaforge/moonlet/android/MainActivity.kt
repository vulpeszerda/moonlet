package com.stellaforge.moonlet.android

import android.Manifest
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
import org.json.JSONObject
import java.lang.ref.WeakReference

class MainActivity : ComponentActivity() {
    private val notificationPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    // 시스템 VPN 연결 동의 창. 결과는 화면이 다시 만들어져도(회전 등) 터널 쪽에서 기다리던 연결 요청으로 간다.
    private val vpnConsent = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        (application as MoonletApplication).vpnTunnel.onConsentResult(it.resultCode == RESULT_OK)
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
        ScreenLink.parse(intent.dataString.orEmpty())?.let {
            core.openRequests.value = it
            return
        }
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
    }

    override fun onDestroy() {
        val tunnel = (application as MoonletApplication).vpnTunnel
        if (tunnel.consentLauncher != null && !isChangingConfigurations) tunnel.consentLauncher = null
        super.onDestroy()
    }
}
