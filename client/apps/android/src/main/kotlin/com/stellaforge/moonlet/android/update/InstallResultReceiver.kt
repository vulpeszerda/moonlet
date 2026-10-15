package com.stellaforge.moonlet.android.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.util.Log
import androidx.core.content.IntentCompat
import com.stellaforge.moonlet.android.MoonletApplication

/** PackageInstaller 세션 결과. 사용자 확인이 필요하면 시스템 확인 창을 띄운다. */
class InstallResultReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val app = context.applicationContext as MoonletApplication
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java)
                    ?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    ?.let(context::startActivity)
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
    }
}
