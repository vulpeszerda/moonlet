package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

/** list_item swipe(렌더러 13, DV-484): 그리핀 세션 줄을 왼쪽으로 밀면 보관, 마우스 우클릭 메뉴에도 같은 [보관], 누르면 그대로 대화를 연다. */
@OptIn(ExperimentalComposeUiApi::class)
class SwipeTest {
    private companion object {
        const val PNG = "build/swipe" // 눈으로 볼 그림(민 중간 · 우클릭 메뉴)
    }

    // 서버 cc.py session_row가 내려 주는 모양(줄여서 — 아이콘 경로는 네모 하나)
    private val row: JsonObject = Json.parseToJsonElement(
        """
        {"type": "card", "padding": "none", "spacing": "none", "children": [
         {"type": "list_item", "headline": "README 첫 줄 읽어 줘", "supporting": "기본 모델 · 컨텍스트 17%",
          "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "2"}},
          "swipe": {"label": "보관", "icon": {"type": "icon", "name": "archive", "path": "M4 4h16v16H4z"},
                    "action": {"type": "call", "name": "archive", "args": {"s": 2}}}}]}
        """,
    ).jsonObject

    // 답을 만드는 중인 세션 줄: 서버가 swipe를 싣지 않는다
    private val plain: JsonObject = JsonObject(row + ("children" to JsonArray(listOf(JsonObject(row.objects("children")[0] - "swipe")))))

    @Test
    fun swipeLeftArchivesTapOpens() {
        assertEquals(listOf("call:archive"), run(row) { drag(it, from = 330f, to = 20f) })
        assertEquals(listOf("navigate:admin.cc/session"), run(row) { tap(it, Offset(40f, 30f)) })
    }

    @Test
    fun swipeRightOrShortDragDoesNothing() {
        assertEquals(emptyList(), run(row) { drag(it, from = 20f, to = 330f) })
        assertEquals(emptyList(), run(row) { drag(it, from = 330f, to = 310f) })
    }

    @Test
    fun rowWithoutSwipeDoesNotMove() {
        // 밀리지 않으니 줄 안에서 끌다 떼면 그냥 누른 것(대화 열기)이다 — 보관은 없다
        assertEquals(listOf("navigate:admin.cc/session"), run(plain) { drag(it, from = 330f, to = 20f) })
    }

    @Test
    fun rightClickMenuArchives() {
        val ran = run(row) { scene ->
            val at = Offset(200f, 30f)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 10,
                                   buttons = PointerButtons(isSecondaryPressed = true), button = PointerButton.Secondary)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 30, buttons = PointerButtons(), button = PointerButton.Secondary)
            frames(scene, 0, 400)
            save(scene, "$PNG/rightclick.png")
            tap(scene, Offset(40f, 100f), start = 500) // 메뉴의 [보관] — 줄 바로 아래에 열린다
        }
        assertEquals(listOf("call:archive"), ran)
    }

    @Test
    fun drawsArchiveBehindHalfSwipedRow() {
        val dir = PNG
        run(row) { scene ->
            scene.sendPointerEvent(PointerEventType.Move, Offset(330f, 30f), timeMillis = 0)
            scene.sendPointerEvent(PointerEventType.Press, Offset(330f, 30f), timeMillis = 10)
            var x = 330f
            var t = 10L
            while (x > 200f) { x -= 10f; t += 16; scene.sendPointerEvent(PointerEventType.Move, Offset(x, 30f), timeMillis = t); scene.render(t * 1_000_000L) }
            save(scene, "$dir/half-swiped.png")
        }
    }

    private fun run(node: JsonObject, act: (ImageComposeScene) -> Unit): List<String> {
        val ran = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(),
                                onCommands = { cmds -> cmds.forEach { ran += it["type"]!!.jsonPrimitive.content + ":" + (it["name"] ?: it["route"])!!.jsonPrimitive.content } },
                                onEdit = { _, _ -> }, onUnknown = {})
        val scene = ImageComposeScene(360, 200, Density(1f)) { MoonletTheme { UiNode(node, scope) } }
        try {
            scene.render(0)
            act(scene)
        } finally {
            scene.close()
        }
        return ran
    }

    private fun frames(scene: ImageComposeScene, fromMs: Long, toMs: Long) {
        var t = fromMs
        while (t < toMs) { t += 16; scene.render(t * 1_000_000L) }
    }

    private fun drag(scene: ImageComposeScene, from: Float, to: Float) {
        val y = 30f
        var t = 0L
        scene.sendPointerEvent(PointerEventType.Move, Offset(from, y), timeMillis = t)
        scene.sendPointerEvent(PointerEventType.Press, Offset(from, y), timeMillis = 10)
        val steps = 20
        for (i in 1..steps) {
            t = 10L + i * 16
            scene.sendPointerEvent(PointerEventType.Move, Offset(from + (to - from) * i / steps, y), timeMillis = t)
            scene.render(t * 1_000_000L)
        }
        scene.sendPointerEvent(PointerEventType.Release, Offset(to, y), timeMillis = t + 16)
        frames(scene, t + 16, t + 1_000)
    }

    private fun tap(scene: ImageComposeScene, at: Offset, start: Long = 0) {
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = start)
        scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = start + 10)
        scene.render((start + 30) * 1_000_000L)
        scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = start + 60)
        frames(scene, start + 60, start + 400)
    }

    private fun save(scene: ImageComposeScene, path: String) {
        File(path).apply { parentFile.mkdirs() }.writeBytes(scene.render().encodeToData(EncodedImageFormat.PNG)!!.bytes)
    }
}
