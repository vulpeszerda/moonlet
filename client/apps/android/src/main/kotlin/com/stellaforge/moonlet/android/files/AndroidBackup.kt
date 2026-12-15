package com.stellaforge.moonlet.android.files

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.Settings
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequest
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.stellaforge.moonlet.android.MainActivity
import com.stellaforge.moonlet.android.MoonletApplication
import com.stellaforge.moonlet.core.files.BackupItem
import com.stellaforge.moonlet.core.files.BackupLedger
import com.stellaforge.moonlet.core.files.BackupPlatform
import com.stellaforge.moonlet.core.files.BackupScheduler
import com.stellaforge.moonlet.core.files.BackupSource
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.RandomAccessFile
import java.util.concurrent.TimeUnit

/**
 * 휴대폰 자동 백업의 Android 쪽(LEADER-1361 8번, UX-434 #8).
 * - 사진: MediaStore 사진·동영상(카메라·스크린샷 등). 다운로드 폴더에 있는 것은 "다운로드" 쪽이 보낸다.
 * - 다운로드: 내장 저장소 Download 폴더(하위 폴더 포함) — "모든 파일 접근"(이 휴대폰 카드가 쓰는 허용)이 있을 때만 읽힌다.
 * - 언제: WorkManager 하루 한 번, 충전 중 + 측정 안 되는 네트워크(와이파이). 조건이 안 차면 차기를 기다린다.
 */
fun androidBackup(app: MoonletApplication): BackupPlatform =
    BackupPlatform(AndroidBackupSource(app), FileLedger(File(app.filesDir, "backup/sent.txt")), WorkBackupScheduler(app))

internal class AndroidBackupSource(private val app: MoonletApplication) : BackupSource {
    override suspend fun deviceName(): String =
        Settings.Global.getString(app.contentResolver, Settings.Global.DEVICE_NAME)?.takeIf { it.isNotBlank() } ?: Build.MODEL

    private val photoPermissions: Array<String>
        get() = if (Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO)
        else arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)

    private fun granted() = photoPermissions.all { app.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    override suspend fun requestAccess(): Boolean {
        if (granted()) return true
        val activity = app.currentActivity.get() as? MainActivity ?: return false
        return withContext(Dispatchers.Main) { activity.askPermissions(photoPermissions).await() } && granted()
    }

    /** 다운로드 폴더를 직접 읽을 수 있나("모든 파일 접근"). 아니면 다운로드 쪽은 비고, 다운로드 안의 사진은 사진 쪽으로 간다. */
    private fun downloadsReadable(): Boolean =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) Environment.isExternalStorageManager() else granted()

    private val downloadDir: File get() = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)

    override suspend fun photos(): List<BackupItem> = withContext(Dispatchers.IO) {
        if (!granted()) return@withContext emptyList()
        val skipDownloads = downloadsReadable()
        media(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, "i", skipDownloads) + media(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, "v", skipDownloads)
    }

    @Suppress("DEPRECATION")
    private fun media(uri: Uri, kind: String, skipDownloads: Boolean): List<BackupItem> {
        val where = if (Build.VERSION.SDK_INT >= 29) MediaStore.MediaColumns.RELATIVE_PATH else MediaStore.MediaColumns.DATA
        val cols = arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME, MediaStore.MediaColumns.SIZE, where)
        val downloadPrefix = if (Build.VERSION.SDK_INT >= 29) Environment.DIRECTORY_DOWNLOADS + "/" else downloadDir.path + "/"
        val out = mutableListOf<BackupItem>()
        app.contentResolver.query(uri, cols, null, null, "${MediaStore.MediaColumns._ID} ASC")?.use { c ->
            while (c.moveToNext()) {
                val id = c.getLong(0)
                val name = c.getString(1)?.takeIf { it.isNotBlank() } ?: continue
                val size = c.getLong(2)
                if (size <= 0) continue
                if (skipDownloads && c.getString(3).orEmpty().startsWith(downloadPrefix)) continue
                // 이름이 "/"를 품을 수 없게(사진 폴더 아래 바로)
                out += BackupItem(name.replace('/', '_'), size, "m:$kind:$id:$size")
            }
        }
        return out
    }

    override suspend fun downloads(): List<BackupItem> = withContext(Dispatchers.IO) {
        if (!downloadsReadable()) return@withContext emptyList()
        val root = downloadDir
        root.walkTopDown().onEnter { !it.name.startsWith(".") || it == root }
            .filter { it.isFile && !it.name.startsWith(".") && it.length() > 0 }
            .map { f -> f.relativeTo(root).invariantSeparatorsPath.let { BackupItem(it, f.length(), "d:$it:${f.length()}") } }
            .toList()
    }

    override suspend fun read(item: BackupItem, offset: Long, max: Int): ByteArray = withContext(Dispatchers.IO) {
        val key = item.key
        if (key.startsWith("d:")) {
            RandomAccessFile(File(downloadDir, item.rel), "r").use { readAt(it, offset, max) }
        } else {
            val (_, kind, id) = key.split(':')
            val base = if (kind == "v") MediaStore.Video.Media.EXTERNAL_CONTENT_URI else MediaStore.Images.Media.EXTERNAL_CONTENT_URI
            val uri = ContentUris.withAppendedId(base, id.toLong())
            app.contentResolver.openInputStream(uri)!!.use { input ->
                var skip = offset
                while (skip > 0) {
                    val n = input.skip(skip)
                    if (n <= 0) break
                    skip -= n
                }
                val buf = ByteArray(max)
                var got = 0
                while (got < max) {
                    val n = input.read(buf, got, max - got)
                    if (n < 0) break
                    got += n
                }
                buf.copyOf(got)
            }
        }
    }

    private fun readAt(f: RandomAccessFile, offset: Long, max: Int): ByteArray {
        f.seek(offset)
        val buf = ByteArray(max)
        var got = 0
        while (got < max) {
            val n = f.read(buf, got, max - got)
            if (n < 0) break
            got += n
        }
        return buf.copyOf(got)
    }
}

