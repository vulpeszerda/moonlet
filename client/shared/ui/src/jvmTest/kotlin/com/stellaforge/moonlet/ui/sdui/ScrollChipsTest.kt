package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 집주인 결정 UP-289 안 B(UX-277): chips style="scroll"은 한 줄로 두고 넘친 칩은 옆으로 민다.
 * 360dp 폭, 본문 여백 16dp 안에 그려 — 높이 한 줄 · 줄이 오른쪽 여백 밖까지 · 넘친 쪽 끝 흐림 · 고른 칩이 밖이면 보이게 스크롤.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ScrollChipsTest {
    private val width = 360
    private val labels = listOf("전체 12", "국내 경제 3", "해외 경제 2", "AI 소식 4", "안드로이드 2", "부동산 시장 1", "일곱째 관점 5")

    private fun chips(style: String?, value: String, multi: Boolean = false): JsonObject {
        val opts = labels.mapIndexed { i, l -> """{"value": "v$i", "label": "$l"}""" }.joinToString(",")
        val v = if (multi) labels.indices.joinToString(",", "[", "]") { "\"v$it\"" } else "\"$value\""
        val s = style?.let { ""","style": "$it"""" } ?: ""
        return Json.parseToJsonElement("""{"type": "chips", "id": "p", "value": $v, "multi": $multi $s, "options": [$opts]}""").jsonObject
    }

    private class Drawn(val height: Int, val bitmap: Bitmap, val edited: JsonElement?)

    private fun draw(node: JsonObject, tapAt: Offset? = null): Drawn {
        var height = 0
        var edited: JsonElement? = null
        val scope = RenderScope(baseUrl = "https://m.example", form = mutableStateMapOf(),
                                onCommands = {}, onEdit = { _, v -> edited = v }, onUnknown = {})
        val scene = ImageComposeScene(width, 160, Density(1f)) {
            MoonletTheme {
                Box(Modifier.width(width.dp).background(Color.White)) {
                    Box(Modifier.padding(horizontal = Inset.PAGE).onSizeChanged { height = it.height }) { UiNode(node, scope) }
                }
            }
        }
        try {
            var t = 0L
            repeat(4) { scene.render(t); t += 16_000_000L }
            tapAt?.let {
                scene.sendPointerEvent(PointerEventType.Move, it, timeMillis = 100)
                scene.sendPointerEvent(PointerEventType.Press, it, timeMillis = 110)
                scene.render(t); t += 16_000_000L
                scene.sendPointerEvent(PointerEventType.Release, it, timeMillis = 160)
            }
            val bitmap = Bitmap.makeFromImage(scene.render(t))
            return Drawn(height, bitmap, edited)
        } finally {
            scene.close()
        }
    }

    /** 흰 바탕에서 얼마나 진한가(0 = 흰색, 255 = 검정). 고른 칩은 먹색 면이라 진하다. */
    private fun Bitmap.ink(x: Int, y: Int = 24): Int = 255 - (getColor(x, y) shr 16 and 0xFF)

    @Test
    fun scrollStyleIsOneLineAndRunsPastRightMargin() {
        val oneLine = draw(chips("scroll", "", multi = true)) // 모두 고름 = 모든 칩이 먹색 면
        assertEquals(48, oneLine.height, "칩 한 줄 높이(48dp 누름 칸)")
        // 줄이 오른쪽 본문 여백(344~360) 안까지 그려진다 — 흐림 안이라 옅지만 바탕보다 진하다
        val margin = (width - 16 until width - 4).maxOf { oneLine.bitmap.ink(it) }
        assertTrue(margin > 20, "오른쪽 여백 안에 넘친 칩이 보임(ink=$margin)")
        // 맨 오른쪽 끝은 흐려 바탕과 거의 같다(더 밀어 볼 칩이 있다는 표시)
        assertTrue(oneLine.bitmap.ink(width - 1) < 15, "오른쪽 끝 흐림(ink=${oneLine.bitmap.ink(width - 1)})")
        // 왼쪽 시작은 본문 여백 16dp, 첫 칩은 흐리지 않음
        assertTrue(oneLine.bitmap.ink(4) < 5, "왼쪽 본문 여백은 비어 있음")
        val first = (17..40).maxOf { oneLine.bitmap.ink(it) } // ✓ 아이콘·글자(흰색)를 피해 가장 진한 곳
        assertTrue(first > 150, "첫 칩은 안 흐림(ink=$first)")
    }

    @Test
    fun selectedChipOffScreenIsScrolledIntoView() {
        // 마지막 칩을 고른 채 다시 그리면 끝까지 밀린 자리에서 시작한다: 오른쪽 안 흐림, 왼쪽 흐림
        val last = "v${labels.lastIndex}"
        val drawn = draw(chips("scroll", last), tapAt = Offset((width - 40).toFloat(), 24f))
        val lastInk = (width - 40 until width - 17).maxOf { drawn.bitmap.ink(it) }
        assertTrue(lastInk > 150, "고른 마지막 칩이 오른쪽 여백 16dp 앞까지 안 흐리게 보임(ink=$lastInk)")
        assertTrue(drawn.bitmap.ink(width - 6) < 5, "끝까지 밀면 마지막 칩 뒤 16dp는 비고 흐림 없음")
        assertTrue(drawn.bitmap.ink(17) < 40, "왼쪽 끝 흐림(ink=${drawn.bitmap.ink(17)})")
        // 오른쪽 끝 가까이를 누르면 그 마지막 칩이 눌린다(스크롤이 정말 옮겨졌다)
        assertEquals(JsonPrimitive(last), drawn.edited)
    }

    @Test
    fun noStyleStillWraps() {
        assertTrue(draw(chips(null, "v0")).height > 48, "style 없는 칩은 지금처럼 줄바꿈")
    }
}
