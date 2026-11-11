package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MenuDefaults
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.hapticfeedback.HapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalHapticFeedback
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
import com.stellaforge.moonlet.ui.theme.MoonletTheme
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

/**
 * 그리핀 알파 말풍선 다루기(LEADER-724 2): 길게 눌러(마우스는 오른쪽 클릭) 메뉴 · 도구 묶음 접고 펴기 애니메이션과 기억 ·
 * 코드 블록 가로 스크롤과 [복사] · 사진 크게 보기. 사람이 누르는 자리(말풍선·메뉴 줄·코드 복사 아이콘·사진)를 실제로 누른다.
 * 그림은 build/griffin-bubble/에 남긴다(PR·결과 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class)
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
    fun quoteAndPlainText() {
        assertEquals("> 첫 줄\n> 둘째 줄\n\n", quoteOf("첫 줄\n둘째 줄\n"))
        assertTrue(quoteOf("가".repeat(500)).let { it.length < 420 && it.trimEnd().endsWith("…") }, "긴 글은 앞만 인용한다")
        assertEquals("첫 줄은 Moonlet이에요.\n• 서버", answer.doc.plainText())
    }

    @Test
    fun longPressMyMessageOpensMenuAndQuotes() = Harness(touch = true, listOf(mine)).use { h ->
        val b = h.bounds.getValue(mine.key)
        val at = Offset(b.right - 40f, b.top + 20f)
        h.tap(at)
        assertEquals(0, h.haptics.size, "짧게 누르면 메뉴가 뜨지 않는다")
        h.longPress(at)
        assertEquals(listOf(HapticFeedbackType.LongPress), h.haptics, "길게 누르면 떨림과 함께 메뉴")
        h.save("1-touch-menu")
        h.tapMenu(at, b, 1) // [인용해서 답하기]
        assertEquals("> README 첫 줄 읽어 줘\n\n", h.session.text.text)
        assertEquals(1, h.session.focusAsks, "입력창을 고른다")
    }

    @Test
    fun menuSendsMyMessageAgain() = Harness(touch = true, listOf(mine)).use { h ->
        val b = h.bounds.getValue(mine.key)
        val at = Offset(b.right - 40f, b.top + 20f)
        h.longPress(at)
        h.tapMenu(at, b, 2) // [다시 보내기]
        assertEquals(listOf("send:README 첫 줄 읽어 줘"), h.repo.ops)
    }

    @Test
    fun rightClickAnswerOpensMenuAndCopies() = Harness(touch = false, listOf(answer)).use { h ->
        val b = h.bounds.getValue(answer.key)
        val at = Offset(b.left + 30f, b.top + 20f)
        h.rightClick(at)
        h.save("2-desktop-rightclick")
        assertEquals(2, h.menuRows(at, b), "답 메뉴는 [복사 · 인용해서 답하기] — 다시 보내기는 내 말에만")
        h.tapMenu(at, b, 0) // [복사]
        assertEquals(listOf("첫 줄은 Moonlet이에요.\n• 서버"), h.copied)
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

    private inner class Harness(private val touch: Boolean, items: List<ChatItem>) : AutoCloseable {
        val repo = RecRepo()
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        val copied = mutableListOf<String>()
        val haptics = mutableListOf<HapticFeedbackType>()
        val bounds = mutableMapOf<String, Rect>()
        var menuColor = 0
        var scrim = 0
        var shown by mutableStateOf(true)
        var t = 0L
        private val feel = object : HapticFeedback {
            override fun performHapticFeedback(hapticFeedbackType: HapticFeedbackType) { haptics += hapticFeedbackType }
        }
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                menuColor = MenuDefaults.containerColor.toArgb()
                scrim = androidx.compose.material3.MaterialTheme.colorScheme.scrim.toArgb()
                CompositionLocalProvider(LocalTouchMenu provides touch, LocalHapticFeedback provides feel) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            if (shown) items.forEach { item ->
                                Box(Modifier.fillMaxWidth().onGloballyPositioned { bounds[item.key] = it.boundsInRoot() }) {
                                    ChatRow(item, session, {}, { text, _ -> copied += text })
                                }
                            }
                        }
                    }
                }
            }
        }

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
            Thread.sleep(700) // 길게 누르기 시간은 실제 시계로 잰다
            frames(700)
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

        /** 메뉴 판(MenuDefaults.containerColor) 칸: 말풍선 아래(또는 위)에서 그 색이 칠해진 세로 범위와 가로 가운데. */
        private fun menuBox(b: Rect): Triple<Int, Int, Int> {
            val bmp = Bitmap.makeFromImage(scene.render(t))
            val ys = (0 until HEIGHT * DENSITY).filter { y -> (0 until WIDTH * DENSITY step 4).count { x -> bmp.getColor(x, y) == menuColor } > 40 }
            check(ys.isNotEmpty()) { "메뉴가 보이지 않는다" }
            val mid = (ys.first() + ys.last()) / 2
            val xs = (0 until WIDTH * DENSITY).filter { x -> bmp.getColor(x, mid) == menuColor }
            return Triple(ys.first(), ys.last(), (xs.first() + xs.last()) / 2)
        }

        /** 메뉴 줄 수(줄 48dp + 위아래 여백 8dp). */
        fun menuRows(@Suppress("UNUSED_PARAMETER") at: Offset, b: Rect): Int {
            val (top, bottom, _) = menuBox(b)
            return ((bottom - top) / DENSITY - 16 + 24) / 48
        }

        /** 메뉴 [index]번째 줄을 누른다. */
        fun tapMenu(@Suppress("UNUSED_PARAMETER") at: Offset, b: Rect, index: Int) {
            val (top, _, x) = menuBox(b)
            tap(Offset(x.toFloat(), top + (8 + 24 + 48 * index) * DENSITY.toFloat()))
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

    private companion object {
        const val FRAME = 16_000_000L
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
