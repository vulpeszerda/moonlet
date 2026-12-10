package com.stellaforge.moonlet.ui.sdui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import java.io.ByteArrayOutputStream
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Android: AudioRecord(음성 인식용 마이크 입력)로 16kHz 모노 16비트. RECORD_AUDIO 권한은 처음 누를 때 시스템 창으로 한 번 묻는다.
 * 거절하면 false — 입력창이 "마이크 권한이 없어…" 스낵바에 [설정]을 붙인다([openSettings] = 이 앱의 시스템 설정 화면).
 */
@Composable
internal actual fun rememberVoiceRecorder(): VoiceRecorder? {
    val context = LocalContext.current
    val recorder = remember(context) { AndroidRecorder(context.applicationContext) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { recorder.answer(it) }
    recorder.ask = { launcher.launch(Manifest.permission.RECORD_AUDIO) }
    return recorder
}

private class AndroidRecorder(private val app: Context) : VoiceRecorder {
    var ask: () -> Unit = {}
    private var pending: CompletableDeferred<Boolean>? = null
    @Volatile private var record: AudioRecord? = null
    private var pcm: ByteArrayOutputStream? = null
    private var reader: Thread? = null

    fun answer(granted: Boolean) {
        pending?.complete(granted)
        pending = null
    }

    override val openSettings: (() -> Unit) = {
        val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", app.packageName, null))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        runCatching { app.startActivity(intent) }
    }

    override suspend fun start(): Boolean {
        if (ContextCompat.checkSelfPermission(app, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            val answer = CompletableDeferred<Boolean>()
            pending?.cancel()
            pending = answer
            ask()
            if (!answer.await()) return false
        }
        withContext(Dispatchers.IO) { open() }
        return true
    }

    @SuppressLint("MissingPermission") // 위 start()가 권한을 확인한 뒤에만 부른다
    private fun open() {
        cancel()
        val min = AudioRecord.getMinBufferSize(VOICE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, VOICE_RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(min, VOICE_RATE / 5 * 2) * 2)
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            error("마이크를 열 수 없어요")
        }
        val out = ByteArrayOutputStream()
        rec.startRecording()
        record = rec
        pcm = out
        reader = Thread({
            val buf = ByteArray(VOICE_RATE / 5 * 2) // 0.2초
            while (record === rec) {
                val n = rec.read(buf, 0, buf.size)
                if (n > 0) synchronized(out) { out.write(buf, 0, n) } else if (n < 0) break
            }
        }, "moonlet-voice").apply { isDaemon = true; start() }
    }

    override suspend fun stop(): ByteArray? = withContext(Dispatchers.IO) {
        val rec = record ?: return@withContext null
        val out = pcm ?: return@withContext null
        record = null
        pcm = null
        runCatching { rec.stop() }
        reader?.join(1_000)
        reader = null
        rec.release()
        wav(synchronized(out) { out.toByteArray() })
    }

    override fun cancel() {
        val rec = record ?: return
        record = null
        pcm = null
        runCatching { rec.stop() }
        reader?.join(500)
        reader = null
        rec.release()
    }
}
