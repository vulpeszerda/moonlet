package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.ClipEntry
import androidx.compose.ui.platform.Clipboard
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.NativeClipboard
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ChatFile
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.TextRun
import com.stellaforge.moonlet.core.griffin.ToolLine
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.sdui.SelectableText
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.awt.datatransfer.DataFlavor
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skiko.hostOs

/**
 * 그리핀 알파 말풍선 다루기: 내 말·답을 길게 눌러(마우스는 끌어) 글자 단위로 고르기, 메뉴 없음(LEADER-742) · 답 아래 [답 복사][인용][다시 받기],
 * 내 말 아래 아이콘 줄 없음 · [인용]은 답 참조 칩(LEADER-754) · 도구 묶음 접고 펴기 애니메이션과 기억(LEADER-724 2) · 코드 블록 가로 스크롤과 [복사] · 사진 크게 보기.
 * 사람이 누르는 자리(말풍선 글자·아이콘·코드 복사 아이콘·사진)를 실제로 누른다.
 * 그림은 build/griffin-bubble/에 남긴다(PR·결과 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class GriffinBubbleTest {
    private val out = File("build/griffin-bubble").apply { mkdirs() }

    private val mine = ChatItem("ev:1", "user", text = "README 첫 줄 읽어 줘")
    private val answer = ChatItem("ev:2", "answer", doc = listOf(
        DocBlock(runs = listOf(TextRun("첫 줄은 "), TextRun("Moonlet", bold = true), TextRun("이에요."))),
        DocBlock("li", gap = "sm", runs = listOf(TextRun("서버")), marker = "•", level = 1),
    ))
    private val longCode = "uv run pytest tests/test_cc_view.py -n 0 -k since_cursor_returns_only_changed_rows --maxfail=1 -q"
    private val code = ChatItem("ev:3", "answer", doc = listOf(DocBlock("code", text = longCode, copy = longCode)))
    private val tools = ChatItem("tools:4", "tools", title = "명령 3개 실행", lines = listOf(
        ToolLine("$ git status"), ToolLine("$ uv run pytest"), ToolLine("$ ./gradlew :shared:ui:jvmTest")))
    private val photo = ChatItem("ev:5", "user", files = listOf(ChatFile("cat.png", "PNG", image = true, url = "/api/cc/file?f=cat.png")))

    @Test
    fun plainText() {
        assertEquals("첫 줄은 Moonlet이에요.\n• 서버", answer.doc.plainText())
    }

    /** [인용](LEADER-754): 입력창 맨 앞(이미 넣은 참조 뒤)에 참조 하나, 같은 답은 하나만, 쓰던 글은 칩 뒤에 빈칸 하나 두고. */
    @Test
    fun quoteInsertsOneReferenceChip() {
        val s = GriffinSession(RecRepo(), 3, CoroutineScope(Dispatchers.Unconfined))
        s.text = androidx.compose.ui.text.input.TextFieldValue("  왜 이렇게 했어?")
        s.quote("moonlet://griffin/3?m=10", "어쩌구저쩌구 이렇게 했…")
        val one = "[어쩌구저쩌구 이렇게 했…](moonlet://griffin/3?m=10) 왜 이렇게 했어?"
        assertEquals(one, s.text.text)
        assertEquals(one.length, s.text.selection.start, "커서는 글 끝")
        s.quote("moonlet://griffin/3?m=10", "어쩌구저쩌구 이렇게 했…")
        assertEquals(one, s.text.text, "같은 답을 두 번 눌러도 하나")
        s.quote("moonlet://griffin/3?m=20", "짧은 답")
        assertEquals("[어쩌구저쩌구 이렇게 했…](moonlet://griffin/3?m=10) [짧은 답](moonlet://griffin/3?m=20) 왜 이렇게 했어?", s.text.text, "이미 넣은 참조 뒤에 이어 붙인다")
        assertEquals(3, s.focusAsks, "누를 때마다 입력창을 고른다")
        // 화면에는 주소 자리에 라벨 칩 — 칩 라벨은 글 안 이름 그대로
        assertEquals(listOf("어쩌구저쩌구 이렇게 했…", "짧은 답"), com.stellaforge.moonlet.ui.sdui.composerLinks(s.text.text).map { it.label })
        // ⌫ 한 번(칩 바로 뒤 한 글자 지우기)이면 칩 전체가 지워진다
        val t = s.text.text
        val end = t.indexOf(") [짧은") + 1
        val old = androidx.compose.ui.text.input.TextFieldValue(t, androidx.compose.ui.text.TextRange(end))
        val back = androidx.compose.ui.text.input.TextFieldValue(t.removeRange(end - 1, end), androidx.compose.ui.text.TextRange(end - 1))
        assertEquals(" [짧은 답](moonlet://griffin/3?m=20) 왜 이렇게 했어?", com.stellaforge.moonlet.ui.sdui.keepLinksWhole(old, back).text)
        // 빈 입력창이면 칩 + 빈칸
        val e = GriffinSession(RecRepo(), 3, CoroutineScope(Dispatchers.Unconfined))
        e.quote("moonlet://griffin/3?m=10", "답")
        assertEquals("[답](moonlet://griffin/3?m=10) ", e.text.text)
    }

    @Test
    fun answerRefAndAnswerKeys() {
        assertEquals(3 to 10, answerRef("moonlet://griffin/3?m=10"))
        assertEquals(null, answerRef("moonlet://griffin/3"))
        val items = listOf(ChatItem("time:1", "time"), mine, ChatItem("model:2", "model"), answer, tools, ChatItem("copy:9", "copy", text = "x"),
            ChatItem("ev:10", "user", text = "다음"), ChatItem("ev:11", "answer"), ChatItem("copy:12", "copy", text = "y"))
        assertEquals(listOf("model:2", "ev:2", "tools:4", "copy:9"), answerKeys(items, "copy:9"), "내 말 다음 줄부터 복사 줄까지")
        assertEquals(listOf("ev:11", "copy:12"), answerKeys(items, "copy:12"))
        assertEquals(emptyList(), answerKeys(items, "copy:99"))
    }

    // LEADER-742: 말풍선 메뉴를 없애고 내 말·답도 글자 단위로 고른다. 고른 부분만 클립보드에 들어가는지 Cmd/Ctrl+C로 본다

    @Test
    fun longPressMyMessageSelectsWordWithoutMenu() = Harness(touch = true, listOf(mine)).use { h ->
        val b = h.bounds.getValue(mine.key)
        val at = Offset(b.right - 40f, b.top + 20f)
        h.longPress(at)
        h.save("1-touch-select")
        h.copyKey()
        val got = h.clip()
        assertTrue(!got.isNullOrBlank() && got != mine.text && got in mine.text!!, "길게 누르면 그 자리 낱말만 골라진다: $got")
        assertEquals("", h.session.text.text, "메뉴(인용)가 없다")
        assertEquals(emptyList(), h.repo.ops)
    }

    @Test
    fun mouseDragSelectsPartOfAnswer() = Harness(touch = false, listOf(answer)).use { h ->
        val b = h.bounds.getValue(answer.key)
        h.drag(Offset(b.left + 2f, b.top + 20f), Offset(b.left + 60 * DENSITY, b.top + 20f))
        h.save("2-desktop-drag")
        h.copyKey()
        val got = h.clip()
        assertTrue(!got.isNullOrBlank() && "첫 줄은 Moonlet이에요.".startsWith(got) && got.length < 12, "끈 만큼만 골라진다: $got")
    }

    @Test
    fun rightClickAnswerShowsNoAppMenu() = Harness(touch = false, listOf(answer)).use { h ->
        val b = h.bounds.getValue(answer.key)
        h.rightClick(Offset(b.left + 30f, b.top + 20f))
        h.save("2b-desktop-rightclick")
        assertTrue(h.copied.isEmpty() && h.session.text.text.isEmpty(), "앱 메뉴(복사·인용)는 없다 — 기본 선택 메뉴만")
    }

    @Test
    fun longPressInsideCodeBlockSelects() = Harness(touch = true, listOf(code)).use { h ->
        val b = h.bounds.getValue(code.key)
        h.longPress(Offset(b.left + 40 * DENSITY, b.center.y))
        h.copyKey()
        val got = h.clip()
        assertTrue(!got.isNullOrBlank() && got in longCode, "가로로 미는 코드 블록 안 글도 골라진다: $got")
        assertTrue(h.copied.isEmpty(), "[코드 복사] 아이콘은 누르지 않았다")
    }

    @Test
    fun answerIconRowQuotes() {
        val row = ChatItem("copy:2", "copy", text = "첫 줄은 Moonlet이에요.", regen = true, url = "moonlet://griffin/3?m=2", label = "첫 줄은 Moonlet이에요.")
        Harness(touch = true, listOf(row)).use { h ->
            val b = h.bounds.getValue(row.key)
            val icon = 28 * DENSITY // 20dp 아이콘 + 양옆 4dp
            h.save("10-answer-icons")
            h.tap(Offset(b.left + icon / 2f, b.center.y)) // [답 복사]
            assertEquals(listOf("첫 줄은 Moonlet이에요."), h.copied)
            h.tap(Offset(b.left + icon * 1.5f, b.center.y)) // [인용] — [답 복사] 바로 뒤
            assertEquals("[첫 줄은 Moonlet이에요.](moonlet://griffin/3?m=2) ", h.session.text.text, "답 원문이 아니라 참조 하나")
            assertEquals(1, h.session.focusAsks, "입력창을 고른다")
            assertEquals(emptyList(), h.repo.ops, "[인용]은 다시 받지 않는다")
            h.tap(Offset(b.left + icon * 2.5f, b.center.y)) // [다시 받기] — 맨 끝(LEADER-773)
            assertTrue(h.repo.ops.any { it.startsWith("regen:") }, "셋째 자리는 [다시 받기]: ${h.repo.ops}")
        }
        // 코드만 있는 답(글 없음)은 [인용]도 없다 — [다시 받기]만
        val bare = ChatItem("copy:3", "copy", regen = true)
        Harness(touch = true, listOf(bare)).use { h ->
            val b = h.bounds.getValue(bare.key)
            h.tap(Offset(b.left + 28 * DENSITY * 1.5f, b.center.y))
            assertEquals("", h.session.text.text)
        }
    }

    /** 내 말 아래에는 아이콘 줄이 없다(LEADER-754): 말풍선 아래를 눌러도 복사·보내기가 없고, 줄 높이는 말풍선 높이 그대로. */
    @Test
    fun lastMyMessageHasNoIconRow() = Harness(touch = true, listOf(mine)).use { h ->
        val b = h.bounds.getValue(mine.key)
        h.save("11-last-mine-no-icons")
        // 한 줄 말풍선 = 위아래 여백 8dp + 글 한 줄(약 24dp). 아이콘 줄(28dp)이 있으면 60dp를 넘는다
        assertTrue(b.height < 52 * DENSITY, "줄은 말풍선만큼 — 아래 아이콘 줄이 없다: ${b.height / DENSITY}dp")
        val icon = 28 * DENSITY
        h.tap(Offset(b.right - icon / 2f, b.bottom - 4f))
        h.tap(Offset(b.right - icon * 1.5f, b.bottom - 4f))
        assertEquals(emptyList(), h.repo.ops, "다시 보내기 없음")
        assertEquals(emptyList(), h.copied, "복사 없음")
    }

    /** 보낸 말풍선 안 답 참조는 라벨 링크 글(서버가 준 text·links)이고, 누르면 그 주소로 연다(화면이 같은 대화면 그 답으로 옮긴다). */
    @Test
    fun referenceInMyBubbleIsLinkLabel() {
        val ref = "moonlet://griffin/3?m=2"
        val label = "어쩌구저쩌구 이렇게 했…"
        val item = ChatItem("ev:7", "user", text = "왜? $label", links = listOf(com.stellaforge.moonlet.core.griffin.TextLink(label, ref)))
        val opened = mutableListOf<String>()
        Harness(touch = true, listOf(item), open = { opened += it }).use { h ->
            h.save("12-mine-with-reference")
            val b = h.bounds.getValue(item.key)
            h.tap(Offset(b.right - 30 * DENSITY, b.top + 20 * DENSITY)) // 말풍선 끝 글자들 = 링크 라벨(말풍선은 오른쪽 정렬, 안쪽 여백 12dp)
            assertEquals(listOf(ref), opened)
        }
    }

    @Test
    fun toolsFoldAnimatesAndStaysOpen() = Harness(touch = true, listOf(tools)).use { h ->
        val closed = h.bounds.getValue(tools.key).height
        val b = h.bounds.getValue(tools.key)
        h.tap(Offset(b.left + 30f, b.top + 10f), settle = 0)
        h.frames(100)
        val mid = h.bounds.getValue(tools.key).height
        h.save("3-fold-mid")
        h.frames(400)
        val open = h.bounds.getValue(tools.key).height
        h.save("4-fold-open")
        assertTrue(mid > closed && mid < open, "펼치는 중간이 있다: $closed → $mid → $open")
        assertEquals(true, h.session.unfolded[tools.key])
        h.shown = false // 목록 밖으로 스크롤됨
        h.frames(100)
        h.shown = true
        h.frames(32)
        assertEquals(open, h.bounds.getValue(tools.key).height, "다시 그려도 펼친 채로")
    }

    @Test
    fun codeBlockScrollsSidewaysAndCopies() = Harness(touch = true, listOf(code)).use { h ->
        val b = h.bounds.getValue(code.key)
        assertTrue(b.height < 60 * DENSITY, "긴 코드 줄을 접지 않는다(한 줄): ${b.height / DENSITY}dp")
        val before = h.pixels(b)
        h.drag(Offset(b.left + 200f, b.center.y), Offset(b.left + 20f, b.center.y))
        h.save("5-code-scrolled")
        assertTrue(before != h.pixels(b), "가로로 밀린다")
        // [복사] 아이콘: 오른쪽 안쪽 여백 8dp · 위 여백 12dp · 20dp 아이콘
        h.tap(Offset(b.right - (8 + 10) * DENSITY, b.top + (12 + 10) * DENSITY))
        assertEquals(listOf(longCode), h.copied)
    }

    @Test
    fun tapPhotoOpensViewer() {
        // 시험 그림: 색 띠 네 개(사진 대신 — 서버 없이 기기 파일로 연다)
        val file = File(out, "sample.png")
        val surface = org.jetbrains.skia.Surface.makeRasterN32Premul(400, 300)
        listOf(0xFF4F7BD9, 0xFF6CC28B, 0xFFF2B544, 0xFFE0645C).forEachIndexed { i, argb ->
            surface.canvas.drawRect(org.jetbrains.skia.Rect.makeXYWH(i * 100f, 0f, 100f, 300f), org.jetbrains.skia.Paint().apply { color = argb.toInt() })
        }
        file.writeBytes(surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes)
        val item = photo.copy(files = listOf(photo.files[0].copy(url = file.toURI().toString())))
        Harness(touch = true, listOf(item)).use { h ->
            h.frames(50)
            Thread.sleep(500) // 썸네일을 읽는 동안(실제 시계)
            h.frames(100)
            h.save("6-photo-in-bubble")
            val b = h.bounds.getValue(item.key)
            h.tap(Offset(b.right - 60 * DENSITY, b.top + 60 * DENSITY))
            Thread.sleep(500)
            h.frames(200)
            h.save("7-image-viewer")
            val corner = Bitmap.makeFromImage(h.scene.render(h.t)).getColor(4, HEIGHT * DENSITY - 4)
            assertEquals(h.scrim, corner, "화면 가득 어두운 바탕(크게 보기)")
        }
    }

    /**
     * "이거봐" 사진 빈 칸(LEADER-730): 붙인 사진이 위아래에만 글이 있고 가운데가 흰 세로 폰 캡처(1080×2340 비율)였다.
     * 말풍선 썸네일은 120dp 정사각형 가운데 자르기(SDUI와 같다)라 흰 가운데만 보인다 — 사진은 그려진 것이다.
     * 못 읽은 사진이면 썸네일 자리에 말풍선 회색이 비친다(흰 칸이 아니다).
     */
    @Test
    fun tallScreenshotThumbnailShowsItsWhiteMiddle() {
        val file = File(out, "tall-capture.png")
        val surface = org.jetbrains.skia.Surface.makeRasterN32Premul(270, 585)
        surface.canvas.clear(0xFFFFFFFF.toInt())
        val ink = org.jetbrains.skia.Paint().apply { color = 0xFF333333.toInt() }
        surface.canvas.drawRect(org.jetbrains.skia.Rect.makeXYWH(20f, 20f, 230f, 90f), ink) // 위쪽 글
        surface.canvas.drawRect(org.jetbrains.skia.Rect.makeXYWH(20f, 520f, 230f, 40f), ink) // 아래쪽 입력창
        file.writeBytes(surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes)
        fun thumbCenter(url: String, name: String): Int {
            val item = ChatItem("ev:6", "user", text = "이거봐", files = listOf(ChatFile("capture.png", "PNG", image = true, url = url)))
            return Harness(touch = true, listOf(item)).use { h ->
                h.frames(50)
                Thread.sleep(500) // 썸네일을 읽는 동안(실제 시계)
                h.frames(100)
                h.save(name)
                val b = h.bounds.getValue(item.key)
                // 썸네일(120dp)은 말풍선 오른쪽 아래 — 그 가운데
                Bitmap.makeFromImage(h.scene.render(h.t)).getColor((b.right - (16 + 60) * DENSITY).toInt(), (b.bottom - (8 + 60) * DENSITY).toInt())
            }
        }
        assertEquals(0xFFFFFFFF.toInt(), thumbCenter(file.toURI().toString(), "8-tall-capture-thumb"), "가운데 자르기라 흰 가운데만 보인다")
        assertTrue(thumbCenter(File(out, "none.png").toURI().toString(), "9-photo-missing") != 0xFFFFFFFF.toInt(), "못 읽으면 흰 칸이 아니라 말풍선 회색")
    }

    private class RecRepo : GriffinRepository {
        val ops = mutableListOf<String>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = GriffinView(id = sid)
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += "$name:${args["text"]?.jsonPrimitive?.content}"
            return OpResult()
        }
    }

    /** 화면과 같게 줄마다 [SelectableText]로 감싼다(줄 하나 = 고르기 범위 하나). [open]은 글 안 링크를 누를 때. */
    private inner class Harness(private val touch: Boolean, items: List<ChatItem>, open: (String) -> Unit = {}) : AutoCloseable {
        val repo = RecRepo()
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        val copied = mutableListOf<String>()
        val bounds = mutableMapOf<String, Rect>()
        var scrim = 0
        var shown by mutableStateOf(true)
        var t = 0L
        private val clipboard = FakeClipboard()
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                scrim = androidx.compose.material3.MaterialTheme.colorScheme.scrim.toArgb()
                CompositionLocalProvider(LocalClipboard provides clipboard) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            if (shown) items.forEach { item ->
                                Box(Modifier.fillMaxWidth().onGloballyPositioned { bounds[item.key] = it.boundsInRoot() }) {
                                    SelectableText { ChatRow(item, session, open, { text, _ -> copied += text }) }
                                }
                            }
                        }
                    }
                }
            }
        }

        /** 데스크톱 복사 단축키(맥 Cmd+C, 그 밖 Ctrl+C). */
        fun copyKey() {
            val mac = hostOs.isMacOS
            for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
                scene.sendKeyEvent(KeyEvent(Key.C, type, codePoint = 'c'.code, isMetaPressed = mac, isCtrlPressed = !mac))
                frames(16)
            }
        }

        /** 고르기로 클립보드에 들어간 글. */
        fun clip(): String? = clipboard.entry?.let { it.nativeClipEntry as? java.awt.datatransfer.Transferable }
            ?.getTransferData(DataFlavor.stringFlavor) as? String

        init { frames(100) }

        fun frames(ms: Long) {
            val end = t + ms * 1_000_000L
            while (t < end) { t += FRAME; scene.render(t) }
        }

        private fun ms() = t / 1_000_000L

        private val kind get() = if (touch) PointerType.Touch else PointerType.Mouse

        private fun press(at: Offset) {
            if (!touch) scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = ms())
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = ms() + 1, type = kind)
        }

        private fun release(at: Offset) = scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = ms(), type = kind)

        fun tap(at: Offset, settle: Long = 400) {
            press(at)
            frames(50)
            release(at)
            frames(settle)
        }

        fun longPress(at: Offset) {
            press(at)
            frames(50)
            Thread.sleep(1200) // 길게 누르기 시간은 실제 시계로 잰다 — 다른 빌드와 겹쳐 바쁠 때도 넘게 넉넉히
            frames(700)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = ms(), type = kind) // 떼기 전 한 번 — 길게 누르기 판정이 끝나게
            frames(16)
            release(at)
            frames(400)
        }

        fun rightClick(at: Offset) {
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = ms())
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = ms() + 1,
                buttons = PointerButtons(isSecondaryPressed = true), button = PointerButton.Secondary)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = ms() + 20, buttons = PointerButtons(), button = PointerButton.Secondary)
            frames(400)
        }

        fun drag(from: Offset, to: Offset) {
            press(from)
            for (i in 1..20) {
                frames(16)
                scene.sendPointerEvent(PointerEventType.Move, from + (to - from) * (i / 20f), timeMillis = ms(), type = kind)
            }
            release(to)
            frames(400)
        }

        fun pixels(r: Rect): List<Int> {
            val bmp = Bitmap.makeFromImage(scene.render(t))
            return (r.top.toInt() until r.bottom.toInt() step 2).flatMap { y -> (r.left.toInt() until r.right.toInt() step 2).map { x -> bmp.getColor(x, y) } }
        }

        fun save(name: String) {
            File(out, "griffin-bubble-$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)
        }

        override fun close() = scene.close()
    }

    private class FakeClipboard : Clipboard {
        var entry: ClipEntry? = null
        override suspend fun getClipEntry(): ClipEntry? = entry
        override suspend fun setClipEntry(clipEntry: ClipEntry?) { entry = clipEntry }
        override val nativeClipboard: NativeClipboard get() = error("시험에서는 쓰지 않는다")
    }

    private companion object {
        const val FRAME = 16_000_000L
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
