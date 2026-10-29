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
import org.json.JSONObject
import java.lang.ref.WeakReference

class MainActivity : ComponentActivity() {
    private val notificationPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    // 시스템 VPN 연결 동의 창. 결과는 화면이 다시 만들어져도(회전 등) 터널 쪽에서 기다리던 연결 요청으로 간다.
    private val vpnConsent = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        (application as MoonletApplication).vpnTunnel.onConsentResult(it.resultCode == RESULT_OK)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        // 앱이 항상 어두운 우주 테마라 시스템 바 아이콘도 항상 밝게 둔다.
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        super.onCreate(savedInstanceState)
        val app = application as MoonletApplication
        app.currentActivity = WeakReference(this)
        app.vpnTunnel.consentLauncher = { vpnConsent.launch(it) }
        if (Build.VERSION.SDK_INT >= 33) notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        setContent { MoonletApp(app.core) }
        if (savedInstanceState == null) openLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openLink(intent)
    }

    /** 알림이 담아 온 화면(tf 의견 요청 → 티켓 화면)을 연다. */
    private fun openLink(intent: Intent) {
        val menu = intent.getStringExtra(EXTRA_MENU) ?: return
        val route = intent.getStringExtra(EXTRA_ROUTE) ?: return
        val params = runCatching {
            val json = JSONObject(intent.getStringExtra(EXTRA_PARAMS) ?: "{}")
            json.keys().asSequence().associateWith { json.getString(it) }
        }.getOrDefault(emptyMap())
        (application as MoonletApplication).core.openRequests.value = ScreenLink(menu, route, params)
    }

    companion object {
        const val EXTRA_MENU = "moonlet.menu"
        const val EXTRA_ROUTE = "moonlet.route"
        const val EXTRA_PARAMS = "moonlet.params"
    }

    override fun onDestroy() {
        val tunnel = (application as MoonletApplication).vpnTunnel
        if (tunnel.consentLauncher != null && !isChangingConfigurations) tunnel.consentLauncher = null
        super.onDestroy()
    }
}
