package com.stellaforge.moonlet.ui.sdui

import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarResult
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/*
 * 입력창 말로 입력(집주인 지시 LEADER-1305, 답 UP-387 B 펼친 아랫줄 · UP-388 맥미니 whisper, 명세 UX-402).
 * 마이크를 누르면 녹음 → 다시 누르면(또는 2분) 녹음을 서버에 올려 받아쓴 글을 입력 칸 끝에 채운다. 보내지는 않는다.
 * 녹음은 플랫폼마다([rememberVoiceRecorder] — Android AudioRecord · 데스크톱 javax.sound). iOS·웹은 null이라 마이크가 없다.
 */

/** 녹음 샘플링(Hz) — 서버 whisper가 바로 쓰는 16kHz 모노 16비트. */
internal const val VOICE_RATE = 16_000

/** 녹음은 이만큼에서 저절로 끝나고 그때까지를 받아쓴다(ms, UX-402). */
internal const val VOICE_MAX_MILLIS = 120_000L

/** 플랫폼 녹음기. 한 번에 하나만 녹음한다. */
internal interface VoiceRecorder {
    /** 마이크 권한을 (필요하면) 묻고 녹음을 시작한다. 권한이 없으면 false. 그 밖의 실패는 예외. */
    suspend fun start(): Boolean

    /** 녹음을 멈추고 WAV([wav]). 녹음 중이 아니었으면 null. */
    suspend fun stop(): ByteArray?

    /** 녹음을 버린다(화면을 떠남). */
    fun cancel()

    /** 권한을 거절한 뒤 앱 설정 화면을 여는 길(Android). 없으면 null. */
    val openSettings: (() -> Unit)?
}

/** 이 기기의 녹음기. 녹음할 수 없는 플랫폼(iOS·웹)은 null — 마이크를 그리지 않는다. */
@Composable
internal expect fun rememberVoiceRecorder(): VoiceRecorder?

/** 받아쓰기 = 녹음기 + 서버 길. [ChatComposer]가 [LocalDictation]으로 받는다. */
internal class Dictation(val recorder: VoiceRecorder, val transcribe: suspend (ByteArray) -> String)

/** null이면 마이크가 없다(집주인이 아님 · 녹음할 수 없는 기기 · 시험). */
internal val LocalDictation = staticCompositionLocalOf<Dictation?> { null }

/**
 * 로그인한 화면 전체에 받아쓰기를 내려 준다. 받아쓰기 서버 길은 그리핀 사용자(집주인)만 부를 수 있어(서버 `_owner`),
 * 가족 앱에는 마이크가 생기지 않는다 — 가족이 쓰는 기사 토론 노바 입력창에 눌러도 안 되는 버튼이 생기지 않게.
 */
@Composable
internal fun DictationScope(core: MoonletCore, me: Me, content: @Composable () -> Unit) {
    val recorder = if (me.user.isOwner) rememberVoiceRecorder() else null
    val dictation = remember(recorder, core) { recorder?.let { r -> Dictation(r) { core.api.transcribe(it) } } }
    CompositionLocalProvider(LocalDictation provides dictation, content = content)
}

/** 16비트 모노 PCM(리틀 엔디언) → WAV 파일 바이트. */
internal fun wav(pcm: ByteArray, rate: Int = VOICE_RATE): ByteArray {
    val out = ByteArray(44 + pcm.size)
    fun str(at: Int, s: String) = s.forEachIndexed { i, ch -> out[at + i] = ch.code.toByte() }
    fun int(at: Int, v: Int) { for (i in 0 until 4) out[at + i] = (v ushr (8 * i)).toByte() }
    fun short(at: Int, v: Int) { out[at] = v.toByte(); out[at + 1] = (v ushr 8).toByte() }
    str(0, "RIFF"); int(4, 36 + pcm.size); str(8, "WAVE")
    str(12, "fmt "); int(16, 16); short(20, 1); short(22, 1); int(24, rate); int(28, rate * 2); short(32, 2); short(34, 16)
    str(36, "data"); int(40, pcm.size)
    pcm.copyInto(out, 44)
    return out
}

