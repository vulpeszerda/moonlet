package com.stellaforge.moonlet.android.update

import android.app.Application
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import com.stellaforge.moonlet.android.BuildConfig
import com.stellaforge.moonlet.core.update.AppInstaller
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.InstallResult
import com.stellaforge.moonlet.core.update.UpdateDownload
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Play 없이 앱이 스스로를 업데이트한다.
 * 받은 APK는 서버가 알려 준 SHA-256으로 검증하고, 설치 시 Android가 서명 키 일치(같은 전용 키)를 다시 확인한다.
 * Android 12+에서는 Moonlet이 설치한 적이 있으면(설치 출처가 Moonlet) 확인 창 없이 업데이트된다.
 */
class PackageInstallerUpdater(private val app: Application) : AppInstaller {
    override val platformKey = "android"
    override val currentVersionCode = BuildConfig.VERSION_CODE

    override suspend fun downloadAndInstall(
        release: AppRelease,
        download: UpdateDownload,
        onProgress: (Float) -> Unit,
    ): InstallResult {
        if (!app.packageManager.canRequestPackageInstalls()) {
            app.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${app.packageName}"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            )
            return InstallResult.NeedsPermission
        }
        // 받기·검증·설치 시작은 포그라운드 서비스가 맡는다. 앱을 내려도 끊기지 않는다(LEADER-446).
        // 서비스를 못 띄우면 예전처럼 여기서 받는다(앱을 내리면 끊기지만 업데이트 길은 남는다).
        return UpdateDownloadService.run(
            app,
            UpdateDownloadService.Task(release, onProgress) { progress -> downloadAndInstallNow(release, download, progress) },
        ) ?: downloadAndInstallNow(release, download, onProgress)
    }

    private suspend fun downloadAndInstallNow(
        release: AppRelease,
        download: UpdateDownload,
        onProgress: (Float) -> Unit,
    ): InstallResult = withContext(Dispatchers.IO) {
        val apk = try {
            downloadVerified(release, download, onProgress)
        } catch (e: Exception) {
            return@withContext InstallResult.Failed(e.message ?: "다운로드 실패")
        }
        try {
            install(apk, release.versionCode)
            InstallResult.Started
        } catch (e: Exception) {
            InstallResult.Failed(e.message ?: "설치를 시작하지 못했습니다")
        }
    }

    private fun downloadVerified(release: AppRelease, download: UpdateDownload, onProgress: (Float) -> Unit): File {
        val dir = File(app.cacheDir, "updates").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() } // 이전에 받다 만 파일 정리
        val target = File(dir, "moonlet-${release.versionCode}.apk")

        val connection = (URL(download.url).openConnection() as HttpURLConnection).apply {
            setRequestProperty("Authorization", "Bearer ${download.bearerToken}")
            connectTimeout = 15_000
            readTimeout = 30_000
        }
        try {
            if (connection.responseCode != 200) error("다운로드 실패 (HTTP ${connection.responseCode})")
            val total = connection.contentLengthLong.takeIf { it > 0 } ?: release.size
            val digest = MessageDigest.getInstance("SHA-256")
            connection.inputStream.use { input ->
                target.outputStream().use { output ->
                    val buffer = ByteArray(64 * 1024)
                    var read = 0L
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        output.write(buffer, 0, n)
                        digest.update(buffer, 0, n)
                        read += n
                        if (total > 0) onProgress((read.toFloat() / total).coerceIn(0f, 1f))
                    }
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (!actual.equals(release.sha256, ignoreCase = true)) {
                target.delete()
                error("파일 검증에 실패했습니다(해시 불일치)")
            }
            return target
        } finally {
            connection.disconnect()
        }
    }

    private fun install(apk: File, versionCode: Int) {
        val installer = app.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(app.packageName)
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            if (Build.VERSION.SDK_INT >= 34) setPackageSource(PackageInstaller.PACKAGE_SOURCE_DOWNLOADED_FILE)
        }
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            session.openWrite("moonlet-$versionCode.apk", 0, apk.length()).use { out ->
                apk.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            val callback = PendingIntent.getBroadcast(
                app,
                sessionId,
                Intent(app, InstallResultReceiver::class.java).setAction(InstallResultReceiver.ACTION),
                // 시스템이 결과 extra를 채워 넣어야 하므로 MUTABLE
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            session.commit(callback.intentSender)
        }
    }
}
