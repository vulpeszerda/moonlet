package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat

/**
 * 입력창 말로 입력(집주인 지시 LEADER-1305, UX-402 안 B): 마이크는 펼친 아랫줄 보내기 왼쪽에만. 누르면 듣는 중(강조색 원) →
 * 다시 누르면 받아쓴 글이 입력 칸 끝에(띄어쓰기 한 칸 뒤) 들어오고 보내지지 않는다. 입력창 360×260dp, 그림은 build/composer-voice/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ComposerVoiceTest {
    private val out = File("build/composer-voice").apply { mkdirs() }

    private class Fake(var granted: Boolean = true, var said: String = "테스트를 돌려 줘") : VoiceRecorder {
        val calls = mutableListOf<String>()
        var on = false
        override suspend fun start(): Boolean { calls += "start"; on = granted; return granted }
        override suspend fun stop(): ByteArray? { calls += "stop"; val was = on; on = false; return if (was) wav(ByteArray(3200)) else null }
        override fun cancel() { calls += "cancel"; on = false }
        override val openSettings: (() -> Unit)? = null
    }

    private class Run(val scene: ImageComposeScene, val rec: Fake, val sent: List<String>, val heard: List<Int>,
                      val text: () -> TextFieldValue, val colors: () -> MoonletColors)

    private var clock = 0L

    private fun frames(scene: ImageComposeScene, n: Int = 30) {
        repeat(n) { scene.render(clock); clock += 16_000_000L }
    }

    private fun run(start: String = "", rec: Fake = Fake(), block: Run.() -> Unit) {
        var text by mutableStateOf(TextFieldValue(start, TextRange(start.length)))
        var colors: MoonletColors? = null
        val sent = mutableListOf<String>()
        val heard = mutableListOf<Int>()
        val dictation = Dictation(rec) { heard += it.size; rec.said }
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                colors = MoonletTheme.colors
                CompositionLocalProvider(LocalDictation provides dictation) {
                    Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bg).dismissComposerOnTap(LocalFocusManager.current),
                        contentAlignment = Alignment.BottomCenter) {
                        ChatComposer(
                            text = text, onText = { text = it }, placeholder = "메시지를 적어요", hint = null, enabled = true,
                            files = emptyList(), onRemoveFile = {}, attach = false, tiles = null, room = false, plusMenu = null,
                            tools = listOf({ m -> ToolChip("opus · 중간", m) {} }, { m -> ToolChip("fix/issue-1305-voice", m) {} }),
                            sending = false, onSend = { sent += text.text }, onStop = null, onOpenLink = {}, enterToSend = false,
                        )
                    }
                }
            }
        }
        try {
            frames(scene)
            Run(scene, rec, sent, heard, { text }, { colors!! }).block()
        } finally {
            scene.close()
        }
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    private fun Run.shot(name: String) = File(out, "$name.png").writeBytes(scene.render(clock).encodeToData(EncodedImageFormat.PNG)!!.bytes)

    /** 마이크 원 안 한 점(아이콘을 비켜 원 왼쪽 안)의 색. */
    private fun Run.micFill(): Color = Color(Bitmap.makeFromImage(scene.render(clock)).getColor(MIC_X.toInt() - 15, BUTTON_Y.toInt()))

    private fun near(a: Color, b: Color) = (a.red - b.red) * (a.red - b.red) + (a.green - b.green) * (a.green - b.green) + (a.blue - b.blue) * (a.blue - b.blue) < 0.01f

    @Test
    fun collapsedPillHasNoMic() {
        run {
            shot("0-collapsed")
            // 접힌 알약의 마이크 자리를 누르면 입력 칸을 누른 것 — 녹음은 시작하지 않는다
            tap(MIC_X, BUTTON_Y)
            assertTrue(rec.calls.isEmpty(), "접힌 입력창에는 마이크가 없다: ${rec.calls}")
        }
    }

    @Test
    fun micFillsTextAfterWhatIsWrittenAndDoesNotSend() {
        run(start = "로그인 화면 고쳐 줘.") {
            tap(WIDTH / 2f, BUTTON_Y) // 입력 칸을 눌러 펼친다
            shot("1-open")
            assertTrue(!near(micFill(), colors().accent), "쉬는 중 마이크는 회색 원")
            tap(MIC_X, BUTTON_Y)
            assertEquals(listOf("start"), rec.calls)
            assertTrue(near(micFill(), colors().accent), "듣는 중 마이크는 강조색 원")
            shot("2-listening")
            tap(SEND_X, BUTTON_Y)
            assertTrue(sent.isEmpty(), "듣는 동안 보내기는 꺼짐")
            tap(WIDTH / 2f, 10f) // 입력창 밖 — 듣는 중이면 접지 않는다
            tap(MIC_X, BUTTON_Y)
            assertEquals(listOf("start", "stop"), rec.calls, "듣는 중에 입력창 밖을 눌러도 접히지 않아 마이크를 다시 누를 수 있다")
            assertEquals(listOf(44 + 3200), heard, "녹음 WAV를 서버 길로 보냈다")
            assertEquals("로그인 화면 고쳐 줘. 테스트를 돌려 줘", text().text, "쓴 글 뒤 한 칸 띄우고 붙인다")
            assertEquals(TextRange(text().text.length), text().selection, "커서는 끝")
            assertTrue(sent.isEmpty(), "받아쓴 글은 보내지 않는다")
            shot("3-filled")
            // 채운 뒤 커서가 입력 칸에 돌아와 펼친 채다 — 마이크를 한 번 더 누르면 또 듣는다
            tap(MIC_X, BUTTON_Y)
            assertEquals(listOf("start", "stop", "start"), rec.calls, "채운 뒤에도 펼친 채(입력 칸 포커스)")
        }
    }

    @Test
    fun deniedPermissionGoesBackToIdleAndCanAskAgain() {
        run(rec = Fake(granted = false)) {
            tap(WIDTH / 2f, BUTTON_Y)
            tap(MIC_X, BUTTON_Y)
            assertTrue(!near(micFill(), colors().accent), "권한 거절이면 쉬는 중으로")
            // 데스크톱(이 시험)은 마우스로 누른 버튼이 포커스를 가져가 입력창이 접힌다 — 다시 펼쳐 누른다(Android 손가락 누름은 포커스를 안 옮긴다)
            tap(WIDTH / 2f, BUTTON_Y)
            tap(MIC_X, BUTTON_Y)
            assertEquals(listOf("start", "start"), rec.calls, "다시 누르면 다시 묻는다")
            assertEquals("", text().text)
        }
    }

    @Test
    fun emptyTranscriptAddsNothing() {
        run(start = "그대로", rec = Fake(said = "  ")) {
            tap(WIDTH / 2f, BUTTON_Y)
            tap(MIC_X, BUTTON_Y)
            tap(MIC_X, BUTTON_Y)
            assertEquals("그대로", text().text)
        }
    }

    @Test
    fun appendAndWav() {
        assertNull(appendDictated(TextFieldValue("a"), " "))
        assertEquals("말", appendDictated(TextFieldValue(""), " 말 ")!!.text)
        assertEquals("앞 말", appendDictated(TextFieldValue("앞 "), "말")!!.text)
        assertEquals("앞\n말", appendDictated(TextFieldValue("앞\n"), "말")!!.text)
        val w = wav(ByteArray(10) { it.toByte() })
        assertEquals("RIFF", w.copyOfRange(0, 4).decodeToString())
        assertEquals("WAVE", w.copyOfRange(8, 12).decodeToString())
        assertEquals(54, w.size)
        assertEquals(16_000, (w[24].toInt() and 0xff) or ((w[25].toInt() and 0xff) shl 8))
        assertEquals(10, w[40].toInt())
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 260
        /** 아랫줄 가운데 y: 바깥 아래 8 · 테두리 1 · 안쪽 8 · 40dp 원의 반. */
        const val BUTTON_Y = (HEIGHT - 8 - 1 - 8 - 20).toFloat()
        const val SEND_X = (WIDTH - 1 - 8 - 20).toFloat()
        /** 보내기 왼쪽 8 · 40dp 마이크의 가운데. */
        const val MIC_X = SEND_X - 20 - 8 - 20
    }
}
