package com.stellaforge.moonlet.android.update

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
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.InstallResult
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicReference

/**
 * 업데이트 다운로드·검증·설치 시작을 맡는 포그라운드 서비스(LEADER-446).
 * 앱을 내려도 프로세스가 얼거나 정리되지 않게 붙잡고, 상단 알림에 진행률을 보여 준다.
 * 화면(UpdateBanner)은 UpdateManager.state로 진행을 지켜보기만 한다.
 */
class UpdateDownloadService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var running: Task? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val job = pending.getAndSet(null)
        // startForegroundService 뒤에는 몇 초 안에 반드시 startForeground를 불러야 한다.
        if (!enterForeground(notification(job?.release, 0))) {
            job?.result?.complete(null)
            stopSelf()
            return START_NOT_STICKY
        }
        if (job == null) {
            if (running == null) stopSelf()
            return START_NOT_STICKY
        }
        running = job
        scope.launch {
            var shown = 0
            val result = try {
                job.work { progress ->
                    job.onProgress(progress)
                    // 알림은 1%가 바뀔 때만 고친다(너무 자주 바꾸면 시스템이 무시한다).
                    val percent = (progress * 100).toInt()
                    if (percent != shown) {
                        shown = percent
                        notify(notification(job.release, percent))
                    }
                }
            } catch (e: Exception) {
                InstallResult.Failed(e.message ?: "다운로드 실패")
            }
            job.result.complete(result)
            running = null
            ServiceCompat.stopForeground(this@UpdateDownloadService, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
        return START_NOT_STICKY
    }

    /** Android 15+: dataSync 서비스가 하루 한도를 넘기면 시스템이 부른다. 받던 것은 실패로 알린다. */
    override fun onTimeout(startId: Int, fgsType: Int) {
        Log.w(TAG, "업데이트 다운로드 서비스 시간 초과")
        stopSelf()
    }

    override fun onDestroy() {
        running?.result?.complete(InstallResult.Failed("다운로드가 중단됐어요"))
        scope.cancel()
        super.onDestroy()
    }

    private fun enterForeground(notification: Notification): Boolean {
        ensureChannel(this)
        return try {
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
            true
        } catch (e: Exception) {
            Log.w(TAG, "업데이트 다운로드 서비스 시작 실패", e)
            false
        }
    }

    private fun notify(notification: Notification) {
        getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
    }

    private fun notification(release: AppRelease?, percent: Int): Notification {
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(release?.let { "Moonlet ${it.versionName} 받는 중" } ?: "Moonlet 업데이트 받는 중")
            .setContentText("$percent%")
            .setProgress(100, percent, false)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setCategory(NotificationCompat.CATEGORY_PROGRESS)
            .setContentIntent(open)
            .build()
    }

    /** 서비스가 대신 돌릴 일. work는 진행률(0~1)을 알리며 다운로드·검증·설치 시작까지 한다. */
    class Task(
        val release: AppRelease,
        val onProgress: (Float) -> Unit,
        val work: suspend (onProgress: (Float) -> Unit) -> InstallResult,
    ) {
        /** null이면 서비스를 띄우지 못했다(일은 시작 안 함). */
        val result = CompletableDeferred<InstallResult?>()
    }

    companion object {
        private const val TAG = "MoonletUpdate"
        const val CHANNEL_ID = "app_update"
        private const val NOTIFICATION_ID = 7002

        private val pending = AtomicReference<Task?>(null)

        /**
         * 서비스를 띄워 [job]을 맡기고 결과를 기다린다. 앱을 내려도 서비스가 끝까지 돌린다.
         * 서비스를 띄우지 못하면 null — 부른 쪽이 직접 받는다(이 경로가 망가지면 다음 업데이트도 못 받으므로).
         */
        suspend fun run(context: Context, job: Task): InstallResult? {
            pending.set(job)
            try {
                context.startForegroundService(Intent(context, UpdateDownloadService::class.java))
            } catch (e: Exception) {
                Log.w(TAG, "업데이트 다운로드 서비스를 띄우지 못함", e)
                pending.compareAndSet(job, null)
                return null
            }
            return job.result.await()
        }

        fun ensureChannel(context: Context) {
            // 진행 알림이라 소리·진동 없이 조용히 둔다.
            val channel = NotificationChannel(CHANNEL_ID, "앱 업데이트", NotificationManager.IMPORTANCE_LOW)
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }
}
