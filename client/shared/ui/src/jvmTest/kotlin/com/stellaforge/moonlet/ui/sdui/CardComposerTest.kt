package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.Job
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 렌더러 12 그리핀 카드 입력창(DV-432, LEADER-470·472 — Claude 앱 입력창): 아랫줄 오른쪽 원형 버튼이
 * 실행 중이고 글·파일이 없으면 [중지], 글을 쓰면 [보내기], 파일이 올라가는 동안은 막힘. 접힌 도구 줄은 누르면 펼친다.
 * 폰 360×640dp, 떠 있는 탭 바 76dp. 카드: 바깥 위아래 8 · 안쪽 8 · 글 줄 · 아랫줄 40dp 원형 버튼.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class CardComposerTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면(렌더러 12)이 내려 주는 입력창 모양
    private fun session(stop: Boolean, tools: String = MODEL_CHIP, extra: String = "") = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,
           "body":[{"type":"text","text":"줄 1"}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},
                       "placeholder":"메시지를 대기열에 추가…"$extra,
                       "attach":{"type":"image_picker","id":"files","label":"파일 붙이기","max":20,"value":[],"accept":"any","upload":"upload"},
                       "tools":[$tools],
                       "menu":[{"type":"text","text":"작업 위치"}]
                       ${if (stop) ""","stop":{"type":"call","name":"stop","args":{}}""" else ""}}}""",
    )

    private class Run(val scene: ImageComposeScene, val sent: MutableList<String>, val form: MutableMap<String, JsonElement>)

    private fun run(screen: UiScreen, form: Map<String, JsonElement> = emptyMap(), textScale: Float = 1f,
                    measure: @Composable () -> Unit = {}, pending: Job? = null, block: Run.() -> Unit) {
        val sent = mutableListOf<String>()
        val state = mutableStateMapOf<String, JsonElement>().apply { putAll(form) }
        val record = { c: List<JsonObject> -> c.forEach { sent += (it["name"] ?: it["type"])!!.jsonPrimitive.content } }
        val scope = RenderScope(baseUrl = "", form = state, onCommands = record, onEdit = { id, v -> state[id] = v },
                                press = pending?.let { job -> { c -> record(c); job } })
        val scene = ImageComposeScene(WIDTH, HEIGHT, Density(1f)) {
            MoonletTheme(ThemeMode.DARK, textScale) {
                measure()
                CompositionLocalProvider(LocalBottomBarInset provides BAR.dp) {
                    Box(Modifier.fillMaxWidth().height(HEIGHT.dp).background(MoonletTheme.colors.bg)) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        try {
            frames(scene)
            Run(scene, sent, state).block()
        } finally {
            scene.close()
        }
    }

    private fun frames(scene: ImageComposeScene) {
        for (f in 0 until 30) scene.render(f * 16_000_000L)
    }

    private fun Run.tap(x: Float, y: Float) {
        val at = Offset(x, y)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
        frames(scene)
    }

    /** 접힌 알약 가운데(입력 칸)를 눌러 펼친다 — 포커스가 들어가면 두 줄 카드(LEADER-523). */
    private fun Run.expand() = tap(WIDTH / 2f, buttonY)

    // 원형 버튼 가운데(접힌 한 줄·펼친 아랫줄 모두): 아래에서 탭 바 76 + 바깥 8 + 안쪽 8 + 반지름 20, 오른쪽 끝에서 화면 여백 + 테두리 1 + 안쪽 8 + 20
    private val side = ScreenSide.value.toInt()
    private val buttonY = (HEIGHT - BAR - 8 - 8 - 20).toFloat()
    private val rightX = (WIDTH - side - 1 - 8 - 20).toFloat()
    // 펼친 아랫줄 모델 칩: [+](원형 40dp) 오른쪽 8dp 뒤
    private val chipX = (side + 1 + 8 + 40 + 8 + 30).toFloat()

    @Test
    fun sendingShowsLoadingInPlaceAndIgnoresDoubleTap() {
        // 그리핀 보내기(LEADER-502): 보내는 동안 보내기 자리에서 로딩이 돌고, 따닥·연타는 한 번만 보낸다
        val pending = Job()
        run(session(stop = false), mapOf("msg" to JsonPrimitive("안녕")), pending = pending) {
            tap(rightX, buttonY)
            tap(rightX, buttonY)
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)
            tap(rightX, buttonY)
            assertEquals(listOf("send"), sent)
            System.getenv("MOONLET_PRESS_SNAPSHOT_DIR")?.let { dir ->
                scene.render(1_000_000_000L).encodeToData(org.jetbrains.skia.EncodedImageFormat.PNG)?.let { java.io.File(dir, "press-griffin-send.png").writeBytes(it.bytes) }
            }
            pending.cancel()
            frames(scene)
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)
            tap(rightX, buttonY)
            assertEquals(listOf("send", "send"), sent, "보내기가 끝나면 다시 보낼 수 있다")
        }
    }

    @Test
    fun runningEmptyShowsStopThenSendAfterTyping() {
        run(session(stop = true), mapOf("msg" to JsonPrimitive(""))) {
            tap(rightX, buttonY)
            assertEquals(listOf("stop"), sent) // 실행 중 + 빈 입력 = 중지
            form["msg"] = JsonPrimitive("대기열에 넣을 글")
            frames(scene)
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)  // 막 누른 직후 같은 자리는 무시한다(따닥 막기, LEADER-502)
            tap(rightX, buttonY)
            assertEquals(listOf("stop", "send"), sent) // 글이 있으면 같은 자리가 보내기(턴이 끝나면 이어서 간다)
        }
    }

    @Test
    fun idleEmptyDoesNothingAndUploadingBlocksSend() {
        run(session(stop = false), mapOf("msg" to JsonPrimitive(""))) {
            tap(rightX, buttonY)
            assertTrue(sent.isEmpty()) // 쉬는 중 + 빈 입력 = 막힌 보내기
        }
        val uploading = JsonArray(listOf(JsonObject(mapOf("name" to JsonPrimitive("a.pdf"), "mime" to JsonPrimitive("application/pdf"),
            "key" to JsonPrimitive("k"), "uploading" to JsonPrimitive(true)))))
        run(session(stop = false), mapOf("msg" to JsonPrimitive("이 파일 봐 줘"), "files" to uploading)) {
            tap(rightX, buttonY + 0f)
            assertTrue(sent.isEmpty()) // 올리는 중에는 보내지 않는다(id가 아직 없다)
            form["files"] = JsonArray(listOf(JsonObject(mapOf("name" to JsonPrimitive("a.pdf"), "mime" to JsonPrimitive("application/pdf"),
                "key" to JsonPrimitive("k"), "file_id" to JsonPrimitive("st_1-a.pdf")))))
            frames(scene)
            tap(rightX, buttonY)
            assertEquals(listOf("send"), sent)
        }
    }

    @Test
    fun modelChipOpensItsSheet() {
        // 모델 칩: [+](원형 40dp) 오른쪽 8dp 뒤 — 누르면 서버가 준 sheet 명령
        run(session(stop = false), mapOf("msg" to JsonPrimitive(""))) {
            expand()
            tap(chipX, buttonY)
            assertEquals(listOf("sheet"), sent)
        }
    }

    @Test
    fun foldsToOneLineUntilFocusedAndFoldsBackOnOutsideTap() {
        // LEADER-523(Claude 앱 입력창): 포커스가 없으면 한 줄 알약이라 모델 칩이 없다 — 칩 자리를 눌러도 입력 칸으로 간다(펼침).
        // 펼치면 칩이 보이고, 대화 빈 곳을 누르면 다시 접힌다. 쓰던 글은 접힌 줄에 남고 그 자리에서 보낼 수 있다.
        run(session(stop = false), mapOf("msg" to JsonPrimitive(""))) {
            tap(chipX, buttonY)
            assertTrue(sent.isEmpty(), "접힌 줄에는 칩이 없다")
            tap(chipX, buttonY)
            assertEquals(listOf("sheet"), sent, "한 번 누르면 펼쳐져 칩이 나온다")
            tap(WIDTH / 2f, 200f) // 대화 빈 곳
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)
            tap(chipX, buttonY)
            assertEquals(listOf("sheet"), sent, "바깥을 누르면 다시 접힌다")
            form["msg"] = JsonPrimitive("접혀도 보내지는 글")
            tap(WIDTH / 2f, 200f)
            tap(rightX, buttonY)
            assertEquals(listOf("sheet", "send"), sent, "접힌 줄의 보내기")
        }
    }

    /** Shift+Enter 한 번 — 입력 칸에 포커스가 있으면 글에 줄바꿈이 붙는다(누르지 않고 포커스가 들어갔는지 보는 길). */
    private fun Run.typeNewLine() {
        for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
            scene.sendKeyEvent(KeyEvent(Key.Enter, type, codePoint = '\n'.code, isShiftPressed = true))
        }
        frames(scene)
    }

    @Test
    fun autofocusFocusesOnceOnOpenButNotWhenDisabled() {
        // AR-40(UP-217): 그리핀 새 세션 화면은 열자마자 입력 칸에 포커스 — 누르지 않아도 두 줄 카드로 펼쳐져 칩이 있고, 바로 쓸 수 있다
        run(session(stop = false, extra = ""","autofocus":true"""), mapOf("msg" to JsonPrimitive(""))) {
            typeNewLine()
            assertEquals("\n", form["msg"]!!.jsonPrimitive.content, "열자마자 입력 칸에 글이 들어간다")
            tap(chipX, buttonY)
            assertEquals(listOf("sheet"), sent, "포커스로 이미 펼쳐져 첫 누름에 칩이 눌린다")
        }
        // 칸이 없으면(세션 화면 등) 지금처럼 누르기 전에는 포커스가 없다
        run(session(stop = false), mapOf("msg" to JsonPrimitive(""))) {
            typeNewLine()
            assertEquals("", form["msg"]!!.jsonPrimitive.content)
        }
        // 막힌 입력창은 autofocus여도 포커스하지 않는다
        run(session(stop = false, extra = ""","autofocus":true,"disabled":true"""), mapOf("msg" to JsonPrimitive(""))) {
            typeNewLine()
            assertEquals("", form["msg"]!!.jsonPrimitive.content)
        }
    }

    @Test
    fun tfChipStaysWholeAndModelChipShrinksFirst() {
        // moonlet #295: 글자 1.3배 + 노력 매우 높음이면 칩 줄(약 216dp)이 모자라다. 모델 칩이 먼저 말줄임되고
        // [tf에 맡기기]는 글 폭 그대로 칩 줄 오른쪽 끝(보내기 바로 왼쪽)에 붙는다. 두 칩 사이는 8dp.
        var tfWidth = 0
        val tools = """$MODEL_XHIGH,{"type":"button","label":"tf에 맡기기","variant":"text","action":{"type":"call","name":"tf_delegate","args":{}}}"""
        run(session(stop = false, tools), mapOf("msg" to JsonPrimitive("")), textScale = 1.3f, measure = {
            val label = rememberTextMeasurer().measure("tf에 맡기기", MaterialTheme.typography.labelLarge, maxLines = 1)
            tfWidth = label.size.width + 2 * Space.LG.value.toInt() // ToolChip 좌우 안쪽 여백
        }) {
            expand()
            val rowEnd = (WIDTH - side - 1 - 8 - 40).toFloat() // 보내기 왼쪽 끝(화면 여백 · 테두리 · 안쪽 · 보내기)
            val tfStart = rowEnd - tfWidth
            tap(tfStart + 4, buttonY)
            assertEquals(listOf("tf_delegate"), sent) // 글 폭 그대로(잘렸으면 이 자리가 모델 칩이다)
            tap(tfStart - 4, buttonY)
            assertEquals(listOf("tf_delegate"), sent) // 칩 사이 8dp는 비어 있다
            tap(tfStart - 8 - 4, buttonY)
            assertEquals(listOf("tf_delegate", "sheet"), sent) // 그 왼쪽은 줄어든 모델 칩
        }
    }

    @Test
    fun threeChipsKeepModelWholeAndPinTheLast() {
        // DV-608: 모델 · 브랜치 · [tf에 맡기기] 셋은 폰 폭에 다 안 들어간다. 모델 칩은 줄지 않고(첫 칩 자리를 누르면 모델 시트),
        // [tf에 맡기기]는 오른쪽 끝에 그대로, 그 사이 브랜치 칩은 칩 줄을 옆으로 밀면 나온다.
        var tfWidth = 0
        val tools = """$MODEL_CHIP,{"type":"button","label":"fix/checklist-sort","action":{"type":"call","name":"branch","args":{}}},
                       {"type":"button","label":"tf에 맡기기","variant":"text","action":{"type":"call","name":"tf_delegate","args":{}}}"""
        val measure = @Composable {
            val label = rememberTextMeasurer().measure("tf에 맡기기", MaterialTheme.typography.labelLarge, maxLines = 1)
            tfWidth = label.size.width + 2 * Space.LG.value.toInt()
        }
        val tfStart = { (WIDTH - side - 1 - 8 - 40).toFloat() - tfWidth }  // 보내기 왼쪽 끝에서 [tf에 맡기기] 글 폭만큼
        run(session(stop = false, tools), mapOf("msg" to JsonPrimitive("")), measure = measure) {
            expand()
            tap(chipX, buttonY)
            assertEquals(listOf("sheet"), sent) // 모델 칩은 제 폭 그대로 첫 자리
        }
        run(session(stop = false, tools), mapOf("msg" to JsonPrimitive("")), measure = measure) {
            expand()
            tap(tfStart() + 4, buttonY)
            assertEquals(listOf("tf_delegate"), sent) // 마지막 칩은 글 폭 그대로 오른쪽 끝
        }
        run(session(stop = false, tools), mapOf("msg" to JsonPrimitive("")), measure = measure) {
            expand()
            val tfStart = tfStart()
            // 칩 줄을 끝까지 밀면(데스크톱은 가로 휠) 입력창은 펼친 채 — 브랜치 칩이 [tf에 맡기기] 바로 왼쪽에 온다
            scene.sendPointerEvent(PointerEventType.Scroll, Offset(chipX, buttonY), scrollDelta = Offset(50f, 0f))
            frames(scene)
            tap(tfStart - 8 - 12, buttonY)
            assertEquals(listOf("branch"), sent)
        }
    }

    @Test
    fun disclosureOpensOnTap() {
        val node = json.decodeFromString<JsonObject>(
            """{"type":"disclosure","title":"명령어 2개 실행됨","children":[{"type":"text","text":"▸ Bash ps aux"}],"fallback":{"type":"column"}}""",
        )
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(WIDTH, 200, Density(1f)) {
            MoonletTheme(ThemeMode.DARK) { Column { UiNode(node, scope) } }
        }
        try {
            frames(scene)
            val closed = scene.render(31 * 16_000_000L)
            val at = Offset(40f, 12f)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(scene)
            val opened = scene.render(62 * 16_000_000L)
            // 펼치면 아래 줄(명령)이 그려진다 — 접힌 그림과 아래쪽 픽셀이 달라진다
            assertTrue(!closed.encodeToData()!!.bytes.contentEquals(opened.encodeToData()!!.bytes))
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 76
        const val MODEL_CHIP = """{"type":"button","label":"opus · 중간","variant":"tonal","action":{"type":"sheet","title":"모델 선택","body":[]}}"""
        const val MODEL_XHIGH = """{"type":"button","label":"opus · 매우 높음","variant":"tonal","action":{"type":"sheet","title":"모델 선택","body":[]}}"""
    }
}
