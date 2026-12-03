package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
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
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.contrastRatio
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat

/**
 * 롤플레이 입력창 OOC 칩·지시 칸(집주인 지시 LEADER-1222, 결정 UP-369, 명세 UX-371): 한 번 보내기에 대사와 지시가 함께 담긴다.
 * 칩 = 커서가 지시 칸에 있음 — 켜면 지시 칸이 열리고 그리로, 끄면 대사 칸으로(지시 글이 있으면 칸이 남아 함께 보내진다).
 * 입력창 360×260dp(폰 폭). 칩 켜짐/꺼짐은 칩 자리 화소 색으로 본다. 그림은 build/roleplay-ooc/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ComposerOocTest {
    private val out = File("build/roleplay-ooc").apply { mkdirs() }

    private class Run(
        val scene: ImageComposeScene,
        val sent: MutableList<Pair<String, String>>,
        val text: () -> TextFieldValue,
        val ooc: () -> TextFieldValue,
        val setOoc: (TextFieldValue) -> Unit,
        val open: () -> Boolean,
        val colors: () -> MoonletColors,
    )

    private fun run(mode: ThemeMode = ThemeMode.LIGHT, start: String = "", block: Run.() -> Unit) {
        var text by mutableStateOf(TextFieldValue(start, TextRange(start.length)))
        var ooc by mutableStateOf(TextFieldValue(""))
        var open by mutableStateOf(false)
        var colors: MoonletColors? = null
        val sent = mutableListOf<Pair<String, String>>()
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(mode) {
                colors = MoonletTheme.colors
                // 대화 화면처럼 빈 곳을 탭하면 입력 칸 포커스를 놓는다(dismissComposerOnTap)
                Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bg).dismissComposerOnTap(LocalFocusManager.current),
                    contentAlignment = Alignment.BottomCenter) {
                    ChatComposer(
                        text = text, onText = { text = it }, placeholder = "메시지를 적어요", hint = null, enabled = true,
                        files = emptyList(), onRemoveFile = {}, attach = false, tiles = null, room = false, plusMenu = null,
                        tools = listOf({ m -> ToolChip("grok-4.7 · 높음", m) {} }),
                        sending = false,
                        // 롤플레이 화면의 보내기(ChatSession.send)처럼 두 칸을 읽어 보내고 비우고 지시 칸을 닫는다
                        onSend = { sent += text.text to ooc.text.trim(); text = TextFieldValue(""); ooc = TextFieldValue(""); open = false },
                        onStop = null, onOpenLink = {}, enterToSend = false,
                        ooc = OocInput(ooc, { ooc = it }, open, { open = it }),
                    )
                }
            }
        }
        try {
            frames(scene)
            Run(scene, sent, { text }, { ooc }, { ooc = it }, { open }, { colors!! }).block()
        } finally {
            scene.close()
        }
    }

    private var clock = 0L

    private fun frames(scene: ImageComposeScene, n: Int = 30) {
        repeat(n) { scene.render(clock); clock += 16_000_000L }
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    private fun Run.bitmap(): Bitmap = Bitmap.makeFromImage(scene.render(clock))

    private fun Run.shot(name: String) = File(out, "$name.png").writeBytes(scene.render(clock).encodeToData(EncodedImageFormat.PNG)!!.bytes)

    /** 칩 자리 화소가 켜진 칩 면(`text`)에 더 가까운가 — 꺼진 칩 면(카드 위 옅은 회색)이 아니라. 누름 물결이 남아 있을 수 있어 같음이 아니라 가까움으로. */
    private fun Run.chipOn(): Boolean {
        val px = Color(bitmap().getColor(CHIP_X.toInt(), BUTTON_Y.toInt() - 14))
        fun d(a: Color, b: Color) = (a.red - b.red) * (a.red - b.red) + (a.green - b.green) * (a.green - b.green) + (a.blue - b.blue) * (a.blue - b.blue)
        return d(px, colors().text) < d(px, colors().surfaceRaised)
    }

    /** 지시 칸(`track` 면)의 세로 가운데 — 없으면 -1. ✕는 오른쪽 끝 40dp. */
    private fun Run.oocBoxY(): Int {
        val bmp = bitmap()
        val track = colors().track.toArgb()
        val ys = (0 until HEIGHT).filter { bmp.getColor(WIDTH - 60, it) == track }
        return if (ys.isEmpty()) -1 else (ys.first() + ys.last()) / 2
    }

    private fun Run.focusDialogue() = tap(WIDTH / 2f, BUTTON_Y)

    @Test
    fun chipOpensDirectionFieldAndBothGoInOneSend() {
        run(start = "\"여기… 자리 있어요?\"") {
            focusDialogue()
            assertFalse(chipOn(), "대사 칸에 있으면 칩은 꺼짐")
            assertEquals(-1, oocBoxY(), "지시 칸은 처음엔 없다")
            shot("1-default")
            tap(CHIP_X, BUTTON_Y)
            assertTrue(open() && chipOn(), "칩 켜기 = 지시 칸이 열리고 커서가 지시 칸(칩 켜짐)")
            assertTrue(oocBoxY() > 0, "지시 칸이 대사 칸 위에 그려진다")
            assertEquals("\"여기… 자리 있어요?\"", text().text, "대사 칸 글은 그대로")
            setOoc(TextFieldValue("다음 장면은 비가 그친 새벽으로", TextRange(17)))
            frames(scene)
            shot("2-ooc-on")
            tap(CHIP_X, BUTTON_Y)
            assertFalse(chipOn(), "칩 끄기 = 커서가 대사 칸으로")
            assertTrue(open() && oocBoxY() > 0, "지시 글이 있으면 지시 칸은 남는다")
            shot("3-ooc-off-kept")
            tap(SEND_X, BUTTON_Y)
            assertEquals(listOf("\"여기… 자리 있어요?\"" to "다음 장면은 비가 그친 새벽으로"), sent, "한 번 보내기에 대사와 지시가 따로 담긴다")
            assertFalse(open(), "보내면 지시 칸은 닫힌다")
            shot("4-sent")
        }
    }

    @Test
    fun emptyDirectionClosesWhenChipGoesOffOrDialogueIsTapped() {
        run(start = "안녕") {
            focusDialogue()
            tap(CHIP_X, BUTTON_Y)
            assertTrue(open())
            tap(CHIP_X, BUTTON_Y)
            assertFalse(open(), "지시 칸이 비었으면 칩을 끌 때 닫힌다")
            assertEquals(-1, oocBoxY())
            assertTrue(sent.isEmpty())
        }
    }

    @Test
    fun clearButtonWipesDirectionAndDirectionAloneCanBeSent() {
        run {
            focusDialogue()
            tap(CHIP_X, BUTTON_Y)
            setOoc(TextFieldValue("지울 지시", TextRange(5)))
            frames(scene)
            val y = oocBoxY()
            assertTrue(y > 0)
            tap((WIDTH - 1 - 8 - 20).toFloat(), y.toFloat())
            assertEquals("", ooc().text, "✕ = 지시 글 지움")
            assertFalse(open(), "✕ = 칸 닫힘")
            assertFalse(chipOn(), "✕ 뒤 커서는 대사 칸")
            // 대사 없이 지시만 — 보내기가 켜진다
            tap(CHIP_X, BUTTON_Y)
            setOoc(TextFieldValue("장면을 이어 써", TextRange(7)))
            frames(scene)
            tap(SEND_X, BUTTON_Y)
            assertEquals(listOf("" to "장면을 이어 써"), sent, "지시만 있어도 보낸다")
        }
    }

    @Test
    fun directionKeepsComposerOpenWhenFocusLeaves() {
        run(start = "대사") {
            focusDialogue()
            tap(CHIP_X, BUTTON_Y)
            setOoc(TextFieldValue("새벽으로", TextRange(4)))
            frames(scene)
            tap(WIDTH / 2f, 10f) // 입력창 밖(카드 위 빈 곳) — 포커스를 놓는다
            assertFalse(chipOn(), "포커스를 놓으면 칩은 꺼짐")
            assertTrue(oocBoxY() > 0, "함께 보낼 지시가 있으면 입력창이 접히지 않고 지시 칸이 보인다")
            shot("5-outside-tap")
        }
    }

    @Test
    fun darkThemeAndContrast() {
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            run(mode, start = "\"여기… 자리 있어요?\"") {
                focusDialogue()
                tap(CHIP_X, BUTTON_Y)
                setOoc(TextFieldValue("다음 장면은 비가 그친 새벽으로", TextRange(17)))
                frames(scene)
                shot("contrast-${mode.name.lowercase()}")
                val c = colors()
                val card = c.surfaceRaised
                val off = c.text.copy(alpha = if (c.isDark) 0.10f else 0.06f).compositeOver(card)
                assertTrue(contrastRatio(c.bg, c.text) >= 4.5, "켜진 칩 글/면 4.5:1 ($mode)")
                assertTrue(contrastRatio(c.text, off) >= 3.0, "켜짐/꺼짐 면 3:1 ($mode)")
                assertTrue(contrastRatio(c.textMuted, c.bg) >= 3.0, "기록 지시 블록 점선/바탕 3:1 ($mode)")
                val head = oocHeadColor(c.textMuted, c.text, c.track)
                assertTrue(contrastRatio(head, c.track) >= 4.5, "지시 칸 머리 글/track 4.5:1 ($mode)")
            }
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 260
        /** 아랫줄 가운데 y: 바깥 아래 8 · 테두리 1 · 안쪽 8 · 40dp 칩의 반. */
        const val BUTTON_Y = (HEIGHT - 8 - 1 - 8 - 20).toFloat()
        const val SEND_X = (WIDTH - 1 - 8 - 20).toFloat()
        /** OOC 칩 왼쪽 부분([+]가 없으니 카드 안쪽 8 바로 뒤). */
        const val CHIP_X = 24f
    }
}
