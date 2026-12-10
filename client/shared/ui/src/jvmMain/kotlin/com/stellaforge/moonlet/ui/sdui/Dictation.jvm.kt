package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import java.io.ByteArrayOutputStream
import javax.sound.sampled.AudioFormat
import javax.sound.sampled.AudioSystem
import javax.sound.sampled.LineUnavailableException
import javax.sound.sampled.TargetDataLine
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** 데스크톱(macOS·Windows): javax.sound 기본 마이크로 16kHz 모노 16비트. macOS는 처음 열 때 시스템이 권한을 묻는다(Info.plist 설명). */
@Composable
internal actual fun rememberVoiceRecorder(): VoiceRecorder? = remember { JvmRecorder() }

private class JvmRecorder : VoiceRecorder {
    private val format = AudioFormat(VOICE_RATE.toFloat(), 16, 1, true, false)
    private var line: TargetDataLine? = null
    private var pcm: ByteArrayOutputStream? = null
    private var reader: Thread? = null

    override val openSettings: (() -> Unit)? = null

    override suspend fun start(): Boolean = withContext(Dispatchers.IO) {
        cancel()
        val l = try {
            AudioSystem.getTargetDataLine(format).apply { open(format) }
        } catch (e: SecurityException) {
            return@withContext false
        } catch (e: LineUnavailableException) {
            throw IllegalStateException("마이크를 열 수 없어요", e)
        } catch (e: IllegalArgumentException) {
            throw IllegalStateException("마이크가 없어요", e)
        }
        val out = ByteArrayOutputStream()
        l.start()
        reader = Thread({
            val buf = ByteArray(VOICE_RATE / 5 * 2) // 0.2초
            while (l.isOpen) {
                val n = l.read(buf, 0, buf.size)
                if (n > 0) synchronized(out) { out.write(buf, 0, n) } else if (n < 0) break
            }
        }, "moonlet-voice").apply { isDaemon = true; start() }
        line = l
        pcm = out
        true
    }

    override suspend fun stop(): ByteArray? = withContext(Dispatchers.IO) {
        val l = line ?: return@withContext null
        val out = pcm ?: return@withContext null
        line = null
        pcm = null
        l.stop()
        l.close()
        reader?.join(1_000)
        reader = null
        wav(synchronized(out) { out.toByteArray() })
    }

    override fun cancel() {
        line?.let { it.stop(); it.close() }
        line = null
        pcm = null
        reader = null
    }
}
