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

/** tf 티켓 답하기 칸의 선택지 줄(moonlet #220): 줄을 한 번 누르면 그 선택지로 바로 answer를 부른다. */
@OptIn(ExperimentalComposeUiApi::class)
class ChoiceRowClickTest {
    // 서버 tf.py _choice_row가 내려 주는 모양(추천 줄)
    private val choiceRow: JsonObject = Json.parseToJsonElement(
        """
        {"type": "column", "spacing": "xs", "bg": "surface", "radius": "md", "padding": "md", "width": "fill", "border": "accent",
         "click": {"type": "call", "name": "answer", "args": {"choice": "A: 작게 (추천)"}},
         "children": [
           {"type": "row", "spacing": "xs", "wrap": true, "children": [
             {"type": "text", "text": "A: 작게", "style": "title_small", "font_weight": "semibold"},
             {"type": "text", "text": "· 추천", "style": "title_small", "font_weight": "semibold", "color": "accent"}]},
           {"type": "text", "text": "바뀐 항목만 알림 · 이번 주 안", "style": "body_small", "color": "on_surface_variant"}]}
        """,
    ).jsonObject

    @Test
    fun tappingLabelOrEffectAnswersOnce() {
        assertEquals(listOf("answer:A: 작게 (추천)"), tap(Offset(20f, 20f)))  // 라벨 자리
        assertEquals(listOf("answer:A: 작게 (추천)"), tap(Offset(40f, 44f)))  // 효과 한 줄 자리
    }

    /** at을 짧게 눌렀다 뗀다. 실행된 명령을 "name:choice"로 돌려준다. */
    private fun tap(at: Offset): List<String> {
        val ran = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(),
                                onCommands = { cmds ->
                                    cmds.forEach {
                                        val choice = it["args"]?.jsonObject?.get("choice")?.jsonPrimitive?.content
                                        ran += "${it["name"]?.jsonPrimitive?.content}:$choice"
                                    }
                                },
                                onEdit = { _, _ -> }, onUnknown = {})
        val scene = ImageComposeScene(360, 640, Density(1f)) { MoonletTheme { UiNode(choiceRow, scope) } }
        try {
            scene.render(0)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 10)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 60)
            scene.render(80_000_000L)
        } finally {
            scene.close()
        }
        return ran
    }
}
