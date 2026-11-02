package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals

/** 노드 long_click(렌더러 7, moonlet #166): tf 목록 줄을 짧게 누르면 티켓을 열고, 길게 누르면 번호를 복사한다. */
@OptIn(ExperimentalComposeUiApi::class)
class LongClickTest {
    // 서버 tf.py _ticket_row가 내려 주는 모양(줄여서)
    private val row: JsonObject = Json.parseToJsonElement(
        """
        {"type": "row", "width": "fill", "padding": ["md", "md"],
         "click": {"type": "navigate", "route": "tf/ticket", "params": {"node": "tftf:/", "t": "DV-1"}},
         "long_click": {"type": "copy", "text": "DV-1", "message": "DV-1 복사했어요"},
         "children": [{"type": "text", "text": "DV-1 · 개발", "style": "label_small"},
                      {"type": "text", "text": "티켓 제목", "style": "body_medium"}]}
        """,
    ).jsonObject

    @Test
    fun shortPressOpensLongPressCopies() {
        assertEquals(listOf("navigate"), press(row, holdMillis = 50))
        assertEquals(listOf("copy"), press(row, holdMillis = 1_000))
    }

    @Test
    fun withoutLongClickRowStillOpens() {
        val plain = JsonObject(row - "long_click")
        assertEquals(listOf("navigate"), press(plain, holdMillis = 50))
    }

    /** 줄의 번호 글자 자리를 누르고 holdMillis 뒤 뗀다. 실행된 명령 type들을 돌려준다. */
    private fun press(node: JsonObject, holdMillis: Long): List<String> {
        val ran = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(),
                                onCommands = { cmds -> cmds.forEach { ran += it["type"]!!.jsonPrimitive.content } },
                                onEdit = { _, _ -> }, onUnknown = {})
        val scene = ImageComposeScene(360, 640, Density(1f)) { MoonletTheme { UiNode(node, scope) } }
        try {
            val at = Offset(20f, 14f)
            scene.render(0)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 10)
            var t = 0L
            while (t < holdMillis) { t += 16; scene.render(t * 1_000_000L) }
            if (holdMillis > 500) Thread.sleep(holdMillis)
            scene.render((t + 16) * 1_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 10 + holdMillis)
            scene.render((t + 32) * 1_000_000L)
        } finally {
            scene.close()
        }
        return ran
    }
}
