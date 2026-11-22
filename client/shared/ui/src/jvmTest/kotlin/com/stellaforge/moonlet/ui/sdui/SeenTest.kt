package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.Spacer
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals

/** 렌더러 33 seen(브리핑 지나침, UX-273 4절): 1초 넘게 보인 노드만 알린다 — 창 밖 노드·1초 안 된 노드는 안 센다. */
class SeenTest {
    private fun card(id: String) = Json.parseToJsonElement("""{"type":"card","seen":"$id","children":[{"type":"text","text":"카드 $id"}],"height":120}""").jsonObject

    @Test
    fun reportsOnlyNodesShownForMoreThanASecond() {
        val seen = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> }, onSeen = { seen += it })
        // 창 높이 300dp: 첫 카드는 보이고, 둘째는 400dp 빈칸 아래(창 밖)
        val scene = ImageComposeScene(360, 300, Density(1f)) {
            MoonletTheme {
                Column {
                    UiNode(card("1"), scope)
                    Spacer(Modifier.height(400.dp))
                    UiNode(card("2"), scope)
                }
            }
        }
        try {
            var t = 0L
            fun advance(ms: Long) = repeat((ms / 16).toInt()) { scene.render(t); t += 16_000_000L }
            advance(600)
            assertEquals(emptyList(), seen, "1초가 안 됐다")
            advance(600)
            assertEquals(listOf("1"), seen, "1초 넘게 보인 첫 카드만")
            advance(2000)
            assertEquals(listOf("1"), seen, "한 번만 알린다")
        } finally {
            scene.close()
        }
    }
}
