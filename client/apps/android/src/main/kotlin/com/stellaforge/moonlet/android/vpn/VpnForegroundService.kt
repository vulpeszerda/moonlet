package com.stellaforge.moonlet.android.vpn

import android.app.ForegroundServiceStartNotAllowedException
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.stellaforge.moonlet.android.MainActivity
import com.stellaforge.moonlet.android.MoonletApplication
import com.stellaforge.moonlet.core.vpn.VpnStatus
import com.stellaforge.moonlet.ui.vpn.formatBytes
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

/**
 * 터널이 올라가 있는 동안 떠 있는 포그라운드 서비스. 프로세스가 백그라운드에서 정리되지 않게 붙잡고,
 * 상단에 연결 위치·사용량 알림과 '연결 끊기' 버튼을 보여 준다. 터널이 내려가면 스스로 멈춘다.
 *
 * 터널 자체(VpnService)는 WireGuard 라이브러리의 GoBackend.VpnService가 맡는다.
 */
class VpnForegroundService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var watcher: Job? = null

    private val tunnel get() = (application as MoonletApplication).vpnTunnel

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_DISCONNECT) {
            scope.launch { tunnel.disconnect() }
            return START_NOT_STICKY
        }
        // startForegroundService 뒤에는 몇 초 안에 반드시 startForeground를 불러야 한다.
        if (!enterForeground(notification(tunnel.status.value))) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (watcher == null) watcher = scope.launch { watch() }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private suspend fun watch() {
        tunnel.status.collectLatest { status ->
            when (status) {
                is VpnStatus.Connecting -> notify(notification(status))
                is VpnStatus.Connected -> while (true) {
                    // 사용량은 5초마다 갱신한다(알림을 너무 자주 바꾸면 시스템이 무시한다).
                    notify(notification(status))
                    delay(5_000)
                }
                VpnStatus.Disconnected, is VpnStatus.Failed -> {
                    ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
                    stopSelf()
                }
            }
        }
    }

    private fun enterForeground(notification: Notification): Boolean {
        ensureChannel(this)
        return try {
            if (Build.VERSION.SDK_INT >= 34) {
                // VPN 동의를 받은 앱은 systemExempted를 쓸 수 있다. 기기 정책 등으로 거부되면 specialUse로 물러선다.
                try {
                    startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SYSTEM_EXEMPTED)
                } catch (e: Exception) {
                    Log.i(TAG, "systemExempted 거부, specialUse로 시작: ${e.message}")
                    startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
                }
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
            true
        } catch (e: Exception) {
            if (Build.VERSION.SDK_INT >= 31 && e is ForegroundServiceStartNotAllowedException) {
                Log.w(TAG, "백그라운드에서 포그라운드 서비스를 시작할 수 없음 — 터널은 VpnService만으로 유지", e)
            } else {
                Log.w(TAG, "포그라운드 서비스 시작 실패", e)
            }
            false
        }
    }

    private fun notify(notification: Notification) {
        getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
    }

    private fun notification(status: VpnStatus): Notification {
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val disconnect = PendingIntent.getService(
            this,
            1,
            Intent(this, VpnForegroundService::class.java).setAction(ACTION_DISCONNECT),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val (title, text) = when (status) {
            is VpnStatus.Connected -> {
                val traffic = tunnel.traffic()
                "${status.nodeName} 경유 중" to (traffic?.let { "받음 ${formatBytes(it.rxBytes)} · 보냄 ${formatBytes(it.txBytes)}" } ?: "연결됨")
            }
            is VpnStatus.Connecting -> "${status.nodeName}에 연결하는 중" to "잠시만 기다려 주세요"
            else -> "VPN" to "연결 안 됨"
        }
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_lock_lock)
            .setContentTitle(title)
            .setContentText(text)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(status is VpnStatus.Connected)
            .apply { if (status is VpnStatus.Connected) setWhen(status.sinceEpochMillis).setUsesChronometer(true) }
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setContentIntent(open)
            .addAction(0, "연결 끊기", disconnect)
            .build()
    }

    companion object {
        private const val TAG = "MoonletVpn"
        private const val CHANNEL_ID = "vpn"
        private const val NOTIFICATION_ID = 7001
        private const val ACTION_DISCONNECT = "com.stellaforge.moonlet.vpn.DISCONNECT"

        fun startIntent(context: Context) = Intent(context, VpnForegroundService::class.java)

        fun ensureChannel(context: Context) {
            // 상주 알림이라 소리·진동 없이 조용히 둔다.
            val channel = NotificationChannel(CHANNEL_ID, "VPN 연결", NotificationManager.IMPORTANCE_LOW)
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }
}
