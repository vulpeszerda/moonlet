package com.stellaforge.moonlet.android.update

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.IntentCompat
import com.stellaforge.moonlet.android.MoonletApplication

/** PackageInstaller 세션 결과. 사용자 확인이 필요하면 시스템 확인 창을 띄운다. */
class InstallResultReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val app = context.applicationContext as MoonletApplication
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java)
                    ?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) ?: return
                if (app.isInForeground) {
                    context.startActivity(confirm)
                } else {
                    // 앱을 내린 동안 받기가 끝났다. 백그라운드에서는 확인 창을 바로 띄울 수 없어서,
                    // 알림을 누르거나 앱을 다시 열면 확인 창이 뜨게 한다.
                    pendingConfirm = confirm
                    showConfirmNotification(context, confirm)
                }
            }
            // 성공하면 프로세스가 새 버전으로 교체되므로 할 일이 없다.
            PackageInstaller.STATUS_SUCCESS -> Log.i(TAG, "업데이트 설치 완료")
            PackageInstaller.STATUS_FAILURE_ABORTED -> app.core.updates.onInstallFailed("설치를 취소했어요")
            else -> {
                val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
                Log.w(TAG, "업데이트 설치 실패 status=$status $message")
                app.core.updates.onInstallFailed(message ?: "설치에 실패했습니다($status)")
            }
        }
    }

    companion object {
        const val ACTION = "com.stellaforge.moonlet.INSTALL_RESULT"
        private const val TAG = "Moonlet"
        private const val CONFIRM_NOTIFICATION_ID = 7003

        @Volatile private var pendingConfirm: Intent? = null

        /** 앱이 앞으로 나오면 부른다. 앱을 내린 동안 미뤄 둔 설치 확인 창을 띄운다. */
        fun showPendingConfirm(context: Context) {
            val confirm = pendingConfirm ?: return
            pendingConfirm = null
            context.getSystemService(NotificationManager::class.java).cancel(CONFIRM_NOTIFICATION_ID)
            runCatching { context.startActivity(confirm) }.onFailure { Log.w(TAG, "설치 확인 창을 띄우지 못함", it) }
        }

        private fun showConfirmNotification(context: Context, confirm: Intent) {
            UpdateDownloadService.ensureChannel(context)
            val tap = PendingIntent.getActivity(context, 0, confirm, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val notification = NotificationCompat.Builder(context, UpdateDownloadService.CHANNEL_ID)
                .setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle("Moonlet 업데이트 준비됐어요")
                .setContentText("눌러서 설치해 주세요")
                .setAutoCancel(true)
                .setContentIntent(tap)
                .build()
            runCatching {
                context.getSystemService(NotificationManager::class.java).notify(CONFIRM_NOTIFICATION_ID, notification)
            }.onFailure { Log.w(TAG, "설치 확인 알림을 띄우지 못함", it) }
        }
    }
}
