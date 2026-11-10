package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals

/** 칩(moonlet #180): 36dp 알약 어디를 눌러도 그 칩을 고르고, 알약은 48dp 칸 가운데 놓인다. */
@OptIn(ExperimentalComposeUiApi::class)
class ChipsClickTest {
    // 서버 tf.py 답하기 칩 묶음 모양(줄여서)
    private val chips: JsonObject = Json.parseToJsonElement(
        """
        {"type": "chips", "id": "answer", "value": "b",
         "options": [{"value": "a", "label": "A: 작게"}, {"value": "b", "label": "B: 크게"}]}
        """,
    ).jsonObject

    @Test
    fun pressAnywhereOnPillPicksIt() {
        // 첫 칩 알약은 48dp 칸 가운데 y 6~42. 위·아래 끝 가까이와 가운데를 누른다.
        listOf(8f, 24f, 40f).forEach { y -> assertEquals(JsonPrimitive("a"), tap(Offset(20f, y)), "y=$y") }
    }

    @Test
    fun pillIsCenteredInTouchSlot() {
        // 알약 위 6dp는 칸 여백(Android는 이 여백까지 터치를 넓힌다) — 데스크톱 시험에서는 눌리지 않는다.
        assertEquals(null, tap(Offset(20f, 2f)))
    }

    @Test
    fun chipInSheetKeepsSheetOpen() {
        // 시트 안 action 없는 칩(예약 시각 [6시])은 값만 고른다 — 시트를 닫으면 [확인]을 못 누른다(DV-757)
        var closed = 0
        assertEquals(JsonPrimitive("a"), tap(Offset(20f, 24f)) { closingWith { closed++ } })
        assertEquals(0, closed)
    }

    private fun tap(at: Offset, wrap: RenderScope.() -> RenderScope = { this }): JsonElement? {
        var edited: JsonElement? = null
        val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(),
                                onCommands = {}, onEdit = { _, v -> edited = v }, onUnknown = {}).wrap()
        val scene = ImageComposeScene(360, 200, Density(1f)) { MoonletTheme { UiNode(chips, scope) } }
        try {
            scene.render(0)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 0)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 10)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 60)
            scene.render(32_000_000L)
        } finally {
            scene.close()
        }
        return edited
    }
}