/** 보낸 파일 장부 — 한 줄에 하나, 보낼 때마다 덧붙인다(중간에 멈춰도 보낸 것은 남는다). */
internal class FileLedger(private val file: File) : BackupLedger {
    private val keys: MutableSet<String> by lazy {
        if (file.exists()) file.readLines().filterTo(HashSet()) { it.isNotEmpty() } else HashSet()
    }

    @Synchronized
    override fun has(key: String): Boolean = key in keys

    @Synchronized
    override fun add(key: String) {
        if (!keys.add(key)) return
        file.parentFile?.mkdirs()
        file.appendText(key + "\n")
    }
}

/** 하루 한 번, 충전 중 + 와이파이(측정 안 되는 네트워크). 이미 있으면 그대로 둔다. */
internal class WorkBackupScheduler(private val context: Context) : BackupScheduler {
    override fun schedule() {
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(BackupWorker.NAME, ExistingPeriodicWorkPolicy.KEEP, backupRequest())
    }

    override fun cancel() {
        WorkManager.getInstance(context).cancelUniqueWork(BackupWorker.NAME)
    }
}

/** 자동 백업 작업: 하루 주기, 충전 중 + 측정 안 되는 네트워크(와이파이). */
internal fun backupRequest(): PeriodicWorkRequest =
    PeriodicWorkRequestBuilder<BackupWorker>(1, TimeUnit.DAYS)
        .setConstraints(Constraints.Builder().setRequiresCharging(true).setRequiredNetworkType(NetworkType.UNMETERED).build())
        .build()

/** 정해진 때 한 번. 스위치가 꺼졌거나 이미 도는 중이면 그냥 끝낸다. 실패해도 다음 날 다시 돈다. */
class BackupWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val backup = (applicationContext as MoonletApplication).core.backup ?: return Result.success()
        if (!backup.enabled.value) return Result.success()
        backup.run("auto")
        return Result.success()
    }

    companion object {
        const val NAME = "moonlet-backup"
    }
}
