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
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.BackspaceCommand
import androidx.compose.ui.text.input.CommitTextCommand
import androidx.compose.ui.text.input.EditCommand
import androidx.compose.ui.text.input.EditProcessor
import androidx.compose.ui.text.input.FinishComposingTextCommand
import androidx.compose.ui.text.input.SetComposingTextCommand
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.chat.SHORTCUTS
import com.stellaforge.moonlet.ui.chat.SUGGEST_HINT
import com.stellaforge.moonlet.ui.chat.composerFooter
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.jetbrains.skia.EncodedImageFormat

/**
 * 그리핀 입력어 추천(집주인 지시 LEADER-973, UX-267 A안): 빈 입력창이면 안내 글 자리에 추천을 같은 모양으로 그리고,
 * 보내기가 켜져 그 글을 바로 보낸다("추천어 있을때 바로 전송버튼도 활성화되서 바로 보낼수있는건데" — 집주인).
 * 넣기: 폰은 포커스를 얻을 때 전체 골라진 채(그냥 치면 통째로 바뀜), 키보드 기기는 Tab(커서 끝).
 * 입력창 360×160dp, 접힌 알약: 바깥 아래 8 · 테두리 1 · 안쪽 8 · 40dp 원형 보내기. 그림은 build/griffin-suggestion/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ComposerSuggestionTest {
    private val out = File("build/griffin-suggestion").apply { mkdirs() }

    private class Run(val scene: ImageComposeScene, val sent: MutableList<String>, val text: () -> TextFieldValue, val set: (TextFieldValue) -> Unit)

    private fun run(
        suggestion: String?,
        enterToSend: Boolean,
        start: String = "",
        files: List<ComposerFile> = emptyList(),
        mode: ThemeMode = ThemeMode.LIGHT,
        block: Run.() -> Unit,
    ) {
        var text by mutableStateOf(TextFieldValue(start))
        val sent = mutableListOf<String>()
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(mode) {
                Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bg), contentAlignment = Alignment.BottomCenter) {
                    ChatComposer(
                        text = text, onText = { text = it }, placeholder = "메시지를 적어요", hint = null, enabled = true,
                        files = files, onRemoveFile = {}, attach = false, tiles = null, room = false, plusMenu = null, tools = emptyList(),
                        sending = false,
                        // 그리핀 화면의 보내기(ChatSession.send)처럼 입력창 글을 읽어 보내고 비운다
                        onSend = { sent += text.text; text = TextFieldValue("") },
                        onStop = null, onOpenLink = {}, enterToSend = enterToSend, suggestion = suggestion,
                    )
                }
            }
        }
        try {
            frames(scene)
            Run(scene, sent, { text }, { text = it }).block()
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

    private fun Run.key(key: Key, char: Char? = null, shift: Boolean = false) {
        // 글자는 데스크톱처럼 누름 · 친 글자(KEY_TYPED = Unknown) ·뗌 세 줄로 온다
        val types = if (char != null) listOf(KeyEventType.KeyDown, KeyEventType.Unknown, KeyEventType.KeyUp) else listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)
        for (type in types) {
            scene.sendKeyEvent(KeyEvent(key, type, codePoint = char?.code ?: 0, isShiftPressed = shift))
        }
        frames(scene)
    }

    /** 입력 칸이 키보드 편집 명령을 적용하는 길(EditProcessor) — 지금 글·고름에서 시작한다. */
    private fun ime(from: TextFieldValue, vararg commands: EditCommand): TextFieldValue =
        EditProcessor().apply { reset(from, null) }.apply(commands.toList())

    private fun Run.shot(name: String) = File(out, "$name.png").writeBytes(scene.render(clock).encodeToData(EncodedImageFormat.PNG)!!.bytes)

    private val buttonY = (HEIGHT - 8 - 1 - 8 - 20).toFloat()
    private val sendX = (WIDTH - 1 - 8 - 20).toFloat()
    private val fieldX = WIDTH / 2f

    @Test
    fun emptyComposerSendsTheSuggestionAsIs() {
        for (keyboard in listOf(false, true)) {
            run(SUGGESTION, enterToSend = keyboard) {
                if (!keyboard) shot("phone-suggestion")
                tap(sendX, buttonY)
                assertEquals(listOf(SUGGESTION), sent, "빈 입력창 + 추천 = 켜진 보내기, 추천 글 그대로(키보드=$keyboard)")
            }
        }
    }

    @Test
    fun withoutSuggestionNothingChanges() {
        run(null, enterToSend = false) {
            shot("phone-none")
            tap(sendX, buttonY)
            assertTrue(sent.isEmpty(), "추천이 없으면 지금처럼 빈 입력창은 못 보낸다")
        }
        run(null, enterToSend = true) {
            tap(fieldX, buttonY)
            key(Key.Tab)
            assertEquals("\t", text().text, "추천이 없으면 Tab은 지금 그대로(입력 칸이 탭 글자를 넣는다)")
        }
        run(null, enterToSend = true) {
            tap(fieldX, buttonY)
            key(Key.Enter)
            assertTrue(sent.isEmpty(), "추천이 없으면 빈 입력창 Enter는 보내지 않는다")
        }
    }

    @Test
    fun typedTextOrFilesHideTheSuggestion() {
        run(SUGGESTION, enterToSend = false, start = "내가 쓰던 글") {
            shot("phone-draft")
            tap(sendX, buttonY)
            assertEquals(listOf("내가 쓰던 글"), sent, "써 둔 글이 있으면 그 글을 보낸다 — 추천은 안 보인다")
        }
        val file = ComposerFile("k", "a.pdf", "application/pdf", fileId = "st_1-a.pdf")
        run(SUGGESTION, enterToSend = false, files = listOf(file)) {
            tap(sendX, buttonY)
            assertEquals(listOf(""), sent, "붙인 파일이 있으면 추천이 아니라 파일(글 없음)을 보낸다")
        }
    }

    @Test
    fun phoneFocusInsertsSuggestionSelectedSoTypingReplacesIt() {
        run(SUGGESTION, enterToSend = false) {
            tap(fieldX, buttonY)
            assertEquals(TextFieldValue(SUGGESTION, TextRange(0, SUGGESTION.length)), text(), "포커스를 얻으면 전체 골라진 채 들어간다")
            shot("phone-selected")
            // 화면 키보드가 보내는 편집 명령을 입력 칸과 같은 EditProcessor로 — 이 시험 틀의 키 이벤트는 밖에서 바꾼 글 뒤에 글자를 넣지 못한다
            // (추천과 상관없이 같음 — 직접 맞대 봄). 한글 입력기는 조합 중 글을 SetComposingText로 보낸 뒤 확정한다
            assertEquals("네", ime(text(), SetComposingTextCommand("ㄴ", 1), SetComposingTextCommand("네", 1), FinishComposingTextCommand()).text,
                "골라진 채 한글을 치면 친 글자만 남는다(골라진 글을 남기거나 둘 다 지우지 않음)")
            assertEquals("a", ime(text(), CommitTextCommand("a", 1)).text, "영문 한 글자도 통째로 바꾼다")
            assertEquals("", ime(text(), BackspaceCommand()).text, "지우기 한 번이면 빈 칸")
            set(TextFieldValue("")) // 다 지움 — 포커스는 그대로
            frames(scene)
            assertEquals("", text().text, "포커스가 있는 동안은 다시 넣지 않는다")
            tap(sendX, buttonY)
            assertEquals(listOf(SUGGESTION), sent, "다 지우면 같은 턴 추천이 다시 보이고 보낼 수 있다")
        }
    }

    @Test
    fun desktopTabInsertsWithCursorAtEndAndEnterSends() {
        run(SUGGESTION, enterToSend = true) {
            tap(fieldX, buttonY)
            assertEquals("", text().text, "키보드 기기는 포커스만으로 넣지 않는다")
            key(Key.Tab)
            assertEquals(TextFieldValue(SUGGESTION, TextRange(SUGGESTION.length)), text(), "Tab = 넣기, 커서는 끝")
            assertEquals("${SUGGESTION}요", ime(text(), CommitTextCommand("요", 1)).text, "넣은 뒤 커서 끝에서 이어 쓴다")
        }
        run(SUGGESTION, enterToSend = true) {
            tap(fieldX, buttonY)
            key(Key.Enter)
            assertEquals(listOf(SUGGESTION), sent, "빈 입력창에서 Enter = 추천 그대로 보내기")
        }
        run(SUGGESTION, enterToSend = true) {
            tap(fieldX, buttonY)
            set(TextFieldValue("아", TextRange(1))) // 넣지 않고 친 글(키 이벤트 대신 — 위 ime 주석)
            frames(scene)
            shot("desktop-typed")
            key(Key.Enter)
            assertEquals(listOf("아"), sent, "넣지 않고 치면 흐린 글은 사라지고 친 글만 보낸다")
        }
    }

    @Test
    fun darkThemeDrawsTheSameWay() {
        run(SUGGESTION, enterToSend = true, mode = ThemeMode.DARK) {
            shot("desktop-dark-suggestion")
            tap(sendX, buttonY)
            assertEquals(listOf(SUGGESTION), sent)
        }
    }

    @Test
    fun footerAddsTabHintOnlyWhenSuggestionShows() {
        assertEquals("$SHORTCUTS · Tab 추천 넣기", composerFooter("", bang = true, keyboard = true, suggest = true))
        assertEquals(" · Tab 추천 넣기", SUGGEST_HINT)
        assertEquals(SHORTCUTS, composerFooter("", bang = true, keyboard = true, suggest = false))
        assertNull(composerFooter("", bang = true, keyboard = false, suggest = true), "폰은 단축키 줄이 없다")
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 160
        const val SUGGESTION = "시험도 돌려 줘"
    }
}
