package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.ui.messages.MessagesContent
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.platform.ClipEntry
import androidx.compose.ui.platform.Clipboard
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.NativeClipboard
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skiko.hostOs
import java.awt.datatransfer.DataFlavor
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * 화면 본문 글 고르기(DV-469, 그리핀 대화 "답변이나 티켓 같은 곳에선 드래그돼야지"):
 * 데스크톱은 끌어서 고르고 Cmd/Ctrl+C로 복사, 폰은 길게 눌러 고른다. 누르는 줄·버튼·링크는 그대로 동작한다.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class TextSelectionTest {
    // 그리핀 답 한 덩이(서버 cc._answer rich, 화면 스냅샷 admin-cc-markdown에서 줄임)
    private val answer = node(
        """
        {"type": "column", "spacing": "none", "width": "fill", "children": [
          {"type": "text", "text": "원인은 두 가지가 섞여 있는 것 같아요.", "style": "body_large"},
          {"type": "text", "text": "이크란 코드(~/workspace/ikran)를 보니 계산이 이미 다 돼 있었어요.", "style": "body_large",
           "runs": [{"text": "이크란 코드("}, {"text": "~/workspace/ikran", "code": true}, {"text": ")를 보니 계산이 이미 다 돼 있었어요."}],
           "padding": ["md", "none", "none", "none"]}]}
        """,
    )

    // tf 목록 줄(서버 tf.py _ticket_row): 짧게 누르면 열고, 길게 누르면 번호 복사(moonlet #166)
    private val ticketRow = node(
        """
        {"type": "row", "width": "fill", "padding": ["md", "md"],
         "click": {"type": "navigate", "route": "tf/ticket", "params": {"node": "tftf:/", "t": "DV-1"}},
         "long_click": {"type": "copy", "text": "DV-1", "message": "DV-1 복사했어요"},
         "children": [{"type": "text", "text": "DV-1 · 개발", "style": "label_small"},
                      {"type": "text", "text": "티켓 제목", "style": "body_medium"}]}
        """,
    )

    @Test
    fun mouseDragCopiesAnswerAcrossParagraphs() {
        val r = Scene(answer)
        r.drag(Offset(2f, 8f), Offset(340f, 50f))
        r.copyKey()
        val copied = r.copied()
        r.close()
        // 화면에만 있는 숨은 글자(한글 낱말 묶기·코드 묶기·코드 양옆 여백)는 빠지고 원래 글로 복사된다
        assertTrue(copied != null && copied.startsWith("원인은 두 가지가 섞여 있는 것 같아요.\n이크란 코드(~/workspace/ikran)를 보니"),
                   "복사된 글: ${copied?.map { it.code.toString(16) }}")
    }

    @Test
    fun copyDropsDisplayOnlyCharacters() {
        val shown = richText(Json.parseToJsonElement("""[{"text": "경로 "}, {"text": "a b/c", "code": true}]""").let { el ->
            (el as kotlinx.serialization.json.JsonArray).map { it.jsonObject }
        }, androidx.compose.ui.graphics.Color.Blue) {}.text
        assertEquals("경로 a b/c", shown.forCopy())
    }

    @Test
    fun touchLongPressSelectsWord() {
        val r = Scene(answer)
        r.press(Offset(20f, 10f), holdMillis = 1_000, type = PointerType.Touch)
        r.copyKey()
        val copied = r.copied()
        r.close()
        assertTrue(!copied.isNullOrEmpty() && copied in "원인은 두 가지가 섞여 있는 것 같아요.", "복사된 글: $copied")
    }

    @Test
    fun ticketRowKeepsTapAndLongPressCopy() {
        Scene(ticketRow).run {
            press(Offset(20f, 14f), holdMillis = 50)
            press(Offset(20f, 14f), holdMillis = 1_000)
            close()
            assertEquals(listOf("navigate", "copy"), ran)
        }
        // 누르는 줄은 끌어도 글이 골라지지 않는다(스크롤·누르기와 부딪히지 않게)
        Scene(ticketRow).run {
            drag(Offset(2f, 14f), Offset(300f, 30f))
            copyKey()
            val copied = copied()
            close()
            assertNull(copied)
        }
    }

    @Test
    fun buttonAndLinkStillWork() {
        val body = node(
            """
            {"type": "column", "children": [
              {"type": "text", "text": "자세히 보기", "links": [{"text": "자세히", "url": "https://m.example/a"}], "style": "body_large"},
              {"type": "button", "label": "다시 시작", "action": {"type": "call", "name": "reopen"}}]}
            """,
        )
        Scene(body).run {
            press(Offset(10f, 10f), holdMillis = 50)   // 링크 글자
            press(Offset(30f, 50f), holdMillis = 50)   // 버튼
            close()
            assertEquals(listOf("open_url", "call"), ran)
        }
    }

    @Test
    fun codeBlockCopyIconCopiesWholeBlock() {
        // 그리핀 답 코드 블록(서버 markdown.blocks rich, LEADER-561): 오른쪽 위 복사 아이콘. 셸은 $ 줄만 프롬프트를 떼고 싣는다
        val block = node(
            """
            {"type": "column", "bg": "surface_container_highest", "radius": "sm", "border": "line", "padding": "md", "width": "fill",
             "children": [{"type": "row", "spacing": "sm", "align": "top", "width": "fill", "children": [
               {"type": "column", "weight": 1, "children": [
                 {"type": "text", "text": "${'$'} cd client\n${'$'} ./gradlew build\nBUILD SUCCESSFUL", "style": "body_medium", "font": "mono"}]},
               {"type": "icon", "name": "content_copy", "path": "M0,0h24v24H0z", "size": "m", "color": "text_muted",
                "description": "코드 복사", "click": {"type": "copy", "text": "cd client\n./gradlew build", "message": "코드를 복사했어요"}}]}]}
            """,
        )
        Scene(block).run {
            press(Offset(30f, 20f), holdMillis = 50)    // 코드 글자: 아무 명령도 없다(고르기만)
            press(Offset(336f, 22f), holdMillis = 50)   // 오른쪽 위 아이콘
            close()
            assertEquals(listOf("copy"), ran)
            assertEquals(listOf("cd client\n./gradlew build"), copyTexts)
        }
    }

    @Test
    fun messageTextSelectableAndRowStillOpens() {
        // 메시지 화면(알림센터): tf 알림은 눌러서 열고, 앱 업데이트 알림은 열 곳이 없다(NativeSnapshotTest와 같은 데이터)
        val inbox = listOf(
            InboxMessage("n4", "tf", "의견이 필요해요 · moonlet", "'대화'를 알림센터로 바꿀까요?", "2026-10-29T09:12:00Z"),
            InboxMessage("n3", "app_update", "Moonlet 업데이트", "새 버전 0.1.18이 있어요", "2026-10-29T06:40:00Z"),
        )
        val messages: @Composable (RenderScope) -> Unit = { scope ->
            MessagesContent(inbox) { m -> if (m.kind == "tf") ({ scope.onCommands(listOf(openCommand)) }) else null }
        }
        Scene(messages).run {
            press(Offset(120f, 87f), holdMillis = 50)                          // tf 알림 본문 글자를 짧게 누르면 연다
            close()
            assertEquals(listOf("navigate"), ran)
        }
        Scene(messages).run {
            drag(Offset(44f, 87f), Offset(300f, 87f))                          // 본문을 끌면 글이 골라진다
            copyKey()
            val copied = copied()
            close()
            assertEquals("'대화'를 알림센터로 바꿀까요?", copied)
            assertEquals(emptyList(), ran)                                     // 끌기는 열지 않는다
        }
        Scene(messages).run {
            drag(Offset(44f, 162f), Offset(300f, 162f))                        // 열 곳이 없는 알림도 고른다
            copyKey()
            val copied = copied()
            close()
            assertEquals("새 버전 0.1.18이 있어요", copied)
        }
    }

    @Test
    fun composerChipCopiesOriginalUrl() {
        // LEADER-664: 입력창은 링크를 칩(moonlet#431)으로 그리지만, 모두 골라 복사하면 원래 URL이 나온다
        val text = "https://github.com/vulpeszerda/moonlet/pull/431 봐 줘"
        val composer = node("""{"id": "msg", "send": {"type": "call", "name": "send", "args": {}}}""")
        Scene { scope -> scope.form["msg"] = kotlinx.serialization.json.JsonPrimitive(text); ScreenComposer(composer, scope) }.run {
            press(Offset(300f, 32f), holdMillis = 50)                             // 칩 뒤 빈 곳을 눌러 입력 칸에 포커스
            copyKey(Key.A, 'a')                                                       // 모두 고르기
            copyKey()
            val copied = copied()
            close()
            assertEquals(text, copied)
            assertEquals(emptyList(), ran)                                         // 칩 밖을 누르면 링크를 열지 않는다
        }
    }

    private val openCommand = node("""{"type": "navigate", "route": "tf/ticket"}""")

    private fun node(json: String): JsonObject = Json.parseToJsonElement(json).jsonObject

    /** 화면 본문 한 덩이(BodyItem)를 그리는 장면. 실행된 명령 type과 클립보드를 모은다. */
    private class Scene(content: @Composable (RenderScope) -> Unit) {
        constructor(node: JsonObject) : this({ scope -> BodyItem(node, scope) })

        val ran = mutableListOf<String>()
        val copyTexts = mutableListOf<String>()  // copy 명령이 실은 글
        private val clipboard = FakeClipboard()
        private var t = 0L
        private val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(),
                                        onCommands = { cmds ->
                                            cmds.forEach {
                                                ran += it["type"]!!.jsonPrimitive.content
                                                if (it.str("type") == "copy") copyTexts += it.str("text")!!
                                            }
                                        },
                                        onEdit = { _, _ -> }, onUnknown = {})
        private val scene = ImageComposeScene(360, 640, Density(1f)) {
            CompositionLocalProvider(LocalClipboard provides clipboard) { MoonletTheme { content(scope) } }
        }.also { it.render(0) }

        private fun frame(ms: Long = 16) { t += ms; scene.render(t * 1_000_000L) }

        fun press(at: Offset, holdMillis: Long, type: PointerType = PointerType.Mouse) {
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t, type = type)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t, type = type)
            val end = t + holdMillis
            while (t < end) frame()
            if (holdMillis > 500) Thread.sleep(holdMillis)
            frame()
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t, type = type)
            frame(); frame()
        }

        fun drag(from: Offset, to: Offset) {
            scene.sendPointerEvent(PointerEventType.Move, from, timeMillis = t)
            scene.sendPointerEvent(PointerEventType.Press, from, timeMillis = t)
            frame()
            for (i in 1..10) {
                val p = from + (to - from) * (i / 10f)
                scene.sendPointerEvent(PointerEventType.Move, p, timeMillis = t)
                frame()
            }
            scene.sendPointerEvent(PointerEventType.Release, to, timeMillis = t)
            frame(); frame()
        }

        /** 데스크톱 복사 단축키(맥 Cmd+C, 그 밖 Ctrl+C). [key]를 주면 같은 수식키로 그 키(Cmd+A 모두 고르기 등). */
        fun copyKey(key: Key = Key.C, char: Char = 'c') {
            val mac = hostOs.isMacOS
            for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
                scene.sendKeyEvent(KeyEvent(key, type, codePoint = char.code, isMetaPressed = mac, isCtrlPressed = !mac))
                frame()
            }
        }

        fun copied(): String? = clipboard.entry?.let { it.nativeClipEntry as? java.awt.datatransfer.Transferable }
            ?.getTransferData(DataFlavor.stringFlavor) as? String

        fun close() = scene.close()
    }

    private class FakeClipboard : Clipboard {
        var entry: ClipEntry? = null
        override suspend fun getClipEntry(): ClipEntry? = entry
        override suspend fun setClipEntry(clipEntry: ClipEntry?) { entry = clipEntry }
        override val nativeClipboard: NativeClipboard get() = error("시험에서는 쓰지 않는다")
    }
}