/** 받아쓴 글을 입력 칸 끝에 붙인다 — 이미 쓴 글이 있으면 띄어쓰기 한 칸 뒤에, 커서는 끝. 빈 글이면 null(아무것도 안 넣음). */
internal fun appendDictated(text: TextFieldValue, got: String): TextFieldValue? {
    val add = got.trim()
    if (add.isEmpty()) return null
    val base = text.text
    val joined = if (base.isEmpty() || base.last().isWhitespace()) base + add else "$base $add"
    return TextFieldValue(joined, TextRange(joined.length))
}

internal enum class VoiceState { IDLE, LISTENING, TRANSCRIBING }

/** 마이크 누름 → 듣는 중 → 다시 누름(또는 2분) → 받아쓰는 중 → 쉬는 중. 입력창 하나가 하나씩 갖는다. */
@Stable
internal class VoiceInput(private val dictation: Dictation, private val scope: CoroutineScope) {
    var state by mutableStateOf(VoiceState.IDLE)
        private set

    /** 그리는 동안 늘 지금 값으로 바꿔 끼운다(받아쓰기가 끝날 때의 입력 칸 글에 붙이게). */
    var text: () -> TextFieldValue = { TextFieldValue() }
    var onText: (TextFieldValue) -> Unit = {}
    /** 글을 채운 뒤 — 입력창이 커서를 입력 칸 끝으로 돌려놓는다(데스크톱은 마이크를 누르면 포커스가 버튼으로 간다). */
    var onFilled: () -> Unit = {}
    var snackbar: SnackbarSpot? = null

    /** 녹음이 실제로 시작됐다(권한 창이 떠 있는 동안은 거짓 — 그때 다시 눌러도 멈추지 않는다). */
    private var recording = false
    private var limit: Job? = null

    fun toggle() {
        when (state) {
            VoiceState.IDLE -> listen()
            VoiceState.LISTENING -> if (recording) finish()
            VoiceState.TRANSCRIBING -> Unit
        }
    }

    private fun listen() {
        state = VoiceState.LISTENING
        scope.launch {
            val ok = try {
                dictation.recorder.start()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                state = VoiceState.IDLE
                tell(FAILED)
                return@launch
            }
            if (!ok) {
                state = VoiceState.IDLE
                denied()
                return@launch
            }
            recording = true
            limit = scope.launch {
                delay(VOICE_MAX_MILLIS)
                if (state == VoiceState.LISTENING) finish()
            }
        }
    }

    private fun finish() {
        limit?.cancel()
        recording = false
        state = VoiceState.TRANSCRIBING
        scope.launch {
            try {
                val audio = dictation.recorder.stop()
                val filled = audio?.let { appendDictated(text(), dictation.transcribe(it)) }
                if (filled != null) {
                    onText(filled)
                    onFilled()
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                tell(FAILED)
            } finally {
                state = VoiceState.IDLE
            }
        }
    }

    /** 입력창이 사라진다 — 듣던 것은 버린다. */
    fun dispose() {
        limit?.cancel()
        if (state == VoiceState.LISTENING) dictation.recorder.cancel()
    }

    private fun tell(message: String) {
        val spot = snackbar ?: return
        scope.launch { spot.host.showSnackbar(message, withDismissAction = true) }
    }

    private fun denied() {
        val spot = snackbar ?: return
        val settings = dictation.recorder.openSettings
        scope.launch {
            val r = spot.host.showSnackbar(DENIED, actionLabel = settings?.let { "설정" }, withDismissAction = settings == null,
                duration = SnackbarDuration.Short)
            if (r == SnackbarResult.ActionPerformed) settings?.invoke()
        }
    }

    companion object {
        const val DENIED = "마이크 권한이 없어 말로 입력할 수 없어요"
        const val FAILED = "받아쓰지 못했어요 — 다시 눌러 주세요"
        const val LISTENING_HINT = "듣는 중 — 마이크를 다시 누르면 끝나요"
        const val TRANSCRIBING_HINT = "받아쓰는 중…"
    }
}
