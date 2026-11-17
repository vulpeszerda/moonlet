package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Box
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import com.stellaforge.moonlet.ui.shell.PhoneFrame
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.isSpecified
import androidx.compose.ui.graphics.toArgb
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.LocalLinkUnderline
import com.stellaforge.moonlet.ui.theme.ReadingText
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.style.TextDecoration
import com.stellaforge.moonlet.core.settings.ThemeMode
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.Image
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * 화면 맨 아래 고정 입력창(렌더러 8 composer, 설계 AR-30 11.2 · LEADER-441).
 * 폰 360×640dp, 떠 있는 탭 바 76dp(#181). 입력창은 48dp 알약(DV-404)이라 가운데가 아래에서 76 + 8 + 24dp —
 * 누르는 자리(76 + 8 + 28dp)는 그 안에 든다.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ComposerTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면이 내려 주는 모양(본문만 줄임)
    private fun session(disabled: Boolean = false, lines: Int = 3, attach: Boolean = false) = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,
           "body":[${(1..lines).joinToString(",") { """{"type":"text","text":"줄 $it"}""" }}],
           "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"
                       ${if (attach) ""","attach":{"type":"image_picker","id":"files","label":"파일 붙이기","max":4,"value":[],"accept":"any"}""" else ""}
                       ${if (disabled) ""","disabled":true,"hint":"끝난 세션이에요"""" else ""}}}""",
    )

    private class Run(val scene: ImageComposeScene, val sent: MutableList<String>, val form: MutableMap<String, JsonElement>)

    private fun run(
        screen: () -> UiScreen,
        text: String = "",
        enterToSend: Boolean = true,
        listState: LazyListState = LazyListState(),
        heightDp: Int = HEIGHT,
        viewport: () -> Int = { heightDp },
        topBar: Int = 0,
        block: Run.() -> Unit,
    ) {
        val sent = mutableListOf<String>()
        val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive(text))
        val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> c.forEach { sent += it["name"]!!.jsonPrimitive.content } },
                                onEdit = { id, v -> form[id] = v })
        val scene = ImageComposeScene(WIDTH, heightDp, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                CompositionLocalProvider(LocalBottomBarInset provides BAR.dp, LocalTopBarInset provides { topBar.dp }) {
                    Box(Modifier.fillMaxWidth().height(viewport().dp).background(MoonletTheme.colors.bg)) {
                        val s = screen()
                        if (enterToSend) {
                            ServerScreenContent(s, s.title, scope, listState, loading = false, error = null, onBack = {})
                        } else {
                            ScreenComposer(s.composer!!, scope, enterToSend = false)
                        }
                    }
                }
            }
        }
        try {
            frames(scene)
            Run(scene, sent, form).block()
        } finally {
            scene.close()
        }
    }

    /** 시험 시계 — 프레임마다 앞으로만 간다(애니메이션 스크롤이 시간을 따라 움직이게, LEADER-681). */
    private var clock = 0L

    private fun frames(scene: ImageComposeScene, n: Int = 30) {
        repeat(n) { scene.render(clock); clock += 16_000_000L }
    }

    private fun Run.tap(x: Float, y: Float, n: Int = 30) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene, n)
    }

    private fun Run.key(shift: Boolean) {
        for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
            scene.sendKeyEvent(KeyEvent(Key.Enter, type, codePoint = '\n'.code, isShiftPressed = shift))
        }
        frames(scene)
    }

    private val rowY = (HEIGHT - BAR - 8 - 28).toFloat()

    @Test
    fun sendButtonSitsAboveTheTabBar() {
        // 사람이 누르는 자리: 오른쪽 끝 보내기 버튼(본문 좌우 20dp 안쪽, 버튼 48dp)
        run({ session() }, text = "안녕") {
            tap(WIDTH - 20f - 24f, rowY)
            assertEquals(listOf("send"), sent)
            // 탭 바 자리(아래 76dp)를 눌러도 보내지 않는다 — 입력창이 탭 바에 가리지 않고 그 위에 있다
            tap(WIDTH - 20f - 24f, HEIGHT - BAR / 2f)
            assertEquals(listOf("send"), sent)
        }
    }

    @Test
    fun emptyOrDisabledDoesNotSend() {
        run({ session() }, text = "  ") {
            tap(WIDTH - 44f, rowY)
            assertTrue(sent.isEmpty())
        }
        run({ session(disabled = true) }, text = "안녕") {
            tap(WIDTH - 44f, rowY)
            assertTrue(sent.isEmpty())
        }
    }

    @Test
    fun desktopEnterSendsShiftEnterAddsLine() {
        run({ session() }, text = "안녕") {
            tap(100f, rowY) // 입력창을 눌러 포커스
            key(shift = true)
            assertTrue(sent.isEmpty())
            assertEquals("안녕\n", form["msg"]!!.jsonPrimitive.content)
            key(shift = false)
            assertEquals(listOf("send"), sent)
            assertEquals("안녕\n", form["msg"]!!.jsonPrimitive.content) // Enter는 줄바꿈을 넣지 않는다
        }
    }

    @Test
    fun phoneEnterIsNewLine() {
        run({ session() }, text = "안녕", enterToSend = false) {
            tap(100f, 36f)
            key(shift = false)
            assertTrue(sent.isEmpty())
            assertEquals("안녕\n", form["msg"]!!.jsonPrimitive.content)
        }
    }

    @Test
    fun keyboardUpKeepsComposerVisible() {
        // 키보드(약 300dp)가 올라온 폰: 보이는 높이가 줄어도 입력창은 맨 아래 보이는 자리에 있다
        val h = HEIGHT - 300
        run({ session(lines = 40) }, text = "안녕", heightDp = h) {
            tap(WIDTH - 44f, (h - BAR - 8 - 28).toFloat())
            assertEquals(listOf("send"), sent)
        }
    }

    /**
     * DV-404: 실제 화면 틀(PhoneFrame)에 넣고 키보드가 올라온 상태. 앱 뿌리가 이미 본문을 키보드 위에서 끝내므로(보이는 높이 [h]),
     * 입력창은 그 맨 아래 = 키보드 바로 위에 붙고, 탭 바는 치워진다. 예전에는 키보드 높이를 한 번 더 띄워 입력창이 화면 가운데에 떴다.
     */
    @Test
    fun keyboardUpComposerSitsRightAboveKeyboardInPhoneFrame() {
        val h = HEIGHT - 300
        for (keyboardUp in listOf(true, false)) {
            val sent = mutableListOf<String>()
            val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive("안녕"))
            val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> c.forEach { sent += it["name"]!!.jsonPrimitive.content } },
                                    onEdit = { id, v -> form[id] = v })
            val scene = ImageComposeScene(WIDTH, h, Density(1f)) {
                MoonletTheme(ThemeMode.LIGHT) {
                    PhoneFrame(topBar = {}, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp)) }, keyboardUp = keyboardUp) {
                        val s = session(lines = 40)
                        ServerScreenContent(s, s.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
            try {
                frames(scene)
                val run = Run(scene, sent, form)
                // 알약(48dp)의 가운데 = 아래 끝에서 8 + 24dp
                run.tap(WIDTH - 44f, (h - 8 - 24).toFloat())
                if (keyboardUp) assertEquals(listOf("send"), sent, "키보드 바로 위에 입력창")
                else assertTrue(sent.isEmpty(), "키보드가 없으면 그 자리는 탭 바")
            } finally {
                scene.close()
            }
        }
    }

    /**
     * DV-411: 대화 화면(composer)이 떠 있으면 키보드가 없어도 탭 바를 치우고 입력창이 맨 아래에 붙는다.
     * 입력창이 없는 화면은 탭 바 그대로(그 자리를 눌러도 화면 명령이 아니라 탭 바).
     */
    @Test
    fun chatScreenHidesTabBarOthersKeepIt() {
        for (chat in listOf(true, false)) {
            val sent = mutableListOf<String>()
            var tabTapped = false
            val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive("안녕"))
            val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> c.forEach { sent += it["name"]!!.jsonPrimitive.content } },
                                    onEdit = { id, v -> form[id] = v })
            val chrome = ChromeVisibility(200f)
            val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
                MoonletTheme(ThemeMode.LIGHT) {
                    PhoneFrame(topBar = {}, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp).clickable { tabTapped = true }) },
                               chrome = chrome, keyboardUp = false) {
                        CompositionLocalProvider(LocalChromeVisibility provides chrome) {
                            val s = if (chat) session(lines = 40) else session(lines = 40).copy(composer = null)
                            ServerScreenContent(s, s.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                        }
                    }
                }
            }
            try {
                frames(scene)
                Run(scene, sent, form).tap(WIDTH - 44f, (HEIGHT - 8 - 24).toFloat())
                if (chat) {
                    assertEquals(listOf("send"), sent, "대화 화면은 맨 아래가 입력창")
                    assertFalse(tabTapped, "대화 화면에는 탭 바가 없다")
                } else {
                    assertTrue(tabTapped, "다른 화면은 탭 바 그대로")
                }
            } finally {
                scene.close()
            }
        }
    }

    /**
     * DV-439: 대화 화면도 상단 바가 다른 화면과 같은 규칙으로 숨고 나온다(DV-428의 고정 예외를 없앰).
     * 들어가면 맨 아래부터라(stick_bottom, DV-431) 먼저 손가락을 내려 지난 대화를 본 뒤, 위로 밀면 숨고 아래로 끌면 나온다.
     * 숨든 나오든 입력창은 맨 아래(키보드가 있으면 키보드 바로 위) 같은 자리에서 눌린다.
     */
    @Test
    fun chatScreenTopBarHidesAndShowsWithFingerKeepingComposerAtBottom() {
        for (keyboardUp in listOf(false, true)) {
            val h = if (keyboardUp) HEIGHT - 300 else HEIGHT
            val sent = mutableListOf<String>()
            val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive("안녕"))
            val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> c.forEach { sent += it["name"]!!.jsonPrimitive.content } },
                                    onEdit = { id, v -> form[id] = v })
            val chrome = ChromeVisibility(maxHidePx = 64f)
            val list = LazyListState()
            val topBar = TopBarState()
            val scene = ImageComposeScene(WIDTH, h, Density(1f)) {
                MoonletTheme(ThemeMode.LIGHT) {
                    PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp)) },
                               chrome = chrome, keyboardUp = keyboardUp) {
                        // 실제 앱(PhoneShell)처럼 상단 바는 화면 틀 한 곳 — 화면이 제목만 올린다.
                        CompositionLocalProvider(LocalChromeVisibility provides chrome, LocalTopBar provides topBar) {
                            val s = session(lines = 40)
                            ServerScreenContent(s, s.title, scope, list, loading = false, error = null, onBack = {})
                        }
                    }
                }
            }
            try {
                frames(scene)
                val run = Run(scene, sent, form)
                val composerY = (h - 8 - 24).toFloat()
                // 끄는 자리는 대화 칸 안(상단 바 64dp 아래 ~ 입력창 위) — 키보드가 있으면 보이는 칸이 340dp뿐이다.
                drag(scene, from = 100f, dy = 150f)
                assertEquals(0f, chrome.hidden, "지난 대화를 보려고 아래로 끌면 상단 바는 보인 채")
                assertTrue(list.canScrollForward, "아래로 끌었으니 맨 아래에서 올라와 있다")
                drag(scene, from = 250f, dy = -150f)
                assertEquals(1f, chrome.hidden, "내용을 위로 밀면 상단 바가 숨는다(키보드=$keyboardUp)")
                run.tap(WIDTH - 44f, composerY)
                assertEquals(listOf("send"), sent, "숨은 채로도 입력창은 맨 아래 그 자리")
                drag(scene, from = 100f, dy = 150f)
                assertEquals(0f, chrome.hidden, "아래로 끌면 다시 나온다")
                Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)  // 막 누른 직후 같은 자리는 무시한다(따닥 막기, LEADER-502)
                run.tap(WIDTH - 44f, composerY)
                assertEquals(listOf("send", "send"), sent, "나온 뒤에도 입력창은 맨 아래 그 자리")
            } finally {
                scene.close()
            }
        }
    }

    /**
     * 손가락을 (80, [from])에 대고 [dy]만큼(음수 = 위로) 천천히 끈 뒤, 플링이 없게 멈췄다가 뗀다.
     * 가운데가 아닌 왼쪽을 끈다 — 위로 올려 읽는 동안 목록 아래 가운데에 "맨 아래로" 버튼이 뜬다(DV-431).
     */
    private fun drag(scene: ImageComposeScene, from: Float, dy: Float) {
        val start = Offset(80f, from)
        var t = dragClock
        scene.sendPointerEvent(PointerEventType.Press, start, type = PointerType.Touch, timeMillis = t)
        scene.render(t * 1_000_000L)
        for (i in 1..20) {
            t += 16
            scene.sendPointerEvent(PointerEventType.Move, start + Offset(0f, dy * i / 20), type = PointerType.Touch, timeMillis = t)
            scene.render(t * 1_000_000L)
        }
        t += 500
        scene.sendPointerEvent(PointerEventType.Move, start + Offset(0f, dy), type = PointerType.Touch, timeMillis = t)
        scene.sendPointerEvent(PointerEventType.Release, start + Offset(0f, dy), type = PointerType.Touch, timeMillis = t)
        repeat(20) { t += 16; scene.render(t * 1_000_000L) }
        dragClock = t + 1000
    }

    private var dragClock = 10_000L

    @Test
    fun richRunsBoldItalicCodeLink() {
        // 렌더러 11 text runs(DV-411): 서버 markdown.runs가 나눈 조각마다 굵게·기울임·코드(고정폭+바탕)·링크
        val runs = json.decodeFromString<List<JsonObject>>(
            """[{"text":"1. 빽빽해요","bold":true},{"text":" 그리고 "},{"text":"/mcp","code":true},
                {"text":" 와 "},{"text":"기울임","italic":true},{"text":" "},{"text":"CLAUDE.md","url":"https://x/a"}]""",
        )
        val c = LightMoonletColors
        val t = richText(runs, c.accent) {}
        val plain = t.text.replace("⁠", "")
        val pad = Char(0x202F)  // 코드 양옆 좁은 여백(DV-430)
        assertEquals("1. 빽빽해요 그리고 $pad/mcp$pad 와 기울임 CLAUDE.md", plain)
        // 한글은 글자 사이에 묶기 문자가 끼므로(keepWords) 첫 글자 자리로 찾는다
        fun styleAt(s: String) = t.text.indexOf(s.first()).let { at -> t.spanStyles.filter { it.start <= at && at < it.end }.map { it.item } }
        assertTrue(styleAt("빽빽").any { it.fontWeight == FontWeight.SemiBold }, "굵게")
        assertTrue(styleAt("/mcp").any { it.fontFamily == FontFamily.Monospace }, "코드 = 고정폭")
        assertTrue(styleAt("/mcp").none { it.background.isSpecified }, "바탕은 글자 칸이 아니라 drawCodeBoxes가 둥글게 그린다(DV-430)")
        val box = t.getStringAnnotations(CODE_TAG, 0, t.length).single()
        val boxText = t.text.substring(box.start, box.end)
        assertEquals("$pad/mcp$pad", boxText.filter { it != Char(0x2060) }, "바탕 자리 = 코드 + 양옆 좁은 여백")
        assertTrue(Char(0x200B) !in boxText, "맨 앞 /는 줄바꿈 자리가 아니다(/mcp가 갈리지 않게)")
        assertTrue(styleAt("기울임").any { it.fontStyle == FontStyle.Italic }, "기울임")
        assertTrue(styleAt("그리고").none { it.fontWeight != null || it.fontFamily != null }, "보통 글은 꾸밈 없음")
        val link = t.getLinkAnnotations(0, t.length).single()
        assertEquals("CLAUDE.md", t.text.substring(link.start, link.end))
    }

    @Test
    fun longCodePathBreaksOnlyAfterSlash() {
        // DV-430: 긴 경로 코드는 `/` 뒤에서만 줄바꿈 자리가 열린다(`turn.py:1`/`71`처럼 글자 중간에서 갈리지 않게)
        val runs = json.decodeFromString<List<JsonObject>>("""[{"text":"src/ikran/core/session/turn.py:171","code":true}]""")
        val t = richText(runs, LightMoonletColors.accent) {}.text
        val breaks = t.withIndex().filter { it.value == Char(0x200B) }.map { t[it.index - 1] }
        assertEquals(List(4) { '/' }, breaks, "줄바꿈 자리는 / 네 곳 뒤뿐")
        assertEquals("src/ikran/core/session/turn.py:171", t.filter { it.code < 0x2000 }, "글자는 그대로")
    }

    @Test
    fun followsBottomUnlessScrolledUp() {
        var lines by mutableStateOf(40)
        val list = LazyListState()
        run({ session(lines = lines) }, listState = list) {
            assertFalse(list.canScrollForward, "처음 열면 맨 아래")
            lines = 45
            frames(scene)
            assertFalse(list.canScrollForward, "새 내용이 오면 따라간다")

            runBlocking { list.scrollToItem(0) } // 사용자가 위로 올려 둠
            frames(scene)
            lines = 50
            frames(scene)
            assertEquals(0, list.firstVisibleItemIndex, "위로 올려 둔 동안은 그대로")

            runBlocking { list.scrollToItem(49, 1_000_000) } // 다시 맨 아래까지 내림
            frames(scene)
            lines = 55
            frames(scene)
            assertFalse(list.canScrollForward, "다시 따라간다")
        }
    }

    /** 줄마다 서버처럼 key `ev:<n>`를 단 대화 + pin(렌더러 23) = 마지막 내 말 줄. */
    private fun pinned(lines: Int, pin: Int, answer: Int = 0) = session(lines = lines + answer).let { s ->
        s.copy(body = s.body.mapIndexed { i, n -> JsonObject(n + ("key" to JsonPrimitive("ev:${i + 1}"))) }, pin = "ev:$pin")
    }

    /**
     * 붙인 줄 [key] 위끝이 상단 바([bar]) 아래끝에서 얼마나 떨어졌나 · 앞 줄이 바 아래에 조금이라도 보이나.
     * 앞 메시지 끝은 바 아래끝에 닿고, 내 말 위에는 줄 간격만 보여야 한다(LEADER-680·686).
     */
    private fun LazyListState.pinnedAt(key: String, bar: Int): Pair<Int, Boolean> {
        val info = layoutInfo
        val barEnd = info.viewportStartOffset + bar
        val pin = info.visibleItemsInfo.first { it.key == key }
        val above = info.visibleItemsInfo.any { it.index < pin.index && it.offset + it.size > barEnd }
        return pin.offset - barEnd to above
    }

    /** 붙여 둔 채 긴 답의 끝: 빈 칸 줄 위끝(= 마지막 줄 끝 + 줄 간격)이 입력창 위(보이는 칸 끝)에 닿았다. */
    private fun LazyListState.atAnswerEnd(): Boolean {
        val info = layoutInfo
        val end = info.visibleItemsInfo.firstOrNull { it.key == FILLER_KEY } ?: return false
        return kotlin.math.abs(end.offset - (info.viewportEndOffset - info.afterContentPadding)) <= 1
    }

    /** 보이는 대화 줄 사이 간격들(빈 칸 줄 뺌) — 붙인 줄 위만 넓으면 안 된다(LEADER-686). */
    private fun LazyListState.rowGaps(): Set<Int> = layoutInfo.visibleItemsInfo.filter { it.key != FILLER_KEY }
        .zipWithNext { a, b -> b.offset - (a.offset + a.size) }.toSet()

    @Test
    fun sendPinsMyMessageAtTopAndAnswerFillsBelow() {
        // LEADER-643(Claude 앱): 보내면 내 말이 맨 위에 붙고, 답이 짧아도 그대로, 길어져도 끌려 내려가지 않는다.
        // LEADER-680·686: 그때 앞 메시지는 상단 바 아래에 한 줄도 없고, 내 말 위에는 보통 줄 간격(12)만. 간격은 모든 줄이 같다.
        for (before in listOf(40, 3)) for (bar in listOf(0, 64)) { // 긴 대화 · 짧은 대화 × 상단 바 없음 · 폰 상단 바
            var screen by mutableStateOf(pinned(before, pin = before))
            val list = LazyListState()
            run({ screen }, text = "질문", listState = list, topBar = bar) {
                assertFalse(list.canScrollForward, "처음 열면 맨 아래($before)")
                tap(WIDTH - 44f, rowY) // 보내기
                assertEquals(listOf("send"), sent)
                screen = pinned(before + 1, pin = before + 1) // 서버가 방금 보낸 내 말 줄과 새 pin을 준다
                assertTrue(list.glides(scene), "내 말은 순간이동하지 않고 부드럽게 올라간다($before, 바 $bar)") // LEADER-681
                frames(scene)
                val mine = "ev:${before + 1}"
                assertEquals(12 to false, list.pinnedAt(mine, bar), "보낸 직후 내 말이 맨 위, 바 아래에 앞 줄 없음($before, 바 $bar)")
                // LEADER-764: 바 뒤(반투명 상단 바·상태 표시줄 자리)에도 앞 답 끝이 비치지 않는다
                if (bar > 0) assertFalse(drawsBehindBar(bar), "보낸 직후 바 뒤에 앞 대화가 그려지지 않는다($before)")
                screen = pinned(before + 1, pin = before + 1, answer = 2) // 답이 짧게 들어옴
                frames(scene)
                assertEquals(12 to false, list.pinnedAt(mine, bar), "답이 짧아도 내 말은 맨 위($before, 바 $bar)")
                screen = pinned(before + 1, pin = before + 1, answer = 40) // 답이 화면보다 길어짐
                frames(scene)
                assertEquals(12 to false, list.pinnedAt(mine, bar), "답이 길어져도 바닥으로 따라가지 않는다($before, 바 $bar)")
                assertTrue(list.canScrollForward, "아래 답은 사람이 내려 읽는다")
                runBlocking { list.scrollBy(-150f) } // 위로 올려 앞 대화와 내 말을 함께 본다
                frames(scene)
                assertEquals(setOf(12), list.rowGaps(), "위로 올려도 줄 간격이 모두 같다($before, 바 $bar)")
                // 짧은 대화는 올려도 맨 위 여백뿐이라 긴 대화만 본다
                if (bar > 0 && before == 40) assertTrue(drawsBehindBar(bar), "위로 올리면 보통처럼 바 뒤에도 비친다($before)")
                tap(WIDTH / 2f, (HEIGHT - BAR - 64 - 8 - 20).toFloat(), n = 0) // "맨 아래로"
                assertTrue(list.glides(scene), "맨 아래로도 부드럽게 내려간다($before, 바 $bar)") // LEADER-681
                frames(scene, 60)
                // 따라가는 동안은 붙임을 둔 채 목록 끝에 넉넉한 빈 칸이 있다(#604) — 끝 = 마지막 줄 끝 + 줄 간격이 보이는 칸 끝
                assertTrue(list.atAnswerEnd(), "맨 아래로를 누르면 맨 아래($before)")
                screen = pinned(before + 1, pin = before + 1, answer = 45)
                frames(scene)
                assertTrue(list.atAnswerEnd(), "그다음은 다시 따라간다($before)")
            }
        }
    }

    /**
     * 목록 맨 위 [bar]dp 띠(상단 바 뒤)에 목록이 무엇이든 그렸나 — 바탕색이 아닌 점이 있나.
     * 이 시험 화면은 화면 틀 없이 ServerScreenContent 제 제목 줄(TopAppBar 64dp)이 위에 있어 목록은 그 아래에서 시작한다.
     */
    private fun Run.drawsBehindBar(bar: Int): Boolean {
        val bitmap = Bitmap.makeFromImage(scene.render(clock))
        val bg = LightMoonletColors.bg.toArgb()
        return (TITLE until TITLE + bar).any { y -> (0 until WIDTH).any { x -> bitmap.getColor(x, y) != bg } }
    }

    /** 몇 프레임 동안 스크롤 자리가 세 군데 이상을 지나나 — 한 프레임에 건너뛰면(순간이동) 두 군데뿐이다. */
    private fun LazyListState.glides(scene: ImageComposeScene): Boolean {
        val spots = (1..12).map { frames(scene, 1); firstVisibleItemIndex to firstVisibleItemScrollOffset }
        return spots.distinct().size >= 3
    }

    @Test
    fun pinWithoutSendingDoesNotMove() {
        // 다른 기기에서 보낸 글처럼 내가 보내지 않았는데 pin이 바뀌면 지금처럼 따라가기만 — 위로 올려 둔 자리도 그대로.
        var screen by mutableStateOf(pinned(40, pin = 40))
        val list = LazyListState()
        run({ screen }, listState = list) {
            screen = pinned(41, pin = 41)
            frames(scene)
            assertFalse(list.canScrollForward, "보내지 않았으면 맨 아래를 따라간다")
            runBlocking { list.scrollToItem(0) } // 위로 올려 둠
            frames(scene)
            screen = pinned(42, pin = 42)
            frames(scene)
            assertEquals(0, list.firstVisibleItemIndex, "위로 올려 둔 자리 그대로")
        }
    }

    @Test
    fun opensAtBottomEvenWhenListWasLaidOutFirst() {
        // DV-431 원인: 폰은 긴 대화를 맨 위에 먼저 배치한 뒤에야 따라가기 판단이 처음 돈다. 예전 판단은 그 첫 값을
        // "맨 아래 아님 = 사용자가 올림"으로 읽어 따라가기를 꺼서, 들어가면 맨 위였다. 같은 순서를 만든다:
        // 따라가기 없는 화면으로 긴 목록을 맨 위에 먼저 그리고, 그다음 stick_bottom을 켠다.
        var stick by mutableStateOf(false)
        val list = LazyListState()
        run({ session(lines = 60).copy(stickBottom = stick) }, listState = list) {
            assertEquals(0, list.firstVisibleItemIndex, "먼저 맨 위에 배치됨")
            stick = true
            frames(scene)
            assertFalse(list.canScrollForward, "따라가기가 늦게 시작해도 맨 아래에서 시작")
        }
    }

    @Test
    fun startTopOpensAtTopAndSendingJumpsToBottom() {
        // LEADER-596: tf 티켓 상세(start_top)는 열면 맨 위(제목·본문)부터. 읽는 중 새 글이 와도 끌려 내려가지 않고 "맨 아래로"가 뜬다.
        // 글을 보내면 맨 아래로 내려가 방금 단 글까지 따라간다.
        var lines by mutableStateOf(40)
        val list = LazyListState()
        run({ session(lines = lines).copy(startTop = true) }, text = "글", listState = list) {
            assertEquals(0 to 0, list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset, "맨 위에서 시작")
            lines = 45
            frames(scene)
            assertEquals(0 to 0, list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset, "새 글이 와도 맨 위 그대로")
            assertTrue(list.canScrollForward)
            tap(WIDTH - 44f, rowY) // 보내기
            assertEquals(listOf("send"), sent)
            assertFalse(list.canScrollForward, "보내면 맨 아래")
            lines = 46 // 방금 단 글이 서버에서 돌아옴
            frames(scene)
            assertFalse(list.canScrollForward, "방금 단 글까지 따라간다")
        }
    }

    @Test
    fun startTopShowsJumpButton() {
        // 맨 위에서 열린 채로 "맨 아래로" 버튼이 떠 있고, 누르면 맨 아래로 간다.
        val list = LazyListState()
        val jumpAt = Offset(WIDTH / 2f, (HEIGHT - BAR - 64 - 8 - 20).toFloat())
        run({ session(lines = 40).copy(startTop = true) }, listState = list) {
            assertTrue(list.canScrollForward)
            tap(jumpAt.x, jumpAt.y)
            assertFalse(list.canScrollForward, "버튼을 누르면 맨 아래")
        }
    }

    @Test
    fun startTopShortThreadStillFollows() {
        // 짧은 스레드(한 화면에 다 보임)는 이미 맨 아래에 닿아 있으니, 글이 늘면 따라간다.
        var lines by mutableStateOf(3)
        val list = LazyListState()
        run({ session(lines = lines).copy(startTop = true) }, listState = list) {
            assertFalse(list.canScrollForward)
            lines = 40
            frames(scene)
            assertFalse(list.canScrollForward, "맨 아래에 닿아 있었으면 따라간다")
        }
    }

    @Test
    fun keyboardKeepsLastLineVisible() {
        // 보이는 칸이 줄면(키보드가 올라옴) 마지막 줄이 가려지지 않게 맨 아래로 다시 맞춘다.
        var height by mutableStateOf(HEIGHT)
        val list = LazyListState()
        run({ session(lines = 40) }, listState = list, viewport = { height }) {
            assertFalse(list.canScrollForward)
            height = HEIGHT - 280
            frames(scene)
            assertFalse(list.canScrollForward, "키보드가 올라와도 마지막 줄이 보인다")
        }
    }

    @Test
    fun scrolledUpByUserShowsJumpButton() {
        // 사람이 휠로 위로 올려 읽는 동안: 새 답이 와도 끌어내리지 않고 "맨 아래로" 버튼, 누르면 맨 아래로 가서 다시 따라간다.
        var lines by mutableStateOf(40)
        val list = LazyListState()
        val jumpAt = Offset(WIDTH / 2f, (HEIGHT - BAR - 64 - 8 - 20).toFloat()) // 목록 칸 아래 가운데(입력창 64dp 위)
        run({ session(lines = lines) }, listState = list) {
            val atBottom = shot()
            assertFalse(list.canScrollForward)
            val mid = Offset(WIDTH / 2f, 200f)
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(5) { scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, -10f)); frames(scene) }
            assertTrue(list.canScrollForward, "위로 올라감")
            val before = list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset
            lines = 45
            frames(scene)
            assertEquals(before, list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset, "읽는 중에는 끌어내리지 않는다")
            val up = shot()
            assertTrue(up.pixel(jumpAt.x.toInt(), jumpAt.y.toInt()) != atBottom.pixel(jumpAt.x.toInt(), jumpAt.y.toInt()), "맨 아래로 버튼이 보인다")

            tap(jumpAt.x, jumpAt.y)
            assertFalse(list.canScrollForward, "버튼을 누르면 맨 아래")
            lines = 50
            frames(scene)
            assertFalse(list.canScrollForward, "다시 따라간다")
        }
    }

    @Test
    fun composerFloatsWithoutLayerOrLine() {
        // LEADER-597: 입력창은 대화 위에 떠 있는 알약뿐이다 — 아래에 가려진 대화가 있어도 줄 전체 면·위 구분선(예전 #242)을 그리지 않는다.
        // 면이 입력 줄에만 깔리고 아래 여백(내비게이션 바 자리)은 비어, 띠도 떠 있는 것도 아닌 모양이었다.
        // 대신 뒤에 바탕색으로 짙어지는 그라데이션을 깔아 아래 여백으로 본문 글자가 비치지 않는다.
        val c = LightMoonletColors
        val list = LazyListState()
        run({ session(lines = 40) }, listState = list) {
            runBlocking { list.scrollToItem(0) } // 사용자가 위로 올려 둠 — 예전에는 이때 면·선이 생겼다
            frames(scene)
            assertTrue(list.canScrollForward, "아래에 가려진 대화가 있다")
            val up = shot()
            assertEquals(-1, up.lineRow(), "구분선 없음")
            assertEquals(c.bg.toArgb(), up.pixel(2, (rowY - 30).toInt()), "알약 바깥 화면 끝은 면 없이 뒤(바탕)")
            // 본문 "줄 N" 글자가 지나가는 왼쪽 칸: 알약 아래 여백(탭 바·내비게이션 바 자리)에 어두운 글자 점이 없다(알약 그림자의 옅은 회색은 괜찮다)
            val bitmap = Bitmap.makeFromImage(up)
            for (y in HEIGHT - BAR until HEIGHT) for (x in 16 until 120 step 2) {
                val red = (bitmap.getColor(x, y) shr 16) and 0xFF
                assertTrue(red > 0xE8, "아래 여백에 본문이 비치지 않는다 ($x,$y): ${Integer.toHexString(bitmap.getColor(x, y))}")
            }
        }
    }

    @Test
    fun attachedFileAloneCanBeSent() {
        // 렌더러 9 attach(설계 AR-30 P3): 글 없이 파일만 붙여도 보낼 수 있다. 고른 파일 줄은 입력창 위에 생기고
        // 입력창 줄은 아래 고정 자리 그대로다. 붙이기 버튼은 운영체제 파일 창을 여므로 누르지 않는다 — 고른 값은 form에 넣는다.
        val file = json.decodeFromString<JsonElement>("""[{"name":"메모.txt","mime":"text/plain","data":"aGVsbG8="}]""")
        run({ session(attach = true) }) {
            tap(WIDTH - 44f, rowY)
            assertTrue(sent.isEmpty(), "글도 파일도 없으면 보내지 않는다")
            form["files"] = file
            frames(scene)
            tap(WIDTH - 44f, rowY)
            assertEquals(listOf("send"), sent)
        }
    }

    @Test
    fun inlineLinksAreColoredAndKeepText() {
        // 렌더러 10 text links(DV-404): 링크 글자만 색칠된 링크로, 나머지 글은 그대로(한글 줄바꿈 묶기만 더해짐)
        val links = listOf(JsonObject(mapOf("text" to JsonPrimitive("PR"), "url" to JsonPrimitive("https://example.com/pr"))))
        val text = linkedText("고쳤어요. PR 보세요.", links, LightMoonletColors.accent) {}
        assertEquals("고쳤어요. PR 보세요.", text.text.replace("⁠", ""))
        val link = text.getLinkAnnotations(0, text.length).single()
        assertEquals("PR", text.text.substring(link.start, link.end))
        // 글에 없는 링크는 건너뛴다
        assertEquals(0, linkedText("링크 없음", links, LightMoonletColors.accent) {}.getLinkAnnotations(0, 5).size)
    }

    @Test
    fun readingTextKeepsMoonletColorsAndOnlyUnderlinesLinks() {
        // LEADER-505: 그리핀 대화(ReadingText)는 글 크기·밑줄 링크만 바꾸고 색은 Moonlet 테마 그대로(DV-455의 Claude 색을 뺐다)
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            var outer: Pair<Any, Any>? = null
            var inner: Triple<Any, Any, Boolean>? = null
            var plain = true
            val scene = ImageComposeScene(360, 200, Density(1f)) {
                MoonletTheme(mode) {
                    outer = MoonletTheme.colors to MaterialTheme.colorScheme
                    plain = LocalLinkUnderline.current
                    ReadingText(true) { inner = Triple(MoonletTheme.colors, MaterialTheme.colorScheme, LocalLinkUnderline.current) }
                }
            }
            scene.render()
            scene.close()
            assertEquals(outer!!.first, inner!!.first, "$mode Moonlet 색")
            assertEquals(outer!!.second, inner!!.second, "$mode Material 색")
            assertEquals(true, inner!!.third)
            assertEquals(false, plain)  // 다른 화면 링크는 밑줄 없음
        }
        val runs = listOf(JsonObject(mapOf("text" to JsonPrimitive("CLAUDE.md"), "url" to JsonPrimitive("https://example.com"))))
        val link = richText(runs, LightMoonletColors.accent, underline = true) {}.getLinkAnnotations(0, 9).single()
        val style = (link.item as LinkAnnotation.Clickable).styles?.style
        assertEquals(TextDecoration.Underline, style?.textDecoration)
        assertEquals(LightMoonletColors.accent, style?.color)
        val plainLink = richText(runs, LightMoonletColors.accent) {}.getLinkAnnotations(0, 9).single()
        assertEquals(null, (plainLink.item as LinkAnnotation.Clickable).styles?.style?.textDecoration)
    }

    private fun Run.shot(): Image = scene.render(30 * 16_000_000L)

    private fun Image.pixel(x: Int, y: Int): Int = Bitmap.makeFromImage(this).getColor(x, y)

    /** 왼쪽 끝(본문 좌우 여백 안, 목록 글이 없는 곳)에서 line 색인 줄. 없으면 -1. */
    private fun Image.lineRow(): Int {
        val bitmap = Bitmap.makeFromImage(this)
        val line = LightMoonletColors.line.toArgb()
        return (0 until height).firstOrNull { bitmap.getColor(2, it) == line } ?: -1
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 76
        const val TITLE = 64
    }
}
