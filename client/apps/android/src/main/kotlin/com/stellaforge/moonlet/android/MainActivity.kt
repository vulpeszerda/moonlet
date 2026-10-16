package com.stellaforge.moonlet.android

import android.Manifest
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import com.stellaforge.moonlet.ui.MoonletApp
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
    }

    override fun onDestroy() {
        val tunnel = (application as MoonletApplication).vpnTunnel
        if (tunnel.consentLauncher != null && !isChangingConfigurations) tunnel.consentLauncher = null
        super.onDestroy()
    }
}
